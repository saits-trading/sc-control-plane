"""Smoke tests for the reconciler — verifies each render step emits a
manifest of the right shape without touching a real cluster."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from sc_control_plane.reconciler import (
    render_argocd_appset_entry,
    render_cilium_policies,
    render_namespace,
    render_vault_steps,
)
from sc_control_plane.schemas import TenantCreate


@pytest.fixture
def acme() -> TenantCreate:
    return TenantCreate(
        tenant_id="acme",
        tenant_tier="private",
        env="prod",
        display_name="Acme Corp",
    )


def test_namespace_has_saits_labels(acme: TenantCreate) -> None:
    ns = render_namespace(acme)
    assert ns["kind"] == "Namespace"
    assert ns["metadata"]["name"] == "tenant-acme"
    labels = ns["metadata"]["labels"]
    assert labels["saits.cloud/tenant-id"] == "acme"
    assert labels["saits.cloud/tenant-tier"] == "private"
    assert labels["saits.cloud/env"] == "prod"
    assert labels["linkerd.io/inject"] == "enabled"


def test_cilium_policies_scope_dns(acme: TenantCreate) -> None:
    cnps = render_cilium_policies(acme)
    assert len(cnps) == 2
    deny, dns = cnps
    assert deny["metadata"]["name"] == "default-deny-all"
    assert deny["spec"]["ingress"] == []
    assert deny["spec"]["egress"] == []

    dns_rules = dns["spec"]["egress"][0]["toPorts"][0]["rules"]["dns"]
    patterns = {r["matchPattern"] for r in dns_rules}
    assert "*.tenant-acme.svc.cluster.local" in patterns
    assert "*.kube-system.svc.cluster.local" in patterns
    # Must NOT contain cluster-wide wildcard (would re-introduce the #12
    # info-leak from saits-security)
    assert "*.svc.cluster.local" not in patterns


def test_vault_steps_carry_tenant_id_metadata(acme: TenantCreate) -> None:
    steps = render_vault_steps(acme)
    transit, secret_id = steps
    assert transit["path"].endswith("/tenant-acme")
    body = json.loads(secret_id["body"])
    meta = json.loads(body["metadata"])
    assert meta["tenant_id"] == "acme"
    assert meta["env"] == "prod"


def test_argocd_entry_shape(acme: TenantCreate) -> None:
    entry = render_argocd_appset_entry(acme)
    assert entry["tenant_id"] == "acme"
    assert entry["namespace"] == "tenant-acme"
    assert entry["valuesPath"] == "tenants/acme/values.yaml"
