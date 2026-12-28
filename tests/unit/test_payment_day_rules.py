from datetime import date

from app.domain.applications import add_months, check_payment_day_change


def test_valid_change() -> None:
    result = check_payment_day_change(
        current_payment_day=15,
        new_payment_day=10,
        last_change_date=None,
        today=date(2026, 12, 28),
    )

    assert result.allowed is True
    assert result.code is None


def test_day_from_29_to_31_is_rejected_even_if_current_is_31() -> None:
    for day in (29, 30, 31, 0):
        result = check_payment_day_change(
            current_payment_day=31,
            new_payment_day=day,
            last_change_date=None,
            today=date(2026, 12, 28),
        )
        assert result.allowed is False
        assert result.code == "invalid_range"


def test_same_day_is_rejected_but_28_from_31_is_allowed() -> None:
    same = check_payment_day_change(
        current_payment_day=10,
        new_payment_day=10,
        last_change_date=None,
        today=date(2026, 12, 28),
    )
    assert same.allowed is False
    assert same.code == "same_day"

    changed = check_payment_day_change(
        current_payment_day=31,
        new_payment_day=28,
        last_change_date=None,
        today=date(2026, 12, 28),
    )
    assert changed.allowed is True


def test_cooldown_is_twelve_calendar_months() -> None:
    blocked = check_payment_day_change(
        current_payment_day=10,
        new_payment_day=15,
        last_change_date=date(2026, 3, 15),
        today=date(2027, 3, 14),
    )
    assert blocked.allowed is False
    assert blocked.code == "cooldown"
    assert blocked.next_eligible_date == date(2027, 3, 15)

    allowed = check_payment_day_change(
        current_payment_day=10,
        new_payment_day=15,
        last_change_date=date(2026, 3, 15),
        today=date(2027, 3, 15),
    )
    assert allowed.allowed is True


def test_add_months_clamps_to_month_end() -> None:
    assert add_months(date(2028, 2, 29), 12) == date(2029, 2, 28)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
