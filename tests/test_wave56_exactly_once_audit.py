"""Wave 56 builder D: exactly-once claim-delivery audit (fake legs only).

Simulated proof over every route that can carry a claim/notification:

* Telegram personal bot, public bot, userbot, group;
* WhatsApp self/DM and group;
* Discord and web (present in the surface preference + route table);
* the route-router layer underneath (tg bot/userbot, WA bridges,
  Discord, web routes) with its mandatory dedupe key.

Contract audited (docs/EXACTLY_ONCE_AUDIT.md): one claim event is
delivered exactly once TOTAL across surfaces, processes, retries and
concurrent claim election; distinct events (different person / event /
time) are never dropped; failover happens once and only on actual
failure; own/system notifications are never answered as conversation;
no phone numbers ride into a group; no userbot bulk-DM fallback —
unstarted members queue in the Start-bot pending queue instead.

The six bugs this audit found (D1–D6, §10) were root-fixed by
builder F in the same wave; their failing shapes are now plain
regression tests and must pass (see docs/EXACTLY_ONCE_AUDIT.md §4).
"""
from __future__ import annotations

import multiprocessing as mp
import re
import threading
from types import SimpleNamespace

import pytest

from nomorals.community.economy_jobs import deliver_pending_sparks, run_economy_claim_tick_once
from nomorals.social.chat.base import ChatAdapter, ChatKind, ChatMessage, ChatRef, SendResult
from nomorals.social.chat.gateway import ChatGateway
from nomorals.social.chat.group_surface import GroupStore, GroupSurface
from nomorals.social.chat.notification_ledger import (
    NotificationLedger,
    canonical_event_key,
    is_bot_surface,
    is_group_chat_id,
    is_own_account_surface,
    is_own_system_notification,
    redact_phones,
)
from nomorals.social.chat.notification_ledger import (
    deliver_pending_sparks as ledger_deliver_pending,
)
from nomorals.social.chat.route_router import (
    DuplicateDeliveryError,
    RouteRequest,
    RouteRouter,
    SendOutcome,
)

NOW = 1_800_000_000.0  # fixed clock: every claim below is deterministic
PHONE_RE = re.compile(r"\d{7,}")

# Every personal-delivery surface, in DEFAULT_SURFACE_PREFERENCE order
# (telegram-personal > telegram-bot > whatsapp > discord > telegram
# userbot > ... > web), with a DM chat key for the same person.
PERSON = "ada"
DM_SURFACES = [
    ("telegram-personal", "telegram-personal:111"),
    ("telegram-bot", "telegram-bot:111"),
    ("whatsapp", "whatsapp:2348011111111@s.whatsapp.net"),
    ("discord", "discord:111"),
    ("telegram", "telegram:111"),          # userbot (own account)
    ("web", "web:111"),
]
TG_GROUP = ("telegram-bot", "telegram-bot:-100999")
WA_GROUP = ("whatsapp", "whatsapp:120363000000000000@g.us")


class Legs:
    """Fake send legs: record every attempted delivery, scriptable."""

    def __init__(self, *, fail=(), unknown=(), raise_on=()):
        self.calls: list[str] = []
        self.fail = set(fail)
        self.unknown = set(unknown)
        self.raise_on = set(raise_on)

    def fn(self, name):
        def _send():
            self.calls.append(name)
            if name in self.raise_on:
                raise ConnectionError(f"{name} transport down")
            if name in self.unknown:
                return SimpleNamespace(
                    ok=False, message_id="", error="timeout",
                    delivery_unknown=True)
            if name in self.fail:
                return SimpleNamespace(
                    ok=False, message_id="", error="surface down")
            return SimpleNamespace(
                ok=True, message_id=f"m-{name}", error="")
        return _send

    def candidates(self, surfaces):
        return [(surface, chat, self.fn(surface))
                for surface, chat in surfaces]


def _deliver(ledger, legs, surfaces, *, person=PERSON,
             event="id:claim-2026-12-24:ada", now=NOW, **kw):
    return ledger.deliver_once(
        person=person, event_key=event, notification_class="sparks",
        surfaces=legs.candidates(surfaces), now=now, **kw)


# ── 1. one event, every surface at once: exactly one copy total ────

def test_all_surfaces_plus_tg_group_one_copy_total():
    """The 2026-12-23 shape, widened to every route: personal +
    public + userbot + WhatsApp + Discord + web + TG group are all
    offered the same claim event; exactly one DM lands (preferred
    surface), the group never gets the personal copy."""
    ledger, legs = NotificationLedger(None), Legs()
    result = _deliver(ledger, legs, DM_SURFACES + [TG_GROUP])
    assert result.delivered and result.surface == "telegram-personal"
    assert legs.calls == ["telegram-personal"]
    skipped = [a for a in result.attempts if a["state"] == "skipped"]
    assert any("group" in a["error"] for a in skipped)
    assert sum("already-delivered" in a["error"]
               for a in skipped) == len(DM_SURFACES) - 1


@pytest.mark.parametrize("winner", [s for s, _ in DM_SURFACES])
def test_replay_on_every_other_surface_suppressed(winner, tmp_path):
    """Whichever surface wins first, a later pass offering the same
    event on every surface (fresh ledger instance = another process
    on the same file) sends nothing more."""
    path = str(tmp_path / "ledger.db")
    legs = Legs()
    first = _deliver(NotificationLedger(path), legs,
                     [(s, c) for s, c in DM_SURFACES if s == winner])
    assert first.delivered and legs.calls == [winner]
    for attempt in range(3):  # retries never resurrect a copy
        replay = _deliver(NotificationLedger(path), legs,
                          DM_SURFACES + [TG_GROUP],
                          now=NOW + 60 * (attempt + 1))
        assert not replay.delivered and replay.suppressed
    assert legs.calls == [winner]


