"""Real domain adapters — consumer item shapes -> descriptor axes.

The built-in adapters in :mod:`nomorals.preferences.adapters` are pure
descriptor passthroughs: they only read items that already carry axis
keys.  Real consumers don't hand over axis dicts — music hands over
``Track`` objects / ambiguous-choice rows (``genre``, ``year``), search
hands over ``SearchResult`` hits (``source``, ``type``, ``timestamp``),
media hands over spec dicts, books hand over catalogue dicts.  These
adapters translate those shapes into the descriptor axes so learned
taste can actually be read back by the subsystems that produced the
candidates.

Rules (same as the passthroughs):

* **No taste baked in.** Adapters only name what an item *is*
  (its genre, its era), never whether that is good.
* **Superset of the passthrough.** An item already carrying axis keys
  (``{"genre": "afrobeats"}``, ``axis:value`` tags, nested containers)
  extracts exactly as before; translation only *adds* axes the
  passthrough could not see (``year: 2019`` -> ``era: 2010s``).
* **Honest empties.** Unknown fields stay absent; nothing is guessed
  from titles or free text.

:func:`ensure_domain_adapters` registers them into the existing
adapter registry (idempotent); the preferences service and the reader
call it at init, so ``record_signal`` / ``score_item`` pick them up
through the normal ``get_adapter`` path.

Only the standard library is imported; consumer objects are read
duck-typed (attributes or dict keys), never imported.
"""

from __future__ import annotations

import datetime
import threading
from typing import Any

from .adapters import DescriptorAdapter, get_adapter, register_adapter
from .store import DOMAIN_DESCRIPTORS, extract_axis_values

__all__ = [
    "MusicAdapter", "MediaAdapter", "SearchAdapter", "BooksAdapter",
    "ensure_domain_adapters", "DOMAIN_ADAPTERS",
]


def _get(item: Any, *names: str) -> Any:
    """First non-empty attribute / dict value among ``names``."""
    for name in names:
        if isinstance(item, dict):
            value = item.get(name)
        else:
            value = getattr(item, name, None)
        if value not in (None, "", [], {}):
            return value
    return None


def _decade(year: Any) -> str:
    """``2019`` / ``"2019-05"`` -> ``"2010s"``; unknown -> ``""``."""
    text = str(year or "").strip()[:4]
    if len(text) == 4 and text.isdigit():
        return f"{text[:3]}0s"
    return ""


def _band(value: Any, cuts: tuple[tuple[float, str], ...],
          top: str) -> str:
    """Numeric value -> band label; unparseable -> ``""``."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    for limit, label in cuts:
        if number < limit:
            return label
    return top


class _TranslatingAdapter(DescriptorAdapter):
    """Passthrough extraction plus shape translation for one domain."""

    def translate(self, item: Any) -> dict[str, Any]:
        """Extra axis values read from the consumer's own shape."""
        return {}

    def extract(self, item: Any) -> dict[str, list[str]]:
        base = extract_axis_values(item, self.domain) \
            if isinstance(item, dict) else {}
        extra = self.translate(item)
        if extra:
            merged = dict(item) if isinstance(item, dict) else {}
            for axis, value in extra.items():
                merged.setdefault(axis, value)
            for axis, values in extract_axis_values(
                    merged, self.domain).items():
                bucket = base.setdefault(axis, [])
                for value in values:
                    if value not in bucket:
                        bucket.append(value)
        return base


