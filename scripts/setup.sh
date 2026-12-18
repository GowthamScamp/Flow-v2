#!/usr/bin/env bash
# Reproducible Linux source setup; quote paths for checkouts with spaces.
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "$project_root"
case "${1:-}" in
  ""|--install-browser) ;;
  *) printf 'Usage: %s [--install-browser]\n' "$0" >&2; exit 2 ;;
esac
node desktop/scripts/require-node.mjs
if [[ ! -x backend/.venv/bin/python ]]; then
  python3 -m venv backend/.venv
fi
# backend/pyproject.toml's requires-python. An older interpreter installs
# without complaint and then fails at run time.
if ! backend/.venv/bin/python -c 'import sys; raise SystemExit(sys.version_info < (3, 12))'; then
  printf 'backend/.venv uses a Python older than 3.12. Delete it and run setup again with python3 at 3.12 or newer.\n' >&2
  exit 1
fi
(cd backend && .venv/bin/python -m pip install -r requirements-ubuntu.txt)
for package in frontend desktop e2e; do
  npm --prefix "$package" ci
done
if [[ ! -x desktop/node_modules/electron/dist/electron ]]; then
  node desktop/node_modules/electron/install.js
fi
npm --prefix frontend run build
if [[ "${1:-}" == --install-browser ]]; then
  node e2e/node_modules/@playwright/test/cli.js install chromium
fi
printf 'Setup complete. Start with: npm --prefix desktop start\n'
