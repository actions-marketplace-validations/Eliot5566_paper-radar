"""Gemini Decision 1 as the judge, through the Decisions API.

A real decision model, like Jev: it scores the same three question types (noul / choice /
score) in one forward pass and returns probabilities, so no JSON is parsed out of prose
and no repair attempt is needed. Two things to know before trusting it the way you trust
Jev: the calibration claim is Google's (lowest calibration error on its own benchmark
suite), not a measurement on your data, so run ``paper-radar calibrate`` on your own
labels first; and its noul is clamped to [0.01, 0.99], so a threshold above 0.99 can
never match. It bills input only ($0.10 per million input tokens, $0 output) and has a
no-cost tier in AI Studio for prototyping. Text input only: Paper Radar judges title and
abstract, so the API's multimodal input is not used.
"""

from __future__ import annotations

import json
from typing import Any

from ..models import JevResult
from ..usage import response_usage
from .base import HTTPJudge, JevError, RateLimiter, Transport, is_number


def _gemini_questions(questions: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Translate Jev's question dicts into the Decisions API's shape.

    The three types and their meaning are the same — Google copied Jev's
    API shape, down to the name "noul". One field differs: a noul's
    true/false descriptions live under ``criteria`` as ``true`` / ``false``
    in Jev's dicts, but the Decisions API wants them as
    ``true_description`` / ``false_description`` inside ``criteria``.
    Choice criteria (label -> description) and score criteria (ordered
    list) pass through unchanged. The caller's dicts are not mutated.
    """
    translated: dict[str, dict[str, Any]] = {}
    for key, question in questions.items():
        kind = question["type"]
        entry: dict[str, Any] = {"type": kind, "instructions": question.get("instructions", "")}
        if kind == "noul":
            criteria = question.get("criteria") or {}
            descriptions = {
                "true_description": criteria.get("true"),
                "false_description": criteria.get("false"),
            }
            descriptions = {k: v for k, v in descriptions.items() if v}
            if descriptions:
                entry["criteria"] = descriptions
        elif kind == "choice":
            entry["criteria"] = dict(question["criteria"])
        elif kind == "score":
            entry["criteria"] = list(question["criteria"])
        else:
            raise JevError(f"Unknown question type {kind!r} for {key!r}")
        translated[key] = entry
    return translated


def _gemini_input_text(state: Any) -> str:
    """The one text input: the paper as JSON, the same content Claude sees.

    The Decisions API also takes images, audio, video and PDFs, but Paper
    Radar judges title and abstract text, so a plain string input is the
    whole request.
    """
    return json.dumps(state, ensure_ascii=False)


def parse_gemini_answers(
    data: Any, questions: dict[str, dict[str, Any]], fallback_model: str
) -> JevResult:
    """Validate a Decisions API reply into the same JevResult shape Jev returns.

    The reply is typed already — no JSON is parsed out of prose, so there is
    no repair attempt: a malformed answer raises and the pipeline treats the
    paper as failed (and quarantines it after repeated failures), the same
    as a malformed Jev reply. The numbers that survive are Gemini Decision
    1's own probabilities, calibrated per Google's claim — not a measurement
    on your data; see the module docstring.
    """
    if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
        raise JevError("Malformed Gemini response: missing 'answers'")
    answers = data["answers"]
    out: dict[str, dict[str, Any]] = {}
    for key, question in questions.items():
        answer = answers.get(key)
        if not isinstance(answer, dict) or answer.get("type") != question["type"]:
            raise JevError(f"Malformed Gemini response: answer {key!r} missing or wrong type")
        kind = question["type"]
        if kind == "noul":
            value = answer.get("noul")
            if not is_number(value) or not 0 <= value <= 1:
                raise JevError(f"Malformed Gemini response: {key!r} noul must be a number in [0, 1]")
            out[key] = {"type": "noul", "noul": round(float(value), 4)}
            if is_number(answer.get("confidence")):
                out[key]["confidence"] = round(float(answer["confidence"]), 4)
        elif kind == "choice":
            value = answer.get("choice")
            criteria = question["criteria"]
            if not isinstance(value, str) or value not in criteria:
                raise JevError(f"Malformed Gemini response: {key!r} choice must be one of {sorted(criteria)}")
            out[key] = {"type": "choice", "choice": value}
            probs = answer.get("probabilities")
            if isinstance(probs, dict):
                out[key]["probabilities"] = {k: round(float(v), 4) for k, v in probs.items() if is_number(v)}
            if is_number(answer.get("confidence")):
                out[key]["confidence"] = round(float(answer["confidence"]), 4)
        elif kind == "score":
            value = answer.get("score")
            levels = list(question["criteria"])
            if not is_number(value) or not 0 <= value <= len(levels) - 1:
                raise JevError(
                    f"Malformed Gemini response: {key!r} score must be a number in [0, {len(levels) - 1}]"
                )
            out[key] = {
                "type": "score",
                "score": round(float(value), 3),
                "legend": {str(i): level for i, level in enumerate(levels)},
            }
            probs = answer.get("probabilities")
            if isinstance(probs, dict):
                out[key]["probabilities"] = {k: round(float(v), 4) for k, v in probs.items() if is_number(v)}
            if is_number(answer.get("confidence")):
                out[key]["confidence"] = round(float(answer["confidence"]), 4)
        else:
            raise JevError(f"Malformed Gemini response: unknown question type {kind!r} for {key!r}")
    usage = data.get("usage") or {}
    total_in = usage.get("total_input_tokens")
    return JevResult(
        answers=out,
        model=str(data.get("model") or fallback_model),
        input_tokens=int(total_in) if isinstance(total_in, int) and not isinstance(total_in, bool) else 0,
        cost=None,  # The API bills input only; the pipeline estimates from price_per_mtok.
    )


class GeminiBackend(HTTPJudge):
    """Gemini Decision 1 as the judge, via the Decisions API (stdlib urllib only).

    One call per paper, same question shape as Jev — the Decisions API
    copied Jev's three types, so the pipeline's question dicts go across
    almost verbatim (only a noul's true/false descriptions are renamed).
    The key is read from GEMINI_API_KEY at runtime and is never stored
    anywhere by this code. Get one at Google AI Studio; the no-cost tier
    covers prototyping, and the paid tier bills $0.10 per million input
    tokens with $0 output.

    Differences from the Jev backends, stated plainly: the calibration is
    Google's claim (lowest calibration error on its own benchmark suite),
    not a measurement on your data — run ``paper-radar calibrate`` on your
    own labels before trusting the thresholds; and noul is clamped to
    [0.01, 0.99], so the model never claims certainty. There is no repair
    attempt: the reply is typed, not prose, so a malformed answer is a
    failure, and the pipeline quarantines the paper after repeated failures
    instead of retrying it every day.
    """

    name = "gemini"

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        model: str,
        timeout: float,
        max_retries: int,
        limiter: RateLimiter,
    ):
        self.url = url
        self.model = model
        self.http = Transport(
            name=self.name,
            headers={"x-goog-api-key": api_key},
            timeout=timeout,
            max_retries=max_retries,
            limiter=limiter,
        )

    def _decide(self, state: Any, questions: dict[str, dict[str, Any]], records: list[dict[str, Any]]) -> JevResult:
        data = self.http.request(
            self.url,
            {"model": self.model, "input": _gemini_input_text(state), "questions": _gemini_questions(questions)},
            records=records,
        )
        # Record usage before validating: a malformed reply is still billed.
        usage = data.get("usage") if isinstance(data, dict) else None
        total_in = usage.get("total_input_tokens") if isinstance(usage, dict) else None
        records.append(
            response_usage(
                {
                    "model": (data.get("model") if isinstance(data, dict) else None) or self.model,
                    "usage": {"input_tokens": total_in, "output_tokens": 0},
                }
            )
        )
        return parse_gemini_answers(data, questions, self.model)
