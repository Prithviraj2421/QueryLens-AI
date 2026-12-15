"""Schema introspection for the analytics database.

Everything structural (tables, views, columns, keys, counts, categorical values, date range) is read
from the live SQLite file through sqlite_master / PRAGMA / SELECT; only human descriptions come from
data/schema_descriptions.json (with a generic fallback for anything not described there).
The database is opened read-only (URI mode=ro).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.models.schemas import ConversationContext
from app.semantics.dictionary import BusinessDictionary

# Views that analysts/LLMs may query. Any other view in the file is not exposed.
APPROVED_VIEWS: tuple[str, ...] = ("v_sales_lines", "v_orders")
MAX_DISTINCT_FOR_SAMPLES = 12          # "low-cardinality" threshold from the contract
PREVIEW_MAX_ROWS = 10
# Dimension columns whose categorical values are useful to the LLM for filter spelling.
KEY_DIMENSIONS: tuple[str, ...] = (
    "region", "category", "channel", "segment", "customer_segment", "order_status", "payment_status",
    "return_status", "payment_method", "store_type",
)
_WORD = re.compile(r"[a-z0-9_]+")
_STOPWORDS = {"the", "a", "an", "of", "in", "by", "for", "and", "or", "to", "is", "are", "what", "which",
              "show", "me", "how", "much", "many", "was", "were", "with", "on", "per", "vs", "all"}


@dataclass
class _Column:
    name: str
    type: str
    pk: bool = False
    fk: dict[str, str] | None = None
    sample_values: list[Any] | None = None
    description: str = ""


@dataclass
class _Relation:
    name: str
    kind: str                       # "table" | "view"
    description: str
    grain: str
    row_count: int
    columns: list[_Column] = field(default_factory=list)


def _q(identifier: str) -> str:
    """Quote an identifier that already came from sqlite_master (never from user input)."""
    return '"' + identifier.replace('"', '""') + '"'


class SchemaService:
    def __init__(self, db_path: Path, descriptions_path: Path, dictionary: BusinessDictionary) -> None:
        self._db_path = Path(db_path)
        self._dictionary = dictionary
        with open(descriptions_path, "r", encoding="utf-8") as fh:
            self._descriptions: dict[str, Any] = json.load(fh).get("tables", {})
        self._relations: dict[str, _Relation] = {}
        self._relationships: list[dict[str, str]] = []
        self._date_range: dict[str, str | None] = {"min": None, "max": None}
        self._introspect()

    # ------------------------------------------------------------------ connection / introspection
    def _connect(self) -> sqlite3.Connection:
        # as_uri() yields a correct file:///C:/... URI on Windows as well as POSIX paths.
        uri = self._db_path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.execute("PRAGMA query_only=ON")
        return conn

    def _introspect(self) -> None:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY type DESC, name"
            ).fetchall()
            for raw_name, kind in rows:
                name = raw_name.lower()
                if kind == "view" and name not in APPROVED_VIEWS:
                    continue
                self._relations[name] = self._read_relation(conn, raw_name, kind)
            self._date_range = self._read_date_range(conn)
        finally:
            conn.close()

    def _read_relation(self, conn: sqlite3.Connection, name: str, kind: str) -> _Relation:
        lname = name.lower()
        meta = self._descriptions.get(lname, {})
        col_desc: dict[str, str] = meta.get("columns", {})
        grains = self._dictionary.raw().get("grains", {})
        grain = grains.get(lname) or meta.get("grain") or f"one row per {lname} record"
        description = meta.get("description") or f"{'View' if kind == 'view' else 'Table'} {lname}."
        row_count = conn.execute(f"SELECT COUNT(*) FROM {_q(name)}").fetchone()[0]

        info = conn.execute(f"PRAGMA table_info({_q(name)})").fetchall()  # cid,name,type,notnull,dflt,pk
        fks: dict[str, dict[str, str]] = {}
        if kind == "table":
            for fk in conn.execute(f"PRAGMA foreign_key_list({_q(name)})").fetchall():
                # id, seq, table, from, to, ...
                fks[fk[3]] = {"table": fk[2].lower(), "column": (fk[4] or "").lower()}
                self._relationships.append({
                    "from_table": lname, "from_column": fk[3].lower(),
                    "to_table": fk[2].lower(), "to_column": (fk[4] or "").lower(),
                })

        view_types = self._infer_view_types(conn, name, [r[1] for r in info]) if kind == "view" else {}
        columns: list[_Column] = []
        for _cid, cname, ctype, _nn, _dflt, pk in info:
            col = _Column(name=cname, type=self._norm_type(ctype or view_types.get(cname, "ANY")), pk=bool(pk),
                          fk=fks.get(cname))
            col.description = col_desc.get(cname) or self._fallback_col_description(col)
            col.sample_values = self._sample_values(conn, name, col) if col.type in ("TEXT", "VARCHAR") else None
            columns.append(col)
        return _Relation(lname, kind, description, grain, row_count, columns)

    @staticmethod
    def _infer_view_types(conn: sqlite3.Connection, view: str, names: list[str]) -> dict[str, str]:
        """View columns have no declared type for expressions; infer from actual values (typeof)."""
        types: dict[str, str] = {}
        cur = conn.execute(f"SELECT * FROM {_q(view)} LIMIT 500")
        for row in cur.fetchall():
            for n, v in zip(names, row):
                if n in types or v is None:
                    continue
                types[n] = {int: "INTEGER", float: "REAL", str: "TEXT", bytes: "BLOB"}.get(type(v), "ANY")
        return types

    @staticmethod
    def _norm_type(t: str) -> str:
        t = t.upper()
        return "INTEGER" if t == "INT" else t

    @staticmethod
    def _fallback_col_description(col: _Column) -> str:
        if col.pk:
            return "Primary key."
        if col.fk:
            return f"Foreign key to {col.fk['table']}.{col.fk['column']}."
        if col.name.endswith("_paise"):
            return "Amount in paise (1 INR = 100 paise)."
        if col.name.endswith("_inr"):
            return "Amount in INR."
        return f"{col.name.replace('_', ' ').capitalize()} ({col.type.lower()})."

    @staticmethod
    def _sample_values(conn: sqlite3.Connection, rel: str, col: _Column) -> list[Any] | None:
        """Distinct values when there are <=12 of them, else None (high-cardinality)."""
        vals = [r[0] for r in conn.execute(
            f"SELECT DISTINCT {_q(col.name)} FROM {_q(rel)} WHERE {_q(col.name)} IS NOT NULL "
            f"ORDER BY 1 LIMIT {MAX_DISTINCT_FOR_SAMPLES + 1}")]
        if not vals or len(vals) > MAX_DISTINCT_FOR_SAMPLES:
            return None
        return vals

    @staticmethod
    def _read_date_range(conn: sqlite3.Connection) -> dict[str, str | None]:
        row = conn.execute("SELECT MIN(order_date), MAX(order_date) FROM orders").fetchone()
        return {"min": row[0], "max": row[1]}

    # ------------------------------------------------------------------ public API
    def allowed_relations(self) -> set[str]:
        return set(self._relations)

    def column_names(self) -> dict[str, list[str]]:
        return {n: [c.name for c in r.columns] for n, r in self._relations.items()}

    def explorer(self) -> dict:
        tables = [{
            "name": r.name, "kind": r.kind, "description": r.description, "grain": r.grain,
            "row_count": r.row_count,
            "columns": [{"name": c.name, "type": c.type, "description": c.description, "pk": c.pk,
                         "fk": c.fk, "sample_values": c.sample_values} for c in r.columns],
        } for r in self._relations.values()]
        d = self._dictionary
        return {
            "dataset_version": d.dataset_version,
            "date_range": dict(self._date_range),
            "tables": tables,
            "relationships": list(self._relationships),
            "metrics": d.metrics(),
            "global_rules": d.raw()["global_rules"],
        }

    def preview(self, name: str, limit: int = PREVIEW_MAX_ROWS) -> dict:
        key = (name or "").lower()
        if key not in self._relations:
            raise KeyError(name)
        limit = max(1, min(int(limit), PREVIEW_MAX_ROWS))
        conn = self._connect()
        try:
            cur = conn.execute(f"SELECT * FROM {_q(key)} LIMIT ?", (limit,))
            cols = [c[0] for c in cur.description]
            return {"columns": cols, "rows": [list(r) for r in cur.fetchall()]}
        finally:
            conn.close()

    # ------------------------------------------------------------------ LLM prompt context
    def _keywords(self, question: str, context: ConversationContext | None) -> set[str]:
        parts = [question or ""]
        if context is not None:
            parts += [context.last_question or "", context.last_resolved_question or "",
                      " ".join(context.metrics), " ".join(context.dimensions),
                      " ".join(f.field for f in context.filters)]
        words = {w for p in parts for w in _WORD.findall(p.lower())} - _STOPWORDS
        # also expand plural/singular crudely so "customers" matches "customer_id"
        return words | {re.sub(r"(ed|s)$", "", w) for w in words if len(w) > 3}

    def _relevance(self, rel: _Relation, words: set[str], metric_sources: set[str]) -> int:
        score = 5 if rel.name in metric_sources else 0
        haystack = set(_WORD.findall(rel.name.replace("_", " ") + " " + rel.description.lower()))
        haystack |= {p for c in rel.columns for p in c.name.lower().split("_")}
        haystack |= {w.rstrip("s") for w in haystack if len(w) > 3}
        score += len(words & haystack)
        score += 1 if rel.name in {c.name for c in rel.columns} else 0
        return score

    def prompt_context(self, question: str, context: ConversationContext | None = None) -> str:
        words = self._keywords(question, context)
        text = (question or "") + " " + ((context.last_question or "") if context else "")
        matched = self._dictionary.match_metrics(text)
        if context is not None:
            matched += [m for m in context.metrics if m not in matched]
        metric_sources = {m["source"] for mid in matched if (m := self._dictionary.get(mid))}

        views = [r for r in self._relations.values() if r.kind == "view"]
        tables = [r for r in self._relations.values() if r.kind == "table"]
        # Views always first (they are the preferred access path); within groups most relevant first.
        views.sort(key=lambda r: -self._relevance(r, words, metric_sources))
        tables.sort(key=lambda r: -self._relevance(r, words, metric_sources))

        out: list[str] = ["APPROVED RELATIONS (SQLite; query ONLY these):"]
        for r in views + tables:
            out.append(self._relation_line(r))

        out.append("JOIN KEYS: " + "; ".join(
            f"{x['from_table']}.{x['from_column']} -> {x['to_table']}.{x['to_column']}"
            for x in self._relationships))

        cat_lines = self._categorical_lines()
        if cat_lines:
            out.append("CATEGORICAL VALUES (use exact spelling):")
            out += cat_lines
        dr = self._date_range
        out.append(f"DATE RANGE (orders.order_date): {dr['min']} to {dr['max']}. Dates are ISO text YYYY-MM-DD.")
        out.append("GRAIN / FAN-OUT WARNINGS:")
        out += self._warnings()
        return "\n".join(out)

    def _relation_line(self, r: _Relation) -> str:
        money_note = ""
        if r.kind == "table" and any(c.name.endswith("_paise") for c in r.columns):
            money_note = " [money columns *_paise are integer paise: divide by 100.0 for INR]"
        cols = []
        for c in r.columns:
            tag = c.name + " " + c.type
            if c.pk:
                tag += " PK"
            if c.fk:
                tag += f" FK->{c.fk['table']}.{c.fk['column']}"
            cols.append(tag)
        kind = "VIEW" if r.kind == "view" else "TABLE"
        return f"- {r.name} ({kind}, grain: {r.grain}, {r.row_count} rows){money_note}: " + ", ".join(cols)

    def _categorical_lines(self) -> list[str]:
        seen: dict[str, list[Any]] = {}
        for r in self._relations.values():
            for c in r.columns:
                if c.name in KEY_DIMENSIONS and c.sample_values and c.name not in seen:
                    seen[c.name] = c.sample_values
        return [f"- {name}: " + ", ".join(str(v) for v in vals) for name, vals in seen.items()]

    def _warnings(self) -> list[str]:
        views = [n for n in APPROVED_VIEWS if n in self._relations]
        v_lines = "v_sales_lines" if "v_sales_lines" in views else (views[0] if views else "the approved views")
        v_orders = "v_orders" if "v_orders" in views else v_lines
        base = {"order_items", "payments", "returns", "orders"} & set(self._relations)
        warns = [
            f"- Prefer {', '.join(views)}: money is already in INR and they contain COMPLETED orders only.",
            f"- Revenue/profit/discount/units/return rate -> {v_lines} (one row per order line). "
            f"Order counts, AOV, customers, collected payments -> {v_orders} (one row per order).",
        ]
        if {"order_items", "payments"} <= base or {"order_items", "returns"} <= base:
            warns.append("- NEVER SUM money after joining order_items to payments or returns: an order has several "
                         "payments and a line can have several returns, so rows multiply (fan-out). Use the views, "
                         "which pre-aggregate them.")
        if "orders" in base:
            warns.append("- Cancelled/pending orders and failed payments exist only in the base tables "
                         "(orders, payments); the views exclude them.")
        warns.append("- Do not SUM v_orders.collected_inr or other order-level values after joining to v_sales_lines.")
        return warns
