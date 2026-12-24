#!/bin/sh
# Build both committed Go bridge binaries — delegates to the one
# wave-49 pipeline (nomorals/social/chat/whatsapp_bridge_rebuild.py
# via bridge/rebuild.sh): source-hash + capability stamps, staged
# build, --version handshake verification, atomic swap into
# bridge/bin/, rollback backup, bridge-manifest.json.  The old
# script stamped commit/built only and overwrote the binaries in
# place, which is how a month-stale binary verified as current.
set -eu
exec "$(dirname "$0")/../rebuild.sh" --force "$@"
