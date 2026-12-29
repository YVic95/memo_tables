"""Dynamically configured OpenAI-compatible chat model for graph runs."""

import os
import random
import time
import uuid
from typing import Any

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, Field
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


DEFAULT_DECISION_MODEL = "perplexity/pplx-decider-v1.3:free"
# Escalation tier 1 (decide_with_escalation): specialized decider that is
# cheap, fast, and not subject to the free Perplexity model's rate window.
DEFAULT_PRIMARY_DECISION_MODEL = "typesafe/jev-1.16"

# Live-verified 2026-12-24 against the saved free decider: bursts of calls
# return HTTP 429 ("Token rate limit exceeded") with no Retry-After header,
# while a single call after ~a minute idle succeeds in ~0.5s. decide() therefore
# walks a priority chain of models and moves to the next on failure instead
# of sleeping. (Client-side pacing was removed at admin request 2026-12-25:
# Jev is not subject to the free Perplexity rate window, and the 1s floor
# dominated word-suitability latency across ~81 sequential batches.)


def _clean_model_chain(models: Any, head: str | None = None) -> list[str]:
    chain: list[str] = []
    for candidate in models or []:
        if isinstance(candidate, str) and candidate.strip() and candidate.strip() not in chain:
            chain.append(candidate.strip())
    if head and head.strip() and head.strip() not in chain:
        chain.insert(0, head.strip())
    return chain


def get_saved_decision_settings() -> dict[str, Any]:
    """Read the pre-selected decision model chain, falling back safely pre-migration."""
    from database import SessionLocal
    from models.ai_settings import AiSettings

    try:
        with SessionLocal() as db:
            row = db.get(AiSettings, 1)
            if row:
                chain = _clean_model_chain(getattr(row, "decision_models", None), row.decision_model)
                if chain:
                    provider = row.decision_provider if row.decision_provider == "openrouter" else "openrouter"
                    return {"provider": provider, "model": chain[0], "models": chain}
    except SQLAlchemyError:
        pass
    env_chain = _clean_model_chain(os.getenv("DECISION_MODELS", "").split(","))
    head = env_chain[0] if env_chain else os.getenv("DECISION_MODEL", DEFAULT_DECISION_MODEL)
    return {"provider": "openrouter", "model": head, "models": env_chain or [head]}


