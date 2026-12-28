"""Создаёт таблицу jobs для заявлений и задач агента.

Revision ID: 0003_jobs
Revises: 0002_seed_loans
Create Date: 2026-12-28

"""
from typing import Sequence, Union

from alembic import op

revision: str = "0003_jobs"
down_revision: Union[str, Sequence[str], None] = "0002_seed_loans"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            idempotency_key text NOT NULL UNIQUE,
            kind text NOT NULL,
            status text NOT NULL CHECK (
                status IN ('queued', 'waiting_human', 'approved', 'rejected', 'failed')
            ),
            loan_id uuid REFERENCES loans(id),
            payload jsonb NOT NULL DEFAULT '{}'::jsonb,
            result jsonb,
            error text,
            needs_human boolean NOT NULL DEFAULT false,
            decided_at timestamptz,
            decision_comment text,
            decided_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX jobs_loan_kind_status_idx ON jobs (loan_id, kind, status, decided_at DESC)"
    )
    op.execute("CREATE INDEX jobs_status_idx ON jobs (status)")


def downgrade() -> None:
    op.execute("DROP TABLE jobs")
