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


class _FakeDecisionsResponse:
    def __init__(self, status_code=200, payload=None, text="", headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._payload


def _stub_decide_key(monkeypatch, responses):
    import graphs.llm as llm_module

    monkeypatch.setattr(llm_module, "get_api_key", lambda _provider: "test-key")
    monkeypatch.setattr(
        llm_module, "get_saved_decision_settings",
        lambda: {"provider": "openrouter", "model": "model-a/free",
                 "models": ["model-a/free", "model-b/paid"]},
    )
    calls = []
    queue = iter(responses)

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return next(queue)

    monkeypatch.setattr(llm_module.httpx, "post", post)
    return llm_module, calls


def _noul_payload(**answers):
    return {
        "model": "perplexity/pplx-decider-v1.3:free",
        "provider": "Perplexity",
        "answers": {k: {"type": "noul", "noul": v} for k, v in answers.items()},
        "usage": {"input_tokens": 10, "output_tokens": 2, "cost": 0},
    }


def test_decide_parses_batched_noul_and_defaults_to_saved_model(monkeypatch):
    llm_module, calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(payload=_noul_payload(is_noun=0.998, is_verb=0.028)),
    ])

    result = llm_module.decide(
        {"word": "casa"},
        {"is_noun": {"type": "noul", "instructions": "Is casa a noun?"},
         "is_verb": {"type": "noul", "instructions": "Is casa a verb?"}},
        backoff_base_s=0,
    )

    assert result["answers"]["is_noun"]["probability"] == 0.998
    assert result["answers"]["is_noun"]["label"] is True
    assert result["answers"]["is_noun"]["confidence"] is None  # pplx shape has none
    assert result["answers"]["is_verb"]["label"] is False
    assert result["attempts"] == 1
    assert calls[0][1]["json"]["model"] == "model-a/free"


def test_decide_falls_back_to_next_model_on_429_without_waiting(monkeypatch):
    llm_module, calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(status_code=429, text="rate limited"),
        _FakeDecisionsResponse(payload=_noul_payload(is_noun=0.9)),
    ])

    result = llm_module.decide(
        "state", {"is_noun": {"type": "noul", "instructions": "?"}},
        backoff_base_s=0,
    )

    assert result["answers"]["is_noun"]["probability"] == 0.9
    assert result["attempts"] == 2
    assert result["requested_model"] == "model-b/paid"
    assert [a["model"] for a in result["model_attempts"]] == ["model-a/free", "model-b/paid"]
    assert [a["status"] for a in result["model_attempts"]] == [429, 200]
    assert len(calls) == 2


def test_decide_second_round_retries_chain_after_all_models_fail(monkeypatch):
    llm_module, calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(status_code=429, text="rate limited"),
        _FakeDecisionsResponse(status_code=503, text="unavailable"),
        _FakeDecisionsResponse(payload=_noul_payload(is_noun=0.7)),
    ])

    result = llm_module.decide(
        "state", {"is_noun": {"type": "noul", "instructions": "?"}},
        rounds=2, backoff_base_s=0,
    )

    assert result["answers"]["is_noun"]["probability"] == 0.7
    assert result["attempts"] == 3
    assert len(calls) == 3


def test_decide_exhausts_chain_on_persistent_429(monkeypatch):
    llm_module, calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(status_code=429, text="rate limited"),
        _FakeDecisionsResponse(status_code=429, text="rate limited"),
    ])

    try:
        llm_module.decide(
            "state", {"q": {"type": "noul", "instructions": "?"}},
            backoff_base_s=0,
        )
        raise AssertionError("expected DecisionError")
    except llm_module.DecisionError as exc:
        assert exc.status == 429
        assert "All 2 decision model(s) failed" in str(exc)
        # Failure diagnostics mirror the success path's model_attempts.
        assert [a["model"] for a in exc.model_attempts] == ["model-a/free", "model-b/paid"]
        assert [a["status"] for a in exc.model_attempts] == [429, 429]
        assert [f["model"] for f in exc.failures] == ["model-a/free", "model-b/paid"]
        assert all(f["status"] == 429 for f in exc.failures)
    assert len(calls) == 2


