"""Durable per-URL / per-source download-failure memory (lane 26).

The owner's report (2026-11-17): /play kept hammering the same dead
SoundCloud link — the same signed URL, retried minutes apart — instead
of moving to the next source. Two holes: the sweep threw away
per-source copies of the same song (dedupe by title+artist), and
NOTHING remembered a failure — no per-URL record, no per-source
record — so a fresh attempt re-picked the same dead link and re-ran
the same chain.

This module is the memory. It reuses the durable failure organ
(:mod:`nomorals.core.failure_store` — atomic JSON, NM_HOME-resolved
home, the same organ :mod:`nomorals.media.failures` binds): one
namespace, ``"media-download-failures"``, whose entries are translated
at the boundary — the store's shape is ``{ts, site, exc_type,
message}``; here ``site`` is the failed URL, ``exc_type`` is the
failure kind, ``message`` carries ``source=<source> scope=<scope>``.
No new persistence code, no L1 change.

Two scopes:
* ``"download"`` — a candidate URL failed to download (kind + time,
  TTL 6h). The sweep demotes dead URLs to the end; the fall-through
  skips them outright and names the skip in the journal trail.
* ``"search"`` — a source's search fetch failed (timeout / 403 / ...,
  TTL 10 min). The sweep reads it back as evidence so a failed search
  reports ``"failed: <kind>"`` instead of ``"no results"``.

Kind taxonomy (single-sourced here — the resolver, the scrape
sources and the fall-through all classify through it):
``timeout`` / ``http_403`` / ``http_404`` / ``http_5xx`` /
``site_error`` / ``download_error`` / ``wrong_file`` / ``no_media``.
``SOURCE_DEAD_KINDS`` are the classes that condemn a whole source for
one song inside a fall-through attempt: a 403, a timeout, a 5xx or a
site error on one copy means the source is hostile right now, so its
other copies for the same song are skipped too. A generic download
error or a wrong file condemns only its own URL.

Stdlib only besides the L1 store. Every public function never raises
— a memory that can crash its callers would defeat the purpose.
"""

from __future__ import annotations

import errno
import re
import socket
import threading
import time
import urllib.error
import urllib.parse

from nomorals.core import failure_store as _failure_store
from nomorals.core.limits import register_cap, tail

__all__ = [
    "SOURCE_DEAD_KINDS",
    "TRANSIENT_KINDS",
    "TRANSIENT_URL_TTL_S",
    "TRANSIENT_REPEAT_COUNT",
    "DEFAULT_URL_TTL_S",
    "SEARCH_FAILURE_TTL_S",
    "classify_failure",
    "normalize_url",
    "record_url_failure",
    "record_search_failure",
    "is_url_dead",
    "dead_kind_for_url",
    "last_search_failure",
    "forget_url_failure",
    "clear_failures",
]

#: A download-failed URL stays dead for six hours: long enough that a
#: fresh /play never re-picks the link that just died, short enough
#: that a transient outage recovers on its own.
DEFAULT_URL_TTL_S = 6 * 3600
#: A search failure is evidence for the sweep that just ran it (and
#: near-term retries), not a standing verdict — the registry already
#: keeps the long-term per-source stats.
SEARCH_FAILURE_TTL_S = 600

#: Failure kinds that are TRANSIENT (tiblaze lane, 2026-12-02): a
#: site error, a timeout or a 5xx is usually a blip — a rate limit,
#: a hiccup — not a verdict on the link.  A single transient
#: failure condemns its URL only for ``TRANSIENT_URL_TTL_S``; the
#: six-hour condemnation applies only when the SAME url fails
#: transiently again inside the window (a repeat is evidence the
#: outage is real) or when the kind is persistent (404, no media,
#: wrong file, 403, generic download error).  Before this, one
#: transient site_error condemned a link for the whole session —
#: the owner picked a SoundCloud track whose first attempt died
#: on a transient error, and the pick then met the guard's
#: "failed recently — not re-fetched" refusal instead of a retry.
TRANSIENT_KINDS = frozenset({"site_error", "timeout", "http_5xx"})
TRANSIENT_URL_TTL_S = 600
#: Transient failures of one URL inside the six-hour window that
#: escalate it to the full condemnation.
TRANSIENT_REPEAT_COUNT = 2

#: Failure kinds that condemn a whole source for one song inside a
#: fall-through attempt (see the module docstring).
SOURCE_DEAD_KINDS = frozenset(
    {"timeout", "http_403", "http_5xx", "site_error"})

