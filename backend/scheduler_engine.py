from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ortools.sat.python import cp_model

from loader import (
    FixedScheduleRecord,
    ScopedScheduleData,
    SubjectRecord,
    _extract_time_ranges,
    normalize_modality,
    parse_time_range,
)

SCHOOL_ONSITE_WINDOW: Tuple[int, int] = (7 * 60, 18 * 60)   # 07:00 - 18:00
SCHOOL_ONLINE_WINDOW: Tuple[int, int] = (7 * 60, 21 * 60)   # 07:00 - 21:00
ONSITE_DAYS = {"Monday", "Tuesday", "Wednesday", "Thursday", "Friday"}
ONLINE_DAYS = ONSITE_DAYS | {"Saturday"}
ALL_SCHEDULING_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ALLOWED_ROOM_NUMBERS = {"411", "412", "413", "414"}


@dataclass
class ScheduledSession:
    subjectCode: str
    subjectName: str
    day: str
    startMinutes: int
    endMinutes: int
    startTime: str
    endTime: str
    durationMinutes: int
    modality: str
    facultyId: str
    facultyName: str
    cohorts: List[str]
    resourceId: str
    resourceLabel: str
    isVirtual: bool
    isFixed: bool = False


@dataclass
class OptimizationResult:
    userId: str
    classScheduleId: str
    solverStatus: str
    objectiveValue: Optional[float]
    scheduleByDay: Dict[str, List[ScheduledSession]]
    validation: Dict[str, Any]
    diagnostics: Dict[str, Any] = field(default_factory=dict)


def _fmt_min(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _clamp_window_to_school(
    raw_win: Optional[Tuple[int, int]],
    school_win: Tuple[int, int],
) -> Tuple[int, int]:
    """Clamp any configured/inferred window to the school's hard operating bounds."""
    s_min, s_max = school_win
    if not raw_win:
        return (s_min, s_max)
    c_start = max(s_min, min(raw_win[0], s_max))
    c_end = min(s_max, max(raw_win[1], s_min))
    if c_end <= c_start:
        return (s_min, s_max)
    return (c_start, c_end)


def _effective_time_windows(data: ScopedScheduleData) -> Dict[str, Tuple[int, int]]:
    """Return school-enforced operating windows per modality without mutating JSONs."""
    onsite_win = _clamp_window_to_school(data.time_windows.get("onsite"), SCHOOL_ONSITE_WINDOW)
    online_win = _clamp_window_to_school(data.time_windows.get("online"), SCHOOL_ONLINE_WINDOW)
    hybrid_raw = data.time_windows.get("hybrid")
    hybrid_win = (
        _clamp_window_to_school(hybrid_raw, (min(onsite_win[0], online_win[0]), max(onsite_win[1], online_win[1])))
        if hybrid_raw
        else onsite_win
    )
    windows: Dict[str, Tuple[int, int]] = {
        "onsite": onsite_win,
        "online": online_win,
        "hybrid": hybrid_win,
    }
    for mod, bounds in data.time_windows.items():
        if mod not in windows:
            fallback = online_win if normalize_modality(mod) == "online" else onsite_win
            windows[mod] = _clamp_window_to_school(bounds, fallback)
    return windows


def _day_allows_modality(day_mod: str, candidate_mod: str) -> bool:
    if day_mod in {"mixed", "hybrid"}:
        return candidate_mod in {"onsite", "online", "hybrid"}
    return day_mod == candidate_mod


def _day_is_allowed(day: str, modality: str) -> bool:
    return day in (ONLINE_DAYS if normalize_modality(modality) == "online" else ONSITE_DAYS)


def _faculty_windows_for_day_mod(
    faculty_id: str,
    day: str,
    modality: str,
    data: ScopedScheduleData,
    eff_windows: Dict[str, Tuple[int, int]],
) -> List[Tuple[int, int]]:
    """Return all valid (start_min, end_min) blocks for faculty on (day, modality) clamped to school hours."""
    fac_map = {f.facultyId.strip(): f for f in data.faculties}
    fac = fac_map.get(faculty_id.strip())
    if not fac or not fac.availability:
        return []

    cand_mod = normalize_modality(modality)
    mod_bounds = eff_windows.get(
        cand_mod,
        SCHOOL_ONLINE_WINDOW if cand_mod == "online" else SCHOOL_ONSITE_WINDOW,
    )

    intervals: List[Tuple[int, int]] = []
    for av in fac.availability:
        if av.day.strip() != day:
            continue
        av_mod = normalize_modality(av.modality)
        if av_mod not in {"mixed", "hybrid"} and cand_mod not in {"hybrid"} and av_mod != cand_mod:
            continue
        try:
            ranges = _extract_time_ranges(av.time)
        except ValueError:
            continue
        for r_s, r_e in ranges:
            clamped_s = max(r_s, mod_bounds[0])
            clamped_e = min(r_e, mod_bounds[1])
            if clamped_e > clamped_s:
                intervals.append((clamped_s, clamped_e))

    if not intervals:
        return []

    # Merge overlapping/adjacent intervals
    intervals.sort()
    merged: List[Tuple[int, int]] = [intervals[0]]
    for s_m, e_m in intervals[1:]:
        prev_s, prev_e = merged[-1]
        if s_m <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e_m))
        else:
            merged.append((s_m, e_m))
    return merged


def _faculty_available_for(
    faculty_id: str,
    day: str,
    start_min: int,
    end_min: int,
    modality: str,
    data: ScopedScheduleData,
) -> bool:
    eff_windows = _effective_time_windows(data)
    allowed = _faculty_windows_for_day_mod(faculty_id, day, modality, data, eff_windows)
    return any(start_min >= av_s and end_min <= av_e for av_s, av_e in allowed)