def test_group_summary_once_and_never_blocks_personal_copy():
    """Bot + userbot + personal views of ONE TG group elect one
    aggregate summary; the summary scope neither blocks nor
    duplicates the person's own copy (and vice versa)."""
    ledger = NotificationLedger(None)
    claims = [ledger.claim_group_summary(
        group_key=f"{surface}:-100999", event_key="id:summary-1",
        surface=surface, now=NOW)
        for surface in ("telegram-bot", "telegram",
                        "telegram-personal")]
    assert [c.claimed for c in claims] == [True, False, False]
    ledger.mark_delivered(claims[0], now=NOW)
    legs = Legs()
    personal = _deliver(ledger, legs, DM_SURFACES,
                        event="id:summary-1")
    assert personal.delivered and legs.calls == ["telegram-personal"]
    again = ledger.claim_group_summary(
        group_key="telegram:-100999", event_key="id:summary-1",
        surface="telegram", now=NOW + 30)
    assert not again.claimed and again.reason == "already_delivered"


# ── 2. concurrent election: threads and real processes ─────────────

def test_concurrent_claim_election_threads_one_winner(tmp_path):
    """16 racing claimants (separate ledger instances, one file —
    the cross-process shape) elect exactly one sender."""
    path = str(tmp_path / "ledger.db")
    NotificationLedger(path).claim(  # create schema before the race
        person="warmup", event_key="id:warmup", now=NOW)
    barrier = threading.Barrier(16)
    results: list = []

    def race(i):
        surface, _chat = DM_SURFACES[i % len(DM_SURFACES)]
        barrier.wait(timeout=10)
        results.append(NotificationLedger(path).claim(
            person=PERSON, event_key="id:race-1", surface=surface,
            now=NOW))

    threads = [threading.Thread(target=race, args=(i,))
               for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    winners = [r for r in results if r.claimed]
    assert len(results) == 16 and len(winners) == 1
    assert all(r.reason == "in_flight"
               for r in results if not r.claimed)


def _process_claim(path, barrier, queue):
    ledger = NotificationLedger(path)
    barrier.wait(timeout=15)
    result = ledger.claim(person=PERSON, event_key="id:proc-race",
                          surface="telegram-bot", now=NOW)
    queue.put(result.claimed)


def test_concurrent_claim_election_processes_one_winner(tmp_path):
    """Real OS processes sharing the ledger file elect one sender —
    the personal-bot process and the userbot process cannot both
    deliver the same claim."""
    path = str(tmp_path / "ledger.db")
    NotificationLedger(path).claim(
        person="warmup", event_key="id:warmup", now=NOW)
    ctx = mp.get_context("fork")
    barrier, queue = ctx.Barrier(6), ctx.Queue()
    procs = [ctx.Process(target=_process_claim,
                         args=(path, barrier, queue))
             for _ in range(6)]
    for p in procs:
        p.start()
    verdicts = [queue.get(timeout=20) for _ in procs]
    for p in procs:
        p.join(timeout=20)
    assert verdicts.count(True) == 1 and verdicts.count(False) == 5


def test_concurrent_deliver_once_slow_winner_no_duplicate(tmp_path):
    """A slow in-flight send + a retry pass on another surface:
    the retry is told in_flight and sends nothing."""
    path = str(tmp_path / "ledger.db")
    started, release = threading.Event(), threading.Event()
    calls: list[str] = []

    def slow():
        calls.append("slow")
        started.set()
        release.wait(timeout=10)
        return SimpleNamespace(ok=True, message_id="m1", error="")

    outcome: dict = {}
    t = threading.Thread(target=lambda: outcome.__setitem__(
        "first", NotificationLedger(path).deliver_once(
            person=PERSON, event_key="id:slow-1",
            notification_class="sparks",
            surfaces=[("telegram-personal",
                       "telegram-personal:111", slow)], now=NOW)))
    t.start()
    assert started.wait(timeout=10)
    legs = Legs()
    retry = _deliver(NotificationLedger(path), legs, DM_SURFACES,
                     event="id:slow-1", now=NOW + 5)
    assert not retry.delivered and retry.suppressed
    assert legs.calls == []
    release.set()
    t.join(timeout=10)
    assert outcome["first"].delivered and calls == ["slow"]


# ── 3. distinct events are NOT dropped ──────────────────────────────

def test_distinct_person_event_and_time_all_deliver():
    ledger, legs = NotificationLedger(None), Legs()
    cases = [
        # same event, different person
        dict(person="ada", event="id:claim:daily:2026-12-24"),
        dict(person="bola", event="id:claim:daily:2026-12-24"),
        # same person, different event (identical rendered text)
        dict(person="ada", event="id:claim:daily:2026-12-25"),
        dict(person="ada", event="id:claim:mining:2026-12-24"),
        # same person+kind, later time bucket
        dict(person="ada", event="id:nudge:mining:bucket-2"),
    ]
    for case in cases:
        result = _deliver(ledger, legs, DM_SURFACES[:1], **case)
        assert result.delivered, case
    assert legs.calls == ["telegram-personal"] * len(cases)


def test_fingerprint_identity_distinct_content_and_window():
    """No event_id: identical content inside the window is one
    event; different content, a different person, or the same
    content after the window are distinct events and all deliver."""
    ledger, legs = NotificationLedger(None), Legs()
    key = canonical_event_key(
        notification_class="sparks", title="Sparks waiting",
        body="+50 sparks ready")
    other = canonical_event_key(
        notification_class="sparks", title="Sparks waiting",
        body="+80 sparks ready")
    assert key != other
    assert _deliver(ledger, legs, DM_SURFACES[:1],
                    event=key).delivered
    dup = _deliver(ledger, legs, DM_SURFACES, event=key, now=NOW + 60)
    assert dup.suppressed
    assert _deliver(ledger, legs, DM_SURFACES[:1], event=other,
                    now=NOW + 60).delivered          # different content
    assert _deliver(ledger, legs, DM_SURFACES[:1], event=key,
                    person="bola", now=NOW + 60).delivered  # person
    # same content after the 600s fingerprint window = a new event
    assert _deliver(ledger, legs, DM_SURFACES[:1], event=key,
                    now=NOW + 601).delivered
    assert legs.calls == ["telegram-personal"] * 4


def test_distinct_group_summaries_all_deliver():
    ledger = NotificationLedger(None)
    for group in ("telegram-bot:-1001", "telegram-bot:-1002",
                  "whatsapp:120363000000000001@g.us"):
        claim = ledger.claim_group_summary(
            group_key=group, event_key="id:summary-1",
            surface="telegram-bot", now=NOW)
        assert claim.claimed, group
        ledger.mark_delivered(claim, now=NOW)


# ── 4. failover: once, only on actual failure ───────────────────────

def test_preferred_failure_exactly_one_failover():
    ledger = NotificationLedger(None)
    legs = Legs(fail={"telegram-personal"})
    result = _deliver(ledger, legs, DM_SURFACES)
    assert result.delivered and result.surface == "telegram-bot"
    assert legs.calls == ["telegram-personal", "telegram-bot"]


def test_two_failures_no_third_surface_then_backoff_new_pass():
    ledger = NotificationLedger(None)
    legs = Legs(fail={"telegram-personal", "telegram-bot",
                      "whatsapp", "discord", "telegram", "web"})
    result = _deliver(ledger, legs, DM_SURFACES)
    assert not result.delivered
    # preferred + ONE failover; the other four never attempted
    assert legs.calls == ["telegram-personal", "telegram-bot"]
    # immediate retry pass: exhausted, still no third surface
    retry = _deliver(ledger, legs, DM_SURFACES, now=NOW + 30)
    assert not retry.delivered and len(legs.calls) == 2
    # after the exhausted backoff a fresh pass may deliver — once
    legs.fail.clear()
    later = _deliver(ledger, legs, DM_SURFACES, now=NOW + 61)
    assert later.delivered and legs.calls[-1] == "telegram-personal"
    replay = _deliver(ledger, legs, DM_SURFACES, now=NOW + 62)
    assert replay.suppressed and len(legs.calls) == 3


def test_skipped_group_does_not_consume_failover():
    """A group candidate ranked first is skipped, not a failure:
    the preferred DM may still fail and earn its one failover."""
    ledger = NotificationLedger(None)
    legs = Legs(fail={"telegram-personal"})
    surfaces = [("telegram-personal", "telegram-personal:-100999"),
                ("telegram-personal", "telegram-personal:111"),
                ("telegram-bot", "telegram-bot:111"),
                ("telegram", "telegram:111")]
    result = _deliver(ledger, legs, surfaces)
    assert result.delivered and result.surface == "telegram-bot"
    assert legs.calls == ["telegram-personal", "telegram-bot"]


def test_delivery_unknown_withholds_failover():
    """Timeout-after-possible-delivery is NOT an actual failure:
    no failover copy. Wave 81 breaker slice C supersedes the old
    lease-expiry takeover (a blind resend of a maybe-live send):
    the row parks in the named delivery_unknown state, escalates
    to the owner after the bounded wait, and only an explicit
    not-delivered resolution opens exactly one failover."""
    ledger = NotificationLedger(None)
    legs = Legs(unknown={"telegram-personal"})
    result = _deliver(ledger, legs, DM_SURFACES)
    assert not result.delivered and result.suppressed
    assert result.error == "delivery_unknown"
    assert result.state == "delivery_unknown"
    assert legs.calls == ["telegram-personal"]
    retry = _deliver(ledger, legs, DM_SURFACES, now=NOW + 30)
    assert retry.suppressed and legs.calls == ["telegram-personal"]
    # Lease expiry is not reconciliation: no takeover resend.
    legs.unknown.clear()
    takeover = _deliver(ledger, legs, DM_SURFACES, now=NOW + 121)
    assert not takeover.delivered and takeover.suppressed
    assert legs.calls == ["telegram-personal"]
    # Expiry escalates to the owner exactly once, still no resend.
    escalated = ledger.escalate_stale_delivery_unknown(now=NOW + 301)
    assert [e["state"] for e in escalated] == [
        "delivery_unknown_escalated"]
    assert ledger.escalate_stale_delivery_unknown(now=NOW + 302) == []
    # Owner confirms it never landed: one informed failover.
    assert ledger.resolve_delivery_unknown(
        PERSON, "id:claim-2026-12-24:ada", delivered=False,
        now=NOW + 303) == "failed"
    failover = _deliver(ledger, legs, DM_SURFACES, now=NOW + 304)
    assert failover.delivered and len(legs.calls) == 2
    replay = _deliver(ledger, legs, DM_SURFACES, now=NOW + 305)
    assert replay.suppressed and len(legs.calls) == 2


def test_exception_is_actual_failure_failover_once():
    ledger = NotificationLedger(None)
    legs = Legs(raise_on={"telegram-personal"},
                fail={"telegram-bot"})
    result = _deliver(ledger, legs, DM_SURFACES)
    assert not result.delivered
    assert legs.calls == ["telegram-personal", "telegram-bot"]


def test_failover_claim_race_elects_one(tmp_path):
    """After the preferred surface actually fails, racing failover
    claimants on other surfaces/processes elect exactly one."""
    path = str(tmp_path / "ledger.db")
    first = NotificationLedger(path).claim(
        person=PERSON, event_key="id:fo-race",
        surface="telegram-personal", now=NOW)
    NotificationLedger(path).mark_failed(
        first, error="down", now=NOW)
    barrier, results = threading.Barrier(8), []

    def race(i):
        surface, _ = DM_SURFACES[1 + i % (len(DM_SURFACES) - 1)]
        barrier.wait(timeout=10)
        results.append(NotificationLedger(path).claim(
            person=PERSON, event_key="id:fo-race", surface=surface,
            now=NOW + 1))

    threads = [threading.Thread(target=race, args=(i,))
               for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    winners = [r for r in results if r.claimed]
    assert len(winners) == 1 and winners[0].failover


# ── 5. route-router layer (routes under the surfaces) ───────────────

@pytest.mark.parametrize("platform", ["telegram", "whatsapp",
                                      "discord", "web"])
def test_route_router_same_dedupe_key_once_distinct_keys_deliver(
        platform, tmp_path):
    """One dedupe key = one send on that platform's routes (bot-api /
    mtproto / whatsmeow / baileys / discord-gateway / web-console);
    a distinct key is a distinct event and delivers."""
    router = RouteRouter(dedupe_db_path=str(tmp_path / "routes.db"))
    sent: list[str] = []

    def sender(route):
        sent.append(route.id)
        return SendOutcome(ok=True, message_id=f"m-{route.id}")

    req = RouteRequest(platform=platform)
    first = router.send(req, sender, dedupe_key="claim:ada:1")
    again = router.send(req, sender, dedupe_key="claim:ada:1")
    other = router.send(req, sender, dedupe_key="claim:ada:2")
    assert first.ok and not first.deduped
    assert again.ok and again.deduped
    assert other.ok and not other.deduped
    assert len(sent) == 2


def test_route_router_failover_only_on_actual_failure(tmp_path):
    """Retryable failure fails over to the next route; a definitive
    refusal and delivery-unknown never fail over, and an uncertain
    key refuses a second send until reconciled."""
    router = RouteRouter(dedupe_db_path=str(tmp_path / "routes.db"))
    tried: list[str] = []

    def flaky(route):
        tried.append(route.id)
        if len(tried) == 1:
            return SendOutcome(ok=False, error="5xx", retryable=True)
        return SendOutcome(ok=True, message_id="m2")

    result = router.send(RouteRequest(platform="telegram"), flaky,
                         dedupe_key="k-retryable")
    assert result.ok and len(tried) == 2

    tried.clear()

    def refused(route):
        tried.append(route.id)
        return SendOutcome(ok=False, error="chat not found",
                           retryable=False)

    result = router.send(RouteRequest(platform="telegram"), refused,
                         dedupe_key="k-refused")
    assert not result.ok and len(tried) == 1

    def unknown(route):
        tried.append(route.id)
        return SendOutcome(ok=False, error="timeout",
                           delivery_unknown=True)

    result = router.send(RouteRequest(platform="whatsapp"), unknown,
                         dedupe_key="k-unknown")
    assert result.uncertain and len(tried) == 2  # only the WA attempt
    with pytest.raises(DuplicateDeliveryError):
        router.send(RouteRequest(platform="whatsapp"), unknown,
                    dedupe_key="k-unknown")


# ── 6. own/system notifications are never conversation ──────────────

CARD = ("✨ Sparks waiting\n🌅 Ada — daily unclaimed: /daily\n"
        "⛏️ Ada — mining ready (+50): /mine")


@pytest.mark.parametrize("message", [
    # meta-stamped (any surface)
    {"text": "anything", "meta": {"system_notification": True}},
    {"text": "anything", "meta": {"origin": "economy_jobs"}},
    # rendered card shapes, unlabelled sender (userbot/WA echo)
    {"text": CARD, "meta": {}},
    {"text": CARD + "\n_𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁_",
     "meta": {"self_chat": True}},
    {"text": "🔔 **Daily claim**\n+50 sparks · balance 1,250",
     "meta": {"sender_is_bot": True}},
    {"text": "🚨 **Job failed**\nbackup exited 1",
     "meta": {"own_message": True}},
    # Devon replying to her own card (the echo loop itself)
    {"text": "say that again? i spaced",
     "meta": {"own_message": True, "quoted_text": CARD}},
    {"text": "brain's buffering, one sec",
     "meta": {"self_chat": True, "quoted_text": CARD}},
])
def test_own_system_notification_shapes(message):
    assert is_own_system_notification(
        {"sender_id": "999", **message})


@pytest.mark.parametrize("message", [
    {"text": "claimed 50 sparks, why so low?", "meta": {}},
    {"text": "did the morning pulse send?", "meta": {}},
    {"text": "/daily", "meta": {"self_chat": True}},
    # a human quoting the card with their own question
    {"text": "why do I have sparks ready?",
     "meta": {"quoted_text": CARD}},
    {"text": "hey, sparks waiting for you lol go claim", "meta": {}},
])
def test_human_words_stay_conversation(message):
    assert not is_own_system_notification(
        {"sender_id": "5", **message})


def test_ledger_fingerprint_recognises_unstamped_echo():
    ledger = NotificationLedger(None)
    claim = ledger.claim_outbound(
        scope="111", text=CARD, surface="telegram-personal", now=NOW)
    ledger.mark_delivered(claim, message_id="m1", now=NOW)
    # same content arriving later on another surface, no stamps
    assert is_own_system_notification(
        {"text": CARD, "sender_id": "111", "meta": {}}, ledger=ledger)


class _FakeAdapter(ChatAdapter):
    def __init__(self, name):
        super().__init__()
        self.name = name
        self.sent: list[tuple[str, str]] = []
        self._me_id = "999000"

    def run(self, handler):
        pass

    def send(self, chat, text, *, reply_to="", **kw):
        self.sent.append((chat.chat_id, text))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m-{len(self.sent)}")


def _gateway(names):
    adapters = {name: _FakeAdapter(name) for name in names}
    gateway = ChatGateway(adapters, durable_outbox=False,
                          owner_sender_ids={"111"})
    return gateway, adapters


def test_gateway_own_notification_never_reaches_brain_any_surface():
    names = ["telegram-personal", "telegram-bot", "telegram",
             "whatsapp", "discord", "web"]
    gateway, _adapters = _gateway(names)
    seen: list = []
    gateway._inbound = seen.append
    echoes = [
        # userbot copy reads as the owner account
        ("telegram", "111", CARD, {}),
        # WhatsApp self-chat echo
        ("whatsapp", "2348011111111@s.whatsapp.net", CARD,
         {"self_chat": True}),
        # public/personal bot copies
        ("telegram-bot", "999000", CARD, {"sender_is_bot": True}),
        ("telegram-personal", "999000", CARD,
         {"sender_is_bot": True}),
        # Discord bot + web system stamp
        ("discord", "999000", CARD, {"sender_is_bot": True}),
        ("web", "111", "anything",
         {"system_notification": True}),
    ]
    for platform, sender, text, meta in echoes:
        gateway._on_inbound(ChatMessage(
            chat=ChatRef(platform=platform, chat_id="111",
                         kind=ChatKind.DM),
            incoming=True, text=text, sender="Devon",
            sender_id=sender, meta=dict(meta)))
    assert seen == []
    assert gateway.stats["own_system_notifications_ignored"] == 6
    # a human on the same surfaces is still a turn
    gateway._on_inbound(ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="111",
                     kind=ChatKind.DM),
        incoming=True, text="claimed 50 sparks, why so low?",
        sender="Ada", sender_id="5", meta={}))
    assert len(seen) == 1


