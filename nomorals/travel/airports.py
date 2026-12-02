"""Airport → country mapping (IATA code → ISO 3166-1 alpha-2 country).

The data is NOT hand-written: ``data/airports_iata_country.csv`` was
generated from the OurAirports ``airports.csv`` dump (public domain —
"All data is released to the Public Domain, and comes with no guarantee
of accuracy or fitness for use", https://ourairports.com/data/).

- Canonical source: https://ourairports.com/data/airports.csv
- Fetched copy: https://raw.githubusercontent.com/davidmegginson/
  ourairports-data/main/airports.csv (the same file OurAirports
  publishes; upstream last modified Nov 6, 2026, fetched 2026-11-17)
- Source sha256:
  3d7eeb55961be0f1691e3420ec0e05d4a58be4597c61540511e3e838d7e486f9
- Coverage at generation: 86,371 dump rows → 9,053 distinct IATA codes
  → 239 countries, 0 rows dropped, 0 conflicting codes.
- Regeneration: ``travel/refresh.py`` — the monthly
  ``airport dataset refresh`` job fetches the canonical dump, rebuilds
  with the same rules, validates, atomically replaces the table, and
  invalidates the module cache; a failed fetch or validation leaves
  the old table in place. ``nm airports refresh`` runs it on demand.
  The refreshed table lives in the DATA HOME (``NM_HOME`` else
  ``~/.nomorals``), NOT next to this module: the CSV next to this
  module is the SEED the repo ships, and the loader below prefers
  the home table when one exists, falling back to the seed. A
  refresh that wrote the seed would dirty the working tree and the
  self-update gate (``os/verifiers.py`` ``GitCleanVerifier``) would
  refuse every update afterwards — that is the defect this split
  exists to prevent.
- Regeneration: ``generate_mapping.py`` in the lane verify dir
  (~/workspace/airportmap-verify/) — re-run it against a fresh dump
  and replace the CSV; every row stays traceable to a dataset row by
  its IATA code. (Kept as the original generator's record; the live
  refresh is ``travel/refresh.py``.)

Why this module exists: the itinerary builder's flights carry IATA
codes (LOS→LHR) while the visa layer answers from ISO country codes
(NG→GB). Before this mapping the builder could not call
``visa_needed`` at all without guessing countries from airports —
which the visa layer's never-guess contract forbids. The mapping is
the only bridge, and it only ever reports what the dataset says:
an IATA code the dataset does not know maps to nothing, and the
caller must report that as unknown, never invent a country.
"""

from __future__ import annotations

import csv
import os
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "AIRPORTS_DATA_PATH",
    "MAPPING_FILENAME",
    "airport_countries_count",
    "airport_country_count",
    "countries_for_route",
    "country_for_iata",
    "invalidate_cache",
    "lookup_iata",
    "refreshed_table_path",
]

#: The generated mapping, next to this module (same pattern as
#: ``nomorals/wisdom/data/manifest.json``). This is the SEED the repo
#: ships — the refresh never writes it (see ``refreshed_table_path``).
AIRPORTS_DATA_PATH = Path(__file__).parent / "data" / "airports_iata_country.csv"

#: The refreshed table's filename in the data home — the same name
#: as the seed, so the loader can prefer it by name.
MAPPING_FILENAME = "airports_iata_country.csv"


def _data_home() -> Path:
    """Data home, context-free: ``NM_HOME`` else ``~/.nomorals`` —
    the ``Settings.home`` default (the ``core/failure_store.py``
    idiom). No context is needed because the loaders run without
    one; on the owner's box this is his ``.nomorals`` home."""
    raw = os.environ.get("NM_HOME") or "~/.nomorals"
    return Path(raw).expanduser()


def refreshed_table_path(filename: str) -> Path:
    """Where a refreshed table lives: the data home, OUTSIDE the
    repo — never the tracked seed next to this module. A refresh
    that wrote the seed would dirty the working tree and the
    self-update gate would refuse every update afterwards."""
    return _data_home() / "data" / filename

_UNKNOWN_REASON = (
    "no airport with IATA code {code!r} in the airports data — "
    "the country is unknown, not guessed."
)

_cache: dict[str, str] | None = None


def _read_table(path: Path) -> dict[str, str]:
    """Read one mapping CSV. Empty on any failure — a missing or
    unreadable file degrades to 'unknown for everything', never
    raises."""
    mapping: dict[str, str] = {}
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                code = (row.get("iata_code") or "").strip().upper()
                country = (row.get("iso_country") or "").strip().upper()
                if len(code) == 3 and code.isalpha() \
                        and len(country) == 2 and country.isalpha():
                    mapping.setdefault(code, country)
    except Exception:  # noqa: BLE001 — data problems degrade, never raise
        _log.debug("airport country mapping unavailable", exc_info=True)
    return mapping


def _load() -> dict[str, str]:
    """Load the IATA→country mapping once. The refreshed home table
    wins when one exists; a missing or empty home table falls back
    to the shipped seed — the refresh writes complete validated
    tables, so a non-empty home table supersedes the seed whole,
    never merged (a merged seed could resurrect codes the refresh
    dropped)."""
    global _cache
    if _cache is not None:
        return _cache
    mapping = _read_table(refreshed_table_path(MAPPING_FILENAME))
    if not mapping:
        mapping = _read_table(AIRPORTS_DATA_PATH)
    _cache = mapping
    return mapping


def invalidate_cache() -> None:
    """Drop the cached mapping so the next lookup re-reads the CSV.

    Called by ``travel/refresh.py`` right after an atomic replace —
    without it the running process would keep serving the old table
    until restart.
    """
    global _cache
    _cache = None


def _normalise(iata: Any) -> str:
    if not isinstance(iata, str):
        return ""
    return iata.strip().upper()


def country_for_iata(iata: Any) -> str | None:
    """IATA code → ISO country code, or None when the dataset does not
    know the code. Never raises, never guesses."""
    code = _normalise(iata)
    if len(code) != 3 or not code.isalpha():
        return None
    return _load().get(code)


def lookup_iata(iata: Any) -> dict[str, Any]:
    """Full descriptor: ``{"known", "country", "reason"}``.

    ``known`` is False for unknown AND malformed codes; the reason
    names the code that could not be mapped, so the caller can report
    it honestly instead of inventing a country.
    """
    code = _normalise(iata)
    country = country_for_iata(code)
    if country is None:
        shown = code if code else str(iata)
        return {"known": False, "country": None,
                "reason": _UNKNOWN_REASON.format(code=shown)}
    return {"known": True, "country": country, "reason": ""}


def countries_for_route(
        origin_iata: Any,
        destination_iata: Any) -> tuple[str | None, str | None, list[str]]:
    """Map both ends of a route at once.

    Returns ``(origin_country, destination_country, unmapped)`` where
    ``unmapped`` lists every IATA code the dataset does not know, in
    route order. Empty list means both ends mapped.
    """
    origin = country_for_iata(origin_iata)
    destination = country_for_iata(destination_iata)
    unmapped: list[str] = []
    if origin is None:
        unmapped.append(_normalise(origin_iata))
    if destination is None:
        unmapped.append(_normalise(destination_iata))
    return origin, destination, unmapped


def airport_country_count() -> int:
    """How many IATA codes the loaded mapping knows."""
    return len(_load())


def airport_countries_count() -> int:
    """How many distinct countries the loaded mapping covers."""
    return len(set(_load().values()))
