"""The judges. Each answers the same questions about one paper and returns a `JevResult`.

* ``typesafe``   systemone.py  POST {base}/v1/systemone                (TYPESAFE_API_KEY)
* ``openrouter`` systemone.py  POST openrouter.ai/api/alpha/decisions  (OPENROUTER_API_KEY, no waitlist)
* ``claude``     claude.py     POST api.anthropic.com/v1/messages      (ANTHROPIC_API_KEY)
* ``gemini``     gemini.py     POST .../v1beta/decisions               (GEMINI_API_KEY)
* ``mock``       mock.py       offline keyword heuristic for demos and tests. It is NOT Jev.

To add one: subclass `base.HTTPJudge`, build the request and parse the reply in
``_decide``, and register it in ``make_backend``. Retries, pacing and usage records come
from `base.Transport`.
"""

from __future__ import annotations

import os

from ..config import JevSettings
from .base import Backend, JevError, RateLimiter
from .claude import CLAUDE_DEFAULT_EFFORT, ClaudeBackend
from .gemini import GeminiBackend
from .mock import MockBackend
from .systemone import HTTPBackend

TYPESAFE_DEFAULT_BASE = "https://api.typesafe.ai"
OPENROUTER_URL = "https://openrouter.ai/api/alpha/decisions"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
# Latest Haiku as of 2026-11-11 (released 2026-10-07, model id claude-haiku-5-5).
# If Anthropic ships a newer Haiku, set jev.model in radar.toml instead of
# editing this default; do not assume a dateless id moves to the new model.
DEFAULT_MODELS = {
    "typesafe": "jev-latest",
    "openrouter": "typesafe/jev-1.13",
    "claude": "claude-haiku-5-5",
    "gemini": "gemini-decision-1",
    "mock": "mock-heuristic",
}
KEY_ENV = {
    "typesafe": "TYPESAFE_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def make_backend(settings: JevSettings, env: dict[str, str] | None = None) -> Backend:
    env = dict(os.environ if env is None else env)
    backend = settings.backend
    model = settings.model
    if not model and backend == "typesafe":
        model = env.get("TYPESAFE_DEFAULT_MODEL")
    model = model or DEFAULT_MODELS[backend]
    if backend == "mock":
        return MockBackend()

    key_name = KEY_ENV[backend]
    api_key = env.get(key_name, "").strip()
    if not api_key:
        if backend == "claude":
            hint = (
                "Create one at console.anthropic.com (Settings -> API Keys) and set it as "
                "ANTHROPIC_API_KEY — as a repository secret (Settings -> Secrets and variables -> Actions) "
                "or in a local .env file. The API is billed separately from a Claude Pro/Max subscription."
            )
        elif backend == "gemini":
            hint = (
                "Create one at Google AI Studio (aistudio.google.com) and set it as "
                "GEMINI_API_KEY — as a repository secret (Settings -> Secrets and variables -> Actions) "
                "or in a local .env file. The no-cost tier covers prototyping; the paid tier bills "
                "$0.10 per million input tokens with $0 output."
            )
        else:
            hint = (
                "Set it as a repository secret (Settings -> Secrets and variables -> Actions) or export it locally. "
                "No TypeSafe access yet? Use backend = \"openrouter\" (no waitlist) or run `paper-radar demo`."
            )
        found = [name for name, variable in KEY_ENV.items() if env.get(variable, "").strip()]
        if found:
            # The commonest first-run slip: a key for one provider, a config for another.
            hint = (
                f"{KEY_ENV[found[0]]} is set, though: to use it, put backend = \"{found[0]}\" and "
                f"model = \"{DEFAULT_MODELS[found[0]]}\" under [jev] in your config."
            )
        raise JevError(f"{key_name} is not set. {hint}", fatal=True)

    limiter = RateLimiter(settings.requests_per_minute)
    if backend == "claude":
        return ClaudeBackend(
            url=settings.base_url or ANTHROPIC_URL,
            api_key=api_key,
            model=model,
            timeout=settings.timeout,
            max_retries=settings.max_retries,
            limiter=limiter,
            effort=CLAUDE_DEFAULT_EFFORT if settings.effort is None else settings.effort,
            batch_poll_seconds=settings.batch_poll_seconds,
            batch_timeout_minutes=settings.batch_timeout_minutes,
        )
    if backend == "gemini":
        return GeminiBackend(
            url=settings.base_url or GEMINI_URL,
            api_key=api_key,
            model=model,
            timeout=settings.timeout,
            max_retries=settings.max_retries,
            limiter=limiter,
        )
    if backend == "typesafe":
        base = (settings.base_url or env.get("TYPESAFE_BASE_URL") or TYPESAFE_DEFAULT_BASE).rstrip("/")
        url = base + "/v1/systemone"
        extra: dict[str, str] = {}
    else:
        url = settings.base_url or OPENROUTER_URL
        extra = {"X-Title": "Paper Radar"}
    return HTTPBackend(
        name=backend,
        url=url,
        api_key=api_key,
        model=model,
        timeout=settings.timeout,
        max_retries=settings.max_retries,
        limiter=limiter,
        extra_headers=extra,
    )
