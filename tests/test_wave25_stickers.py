"""Wave 25 sticker department tests.  Fake transport only; no traffic."""
from __future__ import annotations

import gzip
import json
import struct
import threading

import pytest

from nomorals.stickers import (
    Actor,
    CapExceededError,
    IdentityMap,
    ManualClock,
    PermissionDeniedError,
    Principal,
    PrincipalKind,
    QuotaExceededError,
    Role,
    StickerConfig,
    StickerDepartment,
    StickerError,
    SurfaceKind,
    TargetBusyError,
    TransportError,
    build_sticker_reaction_payload,
    cycling_plan,
    normalize_jid,
    parse_command,
    parse_target,
    resolve_sender,
    sniff,
)

ALICE = Actor("5511999@s.whatsapp.net")
BOB = Actor("5521888@s.whatsapp.net")
GROUP = "120363000000@g.us"
CHANNEL = "120363111111@newsletter"


def webp(animated=False, w=512, h=512):
    flags = 0x02 if animated else 0x00
    body = (b"VP8X" + struct.pack("<I", 10) + bytes([flags, 0, 0, 0])
            + (w - 1).to_bytes(3, "little") + (h - 1).to_bytes(3, "little"))
    if animated:
        body += b"ANIM" + struct.pack("<I", 6) + b"\x00" * 6
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


def png(animated=False):
    ihdr = struct.pack(">II", 100, 80) + b"\x08\x06\x00\x00\x00"
    data = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00" * 4
    if animated:
        data += struct.pack(">I", 8) + b"acTL" + struct.pack(">II", 12, 0)
    return data


LOTTIE = json.dumps({"v": "5.7", "fr": 30, "ip": 0, "op": 60,
                     "w": 512, "h": 512, "layers": []}).encode()


class FakeTransport:
    """Dedupes on idempotency_key like a correct route must."""

    def __init__(self):
        self.sent = []          # effective sends (deduped)
        self.attempts = []      # every call
        self.fail_next = 0      # retryable failures to inject
        self.crash_after_send = False
        self.block = None       # threading.Event to block inside send

    def _send(self, kind, target, payload, idempotency_key):
        self.attempts.append(idempotency_key)
        if self.block is not None:
            self.block.wait(timeout=5)
        if any(s["key"] == idempotency_key for s in self.sent):
            return {"id": "dup", "deduped": True}
        if self.fail_next:
            self.fail_next -= 1
            raise TransportError("boom", retryable=True)
        self.sent.append({"kind": kind, "key": idempotency_key,
                          "payload": payload, "target": target})
        if self.crash_after_send:
            self.crash_after_send = False
            raise RuntimeError("process died after send, before commit")
        return {"id": f"msg-{len(self.sent)}"}

    def send_sticker_reaction(self, target, payload, data, *, idempotency_key):
        return self._send("sticker", target, payload, idempotency_key)

    def send_emoji_reaction(self, target, payload, *, idempotency_key):
        return self._send("emoji", target, payload, idempotency_key)


@pytest.fixture()
def dept(tmp_path):
    transport = FakeTransport()
    clock = ManualClock()
    d = StickerDepartment(home=tmp_path, transport=transport, clock=clock)
    yield d, transport, clock
    d.close()


# -- media metadata ----------------------------------------------------

def test_sniff_webp_animated_and_static():
    assert sniff(webp()).animated is False
    meta = sniff(webp(animated=True))
    assert (meta.format, meta.animated, meta.width, meta.height) == \
        ("webp", True, 512, 512)


def test_sniff_apng_gif_lottie_tgs():
    assert sniff(png(animated=True)).frame_count == 12
    assert sniff(png()).animated is False
    gif = b"GIF89a" + struct.pack("<HH", 10, 10) + b"\x21\xf9" * 3
    assert sniff(gif).animated is True
    lottie = sniff(LOTTIE)
    assert (lottie.format, lottie.frame_rate, lottie.duration_s) == \
        ("lottie", 30.0, 2.0)
    tgs = sniff(gzip.compress(LOTTIE))
    assert (tgs.format, tgs.animated) == ("tgs", True)
    assert sniff(b"\x00\x01").format == "unknown"


# -- store: CAS, dedupe, quota, tenancy --------------------------------

