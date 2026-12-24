# Kubernetes Deployment Guide

This guide covers deploying the project template to Kubernetes using three deployment approaches: Helm charts, raw manifests, and Kustomize overlays.

## Deployment Options

### Option 1: Helm Charts (Recommended)

Helm charts are located in `k8s/helm/` with pre-configured templates for each service:
- `k8s/helm/flask-backend/` - Flask backend service
- `k8s/helm/go-backend/` - Go backend service
- `k8s/helm/webui/` - WebUI frontend service

**Install a service:**
```bash
helm install my-release k8s/helm/flask-backend \
  --namespace production \
  --create-namespace \
  --values custom-values.yaml
```

**Upgrade a service:**
```bash
helm upgrade my-release k8s/helm/flask-backend \
  --namespace production \
  --values custom-values.yaml
```

**Uninstall a service:**
```bash
helm uninstall my-release --namespace production
```

### Option 2: Raw Manifests

Raw Kubernetes manifests are in `k8s/manifests/` for direct kubectl application:
- `k8s/manifests/flask-backend/` - Flask deployment files
- `k8s/manifests/go-backend/` - Go deployment files
- `k8s/manifests/webui/` - WebUI deployment files

**Apply manifests:**
```bash
kubectl apply -f k8s/manifests/flask-backend/
kubectl apply -f k8s/manifests/go-backend/
kubectl apply -f k8s/manifests/webui/
```

**View deployed resources:**
```bash
kubectl get deployments,services,ingress -n default
```

**Delete manifests:**
```bash
kubectl delete -f k8s/manifests/flask-backend/
```

### Option 3: Kustomize Overlays

Kustomize provides environment-specific overlays for dev, staging, and production:
- `k8s/kustomize/base/` - Base configurations
- `k8s/kustomize/overlays/dev/` - Development environment
- `k8s/kustomize/overlays/staging/` - Staging environment
- `k8s/kustomize/overlays/prod/` - Production environment

**Deploy to development:**
```bash
kubectl apply -k k8s/kustomize/overlays/dev/
```

**Deploy to staging:**
```bash
kubectl apply -k k8s/kustomize/overlays/staging/
```

**Deploy to production:**
```bash
kubectl apply -k k8s/kustomize/overlays/prod/
```

**Preview changes (dry-run):**
```bash
kubectl apply -k k8s/kustomize/overlays/prod/ --dry-run=client -o yaml
```

### Option 4: Gough K8s Biomes (LXD Cluster Provisioning & GitOps)

Gough provisions airgap-capable kubeadm clusters on LXD hypervisors using three biomes under `biomes/`:

- `biomes/k8s-controller`: primary control plane + Cilium CNI, with opt-in flags for HA cert upload (`ha_control_plane=true`), Cilium L2 VIP (`cilium_l2_vip`) + Gateway API (`cilium_gateway_api=true`, `cilium_gateway_name`), Tetragon runtime enforcement (`tetragon_enabled=true`), ArgoCD (`argocd_enabled=true`), and Storage CSI (`storage_csi_enabled=true`). All manifests/charts are sha256-verified from operator mirrors.
- `biomes/k8s-controller-join`: HA secondary control-plane join (`join_token` and `certificate_key` isolated in mode-0600 `secrets.env`, shredded on exit).
- `biomes/k8s-worker`: worker node join (`join_token` isolated in mode-0600 `secrets.env`, shredded on exit).

**Launch via `hypervisor-prep.sh`:**
```bash
# Primary control plane (renders biomes/k8s-controller, boots LXD container, pulls join report)
scripts/lxd-k8s/hypervisor-prep.sh controller

# Worker node (renders biomes/k8s-worker, pushes 0600 secrets.env, waits for completion)
scripts/lxd-k8s/hypervisor-prep.sh worker
```

**Hub-driven orchestration (`api-manager`):**
- `POST /api/v1/biomes/render` — renders any biome and returns non-secret summary metadata
- `POST /api/v1/biomes/join-material` — receives controller `report_mode=hub` join material over HTTPS with a single-use bearer token
- `POST /api/v1/biomes/deploy` — renders and dispatches a biome instance directly to LXD

## Quick Start Commands

### Using Helm (Fastest)
```bash
# Install all services
helm install app-release k8s/helm/flask-backend -n default --create-namespace
helm install app-release k8s/helm/go-backend -n default --create-namespace
helm install app-release k8s/helm/webui -n default --create-namespace

# Check status
helm list -n default
helm status app-release -n default

# View values
helm get values app-release -n default
```

