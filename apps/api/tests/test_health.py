import pytest
from fastapi.testclient import TestClient


def test_health_without_database(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """DATABASE_URL yoksa 'memory' — bu bir hata değil, desteklenen bir mod."""
    from app import main

    monkeypatch.setattr(main, "get_engine", lambda: None)

    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["db"] == "memory"


def test_health_reports_db_down(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Yapılandırılmış ama erişilemeyen DB, 'down' olarak raporlanır."""
    from app import main

    class BrokenEngine:
        # `connect` bilinçli olarak senkron: `async with engine.connect()` ifadesinde
        # çağrı ilk sırada değerlendirilir, bu yüzden hata doğrudan propagate eder.
        def connect(self):
            raise OSError("bağlanamadı")

    monkeypatch.setattr(main, "get_engine", lambda: BrokenEngine())

    body = client.get("/health").json()
    assert body["db"] == "down"
    assert body["status"] == "degraded"
