"""The self-ticking live page + the 1s text tick (tick-speed lane).

Part 1: the working message's text tick runs at LIVE_TICK_S (1s) —
the finest the edit gate allows — with a 429 backoff in the queue
(see test_live_edit_queue.py), and the ticker starts when the
working message posts, milestone or not, so a slow command that
reports no milestones still shows its seconds moving.

Part 2: the self-ticking page — a tiny page the working message
links to whose clock counts ON THE PHONE (client-side JavaScript,
millisecond display) with no server round-trip per tick. The page
reads its initial state from the link fragment and polls its state
JSON every 5s for milestones and the outcome. Served by the API
server's public HTML paths (no bearer token — the token IS the
capability), the link minted only when a public base is configured.
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from nomorals.social.chat import live_tick
from nomorals.social.chat.base import ChatKind, SendResult
from nomorals.social.chat.progress import LIVE_TICK_S, ProgressReporter
from nomorals.social.chat.progress_throttle import ProgressThrottler

# ── the page's store ──────────────────────────────────────────────


def test_tokens_are_random_and_url_safe() -> None:
    seen = {live_tick.mint_token() for _ in range(20)}
    assert len(seen) == 20
    for token in seen:
        assert live_tick.valid_token(token) is True
        assert all(c.isalnum() or c in "-_" for c in token)
    assert live_tick.valid_token("") is False
    assert live_tick.valid_token("short") is False
    assert live_tick.valid_token("../etc/passwd") is False
    assert live_tick.valid_token("tok/en") is False
    assert live_tick.valid_token("tok en") is False


def test_state_round_trip(tmp_path: Path) -> None:
    home = str(tmp_path)
    token = live_tick.mint_token()
    assert live_tick.read_state(home, token) is None
    started = int(time.time() * 1000)
    assert live_tick.write_state(home, token, {
        "title": "help", "started_at_ms": started,
        "milestone": "", "done": False, "ok": True, "final": ""})
    state = live_tick.read_state(home, token)
    assert state is not None
    assert state["title"] == "help"
    assert state["started_at_ms"] == started
    assert state["done"] is False
    # An update merges: the milestone lands, the title survives.
    assert live_tick.write_state(home, token, {
        "title": "help", "started_at_ms": started,
        "milestone": "reading docs", "done": False, "ok": True,
        "final": ""})
    assert live_tick.read_state(home, token)["milestone"] \
        == "reading docs"


def test_state_expires_and_corrupt_is_none(tmp_path: Path) -> None:
    # Expiry is about staleness of updates: read_state drops a
    # state whose last update is older than the TTL, however
    # recent its start was (write_state stamps updated_at_ms).
    home = str(tmp_path)
    token = live_tick.mint_token()
    assert live_tick.write_state(home, token, {
        "title": "help", "started_at_ms": int(time.time() * 1000),
        "milestone": "", "done": False, "ok": True, "final": ""})
    assert live_tick.read_state(home, token) is not None
    stale = Path(home) / "data" / "live-tick" / f"{token}.json"
    payload = json.loads(stale.read_text(encoding="utf-8"))
    payload["updated_at_ms"] = int(time.time() * 1000) - 2 * 3600 * 1000
    stale.write_text(json.dumps(payload), encoding="utf-8")
    assert live_tick.read_state(home, token) is None
    # Corrupt JSON reads as gone, never raises.
    stale.write_text("{not json", encoding="utf-8")
    assert live_tick.read_state(home, token) is None
    # A finished turn stays readable past its start (the outcome
    # outlives the run) as long as its last update is fresh.
    assert live_tick.write_state(home, token, {
        "title": "help",
        "started_at_ms": int(time.time() * 1000) - 2 * 3600 * 1000,
        "milestone": "", "done": True, "ok": True, "final": "done"})
    assert live_tick.read_state(home, token)["done"] is True
    # The pruner (on write) deletes files older than the TTL.
    old_token = live_tick.mint_token()
    assert live_tick.write_state(home, old_token, {
        "title": "help", "started_at_ms": int(time.time() * 1000),
        "milestone": "", "done": False, "ok": True, "final": ""})
    old_path = Path(home) / "data" / "live-tick" / f"{old_token}.json"
    old_mtime = time.time() - 2 * 3600
    os.utime(old_path, (old_mtime, old_mtime))
    assert live_tick.write_state(home, live_tick.mint_token(), {
        "title": "help", "started_at_ms": int(time.time() * 1000),
        "milestone": "", "done": False, "ok": True, "final": ""})
    assert not old_path.exists()
    # A traversal token never touches the filesystem.
    assert live_tick.read_state(home, "../escape") is None
    assert live_tick.write_state(home, "../escape", {}) is False


def test_page_url_carries_first_paint_state() -> None:
    token = live_tick.mint_token()
    started = 1796300000000
    url = live_tick.page_url(
        "https://example.invalid/", token, title="help",
        started_at_ms=started, milestone="reading docs")
    assert url.startswith(
        f"https://example.invalid/live/tick/{token}#s=")
    assert "//live" not in url
    fragment = url.split("#s=", 1)[1]
    padded = fragment + "=" * (-len(fragment) % 4)
    first_paint = json.loads(
        base64.urlsafe_b64decode(padded).decode("utf-8"))
    assert first_paint["t"] == "help"
    assert first_paint["s"] == started
    assert first_paint["m"] == "reading docs"
    # No base, no link — never a dead loopback URL.
    assert live_tick.page_url("", token, title="help",
                             started_at_ms=started) == ""
    assert live_tick.page_url("   ", token, title="help",
                              started_at_ms=started) == ""


def test_render_page_ticks_locally() -> None:
    html = live_tick.render_page()
    # The clock ticks on the phone: requestAnimationFrame, a
    # millisecond display, no per-tick network call.
    assert "requestAnimationFrame" in html
    # Millisecond display: the clock formats MM:SS.mmm (the
    # page's own pad() formats the fractional part to 3 digits).
    assert "pad(frac, 3)" in html
    assert "00:00.000" in html
    # Milestones refresh on a slow poll, not per tick.
    assert "setInterval" in html
    assert "/state" in html
    assert "5000" in html
    # The page renders state through textContent, never innerHTML —
    # a command title must not become markup.
    assert "textContent" in html
    assert "innerHTML" not in html
    # Self-contained: no external script, style, image or font.
    assert "src=\"http" not in html
    assert "href=\"http" not in html
    assert "@import" not in html
    assert "<link" not in html
    # The state endpoint is the only fetch, same-origin.
    assert html.count("fetch(") == 1


def test_state_json_is_public_only() -> None:
    public = live_tick.state_json({
        "title": "help", "started_at_ms": 1796300000000,
        "milestone": "reading", "done": True, "ok": True,
        "final": "done", "secret": "must not leak",
        "home": "/private/path"})
    assert set(public) == {"title", "started_at_ms", "milestone",
                           "done", "ok", "final", "server_now_ms"}
    assert "secret" not in public and "home" not in public
    assert isinstance(public["server_now_ms"], int)


def test_public_base_url_and_home_dir() -> None:
    settings = SimpleNamespace(
        api=SimpleNamespace(public_base_url="https://x.invalid/"),
        home="/tmp/home")
    assert live_tick.public_base_url(settings) \
        == "https://x.invalid"  # trailing slash stripped
    assert live_tick.home_dir(settings) == "/tmp/home"
    assert live_tick.public_base_url(None) == ""
    assert live_tick.public_base_url(SimpleNamespace()) == ""
    assert live_tick.home_dir(None) == ""


def test_api_settings_public_base_url_env_map() -> None:
    from nomorals.core.config import _ENV_MAP, APISettings

    assert APISettings().public_base_url == ""
    assert _ENV_MAP["NM_API_PUBLIC_BASE_URL"] \
        == "api.public_base_url"


# ── the text tick ─────────────────────────────────────────────────


def test_live_tick_s_is_one_second() -> None:
    """The cadence is one number, 1s — the finest the edit gate
    allows (Telegram ~1 edit/s per message)."""
    assert LIVE_TICK_S == 1.0


def test_reporter_starts_without_a_milestone() -> None:
    """A titled reporter with no steps still ticks: the header's
    elapsed readout IS the live tick — a slow command that
    reports no milestones must not sit at a static working
    message."""
    renders: list = []

    def emit(text: str) -> None:
        renders.append((text, time.monotonic()))

    reporter = ProgressReporter(
        emit, title="help", tick_s=0.05,
        throttler=ProgressThrottler(min_interval_s=0.01))
    try:
        reporter.start()
        deadline = time.monotonic() + 0.6
        while len(renders) < 3 and time.monotonic() < deadline:
            time.sleep(0.05)
        # The first tick renders the header, and the ticker keeps
        # going with no milestone ever reported.
        assert len(renders) >= 3, renders
        assert all("help" in text for text, _ in renders)
        assert renders[-1][1] - renders[0][1] >= 0.1
    finally:
        reporter.stop()
        reporter.finish("")


def test_reporter_live_url_rides_running_render() -> None:
    """While the command runs, the render carries the live-view
    link; the terminal line drops it — a finished command has
    nothing left to watch."""
    renders: list = []

    def emit(text: str) -> None:
        renders.append(text)

    url = "https://example.invalid/live/tick/abc#s=e30"
    reporter = ProgressReporter(
        emit, title="help", tick_s=0.0, live_url=url,
        throttler=ProgressThrottler(min_interval_s=0.0))
    try:
        reporter.start()
        assert renders, "the start render must post at once"
        assert f"live view: {url}" in renders[-1], renders[-1]
        reporter.milestone("reading docs")
        assert f"live view: {url}" in renders[-1], renders[-1]
        reporter.finish("done")
        assert "live view:" not in renders[-1], renders[-1]
        assert "✓" in renders[-1]
    finally:
        reporter.stop()


def test_reporter_without_live_url_has_no_link() -> None:
    renders: list = []
    reporter = ProgressReporter(
        lambda text: renders.append(text), title="help", tick_s=0.0,
        throttler=ProgressThrottler(min_interval_s=0.0))
    try:
        reporter.start()
        assert renders and "live view:" not in renders[-1]
    finally:
        reporter.stop()
        reporter.finish("")


# ── the funnel wiring ─────────────────────────────────────────────


class _FakeAdapter:
    def __init__(self) -> None:
        self.edits: list = []

    def edit_message(self, chat, message_id, text, buttons=None,
                     parse_mode=""):
        self.edits.append((message_id, text))
        return {"ok": True}

    def queue_live_edit(self, chat, message_id, text, buttons=None,
                        parse_mode=None):
        self.edits.append((message_id, text))
        return True


class _FakeGateway:
    def __init__(self, adapter, platform="telegram-bot"):
        self.adapters = {platform: adapter}
        self.sent: list = []

    def send(self, platform, chat, text, **kw):
        self.sent.append(text)
        return SendResult(ok=True, platform=platform,
                          message_id="777")


def _live_runtime(adapter, tmp_path: Path,
                  public_base_url: str | None):
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.storage.db import Database

    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(
        db=db,
        settings=SimpleNamespace(workspace_dir=".",
                                 typing_in_groups=False))
    settings = SimpleNamespace(
        partner=SimpleNamespace(typing_in_groups=False),
        home=str(tmp_path))
    if public_base_url is not None:
        settings.api = SimpleNamespace(
            public_base_url=public_base_url)
    rt.settings = settings
    rt._typing_enabled = lambda chat: False
    rt._owner_chats = {"telegram-bot:1"}
    rt.gateway = _FakeGateway(adapter)
    rt._command_progress_delay_s = 0.0
    return rt


def _message():
    chat = SimpleNamespace(key="telegram-bot:1",
                           platform="telegram-bot",
                           kind=ChatKind.DM)
    return SimpleNamespace(chat=chat, message_id="1", meta={})


def _wait_for_post(state, adapter, timeout: float = 5.0) -> bool:
    # Wait for the whole _post to finish, not just the message
    # send: message_id is set before the live-tick mint and the
    # reporter creation, and the reporter object is set before
    # start() renders — so wait until an edit has actually
    # landed, or the test races the timer thread.
    deadline = time.monotonic() + timeout
    while (state.get("reporter") is None or not adapter.edits) \
            and time.monotonic() < deadline:
        time.sleep(0.05)
    return state.get("message_id") is not None \
        and state.get("reporter") is not None \
        and bool(adapter.edits)


def test_funnel_mints_live_tick_and_updates_it(tmp_path: Path) -> None:
    """With a public base configured, the funnel mints a live-tick
    page for the turn, the reporter links it while running, the
    milestone lands in the state file, and finishing marks it done."""
    adapter = _FakeAdapter()
    rt = _live_runtime(adapter, tmp_path,
                       "https://example.invalid")
    try:
        state = rt._begin_command_progress(
            _message(), "telegram-bot:1",
            SimpleNamespace(kind="help", tail=""))
        assert state is not None
        assert _wait_for_post(state, adapter)
        token = state.get("live_tick_token")
        assert token, "the funnel must mint a token"
        assert live_tick.valid_token(token)
        stored = live_tick.read_state(str(tmp_path), token)
        assert stored is not None
        assert stored["title"] == "help"
        assert stored["done"] is False
        # The running render carries the live-view link.
        assert any("live view: https://example.invalid/live/tick/"
                   in text for _, text in adapter.edits), adapter.edits
        # A milestone lands in the state file (the page's 5s poll
        # picks it up).
        rt._note_command_progress("telegram-bot:1", "reading docs")
        stored = live_tick.read_state(str(tmp_path), token)
        assert stored is not None
        assert stored["milestone"] == "reading docs"
        # Finishing marks the page done and drops the link from
        # the terminal render.
        rt._finish_command_progress("telegram-bot:1", ok=True,
                                    summary="done")
        stored = live_tick.read_state(str(tmp_path), token)
        assert stored is not None
        assert stored["done"] is True
        assert stored["ok"] is True
        assert stored["final"] == "done"
        assert adapter.edits
        assert "live view:" not in adapter.edits[-1][1]
    finally:
        rt._take_command_progress("telegram-bot:1")


def test_funnel_without_public_base_mints_nothing(
        tmp_path: Path) -> None:
    """No public base: no token, no state file — the text tick is
    the whole story, never a dead loopback link."""
    adapter = _FakeAdapter()
    rt = _live_runtime(adapter, tmp_path, None)
    try:
        state = rt._begin_command_progress(
            _message(), "telegram-bot:1",
            SimpleNamespace(kind="help", tail=""))
        assert state is not None
        assert _wait_for_post(state, adapter)
        assert not state.get("live_tick_token")
        assert not (tmp_path / "data" / "live-tick").exists()
        assert adapter.edits
        assert all("live view:" not in text
                   for _, text in adapter.edits)
    finally:
        rt._take_command_progress("telegram-bot:1")


# ── the server route (real HTTP on loopback) ───────────────────────


class _LiveServer:
    """Real ThreadingHTTPServer on loopback; http.client for full
    header control (the test_api_surface.py harness shape)."""

    def __init__(self, api) -> None:
        from http.server import ThreadingHTTPServer

        from nomorals.api.server import _make_handler

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                         _make_handler(api))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def get(self, path: str):
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=10)
        conn.request("GET", path, headers={})
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        return resp.status, dict(resp.getheaders()), body


def _live_tick_server(tmp_path: Path):
    from nomorals.api.server import APIServer
    from nomorals.storage.db import Database
    from nomorals.tools.registry import ToolRegistry

    settings = SimpleNamespace(
        api=SimpleNamespace(token="", max_body_mb=0),
        home=str(tmp_path),
        backup_dir=str(tmp_path),
        workspace_dir=str(tmp_path))
    context = SimpleNamespace(
        db=Database(":memory:"), settings=settings,
        tools=ToolRegistry(), bus=None, memory=None)
    return _LiveServer(APIServer(context, token=""))


def test_live_tick_route_serves_page_and_state(tmp_path: Path) -> None:
    """GET /live/tick/<token> serves the page (no auth — the
    token IS the capability) and /state serves the poll JSON;
    unknown tokens 404 identically; the page's CSP allows its
    inline script (the global script-src 'none' would silence
    it)."""
    token = live_tick.mint_token()
    assert live_tick.write_state(str(tmp_path), token, {
        "title": "help",
        "started_at_ms": int(time.time() * 1000),
        "milestone": "reading docs", "done": False, "ok": True,
        "final": ""})
    server = _live_tick_server(tmp_path)
    try:
        status, headers, body = server.get(f"/live/tick/{token}")
        assert status == 200, (status, body[:200])
        assert headers["Content-Type"].startswith("text/html")
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Frame-Options"] == "DENY"
        assert "script-src 'unsafe-inline'" in \
            headers["Content-Security-Policy"]
        assert "connect-src 'self'" in \
            headers["Content-Security-Policy"]
        text = body.decode("utf-8")
        assert "requestAnimationFrame" in text
        assert 'id="clock"' in text

        status, headers, body = server.get(
            f"/live/tick/{token}/state")
        assert status == 200, (status, body[:200])
        assert headers["Content-Type"].startswith(
            "application/json")
        payload = json.loads(body.decode("utf-8"))
        assert payload["title"] == "help"
        assert payload["milestone"] == "reading docs"
        assert payload["done"] is False
        assert isinstance(payload["server_now_ms"], int)

        # Unknown tokens 404 identically, page and state alike —
        # no oracle for guessing tokens.
        unknown = live_tick.mint_token()
        status, _, _ = server.get(f"/live/tick/{token}")
        assert status == 200
        status, _, _ = server.get(f"/live/tick/{unknown}")
        assert status == 404, status
        status, _, _ = server.get(f"/live/tick/{unknown}/state")
        assert status == 404, status
        # A traversal never reaches the store: the server refuses
        # the path itself (400), before routing.
        status, _, _ = server.get("/live/tick/../escape")
        assert status == 400, status
    finally:
        server.close()


def test_live_tick_route_done_state(tmp_path: Path) -> None:
    """A finished turn's state JSON carries the outcome the page
    stops its clock on."""
    token = live_tick.mint_token()
    assert live_tick.write_state(str(tmp_path), token, {
        "title": "help",
        "started_at_ms": int(time.time() * 1000),
        "milestone": "", "done": True, "ok": True,
        "final": "done"})
    server = _live_tick_server(tmp_path)
    try:
        status, _, body = server.get(f"/live/tick/{token}/state")
        assert status == 200
        payload = json.loads(body.decode("utf-8"))
        assert payload["done"] is True
        assert payload["final"] == "done"
    finally:
        server.close()
