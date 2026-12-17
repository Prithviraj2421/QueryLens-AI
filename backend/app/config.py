"""Central configuration, read from environment variables (and an optional .env file).

No secrets are hardcoded. LLM credentials/model names come ONLY from the environment.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # optional convenience for local development
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

REPO_ROOT = Path(__file__).resolve().parents[2]
if load_dotenv:
    load_dotenv(REPO_ROOT / ".env")


def _f(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    # --- data ---
    analytics_db_path: Path = field(default_factory=lambda: Path(_f("ANALYTICS_DB_PATH", str(REPO_ROOT / "data" / "retail.db"))))
    # On Vercel the deployment bundle is read-only; only /tmp is writable (and it is per-instance + ephemeral).
    app_db_path: Path = field(default_factory=lambda: Path(_f(
        "APP_DB_PATH", "/tmp/querylens/app.db" if os.environ.get("VERCEL") else str(REPO_ROOT / "runtime" / "app.db"))))
    dictionary_path: Path = field(default_factory=lambda: REPO_ROOT / "data" / "business_dictionary.json")
    descriptions_path: Path = field(default_factory=lambda: REPO_ROOT / "data" / "schema_descriptions.json")
    summary_path: Path = field(default_factory=lambda: REPO_ROOT / "data" / "dataset_summary.json")
    eval_results_path: Path = field(default_factory=lambda: REPO_ROOT / "evaluation" / "results" / "latest.json")
    frontend_dist: Path = field(default_factory=lambda: REPO_ROOT / "frontend" / "dist")
    # --- safety limits ---
    max_rows: int = field(default_factory=lambda: int(_f("MAX_ROWS", "500")))
    query_timeout_s: float = field(default_factory=lambda: float(_f("QUERY_TIMEOUT_S", "3.0")))
    max_question_chars: int = 500
    max_sql_chars: int = 6000
    max_concurrent_requests: int = field(default_factory=lambda: int(_f("MAX_CONCURRENT", "4")))
    rate_limit_per_minute: int = field(default_factory=lambda: int(_f("RATE_LIMIT_PER_MINUTE", "30")))
    # --- LLM (OpenAI-compatible chat-completions endpoint; works with Gemini, Groq, OpenRouter...) ---
    llm_provider: str = field(default_factory=lambda: _f("LLM_PROVIDER", ""))        # label only, e.g. "gemini"
    llm_base_url: str = field(default_factory=lambda: _f("LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: _f("LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: _f("LLM_MODEL", ""))
    llm_timeout_s: float = field(default_factory=lambda: float(_f("LLM_TIMEOUT_S", "30")))
    explain_with_llm: bool = field(default_factory=lambda: _f("EXPLAIN_WITH_LLM", "false").lower() == "true")
    fallback_to_demo: bool = field(default_factory=lambda: _f("FALLBACK_TO_DEMO", "true").lower() == "true")
    force_demo_mode: bool = field(default_factory=lambda: _f("FORCE_DEMO_MODE", "false").lower() == "true")
    cors_origins: tuple[str, ...] = field(default_factory=lambda: tuple(o.strip() for o in _f("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()))

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key and self.llm_base_url and self.llm_model) and not self.force_demo_mode


def get_settings() -> Settings:
    return Settings()
