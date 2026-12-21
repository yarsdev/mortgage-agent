from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from app.db.loans import LoanRecord
from app.routes.schemas import LoanResponse
from app.services.loans import LoanService

router = APIRouter(prefix="/api/loans", tags=["loans"])


@router.get("", response_model=list[LoanResponse])
async def list_loans_endpoint(request: Request) -> list[LoanResponse]:
    service: LoanService = request.app.state.loan_service
    records: list[LoanRecord] = await service.list_loans()
    return [LoanResponse.model_validate(record) for record in records]


@router.get("/{loan_id}", response_model=LoanResponse)
async def get_loan_endpoint(loan_id: UUID, request: Request) -> LoanResponse:
    service: LoanService = request.app.state.loan_service
    record = await service.get_loan(loan_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    return LoanResponse.model_validate(record)
