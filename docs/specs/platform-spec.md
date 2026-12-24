# Gough Platform Specification (M1)

**Status:** M1 (Minimum Viable Product)  
**Version:** 1.1.0  
**Last Updated:** 2026-05-09

This is the canonical specification for Gough. For operational guidance, see user guides and runbooks in `/docs/user-guide/` and `/docs/runbooks/`.

---

## Overview

Gough is a bare-metal provisioning platform for Kubernetes clusters running on LXD. It provides:

- **Phase-1 (Discovery):** PXE-boot hardware inventory, SMART checks, BMC validation
- **Phase-2 (Deployment):** Cloud-init networking, LXD cluster join
- **Phase-3 (Orchestration):** Biome deployment (k8s control plane with ArgoCD GitOps engine, workers, storage agents)
- **Management Plane:** Vault (PKI), SPIRE (identity), PostgreSQL (OLTP), Prometheus (metrics), Audit chain (compliance)
- **Operator Interface:** WebUI + CLI (`gough` command)

---

## Seven Personas & Acceptance Tests

See `/docs/specs/platform-spec.md` sections "Personas" (full text in plan file) for detailed day-in-the-life scenarios.

**For M1, acceptance criteria per persona:**

1. **Infra Operator (Mara):** Can rack 4-node expansion, discover hardware, plan disks, deploy biomes in <45 min
2. **SRE (Devon):** Can review capacity forecast, adjust migration policy, run DR drill with <30 min RTO
3. **Platform Dev (Aki):** Can author new biomes, publish with signatures, test in staging CI
4. **Tenant Consumer (Priya):** Can view cluster health, request storage quota, see audit logs for her namespace (M3)
5. **Sales Engineer:** Can provision single-primary lab cluster in <1 hour for demo
6. **Compliance Officer:** Can audit trail verify, export compliance reports, monitor offsite mirror
7. **Enterprise Support:** Can diagnose node failures via CLI, recommend recovery steps

---

## M1 Feature Set

### Phase-1 (Discovery)
- [x] PXE boot via iPXE
- [x] Hardware inventory (CPU, RAM, disks, NICs, TPM, SMART)
- [x] SMART health pre-flight
- [x] BMC certificate validation + warning on mismatch
- [x] Auto-tagging by hardware attributes (e.g., `gpu:nvidia`, `cpu:vendor:intel`)

### Phase-2 (Deployment)
- [x] Cloud-init based provisioning
- [x] Network configuration (3-baseline support: Native, Hybrid, Full-Virtual)
- [x] LXD cluster join (with token escrow in Vault)
- [x] Joiner secret encryption/decryption

### Phase-3 (Orchestration)
- [x] Kubernetes control plane bootstrap (k8s-primary biome)
- [x] Kubernetes worker join (k8s-worker biome)
- [x] ArgoCD GitOps engine integration (deployed via k8s-primary biome for declarative cluster addons and workloads)
- [x] ArgoCD-inspired declarative hypervisor engine for LXD system containers and KVM virtual machines
- [x] Gough-hosted post-deploy scripts repository for lifecycle automation (extending beyond cloud-init limits)
- [x] Built-in biome catalog (k8s-primary, k8s-worker, nest-agent, longhorn-agent)
- [x] Custom biome authoring support

### Security & Identity
- [x] Vault PKI (CA, intermediate, leaf certs)
- [x] SPIRE SVID issuance + mTLS between services
- [x] Auto-baked SSSD and SSH-CA authorized users/principals for Linux containers
- [x] JWT OIDC auth for CLI + API
- [x] Joiner secret generation + rotation
- [x] Bootstrap token one-time use enforcement

### Operations
- [x] Audit chain (append-only, offsite mirror)
- [x] Prometheus metrics + Grafana dashboards
- [x] NATS event streaming for cluster state changes
- [x] License enforcement (WaddleAI integration)
- [x] Health checks (liveness + readiness)

### Management
- [x] API Manager (Quart REST + gRPC endpoints)
- [x] WebUI (Machines, Biomes, Deployments, Storage tabs)
- [x] CLI (`gough` command: node, biome, cluster, audit, etc.)
- [x] RBAC (operator, maintainer, viewer roles)

