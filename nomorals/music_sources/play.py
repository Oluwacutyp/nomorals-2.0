"""Registry-backed /play path: search → resolve → download → enrich.

``play_via_registry`` is the spine that connects the music registry
to playback. Every step is injected, so the function is testable
without network and honest without wiring:

* ``search_fn(query)`` — metadata search, returns candidate mappings
  (each optionally naming a ``source_id``). No search wired →
  ``status="no_search"`` with the registry-browsing hint, never a
  fabricated candidate.
* ``download_fn(source, query)`` — defaults to
  :func:`downloader.download` with no fetcher (plan-only). A caller
  may inject a real fetcher-backed download.
* ``enrich_chain`` — an :class:`enrichment.EnrichmentChain`; without
  one, enrichment is recorded as ``missing`` and playback proceeds
  with the download result alone.

Production call sites (``/play registry``, ``/music registry-play``)
inject the real resolver/downloader steps via :mod:`.live` — the
unwired defaults above remain only as the honest floor for callers
that wire nothing.

Every :class:`PlayResult` carries the source's licence label and its
quality ceiling — licence is shown on every /play result, never
hidden. Purchase sources resolve to a checkout plan, never to a
claimed download.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .downloader import DownloadResult, download as _download
from .enrichment import EnrichmentChain, EnrichmentResult
from .registry import MusicSource, by_class, by_id

__all__ = ["PlayResult", "play_via_registry", "registry_play_text",
           "play_many"]


@dataclass
class PlayResult:
    query: str
    status: str = ""  # ready | plan_only | checkout | no_search | no_source | error
    source_id: Optional[str] = None
    source_name: str = ""
    licence: str = ""
    quality_ceiling: str = ""
    detail: str = ""
    download: Optional[DownloadResult] = None
    enrichment: Optional[EnrichmentResult] = None
    candidates: List[Dict[str, Any]] = field(default_factory=list)


def play_via_registry(
    query: str,
    *,
    search_fn: Optional[Callable[[str], Any]] = None,
    download_fn: Optional[Callable[[MusicSource, str], DownloadResult]] = None,
    enrich_chain: Optional[EnrichmentChain] = None,
    source_id: Optional[str] = None,
    registry: Any = None,
) -> PlayResult:
    """Registry play with true-label department learning.

    ready=success; checkout/plan_only/no_search=pending (owner or
    wiring still owes a step — never success, never failure);
    error/no_source=failure. The journey itself is
    :func:`_play_via_registry`.
    """
    import time as _time

    started = _time.perf_counter()
    result = _play_via_registry(
        query, search_fn=search_fn, download_fn=download_fn,
        enrich_chain=enrich_chain, source_id=source_id,
        registry=registry)
    from ._learning import record

    latency = (_time.perf_counter() - started) * 1000
    if result.status == "ready":
        record("play", True, detail=result.source_id or "",
               latency_ms=latency)
    elif result.status in ("checkout", "plan_only", "no_search"):
        record("play", False,
               detail=f"{result.status}: {result.source_id or '-'}",
               latency_ms=latency, status="pending")
    else:
        record("play", False,
               detail=f"{result.status}: {result.detail}",
               latency_ms=latency,
               status="errored" if result.status == "error" else None)
    return result


def play_many(queries: List[str], *, workers: Optional[int] = None,
              owner: bool = False, **kwargs: Any) -> List[PlayResult]:
    """Play-resolve many queries IN PARALLEL on priority lanes.

    Different queries/groups never wait on each other; the same
    query is per-key FIFO. Input order preserved.
    """
    rows = list(queries)
    if len(rows) <= 1:
        return [play_via_registry(q, **kwargs) for q in rows]
    from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor

    with PriorityLaneExecutor(
            workers=workers,
            thread_name_prefix="nm-music-play",
            work_kind="io") as lanes:
        futures = [lanes.submit(
            lambda q=q: play_via_registry(q, **kwargs),
            priority=INTERACTIVE if owner else STANDARD,
            key=f"play:{q}") for q in rows]
        return [future.result() for future in futures]


def _play_via_registry(
    query: str,
    *,
    search_fn: Optional[Callable[[str], Any]] = None,
    download_fn: Optional[Callable[[MusicSource, str], DownloadResult]] = None,
    enrich_chain: Optional[EnrichmentChain] = None,
    source_id: Optional[str] = None,
    registry: Any = None,
) -> PlayResult:
    """Resolve ``query`` through the registry to a playable/downloadable result.

    ``registry`` (AA-57) is the ONE media source registry: when one
    is in reach, the legal rows' persisted health is CONSULTED in
    selection — a source the registry has stood down / disabled /
    marked dead is skipped in candidate and fallback selection, and
    an explicit ``source_id`` naming one fails fast with the health
    state named — and every real download outcome is recorded back
    into it.  With no registry, behaviour is exactly the pre-AA-57
    behaviour."""
    q = (query or "").strip()
    if not q:
        return PlayResult(query=query, status="error", detail="empty query")
    bridge = None
    if registry is not None:
        from . import registry_bridge as bridge
        bridge.ensure_music_sources(registry)
    # 1. Source selection: explicit id wins, else search, else metadata fallback.
    source: Optional[MusicSource] = None
    candidates: List[Dict[str, Any]] = []
    if source_id:
        source = by_id(source_id)
        if source is None:
            return PlayResult(query=q, status="no_source",
                              detail=f"unknown music source {source_id!r}")
        if bridge is not None \
                and not bridge.is_source_usable(registry, source.id):
            health = bridge.source_health(registry, source.id) or {}
            return PlayResult(
                query=q, status="error", source_id=source.id,
                source_name=source.name, licence=source.licence,
                quality_ceiling=source.quality_ceiling,
                detail=(
                    f"music source {source.id!r} is not usable — the "
                    f"source registry has it {health.get('health', '?')} "
                    "on recorded play outcomes; pick another source"))
    elif search_fn is not None:
        try:
            found = search_fn(q)
        except Exception as exc:  # noqa: BLE001 — search failure is data
            return PlayResult(query=q, status="error",
                              detail=f"search failed: {type(exc).__name__}: {exc}")
        if isinstance(found, dict):
            candidates = [found]
        elif isinstance(found, list):
            candidates = [c for c in found if isinstance(c, dict)]
        for candidate in candidates:
            named = candidate.get("source_id") or candidate.get("source")
            if isinstance(named, str) and by_id(named) is not None:
                picked = by_id(named)
                if bridge is not None and not bridge.is_source_usable(
                        registry, picked.id):
                    continue  # stood down on real outcomes — next
                source = picked
                break
        if source is None and candidates:
            # Candidate names no (usable) registry source — fall back
            # to the first usable metadata source so the licence
            # ladder still applies.
            metas = by_class("metadata")
            if bridge is not None:
                usable = [m for m in metas if bridge.is_source_usable(
                    registry, m.id)]
                source = usable[0] if usable else None
                if source is None and metas:
                    return PlayResult(
                        query=q, status="error",
                        detail=("every metadata music source is stood "
                                "down in the source registry on recorded "
                                "play outcomes"))
            else:
                source = metas[0] if metas else None
    else:
        return PlayResult(
            query=q, status="no_search",
            detail=(
                "no metadata search wired — browse with "
                "`nm music sources` / `/music sources`, then "
                "`/play registry <query> --source <id>`."
            ),
        )
    if source is None:
        return PlayResult(query=q, status="no_source",
                          detail="no registry source resolved for this query")
    # 2. Download (plan or fetch) via the per-class downloader.
    if download_fn is not None:
        try:
            dl = download_fn(source, q)
        except Exception as exc:  # noqa: BLE001 — download failure is data
            if bridge is not None:
                bridge.record_play_outcome(
                    registry, source.id, False,
                    error_class="download_failed")
            return PlayResult(query=q, status="error", source_id=source.id,
                              source_name=source.name, licence=source.licence,
                              quality_ceiling=source.quality_ceiling,
                              detail=f"download failed: {type(exc).__name__}: {exc}",
                              candidates=candidates)
    else:
        dl = _download(source, query=q)
    # AA-57: a REAL download outcome lands in the registry — a
    # fetched file is a serve; a wired attempt that produced
    # nothing is a failure.  Plan-only / checkout results attempted
    # nothing against the source and record nothing.
    if bridge is not None and download_fn is not None:
        if dl.downloaded:
            bridge.record_play_outcome(registry, source.id, True)
        elif dl.action != "checkout":
            bridge.record_play_outcome(
                registry, source.id, False,
                error_class="download_empty")
    # 3. Enrichment (optional chain; missing chain = recorded, not fatal).
    enrichment: Optional[EnrichmentResult] = None
    if enrich_chain is not None:
        try:
            enrichment = enrich_chain.resolve(q)
        except Exception:  # noqa: BLE001 — enrichment never sinks playback
            enrichment = None
    if dl.action == "checkout":
        status = "checkout"
    elif dl.downloaded:
        status = "ready"
    else:
        status = "plan_only"
    return PlayResult(
        query=q, status=status, source_id=source.id, source_name=source.name,
        licence=source.licence, quality_ceiling=source.quality_ceiling,
        detail=dl.detail, download=dl, enrichment=enrichment,
        candidates=candidates,
    )


def registry_play_text(result: PlayResult) -> str:
    """Render a PlayResult for chat/CLI — licence always shown."""
    if result.status in ("error", "no_search", "no_source"):
        return f"🎵 {result.detail}"
    lines = [
        f"🎵 {result.query}",
        f"  source: {result.source_name} ({result.source_id})",
        f"  licence: {result.licence}",
    ]
    if result.quality_ceiling:
        lines.append(f"  quality: up to {result.quality_ceiling}")
    if result.status == "checkout":
        lines.append("  action: buy in the store — checkout plan, never auto-downloaded.")
    elif result.status == "ready":
        lines.append("  action: downloaded via wired fetcher — ready to play.")
        payload = result.download.payload \
            if result.download is not None else None
        if isinstance(payload, dict) and payload.get("path"):
            lines.append(f"  file: {payload['path']}")
    elif result.download is not None and result.download.attempted:
        lines.append("  action: download attempted — no route delivered the track.")
    else:
        lines.append("  action: plan only — no fetcher wired, nothing downloaded.")
    if result.detail:
        lines.append(f"  detail: {result.detail}")
    if result.enrichment is not None:
        missing = ", ".join(result.enrichment.missing) or "none"
        lines.append(f"  enrichment: missing steps: {missing}")
    return "\n".join(lines)
