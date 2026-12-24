"""Pydantic v2 models for the Gough ``biome.yaml`` schema (Sprint 2).

Keep this module dependency-free besides Pydantic so it can be reused by
the gRPC plane and the OpenAPI export later.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

BiomeKind = Literal[
    "infrastructure",
    "k8s",
    "monitoring",
    "storage",
    "user_workload",
    "custom",
]

BiomePhase = Literal[
    "phase1_helper",
    "phase2_initial",
    "post_deploy",
    "always",
]

WorkloadType = Literal["lxc", "vm"]

UpgradeStrategy = Literal["rolling", "one-at-a-time", "canary", "blue-green"]


class OsSpec(BaseModel):
    """Operating system and kernel boot specifications."""

    model_config = ConfigDict(extra="allow")
    distro: str = "ubuntu"
    release: str = "24.04"
    architecture: Literal["amd64", "arm64", "any"] = "amd64"
    kernel: str | None = None
    boot_mode: Literal["uefi", "uefi_secureboot", "direct_kernel", "container"] = "container"


class CpuHypervisorSpec(BaseModel):
    """Near-hardware CPU topology, pinning, and NUMA affinity."""

    model_config = ConfigDict(extra="allow")
    cores: Annotated[int, Field(ge=1)] = 2
    sockets: int | None = None
    threads_per_core: int | None = None
    cpuset: str | None = None
    numa_nodes: list[int] | None = None
    priority: int | None = None


class MemoryHypervisorSpec(BaseModel):
    """Memory limits, hugepages, and swap constraints."""

    model_config = ConfigDict(extra="allow")
    limit: str = "4GiB"
    hugepages: Literal["2MB", "1GB"] | None = None
    ballooning: bool = False
    swap: str | None = "0B"


class RawDiskDevice(BaseModel):
    """Raw block device or NVMe passthrough."""

    model_config = ConfigDict(extra="allow")
    source: str
    path: str | None = None
    io_bus: Literal["virtio-scsi", "virtio-blk", "nvme"] = "virtio-scsi"
    cache: Literal["none", "directsync", "writethrough"] = "none"


class VolumeMount(BaseModel):
    """ZFS or storage pool volume mount."""

    model_config = ConfigDict(extra="allow")
    pool: str = "default"
    path: str
    size: str | None = None


class StorageHypervisorSpec(BaseModel):
    """Rootfs pool, persistent volume mounts, and raw disk passthrough."""

    model_config = ConfigDict(extra="allow")
    rootfs_pool: str = "default"
    rootfs_size: str | None = None
    volumes: list[VolumeMount] = Field(default_factory=list)
    raw_disks: list[RawDiskDevice] = Field(default_factory=list)


class DevicesHypervisorSpec(BaseModel):
    """PCIe, GPU, SR-IOV, and nested virtualization acceleration."""

    model_config = ConfigDict(extra="allow")
    gpu_passthrough: str | None = None
    pcie_passthrough: list[str] = Field(default_factory=list)
    sr_iov_nics: list[str] = Field(default_factory=list)
    nested_virtualization: bool = False


class HypervisorSpec(BaseModel):
    """Low-level near-hardware hypervisor declarations for LXD containers and KVM VMs."""

    model_config = ConfigDict(extra="allow")
    cpu: CpuHypervisorSpec | None = None
    memory: MemoryHypervisorSpec | None = None
    storage: StorageHypervisorSpec | None = None
    devices: DevicesHypervisorSpec | None = None


class SssdConfig(BaseModel):
    """SSSD enterprise identity configuration (NSS, PAM)."""

    model_config = ConfigDict(extra="allow")
    enabled: bool = True
    mode: Literal["host_socket_proxy", "container_daemon"] = "host_socket_proxy"
    domain: str | None = None
    ldap_uri: str | None = None


class SshCaConfig(BaseModel):
    """SSH Certificate Authority trust and principal configuration."""

    model_config = ConfigDict(extra="allow")
    enabled: bool = True
    trusted_ca_keys_path: str = "/etc/ssh/trusted-user-ca-keys.pem"
    auto_fetch_hub_ca: bool = True
    authorized_principals_file: str = "/etc/ssh/auth_principals/%u"
    default_principals: dict[str, list[str]] = Field(
        default_factory=lambda: {
            "root": ["gough-admin", "gough-operator"],
            "ubuntu": ["gough-admin", "gough-operator", "gough-maintainer"],
        }
    )


class ContainerIdentitySpec(BaseModel):
    """Auto-baked identity controls for Linux containers (SSSD + SSH-CA)."""

    model_config = ConfigDict(extra="allow")
    sssd: SssdConfig = Field(default_factory=SssdConfig)
    ssh_ca: SshCaConfig = Field(default_factory=SshCaConfig)


class ScriptHookSpec(BaseModel):
    """External script hook pulled from Gough-hosted scripts library or URL."""

    model_config = ConfigDict(extra="allow")
    name: str
    source: str
    checksum: str | None = None
    cosign_signature: str | None = None
    executor: Literal["guest", "host_lxd"] = "guest"
    run_as: str = "root"
    timeout_seconds: Annotated[int, Field(ge=1, le=3600)] = 300
    on_failure: Literal["halt", "retry", "ignore"] = "halt"
    max_retries: Annotated[int, Field(ge=0, le=10)] = 0
    env: dict[str, str] | None = None
    secret_env: dict[str, str] | None = None


class LifecycleSpec(BaseModel):
    """ArgoCD-inspired lifecycle hooks for external script execution."""

    model_config = ConfigDict(extra="allow")
    pre_deploy: list[ScriptHookSpec] = Field(default_factory=list)
    post_deploy: list[ScriptHookSpec] = Field(default_factory=list)
    on_failure: list[ScriptHookSpec] = Field(default_factory=list)


class SyncPolicySpec(BaseModel):
    """ArgoCD-inspired reconciliation, drift detection, and self-heal policy."""

    model_config = ConfigDict(extra="allow")
    automated: bool = True
    self_heal: bool = True
    prune: bool = False
    reconciliation_interval_seconds: Annotated[int, Field(ge=5, le=3600)] = 60


class StorageRequirements(BaseModel):
    model_config = ConfigDict(extra="allow")
    min_ram_mb: Annotated[int, Field(ge=0)] = 0
    min_disk_gb: Annotated[int, Field(ge=0)] = 0
    needs_gpu: bool = False
    needs_nested_virt: bool = False
    dark_drive_count: Annotated[int, Field(ge=0)] = 0


class HttpGetProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    port: Annotated[int, Field(ge=1, le=65535)]
    scheme: Literal["HTTP", "HTTPS"] = "HTTP"
    headers: dict[str, str] | None = None


class GrpcProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service: str
    port: Annotated[int, Field(ge=1, le=65535)]


class ExecProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: list[str] = Field(min_length=1)


class LxdExecProbe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instance: str
    command: list[str] = Field(min_length=1)


class ReadinessProbe(BaseModel):
    """Mutually exclusive among ``httpGet``, ``grpc``, ``exec``, ``lxdExec``.

    Defaults from spec: ``timeoutSeconds=5``, ``periodSeconds=2``,
    ``failureThreshold=30``, ``successThreshold=1``.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    http_get: HttpGetProbe | None = Field(default=None, alias="httpGet")
    grpc: GrpcProbe | None = None
    exec_: ExecProbe | None = Field(default=None, alias="exec")
    lxd_exec: LxdExecProbe | None = Field(default=None, alias="lxdExec")
    timeout_seconds: Annotated[int, Field(ge=1, le=600)] = Field(5, alias="timeoutSeconds")
    period_seconds: Annotated[int, Field(ge=1, le=600)] = Field(2, alias="periodSeconds")
    failure_threshold: Annotated[int, Field(ge=1, le=1000)] = Field(30, alias="failureThreshold")
    success_threshold: Annotated[int, Field(ge=1, le=100)] = Field(1, alias="successThreshold")

    @model_validator(mode="after")
    def _exactly_one_probe(self):
        kinds = [
            self.http_get,
            self.grpc,
            self.exec_,
            self.lxd_exec,
        ]
        if sum(1 for k in kinds if k is not None) != 1:
            raise ValueError(
                "readiness_probe must declare exactly one of httpGet, grpc, exec, lxdExec"
            )
        return self