def test_gateway_outbound_double_send_and_quoted_resend_once():
    names = ["telegram-personal", "telegram-bot", "telegram",
             "whatsapp"]
    gateway, adapters = _gateway(names)
    text = "🔔 **Daily claim**\n+50 sparks · balance 1,250"
    for index, platform in enumerate(names):
        # same chat id on the telegram family
        if platform == "whatsapp":
            continue  # WA scope is the JID digits, audited below
        result = gateway.send(
            platform, ChatRef(platform, "111"), text,
            system_notification=True, notification_class="sparks")
        if index == 0:
            assert result.ok and result.verdict == "delivered"
        else:
            # wave86 verdict contract: a deduped stand-down is
            # ok=False / already_delivered, never mintable
            assert not result.ok and result.stand_down
            assert not result.mintable
    quoted = gateway.send(
        "telegram", ChatRef("telegram", "111"),
        "> " + text.replace("\n", "\n> "),
        system_notification=True, notification_class="sparks")
    assert not quoted.ok and quoted.stand_down
    total = sum(len(a.sent) for a in adapters.values())
    assert total == 1
    # conversational replies are never deduped
    for _ in range(2):
        assert gateway.send(
            "telegram-personal",
            ChatRef("telegram-personal", "111"),
            "same words, real conversation", fresh=True).ok
    assert len(adapters["telegram-personal"].sent) == 3


