from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from app.domain.applications import (
    AlreadyDecidedError,
    IdempotencyConflictError,
    JobKind,
    JobNotFoundError,
    JobStatus,
    LoanNotFoundError,
    PaymentDayRuleViolationError,
    check_payment_day_change,
)

_JOB_COLUMNS = """
    id,
    idempotency_key,
    kind,
    status,
    loan_id,
    payload,
    result,
    error,
    needs_human,
    decided_at,
    decision_comment,
    decided_by,
    created_at,
    updated_at
"""


@dataclass(frozen=True, slots=True)
class JobRecord:
    id: UUID
    idempotency_key: str
    kind: str
    status: str
    loan_id: UUID | None
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    needs_human: bool
    decided_at: datetime | None
    decision_comment: str | None
    decided_by: str | None
    created_at: datetime
    updated_at: datetime


async def get_job(pool: AsyncConnectionPool, job_id: UUID) -> JobRecord | None:
    async with pool.connection() as connection:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"SELECT {_JOB_COLUMNS} FROM jobs WHERE id = %s", (job_id,))
            row = await cursor.fetchone()
    return JobRecord(**row) if row is not None else None


async def get_job_by_idempotency_key(
    pool: AsyncConnectionPool, idempotency_key: str
) -> JobRecord | None:
    async with pool.connection() as connection:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                f"SELECT {_JOB_COLUMNS} FROM jobs WHERE idempotency_key = %s",
                (idempotency_key,),
            )
            row = await cursor.fetchone()
    return JobRecord(**row) if row is not None else None


async def create_payment_day_job(
    pool: AsyncConnectionPool,
    *,
    idempotency_key: str,
    loan_id: UUID,
    new_payment_day: int,
) -> tuple[JobRecord, bool]:
    payload = {"new_payment_day": new_payment_day}
    kind = str(JobKind.PAYMENT_DAY_CHANGE)
    status = str(JobStatus.WAITING_HUMAN)

    async with pool.connection() as connection:
        async with connection.transaction():
            async with connection.cursor(row_factory=dict_row) as cursor:
                await cursor.execute(
                    f"""
                    INSERT INTO jobs
                        (idempotency_key, kind, status, loan_id, payload, needs_human)
                    VALUES (%s, %s, %s, %s, %s, false)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    RETURNING {_JOB_COLUMNS}
                    """,
                    (idempotency_key, kind, status, loan_id, Jsonb(payload)),
                )
                row = await cursor.fetchone()
                if row is not None:
                    return JobRecord(**row), True

                await cursor.execute(
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE idempotency_key = %s",
                    (idempotency_key,),
                )
                existing_row = await cursor.fetchone()

    if existing_row is None:
        raise RuntimeError("Idempotency key conflict without an existing job")

    existing = JobRecord(**existing_row)
    if existing.kind != kind or existing.loan_id != loan_id or existing.payload != payload:
        raise IdempotencyConflictError(
            "Idempotency-Key was already used with a different request"
        )
    return existing, False


async def mark_job_failed(
    pool: AsyncConnectionPool,
    job_id: UUID,
    error: str,
) -> JobRecord | None:
    async with pool.connection() as connection:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                f"""
                UPDATE jobs
                SET status = %s, error = %s, updated_at = now()
                WHERE id = %s
                RETURNING {_JOB_COLUMNS}
                """,
                (str(JobStatus.FAILED), error, job_id),
            )
            row = await cursor.fetchone()
    return JobRecord(**row) if row is not None else None


async def last_approved_payment_day_change(
    pool: AsyncConnectionPool,
    loan_id: UUID,
    *,
    exclude_job_id: UUID | None = None,
) -> date | None:
    async with pool.connection() as connection:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                """
                SELECT (decided_at AT TIME ZONE 'UTC')::date AS decided_date
                FROM jobs
                WHERE loan_id = %s
                  AND kind = %s
                  AND status = %s
                  AND decided_at IS NOT NULL
                  AND (%s::uuid IS NULL OR id <> %s)
                ORDER BY decided_at DESC
                LIMIT 1
                """,
                (
                    loan_id,
                    str(JobKind.PAYMENT_DAY_CHANGE),
                    str(JobStatus.APPROVED),
                    exclude_job_id,
                    exclude_job_id,
                ),
            )
            row = await cursor.fetchone()
    return row["decided_date"] if row is not None else None


