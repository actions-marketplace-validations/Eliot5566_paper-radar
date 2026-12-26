"""Claude as the judge, through the Messages and Message Batches APIs.

Claude is a generative model, not a System One decision model, so it has no calibrated
probabilities to return. It is asked for a JSON object of self-reported probabilities,
and those numbers are NOT calibrated. (No ``temperature`` is sent: Haiku 5.5 rejects it
with 400 "`temperature` is deprecated for this model", verified against the live API
2026-11-11.) Run ``paper-radar calibrate`` on your own labels and fit your thresholds to
them before trusting a run. The Cochrane screening numbers in the README were measured
with Jev and do NOT apply to Claude.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..models import JevResult
from ..usage import response_usage
from .base import HTTPJudge, JevError, RateLimiter, Transport, audited, is_number

ANTHROPIC_VERSION = "2023-06-01"

CLAUDE_SYSTEM = (
    "You judge research papers against plain-English statements. "
    "The paper comes in the user message as JSON; the questions are listed below. "
    "Answer with ONLY a JSON object keyed by question. "
    "For each question key, give a number between 0 and 1 for a 'noul' question "
    "(your probability that the statement is true of the paper), the exact label "
    "string for a 'choice' question (one of its criteria keys), and a number for "
    "a 'score' question (between 0 and the number of criteria minus 1)."
)


CLAUDE_REPAIR = (
    "Your previous reply could not be used: {reason} "
    "Reply with ONLY a JSON object keyed by question, no prose, no markdown fences. "
    "For each 'noul' question give a number between 0 and 1; for each 'choice' "
    "question give the exact label string; for each 'score' question give a number."
)

# Effort levels the Messages API accepts in output_config.effort. "" means
# "send no effort and use the model's default" (for models without effort).
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
CLAUDE_DEFAULT_EFFORT = "low"
CLAUDE_MAX_TOKENS = 2048


def _claude_question_spec(questions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Every question with its expected shape, as Claude reads it."""
    spec: dict[str, Any] = {}
    for key, question in questions.items():
        kind = question["type"]
        entry: dict[str, Any] = {"type": kind, "instructions": question.get("instructions", "")}
        if kind in ("choice", "score"):
            entry["criteria"] = list(question["criteria"])
        if question.get("criteria") and kind == "noul":
            entry["criteria"] = question["criteria"]
        spec[key] = entry
    return spec


