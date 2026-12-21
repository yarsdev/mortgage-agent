from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LoanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    principal_minor_units: int
    annual_rate_bp: int
    term_months: int
    issue_date: date
    payment_day: int = Field(ge=1, le=31)
    created_at: datetime
