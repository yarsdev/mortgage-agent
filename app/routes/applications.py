from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException

from app.deps import PaymentDayServiceDep
from app.domain.applications import (
    AlreadyDecidedError,
    IdempotencyConflictError,
    JobNotFoundError,
    LoanNotFoundError,
    PaymentDayRuleViolationError,
    TemporalUnavailableError,
)
from app.routes.schemas import (
    JobResponse,
    PaymentDayChangeRequest,
    PaymentDayDecisionRequest,
)

router = APIRouter(tags=["applications"])


def _rule_detail(exc: PaymentDayRuleViolationError) -> dict[str, object]:
    detail: dict[str, object] = {"code": exc.code, "message": str(exc)}
    if exc.next_eligible_date is not None:
        detail["next_eligible_date"] = exc.next_eligible_date.isoformat()
    return detail


@router.post(
    "/applications/payment-day",
    response_model=JobResponse,
    status_code=202,
)
async def create_payment_day_application(
    payload: PaymentDayChangeRequest,
    service: PaymentDayServiceDep,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JobResponse:
    try:
        job, _created = await service.submit(
            loan_id=payload.loan_id,
            new_payment_day=payload.new_payment_day,
            idempotency_key=idempotency_key,
        )
    except LoanNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PaymentDayRuleViolationError as exc:
        raise HTTPException(status_code=422, detail=_rule_detail(exc)) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TemporalUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return JobResponse.model_validate(job)


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job_endpoint(job_id: UUID, service: PaymentDayServiceDep) -> JobResponse:
    job = await service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobResponse.model_validate(job)


@router.post("/applications/{application_id}/decision", response_model=JobResponse)
async def decide_application_endpoint(
    application_id: UUID,
    payload: PaymentDayDecisionRequest,
    service: PaymentDayServiceDep,
) -> JobResponse:
    try:
        job = await service.decide(
            job_id=application_id,
            approved=payload.approved,
            comment=payload.comment,
            decided_by=payload.decided_by,
        )
    except JobNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AlreadyDecidedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PaymentDayRuleViolationError as exc:
        raise HTTPException(status_code=422, detail=_rule_detail(exc)) from exc
    except TemporalUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return JobResponse.model_validate(job)
