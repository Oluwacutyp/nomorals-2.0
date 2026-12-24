"""Wave-39 unverified-rows department.

The parity catalog's last eight ``unverified`` rows now have a
department of their own and move to honest ``partial``: the code
side is complete (shape law, intake parsing, tenant-sealed
ledgers, guidance/attestation where the surface is the owner's
own account), and every row names the native leg code alone
cannot close.  Nothing is promoted to ``implemented``, no
equivalent is relabelled native, absence stays ``None``, and
account-security surfaces (encrypted backup, two-step,
passkeys) are owner-guided: Devon never accepts, stores, or
types the owner's password, backup key, or passkey material --
a secret handed to these methods is refused by name, unread.

    wa.sticker_reactions  sticker-as-reaction shape + intake,
                          shape_unverified on the bridge cmd
    wa.poll_multiselect   exact selectable_count law (the
                          adapter only knew 1-or-all) + vote
                          intake tally + option-media refusal
    wa.hd_media           quality plan: hd/original decision,
                          re-encode never labelled HD
    wa.usernames          handle law + LID/phone JID audit +
                          tenant watch ledger; claim unbound
    wa.encrypted_backup   guidance + attestation ledger +
                          restore-drill plan; never claims a
                          backup exists
    tg.two_step           status parse (hint masked), owner
                          guidance; password refused unread
    tg.live_streams       livestream/RTMP intake + announce;
                          start refuses by name on bot route,
                          stream keys refused unread
    tg.newer_platform_bets passkey/age-verify/Cocoon radar
                          registry + guidance; no enrollment

Multi-tenant law: every ledger/watch/counter is keyed by
``tenant_id`` first.  Validation refuses malformed shapes
before any transport traffic; a response without an id is
``proven=False``, never invented success.  Fake transports
only in tests; nothing here is live-proofed.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from .common import (FakeTransport, GapError, GapTransport,
                     require_id, require_text)

__all__ = [
    "UNVERIFIED_FEATURES", "UNVERIFIED_WIRING", "UnverifiedWiring",
    "UnverifiedServices", "build_unverified_services",
    "WhatsAppUnverifiedService", "TelegramUnverifiedService",
    "validate_poll_spec", "parse_poll_vote", "hd_media_plan",
    "validate_wa_username", "audit_jid_assumptions",
    "parse_two_step_status", "parse_live_stream",
    "NEWER_BETS", "FakeTransport",
]

#: feature_id -> (why it stays partial, live proof still owed).
UNVERIFIED_FEATURES: dict[str, tuple[str, str]] = {
    "wa.sticker_reactions": (
        "sticker-reaction shape is Devon-side and labelled "
        "shape_unverified; native availability + bridge payload "
        "shape are rolling/unprobed",
        "sticker reaction send + intake per bridge/account"),
    "wa.poll_multiselect": (
        "exact selectable_count rides the real send_poll verb; "
        "option-media has no verified bridge shape and refuses "
        "by name instead of degrading silently",
        "multi-select poll round-trip + vote tally live; "
        "option-media bridge shape probe"),
    "wa.hd_media": (
        "quality plan is Devon-side; whether a bridge honours "
        "hd/original instead of re-encoding is unprobed, and a "
        "re-encode is never labelled HD",
        "HD photo/video send per bridge, recipient-side "
        "resolution proof"),
    "wa.usernames": (
        "handle law + JID audit are Devon-side; username claim "
        "is a native rollout surface with no bridge route",
        "username availability/claim probe when rollout lands; "
        "LID-only chat round-trip"),
    "wa.encrypted_backup": (
        "backup management is the owner's native account "
        "surface; Devon guides, attests, and drills, it does "
        "not hold the backup or its key",
        "owner attestation on a real account; bridge "
        "backup-state exposure radar"),
    "tg.two_step": (
        "two-step is MTProto account-password state; Devon "
        "parses status and guides the owner, never automates "
        "or holds the password",
        "status read on the userbot route; owner-guided "
        "enable proof"),
    "tg.live_streams": (
        "livestream start is an MTProto/RTMP owner act; Devon "
        "recognises, schedules, and announces, the bot route "
        "cannot start a stream",
        "MTProto stream constructors + RTMP ingest probe; "
        "live announce round-trip"),
    "tg.newer_platform_bets": (
        "passkeys/age-verification/Cocoon are rolling native "
        "surfaces; Devon radar-watches and guides, enrolment "
        "stays the owner's client act",
        "per-bet route-shape probe as each lands; catalog "
        "split when verifiable"),
}


@dataclass(frozen=True)
class UnverifiedWiring:
    feature_id: str
    platform: str
    methods: tuple[str, ...]
    status: str = "partial"      # honest: see UNVERIFIED_FEATURES
    live_owed: str = ""


_PLATFORM = {"wa": "whatsapp", "tg": "telegram"}
UNVERIFIED_WIRING: tuple[UnverifiedWiring, ...] = tuple(
    UnverifiedWiring(fid, _PLATFORM[fid.split(".")[0]], methods,
                     live_owed=UNVERIFIED_FEATURES[fid][1])
    for fid, methods in (
        ("wa.sticker_reactions", ("wa.sticker_reaction",)),
        ("wa.poll_multiselect", ("wa.poll_create",)),
        ("wa.hd_media", ("wa.send_media",)),
        ("wa.usernames", ()),
        ("wa.encrypted_backup", ()),
        ("tg.two_step", ()),
        ("tg.live_streams", ("sendMessage",)),
        ("tg.newer_platform_bets", ()),
    ))


def _result(resp: Any) -> dict[str, Any]:
    if isinstance(resp, dict):
        inner = resp.get("result")
        if isinstance(inner, dict):
            return inner
        return resp
    return {}


def _tenant(value: Any) -> str:
    return require_text(value, "tenant_id", max_len=128)


def _hash(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:24]


_CHAT_JID = re.compile(
    r"^[\d-]+@(s\.whatsapp\.net|g\.us|newsletter|lid)$")


def _chat_jid(value: Any) -> str:
    chat = require_text(value, "chat_id", max_len=128)
    if not _CHAT_JID.match(chat):
        raise GapError(f"expected a chat JID, got {chat!r}")
    return chat


_SECRET_KEYS = ("password", "backup_key", "encryption_key",
                "passkey", "private_key", "stream_key",
                "rtmp_key", "secret", "token")


def _refuse_secrets(payload: Mapping[str, Any], surface: str) -> None:
    """Account-security law: a secret offered to Devon is
    refused unread -- never stored, logged, or forwarded."""
    for key in payload:
        if str(key).lower() in _SECRET_KEYS and payload[key]:
            raise GapError(
                f"{surface}: refusing {key!r} unread -- Devon "
                "never holds owner account secrets; the owner "
                "enters it in their own client")


# ================================================================ WhatsApp

# ---- wa.sticker_reactions -------------------------------------------

def parse_sticker_reaction(payload: Any) -> dict[str, Any]:
    """Recognise a sticker-reaction intake shape; malformed
    rows are named, never upgraded from an ordinary sticker."""
    if not isinstance(payload, Mapping):
        raise GapError("sticker reaction payload must be an object")
    reaction = payload.get("sticker_reaction") or payload.get(
        "reaction")
    if not isinstance(reaction, Mapping):
        return {"recognised": False,
                "reason": "no sticker_reaction shape present; "
                          "ordinary stickers are not reactions"}
    sticker_id = str(reaction.get("sticker_id") or "").strip()
    target = str(reaction.get("target_message_id")
                 or payload.get("target_message_id") or "").strip()
    defects = []
    if not sticker_id:
        defects.append("sticker_id missing")
    if not target:
        defects.append("target_message_id missing")
    return {"recognised": not defects, "sticker_id": sticker_id,
            "target_message_id": target,
            "removed": bool(reaction.get("removed")),
            "defects": defects, "native_proven": False}


# ---- wa.poll_multiselect --------------------------------------------

POLL_MAX_OPTIONS = 12
POLL_QUESTION_MAX = 255
POLL_OPTION_MAX = 100


def validate_poll_spec(spec: Any) -> dict[str, Any]:
    """Native poll law with exact selectable_count.

    The adapter's ``multiple`` boolean only knew 1-or-all; the
    native shape carries an exact count (1..len(options)).
    Option media has no verified bridge shape: requesting it
    is a named defect, never a silent text-only downgrade.
    """
    if not isinstance(spec, Mapping):
        raise GapError("poll spec must be an object")
    defects: list[str] = []
    question = str(spec.get("question") or "").strip()
    if not question:
        defects.append("poll question missing")
    if len(question) > POLL_QUESTION_MAX:
        defects.append("poll question exceeds 255 chars")
    raw_options = spec.get("options")
    if not isinstance(raw_options, (list, tuple)):
        raise GapError("poll options must be a list")
    options: list[str] = []
    for i, opt in enumerate(raw_options):
        if isinstance(opt, Mapping):
            if opt.get("media") or opt.get("image") \
                    or opt.get("media_path"):
                defects.append(
                    f"option {i} carries media: option-media "
                    "bridge shape unverified, refused by name")
            text = str(opt.get("text") or "").strip()
        else:
            text = str(opt or "").strip()
        if not text:
            defects.append(f"option {i} is empty")
        if len(text) > POLL_OPTION_MAX:
            defects.append(f"option {i} exceeds 100 chars")
        options.append(text)
    if not 2 <= len(options) <= POLL_MAX_OPTIONS:
        defects.append(
            f"poll has {len(options)} options, native carries "
            f"2..{POLL_MAX_OPTIONS}")
    if len(set(options)) != len(options):
        defects.append("poll options must be unique")
    selectable = spec.get("selectable_count")
    if selectable is None:
        selectable = len(options) if spec.get("multiple") else 1
    if not isinstance(selectable, int) \
            or isinstance(selectable, bool) \
            or not 1 <= selectable <= max(1, len(options)):
        defects.append(
            f"selectable_count {selectable!r} must be an int "
            f"in 1..{len(options)}")
        selectable = 1
    if spec.get("quiz"):
        defects.append("WhatsApp polls have no quiz mode")
    return {"question": question, "options": options,
            "selectable_count": selectable,
            "multi_select": selectable > 1,
            "anonymous": False,   # WA voters are visible by design
            "defects": defects, "valid": not defects}


def parse_poll_vote(payload: Any, *, option_count: int,
                    selectable_count: int) -> dict[str, Any]:
    """Vote intake: selections beyond selectable_count are a
    named defect, not silently truncated into the tally."""
    if not isinstance(payload, Mapping):
        raise GapError("poll vote payload must be an object")
    voter = str(payload.get("voter") or payload.get("sender")
                or "").strip()
    raw = payload.get("selected") or payload.get("selections") \
        or []
    if not isinstance(raw, (list, tuple)):
        raise GapError("poll vote selections must be a list")
    selected: list[int] = []
    defects: list[str] = []
    for item in raw:
        if not isinstance(item, int) or isinstance(item, bool):
            defects.append(f"selection {item!r} is not an index")
            continue
        if not 0 <= item < option_count:
            defects.append(f"selection {item} out of range")
            continue
        if item not in selected:
            selected.append(item)
    if len(selected) > selectable_count:
        defects.append(
            f"vote selects {len(selected)} options, poll "
            f"allows selectable_count={selectable_count}")
    if not voter:
        defects.append("voter missing")
    return {"voter": voter, "selected": sorted(selected),
            "defects": defects, "valid": not defects}


# ---- wa.hd_media ------------------------------------------------------

#: Native HD law (rolling): photos up to 4096px long edge and
#: videos up to 720p+ ride the HD path; beyond bridge-verified
#: limits the honest plan is original-as-document, labelled.
HD_PHOTO_MAX_EDGE = 4096
HD_VIDEO_MAX_HEIGHT = 2160


def hd_media_plan(media: Any, *, quality: str = "hd"
                  ) -> dict[str, Any]:
    """Decide the send quality honestly.

    ``quality`` is ``hd`` | ``original`` | ``standard``.  A plan
    that re-encodes is never labelled HD; original beyond the
    HD envelope rides as a document so bytes survive, and the
    packet says so instead of pretending inline HD.
    """
    if not isinstance(media, Mapping):
        raise GapError("media spec must be an object")
    kind = str(media.get("kind") or "").strip().lower()
    if kind not in ("photo", "video"):
        raise GapError(f"hd plan kind must be photo|video, "
                       f"got {kind!r}")
    if quality not in ("hd", "original", "standard"):
        raise GapError(f"quality must be hd|original|standard, "
                       f"got {quality!r}")
    width = int(media.get("width") or 0)
    height = int(media.get("height") or 0)
    size = int(media.get("size_bytes") or 0)
    if width <= 0 or height <= 0:
        raise GapError("media width/height must be positive")
    long_edge = max(width, height)
    within_hd = (long_edge <= HD_PHOTO_MAX_EDGE if kind == "photo"
                 else height <= HD_VIDEO_MAX_HEIGHT)
    if quality == "standard":
        plan = {"send_as": kind, "quality": "standard",
                "re_encoded": True, "hd": False,
                "original_quality": False}
    elif within_hd:
        plan = {"send_as": kind, "quality": quality,
                "re_encoded": False, "hd": True,
                "original_quality": quality == "original"}
    else:
        plan = {"send_as": "document", "quality": "original",
                "re_encoded": False, "hd": False,
                "original_quality": True,
                "why": "beyond the HD envelope; document send "
                       "preserves bytes, inline HD would "
                       "re-encode and lie about it"}
    return {**plan, "kind": kind, "width": width,
            "height": height, "size_bytes": size,
            "bridge_honours_hd": None,   # unprobed, not assumed
            "label": ("HD" if plan["hd"] else
                      "Original (document)"
                      if plan["send_as"] == "document"
                      else "Standard")}


# ---- wa.usernames -----------------------------------------------------

_WA_USERNAME = re.compile(r"^[a-z][a-z0-9._]{2,29}$")


def validate_wa_username(value: Any) -> dict[str, Any]:
    """Handle law for the rolling username surface.  Rules are
    Devon-side parity checks; availability is ``None`` (unknown)
    until a native route can answer -- never invented."""
    name = str(value or "").strip().lstrip("@").lower()
    defects: list[str] = []
    if not _WA_USERNAME.match(name):
        defects.append(
            "username must be 3-30 chars, start with a letter, "
            "letters/digits/dot/underscore only")
    if ".." in name or name.endswith("."):
        defects.append("username dots must not repeat or trail")
    if re.fullmatch(r"[\d._]+", name or " "):
        defects.append("username must not look like a phone "
                       "number")
    return {"username": name, "defects": defects,
            "valid": not defects, "available": None,
            "availability_proven": False}


def audit_jid_assumptions(jids: Sequence[Any]) -> dict[str, Any]:
    """Stale-assumption audit for the username/LID era: which
    identifiers still assume a phone number is the identity."""
    rows: list[dict[str, Any]] = []
    phone = lid = other = 0
    for raw in jids or []:
        jid = str(raw or "").strip()
        if jid.endswith("@s.whatsapp.net"):
            kind, phone = "phone", phone + 1
            risk = ("phone-number identity; breaks when the "
                    "peer hides behind a username/LID")
        elif jid.endswith("@lid"):
            kind, lid = "lid", lid + 1
            risk = "privacy id; never resolve to a phone by guess"
        elif jid.endswith("@g.us"):
            kind, other = "group", other + 1
            risk = ""
        elif jid.endswith("@newsletter"):
            kind, other = "newsletter", other + 1
            risk = ""
        else:
            kind, other = "unknown", other + 1
            risk = "unrecognised domain; treat as opaque"
        rows.append({"jid": jid, "kind": kind, "risk": risk})
    return {"rows": rows, "phone": phone, "lid": lid,
            "other": other,
            "phone_assumption_risk": phone > 0,
            "law": "identity is the JID as given; a username or "
                   "LID is never reverse-mapped to a phone "
                   "number by assumption"}


# ---- wa.encrypted_backup ----------------------------------------------

BACKUP_CHECKS = (
    "encrypted_backup_enabled", "backup_key_saved_offline",
    "recent_backup_completed", "restore_drill_done",
    "storage_account_known",
)


class WhatsAppUnverifiedService:
    """wa.* unverified rows over the bridge seam."""

    def __init__(self, transport: Optional[GapTransport] = None
                 ) -> None:
        self.transport = transport or FakeTransport()
        self._reactions: dict[str, dict[str, Any]] = {}
        self._polls: dict[str, dict[str, Any]] = {}
        self._username_watch: dict[str, dict[str, Any]] = {}
        self._backup: dict[str, dict[str, Any]] = {}

    # sticker reactions
    def send_sticker_reaction(self, tenant_id: str, chat_id: str,
                              target_message_id: str,
                              sticker_id: str, *,
                              remove: bool = False
                              ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = _chat_jid(chat_id)
        target = require_id(target_message_id, "target_message_id")
        sticker = "" if remove else require_id(sticker_id,
                                               "sticker_id")
        resp = _result(self.transport.request(
            "wa.sticker_reaction", {
                "chat_id": chat, "tenant_id": tenant,
                "target_message_id": target,
                "sticker_id": sticker, "removed": remove,
                "shape_unverified": True}))
        rec = {"tenant_id": tenant, "chat_id": chat,
               "target_message_id": target,
               "sticker_id": sticker, "removed": remove,
               "proven": bool(resp.get("id")
                              or resp.get("message_id")),
               "native_proven": False}
        self._reactions[_hash(tenant, chat, target)] = rec
        return {"ok": resp.get("ok") is not False, **rec}

    def record_sticker_reaction(self, tenant_id: str,
                                payload: Any) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        parsed = parse_sticker_reaction(payload)
        if parsed["recognised"]:
            self._reactions[_hash(
                tenant, parsed["target_message_id"],
                parsed["sticker_id"])] = {
                    "tenant_id": tenant, **parsed}
        return {"ok": parsed["recognised"], **parsed}

    # polls
    def send_poll(self, tenant_id: str, chat_id: str, spec: Any
                  ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = _chat_jid(chat_id)
        plan = validate_poll_spec(spec)
        if not plan["valid"]:
            return {"ok": False, "reason": "poll_shape",
                    "defects": plan["defects"], "sent": False}
        resp = _result(self.transport.request("wa.poll_create", {
            "chat_id": chat, "tenant_id": tenant,
            "question": plan["question"],
            "options": plan["options"],
            "selectable_count": plan["selectable_count"],
            "selectable": plan["selectable_count"]}))
        poll_id = str(resp.get("id") or resp.get("message_id")
                      or "")
        if poll_id:
            self._polls[_hash(tenant, poll_id)] = {
                "tenant_id": tenant, "poll_id": poll_id,
                "chat_id": chat, **plan, "votes": {}}
        return {"ok": resp.get("ok") is not False,
                "proven": bool(poll_id), "poll_id": poll_id or None,
                **plan}

    def record_poll_vote(self, tenant_id: str, poll_id: str,
                         payload: Any) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        poll = self._polls.get(_hash(tenant, require_id(
            poll_id, "poll_id")))
        if poll is None:
            return {"ok": False, "reason": "unknown_poll",
                    "detail": "no such poll for this tenant; "
                              "another tenant's poll is unknown"}
        vote = parse_poll_vote(
            payload, option_count=len(poll["options"]),
            selectable_count=poll["selectable_count"])
        if not vote["valid"]:
            return {"ok": False, "reason": "vote_shape",
                    **vote}
        poll["votes"][vote["voter"]] = vote["selected"]
        tally = [0] * len(poll["options"])
        for selected in poll["votes"].values():
            for idx in selected:
                tally[idx] += 1
        return {"ok": True, "tally": tally,
                "voters": len(poll["votes"]),
                "options": poll["options"]}

    # hd media
    def send_hd_media(self, tenant_id: str, chat_id: str,
                      path: str, media: Any, *,
                      quality: str = "hd",
                      caption: str = "") -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = _chat_jid(chat_id)
        plan = hd_media_plan(media, quality=quality)
        resp = _result(self.transport.request("wa.send_media", {
            "chat_id": chat, "tenant_id": tenant,
            "path": require_text(path, "path", max_len=1024),
            "caption": caption[:1024],
            "media_kind": plan["send_as"],
            "quality": plan["quality"], "hd": plan["hd"],
            "original_quality": plan["original_quality"]}))
        return {"ok": resp.get("ok") is not False,
                "proven": bool(resp.get("id")
                               or resp.get("message_id")),
                "plan": plan}

    # usernames
    def watch_username(self, tenant_id: str, username: str
                       ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        checked = validate_wa_username(username)
        if not checked["valid"]:
            return {"ok": False, "reason": "username_shape",
                    **checked}
        key = _hash(tenant, checked["username"])
        self._username_watch[key] = {
            "tenant_id": tenant, **checked,
            "watched_at": time.time()}
        return {"ok": True, "watching": dict(
            self._username_watch[key]), "read_only": True}

    def username_watchlist(self, tenant_id: str
                           ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        rows = [dict(v) for v in self._username_watch.values()
                if v["tenant_id"] == tenant]
        rows.sort(key=lambda r: r["username"])
        return {"ok": True, "watchlist": rows, "read_only": True}

    def claim_username(self, tenant_id: str, username: str
                       ) -> dict[str, Any]:
        _tenant(tenant_id)
        checked = validate_wa_username(username)
        if not checked["valid"]:
            return {"ok": False, "reason": "username_shape",
                    **checked}
        return {"ok": False, "reason": "username_route_unbound",
                "detail": "username claim is a native rollout "
                          "surface; no bridge route is bound, "
                          "the owner claims in their own "
                          "client", "claimed": False,
                **checked}

    # encrypted backup
    def backup_guidance(self, tenant_id: str) -> dict[str, Any]:
        _tenant(tenant_id)
        return {"ok": True, "native": False,
                "checks": list(BACKUP_CHECKS),
                "steps": [
                    "Owner opens WhatsApp Settings > Chats > "
                    "Chat backup in their own client",
                    "Owner enables end-to-end encrypted backup "
                    "and saves the key/password offline",
                    "Devon records attestation only -- never "
                    "the key, never the backup itself"],
                "devon_holds_key": False,
                "backup_exists": None}

    def record_backup_attestation(
            self, tenant_id: str, attestation: Mapping[str, Any]
            ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        if not isinstance(attestation, Mapping):
            raise GapError("attestation must be an object")
        _refuse_secrets(attestation, "wa.encrypted_backup")
        checks = {name: bool(attestation.get(name))
                  for name in BACKUP_CHECKS}
        rec = {"tenant_id": tenant, "checks": checks,
               "complete": all(checks.values()),
               "missing": [k for k, v in checks.items() if not v],
               "attested_at": time.time(),
               "backup_exists": None,
               "note": "owner attestation, not Devon-verified "
                       "backup state"}
        self._backup[tenant] = rec
        return {"ok": True, **rec}

    def backup_status(self, tenant_id: str) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        rec = self._backup.get(tenant)
        if rec is None:
            return {"ok": True, "attested": False,
                    "backup_exists": None,
                    "checks": {name: None
                               for name in BACKUP_CHECKS}}
        return {"ok": True, "attested": True, **rec}

    def restore_drill_plan(self, tenant_id: str
                           ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        status = self.backup_status(tenant)
        return {"ok": True, "tenant_id": tenant,
                "ready": bool(status.get("complete")),
                "drill": [
                    "spare device / fresh install, owner signs "
                    "in themselves",
                    "owner enters backup key in the native "
                    "client only",
                    "verify recent chats + media, then sign "
                    "the spare out",
                    "record drill attestation; a backup never "
                    "restored is a hope, not a backup"],
                "devon_touches_key": False}


# ================================================================ Telegram

# ---- tg.two_step ------------------------------------------------------

def parse_two_step_status(payload: Any) -> dict[str, Any]:
    """Parse MTProto account-password status shape.  The hint
    is masked (it is owner-chosen and often guessable), absence
    is ``None``, and no password field is ever read through."""
    if not isinstance(payload, Mapping):
        raise GapError("two-step status must be an object")
    _refuse_secrets(payload, "tg.two_step")
    has_password = payload.get("has_password")
    if has_password is None:
        has_password = payload.get("two_step_enabled")
    hint = str(payload.get("hint") or "")
    return {
        "enabled": (bool(has_password)
                    if has_password is not None else None),
        "hint_masked": (hint[:1] + "***") if hint else None,
        "has_recovery_email": (
            bool(payload["has_recovery_email"])
            if payload.get("has_recovery_email") is not None
            else None),
        "email_unconfirmed_pattern": (
            str(payload["email_unconfirmed_pattern"])
            if payload.get("email_unconfirmed_pattern") else None),
        "pending_reset_date": payload.get("pending_reset_date"),
        "native_proven": False,
    }


# ---- tg.live_streams ----------------------------------------------------

_LIVE_KINDS = ("live_stream", "livestream", "video_chat",
               "group_call", "rtmp_stream")


def parse_live_stream(payload: Any) -> dict[str, Any]:
    """Recognise a livestream/video-chat intake shape.  Viewer
    counts absence stays ``None``; RTMP keys are refused
    unread; ordinary video messages are never upgraded."""
    if not isinstance(payload, Mapping):
        raise GapError("live stream payload must be an object")
    _refuse_secrets(payload, "tg.live_streams")
    kind = str(payload.get("kind") or payload.get("type")
               or "").strip().lower()
    stream = payload.get("live_stream") or payload.get(
        "video_chat") or payload.get("group_call")
    if isinstance(stream, Mapping):
        kind = kind or "live_stream"
        merged = {**dict(stream), **{k: v for k, v in
                                     payload.items()
                                     if k not in ("live_stream",
                                                  "video_chat",
                                                  "group_call")}}
    else:
        merged = dict(payload)
    if kind not in _LIVE_KINDS:
        return {"recognised": False,
                "reason": "no livestream shape present; "
                          "ordinary video is not a stream"}
    viewers = merged.get("viewer_count")
    if viewers is None:
        viewers = merged.get("participants_count")
    return {
        "recognised": True, "kind": kind,
        "title": str(merged.get("title") or "")[:128],
        "chat_id": str(merged.get("chat_id") or ""),
        "live": bool(merged.get("live")
                     or merged.get("active")),
        "scheduled_at": merged.get("scheduled_at"),
        "viewer_count": (int(viewers)
                         if isinstance(viewers, int)
                         and not isinstance(viewers, bool)
                         else None),
        "rtmp_ingest": bool(merged.get("rtmp")),
        "native_proven": False,
    }


# ---- tg.newer_platform_bets ---------------------------------------------

NEWER_BETS: dict[str, dict[str, Any]] = {
    "passkeys": {
        "surface": "native account surface (rolling)",
        "devon_role": "guidance + attestation; enrolment is "
                      "the owner's client act",
        "radar": "MTProto passkey constructors / Bot API fields",
        "never": "Devon never creates, stores, or replays a "
                 "passkey credential"},
    "age_verification": {
        "surface": "native account/platform surface (rolling)",
        "devon_role": "recognition + owner guidance; identity "
                      "documents never transit Devon",
        "radar": "age-verify flow shape + jurisdiction scope",
        "never": "Devon never collects identity documents or "
                 "biometrics for verification"},
    "cocoon": {
        "surface": "Telegram AI compute network (rolling)",
        "devon_role": "radar-watch + capability comparison "
                      "against Devon's own compute lanes",
        "radar": "Cocoon API/route shape + pricing surface",
        "never": "no compute is claimed routed to Cocoon "
                 "until a route is bound and proven"},
}


class TelegramUnverifiedService:
    """tg.* unverified rows over the bot seam."""

    def __init__(self, transport: Optional[GapTransport] = None
                 ) -> None:
        self.transport = transport or FakeTransport()
        self._two_step: dict[str, dict[str, Any]] = {}
        self._streams: dict[str, dict[str, Any]] = {}
        self._bets: dict[str, dict[str, Any]] = {}

    # two-step
    def record_two_step_status(self, tenant_id: str,
                               payload: Any) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        status = parse_two_step_status(payload)
        self._two_step[tenant] = {"tenant_id": tenant, **status,
                                  "recorded_at": time.time()}
        return {"ok": True, **self._two_step[tenant]}

    def two_step_status(self, tenant_id: str) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        rec = self._two_step.get(tenant)
        if rec is None:
            return {"ok": True, "recorded": False,
                    "enabled": None}
        return {"ok": True, "recorded": True, **rec}

    def two_step_guidance(self, tenant_id: str) -> dict[str, Any]:
        _tenant(tenant_id)
        return {"ok": True, "native": False,
                "steps": [
                    "Owner opens Telegram Settings > Privacy "
                    "and Security > Two-Step Verification",
                    "Owner sets the password + recovery email "
                    "in their own client",
                    "Devon records status only -- the password "
                    "never transits Devon, ever"],
                "devon_holds_password": False,
                "automated": False}

    def set_two_step(self, tenant_id: str, **kwargs: Any
                     ) -> dict[str, Any]:
        _tenant(tenant_id)
        _refuse_secrets(kwargs, "tg.two_step")
        return {"ok": False, "reason": "owner_client_only",
                "detail": "two-step changes are the owner's "
                          "client act; Devon guides and "
                          "records status, it does not set "
                          "account passwords",
                "changed": False}

    # live streams
    def record_live_stream(self, tenant_id: str, payload: Any
                           ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        parsed = parse_live_stream(payload)
        if parsed["recognised"]:
            key = _hash(tenant, parsed["chat_id"],
                        parsed["title"])
            self._streams[key] = {"tenant_id": tenant, **parsed}
        return {"ok": parsed["recognised"], **parsed}

    def announce_live_stream(self, tenant_id: str, chat_id: Any,
                             title: str, *,
                             scheduled_at: Any = None
                             ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        chat = require_id(chat_id, "chat_id")
        name = require_text(title, "title", max_len=128)
        when = (f" Scheduled: {scheduled_at}."
                if scheduled_at else "")
        resp = _result(self.transport.request("sendMessage", {
            "chat_id": chat, "tenant_id": tenant,
            "text": f"🔴 Live stream: {name}.{when} "
                    "Tap the live banner in the chat to join.",
            "live_stream_announce": True}))
        return {"ok": resp.get("ok") is not False,
                "proven": bool(resp.get("id")
                               or resp.get("message_id")),
                "title": name, "scheduled_at": scheduled_at}

    def start_live_stream(self, tenant_id: str, chat_id: Any,
                          **kwargs: Any) -> dict[str, Any]:
        _tenant(tenant_id)
        require_id(chat_id, "chat_id")
        _refuse_secrets(kwargs, "tg.live_streams")
        return {"ok": False, "reason": "mtproto_route_unbound",
                "detail": "starting a livestream is an "
                          "MTProto/RTMP owner act; the bot "
                          "route cannot start one and Devon "
                          "will not fake a live banner",
                "started": False}

    # newer bets
    def newer_bets_radar(self, tenant_id: str) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        rows = []
        for name, bet in NEWER_BETS.items():
            rec = self._bets.get(_hash(tenant, name))
            rows.append({"bet": name, **bet,
                         "attested": bool(rec),
                         "route_bound": False})
        return {"ok": True, "bets": rows,
                "law": "each bet splits into its own catalog "
                       "row when a route shape is verifiable; "
                       "until then guidance + radar only"}

    def record_bet_attestation(self, tenant_id: str, bet: str,
                               attestation: Mapping[str, Any]
                               ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        if bet not in NEWER_BETS:
            raise GapError(f"unknown bet {bet!r}; known: "
                           + ", ".join(sorted(NEWER_BETS)))
        if not isinstance(attestation, Mapping):
            raise GapError("attestation must be an object")
        _refuse_secrets(attestation, f"tg.newer_platform_bets:"
                                     f"{bet}")
        rec = {"tenant_id": tenant, "bet": bet,
               "owner_enrolled": bool(
                   attestation.get("owner_enrolled")),
               "attested_at": time.time(),
               "route_bound": False,
               "note": "owner attestation, not Devon-verified "
                       "enrolment"}
        self._bets[_hash(tenant, bet)] = rec
        return {"ok": True, **rec}


# ================================================================ assembly

@dataclass
class UnverifiedServices:
    whatsapp: WhatsAppUnverifiedService
    telegram: TelegramUnverifiedService
    wiring: tuple[UnverifiedWiring, ...] = UNVERIFIED_WIRING


def build_unverified_services(
        whatsapp: Optional[GapTransport] = None,
        telegram: Optional[GapTransport] = None,
        **ports: Any) -> UnverifiedServices:
    """Fake by default: constructing/exercising sends nothing."""
    return UnverifiedServices(
        whatsapp=WhatsAppUnverifiedService(whatsapp),
        telegram=TelegramUnverifiedService(telegram))