### M1.1 additions (Phase 6)
- [x] HA control-plane frontend (kube-vip default + external LB mode)
- [x] Control-plane node replacement endpoint (`replace_primary`)
- [x] Quorum recovery break-glass endpoint (`force_recover_quorum`)
- [x] Control-plane frontend mode switching (`switch_frontend`)
- [x] iPXE CA rotation endpoint (`rotate_ipxe_ca`)
- [x] Full cluster/migration/biome-upgrade orchestration (no stubs)
- [x] Real Prometheus integration + capacity forecasting
- [x] X.509 chain validation + SPIRE SVID verification
- [x] Integration health probes (WaddleAI, Waddlebot)
- [x] iPXE Phase-2 deploy script rendering
- [x] LUKS sealing tiers (TPM2, TPM2+PIN, network-bound)
- [x] ArgoCD GitOps engine bootstrap in k8s-primary biome (namespace `argocd`, declarative ApplicationSets)

### Limitations (M2+)
- [ ] Live Biome migration (WaddleAI capacity forecast available; manual trigger only)
- [ ] Multi-tenant (single operator-scoped cluster in M1)
- [ ] BGP-mode anycast control-plane frontend (M3+; returns 501 Not Implemented)
- [ ] Custom biomes distribution (git repos only; registry forthcoming in M2)
- [ ] Advanced networking (no Cilium Gateway API HTTPRoute; Ingress only)

---

## Kubernetes Biomes & GitOps Architecture (ArgoCD)

Gough deploys Kubernetes clusters using LXD-hosted workload templates called **Biomes**. Within the Kubernetes biome family (`k8s-primary` and `k8s-worker`), **ArgoCD** operates as the built-in GitOps continuous delivery engine.