def _claude_system_blocks(questions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The fixed part of every request: instructions, then the questions.

    The questions are the same for every paper in a run, so they sit in the
    system prompt ahead of the paper and end with a cache breakpoint: from the
    second paper on, this prefix is read from the prompt cache instead of
    being billed as fresh input. The JSON is sorted so the bytes, and the
    cache key, do not depend on dict order. A prefix shorter than the model's
    minimum cacheable length (512 tokens on Haiku 5.5) is simply not cached;
    that is harmless.
    """
    spec = json.dumps(_claude_question_spec(questions), ensure_ascii=False, sort_keys=True)
    return [
        {"type": "text", "text": CLAUDE_SYSTEM},
        {
            "type": "text",
            "text": "Questions (answer every key):\n" + spec,
            "cache_control": {"type": "ephemeral"},
        },
    ]


def _claude_user_text(state: Any) -> str:
    """The one user message: the paper, and nothing that is the same for every paper."""
    return "Paper:\n" + json.dumps(state, ensure_ascii=False)


def claude_output_schema(questions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A JSON schema for ``output_config.format``: one key per question.

    Structured outputs guarantee the reply parses and has every key with the
    right JSON type, and a choice is constrained to its labels with ``enum``.
    The API does not support ``minimum``/``maximum``, so the 0..1 range of a
    noul and the range of a score are still checked in ``parse_claude_answers``.
    """
    properties: dict[str, Any] = {}
    for key, question in questions.items():
        kind = question["type"]
        if kind == "noul":
            properties[key] = {"type": "number", "description": "Probability from 0 to 1"}
        elif kind == "choice":
            properties[key] = {"type": "string", "enum": list(question["criteria"])}
        elif kind == "score":
            top = len(question["criteria"]) - 1
            properties[key] = {"type": "number", "description": f"A number from 0 to {top}"}
        else:
            raise JevError(f"Unknown question type {kind!r} for {key!r}")
    return {
        "type": "object",
        "properties": properties,
        "required": list(questions),
        "additionalProperties": False,
    }


def _extract_claude_text(data: Any) -> str:
    """The text of a Messages API response, or a JevError if there is none."""
    if not isinstance(data, dict) or not isinstance(data.get("content"), list):
        raise JevError("Malformed Claude response: missing 'content'")
    stop = data.get("stop_reason")
    parts = [
        block.get("text", "")
        for block in data["content"]
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    text = "".join(parts).strip()
    if not text:
        if stop == "max_tokens":
            raise JevError("Malformed Claude response: hit max_tokens before answering")
        raise JevError("Malformed Claude response: no text content")
    return text


def _extract_json_object(text: str) -> Any:
    """Parse the first balanced {...} object in text (tolerates surrounding prose)."""
    start = text.find("{")
    if start < 0:
        raise JevError("Malformed Claude response: not valid JSON (no object found)") from None
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        char = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError as error:
                    raise JevError(f"Malformed Claude response: not valid JSON ({error})") from None
    raise JevError("Malformed Claude response: not valid JSON (unbalanced braces)") from None


def _parse_claude_json(text: str) -> Any:
    """Parse the model's JSON, tolerating a ```json fence or prose around it."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        lines = lines[1:]  # ```json
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    # Fallback: the model wrapped the object in prose — take the first
    # balanced {...}. Still raises if there is no balanced object.
    return _extract_json_object(stripped)


def _coerce_number(value: Any) -> float | None:
    """A number, or a string that parses as one ("0.85"); anything else is None.

    The model sometimes writes a probability as a string. That is a
    representation slip, not a different judgement, so it is coerced; a
    non-numeric string, null, or a boolean is still rejected.
    """
    if is_number(value):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def parse_claude_answers(
    raw: Any, questions: dict[str, dict[str, Any]], fallback_model: str, usage: dict[str, Any] | None = None
) -> JevResult:
    """Validate Claude's JSON object into the same JevResult shape Jev returns.

    Strict on purpose: a missing key, a wrong type, a probability outside
    0..1, or a choice label that is not one of the criteria is a JevError,
    not a guess. The numbers that survive are self-reported by Claude and
    are NOT calibrated — see the module docstring.
    """
    if not isinstance(raw, dict):
        raise JevError("Malformed Claude response: expected a JSON object keyed by question")
    answers: dict[str, dict[str, Any]] = {}
    for key, question in questions.items():
        if key not in raw:
            raise JevError(f"Malformed Claude response: missing answer for {key!r}")
        value = raw[key]
        kind = question["type"]
        if kind == "noul":
            if isinstance(value, dict):
                value = value.get("noul", value.get("probability"))
            number = _coerce_number(value)
            if number is None or not 0 <= number <= 1:
                raise JevError(f"Malformed Claude response: {key!r} noul must be a number in [0, 1]")
            answers[key] = {"type": "noul", "noul": round(number, 4)}
        elif kind == "choice":
            if isinstance(value, dict):
                value = value.get("choice")
            criteria = question["criteria"]
            if not isinstance(value, str) or value not in criteria:
                raise JevError(f"Malformed Claude response: {key!r} choice must be one of {sorted(criteria)}")
            answers[key] = {"type": "choice", "choice": value}
        elif kind == "score":
            if isinstance(value, dict):
                value = value.get("score")
            levels = list(question["criteria"])
            number = _coerce_number(value)
            if number is None or not 0 <= number <= len(levels) - 1:
                raise JevError(
                    f"Malformed Claude response: {key!r} score must be a number in [0, {len(levels) - 1}]"
                )
            answers[key] = {
                "type": "score",
                "score": round(number, 3),
                "legend": {str(i): level for i, level in enumerate(levels)},
            }
        else:
            raise JevError(f"Malformed Claude response: unknown question type {kind!r} for {key!r}")
    usage = usage or {}
    return JevResult(
        answers=answers,
        model=fallback_model,
        input_tokens=int(usage.get("input_tokens") or 0),
        cost=None,  # Anthropic reports tokens, not cost; the pipeline estimates from them.
    )


class ClaudeRefusal(JevError):
    """Claude declined to answer (``stop_reason: "refusal"``). Not repaired."""


class ClaudeBackend(HTTPJudge):
    """Claude as the judge, via the Anthropic Messages API (stdlib urllib only).

    One call per paper, asking for a JSON object of self-reported
    probabilities. The key is read from ANTHROPIC_API_KEY at runtime and is
    never stored anywhere by this code.

    What each request uses, and why:

    * Structured outputs (``output_config.format``): the reply is constrained
      to a JSON schema with one key per question, so it always parses and a
      choice is always one of its labels. Ranges (0..1) are still checked.
    * ``output_config.effort`` (default ``low``): this is a small
      classification task, and Haiku 5.5 otherwise defaults to ``medium``,
      spending output tokens on thinking that a yes/no judgement rarely needs.
    * Prompt caching: the instructions and questions are the same for every
      paper, so they come first, in the system prompt, with a cache
      breakpoint; the paper comes last.
    * ``decide_batch`` sends a whole run through the Message Batches API
      (half price, no rate-limit pacing) when ``jev.batch = true``.

    Differences from the Jev backends, stated plainly: Claude has no
    calibrated probabilities, so the numbers it returns must be re-calibrated
    with ``paper-radar calibrate`` before the thresholds mean anything. A
    malformed answer still gets a single repair attempt in which the model's
    own reply is echoed back as an assistant turn (an ordinary multi-turn
    exchange, ending on a user turn) with what was wrong with it. A second bad
    answer raises, and the pipeline quarantines the paper after repeated
    failures instead of retrying it every day. A refusal is not repaired.
    """

    name = "claude"

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        model: str,
        timeout: float,
        max_retries: int,
        limiter: RateLimiter,
        effort: str = CLAUDE_DEFAULT_EFFORT,
        batch_poll_seconds: float = 30.0,
        batch_timeout_minutes: float = 120.0,
        sleep: Any = time.sleep,
    ):
        self.url = url
        self.model = model
        self.effort = effort
        self.batch_poll_seconds = batch_poll_seconds
        self.batch_timeout_minutes = batch_timeout_minutes
        self._sleep = sleep
        self.http = Transport(
            name=self.name,
            headers={"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION},
            timeout=timeout,
            max_retries=max_retries,
            limiter=limiter,
            sleep=lambda seconds: self._sleep(seconds),
        )

    # ------------------------------------------------------------ request body

    def _body(self, questions: dict[str, dict[str, Any]], messages: list[dict[str, str]]) -> dict[str, Any]:
        output_config: dict[str, Any] = {
            "format": {"type": "json_schema", "schema": claude_output_schema(questions)},
        }
        if self.effort:
            output_config["effort"] = self.effort
        # No "temperature": claude-haiku-5-5 rejects it with
        # 400 "`temperature` is deprecated for this model".
        return {
            "model": self.model,
            "max_tokens": CLAUDE_MAX_TOKENS,
            "system": _claude_system_blocks(questions),
            "messages": messages,
            "output_config": output_config,
        }

    def _answer(self, data: Any, questions: dict[str, dict[str, Any]]) -> tuple[str, JevResult]:
        """Parse one Messages API reply. Returns (text, result) or raises JevError."""
        if isinstance(data, dict) and data.get("stop_reason") == "refusal":
            raise ClaudeRefusal("Claude declined to judge this paper (stop_reason: refusal)")
        text = _extract_claude_text(data)
        raw = _parse_claude_json(text)
        return text, parse_claude_answers(raw, questions, self.model, usage=data.get("usage") or {})

    # ------------------------------------------------------------- one paper

    def _decide(
        self,
        state: Any,
        questions: dict[str, dict[str, Any]],
        records: list[dict[str, Any]],
        first_reply: Any = None,
    ) -> JevResult:
        """Judge one paper. ``first_reply`` is an already-received (batch) reply
        whose answer was malformed: it skips straight to the repair turn."""
        user_text = _claude_user_text(state)
        messages: list[dict[str, str]] = [{"role": "user", "content": user_text}]
        repaired = False
        pending = first_reply
        while True:
            if pending is not None:
                data, pending = pending, None
            else:
                data = self.http.request(self.url, self._body(questions, messages), records=records)
                records.append(response_usage(data))
            # A malformed model answer gets ONE repair attempt: the model's
            # own reply is echoed back with what was wrong with it. (This is
            # an ordinary multi-turn exchange, not an assistant prefill — the
            # conversation still ends on a user turn.) A second bad answer
            # raises, so a systematically bad prompt still surfaces instead of
            # burning retries.
            text = ""
            try:
                if isinstance(data, dict) and data.get("stop_reason") == "refusal":
                    raise ClaudeRefusal("Claude declined to judge this paper (stop_reason: refusal)")
                text = _extract_claude_text(data)
                raw = _parse_claude_json(text)
                return parse_claude_answers(raw, questions, self.model, usage=data.get("usage") or {})
            except ClaudeRefusal:
                raise
            except JevError as error:
                if repaired:
                    raise
                repaired = True
                messages = [{"role": "user", "content": user_text}]
                if text:
                    messages.append({"role": "assistant", "content": text})
                messages.append({"role": "user", "content": CLAUDE_REPAIR.format(reason=error)})

    # ------------------------------------------------------------- batches

    def _batches_url(self) -> str:
        base = self.url.rstrip("/")
        return base + "/batches" if base.endswith("/messages") else base + "/v1/messages/batches"

    def _batch_call(self, method: str, url: str, payload: Any = None, *, raw: bool = False) -> Any:
        """One Batches API call: same retry rules, but not paced by the rate limiter."""
        return self.http.request(
            url, payload, method=method, paced=False, raw=raw, timeout=max(self.http.timeout, 60.0), label="batch"
        )

    def decide_batch(
        self,
        states: list[Any],
        questions: dict[str, dict[str, Any]],
        log: Any = print,
    ) -> list[JevResult | JevError]:
        """Judge many papers through the Message Batches API, in input order.

        Returns one outcome per paper, except after a fatal error, where the
        list stops early.

        Batch requests are billed at half the standard rate (and the prompt
        cache still applies), and they are not paced by the per-minute rate
        limiter. Results usually arrive within minutes; if the batch has not
        ended after ``batch_timeout_minutes`` it is cancelled and the papers
        that have no result are judged one by one instead, so a slow batch
        never costs a day's run. A paper whose batch answer is malformed, or
        whose request errored or expired, also falls back to an ordinary
        call (with the usual repair attempt). Every request's usage is
        recorded; batch records carry ``"batch": true`` so cost estimates
        apply the discount.
        """
        if not states:
            return []
        url = self._batches_url()
        requests = [
            {"custom_id": f"p{i}", "params": self._body(questions, [{"role": "user", "content": _claude_user_text(s)}])}
            for i, s in enumerate(states)
        ]
        created = self._batch_call("POST", url, {"requests": requests})
        batch_id = str(created.get("id") or "") if isinstance(created, dict) else ""
        if not batch_id:
            raise JevError("Malformed batch response: missing 'id'")
        log(f"  … submitted {len(states)} papers as Claude batch {batch_id}")
        deadline = time.monotonic() + self.batch_timeout_minutes * 60
        status = created
        while not (isinstance(status, dict) and status.get("processing_status") == "ended"):
            if time.monotonic() >= deadline:
                log(f"  ! batch {batch_id} not finished after {self.batch_timeout_minutes:g} min; cancelling and judging the rest one by one")
                try:
                    status = self._batch_call("POST", f"{url}/{batch_id}/cancel", {})
                except JevError:
                    status = {}
                break
            self._sleep(self.batch_poll_seconds)
            status = self._batch_call("GET", f"{url}/{batch_id}")
        replies: dict[str, Any] = {}
        results_url = status.get("results_url") if isinstance(status, dict) else None
        if results_url and status.get("processing_status") == "ended":
            text = self._batch_call("GET", results_url, raw=True)
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict) and isinstance(item.get("result"), dict):
                    replies[str(item.get("custom_id"))] = item["result"]

        outcomes: list[JevResult | JevError] = []
        fallbacks = 0
        for i, state in enumerate(states):
            reply = replies.get(f"p{i}")
            records: list[dict[str, Any]] = []
            first_reply = None
            if reply and reply.get("type") == "succeeded" and isinstance(reply.get("message"), dict):
                message = reply["message"]
                record = response_usage(message)
                record["batch"] = True
                records.append(record)
                try:
                    _, result = self._answer(message, questions)
                except ClaudeRefusal as error:
                    error.request_usage = records
                    outcomes.append(error)
                    continue
                except JevError:
                    first_reply = message  # repair it with an ordinary call
                else:
                    outcomes.append(audited(result, records))
                    continue
            fallbacks += 1
            try:
                result = self._decide(state, questions, records, first_reply=first_reply)
            except JevError as error:
                error.request_usage = records or [response_usage({})]
                outcomes.append(error)
                if error.fatal:
                    # A bad key or a disallowed request will fail every paper:
                    # stop here. The papers after this one get no outcome, the
                    # same as papers left unjudged when a threaded run stops.
                    break
                continue
            outcomes.append(audited(result, records))
        if fallbacks:
            log(f"  … {fallbacks} paper(s) judged one by one after the batch (malformed, errored or expired)")
        return outcomes
