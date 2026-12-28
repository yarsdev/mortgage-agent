from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from fractions import Fraction

from app.domain.money import (
    DAYS_IN_YEAR,
    BasisPoints,
    MinorUnits,
    require_int,
    round_half_up,
)

BP_DENOMINATOR = 10_000
MONTHS_IN_YEAR = 12


class RepaymentStrategy(StrEnum):
    REDUCE_TERM = "reduce_term"
    REDUCE_PAYMENT = "reduce_payment"


@dataclass(frozen=True, slots=True)
class LoanTerms:
    principal_minor_units: MinorUnits
    annual_rate_bp: BasisPoints
    term_months: int

    def __post_init__(self) -> None:
        require_int("principal_minor_units", self.principal_minor_units)
        require_int("annual_rate_bp", self.annual_rate_bp)
        require_int("term_months", self.term_months)
        if self.principal_minor_units <= 0:
            raise ValueError("principal_minor_units must be positive")
        if self.annual_rate_bp < 0:
            raise ValueError("annual_rate_bp must not be negative")
        if self.term_months <= 0:
            raise ValueError("term_months must be positive")

    @property
    def monthly_rate(self) -> Fraction:
        return Fraction(self.annual_rate_bp, BP_DENOMINATOR * MONTHS_IN_YEAR)


@dataclass(frozen=True, slots=True)
class SchedulePayment:
    number: int
    payment_minor_units: MinorUnits
    interest_minor_units: MinorUnits
    principal_minor_units: MinorUnits
    balance_minor_units: MinorUnits


@dataclass(frozen=True, slots=True)
class PaymentSchedule:
    payments: tuple[SchedulePayment, ...]

    @property
    def regular_payment_minor_units(self) -> MinorUnits:
        return self.payments[0].payment_minor_units

    @property
    def last_payment_minor_units(self) -> MinorUnits:
        return self.payments[-1].payment_minor_units

    @property
    def term_months(self) -> int:
        return len(self.payments)

    @property
    def total_interest_minor_units(self) -> MinorUnits:
        return sum(payment.interest_minor_units for payment in self.payments)

    @property
    def total_principal_minor_units(self) -> MinorUnits:
        return sum(payment.principal_minor_units for payment in self.payments)

    @property
    def total_paid_minor_units(self) -> MinorUnits:
        return sum(payment.payment_minor_units for payment in self.payments)


def annuity_payment_minor_units(terms: LoanTerms) -> MinorUnits:
    """Точный аннуитетный платёж, округляется один раз до целых minor units."""
    monthly_rate = terms.monthly_rate
    if monthly_rate == 0:
        return round_half_up(Fraction(terms.principal_minor_units, terms.term_months))

    growth = (1 + monthly_rate) ** terms.term_months
    exact_payment = (
        Fraction(terms.principal_minor_units)
        * monthly_rate
        * growth
        / (growth - 1)
    )
    return round_half_up(exact_payment)


def _monthly_interest(balance_minor_units: MinorUnits, monthly_rate: Fraction) -> MinorUnits:
    return round_half_up(Fraction(balance_minor_units) * monthly_rate)


def build_annuity_schedule(terms: LoanTerms) -> PaymentSchedule:
    """Строит аннуитетный график; последний платёж закрывает точный остаток долга."""
    payment = annuity_payment_minor_units(terms)
    if payment <= 0:
        raise ValueError("Rounded annuity payment must be positive")

    monthly_rate = terms.monthly_rate
    balance = terms.principal_minor_units
    payments: list[SchedulePayment] = []

    for number in range(1, terms.term_months + 1):
        interest = _monthly_interest(balance, monthly_rate)

        if number == terms.term_months or payment - interest >= balance:
            principal = balance
            paid = principal + interest
        else:
            principal = payment - interest
            if principal <= 0:
                raise ValueError("Regular payment does not cover accrued interest")
            paid = payment

        balance -= principal
        payments.append(
            SchedulePayment(
                number=number,
                payment_minor_units=paid,
                interest_minor_units=interest,
                principal_minor_units=principal,
                balance_minor_units=balance,
            )
        )
        if balance == 0:
            break

    return PaymentSchedule(tuple(payments))


def _build_fixed_payment_schedule(
    balance_minor_units: MinorUnits,
    monthly_rate: Fraction,
    payment_minor_units: MinorUnits,
    max_payments: int,
    start_number: int,
) -> tuple[SchedulePayment, ...]:
    balance = balance_minor_units
    payments: list[SchedulePayment] = []

    for offset in range(max_payments):
        if balance == 0:
            break

        interest = _monthly_interest(balance, monthly_rate)
        principal = payment_minor_units - interest
        if principal <= 0:
            raise ValueError("Fixed payment does not cover accrued interest")

        if principal >= balance:
            principal = balance
            paid = principal + interest
        else:
            paid = payment_minor_units

        balance -= principal
        payments.append(
            SchedulePayment(
                number=start_number + offset,
                payment_minor_units=paid,
                interest_minor_units=interest,
                principal_minor_units=principal,
                balance_minor_units=balance,
            )
        )

    if balance != 0:
        raise ValueError("Fixed payment does not repay the loan within the remaining term")

    return tuple(payments)