class DecisionError(RuntimeError):
    """A decision call failed in a way retrying (within one call) cannot fix."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        body: str = "",
        model_attempts: list[dict[str, Any]] | None = None,
        failures: list[dict[str, Any]] | None = None,
        trail: list[dict[str, Any]] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.body = body
        # Per-model diagnostics, mirroring the success path's model_attempts
        # (additive: older callers that only read status/body are unaffected).
        self.model_attempts = list(model_attempts or [])
        self.failures = list(failures or [])
        self.trail = list(trail or [])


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


def _normalize_decision_answer(raw: Any) -> dict[str, Any]:
    """Map one raw answer (any question type) onto a common shape.

    Live shape for the saved model is {"type": "noul", "noul": <0..1>} with
    no confidence field; other providers add confidence/probabilities and
    support choice/score. Missing or refusal answers normalize to
    probability=None so callers fail closed instead of guessing.
    """
    if not isinstance(raw, dict):
        return {"type": None, "probability": None, "label": None, "choice": None,
                "probabilities": None, "confidence": None, "score": None, "raw": raw}
    answer_type = raw.get("type")
    probabilities = raw.get("probabilities") if isinstance(raw.get("probabilities"), dict) else None
    confidence = raw.get("confidence") if isinstance(raw.get("confidence"), (int, float)) else None
    probability: float | None = None
    label: bool | str | None = None
    choice: str | None = None
    score = raw.get("score") if isinstance(raw.get("score"), (int, float)) else None
    if isinstance(raw.get("noul"), (int, float)):
        answer_type = answer_type or "noul"
        probability = float(raw["noul"])
        label = probability >= 0.5
    elif isinstance(raw.get("choice"), str):
        answer_type = answer_type or "choice"
        choice = raw["choice"]
        label = choice
        if probabilities and isinstance(probabilities.get(choice), (int, float)):
            probability = float(probabilities[choice])
        elif confidence is not None:
            probability = float(confidence)
    return {
        "type": answer_type,
        "probability": probability,
        "label": label,
        "choice": choice,
        "probabilities": probabilities,
        "confidence": confidence,
        "score": float(score) if score is not None else None,
        "raw": raw,
    }


def _retry_delay(response: Any, attempt: int, base_s: float, cap_s: float) -> float:
    headers = getattr(response, "headers", None) or {}
    retry_after = headers.get("retry-after") or headers.get("Retry-After")
    if retry_after:
        try:
            return min(float(retry_after), cap_s)
        except ValueError:
            pass
    backoff = min(base_s * (2 ** (attempt - 1)), cap_s)
    return backoff + random.uniform(0, base_s * 0.25)


def decide(
    state: Any,
    questions: dict[str, dict[str, Any]],
    *,
    model: str | None = None,
    models: list[str] | None = None,
    rounds: int = 1,
    backoff_base_s: float = 5.0,
    backoff_cap_s: float = 30.0,
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Ask the saved decision model chain typed questions about ``state``.

    Walks the chain in priority order: the first healthy model serves, and
    any failure (429 rate limit, 5xx, transport error, or a 400 such as an
    unsupported question type for that model) moves immediately to the next
    model — no sleeping while alternatives exist. Only when every model in
    the chain has failed does it wait (exponential backoff, Retry-After if
    sent) and start another round, up to ``rounds`` total rounds.
    ``model=`` pins a single model; ``models=`` overrides the saved chain.

    Returns {"model", "provider", "answers": {key: normalized}, "usage",
    "latency_s", "attempts", "model_attempts": [{model, status, latency_s}],
    "raw"}. Raises DecisionError when the whole chain is exhausted — callers
    should leave the unit of work queued/pending, not treat it as decided.
    """
    if not questions:
        raise ValueError("decide() requires at least one question")
    if rounds < 1:
        raise ValueError("rounds must be >= 1")
    settings = get_saved_decision_settings()
    if model:
        chain = [model]
    elif models:
        chain = _clean_model_chain(models)
    else:
        chain = _clean_model_chain(settings.get("models"), settings.get("model"))
    if not chain:
        raise DecisionError("No decision model configured")
    api_key = get_api_key("openrouter")
    if not api_key:
        raise RuntimeError("The OpenRouter API key is not configured in the server environment")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    url = f"{DEFAULTS['openrouter']['endpoint']}/decisions"

    started = time.monotonic()
    model_attempts: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    last_response: Any = None
    for round_no in range(1, rounds + 1):
        if round_no > 1:
            time.sleep(_retry_delay(last_response, round_no - 1, backoff_base_s, backoff_cap_s))
        for candidate in chain:
            attempt_started = time.monotonic()
            payload = {"model": candidate, "state": state, "questions": questions}
            try:
                response = httpx.post(url, headers=headers, json=payload, timeout=timeout_s)
            except httpx.HTTPError as exc:
                model_attempts.append({"model": candidate, "status": None,
                                       "latency_s": round(time.monotonic() - attempt_started, 3)})
                failures.append({"model": candidate, "status": None, "error": str(exc)})
                continue
            last_response = response
            status = getattr(response, "status_code", 200)
            model_attempts.append({"model": candidate, "status": status,
                                   "latency_s": round(time.monotonic() - attempt_started, 3)})
            if status >= 400:
                failures.append({"model": candidate, "status": status,
                                 "error": getattr(response, "text", "")[:300]})
                continue
            try:
                data = response.json()
            except ValueError as exc:
                failures.append({"model": candidate, "status": status, "error": "invalid JSON"})
                continue
            if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
                failures.append({"model": candidate, "status": status,
                                 "error": "response has no 'answers' object"})
                continue
            return {
                "model": data.get("model") or candidate,
                "requested_model": candidate,
                "provider": data.get("provider"),
                "answers": {key: _normalize_decision_answer(ans) for key, ans in data["answers"].items()},
                "usage": data.get("usage") or {},
                "latency_s": round(time.monotonic() - started, 3),
                "attempts": len(model_attempts),
                "model_attempts": model_attempts,
                "raw": data,
            }
    summary = "; ".join(
        f"{f['model']} -> {f['status'] if f['status'] is not None else f['error']}" for f in failures
    )
    raise DecisionError(
        f"All {len(chain)} decision model(s) failed after {rounds} round(s): {summary}",
        status=failures[-1]["status"] if failures else None,
        body="; ".join(f.get("error", "") for f in failures)[-1000:],
        model_attempts=model_attempts,
        failures=failures,
    )


class GenerativeQuestionVerdict(BaseModel):
    key: str
    probability: float | None = Field(default=None, ge=0.0, le=1.0)
    label: str = ""
    believable: bool = False
    reason: str = ""


class GenerativeVerdict(BaseModel):
    decisions: list[GenerativeQuestionVerdict] = Field(default_factory=list)


