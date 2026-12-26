"""Wave 18: per-route live-edit streaming.

Fake routes for every capability row: edit routes (TG bot,
userbot, WhatsApp, Discord), draft (TG bot DM opt-in), and
buffer-only routes (web/CLI/SMS/unknown/MTProto-bot-unwired).
Proves coalescing, monotonic text, flood backoff, buttons only
on the final, exactly-one fallback, cancel/error terminals.
"""
from __future__ import annotations

import pytest

from nomorals.social.chat.live_edit import (
    ROUTE_CAPABILITIES,
    LiveEditMode,
    LiveEditQueue,
    LiveEditRateLimited,
    LiveEditSession,
    LiveEditTransport,
    adapter_transport,
    capability_for,
    open_live_edit,
)

BUTTONS = [[("Open", "open:1")]]


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def advance(self, seconds):
        self.now += seconds


class FakeRoute:
    """Records every wire verb; scriptable failures."""

    def __init__(self, *, edit_ok=True, send_ok=True, draft_ok=True,
                 edit_rate_limits=0, final_edit_ok=None):
        self.sends = []    # (text, buttons)
        self.edits = []    # (message_id, text, buttons)
        self.drafts = []
        self.edit_ok = edit_ok
        self.send_ok = send_ok
        self.draft_ok = draft_ok
        self.edit_rate_limits = edit_rate_limits
        self.final_edit_ok = final_edit_ok
        self._n = 0

    def send(self, text, buttons):
        self.sends.append((text, buttons))
        if not self.send_ok:
            return None
        self._n += 1
        return f"m{self._n}"

    def edit(self, message_id, text, buttons):
        self.edits.append((message_id, text, buttons))
        if self.edit_rate_limits:
            self.edit_rate_limits -= 1
            raise LiveEditRateLimited(2.0)
        if buttons is not None and self.final_edit_ok is not None:
            return self.final_edit_ok
        return self.edit_ok

    def draft(self, text):
        self.drafts.append(text)
        return self.draft_ok

    def transport(self, with_draft=True):
        return LiveEditTransport(
            send=self.send, edit=self.edit,
            draft=self.draft if with_draft else None)


def session(route_name, fake, clock, **kw):
    return LiveEditSession(fake.transport(), capability_for(route_name),
                           clock=clock, sleeper=clock.sleep, **kw)


# ── capability matrix ─────────────────────────────────────────

def test_matrix_covers_every_route_with_evidence_labels():
    for name in ("telegram-bot", "telegram-personal", "telegram",
                 "telegram-mtproto-bot", "whatsapp", "discord",
                 "web", "local", "sms", "webhook"):
        cap = ROUTE_CAPABILITIES[name]
        assert cap.evidence, name
        assert cap.own_only, name
        assert cap.fallback, name
    assert capability_for("telegram-userbot").route == "telegram"
    assert capability_for("cli").route == "local"
    # Userbot CAN edit own messages (docs + verb), buttons are
    # action lines, never assumed markup.
    ub = capability_for("telegram")
    assert ub.mode is LiveEditMode.EDIT
    assert ub.buttons_final == "action_lines"
    # MTProto bot: documented but not wired -> no assumed edit.
    mb = capability_for("telegram-mtproto-bot")
    assert mb.mode is LiveEditMode.NEW_MESSAGE
    assert "not-wired-in-code" in mb.evidence
    assert capability_for("whatsapp").edit_window_s == 900.0
    assert capability_for("telegram-bot").draft_private_only
    unknown = capability_for("carrier-pigeon")
    assert unknown.mode is LiveEditMode.NEW_MESSAGE
    assert "unverified-live" in unknown.evidence


# ── edit routes ───────────────────────────────────────────────

@pytest.mark.parametrize("route", ["telegram-bot", "telegram",
                                   "whatsapp", "discord"])
