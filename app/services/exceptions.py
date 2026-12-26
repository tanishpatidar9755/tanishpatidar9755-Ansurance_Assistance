"""Explicit domain exceptions for the services layer."""


class BillingServiceError(Exception):
    """Base exception for all domain/service errors."""


class NotFoundError(BillingServiceError):
    """Raised when a requested resource does not exist for the customer."""


class UnauthorizedError(BillingServiceError):
    """Raised when session or login credentials are invalid."""


class ValidationError(BillingServiceError):
    """Raised when business validation fails."""


class ConfirmationRequiredError(BillingServiceError):
    """Raised when an action lacks a valid pending confirmation."""


class ConfirmationExpiredError(BillingServiceError):
    """Raised when a pending confirmation has exceeded its TTL."""


class DuplicatePaymentError(BillingServiceError):
    """Raised when a confirmation/idempotency key has already been processed."""
