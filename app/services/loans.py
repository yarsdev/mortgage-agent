from uuid import UUID

from app.repositories.loans import LoanRecord, get_loan, list_loans
from app.repositories.pool import Database


class LoanService:
    """Сценарии чтения кредитов; маршруты не обращаются к SQL напрямую."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def list_loans(self) -> list[LoanRecord]:
        return await list_loans(self._database.pool)

    async def get_loan(self, loan_id: UUID) -> LoanRecord | None:
        return await get_loan(self._database.pool, loan_id)
