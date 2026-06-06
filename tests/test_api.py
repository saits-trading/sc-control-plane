"""HTTP-surface smoke tests against the FastAPI app."""
from __future__ import annotations

from fastapi.testclient import TestClient

from sc_control_plane.main import _TENANTS, app


def setup_function(_fn: object) -> None:
    _TENANTS.clear()


def test_health() -> None:
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_create_tenant_returns_201() -> None:
    client = TestClient(app)
    r = client.post(
        "/tenants",
        json={"tenant_id": "acme", "tenant_tier": "private", "env": "prod"},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["tenant_id"] == "acme"
    assert body["namespace"] == "tenant-acme"
    assert body["phase"] == "namespace_ready"


def test_create_tenant_is_idempotent() -> None:
    client = TestClient(app)
    payload = {"tenant_id": "acme", "tenant_tier": "private", "env": "prod"}
    first = client.post("/tenants", json=payload)
    second = client.post("/tenants", json=payload)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json() == second.json()


def test_get_unknown_tenant_returns_404() -> None:
    r = TestClient(app).get("/tenants/never-created")
    assert r.status_code == 404


def test_tenant_id_must_be_dns1123() -> None:
    r = TestClient(app).post(
        "/tenants",
        json={"tenant_id": "Acme_Corp", "tenant_tier": "private", "env": "prod"},
    )
    assert r.status_code == 422  # pydantic ValueError surfaces as 422
