"""An offline keyword heuristic for demos and tests. It is NOT Jev."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from ..models import JevResult

_STOP = set(
    """a an the of to in on for with and or by from as at is are be been being this that these those it its into
    over under about via than then our we their paper papers study studies approach approaches method methods propose
    proposes proposed present presents presented show shows new novel based using use used results result work works
    analyze analyzes analysis whether which such can may also more most other main primary primarily does do what how
    abstract states state will publicly example""".split()
)


def _terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9\-]+", text.lower()) if w not in _STOP and len(w) > 1}


def _overlap(question_text: str, state_prefixes: set[str]) -> float:
    prefixes = {t[:5] for t in _terms(question_text)}
    if not prefixes:
        return 0.0
    hits = sum(1 for t in prefixes if t in state_prefixes)
    return hits / len(prefixes)


class MockBackend:
    """Deterministic keyword-overlap stand-in so anyone can try the pipeline offline.

    Probabilities from this backend are NOT calibrated and are NOT Jev's.
    """

    name = "mock"

    def __init__(self, model: str = "mock-heuristic"):
        self.model = model

    def decide(self, state: Any, questions: dict[str, dict[str, Any]]) -> JevResult:
        text = " ".join(str(v) for v in (state.values() if isinstance(state, dict) else [state]))
        prefixes = {t[:5] for t in _terms(text)}
        answers: dict[str, dict[str, Any]] = {}
        for key, question in questions.items():
            kind = question["type"]
            if kind == "noul":
                frac = _overlap(str(question.get("instructions", "")), prefixes)
                p = 0.02 + 0.93 / (1 + math.exp(-9 * (frac - 0.4)))
                answers[key] = {"type": "noul", "noul": round(p, 4)}
            elif kind == "choice":
                labels = list(question["criteria"])
                title = str(state.get("title", "")).lower() if isinstance(state, dict) else ""
                raw = [
                    math.exp(4 * _overlap(str(question["criteria"][label]), prefixes) + (3 if label.split("_")[0][:5] in title else 0))
                    for label in labels
                ]
                total = sum(raw)
                probs = {label: round(r / total, 4) for label, r in zip(labels, raw)}
                best = max(probs, key=probs.get)
                answers[key] = {"type": "choice", "choice": best, "probabilities": probs, "confidence": probs[best]}
            else:
                levels = question["criteria"]
                probs = {str(i): (0.6 if i == 1 else 0.4 / max(1, len(levels) - 1)) for i in range(len(levels))}
                score = sum(i * p for i, p in enumerate(probs.values()))
                answers[key] = {
                    "type": "score",
                    "score": round(score, 3),
                    "legend": {str(i): level for i, level in enumerate(levels)},
                    "probabilities": probs,
                    "confidence": 0.6,
                }
        tokens = 250 + len(json.dumps(state)) // 4 + len(json.dumps(questions)) // 4
        return JevResult(answers=answers, model=self.model, input_tokens=tokens, cost=None)
