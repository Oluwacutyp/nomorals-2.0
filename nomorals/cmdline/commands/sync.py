"""``nm sync`` — multi-device state replication."""
from __future__ import annotations

__all__ = [
    "_cmd_sync",
]

import json
import sys
from typing import Any


def _engine(context: Any):
    from ...storage.db import Database
    from ...sync import SyncEngine, SyncStore
    db = getattr(context, "db", None)
    if db is None:
        from pathlib import Path
        home = Path.home() / ".nomorals"
        home.mkdir(parents=True, exist_ok=True)
        db = Database(str(home / "nomorals.db"))
    import socket
    device_id = getattr(context, "device_id", None) or socket.gethostname()
    store = SyncStore(db, device_id=device_id)
    return SyncEngine(db, store), store


def _http_peer(context: Any, words: list[str]):
    """Resolve the hub sync peer: ``--hub`` flag or NM_HUB_URL setting."""
    settings = getattr(context, "settings", None)
    hub_cfg = getattr(settings, "hub", None)
    hub_url = (getattr(hub_cfg, "url", "") or "").strip()
    use_hub = "--hub" in words or bool(hub_url)
    if not use_hub:
        return None
    url = hub_url
    for i, w in enumerate(words):
        if w == "--hub-url" and i + 1 < len(words):
            url = words[i + 1].strip()
    if not url:
        raise ValueError(
            "sync: --hub needs a hub URL — set NM_HUB_URL or pass "
            "--hub-url <url>")
    from ...sync import HttpSyncPeer
    return HttpSyncPeer(
        url,
        token=(getattr(hub_cfg, "token", "") or ""),
        timeout=float(getattr(hub_cfg, "request_timeout", 30.0) or 30.0),
    )


def _peer_store(args: Any, context: Any):
    """Resolve the peer store: --peer-db path (the hub peer is resolved
    separately by _http_peer)."""
    from ...storage.db import Database
    from ...sync import SyncStore
    peer_db = getattr(args, "peer_db", None)
    if peer_db:
        peer = Database(peer_db)
        return SyncStore(peer, device_id="peer")
    return None


def _cmd_sync(args: Any, context: Any) -> int:
    """Route ``nm sync <verb>`` through the shared sync CLI.

    Push pushes, pull pulls, both does both; preview/history/gc/
    digest/ns/publish/apply/auto all live in nomorals.sync.cli so
    chat, brain tool and CLI share one construction.
    """
    from ...sync.cli import main as _sync_main
    words = list(getattr(args, "task", None) or [])
    if getattr(args, "json", False) and "--json" not in words:
        words.append("--json")
    peer_db = getattr(args, "peer_db", "") or ""
    if peer_db and "--peer-db" not in words:
        words += ["--peer-db", peer_db]
    return _sync_main(words, lambda: context)
