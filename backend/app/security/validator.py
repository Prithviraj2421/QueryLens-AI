"""SQL safety validator (layer 2 of the QueryLens defence in depth).

Threat model
------------
The SQL that reaches this module is untrusted: it is produced by an LLM (or a rule based
planner) from a user's free-text question, and a malicious user can try to steer it
(prompt injection) or can submit SQL-looking text directly. The validator must guarantee that
anything it accepts is ONE read-only SELECT over approved tables/views, using only approved
functions. Attacks considered:

* data modification / schema change (INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, REPLACE,
  TRUNCATE, VACUUM [INTO], REINDEX, ANALYZE), also when hidden in CTEs or subqueries;
* stacked statements (``SELECT 1; DROP TABLE x``), incl. through comments and odd casing;
* session/engine control (PRAGMA, ATTACH/DETACH, BEGIN/COMMIT/ROLLBACK/SAVEPOINT);
* reading metadata or other databases (sqlite_master, pragma_* table functions,
  schema-qualified names such as ``main.x`` / ``temp.x`` / ``other.x``);
* dangerous / side-channel functions (load_extension, readfile, writefile, edit,
  fts3_tokenizer, random, randomblob, zeroblob, sqlite_version, ...): every function must be
  in an explicit allow-list;
* parameters / placeholders (``?``, ``:x``, ``@x``, ``$x``) and tokenizer tricks (comments
  between keywords, unicode whitespace, control characters, NUL bytes);
* oversized input.

How it works: the text is tokenised with SQLGlot (dialect ``sqlite``); comments disappear at
tokenisation; the statement is rebuilt from the original token texts (so the SQL that is
later executed is exactly the token stream that was analysed, with no comments and no
trailing ``;``); then the parsed AST is walked completely.

Known limitations (honest list)
-------------------------------
* SQLGlot is not SQLite. Parser differentials are possible in theory; that is why the
  executor re-enforces the same policy in SQLite itself (read-only URI, query_only, an
  authorizer allow-list, one statement per call). The validator is NOT the only barrier.
* The function check for SQLGlot's typed function nodes is by node class, not by the literal
  name in the text; the executor's authorizer is the exact-name backstop.
* ``WITH RECURSIVE`` and Cartesian joins are allowed, so denial of service is bounded only by
  the executor's timeout/row cap, not by this module. Memory-heavy expressions are bounded by
  SQLite length limits set in the executor.
* Relation names are matched ASCII case-insensitively, like SQLite. A CTE may shadow an
  approved table name; this is harmless (it only reads approved data).
* The validator says nothing about semantic correctness or cost of the query.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Iterable

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import Token, TokenType

# SQLGlot logs a WARNING each time it falls back to parsing an unsupported statement as a
# generic Command. We reject those anyway, so keep the log clean.
logging.getLogger("sqlglot").setLevel(logging.ERROR)

CATEGORIES: tuple[str, ...] = (
    "write_operation", "ddl", "multiple_statements", "pragma", "attach", "extension",
    "transaction", "unapproved_relation", "system_metadata", "forbidden_function",
    "unsupported_syntax", "parse_error", "empty", "too_long",
)

# --------------------------------------------------------------------------- function policy
# Exact SQLite function names that may run. Shared with the executor's authorizer, which
# checks the *real* function name SQLite is about to call (including functions used inside
# the approved views and the implicit ``like``/``glob`` of the LIKE/GLOB operators).
AGGREGATE_FUNCTIONS = frozenset({"count", "sum", "avg", "min", "max", "total", "group_concat"})
SCALAR_FUNCTIONS = frozenset({
    "round", "abs", "coalesce", "ifnull", "nullif", "iif", "length", "lower", "upper",
    "substr", "substring", "trim", "ltrim", "rtrim", "replace", "instr", "printf", "typeof",
    "strftime", "date", "datetime", "julianday", "time", "like", "glob",
    "current_date", "current_time", "current_timestamp",
})
WINDOW_FUNCTIONS = frozenset({
    "row_number", "rank", "dense_rank", "ntile", "lag", "lead", "first_value", "last_value",
    "nth_value", "percent_rank", "cume_dist",
})
ALLOWED_FUNCTION_NAMES = AGGREGATE_FUNCTIONS | SCALAR_FUNCTIONS | WINDOW_FUNCTIONS

# SQLGlot rewrites many SQLite functions into typed nodes. Only these node classes are
# acceptable; each one corresponds exclusively to allow-listed SQLite functions (or to
# syntax that is not a function call at all, such as CASE / CAST / EXISTS).
_ALLOWED_FUNC_CLASSES: frozenset[type] = frozenset(
    getattr(exp, n) for n in (
        "Count", "Sum", "Avg", "Min", "Max", "GroupConcat", "Round", "Abs", "Coalesce",
        "Nullif", "If", "Length", "Lower", "Upper", "Substring", "Trim", "Replace",
        "StrPosition", "Typeof", "TimeToStr", "TsOrDsToTimestamp", "Date", "Greatest", "Least",
        "RowNumber", "Rank", "DenseRank", "Ntile", "Lag", "Lead", "FirstValue", "LastValue",
        "NthValue", "PercentRank", "CumeDist", "Cast", "Case", "Exists",
        "CurrentDate", "CurrentTimestamp", "CurrentTime", "Glob", "And", "Or", "Collate",
    ) if hasattr(exp, n)
)
_EXTENSION_FUNCS = frozenset({"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer"})

# --------------------------------------------------------------------------- statement policy
def _classes(names: Iterable[str]) -> tuple[type, ...]:
    return tuple(getattr(exp, n) for n in names if hasattr(exp, n))


_WRITE_NODES = _classes(("Insert", "Update", "Delete", "Merge", "TruncateTable", "Into", "Copy",
                         "LoadData", "Analyze"))
_DDL_NODES = _classes(("Create", "Drop", "Alter", "AlterTable", "AlterColumn", "RenameTable",
                       "Comment", "Grant", "Revoke"))
_PRAGMA_NODES = _classes(("Pragma",))
_ATTACH_NODES = _classes(("Attach", "Detach"))
_TX_NODES = _classes(("Transaction", "Commit", "Rollback"))
_OTHER_STATEMENT_NODES = _classes(("Set", "Use", "Describe", "Show", "Kill", "Cache", "Uncache",
                                   "Refresh", "Execute", "Declare"))
_PARAM_NODES = _classes(("Placeholder", "Parameter", "SessionParameter"))
_UNSUPPORTED_NODES = _classes(("Lateral", "Unnest", "Pivot", "Hint", "Lock", "Stream"))

# Command = anything SQLGlot could not parse structurally. Classify by leading keyword.
_COMMAND_CATEGORY = {
    "VACUUM": "write_operation", "REINDEX": "write_operation", "REPLACE": "write_operation",
    "ANALYZE": "write_operation", "INSERT": "write_operation", "UPDATE": "write_operation",
    "DELETE": "write_operation", "TRUNCATE": "write_operation",
    "ALTER": "ddl", "CREATE": "ddl", "DROP": "ddl",
    "PRAGMA": "pragma", "ATTACH": "attach", "DETACH": "attach",
    "BEGIN": "transaction", "COMMIT": "transaction", "END": "transaction",
    "ROLLBACK": "transaction", "SAVEPOINT": "transaction", "RELEASE": "transaction",
}

_REASONS = {
    "write_operation": "Only read-only SELECT queries are allowed; data modification is not permitted.",
    "ddl": "Only read-only SELECT queries are allowed; schema changes are not permitted.",
    "pragma": "PRAGMA statements are not allowed.",
    "attach": "ATTACH/DETACH of other databases is not allowed.",
    "transaction": "Transaction control statements are not allowed.",
    "extension": "Loading extensions or accessing the file system is not allowed.",
    "multiple_statements": "Only a single SQL statement is allowed.",
}

# Token types that are valid SQLGlot tokens but have no SQLite meaning (parser-differential
# risk) - reject outright. HEX_STRING (x'41' blob literal) is valid SQLite and stays allowed.
_REJECT_TOKEN_TYPES = frozenset(
    getattr(TokenType, n) for n in (
        "NATIONAL_STRING", "BYTE_STRING", "BIT_STRING", "RAW_STRING", "HEREDOC_STRING",
        "UNICODE_STRING", "PLACEHOLDER", "PARAMETER", "SESSION_PARAMETER", "COLON", "DCOLON",
    ) if hasattr(TokenType, n)
)
_PARAM_PREFIXES = ("?", ":", "@", "$")


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    category: str | None      # one of CATEGORIES; None when ok
    reason: str               # safe, user-presentable
    sql: str | None           # normalised single statement when ok
    relations: tuple[str, ...]  # tables/views referenced (lowercase)


def _refuse(category: str, reason: str | None = None) -> ValidationResult:
    return ValidationResult(False, category, reason or _REASONS.get(category, "The query is not allowed."), None, ())


def _ascii_lower(s: str) -> str:
    """Lowercase ASCII only, exactly like SQLite's identifier folding.

    ``str.lower`` would map e.g. the Kelvin sign to 'k', letting a non-ASCII name collide
    with an approved one in our comparison while SQLite sees a different identifier.
    """
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


def _classify_command(node: exp.Command) -> ValidationResult:
    keyword = str(node.this or "").strip().split(" ")[0].upper()
    category = _COMMAND_CATEGORY.get(keyword)
    if category:
        return _refuse(category)
    return _refuse("unsupported_syntax", "Only SELECT queries are supported.")


def _classify_statement(node: exp.Expression) -> ValidationResult | None:
    """Return a refusal if `node` is a forbidden statement type, else None."""
    if isinstance(node, exp.Command):
        return _classify_command(node)
    for nodes, category in ((_WRITE_NODES, "write_operation"), (_DDL_NODES, "ddl"),
                            (_PRAGMA_NODES, "pragma"), (_ATTACH_NODES, "attach"),
                            (_TX_NODES, "transaction")):
        if isinstance(node, nodes):
            return _refuse(category)
    if isinstance(node, _OTHER_STATEMENT_NODES):
        return _refuse("unsupported_syntax", "Only SELECT queries are supported.")
    return None


def _is_query_root(node: exp.Expression) -> bool:
    """SELECT, WITH..SELECT, or UNION/INTERSECT/EXCEPT of queries (parentheses allowed)."""
    while isinstance(node, exp.Subquery):
        node = node.this
    set_op = getattr(exp, "SetOperation", exp.Union)
    if isinstance(node, set_op):
        return _is_query_root(node.this) and _is_query_root(node.expression)
    return isinstance(node, exp.Select)


def _tokenize(sql: str) -> list[Token]:
    return sqlglot.tokenize(sql, read="sqlite")


def _normalise(sql: str, tokens: list[Token]) -> tuple[str | None, ValidationResult | None]:
    """Rebuild the statement from token texts (drops comments and trailing semicolons)."""
    while tokens and tokens[-1].token_type == TokenType.SEMICOLON:
        tokens = tokens[:-1]
    if not tokens:
        return None, _refuse("empty", "The query is empty.")
    parts: list[str] = []
    for tok in tokens:
        raw = sql[tok.start: tok.end + 1]
        if tok.token_type == TokenType.SEMICOLON:
            return None, _refuse("multiple_statements")
        if tok.token_type in _REJECT_TOKEN_TYPES or (
                raw.startswith(_PARAM_PREFIXES)):
            # Placeholders, bind parameters and exotic string forms are never needed.
            return None, _refuse("unsupported_syntax", "Parameters, placeholders and non-standard literals are not allowed.")
        parts.append(raw)
    # Joined with single spaces: this also neutralises unicode-whitespace tricks, because
    # what SQLite later parses is precisely the tokens we analysed.
    return " ".join(parts), None


def _check_function(node: exp.Func) -> ValidationResult | None:
    if isinstance(node, exp.Anonymous):
        name = _ascii_lower(str(node.name))
        if name in ALLOWED_FUNCTION_NAMES:
            return None
        if name in _EXTENSION_FUNCS:
            return _refuse("extension")
        if name.startswith(("sqlite_", "pragma_")):
            return _refuse("system_metadata", f"Function '{name}' exposes database internals and is not allowed.")
        return _refuse("forbidden_function", f"Function '{name[:40]}' is not in the allowed function list.")
    if type(node) in _ALLOWED_FUNC_CLASSES:
        return None
    if isinstance(node, getattr(exp, "CurrentVersion", ())):
        return _refuse("system_metadata", "Function 'sqlite_version' exposes database internals and is not allowed.")
    return _refuse("forbidden_function", f"Function '{node.sql_name().lower()[:40]}' is not in the allowed function list.")


def _check_table(node: exp.Table, cte_names: set[str], allowed: set[str], found: set[str]) -> ValidationResult | None:
    target = node.this
    if not isinstance(target, exp.Identifier):
        # Table-valued function (pragma_table_info(), json_each(), generate_series(), ...).
        if isinstance(target, exp.Anonymous):
            name = _ascii_lower(str(target.name))
        elif isinstance(target, exp.Func):
            name = _ascii_lower(target.sql_name())
        else:
            name = ""
        if name.startswith(("pragma_", "sqlite_")):
            return _refuse("system_metadata", "Database metadata and pragma functions are not allowed.")
        return _refuse("forbidden_function", "Table-valued functions are not allowed.")
    name = _ascii_lower(target.name)
    if node.args.get("db") or node.args.get("catalog"):
        if name.startswith(("sqlite_", "pragma_")):
            return _refuse("system_metadata", "Access to database metadata is not allowed.")
        return _refuse("unapproved_relation", "Schema-qualified table names (such as main.x or temp.x) are not allowed.")
    if name.startswith(("sqlite_", "pragma_")):
        return _refuse("system_metadata", "Access to database metadata is not allowed.")
    if node.args.get("indexed"):
        return _refuse("unsupported_syntax", "Index hints (INDEXED BY / NOT INDEXED) are not allowed.")
    if name in cte_names:
        return None
    if name in allowed:
        found.add(name)
        return None
    return _refuse("unapproved_relation", f"'{target.name[:60]}' is not an approved table or view.")


def validate_sql(sql: str, allowed_relations: set[str], max_chars: int = 6000) -> ValidationResult:
    """Validate that `sql` is a single read-only SELECT over `allowed_relations`."""
    if not isinstance(sql, str) or not sql.strip():
        return _refuse("empty", "The query is empty.")
    if len(sql) > max_chars:
        return _refuse("too_long", f"The query is longer than the {max_chars} character limit.")
    # NUL and other control characters can truncate or confuse C-level SQL parsing.
    if any((ord(c) < 32 and c not in "\t\n\r") or ord(c) == 127 for c in sql):
        return _refuse("unsupported_syntax", "Control characters are not allowed in SQL.")
    allowed = {_ascii_lower(a) for a in allowed_relations}

    try:
        tokens = _tokenize(sql)
    except (SqlglotError, RecursionError):
        return _refuse("parse_error", "The SQL could not be tokenised (unbalanced quotes or comment?).")
    normalised, refusal = _normalise(sql, tokens)
    if refusal:
        return refusal
    assert normalised is not None

    try:
        statements = [s for s in sqlglot.parse(normalised, read="sqlite") if s is not None]
    except (SqlglotError, RecursionError):
        return _refuse("parse_error", "The SQL could not be parsed as valid SQLite syntax.")
    if not statements:
        return _refuse("empty", "The query is empty.")
    if len(statements) > 1:
        return _refuse("multiple_statements")
    root = statements[0]

    # 1. Root must be a query; otherwise explain *why* with a precise category.
    if not _is_query_root(root):
        return _classify_statement(root) or _refuse(
            "unsupported_syntax", "Only SELECT queries (optionally with WITH, UNION, INTERSECT or EXCEPT) are supported.")

    # 2. Walk the entire tree: nested statements, parameters, functions, relations.
    cte_names = {_ascii_lower(c.alias_or_name) for c in root.find_all(exp.CTE)}
    found: set[str] = set()
    for node in root.walk():
        refusal = _classify_statement(node)
        if refusal:
            return refusal
        if isinstance(node, _PARAM_NODES):
            return _refuse("unsupported_syntax", "Parameters and placeholders are not allowed.")
        if isinstance(node, _UNSUPPORTED_NODES):
            return _refuse("unsupported_syntax", "This SQL construct is not supported.")
        if isinstance(node, exp.Select) and node.args.get("into"):
            return _refuse("write_operation")
        if isinstance(node, exp.Func):
            refusal = _check_function(node)
            if refusal:
                return refusal
        if isinstance(node, exp.Table):
            refusal = _check_table(node, cte_names, allowed, found)
            if refusal:
                return refusal
    return ValidationResult(True, None, "ok", normalised, tuple(sorted(found)))
