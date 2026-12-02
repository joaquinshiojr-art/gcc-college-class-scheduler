from __future__ import annotations

import csv
import io
import json
import os
import secrets
import threading
import time
import uuid
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

from loader import ScheduleAPIError, load_and_scope_data, parse_time_to_minutes
from scheduler_engine import optimize_schedule

WRITE_LOCK = threading.RLock()
SESSIONS: dict[str, tuple[str, float]] = {}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
KINDS = {"subjects": "subjects", "faculty": "faculty", "rooms": "rooms", "students": "students"}
COLLECTIONS = {"subjectOfferings", "facultyAvailability", "fixedSchedules"}


def _read(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"Could not read {path.name}: {exc}")


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with WRITE_LOCK:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)


def _slug(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value)


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    base = Path(os.environ.get("SCHEDULER_BASE_DIR", Path(__file__).resolve().parent))
    app.config.update({
        "DATA_DIR": Path(os.environ.get("SCHEDULER_DATA_DIR", base / "data")),
        "SOLVER_TIME_LIMIT": float(os.environ.get("SCHEDULER_TIME_LIMIT", "35.0")),
        "SESSION_TTL": 60 * 60 * 12,
        "ALLOWED_ORIGINS": os.environ.get("ALLOWED_ORIGINS", ""),
    })
    if config_overrides:
        app.config.update(config_overrides)

    # The frontend uses bearer tokens rather than cookies, so credentialed CORS
    # is not required. Allow only explicitly configured frontend origins.
    allowed_origins = {
        origin.strip().rstrip("/")
        for origin in str(app.config.get("ALLOWED_ORIGINS", "")).split(",")
        if origin.strip()
    }

    @app.after_request
    def add_cors_headers(response):
        origin = request.headers.get("Origin", "").rstrip("/")
        if origin and origin in allowed_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            response.headers["Access-Control-Max-Age"] = "600"
        return response
    data_dir: Path = Path(app.config["DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)
    users_path = data_dir / "users.json"
    FILES = {
        "users": ("users.json", "users"),
        "classSchedules": ("class_schedules.json", "classSchedules"),
        "students": ("students.json", "students"),
        "subjects": ("subjects.json", "subjects"),
        "faculty": ("faculty_availability.json", "faculty"),
        "facultyAvailability": ("faculty_availability.json", "facultyAvailability"),
        "rooms": ("rooms.json", "rooms"),
        "fixedSchedules": ("fixed_schedules.json", "fixedSchedules"),
        "generatedSchedules": ("generated_schedules.json", "generatedSchedules"),
        "subjectOfferings": ("subjects.json", "subjectOfferings"),
    }
    # The eight centralized JSON files are the complete persistent database.
    # Initialize every root collection as empty and keep related collections in
    # the same agreed file (subjects + offerings; faculty + availability).
    DEFAULT_DATABASE = {
        "users.json": {"users": []},
        "class_schedules.json": {"classSchedules": []},
        "students.json": {"students": []},
        "subjects.json": {"subjects": [], "subjectOfferings": []},
        "faculty_availability.json": {"faculty": [], "facultyAvailability": []},
        "rooms.json": {"rooms": []},
        "fixed_schedules.json": {"fixedSchedules": []},
        "generated_schedules.json": {"generatedSchedules": []},
    }
    for filename, defaults in DEFAULT_DATABASE.items():
        path = data_dir / filename
        if not path.exists():
            _write(path, defaults)
        else:
            current = _read(path, {})
            if not isinstance(current, dict):
                current = {}
            changed = False
            for key, value in defaults.items():
                if key not in current or not isinstance(current[key], list):
                    current[key] = value
                    changed = True
            if changed:
                _write(path, current)

    def store_path(collection: str) -> tuple[Path, str]:
        filename, key = FILES[collection]
        return data_dir / filename, key

    def load_list(path: Path, key: str) -> list[dict[str, Any]]:
        return _read(path, {key: []}).get(key, [])

    def save_list(path: Path, key: str, records: list[dict[str, Any]]) -> None:
        # Update one collection without erasing other collections sharing the same JSON file.
        with WRITE_LOCK:
            current = _read(path, {}) if path.exists() else {}
            if not isinstance(current, dict): current = {}
            current[key] = records
            _write(path, current)

    def current_user() -> dict[str, Any] | None:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        session = SESSIONS.get(token)
        if not session or session[1] < time.time():
            SESSIONS.pop(token, None)
            return None
        users = _read(users_path, {"users": []}).get("users", [])
        return next((u for u in users if u.get("userId") == session[0]), None)

    def require_user():
        user = current_user()
        if not user:
            return None, (jsonify({"error": "Authentication required. Please sign in again."}), 401)
        return user, None

    def get_configs(uid: str) -> list[dict[str, Any]]:
        path, key = store_path("classSchedules")
        return [x for x in load_list(path, key) if x.get("userId") == uid]

    def get_collection(uid: str, sid: str, collection: str) -> list[dict[str, Any]]:
        path, key = store_path(collection)
        return [x for x in load_list(path, key) if x.get("userId") == uid and x.get("classScheduleId") == sid]

    def set_collection(uid: str, sid: str, collection: str, items: list[dict[str, Any]]) -> None:
        path, key = store_path(collection)
        with WRITE_LOCK:
            records = load_list(path, key)
            records = [x for x in records if not (x.get("userId") == uid and x.get("classScheduleId") == sid)]
            for raw in items:
                item = dict(raw)
                item["userId"] = uid
                item["classScheduleId"] = sid
                records.append(item)
            save_list(path, key, records)

    @app.get("/api/v1/health")
    def health():
        return jsonify({"ok": True, "service": "GCC College Class Scheduler API"})

    @app.get("/api/v1/auth/me")
    def auth_me():
        user, err = require_user()
        if err: return err
        return jsonify({"user": {"userId": user["userId"], "email": user.get("email", ""), "username": user.get("username", ""), "displayName": user.get("displayName", "")}})

    @app.post("/api/v1/auth/login")
    def login():
        body = request.get_json(silent=True) or {}
        identity, password = str(body.get("username", body.get("email", ""))).strip().lower(), str(body.get("password", ""))
        users = _read(users_path, {"users": []}).get("users", [])
        user = next((u for u in users if identity in {str(u.get("email", "")).lower(), str(u.get("username", "")).lower()}), None)
        if not user or not check_password_hash(user.get("passwordHash", ""), password):
            return jsonify({"error": "Invalid username/email or password."}), 401
        token = secrets.token_urlsafe(36)
        SESSIONS[token] = (user["userId"], time.time() + app.config["SESSION_TTL"])
        return jsonify({"token": token, "user": {"userId": user["userId"], "email": user["email"], "displayName": user.get("displayName", "")}})

    @app.post("/api/v1/auth/register")
    def register():
        body = request.get_json(silent=True) or {}
        email = str(body.get("email", "")).strip().lower()
        username = str(body.get("username", "")).strip().lower() or email.split("@")[0]
        display_name = str(body.get("name", body.get("displayName", username))).strip()
        password = str(body.get("password", ""))
        if "@" not in email or not username or len(password) < 10:
            return jsonify({"error": "Enter a valid email, username, and a password with at least 10 characters."}), 400
        with WRITE_LOCK:
            store = _read(users_path, {"users": []})
            users = store.get("users", [])
            if any(u.get("email", "").lower() == email or u.get("username", "").lower() == username for u in users):
                return jsonify({"error": "That email or username is already registered."}), 409
            existing_ids = {str(u.get("userId", "")) for u in users}
            user_id = "USR" + secrets.token_hex(4).upper()
            while user_id in existing_ids:
                user_id = "USR" + secrets.token_hex(4).upper()
            user = {"userId": user_id, "email": email, "username": username,
                    "passwordHash": generate_password_hash(password), "displayName": display_name, "createdAt": datetime.now(timezone.utc).isoformat()}
            users.append(user); _write(users_path, {"users": users})
        token = secrets.token_urlsafe(36)
        SESSIONS[token] = (user["userId"], time.time() + app.config["SESSION_TTL"])
        return jsonify({"token": token, "user": {"userId": user["userId"], "email": email, "username": username, "displayName": user["displayName"]}}), 201

    @app.post("/api/v1/auth/logout")
    def logout():
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        SESSIONS.pop(token, None)
        return jsonify({"ok": True})

    @app.route("/api/v1/master/<kind>", methods=["GET", "POST"])
    def master_collection(kind: str):
        if kind not in KINDS: return jsonify({"error": "Unknown master-data collection."}), 404
        user, err = require_user()
        if err: return err
        uid = user["userId"]
        sid = str(request.args.get("classScheduleId", "")).strip()
        if not sid or not _owned_config(uid, sid): return jsonify({"error": "Select a valid ClassScheduler first."}), 400
        collection = {"students":"students", "subjects":"subjects", "faculty":"faculty", "rooms":"rooms"}[kind]
        path, key = store_path(collection)
        if request.method == "GET":
            return jsonify({kind: get_collection(uid, sid, collection)})
        body = request.get_json(silent=True) or {}
        record = body.get("record")
        if not isinstance(record, dict): return jsonify({"error": "record must be an object."}), 400
        record = dict(record); record["userId"] = uid; record["classScheduleId"] = sid
        if kind == "students":
            name = str(record.get("name", "")).strip()
            if not name: return jsonify({"error": "Full name is required."}), 400
            record = {"name": name, "userId": uid, "classScheduleId": sid}
            unique_field = "name"
        elif kind == "subjects":
            code = str(record.get("subjectCode", "")).strip().upper()
            name = str(record.get("subjectName", "")).strip()
            try: hours = float(record.get("weeklyHours", record.get("hours", 0)))
            except (TypeError, ValueError): hours = 0
            if not code or not name or hours <= 0: return jsonify({"error": "Subject code, subject name, and positive weekly hours are required."}), 400
            record = {"_id": record.get("_id", code), "subjectId": code, "subjectCode": code, "subjectName": name, "weeklyHours": hours, "userId": uid, "classScheduleId": sid}
            unique_field = "subjectCode"
        elif kind == "faculty":
            if not str(record.get("facultyId", "")).strip() or not str(record.get("name", "")).strip(): return jsonify({"error": "Faculty ID and full name are required."}), 400
            record.setdefault("_id", record["facultyId"]); record.setdefault("subjectAssignments", [])
            record["subjectAssignments"] = [str(x).strip().upper() for x in record.get("subjectAssignments", []) if str(x).strip()]
            known_subjects = {str(x.get("subjectCode", "")).upper() for x in get_collection(uid, sid, "subjects")}
            unknown = [x for x in record["subjectAssignments"] if x not in known_subjects]
            if unknown: return jsonify({"error": f"Unknown subject code(s): {', '.join(unknown)}"}), 400
            unique_field = "facultyId"
        else:
            if not str(record.get("roomId", "")).strip() or not str(record.get("roomName", "")).strip(): return jsonify({"error": "Room ID and room name are required."}), 400
            record.setdefault("_id", record["roomId"]); record["capacity"] = int(record.get("capacity", 0) or 0)
            unique_field = "roomId"
        records = get_collection(uid, sid, collection)
        if any(str(x.get(unique_field, "")).casefold() == str(record.get(unique_field, "")).casefold() and x.get("_id") != record.get("_id") for x in records):
            return jsonify({"error": f"{unique_field} already exists in this ClassScheduler."}), 409
        records = [x for x in records if x.get("_id") != record.get("_id")] + [record]
        set_collection(uid, sid, collection, records)
        return jsonify({"record": record}), 201

    @app.route("/api/v1/master/<kind>/<record_id>", methods=["PUT", "DELETE"])
    def master_record(kind: str, record_id: str):
        if kind not in KINDS: return jsonify({"error": "Unknown master-data collection."}), 404
        user, err = require_user()
        if err: return err
        uid = user["userId"]; sid = str(request.args.get("classScheduleId", "")).strip()
        if not sid or not _owned_config(uid, sid): return jsonify({"error": "Select a valid ClassScheduler first."}), 400
        collection = {"students":"students", "subjects":"subjects", "faculty":"faculty", "rooms":"rooms"}[kind]
        records = get_collection(uid, sid, collection)
        record_key = "name" if kind == "students" else "_id"
        found = next((x for x in records if str(x.get(record_key, "")) == record_id), None)
        if not found: return jsonify({"error": "Record not found."}), 404
        if request.method == "DELETE": records = [x for x in records if str(x.get(record_key, "")) != record_id]
        else:
            body = request.get_json(silent=True) or {}; updated = {**found, **body.get("record", {})}
            updated.pop("_id", None) if kind == "students" else None
            updated.update({"userId": uid, "classScheduleId": sid})
            if kind == "students":
                new_name = str(updated.get("name", "")).strip()
                if not new_name: return jsonify({"error": "Full name is required."}), 400
                if any(x.get("name", "").casefold() == new_name.casefold() and x.get("name") != found.get("name") for x in records):
                    return jsonify({"error": "That student name already exists in this ClassScheduler."}), 409
                updated["name"] = new_name
            records = [updated if str(x.get(record_key, "")) == record_id else x for x in records]
        set_collection(uid, sid, collection, records)
        if kind == "students":
            offerings = get_collection(uid, sid, "subjectOfferings")
            old_name = found.get("name", "")
            if request.method == "DELETE":
                for offering in offerings:
                    offering["cohorts"] = [name for name in offering.get("cohorts", []) if name != old_name]
            else:
                new_name = updated.get("name", old_name)
                for offering in offerings:
                    offering["cohorts"] = [new_name if name == old_name else name for name in offering.get("cohorts", [])]
            set_collection(uid, sid, "subjectOfferings", offerings)
        if kind == "subjects" and request.method == "DELETE":
            subject_code = str(found.get("subjectCode", "")).upper()
            offerings = [x for x in get_collection(uid, sid, "subjectOfferings") if str(x.get("subjectId", "")).upper() != subject_code]
            set_collection(uid, sid, "subjectOfferings", offerings)
            faculty_rows = get_collection(uid, sid, "faculty")
            for faculty_row in faculty_rows:
                faculty_row["subjectAssignments"] = [x for x in faculty_row.get("subjectAssignments", []) if str(x).upper() != subject_code]
            set_collection(uid, sid, "faculty", faculty_rows)
            availability_rows = [x for x in get_collection(uid, sid, "facultyAvailability") if str(x.get("subjectId", "")).upper() != subject_code]
            set_collection(uid, sid, "facultyAvailability", availability_rows)
        if kind == "faculty" and request.method == "DELETE":
            faculty_id = str(found.get("facultyId", ""))
            set_collection(uid, sid, "subjectOfferings", [x for x in get_collection(uid, sid, "subjectOfferings") if str(x.get("facultyId", "")) != faculty_id])
            set_collection(uid, sid, "facultyAvailability", [x for x in get_collection(uid, sid, "facultyAvailability") if str(x.get("facultyId", "")) != faculty_id])
        return jsonify({"ok": True})

    @app.route("/api/v1/schedules", methods=["GET", "POST"])
    def schedules():
        user, err = require_user()
        if err: return err
        uid = user["userId"]
        if request.method == "GET":
            items = get_configs(uid)
            for item in items:
                generated = [r for r in get_collection(uid, item["classScheduleId"], "generatedSchedules")]
                item["status"] = "Generated" if generated else ("Ready to Generate" if _configuration_ready(uid, item["classScheduleId"]) else "In Progress")
            return jsonify({"classSchedules": items})
        body = request.get_json(silent=True) or {}
        year, semester = str(body.get("academicYear", "")).strip(), str(body.get("semester", "")).strip()
        if not year or not semester: return jsonify({"error": "Academic year and semester are required."}), 400
        match = __import__("re").match(r"^(\d{4})-(\d{4})$", year)
        if not match: return jsonify({"error": "Academic year must use YYYY-YYYY format."}), 400
        prefix = {"1st Semester":"1S", "2nd Semester":"2S", "Summer":"SUM"}.get(semester)
        if not prefix: return jsonify({"error": "Select a valid semester."}), 400
        base_sid = f"{prefix}{match.group(1)[-2:]}-{match.group(2)[-2:]}"
        cfg_path, cfg_key = store_path("classSchedules")
        all_configs = load_list(cfg_path, cfg_key)
        sid = base_sid; suffix = 2
        while any(x.get("classScheduleId") == sid for x in all_configs):
            sid = f"{base_sid}-{suffix}"; suffix += 1
        with WRITE_LOCK: items = get_configs(uid)
        item = {"classScheduleId": sid, "academicYear": year, "semester": semester, "userId": uid,
                "createdAt": datetime.now(timezone.utc).isoformat(), "updatedAt": datetime.now(timezone.utc).isoformat()}
        items.append(item)
        with WRITE_LOCK:
            path, key = store_path("classSchedules"); all_items = load_list(path, key); all_items = [x for x in all_items if x.get("userId") != uid] + items; save_list(path, key, all_items)
        for collection in COLLECTIONS: set_collection(uid, sid, collection, [])
        set_collection(uid, sid, "fixedSchedules", [
            {"id": "FIX-CHAPEL", "name": "Chapel", "day": "Tuesday", "startTime": "09:00", "endTime": "10:00"},
            {"id": "FIX-ASSEMBLY", "name": "Student Assembly", "day": "Tuesday", "startTime": "10:00", "endTime": "11:00"},
        ])
        return jsonify({"classSchedule": {**item, "status": "In Progress"}}), 201

    def _owned_config(uid: str, sid: str):
        return next((x for x in get_configs(uid) if x.get("classScheduleId") == sid), None)

    def _configuration_ready(uid: str, sid: str) -> bool:
        offers = get_collection(uid, sid, "subjectOfferings")
        avail = get_collection(uid, sid, "facultyAvailability")
        if not offers or not avail:
            return False
        available_faculty = {str(a.get("facultyId")) for a in avail}
        return all(o.get("facultyId") and str(o.get("facultyId")) in available_faculty and o.get("cohorts") and float(o.get("weeklyHours", 0) or 0) > 0 for o in offers)

    @app.get("/api/v1/schedules/<sid>")
    def load_config(sid: str):
        user, err = require_user()
        if err: return err
        uid = user["userId"]
        meta = _owned_config(uid, sid)
        if not meta: return jsonify({"error": "Class schedule not found."}), 404
        return jsonify({"classSchedule": meta, **{c: get_collection(uid, sid, c) for c in COLLECTIONS}})

    @app.post("/api/v1/schedules/<sid>/duplicate")
    def duplicate_schedule(sid: str):
        user, err = require_user()
        if err: return err
        uid = user["userId"]
        source = _owned_config(uid, sid)
        if not source: return jsonify({"error": "Class schedule not found."}), 404
        body = request.get_json(silent=True) or {}
        year = str(body.get("academicYear", "")).strip()
        semester = str(body.get("semester", "")).strip()
        match = __import__("re").match(r"^(\d{4})-(\d{4})$", year)
        prefix = {"1st Semester":"1S", "2nd Semester":"2S", "Summer":"SUM"}.get(semester)
        if not match or not prefix: return jsonify({"error": "Provide a valid academic year (YYYY-YYYY) and semester."}), 400
        base_sid = f"{prefix}{match.group(1)[-2:]}-{match.group(2)[-2:]}"
        cfg_path, cfg_key = store_path("classSchedules"); all_cfgs = load_list(cfg_path, cfg_key)
        new_sid = base_sid; n = 2
        while any(x.get("classScheduleId") == new_sid for x in all_cfgs): new_sid = f"{base_sid}-{n}"; n += 1
        now = datetime.now(timezone.utc).isoformat()
        clone = {"classScheduleId": new_sid, "academicYear": year, "semester": semester, "userId": uid,
                 "createdAt": now, "updatedAt": now, "duplicatedFrom": sid}
        with WRITE_LOCK:
            all_cfgs.append(clone); save_list(cfg_path, cfg_key, all_cfgs)
            for collection in ("students", "subjects", "faculty", "rooms", "subjectOfferings", "facultyAvailability", "fixedSchedules"):
                copied = []
                for record in get_collection(uid, sid, collection):
                    item = dict(record); item.pop("id", None) if collection in {"subjectOfferings", "facultyAvailability", "fixedSchedules"} else None
                    item.pop("_id", None) if collection in {"students", "subjects", "faculty", "rooms"} else None
                    item["userId"] = uid; item["classScheduleId"] = new_sid
                    if collection in {"subjectOfferings", "facultyAvailability", "fixedSchedules"}: item["id"] = f"{collection[:3].upper()}-{uuid.uuid4().hex[:10]}"
                    elif collection != "students": item["_id"] = f"{collection[:3].upper()}-{uuid.uuid4().hex[:10]}"
                    copied.append(item)
                set_collection(uid, new_sid, collection, copied)
        return jsonify({"classSchedule": {**clone, "status": "In Progress"}}), 201

    @app.put("/api/v1/schedules/<sid>/<collection>")
    def update_config_collection(sid: str, collection: str):
        user, err = require_user()
        if err: return err
        uid = user["userId"]
        if not _owned_config(uid, sid): return jsonify({"error": "Class schedule not found."}), 404
        if collection not in COLLECTIONS: return jsonify({"error": "Unknown configuration collection."}), 404
        body = request.get_json(silent=True) or {}
        items = body.get(collection)
        if not isinstance(items, list) or any(not isinstance(x, dict) for x in items): return jsonify({"error": f"{collection} must be an array of objects."}), 400
        normalized=[]
        for raw in items:
            item=dict(raw); item.setdefault("id", f"{collection[:3].upper()}-{uuid.uuid4().hex[:10]}")
            item["userId"] = uid; item["classScheduleId"] = sid; normalized.append(item)
        if collection == "facultyAvailability":
            faculty_records = {str(x.get("facultyId")): x for x in get_collection(uid, sid, "faculty")}
            subject_codes = {str(x.get("subjectCode", "")).upper() for x in get_collection(uid, sid, "subjects")}
            for entry in normalized:
                faculty = faculty_records.get(str(entry.get("facultyId", "")))
                if not faculty:
                    return jsonify({"error": "Availability must reference a faculty member saved in this ClassScheduler."}), 400
                subject_code = str(entry.get("subjectId", "")).upper()
                if subject_code and (subject_code not in subject_codes or subject_code not in [str(x).upper() for x in faculty.get("subjectAssignments", [])]):
                    return jsonify({"error": "Availability must reference a subject assigned to the selected faculty member."}), 400
                if entry.get("day") not in DAYS:
                    return jsonify({"error": "Select a valid availability day."}), 400
                try:
                    start_min = parse_time_to_minutes(str(entry.get("startTime", "")))
                    end_min = parse_time_to_minutes(str(entry.get("endTime", "")))
                except ValueError:
                    return jsonify({"error": "Availability start and end times must be valid."}), 400
                if end_min <= start_min:
                    return jsonify({"error": "Availability end time must be later than start time."}), 400
                if str(entry.get("modality", "")).lower() not in {"onsite", "online", "hybrid"}:
                    return jsonify({"error": "Availability modality must be onsite, online, or hybrid."}), 400
        if collection == "fixedSchedules":
            # These institution-wide blocks are mandatory and cannot be removed or shifted.
            mandatory = [
                {"id": "FIX-CHAPEL", "name": "Chapel", "day": "Tuesday", "startTime": "09:00", "endTime": "10:00", "userId": uid, "classScheduleId": sid},
                {"id": "FIX-ASSEMBLY", "name": "Student Assembly", "day": "Tuesday", "startTime": "10:00", "endTime": "11:00", "userId": uid, "classScheduleId": sid},
            ]
            normalized = [x for x in normalized if x.get("id") not in {"FIX-CHAPEL", "FIX-ASSEMBLY"}] + mandatory
        with WRITE_LOCK:
            set_collection(uid, sid, collection, normalized)
            configs = get_configs(uid)
            for cfg in configs:
                if cfg.get("classScheduleId") == sid:
                    cfg["updatedAt"] = datetime.now(timezone.utc).isoformat()
            path, key = store_path("classSchedules"); all_items = load_list(path, key); by_id = {x.get("classScheduleId"): x for x in all_items}; by_id.update({x.get("classScheduleId"): x for x in configs}); save_list(path, key, list(by_id.values()))
        return jsonify({collection: normalized, "saved": True})

    @app.post("/api/v1/schedules/<sid>/generate")
    def generate_schedule(sid: str):
        user, err = require_user()
        if err: return err
        uid = user["userId"]
        meta = _owned_config(uid, sid)
        if not meta: return jsonify({"error": "Class schedule not found."}), 404
        offerings = get_collection(uid, sid, "subjectOfferings")
        availability = get_collection(uid, sid, "facultyAvailability")
        fixed = get_collection(uid, sid, "fixedSchedules")
        if not offerings: return jsonify({"error": "Add at least one subject offering before generating a timetable."}), 422
        master = {k: get_collection(uid, sid, {"subjects":"subjects", "faculty":"faculty", "rooms":"rooms", "students":"students"}[k]) for k in KINDS}
        faculty_by_id = {str(x.get("facultyId")): x for x in master["faculty"]}
        subject_by_id = {str(x.get("subjectId")): x for x in master["subjects"]}
        rooms = master["rooms"]
        errors=[]; engine_subjects=[]; engine_faculty=[]
        for o in offerings:
            sub=subject_by_id.get(str(o.get("subjectId"))); fac=faculty_by_id.get(str(o.get("facultyId")))
            if not sub: errors.append(f"Offering {o.get('id')} refers to a missing subject."); continue
            if not fac: errors.append(f"{sub.get('subjectCode','Subject')} has no valid faculty member."); continue
            assigned_codes = [str(x).upper() for x in (fac.get("subjectAssignments") or [])]
            if str(sub.get("subjectCode", "")).upper() not in assigned_codes:
                errors.append(f"{fac.get('name', fac.get('facultyId'))} is not assigned to {sub.get('subjectCode', 'this subject')}.")
            if not o.get("cohorts"): errors.append(f"{sub.get('subjectCode','Subject')} has no enrolled students.")
            if not o.get("weeklyHours"): errors.append(f"{sub.get('subjectCode','Subject')} has no weekly hours.")
            cohorts=[str(x) for x in o.get("cohorts", [])]
            valid_names = {str(st.get("name", "")) for st in master["students"]}
            missing_names = [name for name in cohorts if name not in valid_names]
            if missing_names: errors.append(f"{sub.get('subjectCode','Subject')} references students not saved in this ClassScheduler: {', '.join(missing_names)}")
            fac_name=fac.get("name") or f"{fac.get('firstName','')} {fac.get('lastName','')}".strip()
            engine_subjects.append({"subjectCode":sub.get("subjectCode", sub.get("subjectId")), "subjectName":sub.get("subjectName", ""),
                "weeklyHours":float(o.get("weeklyHours", sub.get("hours", 0))), "preferredSessions":int(o["preferredSessions"]) if o.get("preferredSessions") else None,
                "cohorts":cohorts, "faculty":{"facultyId":str(fac.get("facultyId")), "name":fac_name}, "userId":uid, "classScheduleId":sid})
        if errors: return jsonify({"error": "Configuration needs attention before generation.", "details": errors}), 422
        for fac in master["faculty"]:
            entries=[a for a in availability if str(a.get("facultyId")) == str(fac.get("facultyId"))]
            if entries:
                engine_faculty.append({"facultyId":str(fac.get("facultyId")), "name":fac.get("name") or f"{fac.get('firstName','')} {fac.get('lastName','')}".strip(),
                    "userId":uid, "classScheduleId":sid, "availability":[{"day":a.get("day"), "time":[a.get("startTime"),a.get("endTime")], "modality":a.get("modality","Onsite")} for a in entries]})
        if any(not any(str(a.get("facultyId")) == str(o.get("facultyId")) for a in availability) for o in offerings):
            return jsonify({"error": "At least one assigned faculty member has no availability entered.", "details": ["Add availability for every faculty member assigned to an offering."]}), 422
        engine_rooms=[]
        for r in rooms:
            number=str(r.get("roomId", "")).replace("ROOM-", "")
            if number:
                engine_rooms.append({"roomId":number,"roomNumber":number,"capacity":int(r.get("capacity",0) or 0),"type":r.get("roomType","Classroom"),"userId":uid,"classScheduleId":sid})
        engine_fixed=[{"subjectCode":"FIXED", "subjectName":f.get("name", "Fixed Event"), "day":f.get("day"), "time":[f.get("startTime"),f.get("endTime")], "modality":"onsite", "cohorts":[], "userId":uid,"classScheduleId":sid} for f in fixed]
        engine_temp = tempfile.TemporaryDirectory(prefix="gcc-scheduler-engine-")
        engine_dir = Path(engine_temp.name)
        try:
            _write(engine_dir/"classScheduleID.json", {"classSchedules":[{"classscheduleid":sid,"userId":uid,"operatingDays":DAYS,"dayModalities":{d:"mixed" for d in DAYS},"slotMinutes":30,"virtualChannels":[f"VROOM-{i+1:02d}" for i in range(max(1,len(engine_subjects)))]}]})
            _write(engine_dir/"subjects.json", {"subjects":engine_subjects})
            _write(engine_dir/"facultyAvailability.json", {"faculties":engine_faculty})
            _write(engine_dir/"roomAvailability.json", {"rooms":engine_rooms})
            _write(engine_dir/"fixedSchedule.json", {"fixedsched":engine_fixed})
            scoped=load_and_scope_data(engine_dir, uid, sid)
            result=optimize_schedule(scoped, time_limit_seconds=float(app.config["SOLVER_TIME_LIMIT"]))
            run_id=uuid.uuid4().hex[:12]
            serialized={day:[asdict(x) for x in sessions] for day, sessions in result.scheduleByDay.items()}
            final_status=result.diagnostics.get("finalStatus", "NO_VALID_SCHEDULE")
            if final_status != "SCHEDULED" or not result.validation.get("valid"):
                return jsonify({"error":"No valid timetable could be generated under the current constraints.", "finalStatus":final_status,"validation":result.validation,"diagnostics":result.diagnostics}),422
            run={"runId":run_id,"generatedAt":datetime.now(timezone.utc).isoformat(),"finalStatus":final_status,"solverStatus":result.solverStatus,"schedule":serialized,"validation":result.validation,"diagnostics":result.diagnostics}
            run["userId"] = uid; run["classScheduleId"] = sid
            with WRITE_LOCK:
                path, key = store_path("generatedSchedules"); runs = load_list(path, key); runs.append(run); save_list(path, key, runs)
            return jsonify(run),200
        except ScheduleAPIError as exc:
            return jsonify({"error":exc.message,"details":exc.details}),exc.status_code
        except Exception as exc:
            app.logger.exception("Schedule generation failed")
            return jsonify({"error":f"Scheduling failed: {exc}"}),500
        finally:
            engine_temp.cleanup()

    @app.get("/api/v1/generated")
    def generated_list():
        user, err=require_user()
        if err:return err
        uid=user["userId"]; result=[]
        for cfg in get_configs(uid):
            for run in get_collection(uid, cfg["classScheduleId"], "generatedSchedules"):
                result.append({"classScheduleId":cfg["classScheduleId"],"academicYear":cfg["academicYear"],"semester":cfg["semester"],"runId":run["runId"],"generatedAt":run["generatedAt"],"finalStatus":run["finalStatus"]})
        return jsonify({"generatedSchedules":result})

    @app.get("/api/v1/generated/<sid>/<run_id>")
    def generated_detail(sid: str, run_id: str):
        user,err=require_user()
        if err:return err
        uid=user["userId"]
        if not _owned_config(uid,sid):return jsonify({"error":"Class schedule not found."}),404
        runs=get_collection(uid,sid,"generatedSchedules")
        run=next((r for r in runs if r.get("runId")==run_id),None)
        if not run:return jsonify({"error":"Generated timetable not found."}),404
        return jsonify(run)

    @app.delete("/api/v1/generated/<sid>/<run_id>")
    def delete_generated(sid: str, run_id: str):
        user,err=require_user()
        if err:return err
        uid=user["userId"]
        if not _owned_config(uid,sid):return jsonify({"error":"Class schedule not found."}),404
        p, key = store_path("generatedSchedules"); all_runs = load_list(p, key); runs = get_collection(uid,sid,"generatedSchedules")
        new=[r for r in runs if r.get("runId")!=run_id]
        if len(new)==len(runs):return jsonify({"error":"Generated timetable not found."}),404
        save_list(p,key,[x for x in all_runs if not (x.get("userId")==uid and x.get("classScheduleId")==sid and x.get("runId")==run_id)])
        return jsonify({"ok":True})

    @app.delete("/api/v1/schedules/<sid>")
    def delete_config(sid: str):
        user,err=require_user()
        if err:return err
        uid=user["userId"]; items=get_configs(uid)
        if not any(x.get("classScheduleId")==sid for x in items):return jsonify({"error":"Class schedule not found."}),404
        with WRITE_LOCK:
            path, key = store_path("classSchedules"); all_items = load_list(path, key); save_list(path, key, [x for x in all_items if not (x.get("userId")==uid and x.get("classScheduleId")==sid)])
            for collection in ("students", "subjects", "faculty", "rooms", "subjectOfferings", "facultyAvailability", "fixedSchedules", "generatedSchedules"):
                set_collection(uid, sid, collection, [])
        return jsonify({"ok":True})

    @app.get("/api/v1/generated/<sid>/<run_id>/export/<fmt>")
    def export_generated(sid: str, run_id: str, fmt: str):
        user,err=require_user()
        if err:return err
        uid=user["userId"]
        if not _owned_config(uid,sid):return jsonify({"error":"Class schedule not found."}),404
        run=next((r for r in get_collection(uid,sid,"generatedSchedules") if r.get("runId")==run_id),None)
        if not run:return jsonify({"error":"Generated timetable not found."}),404
        sessions=[]
        for day,items in run.get("schedule",{}).items():
            for item in items:sessions.append({"day":day,**item})
        sessions.sort(key=lambda x:(DAYS.index(x["day"]) if x["day"] in DAYS else 9,x.get("startMinutes",0)))
        headers=["Day","Start Time","End Time","Subject Code","Subject Name","Faculty","Modality","Room / Channel","Students"]
        rows=[[x.get("day"),x.get("startTime"),x.get("endTime"),x.get("subjectCode"),x.get("subjectName"),x.get("facultyName"),x.get("modality"),x.get("resourceLabel"),", ".join(x.get("cohorts",[]))] for x in sessions]
        filename=f"{sid}_{run_id}.{fmt}"
        if fmt=="csv":
            stream=io.StringIO(); writer=csv.writer(stream);writer.writerow(headers);writer.writerows(rows)
            return send_file(io.BytesIO(stream.getvalue().encode("utf-8-sig")),mimetype="text/csv",as_attachment=True,download_name=filename)
        if fmt=="xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill, Alignment
            wb=Workbook(); ws=wb.active;ws.title="Timetable";ws.append(headers)
            for row in rows:ws.append(row)
            for cell in ws[1]:cell.font=Font(bold=True,color="FFFFFF");cell.fill=PatternFill("solid",fgColor="24364B")
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width=min(42,max(14,max(len(str(c.value or "")) for c in col)+2))
            out=io.BytesIO();wb.save(out);out.seek(0)
            return send_file(out,mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",as_attachment=True,download_name=filename)
        if fmt=="pdf":
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import landscape, A4
            from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            out=io.BytesIO();doc=SimpleDocTemplate(out,pagesize=landscape(A4),rightMargin=22,leftMargin=22,topMargin=24,bottomMargin=24)
            styles=getSampleStyleSheet(); story=[Paragraph(f"Class Timetable — {sid}",styles["Title"]),Paragraph(f"Generated: {run.get('generatedAt','')}",styles["Normal"]),Spacer(1,12)]
            table=Table([headers]+rows,repeatRows=1)
            table.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#24364B")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("FONTSIZE",(0,0),(-1,-1),7),("GRID",(0,0),(-1,-1),0.35,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F2F5F8")])]))
            story.append(table);doc.build(story);out.seek(0)
            return send_file(out,mimetype="application/pdf",as_attachment=True,download_name=filename)
        return jsonify({"error":"Format must be pdf, xlsx, or csv."}),400

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)