def test_decide_moves_to_next_model_on_400_capability_error(monkeypatch):
    llm_module, calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(status_code=400, text="type not supported"),
        _FakeDecisionsResponse(payload=_noul_payload(q=0.5)),
    ])

    result = llm_module.decide(
        "state", {"q": {"type": "choice", "instructions": "?"}},
        backoff_base_s=0,
    )

    assert result["requested_model"] == "model-b/paid"
    assert len(calls) == 2


def test_decide_parses_choice_probabilities(monkeypatch):
    llm_module, _calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(payload={
            "model": "m", "provider": "p",
            "answers": {"category": {"type": "choice", "choice": "verb",
                                     "probabilities": {"noun": 0.1, "verb": 0.85},
                                     "confidence": 0.85}},
        }),
    ])

    result = llm_module.decide(
        "state", {"category": {"type": "choice", "instructions": "?"}},
        backoff_base_s=0,
    )

    answer = result["answers"]["category"]
    assert answer["choice"] == "verb"
    assert answer["label"] == "verb"
    assert answer["probability"] == 0.85


def test_decide_refusal_normalizes_to_missing_probability(monkeypatch):
    llm_module, _calls = _stub_decide_key(monkeypatch, [
        _FakeDecisionsResponse(payload={
            "model": "m", "provider": "p",
            "answers": {"q": {"type": "refusal"}},
        }),
    ])

    result = llm_module.decide(
        "state", {"q": {"type": "noul", "instructions": "?"}},
        backoff_base_s=0,
    )

    assert result["answers"]["q"]["probability"] is None
    assert result["answers"]["q"]["type"] == "refusal"


def _ans(probability, label):
    return {"type": "noul", "probability": probability, "label": label, "choice": None,
            "probabilities": None, "confidence": None, "score": None, "raw": {}}


def _fake_tier_decide(monkeypatch, tier1, tier2):
    llm_module, _calls = _stub_decide_key(monkeypatch, [])
    calls = []

    def fake_decide(state, questions, *, models=None, rounds=1, **kwargs):
        calls.append({"models": list(models or []), "keys": sorted(questions)})
        outcome = tier1 if models == ["typesafe/jev-1.16"] else tier2
        if isinstance(outcome, Exception):
            raise outcome
        return {"requested_model": models[0], "answers": outcome, "attempts": 1, "model_attempts": []}

    monkeypatch.setattr(llm_module, "decide", fake_decide)
    return llm_module, calls


_Q = {"is_verb": {"type": "noul", "instructions": "?"}}


def test_escalation_confident_primary_settles_without_tier2(monkeypatch):
    llm_module, calls = _fake_tier_decide(
        monkeypatch, tier1={"is_verb": _ans(0.02, False)}, tier2=AssertionError("must not be called"),
    )

    result = llm_module.decide_with_escalation("s", _Q, secondary_models=["pplx/free"])

    assert result["answers"]["is_verb"]["tier"] == 1
    assert result["answers"]["is_verb"]["confident"] is True
    assert len(calls) == 1


def test_escalation_uncertain_question_goes_to_secondary_only(monkeypatch):
    llm_module, calls = _fake_tier_decide(
        monkeypatch,
        tier1={"is_verb": _ans(0.41, False), "is_noun": _ans(0.99, True)},
        tier2={"is_verb": _ans(0.03, False)},
    )
    questions = {**_Q, "is_noun": {"type": "noul", "instructions": "?"}}

    result = llm_module.decide_with_escalation("s", questions, secondary_models=["pplx/free"])

    assert calls[1]["keys"] == ["is_verb"]  # confident is_noun never re-asked
    assert result["answers"]["is_verb"]["source_model"] == "pplx/free"
    assert result["answers"]["is_verb"]["tier"] == 2
    assert result["answers"]["is_verb"]["confident"] is True
    assert result["answers"]["is_noun"]["tier"] == 1


