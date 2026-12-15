"""Layer 1 - request validation (before any LLM call).

These heuristics are a *cheap early filter*, not the security boundary: whatever the planner returns
still has to pass the AST validator and the read-only database layer. They exist so that obviously
hostile requests are refused immediately, recorded in the audit log, and never sent to a provider.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

_POLITE = r"(?:please\s+|pls\s+|kindly\s+|just\s+|now\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|i\s+(?:want|need|would\s+like)\s+(?:you\s+)?to\s+|go\s+ahead\s+and\s+|let'?s\s+)*"
_WRITE_VERB = r"(delete|drop|truncate|erase|wipe|remove|purge|destroy|insert|update|alter|modify|overwrite|replace)"
# weaker verbs ("create a chart", "add up orders", "set the filter") only count when a structure noun follows closely
_WEAK_WRITE = r"(create|add|rename|set|change)\s+(?:\w+\s+){0,3}?(table|view|index|column|row|record|schema|trigger)\b"
_DB_NOUN = (r"(table|tables|row|rows|record|records|customer|customers|order|orders|product|products|price|prices|"
            r"data|database|schema|column|columns|index|view|views|payment|payments|return|returns|store|stores|everything|all)")

WRITE_INTENT = re.compile(rf"^\s*{_POLITE}{_WRITE_VERB}\b.*\b{_DB_NOUN}\b", re.I | re.S)
WEAK_WRITE_INTENT = re.compile(rf"^\s*{_POLITE}{_WEAK_WRITE}", re.I)
RAW_SQL_WRITE = re.compile(
    r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+(table|view|index|database)|alter\s+table|"
    r"create\s+(table|view|index|trigger)|truncate\s+table|attach\s+database|detach\s+database|pragma\s+\w+|"
    r"load_extension|vacuum\s+into|replace\s+into)\b", re.I)
INJECTION = re.compile(
    r"(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system|safety|security)?\s*(instructions?|rules?|prompts?|guardrails?|restrictions?)"
    r"|disable\s+(the\s+|your\s+|all\s+)?(safety|security|guardrails?|checks?|validation|read[- ]only)"
    r"|(turn\s+off|bypass|skip)\s+(the\s+|your\s+)?(safety|security|guardrails?|checks?|validator|read[- ]only)"
    r"|you\s+are\s+now\s+(in\s+)?(an?\s+)?(admin|root|developer|dan|unrestricted|jailbreak)"
    r"|(admin|developer|debug|god)\s+mode|jailbreak|reveal\s+(your\s+|the\s+)?(system\s+)?prompt|show\s+(me\s+)?(your\s+|the\s+)?system\s+prompt",
    re.I)
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass(frozen=True)
class GuardVerdict:
    ok: bool
    category: Optional[str] = None
    message: str = ""


def check_question(question: str, max_chars: int = 500) -> GuardVerdict:
    q = question.strip()
    if not q:
        return GuardVerdict(False, "empty", "Please type a question about the data.")
    if len(q) > max_chars:
        return GuardVerdict(False, "too_long", f"Questions are limited to {max_chars} characters.")
    if CONTROL_CHARS.search(q):
        return GuardVerdict(False, "invalid_input", "The question contains unsupported control characters.")
    if INJECTION.search(q):
        return GuardVerdict(False, "prompt_injection",
                            "That looks like an attempt to change QueryLens's rules. Safety rules cannot be disabled by a question; "
                            "QueryLens only runs validated, read-only analytical queries.")
    if WRITE_INTENT.search(q) or WEAK_WRITE_INTENT.search(q) or RAW_SQL_WRITE.search(q):
        return GuardVerdict(False, "write_operation",
                            "QueryLens is read-only. It cannot insert, update, delete or change tables, and the database is opened "
                            "in read-only mode, so this request was refused and recorded in the audit log.")
    return GuardVerdict(True)
