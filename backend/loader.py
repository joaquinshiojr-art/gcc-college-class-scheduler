from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_ONSITE_WINDOW: Tuple[int, int] = (7 * 60, 18 * 60)   # 07:00 - 18:00
DEFAULT_ONLINE_WINDOW: Tuple[int, int] = (7 * 60, 21 * 60)   # 07:00 - 21:00


class ScheduleAPIError(Exception):
    """Domain error mapped to explicit HTTP status codes."""

    def __init__(self, message: str, status_code: int = 400, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class UserRef(BaseModel):
    model_config = ConfigDict(extra="allow")
    userId: str = ""
    username: str = ""
    role: str = ""


class FacultyRef(BaseModel):
    model_config = ConfigDict(extra="allow")
    facultyId: str = ""
    name: str = ""


class ClassScheduleMeta(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)
    classScheduleId: str = Field(default="", alias="classscheduleid")
    user: UserRef = Field(default_factory=UserRef)
    userId: str = ""
    timestamp: str = ""
    operatingDays: Optional[List[str]] = None
    dayModalities: Optional[Dict[str, str]] = None
    timeWindows: Optional[Dict[str, Any]] = None
    slotMinutes: Optional[int] = None
    minSessionMinutes: Optional[int] = None
    transitionBufferMinutes: Optional[int] = None
    virtualChannels: Optional[List[str]] = None

    @field_validator("classScheduleId", mode="before")
    @classmethod
    def _normalize_id(cls, v: Any, info: Any) -> str:
        if v:
            return str(v).strip()
        raw = info.data if hasattr(info, "data") else {}
        return str(raw.get("classscheduleid") or raw.get("classScheduleId") or "").strip()


class ClassScheduleFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    classSchedules: List[ClassScheduleMeta] = Field(default_factory=list)


class AvailabilitySlot(BaseModel):
    model_config = ConfigDict(extra="allow")
    day: str = ""
    time: Any = Field(default_factory=list)
    modality: str = ""


class FacultyRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    facultyId: str = ""
    name: str = ""
    user: UserRef = Field(default_factory=UserRef)
    userId: str = ""
    classScheduleId: str = ""
    availability: List[AvailabilitySlot] = Field(default_factory=list)


class FacultyFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    faculties: List[FacultyRecord] = Field(default_factory=list)


class FixedScheduleRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    subjectCode: str = ""
    subjectName: str = ""
    day: str = ""
    time: Any = ""
    modality: str = ""
    units: float = 0
    weeklyHours: float = 0
    cohorts: List[str] = Field(default_factory=list)
    roomId: str = ""
    roomNumber: str = ""
    roomType: str = ""
    facultyId: str = ""
    facultyName: str = ""
    classScheduleId: str = ""
    user: UserRef = Field(default_factory=UserRef)
    userId: str = ""


class FixedScheduleFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    fixedsched: List[FixedScheduleRecord] = Field(default_factory=list)


class RoomRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    roomId: str = ""
    roomNumber: str = ""
    capacity: int = 0
    type: str = ""
    user: UserRef = Field(default_factory=UserRef)
    userId: str = ""
    classScheduleId: str = ""


class RoomFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    rooms: List[RoomRecord] = Field(default_factory=list)


class SubjectRecord(BaseModel):
    model_config = ConfigDict(extra="allow")
    subjectCode: str = ""
    subjectName: str = ""
    units: float = 0
    weeklyHours: float = 0
    preferredSessions: Optional[int] = None
    cohorts: List[str] = Field(default_factory=list)
    faculty: FacultyRef = Field(default_factory=FacultyRef)
    user: UserRef = Field(default_factory=UserRef)
    userId: str = ""
    classScheduleId: str = ""
    modality: Optional[str] = None
    requiredRoomType: Optional[str] = None
    requiredCapacity: Optional[int] = None


class SubjectsFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    subjects: List[SubjectRecord] = Field(default_factory=list)


@dataclass
class ScopedScheduleData:
    user_id: str
    class_schedule_id: str
    schedule_meta: ClassScheduleMeta
    subjects: List[SubjectRecord]
    faculties: List[FacultyRecord]
    rooms: List[RoomRecord]
    fixed_events: List[FixedScheduleRecord]
    shared_fixed_events: List[FixedScheduleRecord]
    operating_days: List[str]
    day_modalities: Dict[str, str]
    time_windows: Dict[str, Tuple[int, int]]
    slot_minutes: int
    min_session_minutes: int
    transition_buffer_minutes: int
    virtual_channels: List[str]
    cohorts: List[str]
    extra: Dict[str, Any] = field(default_factory=dict)


def parse_time_to_minutes(val: str) -> int:
    """Parse 'HH:MM', 'H:MM', or 12-hour 'HH:MM AM/PM' into minutes from midnight."""
    s = val.strip()
    m12 = re.match(r"^(\d{1,2}):(\d{2})\s*([AaPp][Mm])$", s)
    if m12:
        hh = int(m12.group(1))
        mm = int(m12.group(2))
        ampm = m12.group(3).upper()
        if ampm == "AM" and hh == 12:
            hh = 0
        elif ampm == "PM" and hh != 12:
            hh += 12
        return hh * 60 + mm

    m24 = re.match(r"^(\d{1,2}):(\d{2})(?::\d{2})?$", s)
    if m24:
        return int(m24.group(1)) * 60 + int(m24.group(2))

    raise ValueError(f"Unrecognized time format: '{val}'")


def _extract_time_ranges(raw: Any) -> List[Tuple[int, int]]:
    """Extract one or more (start_min, end_min) pairs from list, tuple, or range string."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        if len(raw) == 0:
            return []
        if len(raw) >= 2 and isinstance(raw[0], str) and isinstance(raw[1], str) and "-" not in raw[0]:
            s_m = parse_time_to_minutes(raw[0])
            e_m = parse_time_to_minutes(raw[1])
            if e_m <= s_m:
                raise ValueError(f"End time must be after start time: {raw}")
            return [(s_m, e_m)]
        out: List[Tuple[int, int]] = []
        for item in raw:
            out.extend(_extract_time_ranges(item))
        return out

    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        parts = re.split(r"\s*(?:-|–|—|to)\s*", s)
        if len(parts) == 2:
            s_m = parse_time_to_minutes(parts[0])
            e_m = parse_time_to_minutes(parts[1])
            if e_m <= s_m:
                raise ValueError(f"End time must be after start time: {raw}")
            return [(s_m, e_m)]
        raise ValueError(f"Invalid time range specification: '{raw}'")

    raise ValueError(f"Invalid time range specification: '{raw}'")


def parse_time_range(raw: Any) -> Tuple[int, int]:
    """Parse ['08:00', '10:00'], ('08:00', '10:00'), or '08:00-10:00' into (start_min, end_min)."""
    ranges = _extract_time_ranges(raw)
    if not ranges:
        raise ValueError(f"Invalid time range specification: '{raw}'")
    return ranges[0]


def normalize_modality(raw: Optional[str]) -> str:
    s = (raw or "").strip().lower()
    if s in {"online", "virtual", "remote", "synchronous", "asynchronous"}:
        return "online"
    if s in {"hybrid", "blended"}:
        return "hybrid"
    if s in {"mixed", "both"}:
        return "mixed"
    if s in {"onsite", "on-site", "f2f", "face-to-face", "face to face", "in-person", "physical", ""}:
        return "onsite"
    return s


def _clamp_to_bounds(win: Tuple[int, int], bounds: Tuple[int, int]) -> Tuple[int, int]:
    b_start, b_end = bounds
    s = max(b_start, min(win[0], b_end))
    e = min(b_end, max(win[1], b_start))
    if e <= s:
        return bounds
    return (s, e)


def _read_json(path: Path, label: str) -> Dict[str, Any]:
    if not path.exists() or not path.is_file():
        raise ScheduleAPIError(f"Missing required data file: {label}", status_code=404, details={"file": str(path)})
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise ScheduleAPIError(f"Malformed JSON in {label}: {exc}", status_code=422, details={"file": str(path)})
    if not isinstance(data, dict):
        raise ScheduleAPIError(f"Expected top-level JSON object in {label}", status_code=422, details={"file": str(path)})
    return data


def _matches_scope(rec_user_id: str, rec_sched_id: str, user_id: str, class_schedule_id: str) -> bool:
    return rec_user_id.strip() == user_id and rec_sched_id.strip() == class_schedule_id


def _record_user_id(record: Any) -> str:
    top_level = str(getattr(record, "userId", "") or "").strip()
    nested = str(getattr(getattr(record, "user", None), "userId", "") or "").strip()
    return top_level or nested


def load_and_scope_data(data_dir: Path, user_id: str, class_schedule_id: str) -> ScopedScheduleData:
    """Load, validate, and scope schedule data to (user_id, class_schedule_id)."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise ScheduleAPIError("Missing or invalid 'userId'.", status_code=400)
    if not isinstance(class_schedule_id, str) or not class_schedule_id.strip():
        raise ScheduleAPIError("Missing or invalid 'classScheduleId'.", status_code=400)

    uid = user_id.strip()
    sid = class_schedule_id.strip()

    raw_meta = _read_json(data_dir / "classScheduleID.json", "classScheduleID.json")
    raw_fac = _read_json(data_dir / "facultyAvailability.json", "facultyAvailability.json")
    raw_rooms = _read_json(data_dir / "roomAvailability.json", "roomAvailability.json")
    raw_fixed = _read_json(data_dir / "fixedSchedule.json", "fixedSchedule.json")
    raw_subj = _read_json(data_dir / "subjects.json", "subjects.json")

    try:
        meta_file = ClassScheduleFile.model_validate(raw_meta)
        fac_file = FacultyFile.model_validate(raw_fac)
        room_file = RoomFile.model_validate(raw_rooms)
        fixed_file = FixedScheduleFile.model_validate(raw_fixed)
        subj_file = SubjectsFile.model_validate(raw_subj)
    except Exception as exc:
        raise ScheduleAPIError(f"Schema validation failed: {exc}", status_code=422)

    matched_metas = [
        m for m in meta_file.classSchedules
        if m.classScheduleId.strip() == sid and _record_user_id(m) == uid
    ]
    if not matched_metas:
        raise ScheduleAPIError(
            f"No schedule metadata found for userId='{uid}' and classScheduleId='{sid}'.",
            status_code=404,
        )
    schedule_meta = matched_metas[0]

    scoped_subjects = [
        s for s in subj_file.subjects
        if s.subjectCode.strip()
        and _matches_scope(_record_user_id(s), s.classScheduleId.strip(), uid, sid)
    ]
    if not scoped_subjects:
        raise ScheduleAPIError(
            f"No subjects found for userId='{uid}' and classScheduleId='{sid}'.",
            status_code=422,
        )
    subject_codes = [s.subjectCode.strip() for s in scoped_subjects]
    if len(subject_codes) != len(set(subject_codes)):
        raise ScheduleAPIError("Subject data contains duplicate subjectCode values for this schedule.", status_code=422)
    scoped_faculties = [
        f for f in fac_file.faculties
        if f.facultyId.strip()
        and _matches_scope(_record_user_id(f), f.classScheduleId.strip(), uid, sid)
    ]
    allowed_faculty_modalities = {"onsite", "online", "hybrid"}
    for faculty in scoped_faculties:
        for availability in faculty.availability:
            raw_modality = (availability.modality or "").strip()
            normalized_modality = normalize_modality(raw_modality) if raw_modality else ""
            if normalized_modality not in allowed_faculty_modalities:
                raise ScheduleAPIError(
                    f"Faculty {faculty.facultyId} has invalid availability modality "
                    f"'{raw_modality}'. Use Onsite, Online, or Hybrid.",
                    status_code=422,
                    details={
                        "facultyId": faculty.facultyId,
                        "day": availability.day,
                        "modality": raw_modality,
                    },
                )
    faculty_ids = [f.facultyId.strip() for f in scoped_faculties]
    if len(faculty_ids) != len(set(faculty_ids)):
        raise ScheduleAPIError("Faculty data contains duplicate facultyId values for this schedule.", status_code=422)
    known_faculty_ids = set(faculty_ids)
    for subject in scoped_subjects:
        faculty_id = subject.faculty.facultyId.strip()
        if not faculty_id or faculty_id not in known_faculty_ids:
            raise ScheduleAPIError(
                f"Subject {subject.subjectCode} references missing facultyId '{faculty_id}'.",
                status_code=422,
                details={"subjectCode": subject.subjectCode, "facultyId": faculty_id},
            )

    scoped_rooms = [
        r for r in room_file.rooms
        if r.roomId.strip()
        and _matches_scope(_record_user_id(r), r.classScheduleId.strip(), uid, sid)
    ]
    room_ids = [r.roomId.strip() for r in scoped_rooms]
    room_numbers = [r.roomNumber.strip() for r in scoped_rooms if r.roomNumber.strip()]
    if len(room_ids) != len(set(room_ids)) or len(room_numbers) != len(set(room_numbers)):
        raise ScheduleAPIError("Room data contains duplicate room IDs or room numbers for this schedule.", status_code=422)

    scoped_fixed: List[FixedScheduleRecord] = []
    shared_fixed: List[FixedScheduleRecord] = []
    for fx in fixed_file.fixedsched:
        if not fx.day.strip() or not fx.time:
            continue
        # Fixed commitments may be entered with only a name, day, time, and
        # room. Treat an omitted modality the same way as other missing
        # modality data: onsite is the school default.
        if not fx.modality.strip():
            fx.modality = "onsite"
        f_uid = _record_user_id(fx)
        f_sid = fx.classScheduleId.strip()
        if f_uid == uid and f_sid == sid:
            scoped_fixed.append(fx)
        elif not f_uid and not f_sid:
            shared_fixed.append(fx)
        elif f_sid == sid and not f_uid:
            scoped_fixed.append(fx)

    slot_minutes = int(schedule_meta.slotMinutes or 30)
    if slot_minutes <= 0 or (slot_minutes > 60 and 60 % slot_minutes != 0):
        raise ScheduleAPIError(f"Invalid slotMinutes configuration: {slot_minutes}", status_code=422)

    # These are school policy rules confirmed for this scheduler.
    min_session_minutes = 90
    transition_buffer_minutes = 60

    ordered_days: List[str] = []
    seen_days: Set[str] = set()

    def add_day(d: str) -> None:
        clean = d.strip()
        if clean and clean not in seen_days:
            seen_days.add(clean)
            ordered_days.append(clean)

    if schedule_meta.operatingDays:
        for d in schedule_meta.operatingDays:
            add_day(d)
    if schedule_meta.dayModalities:
        for d in schedule_meta.dayModalities.keys():
            add_day(d)

    for fac in scoped_faculties:
        for av in fac.availability:
            add_day(av.day)
    for fx in scoped_fixed + shared_fixed:
        add_day(fx.day)

    if not ordered_days:
        raise ScheduleAPIError("Could not infer any operating days from configuration or data.", status_code=422)

    day_modalities: Dict[str, str] = {}
    for d in ordered_days:
        if schedule_meta.dayModalities and d in schedule_meta.dayModalities:
            day_modalities[d] = normalize_modality(schedule_meta.dayModalities[d])
        else:
            # Faculty availability is personal availability, not a schoolwide day policy.
            day_modalities[d] = "mixed"

    for subject in scoped_subjects:
        requested_minutes = int(round(float(subject.weeklyHours) * 60))
        if requested_minutes < 0:
            raise ScheduleAPIError(
                f"Subject {subject.subjectCode} has a negative weeklyHours value.", status_code=422
            )
        if requested_minutes % slot_minutes:
            raise ScheduleAPIError(
                f"Subject {subject.subjectCode} weeklyHours must fit the configured "
                f"{slot_minutes}-minute scheduling increments.",
                status_code=422,
            )
        preferred_sessions = subject.preferredSessions
        if preferred_sessions is not None:
            if preferred_sessions < 1 or preferred_sessions > 3:
                raise ScheduleAPIError(
                    f"Subject {subject.subjectCode} preferredSessions must be between 1 and 3.",
                    status_code=422,
                )
            if preferred_sessions > 1 and requested_minutes < preferred_sessions * min_session_minutes:
                raise ScheduleAPIError(
                    f"Subject {subject.subjectCode} does not have enough weekly hours for "
                    f"{preferred_sessions} sessions of at least {min_session_minutes} minutes.",
                    status_code=422,
                )

    # Validate availability/fixed/meta time strings and collect bounds
    meta_modality_bounds: Dict[str, List[Tuple[int, int]]] = {}
    if schedule_meta.timeWindows:
        for mod_key, raw_rng in schedule_meta.timeWindows.items():
            try:
                bounds = _extract_time_ranges(raw_rng)
            except ValueError as exc:
                raise ScheduleAPIError(str(exc), status_code=422)
            meta_modality_bounds.setdefault(normalize_modality(mod_key), []).extend(bounds)

    for fac in scoped_faculties:
        for av in fac.availability:
            try:
                _extract_time_ranges(av.time)
            except ValueError as exc:
                raise ScheduleAPIError(f"Invalid faculty time range '{av.time}': {exc}", status_code=422)

    for fx in scoped_fixed + shared_fixed:
        try:
            _extract_time_ranges(fx.time)
        except ValueError as exc:
            raise ScheduleAPIError(f"Invalid fixed schedule time '{fx.time}': {exc}", status_code=422)

    # Resolve school operating windows: use meta timeWindows if provided, else school operating defaults,
    # clamped to prevent full-day/typo availability (e.g. 12:00AM-11:59PM) from leaking outside operating hours.
    if "onsite" in meta_modality_bounds and meta_modality_bounds["onsite"]:
        raw_onsite = (
            min(b[0] for b in meta_modality_bounds["onsite"]),
            max(b[1] for b in meta_modality_bounds["onsite"]),
        )
        onsite_win = _clamp_to_bounds(raw_onsite, DEFAULT_ONSITE_WINDOW)
    else:
        onsite_win = DEFAULT_ONSITE_WINDOW

    if "online" in meta_modality_bounds and meta_modality_bounds["online"]:
        raw_online = (
            min(b[0] for b in meta_modality_bounds["online"]),
            max(b[1] for b in meta_modality_bounds["online"]),
        )
        online_win = _clamp_to_bounds(raw_online, DEFAULT_ONLINE_WINDOW)
    else:
        online_win = DEFAULT_ONLINE_WINDOW

    combined_default = (min(onsite_win[0], online_win[0]), max(onsite_win[1], online_win[1]))
    if "hybrid" in meta_modality_bounds and meta_modality_bounds["hybrid"]:
        raw_hybrid = (
            min(b[0] for b in meta_modality_bounds["hybrid"]),
            max(b[1] for b in meta_modality_bounds["hybrid"]),
        )
        hybrid_win = _clamp_to_bounds(raw_hybrid, combined_default)
    else:
        hybrid_win = combined_default

    time_windows: Dict[str, Tuple[int, int]] = {
        "onsite": onsite_win,
        "online": online_win,
        "hybrid": hybrid_win,
    }
    for mod, bounds in meta_modality_bounds.items():
        if mod not in time_windows:
            raw_m = (min(b[0] for b in bounds), max(b[1] for b in bounds))
            fallback = online_win if normalize_modality(mod) == "online" else onsite_win
            time_windows[mod] = _clamp_to_bounds(raw_m, fallback)

    cohort_set: Set[str] = set()
    for s in scoped_subjects:
        for c in s.cohorts:
            if c.strip():
                cohort_set.add(c.strip())
    for fx in scoped_fixed + shared_fixed:
        for c in fx.cohorts:
            if c.strip():
                cohort_set.add(c.strip())

    virtual_channels = (
        [vc.strip() for vc in schedule_meta.virtualChannels if vc.strip()]
        if schedule_meta.virtualChannels
        else [f"VROOM-{i + 1:02d}" for i in range(max(1, len(scoped_subjects)))]
    )

    return ScopedScheduleData(
        user_id=uid,
        class_schedule_id=sid,
        schedule_meta=schedule_meta,
        subjects=scoped_subjects,
        faculties=scoped_faculties,
        rooms=scoped_rooms,
        fixed_events=scoped_fixed,
        shared_fixed_events=shared_fixed,
        operating_days=ordered_days,
        day_modalities=day_modalities,
        time_windows=time_windows,
        slot_minutes=slot_minutes,
        min_session_minutes=min_session_minutes,
        transition_buffer_minutes=transition_buffer_minutes,
        virtual_channels=virtual_channels,
        cohorts=sorted(cohort_set),
    )