def _subject_modality_options(
    subj: SubjectRecord,
    data: ScopedScheduleData,
    eff_windows: Optional[Dict[str, Tuple[int, int]]] = None,
) -> List[str]:
    """Determine a subject's allowed modes exclusively from its assigned faculty's usable windows."""
    windows = eff_windows or _effective_time_windows(data)
    options: List[str] = []
    for modality in ("onsite", "online"):
        if any(
            _faculty_windows_for_day_mod(subj.faculty.facultyId, day, modality, data, windows)
            for day in ALL_SCHEDULING_DAYS
            if _day_is_allowed(day, modality)
        ):
            options.append(modality)
    return options


def _fixed_intervals_on_day(day: str, data: ScopedScheduleData) -> List[Tuple[int, int, FixedScheduleRecord]]:
    out: List[Tuple[int, int, FixedScheduleRecord]] = []
    for fx in data.fixed_events + data.shared_fixed_events:
        if fx.day.strip() == day:
            try:
                s_m, e_m = parse_time_range(fx.time)
            except ValueError:
                continue
            out.append((s_m, e_m, fx))
    return out


def verify_schedule(
    sessions: List[ScheduledSession],
    data: ScopedScheduleData,
) -> Dict[str, Any]:
    """Post-solve verification across overlaps, hours, windows, faculty hard walls, transition buffers, and fixed blocks."""
    errors: List[str] = []
    warnings: List[str] = []
    eff_windows = _effective_time_windows(data)

    scheduled_minutes_by_subj: Dict[str, int] = {}
    session_count_by_subj: Dict[str, int] = {}
    session_durations_by_subj: Dict[str, List[int]] = {}
    for sess in sessions:
        if not sess.isFixed:
            scheduled_minutes_by_subj[sess.subjectCode] = (
                scheduled_minutes_by_subj.get(sess.subjectCode, 0) + sess.durationMinutes
            )
            session_count_by_subj[sess.subjectCode] = session_count_by_subj.get(sess.subjectCode, 0) + 1
            session_durations_by_subj.setdefault(sess.subjectCode, []).append(sess.durationMinutes)
            if session_count_by_subj[sess.subjectCode] > 3:
                errors.append(f"Subject {sess.subjectCode}: more than three weekly sessions.")

    for code, durations in session_durations_by_subj.items():
        if len(durations) > 1 and any(d < data.min_session_minutes for d in durations):
            errors.append(
                f"Subject {code}: split sessions must each be at least "
                f"{data.min_session_minutes} minutes."
            )

    hours_check: Dict[str, Dict[str, int]] = {}
    for subj in data.subjects:
        req_mins = int(round(float(subj.weeklyHours) * 60))
        got_mins = scheduled_minutes_by_subj.get(subj.subjectCode, 0)
        hours_check[subj.subjectCode] = {"requiredMinutes": req_mins, "scheduledMinutes": got_mins}
        if got_mins != req_mins:
            errors.append(
                f"Subject {subj.subjectCode}: scheduled {got_mins}m != required {req_mins}m."
            )
        if subj.preferredSessions is not None:
            scheduled_count = session_count_by_subj.get(subj.subjectCode, 0)
            if scheduled_count != subj.preferredSessions:
                warnings.append(
                    f"Subject {subj.subjectCode} prefers {subj.preferredSessions} sessions, "
                    f"but the schedule uses {scheduled_count}. The preference could not be met "
                    "under the hard constraints."
                )

    by_day: Dict[str, List[ScheduledSession]] = {d: [] for d in data.operating_days}
    for sess in sessions:
        if sess.day not in data.operating_days:
            errors.append(f"Session {sess.subjectCode} placed on non-operating day '{sess.day}'.")
        by_day.setdefault(sess.day, []).append(
            ScheduledSession(
                subjectCode=sess.subjectCode,
                subjectName=sess.subjectName,
                day=sess.day,
                startMinutes=sess.startMinutes,
                endMinutes=sess.endMinutes,
                startTime=sess.startTime,
                endTime=sess.endTime,
                durationMinutes=sess.durationMinutes,
                modality=sess.modality,
                facultyId=sess.facultyId,
                facultyName=sess.facultyName,
                cohorts=list(sess.cohorts),
                resourceId=sess.resourceId,
                resourceLabel=sess.resourceLabel,
                isVirtual=sess.isVirtual,
                isFixed=sess.isFixed,
            )
        )

    buffer_mins = data.transition_buffer_minutes

    for day, day_sess in by_day.items():
        day_mod = data.day_modalities.get(day, "mixed")
        ordered = sorted(day_sess, key=lambda x: (x.startMinutes, x.endMinutes))

        for s in ordered:
            if not _day_is_allowed(day, s.modality):
                errors.append(f"Modality '{s.modality}' disallowed on day '{day}' ({s.subjectCode}).")
            if not _day_allows_modality(day_mod, s.modality):
                errors.append(f"Modality '{s.modality}' disallowed by configured day rules on '{day}' ({s.subjectCode}).")
            w_start, w_end = eff_windows.get(s.modality, (s.startMinutes, s.endMinutes))
            if s.startMinutes < w_start or s.endMinutes > w_end:
                errors.append(
                    f"Session {s.subjectCode} ({s.startTime}-{s.endTime}) outside {s.modality} window "
                    f"({_fmt_min(w_start)}-{_fmt_min(w_end)})."
                )
            if s.facultyId and not _faculty_available_for(
                s.facultyId, day, s.startMinutes, s.endMinutes, s.modality, data
            ):
                errors.append(
                    f"Faculty {s.facultyId} is NOT available for {s.subjectCode} on {day} "
                    f"[{s.modality.upper()}] ({s.startTime}-{s.endTime})."
                )

        for i in range(len(ordered)):
            a = ordered[i]
            for j in range(i + 1, len(ordered)):
                b = ordered[j]
                overlaps = a.startMinutes < b.endMinutes and b.startMinutes < a.endMinutes

                if a.facultyId and b.facultyId and a.facultyId == b.facultyId and overlaps:
                    errors.append(f"Faculty overlap ({a.facultyId}) on {day}: {a.subjectCode} & {b.subjectCode}.")

                if (
                    not a.isVirtual
                    and not b.isVirtual
                    and a.resourceId
                    and b.resourceId
                    and a.resourceId == b.resourceId
                    and overlaps
                ):
                    errors.append(f"Room overlap ({a.resourceId}) on {day}: {a.subjectCode} & {b.subjectCode}.")

                shared_cohorts = set(a.cohorts) & set(b.cohorts)
                universal_fixed_overlap = (a.isFixed or b.isFixed) and overlaps
                if (shared_cohorts and overlaps) or universal_fixed_overlap:
                    errors.append(
                        f"Student conflict on {day}: {a.subjectCode} & {b.subjectCode}."
                    )

                mod_a = normalize_modality(a.modality)
                mod_b = normalize_modality(b.modality)
                switches_onsite_online = {mod_a, mod_b} == {"onsite", "online"}
                shares_actor = (
                    bool(a.facultyId and a.facultyId == b.facultyId)
                    or bool(shared_cohorts)
                    or a.isFixed
                    or b.isFixed
                )
                if switches_onsite_online and shares_actor and buffer_mins > 0:
                    if a.endMinutes <= b.startMinutes:
                        gap = b.startMinutes - a.endMinutes
                    elif b.endMinutes <= a.startMinutes:
                        gap = a.startMinutes - b.endMinutes
                    else:
                        gap = -max(
                            min(a.endMinutes, b.endMinutes) - max(a.startMinutes, b.startMinutes),
                            1,
                        )
                    if gap < buffer_mins:
                        errors.append(
                            f"Modality transition buffer violation on {day} between {a.subjectCode} ({mod_a}) "
                            f"and {b.subjectCode} ({mod_b}): gap={gap}m < required={buffer_mins}m."
                        )

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "subjectHoursCheck": hours_check,
    }


