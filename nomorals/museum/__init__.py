"""The museum department — one complete corporation.

``core`` is the specialist bench (the census over every system,
the exhibitors, human-name search, zip/unzip a card, companions
and cite, the browsable renders). ``department`` is the
corporation around it: specialists registry, parallel pipeline
lanes, the :class:`MuseumIndex` snapshot store, metrics/health,
recovery, department learning/evolution, QA and the standalone
proof (``python -m nomorals.museum``). The failure ledger stays
in ``nomorals.museum_failures`` (a leaf other organs read).

Every name the old single module ``nomorals/museum.py`` exported
is re-exported here unchanged — ``from nomorals.museum import
Museum`` and friends keep working exactly as before.
"""

from __future__ import annotations

from .core import (
    MUSEUM_PAGE_SIZE,
    Museum,
    _dir_size,
    apkforge_exhibitor,
    artifacts_exhibitor,
    characters_exhibitor,
    downloads_exhibitor,
    knowledge_exhibitor,
    library_exhibitor,
    museum_card,
    museum_store_exhibitor,
    render_card_detail,
    render_hall,
    render_shelf_page,
    trendops_exhibitor,
    vault_exhibitor,
)
from .query import (
    MUSEUM_QUERY_ACTIONS,
    format_museum_query,
    museum_is_write,
    museum_query,
)
from .department import (
    SPECIALISTS,
    MuseumIndex,
    dedupe_cards,
    hash_cards,
    learning_stats,
    metrics,
    museum_health,
    parallel_map,
    qa_self_check,
    record_outcome,
    resolve_workers,
    self_proof,
    unzip_many,
    zip_many,
)

__all__ = [
    "MUSEUM_PAGE_SIZE",
    "MUSEUM_QUERY_ACTIONS",
    "format_museum_query",
    "museum_is_write",
    "museum_query",
    "Museum",
    "MuseumIndex",
    "SPECIALISTS",
    "apkforge_exhibitor",
    "artifacts_exhibitor",
    "characters_exhibitor",
    "dedupe_cards",
    "downloads_exhibitor",
    "hash_cards",
    "knowledge_exhibitor",
    "learning_stats",
    "library_exhibitor",
    "metrics",
    "museum_card",
    "museum_health",
    "museum_store_exhibitor",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "render_card_detail",
    "render_hall",
    "render_shelf_page",
    "resolve_workers",
    "self_proof",
    "trendops_exhibitor",
    "unzip_many",
    "vault_exhibitor",
    "zip_many",
]
