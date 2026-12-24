#!/bin/sh
# Rebuild the WhatsApp bridge binaries from current sources
# (wave 49 pipeline: stale-check, toolchain check, staged build,
# handshake verification, atomic swap, rollback backup).
#   bridge/rebuild.sh [--check|--dry-run|--force|--rollback]
set -eu
cd "$(dirname "$0")/.."
PY=$(command -v python3 || command -v python)
exec "$PY" -m nomorals.social.chat.whatsapp_bridge_rebuild "$@"