@dataclass(frozen=True, slots=True)
class EarlyRepaymentResult:
    strategy: RepaymentStrategy
    after_payment_number: int
    applied_minor_units: MinorUnits
    balance_after_prepayment_minor_units: MinorUnits
    regular_payment_minor_units: MinorUnits | None
    payments: tuple[SchedulePayment, ...]
    baseline_interest_minor_units: MinorUnits

    @property
    def total_interest_minor_units(self) -> MinorUnits:
        return sum(payment.interest_minor_units for payment in self.payments)

    @property
    def total_term_months(self) -> int:
        return len(self.payments)

    @property
    def savings_minor_units(self) -> MinorUnits:
        return self.baseline_interest_minor_units - self.total_interest_minor_units


def apply_early_repayment(
    terms: LoanTerms,
    *,
    after_payment_number: int,
    amount_minor_units: MinorUnits,
    strategy: RepaymentStrategy,
) -> EarlyRepaymentResult:
    """Применяет досрочное погашение основного долга сразу после очередного платежа.

    Сумма больше остатка долга ограничивается этим остатком.
    """
    require_int("after_payment_number", after_payment_number)
    require_int("amount_minor_units", amount_minor_units)
    if not 1 <= after_payment_number < terms.term_months:
        raise ValueError("after_payment_number must be between 1 and term_months - 1")
    if amount_minor_units <= 0:
        raise ValueError("amount_minor_units must be positive")

    strategy = RepaymentStrategy(strategy)
    baseline = build_annuity_schedule(terms)
    if after_payment_number > len(baseline.payments):
        raise ValueError("The loan is already repaid before after_payment_number")

    paid_payments = baseline.payments[:after_payment_number]
    balance_before_prepayment = paid_payments[-1].balance_minor_units
    applied = min(amount_minor_units, balance_before_prepayment)
    remaining_balance = balance_before_prepayment - applied

    future_payments: tuple[SchedulePayment, ...] = ()
    regular_payment: MinorUnits | None = None

    if remaining_balance > 0:
        if strategy is RepaymentStrategy.REDUCE_TERM:
            regular_payment = baseline.regular_payment_minor_units
            future_payments = _build_fixed_payment_schedule(
                balance_minor_units=remaining_balance,
                monthly_rate=terms.monthly_rate,
                payment_minor_units=regular_payment,
                max_payments=terms.term_months - after_payment_number,
                start_number=after_payment_number + 1,
            )
        else:
            remaining_term = terms.term_months - after_payment_number
            new_schedule = build_annuity_schedule(
                LoanTerms(
                    principal_minor_units=remaining_balance,
                    annual_rate_bp=terms.annual_rate_bp,
                    term_months=remaining_term,
                )
            )
            regular_payment = new_schedule.regular_payment_minor_units
            future_payments = tuple(
                replace(payment, number=payment.number + after_payment_number)
                for payment in new_schedule.payments
            )

    return EarlyRepaymentResult(
        strategy=strategy,
        after_payment_number=after_payment_number,
        applied_minor_units=applied,
        balance_after_prepayment_minor_units=remaining_balance,
        regular_payment_minor_units=regular_payment,
        payments=paid_payments + future_payments,
        baseline_interest_minor_units=baseline.total_interest_minor_units,
    )


def payment_date_in_month(year: int, month: int, payment_day: int) -> date:
    """Преобразует день платежа в дату месяца, перенося на последний день месяца при необходимости."""
    require_int("year", year)
    require_int("month", month)
    require_int("payment_day", payment_day)
    if not 1 <= year <= 9999:
        raise ValueError("year must be between 1 and 9999")
    if not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    if not 1 <= payment_day <= 31:
        raise ValueError("payment_day must be between 1 and 31")

    last_day = monthrange(year, month)[1]
    return date(year, month, min(payment_day, last_day))


def date_shift_interest_minor_units(
    balance_minor_units: MinorUnits,
    annual_rate_bp: BasisPoints,
    *,
    from_date: date,
    to_date: date,
) -> MinorUnits:
    """Дополнительные проценты за перенос даты платежа с `from_date` на `to_date`.

    Весь интервал округляется один раз. Год всегда считается как 365 дней.
    """
    require_int("balance_minor_units", balance_minor_units)
    require_int("annual_rate_bp", annual_rate_bp)
    if balance_minor_units < 0:
        raise ValueError("balance_minor_units must not be negative")
    if annual_rate_bp < 0:
        raise ValueError("annual_rate_bp must not be negative")
    if to_date < from_date:
        raise ValueError("to_date must not be earlier than from_date")

    days = (to_date - from_date).days
    exact_interest = Fraction(
        balance_minor_units * annual_rate_bp * days,
        BP_DENOMINATOR * DAYS_IN_YEAR,
    )
    return round_half_up(exact_interest)
