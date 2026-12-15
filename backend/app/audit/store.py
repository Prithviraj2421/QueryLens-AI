"""Writable application store (sessions, audit trail, saved questions, schedules, digests).

This is a DIFFERENT sqlite file from the analytical dataset: the read-only query executor has no
path to it. Every statement is parameterised and every read/write is scoped by ``session_id`` so
that sessions can never see each other's data. A fresh connection is opened per call (sqlite3
connections are not safely shareable across threads) and writes are serialised by a lock.
The audit trail never stores API keys: ``AuditRecord`` has no credential field, and the
free-text fields are scrubbed of anything that looks like a bearer token / ``sk-`` style key.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from app.models.schemas import (
    AuditRecord, ConversationContext, Digest, Outcome, Schedule, SavedQuestion, SavedQuestionCreate,
)

# status filter (UI facing) -> outcomes
STATUS_OUTCOMES: dict[str, tuple[str, ...]] = {
    "success": ("success",),
    "refused": ("refused",),
    "error": ("timeout", "provider_failure", "generation_failure", "internal_error"),
    "clarification": ("clarification_required",),
    "other": ("unsupported", "empty_result"),
}

_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{20,}|Bearer\s+[A-Za-z0-9._\-]{12,})")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id TEXT NOT NULL, session_id TEXT NOT NULL, timestamp TEXT NOT NULL,
  question TEXT NOT NULL, resolved_question TEXT, intent TEXT, sql TEXT,
  validation_outcome TEXT NOT NULL, refusal_category TEXT, outcome TEXT NOT NULL,
  execution_status TEXT, duration_ms REAL, row_count INTEGER, truncated INTEGER,
  provider TEXT, model TEXT, error_category TEXT, execution_mode TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_session ON audit_log(session_id, seq);
CREATE UNIQUE INDEX IF NOT EXISTS idx_audit_req ON audit_log(session_id, request_id);
CREATE TABLE IF NOT EXISTS session_context (
  session_id TEXT PRIMARY KEY, context_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS saved_questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, question TEXT NOT NULL,
  title TEXT NOT NULL, folder TEXT NOT NULL, created_at TEXT NOT NULL, last_run_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_saved_session ON saved_questions(session_id);
CREATE TABLE IF NOT EXISTS schedules (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, saved_question_id INTEGER NOT NULL,
  frequency TEXT NOT NULL, created_at TEXT NOT NULL, last_run_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_sched_session ON schedules(session_id);
CREATE TABLE IF NOT EXISTS digests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, schedule_id INTEGER NOT NULL, session_id TEXT NOT NULL,
  saved_question_id INTEGER NOT NULL, generated_at TEXT NOT NULL, outcome TEXT NOT NULL,
  headline TEXT NOT NULL, row_count INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_digest_session ON digests(session_id);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _scrub(text: Optional[str]) -> Optional[str]:
    """Remove anything that looks like an API key / bearer token before it is persisted."""
    return None if text is None else _SECRET_RE.sub("[redacted]", text)


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class AppStore:
    def __init__(self, app_db_path: Path | str) -> None:
        self.path = Path(app_db_path)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ plumbing
    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=10000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(_SCHEMA)

    # ------------------------------------------------------------------ audit
    def write_audit(self, rec: AuditRecord) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO audit_log (request_id, session_id, timestamp, question, resolved_question, intent, sql,"
                " validation_outcome, refusal_category, outcome, execution_status, duration_ms, row_count, truncated,"
                " provider, model, error_category, execution_mode) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rec.request_id, rec.session_id, rec.timestamp, _scrub(rec.question), _scrub(rec.resolved_question),
                 rec.intent, _scrub(rec.sql), rec.validation_outcome, rec.refusal_category, rec.outcome,
                 rec.execution_status, rec.duration_ms, rec.row_count,
                 None if rec.truncated is None else int(rec.truncated),
                 rec.provider, rec.model, rec.error_category, rec.execution_mode),
            )

    @staticmethod
    def _audit_from_row(r: sqlite3.Row) -> AuditRecord:
        d = {k: r[k] for k in r.keys() if k != "seq"}
        if d["truncated"] is not None:
            d["truncated"] = bool(d["truncated"])
        return AuditRecord(**d)

    def list_audit(self, session_id: str, status: Optional[str] = None, q: Optional[str] = None,
                   limit: int = 100) -> list[AuditRecord]:
        """Newest first. ``status`` in success|refused|error|clarification|other; ``q`` searches question and sql."""
        sql = "SELECT * FROM audit_log WHERE session_id = ?"
        params: list[object] = [session_id]
        if status:
            outcomes = STATUS_OUTCOMES.get(status)
            if outcomes is None:
                raise ValueError(f"unknown status filter: {status!r}")
            sql += " AND outcome IN (%s)" % ",".join("?" * len(outcomes))
            params += list(outcomes)
        if q and q.strip():
            pat = f"%{_like_escape(q.strip())}%"
            sql += " AND (question LIKE ? ESCAPE '\\' OR resolved_question LIKE ? ESCAPE '\\' OR sql LIKE ? ESCAPE '\\')"
            params += [pat, pat, pat]
        sql += " ORDER BY seq DESC LIMIT ?"
        params.append(max(1, min(int(limit), 1000)))
        with self._conn() as c:
            return [self._audit_from_row(r) for r in c.execute(sql, params).fetchall()]

    def get_audit(self, session_id: str, request_id: str) -> Optional[AuditRecord]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM audit_log WHERE session_id = ? AND request_id = ?",
                          (session_id, request_id)).fetchone()
        return self._audit_from_row(r) if r else None

    # ------------------------------------------------------------------ context
    def get_context(self, session_id: str) -> ConversationContext:
        with self._conn() as c:
            r = c.execute("SELECT context_json FROM session_context WHERE session_id = ?", (session_id,)).fetchone()
        return ConversationContext.model_validate(json.loads(r["context_json"])) if r else ConversationContext()

    def save_context(self, session_id: str, ctx: ConversationContext) -> None:
        with self._lock, self._conn() as c:
            c.execute(
                "INSERT INTO session_context (session_id, context_json, updated_at) VALUES (?,?,?)"
                " ON CONFLICT(session_id) DO UPDATE SET context_json=excluded.context_json, updated_at=excluded.updated_at",
                (session_id, ctx.model_dump_json(), _now()))

    def reset_context(self, session_id: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM session_context WHERE session_id = ?", (session_id,))

    # ------------------------------------------------------------------ saved questions
    @staticmethod
    def _saved(r: sqlite3.Row) -> SavedQuestion:
        return SavedQuestion(**{k: r[k] for k in r.keys()})

    def add_saved(self, session_id: str, body: SavedQuestionCreate) -> SavedQuestion:
        title = (body.title or body.question).strip()[:120]
        with self._lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO saved_questions (session_id, question, title, folder, created_at) VALUES (?,?,?,?,?)",
                (session_id, body.question, title, body.folder, _now()))
            r = c.execute("SELECT * FROM saved_questions WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._saved(r)

    def list_saved(self, session_id: str) -> list[SavedQuestion]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM saved_questions WHERE session_id = ? ORDER BY folder, id", (session_id,)).fetchall()
        return [self._saved(r) for r in rows]

    def get_saved(self, session_id: str, saved_id: int) -> Optional[SavedQuestion]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM saved_questions WHERE session_id = ? AND id = ?", (session_id, saved_id)).fetchone()
        return self._saved(r) if r else None

    def delete_saved(self, session_id: str, saved_id: int) -> bool:
        """Deletes the saved question and its schedules/digests. Returns False if it is not this session's."""
        with self._lock, self._conn() as c:
            cur = c.execute("DELETE FROM saved_questions WHERE session_id = ? AND id = ?", (session_id, saved_id))
            if cur.rowcount:
                c.execute("DELETE FROM digests WHERE session_id = ? AND saved_question_id = ?", (session_id, saved_id))
                c.execute("DELETE FROM schedules WHERE session_id = ? AND saved_question_id = ?", (session_id, saved_id))
        return bool(cur.rowcount)

    def update_saved_folder(self, session_id: str, saved_id: int, folder: Optional[str] = None,
                            title: Optional[str] = None) -> Optional[SavedQuestion]:
        """Update folder and/or title (PATCH semantics: None = leave unchanged)."""
        with self._lock, self._conn() as c:
            if folder is not None:
                c.execute("UPDATE saved_questions SET folder = ? WHERE session_id = ? AND id = ?", (folder, session_id, saved_id))
            if title is not None:
                c.execute("UPDATE saved_questions SET title = ? WHERE session_id = ? AND id = ?", (title, session_id, saved_id))
        return self.get_saved(session_id, saved_id)

    def touch_saved(self, session_id: str, saved_id: int) -> None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE saved_questions SET last_run_at = ? WHERE session_id = ? AND id = ?", (_now(), session_id, saved_id))

    # ------------------------------------------------------------------ schedules
    @staticmethod
    def _sched(r: sqlite3.Row) -> Schedule:
        return Schedule(**{k: r[k] for k in r.keys()}, simulated=True)

    def add_schedule(self, session_id: str, saved_question_id: int, frequency: str = "weekly") -> Schedule:
        """Raises KeyError if the saved question does not belong to this session."""
        if self.get_saved(session_id, saved_question_id) is None:
            raise KeyError(saved_question_id)
        with self._lock, self._conn() as c:
            cur = c.execute("INSERT INTO schedules (session_id, saved_question_id, frequency, created_at) VALUES (?,?,?,?)",
                            (session_id, saved_question_id, frequency, _now()))
            r = c.execute("SELECT * FROM schedules WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._sched(r)

    def list_schedules(self, session_id: str) -> list[Schedule]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM schedules WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
        return [self._sched(r) for r in rows]

    def get_schedule(self, session_id: str, schedule_id: int) -> Optional[Schedule]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM schedules WHERE session_id = ? AND id = ?", (session_id, schedule_id)).fetchone()
        return self._sched(r) if r else None

    def delete_schedule(self, session_id: str, schedule_id: int) -> bool:
        with self._lock, self._conn() as c:
            cur = c.execute("DELETE FROM schedules WHERE session_id = ? AND id = ?", (session_id, schedule_id))
            if cur.rowcount:
                c.execute("DELETE FROM digests WHERE session_id = ? AND schedule_id = ?", (session_id, schedule_id))
        return bool(cur.rowcount)

    def touch_schedule(self, session_id: str, schedule_id: int) -> None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE schedules SET last_run_at = ? WHERE session_id = ? AND id = ?", (_now(), session_id, schedule_id))

    # ------------------------------------------------------------------ digests
    @staticmethod
    def _digest(r: sqlite3.Row) -> Digest:
        return Digest(**{k: r[k] for k in r.keys()}, simulated=True)

    def add_digest(self, session_id: str, schedule_id: int, saved_question_id: int, outcome: Outcome,
                   headline: str, row_count: int = 0) -> Digest:
        with self._lock, self._conn() as c:
            cur = c.execute(
                "INSERT INTO digests (schedule_id, session_id, saved_question_id, generated_at, outcome, headline, row_count)"
                " VALUES (?,?,?,?,?,?,?)",
                (schedule_id, session_id, saved_question_id, _now(), outcome, headline, row_count))
            r = c.execute("SELECT * FROM digests WHERE id = ?", (cur.lastrowid,)).fetchone()
        return self._digest(r)

    def list_digests(self, session_id: str, limit: int = 50) -> list[Digest]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM digests WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                             (session_id, max(1, min(int(limit), 500)))).fetchall()
        return [self._digest(r) for r in rows]
