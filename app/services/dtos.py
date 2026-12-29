"""Pydantic DTOs for service inputs and outputs."""

from datetime import datetime
import re
from pydantic import BaseModel, Field, field_validator


class MemberVerificationInput(BaseModel):
    """Input for conversational member & policy verification (no login required)."""

    policy_type: str = Field(min_length=3)
    member_id: str = Field(min_length=3, max_length=30)
    dob: str = Field(min_length=8, max_length=12)
    zip_code: str = Field(pattern=r"^\d{5,6}$")

    @field_validator("policy_type")
    @classmethod
    def normalize_policy_type(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned in {"medical", "medical insurance"}:
            return "medical"
        if cleaned in {"dental", "dental insurance"}:
            return "dental"
        raise ValueError("Policy type must be Medical Insurance or Dental Insurance.")

    @field_validator("member_id")
    @classmethod
    def normalize_member_id(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("dob")
    @classmethod
    def normalize_dob(cls, value: str) -> str:
        raw = value.strip()
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw, fmt).strftime("%d/%m/%Y")
            except ValueError:
                continue
        raise ValueError("Date of Birth must be in DD/MM/YYYY format (e.g., 15/08/1998).")

    @field_validator("zip_code")
    @classmethod
    def strip_zip(cls, value: str) -> str:
        if not re.fullmatch(r"\d{5,6}", value.strip()):
            raise ValueError("ZIP Code must be 5 or 6 digits.")
        return value.strip()


class SessionInfoDTO(BaseModel):
    """Server-side session metadata (unverified until member verification succeeds)."""

    session_id: str
    is_verified: bool
    customer_id: str | None = None
    customer_name: str | None = None
    verified_policy_type: str | None = None
    verified_policy_id: str | None = None
    completed_modules: list[str]


class WrapUpMenuDTO(BaseModel):
    """Available follow-up actions excluding completed modules (except check_balance)."""

    session_id: str
    available_modules: list[str]
    completed_modules: list[str]


class PolicyBalanceDTO(BaseModel):
    """Policy balance and due date details."""

    policy_id: str
    policy_number: str
    policy_type: str
    plan_name: str
    premium_amount: float
    outstanding_balance: float
    due_date: str
    status: str


class VerificationResultDTO(BaseModel):
    """Result returned after successful conversational member verification."""

    verified: bool
    customer_name: str
    policy_type: str
    policy: PolicyBalanceDTO


class PaymentHistoryItemDTO(BaseModel):
    """Masked payment transaction record."""

    payment_id: str
    policy_id: str
    policy_type: str
    method_id: str
    method_brand: str
    method_last4: str
    amount: float
    status: str
    idempotency_key: str
    created_at: str


class PaymentMethodDTO(BaseModel):
    """Masked/tokenized payment method representation."""

    method_id: str
    brand: str
    last4: str
    expiry_month: int
    expiry_year: int
    label: str
    is_default: bool


class AddPaymentMethodInput(BaseModel):
    """Validated input for adding a masked/tokenized payment method."""

    brand: str = Field(min_length=2, max_length=30)
    last4: str = Field(pattern=r"^\d{4}$")
    expiry_month: int = Field(ge=1, le=12)
    expiry_year: int = Field(ge=2025, le=2045)
    label: str = Field(min_length=1, max_length=50)
    is_default: bool = False


class UpdatePaymentMethodInput(BaseModel):
    """Validated input for updating an existing customer-owned payment method."""

    method_id: str = Field(min_length=3)
    expiry_month: int | None = Field(default=None, ge=1, le=12)
    expiry_year: int | None = Field(default=None, ge=2025, le=2045)
    label: str | None = Field(default=None, min_length=1, max_length=50)
    is_default: bool | None = None


class PaymentRequestInput(BaseModel):
    """Input to request (stage) a simulated premium payment."""

    policy_id: str = Field(min_length=3)
    amount: float = Field(gt=0.0)
    method_id: str | None = None


class AutoPayRequestInput(BaseModel):
    """Input to request (stage) an AutoPay enrollment."""

    policy_id: str = Field(min_length=3)
    method_id: str | None = None
    day_of_month: int = Field(default=15, ge=1, le=28)


class PendingConfirmationDTO(BaseModel):
    """Details of a staged action awaiting explicit user confirmation."""

    confirmation_id: str
    action_type: str
    status: str
    expires_in_minutes: int
    summary: str
    payload: dict[str, object]


class PaymentReceiptDTO(BaseModel):
    """Receipt returned after an explicitly confirmed payment succeeds."""

    payment_id: str
    policy_id: str
    method_id: str
    amount: float
    remaining_balance: float
    status: str
    idempotency_key: str
    created_at: str


class AutoPayEnrollmentDTO(BaseModel):
    """Details of an active AutoPay enrollment."""

    autopay_id: str
    policy_id: str
    method_id: str
    day_of_month: int
    status: str
    idempotency_key: str
    authorized_at: str
