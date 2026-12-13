"""Phase 0 smoke test: the app starts and answers its health check."""
from fastapi.testclient import TestClient

from gateway import __version__
from gateway.main import app

client = TestClient(app)


def test_health_answers_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_unknown_route_is_a_404_not_a_crash():
    response = client.get("/does-not-exist")
    assert response.status_code == 404