#: Ring size, mirroring media/failures.py — enough to see a failing
#: URL's history, small enough to never grow.
#: ``NM_MEDIA_DOWNLOAD_FAILURES_MAX_ENTRIES``; 0 = unlimited (keep
#: every recorded failure).
_MAX_ENTRIES = register_cap(
    "NM_MEDIA_DOWNLOAD_FAILURES_MAX_ENTRIES", 200, area="media",
    what="most download-failure entries kept in the ring")

_STORE_NAMESPACE = "media-download-failures"

_lock = threading.Lock()


class _HomeLedger:
    """One data home's in-memory ledger + its durable store.

    The memory is scoped per home: a context-bound downloader
    passes its context's home, so one tenant/test/home can never
    condemn another's links through a process-global ledger (the
    pass86 chunk failure: an earlier test's failed
    ``youtube.com/watch?v=abc`` in the shared sandbox NM_HOME
    guard-refused a later test's fresh download of the same URL).
    Callers without a home keep the NM_HOME-resolved default.
    """

    def __init__(self, home: str) -> None:
        self.home = home
        self.store = _failure_store.Store(_STORE_NAMESPACE, home=home)
        self.ledger: list[dict] = []
        self.total = 0
        self.loaded = False


_ledgers: dict[str, _HomeLedger] = {}


def _ledger_for(home: object = None) -> _HomeLedger:
    """The ledger for *home* (default: NM_HOME-resolved). Caller
    holds ``_lock``. The default home is re-resolved per call, so
    a redirected NM_HOME gets its own ledger instead of the first
    home this process ever saw."""
    key = str(_failure_store.home_dir(home))  # type: ignore[arg-type]
    state = _ledgers.get(key)
    if state is None:
        state = _HomeLedger(key)
        _ledgers[key] = state
    return state


def __getattr__(name: str):
    # Legacy view: ``_ledger`` was the process-global ring before
    # per-home scoping. It now resolves live to the default home's
    # ledger list, so existing readers/writers (tests ageing an
    # entry, diagnostics) act on the real default-home entries
    # instead of a stale alias.
    if name == "_ledger":
        with _lock:
            state = _ledger_for()
            _ensure_loaded(state)
            return state.ledger
    raise AttributeError(name)


# ── failure-kind taxonomy ───────────────────────────────────────────

def classify_failure(exc_or_reason: object) -> str:
    """One failure kind for an exception or a download-failure reason.

    Never raises; anything unrecognised is ``"download_error"``.

    A LOCAL write failure is ``"local_error"`` — deliberately NOT in
    ``SOURCE_DEAD_KINDS``: the box could not open the file (missing
    parent directory, name too long, disk full), which is evidence
    about this box, never about the source, so it condemns only its
    own URL.  Owner report 2026-11-18: a missing-directory failure
    on one mdundo copy was read as ``site_error`` and condemned every
    mdundo copy for the song.
    """
    try:
        if isinstance(exc_or_reason, BaseException):
            return _classify_exception(exc_or_reason)
        text = str(exc_or_reason or "").lower()
        if not text:
            return "download_error"
        if "local_write_error" in text or "local_error" in text \
                or "unable to open for writing" in text:
            return "local_error"
        if "timed out" in text or "timeout" in text \
                or "timed-out" in text:
            return "timeout"
        if "403" in text or "forbidden" in text:
            return "http_403"
        if "404" in text or "not found" in text:
            return "http_404"
        if any(code in text for code in
               ("500", "502", "503", "504", "bad gateway",
                "service unavailable", "server error")):
            return "http_5xx"
        # No-media outranks site-error here (slice 244): the chain's
        # own memory already ranks it that way (downloader.py's
        # _mem_kind: NO_MEDIA_FOUND before SITE_ERROR), and the tool's
        # stage summary lists the stage kinds verbatim ("mixed
        # failures across stages: site_error, no_media_found") — a
        # summary naming no_media means a stage PROVED the URL serves
        # no media, which is the per-URL verdict, not source
        # hostility. The old order read the same summary as
        # site_error, a SOURCE_DEAD_KIND, so one zero-byte URL
        # condemned its whole kind for the song and the fall-through
        # skipped the good next candidate. The underscore form is
        # what the summary actually emits.
        if ("no downloadable" in text or "no media" in text
                or "no_media" in text):
            return "no_media"
        if "network_failure" in text:
            # A transport break (reset / DNS) is a generic download
            # error, not source hostility: the taxonomy deliberately
            # leaves network_failure out of SOURCE_DEAD_KINDS, so a
            # mixed summary naming it beside a site_error must not
            # condemn the whole kind for the song (slice 244: the
            # mid-stream reset on fail.test was read as site_error
            # and the good next candidate was skipped).
            return "download_error"
        if "site error" in text or "site_error" in text:
            return "site_error"
        return "download_error"
    except Exception:  # noqa: BLE001 — classification never raises
        return "download_error"


