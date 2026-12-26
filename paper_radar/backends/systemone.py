"""Jev over System One: TypeSafe's own endpoint, or OpenRouter's.

Both share one wire format: ``{"model", "state", "questions"}`` in,
``{"model", "answers", "usage"}`` out.
"""

from __future__ import annotations

from typing import Any

from ..models import JevResult
from ..usage import response_usage
from .base import HTTPJudge, JevError, RateLimiter, Transport, is_number


def parse_response(data: Any, questions: dict[str, dict[str, Any]], fallback_model: str) -> JevResult:
    if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
        raise JevError("Malformed response: missing 'answers'")
    answers = data["answers"]
    for key, question in questions.items():
        answer = answers.get(key)
        if not isinstance(answer, dict) or answer.get("type") != question["type"]:
            raise JevError(f"Malformed response: answer {key!r} missing or wrong type")
        kind = question["type"]
        if kind == "noul":
            value = answer.get("noul")
            if not is_number(value) or not 0 <= value <= 1:
                raise JevError(f"Malformed noul answer for {key!r}: expected a number in [0, 1]")
        if kind == "choice" and answer.get("choice") not in question["criteria"]:
            raise JevError(f"Choice answer for {key!r} is outside the criteria")
        if kind == "score":
            value = answer.get("score")
            if not is_number(value) or not 0 <= value <= len(question["criteria"]) - 1:
                raise JevError(f"Malformed score answer for {key!r}: expected a number within the criteria range")
    usage = data.get("usage") or {}
    cost = usage.get("cost")
    return JevResult(
        answers=answers,
        model=str(data.get("model") or fallback_model),
        input_tokens=int(usage.get("input_tokens") or 0),
        cost=float(cost) if isinstance(cost, (int, float)) else None,
    )


class HTTPBackend(HTTPJudge):
    def __init__(
        self,
        *,
        name: str,
        url: str,
        api_key: str,
        model: str,
        timeout: float,
        max_retries: int,
        limiter: RateLimiter,
        extra_headers: dict[str, str] | None = None,
    ):
        self.name = name
        self.url = url
        self.model = model
        self.http = Transport(
            name=name,
            headers={"Authorization": f"Bearer {api_key}", **(extra_headers or {})},
            timeout=timeout,
            max_retries=max_retries,
            limiter=limiter,
        )

    def _decide(self, state: Any, questions: dict[str, dict[str, Any]], records: list[dict[str, Any]]) -> JevResult:
        data = self.http.request(
            self.url, {"model": self.model, "state": state, "questions": questions}, records=records
        )
        records.append(response_usage(data))
        return parse_response(data, questions, self.model)
