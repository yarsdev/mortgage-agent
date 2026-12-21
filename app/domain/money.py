"""Exact money arithmetic. No float is used for monetary calculations."""

from fractions import Fraction

MinorUnits = int  # Smallest currency unit; RUB: kopecks, 100 minor units per ruble.
BasisPoints = int  # 12% == 1200 bp.
DAYS_IN_YEAR = 365


def require_int(name: str, value: object) -> int:
    """Reject floats and booleans at the domain boundary."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    return value


def round_half_up(value: Fraction) -> int:
    """Round an exact rational to the nearest integer, halves away from zero."""
    if value < 0:
        return -round_half_up(-value)
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)
