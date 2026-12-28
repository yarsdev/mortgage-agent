from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

MIN_PAYMENT_DAY = 1
MAX_PAYMENT_DAY = 28
PAYMENT_DAY_COOLDOWN_MONTHS = 12


class JobKind(StrEnum):
    PAYMENT_DAY_CHANGE = "payment_day_change"


class JobStatus(StrEnum):
    QUEUED = "queued"
    WAITING_HUMAN = "waiting_human"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


class ApplicationError(Exception):
    """Базовое исключение для сценариев работы с заявлениями."""


class LoanNotFoundError(ApplicationError):
    pass


class JobNotFoundError(ApplicationError):
    pass


class AlreadyDecidedError(ApplicationError):
    pass


class IdempotencyConflictError(ApplicationError):
    pass


class PaymentDayRuleViolationError(ApplicationError):
    def __init__(self, message: str, *, code: str, next_eligible_date: date | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.next_eligible_date = next_eligible_date


class TemporalUnavailableError(ApplicationError):
    pass


@dataclass(frozen=True, slots=True)
class PaymentDayChangeCheck:
    allowed: bool
    code: str | None
    message: str | None
    current_payment_day: int
    new_payment_day: int
    next_eligible_date: date | None = None


def add_months(value: date, months: int) -> date:
    """Прибавляет календарные месяцы, ограничивая день последним днём целевого месяца."""
    total_months = value.year * 12 + (value.month - 1) + months
    year, month_index = divmod(total_months, 12)
    month = month_index + 1
    last_day = monthrange(year, month)[1]
    return date(year, month, min(value.day, last_day))


def check_payment_day_change(
    *,
    current_payment_day: int,
    new_payment_day: int,
    last_change_date: date | None,
    today: date,
) -> PaymentDayChangeCheck:
    if not MIN_PAYMENT_DAY <= new_payment_day <= MAX_PAYMENT_DAY:
        return PaymentDayChangeCheck(
            allowed=False,
            code="invalid_range",
            message=f"Payment day must be between {MIN_PAYMENT_DAY} and {MAX_PAYMENT_DAY}",
            current_payment_day=current_payment_day,
            new_payment_day=new_payment_day,
        )

    if new_payment_day == current_payment_day:
        return PaymentDayChangeCheck(
            allowed=False,
            code="same_day",
            message="New payment day must differ from the current payment day",
            current_payment_day=current_payment_day,
            new_payment_day=new_payment_day,
        )

    if last_change_date is not None:
        eligible_date = add_months(last_change_date, PAYMENT_DAY_COOLDOWN_MONTHS)
        if today < eligible_date:
            return PaymentDayChangeCheck(
                allowed=False,
                code="cooldown",
                message=(
                    "Payment day can be changed no more than once every 12 months; "
                    f"next eligible date is {eligible_date.isoformat()}"
                ),
                current_payment_day=current_payment_day,
                new_payment_day=new_payment_day,
                next_eligible_date=eligible_date,
            )

    return PaymentDayChangeCheck(
        allowed=True,
        code=None,
        message=None,
        current_payment_day=current_payment_day,
        new_payment_day=new_payment_day,
    )
