from typing import Protocol
from uuid import UUID

from temporalio.client import Client
from temporalio.exceptions import ApplicationError

from app.core.config import Settings
from app.domain.applications import (
    AlreadyDecidedError,
    JobNotFoundError,
    PaymentDayRuleViolationError,
    TemporalUnavailableError,
)
from app.temporal.types import PaymentDayChangeInput, PaymentDayDecision
from app.temporal.workflows import PaymentDayChangeWorkflow


def payment_day_change_workflow_id(job_id: UUID) -> str:
    return f"payment-day-change-{job_id}"


class TemporalGateway(Protocol):
    async def start_payment_day_change(
        self,
        *,
        job_id: UUID,
        loan_id: UUID,
        new_payment_day: int,
    ) -> None: ...

    async def decide_payment_day_change(
        self,
        *,
        job_id: UUID,
        approved: bool,
        comment: str | None,
        decided_by: str | None,
    ) -> None: ...

    async def close(self) -> None: ...


def _find_application_error(exc: BaseException) -> ApplicationError | None:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ApplicationError):
            return current
        cause = getattr(current, "cause", None)
        if isinstance(cause, BaseException):
            current = cause
            continue
        current = current.__cause__
    return None


class TemporalWorkflowClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Client | None = None

    async def _connect(self) -> Client:
        if self._client is None:
            try:
                self._client = await Client.connect(
                    self._settings.temporal_host,
                    namespace="default",
                )
            except Exception as exc:
                raise TemporalUnavailableError(
                    f"Temporal is unavailable: {exc}"
                ) from exc
        return self._client

    async def start_payment_day_change(
        self,
        *,
        job_id: UUID,
        loan_id: UUID,
        new_payment_day: int,
    ) -> None:
        client = await self._connect()
        try:
            await client.start_workflow(
                PaymentDayChangeWorkflow.run,
                PaymentDayChangeInput(
                    job_id=str(job_id),
                    loan_id=str(loan_id),
                    new_payment_day=new_payment_day,
                ),
                id=payment_day_change_workflow_id(job_id),
                task_queue=self._settings.temporal_task_queue,
            )
        except Exception as exc:
            raise TemporalUnavailableError(f"Failed to start workflow: {exc}") from exc

    async def decide_payment_day_change(
        self,
        *,
        job_id: UUID,
        approved: bool,
        comment: str | None,
        decided_by: str | None,
    ) -> None:
        client = await self._connect()
        handle = client.get_workflow_handle(payment_day_change_workflow_id(job_id))
        try:
            await handle.execute_update(
                PaymentDayChangeWorkflow.decide,
                arg=PaymentDayDecision(
                    approved=approved,
                    comment=comment,
                    decided_by=decided_by,
                ),
            )
        except Exception as exc:
            application_error = _find_application_error(exc)
            if application_error is not None:
                error_type = application_error.type or ""
                if error_type == "ALREADY_DECIDED":
                    raise AlreadyDecidedError(str(application_error)) from exc
                if error_type == "RULE_VIOLATION":
                    raise PaymentDayRuleViolationError(
                        str(application_error),
                        code="rule_violation",
                    ) from exc
                if error_type == "NOT_FOUND":
                    raise JobNotFoundError(str(application_error)) from exc
            raise TemporalUnavailableError(
                f"Failed to submit decision to workflow: {exc}"
            ) from exc

    async def close(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass
