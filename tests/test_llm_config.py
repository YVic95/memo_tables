def test_make_llm_uses_openrouter_settings_and_key_alias(monkeypatch):
    import graphs.llm as llm_module

    monkeypatch.setattr(
        llm_module,
        "get_saved_settings",
        lambda: {"provider": "openrouter", "model": "anthropic/claude-haiku-5.5"},
    )
    monkeypatch.setenv("OPEN_ROUTER_KEY", "test-openrouter-key")
    model = llm_module.make_llm()

    assert model.model_name == "anthropic/claude-haiku-5.5"
    assert model.openai_api_base == "https://openrouter.ai/api/v1"


def test_make_llm_supports_opencode_go_key_name(monkeypatch):
    import graphs.llm as llm_module

    monkeypatch.setattr(
        llm_module,
        "get_saved_settings",
        lambda: {"provider": "opencode", "model": "kimi-k2.6"},
    )
    monkeypatch.setenv("OPEN_CODE_GO_API_KEY", "test-opencode-key")
    model = llm_module.make_llm()

    assert model.model_name == "kimi-k2.6"
    assert model.openai_api_base == "https://opencode.ai/zen/go/v1"
    assert model.default_headers["x-opencode-session"]


def test_key_alias_precedence(monkeypatch):
    from graphs.llm import get_api_key

    monkeypatch.setenv("OPEN_CODE_GO_API_KEY", "go-key")
    monkeypatch.setenv("OPENCODE_API_KEY", "legacy-key")
    assert get_api_key("opencode") == "go-key"


def test_structured_runnable_resolves_active_llm_at_each_invocation(monkeypatch):
    from langchain_core.runnables import RunnableLambda
    import graphs.llm as llm_module

    class FakeModel:
        def __init__(self, value):
            self.value = value

        def with_structured_output(self, schema, **kwargs):
            return RunnableLambda(lambda _input: self.value)

    models = iter([FakeModel("first"), FakeModel("second")])
    session_ids = []

    def make_fake_llm(*, session_id):
        session_ids.append(session_id)
        return next(models)

    monkeypatch.setattr(llm_module, "make_llm", make_fake_llm)
    structured = llm_module.llm.with_structured_output(dict)

    assert structured.invoke("input", config={"configurable": {"thread_id": "conversation-42"}}) == "first"
    assert structured.invoke("input", config={"configurable": {"thread_id": "conversation-42"}}) == "second"
    assert session_ids == ["conversation-42", "conversation-42"]


def test_model_catalog_keeps_openrouter_ids_and_canonicalizes_opencode(monkeypatch):
    import graphs.llm as llm_module

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": "anthropic/claude-model"}, {"id": "google/gemma-model"}]}

    monkeypatch.setattr(llm_module, "get_api_key", lambda _provider: "test-key")
    monkeypatch.setattr(llm_module.httpx, "get", lambda *args, **kwargs: Response())

    assert llm_module.list_models("opencode") == ["claude-model", "gemma-model"]
    assert llm_module.list_models("openrouter") == ["anthropic/claude-model", "google/gemma-model"]


def test_decision_model_catalog_uses_decisions_modality_filter(monkeypatch):
    import graphs.llm as llm_module

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": "perplexity/pplx-decider-v1.3:free"}]}

    calls = []
    monkeypatch.setattr(llm_module, "get_api_key", lambda _provider: "test-key")
    monkeypatch.setattr(
        llm_module.httpx,
        "get",
        lambda *args, **kwargs: (calls.append((args, kwargs)) or Response()),
    )

    assert llm_module.list_decision_models() == ["perplexity/pplx-decider-v1.3:free"]
    assert calls[0][1]["params"] == {"output_modalities": "decisions"}


def test_decision_model_connection_uses_decisions_endpoint(monkeypatch):
    import graphs.llm as llm_module

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "model": "perplexity/pplx-decider-v1.3:free",
                "answers": {"is_accurate": {"noul": 0.99}},
            }

    calls = []
    monkeypatch.setattr(llm_module, "get_api_key", lambda _provider: "test-key")
    monkeypatch.setattr(
        llm_module.httpx,
        "post",
        lambda *args, **kwargs: (calls.append((args, kwargs)) or Response()),
    )

    result = llm_module.test_decision_model("perplexity/pplx-decider-v1.3:free")

    assert result["answers"]["is_accurate"]["noul"] == 0.99
    assert calls[0][0][0].endswith("/decisions")
