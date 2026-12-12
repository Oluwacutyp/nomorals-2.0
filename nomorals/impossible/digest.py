"""Always-on digest — the idle-driven tick, budgeted, question-led.

Pattern mirrors autonomy/coordinator.py (idle-driven ticks, budget plan,
backoff) without duplicating it: the digest runs ONE tick per call, reads
open problems from the queue, ingests prior art for the most-ready problem,
runs a transfer search, and records progress. No motor, no hoarding:
ingest to answer, not to hoard. A problem worked N cycles with no delta
goes cold (see attempt.AttemptQueue.mark_cold).

Budget: max_seconds + max_problems per tick. Profile-gating happens at the
caller (power/ budgets) — this module never deletes capability for a small
device, it just does less per tick.

Two additions make the reader actually live (2026-12-07): every digestion
pass is SHELVED into the Library via an injected ``shelve_fn`` (the tick
used to discard the hits it had really fetched, keeping only counts), and
a STANDING pass reads two rotating topics per tick even with an empty
queue — otherwise a fresh box reads nothing, ever.
"""

from __future__ import annotations

import inspect
import logging
import time
from datetime import UTC, datetime

from ..scheduler.ensure import ensure_job
from .attempt import AttemptQueue
from .ledger import HonestyLedger
from .sources import infer_domains, normalize_domain

_log = logging.getLogger(__name__)

#: Standing reading list: the reader reads these even with an empty queue.
#: Two per tick, rotating by day of year, so the Library grows on its own.
STANDING_TOPICS: tuple[tuple[str, str], ...] = (
    ("physics", "room-temperature superconductors"),
    ("physics", "quantum entanglement applications"),
    ("chemistry", "green hydrogen catalysts"),
    ("chemistry", "solid-state battery electrolytes"),
    ("biology", "CRISPR gene therapy clinical results"),
    ("biology", "photosynthesis efficiency"),
    ("materials", "perovskite solar cells"),
    ("energy", "fusion energy breakeven"),
    ("healthcare", "mRNA vaccine advances"),
    ("computer_science", "quantum error correction"),
)

_EVERY_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _standing_topics_today(count: int = 2) -> list[tuple[str, str]]:
    day = datetime.now(UTC).timetuple().tm_yday
    start = (day * count) % len(STANDING_TOPICS)
    return [STANDING_TOPICS[(start + i) % len(STANDING_TOPICS)]
            for i in range(count)]


def _every_seconds(spec: str) -> float | None:
    """Seconds for an ``"every <n><unit>"`` spec; None for anything else."""
    parts = (spec or "").split()
    if len(parts) != 2 or parts[0] != "every":
        return None
    raw = parts[1]
    if not raw or raw[-1] not in _EVERY_UNITS:
        return None
    try:
        return float(raw[:-1]) * _EVERY_UNITS[raw[-1]]
    except ValueError:
        return None


