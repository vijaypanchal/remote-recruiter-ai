"""Defense-in-depth log redaction for RemoteRecruiterAI.

Credential-shaped tokens are masked at record-creation time via a global
logging record factory, so no logger or handler (including third-party
libraries) can ever write an API key to disk or the console — even if a
future code path accidentally interpolates one into a log message.

Install once per process via :func:`install_log_redaction`; installation is
idempotent, so importing from multiple entry points is safe.

A :class:`SecretRedactingFilter` is also provided for anyone who prefers to
attach redaction to a specific logger/handler instead.
"""

from __future__ import annotations

import logging
import re
from typing import Tuple

__all__ = [
    "SecretRedactingFilter",
    "install_log_redaction",
    "redact_secrets",
]

# Recognised credential token shapes. Kept conservative so ordinary text
# (paths, hashes, UUIDs, code) is never mangled — only key-shaped tokens.
_SECRET_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{6,}"),  # Anthropic
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),  # OpenAI / DeepSeek / most others
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),  # Google Gemini
    re.compile(r"gsk_[A-Za-z0-9_\-]{12,}"),  # Groq
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),  # GitHub tokens
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),  # Slack tokens
)

REDACTED = "<redacted>"

# Sentinel guard so the record factory is only ever wrapped once.
_INSTALLED = False


def redact_secrets(text: str) -> str:
    """Replace credential-shaped substrings in ``text`` with a placeholder.

    Args:
        text: Arbitrary log message content.

    Returns:
        ``text`` with any recognised secret token replaced by ``<redacted>``.
    """
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


def _redact_args(args: object) -> object:
    """Redact any string values inside a record's format args."""
    if isinstance(args, tuple):
        return tuple(
            redact_secrets(arg) if isinstance(arg, str) else arg for arg in args
        )
    if isinstance(args, dict):
        return {
            key: redact_secrets(value) if isinstance(value, str) else value
            for key, value in args.items()
        }
    return args


def _redacting_record_factory(*args, **kwargs) -> logging.LogRecord:
    """LogRecord factory that masks secrets in ``msg`` and ``args``."""
    record = _original_record_factory(*args, **kwargs)

    msg = record.msg
    if isinstance(msg, str):
        record.msg = redact_secrets(msg)
    else:
        # Non-string messages (e.g. exception instances) are stringified at
        # format time; redact the string form now so the secret never survives.
        record.msg = redact_secrets(str(msg))

    record.args = _redact_args(record.args)
    return record


_original_record_factory = logging.getLogRecordFactory()


class SecretRedactingFilter(logging.Filter):
    """Mask secret-shaped tokens in the message and args of every record.

    Useful when attaching to a specific logger or handler. Prefer the
    process-wide :func:`install_log_redaction` for full coverage.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        msg = getattr(record, "msg", None)
        if isinstance(msg, str):
            record.msg = redact_secrets(msg)

        record.args = _redact_args(getattr(record, "args", ()))
        return True


def install_log_redaction() -> None:
    """Install process-wide log redaction (idempotent).

    Replaces the global logging record factory with one that redacts
    credential-shaped tokens, and attaches :class:`SecretRedactingFilter` to
    the root logger as an extra safety net.
    """
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True

    logging.setLogRecordFactory(_redacting_record_factory)

    root = logging.getLogger()
    if not any(isinstance(f, SecretRedactingFilter) for f in root.filters):
        root.addFilter(SecretRedactingFilter())