def test_edit_route_placeholder_coalesce_final_buttons(route):
    clock, fake = Clock(), FakeRoute()
    s = session(route, fake, clock)
    assert s.start()
    assert fake.sends == [("…", [])]  # placeholder, no buttons
    s.update("Hel")
    s.update("Hello")       # inside 1s interval: coalesced
    s.update("Hello world")
    assert fake.edits == []  # nothing spent yet
    clock.advance(1.0)
    assert s.flush()
    # Only the latest text was edited in, buttonless tick.
    assert fake.edits == [("m1", "Hello world", None)]
    clock.advance(1.0)
    result = s.finish("Hello world, complete.", buttons=BUTTONS)
    assert result.ok and not result.fallback_used
    assert result.mode_used == "edit"
    assert fake.edits[-1] == ("m1", "Hello world, complete.", BUTTONS)
    assert len(fake.sends) == 1  # no duplicate final
    assert result.updates_coalesced >= 1
    # Terminal is idempotent: no second final, ever.
    again = s.finish("other", buttons=BUTTONS)
    assert again is result and len(fake.edits) == 2


def test_monotonic_text_never_goes_backwards():
    clock, fake = Clock(), FakeRoute()
    s = session("telegram-bot", fake, clock)
    s.start()
    assert s.append("Hello")
    assert not s.update("Hel")          # shorter: dropped
    assert not s.update("Goodbye now")  # revision: dropped
    assert s.append(" there")
    clock.advance(2)
    result = s.finish()  # accepted text is the final
    assert result.ok
    assert fake.edits[-1][1] == "Hello there"
    assert result.updates_dropped_nonmonotonic == 2


def test_interim_rate_limit_backs_off_and_keeps_pending():
    clock, fake = Clock(), FakeRoute(edit_rate_limits=1)
    s = session("telegram", fake, clock)
    s.start()
    s.update("partial")
    clock.advance(1.0)
    assert not s.flush()          # flood wait: not a failure
    assert len(fake.edits) == 1
    clock.advance(1.0)
    assert not s.flush()          # still inside retry_after=2
    clock.advance(1.0)
    assert s.flush()              # pending text lands after backoff
    assert fake.edits[-1][1] == "partial"
    result = s.finish("partial done", buttons=BUTTONS)
    assert result.ok and not result.fallback_used


def test_final_rate_limit_waits_then_lands_no_fallback():
    clock, fake = Clock(), FakeRoute()
    s = session("discord", fake, clock)
    s.start()
    fake.edit_rate_limits = 2     # final edit flood-waits twice
    clock.advance(1.0)
    result = s.finish("complete", buttons=BUTTONS)
    assert result.ok and not result.fallback_used
    assert clock.slept == [2.0, 2.0]
    assert len(fake.sends) == 1   # placeholder only


def test_edit_failure_falls_back_exactly_once():
    clock, fake = Clock(), FakeRoute(final_edit_ok=False)
    s = session("whatsapp", fake, clock)
    s.start()
    s.update("partial")
    clock.advance(1)
    s.flush()
    result = s.finish("the complete answer", buttons=BUTTONS)
    assert result.ok and result.fallback_used
    # Placeholder + exactly one fallback carrying complete+buttons.
    assert fake.sends == [("…", []),
                          ("the complete answer", BUTTONS)]
    s.finish("again")
    assert len(fake.sends) == 2


def test_interim_edit_refusal_buffers_then_one_fallback():
    clock, fake = Clock(), FakeRoute(edit_ok=False)
    s = session("telegram-bot", fake, clock)
    s.start()
    s.update("a")
    clock.advance(1)
    assert not s.flush()          # refused: edit path dead
    s.update("ab")
    clock.advance(5)
    assert not s.flush()          # no hammering a dead edit
    result = s.finish("abc complete", buttons=BUTTONS)
    assert result.ok and result.fallback_used
    assert fake.sends[-1] == ("abc complete", BUTTONS)
    assert len(fake.sends) == 2


def test_whatsapp_window_expiry_skips_doomed_edit():
    clock, fake = Clock(), FakeRoute()
    s = session("whatsapp", fake, clock)
    s.start()
    s.update("slow answer")
    clock.advance(901)            # past the 15-minute window
    result = s.finish("slow complete", buttons=BUTTONS)
    assert result.ok and result.fallback_used
    assert fake.edits == []       # never attempted the expired edit
    assert fake.sends[-1] == ("slow complete", BUTTONS)