# ── 7. no phone numbers in a group ──────────────────────────────────

@pytest.mark.parametrize("raw", [
    "+234 802 222 2222", "+234 (802) 222-2222", "0802.222.2222",
    "2348022222222@s.whatsapp.net", "998877665544@lid",
])
def test_redact_phones_every_shape(raw):
    clean = redact_phones(f"Ada {raw} +50 sparks streak 3")
    assert not PHONE_RE.search(clean)
    assert "+50 sparks" in clean and "streak 3" in clean


def test_gateway_system_send_to_group_redacts_phone():
    gateway, adapters = _gateway(["telegram-bot", "whatsapp"])
    text = "✨ Sparks waiting — Ada +234 (802) 222-2222 ready"
    for platform, chat_id in (
            ("telegram-bot", "-100999"),
            ("whatsapp", "120363000000000000@g.us")):
        result = gateway.send(
            platform,
            ChatRef(platform, chat_id, kind=ChatKind.GROUP), text,
            system_notification=True, notification_class="sparks")
        assert result.ok
        sent_text = adapters[platform].sent[-1][1]
        assert not PHONE_RE.search(sent_text), sent_text
        assert "802" not in sent_text


def test_pending_queue_redacts_phone_at_rest():
    ledger = NotificationLedger(None)
    ledger.queue_pending(
        person_key="ada", dm_id="111", group_scope="telegram:-1001",
        event_keys=["id:e1"],
        text="Ada +234 (802) 222-2222 sparks ready", now=NOW)
    rows = ledger.pending_for(dm_id="111", now=NOW)
    assert len(rows) == 1 and not PHONE_RE.search(rows[0]["text"])