def _classify_exception(exc: BaseException) -> str:
    """Kind for a real exception (timeouts and HTTP errors first).

    A local filesystem error is ``"local_error"``, never
    ``"site_error"``: an ``OSError`` raised by opening a file on this
    box (missing directory, permission, disk full, name too long) is
    evidence about this box, not the site.  Network-shaped
    ``OSError``s (reset, unreachable, refused) are not local errnos
    and keep the existing ``"site_error"`` mapping.
    """
    if isinstance(exc, urllib.error.HTTPError):
        code = int(getattr(exc, "code", 0) or 0)
        if code == 403:
            return "http_403"
        if code == 404:
            return "http_404"
        if 500 <= code <= 599:
            return "http_5xx"
        if 400 <= code <= 499:
            return "download_error"
        return "site_error"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(exc, urllib.error.URLError):
        return "site_error"
    if isinstance(exc, OSError):
        local_errno = getattr(exc, "errno", None)
        if local_errno in (errno.ENOENT, errno.EACCES, errno.ENOSPC,
                           errno.ENAMETOOLONG, errno.EROFS):
            return "local_error"
        return "site_error"
    return "download_error"


def normalize_url(url: object) -> str:
    """Canonical form of a URL for dedupe + memory keys.

    Scheme and host lowercased, fragment dropped, a trailing slash
    stripped from the path; the query is kept (signed URLs differ by
    it — they are distinct download targets). A bare path (a local
    file) is returned as-is apart from the trailing slash: paths are
    case-sensitive. Never raises.
    """
    try:
        u = str(url or "").strip()
        if not u:
            return ""
        if "://" not in u:
            return u.rstrip("/")
        parts = urllib.parse.urlsplit(u)
        path = parts.path.rstrip("/") or "/"
        return urllib.parse.urlunsplit((
            parts.scheme.lower(), parts.netloc.lower(),
            path, parts.query, ""))
    except Exception:  # noqa: BLE001 — normalisation never raises
        return str(url or "").strip()


# ── durable ledger (failure_store organ, translated at the boundary) ─

def _to_store_row(entry: dict) -> dict:
    """One memory entry as a failure_store row."""
    return {
        "ts": float(entry["ts"]),
        "site": str(entry["url"]),
        "exc_type": str(entry["kind"]),
        "message": "source={} scope={}".format(
            str(entry.get("source") or ""),
            str(entry.get("scope") or "download")),
    }


_MESSAGE_RE = re.compile(r"^source=(.*) scope=(\S+)$")


def _from_store_row(row: dict) -> dict | None:
    """One failure_store row back as a memory entry, or None."""
    try:
        url = str(row["site"])
        kind = str(row["exc_type"])
        ts = float(row["ts"])
        source, scope = "", "download"
        match = _MESSAGE_RE.match(str(row.get("message") or ""))
        if match:
            source, scope = match.group(1), match.group(2)
        if scope not in ("download", "search"):
            scope = "download"
        return {"url": url, "kind": kind, "source": source,
                "ts": ts, "scope": scope}
    except Exception:  # noqa: BLE001 — a bad row is skipped, not fatal
        return None


def _ensure_loaded(state: _HomeLedger) -> None:
    """Load persisted entries once per home. Caller holds ``_lock``."""
    if state.loaded:
        return
    state.loaded = True
    state.ledger.clear()
    entries, total = state.store.load()
    for row in entries:
        entry = _from_store_row(row)
        if entry is not None:
            state.ledger.append(entry)
    _prune_locked(state)
    state.total = max(state.total, total, len(state.ledger))


def _prune_locked(state: _HomeLedger) -> None:
    """Drop entries older than the longest TTL. Caller holds ``_lock``."""
    cutoff = time.time() - DEFAULT_URL_TTL_S
    state.ledger[:] = [e for e in state.ledger
                       if float(e["ts"]) >= cutoff]


def _save_locked(state: _HomeLedger) -> None:
    """Write the ring through. Caller holds ``_lock``."""
    _prune_locked(state)
    kept = tail(state.ledger, _MAX_ENTRIES)
    state.store.save([_to_store_row(e) for e in kept], state.total)


def _record_locked(state: _HomeLedger, url: str, kind: str,
                   source: str, scope: str) -> None:
    """Append one entry (already under ``_lock``)."""
    _ensure_loaded(state)
    state.ledger.append({"url": normalize_url(url), "kind": kind,
                         "source": source or "", "ts": time.time(),
                         "scope": scope})
    state.total += 1
    _save_locked(state)


# ── public API ──────────────────────────────────────────────────────