### Role & Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Gough Orchestration Plane                            │
│  API Manager / Provisioner ──► Emits Cloud-Init ──► LXD Container Host │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│                   Kubernetes Biome Architecture                        │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ k8s-primary Biome (Control Plane)                                │  │
│  │  ├── 1. etcd Consensus & kube-apiserver                          │  │
│  │  ├── 2. Control Plane Frontend (kube-vip VIP / external LB)      │  │
│  │  ├── 3. Cilium CNI (eBPF datapath & network policies)            │  │
│  │  ├── 4. ArgoCD GitOps Engine (namespace: argocd)                 │  │
│  │  │     ├── ApplicationSet Controller (repo monitors)             │  │
│  │  │     ├── Root Application (cluster bootstrap & core addons)    │  │
│  │  │     └── ArgoCD Server (Quart/OIDC SSO authenticated)          │  │
│  │  └── 5. Joiner Secrets Escrow (in Vault for worker nodes)        │  │
│  └──────────────────────────────────────────────────────────────────┘  │
│                                    │                                   │
│                        Joins via VIP & Joiner Secret                   │
│                                    ▼                                   │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │ k8s-worker Biome(s) (Data Plane)                                 │  │
│  │  ├── kubelet & container runtime join cluster                    │  │
│  │  ├── Cilium node-agent initializes eBPF datapath                 │  │
│  │  └── ArgoCD targets newly ready worker nodes for workload sync   │  │
│  └──────────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────────┘
```

### Biome Responsibilities

| Biome | Kind | Role | ArgoCD Integration |
|---|---|---|---|
| `k8s-primary` | Infrastructure | Control plane bootstrap & cluster master | Installs ArgoCD (namespace `argocd`) after CNI readiness; registers root Application targeting platform Git repository; reconciles cluster-level operators (CSI, ingress, cert-manager). |
| `k8s-worker` | Infrastructure | Worker compute & container execution | Joins cluster via VIP; reports node capacity to apiserver; ArgoCD schedules application workloads, storage daemons, and tenant biomes onto worker nodes. |

### GitOps Lifecycle & Security Controls

1. **Declarative Synchronization:**
   - Desired cluster state is specified in version-controlled Git repositories.
   - ArgoCD monitors repository revisions and continuously compares desired state against live cluster state.
   - Automated drift detection triggers reconciliation or alerts operators according to sync policies.

2. **Supply Chain & Verification:**
   - All manifests, Helm charts, and custom biome workload images synchronized by ArgoCD must pass cosign signature verification against Gough's trusted public keys.
   - Unsigned or unverified manifests fail synchronization and emit audit alerts.

3. **Authentication & Multi-Tenancy:**
   - ArgoCD Server delegates authentication to Gough's JWT OIDC auth pipeline (Vault PKI / OIDC provider).
   - Gough RBAC scopes (`operator`, `maintainer`, `viewer`) map directly to ArgoCD role bindings.
   - Workload namespaces are isolated via Cilium NetworkPolicies (default deny inter-namespace).
4. **Telemetry & Event Integration:**
   - ArgoCD application health (`Healthy`, `Progressing`, `Degraded`) and sync phases (`Synced`, `OutOfSync`) emit Prometheus metrics.
   - Sync events and state transitions are streamed to NATS on `gough.deployments.*` and recorded in the append-only audit chain.

---

## Biome Specification & Engine (LXD Containers & KVM VMs)

Gough's Biome Engine operates as the **GitOps control plane for bare-metal hypervisors**, drawing direct architectural inspiration from **ArgoCD**, but designed to orchestrate **LXD Linux Containers (system containers)** and **LXD QEMU/KVM Virtual Machines** rather than Kubernetes pods.

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│                   Gough Hypervisor Control Plane (ArgoCD Model)                  │
│  Git / Catalog Manifest ──► Continuous Reconciliation Loop ──► Bare-Metal Nodes  │
│  (biome.yaml)               - Drift Detection (lxc config)     - LXC Containers  │
│                             - Self-Healing & Rolling Upgrades  - KVM VMs         │
└────────────────────────────────────────┬─────────────────────────────────────────┘
                                         │
        ┌────────────────────────────────┼────────────────────────────────┐
        ▼                                ▼                                ▼
┌───────────────────────┐ ┌──────────────────────────────┐ ┌──────────────────────┐
│  Target & Hypervisor  │ │  Identity & Access Bakes     │ │  Gough-Hosted Hooks  │
│  - LXC vs QEMU KVM    │ │  (Linux Containers)          │ │  (Post-Deploy Exec)  │
│  - CPU Pinning / NUMA │ │  - Auto SSSD (Host Socket)   │ │  - Gough Script Repo │
│  - Hugepages & Swap   │ │  - SSH-CA Trust Drop-in      │ │  - Cosign / SHA-256  │
│  - Raw Block / NVMe   │ │  - Role Principal Mapping    │ │  - Streaming Logs    │
└───────────────────────┘ └──────────────────────────────┘ └──────────────────────┘
```

### 1. The Declarative Biome Manifest (`biome.yaml`)

