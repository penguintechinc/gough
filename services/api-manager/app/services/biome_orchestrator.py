"""Biome rendering, join-material ingestion, and LXD launch orchestration.

Bridges ``biomes/_lib/render.py`` (stdlib-only biome renderer) with the
``api-manager`` control plane so Gough can render, ingest hub-mode controller
join material, and dispatch LXD instances end-to-end without leaking secrets.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import logging
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_BIOME_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_ENDPOINT_RE = re.compile(r"^[a-z0-9.-]+:\d{1,5}$")
_JOIN_TOKEN_RE = re.compile(r"^[a-z0-9]{6}\.[a-z0-9]{16}$")
_CA_HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_CERT_KEY_RE = re.compile(r"^[0-9a-f]{64}$")
_HOSTNAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


class BiomeOrchestrationError(Exception):
    """Raised on invalid biome render, join-material, or LXD dispatch inputs."""


class JoinMaterialAuthError(BiomeOrchestrationError):
    """Raised when a controller join-material bearer token is missing, invalid, or replayed."""


@dataclass(frozen=True)
class RenderedBiomeBundle:
    """Rendered biome artifacts returned by ``render_biome_bundle``."""

    biome_name: str
    user_data: str
    network_config: str
    profile: dict[str, Any]
    instance: dict[str, Any]
    host_requirements: dict[str, Any]
    secrets_env: str | None = None

    def public_summary(self) -> dict[str, Any]:
        """Return an explicit non-secret summary DTO suitable for API responses."""
        artifact_keys = [
            "user-data",
            "network-config",
            "profile.json",
            "instance.json",
            "host-requirements.json",
        ]
        if self.secrets_env is not None:
            artifact_keys.append("secrets.env")
        return {
            "biome": self.biome_name,
            "profile_name": self.profile.get("name"),
            "image": self.profile.get("image"),
            "instance_limits": self.instance.get("config", {}),
            "root_disk": (self.instance.get("devices") or {}).get("root", {}),
            "host_requirements": self.host_requirements,
            "has_secrets_file": self.secrets_env is not None,
            "artifact_keys": artifact_keys,
        }


@dataclass(frozen=True)
class JoinMaterialRecord:
    """Validated join material reported by a k8s-controller biome."""

    cluster_id: str
    tenant_id: str
    biome: str
    hostname: str
    join_endpoint: str
    join_token: str
    ca_cert_hash: str
    cilium_version: str
    certificate_key: str | None = None
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def public_summary(self) -> dict[str, Any]:
        """Return an explicit non-secret DTO — never exposes join_token or certificate_key."""
        return {
            "status": "accepted",
            "cluster_id": self.cluster_id,
            "biome": self.biome,
            "hostname": self.hostname,
            "join_endpoint": self.join_endpoint,
            "ca_cert_hash": self.ca_cert_hash,
            "cilium_version": self.cilium_version,
            "has_certificate_key": self.certificate_key is not None,
            "received_at": self.received_at.isoformat(),
        }


@dataclass
class _BootstrapTokenSlot:
    token_hash: str
    cluster_id: str
    tenant_id: str
    expires_at: datetime
    consumed: bool = False


class JoinMaterialStore:
    """In-memory single-use bearer token registry and validated join-material store.

    Tokens are stored as SHA-256 digests and verified in constant time. Each
    bootstrap token is consumed on first successful report to prevent replay.
    """

    def __init__(self) -> None:
        self._tokens: dict[str, _BootstrapTokenSlot] = {}
        self._records: dict[str, JoinMaterialRecord] = {}

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue_report_token(
        self,
        *,
        cluster_id: str,
        tenant_id: str,
        ttl_seconds: int = 3600,
    ) -> str:
        """Mint a one-time report bootstrap token for a k8s-controller launch."""
        token = secrets.token_urlsafe(32)
        digest = self._digest(token)
        self._tokens[digest] = _BootstrapTokenSlot(
            token_hash=digest,
            cluster_id=cluster_id,
            tenant_id=tenant_id,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
        )
        return token

    def consume_report_token(self, bearer_token: str) -> tuple[str, str]:
        """Validate and consume a one-time bearer token, returning ``(cluster_id, tenant_id)``."""
        if not bearer_token or len(bearer_token) < 16:
            raise JoinMaterialAuthError("missing or malformed report bootstrap token")
        candidate = self._digest(bearer_token)
        matched_slot: _BootstrapTokenSlot | None = None
        for digest, slot in self._tokens.items():
            if hmac.compare_digest(digest, candidate):
                matched_slot = slot
                break
        if matched_slot is None:
            raise JoinMaterialAuthError("invalid report bootstrap token")
        if matched_slot.consumed:
            raise JoinMaterialAuthError("report bootstrap token already consumed")
        if datetime.now(UTC) >= matched_slot.expires_at:
            raise JoinMaterialAuthError("report bootstrap token expired")
        matched_slot.consumed = True
        return matched_slot.cluster_id, matched_slot.tenant_id

    def ingest(
        self,
        *,
        bearer_token: str,
        payload: dict[str, Any],
        persist_hook: Callable[[JoinMaterialRecord], None] | None = None,
    ) -> JoinMaterialRecord:
        """Authenticate, validate, and record controller join material."""
        cluster_id, tenant_id = self.consume_report_token(bearer_token)
        record = validate_join_material_payload(
            payload,
            cluster_id=cluster_id,
            tenant_id=tenant_id,
        )
        self._records[cluster_id] = record
        if persist_hook is not None:
            persist_hook(record)
        log.info(
            "biome.join_material.accepted",
            extra={
                "cluster_id": cluster_id,
                "biome": record.biome,
                "hostname": record.hostname,
                "join_endpoint": record.join_endpoint,
                "has_certificate_key": record.certificate_key is not None,
            },
        )
        return record

    def get_latest(self, cluster_id: str, *, tenant_id: str) -> JoinMaterialRecord | None:
        """Return the latest join-material record for ``cluster_id`` scoped to ``tenant_id``."""
        record = self._records.get(cluster_id)
        if record is None or record.tenant_id != tenant_id:
            return None
        return record


_DEFAULT_JOIN_STORE = JoinMaterialStore()


def get_join_material_store() -> JoinMaterialStore:
    """Return the process-level join-material store."""
    return _DEFAULT_JOIN_STORE


def validate_join_material_payload(
    payload: Any,
    *,
    cluster_id: str,
    tenant_id: str,
) -> JoinMaterialRecord:
    """Strictly validate the JSON body posted by ``k8s-controller`` ``report_to_hub``."""
    if not isinstance(payload, dict):
        raise BiomeOrchestrationError("join-material payload must be a JSON object")
    biome = str(payload.get("biome") or "")
    hostname = str(payload.get("hostname") or "")
    join_endpoint = str(payload.get("join_endpoint") or "")
    join_token = str(payload.get("join_token") or "")
    ca_cert_hash = str(payload.get("ca_cert_hash") or "")
    cilium_version = str(payload.get("cilium_version") or "")
    cert_key_raw = payload.get("certificate_key")
    cert_key = str(cert_key_raw) if cert_key_raw not in (None, "") else None

    if biome != "k8s-controller":
        raise BiomeOrchestrationError("join-material biome must be 'k8s-controller'")
    if not _HOSTNAME_RE.fullmatch(hostname):
        raise BiomeOrchestrationError("join-material hostname is invalid")
    if not _ENDPOINT_RE.fullmatch(join_endpoint):
        raise BiomeOrchestrationError("join-material join_endpoint must be host:port")
    if not _JOIN_TOKEN_RE.fullmatch(join_token):
        raise BiomeOrchestrationError("join-material join_token has invalid format")
    if not _CA_HASH_RE.fullmatch(ca_cert_hash):
        raise BiomeOrchestrationError("join-material ca_cert_hash must be sha256:<64 hex>")
    if cert_key is not None and not _CERT_KEY_RE.fullmatch(cert_key):
        raise BiomeOrchestrationError(
            "join-material certificate_key must be 64 lowercase hex chars"
        )
    if not cilium_version:
        raise BiomeOrchestrationError("join-material cilium_version is required")

    return JoinMaterialRecord(
        cluster_id=cluster_id,
        tenant_id=tenant_id,
        biome=biome,
        hostname=hostname,
        join_endpoint=join_endpoint,
        join_token=join_token,
        ca_cert_hash=ca_cert_hash,
        cilium_version=cilium_version,
        certificate_key=cert_key,
    )


def resolve_biomes_root(biomes_root: Path | None = None) -> Path:
    """Locate the repository ``biomes/`` directory containing ``_lib/render.py``."""
    if biomes_root is not None:
        root = Path(biomes_root)
    elif os.environ.get("GOUGH_BIOMES_DIR"):
        root = Path(os.environ["GOUGH_BIOMES_DIR"])
    else:
        # services/api-manager/app/services/biome_orchestrator.py -> repo root / biomes
        root = Path(__file__).resolve().parents[4] / "biomes"
    if not (root / "_lib" / "render.py").is_file():
        raise BiomeOrchestrationError(f"biomes renderer not found under {root}")
    return root


def _load_renderer(biomes_root: Path) -> Any:
    """Dynamically load ``biomes/_lib/render.py`` without mutating ``sys.path``."""
    render_py = biomes_root / "_lib" / "render.py"
    spec = importlib.util.spec_from_file_location("gough_biome_render", render_py)
    if spec is None or spec.loader is None:
        raise BiomeOrchestrationError(f"could not load biome renderer at {render_py}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render_biome_bundle(
    biome_name: str,
    params: dict[str, Any],
    *,
    allowed_pools: list[str] | None = None,
    biomes_root: Path | None = None,
) -> RenderedBiomeBundle:
    """Render a named biome directory via ``biomes/_lib/render.py``."""
    if not isinstance(biome_name, str) or not _BIOME_NAME_RE.fullmatch(biome_name):
        raise BiomeOrchestrationError(f"invalid biome name: {biome_name!r}")
    root = resolve_biomes_root(biomes_root)
    biome_dir = (root / biome_name).resolve()
    if root.resolve() not in biome_dir.parents or not (biome_dir / "biome.json").is_file():
        raise BiomeOrchestrationError(f"unknown biome: {biome_name}")
    renderer = _load_renderer(root)
    try:
        outputs = renderer.render_biome(str(biome_dir), params, allowed_pools=allowed_pools)
    except renderer.RenderError as exc:
        raise BiomeOrchestrationError(str(exc)) from exc
    return RenderedBiomeBundle(
        biome_name=biome_name,
        user_data=outputs["user-data"],
        network_config=outputs["network-config"],
        profile=json.loads(outputs["profile.json"]),
        instance=json.loads(outputs["instance.json"]),
        host_requirements=json.loads(outputs["host-requirements.json"]),
        secrets_env=outputs.get("secrets.env"),
    )


def dispatch_biome_to_lxd(
    *,
    lxd_client: Any,
    bundle: RenderedBiomeBundle,
    instance_name: str,
) -> dict[str, Any]:
    """Apply rendered biome profile, create STOPPED instance, push secrets.env, and start it.

    ``lxd_client`` may be a ``pylxd.Client`` (or any compatible facade exposing
    ``profiles`` and ``instances``). Secrets are pushed mode 0600 before boot
    and never embedded in cloud-init user-data or profile config.
    """
    if not _HOSTNAME_RE.fullmatch(instance_name):
        raise BiomeOrchestrationError(f"invalid instance_name: {instance_name!r}")
    profile_name = str(bundle.profile["name"])
    profile_config = dict(bundle.profile.get("config") or {})
    profile_devices = dict(bundle.profile.get("devices") or {})

    if lxd_client.profiles.exists(profile_name):
        prof = lxd_client.profiles.get(profile_name)
        prof.config = profile_config
        prof.devices = profile_devices
        prof.save()
    else:
        lxd_client.profiles.create(profile_name, config=profile_config, devices=profile_devices)

    instance_config = dict(bundle.instance.get("config") or {})
    instance_config["cloud-init.user-data"] = bundle.user_data
    instance_config["cloud-init.network-config"] = bundle.network_config

    create_payload = {
        "name": instance_name,
        "type": "container",
        "profiles": ["default", profile_name],
        "config": instance_config,
        "devices": dict(bundle.instance.get("devices") or {}),
        "source": {
            "type": "image",
            "alias": str(bundle.profile.get("image") or "ubuntu/26.04"),
        },
    }
    inst = lxd_client.instances.create(create_payload, wait=True)
    if bundle.secrets_env is not None:
        inst.files.put(
            "/opt/gough/biome/secrets.env",
            bundle.secrets_env.encode("utf-8"),
            mode="0600",
            uid=0,
            gid=0,
        )
    inst.start(wait=True)
    log.info(
        "biome.lxd.dispatched",
        extra={
            "biome": bundle.biome_name,
            "instance_name": instance_name,
            "profile_name": profile_name,
            "has_secrets_file": bundle.secrets_env is not None,
        },
    )
    return {
        "status": "launched",
        "biome": bundle.biome_name,
        "instance_name": instance_name,
        "profile_name": profile_name,
        "host_requirements": bundle.host_requirements,
        "has_secrets_file": bundle.secrets_env is not None,
    }
