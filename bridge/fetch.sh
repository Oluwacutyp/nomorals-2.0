#!/bin/sh
# One command: provision the bridge binaries into bridge/bin/.
# Wave 63: binaries are no longer committed to git.  Present ->
# keep; missing -> fetch the sha256-pinned GitHub Release artifact
# (bridge/ARTIFACTS.json); no artifact -> build from source;
# neither -> labelled setup card.  Owner stop:
# NM_BRIDGE_PROVISION_STOP=1.  See docs/BRIDGE_RELEASE_ARTIFACTS.md.
#   bridge/fetch.sh [--check|--fetch-only|--all-platforms|--json]
set -eu
cd "$(dirname "$0")/.."
PY=$(command -v python3 || command -v python)
exec "$PY" -m nomorals.bridge_artifacts --ensure --bridge all "$@"