```yaml
apiVersion: gough.penguintech.io/v1alpha1
kind: Biome
metadata:
  name: storage-gateway
  version: 1.2.0
  display_name: NVMe-oF Storage Gateway
  biome_kind: infrastructure # infrastructure | application | monitoring | storage | k8s
  phase: post_deploy        # phase1_helper | phase2_initial | post_deploy | always

spec:
  target:
    workload_type: lxc      # lxc (LXD Linux container) | vm (LXD QEMU KVM virtual machine)
    lock_to_host: true      # Pin to specific physical node (disable migration)
    upgrade_strategy: rolling # rolling | recreate | canary | blue-green

  # OS and kernel profile
  os:
    distro: ubuntu          # ubuntu | debian | rocky | alpine
    release: "24.04"
    architecture: amd64     # amd64 | arm64
    kernel: null            # Specific kernel package/flavor for VMs
    boot_mode: container    # container | uefi | uefi_secureboot | direct_kernel

  # Low-level near-hardware hypervisor declarations
  hypervisor:
    cpu:
      cores: 8
      sockets: 1
      threads_per_core: 2
      cpuset: "0-7,16-23"   # Dedicated CPU core pinning
      numa_nodes: [0]       # NUMA node affinity binding
      priority: 10          # Scheduler weight (1-10)
    memory:
      limit: "32GiB"
      hugepages: "1GB"      # 2MB | 1GB hugepages reservation
      ballooning: false     # Prevent memory overcommit ballooning
      swap: "0B"            # Disable swap for latency-critical workloads
    storage:
      rootfs_pool: zfs-nvme
      rootfs_size: "50GiB"
      volumes:
        - pool: default
          path: /var/log/gough
          size: "20GiB"
      raw_disks:            # Direct block device / dark drive passthrough
        - source: "/dev/disk/by-id/nvme-Samsung_SSD_990_PRO_4TB_S73WNJ0X123456"
          path: /dev/nvme0n1
          io_bus: virtio-scsi
          cache: none
    devices:
      nested_virtualization: true # security.nesting for nested container engines
      gpu_passthrough: "0000:41:00.0" # PCIe address or NVIDIA MIG UUID
      pcie_passthrough:
        - "0000:03:00.0"    # Dedicated host PCIe controller
      sr_iov_nics:
        - interface: enp3s0f0v1
          vlan: 100
          mac: "52:54:00:12:34:56"

  # Identity & Access auto-baking (Specifically for Linux containers)
  identity:
    auto_inject:
      sssd: true            # Auto-configure enterprise directory SSSD
      ssh_ca: true          # Auto-inject Gough SSH-CA public key + sshd drop-in
    ssh_ca:
      trusted_ca_keys_path: /etc/ssh/trusted-user-ca-keys.pem
      auto_fetch_hub_ca: true
      authorized_principals_file: /etc/ssh/auth_principals/%u
      trusted_principals:
        root: ["gough-admin", "gough-operator"]
        ubuntu: ["gough-admin", "gough-operator", "gough-maintainer"]
    sssd:
      mode: host_socket_proxy # host_socket_proxy (mount host sssd pipes) | container_daemon
      domain: penguintech.local

  # ArgoCD-inspired lifecycle hooks pulling from Gough-hosted scripts library
  lifecycle:
    pre_deploy:
      - name: verify-host-hugepages
        source: "gough://scripts/hypervisor/check-hugepages.sh"
        executor: host_lxd  # Executed on host hypervisor prior to instance launch
        timeout_seconds: 60
        on_failure: halt
    post_deploy:
      - name: init-storage-subsystems
        source: "gough://scripts/storage/configure-spdk.sh"
        checksum: "sha256:d8b2e16d4c18f3a38096f9a3e5c94d0c15926715f3a0937c89f5a1bb43b839ef"
        cosign_signature: "gough://signatures/storage/configure-spdk.sig"
        executor: guest     # Executed inside container/VM
        run_as: root
        timeout_seconds: 600
        on_failure: retry
        max_retries: 3
        env:
          TARGET_NQN: "nqn.2026-10.io.penguintech:storage-gateway"
        secret_env:
          STORAGE_AUTH_KEY: "vault://secret/storage/spdk-key"
    on_failure:
      - name: capture-diagnostics
        source: "gough://scripts/diagnostics/dump-core.sh"
        executor: host_lxd

  # Declarative reconciliation & drift detection (ArgoCD model)
  sync_policy:
    automated:
      self_heal: true       # Automatically revert out-of-band LXD config drift
      prune: false          # Remove unmanaged devices/mounts
    reconciliation_interval_seconds: 60
    sync_options:
      - ValidateHardwareBeforeSync=true
      - FailOnHardwareDegraded=true

  # Hardware capability selectors
  requires_hardware_tags:
    - "tpm:2.0"
    - "mem:total-gb:64"
    - "storage:nvme:count>=2"

  readiness_probe:
    httpGet:
      path: /healthz
      port: 8080
      scheme: HTTP
    timeoutSeconds: 5
    periodSeconds: 2
    failureThreshold: 30
    successThreshold: 1
```

---

### 2. Gough-Hosted Post-Deploy Scripts

