"""Pydantic DTOs for service inputs and outputs."""

from pydantic import BaseModel, Field


class DemoLoginInput(BaseModel):
    """Input for synthetic demo customer login."""

    email: str = Field(min_length=3)
    policy_number: str = Field(min_length=3)


class SessionInfoDTO(BaseModel):
    """Server-side session metadata."""

    session_id: str
    customer_id: str
    customer_name: str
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
    plan_name: str
    premium_amount: float
    outstanding_balance: float
    due_date: str
    status: str


class PaymentHistoryItemDTO(BaseModel):
    """Masked payment transaction record."""

    payment_id: str
    policy_id: str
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
