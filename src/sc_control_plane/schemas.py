"""Pydantic schemas matching the saits-api tenant contract.

The fields are aligned with `tenant_id` / `tenant_tier` / `env` from the
saits-security schema-lock (PR #27) so the same shape flows through Clerk
JWT claims, sc-gateway header derivation, and this controller's tenant
CRD-like POST body.
"""
from typing import Literal

from pydantic import BaseModel, Field, field_validator

TenantTier = Literal["shared", "private", "hybrid"]
TenantEnv = Literal["dev", "staging", "prod"]


class TenantCreate(BaseModel):
    """Request body for POST /tenants.

    `tenant_id` MUST be a DNS-1123 label (lower-alphanumeric + hyphens, ≤ 63
    chars). It becomes the suffix of the tenant namespace name and the
    Vault path segment, both of which have to be DNS-1123-clean.
    """

    tenant_id: str = Field(..., min_length=1, max_length=63)
    tenant_tier: TenantTier
    env: TenantEnv
    display_name: str | None = None
    contact_email: str | None = None

    @field_validator("tenant_id")
    @classmethod
    def _validate_tenant_id(cls, v: str) -> str:
        import re

        if not re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", v):
            raise ValueError(
                "tenant_id must match DNS-1123 label (lowercase alphanumeric + hyphens, "
                "must start+end alphanumeric, max 63 chars)"
            )
        return v


class TenantStatus(BaseModel):
    """Reconciler status surface emitted on GET /tenants/{id}."""

    tenant_id: str
    namespace: str
    tier: TenantTier
    env: TenantEnv
    phase: Literal[
        "provisioning",
        "namespace_ready",
        "policies_applied",
        "vault_bootstrapped",
        "argocd_registered",
        "ready",
        "error",
    ]
    last_error: str | None = None
    manifests_rendered_to: str | None = None
