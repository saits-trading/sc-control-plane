# sc-control-plane

Per-tenant provisioning controller for saitsCloud. When a tenant is created,
this service creates everything the tenant needs to land on the cluster:

- A namespace `tenant-{id}` with the canonical saits.cloud/* labels
- The Cilium default-deny + allow-sync NetworkPolicies (substituting the
  `PLACEHOLDER_TENANT_NAMESPACE` token from `sc-appconfigs/cilium/policies/`)
- A Vault namespace + AppRole + per-tenant transit key + Redis ACL password
- An ApplicationSet generator entry in `sc-appconfigs/argocd/` so ArgoCD
  picks up the per-tenant Applications

Implements the tenant-create reconciler referenced in
`saits-cloud/PLAN.md` § IAM + Tenant onboarding.

## Status

Phase-0 — surface is documented, reconciler steps are stubs that emit the
correct manifests and log what they would do. Step 1 (namespace) is fully
wired; steps 2-4 land manifests under `/tmp/sc-cp-render/{tenant_id}/`
for operator review pre-apply. Phase-1 wires the apply path against a
real cluster.

## Surface

| Method | Path | Purpose |
|---|---|---|
| POST | `/tenants` | Create a tenant (idempotent on id) |
| GET | `/tenants/{id}` | Read tenant manifest |
| DELETE | `/tenants/{id}` | Tear down (Phase-1) |
| GET | `/healthz` | Liveness |
| GET | `/readyz` | Readiness (checks Vault + k8s API reachability) |

## Run locally

```bash
pip install -e .
uvicorn sc_control_plane.main:app --reload --port 8080
```

## Sibling-repo coordination

- `sc-appconfigs/cilium/policies/` — the templated NetworkPolicies the
  reconciler renders per tenant
- `saits-security/vault/templates/approle-policies.yaml` — the AppRole
  policy paths the reconciler creates per-tenant scoped secret_id from
- `saits-cloud/bootstrap/install-microk8s.sh` — installs the platform stack
  this service deploys into
