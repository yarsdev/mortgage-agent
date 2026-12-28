import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from app.core.config import Settings
from app.domain.applications import (
    AlreadyDecidedError,
    JobNotFoundError,
    LoanNotFoundError,
    PaymentDayRuleViolationError,
)
from app.main import create_app
from app.repositories.jobs import apply_job_decision

ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://mortgage:mortgage@localhost:5432/mortgage_test_applications",
)
LOAN_ID = "00000000-0000-4000-8000-000000000001"
SECOND_LOAN_ID = "00000000-0000-4000-8000-000000000002"


class FakeTemporalGateway:
    def __init__(self) -> None:
        self.pool = None
        self.started: list[tuple[UUID, UUID, int]] = []
        self.decisions: list[tuple[UUID, bool]] = []

    async def start_payment_day_change(
        self,
        *,
        job_id: UUID,
        loan_id: UUID,
        new_payment_day: int,
    ) -> None:
        self.started.append((job_id, loan_id, new_payment_day))

    async def decide_payment_day_change(
        self,
        *,
        job_id: UUID,
        approved: bool,
        comment: str | None,
        decided_by: str | None,
    ) -> None:
        self.decisions.append((job_id, approved))
        assert self.pool is not None
        try:
            await apply_job_decision(
                self.pool,
                job_id=job_id,
                approved=approved,
                comment=comment,
                decided_by=decided_by,
                today=date.today(),
            )
        except AlreadyDecidedError as exc:
            raise AlreadyDecidedError(str(exc)) from exc
        except LoanNotFoundError as exc:
            raise LoanNotFoundError(str(exc)) from exc
        except JobNotFoundError as exc:
            raise JobNotFoundError(str(exc)) from exc
        except PaymentDayRuleViolationError as exc:
            raise PaymentDayRuleViolationError(
                str(exc),
                code=exc.code,
                next_eligible_date=exc.next_eligible_date,
            ) from exc

    async def close(self) -> None:
        return None


def _database_name(url: str) -> str:
    name = urlparse(url).path.lstrip("/")
    if not name:
        raise ValueError("TEST_DATABASE_URL must include a database name")
    if "test" not in name:
        raise ValueError("TEST_DATABASE_URL database name must contain 'test'")
    return name


def _admin_url(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse(parsed._replace(path="/postgres"))


def _run_alembic(database_url: str, *args: str) -> None:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"alembic {' '.join(args)} failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


@pytest.fixture(scope="module")
def database_url() -> Iterator[str]:
    database_name = _database_name(TEST_DATABASE_URL)
    admin_url = _admin_url(TEST_DATABASE_URL)
    identifier = sql.Identifier(database_name)

    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(identifier)
        )
        connection.execute(sql.SQL("CREATE DATABASE {}").format(identifier))

    try:
        _run_alembic(TEST_DATABASE_URL, "upgrade", "head")
        yield TEST_DATABASE_URL
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(identifier)
            )


@pytest.fixture(scope="module")
def client(database_url: str) -> Iterator[tuple[TestClient, FakeTemporalGateway]]:
    gateway = FakeTemporalGateway()
    settings = Settings(database_url=database_url)
    with TestClient(create_app(settings, temporal=gateway)) as test_client:
        gateway.pool = test_client.app.state.db.pool
        yield test_client, gateway


@pytest.mark.integration
def test_idempotency_key_returns_same_job(
    client: tuple[TestClient, FakeTemporalGateway],
) -> None:
    test_client, gateway = client
    headers = {"Idempotency-Key": "payment-day-key-1"}
    body = {"loan_id": LOAN_ID, "new_payment_day": 10}

    first = test_client.post("/applications/payment-day", json=body, headers=headers)
    second = test_client.post("/applications/payment-day", json=body, headers=headers)

    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["status"] == "waiting_human"
    assert first.json()["needs_human"] is False
    assert len(gateway.started) == 1

    conflict = test_client.post(
        "/applications/payment-day",
        json={"loan_id": LOAN_ID, "new_payment_day": 11},
        headers=headers,
    )
    assert conflict.status_code == 409


