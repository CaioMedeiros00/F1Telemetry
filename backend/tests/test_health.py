from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_reports_ok_when_database_reachable(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.1.0", "database": "ok"}


def test_health_reports_degraded_when_database_unreachable(tmp_path) -> None:
    missing_dir = tmp_path / "does-not-exist" / "x.db"
    app = create_app(Settings(database_url=f"sqlite:///{missing_dir.as_posix()}"))

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unavailable"