# ── 8. no userbot bulk DM: Start-bot pending queue ──────────────────

from tests.frozen_clock import MIDDAY_TS as TICK_NOW  # noon anchor; every consumer takes now=


def _member(name, **extra):
    row = {"name": name, "username": "", "message_count": 5,
           "last_seen": TICK_NOW - 3600,
           "joined_ts": TICK_NOW - 86400, "left_ts": None}
    row.update(extra)
    return row


def _surface(tmp_path, keys, members):
    surface = GroupSurface(GroupStore(tmp_path / "g.json").load())
    for key in keys:
        surface.update_settings(key, economy_enabled=True)
        claim = dict(surface.store.settings(key)["system_claim"])
        claim["designated"] = True
        surface.update_settings(key, system_claim=claim)
        surface.store.group(key)["members"] = members
    surface.store.save()
    return surface


class _TickSend:
    def __init__(self, dm_error=""):
        self.sent: list[dict] = []
        self.dm_error = dm_error

    def __call__(self, platform, chat, text, *, buttons=None,
                 parse_mode="", **kw):
        kind = getattr(chat, "kind", "")
        self.sent.append({"platform": platform, "kind": kind,
                          "chat": getattr(chat, "chat_id", chat),
                          "text": text, "buttons": buttons,
                          "kw": kw})
        if self.dm_error and kind == "dm":
            return SimpleNamespace(ok=False, error=self.dm_error)
        return True

    @property
    def dms(self):
        return [s for s in self.sent if s["kind"] == "dm"]

    @property
    def group(self):
        return [s for s in self.sent if s["kind"] == "group"]


