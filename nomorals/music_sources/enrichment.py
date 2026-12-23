"""Enrichment chain: fingerprint -> AcoustID -> MusicBrainz -> one hop.

Every lookup is an injected callable. The chain never imports the
audio fingerprint module and never reaches for a network client on
its own. Callers wire real callables in; tests wire fakes in.

A missing step never raises: the step is recorded in ``steps`` with
status "missing" (or "error" when the callable raised) and its name
is added to ``missing`` on the result.

Layer 0: stdlib only. No imports from other packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

__all__ = ["EnrichmentResult", "EnrichmentChain"]

STEP_NAMES = (
    "fingerprint",
    "acoustid",
    "musicbrainz",
    "discogs",
    "audiodb",
    "cover_art",
    "acousticbrainz",
)


@dataclass
class EnrichmentResult:
    """Outcome of one resolve() call."""

    fingerprint: Any = None
    acoustid_id: Optional[str] = None
    musicbrainz_id: Optional[str] = None
    discogs: Any = None
    audiodb: Any = None
    cover_art: Any = None
    acousticbrainz: Any = None
    steps: list = field(default_factory=list)
    missing: list = field(default_factory=list)


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (str, list, dict, tuple, set)) and len(value) == 0:
        return True
    return False


def _pick_id(value: Any, keys: tuple) -> Optional[str]:
    """Pull an id string out of a plain string or a mapping."""
    if isinstance(value, str) and value != "":
        return value
    if isinstance(value, dict):
        for key in keys:
            found = value.get(key)
            if isinstance(found, str) and found != "":
                return found
    return None


class EnrichmentChain:
    """Resolve audio into enriched identity via injected callables.

    All callables are optional. Each takes one argument (the best
    key available at that step) and returns whatever its service
    yields: a string id, a mapping, or a richer payload.
    """

    def __init__(
        self,
        fingerprint_fn: Optional[Callable[[Any], Any]] = None,
        acoustid_fn: Optional[Callable[[Any], Any]] = None,
        musicbrainz_fn: Optional[Callable[[Any], Any]] = None,
        discogs_fn: Optional[Callable[[Any], Any]] = None,
        audiodb_fn: Optional[Callable[[Any], Any]] = None,
        coverart_fn: Optional[Callable[[Any], Any]] = None,
        acousticbrainz_fn: Optional[Callable[[Any], Any]] = None,
    ) -> None:
        self.fingerprint_fn = fingerprint_fn
        self.acoustid_fn = acoustid_fn
        self.musicbrainz_fn = musicbrainz_fn
        self.discogs_fn = discogs_fn
        self.audiodb_fn = audiodb_fn
        self.coverart_fn = coverart_fn
        self.acousticbrainz_fn = acousticbrainz_fn

    def _run_step(self, name: str, fn: Optional[Callable[[Any], Any]],
                  arg: Any, steps: List[Dict[str, Any]],
                  missing: List[str]) -> Any:
        """Run one step, recording success / missing / error."""
        if fn is None:
            steps.append({"step": name, "status": "missing",
                          "detail": "no callable wired"})
            missing.append(name)
            return None
        try:
            value = fn(arg)
        except Exception as exc:  # noqa: BLE001 - never raise on a step
            steps.append({"step": name, "status": "error",
                          "detail": "%s: %s" % (type(exc).__name__, exc)})
            missing.append(name)
            return None
        if _is_empty(value):
            steps.append({"step": name, "status": "missing",
                          "detail": "callable returned empty"})
            missing.append(name)
            return None
        steps.append({"step": name, "status": "ok", "detail": "resolved"})
        return value

    def resolve(self, fingerprint_hash_or_path: Any) -> EnrichmentResult:
        """Run the chain for one input. Never raises on a missing step."""
        steps: List[Dict[str, Any]] = []
        missing: List[str] = []

        # Step 1: native fingerprint -> candidates.
        fp_raw = self._run_step("fingerprint", self.fingerprint_fn,
                                fingerprint_hash_or_path, steps, missing)
        fingerprint = fp_raw
        chain_key: Any = fingerprint_hash_or_path
        if isinstance(fp_raw, dict):
            fingerprint = (
                fp_raw.get("fingerprint") or fp_raw.get("hash") or fp_raw
            )
            chain_key = fingerprint
        elif isinstance(fp_raw, (list, tuple)) and len(fp_raw) > 0:
            chain_key = fp_raw[0]
        elif fp_raw is not None:
            chain_key = fp_raw

        # Step 2: AcoustID -> canonical MusicBrainz ID.
        ac_raw = self._run_step("acoustid", self.acoustid_fn, chain_key,
                                steps, missing)
        acoustid_id = _pick_id(ac_raw, ("acoustid_id", "id"))
        mb_from_acoustid = _pick_id(
            ac_raw, ("musicbrainz_id", "mbid", "musicbrainzid")
        )

        # Step 3: MusicBrainz -> identity.
        mb_key = mb_from_acoustid or acoustid_id or chain_key
        mb_raw = self._run_step("musicbrainz", self.musicbrainz_fn, mb_key,
                                steps, missing)
        musicbrainz_id = _pick_id(
            mb_raw, ("musicbrainz_id", "id", "mbid", "musicbrainzid")
        ) or mb_from_acoustid

        # Step 4: Discogs / TheAudioDB / Cover Art / AcousticBrainz,
        # one hop, each independent — so they run IN PARALLEL on
        # lanes, not serially behind each other's network latency.
        # Step records are reassembled in the canonical order, so
        # the result shape is identical to the serial chain.
        hop_key = musicbrainz_id or acoustid_id or chain_key
        hop = (("discogs", self.discogs_fn),
               ("audiodb", self.audiodb_fn),
               ("cover_art", self.coverart_fn),
               ("acousticbrainz", self.acousticbrainz_fn))
        wired = [(name, fn) for name, fn in hop if fn is not None]
        hop_values: Dict[str, Any] = {}
        if len(wired) > 1:
            from ..core.lanes import PriorityLaneExecutor

            def _one(item):
                name, fn = item
                local_steps: List[Dict[str, Any]] = []
                local_missing: List[str] = []
                value = self._run_step(name, fn, hop_key,
                                       local_steps, local_missing)
                return name, value, local_steps, local_missing

            with PriorityLaneExecutor(
                    workers=min(len(wired), 8),
                    thread_name_prefix="nm-enrich-hop",
                    work_kind="io") as lanes:
                for name, value, s, m in lanes.map(_one, wired):
                    hop_values[name] = value
                    steps.extend(s)
                    missing.extend(m)
            for name, fn in hop:
                if fn is None:
                    hop_values[name] = self._run_step(
                        name, None, hop_key, steps, missing)
            order = {name: i for i, (name, _fn) in enumerate(hop)}
            steps.sort(key=lambda row: (
                STEP_NAMES.index(row["step"])
                if row["step"] in STEP_NAMES else 99))
            missing.sort(key=lambda name: order.get(name, 99))
        else:
            for name, fn in hop:
                hop_values[name] = self._run_step(
                    name, fn, hop_key, steps, missing)
        discogs = hop_values.get("discogs")
        audiodb = hop_values.get("audiodb")
        cover_art = hop_values.get("cover_art")
        acousticbrainz = hop_values.get("acousticbrainz")

        result = EnrichmentResult(
            fingerprint=fingerprint,
            acoustid_id=acoustid_id,
            musicbrainz_id=musicbrainz_id,
            discogs=discogs,
            audiodb=audiodb,
            cover_art=cover_art,
            acousticbrainz=acousticbrainz,
            steps=steps,
            missing=missing,
        )
        from ._learning import record

        resolved = bool(result.musicbrainz_id or result.acoustid_id
                        or result.discogs or result.audiodb)
        errored = [s["step"] for s in steps if s["status"] == "error"]
        if resolved:
            record("enrich", True,
                   detail=f"mbid={result.musicbrainz_id or '-'} "
                          f"missing={','.join(missing) or 'none'}")
        elif errored:
            record("enrich", False,
                   detail=f"steps errored: {','.join(errored)}",
                   status="errored")
        else:
            # Nothing wired / nothing found: pending, never success.
            record("enrich", False,
                   detail=f"unresolved; missing={','.join(missing)}",
                   status="pending")
        return result

    def resolve_batch(self, items: List[Any], *,
                      workers: Optional[int] = None,
                      owner: bool = False) -> List[EnrichmentResult]:
        """Resolve many inputs IN PARALLEL on priority lanes.

        Each item's chain is independent network latency; the old
        serial map cost sum-of-all-chains. Per-input key FIFO (the
        same input never overlaps itself), input order preserved,
        one bad item never sinks the batch (resolve never raises
        on a step, and lane failures land in their own slot).
        """
        rows = list(items)
        if len(rows) <= 1:
            return [self.resolve(item) for item in rows]
        from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor

        with PriorityLaneExecutor(
                workers=workers,
                thread_name_prefix="nm-enrich-batch",
                work_kind="io") as lanes:
            futures = [lanes.submit(
                self.resolve, item,
                priority=INTERACTIVE if owner else STANDARD,
                key=f"enrich:{item!r}") for item in rows]
            return [future.result() for future in futures]
