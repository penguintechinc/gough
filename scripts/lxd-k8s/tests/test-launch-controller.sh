#!/usr/bin/env bash
# Tests for hypervisor-prep.sh controller launch flow (k8s-controller biome render + LXD orchestration).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREP="${SCRIPT_DIR}/../hypervisor-prep.sh"
BIOMES_SRC="$(cd "${SCRIPT_DIR}/../../../biomes" && pwd)"

PASS=0
FAIL=0
pass() { PASS=$((PASS + 1)); printf 'PASS %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf 'FAIL %s\n' "$1" >&2; }

TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

BIN="${TMP}/bin"
mkdir -p "${BIN}" "${TMP}/modules-load.d" "${TMP}/sys-module/wireguard" "${TMP}/sysfs/br0" "${TMP}/sysfs/eth0"
printf 'up\n' > "${TMP}/sysfs/br0/operstate"
printf 'up\n' > "${TMP}/sysfs/eth0/operstate"
mkdir -p "${TMP}/sysfs/br0/bridge"
printf '1000\n' > "${TMP}/sysfs/eth0/speed"
printf '1\n' > "${TMP}/sysfs/eth0/carrier"

LXC_LOG="${TMP}/lxc.log"
cat > "${BIN}/lxc" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "${LXC_LOG}"
case "\$1 \$2" in
  "image info") exit 0 ;;
  "profile show") exit 1 ;;
  "file pull")
    if [[ "\$3" == *biome-report.failed ]]; then exit 1; fi
    if [[ "\$3" == *biome-report.done ]]; then printf 'ok\n'; exit 0; fi
    if [[ "\$3" == *biome-report.json ]]; then printf '{"join_endpoint":"192.168.8.40:6443"}\n' > "\$4"; exit 0; fi
    exit 0
    ;;
  *) exit 0 ;;
esac
EOF
chmod +x "${BIN}/lxc"

cat > "${BIN}/uname" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "-m" ]]; then echo x86_64; else echo 6.8.0-test; fi
EOF
chmod +x "${BIN}/uname"

cat > "${BIN}/ip" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "${BIN}/ip"

cat > "${BIN}/modprobe" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
chmod +x "${BIN}/modprobe"

SHA="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

run_ctl() {
  : > "${LXC_LOG}"
  PATH="${BIN}:${PATH}" \
  ALLOW_UNSUPPORTED_OS=1 \
  BIOMES_DIR="${BIOMES_SRC}" \
  MODULES_LOAD_DIR="${TMP}/modules-load.d" \
  SYS_MODULE_DIR="${TMP}/sys-module" \
  SYSFS_NET="${TMP}/sysfs" \
  BRIDGE_NAME=br0 \
  MGMT_IFACE=eth0 \
  MGMT_IP_CIDR=192.168.4.41/24 \
  BR0_IP_CIDR=192.168.8.11/24 \
  CONTROLLER_NAME=dal2a-ctl1 \
  CONTROLLER_IP_CIDR=192.168.8.41/24 \
  GATEWAY=192.168.8.1 \
  DNS=192.168.8.2 \
  UBUNTU_APT_URI=https://mirror.example.internal/ubuntu \
  K8S_APT_BASE=https://mirror.example.internal/k8s/v1.35/deb/ \
  K8S_APT_KEY_SHA256="${SHA}" \
  CONTAINERD_VERSION=2.0.5-0ubuntu1 \
  REGISTRY_MIRROR=https://registry.example.internal \
  CHART_MIRROR_URL=https://charts.example.internal \
  CILIUM_CHART_SHA256="${SHA}" \
  CILIUM_CRDS_URL=https://charts.example.internal/cilium-crds.yaml \
  CILIUM_CRDS_SHA256="${SHA}" \
  CILIUM_CLI_URL=https://charts.example.internal/cilium-cli.tgz \
  CILIUM_CLI_SHA256="${SHA}" \
  LAB_PRIVILEGED=1 \
  I_ACCEPT_HOST_ROOT_RISK=1 \
  CONTROLLER_REPORT_OUT="${TMP}/out-report.json" \
  POLL_INTERVAL=1 \
  env "$@" \
  bash -c 'set -euo pipefail; source "$1"; trap cleanup EXIT; launch_controller' _ "${PREP}" 2>&1
}

# Test 1: Happy path controller launch with add-ons and HA enabled
out="$(run_ctl \
  HA_CONTROL_PLANE=1 \
  KUBE_PROXY_REPLACEMENT=1 \
  CILIUM_L2_VIP=192.168.7.129 \
  CILIUM_GATEWAY_API=1 \
  GATEWAY_API_CRDS_URL=https://charts.example.internal/gw-crds.yaml \
  GATEWAY_API_CRDS_SHA256="${SHA}" \
  CILIUM_GATEWAY_NAME=dal2-gateway \
  TETRAGON_ENABLED=1 \
  TETRAGON_MANIFEST_URL=https://charts.example.internal/tetragon.yaml \
  TETRAGON_MANIFEST_SHA256="${SHA}" \
  ARGOCD_ENABLED=1 \
  ARGOCD_MANIFEST_URL=https://charts.example.internal/argocd.yaml \
  ARGOCD_MANIFEST_SHA256="${SHA}" \
  STORAGE_CSI_ENABLED=1 \
  STORAGE_CSI_MANIFEST_URL=https://charts.example.internal/csi.yaml \
  STORAGE_CSI_MANIFEST_SHA256="${SHA}")" && rc=0 || rc=$?

if [[ "${rc}" -eq 0 ]] && grep -q '^init ubuntu:26.04 dal2a-ctl1 -p default -p gough-k8s-controller$' "${LXC_LOG}" && [[ -f "${TMP}/out-report.json" ]]; then
  pass "controller happy path with HA + add-ons launches instance and pulls report"
else
  fail "controller happy path failed (rc=${rc}): ${out}"
fi

# Test 2: Dry-run makes zero lxc calls
out="$(run_ctl DRY_RUN=1)" && rc=0 || rc=$?
if [[ "${rc}" -eq 0 && ! -s "${LXC_LOG}" ]]; then
  pass "controller dry-run makes zero lxc calls"
else
  fail "controller dry-run failed (rc=${rc})"
fi

# Test 3: Missing required add-on manifest fails loudly at render time
out="$(run_ctl TETRAGON_ENABLED=1)" && rc=0 || rc=$?
if [[ "${rc}" -ne 0 && "${out}" == *"tetragon_enabled=true requires"* ]]; then
  pass "controller fails loudly when tetragon_enabled=1 lacks manifest URL/SHA"
else
  fail "controller should have failed on missing tetragon manifest (rc=${rc})"
fi

printf '%d passed, %d failed\n' "${PASS}" "${FAIL}"
[[ "${FAIL}" -eq 0 ]]
