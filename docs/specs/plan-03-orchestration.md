# Plan 3 — Orchestration (Phase 3)

## Goal
Deploy biomes (workload templates) onto provisioned nodes. Built-in catalog (k8s-primary, k8s-worker, nest-agent, longhorn-agent) can be deployed immediately; custom biomes authoring is supported with cosign signature verification. Kubernetes biomes integrate ArgoCD as the built-in GitOps continuous delivery engine for cluster addons and workloads. Aki can author and sign a new biome in <30 minutes; Mara can deploy k8s primary + 3 workers in <20 minutes with ArgoCD automatically managing cluster configuration.

## Scope
- [x] Kubernetes control plane bootstrap (k8s-primary biome)
- [x] Kubernetes worker join (k8s-worker biome)
- [x] ArgoCD GitOps engine integration as part of k8s biomes (declarative cluster addons and platform workload delivery)
- [x] ArgoCD-inspired declarative hypervisor engine for LXD Linux containers and QEMU KVM virtual machines
- [x] Gough-hosted script service (`/api/v1/scripts/{path}`) for pre/post-deploy lifecycle hooks
- [x] Auto-baked SSSD and SSH-CA authorized users/principals for Linux containers
- [x] Built-in biome catalog (4 biomes: k8s-primary, k8s-worker, nest-agent, longhorn-agent)
- [x] Custom biome authoring and publishing (git repos; registry in M2)
- [x] cosign signature verification on biome image references and lifecycle scripts

Out of scope (M2+): Biome migration (WaddleAI integration available for capacity forecast; manual trigger only), persistent biome registry, SBOM attestation enforcement.

## Data Model
```sql
CREATE TABLE biomes (
  id TEXT PRIMARY KEY,
  name TEXT, version TEXT,
  biome_kind TEXT,
  phase TEXT,
  lock_to_host BOOLEAN,
  requires_hardware_tags JSONB,
  emits_joiner_secrets BOOLEAN,
  image_ref TEXT, image_digest TEXT,
  signature_verified BOOLEAN,
  published_at TIMESTAMP
);
CREATE INDEX idx_eggs_kind_phase ON biomes(biome_kind, phase);
CREATE INDEX idx_eggs_published ON biomes(published_at);

CREATE TABLE deployments (
  id TEXT PRIMARY KEY,
  biome_id TEXT REFERENCES biomes(id),
  node_id TEXT REFERENCES cloud_machines(id),
  phase INT,
  status TEXT,
  logs_url TEXT,
  created_at TIMESTAMP, updated_at TIMESTAMP
);
CREATE INDEX idx_deployments_status ON deployments(status);
CREATE INDEX idx_deployments_egg_node ON deployments(biome_id, node_id);
```

## API Surface
**gRPC:**
- `Orchestrator.DeployEgg(biome_id, node_id, config) → Deployment` — schedule biome on node
- `Orchestrator.GetEgg(biome_id) → Biome` — fetch biome metadata + signature status
- `Orchestrator.VerifySignature(biome_id, pubkey) → VerifyResult`

**REST:**
- `GET /api/v1/biomes` — list built-in + published custom biomes
- `GET /api/v1/biomes/{id}` — detail: version, phase, hardware requirements, signature status
- `POST /api/v1/biomes/{id}/deploy` — trigger deployment on node(s)
- `GET /api/v1/deployments` — list all deployments by status
- `GET /api/v1/deployments/{id}` — deployment detail: logs, phase progress
- `GET /api/v1/scripts/{path}` — fetch Gough-hosted post-deploy lifecycle script (SHA-256 verified)
- `POST /api/v1/scripts/validate` — validate script syntax and cryptographic signature

## Metrics & Alerts
- `gough.biomes.signature_verification_failed` (CRITICAL prod / WARNING staging) — biome image signature invalid or missing
- `gough.cluster.quorum_loss` (CRITICAL) — k8s control plane lost majority (during primary deployment)
- `gough.argocd.sync_failed` (WARNING) — GitOps sync error on cluster addons or workloads
- `gough.argocd.app_degraded` (CRITICAL) — ArgoCD managed application entered degraded health
- `gough.biomes.hook_failed` (WARNING / CRITICAL) — post-deploy lifecycle script failed execution
- `gough.biomes.drift_detected` (WARNING) — out-of-band LXD config or hardware drift detected

## Hypervisor Biome Engine & Lifecycle Execution (ArgoCD Model)

1. **Declarative Reconciler (Bare Metal & Hypervisors):**
   - Gough reconciles declared `biome.yaml` manifests against live LXD containers and KVM virtual machines.
   - Low-level near-hardware specs enforce CPU pinning (`cpuset`), NUMA binding, hugepages reservation (2MB/1GB), raw NVMe/block device passthrough, and GPU/SR-IOV devices.

2. **Gough-Hosted Post-Deploy Scripts:**
   - Overcomes cloud-init size (64KB) and observability limitations.
   - Scripts are pulled from Gough's hosted script library, checked against SHA-256 digests and cosign signatures.
   - Executed via `guest` (`lxc exec`) or `host_lxd` contexts; stdout/stderr streams in real time via NATS to WebUI and CLI.

3. **Auto-Baked Identity for Linux Containers:**
   - SSSD host-socket proxying (`/var/lib/sss/pipes` mounted via LXD profile disk device) gives instant enterprise directory lookup without running a guest daemon.
   - Gough SSH-CA public key auto-injected into `/etc/ssh/trusted-user-ca-keys.pem` and `/etc/ssh/sshd_config.d/60-gough-ssh-ca.conf` with RBAC principal mappings.

## Kubernetes Biomes & ArgoCD GitOps Flow

1. **k8s-primary (Bootstrap + GitOps):**
   - Provisions control plane container on LXD host.
   - Configures `kube-vip` frontend (or external LB) and Cilium CNI (eBPF datapath).
   - Installs ArgoCD into namespace `argocd` with pre-configured ApplicationSets.
   - Registers root Application targeting platform Git repository to reconcile core cluster addons (storage operators, ingress/gateway routes, telemetry).
   - Generates and escrows joiner secrets in Vault for worker nodes.

2. **k8s-worker (Node Join + Workload Scheduling):**
   - Fetches and decrypts joiner secret via Vault; executes `kubeadm join` against control-plane VIP.
   - Initializes node-level Cilium agent.
   - ArgoCD sync engine detects new worker capacity and schedules application biomes and daemonsets across ready nodes.

3. **GitOps Operational Model:**
   - Declarative configuration stored in Git repos; drift detected continuously.
   - Cosign signature verification enforced on manifests and container images prior to sync.
   - Application health and sync state reported via Prometheus metrics and NATS event stream.

## Acceptance Criteria
1. Mara deploys k8s-primary to node-1, k8s-worker to nodes 2-4; cluster is operational within 20 min
2. Aki authors custom biome (e.g., monitoring agent), signs with cosign, publishes to git repo
3. Operator verifies biome signature: `gough biome verify myegg:v1.0.0`; deployment blocked if signature invalid in production
4. Operator can view deployment progress: `gough deployment list`, `gough deployment logs <id>`
5. Mara verifies ArgoCD is operational post-bootstrap: `argocd app list` or Gough WebUI shows healthy sync for cluster addons upon `k8s-primary` completion

## Dependencies
Plan 2 (Deployment) must complete: all nodes must be LXD cluster members. Plan 4 (Security) provides cosign verification and SPIRE identity for biomes emitting joiner secrets. ArgoCD requires Cilium CNI healthy state before initializing.
