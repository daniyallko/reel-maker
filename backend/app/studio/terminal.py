"""Durable, project-scoped execution events for the editor's read-only terminal."""
import asyncio
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

ANSI = re.compile(r"\x1b(?:\][^\x07]*(?:\x07|\x1b\\)|\[[0-?]*[ -/]*[@-~])")
SECRET = re.compile(
    r"(?i)((?:[\w-]*(?:token|secret|password|api[_-]?key|authorization)[\w-]*)"
    r"[\x22\x27]?\s*[:=]\s*(?:\x22[^\x22\r\n]*\x22|\x27[^\x27\r\n]*\x27|[^\s,}\x22\x27]+)|"
    r"\b(?:AIza[\w-]{12,}|sk-[\w-]{12,}|gh[pousr]_[\w-]{12,}|eyJ[\w.-]{20,}))"
)
BEARER = re.compile(r"(?i)\bbearer\s+[^\s,}\x22\x27]+")
PATH = re.compile(r"(?<![:/\w])(?:/[^\s/:]+/[^\s]+|[A-Za-z]:\\[^\s]+)")
MAX_ENTRIES = 2500
TTL_SECONDS = 24 * 60 * 60
_context = ContextVar("studio_terminal", default=None)


def redact(text: str) -> str:
    text = ANSI.sub("", text[:16000]).replace("\r", " ")
    text = "".join(char for char in text if char in ("\n", "\t") or char.isprintable())
    return PATH.sub("[path]", SECRET.sub("[redacted]", BEARER.sub("[redacted]", text)))[:4000]


class TerminalJournal:
    def __init__(self, root: Path):
        self.path = root / ".studio-state" / "terminal.sqlite3"

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS terminal_entries (
                          sequence INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL,
                          timestamp REAL NOT NULL, entry TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS terminal_project ON terminal_entries(project, sequence)")
            yield db

    def append(self, project, entry):
        with self.connect() as db:
            db.execute("INSERT INTO terminal_entries(project,timestamp,entry) VALUES (?,?,?)",
                       (project, time.time(), json.dumps(entry, ensure_ascii=False)))
            db.execute("""DELETE FROM terminal_entries WHERE project=? AND sequence <
                          COALESCE((SELECT sequence FROM terminal_entries WHERE project=?
                                    ORDER BY sequence DESC LIMIT 1 OFFSET ?),0)""",
                       (project, project, MAX_ENTRIES - 1))

    def read(self, project, after):
        with self.connect() as db:
            rows = db.execute("""SELECT sequence,timestamp,entry FROM terminal_entries
                                 WHERE project=? AND sequence>? AND timestamp>=?
                                 ORDER BY sequence LIMIT 100""",
                              (project, after, time.time() - TTL_SECONDS)).fetchall()
        return [{"sequence": seq, "timestamp": timestamp, **json.loads(entry)} for seq, timestamp, entry in rows]

    def expire(self):
        with self.connect() as db:
            db.execute("DELETE FROM terminal_entries WHERE timestamp<?", (time.time() - TTL_SECONDS,))

    def history_expired(self, project, sequence):
        with self.connect() as db:
            return db.execute("""SELECT 1 FROM terminal_entries
                                 WHERE project=? AND sequence=? AND timestamp>=?""",
                              (project, sequence, time.time() - TTL_SECONDS)).fetchone() is None


@contextmanager
def terminal_context(root, project, attempt):
    token = _context.set((TerminalJournal(root), project, attempt))
    try:
        yield
    finally:
        _context.reset(token)


async def terminal_event(stage, kind, text, *, stream="status"):
    context = _context.get()
    if not context:
        return
    journal, project, attempt = context
    try:
        await asyncio.to_thread(journal.append, project, {
            "attempt_id": attempt, "stage": stage, "kind": kind, "stream": stream, "text": redact(text),
        })
    except (OSError, sqlite3.Error):
        # Diagnostics must never stop a render or strand a provider subprocess.
        pass
