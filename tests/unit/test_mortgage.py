from datetime import date
from fractions import Fraction

import pytest

from app.domain.money import round_half_up
from app.domain.mortgage import (
    EarlyRepaymentResult,
    LoanTerms,
    RepaymentStrategy,
    annuity_payment_minor_units,
    apply_early_repayment,
    build_annuity_schedule,
    date_shift_interest_minor_units,
    payment_date_in_month,
)

REFERENCE_LOAN = LoanTerms(
    principal_minor_units=500_000_000,  # 5 000 000,00 руб.
    annual_rate_bp=1_200,  # 12%
    term_months=240,
)
PREPAYMENT = 50_000_000  # 500 000,00 руб.


def assert_consistent(result: EarlyRepaymentResult | None = None) -> None:
    if result is None:
        schedule = build_annuity_schedule(REFERENCE_LOAN)
        payments = schedule.payments
    else:
        payments = result.payments

    previous_balance = REFERENCE_LOAN.principal_minor_units
    prepayment_applied = result is None
    applied_minor_units = result.applied_minor_units if result is not None else 0

    for number, payment in enumerate(payments, start=1):
        if (
            result is not None
            and not prepayment_applied
            and payment.number == result.after_payment_number + 1
        ):
            previous_balance -= result.applied_minor_units
            prepayment_applied = True

        assert payment.number == number
        assert payment.payment_minor_units == payment.interest_minor_units + payment.principal_minor_units
        assert payment.principal_minor_units > 0
        assert payment.interest_minor_units >= 0
        assert payment.balance_minor_units == previous_balance - payment.principal_minor_units
        assert payment.balance_minor_units >= 0
        previous_balance = payment.balance_minor_units

        for value in (
            payment.payment_minor_units,
            payment.interest_minor_units,
            payment.principal_minor_units,
            payment.balance_minor_units,
        ):
            assert isinstance(value, int)

    if result is not None and not prepayment_applied:
        previous_balance -= result.applied_minor_units

    assert previous_balance == 0
    assert sum(payment.principal_minor_units for payment in payments) + applied_minor_units == (
        REFERENCE_LOAN.principal_minor_units
    )

    total_interest = sum(payment.interest_minor_units for payment in payments)
    total_paid = sum(payment.payment_minor_units for payment in payments)
    assert total_paid + applied_minor_units == REFERENCE_LOAN.principal_minor_units + total_interest
    if result is not None:
        assert total_interest == result.total_interest_minor_units
        assert result.savings_minor_units == result.baseline_interest_minor_units - total_interest


def test_reference_schedule_matches_golden_numbers() -> None:
    schedule = build_annuity_schedule(REFERENCE_LOAN)

    assert schedule.term_months == 240
    assert schedule.regular_payment_minor_units == 5_505_431
    assert schedule.last_payment_minor_units == 5_505_095
    assert schedule.total_interest_minor_units == 821_303_104
    assert schedule.payments[-1].balance_minor_units == 0
    assert_consistent()


def test_reduce_term_matches_golden_numbers() -> None:
    result = apply_early_repayment(
        REFERENCE_LOAN,
        after_payment_number=12,
        amount_minor_units=PREPAYMENT,
        strategy=RepaymentStrategy.REDUCE_TERM,
    )

    assert result.total_term_months == 177
    assert result.regular_payment_minor_units == 5_505_431
    assert result.savings_minor_units == 298_656_620
    assert result.total_interest_minor_units == 522_646_484
    assert result.balance_after_prepayment_minor_units == 443_589_872
    assert result.payments[11].number == 12
    assert result.payments[12].number == 13
    assert_consistent(result)


def test_reduce_payment_matches_golden_numbers() -> None:
    result = apply_early_repayment(
        REFERENCE_LOAN,
        after_payment_number=12,
        amount_minor_units=PREPAYMENT,
        strategy=RepaymentStrategy.REDUCE_PAYMENT,
    )

    assert result.total_term_months == 240
    assert result.regular_payment_minor_units == 4_947_738
    assert result.savings_minor_units == 77_153_825
    assert result.total_interest_minor_units == 744_149_279
    assert result.payments[12].payment_minor_units == 4_947_738
    assert_consistent(result)


def test_date_shift_interest_matches_golden_number() -> None:
    assert date_shift_interest_minor_units(
        100_000_000,
        1_200,
        from_date=date(2026, 10, 15),
        to_date=date(2026, 10, 20),
    ) == 164_384


