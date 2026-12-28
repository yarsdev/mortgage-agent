import asyncio
from types import SimpleNamespace
from uuid import UUID

from app.agents.tools import (
    AgentToolContext,
    check_payment_day_change_tool,
    submit_payment_day_change_tool,
)
from app.domain.applications import (
    JobNotFoundError,
    PaymentDayChangeCheck,
    PaymentDayRuleViolationError,
)

LOAN_ID = "00000000-0000-4000-8000-000000000001"


class FakeService:
    def __init__(self) -> None:
        self.submitted: list[tuple[UUID, int, str]] = []
        self.check_result = PaymentDayChangeCheck(
            allowed=True,
            code=None,
            message=None,
            current_payment_day=15,
            new_payment_day=10,
        )
        self.submit_error: Exception | None = None

    async def check(self, loan_id: UUID, new_payment_day: int) -> PaymentDayChangeCheck:
        if loan_id == UUID("00000000-0000-4000-8000-000000000999"):
            raise JobNotFoundError("Loan not found")
        return self.check_result

    async def submit(self, *, loan_id: UUID, new_payment_day: int, idempotency_key: str):
        self.submitted.append((loan_id, new_payment_day, idempotency_key))
        if self.submit_error is not None:
            raise self.submit_error
        return (
            SimpleNamespace(
                id=UUID("11111111-1111-4111-8111-111111111111"),
                status="waiting_human",
            ),
            True,
        )


def test_check_tool_returns_structured_result() -> None:
    context = AgentToolContext(FakeService())  # type: ignore[arg-type]

    result = asyncio.run(check_payment_day_change_tool(context, LOAN_ID, 10))

    assert result["allowed"] is True
    assert result["current_payment_day"] == 15
    assert result["new_payment_day"] == 10


def test_check_tool_rejects_invalid_uuid() -> None:
    context = AgentToolContext(FakeService())  # type: ignore[arg-type]

    result = asyncio.run(check_payment_day_change_tool(context, "not-a-uuid", 10))

    assert result["allowed"] is False
    assert result["code"] == "invalid_loan_id"


def test_submit_tool_generates_idempotency_key_and_returns_job() -> None:
    service = FakeService()
    context = AgentToolContext(service)  # type: ignore[arg-type]

    result = asyncio.run(submit_payment_day_change_tool(context, LOAN_ID, 10))

    assert result["accepted"] is True
    assert result["job_id"] == "11111111-1111-4111-8111-111111111111"
    assert context.last_job_id == result["job_id"]
    assert len(service.submitted) == 1
    assert service.submitted[0][2].startswith("agent-")


def test_submit_tool_uses_explicit_idempotency_key() -> None:
    service = FakeService()
    context = AgentToolContext(service)  # type: ignore[arg-type]

    asyncio.run(
        submit_payment_day_change_tool(
            context,
            LOAN_ID,
            10,
            idempotency_key="my-key",
        )
    )

    assert service.submitted[0][2] == "my-key"


def test_submit_tool_returns_rule_violation() -> None:
    service = FakeService()
    service.submit_error = PaymentDayRuleViolationError(
        "Payment day must be between 1 and 28",
        code="invalid_range",
    )
    context = AgentToolContext(service)  # type: ignore[arg-type]

    result = asyncio.run(submit_payment_day_change_tool(context, LOAN_ID, 31))

    assert result["accepted"] is False
    assert result["code"] == "invalid_range"
