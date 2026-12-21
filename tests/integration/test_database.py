import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from app.core.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql://mortgage:mortgage@localhost:5432/mortgage_test",
)
REFERENCE_LOAN_ID = "00000000-0000-4000-8000-000000000001"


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
def client(database_url: str) -> Iterator[TestClient]:
    settings = Settings(database_url=database_url)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.mark.integration
def test_migrations_create_pgvector_and_five_loans(database_url: str) -> None:
    with psycopg.connect(database_url, row_factory=dict_row) as connection:
        extension = connection.execute(
            "SELECT extname FROM pg_extension WHERE extname = 'vector'"
        ).fetchone()
        assert extension is not None

        rows = connection.execute(
            """
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'loans'
            """
        ).fetchall()
        column_types = {row["column_name"]: row["data_type"] for row in rows}

        assert column_types["principal_minor_units"] == "bigint"
        assert column_types["annual_rate_bp"] == "integer"
        assert column_types["term_months"] == "integer"
        assert not {"real", "double precision", "numeric"} & set(column_types.values())

        loan_count = connection.execute("SELECT count(*) AS count FROM loans").fetchone()
        assert loan_count["count"] == 5


@pytest.mark.integration
def test_list_loans_returns_seeded_loans(client: TestClient) -> None:
    response = client.get("/api/loans")

    assert response.status_code == 200
    loans = response.json()
    assert len(loans) == 5

    reference = loans[0]
    assert reference["id"] == REFERENCE_LOAN_ID
    assert reference["principal_minor_units"] == 500_000_000
    assert reference["annual_rate_bp"] == 1_200
    assert reference["term_months"] == 240
    assert isinstance(reference["principal_minor_units"], int)


@pytest.mark.integration
def test_get_loan_and_not_found(client: TestClient) -> None:
    found = client.get(f"/api/loans/{REFERENCE_LOAN_ID}")
    missing = client.get("/api/loans/00000000-0000-4000-8000-000000000999")

    assert found.status_code == 200
    assert found.json()["name"] == "Эталон: 5 млн, 12%, 240 мес."
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Loan not found"}


@pytest.mark.integration
def test_readiness_checks_database(client: TestClient) -> None:
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