async def apply_job_decision(
    pool: AsyncConnectionPool,
    *,
    job_id: UUID,
    approved: bool,
    comment: str | None,
    decided_by: str | None,
    today: date,
) -> JobRecord:
    async with pool.connection() as connection:
        async with connection.transaction():
            async with connection.cursor(row_factory=dict_row) as cursor:
                await cursor.execute(
                    f"SELECT {_JOB_COLUMNS} FROM jobs WHERE id = %s FOR UPDATE",
                    (job_id,),
                )
                job_row = await cursor.fetchone()
                if job_row is None:
                    raise JobNotFoundError("Application not found")

                job = JobRecord(**job_row)
                if job.kind != str(JobKind.PAYMENT_DAY_CHANGE):
                    raise JobNotFoundError("Application not found")
                if job.status in (str(JobStatus.APPROVED), str(JobStatus.REJECTED)):
                    raise AlreadyDecidedError("Application has already been decided")
                if job.status not in (str(JobStatus.QUEUED), str(JobStatus.WAITING_HUMAN)):
                    raise AlreadyDecidedError("Application is not waiting for a decision")
                if job.loan_id is None:
                    raise LoanNotFoundError("Loan not found")

                new_payment_day = int(job.payload["new_payment_day"])
                result: dict[str, Any] = {"approved": approved}

                if approved:
                    await cursor.execute(
                        "SELECT payment_day FROM loans WHERE id = %s FOR UPDATE",
                        (job.loan_id,),
                    )
                    loan_row = await cursor.fetchone()
                    if loan_row is None:
                        raise LoanNotFoundError("Loan not found")

                    current_payment_day = int(loan_row["payment_day"])
                    await cursor.execute(
                        """
                        SELECT (decided_at AT TIME ZONE 'UTC')::date AS decided_date
                        FROM jobs
                        WHERE loan_id = %s
                          AND kind = %s
                          AND status = %s
                          AND decided_at IS NOT NULL
                          AND id <> %s
                        ORDER BY decided_at DESC
                        LIMIT 1
                        """,
                        (
                            job.loan_id,
                            str(JobKind.PAYMENT_DAY_CHANGE),
                            str(JobStatus.APPROVED),
                            job_id,
                        ),
                    )
                    last_row = await cursor.fetchone()
                    last_change_date = (
                        last_row["decided_date"] if last_row is not None else None
                    )
                    check = check_payment_day_change(
                        current_payment_day=current_payment_day,
                        new_payment_day=new_payment_day,
                        last_change_date=last_change_date,
                        today=today,
                    )
                    if not check.allowed:
                        raise PaymentDayRuleViolationError(
                            check.message or "Payment day change violates the rules",
                            code=check.code or "rule_violation",
                            next_eligible_date=check.next_eligible_date,
                        )

                    await cursor.execute(
                        "UPDATE loans SET payment_day = %s WHERE id = %s",
                        (new_payment_day, job.loan_id),
                    )
                    result = {
                        "approved": True,
                        "previous_payment_day": current_payment_day,
                        "new_payment_day": new_payment_day,
                    }
                else:
                    result = {"approved": False}

                final_status = str(
                    JobStatus.APPROVED if approved else JobStatus.REJECTED
                )
                await cursor.execute(
                    f"""
                    UPDATE jobs
                    SET status = %s,
                        result = %s,
                        error = NULL,
                        decided_at = now(),
                        decision_comment = %s,
                        decided_by = %s,
                        updated_at = now()
                    WHERE id = %s
                    RETURNING {_JOB_COLUMNS}
                    """,
                    (
                        final_status,
                        Jsonb(result),
                        comment,
                        decided_by,
                        job_id,
                    ),
                )
                updated_row = await cursor.fetchone()

    if updated_row is None:
        raise JobNotFoundError("Application not found")
    return JobRecord(**updated_row)
