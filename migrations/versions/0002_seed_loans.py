"""Наполняет таблицу пятью демо-кредитами.

Revision ID: 0002_seed_loans
Revises: 0001_initial
Create Date: 2026-12-21

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002_seed_loans"
down_revision: Union[str, Sequence[str], None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SEED_IDS = (
    "00000000-0000-4000-8000-000000000001",
    "00000000-0000-4000-8000-000000000002",
    "00000000-0000-4000-8000-000000000003",
    "00000000-0000-4000-8000-000000000004",
    "00000000-0000-4000-8000-000000000005",
)


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO loans
            (id, name, principal_minor_units, annual_rate_bp, term_months, issue_date, payment_day)
        VALUES
            (
                '00000000-0000-4000-8000-000000000001',
                'Эталон: 5 млн, 12%, 240 мес.',
                500000000, 1200, 240, DATE '2026-10-15', 15
            ),
            (
                '00000000-0000-4000-8000-000000000002',
                'Семейная ипотека: 3 млн, 11%, 180 мес.',
                300000000, 1100, 180, DATE '2026-09-01', 1
            ),
            (
                '00000000-0000-4000-8000-000000000003',
                'Новостройка: 8 млн, 13,5%, 300 мес.',
                800000000, 1350, 300, DATE '2026-11-10', 10
            ),
            (
                '00000000-0000-4000-8000-000000000004',
                'Квартира: 4,2 млн, 12,5%, 240 мес.',
                420000000, 1250, 240, DATE '2026-12-31', 31
            ),
            (
                '00000000-0000-4000-8000-000000000005',
                'Рефинансирование: 2,5 млн, 9,75%, 120 мес.',
                250000000, 975, 120, DATE '2027-01-20', 20
            )
        """
    )


def downgrade() -> None:
    ids = ", ".join(f"'{seed_id}'" for seed_id in _SEED_IDS)
    op.execute(f"DELETE FROM loans WHERE id IN ({ids})")
