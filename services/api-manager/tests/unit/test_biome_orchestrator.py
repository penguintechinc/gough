"""Unit tests for api-manager biome rendering, join-material ingestion, and LXD dispatch."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from typing import Any

API_MANAGER_ROOT = Path(__file__).resolve().parents[2]
if str(API_MANAGER_ROOT) not in sys.path:
    sys.path.insert(0, str(API_MANAGER_ROOT))

try:
    from app.services.biome_orchestrator import (
        BiomeOrchestrationError,
        JoinMaterialAuthError,
        JoinMaterialStore,
        dispatch_biome_to_lxd,
        render_biome_bundle,
    )
except ModuleNotFoundError:
    _mod_path = API_MANAGER_ROOT / "app" / "services" / "biome_orchestrator.py"
    _spec = importlib.util.spec_from_file_location("biome_orchestrator", _mod_path)
    assert _spec is not None and _spec.loader is not None
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules["biome_orchestrator"] = _mod
    _spec.loader.exec_module(_mod)
    BiomeOrchestrationError = _mod.BiomeOrchestrationError
    JoinMaterialAuthError = _mod.JoinMaterialAuthError
    JoinMaterialStore = _mod.JoinMaterialStore
    dispatch_biome_to_lxd = _mod.dispatch_biome_to_lxd
    render_biome_bundle = _mod.render_biome_bundle

SHA_A = "a" * 64
FPR_A = "A" * 40
CERT_KEY = "c" * 64


class _FakeFiles:
    def __init__(self) -> None:
        self.puts: list[tuple[str, bytes, dict[str, Any]]] = []

    def put(self, path: str, data: bytes, **kwargs: Any) -> None:
        self.puts.append((path, data, kwargs))


class _FakeInstance:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.files = _FakeFiles()
        self.started = False

    def start(self, wait: bool = True) -> None:
        self.started = True


class _FakeProfiles:
    def __init__(self) -> None:
        self.created: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}

    def exists(self, name: str) -> bool:
        return name in self.created

    def create(self, name: str, *, config: dict[str, Any], devices: dict[str, Any]) -> None:
        self.created[name] = (config, devices)


class _FakeInstances:
    def __init__(self) -> None:
        self.created: list[_FakeInstance] = []

    def create(self, payload: dict[str, Any], wait: bool = True) -> _FakeInstance:
        inst = _FakeInstance(payload)
        self.created.append(inst)
        return inst


class _FakeLXDClient:
    def __init__(self) -> None:
        self.profiles = _FakeProfiles()
        self.instances = _FakeInstances()


def _worker_params() -> dict[str, Any]:
    return {
        "hostname": "dal2a-w1",
        "instance_name": "dal2a-w1",
        "static_ip": "192.168.8.51/24",
        "gateway": "192.168.8.1",
        "dns_servers": "192.168.8.2",
        "join_endpoint": "192.168.8.40:6443",
        "join_token": "abcdef.0123456789abcdef",
        "join_ca_cert_hash": f"sha256:{SHA_A}",
        "apt_mirror": "https://mirror.example.internal/ubuntu",
        "k8s_apt_repo": "https://mirror.example.internal/k8s/v1.35/deb/",
        "k8s_apt_key_url": "https://mirror.example.internal/k8s/Release.key",
        "k8s_apt_key_sha256": SHA_A,
        "k8s_apt_key_fingerprint": FPR_A,
        "containerd_package_version": "2.0.5-0ubuntu1",
        "registry_mirror": "https://registry.example.internal",
    }


class BiomeOrchestratorTests(unittest.TestCase):
    """Covers biome rendering, one-time join-material ingestion, and LXD dispatch."""

    def test_render_biome_bundle_and_public_summary_redacts_secrets(self) -> None:
        bundle = render_biome_bundle("k8s-worker", _worker_params())
        self.assertIsNotNone(bundle.secrets_env)
        summary = bundle.public_summary()
        self.assertEqual(summary["biome"], "k8s-worker")
        self.assertTrue(summary["has_secrets_file"])
        self.assertNotIn("abcdef.0123456789abcdef", str(summary))

    def test_render_rejects_path_traversal(self) -> None:
        with self.assertRaises(BiomeOrchestrationError):
            render_biome_bundle("../etc", {})

    def test_join_material_store_enforces_single_use_and_ha_cert_key(self) -> None:
        store = JoinMaterialStore()
        token = store.issue_report_token(cluster_id="dal2alpha", tenant_id="tenant-1")
        payload = {
            "biome": "k8s-controller",
            "hostname": "dal2a-ctl1",
            "join_endpoint": "192.168.8.40:6443",
            "join_token": "abcdef.0123456789abcdef",
            "ca_cert_hash": f"sha256:{SHA_A}",
            "certificate_key": CERT_KEY,
            "cilium_version": "1.20.1",
        }
        record = store.ingest(bearer_token=token, payload=payload)
        dto = record.public_summary()
        self.assertEqual(dto["status"], "accepted")
        self.assertTrue(dto["has_certificate_key"])
        self.assertNotIn("abcdef.0123456789abcdef", str(dto))
        self.assertNotIn(CERT_KEY, str(dto))

        # Replay of the same one-time token must fail loudly
        with self.assertRaises(JoinMaterialAuthError):
            store.ingest(bearer_token=token, payload=payload)

        # Tenant isolation on lookup
        self.assertIsNotNone(store.get_latest("dal2alpha", tenant_id="tenant-1"))
        self.assertIsNone(store.get_latest("dal2alpha", tenant_id="tenant-other"))

    def test_dispatch_biome_to_lxd_pushes_0600_secrets_before_start(self) -> None:
        bundle = render_biome_bundle("k8s-worker", _worker_params())
        lxd = _FakeLXDClient()
        res = dispatch_biome_to_lxd(lxd_client=lxd, bundle=bundle, instance_name="dal2a-w1")
        self.assertEqual(res["status"], "launched")
        self.assertEqual(len(lxd.instances.created), 1)
        inst = lxd.instances.created[0]
        self.assertTrue(inst.started)
        self.assertEqual(len(inst.files.puts), 1)
        path, data, kwargs = inst.files.puts[0]
        self.assertEqual(path, "/opt/gough/biome/secrets.env")
        self.assertEqual(kwargs["mode"], "0600")
        self.assertIn(b"GOUGH_JOIN_TOKEN=abcdef.0123456789abcdef", data)


if __name__ == "__main__":
    unittest.main()
