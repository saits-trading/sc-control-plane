"""FastAPI entry point for sc-control-plane."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import __version__
from .reconciler import reconcile
from .schemas import TenantCreate, TenantStatus

app = FastAPI(
    title="sc-control-plane",
    version=__version__,
    description="Per-tenant provisioning controller for saitsCloud",
)


# In-memory tenant registry (Phase-1 swaps for the Vault-backed source of truth)
_TENANTS: dict[str, TenantStatus] = {}


class Health(BaseModel):
    status: str
    version: str


@app.get("/healthz", response_model=Health)
def healthz() -> Health:
    return Health(status="ok", version=__version__)


@app.get("/readyz", response_model=Health)
def readyz() -> Health:
    # Phase-1 wires real reachability probes (k8s API + Vault). Phase-0
    # returns ready unconditionally because all reconcile steps are local.
    return Health(status="ready", version=__version__)


@app.post("/tenants", response_model=TenantStatus, status_code=201)
def create_tenant(tc: TenantCreate) -> TenantStatus:
    if tc.tenant_id in _TENANTS:
        # Idempotent: returning the existing record matches the
        # "POST is create-or-no-op" contract sc-gateway routes to.
        return _TENANTS[tc.tenant_id]

    try:
        result = reconcile(tc)
    except Exception as e:  # noqa: BLE001 — top-level reconciler envelope
        status = TenantStatus(
            tenant_id=tc.tenant_id,
            namespace=f"tenant-{tc.tenant_id}",
            tier=tc.tenant_tier,
            env=tc.env,
            phase="error",
            last_error=str(e)[:512],
        )
        _TENANTS[tc.tenant_id] = status
        raise HTTPException(status_code=500, detail=str(e)[:512])

    status = TenantStatus(**result)
    _TENANTS[tc.tenant_id] = status
    return status


@app.get("/tenants/{tenant_id}", response_model=TenantStatus)
def get_tenant(tenant_id: str) -> TenantStatus:
    if tenant_id not in _TENANTS:
        raise HTTPException(status_code=404, detail=f"tenant {tenant_id} not found")
    return _TENANTS[tenant_id]
