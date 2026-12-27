"""Step 5 — Downloader kit: extractors, resumable fetch, Cloudflare,
disk preflight, integrity ledger.

Companion to :mod:`nomorals.media.downloader` (the 4-stage orchestrator:
direct → proxy → browser → honest failure).  That module owns the
CHAIN; this module owns the PIECES the chain was missing:

* :class:`ExtractorDescriptor` / :class:`ExtractorRegistry` — one
  descriptor per site family: URL pattern, auth need, extraction rule,
  quality map.  yt-dlp covers ~1800 sites through its generic
  descriptor; the rest get explicit descriptors (Audiomack, Boomplay
  metadata-only, NetNaija scrape, Spotify no-download, ...).  No
  per-domain ``if`` in the download path — descriptors decide.
  (Pass #76: descriptors are DERIVED from
  :mod:`nomorals.media.source_registry` — the one source of truth for
  sources; this registry is a view over it, not a second list.)
* :class:`ResumeDownloader` — resume with ETag / Last-Modified
  verification.  INVARIANT: if the validators changed, restart from
  byte 0 — NEVER splice a stale partial onto fresh bytes.
* :class:`CloudflareStateMachine` — named states incl. the terminal
  ``cloudflare_blocked``.  When a challenge needs a cookie, the machine
  asks the owner ONCE (vault-stored, with expiry) and never retries
  the challenge in a loop.
* :func:`disk_preflight` — need X, have Y, fail early before a byte
  moves.
* :class:`IntegrityLedger` — content-hash + source URL per download;
  :meth:`IntegrityLedger.verify` recomputes the hash and catches
  tampering / truncation.

Never raises out of the public functions (except where a docstring
says otherwise) — every outcome is a report dataclass.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from ..core.http import HttpClient, validate_public_url
from ..core.logging_setup import get_logger
from .download_kit_failures import record_failure
from .source_registry import DEFAULT_REGISTRY, Licence, SourceRegistry

_log = get_logger(__name__)

__all__ = [
    "ExtractorDescriptor",
    "ExtractorRegistry",
    "descriptors_for_registry",
    "DEFAULT_EXTRACTORS",
    "CloudflareState",
    "CloudflareStateMachine",
    "ResumeReport",
    "ResumeDownloader",
    "Preflight",
    "disk_preflight",
    "IntegrityLedger",
    "get_or_request_cookie",
    "store_owner_cookie",
]


# ── extractor descriptors ─────────────────────────────────────────────

@dataclass(frozen=True)
class ExtractorDescriptor:
    """One site family: how to extract media from its URLs."""

    name: str = ""
    url_patterns: tuple[str, ...] = ()  # regexes matched against the URL
    auth_needed: bool = False
    extraction_rule: str = "ytdlp"  # ytdlp | scrape | direct | api | none
    quality_map: tuple[tuple[str, str], ...] = ()  # (label, ytdlp format)
    licence: Licence = Licence.UNKNOWN
    notes: str = ""
    downloadable: bool = True

    def matches(self, url: str) -> bool:
        try:
            return any(re.search(p, url or "", re.I)
                       for p in self.url_patterns)
        except Exception as e:
            record_failure("matches", e)
            return False

    def format_for(self, quality: str) -> str:
        """yt-dlp format string for a quality label; "" = default."""
        try:
            for label, fmt in self.quality_map:
                if label.lower() == (quality or "").lower():
                    return fmt
            return ""
        except Exception as e:
            record_failure("format_for", e)
            return ""


#: Quality map shared by the structural fallback descriptors.
_Q = (("360p", "best[height<=360]"), ("720p", "best[height<=720]"),
      ("1080p", "best[height<=1080]"), ("audio", "bestaudio/best"))


def _structural_fallbacks() -> list[ExtractorDescriptor]:
    """Descriptors that are NOT sources — URL-shape fallbacks closing
    every extractor view: a direct media file, then the yt-dlp generic
    catch-all (LAST in order — every specific descriptor wins)."""
    return [
        ExtractorDescriptor(
            name="direct-media", url_patterns=(r"\.(mp3|m4a|ogg|opus|wav|flac|mp4|webm|mkv|mov|jpg|jpeg|png|gif|webp|avif|bmp)(\?|$)",),
            extraction_rule="direct", quality_map=(("audio", "bestaudio/best"),),
            licence=Licence.UNKNOWN,
            notes="Direct media file URL — plain HTTP fetch"),
        ExtractorDescriptor(
            name="ytdlp-generic", url_patterns=(r"^https?://",),
            extraction_rule="ytdlp", quality_map=_Q,
            licence=Licence.UNKNOWN,
            notes="yt-dlp generic: routes ~1800 sites dynamically"),
    ]


def descriptors_for_registry(registry: SourceRegistry) -> list[ExtractorDescriptor]:
    """Derive extractor descriptors from a source registry (Pass #76).

    The source registry (:mod:`nomorals.media.source_registry`) is
    the ONE source of truth for download sources: every source that
    declares extraction facts (rule / patterns / quality map /
    downloadable) becomes a descriptor here.  Sources without facts
    (news, discovery, search) get no descriptor and fall through to
    the structural fallbacks — the same behaviour they had while this
    list was hand-maintained separately (and drifted).

    Pass #87: the facts read here are the registry's EFFECTIVE facts
    (``effective_extraction_rule`` / ``effective_quality_map``) — a
    source whose hand-written rule is empty but which LEARNED a rule
    from real download evidence surfaces here as its own descriptor,
    ahead of the generic fallback.  Still a pure view: precedence
    and evidence live in the registry, never in this module."""
    out: list[ExtractorDescriptor] = []
    try:
        for src in registry.all():
            rule = src.extraction_rule
            qmap = src.quality_map
            eff_rule = getattr(registry, "effective_extraction_rule", None)
            if callable(eff_rule):
                try:
                    rule = eff_rule(src) or ""
                except Exception as e:  # view degrades to seed facts
                    record_failure("descriptors_for_registry:effective_rule", e)
                    rule = src.extraction_rule
            if not rule:
                continue
            if not qmap:
                eff_qmap = getattr(registry, "effective_quality_map", None)
                if callable(eff_qmap):
                    try:
                        qmap = eff_qmap(src) or ()
                    except Exception as e:
                        record_failure("descriptors_for_registry:effective_qmap", e)
                        qmap = src.quality_map
            out.append(ExtractorDescriptor(
                name=(src.name or src.domain).lower().replace(" ", ""),
                url_patterns=src.url_patterns or (re.escape(src.domain),),
                auth_needed=src.auth_needed,
                extraction_rule=rule,
                quality_map=qmap,
                licence=src.licence,
                notes=src.notes,
                downloadable=src.downloadable))
    except Exception as e:
        record_failure("descriptors_for_registry", e)
    return out + _structural_fallbacks()


def _default_extractors() -> list[ExtractorDescriptor]:
    return descriptors_for_registry(DEFAULT_REGISTRY)


class ExtractorRegistry:
    """A VIEW over a :class:`SourceRegistry` (Pass #76 convergence):
    descriptors in priority order, derived from the registry's
    extraction facts plus the structural fallbacks.  Pass
    ``descriptors=`` for an explicit list (tests, one-off callers) or
    ``registry=`` to view a different registry instance.
    :meth:`for_url` returns every matching descriptor, specific
    first, generic last."""

    def __init__(self, descriptors: list[ExtractorDescriptor] | None = None,
                 *, registry: SourceRegistry | None = None) -> None:
        if descriptors is not None:
            self._descs: list[ExtractorDescriptor] = list(descriptors)
        elif registry is not None:
            self._descs = descriptors_for_registry(registry)
        else:
            self._descs = _default_extractors()

    def register(self, desc: ExtractorDescriptor) -> None:
        try:
            if desc.name and all(d.name != desc.name for d in self._descs):
                # Specific descriptors stay ahead of the generic catch-all.
                generic = [d for d in self._descs if d.name == "ytdlp-generic"]
                rest = [d for d in self._descs if d.name != "ytdlp-generic"]
                self._descs = rest + [desc] + generic
        except Exception as e:
            record_failure("ExtractorRegistry.register", e)

    def for_url(self, url: str) -> list[ExtractorDescriptor]:
        try:
            return [d for d in self._descs if d.matches(url or "")]
        except Exception as e:
            record_failure("ExtractorRegistry.for_url", e)
            return []

    def best_for(self, url: str) -> ExtractorDescriptor | None:
        found = self.for_url(url)
        return found[0] if found else None


DEFAULT_EXTRACTORS = ExtractorRegistry()


# ── Cloudflare state machine ──────────────────────────────────────────

class CloudflareState(str, Enum):
    """Named states.  Terminal: PASSED, BLOCKED, FAILED, COOKIE_EXPIRED."""

    IDLE = "idle"
    CHALLENGE_DETECTED = "challenge_detected"
    WAITING_COOKIE = "waiting_cookie"      # asked owner once, awaiting cookie
    COOKIE_PROVIDED = "cookie_provided"
    PASSED = "passed"                      # terminal: challenge cleared
    BLOCKED = "cloudflare_blocked"         # terminal: still blocked
    FAILED = "failed"                      # terminal: non-CF failure
    COOKIE_EXPIRED = "cookie_expired"      # terminal: stored cookie stale


_TERMINAL = frozenset({
    CloudflareState.PASSED, CloudflareState.BLOCKED,
    CloudflareState.FAILED, CloudflareState.COOKIE_EXPIRED,
})

_CF_MARKERS = ("cloudflare", "cf_chl", "cf_clearance", "__cf_bm",
               "attention required", "checking your browser",
               "just a moment", "verify you are human")


def is_cloudflare_challenge(text: str) -> bool:
    try:
        low = (text or "").lower()
        return any(m in low for m in _CF_MARKERS)
    except Exception as e:
        record_failure("is_cloudflare_challenge", e)
        return False


class CloudflareStateMachine:
    """Explicit state machine — no boolean soup, no retry loops.

    Transitions: IDLE → CHALLENGE_DETECTED (on challenge signal) →
    WAITING_COOKIE (ask owner once) → COOKIE_PROVIDED → PASSED | BLOCKED.
    A second challenge after a cookie → COOKIE_EXPIRED (terminal) or
    BLOCKED — never a second ask, never a retry loop."""

    def __init__(self) -> None:
        self.state = CloudflareState.IDLE
        self.cookie_asked = False
        self.transitions: list[tuple[str, str]] = []

    @property
    def terminal(self) -> bool:
        return self.state in _TERMINAL

    def _move(self, nxt: CloudflareState) -> CloudflareState:
        self.transitions.append((self.state.value, nxt.value))
        self.state = nxt
        return self.state

    def feed(self, signal: str, *, detail: str = "") -> CloudflareState:
        """Feed one signal: "challenge" | "cookie_provided" | "success" |
        "blocked" | "failed" | "cookie_expired".  Illegal transitions
        are ignored (state stays), never raise."""
        try:
            sig = (signal or "").lower()
            if self.terminal:
                return self.state
            if sig == "challenge":
                if self.state is CloudflareState.COOKIE_PROVIDED:
                    return self._move(CloudflareState.COOKIE_EXPIRED)
                if self.state in (CloudflareState.IDLE,
                                  CloudflareState.CHALLENGE_DETECTED):
                    return self._move(CloudflareState.CHALLENGE_DETECTED)
                return self.state
            if sig == "cookie_provided":
                if self.state in (CloudflareState.WAITING_COOKIE,
                                  CloudflareState.CHALLENGE_DETECTED):
                    return self._move(CloudflareState.COOKIE_PROVIDED)
                return self.state
            if sig == "success":
                return self._move(CloudflareState.PASSED)
            if sig == "blocked":
                return self._move(CloudflareState.BLOCKED)
            if sig == "failed":
                return self._move(CloudflareState.FAILED)
            if sig == "cookie_expired":
                return self._move(CloudflareState.COOKIE_EXPIRED)
            return self.state
        except Exception as e:
            record_failure("CloudflareStateMachine.feed", e)
            return self.state

    def ask_owner(self) -> str:
        """Ask the owner for a cookie — exactly ONCE.  Returns the ask
        message, or "" when already asked (caller must not re-ask)."""
        try:
            if self.cookie_asked:
                return ""
            self.cookie_asked = True
            self._move(CloudflareState.WAITING_COOKIE)
            return ("Cloudflare is challenging this site. Paste a fresh "
                    "`cf_clearance` cookie value (from your own browser, "
                    "your own session) and I'll store it in the vault with "
                    "an expiry — I won't ask again for this download.")
        except Exception as e:
            record_failure("CloudflareStateMachine.ask_owner", e)
            return ""


# ── owner cookie (vault, expiry) ──────────────────────────────────────

#: Vault key namespace for owner-provided clearance cookies.
_COOKIE_NS = "cloudflare_cookies"


def store_owner_cookie(store: Any, domain: str, cookie_value: str,
                       ttl_s: float = 3600.0) -> bool:
    """Store an OWNER-PROVIDED cookie in the vault with an expiry.
    Never touches real accounts, never scrapes a login.  Returns False
    on any problem.  ``store`` is a mapping-like vault (get/set)."""
    try:
        if not cookie_value or not domain:
            return False
        store.set(f"{_COOKIE_NS}:{domain.lower()}",
                  {"value": cookie_value, "expires_at": time.time() + ttl_s,
                   "domain": domain.lower()})
        return True
    except Exception as e:
        record_failure("store_owner_cookie", e)
        return False


def get_or_request_cookie(store: Any, domain: str,
                          now: float = 0.0) -> tuple[str, str]:
    """("have", value) when a live vault cookie exists;
    ("ask", message) when the owner must provide one once;
    ("expired", message) when the stored cookie is stale.
    Never raises; never fabricates a cookie."""
    try:
        now = now or time.time()
        entry = None
        try:
            entry = store.get(f"{_COOKIE_NS}:{domain.lower()}")
        except Exception as e:
            record_failure("get_or_request_cookie:vault_read", e)
            entry = None
        if isinstance(entry, dict) and entry.get("value"):
            if float(entry.get("expires_at") or 0) > now:
                return "have", str(entry["value"])
            return "expired", (
                f"the stored Cloudflare cookie for {domain} expired — "
                "paste a fresh cf_clearance value from your own browser.")
        return "ask", (
            f"no Cloudflare cookie stored for {domain} — paste a fresh "
            "cf_clearance value from your own browser (your own session), "
            "and I'll store it in the vault with an expiry.")
    except Exception as e:
        record_failure("get_or_request_cookie", e)
        return "ask", "paste a fresh cf_clearance cookie value."


# ── disk preflight ────────────────────────────────────────────────────

@dataclass
class Preflight:
    ok: bool = False
    need_bytes: int = 0
    have_bytes: int = 0
    dest: str = ""
    message: str = ""


def disk_preflight(need_bytes: int, dest_dir: str | Path,
                   *, reserve_bytes: int = 10 * 1024 * 1024,
                   disk_usage: Callable[[str], Any] | None = None) -> Preflight:
    """Need X, have Y, fail early.  ``reserve_bytes`` keeps a safety
    margin so a download never fills the disk to zero.  Never raises."""
    try:
        dest = str(dest_dir or "")
        usage = disk_usage or shutil.disk_usage
        total, _used, free = usage(dest or "/")
        need = max(0, int(need_bytes or 0)) + int(reserve_bytes)
        ok = free >= need
        return Preflight(
            ok=ok, need_bytes=need, have_bytes=int(free), dest=dest,
            message=(f"disk ok: need {need} bytes, have {free} bytes"
                     if ok else
                     f"disk full: need {need} bytes, have {free} bytes — "
                     "free space or pick a smaller download first"))
    except Exception as exc:  # noqa: BLE001
        return Preflight(ok=False, need_bytes=int(need_bytes or 0),
                         dest=str(dest_dir or ""),
                         message=f"disk check failed: {exc}")


# ── resumable download ────────────────────────────────────────────────

@dataclass
class ResumeReport:
    ok: bool = False
    path: str = ""
    size_bytes: int = 0
    resumed: bool = False
    restarted: bool = False   # True when validators changed → fresh start
    validators: dict[str, str] = field(default_factory=dict)
    error: str = ""
    sha256: str = ""
    #: Machine-readable refusal/failure name: "size_cap",
    #: "ssrf_block", "truncated", "total_mismatch", "range_mismatch",
    #: "head_failed", "fetch_failed", ... ("" on success).
    error_code: str = ""
    #: Known total size (0 = the server never named one).
    total_bytes: int = 0
    #: True when success rests on measured bytes only — no total was
    #: ever named to check against.  Named, never hidden.
    total_unknown: bool = False
    #: The ``<dest>.part`` partial kept for resume ("" when none).
    part_path: str = ""


#: A ``.part`` with no resume meta (or a meta with no ``.part`` and no
#: legacy dest) older than this is an orphan and is cleaned up at the
#: next download of that dest.  Recent orphans are NEVER deleted by
#: cleanup — they may belong to an active download; only an explicit
#: download of that same dest may discard its own partial.
ORPHAN_PART_MAX_AGE_S = 24 * 3600.0

_CONTENT_RANGE_RE = re.compile(
    r"^bytes\s+(\d+)-(\d+)/(\d+|\*)$", re.IGNORECASE)


def _parse_content_range(
        value: str) -> tuple[int, int, int | None] | None:
    """``bytes start-end/total`` → (start, end, total|None)."""
    match = _CONTENT_RANGE_RE.match(str(value or "").strip())
    if not match:
        return None
    total = None if match.group(3) == "*" else int(match.group(3))
    return int(match.group(1)), int(match.group(2)), total


def _header(headers: dict[str, Any] | None, name: str) -> str:
    for key, value in (headers or {}).items():
        if str(key).lower() == name.lower():
            return str(value)
    return ""


class _SizeCapAbort(Exception):
    """The named cap was crossed during transfer (kit-internal)."""


class _RangeMismatch(Exception):
    """Status/Content-Range did not honour the requested range."""


def _call_progress(progress: Callable[[int, int | None], None],
                   received: int, expected: int | None) -> None:
    """Invoke a progress sink; a broken sink never kills a download."""
    try:
        progress(received, expected)
    except Exception as e:  # noqa: BLE001 — reporting is not the payload
        record_failure("ResumeDownloader.progress", e)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _cleanup_stale_orphans(dest_p: Path, part_p: Path, meta_p: Path,
                           max_age_s: float | None) -> list[str]:
    """Remove a STALE orphan ``.part``/meta for *dest_p*; return paths.

    Orphan means exactly one half of the resume pair exists: a
    ``.part`` with no meta (unprovable bytes), or a meta with neither
    a ``.part`` nor a legacy dest partial to bind.  Both halves
    present is a resume candidate whatever its age (validators, not
    age, decide trust) and is never cleaned here.  A recent orphan
    is never deleted either — it may be an active download's; only
    orphans older than *max_age_s* go.  Best-effort: failures are
    recorded in the failure ledger, never raised.
    """
    if max_age_s is None or max_age_s < 0:
        return []
    part_exists = part_p.is_file()
    meta_exists = meta_p.is_file()
    if part_exists and meta_exists:
        return []
    if meta_exists and not part_exists and dest_p.is_file():
        return []  # meta may bind a legacy partial at dest itself
    orphan = part_p if part_exists else meta_p if meta_exists else None
    if orphan is None:
        return []
    try:
        age = time.time() - orphan.stat().st_mtime
    except OSError as e:
        record_failure("ResumeDownloader.download:orphan_stat", e)
        return []
    if age <= max_age_s:
        return []  # recent/active — cleanup never deletes it
    try:
        orphan.unlink()
    except OSError as e:
        record_failure("ResumeDownloader.download:orphan_cleanup", e)
        return []
    _log.info("resume: removed stale orphan %s (age %.0fs)",
              orphan.name, age)
    return [str(orphan)]


class ResumeDownloader:
    """Resume with ETag / Last-Modified verification.

    INVARIANT: if the validators on the server changed since the partial
    was written, the partial is DISCARDED and the download restarts from
    byte 0 — never splice.  A splice across a changed file is silent
    corruption; this class would rather re-download than corrupt.

    Slice 5 fetch hardening: the default transports ride core's
    guarded :class:`~nomorals.core.http.HttpClient` (SSRF per hop,
    manual redirects, proxy chain, checked-IP dialing) — never bare
    urllib.  Bytes land in ``<dest>.part`` in the SAME directory as
    dest (same filesystem) and are atomically renamed onto dest only
    after the total checks out, so dest never holds a partial.  The
    resume meta is URL- and total-bound; a meta without a URL (the
    pre-slice-5 shape) is unprovable and restarts.  A resume answered
    200 instead of 206 truncates and restarts from that very body —
    never appends.  A named ``max_bytes`` cap is refused at HEAD and
    enforced during transfer; no cap named means no cap imposed.

    Transports are injectable (``head`` / ``get_range`` /
    ``get_range_stream`` / ``open_range``) so tests can drive the
    validator logic without a network.  ``open_range(url, start,
    end)`` returns a context manager yielding ``(status, headers,
    chunks)`` — the seam that can surface 206/Content-Range; the
    legacy chunk-only seams carry no status and are trusted for
    range honesty (total/cap truth still applies)."""

    def __init__(self, *,
                 head: Callable[[str], dict[str, Any]] | None = None,
                 get_range: Callable[..., bytes] | None = None,
                 get_range_stream: Callable[..., Any] | None = None,
                 open_range: Callable[..., Any] | None = None,
                 http_client: Any | None = None,
                 allow_private_ips: bool = False) -> None:
        self._head = head or self._default_head
        self._get_range = get_range or self._default_get_range
        # Streaming transport (Play & Downloads P1): yields the body in
        # pieces so progress reports bytes AS THEY LAND.  An explicitly
        # injected stream wins; a caller who injected only the legacy
        # one-shot ``get_range`` keeps that exact behaviour (its bytes
        # arrive as a single piece); everyone else gets the guarded
        # streaming default below.
        self._get_range_stream = get_range_stream
        self._open_range_injected = open_range
        self._http_client = http_client
        self._allow_private_ips = allow_private_ips
        self._legacy_range_only = get_range is not None \
            and get_range_stream is None and open_range is None
        # yt-dlp phase 2: per-download extractor headers / explicit
        # proxy, set by download(); values are secrets, never logged
        # and never written to resume meta (names only).
        self._req_headers: dict[str, str] = {}
        self._req_proxy: str = ""

    # ── default transports (guarded core HttpClient) ──
    def _client(self, timeout: float) -> Any:
        if self._http_client is not None:
            return self._http_client
        return HttpClient(timeout=timeout, user_agent="DevonBot/1.0",
                          proxy_url=self._req_proxy,
                          allow_private_ips=self._allow_private_ips)

    def _default_head(self, url: str) -> dict[str, Any]:
        resp = self._client(20.0).head(
            url, headers={**self._req_headers,
                          "Accept-Encoding": "identity"}, timeout=20.0)
        headers = {str(k).lower(): str(v)
                   for k, v in (resp.headers or {}).items()}
        return {"status": resp.status,
                "etag": headers.get("etag", ""),
                "last_modified": headers.get("last-modified", ""),
                "content_length": headers.get("content-length", ""),
                "accept_ranges": headers.get("accept-ranges", ""),
                "final_url": getattr(resp, "url", "") or url,
                "headers": headers}

    @contextmanager
    def _default_open_range(self, url: str, start: int,
                            end: int | None, *,
                            max_bytes: int = 0,
                            chunk_size: int = 1 << 18):
        """Guarded range stream: yields (status, headers, chunks)
        with the status visible BEFORE any body byte is written."""
        hdrs: dict[str, str] = dict(self._req_headers)
        if start or end is not None:
            hdrs["Range"] = (f"bytes={start}-" if end is None
                             else f"bytes={start}-{end}")
        with self._client(120.0).open_stream(
                "GET", url, headers=hdrs, timeout=120.0,
                max_bytes=max_bytes, chunk_bytes=chunk_size) as stream:
            yield stream.status, stream.headers, iter(stream)

    def _default_get_range_stream(self, url: str, start: int,
                                  end: int | None,
                                  headers: dict[str, str] | None = None):
        """Chunk-only compat shim over the guarded transport.  A
        non-206 answer to a ranged request raises instead of
        yielding the wrong bytes (the old bare-urllib shape)."""
        with self._default_open_range(url, start, end) as (
                status, _headers, chunks):
            if (start or end is not None) and status != 206:
                raise _RangeMismatch(
                    f"server answered a range request with HTTP "
                    f"{status} instead of 206 — byte ranges are not "
                    "honoured")
            yield from chunks

    #: The unpatched chunk-shim implementation, so _open_range can
    #: tell an explicitly patched legacy seam (tests patch
    #: _default_get_range_stream on the class) from the guarded
    #: default.  A patched seam is an injected transport like any
    #: other: SSRF validation, cap and total truth still apply, only
    #: status visibility is lost.
    _default_get_range_stream_impl = _default_get_range_stream

    def _default_get_range(self, url: str, start: int, end: int | None,
                           headers: dict[str, str] | None = None) -> bytes:
        return b"".join(
            self._default_get_range_stream(url, start, end, headers))

    @contextmanager
    def _open_range(self, url: str, start: int, end: int | None, *,
                    max_bytes: int = 0, chunk_size: int = 1 << 18):
        """Yield (status|None, headers, chunk-iterator) for a range.

        Status is None only for the legacy chunk-only injected
        seams, which cannot surface it."""
        if self._open_range_injected is not None:
            result = self._open_range_injected(url, start, end)
            if hasattr(result, "__enter__"):
                with result as opened:
                    status, headers, chunks = opened
                    yield status, headers or {}, iter(chunks)
            else:
                status, headers, chunks = result
                yield status, headers or {}, iter(chunks)
            return
        if self._get_range_stream is not None:
            result = self._get_range_stream(url, start, end)
            if hasattr(result, "__enter__"):
                with result as opened:
                    if isinstance(opened, tuple):
                        status, headers, chunks = opened
                        yield status, headers or {}, iter(chunks)
                    else:
                        yield (getattr(opened, "status", None),
                               getattr(opened, "headers", {}) or {},
                               iter(opened))
            elif hasattr(result, "status"):
                yield (result.status,
                       getattr(result, "headers", {}) or {},
                       iter(result))
            else:
                yield None, {}, iter(result)
            return
        if self._legacy_range_only:
            data = self._get_range(url, start, end)
            yield None, {}, iter([data] if data else [])
            return
        if type(self)._default_get_range_stream is not \
                ResumeDownloader._default_get_range_stream_impl:
            yield None, {}, iter(
                self._default_get_range_stream(url, start, end))
            return
        with self._default_open_range(
                url, start, end, max_bytes=max_bytes,
                chunk_size=min(chunk_size, 1 << 18)) as opened:
            yield opened

    # ── main path ──
    def download(self, url: str, dest: str | Path,
                 *, chunk_size: int = 1 << 20,
                 progress: Callable[[int, int | None], None] | None = None,
                 max_bytes: int | None = None,
                 orphan_max_age_s: float | None = ORPHAN_PART_MAX_AGE_S,
                 headers: dict[str, str] | None = None,
                 proxy: str = ""
                 ) -> ResumeReport:
        """Fetch *url* to *dest*, resuming a validated partial.

        ``progress`` is called as each piece lands with
        ``(bytes_on_disk, expected_total_or_None)`` — the on-disk
        count includes any resumed prefix.  ``max_bytes`` is the
        caller's named cap (None = no cap imposed, policy preserved;
        0 = a real zero cap): a HEAD total over the cap is refused
        before the body, and the transfer aborts the chunk that
        crosses it, keeping the ``.part`` + meta so a later attempt
        with a raised cap can resume.  Dest appears only complete:
        bytes land in ``<dest>.part`` beside dest and rename
        atomically after the total checks out."""
        self._req_headers = {str(k): str(v) for k, v in
                             (headers or {}).items() if v}
        self._req_proxy = str(proxy or "")
        try:
            return self._download(url, Path(dest), chunk_size=chunk_size,
                                  progress=progress, max_bytes=max_bytes,
                                  orphan_max_age_s=orphan_max_age_s)
        except Exception as exc:  # noqa: BLE001 — never raises
            return ResumeReport(
                error=f"resume download failed: {exc}",
                error_code="download_failed")

    def _download(self, url: str, dest_p: Path, *, chunk_size: int,
                  progress: Callable[[int, int | None], None] | None,
                  max_bytes: int | None,
                  orphan_max_age_s: float | None) -> ResumeReport:
        dest_p.parent.mkdir(parents=True, exist_ok=True)
        part_p = dest_p.parent / (dest_p.name + ".part")
        meta_p = dest_p.with_suffix(dest_p.suffix + ".resume.json")
        _cleanup_stale_orphans(dest_p, part_p, meta_p, orphan_max_age_s)

        def _part_size() -> int:
            return part_p.stat().st_size if part_p.is_file() else 0

        def _report(**kw: Any) -> ResumeReport:
            kw.setdefault("part_path",
                          str(part_p) if part_p.is_file() else "")
            return ResumeReport(**kw)

        if max_bytes is not None:
            try:
                max_bytes = int(max_bytes)
            except (TypeError, ValueError):
                return _report(error=f"invalid max_bytes {max_bytes!r}",
                               error_code="invalid_cap")
            if max_bytes < 0:
                return _report(error=f"invalid max_bytes {max_bytes}",
                               error_code="invalid_cap")
        # SSRF first, before HEAD — even with injected transports, a
        # private/loopback URL never reaches a fetcher by default.
        try:
            validate_public_url(
                url, allow_private_ips=self._allow_private_ips)
        except Exception as exc:  # noqa: BLE001 — named refusal
            return _report(error=f"ssrf_block: {exc}",
                           error_code="ssrf_block",
                           size_bytes=_part_size())
        try:
            head = self._head(url)
        except Exception as exc:  # noqa: BLE001
            if "SSRF block" in str(exc) or (
                    (getattr(exc, "details", {}) or {})
                    .get("error_code") == "ssrf_block"):
                return _report(error=f"ssrf_block: {exc}",
                               error_code="ssrf_block",
                               size_bytes=_part_size())
            return _report(error=f"HEAD failed: {exc}",
                           error_code="head_failed",
                           size_bytes=_part_size())
        validators = {"etag": str(head.get("etag") or ""),
                      "last_modified": str(head.get("last_modified") or "")}
        try:
            total = int(head.get("content_length") or 0)
        except (TypeError, ValueError):
            total = 0
        if total < 0:
            total = 0
        saved: dict[str, Any] = {}
        if meta_p.is_file():
            try:
                loaded = json.loads(meta_p.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("resume meta is not an object")
                saved = loaded
            except Exception as e:  # noqa: BLE001 — corrupt meta restarts
                record_failure("ResumeDownloader.download:meta_read", e)
                saved = {}
        # Meta is URL- and validator-bound; a pre-slice-5 meta with
        # no URL is unprovable and never matches.
        meta_matches = bool(saved) and saved.get("url") == url and (
            saved.get("etag") == validators["etag"]
            and saved.get("last_modified") == validators["last_modified"])
        try:
            saved_total = int(saved.get("total") or 0)
        except (TypeError, ValueError):
            saved_total = 0
        if meta_matches and saved_total and total \
                and saved_total != total:
            meta_matches = False  # total moved: not the same file
        if meta_matches and not total and saved_total > 0:
            total = saved_total  # HEAD hid it; the bound meta named it
        if max_bytes is not None and total and total > max_bytes:
            return _report(
                error=(f"size_cap: file is {total} bytes, exceeds "
                       f"{max_bytes}-byte cap — refused before "
                       "fetching the body"),
                error_code="size_cap", validators=validators,
                size_bytes=_part_size(), total_bytes=total)
        # ── resume candidate: .part first, legacy dest partial next ──
        part_size = _part_size()
        dest_size = dest_p.stat().st_size if dest_p.is_file() else 0
        candidate: Path | None = None
        candidate_size = 0
        if part_p.is_file():
            candidate, candidate_size = part_p, part_size
        elif dest_p.is_file():
            # A dest with no .part is either a legacy partial (meta
            # may or may not prove it) or a complete file; the
            # checks below tell them apart.  An unprovable dest
            # partial restarts — never splices blind.
            candidate, candidate_size = dest_p, dest_size
        restarted = False
        start = 0
        if candidate is not None and candidate_size:
            if meta_matches and (not total or candidate_size <= total):
                start = candidate_size
            else:
                # Validators/URL/total moved, meta unprovable, or the
                # partial is longer than the file: discard, restart.
                _log.info("resume: partial for %s is not provably the "
                          "current file — restarting, not splicing",
                          url[:80])
                restarted = True
        # Already complete at dest (legacy) or in .part: verify by
        # hash, land it, drop the meta.  Cap already checked above.
        if total and start == total and candidate is not None:
            digest = _hash_file(candidate)
            if candidate != dest_p:
                os.replace(candidate, dest_p)  # same dir: atomic
            try:
                meta_p.unlink(missing_ok=True)
            except OSError as e:
                record_failure("ResumeDownloader.download:meta_unlink", e)
            if progress is not None:
                _call_progress(progress, total, total)
            return ResumeReport(
                ok=True, path=str(dest_p), size_bytes=total,
                resumed=candidate == part_p, restarted=restarted,
                validators=validators, sha256=digest,
                total_bytes=total)
        if total and not part_p.is_file() and dest_size == total \
                and not saved:
            # A complete file already at dest, no resume state: the
            # pre-slice-5 already-complete shortcut, kept.
            if progress is not None:
                _call_progress(progress, total, total)
            return ResumeReport(
                ok=True, path=str(dest_p), size_bytes=total,
                validators=validators, sha256=_hash_file(dest_p),
                total_bytes=total)
        if start and candidate == dest_p:
            # Migrate a validated legacy partial beside dest so dest
            # itself never holds partial bytes again.
            try:
                os.replace(dest_p, part_p)
            except OSError as e:
                record_failure("ResumeDownloader.download:partial_save", e)
                start = 0
                restarted = True
        if max_bytes is not None and start > max_bytes:
            return _report(
                error=(f"size_cap: partial is already {start} bytes, "
                       f"over the {max_bytes}-byte cap"),
                error_code="size_cap", validators=validators,
                size_bytes=start, total_bytes=total,
                total_unknown=not total, restarted=restarted)
        # Bind the meta BEFORE streaming: a crash mid-transfer leaves
        # a .part whose URL/validators/total are provable.
        meta_obj = {"url": url, "total": total,
                    "etag": validators["etag"],
                    "last_modified": validators["last_modified"],
                    "part": part_p.name, "updated_ts": time.time(),
                    "header_names": sorted(self._req_headers)}
        try:
            meta_p.write_bytes(json.dumps(meta_obj).encode("utf-8"))
        except OSError as e:
            record_failure("ResumeDownloader.download:partial_save", e)
        on_disk = start
        digest = hashlib.sha256()
        attempt = 0
        while True:
            attempt += 1
            on_disk = start
            digest = hashlib.sha256()
            if start:
                with part_p.open("rb") as fh:
                    for block in iter(lambda: fh.read(1 << 20), b""):
                        digest.update(block)
            remaining_cap = (max_bytes - start
                             if max_bytes is not None else 0)
            try:
                with self._open_range(
                        url, start, None,
                        max_bytes=max(0, remaining_cap),
                        chunk_size=chunk_size) as (status, resp_headers,
                                                   chunks):
                    write_start = start
                    if status is not None:
                        cr = _parse_content_range(
                            _header(resp_headers, "content-range"))
                        if start and status == 200:
                            # Range ignored: this body IS the whole
                            # file.  Truncate and restart from it —
                            # never append it to the partial.
                            _log.info("resume: 200 answer to a Range "
                                      "resume for %s — restarting "
                                      "from byte 0, not splicing",
                                      url[:80])
                            restarted = True
                            write_start = 0
                            on_disk = 0
                            digest = hashlib.sha256()
                        elif status == 206:
                            if cr is None or cr[0] != start \
                                    or cr[1] < cr[0]:
                                raise _RangeMismatch(
                                    f"206 Content-Range "
                                    f"{_header(resp_headers, 'content-range')!r} "
                                    f"does not start at {start}")
                            if cr[2] is not None and total \
                                    and cr[2] != total:
                                raise _RangeMismatch(
                                    f"Content-Range total {cr[2]} "
                                    f"!= HEAD total {total}")
                            if cr[2] is not None and not total:
                                total = cr[2]
                                if max_bytes is not None \
                                        and total > max_bytes:
                                    raise _SizeCapAbort(
                                        f"size_cap: file is {total} "
                                        f"bytes, exceeds "
                                        f"{max_bytes}-byte cap")
                        elif status == 200 and not start:
                            pass
                        else:
                            raise _RangeMismatch(
                                f"unexpected HTTP {status} for a "
                                f"{'resume' if start else 'fresh'} "
                                "fetch")
                    mode = "ab" if write_start else "wb"
                    with part_p.open(mode) as fh:
                        for chunk in chunks:
                            if not chunk:
                                continue
                            if max_bytes is not None and \
                                    on_disk + len(chunk) > max_bytes:
                                keep = max_bytes - on_disk
                                if keep > 0:
                                    piece = chunk[:keep]
                                    fh.write(piece)
                                    digest.update(piece)
                                    on_disk += len(piece)
                                    if progress is not None:
                                        _call_progress(
                                            progress, on_disk,
                                            total or None)
                                raise _SizeCapAbort(
                                    f"size_cap: file exceeds "
                                    f"{max_bytes}-byte cap — aborted "
                                    "during transfer, partial kept "
                                    "for a raised-cap resume")
                            fh.write(chunk)
                            digest.update(chunk)
                            on_disk += len(chunk)
                            if progress is not None:
                                _call_progress(progress, on_disk,
                                               total or None)
                break
            except _RangeMismatch as exc:
                if attempt == 1 and start:
                    # The partial cannot be continued honestly:
                    # discard it and fetch fresh, once.
                    restarted = True
                    start = 0
                    continue
                return _report(
                    error=f"range_mismatch: {exc}",
                    error_code="range_mismatch", validators=validators,
                    size_bytes=_part_size(), total_bytes=total,
                    total_unknown=not total, restarted=restarted)
            except _SizeCapAbort as exc:
                return _report(
                    error=str(exc), error_code="size_cap",
                    validators=validators, size_bytes=on_disk,
                    total_bytes=total, total_unknown=not total,
                    resumed=start > 0 and not restarted,
                    restarted=restarted)
            except Exception as exc:  # noqa: BLE001 — report, never raise
                details = getattr(exc, "details", {}) or {}
                if details.get("error_code") == "size_cap":
                    return _report(
                        error=(f"size_cap: {exc} — aborted during "
                               "transfer, partial kept for a "
                               "raised-cap resume"),
                        error_code="size_cap", validators=validators,
                        size_bytes=on_disk, total_bytes=total,
                        total_unknown=not total,
                        resumed=start > 0 and not restarted,
                        restarted=restarted)
                if details.get("error_code") == "ssrf_block" or \
                        "SSRF block" in str(exc):
                    return _report(
                        error=f"ssrf_block: {exc}",
                        error_code="ssrf_block", validators=validators,
                        size_bytes=on_disk, total_bytes=total,
                        total_unknown=not total, restarted=restarted)
                # Bytes on disk ARE the partial now (.part + the meta
                # written before streaming) — the next attempt
                # resumes honestly from exactly this point.
                return _report(
                    error=f"fetch failed: {exc}",
                    error_code="fetch_failed", validators=validators,
                    size_bytes=on_disk, total_bytes=total,
                    total_unknown=not total,
                    resumed=start > 0 and not restarted,
                    restarted=restarted)
        # ── completion truth ──
        if total and on_disk != total:
            code = "truncated" if on_disk < total else "total_mismatch"
            return _report(
                error=(f"{code}: received {on_disk} of {total} bytes "
                       f"— partial kept at {part_p.name} for resume, "
                       "dest not landed"),
                error_code=code, validators=validators,
                size_bytes=on_disk, total_bytes=total,
                resumed=start > 0 and not restarted,
                restarted=restarted)
        try:
            os.replace(part_p, dest_p)  # same directory: atomic
        except OSError as exc:
            return _report(
                error=f"rename failed: {exc}",
                error_code="rename_failed", validators=validators,
                size_bytes=on_disk, total_bytes=total,
                total_unknown=not total, restarted=restarted)
        try:
            meta_p.unlink(missing_ok=True)
        except OSError as e:
            record_failure("ResumeDownloader.download:meta_unlink", e)
        return ResumeReport(
            ok=True, path=str(dest_p), size_bytes=on_disk,
            resumed=start > 0 and not restarted, restarted=restarted,
            validators=validators, sha256=digest.hexdigest(),
            total_bytes=total, total_unknown=not total)


# ── integrity ledger ──────────────────────────────────────────────────

class IntegrityLedger:
    """Content-hash + source URL per download.  JSONL, append-only.
    :meth:`verify` recomputes the hash — tampering / truncation is
    caught, not assumed away."""

    def __init__(self, path: str | Path | None = None) -> None:
        try:
            if path:
                self.path = Path(path).expanduser()
            else:
                self.path = (Path.home() / ".cache" / "nomorals"
                             / "integrity-ledger.jsonl")
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            # tempfile.gettempdir() honours TMPDIR/TEMP/TMP on every OS;
            # a hardcoded "/tmp" is C:\\tmp on Windows (often unwritable).
            record_failure("IntegrityLedger.__init__", e)
            self.path = Path(tempfile.gettempdir()) / "nomorals-integrity-ledger.jsonl"

    def append(self, *, url: str, sha256: str, size_bytes: int,
               source: str = "", dest: str = "") -> bool:
        try:
            row = {"url": url, "sha256": sha256, "size_bytes": int(size_bytes),
                   "source": source, "dest": dest, "ts": time.time()}
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            return True
        except Exception as e:
            record_failure("IntegrityLedger.append", e)
            return False

    def verify(self, dest: str | Path, *, url: str = "") -> tuple[bool, str]:
        """Recompute the hash of *dest* and compare with the ledger.
        Returns (ok, reason).  Never raises."""
        try:
            p = Path(dest)
            if not p.is_file():
                return False, "file missing"
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            rows = []
            try:
                for line in self.path.read_text(encoding="utf-8").splitlines():
                    try:
                        rows.append(json.loads(line))
                    except Exception as e:
                        record_failure("IntegrityLedger.verify:bad_line", e)
                        continue
            except OSError:
                return False, "no ledger entries"
            candidates = [r for r in rows
                          if (not url or r.get("url") == url)
                          and r.get("dest") == str(p)]
            if not candidates:
                candidates = [r for r in rows
                              if r.get("sha256") == digest]
            if not candidates:
                return False, "no ledger entry for this file"
            latest = candidates[-1]
            if latest.get("sha256") != digest:
                return False, "hash mismatch — file changed since download"
            if int(latest.get("size_bytes") or 0) != p.stat().st_size:
                return False, "size mismatch — file truncated or extended"
            return True, "hash + size match ledger"
        except Exception as exc:  # noqa: BLE001
            return False, f"verify failed: {exc}"
