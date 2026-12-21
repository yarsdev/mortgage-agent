from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

_LOAN_COLUMNS = """
    id,
    name,
    principal_minor_units,
    annual_rate_bp,
    term_months,
    issue_date,
    payment_day,
    created_at
"""


@dataclass(frozen=True, slots=True)
class LoanRecord:
    id: UUID
    name: str
    principal_minor_units: int
    annual_rate_bp: int
    term_months: int
    issue_date: date
    payment_day: int
    created_at: datetime


async def list_loans(pool: AsyncConnectionPool) -> list[LoanRecord]:
    async with pool.connection() as connection:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(f"SELECT {_LOAN_COLUMNS} FROM loans ORDER BY id")
            rows = await cursor.fetchall()
    return [LoanRecord(**row) for row in rows]


async def get_loan(pool: AsyncConnectionPool, loan_id: UUID) -> LoanRecord | None:
    async with pool.connection() as connection:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                f"SELECT {_LOAN_COLUMNS} FROM loans WHERE id = %s",
                (loan_id,),
            )
            row = await cursor.fetchone()
    return LoanRecord(**row) if row is not None else None
