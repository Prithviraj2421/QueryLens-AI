"""Read-only SQL executor (layer 4/5 of the defence in depth) and the SafeQueryGateway.

Even if the validator were bypassed, this module alone refuses writes: the database is
opened through a read-only URI, ``PRAGMA query_only`` is on, extension loading is disabled,
and a SQLite authorizer allows only SELECT / READ on approved relations / approved functions
(everything else - ATTACH, PRAGMA, INSERT, CREATE, transactions... - is denied). A progress
handler enforces a real wall-clock deadline and the result is capped by wrapping the query.
The executor is only ever given the analytics DB path (never the writable app DB).
"""
from __future__ import annotations

import logging
import math
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.security.validator import ALLOWED_FUNCTION_NAMES, ValidationResult, validate_sql

log = logging.getLogger(__name__)

# The progress handler is invoked every N SQLite virtual-machine instructions.
_PROGRESS_N_OPS = 1000
# Hard cap on any single string/blob SQLite may build (printf/replace/|| bombs): 1 MB.
_MAX_VALUE_LENGTH = 1_000_000
_MAX_EXPR_DEPTH = 100

_NAME_RE = re.compile(r"^[A-Za-z0-9_.$]{1,64}$")


@dataclass
class ExecutionResult:
    status: Literal["ok", "timeout", "error", "blocked"]
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    duration_ms: float = 0.0
    error_category: str | None = None    # no_such_table|no_such_column|syntax|authorizer_denied|timeout|internal
    error_message: str | None = None     # safe / sanitised, never contains filesystem paths


class _Timeout(Exception):
    """Internal marker: the progress handler interrupted the query."""


def _json_safe(value: Any) -> Any:
    """Make a SQLite value safe to serialise (BLOBs and non-finite floats)."""
    if isinstance(value, bytes):
        return f"<blob {len(value)} bytes>"
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _ascii_lower(s: str) -> str:
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


