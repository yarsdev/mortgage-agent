from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PaymentDayChangeInput:
    job_id: str
    loan_id: str
    new_payment_day: int


@dataclass(frozen=True, slots=True)
class PaymentDayDecision:
    approved: bool
    comment: str | None = None
    decided_by: str | None = None