WA_KEY = "whatsapp:120363000000000000@g.us"
WA_MEMBERS = {
    "2348011111111@s.whatsapp.net": _member("Ada"),
    "2348022222222@s.whatsapp.net": _member("Bola"),
    "2348033333333@s.whatsapp.net": _member(
        "+234 (803) 333-3333"),  # phone-shaped label must not ride
}


@pytest.mark.parametrize("key,members", [
    (WA_KEY, WA_MEMBERS),
    ("telegram:-1001", {"111": _member("Ada"),
                         "222": _member("Bola")}),  # userbot view
])
def test_own_account_surface_never_bulk_dms_pending_instead(
        key, members, tmp_path):
    """WhatsApp paired account / Telegram userbot: zero member DMs,
    one aggregate group summary with a Start-bot door, every
    personal card queued pending, no phone in the group text."""
    assert is_own_account_surface(key.split(":")[0])
    surface = _surface(tmp_path, [key], members)
    cfg = dict(surface.economy_claim_cfg(key))
    cfg["public_bot_username"] = "DevonPublicBot"
    surface.update_settings(key, economy_claims=cfg)
    send = _TickSend()
    summary = run_economy_claim_tick_once(
        surface=surface, now=TICK_NOW, send=send)
    assert send.dms == []
    assert summary["dm_pending"] == len(members)
    assert len(send.group) == 1
    group_text = send.group[0]["text"]
    assert not PHONE_RE.search(group_text)
    assert "803" not in group_text
    actions = [b[1] for row in (send.group[0]["buttons"] or [])
               for b in row]
    assert any("t.me/DevonPublicBot?start=sparks" in a
               or "t.me/DevonPublicBot?start=sparks" in group_text
               for a in actions) or \
        "t.me/DevonPublicBot?start=sparks" in group_text
    # repeat tick: no second summary, no re-queue, still no DMs
    again = run_economy_claim_tick_once(
        surface=surface, now=TICK_NOW + 60, send=send)
    assert again["dm_pending"] == 0 and len(send.group) == 1
    assert send.dms == []


def test_bot_not_started_pending_then_start_delivers_exactly_once(
        tmp_path):
    """Public bot cannot DM unstarted members: cards queue (never a
    userbot fallback, never a failover mark); Start delivers each
    queued card once; a second Start and a racing tick send
    nothing more."""
    surface = _surface(tmp_path, ["telegram-bot:-1001"],
                       {"111": _member("Ada"),
                        "222": _member("Bola")})
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    send = _TickSend(
        dm_error="Forbidden: bot can't initiate conversation")
    summary = run_economy_claim_tick_once(
        surface=surface, now=TICK_NOW, send=send,
        notification_ledger=ledger)
    assert summary["dm_failed"] == 0  # no failover mark opened
    assert summary["dm_pending"] == 2 and len(send.group) == 1
    assert is_bot_surface("telegram-bot")

    deliver = _TickSend()
    out = deliver_pending_sparks(
        ledger, dm_id="111", send=deliver, now=TICK_NOW + 60)
    assert out["delivered"] == 1 and len(deliver.dms) == 1
    out = deliver_pending_sparks(
        ledger, dm_id="111", send=deliver, now=TICK_NOW + 120)
    assert out["delivered"] == 0 and len(deliver.dms) == 1
    # the other member's card still waits for their own Start
    assert ledger.pending_count(now=TICK_NOW + 120) == 1
    # a tick after Start-delivery does not re-DM Ada
    tick2 = _TickSend()
    run_economy_claim_tick_once(
        surface=surface, now=TICK_NOW + 180, send=tick2,
        notification_ledger=ledger)
    assert [d["chat"] for d in tick2.dms] == []


