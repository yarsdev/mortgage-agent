from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings
from app.repositories.pool import Database
from app.services.loans import LoanService
from app.services.payment_day import PaymentDayChangeService
from app.temporal.client import TemporalGateway


def get_app_settings(request: Request) -> Settings:
    # Берём из app.state, а не из get_settings(): lru_cache обошёл бы
    # create_app(settings=...) и сломал бы тесты со своими Settings.
    return request.app.state.settings


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_loan_service(db: Annotated[Database, Depends(get_db)]) -> LoanService:
    return LoanService(db)


def get_temporal(request: Request) -> TemporalGateway:
    return request.app.state.temporal


def get_payment_day_service(
    db: Annotated[Database, Depends(get_db)],
    temporal: Annotated[TemporalGateway, Depends(get_temporal)],
) -> PaymentDayChangeService:
    return PaymentDayChangeService(db, temporal)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbDep = Annotated[Database, Depends(get_db)]
LoanServiceDep = Annotated[LoanService, Depends(get_loan_service)]
PaymentDayServiceDep = Annotated[PaymentDayChangeService, Depends(get_payment_day_service)]
