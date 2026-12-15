"""Builds the fully-wired AnalystAgent (used by the FastAPI app and by the benchmark runner)."""
from __future__ import annotations

from dataclasses import dataclass

from app.agent.pipeline import AnalystAgent
from app.audit.store import AppStore
from app.config import Settings, get_settings
from app.execution.executor import QueryExecutor, SafeQueryGateway
from app.providers.base import PlannerProvider
from app.schema.introspect import SchemaService
from app.semantics.dictionary import BusinessDictionary


@dataclass
class Services:
    settings: Settings
    schema: SchemaService
    dictionary: BusinessDictionary
    gateway: SafeQueryGateway
    store: AppStore
    provider: PlannerProvider
    agent: AnalystAgent


def build_provider(settings: Settings, dictionary: BusinessDictionary, mode: str = "auto") -> PlannerProvider:
    """mode: auto -> live LLM when configured else demo; live -> require LLM; demo -> rule-based planner."""
    from app.providers.demo import DemoRulesPlanner
    from app.providers.openai_compat import OpenAICompatProvider
    if mode == "demo" or (mode == "auto" and not settings.llm_configured):
        return DemoRulesPlanner(dictionary, settings.analytics_db_path)
    if not (settings.llm_api_key and settings.llm_base_url and settings.llm_model):
        raise RuntimeError("Live mode requested but LLM_BASE_URL / LLM_API_KEY / LLM_MODEL are not all set.")
    return OpenAICompatProvider(settings.llm_base_url, settings.llm_api_key, settings.llm_model,
                                timeout=settings.llm_timeout_s, name=settings.llm_provider or "llm")


def build_services(settings: Settings | None = None, mode: str = "auto", app_db_path=None) -> Services:
    settings = settings or get_settings()
    dictionary = BusinessDictionary.load(settings.dictionary_path)
    schema = SchemaService(settings.analytics_db_path, settings.descriptions_path, dictionary)
    executor = QueryExecutor(settings.analytics_db_path, schema.allowed_relations(),
                             max_rows=settings.max_rows, timeout_s=settings.query_timeout_s)
    gateway = SafeQueryGateway(executor, settings.max_sql_chars)
    store = AppStore(app_db_path or settings.app_db_path)
    store.init()
    provider = build_provider(settings, dictionary, mode)
    fallback = None
    if provider.mode == "live_llm" and settings.fallback_to_demo:
        from app.providers.demo import DemoRulesPlanner
        fallback = DemoRulesPlanner(dictionary, settings.analytics_db_path)
    agent = AnalystAgent(settings, schema, dictionary, gateway, store, provider, fallback)
    return Services(settings, schema, dictionary, gateway, store, provider, agent)


def build_agent(mode: str = "auto", app_db_path=None) -> AnalystAgent:
    return build_services(mode=mode, app_db_path=app_db_path).agent
