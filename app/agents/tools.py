from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from agents import Agent, function_tool

from app.core.config import settings
from app.domain.applications import (
    ApplicationError,
    IdempotencyConflictError,
    LoanNotFoundError,
    PaymentDayRuleViolationError,
    TemporalUnavailableError,
)
from app.services.payment_day import PaymentDayChangeService


@dataclass
class AgentToolContext:
    service: PaymentDayChangeService
    allowed_amounts: set[int] = field(default_factory=set)
    last_job_id: str | None = None

    def record_result(self, result: dict[str, Any]) -> None:
        self.allowed_amounts.update(_collect_amounts(result))


def _collect_amounts(value: Any) -> set[int]:
    amounts: set[int] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and (
                "amount" in key or key.endswith("_minor_units")
            ):
                amounts.update(_collect_integers(item))
            elif isinstance(item, dict):
                amounts.update(_collect_amounts(item))
    return amounts


def _collect_integers(value: Any) -> set[int]:
    if isinstance(value, bool):
        return set()
    if isinstance(value, int):
        return {value}
    if isinstance(value, (list, tuple, set)):
        result: set[int] = set()
        for item in value:
            result.update(_collect_integers(item))
        return result
    return set()


def _parse_uuid(value: str, field_name: str) -> UUID:
    try:
        return UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"{field_name} must be a valid UUID") from exc


async def check_payment_day_change_tool(
    context: AgentToolContext,
    loan_id: str,
    new_payment_day: int,
) -> dict[str, Any]:
    try:
        parsed_loan_id = _parse_uuid(loan_id, "loan_id")
    except ValueError as exc:
        return {"allowed": False, "code": "invalid_loan_id", "message": str(exc)}

    try:
        check = await context.service.check(parsed_loan_id, new_payment_day)
    except LoanNotFoundError:
        return {"allowed": False, "code": "loan_not_found", "message": "Loan not found"}

    result: dict[str, Any] = {
        "allowed": check.allowed,
        "code": check.code,
        "message": check.message,
        "current_payment_day": check.current_payment_day,
        "new_payment_day": check.new_payment_day,
        "next_eligible_date": (
            check.next_eligible_date.isoformat() if check.next_eligible_date is not None else None
        ),
    }
    context.record_result(result)
    return result


async def submit_payment_day_change_tool(
    context: AgentToolContext,
    loan_id: str,
    new_payment_day: int,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    try:
        parsed_loan_id = _parse_uuid(loan_id, "loan_id")
    except ValueError as exc:
        return {"accepted": False, "code": "invalid_loan_id", "message": str(exc)}

    key = (idempotency_key or "").strip() or f"agent-{uuid4()}"
    try:
        job, created = await context.service.submit(
            loan_id=parsed_loan_id,
            new_payment_day=new_payment_day,
            idempotency_key=key,
        )
    except LoanNotFoundError:
        return {"accepted": False, "code": "loan_not_found", "message": "Loan not found"}
    except PaymentDayRuleViolationError as exc:
        return {
            "accepted": False,
            "code": exc.code,
            "message": str(exc),
            "next_eligible_date": (
                exc.next_eligible_date.isoformat() if exc.next_eligible_date is not None else None
            ),
        }
    except IdempotencyConflictError as exc:
        return {"accepted": False, "code": "idempotency_conflict", "message": str(exc)}
    except TemporalUnavailableError as exc:
        return {"accepted": False, "code": "temporal_unavailable", "message": str(exc)}
    except ApplicationError as exc:
        return {"accepted": False, "code": "application_error", "message": str(exc)}

    context.last_job_id = str(job.id)
    result = {
        "accepted": True,
        "job_id": str(job.id),
        "status": job.status,
        "created": created,
        "loan_id": str(loan_id),
        "new_payment_day": new_payment_day,
    }
    context.record_result(result)
    return result


def create_payment_day_tools(context: AgentToolContext) -> list[Any]:
    @function_tool
    async def check_payment_day_change(loan_id: str, new_payment_day: int) -> dict[str, Any]:
        """Проверяет, можно ли изменить день платежа по кредиту на число от 1 до 28."""
        return await check_payment_day_change_tool(context, loan_id, new_payment_day)

    @function_tool
    async def submit_payment_day_change(
        loan_id: str,
        new_payment_day: int,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Подаёт заявление на изменение дня платежа на проверку сотруднику."""
        return await submit_payment_day_change_tool(
            context,
            loan_id,
            new_payment_day,
            idempotency_key,
        )

    return [check_payment_day_change, submit_payment_day_change]


def build_payment_day_agent(context: AgentToolContext) -> Agent:
    return Agent(
        name="payment_day_agent",
        instructions=(
            "Ты помощник по ипотечным кредитам. Менять день платежа можно только на число "
            "от 1 до 28, оно не должно совпадать с текущим днём платежа, и менять день "
            "платежа можно не чаще раза в 12 месяцев. Перед подачей заявления используй "
            "инструмент проверки, затем инструмент подачи заявления. Денежные суммы указывай "
            "в minor_units и только из вопроса клиента или результатов инструментов. "
            "Верни строго JSON-объект без текста вокруг: "
            '{"answer": "строка", "amounts": [целые числа], '
            '"confidence": число от 0 до 1, "needs_human": true|false}.'
        ),
        model=settings.llm_model,
        tools=create_payment_day_tools(context),
    )