def _accepts(fn, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _digest_scoped(digestion_fn, topic: str, domains: list[str]) -> dict:
    """Read only the sources of the topic's domains when the digestion
    function supports scoping (the real digest_sources does). Domain-
    blind reading — every topic across all 14 free sources — polluted
    the Library and burned the tick budget on irrelevant fetches."""
    if domains and _accepts(digestion_fn, "domains"):
        return digestion_fn(topic, domains=domains)
    return digestion_fn(topic)


def _shelve_scoped(shelve_fn, *, claim_id, problem, digest_result,
                   domain: str | None):
    """Shelve under the TOPIC's domain, not the source's first registry
    domain (an arXiv hit on a chemistry topic is chemistry knowledge)."""
    if domain and _accepts(shelve_fn, "domain"):
        return shelve_fn(claim_id=claim_id, problem=problem,
                         digest_result=digest_result, domain=domain)
    return shelve_fn(claim_id=claim_id, problem=problem,
                     digest_result=digest_result)


def digest_tick(queue: AttemptQueue | None = None, ledger: HonestyLedger | None = None,
                max_seconds: float = 60.0, max_problems: int = 2,
                prior_art_fn=None, digestion_fn=None, shelve_fn=None,
                standing_topics: list[tuple[str, str]] | None = None) -> dict:
    """One always-on tick. Returns what moved (problems moved, not docs ingested)."""
    started = time.time()
    queue = queue or AttemptQueue()
    ledger = ledger or HonestyLedger()
    moved: list[dict] = []
    sources_read_all: list[str] = []
    shelved_total = 0
    open_items = [i for i in queue.queue("open")]
    for item in open_items[:max_problems]:
        if time.time() - started > max_seconds:
            break
        entry = ledger.get(item["claim_id"])
        before = len((entry or {}).get("attempts", []))
        # Digest: fresh prior-art pass for this open problem.
        if prior_art_fn is not None:
            try:
                art = prior_art_fn(item["problem"])
                new_hits = sum(1 for v in (art.get("results") or {}).values()
                               for r in v if r.get("status") == "found")
            except Exception as exc:  # noqa: BLE001 — digest must never crash the idle loop
                new_hits = 0
                art = {"summary": f"prior-art pass failed: {exc}"}
        else:
            art = {"summary": "no prior-art function wired — tick skipped ingestion"}
            new_hits = 0
        # Knowledge digestion: read the standing sources registry for this
        # problem (question-led), not just prior art for the exact problem.
        digestion_sources: list[str] = []
        digestion_hits = 0
        digestion_summary = ""
        if digestion_fn is not None:
            try:
                problem_domains = infer_domains(item["problem"])
                dig = _digest_scoped(digestion_fn, item["problem"],
                                     problem_domains)
                digestion_sources = list(dig.get("sources_read") or [])
                digestion_hits = sum(1 for v in (dig.get("results") or {}).values()
                                     for r in v if r.get("status") == "found")
                digestion_summary = dig.get("summary", "")
                ledger.record_digestion(item["claim_id"], digestion_sources,
                                        digestion_hits, digestion_summary)
                # Shelve what was really read — the old tick discarded the
                # hits and kept only counts, so nothing was retrievable.
                if shelve_fn is not None and digestion_hits:
                    try:
                        out = _shelve_scoped(
                            shelve_fn, claim_id=item["claim_id"],
                            problem=item["problem"], digest_result=dig,
                            domain=(problem_domains[0]
                                    if problem_domains else None))
                        shelved_total += (out or {}).get("shelved", 0)
                    except Exception as exc:  # noqa: BLE001 — shelving never breaks a tick
                        _log.warning("impossible shelving failed for %s: %s",
                                     item["claim_id"], exc)
            except Exception as exc:  # noqa: BLE001 — digest must never crash the idle loop
                digestion_summary = f"digestion pass failed: {exc}"
        sources_read_all.extend(s for s in digestion_sources if s not in sources_read_all)
        after = len((ledger.get(item["claim_id"]) or {}).get("attempts", []))
        delta = (new_hits > 0) or (digestion_hits > 0) or (after != before)
        if delta:
            moved.append({"claim_id": item["claim_id"], "problem": item["problem"],
                          "new_prior_art_hits": new_hits,
                          "prior_art_summary": art.get("summary", ""),
                          "digestion_sources": digestion_sources,
                          "digestion_hits": digestion_hits,
                          "digestion_summary": digestion_summary})
        else:
            # No delta this cycle — count toward dormancy.
            item["cycles_no_delta"] = item.get("cycles_no_delta", 0) + 1
            if item["cycles_no_delta"] >= 3:
                queue.mark_cold(item["claim_id"], cycles=item["cycles_no_delta"])
    # Standing pass: the reader reads even with an empty queue. Two topics
    # per tick, rotating by day, inside the same budget — the Library grows
    # on its own, so the brain has digested knowledge to retrieve before
    # anyone asks a question.
    standing: list[dict] = []
    topics = standing_topics if standing_topics is not None else _standing_topics_today()
    for domain, topic in topics:
        if time.time() - started > max_seconds:
            standing.append({"domain": domain, "topic": topic, "hits": 0,
                             "sources": [], "skipped": "budget"})
            continue
        if digestion_fn is None:
            standing.append({"domain": domain, "topic": topic, "hits": 0,
                             "sources": [],
                             "skipped": "no digestion function wired"})
            continue
        try:
            domain = normalize_domain(domain)
            dig = _digest_scoped(digestion_fn, topic, [domain])
            sources = list(dig.get("sources_read") or [])
            hits = sum(1 for v in (dig.get("results") or {}).values()
                       for r in v if r.get("status") == "found")
            shelved = 0
            if shelve_fn is not None and hits:
                try:
                    out = _shelve_scoped(
                        shelve_fn, claim_id=f"standing:{domain}:{topic}",
                        problem=topic, digest_result=dig, domain=domain)
                    shelved = (out or {}).get("shelved", 0)
                except Exception as exc:  # noqa: BLE001 — shelving never breaks a tick
                    _log.warning("impossible standing shelving failed for %s: %s",
                                 topic, exc)
            shelved_total += shelved
            sources_read_all.extend(s for s in sources if s not in sources_read_all)
            standing.append({"domain": domain, "topic": topic, "hits": hits,
                             "sources": sources, "shelved": shelved})
        except Exception as exc:  # noqa: BLE001 — digest must never crash the idle loop
            standing.append({"domain": domain, "topic": topic, "hits": 0,
                             "sources": [],
                             "skipped": f"digestion failed: {exc}"})
    return {"tick_seconds": round(time.time() - started, 2),
            "problems_checked": min(len(open_items), max_problems),
            "problems_moved": moved,
            "digestion_sources_read": sources_read_all,
            "digestion_shelved": shelved_total,
            "standing": standing,
            "metric": "problems moved (not documents ingested)"}


def ensure_impossible_digest_job(scheduler, spec: str = "every 6h") -> dict | None:
    """Register the durable Impossible digest job (idempotent by name).

    The job fires the ``__impossible_digest_tick__`` tool (registered in
    tools/autonomy.py), which runs one digest tick and shelves what it
    reads into the Library. ``routine=True``: quiet bookkeeping, no owner
    page per tick. A job with a stale spec is replaced so a changed
    cadence actually lands. Never raises: returns None on failure.
    """
    try:
        return ensure_job(scheduler,
            name="impossible digest",
            spec=spec,
            payload_kind="tool",
            payload={"tool": "__impossible_digest_tick__", "args": {}},
            routine=True,
        )
    except Exception as exc:  # noqa: BLE001 - registration never breaks boot
        _log.warning("impossible digest job registration failed: %s", exc)
        return None


def register_with_coordinator(coordinator) -> dict:
    """Wire the digest tick into an IdleCoordinator-like object, if it
    supports tick registration. Returns what was wired (honest if none)."""
    for attr in ("register_tick", "add_tick", "subscribe_tick"):
        fn = getattr(coordinator, attr, None)
        if callable(fn):
            fn("impossible_digest", digest_tick)
            return {"wired": True, "via": attr}
    return {"wired": False,
            "reason": "Coordinator exposes no tick-registration hook — call digest_tick() from the idle loop directly."}
