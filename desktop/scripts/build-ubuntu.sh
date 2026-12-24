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

for command_name in python3 node npm sha256sum git find dpkg-deb; do
  if ! command -v "${command_name}" >/dev/null 2>&1; then
    echo "[ubuntu-build] missing required command: ${command_name}" >&2
    exit 1
  fi
done

echo "[ubuntu-build] verifying release metadata and source hygiene"
node "${PROJECT_DIR}/desktop/scripts/verify-release-version.mjs"
git -C "${PROJECT_DIR}" diff --check
EOL_REPORT="$(git -C "${PROJECT_DIR}" ls-files --eol)"
if grep -E '(^|[[:space:]])(i|w)/crlf([[:space:]]|$)' <<<"${EOL_REPORT}"; then
  echo "[ubuntu-build] tracked text must use LF line endings" >&2
  exit 1
fi

echo "[ubuntu-build] installing locked Node dependencies"
npm --prefix "${PROJECT_DIR}/frontend" ci
npm --prefix "${PROJECT_DIR}/desktop" ci
npm --prefix "${PROJECT_DIR}/e2e" ci

echo "[ubuntu-build] preparing verified isolated Python environment"
npm --prefix "${PROJECT_DIR}/desktop" run prepare:backend
RELEASE_PYTHON="${BACKEND_DIR}/.release-venv/bin/python"

echo "[ubuntu-build] running the shared release verification gate"
"${RELEASE_PYTHON}" "${PROJECT_DIR}/scripts/verify.py" --release
npm --prefix "${PROJECT_DIR}/frontend" ls --all
npm --prefix "${PROJECT_DIR}/desktop" ls --all
npm --prefix "${PROJECT_DIR}/e2e" ls --all
# Not plain `npm audit`: this one knows which advisories were reviewed, and fails
# on any other.
node "${PROJECT_DIR}/scripts/audit-node.mjs"

echo "[ubuntu-build] building DEB and AppImage packages"
npm --prefix "${PROJECT_DIR}/desktop" run dist:linux

VERSION="$(node -p "require('${PROJECT_DIR}/desktop/package.json').version")"
APPIMAGE="${PROJECT_DIR}/desktop/release/Flow-${VERSION}-ubuntu-x64.AppImage"
DEB="${PROJECT_DIR}/desktop/release/Flow-${VERSION}-ubuntu-x64.deb"
CHECKSUMS="${PROJECT_DIR}/desktop/release/SHA256SUMS-linux.txt"

for artifact in "${APPIMAGE}" "${DEB}" "${CHECKSUMS}"; do
  if [[ ! -f "${artifact}" ]]; then
    echo "[ubuntu-build] expected artifact missing: ${artifact}" >&2
    exit 1
  fi
done

npm --prefix "${PROJECT_DIR}/desktop" run verify:artifacts:linux

DEB_VERSION="$(dpkg-deb --field "${DEB}" Version)"
DEB_ARCHITECTURE="$(dpkg-deb --field "${DEB}" Architecture)"
# Debian sorts "3.0.0~beta.1" before 3.0.0, which "-" would not; the packager
# writes it that way.
EXPECTED_DEB_VERSION="$(tr - '~' <<<"${VERSION}")"
if [[ "${DEB_VERSION}" != "${EXPECTED_DEB_VERSION}" ]]; then
  echo "[ubuntu-build] Debian version ${DEB_VERSION} does not match ${EXPECTED_DEB_VERSION}" >&2
  exit 1
fi
if [[ "${DEB_ARCHITECTURE}" != "amd64" ]]; then
  echo "[ubuntu-build] Debian architecture ${DEB_ARCHITECTURE} is not amd64" >&2
  exit 1
fi
if [[ ! -x "${APPIMAGE}" ]]; then
  echo "[ubuntu-build] AppImage is not executable: ${APPIMAGE}" >&2
  exit 1
fi

(
  cd "${PROJECT_DIR}/desktop/release"
  sha256sum --check "${CHECKSUMS}"
)

if command -v xvfb-run >/dev/null 2>&1; then
  echo "[ubuntu-build] running packaged desktop smoke test"
  xvfb-run -a node "${PROJECT_DIR}/desktop/scripts/boot-check.mjs" --packaged
  echo "[ubuntu-build] running AppImage smoke test"
  APPIMAGE_EXTRACT_AND_RUN=1 xvfb-run -a node "${PROJECT_DIR}/desktop/scripts/boot-check.mjs" --target "${APPIMAGE}"
  echo "[ubuntu-build] installing and smoke-testing the Debian package"
  sudo apt-get install --yes "${DEB}"
  xvfb-run -a node "${PROJECT_DIR}/desktop/scripts/boot-check.mjs" --target /usr/bin/flow
elif [[ -n "${DISPLAY:-}" ]]; then
  echo "[ubuntu-build] running packaged desktop smoke test"
  node "${PROJECT_DIR}/desktop/scripts/boot-check.mjs" --packaged
  echo "[ubuntu-build] running AppImage smoke test"
  APPIMAGE_EXTRACT_AND_RUN=1 node "${PROJECT_DIR}/desktop/scripts/boot-check.mjs" --target "${APPIMAGE}"
  echo "[ubuntu-build] installing and smoke-testing the Debian package"
  sudo apt-get install --yes "${DEB}"
  node "${PROJECT_DIR}/desktop/scripts/boot-check.mjs" --target /usr/bin/flow
else
  echo "[ubuntu-build] release rejected: xvfb-run or DISPLAY is required for artifact smoke tests" >&2
  exit 1
fi

echo "[ubuntu-build] artifacts:"
find "${PROJECT_DIR}/desktop/release" -maxdepth 1 -type f \
  \( -name '*.deb' -o -name '*.AppImage' -o -name 'SHA256SUMS-linux.txt' \) -print
