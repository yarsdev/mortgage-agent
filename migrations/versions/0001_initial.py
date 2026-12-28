"""Создаёт расширение pgvector и таблицу loans.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-21

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0001_initial"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        CREATE TABLE loans (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL,
            principal_minor_units bigint NOT NULL CHECK (principal_minor_units > 0),
            annual_rate_bp integer NOT NULL CHECK (annual_rate_bp >= 0),
            term_months integer NOT NULL CHECK (term_months > 0),
            issue_date date NOT NULL,
            payment_day smallint NOT NULL CHECK (payment_day BETWEEN 1 AND 31),
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    # Расширение vector может использоваться другими объектами; не удаляем его здесь.
    op.execute("DROP TABLE loans")
