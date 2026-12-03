"""Live-tick page: the working message's timer, bundled with the
message so it ticks itself.

The owner's rule (2026-12-03): the live tick should be live and
direct — milliseconds if possible. A Telegram message cannot do
that: every tick is a Bot API round-trip and Telegram gates edits
to ~1/s per message, so the message tick's floor is 1s (see
:mod:`nomorals.social.chat.progress` ``LIVE_TICK_S``). The page is
the other half of that order: a tiny page the working message
links to, whose clock counts live ON THE PHONE — client-side
JavaScript, millisecond display, no server round-trip per tick.

How it works, end to end:

* The control funnel mints a random token when a working message
  posts (only when a public base URL is configured — without one
  there is no link and the text tick is the whole story) and
  writes the turn's state to a JSON file under
  ``<home>/data/live-tick/<token>.json`` (the publicface store
  precedent: disk is the bridge between the bot process and the
  API server process).
* The working message carries the link
  ``{base}/live/tick/<token>#s=<state>`` — the fragment holds
  the first-paint state (title, started-at, milestone), so the
  page paints instantly with no network at all.
* The page ticks locally with ``requestAnimationFrame`` and
  polls ``/live/tick/<token>/state`` every 5s for the latest
  milestone, the done flag, and the server clock (which corrects
  phone/server clock skew). When the command finishes the funnel
  marks the state done and the page stops the clock on the final
  elapsed + outcome. State files older than an hour are pruned on
  write; an unknown token answers 404, identically, like the
  ``/p/`` pages — no oracle for guessing tokens.
* The page is pure inline HTML/CSS/JS — no external resources,
  nothing to wait on — and renders all state through
  ``textContent`` only, never ``innerHTML``, so a command title
  can never inject markup.

Nothing here is a secret: a state file holds a command title, a
start timestamp, a milestone line and an outcome. The token is
the capability (16 random characters); the content is
member-facing by design, like the site pages.
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import string
import time
from pathlib import Path
from typing import Any

__all__ = [
    "LIVE_TICK_TTL_S",
    "STATE_POLL_S",
    "home_dir",
    "mint_token",
    "page_url",
    "public_base_url",
    "read_state",
    "render_page",
    "state_json",
    "valid_token",
    "write_state",
]

#: A live-tick state file lives this long; older files are pruned
#: on write and read as missing. An hour covers any command; the
#: page stops ticking the moment the state says done, so the TTL
#: only bounds abandoned views.
LIVE_TICK_TTL_S = 3600

#: How often the page polls the state endpoint for milestones,
#: the done flag, and the server clock (skew correction). The
#: clock itself never waits on this — it ticks locally between
#: polls, so a slow poll only delays a milestone line, never the
#: readout.
STATE_POLL_S = 5

_TOKEN_ALPHABET = string.ascii_letters + string.digits
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,32}$")


def mint_token() -> str:
    """A random per-turn token: the capability in the page URL."""
    return "".join(secrets.choice(_TOKEN_ALPHABET) for _ in range(16))


def valid_token(token: str) -> bool:
    """True iff the token is shaped like one we mint (a malformed
    token is a 404, never a filesystem lookup)."""
    return bool(token) and _TOKEN_RE.match(str(token)) is not None


def home_dir(settings: Any) -> str:
    """The data home, resolved the way the API server's ``/p/``
    precedent does (``settings.home`` else ``settings.home_path``,
    else empty — callers treat empty as "no live-tick state")."""
    if settings is None:
        return ""
    home = getattr(settings, "home", "") or ""
    home = home or str(getattr(settings, "home_path", "") or "")
    return home


def state_dir(home: str) -> Path:
    """Where live-tick state files live."""
    return Path(home) / "data" / "live-tick"


def public_base_url(settings: Any) -> str:
    """The public prefix for live-tick links: the API server's
    configured public base (``api.public_base_url``, env
    ``NM_API_PUBLIC_BASE_URL``) else empty. Empty means the
    working message carries no link — the text tick is the
    fallback, never a dead loopback link."""
    base = ""
    if settings is not None:
        api = getattr(settings, "api", None)
        base = str(getattr(api, "public_base_url", "") or "").strip()
    if not base:
        base = os.environ.get("NM_API_PUBLIC_BASE_URL", "").strip()
    return base.rstrip("/")


def page_url(base_url: str, token: str, *, title: str,
             started_at_ms: int, milestone: str = "") -> str:
    """The link the working message carries: the page path plus
    the first-paint state in the fragment (title, started-at,
    milestone), base64url JSON — the page paints from it with no
    network at all, then corrects itself from the state poll."""
    state = {
        "t": str(title or ""),
        "s": int(started_at_ms),
        "m": str(milestone or ""),
    }
    if not str(base_url or "").strip():
        # No base, no link — never a dead loopback URL. The
        # caller (the funnel) only mints a link when a public
        # base is configured; this guard makes the invariant hold
        # at the lowest layer too.
        return ""
    raw = json.dumps(state, separators=(",", ":")).encode("utf-8")
    frag = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"{base_url.rstrip('/')}/live/tick/{token}#s={frag}"


def write_state(home: str, token: str, state: dict[str, Any]) -> bool:
    """Atomically write one turn's state file (tmp + replace, so
    a concurrent read never sees a half-written file). Prunes
    state files older than the TTL. Best-effort: False on any
    failure, never raises — the live view is never worth breaking
    a command over."""
    if not home or not valid_token(token):
        return False
    try:
        directory = state_dir(home)
        directory.mkdir(parents=True, exist_ok=True)
        payload = dict(state)
        payload["token"] = token
        payload["updated_at_ms"] = int(time.time() * 1000)
        tmp = directory / f".{token}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(directory / f"{token}.json")
        _prune(directory)
        return True
    except Exception:  # noqa: BLE001 - best-effort only
        return False


def _prune(directory: Path) -> None:
    """Delete state files older than the TTL. Best-effort."""
    try:
        cutoff = time.time() - LIVE_TICK_TTL_S
        for path in directory.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:  # noqa: BLE001 - one bad file stops nothing
                continue
    except Exception:  # noqa: BLE001 - best-effort only
        return


def read_state(home: str, token: str) -> dict[str, Any] | None:
    """One turn's state, or None when the token is unknown,
    expired, or unreadable — the server answers all three
    identically (404, no oracle)."""
    if not home or not valid_token(token):
        return None
    try:
        path = state_dir(home) / f"{token}.json"
        raw = path.read_text(encoding="utf-8")
        state = json.loads(raw)
        if not isinstance(state, dict):
            return None
        updated = int(state.get("updated_at_ms") or 0)
        if updated and (time.time() * 1000 - updated) > \
                LIVE_TICK_TTL_S * 1000:
            return None
        return state
    except Exception:  # noqa: BLE001 - unknown == missing
        return None


def state_json(state: dict[str, Any]) -> dict[str, Any]:
    """The poll payload: the state's public fields plus the
    server clock, so the page can correct phone/server skew."""
    return {
        "title": str(state.get("title") or ""),
        "started_at_ms": int(state.get("started_at_ms") or 0),
        "milestone": str(state.get("milestone") or ""),
        "done": bool(state.get("done", False)),
        "ok": bool(state.get("ok", True)),
        "final": str(state.get("final") or ""),
        "server_now_ms": int(time.time() * 1000),
    }


def render_page() -> str:
    """The live-tick page: pure inline HTML/CSS/JS, no external
    resources. The clock ticks with requestAnimationFrame from
    the fragment's started-at; a 5s poll refreshes the milestone,
    the done flag, and the clock skew. All state renders through
    textContent — never innerHTML — so a command title can never
    inject markup."""
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Devon — live</title>
<style>
body { margin: 0; background: #0b0f14; color: #e6edf3;
  font-family: -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 560px; margin: 0 auto; padding: 48px 20px; }
#status { font-size: 13px; letter-spacing: .12em; text-transform: uppercase;
  color: #8b949e; }
#status.done { color: #3fb950; }
#status.failed { color: #f85149; }
#clock { font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-size: 64px; line-height: 1.1; margin: 12px 0 4px;
  font-variant-numeric: tabular-nums; }
#title { font-size: 20px; font-weight: 600; }
#step { font-size: 15px; color: #8b949e; margin-top: 10px;
  min-height: 22px; }
#final { font-size: 15px; margin-top: 14px; }
#note { font-size: 13px; color: #6e7681; margin-top: 28px; }
</style>
</head>
<body>
<main>
<div id="status">working</div>
<div id="clock">00:00.000</div>
<div id="title"></div>
<div id="step"></div>
<div id="final"></div>
<div id="note">Live from your Devon — this clock counts on your phone, not on the server.</div>
</main>
<script>
(function () {
  var statusEl = document.getElementById("status");
  var clockEl = document.getElementById("clock");
  var titleEl = document.getElementById("title");
  var stepEl = document.getElementById("step");
  var finalEl = document.getElementById("final");
  var parts = window.location.pathname.split("/");
  var token = parts[parts.length - 1] || "";
  var startedAt = 0, skewMs = 0, done = false, raf = 0;
  function fmt(ms) {
    if (ms < 0) ms = 0;
    var total = Math.floor(ms / 1000), frac = Math.floor(ms % 1000);
    var s = total % 60, m = Math.floor(total / 60) % 60,
        h = Math.floor(total / 3600);
    function pad(n, w) { n = String(n); while (n.length < w) n = "0" + n; return n; }
    var base = pad(m, 2) + ":" + pad(s, 2) + "." + pad(frac, 3);
    return h > 0 ? h + ":" + base : base;
  }
  function paint() {
    if (done) return;
    clockEl.textContent = fmt(Date.now() + skewMs - startedAt);
    raf = requestAnimationFrame(paint);
  }
  function applyState(st) {
    if (!st) return;
    if (st.title) titleEl.textContent = st.title;
    if (st.started_at_ms) startedAt = st.started_at_ms;
    if (typeof st.milestone === "string") stepEl.textContent = st.milestone;
    if (st.server_now_ms) skewMs = st.server_now_ms - Date.now();
    if (st.done) {
      done = true;
      cancelAnimationFrame(raf);
      clockEl.textContent = fmt(Date.now() + skewMs - startedAt);
      statusEl.textContent = st.ok ? "done" : "failed";
      statusEl.className = st.ok ? "done" : "failed";
      if (st.final) finalEl.textContent = st.final;
      stepEl.textContent = "";
    }
  }
  function firstPaint() {
    var m = window.location.hash.match(/#s=([A-Za-z0-9_-]+)/);
    if (!m) return;
    try {
      var s = m[1].replace(/-/g, "+").replace(/_/g, "/");
      while (s.length % 4) s += "=";
      var raw = atob(s);
      var st = JSON.parse(raw);
      applyState({ title: st.t || "", started_at_ms: st.s || 0,
                   milestone: st.m || "" });
    } catch (e) { /* fragment is a hint, never a failure */ }
  }
  function poll() {
    if (done) return;
    fetch(window.location.pathname + "/state", { cache: "no-store" }).then(function (r) {
      if (r.status === 404) {
        done = true;
        cancelAnimationFrame(raf);
        statusEl.textContent = "ended";
        stepEl.textContent = "This live view has ended.";
        return null;
      }
      return r.json();
    }).then(function (st) { if (st) applyState(st); })
    .catch(function () { /* next poll retries; the clock never stops */ });
  }
  firstPaint();
  if (!startedAt) startedAt = Date.now();
  paint();
  poll();
  setInterval(poll, 5000);
})();
</script>
</body>
</html>
"""
