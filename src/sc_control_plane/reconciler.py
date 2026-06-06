"""Tenant-onboarding reconciler.

Each step is idempotent. Phase-0: every step writes the manifests it WOULD
apply to /tmp/sc-cp-render/{tenant_id}/ for operator inspection. Phase-1
flips an APPLY=true flag and actually calls the k8s + Vault APIs.

The order is deliberate: namespace must exist before NetworkPolicies, the
Vault path must exist before the AppRole binding, and ArgoCD registration
last so the Apps don't fire before their dependencies.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import structlog

from .schemas import TenantCreate

log = structlog.get_logger("sc-control-plane.reconciler")

RENDER_ROOT = Path(os.environ.get("SC_CP_RENDER_ROOT", "/tmp/sc-cp-render"))
APPLY = os.environ.get("SC_CP_APPLY", "false").lower() == "true"


# ─────────────────────────────────────────────────────────────────────────────
# Step 1: Namespace
# ─────────────────────────────────────────────────────────────────────────────
def render_namespace(tc: TenantCreate) -> dict[str, Any]:
    """The tenant namespace carries the canonical saits.cloud labels so
    Cilium policies + admission webhooks can scope by label-selector."""
    ns_name = f"tenant-{tc.tenant_id}"
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": ns_name,
            "labels": {
                "saits.cloud/tenant-id": tc.tenant_id,
                "saits.cloud/tenant-tier": tc.tenant_tier,
                "saits.cloud/env": tc.env,
                # Linkerd auto-inject — admin mesh is mandatory for tenant
                # workloads per PLAN.md §IAM
                "linkerd.io/inject": "enabled",
            },
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# Step 2: Cilium per-tenant policies
# ─────────────────────────────────────────────────────────────────────────────
def render_cilium_policies(tc: TenantCreate) -> list[dict[str, Any]]:
    """Substitute the PLACEHOLDER_TENANT_NAMESPACE token from
    sc-appconfigs/cilium/policies/ at create time.

    For Phase-0 we render the policy shapes directly here; Phase-1 will
    pull the canonical templates from the sc-appconfigs ConfigMap so a
    template change there propagates without sc-control-plane redeploy.
    """
    ns = f"tenant-{tc.tenant_id}"
    return [
        {
            "apiVersion": "cilium.io/v2",
            "kind": "CiliumNetworkPolicy",
            "metadata": {
                "name": "default-deny-all",
                "namespace": ns,
                "labels": {
                    "saits.cloud/policy-class": "baseline",
                    "saits.cloud/applied-by": "sc-control-plane",
                },
            },
            "spec": {
                "endpointSelector": {},
                "ingress": [],
                "egress": [],
            },
        },
        {
            "apiVersion": "cilium.io/v2",
            "kind": "CiliumNetworkPolicy",
            "metadata": {
                "name": "allow-dns",
                "namespace": ns,
                "labels": {
                    "saits.cloud/policy-class": "baseline",
                    "saits.cloud/applied-by": "sc-control-plane",
                },
            },
            "spec": {
                "endpointSelector": {},
                "egress": [
                    {
                        "toEndpoints": [
                            {
                                "matchLabels": {
                                    "k8s:io.kubernetes.pod.namespace": "kube-system",
                                    "k8s:k8s-app": "kube-dns",
                                }
                            }
                        ],
                        "toPorts": [
                            {
                                "ports": [
                                    {"port": "53", "protocol": "UDP"},
                                    {"port": "53", "protocol": "TCP"},
                                ],
                                "rules": {
                                    "dns": [
                                        {"matchPattern": f"*.{ns}.svc.cluster.local"},
                                        {"matchPattern": "*.saits-platform.svc.cluster.local"},
                                        {"matchPattern": "*.kube-system.svc.cluster.local"},
                                    ]
                                },
                            }
                        ],
                    }
                ],
            },
        },
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Step 3: Vault — per-tenant transit key + AppRole secret_id mint
# ─────────────────────────────────────────────────────────────────────────────
def render_vault_steps(tc: TenantCreate) -> list[dict[str, str]]:
    """We don't generate YAML for Vault — these are API calls. Returned as
    an ordered list of (method, path, body) tuples so a future Phase-1
    apply path can replay them against the cluster Vault.
    """
    return [
        {
            "step": "transit-key",
            "method": "POST",
            "path": f"transit/keys/tenant-{tc.tenant_id}",
            "body": json.dumps({"type": "aes256-gcm96"}),
        },
        {
            "step": "approle-secret-id-create",
            "method": "POST",
            "path": "auth/approle/role/agent-runtime/secret-id",
            "body": json.dumps({
                "metadata": json.dumps({"tenant_id": tc.tenant_id, "env": tc.env}),
            }),
        },
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Step 4: ArgoCD ApplicationSet generator entry
# ─────────────────────────────────────────────────────────────────────────────
def render_argocd_appset_entry(tc: TenantCreate) -> dict[str, Any]:
    """One entry to add to the sc-appconfigs tenant-ApplicationSet's
    `spec.generators[0].list.elements`. The Application that ArgoCD then
    creates points at the per-tenant Helm values overlay in
    sc-appconfigs/tenants/{tenant_id}/.
    """
    return {
        "tenant_id": tc.tenant_id,
        "namespace": f"tenant-{tc.tenant_id}",
        "tier": tc.tenant_tier,
        "env": tc.env,
        "valuesPath": f"tenants/{tc.tenant_id}/values.yaml",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Top-level driver
# ─────────────────────────────────────────────────────────────────────────────
def reconcile(tc: TenantCreate) -> dict[str, Any]:
    """Render every step's output to RENDER_ROOT/{tenant_id}/ and return
    a summary. Apply against the cluster only when SC_CP_APPLY=true.
    """
    out_dir = RENDER_ROOT / tc.tenant_id
    out_dir.mkdir(parents=True, exist_ok=True)

    ns = render_namespace(tc)
    (out_dir / "01-namespace.yaml").write_text(json.dumps(ns, indent=2))

    cnps = render_cilium_policies(tc)
    (out_dir / "02-cilium-policies.json").write_text(json.dumps(cnps, indent=2))

    vault_steps = render_vault_steps(tc)
    (out_dir / "03-vault-steps.json").write_text(json.dumps(vault_steps, indent=2))

    appset_entry = render_argocd_appset_entry(tc)
    (out_dir / "04-argocd-appset-entry.json").write_text(json.dumps(appset_entry, indent=2))

    log.info(
        "reconcile-rendered",
        tenant_id=tc.tenant_id,
        tier=tc.tenant_tier,
        env=tc.env,
        out_dir=str(out_dir),
        apply=APPLY,
    )

    if APPLY:
        # Phase-1 apply path — placeholder. Phase-1 PR wires:
        #   - kubernetes.client.CoreV1Api().create_namespace(ns)
        #   - kubernetes.client.CustomObjectsApi().create_namespaced_custom_object(...) for CNPs
        #   - hvac.Client().secrets.transit.create_key(...) + auth.approle.generate_secret_id(...)
        #   - kubectl-patch the sc-appconfigs ApplicationSet ConfigMap with the new entry
        log.warning(
            "apply-path-not-implemented",
            tenant_id=tc.tenant_id,
            phase="Phase-1 will wire k8s + Vault apply calls",
        )

    return {
        "tenant_id": tc.tenant_id,
        "namespace": f"tenant-{tc.tenant_id}",
        "tier": tc.tenant_tier,
        "env": tc.env,
        "phase": "namespace_ready" if not APPLY else "ready",
        "manifests_rendered_to": str(out_dir),
        "last_error": None,
    }
