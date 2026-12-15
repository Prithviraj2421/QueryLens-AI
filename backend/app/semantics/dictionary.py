"""Business dictionary service: loads and validates data/business_dictionary.json and exposes
metric matching and compact prompt text. Definitions live in the JSON file only."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from app.models.schemas import MetricRef

_REQUIRED_METRIC_KEYS = ("id", "name", "unit", "definition", "sql", "source")
_REQUIRED_TOP_KEYS = ("version", "dataset_version", "global_rules", "grains", "metrics", "query_patterns")


class DictionaryError(ValueError):
    """Raised when the dictionary JSON is structurally invalid."""


class BusinessDictionary:
    def __init__(self, data: dict[str, Any]) -> None:
        self._validate(data)
        self._data = data
        self.version: str = str(data["version"])
        self.dataset_version: str = str(data["dataset_version"])
        self._by_id: dict[str, dict] = {m["id"]: m for m in data["metrics"]}
        # (lowercased phrase, metric id) sorted longest phrase first so that
        # "return rate" is tried before "return"/"returns".
        phrases: list[tuple[str, str]] = []
        for m in data["metrics"]:
            for p in [m["name"], m["id"].replace("_", " "), *m.get("synonyms", [])]:
                phrases.append((p.lower().strip(), m["id"]))
            # name like "Average order value (AOV)": also index the text without parentheses
            stripped = re.sub(r"\(.*?\)", "", m["name"]).strip().lower()
            if stripped:
                phrases.append((stripped, m["id"]))
        phrases = sorted(set(phrases), key=lambda t: (-len(t[0]), t[0]))
        self._patterns: list[tuple[re.Pattern[str], str]] = [
            (re.compile(r"(?<![a-z0-9_])" + re.escape(p) + r"(?![a-z0-9_])"), mid) for p, mid in phrases
        ]

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path: Path) -> "BusinessDictionary":
        with open(path, "r", encoding="utf-8") as fh:
            return cls(json.load(fh))

    @staticmethod
    def _validate(data: dict[str, Any]) -> None:
        missing = [k for k in _REQUIRED_TOP_KEYS if k not in data]
        if missing:
            raise DictionaryError(f"dictionary missing keys: {missing}")
        seen: set[str] = set()
        for m in data["metrics"]:
            absent = [k for k in _REQUIRED_METRIC_KEYS if k not in m]
            if absent:
                raise DictionaryError(f"metric {m.get('id', '?')} missing keys: {absent}")
            if m["id"] in seen:
                raise DictionaryError(f"duplicate metric id: {m['id']}")
            seen.add(m["id"])

    # ------------------------------------------------------------------ access
    def metrics(self) -> list[dict]:
        return list(self._data["metrics"])

    def get(self, metric_id: str) -> dict | None:
        return self._by_id.get(metric_id)

    def raw(self) -> dict:
        return self._data

    def refs(self, metric_ids: list[str]) -> list[MetricRef]:
        return [
            MetricRef(id=m["id"], name=m["name"], definition=m["definition"], unit=m["unit"])
            for mid in metric_ids if (m := self._by_id.get(mid)) is not None
        ]

    # ------------------------------------------------------------------ matching
    def match_metrics(self, text: str) -> list[str]:
        """Metric ids mentioned in text, ordered by longest matching phrase first.

        Matched spans are blanked out so a shorter synonym inside an already matched longer
        phrase cannot fire (e.g. "return rate" must not also yield "returned_units" via "returns").
        """
        remaining = text.lower()
        found: list[str] = []
        for pattern, metric_id in self._patterns:
            if pattern.search(remaining):
                remaining = pattern.sub(lambda mt: " " * len(mt.group(0)), remaining)
                if metric_id not in found:
                    found.append(metric_id)
        return found

    # ------------------------------------------------------------------ prompt text
    def prompt_block(self, metric_ids: list[str] | None = None) -> str:
        """Compact definitions for the LLM. metric_ids=None (or empty) -> all metrics."""
        selected = [self._by_id[i] for i in (metric_ids or []) if i in self._by_id] or self.metrics()
        d = self._data
        lines = ["BUSINESS RULES:"]
        lines += [f"- {k}: {v}" for k, v in d["global_rules"].items()]
        lines.append("GRAINS:")
        lines += [f"- {k}: {v}" for k, v in d["grains"].items()]
        lines.append("METRICS (id | unit | SQL expression | source view | definition):")
        for m in selected:
            lines.append(f"- {m['id']} | {m['unit']} | {m['sql']} | {m['source']} | {m['definition']}")
            if m.get("caveats"):
                lines.append("    caveat: " + " ".join(m["caveats"]))
        lines.append("QUERY PATTERNS:")
        lines += [f"- {p}" for p in d["query_patterns"]]
        return "\n".join(lines)
