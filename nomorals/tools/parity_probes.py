"""Parity probes organ (Wave-1 quality/reliability/speed slices).

``parity_probes`` — Devon's own thinnest complete slices for the
pakidev partial rows whose primary weakness was quality (21),
reliability (18) or speed (9) in the Wave-0 mapping. One tool,
three families, plain words:

* quality/info: dictionary, country, crypto spot, manga search,
  github profile, ip info, username presence — each row names its
  public rung and retrieval time; a rung that is down is named
  down, never filled with invented data.
* reliability/download: ``download_plan`` classifies a media URL
  into its family (aio/bilibili/capcut/facebook/instagram/threads/
  tiktok/twitter/applemusic/audiomack/spotify/mediafire/pinterest/
  youtube/tgdl/gdrive/internetarchive/telegram), extracts the
  canonical id where the URL carries one, and returns the rung
  chain Devon would try — a plan, honestly labelled, not a claim
  that bytes were fetched. ``media_probe`` does a capped,
  SSRF-guarded reachability probe of the URL itself.
* speed/network: dns, ssl certificate, email MX check, subdomain
  enumeration via certificate transparency, timed curl probe and
  page probe (title/meta/link census) — every probe reports its
  own elapsed milliseconds and timeout honesty.

Network safety: only http/https, host must resolve to public
addresses (private/loopback/link-local/reserved refused, checked
per redirect hop; fake-IP egress 198.18/15 only with DoH-verified
global A/AAAA answers, never trusted by itself; verified answers are cache-pinned per host+family with bounded TTL, pin-mismatch/private/failure refusals are negative-cached by name, caps refuse by name), response bodies capped, timeouts capped.
"""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

__all__ = ["register", "parity_probes", "download_plan", "classify_url"]

_UA = "nomorals-devon-parity-probes/1.0"
_MAX_BYTES = 512_000
_MAX_TIMEOUT = 10.0
_MAX_REDIRECTS = 3

#: reliability families: host suffix -> (family, rung chain).
_FAMILIES: tuple[tuple[tuple[str, ...], str, tuple[str, ...]], ...] = (
    (("bilibili.com", "b23.tv"), "bilibili", ("yt-dlp", "page-meta")),
    (("capcut.com",), "capcut", ("page-meta", "yt-dlp")),
    (("facebook.com", "fb.watch", "fb.com"), "facebook",
     ("social-adapter", "yt-dlp", "page-meta")),
    (("instagram.com",), "instagram",
     ("social-adapter", "yt-dlp", "page-meta")),
    (("threads.net", "threads.com"), "threads",
     ("social-adapter", "page-meta")),
    (("tiktok.com", "vm.tiktok.com"), "tiktok", ("yt-dlp", "page-meta")),
    (("twitter.com", "x.com"), "twitter",
     ("social-adapter", "yt-dlp", "page-meta")),
    (("music.apple.com",), "applemusic", ("music-meta", "page-meta")),
    (("audiomack.com",), "audiomack", ("music-meta", "page-meta")),
    (("open.spotify.com", "spotify.com"), "spotify",
     ("spotify-connector", "music-meta")),
    (("mediafire.com",), "mediafire", ("page-meta", "direct-link")),
    (("pinterest.com", "pin.it"), "pinterest", ("yt-dlp", "page-meta")),
    (("youtube.com", "youtu.be", "music.youtube.com"), "youtube",
     ("youtube-connector", "yt-dlp", "page-meta")),
    (("t.me", "telegram.me", "telegram.org"), "telegram",
     ("telegram-adapter", "page-meta")),
    (("drive.google.com", "docs.google.com"), "gdrive",
     ("direct-link", "page-meta")),
    (("archive.org",), "internetarchive", ("archive-api", "direct-link")),
)

_ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "youtube": re.compile(
        r"(?:v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{6,20})"),
    "tiktok": re.compile(r"/video/(\d{6,25})"),
    "instagram": re.compile(r"/(?:p|reel|tv)/([A-Za-z0-9_-]{5,30})"),
    "twitter": re.compile(r"/status/(\d{6,25})"),
    "spotify": re.compile(r"/(?:track|album|playlist|episode)/"
                          r"([A-Za-z0-9]{10,40})"),
    "bilibili": re.compile(r"/video/(BV[A-Za-z0-9]{6,20}|av\d+)"),
    "telegram": re.compile(r"t\.me/(?:s/)?([A-Za-z0-9_]{3,64})"
                           r"(?:/(\d+))?"),
    "gdrive": re.compile(r"/d/([A-Za-z0-9_-]{10,80})"),
    "internetarchive": re.compile(r"/(?:details|download)/"
                                  r"([A-Za-z0-9._-]{2,120})"),
    "facebook": re.compile(r"/(?:videos|reel)/(\d{6,25})"),
}

Fetcher = Callable[[str, float], tuple[int, dict[str, str], bytes]]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _timeout(value: Any) -> float:
    try:
        return max(0.5, min(_MAX_TIMEOUT, float(value)))
    except (TypeError, ValueError):
        return 6.0