def test_placeholder_refused_final_send_is_the_answer():
    clock, fake = Clock(), FakeRoute()
    fake.send_ok = False
    s = session("telegram-bot", fake, clock)
    assert not s.start()
    s.update("partial")
    fake.send_ok = True
    result = s.finish("complete", buttons=BUTTONS)
    assert result.ok and result.fallback_used
    assert fake.sends[-1] == ("complete", BUTTONS)


def test_fallback_failure_reported_not_retried():
    clock, fake = Clock(), FakeRoute(final_edit_ok=False)
    s = session("discord", fake, clock)
    s.start()
    fake.send_ok = False
    result = s.finish("complete", buttons=BUTTONS)
    assert not result.ok and result.error
    assert len(fake.sends) == 2   # placeholder + one fallback try


# ── draft route ───────────────────────────────────────────────

def test_draft_dm_streams_then_final_is_one_send():
    clock, fake = Clock(), FakeRoute()
    s = session("telegram-bot", fake, clock, prefer_draft=True,
                chat_kind="dm")
    assert s.start()
    assert fake.drafts == ["…"] and fake.sends == []
    s.update("par")
    clock.advance(1)
    s.update("partial")
    clock.advance(1)
    s.flush()
    result = s.finish("complete", buttons=BUTTONS)
    assert result.ok and result.mode_used == "draft"
    assert not result.fallback_used
    assert fake.sends == [("complete", BUTTONS)]  # exactly one
    assert fake.edits == []


def test_draft_never_in_group_falls_to_edit():
    clock, fake = Clock(), FakeRoute()
    s = session("telegram-bot", fake, clock, prefer_draft=True,
                chat_kind="group")
    assert s.mode is LiveEditMode.EDIT
    s.start()
    assert fake.drafts == [] and len(fake.sends) == 1
    assert s.finish("done").ok


def test_draft_refused_at_start_uses_edit_placeholder():
    clock, fake = Clock(), FakeRoute(draft_ok=False)
    s = session("telegram-bot", fake, clock, prefer_draft=True)
    assert s.start()
    assert s.mode is LiveEditMode.EDIT
    assert fake.sends == [("…", [])]
    assert s.finish("done", buttons=BUTTONS).ok
    assert len(fake.sends) == 1


# ── buffer-only routes ────────────────────────────────────────

@pytest.mark.parametrize("route", ["web", "local", "sms",
                                   "telegram-mtproto-bot", "nope"])
def test_buffer_routes_send_only_the_complete_final(route):
    clock, fake = Clock(), FakeRoute()
    s = session(route, fake, clock)
    assert s.start()
    s.update("par")
    s.update("partial")
    assert fake.sends == [] and fake.edits == [] and fake.drafts == []
    result = s.finish("complete answer", buttons=BUTTONS)
    assert result.ok and not result.fallback_used
    assert fake.sends == [("complete answer", BUTTONS)]


# ── cancel / error terminals ──────────────────────────────────

def test_cancel_and_error_land_a_final_state_once():
    clock, fake = Clock(), FakeRoute()
    s = session("telegram", fake, clock)
    s.start()
    s.update("working on it")
    result = s.cancel()
    assert result.ok and result.state == "cancelled"
    assert fake.edits[-1][1].endswith("— cancelled")
    assert s.finish("too late") is result

    clock2, fake2 = Clock(), FakeRoute()
    s2 = session("whatsapp", fake2, clock2)
    s2.start()
    result2 = s2.error("it broke: reason")
    assert result2.ok and result2.state == "error"
    assert fake2.edits[-1][1] == "it broke: reason"
    assert len(fake2.sends) == 1


# ── queue final protection ────────────────────────────────────