#### Why Cloud-Init Alone Is Not Enough
Cloud-init was engineered for initial cloud instance bootstrapping, but exhibits severe limitations in bare-metal hypervisor orchestration:
- **Size & Content Caps:** User-data is frequently constrained to 64KB, requiring cumbersome base64 compression.
- **Opaque Failure Modes:** Failures deep within multi-stage package installs fail silently or get buried in `/var/log/cloud-init-output.log` without streaming signals back to the control plane.
- **No Native Retries or Rollbacks:** A single transient network glitch in a `runcmd` halts bootstrap with no idempotent retry mechanism.
- **Multi-Node Synchronization:** Cannot easily coordinate cluster dependencies, wait for peer nodes, or inject short-lived cryptographic tokens (Vault joiner tokens) after network interface convergence.

#### Gough-Hosted Script Architecture
Gough hosts a centralized, version-controlled scripts repository served via the API Manager (`GET /api/v1/scripts/{path}`) or hypervisor asset directory (`/var/lib/gough/scripts/`).

1. **Script Sourcing & Addressing:**
   - Manifests declare scripts via `gough://scripts/{path}` URIs or HTTP endpoints.
   - Scripts are organized hierarchically: `k8s/`, `storage/`, `networking/`, `identity/`, `diagnostics/`, `common/`.
2. **Cryptographic Integrity & Supply Chain:**
   - Each script hook specifies a required `checksum: "sha256:..."` and optional `cosign_signature`.
   - Gough verifies signatures against trusted release keys before dispatching the script to the target node.
3. **Execution Contexts:**
   - **`guest`:** Gough pushes the script into `/var/lib/gough/hooks/` inside the container using `lxc file push` and executes via `lxc exec <instance> -- /path/to/script` under the specified `run_as` user. For VMs, the Gough guest agent or bootstrap unit executes the payload.
   - **`host_lxd`:** Executed on the bare-metal hypervisor host against the instance or host namespace (e.g. reserving hugepages, binding VFIO PCIe devices).
4. **Real-Time Telemetry & NATS Streaming:**
   - Script `stdout` and `stderr` are streamed line-by-line over NATS on `gough.deployments.<id>.hook_output` and recorded in the append-only audit log, enabling live sync visibility in the Gough WebUI and CLI.

---

### 3. Auto-Baking Identity & Access (SSSD + SSH-CA for Linux Containers)

For Linux containers (`workload_type: lxc`), Gough eliminates manual user provisioning and static SSH keys by **auto-baking enterprise directory services and cryptographic SSH-CA trust** directly into the container lifecycle.

#### SSH-CA Trust Drop-in
1. **CA Public Key Delivery:**
   - The Gough API Manager operates an integrated SSH-CA service (`/api/v1/ssh-ca`).
   - Gough auto-injects the cluster SSH-CA public key into `/etc/ssh/trusted-user-ca-keys.pem` inside every Linux container (or mounts it read-only from `/var/lib/gough/ssh-ca/ca.pub` via LXD profile disk device).
2. **SSHD Configuration Drop-in:**
   - Gough auto-generates `/etc/ssh/sshd_config.d/60-gough-ssh-ca.conf`:
     ```sshd_config
     TrustedUserCAKeys /etc/ssh/trusted-user-ca-keys.pem
     AuthorizedPrincipalsFile /etc/ssh/auth_principals/%u
     PubkeyAuthentication yes
     PasswordAuthentication no
     KbdInteractiveAuthentication no
     ```
3. **Role-Based Principal Authorization:**
   - Gough maps cluster RBAC roles (`admin`, `operator`, `maintainer`) to container system users:
     - `/etc/ssh/auth_principals/root` contains: `gough-admin`, `gough-operator`
     - `/etc/ssh/auth_principals/ubuntu` contains: `gough-admin`, `gough-operator`, `gough-maintainer`
   - Operators obtain short-lived, signed SSH certificates via `gough ssh certificate sign` or the WebUI. Container sshd accepts logins instantly based on cryptographic certificate validity—**no authorized_keys maintenance required**.

