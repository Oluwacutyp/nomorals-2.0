#!/bin/sh
# Rebuild the WhatsApp bridge binaries from current sources
# (wave 49 pipeline: stale-check, toolchain check, staged build,
# handshake verification, atomic swap, rollback backup).
#   bridge/rebuild.sh [--check|--dry-run|--force|--rollback|--fetch]
# Binaries are release artifacts now (wave 63, not committed):
# --fetch gets the pinned GitHub Release build instead of building;
# bridge/fetch.sh provisions both bridges in one command.
set -eu
cd "$(dirname "$0")/.."
PY=$(command -v python3 || command -v python)
exec "$PY" -m nomorals.social.chat.whatsapp_bridge_rebuild "$@"
