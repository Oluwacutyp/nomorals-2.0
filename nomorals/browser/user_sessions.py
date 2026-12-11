"""User-initiated browser sessions — the owner starts the browser.

Takeover used to exist only while the agent was already driving a
tab: a wall escalation or a live ``/browser run``. This module is
the reverse half: the owner starts a browser session themselves
(``/browser start <url>``), drives it through the takeover live
view, and hands it to Devon — or takes it back — at will.

Session model (one record per session, JSON on disk, no cap —
sessions are cheap records; the user's standing rule is no
limitations, any limit must be user-configurable with unlimited
as the default, and there is no limit here to configure):

- ``started_by``: ``"owner"`` (``/browser start``) or ``"agent"``
  (a run job the owner later adopted — reserved, not used yet).
- ``control``: who holds the tab right now — ``"owner"`` (the
  owner is driving through the takeover page), ``"agent"`` (Devon
  is driving it as a ``/browser run`` job), or ``"idle"`` (the tab
  is open, nobody is driving it — it waits, it never dies on its
  own).
- ``status``: ``"live"`` or ``"closed"``. Closing is explicit
  (``/browser close`` or the tab dying); an idle session is never
  reaped by a timer.
- ``proxy``: the proxy this session browses through — ``""`` is
  direct; otherwise a pool proxy id (resolved against the
  system's active proxy pool) or a raw proxy URL. Per-session,
  switchable mid-session (``/browser proxy``) — never a
  constant/sticky binding. Many sessions may share one proxy, or
  each have their own; there is no cap on sessions.
- ``browser``: the engine driving the tab — ``"chromium"``
  (Devon launches Playwright Chromium herself) today;
  ``"octo"`` / ``"gologin"`` / ``"multilogin"`` name external
  anti-detect apps (see :mod:`nomorals.browser.engines`). The
  choice is per-session and switchable; an engine whose app is
  not running on this box is refused honestly, never faked.

Control handoff is explicit and visible: every transition is
audited (``sessions-audit.jsonl``) with who asked for it, and the
takeover page shows the current holder in its session bar. The
store never touches a live tab itself — the runtime owns tabs,
grants and run jobs; this store is the record of who holds what.

Stdlib only; no imports from agents/ or tools/ (browser/ is L4).
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

CONTROL_OWNER = "owner"
CONTROL_AGENT = "agent"
CONTROL_IDLE = "idle"
CONTROLS = (CONTROL_OWNER, CONTROL_AGENT, CONTROL_IDLE)

STATUS_LIVE = "live"
STATUS_CLOSED = "closed"


def _session_id() -> str:
    return "user-" + uuid.uuid4().hex[:12]


def _display_name(url: str) -> str:
    """A short human name for a session from its URL."""
    try:
        host = urlparse(url or "").netloc or ""
    except Exception:  # noqa: BLE001 - display name never raises
        host = ""
    host = (host or "").strip()
    if not host:
        return "blank tab"
    if host.startswith("www."):
        host = host[4:]
    return host


@dataclass
class UserSession:
    """One user-started browser session."""

    session_id: str
    name: str
    url: str
    started_by: str = "owner"
    control: str = CONTROL_OWNER
    status: str = STATUS_LIVE
    created_at: float = 0.0
    updated_at: float = 0.0
    tab_id: str = ""
    grant_token_hash_prefix: str = ""
    pending_goal: str = ""
    note: str = ""
    #: Proxy this session browses through: "" = direct; otherwise
    #: a pool proxy id or a raw proxy URL. Per-session, switchable.
    proxy: str = ""
    #: Display label for the proxy (masked endpoint, never auth).
    proxy_label: str = ""
    #: Engine driving the tab (see browser/engines.py).
    browser: str = "chromium"
    #: Vendor profile id for an external engine (Octo UUID,
    #: AdsPower user_id, Dolphin numeric id, ...). "" for
    #: chromium. Current value only — never a binding: the
    #: owner may switch engine/profile at any time.
    profile_id: str = ""
    #: CDP HTTP base of the live browser for this session
    #: (``http://127.0.0.1:<port>``) — recorded when the profile
    #: starts, so Devon can re-attach to the SAME vendor browser
    #: on hand-over without re-starting the profile. "" for a
    #: tab whose CDP endpoint is unknown.
    cdp_http_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "UserSession":
        data = {k: v for k, v in (raw or {}).items()
                if k in cls.__dataclass_fields__}
        data.setdefault("session_id", _session_id())
        data.setdefault("name", "blank tab")
        data.setdefault("url", "")
        return cls(**data)  # type: ignore[arg-type]


class UserSessionStore:
    """Durable record of user-initiated browser sessions.

    ``data_dir`` holds ``sessions.json`` (the live record) and
    ``sessions-audit.jsonl`` (every control transition). Thread-safe;
    writes are atomic (tmp file + replace) so a crash never leaves
    a torn record. There is no cap on the number of sessions.
    """

    def __init__(self, data_dir: str | Path, *,
                 clock: Any = None) -> None:
        self._dir = Path(data_dir).expanduser()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path = self._dir / "sessions.json"
        self._audit_path = self._dir / "sessions-audit.jsonl"
        self._last_used_path = self._dir / "last-used.json"
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._sessions: dict[str, UserSession] = {}
        self._load()

    # -- persistence ------------------------------------------------------
    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for key, value in raw.items():
            try:
                rec = UserSession.from_dict(value)
                self._sessions[rec.session_id] = rec
            except Exception:  # noqa: BLE001 - one bad row never sinks
                _log.debug("user session row skipped: %r", key,
                           exc_info=True)

    def _save(self) -> None:
        payload = {sid: rec.to_dict()
                   for sid, rec in self._sessions.items()}
        tmp = self._path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                           encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            _log.debug("user session save failed", exc_info=True)

    def _audit(self, event: str, rec: UserSession, *,
               extra: dict[str, Any] | None = None) -> None:
        entry: dict[str, Any] = {
            "ts": self._clock(), "event": event,
            "session_id": rec.session_id, "name": rec.name,
            "control": rec.control, "status": rec.status,
            "url": rec.url,
        }
        if extra:
            entry.update(extra)
        try:
            with self._audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
        except OSError:
            _log.debug("user session audit write failed", exc_info=True)

    # -- lifecycle ----------------------------------------------------------
    def start(self, *, url: str, name: str = "",
              tab_id: str = "", started_by: str = "owner",
              note: str = "", proxy: str = "",
              proxy_label: str = "", browser: str = "chromium",
              profile_id: str = "") -> UserSession:
        """Open a record for a newly started session.

        The caller owns the live tab — this only records it. The
        name defaults to the URL's host and is made unique among
        live sessions (``example.test``, ``example.test-2``, ...).
        """
        now = self._clock()
        base = (name or "").strip() or _display_name(url)
        with self._lock:
            taken = {rec.name for rec in self._sessions.values()
                     if rec.status == STATUS_LIVE}
            candidate = base
            n = 2
            while candidate in taken:
                candidate = f"{base}-{n}"
                n += 1
            rec = UserSession(
                session_id=_session_id(), name=candidate,
                url=(url or "").strip(), started_by=started_by,
                control=CONTROL_OWNER, status=STATUS_LIVE,
                created_at=now, updated_at=now,
                tab_id=(tab_id or "").strip(),
                note=(note or "").strip(),
                proxy=(proxy or "").strip(),
                proxy_label=(proxy_label or "").strip(),
                browser=(browser or "chromium").strip() or "chromium",
                profile_id=(profile_id or "").strip())
            self._sessions[rec.session_id] = rec
            self._save()
            self._audit("started", rec, extra={"by": started_by})
            return rec

    # -- last-used suggestion (never a binding) -----------------------
    # The last browser/proxy the owner picked, kept only as the
    # DEFAULT the next "/browser start" offers when no browser /
    # proxy is named. Nothing treats it as fixed: any explicit
    # choice overrides it, and a switch never consults it.
    def last_used(self) -> dict[str, str]:
        """``{"browser", "proxy", "proxy_label"}`` — "" when none."""
        try:
            raw = json.loads(
                self._last_used_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"browser": "", "proxy": "", "proxy_label": ""}
        if not isinstance(raw, dict):
            return {"browser": "", "proxy": "", "proxy_label": ""}
        return {
            "browser": str(raw.get("browser") or ""),
            "proxy": str(raw.get("proxy") or ""),
            "proxy_label": str(raw.get("proxy_label") or ""),
        }

    def record_last_used(self, *, browser: str = "",
                         proxy: str = "",
                         proxy_label: str = "") -> None:
        """Remember a pick as the next start's suggestion.

        Under the store lock: several agents can spawn browsers
        concurrently, and the tmp file is shared — two writers
        would interleave into one corrupt file.
        """
        with self._lock:
            try:
                tmp = self._last_used_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps({
                    "browser": (browser or "").strip(),
                    "proxy": (proxy or "").strip(),
                    "proxy_label": (proxy_label or "").strip(),
                }, sort_keys=True), encoding="utf-8")
                tmp.replace(self._last_used_path)
            except OSError:
                _log.debug("last-used save failed", exc_info=True)

    def get(self, session_id: str) -> UserSession | None:
        with self._lock:
            return self._sessions.get((session_id or "").strip())

    def find(self, ref: str) -> UserSession | None:
        """Resolve a ref: exact id, exact name, then URL substring.

        Matches live sessions first; a closed session only matches
        by exact id/name, so a stale name never shadows a live one.
        """
        want = (ref or "").strip()
        if not want:
            return None
        with self._lock:
            recs = list(self._sessions.values())
        live = [r for r in recs if r.status == STATUS_LIVE]
        for rec in live:
            if rec.session_id == want or rec.name == want:
                return rec
        for rec in live:
            if rec.tab_id and rec.tab_id == want:
                return rec
        low = want.lower()
        for rec in live:
            if rec.url and low in rec.url.lower():
                return rec
        for rec in recs:
            if rec.session_id == want or rec.name == want:
                return rec
        return None

    def list_live(self) -> list[UserSession]:
        with self._lock:
            return [r for r in self._sessions.values()
                    if r.status == STATUS_LIVE]

    def list_all(self) -> list[UserSession]:
        with self._lock:
            return sorted(self._sessions.values(),
                          key=lambda r: r.created_at)

    # -- control ------------------------------------------------------------
    def set_control(self, session_id: str, control: str, *,
                    by: str = "owner", note: str = "") -> UserSession | None:
        """Move control of a live session. Returns None when unknown
        or closed; raises ValueError on an unknown control value."""
        if control not in CONTROLS:
            raise ValueError(f"unknown control {control!r}")
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None or rec.status != STATUS_LIVE:
                return None
            old = rec.control
            rec.control = control
            rec.updated_at = self._clock()
            if note:
                rec.note = note.strip()
            self._save()
            self._audit("control", rec,
                        extra={"from": old, "to": control, "by": by})
            return rec

    def note_handover(self, session_id: str, goal: str) -> UserSession | None:
        """Record the goal the owner handed the tab to Devon with.

        The goal rides with the session until Devon picks it up;
        ``set_control(..., CONTROL_AGENT)`` clears it.
        """
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None or rec.status != STATUS_LIVE:
                return None
            rec.pending_goal = (goal or "").strip()
            rec.updated_at = self._clock()
            self._save()
            self._audit("handover_noted", rec,
                        extra={"goal": rec.pending_goal})
            return rec

    def set_tab(self, session_id: str, tab_id: str) -> UserSession | None:
        """Point a session record at its (possibly relaunched) tab."""
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None:
                return None
            rec.tab_id = (tab_id or "").strip()
            rec.updated_at = self._clock()
            self._save()
            return rec

    def set_cdp(self, session_id: str,
                cdp_http_url: str) -> UserSession | None:
        """Record the live browser's CDP endpoint for a session.

        Used for external engines (and Devon's browser): the
        endpoint lets Devon re-attach to the SAME running browser
        on hand-over instead of re-starting its profile."""
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None:
                return None
            rec.cdp_http_url = (cdp_http_url or "").strip()
            rec.updated_at = self._clock()
            self._save()
            return rec

    def set_proxy(self, session_id: str, proxy: str, *,
                  proxy_label: str = "", by: str = "owner") -> UserSession | None:
        """Record a proxy switch for a live session.

        The record only — the caller relaunches the tab through
        the new proxy. ``proxy`` is the pool id or raw URL ("" =
        direct); ``proxy_label`` is the masked endpoint for
        display, never auth.
        """
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None or rec.status != STATUS_LIVE:
                return None
            old = rec.proxy
            rec.proxy = (proxy or "").strip()
            rec.proxy_label = (proxy_label or "").strip()
            rec.updated_at = self._clock()
            self._save()
            self._audit("proxy", rec,
                        extra={"from": old, "to": rec.proxy, "by": by})
            return rec

    def set_browser(self, session_id: str, browser: str, *,
                    by: str = "owner",
                    profile_id: str | None = None) -> UserSession | None:
        """Record an engine switch for a live session (record
        only — the caller relaunches the tab on the new engine).
        ``profile_id=None`` keeps the old profile; pass "" to
        clear it (chromium has no profile)."""
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None or rec.status != STATUS_LIVE:
                return None
            old = rec.browser
            rec.browser = (browser or "chromium").strip() or "chromium"
            if profile_id is not None:
                rec.profile_id = (profile_id or "").strip()
            rec.updated_at = self._clock()
            self._save()
            self._audit("browser", rec,
                        extra={"from": old, "to": rec.browser, "by": by,
                               "profile": rec.profile_id})
            return rec

    def set_grant(self, session_id: str,
                  token_hash_prefix: str) -> UserSession | None:
        """Remember which grant (by token-hash prefix — never the
        token) currently drives this session's live view."""
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None:
                return None
            rec.grant_token_hash_prefix = (token_hash_prefix or "")[:8]
            rec.updated_at = self._clock()
            self._save()
            return rec

    def close(self, session_id: str, *,
              by: str = "owner") -> UserSession | None:
        """Mark a session closed. The record is kept (audit trail);
        the live tab itself is closed by the caller."""
        with self._lock:
            rec = self._sessions.get((session_id or "").strip())
            if rec is None or rec.status != STATUS_LIVE:
                return None
            rec.status = STATUS_CLOSED
            rec.control = CONTROL_IDLE
            rec.updated_at = self._clock()
            self._save()
            self._audit("closed", rec, extra={"by": by})
            return rec

    # -- display --------------------------------------------------------------
    def describe(self) -> str:
        """Human list of live sessions for chat replies."""
        live = self.list_live()
        if not live:
            return "no user browser sessions right now."
        lines = [f"your browser sessions ({len(live)}):"]
        for rec in live:
            holder = {"owner": "👤 you are driving",
                      "agent": "🤖 Devon is driving",
                      "idle": "💤 idle — nobody driving"}[rec.control]
            goal = f" — goal: {rec.pending_goal}" if rec.pending_goal else ""
            via = rec.proxy_label or ("direct" if not rec.proxy else rec.proxy)
            profile = (f" profile {rec.profile_id}"
                       if rec.profile_id else "")
            # Devon's browser reads as hers, never as the user's.
            whose = ("🤖 Devon's browser" if (rec.browser or "")
                     == "devon" else "your browser")
            lines.append(f"  {rec.name} — {rec.url or '(blank tab)'} "
                         f"({holder}; {whose}: {rec.browser}{profile} "
                         f"via {via}){goal}")
        return "\n".join(lines)
