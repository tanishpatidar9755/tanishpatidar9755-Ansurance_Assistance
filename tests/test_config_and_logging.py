"""Tests for Step 1: configuration and sensitive-data log redaction."""

import logging

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.logging_config import SensitiveDataFilter, configure_logging, redact_sensitive_text


def test_settings_defaults() -> None:
    """Settings should load safe defaults without hardcoded secrets."""
    settings = Settings(_env_file=None)
    assert settings.app_name == "Insurance Billing Assistant"
    assert settings.database_path == "data/billing.db"
    assert settings.llm_timeout_seconds == 15.0
    assert settings.llm_api_key == ""


def test_settings_groq_key_fallback() -> None:
    """resolved_llm_api_key should fall back to groq_api_key when llm_api_key is unset."""
    settings = Settings(_env_file=None, groq_api_key="dummy-groq-key")
    assert settings.resolved_llm_api_key == "dummy-groq-key"


def test_settings_rejects_non_positive_timeout() -> None:
    """LLM timeout must be greater than zero."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_timeout_seconds=0)


def test_redact_sensitive_text_masks_card_cvv_and_secrets() -> None:
    """Card numbers, CVVs, and API keys/tokens must be masked."""
    raw = "User sent card 4111-2222-3333-4444 with cvv=123 and api_key=sk-test-secret123"
    redacted = redact_sensitive_text(raw)

    assert "4111" not in redacted
    assert "4444" not in redacted
    assert "123" not in redacted
    assert "sk-test-secret123" not in redacted
    assert "[REDACTED_CARD]" in redacted
    assert "[REDACTED]" in redacted


def test_sensitive_data_filter_applies_to_logger(caplog: pytest.LogCaptureFixture) -> None:
    """Configured logger should redact sensitive values before emission."""
    configure_logging("INFO")
    logger = logging.getLogger("test.redaction")
    if not any(isinstance(f, SensitiveDataFilter) for f in logger.filters):
        logger.addFilter(SensitiveDataFilter())

    with caplog.at_level(logging.INFO):
        logger.info("Payment attempt with card %s and cvv: 987", "4111 2222 3333 4444")

    assert "4111" not in caplog.text
    assert "987" not in caplog.text
    assert "[REDACTED_CARD]" in caplog.text