def test_save_dedupe_blob_and_entry(dept, tmp_path):
    d, _, _ = dept
    a = d.save(ALICE, webp(), name="cat", tags=["Funny", "#cat"])
    b = d.save(ALICE, webp(), name="cat-again")
    assert b.deduped and b.id == a.id
    c = d.save(BOB, webp(), name="cat")  # other tenant, same blob
    assert c.id != a.id and c.sha256 == a.sha256
    blobs = list((tmp_path / "stickers" / "blobs").rglob("*"))
    assert len([p for p in blobs if p.is_file()]) == 1
    assert a.tags == ("funny", "cat")
    # no base64 payload in the DB
    raw = (tmp_path / "stickers" / "stickers.db").read_bytes()
    assert webp()[:32] not in raw


def test_quota_is_explicit_never_eviction(tmp_path):
    cfg = StickerConfig(max_items_per_collection=2,
                        max_bytes_per_collection=10_000)
    d = StickerDepartment(home=tmp_path, config=cfg, clock=ManualClock())
    d.save(ALICE, webp(w=1), name="one")
    d.save(ALICE, webp(w=2), name="two")
    with pytest.raises(QuotaExceededError) as exc:
        d.save(ALICE, webp(w=3), name="three")
    assert exc.value.limit_kind == "items"
    assert [s.name for s in d.list(ALICE)] == ["one", "two"]  # intact
    d.close()


def test_byte_quota_and_blob_cap(tmp_path):
    cfg = StickerConfig(max_bytes_per_collection=100, max_blob_bytes=60)
    d = StickerDepartment(home=tmp_path, config=cfg, clock=ManualClock())
    with pytest.raises(QuotaExceededError):
        d.save(ALICE, b"x" * 61)
    d.save(ALICE, b"x" * 60, name="a")
    with pytest.raises(QuotaExceededError) as exc:
        d.save(ALICE, b"y" * 60, name="b")
    assert exc.value.limit_kind == "bytes"
    d.close()


def test_multi_tenant_isolation_and_group_sharing(dept):
    d, _, _ = dept
    d.save(ALICE, webp(), name="mine")
    assert d.list(BOB) == []  # bob's own empty collection, not alice's
    with pytest.raises(PermissionDeniedError):
        d.store.list(Principal(PrincipalKind.USER, ALICE.id), BOB)
    group_key = {"remoteJid": GROUP, "fromMe": False, "id": "M1",
                 "participant": ALICE.id}
    d.save(ALICE, webp(w=9), name="shared", key=group_key)
    assert [s.name for s in d.list(BOB, key=group_key)] == ["shared"]
    # member cannot delete another's group save; admin can
    with pytest.raises(PermissionDeniedError):
        d.delete(BOB, "shared", key=group_key)
    admin = Actor(BOB.id, role=Role.ADMIN)
    assert d.delete(admin, "shared", key=group_key).name == "shared"


def test_packs_tags_search_and_delete_removes_blob(dept, tmp_path):
    d, _, _ = dept
    d.save(ALICE, webp(), name="cat", pack="Animals", tags=["cute"])
    d.save(ALICE, webp(animated=True), name="dog", pack="animals",
           tags=["cute", "loud"])
    d.save(ALICE, LOTTIE, name="wave", pack="lottie")
    assert [s.name for s in d.list(ALICE, pack="animals")] == ["cat", "dog"]
    assert [s.name for s in d.list(ALICE, query="loud")] == ["dog"]
    assert [s.name for s in d.list(ALICE, tag="cute")] == ["cat", "dog"]
    assert [s.name for s in d.list(ALICE, animated=True)] == ["dog", "wave"]
    packs = d.store.packs(Principal(PrincipalKind.USER, ALICE.id), ALICE)
    assert {p["pack"]: p["items"] for p in packs} == \
        {"animals": 2, "lottie": 1}
    gone = d.delete(ALICE, "wave")
    assert not d.store.blob_path(gone.sha256).exists()


def test_channel_annotation_on_save(dept):
    d, _, _ = dept
    key = {"remoteJid": CHANNEL, "fromMe": False, "id": "P42"}
    sticker = d.save(ALICE, webp(), name="chan", key=key,
                     context={"channelName": "Devon News"})
    assert sticker.scope == f"channel:{CHANNEL}"
    assert sticker.source.surface is SurfaceKind.CHANNEL
    assert sticker.source.channel_jid == CHANNEL
    assert sticker.source.channel_name == "Devon News"
    assert sticker.source.message_id == "P42"


# -- identity / targets --------------------------------------------------

