from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

from app.temporal.types import PaymentDayChangeInput, PaymentDayDecision

APPLY_DECISION_ACTIVITY = "apply_payment_day_decision"


@workflow.defn
class PaymentDayChangeWorkflow:
    """Ждёт решения сотрудника и фиксирует его через activity."""

    @workflow.init
    def __init__(self, request: PaymentDayChangeInput) -> None:
        self._request = request
        self._result: str | None = None
        self._decided = False

    @workflow.run
    async def run(self, request: PaymentDayChangeInput) -> str:
        await workflow.wait_condition(lambda: self._result is not None)
        assert self._result is not None
        return self._result

    @workflow.update
    async def decide(self, decision: PaymentDayDecision) -> str:
        if self._decided:
            raise ApplicationError("ALREADY_DECIDED", "Application has already been decided")
        self._decided = True
        try:
            result = await workflow.execute_activity(
                APPLY_DECISION_ACTIVITY,
                args=[
                    self._request.job_id,
                    decision.approved,
                    decision.comment,
                    decision.decided_by,
                ],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
        except BaseException:
            self._decided = False
            self._result = None
            raise

        self._result = str(result)
        return self._result