def test_date_shift_interest_is_rounded_once_for_the_whole_interval() -> None:
    # Посрочное округление дало бы 32 877 * 5 = 164 385 и не совпало бы с эталоном.
    assert date_shift_interest_minor_units(
        100_000_000,
        1_200,
        from_date=date(2026, 10, 15),
        to_date=date(2026, 10, 16),
    ) == 32_877
    assert date_shift_interest_minor_units(
        100_000_000,
        1_200,
        from_date=date(2026, 10, 15),
        to_date=date(2026, 10, 20),
    ) == 164_384


def test_date_shift_in_leap_year_still_uses_365_days() -> None:
    # 2028 год високосный, но соглашение о подсчёте дней фиксирует 365 дней.
    assert date_shift_interest_minor_units(
        100_000_000,
        1_200,
        from_date=date(2028, 10, 15),
        to_date=date(2028, 10, 20),
    ) == 164_384


@pytest.mark.parametrize(
    ("year", "month", "payment_day", "expected"),
    [
        (2026, 1, 31, date(2026, 1, 31)),
        (2026, 4, 31, date(2026, 4, 30)),
        (2027, 2, 31, date(2027, 2, 28)),
        (2028, 2, 31, date(2028, 2, 29)),
        (2027, 2, 29, date(2027, 2, 28)),
        (2027, 2, 30, date(2027, 2, 28)),
        (2026, 6, 15, date(2026, 6, 15)),
    ],
)
def test_payment_date_in_month_clamps_to_month_end(
    year: int, month: int, payment_day: int, expected: date
) -> None:
    assert payment_date_in_month(year, month, payment_day) == expected


@pytest.mark.parametrize(
    ("year", "month", "payment_day"),
    [
        (2026, 0, 15),
        (2026, 13, 15),
        (2026, 1, 0),
        (2026, 1, 32),
        (0, 1, 15),
    ],
)
def test_payment_date_in_month_rejects_invalid_inputs(
    year: int, month: int, payment_day: int
) -> None:
    with pytest.raises(ValueError):
        payment_date_in_month(year, month, payment_day)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Fraction(49, 100), 0),
        (Fraction(1, 2), 1),
        (Fraction(3, 2), 2),
        (Fraction(5, 2), 3),
        (Fraction(-1, 2), -1),
    ],
)
def test_round_half_up(value: Fraction, expected: int) -> None:
    assert round_half_up(value) == expected


def test_zero_rate_schedule() -> None:
    terms = LoanTerms(principal_minor_units=12_000_000, annual_rate_bp=0, term_months=12)
    schedule = build_annuity_schedule(terms)

    assert annuity_payment_minor_units(terms) == 1_000_000
    assert schedule.total_interest_minor_units == 0
    assert schedule.last_payment_minor_units == 1_000_000
    assert schedule.payments[-1].balance_minor_units == 0


def test_prepayment_larger_than_balance_closes_the_loan() -> None:
    result = apply_early_repayment(
        REFERENCE_LOAN,
        after_payment_number=12,
        amount_minor_units=999_999_999,
        strategy=RepaymentStrategy.REDUCE_PAYMENT,
    )

    assert result.total_term_months == 12
    assert result.regular_payment_minor_units is None
    assert result.balance_after_prepayment_minor_units == 0
    assert result.total_interest_minor_units == sum(
        payment.interest_minor_units for payment in result.payments
    )
    assert_consistent(result)


def test_floats_are_rejected_at_the_domain_boundary() -> None:
    with pytest.raises(TypeError):
        LoanTerms(500_000_000.0, 1_200, 240)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        date_shift_interest_minor_units(
            100_000_000.0,  # type: ignore[arg-type]
            1_200,
            from_date=date(2026, 10, 15),
            to_date=date(2026, 10, 20),
        )


def test_invalid_inputs_are_rejected() -> None:
    with pytest.raises(ValueError):
        LoanTerms(0, 1_200, 240)
    with pytest.raises(ValueError):
        LoanTerms(500_000_000, -1, 240)
    with pytest.raises(ValueError):
        LoanTerms(500_000_000, 1_200, 0)
    with pytest.raises(ValueError):
        apply_early_repayment(
            REFERENCE_LOAN,
            after_payment_number=0,
            amount_minor_units=PREPAYMENT,
            strategy=RepaymentStrategy.REDUCE_TERM,
        )
    with pytest.raises(ValueError):
        apply_early_repayment(
            REFERENCE_LOAN,
            after_payment_number=12,
            amount_minor_units=0,
            strategy=RepaymentStrategy.REDUCE_PAYMENT,
        )
    with pytest.raises(ValueError):
        date_shift_interest_minor_units(
            100_000_000,
            1_200,
            from_date=date(2026, 10, 20),
            to_date=date(2026, 10, 15),
        )
