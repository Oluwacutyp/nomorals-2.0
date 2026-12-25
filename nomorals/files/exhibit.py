"""The file class, exhibited in the Museum.

Shelved files join the Museum census through the same exhibitor seam
every other system uses: ``files_exhibitor`` returns one card per
shelved file (a File's own card — same shape, same sendable rule), and
``museum_with_files`` builds the Museum every other surface builds
(ApkForge root, library, character + learn stores, TrendOps root,
TrendClip, downloads, archives, museum store, the Impossible shelf)
with the files exhibitor registered alongside. The central
``books/tools.py: _museum`` carries the same files exhibitor — the
fold-in this module's docstring once left for "ship time" landed in
the museum lane, so the chat census and the file-class census agree.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .store import FileStore

__all__ = ["files_exhibitor", "museum_with_files"]


def files_exhibitor(store: FileStore) -> list[dict[str, Any]]:
    """One card per shelved file. A raising file contributes nothing
    and never kills the shelf — the census core's own rule."""
    cards: list[dict[str, Any]] = []
    for f in store.all_files():
        try:
            cards.append(f.to_card())
        except Exception:  # noqa: BLE001 — one bad file, not the shelf
            continue
    return cards


def _home_path(context: Any):
    settings = getattr(context, "settings", None)
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    if not home:
        return None
    from pathlib import Path

    return Path(home)


def museum_with_files(context: Any, store: FileStore | None = None,
                      ) -> Any:
    """The one Museum construction site for the file class — the twin
    of ``cmdline/commands/museum.py: _museum`` and
    ``books/tools.py: _museum``, plus the files exhibitor. Every site
    builds the SAME census now (apkforge, library, characters,
    TrendOps, TrendClip, downloads, archives, the museum store, the
    Impossible shelf, files) — the three sites can never disagree
    about what exists."""
    from ..agents.apkforge.project import apkforge_dir
    from ..agents.kg import KnowledgeGraph
    from ..books.library import Library
    from ..characters.learn import LearnStore
    from ..characters.store import CharacterStore
    from ..media.trendclip.exhibitor import trendclip_exhibitor
    from ..media.trendops.editor import DEFAULT_ROOT as _trendops_root
    from ..museum import Museum

    own = store or FileStore(context)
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
    # data dir is set, and made this census drop the whole characters
    # shelf while the chat census kept it.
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
        "files", lambda: files_exhibitor(own))
    if archives is not None:
        # The personal vault (workspace/data/social/personal, the
        # runtime's construction) — same shelf as the chat census.
        from ..museum import vault_exhibitor
        from ..social.personal import PersonalVault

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
        from ..museum import artifacts_exhibitor
        from ..storage.artifacts import ArtifactStore
        from ..storage.blob import BlobStore

        db_path = getattr(db, "path", None)
        blob_dir = (Path(db_path).parent / "blobs" if db_path
                    else Path("data/blobs"))
        museum.register_exhibitor(
            "artifacts",
            lambda: artifacts_exhibitor(
                ArtifactStore(db, BlobStore(db, blob_dir))))
    return museum