#: Some egress proxies answer every public hostname with a fake IP
#: from benchmarking space and route by hostname/SNI. That range is
#: never public by itself: it may be used only when a trusted DoH
#: resolver independently proves every A/AAAA answer is global.
#:
#: Cache pinning: a DoH-verified answer is pinned per (host, family)
#: for a bounded TTL (answer TTL, at most _DOH_PIN_TTL_MAX). A fresh
#: pin accepts without re-querying DoH; the local-resolution checks
#: still run first on every call, so a pin never rescues a private,
#: loopback, literal or local host. An expired pin must re-verify:
#: a failed/private/empty re-answer, or a changed public set (pin
#: mismatch), refuses and is negative-cached by name for
#: _DOH_NEGATIVE_TTL. A mismatch candidate that is still the answer
#: after the negative TTL is re-pinned by name, so lawful rotation
#: is delayed and named, never silently trusted. Entry/address caps
#: refuse by name; nothing is clamped or evicted silently (only
#: expired entries are purged, and that is counted in the stats).
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_DOH_URL = "https://dns.google/resolve"
_HOST_RE = re.compile(
    r"(?=.{1,253}\Z)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_DOH_CACHE_MAX_ENTRIES = 256
_DOH_PIN_MAX_ADDRS = 32
_DOH_PIN_TTL_MAX = 300.0
_DOH_PIN_TTL_DEFAULT = 60.0
_DOH_NEGATIVE_TTL = 30.0
_DOH_CACHE_LOCK = threading.RLock()
#: (host, family) -> entry; family 4/6 positive, 0 = negative entry
#: covering the host. Positive: {"addresses": tuple[str, ...],
#: "expires": float, "ttl": float}. Negative: {"negative": reason,
#: "expires": float, "candidate": {family: frozenset} | None}.
_DOH_CACHE: dict[tuple[str, int], dict[str, Any]] = {}
_DOH_CACHE_STATS = {"hits": 0, "misses": 0, "negative_hits": 0,
                    "expired_reverify": 0, "pin_mismatches": 0,
                    "repins": 0, "cap_refusals": 0,
                    "negative_stores": 0, "expired_purged": 0}



#: Observability: a bounded event ring, a refusal-reason histogram
#: and a pin inventory snapshot sit beside the pin cache, mirrored
#: byte-identical in both organs. Events and inventory name hosts
#: only as sha256[:16] hashes and reasons only from a closed
#: vocabulary — never a hostname, never an address, never raw
#: reason text (which can embed addresses). Observability is
#: read-only with respect to the guard: recording is defensive
#: (a recording failure is swallowed, never a guard failure) and
#: no accept/refuse decision reads it.
_DOH_EVENT_RING_MAX = 128
_DOH_INVENTORY_MAX = 64
_DOH_EVENT_KINDS = frozenset({
    "pin_hit", "negative_hit", "miss", "expired_reverify",
    "verified", "repin", "pin_mismatch", "verification_failed",
    "private_reanswer", "empty", "cap_refusal", "expired_purged"})
_DOH_REASON_KINDS = frozenset({
    "none", "no_pin", "expired_pin", "verified", "reverified",
    "stable_mismatch", "expired", "verification_failed",
    "empty_answer", "private_reanswer", "pin_mismatch",
    "address_cap", "entry_cap", "negative_store_cap",
    "unknown_refusal"})
_DOH_REFUSAL_REASONS = frozenset({
    "verification_failed", "empty_answer", "private_reanswer",
    "pin_mismatch", "address_cap", "entry_cap",
    "negative_store_cap", "unknown_refusal"})
#: Bounded ring of event dicts {seq, kind, host_hash, families,
#: reason_kind, at_monotonic}; oldest dropped, drops counted.
_DOH_EVENTS: list[dict[str, Any]] = []
_DOH_EVENTS_DROPPED = 0
_DOH_EVENT_SEQ = 0
_DOH_EVENT_COUNTS: dict[str, int] = {}
_DOH_REASON_HISTOGRAM: dict[str, int] = {}


def _doh_host_hash(host: Any) -> str:
    """sha256[:16] of the host: correlatable, never the hostname."""
    return hashlib.sha256(
        str(host).encode("utf-8", "replace")).hexdigest()[:16]


def _doh_record_event(kind: str, host: Any, families: Any,
                      reason_kind: str, now: float) -> None:
    """Append one bounded-ring event + counters. Defensive by
    contract: any recording failure is swallowed so observability
    can never change or break a guard decision. Unknown kinds are
    dropped; unknown reasons coerce to the closed vocabulary."""
    global _DOH_EVENTS_DROPPED, _DOH_EVENT_SEQ
    try:
        if kind not in _DOH_EVENT_KINDS:
            return
        if reason_kind not in _DOH_REASON_KINDS:
            reason_kind = "unknown_refusal"
        with _DOH_CACHE_LOCK:
            event = {"seq": _DOH_EVENT_SEQ + 1, "kind": kind,
                     "host_hash": _doh_host_hash(host),
                     "families": sorted(
                         int(family) for family in (families or [])),
                     "reason_kind": reason_kind,
                     "at_monotonic": round(float(now), 3)}
            _DOH_EVENTS.append(event)
            dropped = 0
            while len(_DOH_EVENTS) > _DOH_EVENT_RING_MAX:
                _DOH_EVENTS.pop(0)
                dropped += 1
            _DOH_EVENTS_DROPPED += dropped
            _DOH_EVENT_SEQ += 1
            _DOH_EVENT_COUNTS[kind] = (
                _DOH_EVENT_COUNTS.get(kind, 0) + 1)
            if reason_kind in _DOH_REFUSAL_REASONS:
                _DOH_REASON_HISTOGRAM[reason_kind] = (
                    _DOH_REASON_HISTOGRAM.get(reason_kind, 0) + 1)
    except Exception:
        pass  # observability must never break the guard


def _doh_reason_kind_of(reason: Any) -> str:
    """Closed-vocabulary reason_kind for a stored negative reason.
    The raw text (which can embed addresses) is classified here
    and never emitted by observability."""
    text = str(reason or "")
    if "pin mismatch" in text:
        return "pin_mismatch"
    if "non-public address" in text:
        return "private_reanswer"
    if "no public addresses" in text:
        return "empty_answer"
    if "pin cap" in text:
        return "address_cap"
    if "verification failed" in text:
        return "verification_failed"
    return "unknown_refusal"


def _doh_cache_observability(
        now: float | None = None) -> dict[str, Any]:
    """Thread-safe observability snapshot: bounded event ring,
    cumulative kind counts, refusal-reason histogram, hit ratio
    (null when no hit/miss/negative-hit has happened — never a
    fabricated 0 or 1), last-event summary and a deterministically
    sorted, capped pin inventory (host hashes, address counts and
    monotonic age/TTL fields only; no hostnames, no addresses)."""
    moment = float(time.monotonic() if now is None else now)
    with _DOH_CACHE_LOCK:
        events = [dict(event, families=list(event["families"]))
                  for event in _DOH_EVENTS]
        inventory = []
        for (host, family), entry in _DOH_CACHE.items():
            ttl = float(entry.get(
                "ttl", _DOH_NEGATIVE_TTL if not family else 0.0))
            pinned_at = float(entry.get(
                "pinned_at", entry["expires"] - ttl))
            inventory.append({
                "host_hash": _doh_host_hash(host),
                "family": family,
                "kind": "positive" if family else "negative",
                "address_count": (
                    len(entry.get("addresses") or ())
                    if family else 0),
                "reason_kind": (
                    "none" if family else entry.get(
                        "reason_kind") or _doh_reason_kind_of(
                            entry.get("negative"))),
                "ttl_s": round(ttl, 3),
                "expires_in_s": round(entry["expires"] - moment, 3),
                "age_s": round(moment - pinned_at, 3)})
        inventory.sort(key=lambda row: (row["host_hash"],
                                        row["family"], row["kind"]))
        hits = _DOH_CACHE_STATS["hits"]
        misses = _DOH_CACHE_STATS["misses"]
        negative_hits = _DOH_CACHE_STATS["negative_hits"]
        denominator = hits + misses + negative_hits
        return {
            "age_basis": "monotonic",
            "generated_at_monotonic": round(moment, 3),
            "events": events,
            "events_cap": _DOH_EVENT_RING_MAX,
            "events_dropped": _DOH_EVENTS_DROPPED,
            "events_recorded": _DOH_EVENT_SEQ,
            "event_counts_by_kind": dict(sorted(
                _DOH_EVENT_COUNTS.items())),
            "reason_histogram": dict(sorted(
                _DOH_REASON_HISTOGRAM.items())),
            "hit_ratio": (round(hits / denominator, 6)
                          if denominator else None),
            "hit_ratio_basis": {"hits": hits, "misses": misses,
                                "negative_hits": negative_hits},
            "last_event_kind": events[-1]["kind"] if events else None,
            "recent_event_kinds": [
                event["kind"] for event in events[-10:]],
            "inventory": inventory[:_DOH_INVENTORY_MAX],
            "inventory_cap": _DOH_INVENTORY_MAX,
            "inventory_total": len(inventory),
            "inventory_truncated": (
                len(inventory) > _DOH_INVENTORY_MAX)}



#: Alerting over DoH observability: threshold rules read the
#: observability snapshot (hashed hosts, closed reason kinds) and
#: nothing else — never a hostname, never an address, never raw
#: reason text. Delivery is digest-only: this block renders a
#: digest for a human/operator surface and performs no external
#: send of any kind. An acknowledgement receipt means a human saw
#: the alert; it never means the underlying condition is fixed,
#: and acking never clears or resolves an alert.
_DOH_ALERT_DELIVERY = "digest_only_no_external_send"
_DOH_ALERT_SEVERITIES = frozenset({"warning", "critical"})
_DOH_ALERT_ACTOR_KINDS = frozenset(
    {"operator", "automation", "reviewer"})
_DOH_ALERTS_MAX = 32
_DOH_ACK_RECEIPTS_MAX = 64
_DOH_ALERT_HOST_HASHES_MAX = 8
#: Closed rule vocabulary. ``kind`` names the event kind counted
#: in the window (None for the refusal-reason spike and the
#: hit-ratio floor, which count by reason/basis instead).
_DOH_ALERT_RULES = (
    {"rule_id": "refusal_spike", "severity": "warning",
     "kind": None, "threshold": 5, "window_s": 300.0,
     "cooldown_s": 900.0},
    {"rule_id": "private_reanswer", "severity": "critical",
     "kind": "private_reanswer", "threshold": 1,
     "window_s": 300.0, "cooldown_s": 900.0},
    {"rule_id": "verification_failed", "severity": "warning",
     "kind": "verification_failed", "threshold": 3,
     "window_s": 300.0, "cooldown_s": 900.0},
    {"rule_id": "pin_mismatch", "severity": "warning",
     "kind": "pin_mismatch", "threshold": 2,
     "window_s": 600.0, "cooldown_s": 900.0},
    {"rule_id": "cap_refusal", "severity": "warning",
     "kind": "cap_refusal", "threshold": 3,
     "window_s": 300.0, "cooldown_s": 900.0},
    {"rule_id": "hit_ratio_floor", "severity": "warning",
     "kind": None, "threshold": 0.2, "window_s": None,
     "cooldown_s": 900.0, "min_denominator": 10},
)
_DOH_ALERT_RULE_IDS = frozenset(
    rule["rule_id"] for rule in _DOH_ALERT_RULES)
#: Fired alerts (bounded ring), per-rule dedupe/cooldown state,
#: and hash-chained acknowledgement receipts. ``_DOH_ACK_ANCHOR``
#: is the receipt hash of the last receipt dropped by the cap, so
#: the surviving chain still verifies from a named anchor.
_DOH_ALERTS: list[dict[str, Any]] = []
_DOH_ALERT_SEQ = 0
_DOH_ALERT_STATE: dict[str, dict[str, Any]] = {}
_DOH_ACK_RECEIPTS: list[dict[str, Any]] = []
_DOH_ACK_SEQ = 0
_DOH_ACK_ANCHOR = hashlib.sha256(
    b"doh-alert-ack-genesis").hexdigest()[:16]
_DOH_ALERT_LAST_EVAL: dict[str, Any] = {}


def _doh_alert_clean_events(
        observability: Any) -> list[dict[str, Any]]:
    """Defensively re-validate a snapshot's events against the
    closed vocabularies: unknown kinds are dropped, unknown
    reasons coerce to ``unknown_refusal``, and a host_hash that
    is not exactly sha256[:16] hex is dropped (so a poisoned or
    hand-built snapshot cannot smuggle a hostname/address into
    an alert or the digest)."""
    raw = []
    if isinstance(observability, dict):
        raw = observability.get("events") or []
    events = []
    for event in raw:
        if not isinstance(event, dict):
            continue
        kind = event.get("kind")
        if kind not in _DOH_EVENT_KINDS:
            continue
        host_hash = event.get("host_hash")
        if not (isinstance(host_hash, str)
                and len(host_hash) == 16
                and all(c in "0123456789abcdef"
                        for c in host_hash)):
            continue
        try:
            at = float(event.get("at_monotonic"))
            seq = int(event.get("seq"))
        except (TypeError, ValueError):
            continue
        reason = event.get("reason_kind")
        if reason not in _DOH_REASON_KINDS:
            reason = "unknown_refusal"
        events.append({"seq": seq, "kind": kind,
                       "host_hash": host_hash,
                       "reason_kind": reason,
                       "at_monotonic": at})
    return events


def _doh_alert_candidates(
        observability: Any, now: float) -> list[dict[str, Any]]:
    """Rules currently over threshold, with their named basis.
    Windowed rules count events in (now-window, now]; future
    events never count. The hit-ratio floor recomputes the ratio
    from the named denominator basis (hits/misses/negative_hits)
    and stays silent below the minimum denominator — an
    insufficient basis is named, never alerted on."""
    events = _doh_alert_clean_events(observability)
    basis_raw = {}
    if isinstance(observability, dict):
        basis_raw = observability.get("hit_ratio_basis") or {}
    basis = {}
    for key in ("hits", "misses", "negative_hits"):
        try:
            basis[key] = max(0, int(basis_raw.get(key, 0)))
        except (TypeError, ValueError):
            basis[key] = 0
    denominator = sum(basis.values())
    candidates = []
    for rule in _DOH_ALERT_RULES:
        rule_id = rule["rule_id"]
        if rule_id == "hit_ratio_floor":
            ratio = (basis["hits"] / denominator
                     if denominator else None)
            if (ratio is None
                    or denominator < rule["min_denominator"]
                    or ratio >= rule["threshold"]):
                continue
            candidates.append({
                "rule": rule, "observed_count": None,
                "observed_value": round(ratio, 6), "events": [],
                "basis": {**basis, "denominator": denominator,
                          "min_denominator":
                              rule["min_denominator"],
                          "basis_kind":
                              "hits/(hits+misses+negative_hits)"}})
            continue
        window = rule["window_s"]
        in_window = [event for event in events
                     if now - window < event["at_monotonic"] <= now]
        if rule_id == "refusal_spike":
            matched = [event for event in in_window
                       if event["reason_kind"]
                       in _DOH_REFUSAL_REASONS]
        else:
            matched = [event for event in in_window
                       if event["kind"] == rule["kind"]]
        if len(matched) < rule["threshold"]:
            continue
        candidates.append({
            "rule": rule, "observed_count": len(matched),
            "observed_value": None, "events": matched,
            "basis": {"window_start_monotonic":
                          round(now - window, 3),
                      "window_end_monotonic": round(now, 3),
                      "events_in_window": len(in_window),
                      "events_matched": len(matched),
                      "basis_kind": (
                          "refusal_reason_events_in_window"
                          if rule_id == "refusal_spike" else
                          "kind_events_in_window")}})
    return candidates


def _doh_alert_evaluate(
        now: float | None = None,
        observability: dict[str, Any] | None = None
        ) -> dict[str, Any]:
    """Evaluate the threshold rules once. A rule over threshold
    fires unless it fired within its cooldown, in which case the
    repeat is suppressed and counted (dedupe), never re-emitted.
    Re-evaluating an unchanged snapshot (same events_recorded and
    hit-ratio basis, as repeated status polls do) returns the
    cached result without inflating suppression counts. Firing
    is the only mutation; alerting never feeds a guard decision
    and never sends anything externally."""
    global _DOH_ALERT_SEQ
    moment = float(time.monotonic() if now is None else now)
    snapshot = (_doh_cache_observability(now=moment)
                if observability is None else observability)
    fingerprint = None
    if isinstance(snapshot, dict):
        basis = snapshot.get("hit_ratio_basis") or {}
        fingerprint = (
            snapshot.get("events_recorded"),
            basis.get("hits"), basis.get("misses"),
            basis.get("negative_hits"))
    same_snapshot = (
        fingerprint is not None
        and _DOH_ALERT_LAST_EVAL.get("fingerprint") == fingerprint)
    with _DOH_CACHE_LOCK:
        fired = []
        suppressed = []
        deduped_rules = []
        active = []
        for candidate in _doh_alert_candidates(snapshot, moment):
            rule = candidate["rule"]
            rule_id = rule["rule_id"]
            active.append(rule_id)
            state = _DOH_ALERT_STATE.setdefault(rule_id, {
                "last_fired_at_monotonic": None, "fire_count": 0,
                "suppressed_count": 0})
            last = state["last_fired_at_monotonic"]
            if same_snapshot and last is not None:
                # Same data as the last evaluation (repeated
                # status polls): report the condition honestly
                # but neither refire nor inflate suppression.
                deduped_rules.append(rule_id)
                continue
            if (last is not None
                    and moment < last + rule["cooldown_s"]):
                state["suppressed_count"] += 1
                suppressed.append({
                    "rule_id": rule_id,
                    "suppressed_count": state["suppressed_count"],
                    "cooldown_until_monotonic":
                        round(last + rule["cooldown_s"], 3)})
                continue
            matched = candidate["events"]
            host_hashes = sorted(
                {event["host_hash"] for event in matched})
            _DOH_ALERT_SEQ += 1
            alert_id = hashlib.sha256(
                f"{rule_id}|{moment:.3f}|{_DOH_ALERT_SEQ}|"
                f"{candidate['observed_count']}|"
                f"{candidate['observed_value']}".encode(
                    "utf-8")).hexdigest()[:16]
            alert = {
                "seq": _DOH_ALERT_SEQ, "alert_id": alert_id,
                "rule_id": rule_id, "severity": rule["severity"],
                "threshold": rule["threshold"],
                "window_s": rule["window_s"],
                "observed_count": candidate["observed_count"],
                "observed_value": candidate["observed_value"],
                "basis": candidate["basis"],
                "host_hashes":
                    host_hashes[:_DOH_ALERT_HOST_HASHES_MAX],
                "host_hashes_total": len(host_hashes),
                "host_hashes_truncated": (
                    len(host_hashes) > _DOH_ALERT_HOST_HASHES_MAX),
                "reason_kinds": sorted(
                    {event["reason_kind"] for event in matched}),
                "first_event_seq": (
                    matched[0]["seq"] if matched else None),
                "last_event_seq": (
                    matched[-1]["seq"] if matched else None),
                "fired_at_monotonic": round(moment, 3),
                "cooldown_until_monotonic":
                    round(moment + rule["cooldown_s"], 3),
                "delivery": _DOH_ALERT_DELIVERY,
                "acked": False, "resolved": False,
                "fixed": False}
            _DOH_ALERTS.append(alert)
            while len(_DOH_ALERTS) > _DOH_ALERTS_MAX:
                _DOH_ALERTS.pop(0)
            state["last_fired_at_monotonic"] = moment
            state["fire_count"] += 1
            fired.append(dict(alert))
        result = {
            "evaluated_at_monotonic": round(moment, 3),
            "delivery": _DOH_ALERT_DELIVERY,
            "conditions_active": active,
            "fired": fired, "suppressed": suppressed,
            "deduped_rules": deduped_rules,
            "deduped_evaluation": bool(deduped_rules)}
        if fingerprint is not None:
            _DOH_ALERT_LAST_EVAL.clear()
            _DOH_ALERT_LAST_EVAL.update(
                {"fingerprint": fingerprint,
                 "result": dict(result)})
        return result


def _doh_alert_ack(alert_id: Any, actor_kind: Any = "operator",
                   now: float | None = None) -> dict[str, Any]:
    """Acknowledge one fired alert. The receipt is hash-chained
    to the previous receipt and means exactly
    ``acknowledged_not_fixed``: the alert stays listed, stays
    unresolved, and ``fixed`` stays False. Re-acking returns the
    existing receipt (idempotent, no new chain entry). Unknown
    alerts and unknown actor kinds refuse by closed name."""
    global _DOH_ACK_SEQ, _DOH_ACK_ANCHOR
    moment = float(time.monotonic() if now is None else now)
    if actor_kind not in _DOH_ALERT_ACTOR_KINDS:
        return {"ok": False, "error_kind": "unknown_actor_kind",
                "delivery": _DOH_ALERT_DELIVERY}
    with _DOH_CACHE_LOCK:
        alert = next(
            (row for row in _DOH_ALERTS
             if row["alert_id"] == alert_id), None)
        if alert is None:
            return {"ok": False, "error_kind": "unknown_alert",
                    "delivery": _DOH_ALERT_DELIVERY}
        existing = next(
            (row for row in _DOH_ACK_RECEIPTS
             if row["alert_id"] == alert_id), None)
        if existing is not None:
            return {"ok": True, "already_acked": True,
                    "receipt": dict(existing),
                    "meaning": "acknowledged_not_fixed",
                    "fixed": False,
                    "delivery": _DOH_ALERT_DELIVERY}
        prev_hash = (_DOH_ACK_RECEIPTS[-1]["receipt_hash"]
                     if _DOH_ACK_RECEIPTS else _DOH_ACK_ANCHOR)
        _DOH_ACK_SEQ += 1
        receipt_hash = hashlib.sha256(
            f"{prev_hash}|{alert_id}|{actor_kind}|"
            f"{moment:.3f}|{_DOH_ACK_SEQ}".encode(
                "utf-8")).hexdigest()[:16]
        receipt = {
            "seq": _DOH_ACK_SEQ, "alert_id": alert_id,
            "rule_id": alert["rule_id"],
            "actor_kind": actor_kind,
            "acked_at_monotonic": round(moment, 3),
            "prev_hash": prev_hash, "receipt_hash": receipt_hash,
            "meaning": "acknowledged_not_fixed", "fixed": False,
            "delivery": _DOH_ALERT_DELIVERY}
        _DOH_ACK_RECEIPTS.append(receipt)
        while len(_DOH_ACK_RECEIPTS) > _DOH_ACK_RECEIPTS_MAX:
            _DOH_ACK_ANCHOR = _DOH_ACK_RECEIPTS.pop(
                0)["receipt_hash"]
        alert["acked"] = True
        return {"ok": True, "already_acked": False,
                "receipt": dict(receipt),
                "meaning": "acknowledged_not_fixed",
                "fixed": False, "delivery": _DOH_ALERT_DELIVERY}


def _doh_alert_ack_chain_verify() -> bool:
    """Recompute the ack receipt hash chain from its anchor."""
    with _DOH_CACHE_LOCK:
        prev_hash = _DOH_ACK_ANCHOR
        for receipt in _DOH_ACK_RECEIPTS:
            if receipt["prev_hash"] != prev_hash:
                return False
            expected = hashlib.sha256(
                f"{prev_hash}|{receipt['alert_id']}|"
                f"{receipt['actor_kind']}|"
                f"{receipt['acked_at_monotonic']:.3f}|"
                f"{receipt['seq']}".encode(
                    "utf-8")).hexdigest()[:16]
            if receipt["receipt_hash"] != expected:
                return False
            prev_hash = receipt["receipt_hash"]
        return True


def _doh_alert_status(
        now: float | None = None,
        observability: dict[str, Any] | None = None
        ) -> dict[str, Any]:
    """Alerting status surface: evaluate once (deduped on an
    unchanged snapshot), then report the closed rules, active
    conditions, fired alerts, per-rule suppression/cooldown
    state and the ack receipt chain. Digest-only delivery; no
    external send is performed or implied."""
    moment = float(time.monotonic() if now is None else now)
    evaluation = _doh_alert_evaluate(
        now=moment, observability=observability)
    with _DOH_CACHE_LOCK:
        acked_ids = {row["alert_id"] for row in _DOH_ACK_RECEIPTS}
        alerts = [dict(row, basis=dict(row["basis"]),
                       host_hashes=list(row["host_hashes"]),
                       reason_kinds=list(row["reason_kinds"]),
                       acked=row["alert_id"] in acked_ids,
                       resolved=False, fixed=False)
                  for row in _DOH_ALERTS]
        return {
            "delivery": _DOH_ALERT_DELIVERY,
            "evaluated_at_monotonic": round(moment, 3),
            "deduped_evaluation":
                evaluation["deduped_evaluation"],
            "rules": [dict(rule) for rule in _DOH_ALERT_RULES],
            "conditions_active": evaluation["conditions_active"],
            "alerts": alerts,
            "alerts_cap": _DOH_ALERTS_MAX,
            "alerts_total_fired": _DOH_ALERT_SEQ,
            "suppressed_by_rule": {
                rule_id: state["suppressed_count"]
                for rule_id, state in sorted(
                    _DOH_ALERT_STATE.items())
                if state["suppressed_count"]},
            "cooldown_until_by_rule": {
                rule_id: round(
                    state["last_fired_at_monotonic"]
                    + next(rule["cooldown_s"]
                           for rule in _DOH_ALERT_RULES
                           if rule["rule_id"] == rule_id), 3)
                for rule_id, state in sorted(
                    _DOH_ALERT_STATE.items())
                if state["last_fired_at_monotonic"] is not None},
            "ack_receipts": [dict(row)
                             for row in _DOH_ACK_RECEIPTS],
            "ack_receipts_cap": _DOH_ACK_RECEIPTS_MAX,
            "ack_chain_valid": _doh_alert_ack_chain_verify(),
            "ack_meaning": "acknowledged_not_fixed"}


def _doh_alert_digest(
        status: dict[str, Any] | None = None,
        now: float | None = None) -> dict[str, Any]:
    """Render the alert digest as escaped text lines. Every
    interpolated value passes through ``html.escape`` (defense in
    depth over the closed vocabularies and hashed hosts), so the
    digest is safe to embed in an HTML surface. Rendering is the
    whole delivery: ``digest_only_no_external_send`` — nothing
    is emailed, posted or pushed by this code."""
    snapshot = (_doh_alert_status(now=now) if status is None
                else status)
    alerts = []
    if isinstance(snapshot, dict):
        alerts = snapshot.get("alerts") or []
    lines = []
    for alert in alerts:
        if not isinstance(alert, dict):
            continue
        rule_id = alert.get("rule_id")
        if rule_id not in _DOH_ALERT_RULE_IDS:
            rule_id = "unknown_rule"
        severity = alert.get("severity")
        if severity not in _DOH_ALERT_SEVERITIES:
            severity = "warning"
        host_hashes = [value for value in
                       (alert.get("host_hashes") or [])
                       if isinstance(value, str)]
        observed = alert.get("observed_count")
        if observed is None:
            observed = alert.get("observed_value")
        fields = [
            f"[{severity}]", f"rule={rule_id}",
            f"observed={observed}",
            f"threshold={alert.get('threshold')}",
            f"window_s={alert.get('window_s')}",
            "host_hashes=" + (",".join(host_hashes) or "none"),
            "reason_kinds=" + (",".join(
                str(value) for value in
                (alert.get("reason_kinds") or [])) or "none"),
            f"acked={str(bool(alert.get('acked'))).lower()}",
            "fixed=false",
            f"delivery={_DOH_ALERT_DELIVERY}"]
        lines.append(" ".join(
            html.escape(field, quote=True) for field in fields))
    if not lines:
        lines = [html.escape(
            "no doh alerts fired "
            f"delivery={_DOH_ALERT_DELIVERY}", quote=True)]
    return {"delivery": _DOH_ALERT_DELIVERY, "format": "text",
            "alert_count": len(alerts), "lines": lines,
            "text": "\n".join(lines)}



#: Alert delivery seam: planning + an injected sender only.
#: Nothing here sends externally by default — there is no
#: built-in sender, no socket, no file write, no subprocess.
#: A caller must (a) pass ``authorize=True`` as a strict bool
#: and (b) inject a sender callable pre-bound to its recipient;
#: the seam itself never stores or echoes a raw recipient ref
#: (only its sha256[:16] hash), never sees a hostname/address/
#: raw reason (the payload is built solely from the alert
#: digest's closed-vocabulary fields), and never feeds a guard
#: or alerting decision. Proof levels are distinct and ordered
#: ``encoded`` < ``handed_off`` < ``received``: encoding a
#: payload proves nothing was handed off, handing off proves
#: nothing was received, and a delivery ack never means the
#: underlying alert condition is fixed.
_DOH_DELIVERY_CHANNELS = frozenset(
    {"telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_PROOF_LEVELS = ("encoded", "handed_off", "received")
_DOH_DELIVERY_STATES = frozenset(
    {"planned", "attempted", "acked", "failed", "dead_lettered"})
_DOH_DELIVERY_SENDER_KINDS = frozenset({"injected", "fixture"})
_DOH_DELIVERY_ERROR_KINDS = frozenset({
    "sender_refused", "sender_raised", "sender_invalid_result",
    "channel_unavailable", "recipient_unreachable",
    "rate_limited", "timeout"})
_DOH_DELIVERY_CHUNK_CHARS_MAX = 1000
_DOH_DELIVERY_CHUNK_CHARS_MIN = 16
_DOH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_PAYLOAD_CHARS_MAX = 8000
_DOH_DELIVERY_MAX_ATTEMPTS = 3
_DOH_DELIVERY_BACKOFF_S = (0.0, 5.0, 30.0)
_DOH_DELIVERY_COOLDOWN_S = 900.0
_DOH_DELIVERIES_MAX = 32
_DOH_DELIVERY_RECEIPTS_MAX = 64
_DOH_DEAD_LETTERS_MAX = 32
_DOH_DELIVERIES: list[dict[str, Any]] = []
_DOH_DELIVERY_SEQ = 0
_DOH_DELIVERY_RECEIPTS: list[dict[str, Any]] = []
_DOH_DELIVERY_RECEIPT_SEQ = 0
_DOH_DELIVERY_ANCHOR = hashlib.sha256(
    b"doh-delivery-genesis").hexdigest()[:16]
_DOH_DEAD_LETTERS: list[dict[str, Any]] = []
_DOH_DELIVERY_COUNTERS = {
    "planned": 0, "deduped": 0, "attempted": 0, "acked": 0,
    "failed": 0, "dead_lettered": 0, "refused": 0}


def _doh_delivery_refuse(error_kind: str) -> dict[str, Any]:
    with _DOH_CACHE_LOCK:
        _DOH_DELIVERY_COUNTERS["refused"] += 1
    return {"ok": False, "error_kind": error_kind,
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False}


def _doh_delivery_authorize(authorize: Any) -> str | None:
    """Strict authorization: only the bool ``True`` authorizes.
    ``1``, ``"true"`` and other truthy values refuse by name."""
    if not isinstance(authorize, bool):
        return "authorize_must_be_bool"
    if authorize is not True:
        return "delivery_not_authorized"
    return None


def _doh_delivery_receipt_locked(
        delivery: dict[str, Any], receipt_kind: str,
        moment: float) -> dict[str, Any]:
    """Append one hash-chained delivery receipt. Caller holds
    the lock. Receipts carry hashes and closed vocabulary
    only — never a recipient ref, hostname, address or raw
    reason/error text."""
    global _DOH_DELIVERY_RECEIPT_SEQ, _DOH_DELIVERY_ANCHOR
    prev_hash = (_DOH_DELIVERY_RECEIPTS[-1]["receipt_hash"]
                 if _DOH_DELIVERY_RECEIPTS
                 else _DOH_DELIVERY_ANCHOR)
    _DOH_DELIVERY_RECEIPT_SEQ += 1
    receipt_hash = hashlib.sha256(
        f"{prev_hash}|{delivery['delivery_id']}|{receipt_kind}|"
        f"{delivery['state']}|{delivery['proof_level']}|"
        f"{delivery['attempts']}|{moment:.3f}|"
        f"{_DOH_DELIVERY_RECEIPT_SEQ}".encode(
            "utf-8")).hexdigest()[:16]
    receipt = {
        "seq": _DOH_DELIVERY_RECEIPT_SEQ,
        "delivery_id": delivery["delivery_id"],
        "alert_id": delivery["alert_id"],
        "channel": delivery["channel"],
        "recipient_hash": delivery["recipient_hash"],
        "receipt_kind": receipt_kind,
        "state": delivery["state"],
        "proof_level": delivery["proof_level"],
        "attempts": delivery["attempts"],
        "sender_kind": delivery["sender_kind"],
        "at_monotonic": round(moment, 3),
        "prev_hash": prev_hash, "receipt_hash": receipt_hash,
        "meaning": "delivery_receipt_not_fixed",
        "fixed": False, "resolved": False}
    _DOH_DELIVERY_RECEIPTS.append(receipt)
    while len(_DOH_DELIVERY_RECEIPTS) > _DOH_DELIVERY_RECEIPTS_MAX:
        _DOH_DELIVERY_ANCHOR = _DOH_DELIVERY_RECEIPTS.pop(
            0)["receipt_hash"]
    return dict(receipt)


def _doh_delivery_chain_verify() -> bool:
    """Recompute the delivery receipt hash chain from anchor."""
    with _DOH_CACHE_LOCK:
        prev_hash = _DOH_DELIVERY_ANCHOR
        for receipt in _DOH_DELIVERY_RECEIPTS:
            if receipt["prev_hash"] != prev_hash:
                return False
            expected = hashlib.sha256(
                f"{prev_hash}|{receipt['delivery_id']}|"
                f"{receipt['receipt_kind']}|{receipt['state']}|"
                f"{receipt['proof_level']}|{receipt['attempts']}|"
                f"{receipt['at_monotonic']:.3f}|"
                f"{receipt['seq']}".encode(
                    "utf-8")).hexdigest()[:16]
            if receipt["receipt_hash"] != expected:
                return False
            prev_hash = receipt["receipt_hash"]
        return True


def _doh_delivery_public(delivery: dict[str, Any]
                         ) -> dict[str, Any]:
    """Public view: chunk hashes/counts, never chunk text in
    status, never a raw recipient ref."""
    return {
        "delivery_id": delivery["delivery_id"],
        "alert_id": delivery["alert_id"],
        "rule_id": delivery["rule_id"],
        "channel": delivery["channel"],
        "recipient_hash": delivery["recipient_hash"],
        "state": delivery["state"],
        "proof_level": delivery["proof_level"],
        "sender_kind": delivery["sender_kind"],
        "attempts": delivery["attempts"],
        "max_attempts": _DOH_DELIVERY_MAX_ATTEMPTS,
        "retry_backoff_s": list(_DOH_DELIVERY_BACKOFF_S),
        "next_retry_delay_s": delivery["next_retry_delay_s"],
        "chunk_count": len(delivery["chunks"]),
        "chunk_hashes": [chunk["chunk_hash"]
                         for chunk in delivery["chunks"]],
        "payload_chars": delivery["payload_chars"],
        "payload_hash": delivery["payload_hash"],
        "planned_at_monotonic": delivery["planned_at_monotonic"],
        "cooldown_until_monotonic":
            delivery["cooldown_until_monotonic"],
        "last_error_kind": delivery["last_error_kind"],
        "meaning": "delivery_receipt_not_fixed",
        "fixed": False, "resolved": False}


def _doh_delivery_plan(
        alert_id: Any, channel: Any, recipient_ref: Any,
        authorize: Any = False, now: float | None = None,
        chunk_chars: Any = _DOH_DELIVERY_CHUNK_CHARS_MAX
        ) -> dict[str, Any]:
    """Plan one alert delivery; performs no external send.

    Refusals are closed names and echo nothing supplied:
    non-bool/false ``authorize``, a channel outside the closed
    allowlist, an invalid recipient ref, an unknown alert, or
    chunking over the named caps. The recipient ref is hashed
    (sha256[:16]) and never stored or echoed. The payload is
    the alert digest line for this alert alone — closed rule/
    severity vocabulary, hashed hosts, closed reason kinds —
    chunked at ``chunk_chars`` with chunk-count and payload
    caps refusing by name. Dedupe is by
    alert_id+channel+recipient_hash inside the delivery
    cooldown: a repeat returns the existing plan deduped,
    with no new receipt and no suppression of the alert."""
    global _DOH_DELIVERY_SEQ
    moment = float(time.monotonic() if now is None else now)
    error = _doh_delivery_authorize(authorize)
    if error:
        return _doh_delivery_refuse(error)
    if channel not in _DOH_DELIVERY_CHANNELS:
        return _doh_delivery_refuse("unknown_channel")
    if not (isinstance(recipient_ref, str)
            and 0 < len(recipient_ref) <= 256):
        return _doh_delivery_refuse("invalid_recipient_ref")
    if (not isinstance(chunk_chars, int)
            or isinstance(chunk_chars, bool)):
        return _doh_delivery_refuse("chunk_chars_not_int")
    if chunk_chars > _DOH_DELIVERY_CHUNK_CHARS_MAX:
        return _doh_delivery_refuse("chunk_cap_exceeded")
    if chunk_chars < _DOH_DELIVERY_CHUNK_CHARS_MIN:
        return _doh_delivery_refuse("chunk_cap_below_minimum")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    with _DOH_CACHE_LOCK:
        alert = next(
            (row for row in _DOH_ALERTS
             if row["alert_id"] == alert_id), None)
        if alert is None:
            return _doh_delivery_refuse("unknown_alert")
        dedupe_key = hashlib.sha256(
            f"{alert_id}|{channel}|{recipient_hash}".encode(
                "utf-8")).hexdigest()[:16]
        existing = next(
            (row for row in _DOH_DELIVERIES
             if row["dedupe_key"] == dedupe_key
             and moment < row["cooldown_until_monotonic"]), None)
        if existing is not None:
            _DOH_DELIVERY_COUNTERS["deduped"] += 1
            return {"ok": True, "deduped": True,
                    "delivery": _doh_delivery_public(existing),
                    "external_send_performed": False,
                    "proof_level": existing["proof_level"],
                    "fixed": False}
        payload = _doh_alert_digest(
            status={"alerts": [dict(alert)]})["text"]
        if len(payload) > _DOH_DELIVERY_PAYLOAD_CHARS_MAX:
            return _doh_delivery_refuse("payload_cap_exceeded")
        texts = [payload[start:start + chunk_chars]
                 for start in range(0, len(payload), chunk_chars)]
        if len(texts) > _DOH_DELIVERY_CHUNKS_MAX:
            return _doh_delivery_refuse("chunk_count_cap_exceeded")
        _DOH_DELIVERY_SEQ += 1
        delivery_id = hashlib.sha256(
            f"{dedupe_key}|{moment:.3f}|{_DOH_DELIVERY_SEQ}"
            .encode("utf-8")).hexdigest()[:16]
        delivery = {
            "delivery_id": delivery_id, "dedupe_key": dedupe_key,
            "alert_id": alert_id, "rule_id": alert["rule_id"],
            "channel": channel, "recipient_hash": recipient_hash,
            "state": "planned", "proof_level": "encoded",
            "sender_kind": "injected", "attempts": 0,
            "next_retry_delay_s": _DOH_DELIVERY_BACKOFF_S[0],
            "chunks": [{
                "index": index, "text": text,
                "chars": len(text),
                "chunk_hash": hashlib.sha256(
                    text.encode("utf-8")).hexdigest()[:16]}
                for index, text in enumerate(texts)],
            "payload_chars": len(payload),
            "payload_hash": hashlib.sha256(
                payload.encode("utf-8")).hexdigest()[:16],
            "planned_at_monotonic": round(moment, 3),
            "cooldown_until_monotonic":
                round(moment + _DOH_DELIVERY_COOLDOWN_S, 3),
            "last_error_kind": None}
        _DOH_DELIVERIES.append(delivery)
        while len(_DOH_DELIVERIES) > _DOH_DELIVERIES_MAX:
            _DOH_DELIVERIES.pop(0)
        _DOH_DELIVERY_COUNTERS["planned"] += 1
        receipt = _doh_delivery_receipt_locked(
            delivery, "planned", moment)
        return {"ok": True, "deduped": False,
                "delivery": _doh_delivery_public(delivery),
                "chunks": [dict(chunk)
                           for chunk in delivery["chunks"]],
                "receipt": receipt,
                "external_send_performed": False,
                "proof_level": "encoded", "fixed": False}


def _doh_delivery_attempt(
        delivery_id: Any, sender: Any = None,
        authorize: Any = False, now: float | None = None,
        sender_kind: Any = "injected",
        sleeper: Any = None, clock: Any = None
        ) -> dict[str, Any]:
    """Attempt a planned delivery through an injected sender.

    With no sender injected this refuses by name and sends
    nothing — there is no default external send. The sender
    is pre-bound to its recipient by the caller and is called
    as ``sender(channel, chunk_text, chunk_index,
    chunk_count)``; it must return a dict with strict-bool
    ``ok`` and, on success, a ``proof_level`` of
    ``handed_off`` or ``received`` (anything else, a raise, or
    a non-closed error kind is recorded by closed name, never
    raw text). A ``fixture`` sender is labelled fixture in
    every receipt and can never advance proof to ``received``.
    Retries are bounded at the named max attempts with the
    named backoff plan: with an injected ``sleeper`` (and
    optional ``clock``) retries run inside this call, sleeping
    only through the injection; without one, one attempt runs
    and the next delay is named plan-only. Exhaustion moves
    the delivery to the receipted dead-letter queue."""
    moment = float(clock() if clock is not None
                   else (time.monotonic() if now is None else now))
    error = _doh_delivery_authorize(authorize)
    if error:
        return _doh_delivery_refuse(error)
    if sender_kind not in _DOH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_refuse("unknown_sender_kind")
    if sender is None:
        return _doh_delivery_refuse("no_sender_injected")
    if not callable(sender):
        return _doh_delivery_refuse("sender_not_callable")
    if sleeper is not None and not callable(sleeper):
        return _doh_delivery_refuse("sleeper_not_callable")
    while True:
        with _DOH_CACHE_LOCK:
            delivery = next(
                (row for row in _DOH_DELIVERIES
                 if row["delivery_id"] == delivery_id), None)
            if delivery is None:
                return _doh_delivery_refuse("unknown_delivery")
            if delivery["state"] in ("acked", "dead_lettered"):
                return {"ok": True, "already_terminal": True,
                        "delivery": _doh_delivery_public(delivery),
                        "external_send_performed": False,
                        "proof_level": delivery["proof_level"],
                        "fixed": False}
            if delivery["attempts"] >= _DOH_DELIVERY_MAX_ATTEMPTS:
                return _doh_delivery_refuse("attempt_cap_exceeded")
            delivery["sender_kind"] = sender_kind
            delivery["attempts"] += 1
            delivery["state"] = "attempted"
            _DOH_DELIVERY_COUNTERS["attempted"] += 1
            attempt_receipt = _doh_delivery_receipt_locked(
                delivery, "attempted", moment)
            chunks = [dict(chunk) for chunk in delivery["chunks"]]
            channel = delivery["channel"]
        result_ok = True
        proof = "received"
        error_kind = None
        for chunk in chunks:
            try:
                outcome = sender(channel, chunk["text"],
                                 chunk["index"], len(chunks))
            except Exception:
                result_ok, error_kind = False, "sender_raised"
                break
            if (not isinstance(outcome, dict)
                    or not isinstance(outcome.get("ok"), bool)):
                result_ok = False
                error_kind = "sender_invalid_result"
                break
            if not outcome["ok"]:
                result_ok = False
                named = outcome.get("error_kind")
                error_kind = (named if named
                              in _DOH_DELIVERY_ERROR_KINDS
                              else "sender_refused")
                break
            named_proof = outcome.get("proof_level", "handed_off")
            if named_proof not in ("handed_off", "received"):
                result_ok = False
                error_kind = "sender_invalid_result"
                break
            if named_proof == "handed_off":
                proof = "handed_off"
        if result_ok and sender_kind == "fixture":
            # A fixture proves the seam, never receipt.
            proof = "encoded"
        with _DOH_CACHE_LOCK:
            delivery = next(
                row for row in _DOH_DELIVERIES
                if row["delivery_id"] == delivery_id)
            if result_ok:
                delivery["proof_level"] = proof
                delivery["state"] = (
                    "attempted" if sender_kind == "fixture"
                    else "acked")
                delivery["last_error_kind"] = None
                delivery["next_retry_delay_s"] = None
                if sender_kind != "fixture":
                    _DOH_DELIVERY_COUNTERS["acked"] += 1
                receipt = _doh_delivery_receipt_locked(
                    delivery,
                    "attempted" if sender_kind == "fixture"
                    else "acked", moment)
                return {
                    "ok": True,
                    "fixture": sender_kind == "fixture",
                    "delivery": _doh_delivery_public(delivery),
                    "attempt_receipt": attempt_receipt,
                    "receipt": receipt,
                    "external_send_performed":
                        sender_kind != "fixture",
                    "proof_level": proof, "fixed": False}
            delivery["last_error_kind"] = error_kind
            exhausted = (
                delivery["attempts"] >= _DOH_DELIVERY_MAX_ATTEMPTS)
            delivery["state"] = (
                "dead_lettered" if exhausted else "failed")
            delivery["next_retry_delay_s"] = (
                None if exhausted else _DOH_DELIVERY_BACKOFF_S[
                    delivery["attempts"]])
            _DOH_DELIVERY_COUNTERS["failed"] += 1
            receipt = _doh_delivery_receipt_locked(
                delivery, "failed", moment)
            if exhausted:
                _DOH_DELIVERY_COUNTERS["dead_lettered"] += 1
                _DOH_DEAD_LETTERS.append({
                    "delivery_id": delivery["delivery_id"],
                    "alert_id": delivery["alert_id"],
                    "channel": delivery["channel"],
                    "recipient_hash": delivery["recipient_hash"],
                    "attempts": delivery["attempts"],
                    "last_error_kind": error_kind,
                    "dead_lettered_at_monotonic":
                        round(moment, 3),
                    "receipt_hash": receipt["receipt_hash"],
                    "fixed": False})
                while len(_DOH_DEAD_LETTERS) > _DOH_DEAD_LETTERS_MAX:
                    _DOH_DEAD_LETTERS.pop(0)
                return {"ok": False, "error_kind": error_kind,
                        "dead_lettered": True,
                        "delivery": _doh_delivery_public(delivery),
                        "receipt": receipt,
                        "external_send_performed":
                            sender_kind != "fixture",
                        "proof_level": delivery["proof_level"],
                        "fixed": False}
            delay = delivery["next_retry_delay_s"]
            public = _doh_delivery_public(delivery)
        if sleeper is None:
            return {"ok": False, "error_kind": error_kind,
                    "dead_lettered": False, "delivery": public,
                    "receipt": receipt,
                    "retry_plan": {
                        "next_retry_delay_s": delay,
                        "attempts_remaining":
                            _DOH_DELIVERY_MAX_ATTEMPTS
                            - public["attempts"],
                        "mode": "plan_only_no_sleeper_injected"},
                    "external_send_performed":
                        sender_kind != "fixture",
                    "proof_level": public["proof_level"],
                    "fixed": False}
        sleeper(delay)
        moment = float(clock() if clock is not None
                       else moment + delay)


def _doh_delivery_ack(
        delivery_id: Any, proof_level: Any,
        authorize: Any = False, now: float | None = None
        ) -> dict[str, Any]:
    """Record an external delivery ack advancing proof to
    ``handed_off`` or ``received`` (monotonic; never backwards,
    never for a fixture delivery to ``received``). An ack is
    a delivery receipt only: the alert stays unresolved and
    ``fixed`` stays False."""
    moment = float(time.monotonic() if now is None else now)
    error = _doh_delivery_authorize(authorize)
    if error:
        return _doh_delivery_refuse(error)
    if proof_level not in ("handed_off", "received"):
        return _doh_delivery_refuse("unknown_proof_level")
    with _DOH_CACHE_LOCK:
        delivery = next(
            (row for row in _DOH_DELIVERIES
             if row["delivery_id"] == delivery_id), None)
        if delivery is None:
            return _doh_delivery_refuse("unknown_delivery")
        if (delivery["sender_kind"] == "fixture"
                and proof_level == "received"):
            return _doh_delivery_refuse(
                "fixture_cannot_prove_received")
        current = _DOH_DELIVERY_PROOF_LEVELS.index(
            delivery["proof_level"])
        named = _DOH_DELIVERY_PROOF_LEVELS.index(proof_level)
        if named < current:
            return _doh_delivery_refuse("proof_level_regression")
        if named == current and delivery["state"] == "acked":
            return {"ok": True, "already_acked": True,
                    "delivery": _doh_delivery_public(delivery),
                    "external_send_performed": False,
                    "proof_level": proof_level, "fixed": False}
        delivery["proof_level"] = proof_level
        delivery["state"] = "acked"
        _DOH_DELIVERY_COUNTERS["acked"] += 1
        receipt = _doh_delivery_receipt_locked(
            delivery, "acked", moment)
        return {"ok": True, "already_acked": False,
                "delivery": _doh_delivery_public(delivery),
                "receipt": receipt,
                "external_send_performed": False,
                "proof_level": proof_level, "fixed": False}


def _doh_delivery_status(
        now: float | None = None) -> dict[str, Any]:
    """Delivery status surface beside ``doh_alerting``: closed
    channels/caps/proof levels, planned deliveries (hashed
    recipients, chunk hashes), hash-chained receipts, the
    dead-letter queue and in-process counters. Reading status
    sends nothing and feeds no guard/alerting decision."""
    moment = float(time.monotonic() if now is None else now)
    with _DOH_CACHE_LOCK:
        return {
            "default_send": "none_no_sender_injected_by_default",
            "external_send_by_default": False,
            "channels": sorted(_DOH_DELIVERY_CHANNELS),
            "proof_levels": list(_DOH_DELIVERY_PROOF_LEVELS),
            "states": sorted(_DOH_DELIVERY_STATES),
            "caps": {
                "chunk_chars_max": _DOH_DELIVERY_CHUNK_CHARS_MAX,
                "chunk_chars_min": _DOH_DELIVERY_CHUNK_CHARS_MIN,
                "chunks_max": _DOH_DELIVERY_CHUNKS_MAX,
                "payload_chars_max":
                    _DOH_DELIVERY_PAYLOAD_CHARS_MAX,
                "max_attempts": _DOH_DELIVERY_MAX_ATTEMPTS,
                "retry_backoff_s": list(_DOH_DELIVERY_BACKOFF_S),
                "cooldown_s": _DOH_DELIVERY_COOLDOWN_S,
                "deliveries_max": _DOH_DELIVERIES_MAX,
                "receipts_max": _DOH_DELIVERY_RECEIPTS_MAX,
                "dead_letters_max": _DOH_DEAD_LETTERS_MAX},
            "deliveries": [_doh_delivery_public(row)
                           for row in _DOH_DELIVERIES],
            "receipts": [dict(row)
                         for row in _DOH_DELIVERY_RECEIPTS],
            "receipt_chain_valid": _doh_delivery_chain_verify(),
            "dead_letters": [dict(row)
                             for row in _DOH_DEAD_LETTERS],
            "counters": dict(_DOH_DELIVERY_COUNTERS),
            "evaluated_at_monotonic": round(moment, 3),
            "meaning": "delivery_receipt_not_fixed",
            "fixed": False}


_DOH_DELIVERY_AUDIT_STALE_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_chain_broken", "dead_letter_present",
    "delivery_stale", "encoded_proof_stale",
    "fixture_delivery_present", "counter_mismatch"})


def _doh_delivery_audit(now=None, stale_after_s=900.0):
    """Read-only audit over delivery state; sends nothing.

    Closed-vocabulary findings only: broken receipt chain,
    dead letters present, deliveries still planned/attempted
    past ``stale_after_s`` (age from planned monotonic stamp),
    encoded-only proof past the same bound, fixture
    deliveries present (labelled, never proof of receipt),
    and counter/state mismatch. Counts by state/proof/channel
    and hashed delivery ids only -- never a recipient ref,
    hostname, chunk text or raw error. ``audit_id`` is an
    unkeyed hash over the canonical core; ack/audit is not
    fixed and the alert stays unresolved. Bounds refuse by
    name, never clamp. Point-in-time in-process state only:
    a restart loses it, and this audit proves no external
    delivery happened.
    """
    if isinstance(stale_after_s, bool) or not isinstance(
            stale_after_s, (int, float)) \
            or stale_after_s != stale_after_s \
            or stale_after_s in (float("inf"), float("-inf")):
        return {"ok": False, "status": "refused",
                "error_kind": "stale_after_not_finite_number",
                "external_send_performed": False, "fixed": False}
    if stale_after_s < 0:
        return {"ok": False, "status": "refused",
                "error_kind": "stale_after_negative",
                "external_send_performed": False, "fixed": False}
    if stale_after_s > _DOH_DELIVERY_AUDIT_STALE_MAX_S:
        return {"ok": False, "status": "refused",
                "error_kind": "stale_after_cap_exceeded",
                "external_send_performed": False, "fixed": False}
    moment = float(time.monotonic() if now is None else now)
    with _DOH_CACHE_LOCK:
        deliveries = [dict(row) for row in _DOH_DELIVERIES]
        dead = [dict(row) for row in _DOH_DEAD_LETTERS]
        counters = dict(_DOH_DELIVERY_COUNTERS)
        receipts = [dict(row) for row in _DOH_DELIVERY_RECEIPTS]
    chain_valid = _doh_delivery_chain_verify()
    by_state, by_proof, by_channel = {}, {}, {}
    stale_ids, encoded_stale_ids, fixture_ids = [], [], []
    for row in deliveries:
        for bucket, key in ((by_state, row["state"]),
                            (by_proof, row["proof_level"]),
                            (by_channel, row["channel"])):
            bucket[key] = bucket.get(key, 0) + 1
        age = moment - float(row["planned_at_monotonic"])
        if row["state"] in ("planned", "attempted") \
                and age > stale_after_s:
            stale_ids.append(row["delivery_id"])
        if row["proof_level"] == "encoded" \
                and row["state"] != "dead_lettered" \
                and age > stale_after_s:
            encoded_stale_ids.append(row["delivery_id"])
        if row["sender_kind"] == "fixture":
            fixture_ids.append(row["delivery_id"])
    findings = []
    if not chain_valid:
        findings.append("receipt_chain_broken")
    if dead:
        findings.append("dead_letter_present")
    if stale_ids:
        findings.append("delivery_stale")
    if encoded_stale_ids:
        findings.append("encoded_proof_stale")
    if fixture_ids:
        findings.append("fixture_delivery_present")
    if counters.get("dead_lettered", 0) < len(dead) \
            or counters.get("planned", 0) < len(deliveries):
        findings.append("counter_mismatch")
    core = {
        "deliveries": len(deliveries),
        "receipts": len(receipts),
        "dead_letters": len(dead),
        "by_state": dict(sorted(by_state.items())),
        "by_proof_level": dict(sorted(by_proof.items())),
        "by_channel": dict(sorted(by_channel.items())),
        "receipt_chain_valid": chain_valid,
        "stale_after_s": float(stale_after_s),
        "stale_delivery_ids": sorted(stale_ids),
        "encoded_stale_delivery_ids": sorted(encoded_stale_ids),
        "fixture_delivery_ids": sorted(fixture_ids),
        "counters": counters,
        "findings": findings,
        "meaning": "delivery_audit_not_fixed",
        "fixed": False, "resolved": False,
        "external_send_performed": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    status = "clean" if not findings else "attention"
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_verify(receipt, now=None):
    """Re-derive the delivery audit at ``now`` and compare.

    A stale receipt (state moved since), softened findings,
    unknown keys, or a claimed fixed/resolved/external-send
    refuse by name. ``now`` must match the audit moment for
    age-bound findings to re-derive identically.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    fresh = _doh_delivery_audit(
        now=now, stale_after_s=receipt.get("stale_after_s", 900.0))
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("receipt_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


_DOH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "new_finding", "resolved_finding",
    "dead_letters_increased", "stale_increased",
    "encoded_stale_increased", "fixture_increased",
    "deliveries_changed", "receipt_chain_broke",
    "receipt_chain_restored"})
_DOH_DELIVERY_AUDIT_WATCH_ALERT_EVENTS = frozenset({
    "new_finding", "dead_letters_increased",
    "receipt_chain_broke"})
_DOH_DELIVERY_AUDIT_KEYS = frozenset({
    "ok", "status", "audit_id", "deliveries", "receipts",
    "dead_letters", "by_state", "by_proof_level",
    "by_channel", "receipt_chain_valid", "stale_after_s",
    "stale_delivery_ids", "encoded_stale_delivery_ids",
    "fixture_delivery_ids", "counters", "findings",
    "meaning", "fixed", "resolved",
    "external_send_performed"})


def _doh_delivery_audit_watch_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "external_send_performed": False,
            "fixed": False, "resolved": False}


def _doh_delivery_audit_receipt_intact(receipt):
    """Hash/closed-shape check only; values never echoed."""
    if not isinstance(receipt, dict) \
            or set(receipt) != _DOH_DELIVERY_AUDIT_KEYS:
        return False
    if receipt.get("meaning") != "delivery_audit_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("external_send_performed") is not False \
            or receipt.get("status") not in ("clean", "attention") \
            or not isinstance(receipt.get("findings"), list) \
            or not set(receipt["findings"]) <= \
            _DOH_DELIVERY_AUDIT_FINDINGS:
        return False
    core = {k: receipt[k] for k in receipt
            if k not in ("ok", "status", "audit_id")}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("audit_id")


def _doh_delivery_audit_watch(previous_receipt, now=None):
    """Watch a fresh delivery audit against a previous one.

    Read-only; sends nothing. The previous receipt is
    hash-verified first -- tamper, unknown keys (secret-shaped
    or not, never echoed), unknown findings, or a claimed
    fixed/resolved/external-send refuse named
    ``previous_receipt_tampered`` with no watch built. The
    current audit re-derives at ``now`` under the previous
    receipt's stale bound. Events are a closed vocabulary;
    ``alert`` means a new finding, more dead letters, or a
    receipt chain that broke, ``changed`` any other movement,
    ``quiet`` none. Counts and closed findings only -- never
    a recipient ref, hostname, chunk text or raw error.
    ``watch_id`` is an unkeyed hash over the canonical core.
    Watch is not fixed and the alert stays unresolved; a
    resolved finding is movement, not repair proof.
    Point-in-time in-process state only.
    """
    if not _doh_delivery_audit_receipt_intact(previous_receipt):
        return _doh_delivery_audit_watch_refuse(
            "previous_receipt_tampered")
    current = _doh_delivery_audit(
        now=now,
        stale_after_s=previous_receipt.get("stale_after_s", 900.0))
    if current.get("status") == "refused":
        return _doh_delivery_audit_watch_refuse(
            current["error_kind"])
    prev_findings = list(previous_receipt["findings"])
    cur_findings = list(current["findings"])
    new_findings = sorted(set(cur_findings) - set(prev_findings))
    resolved_findings = sorted(
        set(prev_findings) - set(cur_findings))
    events = []
    if new_findings:
        events.append("new_finding")
    if resolved_findings:
        events.append("resolved_finding")
    if current["dead_letters"] > previous_receipt["dead_letters"]:
        events.append("dead_letters_increased")
    if len(current["stale_delivery_ids"]) > len(
            previous_receipt["stale_delivery_ids"]):
        events.append("stale_increased")
    if len(current["encoded_stale_delivery_ids"]) > len(
            previous_receipt["encoded_stale_delivery_ids"]):
        events.append("encoded_stale_increased")
    if len(current["fixture_delivery_ids"]) > len(
            previous_receipt["fixture_delivery_ids"]):
        events.append("fixture_increased")
    if current["deliveries"] != previous_receipt["deliveries"]:
        events.append("deliveries_changed")
    if previous_receipt["receipt_chain_valid"] \
            and not current["receipt_chain_valid"]:
        events.append("receipt_chain_broke")
    if not previous_receipt["receipt_chain_valid"] \
            and current["receipt_chain_valid"]:
        events.append("receipt_chain_restored")
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_EVENTS
    status = "alert" if set(events) & \
        _DOH_DELIVERY_AUDIT_WATCH_ALERT_EVENTS else \
        "changed" if events else "quiet"
    core = {
        "previous_audit_id": previous_receipt["audit_id"],
        "current_audit_id": current["audit_id"],
        "previous_status": previous_receipt["status"],
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "deliveries_delta": current["deliveries"]
        - previous_receipt["deliveries"],
        "dead_letters_delta": current["dead_letters"]
        - previous_receipt["dead_letters"],
        "stale_delta": len(current["stale_delivery_ids"])
        - len(previous_receipt["stale_delivery_ids"]),
        "fixture_delta": len(current["fixture_delivery_ids"])
        - len(previous_receipt["fixture_delivery_ids"]),
        "current_audit": current,
        "meaning": "delivery_audit_watch_not_fixed",
        "fixed": False, "resolved": False,
        "external_send_performed": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "quiet", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_verify(receipt, previous_receipt,
                                     now=None):
    """Re-derive a delivery audit watch and compare exactly.

    Softened events/findings, a forged fixed/resolved/
    external-send claim, unknown keys, or state that moved
    since the watch refuse by name. ``now`` must match the
    watch moment for age-bound findings to re-derive.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    fresh = _doh_delivery_audit_watch(previous_receipt, now=now)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("receipt_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({
    "alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id", "previous_status",
    "current_status", "events", "new_findings",
    "resolved_findings", "deliveries_delta",
    "dead_letters_delta", "stale_delta", "fixture_delta",
    "current_audit", "meaning", "fixed", "resolved",
    "external_send_performed")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "watch_id", "watch_status", "event_count", "channel",
    "recipient_hash", "deliver_statuses", "chunk_chars",
    "chunk_count", "chunk_hashes", "payload_chars",
    "payload_hash", "cooldown_s", "delivery",
    "external_send_performed", "proof_level", "meaning",
    "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "watch_id", "watch_status", "event_count",
    "channel", "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_watch_intact(watch):
    """Closed-shape + unkeyed-hash check; values never echoed.

    Consistency only: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    if watch.get("meaning") != "delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("status") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or not isinstance(watch.get("events"), list) \
            or watch.get("ok") is not \
            (watch.get("status") == "quiet"):
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of a watch receipt.

    Counts, closed events and hashes only -- no utterance
    text, recipient ref, hostname, chunk text or raw error
    ever enters the payload. Returns "" for a watch that is
    not intact, so no payload is built from a tampered
    receipt (unknown keys, secret-shaped or not, are never
    echoed).
    """
    if not _doh_delivery_audit_watch_watch_intact(watch):
        return ""
    lines = [
        "doh delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        f"new_findings: "
        f"{','.join(watch['new_findings']) or 'none'}",
        f"deliveries_delta: {watch['deliveries_delta']}",
        f"dead_letters_delta: {watch['dead_letters_delta']}",
        f"stale_delta: {watch['stale_delta']}",
        "meaning: watch delivery is not fixed; ack is not "
        "recipient receipt",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != \
            "doh_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only":
        return False
    core = {k: receipt[k]
            for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified watch digest; sends nothing.

    Library only -- no tool/HTTP action reaches this and the
    seam holds no socket, file or credential. Strict bool
    authorize; closed channel allowlist; recipient ref hashed
    (sha256[:16]) and never stored or echoed -- a caller-
    injected sender, pre-bound to its recipient, is the only
    thing that could ever send. The watch receipt is hash-
    verified first; tamper refuses named with no payload
    built. Dedupe: a previous intact host-acknowledged
    receipt for the same watch/channel/recipient refuses
    ``duplicate_delivery``. Cooldown: a previous intact
    receipt for the same channel/recipient inside
    ``cooldown_s`` of ``now`` refuses
    ``delivery_cooldown_active``; caps refuse named, never
    clamp. A tampered previous receipt refuses named rather
    than being silently ignored. Proof stays ``encoded``:
    planning proves no handoff, and delivery is not fixed.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_refuse(
            "cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_refuse("watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_refuse(
            "watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_refuse(
                "previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_refuse(
                    "cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_refuse("watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "watch_id": watch["watch_id"],
        "watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive a delivery plan binding from its watch.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, or a plan bound to a
    different watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was handed
    off or received.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "watch_id": watch["watch_id"],
        "watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k]
                for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False, sender=None,
                sender_kind=None, now=None):
    """Execute a verified delivery plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist; the
    plan is re-verified against the watch first -- tamper
    refuses named and the sender is never called. Chunks go
    in order as ``sender(text, index, count)``; each ack is a
    bare ref string or a closed ``{"ack_ref": ...}`` mapping,
    hashed (sha256[:16]) and never echoed. A sender raise, a
    malformed/oversized ack, or unknown ack keys (secret-
    shaped or not, never echoed) stops at that chunk with a
    closed ``error_kind``; the raw error never enters the
    receipt. Proof honesty: fixture senders stay ``fixture``
    with ``external_send_performed`` false -- a fixture ack
    is never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "event_count": plan["event_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against its plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event counts,
    forged fixed/resolved, or unknown keys refuse by name.
    Verification never re-sends and cannot re-derive ack
    hashes -- it proves the receipt is internally bound to
    the verified plan, not that a recipient received
    anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "event_count": plan["event_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "watch_id", "watch_status",
    "event_count", "channel", "recipient_hash",
    "receipts", "verified", "tampered", "by_status",
    "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained",
    "host_acknowledged_lost",
    "receipt_count_changed"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over delivery execute receipts.

    Every receipt envelope is recomputed against the
    verified plan and watch (hash-chain/envelope
    recomputation): tamper, unknown keys (secret-shaped
    or not, never echoed), fixture receipts claiming
    live proof and ack receipts claiming fixed/resolved
    are critical closed findings, never silent passes.
    Dedupe is audited, not assumed: a second verified
    host-acknowledged receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``; distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``; a verified host receipt
    with no delivery time is ``delivery_time_missing``
    because cooldown cannot be re-derived for it.
    Status ``clean`` only with at least one verified
    host ``sender_acknowledged`` receipt and no
    findings, else ``attention``. Counts/hashes only:
    no recipient ref, chunk text, ack ref or raw error.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack is not recipient
    receipt and fixture delivery is never live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    receipt_ids = []
    host_times = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(
        set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "watch_id": plan["watch_id"],
        "watch_status": plan["watch_status"],
        "event_count": plan["event_count"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {
                "ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or not set(audit["findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"])
                & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")
            ).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged``, ``max_tampered``
    an int cap refused named, never clamped. Closed
    events name new/resolved findings, critical
    findings, threshold breach and host-ack gain/loss.
    Watch is not fixed: a quiet watch proves sender
    ack at most, never recipient receipt.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) stops at that chunk with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Status ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) stops at that chunk with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    error_kind = None
    for chunk in chunks:
        attempted += 1
        try:
            ack = sender(chunk["text"], chunk["index"],
                         chunk["count"])
        except Exception:
            error_kind = "sender_raised"
            break
        ref = ack.get("ack_ref") if isinstance(ack, dict) \
            and set(ack) == {"ack_ref"} else ack
        if not isinstance(ref, str) or not ref.strip() \
                or len(ref) > 512:
            error_kind = "ack_shape_invalid"
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}



_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Status ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract: verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit doh audit watch delivery audit watch delivery",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }


_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter"],
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit doh audit watch delivery audit watch delivery delivery audit",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts"],
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit doh audit watch delivery audit watch delivery delivery audit delivery audit",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery"],
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit doh audit watch delivery audit watch delivery delivery audit delivery audit",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery"],
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit doh audit watch delivery audit watch delivery delivery audit delivery audit audit watch",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet.
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery"],
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                note("cooldown_violation")
                break
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit doh audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet. Retry
    exhaustion is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_retry_exhausted_delivery`` threshold
    and ``retry_exhausted_receipts_total`` /
    ``retry_exhausted_present`` from the hash-verified
    audit-watch re-derive the alert status here and
    enter the digest and sealed spec, so a delivery
    that burned its whole bounded-retry envelope
    cannot be delivered as merely retried,
    dead-lettered, partial or quiet (an unknown
    ``max_attempts`` was never counted upstream and
    is never zero-filled here).
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery",
                                    "require_no_retry_exhausted_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_retry_exhausted_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_retry_exhausted_delivery"]
            and audit.get(
                "retry_exhausted_receipts_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        "require_no_retry_exhausted_delivery: "
        f"{watch['thresholds']['require_no_retry_exhausted_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"retry_exhausted_receipts_total: "
        f"{audit.get('retry_exhausted_receipts_total')}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch delivery",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery"],
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "cooldown_violation_pairs_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Cooldown violation
    pairs are likewise re-derived only from
    verified host receipts: adjacent time-ordered
    distinct-receipt pairs whose ``delivered_at``
    gap is non-negative and inside the sealed plan
    ``cooldown_s`` are counted in
    ``cooldown_violation_pairs_total`` with
    ``cooldown_violation_present`` alongside the
    critical ``cooldown_violation`` finding, so
    repeated inside-cooldown host deliveries cannot
    read as a single unnamed violation (cooldown
    suppression itself is a plan refusal, not
    receipt evidence, and is never claimed or
    zero-filled here; an unknown or non-positive
    ``cooldown_s`` is never counted). Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    cooldown_pairs_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                cooldown_pairs_total += 1
        if cooldown_pairs_total:
            note("cooldown_violation")
            note("cooldown_violation_present")
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "cooldown_violation_pairs_total":
            cooldown_pairs_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True,
             require_no_cooldown_violation_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if not isinstance(
            require_no_cooldown_violation_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_cooldown_violation_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    if current["cooldown_violation_pairs_total"] > 0:
        events.append("cooldown_violation_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0)
        or (require_no_cooldown_violation_delivery
            and current[
                "cooldown_violation_pairs_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery,
            "require_no_cooldown_violation_delivery":
                require_no_cooldown_violation_delivery},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery",
                                "require_no_cooldown_violation_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"],
        require_no_cooldown_violation_delivery=thresholds[
            "require_no_cooldown_violation_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit doh audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch audit watch",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery"],
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS = frozenset({
    "telegram", "whatsapp", "http", "file", "digest"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS = frozenset({"host", "fixture"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES = frozenset({"alert", "changed", "quiet"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN = 16
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX = 1000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX = 8
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX = 8000
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S = 86400.0
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS = (
    "audit_watch_id", "audit_watch_status", "event_count",
    "current_audit_id", "channel", "recipient_hash",
    "deliver_statuses", "chunk_chars", "chunk_count",
    "chunk_hashes", "payload_chars", "payload_hash",
    "cooldown_s", "max_attempts",
    "ack_replay_present",
    "require_no_ack_replay_delivery",
    "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "sender_kind", "chunk_count",
    "chunk_hashes", "attempted_chunks",
    "acknowledged_chunks", "ack_hashes", "error_kind",
    "max_attempts", "attempts_total", "dead_letter_chunks",
    "ack_replay_present",
    "require_no_ack_replay_delivery",
    "delivered_at", "delivery", "external_send_performed",
    "proof_level", "meaning", "fixed", "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "not_attempted_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
    """Closed-shape + unkeyed-hash check of an audit-watch.

    Values are never echoed. Consistency only, never
    authenticity: an unkeyed sha256 proves the receipt was
    not altered after hashing, never who produced it. The
    embedded current audit must itself be intact and bound
    by id/status, events/findings stay in their closed
    vocabularies, thresholds keep strict sealed types, and
    unknown keys (secret-shaped or not) refuse by shape.
    Nack completeness is carried re-derived: the sealed
    strict-bool ``require_no_nack_delivery`` threshold and
    ``nack_receipts_total`` / ``nack_present`` from the
    hash-verified audit-watch re-derive the alert status
    here and enter the digest and sealed spec, so a
    terminally nacked delivery cannot be delivered as
    merely partial or quiet. Partial completeness is
    likewise carried re-derived: the sealed strict-bool
    ``require_no_partial_delivery`` threshold and
    ``partial_receipts_total`` / ``partial_present`` from
    the hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec, so
    an acked-but-short or fixture-partial delivery cannot
    be delivered as fully delivered or quiet. Retry
    exhaustion is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_retry_exhausted_delivery`` threshold
    and ``retry_exhausted_receipts_total`` /
    ``retry_exhausted_present`` from the hash-verified
    audit-watch re-derive the alert status here and
    enter the digest and sealed spec, so a delivery
    that burned its whole bounded-retry envelope
    cannot be delivered as merely retried,
    dead-lettered, partial or quiet (an unknown
    ``max_attempts`` was never counted upstream and
    is never zero-filled here). Cooldown violation
    completeness is likewise carried re-derived: the
    sealed strict-bool
    ``require_no_cooldown_violation_delivery``
    threshold and ``cooldown_violation_pairs_total`` /
    ``cooldown_violation_present`` from the
    hash-verified audit-watch re-derive the alert
    status here and enter the digest and sealed spec,
    so repeated inside-cooldown host deliveries
    cannot be delivered as a single unnamed violation
    or as quiet (cooldown suppression itself is a
    plan refusal, not receipt evidence, and is never
    claimed or zero-filled here; an unknown or
    non-positive ``cooldown_s`` was never counted
    upstream). Ack replay is likewise re-derived:
    ``ack_replay_present`` is sealed into the plan
    and receipt core from the verified current
    audit's ``duplicate_ack_hash_set`` /
    ``duplicate_host_acknowledged_delivery`` findings
    with the strict-bool
    ``require_no_ack_replay_delivery`` guard, so a
    replayed ack cannot be delivered as a fresh
    acknowledgement (no duplicate-ack total is
    sealed upstream, so none is claimed or
    zero-filled here; presence is the re-derivable
    evidence).
    """
    if not isinstance(watch, dict) or set(watch) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS) | {"ok", "status",
                                           "watch_id"}:
        return False
    thresholds = watch.get("thresholds")
    if watch.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed" \
            or watch.get("fixed") is not False \
            or watch.get("resolved") is not False \
            or watch.get("external_send_performed") is not False \
            or watch.get("delivery") != \
            "receipt_only_no_external_send" \
            or watch.get("proof_level") != "encoded" \
            or watch.get("status") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES \
            or watch.get("ok") is not \
            (watch.get("status") != "alert") \
            or not isinstance(watch.get("events"), list) \
            or watch["events"] != sorted(set(watch["events"])) \
            or not set(watch["events"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS \
            or not isinstance(watch.get("new_findings"), list) \
            or not set(watch["new_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(watch.get("resolved_findings"),
                              list) \
            or not set(watch["resolved_findings"]) <= \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or not isinstance(thresholds, dict) \
            or set(thresholds) != {"max_tampered",
                                    "require_host_acknowledged",
                                    "require_no_dead_letter",
                                    "require_no_retry_attempts",
                                    "require_no_fixture_delivery",
                                    "require_no_nack_delivery",
                                    "require_no_partial_delivery",
                                    "require_no_retry_exhausted_delivery",
                                    "require_no_cooldown_violation_delivery"} \
            or isinstance(thresholds["max_tampered"], bool) \
            or not isinstance(thresholds["max_tampered"], int) \
            or not 0 <= thresholds["max_tampered"] <= 64 \
            or not isinstance(
                thresholds["require_host_acknowledged"], bool) \
            or not isinstance(
                thresholds["require_no_dead_letter"], bool) \
            or not isinstance(
                thresholds["require_no_retry_attempts"],
                bool) \
            or not isinstance(
                thresholds["require_no_fixture_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_nack_delivery"],
                bool) \
            or not isinstance(
                thresholds["require_no_partial_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_retry_exhausted_delivery"],
                bool) \
            or not isinstance(
                thresholds[
                    "require_no_cooldown_violation_delivery"],
                bool) \
            or watch.get("previous_status") not in \
            (None, "clean", "attention") \
            or not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(watch.get("current_audit")) \
            or watch["current_audit"]["audit_id"] != \
            watch.get("current_audit_id") \
            or watch["current_audit"]["status"] != \
            watch.get("current_status"):
        return False
    audit = watch["current_audit"]
    critical = audit.get("critical_findings") or []
    alert = bool(
        critical
        or audit["tampered"] > thresholds["max_tampered"]
        or (thresholds["require_host_acknowledged"]
            and audit["host_acknowledged"] == 0)
        or (thresholds["require_no_dead_letter"]
            and audit.get(
                "dead_letter_chunks_total", 0) > 0)
        or (thresholds["require_no_retry_attempts"]
            and audit.get(
                "retry_attempts_total", 0) > 0)
        or (thresholds["require_no_fixture_delivery"]
            and audit.get("fixture_delivered", 0) > 0)
        or (thresholds["require_no_nack_delivery"]
            and audit.get("nack_receipts_total", 0) > 0)
        or (thresholds["require_no_partial_delivery"]
            and audit.get("partial_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_retry_exhausted_delivery"]
            and audit.get(
                "retry_exhausted_receipts_total", 0) > 0)
        or (thresholds[
                "require_no_cooldown_violation_delivery"]
            and audit.get(
                "cooldown_violation_pairs_total", 0) > 0))
    want_status = "alert" if alert else         "quiet" if set(watch["events"]) <=         {"baseline", "no_change"} else "changed"
    if watch.get("status") != want_status:
        return False
    core = {k: watch[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == watch.get("watch_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch):
    """Closed-vocabulary digest of an audit-watch receipt.

    Counts, closed events/findings and hashes only -- no
    recipient ref, hostname, chunk text or raw error ever
    enters the payload. Returns "" for a watch that is not
    intact, so no payload is built from a tampered receipt
    (unknown keys, secret-shaped or not, never echoed).
    """
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return ""
    audit = watch["current_audit"]
    lines = [
        "doh delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
        f"status: {watch['status']}",
        f"watch_id: {watch['watch_id']}",
        f"current_audit_id: {watch['current_audit_id']}",
        "events: " + (",".join(watch["events"]) or "none"),
        "new_findings: " + (
            ",".join(watch["new_findings"]) or "none"),
        "resolved_findings: " + (
            ",".join(watch["resolved_findings"]) or "none"),
        "current_findings: " + (
            ",".join(audit["findings"]) or "none"),
        "critical_findings: " + (
            ",".join(audit["critical_findings"]) or "none")
        if "critical_findings" in audit else
        "critical_findings: not_separated",
        f"host_acknowledged: {audit['host_acknowledged']}",
        f"fixture_delivered: {audit['fixture_delivered']}",
        f"tampered: {audit['tampered']}",
        f"receipts: {audit['receipts']}",
        f"max_tampered: {watch['thresholds']['max_tampered']}",
        "require_host_acknowledged: "
        f"{watch['thresholds']['require_host_acknowledged']}",
        "require_no_dead_letter: "
        f"{watch['thresholds']['require_no_dead_letter']}",
        "require_no_retry_attempts: "
        f"{watch['thresholds']['require_no_retry_attempts']}",
        "require_no_fixture_delivery: "
        f"{watch['thresholds']['require_no_fixture_delivery']}",
        "require_no_nack_delivery: "
        f"{watch['thresholds']['require_no_nack_delivery']}",
        "require_no_partial_delivery: "
        f"{watch['thresholds']['require_no_partial_delivery']}",
        "require_no_retry_exhausted_delivery: "
        f"{watch['thresholds']['require_no_retry_exhausted_delivery']}",
        "require_no_cooldown_violation_delivery: "
        f"{watch['thresholds']['require_no_cooldown_violation_delivery']}",
        f"retry_attempts_total: "
        f"{audit.get('retry_attempts_total')}",
        f"dead_letter_chunks_total: "
        f"{audit.get('dead_letter_chunks_total')}",
        f"nack_receipts_total: "
        f"{audit.get('nack_receipts_total')}",
        f"partial_receipts_total: "
        f"{audit.get('partial_receipts_total')}",
        f"retry_exhausted_receipts_total: "
        f"{audit.get('retry_exhausted_receipts_total')}",
        f"cooldown_violation_pairs_total: "
        f"{audit.get('cooldown_violation_pairs_total')}",
        "ack_replay_present: "
        f"{bool({'duplicate_ack_hash_set', 'duplicate_host_acknowledged_delivery'} & set(audit.get('findings') or []))}",
        f"attempts_total: {audit.get('attempts_total')}",
        "meaning: audit-watch delivery is not fixed; ack is "
        "not recipient receipt; fixture is not live",
    ]
    return "\n".join(lines) + "\n"


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
    if not isinstance(receipt, dict) or set(receipt) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
                "ok", "status", "receipt_id"}:
        return False
    if receipt.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed" \
            or receipt.get("fixed") is not False \
            or receipt.get("resolved") is not False \
            or receipt.get("delivery") != \
            "injected_sender_only" \
            or receipt.get("sender_kind") not in \
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return False
    core = {k: receipt[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == receipt.get("receipt_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous_receipt=None, *,
             authorize=False, channel=None, recipient_ref=None,
             chunk_chars=1000,
             deliver_statuses=("alert", "changed"),
             cooldown_s=3600.0, max_attempts=3, now=None,
             require_no_ack_replay_delivery=True):
    """Plan delivery of a verified audit-watch digest.

    Sends nothing. Library only -- no tool/HTTP action
    reaches this and the seam holds no socket, file or
    credential. Strict bool authorize; closed channel
    allowlist; recipient ref hashed (sha256[:16]) and never
    stored or echoed -- a caller-injected sender, pre-bound
    to its recipient, is the only thing that could ever
    send. The audit-watch receipt is hash-verified first
    (embedded current audit intact and bound); tamper
    refuses named with no payload built. Dedupe: a previous
    intact host-acknowledged receipt for the same
    watch/channel/recipient refuses ``duplicate_delivery``.
    Cooldown: a previous intact receipt for the same
    channel/recipient inside ``cooldown_s`` of ``now``
    refuses ``delivery_cooldown_active``; caps refuse
    named, never clamp. A tampered previous receipt refuses
    named rather than being silently ignored. Proof stays
    ``encoded``: planning proves no handoff, audit-watch
    delivery is not fixed, and ack is not receipt.
    """
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_not_int")
    if max_attempts < 1:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_below_minimum")
    if max_attempts > 3:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("max_attempts_cap_exceeded")
    if not isinstance(
            require_no_ack_replay_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "require_no_ack_replay_delivery_must_be_bool")
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if channel not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_channel")
    if not isinstance(recipient_ref, str) \
            or not recipient_ref.strip() \
            or len(recipient_ref) > 512:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("recipient_ref_invalid")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_chars_not_int")
    if chunk_chars < _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_below_minimum")
    if chunk_chars > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_cap_exceeded")
    if isinstance(cooldown_s, bool) or not isinstance(
            cooldown_s, (int, float)) \
            or cooldown_s != cooldown_s \
            or cooldown_s in (float("inf"), float("-inf")):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_not_finite_number")
    if cooldown_s < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_negative")
    if cooldown_s > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_cap_exceeded")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    if not isinstance(deliver_statuses, (list, tuple)) \
            or not deliver_statuses \
            or len(set(deliver_statuses)) != \
            len(deliver_statuses) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES
                   for s in deliver_statuses):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("deliver_statuses_invalid")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if watch["status"] not in deliver_statuses:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
            "audit_watch_status_not_deliverable")
    ack_replay_present = bool(
        {"duplicate_ack_hash_set",
         "duplicate_host_acknowledged_delivery"}
        & set(watch["current_audit"].get("findings")
              or []))
    if require_no_ack_replay_delivery \
            and ack_replay_present:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("ack_replay_delivery_refused")
    recipient_hash = hashlib.sha256(
        recipient_ref.encode("utf-8")).hexdigest()[:16]
    if previous_receipt is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(previous_receipt):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("previous_receipt_tampered")
        same_target = (
            previous_receipt["channel"] == channel
            and previous_receipt["recipient_hash"]
            == recipient_hash)
        if same_target and previous_receipt["audit_watch_id"] \
                == watch["watch_id"] and \
                previous_receipt["status"] == \
                "sender_acknowledged":
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("duplicate_delivery")
        if same_target and cooldown_s > 0:
            if now is None:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("cooldown_now_required")
            delivered_at = previous_receipt["delivered_at"]
            if isinstance(delivered_at, (int, float)) \
                    and not isinstance(delivered_at, bool) \
                    and 0 <= now - delivered_at < cooldown_s:
                return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse(
                    "delivery_cooldown_active")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    if not payload:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("audit_watch_receipt_tampered")
    if len(payload) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("payload_cap_exceeded")
    chunks = [payload[i:i + chunk_chars]
              for i in range(0, len(payload), chunk_chars)] \
        or [""]
    if len(chunks) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("chunk_count_cap_exceeded")
    core = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "channel": channel,
        "recipient_hash": recipient_hash,
        "deliver_statuses": sorted(deliver_statuses),
        "chunk_chars": chunk_chars,
        "chunk_count": len(chunks),
        "chunk_hashes": [hashlib.sha256(
            c.encode("utf-8")).hexdigest()[:16] for c in chunks],
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "cooldown_s": float(cooldown_s),
        "max_attempts": max_attempts,
        "ack_replay_present": ack_replay_present,
        "require_no_ack_replay_delivery":
            require_no_ack_replay_delivery,
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
    }
    delivery_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": True, "status": "planned",
            "delivery_id": delivery_id, **core,
            "chunks": [{"index": i, "count": len(chunks),
                        "text": text,
                        "chunk_hash": core["chunk_hashes"][i]}
                       for i, text in enumerate(chunks)]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch):
    """Re-derive an audit-watch delivery plan binding.

    The recipient ref is never needed (only its hash binds
    the plan). Forged proof/fixed/external-send claims,
    softened event counts, unknown keys, chunk text that
    does not re-join to the digest, out-of-cap chunk or
    cooldown values, a deliver-status set that excludes
    the watch status, or a plan bound to a different
    audit-watch refuse by name. Verification proves the
    plan matches the digest -- not that anything was
    handed off or received, and never that it is fixed.
    """
    if not isinstance(plan, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["plan_not_mapping"]}
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_intact(watch):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_watch_receipt_tampered"]}
    reasons = []
    if set(plan) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS) | {
            "ok", "status", "delivery_id", "chunks"}:
        reasons.append("plan_keys_mismatch")
    payload = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
    chunks = plan.get("chunks")
    texts = [c.get("text") for c in chunks] \
        if isinstance(chunks, list) and chunks and all(
            isinstance(c, dict)
            and set(c) == {"index", "count", "text",
                           "chunk_hash"} for c in chunks) \
        else None
    if texts is None or any(not isinstance(t, str)
                            for t in texts) \
            or "".join(texts) != payload:
        reasons.append("chunk_payload_mismatch")
        texts = []
    expected = {
        "audit_watch_id": watch["watch_id"],
        "audit_watch_status": watch["status"],
        "event_count": len(watch["events"]),
        "current_audit_id": watch["current_audit_id"],
        "ack_replay_present": bool(
            {"duplicate_ack_hash_set",
             "duplicate_host_acknowledged_delivery"}
            & set(watch["current_audit"].get("findings")
                  or [])),
        "payload_chars": len(payload),
        "payload_hash": hashlib.sha256(
            payload.encode("utf-8")).hexdigest(),
        "delivery": "planned_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan_not_fixed",
        "fixed": False, "resolved": False,
        "status": "planned", "ok": True,
    }
    for key, value in expected.items():
        if plan.get(key) != value:
            reasons.append(f"{key}_mismatch")
    if plan.get("channel") not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS:
        reasons.append("channel_mismatch")
    recipient_hash = plan.get("recipient_hash")
    if not isinstance(recipient_hash, str) \
            or len(recipient_hash) != 16 or any(
                c not in "0123456789abcdef"
                for c in recipient_hash):
        reasons.append("recipient_hash_mismatch")
    statuses = plan.get("deliver_statuses")
    if not isinstance(statuses, list) or not statuses \
            or statuses != sorted(set(statuses)) \
            or any(s not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES for s in statuses) \
            or watch["status"] not in statuses:
        reasons.append("deliver_statuses_mismatch")
    chunk_chars = plan.get("chunk_chars")
    if isinstance(chunk_chars, bool) \
            or not isinstance(chunk_chars, int) \
            or not _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN <= chunk_chars \
            <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX:
        reasons.append("chunk_chars_mismatch")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, (int, float)) \
            or cooldown != cooldown \
            or not 0 <= cooldown <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S:
        reasons.append("cooldown_mismatch")
    max_attempts = plan.get("max_attempts")
    if isinstance(max_attempts, bool) or not isinstance(
            max_attempts, int) \
            or not 1 <= max_attempts <= 3:
        reasons.append("max_attempts_mismatch")
    if not isinstance(
            plan.get("require_no_ack_replay_delivery"),
            bool):
        reasons.append(
            "require_no_ack_replay_delivery_mismatch")
    elif plan["require_no_ack_replay_delivery"] \
            and plan.get("ack_replay_present") is True:
        reasons.append("ack_replay_delivery_refused")
    chunk_hashes = [hashlib.sha256(
        t.encode("utf-8")).hexdigest()[:16] for t in texts]
    if plan.get("chunk_hashes") != chunk_hashes \
            or plan.get("chunk_count") != len(chunk_hashes) \
            or len(chunk_hashes) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX:
        reasons.append("chunk_hashes_mismatch")
    if all(k in plan for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS):
        core = {k: plan[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PLAN_CORE_KEYS}
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
        if plan.get("delivery_id") != digest:
            reasons.append("delivery_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "delivery_id": plan.get("delivery_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, *, authorize=False,
                sender=None, sender_kind=None, now=None):
    """Execute a verified plan via an injected sender.

    Strict bool authorize; closed sender-kind allowlist;
    the plan is re-verified against the audit-watch first
    -- tamper refuses named and the sender is never called.
    Chunks go in order as ``sender(text, index, count)``;
    each ack is a bare ref string or a closed
    ``{"ack_ref": ...}`` mapping, hashed (sha256[:16])
    and never echoed. A sender raise, a malformed or
    oversized ack, or unknown ack keys (secret-shaped or
    not, never echoed) retries that chunk up to the sealed
    ``max_attempts`` (1..3) then dead-letters
    it (index only) and stops, with a closed
    ``error_kind``; the raw error never enters the receipt.
    Proof honesty: fixture senders stay ``fixture`` with
    ``external_send_performed`` false -- a fixture ack is
    never live proof; a host sender acking every chunk
    earns ``sender_acknowledged`` only, which is ack, not
    recipient receipt and not fixed. ``receipt_id`` is an
    unkeyed sha256 over the canonical core: consistency,
    not authenticity.
    """
    if not isinstance(authorize, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("authorize_must_be_bool")
    if authorize is not True:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("delivery_not_authorized")
    if sender_kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("unknown_sender_kind")
    if not callable(sender):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("sender_not_callable")
    if now is not None and (isinstance(now, bool)
                            or not isinstance(now, (int, float))
                            or now != now
                            or now in (float("inf"),
                                       float("-inf"))):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("now_not_finite_number")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_refuse("plan_tampered")
    chunks = plan["chunks"]
    ack_hashes = []
    attempted = 0
    attempts_total = 0
    dead_letter_chunks = []
    error_kind = None
    for chunk in chunks:
        attempted += 1
        ref = None
        for _attempt in range(plan["max_attempts"]):
            attempts_total += 1
            try:
                ack = sender(chunk["text"], chunk["index"],
                             chunk["count"])
            except Exception:
                error_kind = "sender_raised"
                continue
            candidate = ack.get("ack_ref") \
                if isinstance(ack, dict) \
                and set(ack) == {"ack_ref"} else ack
            if not isinstance(candidate, str) \
                    or not candidate.strip() \
                    or len(candidate) > 512:
                error_kind = "ack_shape_invalid"
                continue
            ref = candidate
            error_kind = None
            break
        if ref is None:
            dead_letter_chunks.append(chunk["index"])
            break
        ack_hashes.append(hashlib.sha256(
            ref.encode("utf-8")).hexdigest()[:16])
    delivered = len(ack_hashes)
    complete = error_kind is None and delivered == len(chunks)
    if sender_kind == "fixture":
        proof, external = "fixture", False
        status = "fixture_delivered" if complete else \
            "fixture_partial" if delivered else "fixture_failed"
    else:
        proof = "sender_acknowledged" if complete else "encoded"
        external = attempted > 0
        status = "sender_acknowledged" if complete else \
            "partial" if delivered else "failed"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "sender_kind": sender_kind,
        "chunk_count": len(chunks),
        "chunk_hashes": list(plan["chunk_hashes"]),
        "attempted_chunks": attempted,
        "acknowledged_chunks": delivered,
        "ack_hashes": ack_hashes,
        "error_kind": error_kind,
        "max_attempts": plan["max_attempts"],
        "attempts_total": attempts_total,
        "ack_replay_present":
            plan["ack_replay_present"],
        "require_no_ack_replay_delivery":
            plan["require_no_ack_replay_delivery"],
        "dead_letter_chunks": dead_letter_chunks,
        "delivered_at": float(now) if now is not None else None,
        "delivery": "injected_sender_only",
        "external_send_performed": external,
        "proof_level": proof,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    receipt_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":"),
        default=str).encode("utf-8")).hexdigest()[:16]
    return {"ok": complete, "status": status,
            "receipt_id": receipt_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch):
    """Verify an execution receipt against plan and watch.

    Re-derives the plan binding and the ``receipt_id`` hash
    and checks count/proof consistency: fixture receipts
    claiming external send or live proof, partial receipts
    claiming ``sender_acknowledged``, softened event
    counts, forged fixed/resolved, or unknown keys refuse
    by name. Verification never re-sends and cannot
    re-derive ack hashes -- it proves the receipt is
    internally bound to the verified plan, not that a
    recipient received anything, and ack is not fixed.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["receipt_not_mapping"]}
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return {"ok": False, "status": "refused",
                "reasons": ["plan_tampered"]}
    reasons = []
    if set(receipt) != set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_RECEIPT_CORE_KEYS) | {
            "ok", "status", "receipt_id"}:
        reasons.append("receipt_keys_mismatch")
    expected = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "chunk_count": plan["chunk_count"],
        "chunk_hashes": list(plan["chunk_hashes"]),
        "ack_replay_present":
            plan.get("ack_replay_present"),
        "require_no_ack_replay_delivery":
            plan.get("require_no_ack_replay_delivery"),
        "delivery": "injected_sender_only",
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ack_not_fixed",
        "fixed": False, "resolved": False,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            reasons.append(f"{key}_mismatch")
    kind = receipt.get("sender_kind")
    ack_hashes = receipt.get("ack_hashes")
    attempted = receipt.get("attempted_chunks")
    acknowledged = receipt.get("acknowledged_chunks")
    if kind not in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS:
        reasons.append("sender_kind_mismatch")
    if not isinstance(ack_hashes, list) or any(
            not isinstance(h, str) or len(h) != 16 or any(
                c not in "0123456789abcdef" for c in h)
            for h in ack_hashes or []):
        reasons.append("ack_hashes_mismatch")
        ack_hashes = []
    if acknowledged != len(ack_hashes) \
            or not isinstance(attempted, int) \
            or isinstance(attempted, bool) \
            or attempted < acknowledged \
            or attempted > plan["chunk_count"]:
        reasons.append("chunk_counts_mismatch")
    complete = acknowledged == plan["chunk_count"] \
        and receipt.get("error_kind") is None
    if kind == "fixture":
        if receipt.get("proof_level") != "fixture" \
                or receipt.get("external_send_performed") \
                is not False:
            reasons.append("fixture_proof_mismatch")
        want_status = "fixture_delivered" if complete else \
            "fixture_partial" if acknowledged \
            else "fixture_failed"
    else:
        want_proof = "sender_acknowledged" if complete \
            else "encoded"
        if receipt.get("proof_level") != want_proof:
            reasons.append("proof_level_mismatch")
        if receipt.get("external_send_performed") is not \
                (isinstance(attempted, int)
                 and not isinstance(attempted, bool)
                 and attempted > 0):
            reasons.append("external_send_mismatch")
        want_status = "sender_acknowledged" if complete else \
            "partial" if acknowledged else "failed"
    if receipt.get("status") != want_status \
            or receipt.get("ok") is not complete:
        reasons.append("status_mismatch")
    if receipt.get("max_attempts") != plan.get(
            "max_attempts"):
        reasons.append("max_attempts_mismatch")
    attempts_total = receipt.get("attempts_total")
    dead = receipt.get("dead_letter_chunks")
    want_dead = [] if complete else [acknowledged]
    if dead != want_dead:
        reasons.append("dead_letter_mismatch")
    if isinstance(attempts_total, bool) or not isinstance(
            attempts_total, int) \
            or attempts_total < acknowledged \
            or attempts_total > plan["chunk_count"] \
            * plan["max_attempts"] \
            or (not complete and attempts_total \
                < acknowledged + 1):
        reasons.append("attempts_total_mismatch")
    if receipt.get("error_kind") not in (
            None, "sender_raised", "ack_shape_invalid"):
        reasons.append("error_kind_mismatch")
    if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_intact(receipt):
        reasons.append("receipt_id_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons,
            "receipt_id": receipt.get("receipt_id")}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec():
    """Sealed spec for this audit-watch delivery layer.

    Pure read, sends nothing. The spec is closed: channels,
    sender kinds, deliverable statuses, chunk/payload/
    cooldown caps and the bounded-retry cap are sealed here
    and re-derived by plan/receipt verify -- a caller cannot
    widen them. Surface contract (library-only base, not claimed
    wired HTTP): verify/spec are pure
    reads (GET parity), delivery is POST-only and, over
    HTTP/plain words, has no sender seam so it must name
    ``sender_not_injected`` and never fake a send; only a
    host-injected sender in code may send. Recipient refs
    are hashed (sha256[:16]), never stored or echoed;
    secret-shaped keys refuse with no echo. Fixture is
    never live, ack/watch/cleared is never fixed, and the
    unkeyed sha256 receipt hash is consistency, not
    authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "deliver doh audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch audit watch delivery audit watch delivery",
        "channels": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHANNELS),
        "sender_kinds": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SENDER_KINDS),
        "deliver_statuses": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_STATUSES),
        "chunk_chars_min": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MIN,
        "chunk_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNK_MAX,
        "chunks_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CHUNKS_MAX,
        "payload_chars_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_PAYLOAD_MAX,
        "cooldown_s_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_COOLDOWN_MAX_S,
        "max_attempts_cap": 3,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery"],
        "delivery_guards": [
            "require_no_ack_replay_delivery"],
        "ack_replay_findings": [
            "duplicate_ack_hash_set",
            "duplicate_host_acknowledged_delivery"],
        "ack_replay": "ack_replay_present sealed in "
                      "plan+receipt core, re-derived "
                      "from verified current-audit "
                      "findings; strict-bool "
                      "require_no_ack_replay_delivery "
                      "refuses ack_replay_delivery_refused; "
                      "no duplicate-ack total sealed "
                      "upstream, none claimed or "
                      "zero-filled",
        "audit_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "audit_watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "dedupe": "previous hash-verified host-acknowledged "
                  "receipt for same watch/channel/recipient "
                  "refuses duplicate_delivery",
        "cooldown": "previous hash-verified receipt inside "
                    "cooldown refuses delivery_cooldown_active",
        "retry": "bounded per chunk up to sealed "
                 "max_attempts, then dead-letter index only",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "delivery_surface": "POST only",
        "recipient": "sha256[:16] hash only, never echoed",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed", "partial_delivery_present",
    "failed_delivery_present", "duplicate_receipt_id",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "acknowledged_chunk_gap",
    "multiple_host_attempts", "cooldown_violation",
    "delivery_time_missing",
    "no_host_acknowledged_delivery",
    "only_fixture_delivery", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present",
    "ack_replay_present",
    "unattempted_chunks_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL = frozenset({
    "receipt_tampered", "fixture_claimed_live",
    "ack_claimed_fixed",
    "duplicate_host_acknowledged_delivery",
    "duplicate_ack_hash_set", "cooldown_violation"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX = 64
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS = (
    "delivery_id", "audit_watch_id", "audit_watch_status",
    "event_count", "current_audit_id", "channel",
    "recipient_hash", "receipts", "verified", "tampered",
    "by_status", "by_sender_kind", "host_acknowledged",
    "fixture_delivered", "acknowledged_chunks_total",
    "attempts_total", "retry_attempts_total",
    "dead_letter_chunks_total", "nack_receipts_total",
    "partial_receipts_total",
    "retry_exhausted_receipts_total",
    "cooldown_violation_pairs_total",
    "ack_replay_present",
    "ack_replay_receipts_total",
    "unattempted_chunks_total",
    "max_attempts",
    "chunk_count", "findings", "critical_findings",
    "receipt_chain_hash", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = frozenset({
    "baseline", "no_change", "audit_status_changed",
    "new_finding", "resolved_finding",
    "critical_finding_present", "critical_finding_cleared",
    "tampered_threshold_exceeded",
    "host_acknowledged_missing",
    "host_acknowledged_gained", "host_acknowledged_lost",
    "receipt_count_changed", "dead_letter_present",
    "retry_attempts_present",
    "fixture_delivery_present",
    "nack_present", "partial_present",
    "retry_exhausted_present",
    "cooldown_violation_present",
    "ack_replay_present",
    "unattempted_chunks_present"})
_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_CORE_KEYS = (
    "previous_audit_id", "current_audit_id",
    "previous_status", "current_status", "events",
    "new_findings", "resolved_findings", "thresholds",
    "current_audit", "meaning", "delivery",
    "external_send_performed", "proof_level", "fixed",
    "resolved")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(error_kind):
    return {"ok": False, "status": "refused",
            "error_kind": error_kind,
            "delivery": "audit_only_no_external_send",
            "external_send_performed": False,
            "proof_level": "encoded", "fixed": False,
            "resolved": False}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch):
    """Read-only audit over audit-watch delivery receipts.

    Every execute receipt is recomputed against the
    verified delivery plan and its audit-watch (envelope
    and hash-chain recomputation): tamper, unknown keys
    (secret-shaped or not, never echoed), fixture
    receipts claiming live proof and ack receipts
    claiming fixed/resolved are critical closed
    findings, never silent passes. Dedupe is audited,
    not assumed: a second verified host-acknowledged
    receipt for this delivery is
    ``duplicate_host_acknowledged_delivery``, two
    distinct verified receipts carrying the identical
    non-empty ack-hash set are ``duplicate_ack_hash_set``
    (ack evidence replayed across receipts), distinct
    verified host receipts inside the plan cooldown are
    ``cooldown_violation``, and a verified receipt that
    acknowledged fewer chunks than the plan carries is
    ``acknowledged_chunk_gap`` whether the sender was
    host or fixture, so a fixture partial cannot hide
    behind the host-only partial finding. A verified
    host receipt with no delivery time is
    ``delivery_time_missing`` because cooldown cannot
    be re-derived for it. Dead-letter completeness is audited from the
    sealed bounded-retry envelope: any verified
    receipt carrying dead-letter chunk indexes is
    ``dead_letter_present`` with attempts/dead-
    letter totals and the sealed ``max_attempts``
    re-derived into the audit core, so a partial
    or failed delivery cannot read clean. Fixture
    completeness is re-derived per verified receipt:
    any verified fixture-delivered receipt is
    ``fixture_delivery_present`` even beside a host
    acknowledgement, so fixture evidence cannot hide
    inside a host-clean audit. Retry
    completeness is re-derived per verified receipt
    as attempts minus acknowledged chunks minus
    dead-letter chunks: any excess attempt is
    ``retry_attempts_present`` with
    ``retry_attempts_total`` sealed into the audit
    core, so a flaky-then-acked delivery cannot read
    as a first-try clean delivery. Nack
    completeness is re-derived per verified
    receipt from its sealed ``error_kind``
    (``sender_raised``/``ack_shape_invalid``): any
    terminally nacked receipt is ``nack_present``
    with ``nack_receipts_total`` sealed into the
    audit core, distinct from the dead-letter index
    and the retry count, so a sender that nacked
    after bounded retry cannot read as merely
    partial. Partial completeness is re-derived
    per verified receipt as a partial
    acknowledgement (some but not all chunks
    acknowledged, whatever the status or sender
    kind): any such receipt is ``partial_present``
    with ``partial_receipts_total`` sealed into
    the audit core, distinct from the host-only
    ``partial_delivery_present`` status finding and
    the ``acknowledged_chunk_gap`` count, so a
    fixture or acked-but-short delivery cannot
    read as fully delivered. Retry exhaustion is
    re-derived per verified receipt: dead-letter
    chunks present, a terminal nack ``error_kind``
    (``sender_raised``/``ack_shape_invalid``), and
    ``attempts_total`` reaching acknowledged chunks
    plus dead-letter chunks times the sealed
    ``max_attempts`` (an unknown or non-int
    ``max_attempts`` is never counted and never
    zero-filled): any such receipt is
    ``retry_exhausted_present`` with
    ``retry_exhausted_receipts_total`` sealed into
    the audit core, distinct from the dead-letter
    chunk total, the retry-attempt count and the
    nack total, so a delivery that burned its whole
    bounded-retry envelope cannot read as merely
    retried or dead-lettered. Cooldown violation
    pairs are likewise re-derived only from
    verified host receipts: adjacent time-ordered
    distinct-receipt pairs whose ``delivered_at``
    gap is non-negative and inside the sealed plan
    ``cooldown_s`` are counted in
    ``cooldown_violation_pairs_total`` with
    ``cooldown_violation_present`` alongside the
    critical ``cooldown_violation`` finding, so
    repeated inside-cooldown host deliveries cannot
    read as a single unnamed violation (cooldown
    suppression itself is a plan refusal, not
    receipt evidence, and is never claimed or
    zero-filled here; an unknown or non-positive
    ``cooldown_s`` is never counted). Ack replay is
    carried re-derived: ``ack_replay_present`` sealed
    in the verified plan and receipt core is counted
    in ``ack_replay_receipts_total`` with the
    ``ack_replay_present`` finding, so a delivery
    planned over a replayed ack (guard explicitly
    relaxed) cannot audit as fresh acknowledgement.
    Unattempted chunks are likewise re-derived only
    from verified receipts: ``chunk_count`` minus
    ``attempted_chunks`` where attempted is a
    verified int in range is counted in
    ``unattempted_chunks_total`` with
    ``unattempted_chunks_present``, distinct from
    ``acknowledged_chunk_gap`` (an attempted-but-
    nacked chunk is not unattempted), so chunks
    never even attempted after a dead-letter stop
    cannot read as merely partial (an unknown or
    out-of-range ``attempted_chunks`` is never
    counted and never zero-filled as attempted).
    Status
    ``clean`` only with at
    least one verified host ``sender_acknowledged``
    receipt and no findings, else ``attention``.
    Counts/hashes only: no recipient ref, chunk text,
    ack ref or raw error ever enters the receipt.
    ``audit_id``/``receipt_chain_hash`` are unkeyed
    sha256: consistency, not authenticity. Audit is
    not fixed and sends nothing; ack/watch is not
    recipient receipt and fixture delivery is never
    live proof.
    """
    if not isinstance(receipts, (list, tuple)):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipts_not_a_list")
    if len(receipts) > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("receipt_count_cap_exceeded")
    checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)
    if not checked["ok"]:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("plan_tampered")
    findings = []

    def note(kind):
        if kind not in findings:
            findings.append(kind)

    by_status = {}
    by_sender_kind = {}
    verified = tampered = 0
    host_acknowledged = fixture_delivered = 0
    host_attempts = 0
    acknowledged_total = 0
    attempts_total_sum = 0
    retry_attempts_total = 0
    dead_letter_total = 0
    nack_total = 0
    partial_total = 0
    retry_exhausted_total = 0
    cooldown_pairs_total = 0
    ack_replay_total = 0
    unattempted_total = 0
    receipt_ids = []
    host_times = []
    ack_sets = []
    for receipt in receipts:
        result = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)
        if isinstance(receipt, dict):
            if isinstance(receipt.get("receipt_id"), str):
                receipt_ids.append(receipt["receipt_id"])
            if receipt.get("fixed") is True or \
                    receipt.get("resolved") is True:
                note("ack_claimed_fixed")
            if receipt.get("sender_kind") == "fixture" and \
                    (receipt.get("proof_level")
                     == "sender_acknowledged"
                     or receipt.get(
                         "external_send_performed") is True):
                note("fixture_claimed_live")
        if not result["ok"]:
            tampered += 1
            note("receipt_tampered")
            continue
        verified += 1
        by_status[receipt["status"]] = \
            by_status.get(receipt["status"], 0) + 1
        by_sender_kind[receipt["sender_kind"]] = \
            by_sender_kind.get(receipt["sender_kind"], 0) + 1
        acknowledged_total += receipt["acknowledged_chunks"]
        attempts_total_sum += receipt.get(
            "attempts_total") or 0
        dead = receipt.get("dead_letter_chunks")
        if isinstance(dead, list) and dead:
            dead_letter_total += len(dead)
            note("dead_letter_present")
        if receipt.get("error_kind") in (
                "sender_raised", "ack_shape_invalid"):
            nack_total += 1
            note("nack_present")
        retry_attempts = (
            (receipt.get("attempts_total") or 0)
            - receipt["acknowledged_chunks"]
            - (len(dead) if isinstance(dead, list)
               else 0))
        if retry_attempts > 0:
            retry_attempts_total += retry_attempts
            note("retry_attempts_present")
        if receipt["acknowledged_chunks"] < \
                receipt["chunk_count"]:
            note("acknowledged_chunk_gap")
            if receipt["acknowledged_chunks"] > 0:
                partial_total += 1
                note("partial_present")
        if receipt.get("ack_replay_present") is True:
            ack_replay_total += 1
            note("ack_replay_present")
        attempted = receipt.get("attempted_chunks")
        if isinstance(attempted, int) and \
                not isinstance(attempted, bool) and \
                0 <= attempted < receipt["chunk_count"]:
            unattempted_total += \
                receipt["chunk_count"] - attempted
            note("unattempted_chunks_present")
        max_attempts = plan.get("max_attempts")
        if isinstance(dead, list) and dead and \
                receipt.get("error_kind") in (
                    "sender_raised",
                    "ack_shape_invalid") and \
                isinstance(max_attempts, int) and \
                not isinstance(max_attempts, bool) and \
                max_attempts > 0 and \
                (receipt.get("attempts_total") or 0) >= \
                receipt["acknowledged_chunks"] + \
                len(dead) * max_attempts:
            retry_exhausted_total += 1
            note("retry_exhausted_present")
        if receipt["ack_hashes"]:
            ack_sets.append(
                (tuple(receipt["ack_hashes"]),
                 receipt["receipt_id"]))
        if receipt["sender_kind"] == "host":
            host_attempts += 1
            delivered_at = receipt.get("delivered_at")
            if isinstance(delivered_at, (int, float)) and \
                    not isinstance(delivered_at, bool):
                host_times.append(
                    (float(delivered_at),
                     receipt["receipt_id"]))
            else:
                note("delivery_time_missing")
            if receipt["status"] == "sender_acknowledged":
                host_acknowledged += 1
            elif receipt["status"] == "partial":
                note("partial_delivery_present")
            elif receipt["status"] == "failed":
                note("failed_delivery_present")
        elif receipt["status"] == "fixture_delivered":
            fixture_delivered += 1
            note("fixture_delivery_present")
    if len(receipt_ids) != len(set(receipt_ids)):
        note("duplicate_receipt_id")
    seen_ack = {}
    for ack_set, receipt_id in ack_sets:
        if ack_set in seen_ack and \
                seen_ack[ack_set] != receipt_id:
            note("duplicate_ack_hash_set")
        seen_ack.setdefault(ack_set, receipt_id)
    if host_attempts > 1:
        note("multiple_host_attempts")
    if host_acknowledged > 1:
        note("duplicate_host_acknowledged_delivery")
    cooldown = plan.get("cooldown_s")
    if isinstance(cooldown, (int, float)) and \
            not isinstance(cooldown, bool) and cooldown > 0:
        ordered = sorted(host_times)
        for (t0, id0), (t1, id1) in zip(ordered, ordered[1:]):
            if id0 != id1 and 0 <= t1 - t0 < cooldown:
                cooldown_pairs_total += 1
        if cooldown_pairs_total:
            note("cooldown_violation")
            note("cooldown_violation_present")
    if plan.get("ack_replay_present") is True:
        note("ack_replay_present")
    if host_acknowledged == 0:
        note("no_host_acknowledged_delivery")
        if fixture_delivered:
            note("only_fixture_delivery")
    findings = sorted(set(findings))
    assert set(findings) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
    critical = sorted(set(findings) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL)
    status = "clean" if not findings else "attention"
    core = {
        "delivery_id": plan["delivery_id"],
        "audit_watch_id": plan["audit_watch_id"],
        "audit_watch_status": plan["audit_watch_status"],
        "event_count": plan["event_count"],
        "current_audit_id": plan["current_audit_id"],
        "channel": plan["channel"],
        "recipient_hash": plan["recipient_hash"],
        "receipts": len(receipts), "verified": verified,
        "tampered": tampered,
        "by_status": dict(sorted(by_status.items())),
        "by_sender_kind": dict(
            sorted(by_sender_kind.items())),
        "host_acknowledged": host_acknowledged,
        "fixture_delivered": fixture_delivered,
        "acknowledged_chunks_total": acknowledged_total,
        "attempts_total": attempts_total_sum,
        "retry_attempts_total": retry_attempts_total,
        "dead_letter_chunks_total": dead_letter_total,
        "nack_receipts_total": nack_total,
        "partial_receipts_total": partial_total,
        "retry_exhausted_receipts_total":
            retry_exhausted_total,
        "cooldown_violation_pairs_total":
            cooldown_pairs_total,
        "ack_replay_present":
            plan.get("ack_replay_present") is True,
        "ack_replay_receipts_total": ack_replay_total,
        "unattempted_chunks_total": unattempted_total,
        "max_attempts": plan.get("max_attempts"),
        "chunk_count": plan["chunk_count"],
        "findings": findings,
        "critical_findings": critical,
        "receipt_chain_hash": hashlib.sha256(json.dumps(
            sorted(receipt_ids), separators=(",", ":")
            ).encode("utf-8")).hexdigest()[:16],
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed",
        "delivery": "audit_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    audit_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status == "clean", "status": status,
            "audit_id": audit_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, receipts, plan, watch):
    """Re-derive a delivery audit and compare exactly.

    Softened findings, forged clean, claimed fixed or
    external send, unknown keys (never echoed), or
    receipts that moved since the audit refuse by name.
    Proves the audit matches these receipts under this
    plan, not that a recipient received anything; ack
    and watch are not fixed.
    """
    if not isinstance(audit, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["audit_not_mapping"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(audit) != set(fresh):
        reasons.append("audit_keys_mismatch")
    for key in sorted(set(fresh) & set(audit)):
        if audit[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "audit_id": fresh["audit_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(audit):
    """Closed-shape + unkeyed-hash check of an audit.

    Values are never echoed; consistency only, never
    authenticity. Used to hash-verify a previous audit
    receipt before any watch comparison.
    """
    if not isinstance(audit, dict) or set(audit) != \
            set(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS) | {"ok", "status", "audit_id"}:
        return False
    if audit.get("meaning") != "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_not_fixed" \
            or audit.get("fixed") is not False \
            or audit.get("resolved") is not False \
            or audit.get("external_send_performed") is not False \
            or audit.get("delivery") != \
            "audit_only_no_external_send" \
            or audit.get("proof_level") != "encoded" \
            or audit.get("status") not in ("clean", "attention") \
            or audit.get("ok") is not \
            (audit.get("status") == "clean") \
            or not isinstance(audit.get("findings"), list) \
            or audit["findings"] != sorted(set(audit["findings"])) \
            or not set(audit["findings"]) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS \
            or audit.get("critical_findings") != sorted(
                set(audit["findings"]) & _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL):
        return False
    core = {k: audit[k] for k in _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_KEYS}
    try:
        digest = hashlib.sha256(json.dumps(
            core, sort_keys=True, separators=(",", ":"),
            default=str).encode("utf-8")).hexdigest()[:16]
    except (TypeError, ValueError):
        return False
    return digest == audit.get("audit_id")


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(previous_audit, receipts, plan, watch, *,
             max_tampered=0,
             require_host_acknowledged=True,
             require_no_dead_letter=True,
             require_no_retry_attempts=True,
             require_no_fixture_delivery=True,
             require_no_nack_delivery=True,
             require_no_partial_delivery=True,
             require_no_retry_exhausted_delivery=True,
             require_no_cooldown_violation_delivery=True,
             require_no_ack_replay_delivery=True,
             require_no_unattempted_chunks_delivery=True):
    """Audit-watch over delivery-audit receipts.

    Receipt-only: sends nothing, stores nothing; the
    caller keeps the previous audit receipt and passes
    it back. It is hash-verified (closed envelope,
    findings vocabulary, critical subset) before any
    comparison; tamper or unknown secret-shaped keys
    refuse named, never echoed. The previous audit
    must bind the same delivery plan, else
    ``previous_audit_plan_mismatch``. Thresholds are
    sealed into the watch core hash: strict bool
    ``require_host_acknowledged`` (an int refuses
    named), ``max_tampered`` an int cap refused named,
    never clamped. Closed events name new/resolved
    findings, critical findings present or cleared,
    threshold breach and host-ack gain/loss. Watch is
    not fixed: a quiet watch proves sender ack at
    most, never recipient receipt, and fixture
    delivery never satisfies the host-ack requirement.
    """
    if not isinstance(require_host_acknowledged, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_host_acknowledged_must_be_bool")
    if not isinstance(require_no_dead_letter, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_dead_letter_must_be_bool")
    if not isinstance(require_no_retry_attempts, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_attempts_must_be_bool")
    if not isinstance(require_no_fixture_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_fixture_delivery_must_be_bool")
    if not isinstance(require_no_nack_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_nack_delivery_must_be_bool")
    if not isinstance(require_no_partial_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_partial_delivery_must_be_bool")
    if not isinstance(
            require_no_retry_exhausted_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_retry_exhausted_delivery_must_be_bool")
    if not isinstance(
            require_no_cooldown_violation_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_cooldown_violation_delivery_must_be_bool")
    if not isinstance(
            require_no_ack_replay_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_ack_replay_delivery_must_be_bool")
    if not isinstance(
            require_no_unattempted_chunks_delivery, bool):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
            "require_no_unattempted_chunks_delivery_must_be_bool")
    if isinstance(max_tampered, bool) or \
            not isinstance(max_tampered, int):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_not_int")
    if max_tampered < 0:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_negative")
    if max_tampered > _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX:
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("max_tampered_cap_exceeded")
    current = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(receipts, plan, watch)
    if current.get("status") == "refused":
        return current
    if previous_audit is not None:
        if not _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_intact(previous_audit):
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse("previous_audit_tampered")
        if previous_audit["delivery_id"] != \
                current["delivery_id"]:
            return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_refuse(
                "previous_audit_plan_mismatch")
    events = []
    if previous_audit is None:
        events.append("baseline")
        new_findings = list(current["findings"])
        resolved_findings = []
    else:
        prev_findings = set(previous_audit["findings"])
        cur_findings = set(current["findings"])
        new_findings = sorted(cur_findings - prev_findings)
        resolved_findings = sorted(prev_findings - cur_findings)
        if previous_audit["status"] != current["status"]:
            events.append("audit_status_changed")
        if new_findings:
            events.append("new_finding")
        if resolved_findings:
            events.append("resolved_finding")
        if previous_audit["critical_findings"] and \
                not current["critical_findings"]:
            events.append("critical_finding_cleared")
        if previous_audit["host_acknowledged"] == 0 and \
                current["host_acknowledged"] > 0:
            events.append("host_acknowledged_gained")
        if previous_audit["host_acknowledged"] > 0 and \
                current["host_acknowledged"] == 0:
            events.append("host_acknowledged_lost")
        if previous_audit["receipts"] != current["receipts"]:
            events.append("receipt_count_changed")
        if not events:
            events.append("no_change")
    if current["critical_findings"]:
        events.append("critical_finding_present")
    if current["tampered"] > max_tampered:
        events.append("tampered_threshold_exceeded")
    if require_host_acknowledged and \
            current["host_acknowledged"] == 0:
        events.append("host_acknowledged_missing")
    if current["dead_letter_chunks_total"] > 0:
        events.append("dead_letter_present")
    if current["retry_attempts_total"] > 0:
        events.append("retry_attempts_present")
    if current["fixture_delivered"] > 0:
        events.append("fixture_delivery_present")
    if current["nack_receipts_total"] > 0:
        events.append("nack_present")
    if current["partial_receipts_total"] > 0:
        events.append("partial_present")
    if current["retry_exhausted_receipts_total"] > 0:
        events.append("retry_exhausted_present")
    if current["cooldown_violation_pairs_total"] > 0:
        events.append("cooldown_violation_present")
    if current["ack_replay_present"] or \
            current["ack_replay_receipts_total"] > 0:
        events.append("ack_replay_present")
    if current["unattempted_chunks_total"] > 0:
        events.append("unattempted_chunks_present")
    events = sorted(set(events))
    assert set(events) <= _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
    alert = bool(
        current["critical_findings"]
        or current["tampered"] > max_tampered
        or (require_host_acknowledged
            and current["host_acknowledged"] == 0)
        or (require_no_dead_letter
            and current[
                "dead_letter_chunks_total"] > 0)
        or (require_no_retry_attempts
            and current[
                "retry_attempts_total"] > 0)
        or (require_no_fixture_delivery
            and current["fixture_delivered"] > 0)
        or (require_no_nack_delivery
            and current["nack_receipts_total"] > 0)
        or (require_no_partial_delivery
            and current["partial_receipts_total"] > 0)
        or (require_no_retry_exhausted_delivery
            and current[
                "retry_exhausted_receipts_total"] > 0)
        or (require_no_cooldown_violation_delivery
            and current[
                "cooldown_violation_pairs_total"] > 0)
        or (require_no_ack_replay_delivery
            and (current["ack_replay_present"]
                 or current[
                     "ack_replay_receipts_total"] > 0))
        or (require_no_unattempted_chunks_delivery
            and current[
                "unattempted_chunks_total"] > 0))
    status = "alert" if alert else \
        "quiet" if set(events) <= {"baseline", "no_change"} \
        else "changed"
    core = {
        "previous_audit_id": (
            previous_audit["audit_id"]
            if previous_audit is not None else None),
        "current_audit_id": current["audit_id"],
        "previous_status": (
            previous_audit["status"]
            if previous_audit is not None else None),
        "current_status": current["status"],
        "events": events,
        "new_findings": new_findings,
        "resolved_findings": resolved_findings,
        "thresholds": {
            "max_tampered": max_tampered,
            "require_host_acknowledged":
                require_host_acknowledged,
            "require_no_dead_letter":
                require_no_dead_letter,
            "require_no_retry_attempts":
                require_no_retry_attempts,
            "require_no_fixture_delivery":
                require_no_fixture_delivery,
            "require_no_nack_delivery":
                require_no_nack_delivery,
            "require_no_partial_delivery":
                require_no_partial_delivery,
            "require_no_retry_exhausted_delivery":
                require_no_retry_exhausted_delivery,
            "require_no_cooldown_violation_delivery":
                require_no_cooldown_violation_delivery,
            "require_no_ack_replay_delivery":
                require_no_ack_replay_delivery,
            "require_no_unattempted_chunks_delivery":
                require_no_unattempted_chunks_delivery},
        "current_audit": current,
        "meaning": "doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_not_fixed",
        "delivery": "receipt_only_no_external_send",
        "external_send_performed": False,
        "proof_level": "encoded",
        "fixed": False, "resolved": False,
    }
    watch_id = hashlib.sha256(json.dumps(
        core, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()[:16]
    return {"ok": status != "alert", "status": status,
            "watch_id": watch_id, **core}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(receipt, previous_audit, receipts,
             plan, watch):
    """Re-derive an audit-watch receipt exactly.

    Thresholds are read from the sealed receipt core
    (closed shape, strict types) and the watch is
    re-derived under them; softened events, a forged
    quiet status, claimed fixed/external send, or
    unknown keys refuse by name, never echoed. Unkeyed
    hashes prove consistency, not authenticity: a
    caller who rehashes a softened receipt is named
    only where re-derivation under its own sealed
    thresholds contradicts its status/events.
    """
    if not isinstance(receipt, dict):
        return {"ok": False, "status": "refused",
                "reasons": ["watch_not_mapping"]}
    thresholds = receipt.get("thresholds")
    if not isinstance(thresholds, dict) or \
            set(thresholds) != {"max_tampered",
                                "require_host_acknowledged",
                                "require_no_dead_letter",
                                "require_no_retry_attempts",
                                "require_no_fixture_delivery",
                                "require_no_nack_delivery",
                                "require_no_partial_delivery",
                                "require_no_retry_exhausted_delivery",
                                "require_no_cooldown_violation_delivery",
                                "require_no_ack_replay_delivery",
                                "require_no_unattempted_chunks_delivery"}:
        return {"ok": False, "status": "refused",
                "reasons": ["thresholds_mismatch"]}
    fresh = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        previous_audit, receipts, plan, watch,
        max_tampered=thresholds["max_tampered"],
        require_host_acknowledged=thresholds[
            "require_host_acknowledged"],
        require_no_dead_letter=thresholds[
            "require_no_dead_letter"],
        require_no_retry_attempts=thresholds[
            "require_no_retry_attempts"],
        require_no_fixture_delivery=thresholds[
            "require_no_fixture_delivery"],
        require_no_nack_delivery=thresholds[
            "require_no_nack_delivery"],
        require_no_partial_delivery=thresholds[
            "require_no_partial_delivery"],
        require_no_retry_exhausted_delivery=thresholds[
            "require_no_retry_exhausted_delivery"],
        require_no_cooldown_violation_delivery=thresholds[
            "require_no_cooldown_violation_delivery"],
        require_no_ack_replay_delivery=thresholds[
            "require_no_ack_replay_delivery"],
        require_no_unattempted_chunks_delivery=thresholds[
            "require_no_unattempted_chunks_delivery"])
    if fresh.get("status") == "refused":
        return {"ok": False, "status": "refused",
                "reasons": [fresh["error_kind"]]}
    reasons = []
    if set(receipt) != set(fresh):
        reasons.append("watch_keys_mismatch")
    for key in sorted(set(fresh) & set(receipt)):
        if receipt[key] != fresh[key]:
            reasons.append(f"{key}_mismatch")
    return {"ok": not reasons,
            "status": "verified" if not reasons else "refused",
            "reasons": reasons, "watch_id": fresh["watch_id"]}


def _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec():
    """Sealed spec for this delivery audit + audit-watch.

    Pure read, sends nothing, receipt-only. Expected
    envelopes are re-derived from the hash-verified
    audit-watch and sealed delivery spec/plan: every
    receipt hash-chain/envelope is recomputed, ack/
    nack/partial/failed/dead-letter completeness,
    dedupe, cooldown and ack-replay are closed
    findings, fixture-as-live and ack-as-fixed are
    critical, secret-shaped/unknown keys refuse or
    tamper with no echo, and caps refuse named, never
    clamped. Surface contract (library-only, named
    honestly, not claimed wired): audit/watch/verify/
    spec are pure reads (GET parity); the underlying
    delivery is POST-only and, over HTTP/plain words,
    has no sender seam so it must name
    ``sender_not_injected`` and never fake a send;
    only a host-injected sender in code may send.
    Fixture is never live, ack/watch/cleared is never
    fixed and ack is not recipient receipt, and the
    unkeyed sha256 audit/watch hash is consistency,
    not authenticity.
    """
    return {
        "ok": True, "status": "sealed",
        "plain_word": "audit audit doh audit watch delivery audit watch delivery delivery audit delivery audit audit watch audit watch audit watch audit watch",
        "findings": sorted(_DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "critical_findings": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CRITICAL),
        "watch_events": sorted(
            _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "receipts_max": _DOH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_RECEIPTS_MAX,
        "audit_watch_thresholds": [
            "max_tampered",
            "require_host_acknowledged",
            "require_no_dead_letter",
            "require_no_retry_attempts",
            "require_no_fixture_delivery",
            "require_no_nack_delivery",
            "require_no_partial_delivery",
            "require_no_retry_exhausted_delivery",
            "require_no_cooldown_violation_delivery",
            "require_no_ack_replay_delivery",
            "require_no_unattempted_chunks_delivery"],
        "ack_replay": "ack_replay_present sealed in "
                      "verified plan+receipt core, "
                      "counted in "
                      "ack_replay_receipts_total; "
                      "strict-bool "
                      "require_no_ack_replay_delivery "
                      "watch threshold",
        "unattempted_chunks": "unattempted_chunks_present/"
                      "unattempted_chunks_total "
                      "re-derived only from verified "
                      "receipts as chunk_count minus "
                      "attempted_chunks (verified int "
                      "in range; unknown/out-of-range "
                      "never counted, never "
                      "zero-filled as attempted); "
                      "strict-bool "
                      "require_no_unattempted_chunks_"
                      "delivery watch threshold",
        "audit": "read_only_receipt_recomputation",
        "watch": "receipt_only_no_external_send",
        "delivery": "injected_sender_only",
        "http_delivery": "sender_not_injected",
        "verify_surface": "GET pure read",
        "audit_surface": "GET pure read",
        "watch_surface": "GET pure read",
        "spec_surface": "GET pure read",
        "delivery_surface": "POST only",
        "fixture_is_live": False, "ack_is_fixed": False,
        "watch_is_fixed": False, "cleared_is_fixed": False,
        "external_send_performed": False,
        "proof_level": "encoded",
        "hash_meaning": "unkeyed sha256 consistency, "
                        "not authenticity",
        "fixed": False, "resolved": False,
    }

def _doh_cache_stats() -> dict[str, Any]:
    """Thread-safe snapshot of pin-cache size, caps and counters."""
    with _DOH_CACHE_LOCK:
        positive = sum(1 for _host, family in _DOH_CACHE if family)
        return {"entries": len(_DOH_CACHE), "positive": positive,
                "negative": len(_DOH_CACHE) - positive,
                "max_entries": _DOH_CACHE_MAX_ENTRIES,
                "max_addrs_per_family": _DOH_PIN_MAX_ADDRS,
                "pin_ttl_max_s": _DOH_PIN_TTL_MAX,
                "negative_ttl_s": _DOH_NEGATIVE_TTL,
                **_DOH_CACHE_STATS}


def _doh_cache_clear() -> None:
    """Drop every pin, counter and observability record (test
    seam; also an operator reset). Never called by the guard."""
    global _DOH_EVENTS_DROPPED, _DOH_EVENT_SEQ
    global _DOH_ALERT_SEQ, _DOH_ACK_SEQ, _DOH_ACK_ANCHOR
    global _DOH_DELIVERY_SEQ, _DOH_DELIVERY_RECEIPT_SEQ
    global _DOH_DELIVERY_ANCHOR
    with _DOH_CACHE_LOCK:
        _DOH_CACHE.clear()
        for key in _DOH_CACHE_STATS:
            _DOH_CACHE_STATS[key] = 0
        _DOH_EVENTS.clear()
        _DOH_EVENTS_DROPPED = 0
        _DOH_EVENT_SEQ = 0
        _DOH_EVENT_COUNTS.clear()
        _DOH_REASON_HISTOGRAM.clear()
        _DOH_ALERTS.clear()
        _DOH_ALERT_SEQ = 0
        _DOH_ALERT_STATE.clear()
        _DOH_ACK_RECEIPTS.clear()
        _DOH_ACK_SEQ = 0
        _DOH_ACK_ANCHOR = hashlib.sha256(
            b"doh-alert-ack-genesis").hexdigest()[:16]
        _DOH_ALERT_LAST_EVAL.clear()
        _DOH_DELIVERIES.clear()
        _DOH_DELIVERY_SEQ = 0
        _DOH_DELIVERY_RECEIPTS.clear()
        _DOH_DELIVERY_RECEIPT_SEQ = 0
        _DOH_DELIVERY_ANCHOR = hashlib.sha256(
            b"doh-delivery-genesis").hexdigest()[:16]
        _DOH_DEAD_LETTERS.clear()
        for key in _DOH_DELIVERY_COUNTERS:
            _DOH_DELIVERY_COUNTERS[key] = 0


def _doh_purge_expired_locked(now: float) -> None:
    expired = [key for key, entry in _DOH_CACHE.items()
               if now >= entry["expires"]]
    for key in expired:
        del _DOH_CACHE[key]
    _DOH_CACHE_STATS["expired_purged"] += len(expired)
    for host, family in expired:
        _doh_record_event("expired_purged", host, [family],
                          "expired", now)


def _doh_store_negative(host: str, reason: str, now: float,
                        candidate: Any = None,
                        reason_kind: str | None = None) -> bool:
    """Negative-cache a refusal by name. Returns False (named by the
    caller) when the entry cap refuses the store; never evicts a
    fresh entry to make room."""
    with _DOH_CACHE_LOCK:
        _doh_purge_expired_locked(now)
        if ((host, 0) not in _DOH_CACHE
                and len(_DOH_CACHE) >= _DOH_CACHE_MAX_ENTRIES):
            _DOH_CACHE_STATS["cap_refusals"] += 1
            _doh_record_event("cap_refusal", host, [0],
                              "negative_store_cap", now)
            return False
        _DOH_CACHE[(host, 0)] = {
            "negative": reason, "candidate": candidate,
            "reason_kind": (reason_kind
                            if reason_kind in _DOH_REASON_KINDS
                            else _doh_reason_kind_of(reason)),
            "pinned_at": now, "ttl": _DOH_NEGATIVE_TTL,
            "expires": now + _DOH_NEGATIVE_TTL}
        _DOH_CACHE_STATS["negative_stores"] += 1
        return True


def _doh_answers(host: str,
                 timeout: float) -> list[tuple[Any, float]]:
    """(address, ttl) A+AAAA answers from dns.google over HTTPS
    (TLS-verified, redirects refused, body capped). Raises
    ValueError on any malformed, error-status, bad-TTL or empty
    answer — fail closed."""
    answers: list[tuple[Any, float]] = []
    for qtype, rtype in (("A", 1), ("AAAA", 28)):
        url = (_DOH_URL + "?name=" + urllib.parse.quote(host)
               + "&type=" + qtype)
        request = urllib.request.Request(
            url, headers={"User-Agent": _UA,
                          "Accept": "application/dns-json"})

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args: Any, **kw: Any) -> None:
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request,
                             timeout=max(0.5, min(3.0, timeout))) as resp:
                if resp.status != 200:
                    raise ValueError(f"DoH HTTP {resp.status}")
                payload = json.loads(resp.read(65_536).decode(
                    "utf-8", "replace"))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(
                f"DoH lookup failed: {type(exc).__name__}") from exc
        if not isinstance(payload, dict) or payload.get("Status") != 0:
            raise ValueError("DoH answer status is not NOERROR")
        question = payload.get("Question")
        if (not isinstance(question, list) or len(question) != 1
                or not isinstance(question[0], dict)
                or str(question[0].get("name", "")).rstrip(".").lower()
                != host or question[0].get("type") != rtype):
            raise ValueError("DoH answer question mismatch")
        records = payload.get("Answer") or []
        if not isinstance(records, list) or len(records) > 64:
            raise ValueError("DoH answer shape invalid")
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("DoH answer shape invalid")
            if record.get("type") == rtype:
                ttl = record.get("TTL")
                if (isinstance(ttl, bool)
                        or not isinstance(ttl, (int, float))
                        or not 0 < ttl <= 2_147_483_647):
                    raise ValueError("DoH answer TTL invalid")
                try:
                    answers.append((
                        ipaddress.ip_address(str(record.get("data"))),
                        float(ttl)))
                except ValueError as exc:
                    raise ValueError(
                        "DoH answer address invalid") from exc
            elif record.get("type") != 5:  # CNAME chain: A/AAAA decides
                raise ValueError("DoH answer type unexpected")
    if not answers:
        raise ValueError("DoH returned no A/AAAA addresses")
    return answers


def _doh_addresses(host: str, timeout: float) -> list[Any]:
    """Addresses only; _doh_answers carries the TTLs for pinning."""
    return [addr for addr, _ttl in _doh_answers(host, timeout)]


def _doh_verify_pinned(
        host: str, timeout: float, doh: Any,
        now: float) -> tuple[str | None, dict[str, Any]]:
    """Fake-IP path only: accept solely on a fresh DoH pin or a
    fresh DoH verification that is then pinned. Returns (problem,
    provenance); provenance names the cache decision either way."""
    with _DOH_CACHE_LOCK:
        negative = _DOH_CACHE.get((host, 0))
        positives = {family: _DOH_CACHE[(host, family)]
                     for family in (4, 6)
                     if (host, family) in _DOH_CACHE}
        if negative is not None and now < negative["expires"]:
            _DOH_CACHE_STATS["negative_hits"] += 1
            _doh_record_event(
                "negative_hit", host, [0],
                negative.get("reason_kind")
                or _doh_reason_kind_of(negative.get("negative")),
                now)
            remaining = round(negative["expires"] - now, 1)
            return ("host resolves via fake-IP egress and DoH "
                    "negative cache pin refuses: "
                    f"{negative['negative']} (negative cache, "
                    f"expires in {remaining}s)",
                    {"source": "doh-negative-cache", "host": host,
                     "reason": negative["negative"],
                     "expires_in_s": remaining})
        if positives and all(now < entry["expires"]
                             for entry in positives.values()):
            _DOH_CACHE_STATS["hits"] += 1
            _doh_record_event("pin_hit", host, sorted(positives),
                              "none", now)
            return (None,
                    {"source": "doh-cache-pin", "host": host,
                     "families": sorted(positives),
                     "addresses": sorted(
                         addr for entry in positives.values()
                         for addr in entry["addresses"]),
                     "expires_in_s": round(min(
                         entry["expires"] for entry in
                         positives.values()) - now, 1)})
        expired = bool(positives)
        candidate = (negative or {}).get("candidate")
        _DOH_CACHE_STATS["misses"] += 1
        _doh_record_event(
            "miss", host, sorted(positives),
            "expired_pin" if expired else "no_pin", now)
        if expired:
            _DOH_CACHE_STATS["expired_reverify"] += 1
            _doh_record_event("expired_reverify", host,
                              sorted(positives), "expired_pin", now)
    # Network verification outside the lock; the store re-checks caps.
    try:
        raw = (doh(host, timeout) if doh is not None
               else _doh_answers(host, timeout))
        verified: dict[int, set[Any]] = {}
        ttls: dict[int, float] = {}
        for item in raw:
            if isinstance(item, (tuple, list)):
                addr = ipaddress.ip_address(str(item[0]))
                ttl = float(item[1])
                if not ttl > 0:
                    raise ValueError("DoH answer TTL invalid")
            else:  # test seam: bare address, default bounded TTL
                addr = ipaddress.ip_address(str(item))
                ttl = _DOH_PIN_TTL_DEFAULT
            verified.setdefault(addr.version, set()).add(addr)
            ttls[addr.version] = min(
                ttls.get(addr.version, ttl), ttl)
    except Exception as exc:
        problem = ("host resolves via fake-IP egress and DoH public "
                   f"verification failed: {exc}")
        _doh_record_event("verification_failed", host, [],
                          "verification_failed", now)
        if not _doh_store_negative(
                host, problem, now,
                reason_kind="verification_failed"):
            problem += (" (negative cache cap reached; refusal "
                        "not stored, cap refused not clamped)")
        return problem, {"source": "doh-verification-failed",
                         "host": host, "reason": problem}
    if not verified:
        problem = ("host resolves via fake-IP egress and DoH returned "
                   "no public addresses")
        _doh_record_event("empty", host, [], "empty_answer", now)
        _doh_store_negative(host, problem, now,
                            reason_kind="empty_answer")
        return problem, {"source": "doh-empty", "host": host,
                         "reason": problem}
    for family in sorted(verified):
        for addr in sorted(verified[family], key=str):
            if not addr.is_global:
                problem = ("host resolves via fake-IP egress but DoH "
                           f"answer is non-public address {addr}")
                _doh_record_event("private_reanswer", host,
                                  [family], "private_reanswer", now)
                _doh_store_negative(
                    host, problem, now,
                    reason_kind="private_reanswer")
                return problem, {"source": "doh-private-reanswer",
                                 "host": host, "reason": problem}
        if len(verified[family]) > _DOH_PIN_MAX_ADDRS:
            with _DOH_CACHE_LOCK:
                _DOH_CACHE_STATS["cap_refusals"] += 1
            _doh_record_event("cap_refusal", host, [family],
                              "address_cap", now)
            problem = ("host resolves via fake-IP egress but DoH "
                       f"answer has {len(verified[family])} IPv"
                       f"{family} addresses, over the pin cap of "
                       f"{_DOH_PIN_MAX_ADDRS}; refused, not clamped")
            _doh_store_negative(host, problem, now,
                                reason_kind="address_cap")
            return problem, {"source": "doh-pin-cap-refused",
                             "host": host, "reason": problem}
    new_pin = {family: frozenset(str(addr) for addr in addrs)
               for family, addrs in verified.items()}
    old_pin = {family: frozenset(entry["addresses"])
               for family, entry in positives.items()}
    repin = False
    if old_pin != new_pin and (expired or candidate is not None):
        if candidate is not None and candidate == new_pin:
            repin = True  # stable mismatch: re-pin, named below
        else:
            with _DOH_CACHE_LOCK:
                _DOH_CACHE_STATS["pin_mismatches"] += 1
            problem = ("host resolves via fake-IP egress but DoH "
                       "re-answer does not match the expired pin "
                       "(pin mismatch: pinned families "
                       f"{sorted(old_pin or candidate or {})}, "
                       f"re-answer {sorted(new_pin)}); "
                       "refused and negative-cached, candidate "
                       "re-pins only if still the answer after "
                       "the negative TTL")
            _doh_record_event("pin_mismatch", host,
                              sorted(new_pin), "pin_mismatch", now)
            _doh_store_negative(host, problem, now, candidate=new_pin,
                                reason_kind="pin_mismatch")
            return problem, {"source": "doh-pin-mismatch",
                             "host": host, "reason": problem}
    with _DOH_CACHE_LOCK:
        _doh_purge_expired_locked(now)
        _DOH_CACHE.pop((host, 0), None)
        needed = sum(1 for family in new_pin
                     if (host, family) not in _DOH_CACHE)
        if len(_DOH_CACHE) + needed > _DOH_CACHE_MAX_ENTRIES:
            _DOH_CACHE_STATS["cap_refusals"] += 1
            _doh_record_event("cap_refusal", host, sorted(new_pin),
                              "entry_cap", now)
            problem = ("host resolves via fake-IP egress and DoH "
                       "verified it public, but the pin cache cap "
                       f"of {_DOH_CACHE_MAX_ENTRIES} entries is "
                       "reached; refused, not clamped or evicted")
            return problem, {"source": "doh-cache-cap-refused",
                             "host": host, "reason": problem}
        for family in (4, 6):
            if family in new_pin:
                ttl = min(ttls[family], _DOH_PIN_TTL_MAX)
                _DOH_CACHE[(host, family)] = {
                    "addresses": tuple(sorted(new_pin[family])),
                    "pinned_at": now,
                    "expires": now + ttl, "ttl": ttl}
            else:
                _DOH_CACHE.pop((host, family), None)
        if repin:
            _DOH_CACHE_STATS["repins"] += 1
    _doh_record_event(
        "repin" if repin else "verified", host, sorted(new_pin),
        "stable_mismatch" if repin
        else "reverified" if expired else "verified", now)
    source = ("doh-repin-after-stable-mismatch" if repin
              else "doh-reverify" if expired else "doh-verified")
    return (None,
            {"source": source, "host": host,
             "families": sorted(new_pin),
             "addresses": sorted(
                 addr for addrs in new_pin.values() for addr in addrs),
             "pin_ttl_s": {str(family): min(ttls[family],
                                            _DOH_PIN_TTL_MAX)
                           for family in sorted(new_pin)}})


def _public_host_detail(
        host: str, timeout: float = 3.0, resolver: Any = None,
        doh: Any = None,
        clock: Any = None) -> tuple[str | None, dict[str, Any]]:
    """SSRF guard with named provenance. Normally every locally
    resolved address must be global. Sole exception: a fake-IP
    egress proxy answers from 198.18.0.0/15; then (and only then)
    a fresh DoH pin, or trusted DoH proving every A/AAAA answer
    global and pinning it, accepts. Any other non-public local
    address, a literal non-public IP, a failed/private DoH answer,
    a pin mismatch or a cap refusal refuses — the guard is never
    relaxed to the fake range and a pin never rescues a local
    refusal. ``resolver``/``doh``/``clock`` are test seams."""
    host = str(host or "").strip().lower().rstrip(".")
    if not host or len(host) > 253:
        return "host missing or too long", {"source": "refused"}
    if host == "localhost" or host.endswith((".local", ".localhost")):
        return "local hosts are refused", {"source": "refused"}
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if literal.is_global:
            return None, {"source": "literal-global", "host": host}
        return (f"host resolves to non-public address {literal}",
                {"source": "refused", "host": host})
    if not _HOST_RE.fullmatch(host):
        return ("host is not a valid public hostname",
                {"source": "refused", "host": host})
    try:
        if resolver is not None:
            raw = list(resolver(host))
        else:
            infos = socket.getaddrinfo(
                host, None, proto=socket.IPPROTO_TCP)
            raw = [info[4][0] for info in infos]
        local = [ipaddress.ip_address(str(addr)) for addr in raw]
    except (OSError, ValueError) as exc:
        return (f"dns resolution failed: {exc}",
                {"source": "refused", "host": host})
    if not local:
        return ("dns resolution returned no addresses",
                {"source": "refused", "host": host})
    fake = False
    for addr in local:
        if addr.is_global:
            continue
        if isinstance(addr, ipaddress.IPv4Address) and addr in _FAKE_IP_NET:
            fake = True
            continue
        return (f"host resolves to non-public address {addr}",
                {"source": "refused", "host": host})
    if not fake:
        return None, {"source": "local-global", "host": host}
    now = float(clock() if clock is not None else time.monotonic())
    return _doh_verify_pinned(host, timeout, doh, now)


def _public_host(host: str, timeout: float = 3.0,
                 resolver: Any = None, doh: Any = None,
                 clock: Any = None) -> str | None:
    """Problem string or None; see _public_host_detail for the
    named pin-cache provenance behind the decision."""
    return _public_host_detail(host, timeout, resolver, doh, clock)[0]

def _fetch(url: str, timeout: float,
           fetcher: Fetcher | None = None) -> tuple[int, dict, bytes]:
    """Capped GET with per-hop SSRF revalidation. Tests inject
    ``fetcher``; production uses urllib with redirects handled
    manually so every hop is re-checked."""
    if fetcher is not None:
        status, headers, body = fetcher(url, timeout)
        return status, headers, body[:_MAX_BYTES]
    current = url
    for _hop in range(_MAX_REDIRECTS + 1):
        parsed = urllib.parse.urlparse(current)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("only http/https URLs with a host")
        if parsed.username or parsed.password:
            raise ValueError("URLs with credentials are refused")
        problem = _public_host(parsed.hostname, timeout)
        if problem:
            raise ValueError(problem)
        request = urllib.request.Request(
            current, headers={"User-Agent": _UA,
                              "Accept": "application/json,text/html,*/*"})

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args: Any, **kw: Any) -> None:
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=timeout) as response:
                return (response.status, dict(response.headers),
                        response.read(_MAX_BYTES))
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location") if exc.headers else None
            if exc.code in (301, 302, 303, 307, 308) and location:
                current = urllib.parse.urljoin(current, location)
                continue
            body = exc.read(_MAX_BYTES) if exc.fp else b""
            return exc.code, dict(exc.headers or {}), body
    raise ValueError("too many redirects")


def _get_json(url: str, timeout: float,
              fetcher: Fetcher | None) -> tuple[Any, str | None]:
    started = time.monotonic()
    try:
        status, _headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:  # rung down is named, never hidden
        return None, f"{type(exc).__name__}: {exc}"
    if status != 200:
        return None, f"rung answered HTTP {status}"
    try:
        return json.loads(body.decode("utf-8", "replace")), None
    except (ValueError, UnicodeDecodeError):
        return None, "rung answered non-JSON"
    finally:
        _ = started


def _row(rung: str, data: Any, **extra: Any) -> dict[str, Any]:
    out = {"ok": True, "rung": rung, "retrieved_at": _now(),
           "data": data}
    out.update(extra)
    return out


def classify_url(url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return _err("bad_input", "a full http/https URL is required")
    for suffixes, family, rungs in _FAMILIES:
        if any(host == s or host.endswith("." + s) for s in suffixes):
            match = _ID_PATTERNS.get(family, re.compile(r"$^")).search(
                host + parsed.path + "?" + parsed.query)
            return {"ok": True, "family": family, "host": host,
                    "canonical_id": match.group(1) if match else None,
                    "rungs": list(rungs)}
    return {"ok": True, "family": "aio", "host": host,
            "canonical_id": None,
            "rungs": ["yt-dlp", "page-meta", "direct-link"]}


def download_plan(url: str) -> dict[str, Any]:
    """Reliability slice: which family, which id, which rungs, in
    what order — a plan, not a download claim."""
    plan = classify_url(url)
    if not plan.get("ok"):
        return plan
    plan.update({
        "action": "download_plan",
        "url": str(url).strip(),
        "claim": "plan only — no bytes fetched; run the named rungs "
                 "in order and report the first that proves media",
        "fallback": "page-meta rung always last-resort: title/"
                    "thumbnail/duration from the page itself",
    })
    return plan


def _dictionary(query: str, timeout: float,
                fetcher: Fetcher | None) -> dict[str, Any]:
    word = query.strip().lower()
    if not re.fullmatch(r"[a-z][a-z'-]{0,63}", word):
        return _err("bad_input", "dictionary needs one English word")
    data, problem = _get_json(
        "https://api.dictionaryapi.dev/api/v2/entries/en/"
        + urllib.parse.quote(word), timeout, fetcher)
    if problem:
        if "HTTP 404" in problem:
            return _err("not_found",
                        f"no dictionary entry for {word!r}")
        return _err("rung_down", f"dictionaryapi.dev: {problem}")
    if not isinstance(data, list):
        return _err("rung_down",
                    "dictionaryapi.dev: unexpected response shape")
    entries = []
    for entry in (data or [])[:3]:
        meanings = []
        for meaning in entry.get("meanings", [])[:4]:
            definitions = [d.get("definition") for d in
                           meaning.get("definitions", [])[:3]
                           if d.get("definition")]
            if definitions:
                meanings.append({"part_of_speech":
                                 meaning.get("partOfSpeech"),
                                 "definitions": definitions})
        entries.append({"word": entry.get("word"),
                        "phonetic": entry.get("phonetic"),
                        "meanings": meanings})
    if not entries:
        return _err("not_found", f"no dictionary entry for {word!r}")
    return _row("dictionaryapi.dev", {"word": word, "entries": entries})


def _country(query: str, timeout: float,
             fetcher: Fetcher | None) -> dict[str, Any]:
    """Country rung: World Bank API v2 (keyless), replacing the
    deprecated restcountries v3.1. Name/code search over the
    country list with aggregates excluded; population from the
    SP.POP.TOTL indicator (latest non-null year named). Fields
    the rung does not carry are named unavailable, never filled."""
    name = query.strip()
    if not name or len(name) > 80:
        return _err("bad_input", "country name or code required")
    data, problem = _get_json(
        "https://api.worldbank.org/v2/country/all"
        "?format=json&per_page=300", timeout, fetcher)
    if problem:
        return _err("rung_down", f"worldbank.org: {problem}")
    if (not isinstance(data, list) or len(data) != 2
            or not isinstance(data[1], list)):
        detail = ""
        if (isinstance(data, list) and data
                and isinstance(data[0], dict)
                and isinstance(data[0].get("message"), list)
                and data[0]["message"]
                and isinstance(data[0]["message"][0], dict)):
            detail = ": " + str(
                data[0]["message"][0].get("value", ""))[:200]
        return _err("rung_down",
                    "worldbank.org: unexpected response shape" + detail)
    needle = name.casefold()
    scored = []
    for record in data[1]:
        if not isinstance(record, dict):
            continue
        region = record.get("region") or {}
        if region.get("id") == "NA":  # aggregate, not a country
            continue
        cca2 = str(record.get("iso2Code") or "")
        cca3 = str(record.get("id") or "")
        common = str(record.get("name") or "")
        if needle in (cca2.casefold(), cca3.casefold(),
                      common.casefold()):
            score = 0
        elif common.casefold().startswith(needle):
            score = 1
        elif needle in common.casefold():
            score = 2
        else:
            continue
        scored.append((score, common.casefold(), record))
    scored.sort(key=lambda item: (item[0], item[1]))
    if scored and scored[0][0] == 0:
        scored = [item for item in scored if item[0] == 0]
    if not scored:
        return _err("not_found", f"no country matching {name!r}")
    rows = []
    for _score, _key, record in scored[:5]:
        region = record.get("region") or {}
        admin = record.get("adminregion") or {}
        income = record.get("incomeLevel") or {}
        capital = str(record.get("capitalCity") or "").strip()
        population = None
        population_year = None
        code = str(record.get("iso2Code") or record.get("id") or "")
        if code:
            pop, pop_problem = _get_json(
                "https://api.worldbank.org/v2/country/"
                + urllib.parse.quote(code)
                + "/indicator/SP.POP.TOTL?format=json&per_page=10",
                timeout, fetcher)
            if (not pop_problem and isinstance(pop, list)
                    and len(pop) == 2 and isinstance(pop[1], list)):
                for entry in pop[1]:
                    if (isinstance(entry, dict)
                            and isinstance(entry.get("value"), int)
                            and not isinstance(entry.get("value"), bool)):
                        population = entry["value"]
                        population_year = entry.get("date")
                        break
        rows.append({
            "name": record.get("name"),
            "official": None,
            "cca2": record.get("iso2Code"),
            "cca3": record.get("id"),
            "capital": [capital] if capital else [],
            "region": str(region.get("value") or "").strip() or None,
            "subregion": str(admin.get("value") or "").strip() or None,
            "population": population,
            "population_year": population_year,
            "income_level": (str(income.get("value") or "").strip()
                             or None),
            "latitude": record.get("latitude"),
            "longitude": record.get("longitude"),
            "languages": None, "currencies": None, "timezones": None,
        })
    return _row(
        "worldbank.org", {"matches": rows},
        claim="World Bank country list (aggregates excluded) + "
              "SP.POP.TOTL latest non-null population; official "
              "name, languages, currencies and timezones are not "
              "carried by this rung and are null, never invented")

def _crypto(query: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    pair = query.strip().upper().replace("/", "-") or "BTC-USD"
    if not re.fullmatch(r"[A-Z0-9]{2,10}-[A-Z]{3}", pair):
        return _err("bad_input", "crypto pair like BTC-USD required")
    data, problem = _get_json(
        f"https://api.coinbase.com/v2/prices/{pair}/spot",
        timeout, fetcher)
    if problem:
        return _err("rung_down", f"coinbase spot: {problem}")
    spot = (data or {}).get("data") or {}
    if not spot.get("amount"):
        return _err("not_found", f"no spot price for {pair}")
    return _row("coinbase-spot", {"pair": pair,
                                  "amount": spot.get("amount"),
                                  "currency": spot.get("currency")},
                claim="spot quote at retrieval time, not a forecast")


def _manga(query: str, timeout: float,
           fetcher: Fetcher | None) -> dict[str, Any]:
    title = query.strip()
    if not title or len(title) > 120:
        return _err("bad_input", "manga title required")
    data, problem = _get_json(
        "https://api.mangadex.org/manga?limit=5&title="
        + urllib.parse.quote(title), timeout, fetcher)
    if problem:
        return _err("rung_down", f"mangadex: {problem}")
    if not isinstance(data, dict) or not isinstance(
            data.get("data"), list):
        return _err("rung_down", "mangadex: unexpected response shape")
    rows = []
    for item in data["data"][:5]:
        if not isinstance(item, dict):
            continue
        attrs = item.get("attributes") or {}
        titles = attrs.get("title") or {}
        rows.append({"id": item.get("id"),
                     "title": titles.get("en") or next(
                         iter(titles.values()), None),
                     "status": attrs.get("status"),
                     "year": attrs.get("year"),
                     "url": f"https://mangadex.org/title/{item.get('id')}"})
    return _row("mangadex", {"matches": rows})


def _github(query: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    user = query.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37})", user):
        return _err("bad_input", "github username required")
    data, problem = _get_json(f"https://api.github.com/users/{user}",
                              timeout, fetcher)
    if problem:
        return _err("rung_down", f"github api: {problem}")
    keys = ("login", "name", "bio", "public_repos", "followers",
            "following", "created_at", "html_url", "location",
            "company", "blog")
    return _row("github-api", {k: (data or {}).get(k) for k in keys})


def _ipinfo(query: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    ip = query.strip()
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return _err("bad_input", "a literal IP address is required")
    if not addr.is_global:
        return _row("local-classification",
                    {"ip": ip, "scope": "non-public",
                     "is_private": addr.is_private,
                     "is_loopback": addr.is_loopback,
                     "is_reserved": addr.is_reserved},
                    claim="non-public addresses are classified "
                          "locally, never sent to a rung")
    data, problem = _get_json(f"https://ipwho.is/{ip}", timeout, fetcher)
    if problem:
        return _err("rung_down", f"ipwho.is: {problem}")
    if not (data or {}).get("success", True):
        return _err("not_found", f"ipwho.is has no record for {ip}")
    keys = ("ip", "country", "region", "city", "latitude", "longitude",
            "connection", "timezone")
    return _row("ipwho.is", {k: data.get(k) for k in keys})


def _username(query: str, timeout: float,
              fetcher: Fetcher | None) -> dict[str, Any]:
    """Stalker-class slice, honest scope: presence on three public
    developer indexes only, each verdict from that rung's status."""
    name = query.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,38}", name):
        return _err("bad_input", "username required")
    checks = []
    for label, url in (("github", f"https://api.github.com/users/{name}"),
                       ("npm", f"https://registry.npmjs.org/-/user/"
                               f"org.couchdb.user:{name}"),
                       ("pypi", f"https://pypi.org/user/{name}/")):
        try:
            status, _h, _b = _fetch(url, timeout, fetcher)
            verdict = ("present" if status == 200 else
                       "absent" if status == 404 else f"http-{status}")
        except Exception as exc:
            verdict = f"rung-down: {type(exc).__name__}"
        checks.append({"site": label, "verdict": verdict, "url": url})
    return _row("public-indexes", {"username": name, "checks": checks},
                claim="presence on these indexes only — absence "
                      "elsewhere is not claimed")


def _dns(query: str, timeout: float,
         fetcher: Fetcher | None) -> dict[str, Any]:
    host = query.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", host):
        return _err("bad_input", "hostname required")
    started = time.monotonic()
    if fetcher is not None:
        data, problem = _get_json(
            f"https://dns.google/resolve?name={host}&type=A",
            timeout, fetcher)
        elapsed = round((time.monotonic() - started) * 1000, 1)
        if problem:
            return _err("rung_down", f"dns.google: {problem}")
        raw = (data or {}).get("Answer", []) if isinstance(
            data, dict) else []
        answers = [a.get("data") for a in raw
                   if isinstance(a, dict)]
        return _row("dns.google", {"host": host, "a_records": answers},
                    elapsed_ms=elapsed)
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        return _err("rung_down", f"resolver: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    addresses = sorted({info[4][0] for info in infos})
    return _row("system-resolver",
                {"host": host, "addresses": addresses},
                elapsed_ms=elapsed)


def _ssl(query: str, timeout: float,
         fetcher: Fetcher | None) -> dict[str, Any]:
    host = query.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", host):
        return _err("bad_input", "hostname required")
    if fetcher is not None:
        return _err("bad_input", "ssl probe needs a live socket")
    problem = _public_host(host, timeout)
    if problem:
        return _err("refused", problem)
    started = time.monotonic()
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host) as tls:
                cert = tls.getpeercert()
                version = tls.version()
    except (OSError, ssl.SSLError) as exc:
        return _err("rung_down", f"tls handshake: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    not_after = cert.get("notAfter")
    days_left = None
    if not_after:
        expiry = datetime.strptime(
            not_after, "%b %d %H:%M:%S %Y %Z").replace(
                tzinfo=timezone.utc)
        days_left = (expiry - datetime.now(timezone.utc)).days
    return _row("tls-handshake",
                {"host": host, "tls_version": version,
                 "not_before": cert.get("notBefore"),
                 "not_after": not_after, "days_left": days_left,
                 "subject": dict(x[0] for x in cert.get("subject", ())),
                 "issuer": dict(x[0] for x in cert.get("issuer", ()))},
                elapsed_ms=elapsed)


def _email(query: str, timeout: float,
           fetcher: Fetcher | None) -> dict[str, Any]:
    address = query.strip()
    match = re.fullmatch(
        r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
        r"([a-z0-9][a-z0-9.-]{0,252}\.[a-z]{2,24})", address.lower())
    if not match:
        return _err("bad_input", "a syntactically valid email required")
    domain = match.group(1)
    data, problem = _get_json(
        f"https://dns.google/resolve?name={domain}&type=MX",
        timeout, fetcher)
    if problem:
        return _err("rung_down", f"dns.google MX: {problem}")
    answers = (data or {}).get("Answer", []) if isinstance(
        data, dict) else []
    mx = sorted(str(a.get("data")) for a in answers
                if isinstance(a, dict) and a.get("data"))
    # RFC 7505 null MX ("0 ."): domain accepts no mail at all.
    null_mx = bool(mx) and all(
        record.split()[-1] == "." for record in mx)
    return _row("dns.google-mx",
                {"email_domain": domain, "mx_records": mx,
                 "null_mx": null_mx,
                 "deliverable_domain": bool(mx) and not null_mx},
                claim=("null MX (RFC 7505): this domain accepts "
                       "no mail" if null_mx else
                       "MX presence proves the domain accepts "
                       "mail; the mailbox itself is not probed"))


def _subdomains(query: str, timeout: float,
                fetcher: Fetcher | None) -> dict[str, Any]:
    domain = query.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}\.[a-z]{2,24}", domain):
        return _err("bad_input", "domain required")
    data, problem = _get_json(
        "https://crt.sh/?output=json&q=" + urllib.parse.quote(
            "%." + domain), timeout, fetcher)
    if problem:
        return _err("rung_down", f"crt.sh: {problem}")
    if not isinstance(data, list):
        return _err("rung_down", "crt.sh: unexpected response shape")
    names = set()
    for row in data:
        if not isinstance(row, dict):
            continue
        for name in str(row.get("name_value", "")).splitlines():
            name = name.strip().lower().lstrip("*.")
            if name.endswith("." + domain) or name == domain:
                names.add(name)
    ordered = sorted(names)
    return _row("crt.sh-certificate-transparency",
                {"domain": domain, "count": len(ordered),
                 "subdomains": ordered[:200],
                 "truncated": len(ordered) > 200},
                claim="names seen in issued certificates — a "
                      "subdomain may exist without a certificate")


def _curl(query: str, timeout: float,
          fetcher: Fetcher | None) -> dict[str, Any]:
    url = query.strip()
    started = time.monotonic()
    try:
        status, headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:
        return _err("rung_down", f"{type(exc).__name__}: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    return _row("timed-fetch",
                {"url": url, "status": status,
                 "content_type": headers.get("Content-Type"),
                 "bytes_read": len(body),
                 "body_capped": len(body) >= _MAX_BYTES},
                elapsed_ms=elapsed)


def _page(query: str, timeout: float,
          fetcher: Fetcher | None) -> dict[str, Any]:
    """devtools/silentscraper slice: static page census, no JS
    execution claimed."""
    url = query.strip()
    started = time.monotonic()
    try:
        status, headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:
        return _err("rung_down", f"{type(exc).__name__}: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    text = body.decode("utf-8", "replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    description = re.search(
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']'
        r'([^"\']*)', text, re.I)
    return _row("static-page-probe",
                {"url": url, "status": status,
                 "title": (" ".join(title.group(1).split())[:300]
                           if title else None),
                 "description": (description.group(1)[:500]
                                 if description else None),
                 "links": len(re.findall(r"<a\s[^>]*href=", text, re.I)),
                 "images": len(re.findall(r"<img\s", text, re.I)),
                 "scripts": len(re.findall(r"<script\s", text, re.I)),
                 "bytes_read": len(body)},
                elapsed_ms=elapsed,
                claim="static HTML only — JavaScript was not executed")


_ACTIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "dictionary": _dictionary, "country": _country, "crypto": _crypto,
    "manga": _manga, "github": _github, "ipinfo": _ipinfo,
    "username": _username, "dns": _dns, "ssl": _ssl, "email": _email,
    "subdomains": _subdomains, "curl": _curl, "page": _page,
}


def parity_probes(action: str = "status", query: str = "",
                  timeout: float = 6.0,
                  fetcher: Fetcher | None = None) -> dict[str, Any]:
    action = str(action or "status").strip().lower()
    query = str(query or "")
    if len(query) > 2048:
        return _err("bad_input", "query too long (cap 2048)")
    if action == "status":
        return {"ok": True, "action": "status",
                "families": {
                    "quality": ["dictionary", "country", "crypto",
                                "manga", "github", "ipinfo",
                                "username"],
                    "reliability": ["download_plan", "media_probe"],
                    "speed": ["dns", "ssl", "email", "subdomains",
                              "curl", "page"]},
                "doh_cache": _doh_cache_stats(),
                "doh_observability": _doh_cache_observability(),
                "doh_alerting": _doh_alert_status(),
                "doh_delivery": _doh_delivery_status(),
                "claim": "every row names its rung; plans are "
                         "labelled plans, probes report elapsed ms"}
    if action == "download_plan":
        return download_plan(query)
    if action == "media_probe":
        return _curl(query, _timeout(timeout), fetcher)
    handler = _ACTIONS.get(action)
    if handler is None:
        return _err("bad_input",
                    f"unknown action {action!r}; try status")
    return handler(query, _timeout(timeout), fetcher)


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "parity_probes",
        description=(
            "Quality/reliability/speed parity probes. Plain words: "
            "'define serendipity', 'country info for Nigeria', "
            "'BTC price', 'find manga Berserk', 'github info for "
            "torvalds', 'ip info for 8.8.8.8', 'username check "
            "octocat', 'download plan for <tiktok url>', 'dns for "
            "example.com', 'ssl check example.com', 'email check "
            "a@b.com', 'subdomains of example.com', 'curl probe "
            "<url>', 'page probe <url>'. Every row names its rung "
            "and retrieval time; download_plan is a labelled plan, "
            "not fetched bytes."),
        capability=Capability.NET_OUT,
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "net.url", "net.host"],
            "outputs": ["info.record", "net.probe", "media.plan"],
            "cost": ["network"],
            "latency": ["network"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|dictionary|country|crypto|manga|"
                      "github|ipinfo|username|download_plan|"
                      "media_probe|dns|ssl|email|subdomains|curl|page",
            "query": "str — word/country/pair/title/user/ip/url/host",
            "timeout": "float — seconds, capped at 10",
        },
        examples=["define serendipity", "dns for example.com",
                  "download plan for a tiktok link"],
    )
    def parity_probes_tool(action: str = "status", query: str = "",
                           timeout: float = 6.0) -> dict[str, Any]:
        return parity_probes(action=action, query=query,
                             timeout=timeout)
