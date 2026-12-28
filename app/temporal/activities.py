from collections.abc import Callable
from datetime import date
from uuid import UUID

from temporalio import activity
from temporalio.exceptions import ApplicationError

from app.domain.applications import (
    AlreadyDecidedError,
    JobNotFoundError,
    LoanNotFoundError,
    PaymentDayRuleViolationError,
)
from app.repositories.jobs import apply_job_decision
from app.repositories.pool import Database

APPLY_DECISION_ACTIVITY = "apply_payment_day_decision"


class PaymentDayActivities:
    def __init__(
        self,
        database: Database,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._database = database
        self._today = today

    @activity.defn(name=APPLY_DECISION_ACTIVITY)
    async def apply_decision(
        self,
        job_id: str,
        approved: bool,
        comment: str | None,
        decided_by: str | None,
    ) -> str:
        try:
            job = await apply_job_decision(
                self._database.pool,
                job_id=UUID(job_id),
                approved=approved,
                comment=comment,
                decided_by=decided_by,
                today=self._today(),
            )
        except JobNotFoundError as exc:
            raise ApplicationError("NOT_FOUND", str(exc), non_retryable=True) from exc
        except LoanNotFoundError as exc:
            raise ApplicationError("NOT_FOUND", str(exc), non_retryable=True) from exc
        except AlreadyDecidedError as exc:
            raise ApplicationError("ALREADY_DECIDED", str(exc), non_retryable=True) from exc
        except PaymentDayRuleViolationError as exc:
            raise ApplicationError("RULE_VIOLATION", str(exc), non_retryable=True) from exc
        return job.status
