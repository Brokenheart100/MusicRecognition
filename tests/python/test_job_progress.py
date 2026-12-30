import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "runtime"))
from job_progress import PREFIX, audiveris_step_percent, report, reset


@pytest.fixture(autouse=True)
def _reset_progress():
    reset()
    yield
    reset()


def test_report_is_silent_unless_worker_enables_it(monkeypatch, capsys):
    monkeypatch.delenv("MUSICRECOGNITION_PROGRESS", raising=False)
    report(42, "clef-scan")
    assert capsys.readouterr().out == ""


def test_report_is_monotonic_rounded_and_never_reaches_100_while_running(monkeypatch, capsys):
    monkeypatch.setenv("MUSICRECOGNITION_PROGRESS", "1")
    report(37.6, "clef-scan")
    report(20, "older")
    report(150, "too-high")
    report(100, "still-running")
    lines = [line for line in capsys.readouterr().out.splitlines() if line]
    payloads = [json.loads(line[len(PREFIX):]) for line in lines]
    assert all(line.startswith(PREFIX) for line in lines)
    assert payloads == [
        {"percent": 38, "stage": "clef-scan"},
        {"percent": 99, "stage": "too-high"},
    ]


def test_audiveris_steps_map_to_the_fixed_recognition_window():
    load = "INFO  [engine-input]            StepMonitoring 98   | LOAD"
    page = "INFO  [engine-input]            StepMonitoring 98   | PAGE"
    unknown = "INFO  [engine-input]            StepMonitoring 98   | SOMETHING_NEW"
    other = "INFO  [engine-input]                  Book 2565 | Stored /book.xml"
    assert audiveris_step_percent(load, 4.0, 23.0) == (5, "load")
    assert audiveris_step_percent(page, 4.0, 23.0) == (23, "page")
    assert audiveris_step_percent(unknown, 4.0, 23.0) is None
    assert audiveris_step_percent(other, 4.0, 23.0) is None