#### SSSD (System Security Services Daemon) Integration
- **Host Socket Proxy Mode (`mode: host_socket_proxy` - Default):**
  - Because LXD system containers share the host kernel, Gough mounts the hypervisor's active SSSD UNIX domain sockets (`/var/lib/sss/pipes`) into the container via an LXD profile disk device.
  - Gough configures `/etc/nsswitch.conf` (`passwd: files sss`, `group: files sss`) and PAM (`pam_sss.so`).
  - **Zero Guest Footprint:** The container gains instant enterprise LDAP/AD directory lookup and group resolution without running a local daemon or exposing directory service credentials inside the container.
- **Container Daemon Mode (`mode: container_daemon`):**
  - For network-isolated containers, Gough auto-templates `/etc/sssd/sssd.conf` (permissions `0600`) pointing to the enterprise identity provider, enabling local PAM authentication, group membership evaluation, and Kerberos/LDAP credential caching.

---

### 4. ArgoCD-Inspired Reconciliation & Drift Detection

The Biome Engine continuously enforces desired hypervisor state:
- **Continuous Comparison:** Every 60s (configurable), the local Gough agent compares the live instance state (`lxc config show <name> -e`, `lxc info <name>`) against the compiled `biome.yaml`.
- **Drift Detection:** Emits Prometheus metric `gough.biomes.drift_detected` if unmanaged block devices, altered CPU limits, or disabled security settings are discovered.
- **Self-Healing:** If `sync_policy.automated.self_heal: true`, the engine automatically updates the LXD profile and reapplies the declarative parameters without restarting the container if the resource permits dynamic reallocation.

---

## Data Model (PostgreSQL)

```sql
-- Core inventory
CREATE TABLE cloud_machines (
  id TEXT PRIMARY KEY,                          -- node-1, node-2, ...
  state TEXT,                                   -- new, discovering, probed, provisioning, ready
  phase INT,                                    -- 0 (initial), 1, 2, 3
  cpu_count INT, memory_mb INT, disk_total_gb BIGINT,
  bmc_ip TEXT, bmc_cert_thumbprint TEXT,
  nic_macs TEXT[], nic_mtu INT,
  smart_status TEXT,                            -- passed, warning, failed
  hardware_tags JSONB,                          -- {gpu: "none", cpu: {vendor: "intel"}, ...}
  created_at TIMESTAMP, updated_at TIMESTAMP
);

-- Biomes (workload templates)
CREATE TABLE biomes (
  id TEXT PRIMARY KEY,                          -- k8s-primary, vault-leader, ...
  name TEXT, version TEXT,
  biome_kind TEXT,                                -- infrastructure, application
  phase TEXT,                                   -- post_deploy, always_on, ...
  lock_to_host BOOLEAN,                         -- if true, no live migration
  requires_hardware_tags JSONB,                 -- {tpm: "2.0", ...}
  emits_joiner_secrets BOOLEAN,
  image_ref TEXT, image_digest TEXT,
  signature_verified BOOLEAN,
  published_at TIMESTAMP
);

-- Deployments (Biome → Node assignments)
CREATE TABLE deployments (
  id TEXT PRIMARY KEY,
  biome_id TEXT REFERENCES biomes(id),
  node_id TEXT REFERENCES cloud_machines(id),
  phase INT,                                    -- 1, 2, 3
  status TEXT,                                  -- pending, running, completed, failed
  logs_url TEXT,
  created_at TIMESTAMP, updated_at TIMESTAMP
);

-- LXD cluster membership
CREATE TABLE lxd_cluster_members (
  id TEXT PRIMARY KEY,
  node_id TEXT REFERENCES cloud_machines(id),
  cluster_id TEXT,
  join_token TEXT,                              -- one-time use, expires in 1h
  joined_at TIMESTAMP
);

-- Joiner secrets (encrypted bootstrap secrets for new nodes)
CREATE TABLE joiner_secrets (
  id TEXT PRIMARY KEY,
  node_id TEXT REFERENCES cloud_machines(id),
  rotation_class TEXT,                          -- joiner, intermediate-ca, ...
  encrypted_secret BYTEA,
  key_version INT,
  created_at TIMESTAMP, expires_at TIMESTAMP
);

-- Vault bootstrap tokens
CREATE TABLE vault_bootstrap_tokens (
  id TEXT PRIMARY KEY,
  node_id TEXT REFERENCES cloud_machines(id),
  token TEXT,                                   -- one-time use
  used BOOLEAN, used_at TIMESTAMP,
  created_at TIMESTAMP, expires_at TIMESTAMP
);

-- Audit log (immutable, append-only)
CREATE TABLE audit_log (
  id BIGINT PRIMARY KEY,
  entry_hash TEXT,
  prev_hash TEXT,                               -- chain integrity
  timestamp TIMESTAMP,
  actor TEXT,                                   -- user or service
  action TEXT,                                  -- node_provision, egg_deploy, ...
  resource_type TEXT, resource_id TEXT,
  details JSONB,
  severity TEXT,                                -- info, warning, critical
  created_at TIMESTAMP
);

CREATE TABLE alert_rules (
  id TEXT PRIMARY KEY,
  name TEXT,                                    -- gough.audit.chain_integrity_failure
  severity TEXT,                                -- critical, warning, info
  threshold NUMERIC,
  duration_seconds INT,
  action TEXT                                   -- alert, escalate, page
);
```

