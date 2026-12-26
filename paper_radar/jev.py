"""Compatibility imports. The judges live in `paper_radar.backends`, one file per provider."""

from .backends import DEFAULT_MODELS, KEY_ENV, make_backend
from .backends.base import FATAL_STATUSES, RETRYABLE_STATUSES, Backend, JevError, RateLimiter
from .backends.claude import ClaudeBackend, ClaudeRefusal, claude_output_schema, parse_claude_answers
from .backends.gemini import GeminiBackend, _gemini_questions, parse_gemini_answers
from .backends.mock import MockBackend
from .backends.systemone import HTTPBackend, parse_response

__all__ = [
    "DEFAULT_MODELS", "FATAL_STATUSES", "KEY_ENV", "RETRYABLE_STATUSES", "Backend", "ClaudeBackend",
    "ClaudeRefusal", "GeminiBackend", "HTTPBackend", "JevError", "MockBackend", "RateLimiter",
    "_gemini_questions", "claude_output_schema", "make_backend", "parse_claude_answers",
    "parse_gemini_answers", "parse_response",
]
