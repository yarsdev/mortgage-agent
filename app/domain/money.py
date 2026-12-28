"""Точная денежная арифметика. Числа с плавающей точкой в расчётах не используются."""

from fractions import Fraction

MinorUnits = int  # Минимальная денежная единица; для рубля — копейки, 100 minor units в рубле.
BasisPoints = int  # Базисные пункты: 12% == 1200 bp.
DAYS_IN_YEAR = 365


def require_int(name: str, value: object) -> int:
    """Отклоняет float и bool на границе доменной модели."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    return value


def round_half_up(value: Fraction) -> int:
    """Округляет точную дробь до ближайшего целого, половины — от нуля."""
    if value < 0:
        return -round_half_up(-value)
    return (value.numerator * 2 + value.denominator) // (2 * value.denominator)
