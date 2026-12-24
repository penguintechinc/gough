"""Tests for k8s-controller cluster add-ons (Tetragon, Cilium L2/Gateway, ArgoCD, Storage CSI) and HA k8s-controller-join."""
import os
import sys
import unittest

BIOMES = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(BIOMES, "_lib"))
import render  # noqa: E402

CTL_DIR = os.path.join(BIOMES, "k8s-controller")
HA_JOIN_DIR = os.path.join(BIOMES, "k8s-controller-join")
SHA_A = "a" * 64
SHA_B = "b" * 64
FPR_A = "A" * 40
CERT_KEY = "c" * 64


def base_controller_params(**overrides):
    """Return a valid minimal k8s-controller parameter dict with optional overrides."""
    params = {
        "hostname": "k8s-ctl-1",
        "instance_name": "k8s-ctl-1",
        "static_ip": "192.168.8.41/24",
        "gateway": "192.168.8.1",
        "dns_servers": "192.168.8.2",
        "apiserver_advertise_address": "192.168.8.41",
        "control_plane_endpoint": "192.168.8.40:6443",
        "allow_privileged": True,
        "accept_host_root_risk": True,
        "apt_mirror": "https://mirror.example.internal/ubuntu",
        "k8s_apt_repo": "https://mirror.example.internal/k8s/v1.35/deb/",
        "k8s_apt_key_url": "https://mirror.example.internal/k8s/Release.key",
        "k8s_apt_key_sha256": SHA_A,
        "containerd_package_version": "2.0.5-0ubuntu1",
        "registry_mirror": "https://registry.example.internal",
        "chart_mirror_url": "https://charts.example.internal",
        "cilium_chart_sha256": SHA_A,
        "cilium_crds_url": "https://charts.example.internal/cilium-crds.yaml",
        "cilium_crds_sha256": SHA_A,
        "cilium_cli_url": "https://charts.example.internal/cilium-linux-amd64.tar.gz",
        "cilium_cli_sha256": SHA_A,
    }
    params.update(overrides)
    return params


def base_ha_join_params(**overrides):
    """Return a valid minimal k8s-controller-join parameter dict with optional overrides."""
    params = {
        "hostname": "k8s-ctl-2",
        "instance_name": "k8s-ctl-2",
        "static_ip": "192.168.8.42/24",
        "gateway": "192.168.8.1",
        "dns_servers": "192.168.8.2",
        "apiserver_advertise_address": "192.168.8.42",
        "join_endpoint": "192.168.8.40:6443",
        "join_token": "abcdef.0123456789abcdef",
        "certificate_key": CERT_KEY,
        "join_ca_cert_hash": f"sha256:{SHA_A}",
        "apt_mirror": "https://mirror.example.internal/ubuntu",
        "k8s_apt_repo": "https://mirror.example.internal/k8s/v1.35/deb/",
        "k8s_apt_key_url": "https://mirror.example.internal/k8s/Release.key",
        "k8s_apt_key_sha256": SHA_A,
        "k8s_apt_key_fingerprint": FPR_A,
        "containerd_package_version": "2.0.5-0ubuntu1",
        "registry_mirror": "https://registry.example.internal",
    }
    params.update(overrides)
    return params


