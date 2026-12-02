from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import threading
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from werkzeug.security import check_password_hash, generate_password_hash

from loader import ScheduleAPIError, load_and_scope_records, parse_time_range
from scheduler_engine import optimize_schedule

WRITE_LOCK = threading.RLock()
SESSIONS: dict[str, tuple[str, float]] = {}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

# Keep the filenames already present in this project. Each filename has one
# canonical collection and there are no secondary/master JSON databases.
FILES = {
    "users": ("users.json", "users"),
    "classSchedules": ("class_schedules.json", "classSchedules"),
    "students": ("students.json", "students"),
    "subjects": ("subjects.json", "subjects"),
    "faculty": ("faculty_availability.json", "faculty"),
    "rooms": ("rooms.json", "rooms"),
    "fixedsched": ("fixed_schedules.json", "fixedsched"),
    "generatedSchedules": ("generated_schedules.json", "generatedSchedules"),
}
DEFAULT_DATABASE = {
    "users.json": {"users": []},
    "class_schedules.json": {"classSchedules": []},
    "students.json": {"students": []},
    "subjects.json": {"subjects": []},
    "faculty_availability.json": {"faculty": []},
    "rooms.json": {"rooms": []},
    "fixed_schedules.json": {"fixedsched": []},
    "generated_schedules.json": {"generatedSchedules": []},
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as fh:
            value = json.load(fh)
        if not isinstance(value, dict):
            raise ValueError(f"{path.name} must contain a JSON object at its root.")
        return value
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(f"Could not read {path.name}: {exc}") from exc


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with WRITE_LOCK:
        with tmp.open("w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)


def _list(store: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = store.get(key, [])
    return value if isinstance(value, list) else []


def _student_display_name(record: dict[str, Any]) -> str:
    """Return the legacy student's full name in the required surname-first form."""
    direct = str(record.get("name") or record.get("fullName") or record.get("studentName") or "").strip()
    if direct:
        return direct
    first = str(record.get("firstName") or "").strip()
    middle = str(record.get("middleInitial") or record.get("middleName") or "").strip()
    last = str(record.get("lastName") or "").strip()
    given = " ".join(part for part in (first, middle) if part)
    if last and given:
        return f"{last}, {given}"
    return direct


def _to_engine_time(raw: Any) -> list[str]:
    """Convert legacy time data to an array of engine time-range strings."""
    if isinstance(raw, list):
        values = [str(x).strip() for x in raw if str(x).strip()]
        if len(values) == 2 and all("-" not in value for value in values):
            return [f"{values[0]}-{values[1]}"]
        return values
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    return []


def _migrate_existing_json(data_dir: Path) -> None:
    """Normalize the previous version's duplicate roots in-place, without new files."""
    # ClassScheduler metadata is stored with the exact lowercase ID property.
    meta_path = data_dir / "class_schedules.json"
    meta_store = _read(meta_path, {"classSchedules": []})
    metadata = []
    seen_meta: set[tuple[str, str]] = set()
    for old in _list(meta_store, "classSchedules"):
        sid = str(old.get("classscheduleid") or old.get("classScheduleId") or "").strip()
        uid = str(old.get("userId") or (old.get("user") or {}).get("userId") or "").strip()
        if not sid or not uid or (uid, sid) in seen_meta:
            continue
        seen_meta.add((uid, sid))
        metadata.append({
            "classscheduleid": sid,
            "userId": uid,
            "timestamp": str(old.get("timestamp") or old.get("createdAt") or old.get("updatedAt") or _now()),
        })
    _write(meta_path, {"classSchedules": metadata})

    # Students: full name is the only student identifier in the agreed schema.
    students_path = data_dir / "students.json"
    students_store = _read(students_path, {"students": []})
    students = []
    seen_students: set[tuple[str, str, str]] = set()
    global_students: dict[str, str] = {}
    for old in _list(students_store, "students"):
        name = _student_display_name(old)
        student_id = str(old.get("studentId") or old.get("id") or "").strip()
        if student_id and name:
            global_students[student_id] = name
        uid = str(old.get("userId") or "").strip()
        sid = str(old.get("classScheduleId") or "").strip()
        if not name or not uid or not sid or (uid, sid, name.casefold()) in seen_students:
            continue
        seen_students.add((uid, sid, name.casefold()))
        students.append({"name": name, "userId": uid, "classScheduleId": sid})

    # Subjects and old subjectOfferings are consolidated into one subjects array.
    subjects_path = data_dir / "subjects.json"
    subjects_store = _read(subjects_path, {"subjects": []})
    faculty_store_for_names = _read(data_dir / "faculty_availability.json", {"faculty": []})
    legacy_faculty_names = {
        (str(row.get("userId") or "").strip(), str(row.get("classScheduleId") or "").strip(),
         str(row.get("facultyId") or "").strip()): str(row.get("name") or "").strip()
        for row in (_list(faculty_store_for_names, "faculty") or _list(faculty_store_for_names, "faculties"))
    }
    subjects: list[dict[str, Any]] = []
    subject_index: dict[tuple[str, str, str], int] = {}
    for old in _list(subjects_store, "subjects"):
        code = str(old.get("subjectCode") or old.get("subjectId") or "").strip().upper()
        name = str(old.get("subjectName") or "").strip()
        uid = str(old.get("userId") or "").strip()
        sid = str(old.get("classScheduleId") or "").strip()
        if not code or not name or not uid or not sid:
            continue
        item = {
            "subjectCode": code,
            "subjectName": name,
            "weeklyHours": old.get("weeklyHours", 0) or 0,
            "preferredSessions": old.get("preferredSessions"),
            "userId": uid,
            "classScheduleId": sid,
            "cohorts": list(old.get("cohorts") or []),
            "faculty": dict(old.get("faculty") or {"facultyId": "", "name": ""}),
        }
        subject_index[(uid, sid, code)] = len(subjects)
        subjects.append(item)
    for offering in _list(subjects_store, "subjectOfferings"):
        uid = str(offering.get("userId") or "").strip()
        sid = str(offering.get("classScheduleId") or "").strip()
        code = str(offering.get("subjectCode") or offering.get("subjectId") or "").strip().upper()
        index = subject_index.get((uid, sid, code))
        if index is None:
            continue
        subject = subjects[index]
        subject["weeklyHours"] = offering.get("weeklyHours", subject.get("weeklyHours", 0)) or 0
        subject["preferredSessions"] = offering.get("preferredSessions")
        cohort_names = list(offering.get("cohorts") or [])
        if not cohort_names:
            for student_id in offering.get("studentIds") or []:
                student_name = global_students.get(str(student_id))
                if not student_name:
                    continue
                cohort_names.append(student_name)
                scoped_key = (uid, sid, student_name.casefold())
                if uid and sid and scoped_key not in seen_students:
                    seen_students.add(scoped_key)
                    students.append({"name": student_name, "userId": uid, "classScheduleId": sid})
        subject["cohorts"] = list(dict.fromkeys(str(name).strip() for name in cohort_names if str(name).strip()))
        faculty_id = str(offering.get("facultyId") or "")
        subject["faculty"] = {
            "facultyId": faculty_id,
            "name": str(offering.get("facultyName") or legacy_faculty_names.get((uid, sid, faculty_id), "")),
        }
    _write(subjects_path, {"subjects": subjects})
    _write(students_path, {"students": students})

    # Faculty and old flat facultyAvailability entries become faculty[].availability.
    faculty_path = data_dir / "faculty_availability.json"
    faculty_store = _read(faculty_path, {"faculty": []})
    faculty: list[dict[str, Any]] = []
    faculty_index: dict[tuple[str, str, str], int] = {}
    raw_faculty = _list(faculty_store, "faculty") or _list(faculty_store, "faculties")
    for old in raw_faculty:
        fid = str(old.get("facultyId") or "").strip()
        name = str(old.get("name") or "").strip()
        uid = str(old.get("userId") or "").strip()
        sid = str(old.get("classScheduleId") or "").strip()
        if not fid or not name or not uid or not sid:
            continue
        item = {"facultyId": fid, "name": name, "userId": uid, "classScheduleId": sid,
                "availability": list(old.get("availability") or [])}
        faculty_index[(uid, sid, fid)] = len(faculty)
        faculty.append(item)
    for old in _list(faculty_store, "facultyAvailability"):
        uid = str(old.get("userId") or "").strip()
        sid = str(old.get("classScheduleId") or "").strip()
        fid = str(old.get("facultyId") or "").strip()
        index = faculty_index.get((uid, sid, fid))
        if index is None:
            continue
        if old.get("day"):
            start, end = old.get("startTime"), old.get("endTime")
            raw_time = [f"{start}-{end}"] if start and end else _to_engine_time(old.get("time"))
            faculty[index]["availability"].append({
                "day": old.get("day"), "time": raw_time,
                "modality": old.get("modality") or "Onsite",
            })
    # Remove UI-only/legacy fields from the faculty records.
    for item in faculty:
        item["availability"] = [
            {"day": av.get("day", ""), "time": _to_engine_time(av.get("time")), "modality": av.get("modality") or "Onsite"}
            for av in item.get("availability", []) if isinstance(av, dict)
        ]
    _write(faculty_path, {"faculty": faculty})

    # Rooms are already canonical in intent; normalize field names to engine schema.
    rooms_path = data_dir / "rooms.json"
    rooms_store = _read(rooms_path, {"rooms": []})
    rooms = []
    for old in _list(rooms_store, "rooms"):
        uid = str(old.get("userId") or "").strip()
        sid = str(old.get("classScheduleId") or "").strip()
        room_id = str(old.get("roomId") or "").strip()
        number = str(old.get("roomNumber") or old.get("roomName") or "").replace("Room ", "").strip()
        if not uid or not sid or not room_id or not number:
            continue
        rooms.append({"roomId": room_id, "roomNumber": number,
                      "capacity": int(old.get("capacity") or 0), "type": old.get("type") or old.get("roomType") or "Lecture Room",
                      "userId": uid, "classScheduleId": sid})
    _write(rooms_path, {"rooms": rooms})

    # Fixed schedules use the single fixedsched root and engine's `time` field.
    fixed_path = data_dir / "fixed_schedules.json"
    fixed_store = _read(fixed_path, {"fixedsched": []})
    fixed_records = []
    raw_fixed = _list(fixed_store, "fixedsched") or _list(fixed_store, "fixedSchedules")
    for old in raw_fixed:
        uid = str(old.get("userId") or "").strip()
        sid = str(old.get("classScheduleId") or "").strip()
        name = str(old.get("subjectName") or old.get("name") or "").strip()
        day = str(old.get("day") or "").strip()
        raw_time = old.get("time")
        if isinstance(raw_time, list) and len(raw_time) == 2:
            raw_time = f"{raw_time[0]}-{raw_time[1]}"
        if not raw_time and old.get("startTime") and old.get("endTime"):
            raw_time = f"{old['startTime']}-{old['endTime']}"
        if not uid or not sid or not name or not day or not raw_time:
            continue
        fixed_records.append({"subjectName": name, "day": day, "time": raw_time,
                              "roomNumber": str(old.get("roomNumber") or ""),
                              "classScheduleId": sid, "userId": uid})
    _write(fixed_path, {"fixedsched": fixed_records})

    # Generated timetables retain the engine's existing root collection.
    generated_path = data_dir / "generated_schedules.json"
    generated_store = _read(generated_path, {"generatedSchedules": []})
    _write(generated_path, {"generatedSchedules": _list(generated_store, "generatedSchedules")})


def _period_from_id(schedule_id: str) -> tuple[str, str]:
    match = re.match(r"^(1S|2S|SUM)(\d{2})-(\d{2})(?:-\d+)?$", schedule_id)
    if not match:
        return "", ""
    prefix, first, second = match.groups()
    semester = {"1S": "1st Semester", "2S": "2nd Semester", "SUM": "Summer"}[prefix]
    century = "20" if int(first) < 80 else "19"
    return f"{century}{first}-{century}{second}", semester


def _present_schedule(record: dict[str, Any]) -> dict[str, Any]:
    sid = str(record.get("classscheduleid") or record.get("classScheduleId") or "")
    year, semester = _period_from_id(sid)
    return {"classScheduleId": sid, "academicYear": year, "semester": semester,
            "timestamp": record.get("timestamp", "")}


def _add_scope(record: dict[str, Any], uid: str, sid: str) -> dict[str, Any]:
    item = dict(record)
    item["userId"] = uid
    item["classScheduleId"] = sid
    return item


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)

    allowed_origins = [
        origin.strip()
        for origin in os.environ.get(
            "ALLOWED_ORIGINS",
            "https://gcc-college-class-scheduler.vercel.app"
        ).split(",")
        if origin.strip()
    ]

    CORS(
        app,
        resources={r"/api/*": {"origins": allowed_origins}},
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    )
    base = Path(os.environ.get("SCHEDULER_BASE_DIR", Path(__file__).resolve().parent))
    app.config.update({
        "DATA_DIR": Path(os.environ.get("SCHEDULER_DATA_DIR", base / "data")),
        "SOLVER_TIME_LIMIT": float(os.environ.get("SCHEDULER_TIME_LIMIT", "35.0")),
        "SESSION_TTL": 60 * 60 * 12,
    })
    if config_overrides:
        app.config.update(config_overrides)
    data_dir: Path = Path(app.config["DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)

    for filename, defaults in DEFAULT_DATABASE.items():
        path = data_dir / filename
        if not path.exists():
            _write(path, defaults)
        else:
            current = _read(path, {})
            for key, value in defaults.items():
                if not isinstance(current.get(key), list):
                    current[key] = value
            _write(path, current)
    _migrate_existing_json(data_dir)

    def store_path(collection: str) -> tuple[Path, str]:
        filename, key = FILES[collection]
        return data_dir / filename, key

    def load_collection(collection: str) -> list[dict[str, Any]]:
        path, key = store_path(collection)
        return _list(_read(path, {key: []}), key)

    def write_collection(collection: str, records: list[dict[str, Any]]) -> None:
        path, key = store_path(collection)
        with WRITE_LOCK:
            current = _read(path, {key: []})
            current[key] = records
            _write(path, current)

    def scoped_records(uid: str, sid: str, collection: str) -> list[dict[str, Any]]:
        return [r for r in load_collection(collection)
                if r.get("userId") == uid and r.get("classScheduleId") == sid]

    def replace_scoped(uid: str, sid: str, collection: str, items: list[dict[str, Any]]) -> None:
        with WRITE_LOCK:
            current = load_collection(collection)
            kept = [r for r in current if not (r.get("userId") == uid and r.get("classScheduleId") == sid)]
            kept.extend(_add_scope(r, uid, sid) for r in items)
            write_collection(collection, kept)

    def get_configs(uid: str) -> list[dict[str, Any]]:
        return [r for r in load_collection("classSchedules") if r.get("userId") == uid]

    def owned_config(uid: str, sid: str) -> dict[str, Any] | None:
        return next((r for r in get_configs(uid) if r.get("classscheduleid") == sid), None)

    def config_is_ready(uid: str, sid: str) -> bool:
        subjects = scoped_records(uid, sid, "subjects")
        faculty = {r.get("facultyId"): r for r in scoped_records(uid, sid, "faculty")}
        if not subjects:
            return False
        for subject in subjects:
            assignment = subject.get("faculty") or {}
            assigned = faculty.get(assignment.get("facultyId"))
            if (float(subject.get("weeklyHours") or 0) <= 0 or not subject.get("cohorts")
                    or not assigned or not assigned.get("availability")):
                return False
        return True

    def current_user() -> dict[str, Any] | None:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        session = SESSIONS.get(token)
        if not session or session[1] < time.time():
            SESSIONS.pop(token, None)
            return None
        users = load_collection("users")
        return next((u for u in users if u.get("userId") == session[0]), None)

    def require_user():
        user = current_user()
        if not user:
            return None, (jsonify({"error": "Authentication required. Please sign in again."}), 401)
        return user, None

    def need_owned_schedule(uid: str):
        sid = str(request.args.get("classScheduleId", "")).strip()
        if not sid or not owned_config(uid, sid):
            return "", (jsonify({"error": "Select a valid ClassScheduler first."}), 400)
        return sid, None

    def generate_id(year: str, semester: str) -> str | None:
        match = re.fullmatch(r"(\d{4})-(\d{4})", year)
        prefix = {"1st Semester": "1S", "2nd Semester": "2S", "Summer": "SUM"}.get(semester)
        if not match or not prefix:
            return None
        return f"{prefix}{match.group(1)[-2:]}-{match.group(2)[-2:]}"

    def unique_schedule_id(base_id: str) -> str:
        used = {str(r.get("classscheduleid") or "") for r in load_collection("classSchedules")}
        sid, suffix = base_id, 2
        while sid in used:
            sid = f"{base_id}-{suffix}"
            suffix += 1
        return sid

    @app.get("/api/v1/health")
    def health():
        return jsonify({"ok": True, "service": "GCC College Class Scheduler API"})

    @app.get("/api/v1/auth/me")
    def auth_me():
        user, err = require_user()
        if err:
            return err
        return jsonify({"user": {"userId": user["userId"], "email": user.get("email", ""),
                                  "username": user.get("username", ""), "displayName": user.get("displayName", "")}})

    @app.post("/api/v1/auth/login")
    def login():
        body = request.get_json(silent=True) or {}
        identity = str(body.get("username", body.get("email", ""))).strip().lower()
        password = str(body.get("password", ""))
        users = load_collection("users")
        user = next((u for u in users if identity in {str(u.get("email", "")).lower(),
                                                       str(u.get("username", "")).lower()}), None)
        if not user or not check_password_hash(user.get("passwordHash", ""), password):
            return jsonify({"error": "Invalid username/email or password."}), 401
        token = secrets.token_urlsafe(36)
        SESSIONS[token] = (user["userId"], time.time() + app.config["SESSION_TTL"])
        return jsonify({"token": token, "user": {"userId": user["userId"], "email": user.get("email", ""),
                                                   "displayName": user.get("displayName", "")}})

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
            users = load_collection("users")
            if any(str(u.get("email", "")).lower() == email or str(u.get("username", "")).lower() == username for u in users):
                return jsonify({"error": "That email or username is already registered."}), 409
            existing_ids = {str(u.get("userId", "")) for u in users}
            user_id = "USR" + secrets.token_hex(4).upper()
            while user_id in existing_ids:
                user_id = "USR" + secrets.token_hex(4).upper()
            user = {"userId": user_id, "email": email, "username": username,
                    "passwordHash": generate_password_hash(password), "displayName": display_name,
                    "createdAt": _now()}
            users.append(user)
            write_collection("users", users)
        token = secrets.token_urlsafe(36)
        SESSIONS[token] = (user["userId"], time.time() + app.config["SESSION_TTL"])
        return jsonify({"token": token, "user": {"userId": user["userId"], "email": email,
                                                    "username": username, "displayName": display_name}}), 201

    @app.post("/api/v1/auth/logout")
    def logout():
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        SESSIONS.pop(token, None)
        return jsonify({"ok": True})

    @app.route("/api/v1/scheduler-data/<kind>", methods=["GET", "POST"])
    def scheduler_data_collection(kind: str):
        if kind not in {"students", "subjects", "faculty", "rooms"}:
            return jsonify({"error": "Unknown Scheduler Data collection."}), 404
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        sid, sid_error = need_owned_schedule(uid)
        if sid_error:
            return sid_error
        if request.method == "GET":
            return jsonify({kind: scoped_records(uid, sid, kind)})

        body = request.get_json(silent=True) or {}
        raw = body.get("record")
        if not isinstance(raw, dict):
            return jsonify({"error": "record must be an object."}), 400
        record: dict[str, Any]
        if kind == "students":
            name = str(raw.get("name", "")).strip()
            if not name:
                return jsonify({"error": "Full name is required."}), 400
            record = {"name": name}
            unique_field = "name"
        elif kind == "subjects":
            code = str(raw.get("subjectCode", "")).strip().upper()
            name = str(raw.get("subjectName", "")).strip()
            if not code or not name:
                return jsonify({"error": "Subject code and subject name are required."}), 400
            record = {"subjectCode": code, "subjectName": name, "weeklyHours": 0,
                      "preferredSessions": None, "userId": uid, "classScheduleId": sid,
                      "cohorts": [], "faculty": {"facultyId": "", "name": ""}}
            unique_field = "subjectCode"
        elif kind == "faculty":
            fid = str(raw.get("facultyId", "")).strip()
            name = str(raw.get("name", "")).strip()
            if not fid or not name:
                return jsonify({"error": "Faculty ID and full name are required."}), 400
            record = {"facultyId": fid, "name": name, "userId": uid,
                      "classScheduleId": sid, "availability": []}
            unique_field = "facultyId"
        else:
            room_id = str(raw.get("roomId", "")).strip()
            number = str(raw.get("roomNumber", "")).strip()
            try:
                capacity = int(raw.get("capacity", 0))
            except (TypeError, ValueError):
                capacity = 0
            room_type = str(raw.get("type", "")).strip()
            if not room_id or not number or capacity <= 0 or not room_type:
                return jsonify({"error": "Room ID, room number, positive capacity, and room type are required."}), 400
            record = {"roomId": room_id, "roomNumber": number, "capacity": capacity,
                      "type": room_type, "userId": uid, "classScheduleId": sid}
            unique_field = "roomId"

        # Read, validate, and replace under one lock so concurrent requests
        # cannot both pass a uniqueness check and overwrite each other.
        with WRITE_LOCK:
            records = scoped_records(uid, sid, kind)
            value = str(record[unique_field]).casefold()
            if any(str(r.get(unique_field, "")).casefold() == value for r in records):
                return jsonify({"error": f"{unique_field} already exists in this ClassScheduler."}), 409
            if kind == "rooms" and any(str(r.get("roomNumber", "")).casefold() == record["roomNumber"].casefold() for r in records):
                return jsonify({"error": "roomNumber already exists in this ClassScheduler."}), 409
            replace_scoped(uid, sid, kind, [*records, record])
        return jsonify({"record": _add_scope(record, uid, sid)}), 201

    @app.route("/api/v1/scheduler-data/<kind>/<record_id>", methods=["PUT", "DELETE"])
    def scheduler_data_record(kind: str, record_id: str):
        if kind not in {"students", "subjects", "faculty", "rooms"}:
            return jsonify({"error": "Unknown Scheduler Data collection."}), 404
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        sid, sid_error = need_owned_schedule(uid)
        if sid_error:
            return sid_error
        with WRITE_LOCK:
            key = {"students": "name", "subjects": "subjectCode", "faculty": "facultyId", "rooms": "roomId"}[kind]
            records = scoped_records(uid, sid, kind)
            found = next((r for r in records if str(r.get(key, "")) == record_id), None)
            if not found:
                return jsonify({"error": "Record not found."}), 404

            if request.method == "DELETE":
                records = [r for r in records if str(r.get(key, "")) != record_id]
                replace_scoped(uid, sid, kind, records)
                if kind == "students":
                    all_subjects = scoped_records(uid, sid, "subjects")
                    for subject in all_subjects:
                        subject["cohorts"] = [n for n in subject.get("cohorts", []) if n != found["name"]]
                    replace_scoped(uid, sid, "subjects", all_subjects)
                elif kind == "faculty":
                    all_subjects = scoped_records(uid, sid, "subjects")
                    for subject in all_subjects:
                        if (subject.get("faculty") or {}).get("facultyId") == found.get("facultyId"):
                            subject["faculty"] = {"facultyId": "", "name": ""}
                    replace_scoped(uid, sid, "subjects", all_subjects)
                return jsonify({"ok": True})

            body = request.get_json(silent=True) or {}
            payload = body.get("record")
            if not isinstance(payload, dict):
                return jsonify({"error": "record must be an object."}), 400
            updated = dict(found)
            if kind == "students":
                new_name = str(payload.get("name", "")).strip()
                if not new_name:
                    return jsonify({"error": "Full name is required."}), 400
                updated = {"name": new_name, "userId": uid, "classScheduleId": sid}
            elif kind == "subjects":
                code = str(payload.get("subjectCode", found["subjectCode"])).strip().upper()
                name = str(payload.get("subjectName", found["subjectName"])).strip()
                if not code or not name:
                    return jsonify({"error": "Subject code and subject name are required."}), 400
                updated.update({"subjectCode": code, "subjectName": name})
                if "weeklyHours" in payload:
                    try:
                        hours = float(payload["weeklyHours"])
                    except (TypeError, ValueError):
                        return jsonify({"error": "weeklyHours must be a number."}), 400
                    if hours < 0 or hours > 60:
                        return jsonify({"error": "weeklyHours must be between 0 and 60."}), 400
                    updated["weeklyHours"] = hours
                if "preferredSessions" in payload:
                    raw_sessions = payload["preferredSessions"]
                    if raw_sessions in (None, ""):
                        updated["preferredSessions"] = None
                    else:
                        try:
                            sessions = int(raw_sessions)
                        except (TypeError, ValueError):
                            return jsonify({"error": "preferredSessions must be null or an integer from 1 to 3."}), 400
                        if sessions not in (1, 2, 3):
                            return jsonify({"error": "preferredSessions must be null or an integer from 1 to 3."}), 400
                        updated["preferredSessions"] = sessions
                if "cohorts" in payload:
                    cohorts = payload["cohorts"]
                    if not isinstance(cohorts, list) or any(not isinstance(name, str) or not name.strip() for name in cohorts):
                        return jsonify({"error": "cohorts must be an array of full student names."}), 400
                    cohorts = list(dict.fromkeys(name.strip() for name in cohorts))
                    saved_students = {r.get("name") for r in scoped_records(uid, sid, "students")}
                    unknown = [name for name in cohorts if name not in saved_students]
                    if unknown:
                        return jsonify({"error": f"Unknown student name(s): {', '.join(unknown)}"}), 400
                    updated["cohorts"] = cohorts
                if "faculty" in payload:
                    assignment = payload["faculty"]
                    if not isinstance(assignment, dict):
                        return jsonify({"error": "faculty must contain a facultyId and name."}), 400
                    faculty_id = str(assignment.get("facultyId", "")).strip()
                    if not faculty_id:
                        updated["faculty"] = {"facultyId": "", "name": ""}
                    else:
                        selected_faculty = next((r for r in scoped_records(uid, sid, "faculty") if r.get("facultyId") == faculty_id), None)
                        if not selected_faculty:
                            return jsonify({"error": "Assigned faculty must exist in this ClassScheduler."}), 400
                        updated["faculty"] = {"facultyId": faculty_id, "name": selected_faculty["name"]}
            elif kind == "faculty":
                fid = str(payload.get("facultyId", found["facultyId"])).strip()
                name = str(payload.get("name", found["name"])).strip()
                if not fid or not name:
                    return jsonify({"error": "Faculty ID and full name are required."}), 400
                updated.update({"facultyId": fid, "name": name})
                if "availability" in payload:
                    availability = payload["availability"]
                    if not isinstance(availability, list):
                        return jsonify({"error": "availability must be an array."}), 400
                    normalized_availability = []
                    for entry in availability:
                        if not isinstance(entry, dict):
                            return jsonify({"error": "Each availability entry must be an object."}), 400
                        day = str(entry.get("day", "")).strip()
                        times = entry.get("time")
                        modality = str(entry.get("modality", "")).strip().lower()
                        if day not in DAYS or not isinstance(times, list) or not times or modality not in {"onsite", "online", "hybrid"}:
                            return jsonify({"error": "Availability requires a valid day, a time array, and Onsite, Online, or Hybrid modality."}), 400
                        try:
                            for time_range in times:
                                if not isinstance(time_range, str):
                                    raise ValueError("Each time range must be a string.")
                                start_minute, end_minute = parse_time_range(time_range)
                                # Mirror scheduler_engine.py exactly: onsite Mon-Fri 07:00-18:00;
                                # online Mon-Sat 07:00-21:00; hybrid uses weekday combined window.
                                if modality == "onsite":
                                    allowed_days, lower, upper = set(DAYS[:5]), 7 * 60, 18 * 60
                                elif modality == "online":
                                    allowed_days, lower, upper = set(DAYS), 7 * 60, 21 * 60
                                else:  # Hybrid is weekday-only in the engine and uses the combined window.
                                    allowed_days, lower, upper = set(DAYS[:5]), 7 * 60, 21 * 60
                                if day not in allowed_days:
                                    allowed = "Monday–Saturday" if modality == "online" else "Monday–Friday"
                                    return jsonify({"error": f"{modality.title()} availability is not allowed on {day}. Allowed days: {allowed}."}), 400
                                if start_minute < lower or end_minute > upper:
                                    return jsonify({"error": f"{modality.title()} availability must be within {lower // 60:02d}:00–{upper // 60:02d}:00. Invalid range: {time_range}."}), 400
                        except ValueError as exc:
                            return jsonify({"error": f"Invalid faculty availability time: {exc}"}), 400
                        normalized_availability.append({"day": day, "time": [str(t).strip() for t in times],
                                                        "modality": modality.title()})
                    updated["availability"] = normalized_availability
            else:
                room_id = str(payload.get("roomId", found["roomId"])).strip()
                number = str(payload.get("roomNumber", found["roomNumber"])).strip()
                room_type = str(payload.get("type", found["type"])).strip()
                try:
                    capacity = int(payload.get("capacity", found["capacity"]))
                except (TypeError, ValueError):
                    capacity = 0
                if not room_id or not number or capacity <= 0 or not room_type:
                    return jsonify({"error": "Room ID, room number, positive capacity, and room type are required."}), 400
                updated.update({"roomId": room_id, "roomNumber": number, "capacity": capacity, "type": room_type})
            updated["userId"] = uid
            updated["classScheduleId"] = sid

            new_key_value = str(updated.get(key, ""))
            if any(str(r.get(key, "")).casefold() == new_key_value.casefold() and r.get(key) != found.get(key) for r in records):
                return jsonify({"error": f"{key} already exists in this ClassScheduler."}), 409
            if kind == "rooms" and any(str(r.get("roomNumber", "")).casefold() == updated["roomNumber"].casefold() and r is not found for r in records):
                return jsonify({"error": "roomNumber already exists in this ClassScheduler."}), 409
            records = [updated if r is found else r for r in records]
            replace_scoped(uid, sid, kind, records)

            if kind == "students" and updated["name"] != found["name"]:
                all_subjects = scoped_records(uid, sid, "subjects")
                for subject in all_subjects:
                    subject["cohorts"] = [updated["name"] if n == found["name"] else n for n in subject.get("cohorts", [])]
                replace_scoped(uid, sid, "subjects", all_subjects)
            if kind == "faculty" and (updated["facultyId"] != found["facultyId"] or updated["name"] != found["name"]):
                all_subjects = scoped_records(uid, sid, "subjects")
                for subject in all_subjects:
                    assignment = subject.get("faculty") or {}
                    if assignment.get("facultyId") == found["facultyId"]:
                        subject["faculty"] = {"facultyId": updated["facultyId"], "name": updated["name"]}
                replace_scoped(uid, sid, "subjects", all_subjects)
            return jsonify({"record": updated})

    @app.route("/api/v1/schedules", methods=["GET", "POST"])
    def schedules():
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        if request.method == "GET":
            response = []
            for raw in get_configs(uid):
                item = _present_schedule(raw)
                generated = [r for r in scoped_records(uid, item["classScheduleId"], "generatedSchedules")]
                item["status"] = "Generated" if generated else ("Ready to Generate" if config_is_ready(uid, item["classScheduleId"]) else "In Progress")
                response.append(item)
            response.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
            return jsonify({"classSchedules": response})

        body = request.get_json(silent=True) or {}
        year = str(body.get("academicYear", "")).strip()
        semester = str(body.get("semester", "")).strip()
        base_id = generate_id(year, semester)
        if not base_id:
            return jsonify({"error": "Enter an academic year in YYYY-YYYY format and select a valid semester."}), 400
        with WRITE_LOCK:
            sid = unique_schedule_id(base_id)
            timestamp = _now()
            record = {"classscheduleid": sid, "userId": uid, "timestamp": timestamp}
            write_collection("classSchedules", [*load_collection("classSchedules"), record])
        return jsonify({"classSchedule": _present_schedule(record)}), 201

    @app.get("/api/v1/schedules/<sid>")
    def load_schedule_data(sid: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        metadata = owned_config(uid, sid)
        if not metadata:
            return jsonify({"error": "ClassScheduler not found."}), 404
        return jsonify({
            "classSchedule": _present_schedule(metadata),
            "subjects": scoped_records(uid, sid, "subjects"),
            "students": scoped_records(uid, sid, "students"),
            "faculty": scoped_records(uid, sid, "faculty"),
            "rooms": scoped_records(uid, sid, "rooms"),
            "fixedsched": scoped_records(uid, sid, "fixedsched"),
        })

    @app.post("/api/v1/schedules/<sid>/duplicate")
    def duplicate_schedule(sid: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        with WRITE_LOCK:
            source = owned_config(uid, sid)
            if not source:
                return jsonify({"error": "ClassScheduler not found."}), 404
            body = request.get_json(silent=True) or {}
            base_id = generate_id(str(body.get("academicYear", "")).strip(), str(body.get("semester", "")).strip())
            if not base_id:
                return jsonify({"error": "Provide a valid academic year (YYYY-YYYY) and semester."}), 400
            new_sid = unique_schedule_id(base_id)
            timestamp = _now()
            clone = {"classscheduleid": new_sid, "userId": uid, "timestamp": timestamp}
            write_collection("classSchedules", [*load_collection("classSchedules"), clone])
            for collection in ("students", "subjects", "faculty", "rooms", "fixedsched"):
                copied = []
                for row in scoped_records(uid, sid, collection):
                    item = dict(row)
                    item["userId"] = uid
                    item["classScheduleId"] = new_sid
                    if collection == "faculty":
                        item["availability"] = [dict(a, time=list(a.get("time") or [])) for a in item.get("availability", [])]
                    copied.append(item)
                replace_scoped(uid, new_sid, collection, copied)
        return jsonify({"classSchedule": _present_schedule(clone)}), 201

    @app.put("/api/v1/schedules/<sid>/fixedsched")
    def save_fixed_schedules(sid: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        with WRITE_LOCK:
            if not owned_config(uid, sid):
                return jsonify({"error": "ClassScheduler not found."}), 404
            body = request.get_json(silent=True) or {}
            incoming = body.get("fixedsched")
            if not isinstance(incoming, list) or any(not isinstance(x, dict) for x in incoming):
                return jsonify({"error": "fixedsched must be an array of objects."}), 400
            normalized = []
            for row in incoming:
                name = str(row.get("subjectName", "")).strip()
                day = str(row.get("day", "")).strip()
                time_range = str(row.get("time", "")).strip()
                if not name or day not in DAYS or not time_range:
                    return jsonify({"error": "Each fixed schedule needs a name, valid day, and time range."}), 400
                try:
                    parse_time_range(time_range)
                except ValueError as exc:
                    return jsonify({"error": f"Invalid fixed schedule time: {exc}"}), 400
                normalized.append({"subjectName": name, "day": day, "time": time_range,
                                   "roomNumber": str(row.get("roomNumber", "")).strip(),
                                   "userId": uid, "classScheduleId": sid})
            replace_scoped(uid, sid, "fixedsched", normalized)
            return jsonify({"fixedsched": normalized, "saved": True})

    @app.post("/api/v1/schedules/<sid>/generate")
    def generate_schedule(sid: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        if not owned_config(uid, sid):
            return jsonify({"error": "ClassScheduler not found."}), 404
        try:
            # The engine loader receives the exact same centralized JSON files
            # that Scheduler Data and Generate Schedule read and update.
            with WRITE_LOCK:
                raw_meta = _read(data_dir / "class_schedules.json", {"classSchedules": []})
                raw_faculty = _read(data_dir / "faculty_availability.json", {"faculty": []})
                raw_rooms = _read(data_dir / "rooms.json", {"rooms": []})
                raw_fixed = _read(data_dir / "fixed_schedules.json", {"fixedsched": []})
                raw_subjects = _read(data_dir / "subjects.json", {"subjects": []})
                student_names = {str(r.get("name", "")) for r in scoped_records(uid, sid, "students")}
                target_subjects = [r for r in scoped_records(uid, sid, "subjects")]
                target_faculty = scoped_records(uid, sid, "faculty")
            if not target_subjects:
                return jsonify({"error": "Add at least one subject before generating a timetable."}), 422
            problems = []
            for subject in target_subjects:
                code = subject.get("subjectCode", "Subject")
                if float(subject.get("weeklyHours") or 0) <= 0:
                    problems.append(f"{code}: configure positive weekly hours.")
                if not subject.get("cohorts"):
                    problems.append(f"{code}: select at least one enrolled student.")
                unknown = [n for n in subject.get("cohorts", []) if n not in student_names]
                if unknown:
                    problems.append(f"{code}: these names are not saved students: {', '.join(unknown)}")
                assignment = subject.get("faculty") or {}
                if not assignment.get("facultyId"):
                    problems.append(f"{code}: assign a faculty member.")
                faculty_row = next((f for f in target_faculty
                                    if f.get("facultyId") == assignment.get("facultyId")), None)
                if not faculty_row:
                    problems.append(f"{code}: the assigned faculty record does not exist.")
                elif not faculty_row.get("availability"):
                    problems.append(f"{faculty_row.get('name', assignment.get('facultyId'))}: add availability.")
            if problems:
                return jsonify({"error": "Configuration needs attention before generation.", "details": problems}), 422

            scoped = load_and_scope_records(raw_meta, raw_faculty, raw_rooms, raw_fixed, raw_subjects, uid, sid)
            result = optimize_schedule(scoped, time_limit_seconds=float(app.config["SOLVER_TIME_LIMIT"]))
            final_status = result.diagnostics.get("finalStatus", "NO_VALID_SCHEDULE")
            if final_status != "SCHEDULED" or not result.validation.get("valid"):
                return jsonify({"error": "No valid timetable could be generated under the current constraints.",
                                "finalStatus": final_status, "validation": result.validation,
                                "diagnostics": result.diagnostics}), 422
            run_id = uuid.uuid4().hex[:12]
            serialized = {day: [asdict(item) for item in sessions]
                          for day, sessions in result.scheduleByDay.items()}
            run = {"runId": run_id, "generatedAt": _now(), "finalStatus": final_status,
                   "solverStatus": result.solverStatus, "schedule": serialized,
                   "validation": result.validation, "diagnostics": result.diagnostics,
                   "userId": uid, "classScheduleId": sid}
            with WRITE_LOCK:
                write_collection("generatedSchedules", [*load_collection("generatedSchedules"), run])
            return jsonify(run), 200
        except ScheduleAPIError as exc:
            return jsonify({"error": exc.message, "details": exc.details}), exc.status_code
        except Exception as exc:
            app.logger.exception("Schedule generation failed")
            return jsonify({"error": f"Scheduling failed: {exc}"}), 500

    @app.get("/api/v1/generated")
    def generated_list():
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        result = []
        for run in load_collection("generatedSchedules"):
            if run.get("userId") != uid:
                continue
            metadata = owned_config(uid, str(run.get("classScheduleId", "")))
            if not metadata:
                continue
            result.append({**_present_schedule(metadata), "runId": run.get("runId"),
                           "generatedAt": run.get("generatedAt"), "finalStatus": run.get("finalStatus")})
        result.sort(key=lambda x: x.get("generatedAt", ""), reverse=True)
        return jsonify({"generatedSchedules": result})

    @app.get("/api/v1/generated/<sid>/<run_id>")
    def generated_detail(sid: str, run_id: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        if not owned_config(uid, sid):
            return jsonify({"error": "ClassScheduler not found."}), 404
        run = next((r for r in scoped_records(uid, sid, "generatedSchedules") if r.get("runId") == run_id), None)
        if not run:
            return jsonify({"error": "Generated timetable not found."}), 404
        return jsonify({**run, "classScheduleId": sid, **_period_fields_for_response(sid)})

    @app.delete("/api/v1/generated/<sid>/<run_id>")
    def delete_generated(sid: str, run_id: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        if not owned_config(uid, sid):
            return jsonify({"error": "ClassScheduler not found."}), 404
        with WRITE_LOCK:
            all_runs = load_collection("generatedSchedules")
            filtered = [r for r in all_runs if not (r.get("userId") == uid and r.get("classScheduleId") == sid and r.get("runId") == run_id)]
            if len(filtered) == len(all_runs):
                return jsonify({"error": "Generated timetable not found."}), 404
            write_collection("generatedSchedules", filtered)
        return jsonify({"ok": True})

    @app.delete("/api/v1/schedules/<sid>")
    def delete_schedule(sid: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        if not owned_config(uid, sid):
            return jsonify({"error": "ClassScheduler not found."}), 404
        with WRITE_LOCK:
            meta = [r for r in load_collection("classSchedules")
                    if not (r.get("userId") == uid and r.get("classscheduleid") == sid)]
            write_collection("classSchedules", meta)
            for collection in ("students", "subjects", "faculty", "rooms", "fixedsched", "generatedSchedules"):
                rows = [r for r in load_collection(collection)
                        if not (r.get("userId") == uid and r.get("classScheduleId") == sid)]
                write_collection(collection, rows)
        return jsonify({"ok": True})

    @app.get("/api/v1/generated/<sid>/<run_id>/export/<fmt>")
    def export_generated(sid: str, run_id: str, fmt: str):
        user, err = require_user()
        if err:
            return err
        uid = user["userId"]
        if not owned_config(uid, sid):
            return jsonify({"error": "ClassScheduler not found."}), 404
        run = next((r for r in scoped_records(uid, sid, "generatedSchedules") if r.get("runId") == run_id), None)
        if not run:
            return jsonify({"error": "Generated timetable not found."}), 404
        sessions = []
        for day, items in run.get("schedule", {}).items():
            for item in items:
                sessions.append({"day": day, **item})
        sessions.sort(key=lambda x: (DAYS.index(x["day"]) if x.get("day") in DAYS else 9, x.get("startMinutes", 0)))
        headers = ["Day", "Start Time", "End Time", "Subject Code", "Subject Name", "Faculty", "Modality", "Room / Channel", "Students"]
        rows = [[x.get("day"), x.get("startTime"), x.get("endTime"), x.get("subjectCode"), x.get("subjectName"),
                 x.get("facultyName"), x.get("modality"), x.get("resourceLabel"), ", ".join(x.get("cohorts", []))]
                for x in sessions]
        filename = f"{sid}_{run_id}.{fmt}"
        if fmt == "csv":
            stream = io.StringIO()
            writer = csv.writer(stream)
            writer.writerow(headers)
            writer.writerows(rows)
            return send_file(io.BytesIO(stream.getvalue().encode("utf-8-sig")), mimetype="text/csv",
                             as_attachment=True, download_name=filename)
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
            wb = Workbook()
            ws = wb.active
            ws.title = "Timetable"
            ws.append(headers)
            for row in rows:
                ws.append(row)
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="24364B")
                cell.alignment = Alignment(horizontal="center")
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(42, max(14, max(len(str(c.value or "")) for c in col) + 2))
            out = io.BytesIO()
            wb.save(out)
            out.seek(0)
            return send_file(out, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             as_attachment=True, download_name=filename)
        if fmt == "pdf":
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.enums import TA_LEFT
            from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, LongTable, TableStyle
            out = io.BytesIO()
            doc = SimpleDocTemplate(out, pagesize=landscape(A4), rightMargin=18, leftMargin=18, topMargin=22, bottomMargin=22,
                                    title=f"Class Timetable — {sid}", allowSplitting=1)
            styles = getSampleStyleSheet()
            cell = ParagraphStyle("TableCell", parent=styles["BodyText"], fontName="Helvetica", fontSize=6.5, leading=8,
                                  alignment=TA_LEFT, wordWrap="CJK", spaceAfter=0, spaceBefore=0)
            header = ParagraphStyle("TableHeader", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)
            story = [Paragraph(f"Class Timetable — {sid}", styles["Title"]),
                     Paragraph(f"Generated: {run.get('generatedAt', '')}", styles["Normal"]), Spacer(1, 10)]
            wrapped = [[Paragraph(str(value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), header if row_index == 0 else cell)
                        for value in row] for row_index, row in enumerate([headers] + rows)]
            available_width = landscape(A4)[0] - doc.leftMargin - doc.rightMargin
            col_widths = [38, 48, 48, 48, 88, 70, 42, 65, available_width - 447]
            # Adjust the final column to absorb any page-width difference.
            col_widths[-1] = max(90, available_width - sum(col_widths[:-1]))
            table = LongTable(wrapped, colWidths=col_widths, repeatRows=1, splitByRow=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24364B")),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#B8C2CC")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2F5F8")]),
            ]))
            story.append(table)
            doc.build(story)
            out.seek(0)
            return send_file(out, mimetype="application/pdf", as_attachment=True, download_name=filename)
        return jsonify({"error": "Format must be pdf, xlsx, or csv."}), 400

    return app


def _period_fields_for_response(sid: str) -> dict[str, str]:
    year, semester = _period_from_id(sid)
    return {"academicYear": year, "semester": semester}


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=True)