def _is_confident_answer(answer: dict[str, Any] | None, confident_at: float) -> bool:
    if not answer:
        return False
    probability = answer.get("probability")
    if probability is None:
        return False
    return probability >= confident_at or probability <= 1.0 - confident_at


def _annotate_answer(answer: dict[str, Any], source_model: str, tier: int, confident_at: float) -> dict[str, Any]:
    annotated = dict(answer)
    annotated["source_model"] = source_model
    annotated["tier"] = tier
    annotated["confident"] = _is_confident_answer(answer, confident_at)
    return annotated


def _run_generative_judge(
    state: Any,
    questions: dict[str, dict[str, Any]],
    prior_answers: dict[str, dict[str, Any]],
) -> dict[str, GenerativeQuestionVerdict]:
    """Final tier: the saved generative model arbitrates still-uncertain questions."""
    prompt = (
        "You are the final judge for linguistic classification decisions. Earlier automated "
        "decision models answered uncertainly or disagreed. For each question below, give the "
        "probability (0 to 1) that the statement is true — for a choice question, the probability "
        "that your label is the correct choice — plus your label ('true'/'false' for yes/no "
        "questions, or the winning option key for choice questions), whether the earlier answer "
        "was believable, and a one-sentence reason.\n\n"
        f"STATE:\n{state}\n\n"
        f"QUESTIONS:\n{questions}\n\n"
        f"EARLIER ANSWERS:\n{prior_answers}\n"
    )
    verdict = llm.with_structured_output(GenerativeVerdict).invoke(prompt)
    decisions = verdict.decisions if isinstance(verdict, GenerativeVerdict) else verdict.get("decisions", [])
    by_key: dict[str, GenerativeQuestionVerdict] = {}
    for decision in decisions:
        parsed = decision if isinstance(decision, GenerativeQuestionVerdict) else GenerativeQuestionVerdict(**decision)
        if parsed.key in questions and parsed.key not in by_key:
            by_key[parsed.key] = parsed
    return by_key