def test_queue_final_never_superseded_by_tick():
    landed = []
    queue = LiveEditQueue(
        lambda c, m, item: landed.append((item.text, item.final))
        or True, min_interval_s=0.0)
    try:
        queue.submit("1", "2", "tick")
        queue.submit("1", "2", "FINAL", buttons=BUTTONS, final=True)
        queue.submit("1", "2", "stale tick")  # ignored
        assert queue.flush(timeout=5)
        assert landed[-1] == ("FINAL", True)
        assert "stale tick" not in [t for t, _ in landed]
    finally:
        queue.stop()


def test_queue_final_same_text_with_buttons_not_skipped():
    landed = []
    queue = LiveEditQueue(
        lambda c, m, item: landed.append((item.text, item.buttons))
        or True, min_interval_s=0.0)
    try:
        queue.submit("1", "2", "same")
        assert queue.flush(timeout=5)
        queue.submit("1", "2", "same", buttons=BUTTONS, final=True)
        assert queue.flush(timeout=5)
        assert landed == [("same", None), ("same", BUTTONS)]
    finally:
        queue.stop()


# ── adapter transport binding ─────────────────────────────────

class FakeAdapter:
    name = "telegram-bot"

    def __init__(self):
        self.sent, self.edited, self.queued = [], [], []

    def send(self, chat, text, buttons=None, origin_command=None):
        self.sent.append((text, buttons))
        return type("R", (), {"ok": True, "message_id": "42"})()

    def queue_live_edit(self, chat, message_id, text, **kw):
        self.queued.append((message_id, text, kw.get("buttons")))
        return True

    def edit_message(self, chat, message_id, text, buttons=None,
                     parse_mode="", origin_command=""):
        self.edited.append((message_id, text, buttons))
        return {"ok": True, "message_id": message_id}


def test_open_live_edit_binds_adapter_seams():
    adapter = FakeAdapter()
    chat = type("C", (), {"platform": "telegram-bot",
                          "chat_id": "7", "kind": "dm"})()
    s = open_live_edit(adapter, chat)
    s.update("partial")
    result = s.finish("complete", buttons=BUTTONS)
    assert result.ok and result.message_id == "42"
    # Interim tick rode the queue (buttonless); final was the
    # synchronous edit_message with buttons.
    assert adapter.edited == [("42", "complete", BUTTONS)]
    assert all(b is None for _, _, b in adapter.queued)


def test_adapter_transport_whatsapp_revoke_resend_id_accepted():
    class WA(FakeAdapter):
        name = "whatsapp"

        def edit_message(self, chat, message_id, text, buttons=None,
                         parse_mode="", origin_command=""):
            return {"ok": True, "message_id": "99",
                    "via": "revoke_resend"}

    transport = adapter_transport(WA(), object())
    # Final edit (buttons present) returns the NEW id; the session
    # must accept it, not send a duplicate fallback.
    assert transport.edit("42", "final", BUTTONS) == "99"


def test_matrix_covers_platform_catalogue_and_limits():
    """Sibling hunt: every route the gateway can build and every
    platform_limits row has a capability row — no surface falls
    through to the unknown-route contract by accident."""
    from nomorals.social.chat.gateway import PLATFORM_CATALOGUE
    from nomorals.social.chat.platform_limits import all_limits

    for route in PLATFORM_CATALOGUE:
        assert route in ROUTE_CAPABILITIES, route
    for route in all_limits():
        assert route in ROUTE_CAPABILITIES, route
    for alias, route in (("tgbot", "telegram-bot"), ("tg", "telegram"),
                         ("wa", "whatsapp"), ("twilio", "sms"),
                         ("webapp", "web"), ("console", "local")):
        assert capability_for(alias).route == route


def test_base_adapter_edit_verbs_are_honest_noops():
    """Departments bind emitters to edit_progress unguarded; a
    no-edit surface must degrade to silence, not AttributeError."""
    from nomorals.social.chat.local import LocalAdapter
    from nomorals.social.chat.web import WebAdapter

    for adapter in (LocalAdapter(), WebAdapter()):
        assert adapter.edit_progress(adapter.chat if hasattr(
            adapter, "chat") else None, "1", "tick") is None
        assert adapter.queue_live_edit(None, "1", "tick") is False
