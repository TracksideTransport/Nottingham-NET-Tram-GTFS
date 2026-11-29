#!/usr/bin/env python3
"""Read a MobilityData gtfs-validator report and fail on ERROR-severity notices.

Warnings are allowed. The official CLI exits 0 even when the feed has errors,
so CI must inspect report.json itself.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path


def _load(path: Path) -> dict:
    if not path.is_file():
        raise SystemExit(f"validator report not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _counts(report: dict) -> tuple[Counter, Counter]:
    """Return (instances_by_severity, types_by_severity)."""
    instances: Counter = Counter()
    types: Counter = Counter()
    by_code: dict[str, list[tuple[str, int]]] = {}
    for notice in report.get("notices") or []:
        severity = str(notice.get("severity") or "UNKNOWN")
        code = str(notice.get("code") or "unknown")
        total = int(notice.get("totalNotices") or 0)
        instances[severity] += total
        types[severity] += 1
        by_code.setdefault(severity, []).append((code, total))
    return instances, types, by_code


def _system_error_count(payload: dict) -> int:
    notices = payload.get("notices") or []
    return sum(int(n.get("totalNotices") or 1) for n in notices)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="path to report.json")
    parser.add_argument(
        "--system-errors",
        type=Path,
        default=None,
        help="path to system_errors.json (optional)",
    )
    parser.add_argument("--feed", default="", help="label for the zip that was validated")
    args = parser.parse_args(argv)

    report = _load(args.report)
    instances, types, by_code = _counts(report)
    errors = instances.get("ERROR", 0)
    warnings = instances.get("WARNING", 0)
    infos = instances.get("INFO", 0)
    system_errors = 0
    if args.system_errors:
        system_errors = _system_error_count(_load(args.system_errors))

    summary = report.get("summary") or {}
    version = summary.get("validatorVersion") or "unknown"
    feed_info = summary.get("feedInfo") or {}
    lines = [
        "## GTFS validator",
        "",
        f"- Validator: MobilityData gtfs-validator {version}",
        f"- Feed: `{args.feed or summary.get('gtfsInput') or 'unknown'}`",
        f"- Country code: {summary.get('countryCode') or 'n/a'}",
        f"- Date: {summary.get('dateForValidation') or 'n/a'}",
        f"- Publisher: {feed_info.get('publisherName') or 'n/a'}",
        f"- Service window: {feed_info.get('feedServiceWindowStart') or '?'} to {feed_info.get('feedServiceWindowEnd') or '?'}",
        "",
        f"- **Errors:** {errors} ({types.get('ERROR', 0)} notice type(s))",
        f"- **Warnings:** {warnings} ({types.get('WARNING', 0)} notice type(s))",
        f"- Info: {infos}",
        f"- Validator system errors: {system_errors}",
        "",
    ]
    if by_code.get("ERROR"):
        lines.append("### Errors")
        for code, total in by_code["ERROR"]:
            lines.append(f"- `{code}` × {total}")
        lines.append("")
    if by_code.get("WARNING"):
        lines.append("### Warnings (allowed)")
        for code, total in by_code["WARNING"]:
            lines.append(f"- `{code}` × {total}")
        lines.append("")

    if errors or system_errors:
        lines.append(
            "The job failed because the report contains ERROR-severity notices "
            "or the validator itself reported a system error. Warnings alone do not fail CI."
        )
    else:
        lines.append("No ERROR-severity notices. Warnings are allowed.")

    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(text)

    if system_errors:
        return 1
    if errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