class BiomeCreate(BaseModel):
    """Body for ``POST /api/v1/biomes`` — full ``biome.yaml`` (Sprint 2).

    Mirrors ``Biome Catalog → Common Authoring Conventions``. Fields not
    yet stored verbatim are accepted (``extra=allow``) so the row can
    capture forward-compatible authoring data without a migration.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    name: Annotated[str, Field(min_length=1, max_length=255)]
    display_name: Annotated[str, Field(min_length=1, max_length=255)]
    description: str | None = None
    biome_type: Literal["snap", "cloud_init", "lxd_container", "lxd_vm"]
    version: Annotated[str, Field(min_length=1, max_length=64)]

    # M1 extension columns
    biome_kind: BiomeKind = "custom"
    phase: BiomePhase = "post_deploy"
    workload_type: WorkloadType = "lxc"
    lock_to_host: bool = False
    auto_join_cluster: bool = False
    upgrade_strategy: UpgradeStrategy = "rolling"

    # Hardware tag declarations
    requires_hardware_tags: list[str] = Field(default_factory=list)
    prefers_hardware_tags: list[str] = Field(default_factory=list)
    forbids_hardware_tags: list[str] = Field(default_factory=list)

    # Target OS & Near-Hardware Hypervisor Spec (LXD Containers & KVM VMs)
    os: OsSpec | None = None
    hypervisor: HypervisorSpec | None = None

    # Linux Container Identity (SSSD + SSH-CA auto-baking)
    identity: ContainerIdentitySpec | None = None

    # Lifecycle Hooks & Gough-Hosted Post-Deploy Scripts
    lifecycle: LifecycleSpec | None = None

    # ArgoCD-style Sync & Reconciliation Policy
    sync_policy: SyncPolicySpec | None = None

    # Resource and joiner declarations
    storage_requirements: StorageRequirements | None = None
    readiness_probe: ReadinessProbe | None = None
    emits_joiner_secrets: bool = False
    joiner_emit_spec: dict[str, Any] | None = None
    consumes_joiner_secrets_from: list[str] | None = None
    joiner_consume_spec: dict[str, Any] | None = None
    snapshot_schedule: dict[str, Any] | None = None
    required_interfaces: list[dict[str, Any]] | None = None

    # Existing legacy columns (preserved; some authors still use them)
    category: str | None = None
    snap_name: str | None = None
    snap_channel: str | None = "stable"
    snap_classic: bool = False
    cloud_init_content: str | None = None
    lxd_image_alias: str | None = None
    lxd_image_url: str | None = None
    lxd_profiles: list[str] | None = None
    is_hypervisor_config: bool = False
    dependencies: list[int] | None = None
    min_ram_mb: Annotated[int, Field(ge=0)] = 0
    min_disk_gb: Annotated[int, Field(ge=0)] = 0
    required_architecture: Literal["amd64", "arm64", "any"] = "any"
    is_active: bool = True
    is_default: bool = False

    # Signing-related metadata (set by the sign endpoint, but accepted
    # here for already-signed authoring uploads).
    signing_key_id: str | None = None
    sbom_url: str | None = None
    registry_url: str | None = None


class BiomeSignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key_id: Annotated[str, Field(min_length=1, max_length=255)]
    reason: Annotated[str, Field(min_length=1, max_length=2048)]


class BiomeUpgradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_version: Annotated[str, Field(min_length=1, max_length=64)]
    approval_token: str | None = None
    # Either a named strategy ("auto"/"canary") or an explicit orchestration
    # config dict (e.g. {"batch_size": 2}) consumed by
    # ``_execute_upgrade_orchestration`` -- see app/api/biomes.py.
    rollout_plan: Literal["auto", "canary"] | dict[str, Any] = "auto"


class NodeBiomeAssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    biome_id: Annotated[int, Field(gt=0)]
    phase: BiomePhase = "post_deploy"
    depends_on_biome_instance_id: Annotated[int, Field(gt=0)] | None = None

    @model_validator(mode="before")
    @classmethod
    def _remap_egg_fields(cls, data: Any) -> Any:
        """Backward-compat: accept egg_* fields and remap to biome_* fields."""
        if isinstance(data, dict):
            data = dict(data)
            if "egg_id" in data and "biome_id" not in data:
                data["biome_id"] = data.pop("egg_id")
            if "depends_on_egg_instance_id" in data and "depends_on_biome_instance_id" not in data:
                data["depends_on_biome_instance_id"] = data.pop("depends_on_egg_instance_id")
        return data