def record_url_failure(url: object, kind: str, source: str = "",
                       home: object = None) -> None:
    """Remember that *url* failed to download as *kind*. Never raises."""
    try:
        u = normalize_url(url)
        if not u or not kind:
            return
        with _lock:
            _record_locked(_ledger_for(home), u, str(kind),
                           source or "", "download")
    except Exception:  # noqa: BLE001 — the memory never breaks a play
        pass


def record_search_failure(source: str, kind: str, url: object = "",
                          home: object = None) -> None:
    """Remember that *source*'s search fetch failed as *kind*.

    The fetched URL rides along for diagnosis; the lookup is by
    source name. Never raises.
    """
    try:
        if not source or not kind:
            return
        with _lock:
            _record_locked(_ledger_for(home), str(url or ""),
                           str(kind), str(source), "search")
    except Exception:  # noqa: BLE001
        pass


def is_url_dead(url: object, within_s: float = DEFAULT_URL_TTL_S,
                home: object = None) -> bool:
    """True when *url* recorded a download failure within ``within_s``."""
    return dead_kind_for_url(url, within_s=within_s,
                             home=home) is not None


def dead_kind_for_url(url: object,
                      within_s: float = DEFAULT_URL_TTL_S,
                      home: object = None) -> str | None:
    """The recorded download-failure kind for *url*, or None.

    The newest record inside the window wins — with the transient
    rule (see ``TRANSIENT_KINDS``): a single transient failure
    condemns only for ``TRANSIENT_URL_TTL_S``; it takes a repeat
    transient failure of the same URL inside the window to earn
    the full condemnation.  A persistent kind condemns for the
    whole window on first failure, exactly as before.  Never raises.
    """
    try:
        key = normalize_url(url)
        if not key:
            return None
        now = time.time()
        cutoff = now - float(within_s)
        with _lock:
            state = _ledger_for(home)
            _ensure_loaded(state)
            mine = [e for e in reversed(state.ledger)
                    if e["scope"] == "download"
                    and e["url"] == key
                    and float(e["ts"]) >= cutoff]
        if not mine:
            return None
        newest = mine[0]
        kind = str(newest["kind"])
        if kind not in TRANSIENT_KINDS:
            return kind
        # Transient: dead while the short TTL holds, or once the
        # URL has failed transiently twice inside the window.
        if float(newest["ts"]) >= now - TRANSIENT_URL_TTL_S:
            return kind
        transient = [e for e in mine
                     if str(e["kind"]) in TRANSIENT_KINDS]
        if len(transient) >= TRANSIENT_REPEAT_COUNT:
            return kind
        return None
    except Exception:  # noqa: BLE001
        return None


def last_search_failure(source: str,
                        within_s: float = SEARCH_FAILURE_TTL_S,
                        home: object = None) -> str | None:
    """The newest search-failure kind for *source* in the window.

    ``None`` when the source's search never failed (or not recently)
    — a clean search returning [] is NOT a failure. Never raises.
    """
    try:
        name = (source or "").strip()
        if not name:
            return None
        cutoff = time.time() - float(within_s)
        with _lock:
            state = _ledger_for(home)
            _ensure_loaded(state)
            for entry in reversed(state.ledger):
                if entry["scope"] != "search":
                    continue
                if entry["source"] == name \
                        and float(entry["ts"]) >= cutoff:
                    return str(entry["kind"])
        return None
    except Exception:  # noqa: BLE001
        return None


def forget_url_failure(url: object, home: object = None) -> None:
    """Exonerate *url*: drop its download-scope failure records.

    A landed download is newer evidence than any recorded failure
    of the same URL, so the memory must not keep condemning it
    (wave 32: without this, a transient failure whose short TTL
    had expired still counted toward the repeat-transient
    escalation after an intervening success, and a record written
    against a resolved URL / by another caller while a download
    was in flight outlived the success that disproved it).
    Search-scope records and other URLs are untouched. Never
    raises — the memory never breaks a play.
    """
    try:
        key = normalize_url(url)
        if not key:
            return
        with _lock:
            state = _ledger_for(home)
            _ensure_loaded(state)
            kept = [e for e in state.ledger
                    if not (e["scope"] == "download"
                            and e["url"] == key)]
            if len(kept) == len(state.ledger):
                return
            state.ledger[:] = kept
            _save_locked(state)
    except Exception:  # noqa: BLE001 — exoneration never breaks us
        pass


def clear_failures(home: object = None) -> None:
    """Empty one home's memory and its store file (tests, mostly).

    With no *home*, clears the NM_HOME-resolved default home —
    other homes' ledgers are untouched."""
    try:
        with _lock:
            state = _ledger_for(home)
            state.ledger.clear()
            state.total = 0
            state.loaded = True
            state.store.clear()
    except Exception:  # noqa: BLE001 — the clear itself stands
        pass