def test_jid_normalization_and_lid_mapping():
    assert normalize_jid("5511999:4@s.whatsapp.net") == ALICE.id
    assert normalize_jid("5511999@c.us") == ALICE.id
    assert normalize_jid("+55 11 999") is None  # too short, not guessed
    assert normalize_jid("+5511999887766") == "5511999887766@s.whatsapp.net"
    ident = IdentityMap()
    ident.learn("777@lid", ALICE.id)
    assert ident.canonical("777:2@lid") == ALICE.id


def test_from_me_resolution_surfaces():
    self_ids = [ALICE.id, "777@lid"]
    ident = IdentityMap({"777@lid": ALICE.id})
    dm = resolve_sender({"remoteJid": BOB.id, "fromMe": True, "id": "1"},
                        self_ids=self_ids, identity=ident)
    assert dm.surface is SurfaceKind.DM and dm.from_me and dm.is_self
    grp = resolve_sender(
        {"remoteJid": GROUP, "fromMe": False, "id": "2",
         "participant": "777@lid", "participantAlt": ALICE.id},
        self_ids=self_ids, identity=ident)
    assert grp.surface is SurfaceKind.GROUP and grp.from_me
    assert grp.sender_jid == ALICE.id
    # inconsistent fromMe flag does not steal authorship
    fake = resolve_sender(
        {"remoteJid": GROUP, "fromMe": True, "id": "3",
         "participant": BOB.id}, self_ids=self_ids, identity=ident)
    assert fake.from_me is False and fake.sender_jid == BOB.id
    biz = resolve_sender({"remoteJid": BOB.id, "fromMe": False, "id": "4"},
                         context={"verifiedBizName": "Shop"})
    assert biz.surface is SurfaceKind.BUSINESS
    chan = resolve_sender({"remoteJid": CHANNEL, "fromMe": False, "id": "5"})
    assert chan.surface is SurfaceKind.CHANNEL
    assert chan.annotation.channel_jid == CHANNEL


def test_parse_target_shapes():
    key = {"remoteJid": GROUP, "fromMe": False, "id": "ABC",
           "participant": BOB.id}
    t = parse_target(key)
    assert (t.surface, t.message_id, t.participant) == \
        (SurfaceKind.GROUP, "ABC", BOB.id)
    assert parse_target({"key": key}).message_id == "ABC"
    assert parse_target(json.dumps(key)).message_id == "ABC"
    assert parse_target(f"{GROUP}#ABC").lock_key == f"{GROUP}#ABC"
    assert parse_target(BOB.id).surface is SurfaceKind.DM
    url = parse_target("https://whatsapp.com/channel/AbC123/42")
    assert url.surface is SurfaceKind.CHANNEL and url.channel_code == "AbC123"
    assert url.message_id == "42" and not url.resolved
    mapped = parse_target("https://whatsapp.com/channel/AbC123/42",
                          channel_codes={"AbC123": CHANNEL})
    assert mapped.resolved and mapped.remote_jid == CHANNEL
    with pytest.raises(StickerError):
        parse_target("https://example.com/nope")
    with pytest.raises(StickerError):
        parse_target("not a target!!")


# -- payload ---------------------------------------------------------------

def test_payload_association_envelope(dept):
    d, _, _ = dept
    sticker = d.save(ALICE, webp(animated=True), name="cat")
    target = parse_target({"remoteJid": CHANNEL, "fromMe": False,
                           "id": "P1"})
    payload = build_sticker_reaction_payload(
        target, sticker, d.store.read_blob(sticker.sha256))
    assert payload["associationType"] == 11
    assert payload["messageAssociation"]["associationType"] == 11
    assert payload["parentMessageKey"] == {
        "remoteJid": CHANNEL, "fromMe": False, "id": "P1"}
    assert payload["stickerMessage"]["isAnimated"] is True
    assert payload["channelAnnotation"]["channelJid"] == CHANNEL
    with pytest.raises(StickerError):
        build_sticker_reaction_payload(
            parse_target("https://whatsapp.com/channel/XyZ/1"),
            sticker, b"data")


# -- sequence engine --------------------------------------------------------

def test_cycling_plan():
    assert cycling_plan(["a", "b"], 5) == ["a", "b", "a", "b", "a"]
    bag = cycling_plan(["a", "b", "c"], 6, shuffle_seed=7)
    assert sorted(bag[:3]) == ["a", "b", "c"]
    assert bag == cycling_plan(["a", "b", "c"], 6, shuffle_seed=7)