def decide_with_escalation(
    state: Any,
    questions: dict[str, dict[str, Any]],
    *,
    primary_model: str | None = None,
    secondary_models: list[str] | None = None,
    confident_at: float = 0.9,
    use_generative_judge: bool = True,
    rounds: int = 1,
) -> dict[str, Any]:
    """Three-tier decisions: primary decider → secondary deciders → generative judge.

    Tier 1 (default Jev) answers everything. Questions it answers confidently
    (probability >= ``confident_at`` or <= 1 - ``confident_at``) are settled.
    Tier 2 (the saved Perplexity chain by default) re-asks only the unsettled
    questions — also when tier 1 failed outright (e.g. rate limit) — and a
    confident tier-2 answer that agrees with tier 1 settles the question.
    Anything still unsettled (tier-2 uncertain, tier-2 contradicts tier 1, or
    tier 2 unavailable) goes to tier 3: the generative model saved in AI
    settings judges the final probability and whether the earlier answer was
    believable. A tier-3 failure never discards tier-2 evidence — the best
    available answer is returned annotated ``confident=False`` for review.
    Only when every tier fails is DecisionError raised.

    Like decide(), returns normalized answers; each answer additionally
    carries ``source_model``, ``tier`` and ``confident``, and the result
    carries an ``escalation_trail`` describing every tier attempted.
    """
    if not questions:
        raise ValueError("decide_with_escalation() requires at least one question")
    if not 0.5 < confident_at < 1.0:
        raise ValueError("confident_at must be between 0.5 and 1.0")
    primary = primary_model or DEFAULT_PRIMARY_DECISION_MODEL
    if secondary_models:
        secondary_chain = _clean_model_chain(secondary_models)
    else:
        settings = get_saved_decision_settings()
        secondary_chain = [m for m in _clean_model_chain(settings.get("models")) if m != primary]
        if not secondary_chain:
            secondary_chain = [DEFAULT_DECISION_MODEL]

    trail: list[dict[str, Any]] = []
    final: dict[str, dict[str, Any]] = {}
    pending_judge: dict[str, dict[str, Any]] = {}

    # Tier 1: primary decider.
    tier1_answers: dict[str, dict[str, Any]] = {}
    try:
        tier1 = decide(state, questions, models=[primary], rounds=rounds)
        tier1_answers = tier1["answers"]
        trail.append({"tier": 1, "role": "primary", "model": tier1["requested_model"],
                      "status": "ok", "attempts": tier1["attempts"]})
    except DecisionError as exc:
        trail.append({"tier": 1, "role": "primary", "model": primary,
                      "status": exc.status, "error": str(exc),
                      "attempts": len(exc.model_attempts),
                      "model_attempts": exc.model_attempts,
                      "failures": exc.failures})

    unsettled: list[str] = []
    for key in questions:
        answer = tier1_answers.get(key)
        if answer is not None and _is_confident_answer(answer, confident_at):
            final[key] = _annotate_answer(answer, primary, 1, confident_at)
        else:
            unsettled.append(key)
            if answer is not None:
                pending_judge[key] = _annotate_answer(answer, primary, 1, confident_at)

    # Tier 2: secondary deciders on the unsettled subset only.
    if unsettled:
        subset = {key: questions[key] for key in unsettled}
        try:
            tier2 = decide(state, subset, models=secondary_chain, rounds=rounds)
            trail.append({"tier": 2, "role": "secondary", "model": tier2["requested_model"],
                          "status": "ok", "attempts": tier2["attempts"],
                          "model_attempts": tier2["model_attempts"]})
            for key in unsettled:
                answer2 = tier2["answers"].get(key)
                if answer2 is None:
                    continue
                prior = tier1_answers.get(key)
                contradicts = (
                    prior is not None
                    and prior.get("label") is not None
                    and answer2.get("label") is not None
                    and prior["label"] != answer2["label"]
                )
                if _is_confident_answer(answer2, confident_at) and not contradicts:
                    final[key] = _annotate_answer(answer2, tier2["requested_model"], 2, confident_at)
                    pending_judge.pop(key, None)
                else:
                    pending_judge[key] = _annotate_answer(answer2, tier2["requested_model"], 2, confident_at)
        except DecisionError as exc:
            trail.append({"tier": 2, "role": "secondary", "models": secondary_chain,
                          "status": exc.status, "error": str(exc),
                          "attempts": len(exc.model_attempts),
                          "model_attempts": exc.model_attempts,
                          "failures": exc.failures})

    # Tier 3: generative (linguistic) judge for whatever is still unsettled.
    if pending_judge and use_generative_judge:
        try:
            verdicts = _run_generative_judge(state, questions, pending_judge)
            trail.append({"tier": 3, "role": "generative_judge", "status": "ok",
                          "keys": sorted(verdicts)})
            for key, verdict in verdicts.items():
                fallback = pending_judge[key]
                probability = verdict.probability if verdict.probability is not None else fallback.get("probability")
                question_type = questions[key].get("type", "")
                if question_type in ("noul", "predicate"):
                    label: Any = (
                        verdict.label.strip().lower() == "true" if verdict.label
                        else (probability >= 0.5 if probability is not None else fallback.get("label"))
                    )
                    choice = None
                else:
                    label = verdict.label or fallback.get("label")
                    choice = verdict.label or fallback.get("choice")
                final[key] = {
                    **fallback,
                    "probability": probability,
                    "label": label,
                    "choice": choice,
                    "source_model": "generative",
                    "tier": 3,
                    "confident": _is_confident_answer({**fallback, "probability": probability}, confident_at),
                    "believable": verdict.believable,
                    "reason": verdict.reason,
                    "raw": {**({"raw": fallback.get("raw")} if isinstance(fallback.get("raw"), dict) else {}),
                            "generative": verdict.model_dump()},
                }
        except Exception as exc:  # judge failure must not discard decider evidence
            trail.append({"tier": 3, "role": "generative_judge", "status": "error", "error": str(exc)})

    for key, answer in pending_judge.items():
        final.setdefault(key, answer)
    for key in questions:
        if key not in final:
            final[key] = _annotate_answer(_normalize_decision_answer({"type": "refusal"}), "none", 0, confident_at)

    if all(answer.get("probability") is None for answer in final.values()):
        def _tier_summary(entry: dict[str, Any]) -> str:
            label = entry.get("model", entry.get("models", "generative"))
            attempts = entry.get("model_attempts") or []
            if attempts:
                detail = "; ".join(
                    f"{a.get('model')} -> {a.get('status') if a.get('status') is not None else 'transport error'}"
                    for a in attempts
                )
                return f"tier {entry['tier']} ({label}): {detail}"
            return f"tier {entry['tier']} ({label}): {entry.get('status')}"

        raise DecisionError(
            "All decision tiers failed or refused: "
            + "; ".join(_tier_summary(t) for t in trail),
            trail=trail,
        )
    return {
        "answers": final,
        "primary_model": primary,
        "secondary_models": secondary_chain,
        "confident_at": confident_at,
        "escalation_trail": trail,
    }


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
