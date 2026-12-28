from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.repositories.loans import LoanRecord
from app.deps import LoanServiceDep
from app.routes.schemas import LoanResponse

router = APIRouter(prefix="/api/loans", tags=["loans"])


@router.get("", response_model=list[LoanResponse])
async def list_loans_endpoint(service: LoanServiceDep) -> list[LoanResponse]:
    records: list[LoanRecord] = await service.list_loans()
    return [LoanResponse.model_validate(record) for record in records]


@router.get("/{loan_id}", response_model=LoanResponse)
async def get_loan_endpoint(loan_id: UUID, service: LoanServiceDep) -> LoanResponse:
    record = await service.get_loan(loan_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    return LoanResponse.model_validate(record)