def test_react_sequence_cycles_and_caps_both_paths(dept):
    d, transport, clock = dept
    d.save(ALICE, webp(w=1), name="one")
    d.save(ALICE, webp(w=2), name="two")
    key = {"remoteJid": BOB.id, "fromMe": False, "id": "M9"}
    result = d.react(ALICE, key, count=5)
    assert result.status == "completed" and result.sent == 5
    names = [s["payload"]["stickerMessage"]["stickerId"]
             for s in transport.sent]
    assert names[0] == names[2] == names[4] != names[1]
    assert clock.sleeps  # rate limiting actually paced sends
    # direct path cap
    with pytest.raises(CapExceededError):
        d.react(ALICE, key, count=31)
    # command path cap: same config, rejected before any intent
    parsed = parse_command(".stickreact 31", d.config)
    assert not parsed.ok and parsed.intent is None
    assert "30" in parsed.reply
    # owner-configurable cap
    d.config.max_sequence = 3
    with pytest.raises(CapExceededError):
        d.react(ALICE, key, count=4)


def test_clamp_mode_is_explicit(tmp_path):
    cfg = StickerConfig(max_sequence=3, on_cap_exceed="clamp",
                        min_send_interval_s=0)
    transport = FakeTransport()
    d = StickerDepartment(home=tmp_path, config=cfg, transport=transport,
                          clock=ManualClock())
    result = d.react(ALICE, f"{BOB.id}#M1", emojis=["🔥"], count=10)
    assert result.sent == 3 and result.capped and result.requested == 10
    events = [e["event"] for e in d.store.audit.entries()]
    assert "sequence_capped" in events
    d.close()


def test_exactly_once_resume_after_failure_and_crash(dept, tmp_path):
    d, transport, _ = dept
    key = f"{BOB.id}#M7"
    transport.fail_next = 99  # exhaust attempts on step 0
    result = d.react(ALICE, key, emojis=["🔥", "❤️"], count=4,
                     idempotency_key="req-1")
    assert result.status == "failed" and result.sent == 0
    # same caller key -> same sequence, resumes, no duplicate plan
    transport.fail_next = 0
    result = d.react(ALICE, key, emojis=["🔥", "❤️"], count=4,
                     idempotency_key="req-1")
    assert result.status == "completed" and result.sent == 4
    assert len(transport.sent) == 4
    # replay after completion sends nothing new
    again = d.react(ALICE, key, emojis=["🔥"], count=4,
                    idempotency_key="req-1")
    assert again.status == "completed" and len(transport.sent) == 4

    # crash between send and ledger commit: resend same idem key,
    # deduping transport keeps the effect exactly-once
    transport.crash_after_send = True
    with pytest.raises(RuntimeError):
        d.react(ALICE, f"{BOB.id}#M8", emojis=["👍"], count=3,
                idempotency_key="req-2")
    assert len(transport.sent) == 5  # step 0 landed before the crash
    resumed = d.react(ALICE, f"{BOB.id}#M8", emojis=["👍"], count=3,
                      idempotency_key="req-2")
    assert resumed.status == "completed" and resumed.sent == 3
    assert len(transport.sent) == 7  # 4 + 3, no duplicate effect
    assert d.engine.pending_sequences() == []


def test_backoff_retries_with_injectable_clock(dept):
    d, transport, clock = dept
    transport.fail_next = 2
    result = d.react(ALICE, f"{BOB.id}#M3", emojis=["🔥"], count=1)
    assert result.status == "completed"
    retries = d.store.audit.entries(event="sequence_retry")
    assert len(retries) == 2
    assert retries[1]["detail"]["backoff_s"] > \
        retries[0]["detail"]["backoff_s"] * 0.9  # exponential-ish
    assert clock.t > 0


def test_cancel_between_steps(dept):
    d, transport, _ = dept
    created = d.engine.create(parse_target(f"{BOB.id}#MC"), ["🔥"], 5,
                              actor=ALICE.id)
    sent = {"n": 0}

    def sender(target, item, idem_key):
        sent["n"] += 1
        if sent["n"] == 2:
            d.cancel_sequence(created.sequence_id, ALICE)
        return {"id": str(sent["n"])}

    result = d.engine.run(created.sequence_id,
                          parse_target(f"{BOB.id}#MC"), sender)
    assert result.status == "cancelled" and result.sent == 2


