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
    with _DOH_CACHE_LOCK:
        _DOH_CACHE.clear()
        for key in _DOH_CACHE_STATS:
            _DOH_CACHE_STATS[key] = 0
        _DOH_EVENTS.clear()
        _DOH_EVENTS_DROPPED = 0
        _DOH_EVENT_SEQ = 0
        _DOH_EVENT_COUNTS.clear()
        _DOH_REASON_HISTOGRAM.clear()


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