### Using kubectl + Manifests
```bash
# Apply all manifests
kubectl apply -f k8s/manifests/

# Check deployment status
kubectl get pods -n default
kubectl describe deployment -n default

# View service endpoints
kubectl get services -n default
```

### Using Kustomize
```bash
# Build and apply
kubectl apply -k k8s/kustomize/overlays/prod/

# Validate configuration
kustomize build k8s/kustomize/overlays/prod/ --enable-alpha-plugins

# Delete all resources
kubectl delete -k k8s/kustomize/overlays/prod/
```

## Environment Configuration

### For Helm
Create custom `values.yaml` files for each environment:
```yaml
# values-prod.yaml
flask-backend:
  replicaCount: 3
  resources:
    limits:
      memory: "512Mi"
      cpu: "500m"
go-backend:
  replicaCount: 2
  resources:
    limits:
      memory: "256Mi"
      cpu: "250m"
webui:
  replicaCount: 2
  resources:
    limits:
      memory: "256Mi"
      cpu: "250m"
```

### For Kustomize
Edit `k8s/kustomize/overlays/prod/kustomization.yaml` to customize resources, replicas, and environment variables for each overlay.

## Required Secrets

No secret values are committed — not in manifests, kustomize overlays, chart defaults or values files. Deployments reference Secrets **by name only** (no `optional: true`); a missing Secret keeps pods in `CreateContainerConfigError`. The api-manager also refuses to start if `SECRET_KEY`, `SECURITY_PASSWORD_SALT`, `DB_PASS` (non-sqlite) or a configured `REDIS_URL` password is unset, empty, shorter than 16 chars (key/salt) or a known default (`changeme*`, `prodpass*`, `devpass*`, `secret`, `password`, `gough`, ...).

| Deploy path | Secret name | Required keys |
|---|---|---|
| Helm `api-manager` | `api-manager-secret` | `secret-key`, `password-salt`, `db-user`, `db-pass`, `license-key`, `redis-url` (`redis://:<password>@host:6379/0`) |
| Helm `api-manager` | `api-manager-oidc-keystore` | `oidc_keys.json` (see chart README) |
| Helm `worker-ipxe` | `worker-ipxe-secret` | `worker-api-key`, `storage-access-key`, `storage-secret-key` |
| `infrastructure/k8s` (`make k8s-deploy`) | `postgres-secret`, `api-manager-secret`, `worker-ipxe-secret` | `POSTGRES_PASSWORD`; `DB_PASS`, `SECRET_KEY`, `SECURITY_PASSWORD_SALT`, `JWT_SECRET_KEY`, `WORKER_API_KEY`; `WORKER_API_KEY` |

Preferred source: External Secrets Operator (Vault-backed `ClusterSecretStore`) or Sealed Secrets. For a pre-created Secret (values read from env, never typed on the command line):

```bash
kubectl --context <ctx> -n gough create secret generic api-manager-secret \
  --from-literal=secret-key="$(openssl rand -base64 48)" \
  --from-literal=password-salt="$(openssl rand -base64 48)" \
  --from-literal=db-user="<db-user>" \
  --from-literal=db-pass="$DB_PASS" \
  --from-literal=license-key="$LICENSE_KEY" \
  --from-literal=redis-url="$REDIS_URL"
```

TLS: Gateway/Ingress reference an existing certificate Secret by name (e.g. the wildcard `penguintech-wildcard-tls`), issued by cert-manager — never a committed key. Guard: `python3 tests/k8s/test_no_committed_secrets.py` fails on any committed Secret data or secret-like kustomize literal.

## Common Operations

**Scale a deployment:**
```bash
kubectl scale deployment flask-backend --replicas=5 -n production
```

**View logs:**
```bash
kubectl logs deployment/flask-backend -n production --follow
```

**Access pod shell:**
```bash
kubectl exec -it pod/flask-backend-xxx /bin/bash -n production
```

**Port forward:**
```bash
kubectl port-forward service/flask-backend 5000:5000 -n production
```

**Check resource usage:**
```bash
kubectl top nodes
kubectl top pods -n production
```

## Documentation

For more information:
- **Helm Charts**: See README in each `k8s/helm/*/` directory
- **Raw Manifests**: See README in each `k8s/manifests/*/` directory
- **Kustomize**: See `k8s/kustomize/README.md`
- **Full Deployment Guide**: See [docs/deployment/](../deployment/)

## Support

For troubleshooting and advanced configurations, refer to the complete deployment documentation in the `docs/` folder.