@pytest.mark.integration
def test_decision_approved_updates_status_and_loan(
    client: tuple[TestClient, FakeTemporalGateway],
    database_url: str,
) -> None:
    test_client, _gateway = client
    headers = {"Idempotency-Key": "payment-day-key-2"}
    created = test_client.post(
        "/applications/payment-day",
        json={"loan_id": LOAN_ID, "new_payment_day": 10},
        headers=headers,
    )
    assert created.status_code == 202
    job_id = created.json()["id"]

    decision = test_client.post(
        f"/applications/{job_id}/decision",
        json={"approved": True, "comment": "ok", "decided_by": "employee-1"},
    )

    assert decision.status_code == 200
    assert decision.json()["status"] == "approved"
    assert decision.json()["result"] == {
        "approved": True,
        "previous_payment_day": 15,
        "new_payment_day": 10,
    }

    fetched = test_client.get(f"/jobs/{job_id}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "approved"

    repeated = test_client.post(
        f"/applications/{job_id}/decision",
        json={"approved": False},
    )
    assert repeated.status_code == 409

    with psycopg.connect(database_url, row_factory=dict_row) as connection:
        loan = connection.execute(
            "SELECT payment_day FROM loans WHERE id = %s", (LOAN_ID,)
        ).fetchone()
        job = connection.execute(
            "SELECT status, decided_by, decision_comment FROM jobs WHERE id = %s",
            (job_id,),
        ).fetchone()

    assert loan == {"payment_day": 10}
    assert job == {"status": "approved", "decided_by": "employee-1", "decision_comment": "ok"}

    cooldown = test_client.post(
        "/applications/payment-day",
        json={"loan_id": LOAN_ID, "new_payment_day": 20},
        headers={"Idempotency-Key": "payment-day-key-3"},
    )
    assert cooldown.status_code == 422
    assert cooldown.json()["detail"]["code"] == "cooldown"


@pytest.mark.integration
def test_decision_rejected_keeps_loan_and_repeat_returns_409(
    client: tuple[TestClient, FakeTemporalGateway],
    database_url: str,
) -> None:
    test_client, _gateway = client
    created = test_client.post(
        "/applications/payment-day",
        json={"loan_id": SECOND_LOAN_ID, "new_payment_day": 5},
        headers={"Idempotency-Key": "payment-day-key-4"},
    )
    assert created.status_code == 202
    job_id = created.json()["id"]

    decision = test_client.post(
        f"/applications/{job_id}/decision",
        json={"approved": False, "comment": "no"},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "rejected"

    repeated = test_client.post(
        f"/applications/{job_id}/decision",
        json={"approved": True},
    )
    assert repeated.status_code == 409

    with psycopg.connect(database_url, row_factory=dict_row) as connection:
        loan = connection.execute(
            "SELECT payment_day FROM loans WHERE id = %s", (SECOND_LOAN_ID,)
        ).fetchone()
        job = connection.execute(
            "SELECT status FROM jobs WHERE id = %s", (job_id,)
        ).fetchone()

    assert loan == {"payment_day": 1}
    assert job == {"status": "rejected"}


@pytest.mark.integration
def test_rules_and_not_found(client: tuple[TestClient, FakeTemporalGateway]) -> None:
    test_client, _gateway = client

    same_day = test_client.post(
        "/applications/payment-day",
        json={"loan_id": LOAN_ID, "new_payment_day": 10},
        headers={"Idempotency-Key": "rule-same-day"},
    )
    assert same_day.status_code == 422
    assert same_day.json()["detail"]["code"] == "same_day"

    out_of_range = test_client.post(
        "/applications/payment-day",
        json={"loan_id": LOAN_ID, "new_payment_day": 31},
        headers={"Idempotency-Key": "rule-range"},
    )
    assert out_of_range.status_code == 422
    assert out_of_range.json()["detail"]["code"] == "invalid_range"

    missing_loan = test_client.post(
        "/applications/payment-day",
        json={
            "loan_id": "00000000-0000-4000-8000-000000000999",
            "new_payment_day": 5,
        },
        headers={"Idempotency-Key": "rule-missing-loan"},
    )
    assert missing_loan.status_code == 404

    missing_job = test_client.get("/jobs/00000000-0000-4000-8000-000000000999")
    assert missing_job.status_code == 404

    missing_application = test_client.post(
        "/applications/00000000-0000-4000-8000-000000000999/decision",
        json={"approved": True},
    )
    assert missing_application.status_code == 404
