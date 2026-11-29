"""Unit tests for the MobilityData report summariser (synthetic reports only)."""

from __future__ import annotations

import json
from pathlib import Path

from tools.summarise_gtfs_report import main


def _write(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_warnings_only_pass(tmp_path: Path, capsys) -> None:
    report = _write(
        tmp_path / "report.json",
        {
            "summary": {"validatorVersion": "8.0.1", "countryCode": "GB", "dateForValidation": "2026-11-29"},
            "notices": [
                {"code": "stop_without_stop_time", "severity": "WARNING", "totalNotices": 5},
            ],
        },
    )
    system_errors = _write(tmp_path / "system_errors.json", {"notices": []})
    assert main(["--report", str(report), "--system-errors", str(system_errors), "--feed", "sample.zip"]) == 0
    out = capsys.readouterr().out
    assert "**Errors:** 0" in out
    assert "**Warnings:** 5" in out
    assert "`stop_without_stop_time` × 5" in out


def test_error_severity_fails(tmp_path: Path) -> None:
    report = _write(
        tmp_path / "report.json",
        {
            "summary": {"validatorVersion": "8.0.1"},
            "notices": [
                {"code": "unknown_column", "severity": "WARNING", "totalNotices": 1},
                {"code": "missing_required_file", "severity": "ERROR", "totalNotices": 2},
            ],
        },
    )
    assert main(["--report", str(report), "--feed", "bad.zip"]) == 1


def test_system_errors_fail_the_job(tmp_path: Path) -> None:
    report = _write(tmp_path / "report.json", {"summary": {}, "notices": []})
    system_errors = _write(
        tmp_path / "system_errors.json",
        {"notices": [{"code": "runtime_exception", "severity": "ERROR", "totalNotices": 1}]},
    )
    assert main(["--report", str(report), "--system-errors", str(system_errors)]) == 1