class ControllerAddonRenderTests(unittest.TestCase):
    """Fail-loud validation and rendering for optional k8s-controller add-ons."""

    def test_l2_vip_requires_kube_proxy_replacement(self):
        with self.assertRaisesRegex(render.RenderError, "cilium_l2_vip requires kube_proxy_replacement=true"):
            render.render_biome(CTL_DIR, base_controller_params(cilium_l2_vip="192.168.7.129"))

    def test_gateway_name_requires_gateway_api(self):
        with self.assertRaisesRegex(render.RenderError, "cilium_gateway_name requires cilium_gateway_api=true"):
            render.render_biome(CTL_DIR, base_controller_params(cilium_gateway_name="dal2-gateway"))

    def test_tetragon_requires_manifest_url_and_sha(self):
        with self.assertRaisesRegex(render.RenderError, "tetragon_enabled=true requires"):
            render.render_biome(CTL_DIR, base_controller_params(tetragon_enabled=True))

    def test_tetragon_baseline_policy_url_requires_sha(self):
        with self.assertRaisesRegex(render.RenderError, "tetragon_baseline_policy_url requires"):
            render.render_biome(
                CTL_DIR,
                base_controller_params(
                    tetragon_enabled=True,
                    tetragon_manifest_url="https://charts.example.internal/tetragon.yaml",
                    tetragon_manifest_sha256=SHA_A,
                    tetragon_baseline_policy_url="https://charts.example.internal/policy.yaml",
                ),
            )

    def test_argocd_requires_manifest_url_and_sha(self):
        with self.assertRaisesRegex(render.RenderError, "argocd_enabled=true requires"):
            render.render_biome(CTL_DIR, base_controller_params(argocd_enabled=True))

    def test_storage_csi_requires_manifest_url_and_sha(self):
        with self.assertRaisesRegex(render.RenderError, "storage_csi_enabled=true requires"):
            render.render_biome(CTL_DIR, base_controller_params(storage_csi_enabled=True))

    def test_all_addons_and_ha_render_cleanly(self):
        outputs = render.render_biome(
            CTL_DIR,
            base_controller_params(
                ha_control_plane=True,
                kube_proxy_replacement=True,
                cilium_l2_vip="192.168.7.129",
                cilium_gateway_api=True,
                gateway_api_crds_url="https://charts.example.internal/gw-crds.yaml",
                gateway_api_crds_sha256=SHA_A,
                cilium_gateway_name="dal2-gateway",
                tetragon_enabled=True,
                tetragon_manifest_url="https://charts.example.internal/tetragon.yaml",
                tetragon_manifest_sha256=SHA_A,
                tetragon_baseline_policy_url="https://charts.example.internal/policy.yaml",
                tetragon_baseline_policy_sha256=SHA_B,
                argocd_enabled=True,
                argocd_manifest_url="https://charts.example.internal/argocd.yaml",
                argocd_manifest_sha256=SHA_A,
                storage_csi_enabled=True,
                storage_csi_manifest_url="https://charts.example.internal/csi.yaml",
                storage_csi_manifest_sha256=SHA_A,
            ),
        )
        self.assertIn("user-data", outputs)
        self.assertIn("profile.json", outputs)


class HAControllerJoinBiomeTests(unittest.TestCase):
    """Rendering and secret-isolation invariants for k8s-controller-join."""

    def test_secrets_env_contains_both_join_token_and_cert_key(self):
        outputs = render.render_biome(HA_JOIN_DIR, base_ha_join_params())
        self.assertIn("secrets.env", outputs)
        self.assertIn("GOUGH_JOIN_TOKEN=abcdef.0123456789abcdef", outputs["secrets.env"])
        self.assertIn(f"GOUGH_CERTIFICATE_KEY={CERT_KEY}", outputs["secrets.env"])
        for key in ("user-data", "network-config", "profile.json", "instance.json", "host-requirements.json"):
            self.assertNotIn("abcdef.0123456789abcdef", outputs[key], key)
            self.assertNotIn(CERT_KEY, outputs[key], key)

    def test_default_profile_is_unprivileged_and_declares_wireguard(self):
        outputs = render.render_biome(HA_JOIN_DIR, base_ha_join_params())
        self.assertNotIn("security.privileged", outputs["profile.json"])
        self.assertIn('"wireguard"', outputs["host-requirements.json"])

    def test_invalid_certificate_key_fails_loudly(self):
        with self.assertRaisesRegex(render.RenderError, "certificate_key"):
            render.render_biome(HA_JOIN_DIR, base_ha_join_params(certificate_key="not-a-64-hex-key"))


if __name__ == "__main__":
    unittest.main()