class QueryExecutor:
    def __init__(self, db_path: Path, allowed_relations: set[str], max_rows: int = 500, timeout_s: float = 3.0):
        self._db_path = Path(db_path).resolve()
        self._allowed = frozenset(_ascii_lower(r) for r in allowed_relations)
        self.max_rows = max_rows
        self.timeout_s = timeout_s
        # Base tables that approved views are built on; discovered lazily (see _underlying()).
        self._underlying_cache: frozenset[str] | None = None
        self._real_names: frozenset[str] = frozenset()   # every table/view that exists in the DB

    # ------------------------------------------------------------------ connection
    def _uri(self) -> str:
        # Path.as_uri() percent-encodes and yields file:///E:/... on Windows (and file:///... on POSIX).
        return self._db_path.as_uri() + "?mode=ro"

    def _open(self, deadline: float | None = None) -> sqlite3.Connection:
        """Fresh, locked-down read-only connection. Caller must close it."""
        conn = sqlite3.connect(self._uri(), uri=True, isolation_level=None, check_same_thread=True)
        try:
            # Configuration that needs privileges runs BEFORE the authorizer is installed.
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA trusted_schema = OFF")
            try:
                conn.enable_load_extension(False)
            except (AttributeError, sqlite3.NotSupportedError):
                # Python built without extension support: nothing to disable.
                log.debug("enable_load_extension unavailable in this sqlite3 build")
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_VALUE_LENGTH)
            conn.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, _MAX_EXPR_DEPTH)
            conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            conn.set_authorizer(self._authorizer)
            if deadline is not None:
                def _progress() -> int:
                    return 1 if time.monotonic() > deadline else 0
                conn.set_progress_handler(_progress, _PROGRESS_N_OPS)
        except Exception:
            conn.close()
            raise
        return conn

    def _underlying(self) -> frozenset[str]:
        """Tables that the approved relations (views) read from.

        SQLite may report existence-only reads (column '') of a view's underlying tables
        with no view context (e.g. for count(*) join elimination), so those pseudo-reads are
        allowed for exactly these tables. Discovered once by preparing a trivial query per
        approved relation under a recording authorizer.
        """
        if self._underlying_cache is not None:
            return self._underlying_cache
        seen: set[str] = set()
        conn = sqlite3.connect(self._uri(), uri=True, isolation_level=None)
        try:
            def record(action: int, a1: str | None, a2: str | None, db: str | None, src: str | None) -> int:
                if action == sqlite3.SQLITE_READ and a1 and not a1.lower().startswith("sqlite_"):
                    seen.add(_ascii_lower(a1))
                return sqlite3.SQLITE_OK
            self._real_names = frozenset(
                _ascii_lower(r[0]) for r in conn.execute("SELECT name FROM sqlite_master"))
            conn.set_authorizer(record)
            for rel in sorted(self._allowed):
                if not re.fullmatch(r"\w+", rel):
                    continue
                for probe in (f'SELECT * FROM "{rel}" LIMIT 0', f'SELECT count(*) FROM "{rel}"'):
                    try:
                        conn.execute(probe).fetchall()
                    except sqlite3.Error as exc:
                        log.debug("dependency probe failed for %s: %s", rel, exc)
        finally:
            conn.close()
        self._underlying_cache = frozenset(seen - self._allowed)
        return self._underlying_cache

    # ------------------------------------------------------------------ authorizer
    def _authorizer(self, action: int, arg1: str | None, arg2: str | None, dbname: str | None, source: str | None) -> int:
        """Allow-list policy. Default is DENY.

        SQLITE_READ: (arg1=table, arg2=column, dbname, source=innermost view/trigger).
        Reads of tables underneath an approved view are authorised because `source` (the view
        being expanded) is itself approved; direct reads need the table to be approved.
        """
        ok, deny = sqlite3.SQLITE_OK, sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_RECURSIVE:
            return ok
        if action == sqlite3.SQLITE_READ:
            if dbname not in (None, "main"):
                return deny
            table = _ascii_lower(arg1 or "")
            if table.startswith("sqlite_"):
                return deny
            if table in self._allowed:
                return ok
            if source is not None and _ascii_lower(source) in self._allowed:
                return ok
            # Existence-only pseudo-read (no column, no db name). SQLite emits these for the
            # tables under an approved view (count(*) join elimination) and for CTE names.
            # A CTE is not a real object in the DB, so a name that does not exist there is a CTE.
            if not arg2 and dbname is None and (
                    table in (self._underlying_cache or ()) or table not in self._real_names):
                return ok
            return deny
        if action == sqlite3.SQLITE_FUNCTION:
            return ok if _ascii_lower(arg2 or "") in ALLOWED_FUNCTION_NAMES else deny
        return deny

    # ------------------------------------------------------------------ execution
    def execute(self, validated_sql: str) -> ExecutionResult:
        """Run `validated_sql` read-only. Never raises; always returns a result."""
        start = time.monotonic()
        deadline = start + self.timeout_s
        conn: sqlite3.Connection | None = None
        try:
            self._underlying()
            conn = self._open(deadline)
            # Newlines around the user SQL so a trailing `--` comment cannot swallow the
            # closing parenthesis / LIMIT of the wrapper.
            wrapped = f"SELECT * FROM (\n{validated_sql}\n) LIMIT {int(self.max_rows) + 1}"
            cur = conn.execute(wrapped)
            columns = [d[0] for d in (cur.description or [])]
            fetched = cur.fetchmany(self.max_rows + 1)
            truncated = len(fetched) > self.max_rows
            rows = [[_json_safe(v) for v in r] for r in fetched[: self.max_rows]]
            return ExecutionResult("ok", columns, rows, len(rows), truncated, self._ms(start))
        except sqlite3.Error as exc:
            return self._failure(exc, start, deadline)
        except Exception as exc:  # defensive: contract says execute() never raises
            log.exception("unexpected executor failure")
            return ExecutionResult("error", duration_ms=self._ms(start), error_category="internal",
                                   error_message="An internal error occurred while running the query.")
        finally:
            if conn is not None:
                conn.close()

    @staticmethod
    def _ms(start: float) -> float:
        return round((time.monotonic() - start) * 1000.0, 2)

    def _failure(self, exc: Exception, start: float, deadline: float) -> ExecutionResult:
        """Map a sqlite3 error to a safe category + sanitised message."""
        text = str(exc)
        low = text.lower()
        duration = self._ms(start)
        # The progress handler aborts with "interrupted"; also trust the clock.
        if "interrupted" in low or (time.monotonic() > deadline and "not authorized" not in low):
            return ExecutionResult("timeout", duration_ms=duration, error_category="timeout",
                                   error_message=f"The query exceeded the {self.timeout_s:g}s time limit and was stopped. Try a narrower question.")
        if "not authorized" in low or "authoriz" in low or "prohibited" in low:
            return ExecutionResult("blocked", duration_ms=duration, error_category="authorizer_denied",
                                   error_message="The database refused this operation (read-only access to approved tables only).")
        if low.startswith("no such table"):
            return ExecutionResult("error", duration_ms=duration, error_category="no_such_table",
                                   error_message=f"Unknown table or view{self._name_from(text)}.")
        if low.startswith("no such column") or "ambiguous column" in low:
            return ExecutionResult("error", duration_ms=duration, error_category="no_such_column",
                                   error_message=f"Unknown or ambiguous column{self._name_from(text)}.")
        if "syntax error" in low or "no such function" in low or "incomplete input" in low \
                or "only execute one statement" in low or "you can only execute" in low \
                or isinstance(exc, sqlite3.ProgrammingError):
            return ExecutionResult("error", duration_ms=duration, error_category="syntax",
                                   error_message="The SQL could not be executed (syntax error, unknown function, or multiple statements).")
        log.warning("executor internal sqlite error: %s: %s", type(exc).__name__, text)
        return ExecutionResult("error", duration_ms=duration, error_category="internal",
                               error_message="The database could not run the query.")

    @staticmethod
    def _name_from(text: str) -> str:
        """Extract the offending identifier from 'no such table: x' if it is plainly safe."""
        _, _, name = text.partition(":")
        name = name.strip()
        return f" '{name}'" if _NAME_RE.match(name) else ""


class SafeQueryGateway:
    """validate + execute. Blocked SQL never reaches the executor."""

    def __init__(self, executor: QueryExecutor, max_sql_chars: int):
        self._executor = executor
        self._max_sql_chars = max_sql_chars

    def run(self, sql: str) -> tuple[ValidationResult, ExecutionResult | None]:
        validation = validate_sql(sql, set(self._executor._allowed), self._max_sql_chars)
        if not validation.ok or validation.sql is None:
            return validation, None
        return validation, self._executor.execute(validation.sql)
