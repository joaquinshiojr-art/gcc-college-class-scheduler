from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Tuple

from scheduler_engine import OptimizationResult


def export_schedule_outputs(result: OptimizationResult, output_dir: Path) -> Tuple[Path, Path]:
    """Sort weekdays Monday–Saturday and sessions by start time in each export."""
    output_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    weekday_order = {
        day: index
        for index, day in enumerate(
            ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        )
    }
    ordered_days = sorted(
        result.scheduleByDay,
        key=lambda day: (weekday_order.get(day.casefold(), len(weekday_order)), day.casefold()),
    )
    sorted_days: Dict[str, list] = {}
    for day in ordered_days:
        sessions = result.scheduleByDay[day]
        ordered = sorted(sessions, key=lambda s: (s.startMinutes, s.endMinutes, s.subjectCode))
        sorted_days[day] = [asdict(s) for s in ordered]

    payload = {
        "userId": result.userId,
        "classScheduleId": result.classScheduleId,
        "generatedAt": generated_at,
        "solverStatus": result.solverStatus,
        "objectiveValue": result.objectiveValue,
        "schedule": sorted_days,
        "validation": result.validation,
        "diagnostics": result.diagnostics,
    }

    json_path = output_dir / "schedule_output.json"
    with json_path.open("w", encoding="utf-8") as jf:
        json.dump(payload, jf, indent=2)

    lines = [
        f"CLASS SCHEDULE REPORT — userId: {result.userId} | classScheduleId: {result.classScheduleId}",
        f"Generated At: {generated_at}",
        f"Solver Status: {result.solverStatus}",
        f"Validation Passed: {result.validation.get('valid', False)}",
        "=" * 72,
    ]

    for day, items in sorted_days.items():
        lines.append(f"\n[{day}]")
        if not items:
            lines.append("  (No sessions scheduled)")
            continue
        for item in items:
            tag = "FIXED" if item["isFixed"] else item["modality"].upper()
            cohorts_str = ", ".join(item["cohorts"]) if item["cohorts"] else "N/A"
            fac_str = f"{item['facultyName']} ({item['facultyId']})" if item["facultyId"] else "N/A"
            lines.append(
                f"  {item['startTime']} - {item['endTime']} ({item['durationMinutes']}m) | "
                f"{item['subjectCode']} - {item['subjectName']} | [{tag}] | "
                f"Room/Channel: {item['resourceLabel']} | Faculty: {fac_str} | Cohorts: {cohorts_str}"
            )

    if result.validation.get("errors"):
        lines.append("\nVALIDATION ERRORS:")
        for err in result.validation["errors"]:
            lines.append(f"  - {err}")

    if result.validation.get("warnings"):
        lines.append("\nVALIDATION WARNINGS:")
        for warn in result.validation["warnings"]:
            lines.append(f"  - {warn}")

    txt_path = output_dir / "schedule_output.txt"
    with txt_path.open("w", encoding="utf-8") as tf:
        tf.write("\n".join(lines) + "\n")

    return txt_path, json_path
