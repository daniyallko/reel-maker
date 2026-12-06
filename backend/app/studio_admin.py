"""Operator actions for project migration and local backups."""
import argparse
import hashlib
import json
import shutil
import sqlite3
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from math import ceil
from pathlib import Path
from statistics import median

from app.config import get_settings
from app.project_access import ProjectAccess, actor_id
from app.studio.cleanup import cleanup_stills, cleanup_storage


def _digest(path: Path) -> str:
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


def backup(root: Path, destination: Path) -> int:
    root, destination = root.resolve(), destination.resolve()
    if destination.exists() or destination.is_relative_to(root):
        raise ValueError("Choose a new backup directory outside the active data directory.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".reel-backup-") as scratch:
        snapshot = Path(scratch) / "snapshot"
        snapshot.mkdir()
        entries = []
        for source in sorted(root.rglob("*")):
            if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(root):
                continue
            if source.name.endswith(("-wal", "-shm", "-journal")):
                continue
            relative = source.relative_to(root)
            copy = snapshot / "data" / relative
            copy.parent.mkdir(parents=True, exist_ok=True)
            if source.suffix == ".sqlite3":
                with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as original, \
                        closing(sqlite3.connect(copy)) as target:
                    original.backup(target)
            else:
                shutil.copy2(source, copy)
            entries.append({"path": relative.as_posix(), "sha256": _digest(copy)})
        (snapshot / "manifest.json").write_text(json.dumps({"version": 1, "files": entries}, indent=2), encoding="utf-8")
        snapshot.rename(destination)
        return len(entries)


def verify_backup(destination: Path) -> int:
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != 1:
        raise ValueError("Unsupported backup manifest.")
    data = (destination / "data").resolve()
    for item in manifest["files"]:
        path = (data / item["path"]).resolve()
        if not path.is_relative_to(data) or not path.is_file() or _digest(path) != item["sha256"]:
            raise ValueError(f"Backup file is missing or has changed: {item['path']}")
    return len(manifest["files"])


def expired_stills(root: Path, days: int, apply: bool) -> int:
    return cleanup_stills(root, days, apply).files


def timing_report(root: Path) -> dict:
    durations = defaultdict(list)
    outcomes = defaultdict(Counter)
    completed = failed = 0
    for path in root.glob("*/generation-attempts.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                attempt = json.loads(line)
            except ValueError:
                continue
            if attempt.get("status") == "complete":
                completed += 1
                durations["generation"].append(float(attempt["total_seconds"]))
            elif attempt.get("status") == "failed":
                failed += 1
    for path in root.glob("*/model-timing.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            stage = row.get("stage")
            if not stage:
                continue
            if row.get("error") or row.get("validation_error"):
                outcomes[stage][row.get("category") or ("validation" if row.get("validation_error") else "error")] += 1
                if isinstance(row.get("elapsed_seconds"), (int, float)):
                    durations[f"{stage}:failed"].append(row["elapsed_seconds"])
            elif row.get("cached") is True:
                outcomes[stage]["cached"] += 1
            if row.get("cached") is False:
                outcomes[stage]["completed"] += 1
                wait = row.get("queue_seconds", 0) + row.get("provider_queue_seconds", 0)
                durations[f"{row['stage']}:queue"].append(float(wait))
                durations[f"{row['stage']}:execution"].append(max(0, float(row["elapsed_seconds"]) - wait))
    for path in root.glob("*/output/export-timing.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            for stage in ("queue", "prepare", "encode", "qa", "elapsed"):
                seconds = row.get(f"{stage}_seconds")
                if isinstance(seconds, (float, int)) and seconds >= 0:
                    durations[f"export:{stage}"].append(seconds)
    return {"completed_attempts": completed, "failed_attempts": failed,
            "model_outcomes": {stage: dict(counts) for stage, counts in sorted(outcomes.items())}, "seconds": {
        stage: {"count": len(values), "median": round(median(values), 2),
                "total": round(sum(values), 2),
                "p95": round(sorted(values)[ceil(len(values) * .95) - 1], 2)}
        for stage, values in sorted(durations.items())
    }}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    assign = commands.add_parser("assign-project")
    assign.add_argument("project_id")
    assign.add_argument("subject")
    assign.add_argument("--pipeline", choices=["studio", "trailer"], default="studio")
    for command in ("backup", "verify-backup"):
        commands.add_parser(command).add_argument("destination", type=Path)
    expire = commands.add_parser("expire-stills")
    expire.add_argument("--days", type=int, default=30)
    expire.add_argument("--apply", action="store_true")
    cleanup = commands.add_parser("cleanup", help="Preview files eligible for the 24-hour storage cleanup.")
    cleanup.add_argument("--apply", action="store_true", help="Delete the eligible files.")
    commands.add_parser("timing-report")
    options = parser.parse_args()
    settings = get_settings()
    if options.command == "assign-project":
        issuer = (settings.access_team_domain or "").rstrip("/")
        project = settings.data_dir / options.project_id
        if not issuer or not project.is_dir():
            parser.error("Set the dashboard issuer and choose an existing project.")
        access = ProjectAccess(settings.data_dir / ".studio-state" / "projects.sqlite3")
        access.register(options.project_id, options.pipeline, actor_id(issuer, options.subject))
        print("Project assigned.")
    elif options.command == "backup":
        print(f"Backed up {backup(settings.data_dir, options.destination)} files.")
    elif options.command == "verify-backup":
        print(f"Verified {verify_backup(options.destination)} files.")
    elif options.command == "timing-report":
        print(json.dumps(timing_report(settings.data_dir), indent=2))
    elif options.command == "cleanup":
        result = cleanup_storage(settings.data_dir, apply=options.apply)
        action = "removed" if options.apply else "eligible for removal"
        print(f"{result.files} files {action} ({result.bytes:,} bytes). {result.failures} file errors.")
        if result.failures:
            raise SystemExit(1)
    else:
        if options.days < 1:
            parser.error("--days must be at least 1.")
        count = expired_stills(settings.data_dir, options.days, options.apply)
        print(f"{count} thumbnails {'removed' if options.apply else 'eligible for removal'}.")


if __name__ == "__main__":
    main()
