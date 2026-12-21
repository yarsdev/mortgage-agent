from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_live_is_independent_of_database_and_ready_reports_503() -> None:
    settings = Settings(
        database_url="postgresql://unavailable:unavailable@127.0.0.1:1/unavailable",
        db_pool_min_size=0,
        db_pool_max_size=1,
        db_pool_timeout_s=0.1,
        db_ready_timeout_s=0.1,
    )

    with TestClient(create_app(settings)) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "ok"}
    assert ready.status_code == 503
    assert ready.json() == {"status": "unavailable"}