def test_pending_requeue_same_event_is_one_card():
    ledger = NotificationLedger(None)
    ids = {ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e1"],
        text="card v%d" % i, now=NOW + i) for i in range(3)}
    assert len(ids) == 1
    assert ledger.pending_count(now=NOW + 3) == 1
    # a distinct event for the same person is a distinct card
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e2"],
        text="card2", now=NOW + 3)
    assert ledger.pending_count(now=NOW + 3) == 2


def test_pending_delivery_failure_keeps_card_queued():
    """Start-delivery send failure releases the event claims and
    leaves the card pending — the next Start delivers it once."""
    ledger = NotificationLedger(None)
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e1"],
        text=CARD, now=NOW)
    failing = _TickSend(dm_error="network down")
    out = ledger_deliver_pending(
        ledger, dm_id="111", send=failing, now=NOW + 10)
    assert out["delivered"] == 0
    assert ledger.pending_count(now=NOW + 10) == 1
    deliver = _TickSend()
    out = ledger_deliver_pending(
        ledger, dm_id="111", send=deliver, now=NOW + 20)
    assert out["delivered"] == 1 and len(deliver.dms) == 1
    out = ledger_deliver_pending(
        ledger, dm_id="111", send=deliver, now=NOW + 30)
    assert out["delivered"] == 0 and len(deliver.dms) == 1


# ── 9. named bounds (by design, pinned so they stay named) ──────────

def test_ledger_unavailable_is_fail_open_and_named(tmp_path):
    """If dedupe storage breaks, claim() fails OPEN with reason
    ``ledger_unavailable`` (an alert is never lost to broken dedupe)
    — exactly-once is explicitly not promised in that state."""
    ledger = NotificationLedger(str(tmp_path / "l.db"))
    ledger.claim(person="warmup", event_key="id:w", now=NOW)
    ledger._conn.close()  # simulate broken storage
    result = ledger.claim(person=PERSON, event_key="id:e1",
                          surface="telegram-bot", now=NOW)
    assert result.claimed and result.reason == "ledger_unavailable"
    assert result.token == ""


def test_stale_claimant_cannot_mark_over_takeover_winner():
    ledger = NotificationLedger(None)
    dead = ledger.claim(person=PERSON, event_key="id:t1",
                        surface="telegram-personal", now=NOW)
    winner = ledger.claim(person=PERSON, event_key="id:t1",
                          surface="telegram-bot", now=NOW + 121)
    assert dead.claimed and winner.claimed and winner.failover
    assert not ledger.mark_delivered(dead, now=NOW + 122)
    assert ledger.mark_delivered(winner, now=NOW + 122)
    replay = ledger.claim(person=PERSON, event_key="id:t1",
                          surface="whatsapp", now=NOW + 123)
    assert not replay.claimed
    assert replay.reason == "already_delivered"


# ── 10. BUGS FOUND (D1–D6): regression tests, root-fixed ────────────

def test_bug_wa_group_never_gets_personal_copy():
    """D1: WA group/channel JIDs are groups, never a personal DM."""
    assert is_group_chat_id("120363000000000000@g.us")
    assert is_group_chat_id("120363000000000000@newsletter")
    assert is_group_chat_id("whatsapp:120363000000000000@g.us")
    assert not is_group_chat_id("2348011111111@s.whatsapp.net")
    ledger, legs = NotificationLedger(None), Legs()
    result = _deliver(ledger, legs, [WA_GROUP])
    assert not result.delivered and legs.calls == []
    newsletter = _deliver(
        ledger, legs,
        [("whatsapp", "whatsapp:120363000000000000@newsletter")],
        event="id:claim-newsletter", now=NOW + 1)
    assert not newsletter.delivered and legs.calls == []


def test_bug_gateway_distinct_event_ids_same_text_both_deliver():
    """D2: the gateway guard claims on notification_event_id, not
    the text fingerprint — distinct events deliver, the same
    event re-sent still dedupes."""
    gateway, adapters = _gateway(["telegram-personal"])
    text = "🔔 **Daily claim**\n+50 sparks · balance 1,250"
    for index, event_id in enumerate(
            ("id:claim:ada:day-1", "id:claim:ada:day-2",
             "id:claim:ada:day-1")):
        result = gateway.send(
            "telegram-personal",
            ChatRef("telegram-personal", "111"), text,
            system_notification=True, notification_class="sparks",
            notification_event_id=event_id)
        if index < 2:
            assert result.ok and result.verdict == "delivered"
        else:
            assert not result.ok and result.stand_down
    assert len(adapters["telegram-personal"].sent) == 2


