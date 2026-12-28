from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.repositories.pool import Database
from app.services.loans import LoanService


def get_app_settings(request: Request) -> Settings:
    # Read from app.state, not get_settings(): the lru_cache would bypass
    # create_app(settings=...) and break tests that inject their own Settings.
    return request.app.state.settings


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_loan_service(db: Annotated[Database, Depends(get_db)]) -> LoanService:
    return LoanService(db)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbDep = Annotated[Database, Depends(get_db)]
LoanServiceDep = Annotated[LoanService, Depends(get_loan_service)]