def test_per_target_lock(dept):
    d, transport, _ = dept
    transport.block = threading.Event()
    key = f"{BOB.id}#ML"
    outcome = {}

    def run_first():
        outcome["first"] = d.react(ALICE, key, emojis=["🔥"], count=1)

    thread = threading.Thread(target=run_first)
    thread.start()
    # wait until first send is inside the transport holding the lock
    for _ in range(200):
        if transport.attempts:
            break
        threading.Event().wait(0.01)
    with pytest.raises(TargetBusyError):
        d.react(ALICE, key, emojis=["❤️"], count=1)
    transport.block.set()
    thread.join(timeout=5)
    assert outcome["first"].status == "completed"
    # lock released: same target works again
    assert d.react(ALICE, key, emojis=["❤️"], count=1).sent == 1


def test_audit_trail(dept):
    d, _, _ = dept
    d.save(ALICE, webp(), name="cat")
    d.react(ALICE, f"{BOB.id}#MA", count=2)
    events = [e["event"] for e in d.store.audit.entries()]
    for expected in ("sticker_saved", "sequence_created",
                     "sequence_started", "sequence_step_sent",
                     "sequence_completed", "sticker_react"):
        assert expected in events


# -- commands ---------------------------------------------------------------

def test_command_parsing_declared_only():
    assert parse_command(".setsticker cat #cute pack:animals").intent.params == \
        {"name": "cat", "pack": "animals", "tags": ["cute"]}
    pt = parse_command("/salvarfig gato")
    assert pt.intent.action == "save_sticker" and pt.intent.lang == "pt"
    assert parse_command("listarfig").intent.action == "list_stickers"
    assert parse_command(".liststickers pack:animals").intent.params["pack"] \
        == "animals"
    assert parse_command(".delsticker cat").intent.params["ref"] == "cat"
    assert parse_command(".stickreact 5 pack:animals").intent.params["count"] == 5
    emoji = parse_command(".reactmsg 3 🔥 ❤️")
    assert emoji.intent.params == {"count": 3, "emojis": ["🔥", "❤️"],
                                   "capped": False}
    unknown = parse_command(".rm -rf /")
    assert not unknown.ok and unknown.intent is None
    assert not parse_command(".delsticker").ok
    assert not parse_command(".reactmsg 3").ok


def test_handle_command_end_to_end(dept):
    d, transport, _ = dept
    key = {"remoteJid": GROUP, "fromMe": False, "id": "G1",
           "participant": ALICE.id}
    saved = d.handle_command(".salvarfig gato #fofo", ALICE,
                             quoted_key=key, quoted_media=webp())
    assert saved["ok"] and "gato" in saved["reply"]
    listed = d.handle_command(".listarfig", BOB, quoted_key=key)
    assert listed["ok"] and "gato" in listed["reply"]  # group-shared
    reacted = d.handle_command(".stickreact 3", BOB, quoted_key=key)
    assert reacted["ok"] and reacted["sent"] == 3
    assert transport.sent[0]["payload"]["associationType"] == 11
    assert transport.sent[0]["payload"]["parentMessageKey"]["remoteJid"] == GROUP
    emoji = d.handle_command(".reactmsg 2 🔥", BOB, quoted_key=key)
    assert emoji["ok"] and emoji["sent"] == 2
    capped = d.handle_command(".stickreact 99", BOB, quoted_key=key)
    assert not capped["ok"] and "30" in capped["reply"]
    deleted = d.handle_command(".delsticker gato", ALICE, quoted_key=key)
    assert deleted["ok"]
    empty = d.handle_command(".stickreact 1", BOB, quoted_key=key)
    assert not empty["ok"]  # nothing left to react with, said plainly


def test_react_channel_url_and_unmapped(dept):
    d, transport, _ = dept
    d.channel_codes["AbC123"] = CHANNEL
    # channel tenant collection: save into it, react via URL
    chan_principal = Principal(PrincipalKind.CHANNEL, CHANNEL)
    d.save(ALICE, webp(), name="news", principal=chan_principal)
    result = d.react(ALICE, "https://whatsapp.com/channel/AbC123/42",
                     count=2)
    assert result.sent == 2
    payload = transport.sent[0]["payload"]
    assert payload["parentMessageKey"]["id"] == "42"
    assert payload["channelAnnotation"]["channelJid"] == CHANNEL
    with pytest.raises(StickerError):
        d.react(ALICE, "https://whatsapp.com/channel/Unknown9/1", count=1)
