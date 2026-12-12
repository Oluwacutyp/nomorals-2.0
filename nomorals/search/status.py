"""Honest search-backend status: what is configured, what would serve.

One report behind every surface (chat ``/search status``, CLI
``nm search --status``, brain tool ``search_status``): for each
federated source — local stores, web backends, OSINT adapters — the
cheap probe verdict (no network, no quota), and for keyed web
backends exactly which env names would configure them (names only,
never values). "Configured" means the probe passes; it does NOT
claim the backend was live-proven — recorded registry outcomes are
reported separately when a source registry is reachable.
"""

from __future__ import annotations

import os
from typing import Any

from .sources import SOURCE_SPECS, build_adapters, list_sources
from .web import WEB_SPECS

__all__ = ["search_status", "render_search_status"]


def _web_backend_rows(context: Any = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, cls in WEB_SPECS:
        row: dict[str, Any] = {"name": name, "kind": "web",
                               "description": cls.description}
        try:
            inst = cls(context)
            key_names = list(inst._key_names())  # noqa: SLF001 - own package
            row["key_env"] = key_names
            row["key_configured"] = bool(key_names and inst._api_key())  # noqa: SLF001
            note = inst.probe()
        except Exception as exc:  # noqa: BLE001 - status never raises
            note = f"unavailable: {exc}"
            row["key_env"] = []
            row["key_configured"] = False
        row["configured"] = note is None
        row["note"] = note or "ready (probe passed; not live-proven here)"
        rows.append(row)
    return rows


def _local_source_rows(context: Any = None) -> list[dict[str, Any]]:
    """Probe local/OSINT adapters cheaply; never search."""
    web_names = {name for name, _ in WEB_SPECS}
    rows: list[dict[str, Any]] = []
    adapters: dict[str, Any] = {}
    if context is not None:
        try:
            adapters = build_adapters(context)
        except Exception:  # noqa: BLE001 - status never raises
            adapters = {}
    for spec in list_sources():
        name = spec["name"]
        if name in web_names:
            continue
        row: dict[str, Any] = {"name": name, "kind": "local",
                               "type": spec["type"],
                               "description": spec["description"]}
        adapter = adapters.get(name)
        if adapter is None:
            row["configured"] = None
            row["note"] = "not probed (no context)"
        else:
            try:
                note = adapter.probe()
            except Exception as exc:  # noqa: BLE001
                note = f"unavailable: {exc}"
            row["configured"] = note is None
            row["note"] = note or "ready"
        rows.append(row)
    return rows


def search_status(context: Any = None) -> dict[str, Any]:
    """Full honest status dict (JSON-safe, no secret values)."""
    web = _web_backend_rows(context)
    local = _local_source_rows(context)
    return {
        "web_backends": web,
        "sources": local,
        "web_configured": [r["name"] for r in web if r["configured"]],
        "web_unconfigured": [r["name"] for r in web if not r["configured"]],
        "fusion_default": os.environ.get("NM_SEARCH_FUSION", "legacy"),
        "knobs": {
            "NM_SEARCH_FUSION": os.environ.get("NM_SEARCH_FUSION", ""),
            "NM_SEARCH_PARALLEL_WORKERS": os.environ.get(
                "NM_SEARCH_PARALLEL_WORKERS", ""),
            "NM_SEARCH_PROBE_TIMEOUT_S": os.environ.get(
                "NM_SEARCH_PROBE_TIMEOUT_S", ""),
            "NM_SEARCH_TITLE_CHARS": os.environ.get(
                "NM_SEARCH_TITLE_CHARS", ""),
            "NM_SEARCH_SNIPPET_CHARS": os.environ.get(
                "NM_SEARCH_SNIPPET_CHARS", ""),
            "NM_RETRIEVAL_MIN_SCORE": os.environ.get(
                "NM_RETRIEVAL_MIN_SCORE", ""),
            "NM_RETRIEVAL_OVERFETCH": os.environ.get(
                "NM_RETRIEVAL_OVERFETCH", ""),
        },
    }


def render_search_status(status: dict[str, Any]) -> str:
    """Plain-text designed render shared by chat + CLI."""
    lines = ["🔎 search status — what would actually serve"]
    lines.append("")
    lines.append("web backends:")
    for row in status["web_backends"]:
        mark = "✅" if row["configured"] else "⚪"
        lines.append(f"  {mark} {row['name']} — {row['note']}")
        if row.get("key_env") and not row["configured"]:
            lines.append(f"      set one of: {', '.join(row['key_env'])}")
    lines.append("")
    lines.append("local sources:")
    for row in status["sources"]:
        if row["configured"] is None:
            mark = "❔"
        else:
            mark = "✅" if row["configured"] else "⚪"
        lines.append(f"  {mark} {row['name']} — {row['note']}")
    lines.append("")
    lines.append(f"fusion default: {status['fusion_default']} "
                 "(NM_SEARCH_FUSION=legacy|rrf)")
    lines.append("try: /search all <query> · /search local <query> · "
                 "nm search <query> --fusion rrf")
    return "\n".join(lines)
