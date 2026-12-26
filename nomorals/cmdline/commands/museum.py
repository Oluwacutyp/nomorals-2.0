"""``nm museum`` — the Museum census from the console (wave 227:
delegates to the one composed ``museum_query``).

The console twin of chat /museum (``agents/partner/runtime_meta.py:
_control_museum``) over the same ``nomorals.museum.Museum``: bare
``nm museum`` prints the census, ``nm museum <shelf>`` prints one
shelf, ``nm museum find <id>`` prints one card. The Museum is built
from the same roots as the ``museum_census`` tool (``books/tools.py:
_museum``) — ApkForge root, library, character + learn stores,
TrendOps root, downloads root, archives root, museum store root — so
the console census and the chat census can never disagree about what
exists. The character/learn stores are rooted explicitly at the
context home (the tool's defaults resolve to the same
``<home>/characters`` when the home is the Devon home), so a test
home stays a test home. ``nm museum send <id>`` is refused in words
with chat's exact wording: sending needs a live chat. ``nm museum
search/zip/unzip/attach/companions/cite`` are the console twins of
the same chat verbs, over the same Museum.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["_cmd_museum"]


def _home_path(context: Any) -> Path | None:
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(settings, "home", None)
    return Path(home) if home else None


def _museum(context: Any) -> Any:
    """The one Museum construction site on the console — the twin of
    ``books/tools.py: _museum``."""
    from ...agents.apkforge.project import apkforge_dir
    from ...agents.kg import KnowledgeGraph
    from ...books.library import Library
    from ...characters.learn import LearnStore
    from ...characters.store import CharacterStore
    from ...files.exhibit import files_exhibitor
    from ...files.store import FileStore
    from ...media.trendclip.exhibitor import trendclip_exhibitor
    from ...media.trendops.editor import DEFAULT_ROOT as _trendops_root
    from ...museum import Museum

    home = _home_path(context)
    settings = getattr(context, "settings", None)
    resolve = getattr(settings, "resolve", None)
    if callable(resolve):
        downloads = resolve("data/downloads")
        museum_root = resolve("museum")
        archives = (Path(getattr(settings, "workspace_dir", "")
                         or resolve("workspace")) / "archives")
        trendclip = resolve("trendclip")
    elif home is not None:
        downloads = home / "data" / "downloads"
        museum_root = home / "museum"
        archives = home / "workspace" / "archives"
        trendclip = home / "trendclip"
    else:
        downloads = museum_root = archives = trendclip = None
    # Characters resolve the same way as at the tool site: the default
    # stores (NOMORALS_DATA_DIR/characters, else ~/.nomorals) — NOT
    # home/"characters", which is a different directory whenever the
    # data dir is set, and made the console census drop the whole
    # characters shelf while the chat census kept it.
    db = getattr(context, "db", None)
    museum = Museum(
        apk_root=str(apkforge_dir(context)),
        library=Library(context),
        char_store=CharacterStore(),
        learn_store=LearnStore(),
        trendops_root=_trendops_root,
        downloads_root=downloads,
        archives_root=archives,
        museum_root=museum_root,
        knowledge_graph=(KnowledgeGraph(db) if db is not None else None))
    museum.register_exhibitor(
        "files", lambda: files_exhibitor(FileStore(context)))
    if archives is not None:
        # The personal vault (workspace/data/social/personal, the
        # runtime's construction) — same shelf as the chat census.
        from ...museum import vault_exhibitor
        from ...social.personal import PersonalVault

        vault_root = (Path(archives).parent / "data" / "social"
                      / "personal")
        museum.register_exhibitor(
            "vault",
            lambda: vault_exhibitor(PersonalVault(vault_root)))
    if trendclip is not None:
        museum.register_exhibitor(
            "trendclip",
            lambda: trendclip_exhibitor(trendclip))
    if db is not None:
        # Saved artifacts — same shelf as the chat census.
        from ...museum import artifacts_exhibitor
        from ...storage.artifacts import ArtifactStore
        from ...storage.blob import BlobStore

        db_path = getattr(db, "path", None)
        blob_dir = (Path(db_path).parent / "blobs" if db_path
                    else Path("data/blobs"))
        museum.register_exhibitor(
            "artifacts",
            lambda: artifacts_exhibitor(
                ArtifactStore(db, BlobStore(db, blob_dir))))
    return museum


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _cmd_museum(args: argparse.Namespace, context: Any) -> int:
    """``nm museum [census|status|shelves|actions|health|<shelf>|
    find <id>|search <words>|send <id>|zip <id>|unzip <id>|
    attach <slug> <id> [note]|detach <slug> <id>|
    companions <slug>|cite <slug>]`` — wave 227: every verb
    delegates to ``museum_query`` over the rich census museum,
    legacy text/JSON shapes kept."""
    from ...museum.query import museum_query

    action = getattr(args, "museum_action", None)
    rest = list(getattr(args, "museum_rest", None) or [])
    as_json = bool(getattr(args, "json", False))
    if action is not None and not isinstance(action, str):
        return _usage_error("museum: action must be a string")
    if any(not isinstance(w, str) for w in rest):
        return _usage_error("museum: arguments must be strings")
    verb = (action or "census").strip().lower()

    def query(qaction: str, **fields: Any) -> dict[str, Any]:
        try:
            museum = _museum(context)
        except Exception:  # noqa: BLE001 - named, no path echo
            return {"ok": False, "error": "museum unavailable",
                    "error_kind": "unavailable"}
        return museum_query(qaction, museum=museum,
                            limit=1_000_000, **fields)

    def emit(out: dict[str, Any], legacy: Any = None) -> int:
        if as_json:
            print(json.dumps(legacy if legacy is not None else out,
                             indent=2, default=str))
        else:
            print(out.get("reply") or "museum: done")
        return 0 if out.get("ok") else 2

    if verb in ("census", "all"):
        out = query("census", shelf=rest[0] if rest else "")
        if out.get("unknown_shelf"):
            return _unknown_shelf(out, rest[0], as_json)
        legacy = {"artifacts": out.get("artifacts", []),
                  "by_shelf": out.get("by_shelf", {}),
                  "count": out.get("census_count", 0),
                  "errors": out.get("errors") or {}}
        if rest:
            legacy["shelf"] = rest[0].strip().lower()
        if as_json:
            print(json.dumps(legacy, indent=2, default=str))
            return 0 if out.get("ok") else 2
        print(out.get("card_text") or "museum is empty")
        return 0 if out.get("ok") else 2
    if verb in ("status", "shelves", "hall", "actions", "help",
                "health", "home"):
        return emit(query(verb))
    if verb in ("find", "show", "open"):
        if not rest:
            return _usage_error(
                "usage: nm museum find <id> — nm museum lists the cards "
                "and their ids")
        out = query("show", ref=rest[0])
        if not out.get("ok"):
            return _usage_error(
                f"no single card matches {rest[0]!r} — nm museum lists "
                "them, use the full id"
                if out.get("error_kind") == "not_found"
                else f"museum find: {out.get('error')}")
        card = out["card"]
        if as_json:
            print(json.dumps({"card": card}, indent=2, default=str))
            return 0
        sub = {"artifacts": [card], "by_shelf": {card["shelf"]: 1},
               "count": 1, "errors": {}}
        print(_museum(context).render(sub))
        return 0
    if verb == "search":
        if not rest:
            return _usage_error(
                "usage: nm museum search <words> — find artifacts by "
                "name, kind, or date")
        out = query("search", query=" ".join(rest))
        legacy = {"artifacts": out.get("artifacts", []),
                  "by_shelf": out.get("by_shelf", {}),
                  "count": out.get("census_count", 0),
                  "errors": out.get("errors") or {},
                  "card_text": out.get("card_text", "")}
        if as_json:
            print(json.dumps(legacy, indent=2, default=str))
            return 0 if out.get("ok") else 2
        print(out.get("card_text") or out.get("error") or "no match")
        return 0 if out.get("ok") else 2
    if verb in ("zip", "unzip"):
        if not rest:
            return _usage_error(
                f"usage: nm museum {verb} <id> — "
                + ("pack one card into the museum store"
                   if verb == "zip" else
                   "unpack a zip card into the museum store"))
        out = query(verb, ref=rest[0],
                    dest_name=rest[1] if len(rest) > 1 else "")
        if not out.get("ok"):
            return _usage_error(f"museum {verb}: {out.get('error')}")
        return emit(out, legacy=out["entry"])
    if verb in ("attach", "detach"):
        if len(rest) < 2:
            return _usage_error(
                f"usage: nm museum {verb} <book slug> <artifact id>"
                + (" [note]" if verb == "attach" else ""))
        out = query(verb, slug=rest[0], ref=rest[1],
                    **({"note": " ".join(rest[2:])}
                       if verb == "attach" else {}))
        if not out.get("ok"):
            return _usage_error(f"museum {verb}: {out.get('error')}")
        return emit(out, legacy=out["entry"])
    if verb == "companions":
        if not rest:
            return _usage_error(
                "usage: nm museum companions <book slug>")
        out = query("companions", slug=rest[0])
        return emit(out, legacy={
            "book": rest[0],
            "companions": out.get("companions", [])})
    if verb == "cite":
        if not rest:
            return _usage_error("usage: nm museum cite <book slug>")
        out = query("cite", slug=rest[0])
        return emit(out, legacy={
            "book": rest[0], "artifacts": out.get("artifacts", []),
            "count": out.get("cited_count", 0),
            "missing": out.get("missing", [])})
    if verb == "send":
        if not rest:
            return _usage_error(
                "usage: nm museum send <id> — nm museum lists the "
                "cards and their ids")
        print("send needs a live chat — run /museum send from "
              "a chat, not the console")
        return 0

    # Anything else is a shelf name, as in chat.
    out = query("shelf", shelf=verb)
    if out.get("unknown_shelf"):
        return _unknown_shelf(out, verb, as_json)
    legacy = {"artifacts": out.get("artifacts", []),
              "by_shelf": out.get("by_shelf", {}),
              "count": out.get("census_count", 0),
              "errors": {}, "shelf": verb}
    if as_json:
        print(json.dumps(legacy, indent=2, default=str))
        return 0 if out.get("ok") else 2
    print(out.get("card_text") or "museum is empty")
    return 0 if out.get("ok") else 2


def _unknown_shelf(out: dict[str, Any], shelf: str,
                   as_json: bool) -> int:
    """Legacy unknown-shelf shape: named in words, exit 0."""
    by_shelf = out.get("by_shelf") or {}
    known = ", ".join(sorted(by_shelf))
    text = (f"no shelf {shelf.strip().lower()!r} in the museum"
            + (f" — shelves: {known}" if known
               else " — the museum is empty"))
    if as_json:
        print(json.dumps(
            {"artifacts": [], "by_shelf": by_shelf, "count": 0,
             "errors": out.get("errors") or {},
             "shelf": shelf.strip().lower(),
             "unknown_shelf": True}, indent=2, default=str))
        return 0
    print(text)
    return 0