def test_bug_gateway_cross_platform_same_chat_id_distinct():
    """D3: outbound scope is platform-scoped — only the telegram
    family folds; discord/web ids never collide with telegram."""
    gateway, adapters = _gateway(
        ["telegram-personal", "telegram-bot", "discord", "web"])
    text = "🔔 **Daily claim**\n+50 sparks · balance 1,250"
    for platform in ("telegram-personal", "telegram-bot",
                     "discord", "web"):
        result = gateway.send(
            platform, ChatRef(platform, "111"), text,
            system_notification=True, notification_class="sparks")
        if platform == "telegram-bot":
            # telegram family folds: stand-down, not a fresh ok
            assert not result.ok and result.stand_down
        else:
            assert result.ok and result.verdict == "delivered"
    # telegram family = one destination; discord and web distinct
    assert len(adapters["telegram-personal"].sent) == 1
    assert len(adapters["telegram-bot"].sent) == 0
    assert len(adapters["discord"].sent) == 1
    assert len(adapters["web"].sent) == 1


def test_bug_group_summary_cross_platform_collision():
    """D4: group-summary scope is platform-scoped — telegram
    family views fold, other platforms are distinct groups."""
    ledger = NotificationLedger(None)
    tg = ledger.claim_group_summary(
        group_key="telegram-bot:999", event_key="id:summary-1",
        surface="telegram-bot", now=NOW)
    assert tg.claimed
    ledger.mark_delivered(tg, now=NOW)
    discord = ledger.claim_group_summary(
        group_key="discord:999", event_key="id:summary-1",
        surface="discord", now=NOW + 1)
    assert discord.claimed
    # the userbot view of the SAME telegram group still folds
    userbot = ledger.claim_group_summary(
        group_key="telegram:999", event_key="id:summary-1",
        surface="telegram", now=NOW + 2)
    assert not userbot.claimed
    assert userbot.reason == "already_delivered"


def test_bug_expired_pending_requeue_revives_card():
    """D5: re-queue revives an expired (never delivered) card;
    a delivered card never revives."""
    ledger = NotificationLedger(None)
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e9"],
        text="card", ttl_seconds=10, now=NOW)
    assert ledger.pending_for(dm_id="111", now=NOW + 100) == []
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e9"],
        text="card v2", ttl_seconds=10, now=NOW + 100)
    assert ledger.pending_count(now=NOW + 101) == 1
    rows = ledger.pending_for(dm_id="111", now=NOW + 101)
    assert len(rows) == 1 and rows[0]["text"] == "card v2"
    # delivered stays delivered on re-queue
    ledger.mark_pending_delivered(rows[0]["pending_id"],
                                  now=NOW + 101)
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001", event_keys=["id:e9"],
        text="card v3", ttl_seconds=10, now=NOW + 102)
    assert ledger.pending_count(now=NOW + 103) == 0
    assert ledger.pending_for(dm_id="111", now=NOW + 103) == []


def test_bug_pending_card_partial_suppression_no_redelivery():
    """D6: a partially suppressed aggregate card renders ONLY
    its undelivered lines (per-event lines stored at queue
    time); a legacy opaque card is held, never re-sent whole."""
    ledger = NotificationLedger(None)
    ledger.queue_pending(
        person_key="ada", dm_id="111",
        group_scope="telegram:-1001",
        event_keys=["id:e1", "id:e2"], text=CARD, now=NOW)
    # e1 already delivered via the personal bot in the meantime
    claim = ledger.claim(
        person="economy:telegram:-1001:ada", event_key="id:e1",
        notification_class="sparks", surface="telegram-personal",
        now=NOW + 1)
    assert claim.claimed
    ledger.mark_delivered(claim, now=NOW + 1)
    deliver = _TickSend()
    out = ledger_deliver_pending(
        ledger, dm_id="111", send=deliver, now=NOW + 2)
    # opaque card: held with claims released, nothing re-sent
    assert out["delivered"] == 0 and deliver.sent == []
    assert ledger.pending_count(now=NOW + 2) == 1

    # with per-event lines, only the undelivered line + its
    # button ride; the delivered line/button are gone
    ledger.queue_pending(
        person_key="bola", dm_id="222",
        group_scope="telegram:-1001",
        event_keys=["id:e3", "id:e4"], text=CARD,
        buttons=[[("🌅 Claim daily", "daily"),
                  ("⛏️ Mine", "mine")]],
        event_lines=[
            {"event_key": "", "line": "✨ **Sparks waiting**"},
            {"event_key": "id:e3", "section": "Ready to claim",
             "line": "🌅 Bola — daily unclaimed: /daily",
             "buttons": [("🌅 Claim daily", "daily")]},
            {"event_key": "id:e4", "section": "Ready to claim",
             "line": "⛏️ Bola — mining ready (+50): /mine",
             "buttons": [("⛏️ Mine", "mine")]},
        ], now=NOW)
    claim = ledger.claim(
        person="economy:telegram:-1001:bola", event_key="id:e3",
        notification_class="sparks", surface="telegram-personal",
        now=NOW + 1)
    assert claim.claimed
    ledger.mark_delivered(claim, now=NOW + 1)
    deliver = _TickSend()
    out = ledger_deliver_pending(
        ledger, dm_id="222", send=deliver, now=NOW + 2)
    assert out["delivered"] == 1 and len(deliver.dms) == 1
    sent_text = deliver.dms[0]["text"]
    assert "mining ready" in sent_text
    assert "daily unclaimed" not in sent_text
    actions = [b[1] for row in deliver.dms[0]["buttons"]
               for b in row]
    assert actions == ["mine"]
