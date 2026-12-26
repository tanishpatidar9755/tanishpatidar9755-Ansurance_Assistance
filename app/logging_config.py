"""Structured logging configuration with sensitive-data redaction."""

import logging
import re
from typing import Final

_CARD_PATTERN: Final[re.Pattern[str]] = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_CVV_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(cvv|cvc|security_code)\b(\s*[:=]\s*|\s+[\"']?)(\d{3,4})\b"
)
_SECRET_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?i)\b(api_key|token|secret|password|authorization)\b(\s*[:=]\s*[\"']?)([^\s,\"']+)"
)


def redact_sensitive_text(text: str) -> str:
    """Mask card-like numbers, CVVs, and secret/token values in log text."""
    masked = _CARD_PATTERN.sub("[REDACTED_CARD]", text)
    masked = _CVV_PATTERN.sub(r"\1\2[REDACTED]", masked)
    masked = _SECRET_PATTERN.sub(r"\1\2[REDACTED]", masked)
    return masked


class SensitiveDataFilter(logging.Filter):
    """Logging filter that redacts sensitive fields from log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact_sensitive_text(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging with a clean structured format and redaction filter."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S",
            )
        )
        root_logger.addHandler(handler)

    for handler in root_logger.handlers:
        if not any(isinstance(f, SensitiveDataFilter) for f in handler.filters):
            handler.addFilter(SensitiveDataFilter())


def get_logger(name: str) -> logging.Logger:
    """Return a module logger with the sensitive-data filter attached."""
    logger = logging.getLogger(name)
    if not any(isinstance(f, SensitiveDataFilter) for f in logger.filters):
        logger.addFilter(SensitiveDataFilter())
    return logger