def _availability_review(data: ScopedScheduleData) -> List[Dict[str, Any]]:
    """Summarize faculty windows to help administrators investigate infeasible subjects."""
    eff_windows = _effective_time_windows(data)
    review: List[Dict[str, Any]] = []
    for subj in data.subjects:
        modalities = _subject_modality_options(subj, data, eff_windows)
        per_modality: Dict[str, Dict[str, int]] = {}
        for candidate in modalities:
            intervals = [
                block
                for day in dict.fromkeys([*data.operating_days, *ALL_SCHEDULING_DAYS])
                if _day_is_allowed(day, candidate)
                for block in _faculty_windows_for_day_mod(
                    subj.faculty.facultyId.strip(), day, candidate, data, eff_windows
                )
            ]
            per_modality[candidate] = {
                "availableMinutes": sum(e - s for s, e in intervals),
                "longestContinuousBlockMinutes": max((e - s for s, e in intervals), default=0),
            }
        req_minutes = int(round(float(subj.weeklyHours) * 60))
        best_total = max((v["availableMinutes"] for v in per_modality.values()), default=0)
        best_block = max((v["longestContinuousBlockMinutes"] for v in per_modality.values()), default=0)
        notes: List[str] = []
        eligible_rooms = [
            r.roomNumber.strip()
            for r in data.rooms
            if r.roomNumber.strip() in ALLOWED_ROOM_NUMBERS
            and (not subj.requiredRoomType or r.type.strip().lower() == subj.requiredRoomType.strip().lower())
        ]
        if "onsite" in modalities and not eligible_rooms:
            notes.append("No allowed physical room matches this subject's room requirements.")
        if best_total < req_minutes:
            notes.append("Faculty availability windows contain fewer total minutes than this subject requires.")
        if req_minutes >= data.min_session_minutes and best_block < data.min_session_minutes:
            notes.append("No available faculty block is long enough for the minimum split-session length.")
        if not notes:
            notes.append("Individual faculty windows may fit; review shared student, faculty, fixed-event, and room conflicts.")
        review.append({
            "subjectCode": subj.subjectCode,
            "facultyId": subj.faculty.facultyId,
            "requiredMinutes": req_minutes,
            "eligiblePhysicalRooms": eligible_rooms,
            "availabilityByModality": per_modality,
            "reviewNotes": notes,
        })
    return review


