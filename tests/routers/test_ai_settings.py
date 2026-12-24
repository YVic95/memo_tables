from routers.ai_settings import (
    AiSettingsUpdate,
    DecisionModelSettingsUpdate,
    get_ai_settings,
    update_ai_settings,
    update_decision_model_settings,
)


def test_ai_settings_are_persisted_in_database(db_session, monkeypatch):
    monkeypatch.setenv("OPEN_CODE_GO_API_KEY", "configured-go-key")
    initial = get_ai_settings({}, db_session)
    assert initial["provider"] == "openrouter"
    assert initial["decisionProvider"] == "openrouter"
    assert initial["decisionModel"] == "perplexity/pplx-decider-v1.3:free"

    updated = update_ai_settings(
        AiSettingsUpdate(provider="opencode", model="kimi-k2.6"),
        {},
        db_session,
    )

    assert updated == {
        "provider": "opencode",
        "model": "kimi-k2.6",
        "keyConfigured": True,
    }
    fetched = get_ai_settings({}, db_session)
    assert fetched["provider"] == "opencode"
    assert fetched["model"] == "kimi-k2.6"


def test_decision_model_settings_are_separate_and_persisted(db_session, monkeypatch):
    monkeypatch.setenv("OPEN_ROUTER_KEY", "configured-openrouter-key")
    initial = get_ai_settings({}, db_session)
    assert initial["decisionProvider"] == "openrouter"

    updated = update_decision_model_settings(
        DecisionModelSettingsUpdate(provider="openrouter", model="perplexity/decider-flash"),
        {},
        db_session,
    )

    assert updated == {
        "provider": "openrouter",
        "model": "perplexity/decider-flash",
        "models": ["perplexity/decider-flash"],
        "keyConfigured": True,
    }
    fetched = get_ai_settings({}, db_session)
    assert fetched["decisionModel"] == "perplexity/decider-flash"
    assert fetched["decisionModels"] == ["perplexity/decider-flash"]
    assert fetched["provider"] == "openrouter"
    assert fetched["model"] == "anthropic/claude-haiku-5.5"


def test_decision_model_chain_is_persisted_in_priority_order(db_session, monkeypatch):
    monkeypatch.setenv("OPEN_ROUTER_KEY", "configured-openrouter-key")
    updated = update_decision_model_settings(
        DecisionModelSettingsUpdate(
            provider="openrouter",
            models=["perplexity/pplx-decider-v1.3:free", "typesafe/jev-1.16",
                    "perplexity/pplx-decider-v1.3:free", " "],
        ),
        {},
        db_session,
    )
    assert updated["model"] == "perplexity/pplx-decider-v1.3:free"
    assert updated["models"] == ["perplexity/pplx-decider-v1.3:free", "typesafe/jev-1.16"]
    fetched = get_ai_settings({}, db_session)
    assert fetched["decisionModels"] == ["perplexity/pplx-decider-v1.3:free", "typesafe/jev-1.16"]
