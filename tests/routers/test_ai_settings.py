from routers.ai_settings import AiSettingsUpdate, get_ai_settings, update_ai_settings


def test_ai_settings_are_persisted_in_database(db_session, monkeypatch):
    monkeypatch.setenv("OPEN_CODE_GO_API_KEY", "configured-go-key")
    initial = get_ai_settings({}, db_session)
    assert initial["provider"] == "openrouter"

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