def optimize_schedule(data: ScopedScheduleData, time_limit_seconds: float = 35.0) -> OptimizationResult:
    """Build and solve the CP-SAT optimization problem with hard faculty availability walls."""
    slot_min = data.slot_minutes
    eff_windows = _effective_time_windows(data)

    win_start = min(w[0] for w in eff_windows.values())
    win_end = max(w[1] for w in eff_windows.values())

    for d in data.operating_days:
        for s_m, e_m, _ in _fixed_intervals_on_day(d, data):
            win_start = min(win_start, s_m)
            win_end = max(win_end, e_m)

    grid_origin = (win_start // slot_min) * slot_min
    total_slots = max(1, int(math.ceil((win_end - grid_origin) / slot_min)))

    def to_slot_floor(m: int) -> int:
        return max(0, min(total_slots, (m - grid_origin) // slot_min))

    def to_slot_ceil(m: int) -> int:
        return max(0, min(total_slots, int(math.ceil((m - grid_origin) / slot_min))))

    model = cp_model.CpModel()

    days = list(dict.fromkeys([*data.operating_days, *ALL_SCHEDULING_DAYS]))
    num_days = len(days)
    rooms = data.rooms
    num_rooms = len(rooms)
    faculty_list = data.faculties
    num_faculties = len(faculty_list)
    fac_idx_by_id = {f.facultyId.strip(): idx for idx, f in enumerate(faculty_list)}

    buffer_slots = max(0, int(math.ceil(data.transition_buffer_minutes / slot_min)))
    min_sess_slots = max(1, int(math.ceil(data.min_session_minutes / slot_min)))

    fixed_sessions: List[ScheduledSession] = []
    fixed_intervals_by_day_idx: Dict[int, List[Tuple[int, int, ScheduledSession]]] = {
        d_i: [] for d_i in range(num_days)
    }

    for d_idx, day in enumerate(days):
        for s_m, e_m, fx in _fixed_intervals_on_day(day, data):
            s_sl = to_slot_floor(s_m)
            e_sl = max(s_sl + 1, to_slot_ceil(e_m))
            fx_mod = normalize_modality(fx.modality)
            fs = ScheduledSession(
                subjectCode=fx.subjectCode or "FIXED",
                subjectName=fx.subjectName or "Fixed Event",
                day=day,
                startMinutes=s_m,
                endMinutes=e_m,
                startTime=_fmt_min(s_m),
                endTime=_fmt_min(e_m),
                durationMinutes=max(slot_min, e_m - s_m),
                modality=fx_mod,
                facultyId=fx.facultyId.strip(),
                facultyName=fx.facultyName.strip(),
                cohorts=[c.strip() for c in fx.cohorts if c.strip()],
                resourceId=fx.roomId or fx.roomNumber or "FIXED-ROOM",
                resourceLabel=fx.roomNumber or fx.roomId or "Fixed Location",
                isVirtual=(fx_mod == "online"),
                isFixed=True,
            )
            fixed_sessions.append(fs)
            fixed_intervals_by_day_idx[d_idx].append((s_sl, e_sl, fs))

    session_vars: List[Dict[str, Any]] = []
    split_balance_terms: List[cp_model.IntVar] = []
    preference_deviation_terms: List[cp_model.IntVar] = []
    max_balance_penalty = 0

    on_s, on_e = eff_windows.get("onsite", SCHOOL_ONSITE_WINDOW)
    off_s, off_e = eff_windows.get("online", SCHOOL_ONLINE_WINDOW)
    on_start_sl = to_slot_floor(on_s)
    on_end_sl = to_slot_ceil(on_e)
    off_start_sl = to_slot_floor(off_s)
    off_end_sl = to_slot_ceil(off_e)

    for s_idx, subj in enumerate(data.subjects):
        req_minutes = int(round(float(subj.weeklyHours) * 60))
        req_slots = max(0, int(round(req_minutes / slot_min)))
        if req_slots == 0:
            continue

        min_split_slots = min(min_sess_slots, req_slots)
        max_splits = max(1, min(3, req_slots // max(1, min_sess_slots)))

        group_indices: List[int] = []
        subj_cohorts = {c.strip() for c in subj.cohorts if c.strip()}
        assigned_fac_id = subj.faculty.facultyId.strip()

        valid_room_indices = [
            r_i for r_i, r in enumerate(rooms)
            if r.roomNumber.strip() in ALLOWED_ROOM_NUMBERS
            and (not subj.requiredRoomType or r.type.strip().lower() == subj.requiredRoomType.strip().lower())
            and (normalize_modality(r.type) != "online")
        ]

        # Precompute hard faculty availability slot ranges per day and modality
        subject_modes = _subject_modality_options(subj, data, eff_windows)
        subject_is_online = model.NewBoolVar(f"s{s_idx}_mod_online")
        if subject_modes == ["online"]:
            model.Add(subject_is_online == 1)
        elif subject_modes == ["onsite"]:
            model.Add(subject_is_online == 0)

        fac_day_onsite_slots: Dict[int, List[Tuple[int, int]]] = {}
        fac_day_online_slots: Dict[int, List[Tuple[int, int]]] = {}
        for d_idx, day_name in enumerate(days):
            os_wins = _faculty_windows_for_day_mod(assigned_fac_id, day_name, "onsite", data, eff_windows)
            ol_wins = _faculty_windows_for_day_mod(assigned_fac_id, day_name, "online", data, eff_windows)
            fac_day_onsite_slots[d_idx] = [
                (to_slot_ceil(w_s), to_slot_floor(w_e))
                for w_s, w_e in os_wins
                if to_slot_floor(w_e) - to_slot_ceil(w_s) >= min_split_slots
            ]
            fac_day_online_slots[d_idx] = [
                (to_slot_ceil(w_s), to_slot_floor(w_e))
                for w_s, w_e in ol_wins
                if to_slot_floor(w_e) - to_slot_ceil(w_s) >= min_split_slots
            ]

        for k in range(max_splits):
            prefix = f"s{s_idx}_k{k}"
            active = model.NewBoolVar(f"{prefix}_act")
            day_var = model.NewIntVar(0, max(0, num_days - 1), f"{prefix}_day")
            start_var = model.NewIntVar(0, max(0, total_slots - 1), f"{prefix}_st")
            dur_var = model.NewIntVar(0, req_slots, f"{prefix}_dur")
            end_var = model.NewIntVar(0, total_slots, f"{prefix}_en")
            is_online = subject_is_online

            model.Add(dur_var >= min_split_slots).OnlyEnforceIf(active)
            model.Add(dur_var == 0).OnlyEnforceIf(active.Not())
            model.Add(end_var == start_var + dur_var)
            model.Add(end_var <= total_slots)

            # Enforce school operating hours globally by modality whenever session is active
            model.Add(start_var >= on_start_sl).OnlyEnforceIf([active, is_online.Not()])
            model.Add(end_var <= on_end_sl).OnlyEnforceIf([active, is_online.Not()])
            model.Add(start_var >= off_start_sl).OnlyEnforceIf([active, is_online])
            model.Add(end_var <= off_end_sl).OnlyEnforceIf([active, is_online])

            fac_var = model.NewIntVar(0, max(0, num_faculties - 1), f"{prefix}_fac")
            if assigned_fac_id in fac_idx_by_id:
                model.Add(fac_var == fac_idx_by_id[assigned_fac_id]).OnlyEnforceIf(active)

            room_var = model.NewIntVar(0, max(0, num_rooms - 1), f"{prefix}_rm")
            onsite_active_any = model.NewBoolVar(f"{prefix}_osa")
            model.AddMinEquality(onsite_active_any, [active, is_online.Not()])

            room_lits_by_idx: Dict[int, cp_model.IntVar] = {}
            if valid_room_indices:
                r_lits = []
                for r_i in valid_room_indices:
                    rl = model.NewBoolVar(f"{prefix}_r{r_i}")
                    model.Add(room_var == r_i).OnlyEnforceIf(rl)
                    r_lits.append(rl)
                    room_lits_by_idx[r_i] = rl
                model.AddExactlyOne(r_lits).OnlyEnforceIf(onsite_active_any)
            else:
                # No physical rooms fit this subject -> cannot be scheduled onsite
                model.Add(is_online == 1).OnlyEnforceIf(active)

            day_lits: List[cp_model.IntVar] = []
            day_intervals: List[cp_model.IntervalVar] = []

            for d_idx, day_name in enumerate(days):
                d_lit = model.NewBoolVar(f"{prefix}_d{d_idx}")
                model.Add(day_var == d_idx).OnlyEnforceIf(d_lit)
                model.Add(day_var != d_idx).OnlyEnforceIf(d_lit.Not())
                day_lits.append(d_lit)

                on_day_active = model.NewBoolVar(f"{prefix}_d{d_idx}_a")
                model.AddMinEquality(on_day_active, [active, d_lit])

                iv = model.NewOptionalIntervalVar(start_var, dur_var, end_var, on_day_active, f"{prefix}_iv{d_idx}")
                day_intervals.append(iv)

                d_mod = data.day_modalities.get(day_name, "mixed")
                if not _day_is_allowed(day_name, "onsite") or not _day_allows_modality(d_mod, "onsite"):
                    model.Add(is_online == 1).OnlyEnforceIf(on_day_active)
                if not _day_is_allowed(day_name, "online") or not _day_allows_modality(d_mod, "online"):
                    model.Add(is_online == 0).OnlyEnforceIf(on_day_active)

                onsite_on_day = model.NewBoolVar(f"{prefix}_d{d_idx}_os")
                online_on_day = model.NewBoolVar(f"{prefix}_d{d_idx}_ol")
                model.AddMinEquality(onsite_on_day, [on_day_active, is_online.Not()])
                model.AddMinEquality(online_on_day, [on_day_active, is_online])

                # HARD WALL: Faculty availability per (day, modality, time range)
                os_slots = fac_day_onsite_slots[d_idx]
                ol_slots = fac_day_online_slots[d_idx]

                if not os_slots and not ol_slots:
                    model.Add(on_day_active == 0)
                else:
                    if not os_slots:
                        model.Add(onsite_on_day == 0)
                    elif len(os_slots) == 1:
                        w_s, w_e = os_slots[0]
                        model.Add(start_var >= w_s).OnlyEnforceIf(onsite_on_day)
                        model.Add(end_var <= w_e).OnlyEnforceIf(onsite_on_day)
                    else:
                        win_lits = []
                        for w_i, (w_s, w_e) in enumerate(os_slots):
                            wl = model.NewBoolVar(f"{prefix}_d{d_idx}_osw{w_i}")
                            model.Add(start_var >= w_s).OnlyEnforceIf(wl)
                            model.Add(end_var <= w_e).OnlyEnforceIf(wl)
                            win_lits.append(wl)
                        model.AddExactlyOne(win_lits).OnlyEnforceIf(onsite_on_day)

                    if not ol_slots:
                        model.Add(online_on_day == 0)
                    elif len(ol_slots) == 1:
                        w_s, w_e = ol_slots[0]
                        model.Add(start_var >= w_s).OnlyEnforceIf(online_on_day)
                        model.Add(end_var <= w_e).OnlyEnforceIf(online_on_day)
                    else:
                        win_lits = []
                        for w_i, (w_s, w_e) in enumerate(ol_slots):
                            wl = model.NewBoolVar(f"{prefix}_d{d_idx}_olw{w_i}")
                            model.Add(start_var >= w_s).OnlyEnforceIf(wl)
                            model.Add(end_var <= w_e).OnlyEnforceIf(wl)
                            win_lits.append(wl)
                        model.AddExactlyOne(win_lits).OnlyEnforceIf(online_on_day)

                for fx_s_sl, fx_e_sl, fs in fixed_intervals_by_day_idx.get(d_idx, []):
                    # Every fixed event is attended by all students, so it blocks every class.
                    bef = model.NewBoolVar(f"{prefix}_d{d_idx}_bf_{fx_s_sl}")
                    aft = model.NewBoolVar(f"{prefix}_d{d_idx}_af_{fx_s_sl}")
                    model.AddBoolOr([bef, aft]).OnlyEnforceIf(on_day_active)
                    bef_active = model.NewBoolVar(f"{prefix}_d{d_idx}_bfa_{fx_s_sl}")
                    aft_active = model.NewBoolVar(f"{prefix}_d{d_idx}_afa_{fx_s_sl}")
                    model.AddMinEquality(bef_active, [bef, on_day_active])
                    model.AddMinEquality(aft_active, [aft, on_day_active])
                    model.Add(end_var <= fx_s_sl).OnlyEnforceIf(bef_active)
                    model.Add(start_var >= fx_e_sl).OnlyEnforceIf(aft_active)

                    fx_online = normalize_modality(fs.modality) == "online"
                    changes_modality = model.NewBoolVar(f"{prefix}_d{d_idx}_fxdm_{fx_s_sl}")
                    model.Add(is_online != int(fx_online)).OnlyEnforceIf(changes_modality)
                    model.Add(is_online == int(fx_online)).OnlyEnforceIf(changes_modality.Not())
                    tr_before = model.NewBoolVar(f"{prefix}_d{d_idx}_fxtb_{fx_s_sl}")
                    tr_after = model.NewBoolVar(f"{prefix}_d{d_idx}_fxta_{fx_s_sl}")
                    model.AddBoolOr([tr_before, tr_after]).OnlyEnforceIf([on_day_active, changes_modality])
                    tr_before_active = model.NewBoolVar(f"{prefix}_d{d_idx}_fxtba_{fx_s_sl}")
                    tr_after_active = model.NewBoolVar(f"{prefix}_d{d_idx}_fxtaa_{fx_s_sl}")
                    model.AddMinEquality(tr_before_active, [tr_before, on_day_active, changes_modality])
                    model.AddMinEquality(tr_after_active, [tr_after, on_day_active, changes_modality])
                    model.Add(end_var + buffer_slots <= fx_s_sl).OnlyEnforceIf(tr_before_active)
                    model.Add(start_var >= fx_e_sl + buffer_slots).OnlyEnforceIf(tr_after_active)

                    if not fs.isVirtual and room_lits_by_idx:
                        fx_res_tokens = {
                            t.strip() for t in (fs.resourceId, fs.resourceLabel) if t and t.strip()
                        }
                        for r_i, rl in room_lits_by_idx.items():
                            r_rec = rooms[r_i]
                            r_tokens = {
                                t.strip() for t in (r_rec.roomId, r_rec.roomNumber) if t and t.strip()
                            }
                            if fx_res_tokens & r_tokens:
                                in_rm_day = model.NewBoolVar(f"{prefix}_d{d_idx}_r{r_i}_fx_{fx_s_sl}")
                                model.AddMinEquality(in_rm_day, [onsite_on_day, rl])
                                r_bef = model.NewBoolVar(f"{prefix}_d{d_idx}_r{r_i}_rbf_{fx_s_sl}")
                                r_aft = model.NewBoolVar(f"{prefix}_d{d_idx}_r{r_i}_raf_{fx_s_sl}")
                                model.AddBoolOr([r_bef, r_aft]).OnlyEnforceIf(in_rm_day)
                                r_bef_active = model.NewBoolVar(f"{prefix}_d{d_idx}_r{r_i}_rbfa_{fx_s_sl}")
                                r_aft_active = model.NewBoolVar(f"{prefix}_d{d_idx}_r{r_i}_rafa_{fx_s_sl}")
                                model.AddMinEquality(r_bef_active, [r_bef, in_rm_day])
                                model.AddMinEquality(r_aft_active, [r_aft, in_rm_day])
                                model.Add(end_var <= fx_s_sl).OnlyEnforceIf(r_bef_active)
                                model.Add(start_var >= fx_e_sl).OnlyEnforceIf(r_aft_active)

            model.AddExactlyOne(day_lits).OnlyEnforceIf(active)

            session_vars.append(
                {
                    "subj_idx": s_idx,
                    "split_idx": k,
                    "subj": subj,
                    "fac_id": assigned_fac_id,
                    "cohorts": subj_cohorts,
                    "active": active,
                    "day": day_var,
                    "day_lits": day_lits,
                    "day_intervals": day_intervals,
                    "start": start_var,
                    "end": end_var,
                    "dur": dur_var,
                    "is_online": is_online,
                    "fac": fac_var,
                    "room": room_var,
                }
            )
            group_indices.append(len(session_vars) - 1)

        if group_indices:
            model.Add(sum(session_vars[i]["dur"] for i in group_indices) == req_slots)
            for g_pos in range(len(group_indices) - 1):
                i_a = group_indices[g_pos]
                i_b = group_indices[g_pos + 1]
                model.Add(session_vars[i_a]["active"] >= session_vars[i_b]["active"])
            for a_pos in range(len(group_indices)):
                for b_pos in range(a_pos + 1, len(group_indices)):
                    i_a = group_indices[a_pos]
                    i_b = group_indices[b_pos]
                    both_active = model.NewBoolVar(f"s{s_idx}_bal_{a_pos}_{b_pos}_act")
                    model.AddMinEquality(
                        both_active,
                        [session_vars[i_a]["active"], session_vars[i_b]["active"]],
                    )
                    difference = model.NewIntVar(0, req_slots, f"s{s_idx}_bal_{a_pos}_{b_pos}_diff")
                    model.AddAbsEquality(
                        difference,
                        session_vars[i_a]["dur"] - session_vars[i_b]["dur"],
                    )
                    penalty = model.NewIntVar(0, req_slots, f"s{s_idx}_bal_{a_pos}_{b_pos}_pen")
                    model.Add(penalty == difference).OnlyEnforceIf(both_active)
                    model.Add(penalty == 0).OnlyEnforceIf(both_active.Not())
                    split_balance_terms.append(penalty)
                    max_balance_penalty += req_slots

            if subj.preferredSessions is not None:
                actual_count = model.NewIntVar(0, len(group_indices), f"s{s_idx}_session_count")
                model.Add(actual_count == sum(session_vars[i]["active"] for i in group_indices))
                preferred_count = int(subj.preferredSessions)
                count_deviation = model.NewIntVar(
                    0, max(len(group_indices), preferred_count), f"s{s_idx}_session_deviation"
                )
                model.AddAbsEquality(count_deviation, actual_count - preferred_count)
                preference_deviation_terms.append(count_deviation)

    for d_idx in range(num_days):
        by_fac: Dict[str, List[cp_model.IntervalVar]] = {}
        by_coh: Dict[str, List[cp_model.IntervalVar]] = {}
        for sv in session_vars:
            iv = sv["day_intervals"][d_idx]
            if sv["fac_id"]:
                by_fac.setdefault(sv["fac_id"], []).append(iv)
            for c_name in sv["cohorts"]:
                by_coh.setdefault(c_name, []).append(iv)

        for ivs in by_fac.values():
            if len(ivs) > 1:
                model.AddNoOverlap(ivs)
        for ivs in by_coh.values():
            if len(ivs) > 1:
                model.AddNoOverlap(ivs)

    n_sess = len(session_vars)
    for i in range(n_sess):
        sa = session_vars[i]
        for j in range(i + 1, n_sess):
            sb = session_vars[j]
            same_fac = bool(sa["fac_id"] and sb["fac_id"] and sa["fac_id"] == sb["fac_id"])
            shared_c = bool(sa["cohorts"] & sb["cohorts"])
            need_actor_buf = (same_fac or shared_c) and buffer_slots > 0
            need_room_chk = num_rooms > 0
            if not need_actor_buf and not need_room_chk:
                continue

            diff_mod: Optional[cp_model.IntVar] = None
            if need_actor_buf:
                diff_mod = model.NewBoolVar(f"dm_{i}_{j}")
                model.Add(sa["is_online"] != sb["is_online"]).OnlyEnforceIf(diff_mod)
                model.Add(sa["is_online"] == sb["is_online"]).OnlyEnforceIf(diff_mod.Not())

            for d_idx in range(num_days):
                both_on_day = model.NewBoolVar(f"bd_{d_idx}_{i}_{j}")
                model.AddMinEquality(
                    both_on_day, [sa["active"], sb["active"], sa["day_lits"][d_idx], sb["day_lits"][d_idx]]
                )

                if need_actor_buf and diff_mod is not None:
                    ab = model.NewBoolVar(f"ab_{d_idx}_{i}_{j}")
                    ba = model.NewBoolVar(f"ba_{d_idx}_{i}_{j}")
                    model.AddBoolOr([ab, ba]).OnlyEnforceIf(both_on_day)

                    abd = model.NewBoolVar(f"abd_{d_idx}_{i}_{j}")
                    bad = model.NewBoolVar(f"bad_{d_idx}_{i}_{j}")
                    model.AddMinEquality(abd, [ab, diff_mod, both_on_day])
                    model.AddMinEquality(bad, [ba, diff_mod, both_on_day])
                    model.Add(sb["start"] >= sa["end"] + buffer_slots).OnlyEnforceIf(abd)
                    model.Add(sa["start"] >= sb["end"] + buffer_slots).OnlyEnforceIf(bad)

                if need_room_chk:
                    both_onsite = model.NewBoolVar(f"bo_{d_idx}_{i}_{j}")
                    model.AddMinEquality(
                        both_onsite, [both_on_day, sa["is_online"].Not(), sb["is_online"].Not()]
                    )

                    same_room = model.NewBoolVar(f"sr_{d_idx}_{i}_{j}")
                    model.Add(sa["room"] == sb["room"]).OnlyEnforceIf(same_room)
                    model.Add(sa["room"] != sb["room"]).OnlyEnforceIf(same_room.Not())

                    bosr = model.NewBoolVar(f"bosr_{d_idx}_{i}_{j}")
                    model.AddMinEquality(bosr, [both_onsite, same_room])

                    r_ab = model.NewBoolVar(f"rab_{d_idx}_{i}_{j}")
                    r_ba = model.NewBoolVar(f"rba_{d_idx}_{i}_{j}")
                    model.AddBoolOr([r_ab, r_ba]).OnlyEnforceIf(bosr)
                    r_ab_active = model.NewBoolVar(f"raba_{d_idx}_{i}_{j}")
                    r_ba_active = model.NewBoolVar(f"rbaa_{d_idx}_{i}_{j}")
                    model.AddMinEquality(r_ab_active, [r_ab, bosr])
                    model.AddMinEquality(r_ba_active, [r_ba, bosr])
                    model.Add(sa["end"] <= sb["start"]).OnlyEnforceIf(r_ab_active)
                    model.Add(sb["end"] <= sa["start"]).OnlyEnforceIf(r_ba_active)

    session_count_weight = max_balance_penalty + 1
    preference_weight = len(session_vars) * session_count_weight + max_balance_penalty + 1
    model.Minimize(
        preference_weight * sum(preference_deviation_terms)
        + session_count_weight * sum(s["active"] for s in session_vars)
        + sum(split_balance_terms)
    )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_seconds)
    solver.parameters.num_search_workers = 8

    raw_status = solver.Solve(model)
    status_name = solver.StatusName(raw_status)

    scheduled_sessions: List[ScheduledSession] = []
    if raw_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        scheduled_sessions.extend(fixed_sessions)
        for sv in session_vars:
            if solver.Value(sv["active"]) == 1:
                subj: SubjectRecord = sv["subj"]
                d_idx = int(solver.Value(sv["day"]))
                s_sl = int(solver.Value(sv["start"]))
                e_sl = int(solver.Value(sv["end"]))
                is_onl = bool(solver.Value(sv["is_online"]) == 1)
                f_idx = int(solver.Value(sv["fac"]))
                fac_obj = faculty_list[f_idx] if 0 <= f_idx < num_faculties else None
                fac_id = subj.faculty.facultyId.strip() or (fac_obj.facultyId if fac_obj else "")
                fac_name = subj.faculty.name.strip() or (fac_obj.name if fac_obj else fac_id)

                s_mins = grid_origin + s_sl * slot_min
                e_mins = grid_origin + e_sl * slot_min

                if is_onl:
                    res_id = "ZOOM"
                    res_label = "Zoom"
                else:
                    r_idx = int(solver.Value(sv["room"]))
                    rm = rooms[r_idx] if 0 <= r_idx < num_rooms else None
                    res_id = rm.roomId if rm else f"ROOM-{r_idx+1:02d}"
                    res_label = rm.roomNumber or rm.roomId if rm else res_id

                scheduled_sessions.append(
                    ScheduledSession(
                        subjectCode=subj.subjectCode,
                        subjectName=subj.subjectName,
                        day=days[d_idx],
                        startMinutes=s_mins,
                        endMinutes=e_mins,
                        startTime=_fmt_min(s_mins),
                        endTime=_fmt_min(e_mins),
                        durationMinutes=e_mins - s_mins,
                        modality="online" if is_onl else "onsite",
                        facultyId=fac_id,
                        facultyName=fac_name,
                        cohorts=[c.strip() for c in subj.cohorts if c.strip()],
                        resourceId=res_id,
                        resourceLabel=res_label,
                        isVirtual=is_onl,
                        isFixed=False,
                    )
                )

    validation = verify_schedule(scheduled_sessions, data)

    candidate_sessions_by_subject: Dict[str, List[ScheduledSession]] = {}
    for session in scheduled_sessions:
        if not session.isFixed:
            candidate_sessions_by_subject.setdefault(session.subjectCode, []).append(session)
    session_plan = {
        subj.subjectCode: {
            "preferredSessions": subj.preferredSessions,
            "scheduledSessions": len(candidate_sessions_by_subject.get(subj.subjectCode, [])),
            "sessionDurationsMinutes": sorted(
                s.durationMinutes for s in candidate_sessions_by_subject.get(subj.subjectCode, [])
            ),
        }
        for subj in data.subjects
    }
    raw_schedule_count = sum(1 for s in scheduled_sessions if not s.isFixed)
    final_status = "SCHEDULED"
    if raw_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        final_status = "NO_VALID_SCHEDULE"
    elif not validation["valid"]:
        final_status = "INVALID_SCHEDULE"
    if final_status != "SCHEDULED":
        scheduled_sessions = []

    schedule_by_day: Dict[str, List[ScheduledSession]] = {d: [] for d in days}
    for sess in scheduled_sessions:
        schedule_by_day.setdefault(sess.day, []).append(sess)
    for d in schedule_by_day:
        schedule_by_day[d].sort(key=lambda x: (x.startMinutes, x.endMinutes, x.subjectCode))

    diagnostics = {
        "slotMinutes": slot_min,
        "totalSlots": total_slots,
        "operatingDays": days,
        "subjectCount": len(data.subjects),
        "sessionPlanBySubject": session_plan,
        "modalityOptionsBySubject": {
            s.subjectCode: _subject_modality_options(s, data, eff_windows)
            for s in data.subjects
        },
        "fixedEventCount": len(fixed_sessions),
        "scheduledSessionCount": sum(1 for s in scheduled_sessions if not s.isFixed),
        "candidateScheduledSessionCount": raw_schedule_count,
        "finalStatus": final_status,
        "wallTimeSeconds": round(solver.WallTime(), 4),
    }
    if final_status != "SCHEDULED":
        diagnostics["unresolvedSubjects"] = [s.subjectCode for s in data.subjects]
        diagnostics["subjectAvailabilityReview"] = _availability_review(data)
        diagnostics["conflictReport"] = list(validation.get("errors", []))
        if raw_status == cp_model.INFEASIBLE:
            diagnostics["conflictReport"].append(
                "No complete timetable satisfies all hard scheduling rules. Review faculty availability, "
                "student conflicts, fixed events, and room constraints."
            )
        elif raw_status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            diagnostics["conflictReport"].append(
                f"The solver ended with status {status_name} before finding a complete feasible timetable."
            )

    obj_val: Optional[float] = None
    if raw_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        obj_val = float(solver.ObjectiveValue())

    return OptimizationResult(
        userId=data.user_id,
        classScheduleId=data.class_schedule_id,
        solverStatus=status_name,
        objectiveValue=obj_val,
        scheduleByDay=schedule_by_day,
        validation=validation,
        diagnostics=diagnostics,
    )
