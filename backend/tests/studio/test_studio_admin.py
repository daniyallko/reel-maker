import sqlite3
from contextlib import closing

import pytest

from app.studio_admin import backup, timing_report, verify_backup


def test_backup_reopens_and_detects_changed_media(tmp_path):
    live = tmp_path / "data"
    live.mkdir()
    (live / "frame.webp").write_bytes(b"fixture artwork")
    with closing(sqlite3.connect(live / "projects.sqlite3")) as db, db:
        db.execute("CREATE TABLE fixture (text)")
        db.execute("INSERT INTO fixture VALUES ('kept')")

    snapshot = tmp_path / "backup"
    assert backup(live, snapshot) == 2
    assert verify_backup(snapshot) == 2
    with closing(sqlite3.connect(snapshot / "data" / "projects.sqlite3")) as db:
        assert db.execute("SELECT text FROM fixture").fetchone() == ("kept",)

    (snapshot / "data" / "frame.webp").write_bytes(b"changed")
    with pytest.raises(ValueError, match="frame.webp"):
        verify_backup(snapshot)


def test_timing_report_separates_queue_and_execution(tmp_path):
    project = tmp_path / "fixture"
    project.mkdir()
    (project / "generation-attempts.jsonl").write_text('{"status":"complete","total_seconds":12}\n')
    (project / "model-timing.jsonl").write_text(
        '{"stage":"plan","cached":false,"queue_seconds":2,"provider_queue_seconds":3,"elapsed_seconds":9}\n'
        '{"stage":"plan","cached":true,"elapsed_seconds":0}\n'
        '{"stage":"claim_review","error":"AntigravityError","category":"timeout","elapsed_seconds":60}\n')
    (project / "output").mkdir()
    (project / "output/export-timing.jsonl").write_text('{"queue_seconds":45,"encode_seconds":7,"qa_seconds":2}\n')
    report = timing_report(tmp_path)
    assert report["completed_attempts"] == 1
    assert report["seconds"]["plan:queue"] == {"count": 1, "median": 5.0, "p95": 5.0, "total": 5.0}
    assert report["model_outcomes"]["plan"] == {"cached": 1, "completed": 1}
    assert report["model_outcomes"]["claim_review"] == {"timeout": 1}
    assert report["seconds"]["plan:execution"]["median"] == 4.0
    assert report["seconds"]["export:queue"]["median"] == 45.0
    assert report["seconds"]["export:encode"]["p95"] == 7.0
