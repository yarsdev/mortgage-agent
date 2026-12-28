from collections.abc import Callable
from datetime import date
from uuid import UUID

from app.domain.applications import (
    AlreadyDecidedError,
    IdempotencyConflictError,
    JobKind,
    JobNotFoundError,
    JobStatus,
    LoanNotFoundError,
    PaymentDayChangeCheck,
    PaymentDayRuleViolationError,
    TemporalUnavailableError,
    check_payment_day_change,
)
from app.repositories.jobs import (
    JobRecord,
    create_payment_day_job,
    get_job,
    get_job_by_idempotency_key,
    last_approved_payment_day_change,
    mark_job_failed,
)
from app.repositories.loans import get_loan
from app.repositories.pool import Database
from app.temporal.client import TemporalGateway


class PaymentDayChangeService:
    def __init__(
        self,
        database: Database,
        temporal: TemporalGateway,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._database = database
        self._temporal = temporal
        self._today = today

    async def get_job(self, job_id: UUID) -> JobRecord | None:
        return await get_job(self._database.pool, job_id)

    async def check(self, loan_id: UUID, new_payment_day: int) -> PaymentDayChangeCheck:
        loan = await get_loan(self._database.pool, loan_id)
        if loan is None:
            raise LoanNotFoundError("Loan not found")
        last_change_date = await last_approved_payment_day_change(
            self._database.pool,
            loan_id,
        )
        return check_payment_day_change(
            current_payment_day=loan.payment_day,
            new_payment_day=new_payment_day,
            last_change_date=last_change_date,
            today=self._today(),
        )

    async def submit(
        self,
        *,
        loan_id: UUID,
        new_payment_day: int,
        idempotency_key: str,
    ) -> tuple[JobRecord, bool]:
        key = idempotency_key.strip()
        if not key:
            raise ValueError("Idempotency-Key must not be empty")

        existing = await get_job_by_idempotency_key(self._database.pool, key)
        if existing is not None:
            self._check_idempotent_match(existing, loan_id, new_payment_day)
            return existing, False

        check = await self.check(loan_id, new_payment_day)
        if not check.allowed:
            raise PaymentDayRuleViolationError(
                check.message or "Payment day change violates the rules",
                code=check.code or "rule_violation",
                next_eligible_date=check.next_eligible_date,
            )

        job, created = await create_payment_day_job(
            self._database.pool,
            idempotency_key=key,
            loan_id=loan_id,
            new_payment_day=new_payment_day,
        )
        if not created:
            return job, False

        try:
            await self._temporal.start_payment_day_change(
                job_id=job.id,
                loan_id=loan_id,
                new_payment_day=new_payment_day,
            )
        except TemporalUnavailableError as exc:
            await mark_job_failed(self._database.pool, job.id, str(exc))
            raise
        except Exception as exc:
            error = TemporalUnavailableError(f"Failed to start workflow: {exc}")
            await mark_job_failed(self._database.pool, job.id, str(error))
            raise error from exc

        return job, True

    async def decide(
        self,
        *,
        job_id: UUID,
        approved: bool,
        comment: str | None,
        decided_by: str | None,
    ) -> JobRecord:
        job = await get_job(self._database.pool, job_id)
        if job is None or job.kind != str(JobKind.PAYMENT_DAY_CHANGE):
            raise JobNotFoundError("Application not found")
        if job.status in (str(JobStatus.APPROVED), str(JobStatus.REJECTED)):
            raise AlreadyDecidedError("Application has already been decided")
        if job.status != str(JobStatus.WAITING_HUMAN):
            raise AlreadyDecidedError("Application is not waiting for a decision")

        await self._temporal.decide_payment_day_change(
            job_id=job_id,
            approved=approved,
            comment=comment,
            decided_by=decided_by,
        )

        updated = await get_job(self._database.pool, job_id)
        if updated is None:
            raise JobNotFoundError("Application not found")
        return updated

    @staticmethod
    def _check_idempotent_match(
        existing: JobRecord,
        loan_id: UUID,
        new_payment_day: int,
    ) -> None:
        if (
            existing.kind != str(JobKind.PAYMENT_DAY_CHANGE)
            or existing.loan_id != loan_id
            or existing.payload.get("new_payment_day") != new_payment_day
        ):
            raise IdempotencyConflictError(
                "Idempotency-Key was already used with a different request"
            )