class MusicAdapter(_TranslatingAdapter):
    """Track / ambiguous-row / candidate dict -> music axes.

    Reads ``genre``, ``language``, ``mood`` directly, derives ``era``
    from ``year``, and bands numeric ``energy`` (0..1) / ``tempo``
    (bpm) when a source measured them.  Artist/title are identity,
    not taste axes, and are deliberately not learned.
    """

    def __init__(self) -> None:
        super().__init__("music")

    def translate(self, item: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        extra = _get(item, "extra")
        extra = extra if isinstance(extra, dict) else {}

        def pick(*names: str) -> Any:
            value = _get(item, *names)
            if value is None:
                for name in names:
                    if extra.get(name) not in (None, ""):
                        return extra[name]
            return value

        genre = pick("genre")
        if genre:
            out["genre"] = genre
        language = pick("language", "lang")
        if language:
            out["language"] = language
        mood = pick("mood")
        if mood:
            out["mood"] = mood
        era = _decade(pick("year", "release_year", "released"))
        if era:
            out["era"] = era
        energy = pick("energy")
        if isinstance(energy, (int, float)) and not isinstance(energy, bool):
            out["energy"] = _band(
                energy, ((0.35, "low"), (0.7, "mid")), "high")
        elif energy:
            out["energy"] = energy
        tempo = pick("tempo", "bpm")
        if isinstance(tempo, (int, float)) and not isinstance(tempo, bool):
            out["tempo"] = _band(
                tempo, ((80, "slow"), (105, "mid"), (135, "fast")),
                "veryfast")
        elif tempo:
            out["tempo"] = tempo
        return out


class MediaAdapter(_TranslatingAdapter):
    """Media spec / pick dict -> media axes (genre/format/language/era/mood)."""

    def __init__(self) -> None:
        super().__init__("media")

    def translate(self, item: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for axis, names in (("genre", ("genre", "style")),
                            ("format", ("format", "kind", "media_type",
                                        "type")),
                            ("language", ("language", "lang")),
                            ("mood", ("mood",))):
            value = _get(item, *names)
            if value:
                out[axis] = value
        era = _decade(_get(item, "year", "release_year"))
        if era:
            out["era"] = era
        return out


class SearchAdapter(_TranslatingAdapter):
    """SearchResult / hit dict -> search axes (source/type/language/era).

    ``era`` is the decade of the hit's timestamp — recency taste is
    learned as a decade preference, not a hard date filter.
    """

    def __init__(self) -> None:
        super().__init__("search")

    def translate(self, item: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        source = _get(item, "source")
        if source:
            out["source"] = source
        kind = _get(item, "type", "kind")
        if kind:
            out["type"] = kind
        provenance = _get(item, "provenance")
        if isinstance(provenance, dict):
            language = provenance.get("language") or provenance.get("lang")
            if language:
                out["language"] = language
        language = _get(item, "language", "lang")
        if language:
            out.setdefault("language", language)
        timestamp = _get(item, "timestamp")
        if isinstance(timestamp, (int, float)) and timestamp > 0:
            try:
                year = datetime.datetime.fromtimestamp(
                    float(timestamp), tz=datetime.timezone.utc).year
                era = _decade(year)
                if era:
                    out["era"] = era
            except (OverflowError, OSError, ValueError):
                pass
        return out


class BooksAdapter(_TranslatingAdapter):
    """Book catalogue dict -> books axes; ``length`` banded from pages."""

    def __init__(self) -> None:
        super().__init__("books")

    def translate(self, item: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for axis, names in (("genre", ("genre", "category")),
                            ("language", ("language", "lang")),
                            ("pace", ("pace",)),
                            ("mood", ("mood",))):
            value = _get(item, *names)
            if value:
                out[axis] = value
        era = _decade(_get(item, "year", "published_year", "published"))
        if era:
            out["era"] = era
        pages = _get(item, "pages", "page_count", "chapters")
        if isinstance(pages, (int, float)) and not isinstance(pages, bool):
            out["length"] = _band(
                pages, ((200, "short"), (450, "medium")), "long")
        elif pages:
            out["length"] = pages
        return out


#: Domain -> real adapter class.  Domains without a consumer shape yet
#: (food / travel / games / news) keep their passthrough adapter.
DOMAIN_ADAPTERS: dict[str, type[_TranslatingAdapter]] = {
    "music": MusicAdapter,
    "media": MediaAdapter,
    "search": SearchAdapter,
    "books": BooksAdapter,
}

_ENSURE_LOCK = threading.RLock()


def ensure_domain_adapters(*, force: bool = False) -> list[str]:
    """Register the real adapters into the existing registry.

    Idempotent and cheap (safe per call — it also heals the registry
    after a ``reset_adapters()``).  A custom adapter someone else
    registered for a domain is respected unless ``force`` — only the
    built-in passthrough (or our own class) is replaced.
    """
    # Locked: reader/service call this on hot paths from many lane
    # threads; two racers must not double-register or clobber a
    # custom adapter mid-check.
    with _ENSURE_LOCK:
        for domain, cls in DOMAIN_ADAPTERS.items():
            if domain not in DOMAIN_DESCRIPTORS:
                continue
            current = get_adapter(domain)
            if isinstance(current, cls) and not force:
                continue
            if force or current is None \
                    or type(current) is DescriptorAdapter:
                register_adapter(domain, cls())
    return sorted(DOMAIN_ADAPTERS)
