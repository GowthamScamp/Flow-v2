#!/usr/bin/env bash
# Native Ubuntu release build. Run this file on Ubuntu; do not run it through
# WSL against a Windows-installed node_modules or Python virtual environment.

set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "[ubuntu-build] this build must run on Ubuntu/Linux" >&2
  exit 1
fi

if [[ -n "${WSL_DISTRO_NAME:-}" ]] || grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
  echo "[ubuntu-build] WSL is not a release host; use native Ubuntu or the Ubuntu CI workflow" >&2
  exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
BACKEND_DIR="${PROJECT_DIR}/backend"

for command_name in python3 node npm sha256sum; do
  if ! command -v "${command_name}" >/dev/null 2>&1; then
    echo "[ubuntu-build] missing required command: ${command_name}" >&2
    exit 1
  fi
done

echo "[ubuntu-build] installing locked Node dependencies"
npm --prefix "${PROJECT_DIR}/frontend" ci
npm --prefix "${PROJECT_DIR}/desktop" ci

echo "[ubuntu-build] preparing verified isolated Python environment"
npm --prefix "${PROJECT_DIR}/desktop" run prepare:backend
RELEASE_PYTHON="${BACKEND_DIR}/.release-venv/bin/python"

echo "[ubuntu-build] running release verification gates"
(
  cd "${BACKEND_DIR}"
  "${RELEASE_PYTHON}" -m pytest -q
)

CONTRACT_FILES=(
  "frontend/src/api/openapi.generated.json"
  "frontend/src/api/generated.ts"
)
for contract_file in "${CONTRACT_FILES[@]}"; do
  if [[ ! -f "${PROJECT_DIR}/${contract_file}" ]]; then
    echo "[ubuntu-build] generated contract missing: ${contract_file}" >&2
    exit 1
  fi
done
CONTRACT_HASHES="$(mktemp)"
trap 'rm -f -- "${CONTRACT_HASHES}"' EXIT
(
  cd "${PROJECT_DIR}"
  sha256sum "${CONTRACT_FILES[@]}" >"${CONTRACT_HASHES}"
)
npm --prefix "${PROJECT_DIR}/frontend" run generate:api
(
  cd "${PROJECT_DIR}"
  sha256sum --check "${CONTRACT_HASHES}"
)
npm --prefix "${PROJECT_DIR}/frontend" test -- --run
npm --prefix "${PROJECT_DIR}/frontend" run typecheck
npm --prefix "${PROJECT_DIR}/frontend" audit --audit-level=moderate
npm --prefix "${PROJECT_DIR}/desktop" audit --audit-level=moderate
node --check "${PROJECT_DIR}/desktop/electron/main.cjs"
node --check "${PROJECT_DIR}/desktop/electron/preload.cjs"

echo "[ubuntu-build] building DEB and AppImage packages"
npm --prefix "${PROJECT_DIR}/desktop" run dist:linux

VERSION="$(node -p "require('${PROJECT_DIR}/desktop/package.json').version")"
APPIMAGE="${PROJECT_DIR}/desktop/release/open Friday-${VERSION}-ubuntu-x64.AppImage"
DEB="${PROJECT_DIR}/desktop/release/open Friday-${VERSION}-ubuntu-x64.deb"
CHECKSUMS="${PROJECT_DIR}/desktop/release/SHA256SUMS-linux.txt"

for artifact in "${APPIMAGE}" "${DEB}" "${CHECKSUMS}"; do
  if [[ ! -f "${artifact}" ]]; then
    echo "[ubuntu-build] expected artifact missing: ${artifact}" >&2
    exit 1
  fi
done

(
  cd "${PROJECT_DIR}/desktop/release"
  sha256sum --check "${CHECKSUMS}"
)

if command -v xvfb-run >/dev/null 2>&1; then
  echo "[ubuntu-build] running packaged desktop smoke test"
  xvfb-run -a npm --prefix "${PROJECT_DIR}/desktop" run boot-check -- --packaged
  echo "[ubuntu-build] running AppImage smoke test"
  APPIMAGE_EXTRACT_AND_RUN=1 xvfb-run -a npm --prefix "${PROJECT_DIR}/desktop" run boot-check -- --target "${APPIMAGE}"
  echo "[ubuntu-build] installing and smoke-testing the Debian package"
  sudo apt-get install --yes "${DEB}"
  xvfb-run -a npm --prefix "${PROJECT_DIR}/desktop" run boot-check -- --target /usr/bin/open-friday
elif [[ -n "${DISPLAY:-}" ]]; then
  echo "[ubuntu-build] running packaged desktop smoke test"
  npm --prefix "${PROJECT_DIR}/desktop" run boot-check -- --packaged
  echo "[ubuntu-build] running AppImage smoke test"
  APPIMAGE_EXTRACT_AND_RUN=1 npm --prefix "${PROJECT_DIR}/desktop" run boot-check -- --target "${APPIMAGE}"
  echo "[ubuntu-build] installing and smoke-testing the Debian package"
  sudo apt-get install --yes "${DEB}"
  npm --prefix "${PROJECT_DIR}/desktop" run boot-check -- --target /usr/bin/open-friday
else
  echo "[ubuntu-build] release rejected: xvfb-run or DISPLAY is required for artifact smoke tests" >&2
  exit 1
fi

echo "[ubuntu-build] artifacts:"
find "${PROJECT_DIR}/desktop/release" -maxdepth 1 -type f \
  \( -name '*.deb' -o -name '*.AppImage' -o -name 'SHA256SUMS-linux.txt' \) -print
