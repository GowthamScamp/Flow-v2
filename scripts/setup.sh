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
