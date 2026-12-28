from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LoanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    principal_minor_units: int
    annual_rate_bp: int
    term_months: int
    issue_date: date
    payment_day: int = Field(ge=1, le=31)
    created_at: datetime


class PaymentDayChangeRequest(BaseModel):
    loan_id: UUID
    new_payment_day: int = Field(ge=1, le=31)


class PaymentDayDecisionRequest(BaseModel):
    approved: bool
    comment: str | None = None
    decided_by: str | None = None


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    idempotency_key: str
    kind: str
    status: str
    loan_id: UUID | None
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    needs_human: bool
    decided_at: datetime | None
    decision_comment: str | None
    decided_by: str | None
    created_at: datetime
    updated_at: datetime