def test_escalation_all_tiers_failed_carries_failure_trail(monkeypatch):
    import graphs.llm as llm_module

    attempts1 = [{"model": "primary-x", "status": None, "latency_s": 0.1},
                 {"model": "primary-x", "status": 503, "latency_s": 0.2}]
    attempts2 = [{"model": "secondary-y", "status": 429, "latency_s": 0.1}]
    llm_module, _calls = _fake_tier_decide(
        monkeypatch,
        tier1=llm_module.DecisionError("primary down", status=None,
                                       model_attempts=attempts1,
                                       failures=[{"model": "primary-x", "status": None, "error": "transport"}]),
        tier2=llm_module.DecisionError("secondary down", status=429,
                                       model_attempts=attempts2,
                                       failures=[{"model": "secondary-y", "status": 429, "error": "rate limited"}]),
    )

    try:
        llm_module.decide_with_escalation(
            "s", _Q, secondary_models=["secondary-y"], use_generative_judge=False)
        raise AssertionError("expected DecisionError")
    except llm_module.DecisionError as exc:
        message = str(exc)
        assert "primary-x -> transport error" in message
        assert "secondary-y -> 429" in message
        assert [t["tier"] for t in exc.trail] == [1, 2]
        assert exc.trail[0]["model_attempts"] == attempts1
        assert exc.trail[0]["failures"][0]["error"] == "transport"
        assert exc.trail[1]["model_attempts"] == attempts2


def test_escalation_generative_judge_when_secondary_unavailable(monkeypatch):
    import graphs.llm as llm_module

    llm_module, _calls = _fake_tier_decide(
        monkeypatch,
        tier1={"is_verb": _ans(0.41, False)},
        tier2=llm_module.DecisionError("all models failed", status=429),
    )
    monkeypatch.setattr(llm_module, "_run_generative_judge", lambda *a: {
        "is_verb": llm_module.GenerativeQuestionVerdict(
            key="is_verb", probability=0.04, label="false", believable=True, reason="casa is a noun"),
    })

    result = llm_module.decide_with_escalation("s", _Q, secondary_models=["pplx/free"])

    answer = result["answers"]["is_verb"]
    assert answer["tier"] == 3
    assert answer["source_model"] == "generative"
    assert answer["probability"] == 0.04
    assert answer["label"] is False
    assert answer["believable"] is True


def test_escalation_judge_arbitrates_when_secondary_contradicts_primary(monkeypatch):
    llm_module, _calls = _fake_tier_decide(
        monkeypatch,
        tier1={"is_verb": _ans(0.30, False)},
        tier2={"is_verb": _ans(0.95, True)},
    )
    monkeypatch.setattr(llm_module, "_run_generative_judge", lambda *a: {
        "is_verb": llm_module.GenerativeQuestionVerdict(
            key="is_verb", probability=0.93, label="true", believable=False, reason="context is verbal"),
    })

    result = llm_module.decide_with_escalation("s", _Q, secondary_models=["pplx/free"])

    assert result["answers"]["is_verb"]["tier"] == 3
    assert result["answers"]["is_verb"]["label"] is True


def test_escalation_judge_failure_keeps_secondary_answer_as_unconfident(monkeypatch):
    llm_module, _calls = _fake_tier_decide(
        monkeypatch,
        tier1={"is_verb": _ans(0.41, False)},
        tier2={"is_verb": _ans(0.55, True)},
    )

    def boom(*args):
        raise RuntimeError("judge unavailable")

    monkeypatch.setattr(llm_module, "_run_generative_judge", boom)

    result = llm_module.decide_with_escalation("s", _Q, secondary_models=["pplx/free"])

    answer = result["answers"]["is_verb"]
    assert answer["tier"] == 2
    assert answer["confident"] is False
    assert result["escalation_trail"][-1]["status"] == "error"


def test_saved_decision_settings_fall_back_to_env_without_db(monkeypatch):
    import graphs.llm as llm_module
    from sqlalchemy.exc import SQLAlchemyError

    class BrokenSession:
        def __enter__(self):
            raise SQLAlchemyError("no db")

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("database.SessionLocal", lambda: BrokenSession())
    monkeypatch.setenv("DECISION_MODEL", "perplexity/pplx-decider-v1.3:free")
    monkeypatch.delenv("DECISION_MODELS", raising=False)
    assert llm_module.get_saved_decision_settings() == {
        "provider": "openrouter",
        "model": "perplexity/pplx-decider-v1.3:free",
        "models": ["perplexity/pplx-decider-v1.3:free"],
    }
