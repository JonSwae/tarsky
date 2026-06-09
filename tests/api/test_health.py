from fastapi.testclient import TestClient

from tarsky.api import create_app
from tarsky.config import Settings
from tarsky.persistence.database import Database


def test_health_reports_paper_execution_mode():
    database = Database("sqlite+pysqlite:///:memory:")
    app = create_app(
        settings=Settings(database_url="sqlite+pysqlite:///:memory:"),
        database=database,
    )

    response = TestClient(app).get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "execution_mode": "paper"}
