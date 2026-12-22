"""Dynamically configured OpenAI-compatible chat model for graph runs."""

import os
import uuid
from typing import Any

import httpx
from dotenv import load_dotenv
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_openai import ChatOpenAI
from sqlalchemy.exc import SQLAlchemyError

load_dotenv()

DEFAULTS = {
    "opencode": {
        "label": "OpenCode Go",
        "endpoint": "https://opencode.ai/zen/go/v1",
        "model": "kimi-k2.6",
    },
    "openrouter": {
        "label": "OpenRouter",
        "endpoint": "https://openrouter.ai/api/v1",
        "model": "anthropic/claude-haiku-5.5",
    },
}


def get_api_key(provider: str) -> str | None:
    names = (
        ("OPEN_CODE_GO_API_KEY", "OPENCODE_API_KEY")
        if provider == "opencode"
        else ("OPEN_ROUTER_KEY", "OPENROUTER_API_KEY")
    )
    return next((os.getenv(name) for name in names if os.getenv(name)), None)


def get_saved_settings() -> dict[str, str]:
    """Read the selected provider/model, falling back safely before migration."""
    from database import SessionLocal
    from models.ai_settings import AiSettings

    try:
        with SessionLocal() as db:
            row = db.get(AiSettings, 1)
            if row:
                provider = row.provider if row.provider in DEFAULTS else "openrouter"
                return {"provider": provider, "model": row.model}
    except SQLAlchemyError:
        # Keep app imports and graph construction usable before migrations run.
        pass
    provider = os.getenv("AI_PROVIDER", "openrouter").strip().lower()
    if provider not in DEFAULTS:
        provider = "openrouter"
    return {
        "provider": provider,
        "model": os.getenv("AI_MODEL", DEFAULTS[provider]["model"]),
    }


def _session_id(config: Any = None) -> str:
    if isinstance(config, dict):
        configurable = config.get("configurable") or {}
        if isinstance(configurable, dict) and configurable.get("thread_id"):
            return str(configurable["thread_id"])
    return str(uuid.uuid4())


def make_llm(
    provider: str | None = None,
    model: str | None = None,
    session_id: str | None = None,
) -> ChatOpenAI:
    settings = get_saved_settings()
    selected_provider = provider or settings["provider"]
    if selected_provider not in DEFAULTS:
        raise ValueError("Unsupported AI provider")
    selected_model = model or settings["model"]
    api_key = get_api_key(selected_provider)
    if not api_key:
        env_name = "OPEN_CODE_GO_API_KEY" if selected_provider == "opencode" else "OPEN_ROUTER_KEY"
        raise RuntimeError(f"{env_name} is not configured in the server environment")
    options: dict[str, Any] = {}
    if selected_provider == "opencode":
        options["default_headers"] = {
            "x-opencode-session": session_id or str(uuid.uuid4()),
            "User-Agent": "memo-tables/1.0",
        }
    return ChatOpenAI(
        model=selected_model,
        base_url=DEFAULTS[selected_provider]["endpoint"],
        api_key=api_key,
        **options,
    )


def list_models(provider: str) -> list[str]:
    if provider not in DEFAULTS:
        raise ValueError("Unsupported AI provider")
    api_key = get_api_key(provider)
    if not api_key:
        raise RuntimeError("The provider API key is not configured in the server environment")
    response = httpx.get(
        f"{DEFAULTS[provider]['endpoint']}/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20,
    )
    response.raise_for_status()
    body = response.json()
    entries = body.get("data", body.get("models", []))
    models = [
        entry if isinstance(entry, str) else entry.get("id")
        for entry in entries
        if isinstance(entry, str) or (isinstance(entry, dict) and isinstance(entry.get("id"), str))
    ]
    if provider == "opencode":
        legacy_prefixes = ("anthropic/", "openai/", "google/", "opencode/")
        models = [
            next((model[len(prefix):] for prefix in legacy_prefixes if model.startswith(prefix)), model)
            for model in models
        ]
    return sorted(set(models), key=str.casefold)


def list_decision_models() -> list[str]:
    """List OpenRouter models exposed specifically for its Decisions API."""
    api_key = get_api_key("openrouter")
    if not api_key:
        raise RuntimeError("The OpenRouter API key is not configured in the server environment")
    response = httpx.get(
        f"{DEFAULTS['openrouter']['endpoint']}/models",
        params={"output_modalities": "decisions"},
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=20,
    )
    response.raise_for_status()
    body = response.json()
    entries = body.get("data", body.get("models", []))
    models = [
        entry if isinstance(entry, str) else entry.get("id")
        for entry in entries
        if isinstance(entry, str) or (isinstance(entry, dict) and isinstance(entry.get("id"), str))
    ]
    return sorted(set(models), key=str.casefold)


def test_decision_model(model: str) -> dict[str, Any]:
    """Send a minimal judgment using OpenRouter's dedicated Decisions API."""
    api_key = get_api_key("openrouter")
    if not api_key:
        raise RuntimeError("The OpenRouter API key is not configured in the server environment")
    response = httpx.post(
        f"{DEFAULTS['openrouter']['endpoint']}/decisions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "state": {"statement": "Water is wet."},
            "questions": {
                "is_accurate": {
                    "type": "noul",
                    "instructions": "Is the statement accurate?",
                    "criteria": {
                        "true": "The statement is generally accurate.",
                        "false": "The statement is not generally accurate.",
                    },
                }
            },
        },
        timeout=45,
    )
    response.raise_for_status()
    return response.json()


class ConfiguredLLM(Runnable[Any, Any]):
    """Resolve provider/model at invocation so admin changes apply immediately."""

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        return make_llm(session_id=_session_id(config)).invoke(input, config=config, **kwargs)

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        def invoke_structured(input: Any, config: Any = None) -> Any:
            return make_llm(session_id=_session_id(config)).with_structured_output(
                schema, **kwargs
            ).invoke(input, config=config)

        return RunnableLambda(invoke_structured)


llm = ConfiguredLLM()