---

## API Design

**gRPC (internal, service-to-service):**
- Port 50051
- Methods: Provision, GetStatus, DeployEgg, MigrateEgg, etc.
- mTLS (SPIRE SVID enforced)

**REST (external, client-facing):**
- Port 8080 (Quart)
- OpenAPI 3.1 spec at `/api/v1/openapi.yaml`
- JWT auth (OIDC `sub`, `aud`, `iss` claims)
- Versioning: `/api/v{major}/endpoint`
- Response format: `{ status, data, meta: { version, timestamp } }`

---

## Metrics (Prometheus)

**Alerts emitted (referenced in `/docs/runbooks/`):**

- `gough.audit.chain_integrity_failure` (CRITICAL)
- `gough.vault.bootstrap_window_expired` (CRITICAL)
- `gough.spiffe.svid_rotation_grace_exceeded` (CRITICAL)
- `gough.joiner_secrets.decryption_failure` (CRITICAL)
- `gough.bmc.certificate_mismatch_detected` (WARNING)
- `gough.biomes.signature_verification_failed` (CRITICAL prod / WARNING staging)
- `gough.cluster.quorum_loss` (CRITICAL)
- `gough.audit.offsite_mirror_lag` (WARNING)
- `gough.security.otp_replay_detected` (WARNING)
- `gough.discovery.agent_tunnel_drop` (WARNING)
- `gough.argocd.sync_failed` (WARNING)
- `gough.argocd.app_degraded` (CRITICAL)
- `gough.biomes.hook_failed` (WARNING / CRITICAL)
- `gough.biomes.drift_detected` (WARNING)
- (... and 15 more; see `/docs/runbooks/` directory)

---

## Deployment Architecture

- **Primary:** Kubernetes namespace `gough`
- **HA:** 3-5 control plane nodes (etcd consensus)
- **GitOps Engine:** ArgoCD (namespace `argocd`, deployed via `k8s-primary` biome for continuous delivery of cluster addons, platform agents, and workloads)
- **Storage:** Longhorn or Ceph (or Nest distributed storage)
- **Networking:** 3-baseline support (Native, Hybrid, Full-Virtual)
- **Backup:** Daily snapshots to offsite mirror (RPO 5 min, RTO 30 min target)

---

## Security

- **AuthN:** JWT OIDC (Vault-issued or external provider)
- **AuthZ:** RBAC (operator, maintainer, viewer roles; team-scoped in M3)
- **Transport:** TLS 1.2+ (SPIRE mTLS between services)
- **Secrets:** Vault (PKI, joiner secrets, bootstrap tokens)
- **Audit:** Append-only chain with offsite mirror + NATS event stream
- **Supply Chain:** cosign signatures on all biomes; SBOM generated
- **License:** Domain-based enforcement for enterprise features

---

## See Also

- `/docs/user-guide/day-one.md` — First 30 minutes
- `/docs/user-guide/day-two.md` — Weekly/monthly operations
- `/docs/runbooks/` — 28 failure-mode runbooks (CRITICAL, WARNING, INFO)
- `/docs/architecture/overview.md` — System architecture
