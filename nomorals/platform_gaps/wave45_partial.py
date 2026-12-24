"""Wave-45 platform completions: the next ten partial rows.

Wave 44 left 18 partials, all described as guidance /
recognition / owner-client surfaces.  Re-reading each row's
remedy, ten of them were missing a *code* leg Devon can supply
honestly -- a render leg that was only a plan, a payment-evidence
intake that was only a grant, an availability/claim route with
no bound shape, a monoforum queue with no intake dedupe or
reply-routing verification, a recognition surface with no
reviewed Devon-labelled lifecycle behind it:

* WhatsApp: sticker/text annotations (render -> send), channel
  stats (snapshot history/trend + injected native-insights leg),
  channel monetization (verified payment-evidence intake with
  replay dedupe -> grant/entitlement/revoke), usernames
  (availability + owner-confirmed claim over an injected leg,
  verify-after-claim, LID-only mapping), avatar (persona sticker
  render leg -> register -> send, intake dedupe).
* Telegram: live stories (injected MTProto live-story leg,
  announce, intake), direct-messages channel (monoforum update
  intake with dedupe -> triage -> routed reply -> report),
  fact-check (native label intake + owner-reviewed Devon label
  lifecycle; native apply still refuses, never auto-applied).
* Discord: message effects (injected native-effect leg with
  echo verification, labelled reaction fallback), Clyde / AI
  surface (mention -> injected LLM -> Devon-labelled reply,
  deduped; never sent as Clyde).

Honesty law unchanged: injected legs are deployment bindings,
unbound legs refuse by name and never fake success, Devon
equivalents stay labelled (``native_*`` False where the native
surface is not what ran), shape-unverified intakes stay labelled
``shape_unverified``, and nothing here has run live.  The eight
rows whose missing leg is genuinely an owner-client / account
surface (passkeys, chat lock, encrypted backup, Passport
decrypt, two-step set, newer platform bets, Quests/Orbs claims,
Family Center) stay ``partial`` in the catalog and are named in
docs/WAVE45_PLATFORM.md.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Callable, Mapping, Optional, Sequence

from .common import FakeTransport, GapError, GapTransport, require_id, require_text, response_id
from .next_partial import NATIVE_INSIGHTS_ABSENT, WhatsAppNextService
from .remaining import (DiscordRemainingGapService,
                        TelegramRemainingGapService,
                        WhatsAppRemainingGapService, parse_avatar_message,
                        parse_clyde_message, parse_live_story,
                        parse_message_effect, parse_monoforum_chat)
from .telegram_more import TelegramExtendedGapService, parse_fact_check
from .unverified_partial import (WhatsAppUnverifiedService,
                                 audit_jid_assumptions,
                                 validate_wa_username)
from .whatsapp_more import (Annotation, ChannelTier,
                            WhatsAppExtendedGapService)

__all__ = [
    "WAVE45_FEATURES", "WAVE45_STILL_PARTIAL",
    "WhatsAppWave45Service", "TelegramWave45Service",
    "DiscordWave45Service", "parse_monoforum_update",
    "parse_channel_insights", "build_wave45_services",
]

WAVE45_FEATURES = (
    "wa.sticker_annotations", "wa.channel_stats",
    "wa.channel_monetization", "wa.usernames", "wa.avatar",
    "tg.live_stories", "tg.direct_messages_channel",
    "tg.fact_check", "dc.message_effects", "dc.clyde_ai")

#: Owner-client / account-surface rows: no honest code leg exists
#: yet, so they stay partial by name (see module docstring).
WAVE45_STILL_PARTIAL = (
    "wa.chat_lock", "wa.passkeys", "wa.encrypted_backup",
    "tg.passport", "tg.two_step", "tg.newer_platform_bets",
    "dc.quests_orbs", "dc.family_center")

_SECRET_KEYS = ("password", "token", "secret", "private_key",
                "backup_key", "stream_key")


def _tenant(value: Any) -> str:
    return require_text(value, "tenant_id", max_len=128)


def _hash(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:16]


def _refuse_secrets(payload: Mapping[str, Any], surface: str) -> None:
    for key in payload:
        if any(s in str(key).lower() for s in _SECRET_KEYS) \
                and payload.get(key):
            raise GapError(
                f"{surface}: {key!r} refused unread -- secrets "
                "never transit Devon")


def _result(resp: Any) -> dict[str, Any]:
    return resp if isinstance(resp, dict) else {}


def _count(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if value >= 0 else None


# ================================================================ WhatsApp

def parse_channel_insights(payload: Any) -> dict[str, Any]:
    """Native-insights leg payload -> only fields actually present.

    Absent fields stay absent by name; nothing is estimated from
    follower/post counts.
    """
    raw = payload if isinstance(payload, Mapping) else {}
    insights: dict[str, Any] = {}
    for name in NATIVE_INSIGHTS_ABSENT:
        value = raw.get(name)
        if name == "top_posts_by_reach":
            if isinstance(value, (list, tuple)):
                insights[name] = [
                    {"server_id": str(r.get("server_id")
                                      or r.get("id") or ""),
                     "reach": _count(r.get("reach"))}
                    for r in value if isinstance(r, Mapping)][:20]
        elif _count(value) is not None:
            insights[name] = _count(value)
    return {"insights": insights,
            "insights_absent": [n for n in NATIVE_INSIGHTS_ABSENT
                                if n not in insights],
            "native_insights": bool(insights)}


class WhatsAppWave45Service:
    """wa.* wave-45 rows, composing the earlier WA services."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, renderer: Optional[Callable] = None,
                 payment_verifier: Optional[Callable] = None,
                 insights_leg: Optional[Callable] = None,
                 username_leg: Optional[Any] = None) -> None:
        self.transport = transport or FakeTransport()
        self.renderer = renderer
        self.payment_verifier = payment_verifier
        self.insights_leg = insights_leg
        self.username_leg = username_leg
        self.extended = WhatsAppExtendedGapService(self.transport)
        self.next = WhatsAppNextService(self.transport)
        self.remaining = WhatsAppRemainingGapService(self.transport)
        self.unverified = WhatsAppUnverifiedService(self.transport)
        self._stats_history: dict[str, list[dict[str, Any]]] = {}
        self._evidence_seen: dict[str, dict[str, Any]] = {}
        self._username_map: dict[str, dict[str, Any]] = {}
        self._avatar_seen: set[str] = set()

    # -- wa.sticker_annotations --------------------------------------
    def render_and_send_annotated(
            self, tenant_id: str, chat_id: str, media_path: str,
            annotations: Sequence[Any], output_path: str, *,
            caption: str = "") -> dict[str, Any]:
        """Plan -> injected render leg -> annotated send.

        The plan was wave-32 code; the missing leg was executing
        it.  An unbound renderer refuses by name instead of
        sending a path that was never rendered.  Annotations are
        burned into the media Devon-side: ``native_annotation``
        stays False, native annotation metadata is never claimed.
        """
        _tenant(tenant_id)
        checked = [a if isinstance(a, Annotation)
                   else Annotation(**dict(a)) for a in annotations]
        plan = self.extended.annotation_plan(
            media_path, checked, output_path)
        if self.renderer is None:
            return {"ok": False, "reason": "renderer_unbound",
                    "detail": "bind a render leg (ffmpeg runner); "
                              "an annotation plan is not media",
                    "plan": plan, "sent": False,
                    "native_annotation": False}
        rendered = self.renderer(plan["argv"], plan["output_path"])
        if isinstance(rendered, Mapping) \
                and rendered.get("ok") is False:
            return {"ok": False, "reason": "render_failed",
                    "plan": plan, "sent": False,
                    "native_annotation": False}
        out = self.extended.send_annotated_media(
            chat_id, plan, caption=caption)
        return {**out, "rendered": True,
                "annotations": len(checked),
                "native_annotation": False,
                "label": "Devon-rendered annotations, not native "
                         "composer metadata"}

    # -- wa.channel_stats --------------------------------------------
    def channel_stats_report(self, tenant_id: str, chat_id: str, *,
                             post_limit: int = 20,
                             now: Optional[float] = None
                             ) -> dict[str, Any]:
        """Honest counts + snapshot trend + injected insights leg.

        Counts ride the bridge verbs (wave-36).  Each successful
        read is snapshotted per tenant+channel so growth is a
        measured delta between real reads, never an estimate.
        Native insights come only from the injected leg; unbound,
        they stay absent by name.
        """
        tenant = _tenant(tenant_id)
        now = time.time() if now is None else now
        stats = self.next.channel_stats(chat_id,
                                        post_limit=post_limit)
        if not stats.get("ok"):
            return {**stats, "trend": None}
        key = _hash(tenant, stats["chat_id"])
        history = self._stats_history.setdefault(key, [])
        previous = history[-1] if history else None
        snapshot = {"at": now, "followers": stats.get("followers"),
                    "post_views_total": stats.get("post_views_total"),
                    "posts_sampled": stats.get("posts_sampled")}
        history.append(snapshot)
        trend = None
        if previous is not None:
            def delta(name: str) -> Optional[int]:
                cur, prev = snapshot.get(name), previous.get(name)
                if cur is None or prev is None:
                    return None
                return int(cur) - int(prev)
            trend = {"since": previous["at"],
                     "followers_delta": delta("followers"),
                     "post_views_delta": delta("post_views_total"),
                     "snapshots": len(history)}
        if self.insights_leg is None:
            insights = {"insights": {},
                        "insights_absent":
                            list(NATIVE_INSIGHTS_ABSENT),
                        "native_insights": False,
                        "insights_reason": "insights_leg_unbound"}
        else:
            insights = parse_channel_insights(
                self.insights_leg(stats["chat_id"]))
        return {**stats, **insights, "trend": trend,
                "snapshot_at": now}

    def channel_stats_history(self, tenant_id: str, chat_id: str
                              ) -> list[dict[str, Any]]:
        key = _hash(_tenant(tenant_id), chat_id)
        return [dict(s) for s in self._stats_history.get(key, [])]

    # -- wa.channel_monetization -------------------------------------
    def create_tier(self, tier: ChannelTier) -> ChannelTier:
        return self.extended.create_tier(tier)

    def intake_payment_evidence(
            self, tenant_id: str, member_id: str, channel_id: str,
            tier_name: str, *, evidence: Mapping[str, Any],
            now: Optional[float] = None) -> dict[str, Any]:
        """Verified payment-evidence intake -> subscription grant.

        Wave 32 could grant against a bare evidence ref; the
        missing leg was verifying that evidence.  The injected
        verifier (payment provider / receipt checker) must confirm
        amount, currency and member against the tier, and each
        evidence ref grants exactly once -- a replayed receipt
        never extends a subscription twice.  Devon still never
        charges and never claims a native subscription.
        """
        tenant = _tenant(tenant_id)
        _refuse_secrets(evidence, "wa.channel_monetization")
        ref = require_text(evidence.get("ref")
                           or evidence.get("evidence_ref"),
                           "evidence ref", max_len=128)
        tier = self.extended.tiers.get((channel_id, tier_name))
        if tier is None:
            raise GapError(f"no tier {tier_name!r} on {channel_id}")
        seen_key = _hash(tenant, ref)
        if seen_key in self._evidence_seen:
            return {"ok": False, "reason": "evidence_replayed",
                    "duplicate": True, "granted": False,
                    "native_subscription": False,
                    **self._evidence_seen[seen_key]}
        if self.payment_verifier is None:
            return {"ok": False,
                    "reason": "payment_verifier_unbound",
                    "detail": "bind a payment-evidence verifier; "
                              "an unverified receipt grants "
                              "nothing", "granted": False,
                    "native_subscription": False}
        verdict = _result(self.payment_verifier({
            "ref": ref, "member_id": str(member_id),
            "channel_id": channel_id, "tier": tier_name,
            "expected_amount_minor": tier.price_minor,
            "expected_currency": tier.currency}))
        problems = []
        if verdict.get("ok") is not True:
            problems.append("verifier did not confirm payment")
        if _count(verdict.get("amount_minor")) != tier.price_minor:
            problems.append("amount does not match tier price")
        if str(verdict.get("currency") or "").upper() \
                != tier.currency:
            problems.append("currency does not match tier")
        if verdict.get("member_id") not in (None, str(member_id)):
            problems.append("evidence belongs to another member")
        if problems:
            return {"ok": False, "reason": "evidence_rejected",
                    "problems": problems, "granted": False,
                    "native_subscription": False}
        sub = self.extended.grant_subscription(
            member_id, channel_id, tier_name,
            payment_evidence_ref=ref, now=now)
        record = {"member_id": sub.member_id,
                  "channel_id": channel_id, "tier": tier_name,
                  "expires_at": sub.expires_at}
        self._evidence_seen[seen_key] = record
        return {"ok": True, "granted": True, "duplicate": False,
                "native_subscription": False,
                "label": "Devon paid-channel gating on verified "
                         "external payment; not a native "
                         "WhatsApp subscription",
                **record}

    def entitlement(self, member_id: str, channel_id: str, *,
                    now: Optional[float] = None) -> dict[str, Any]:
        return self.extended.entitlement(member_id, channel_id,
                                         now=now)

    def revoke_subscription(self, member_id: str,
                            channel_id: str) -> bool:
        return self.extended.revoke_subscription(member_id,
                                                 channel_id)

    # -- wa.usernames --------------------------------------------------
    def check_username(self, tenant_id: str, username: str
                       ) -> dict[str, Any]:
        """Handle law + injected availability leg.

        Availability is the leg's answer or ``None`` (unknown) --
        never invented.  Watching stays available either way.
        """
        _tenant(tenant_id)
        checked = validate_wa_username(username)
        if not checked["valid"]:
            return {"ok": False, "reason": "username_shape",
                    **checked}
        if self.username_leg is None:
            return {"ok": False, "reason": "username_leg_unbound",
                    "detail": "no bridge username route is bound; "
                              "availability unknown, watchlist "
                              "still works", **checked}
        verdict = _result(self.username_leg.check(
            checked["username"]))
        available = verdict.get("available")
        return {"ok": True, "username": checked["username"],
                "valid": True, "defects": [],
                "available": (bool(available)
                              if isinstance(available, bool)
                              else None),
                "availability_proven": isinstance(available, bool)}

    def claim_username_bound(self, tenant_id: str, username: str, *,
                             owner_confirmed: bool = False
                             ) -> dict[str, Any]:
        """Owner-confirmed claim over the injected leg, verified
        by re-reading the current username after the write.  The
        recorded mapping is username -> LID only; a phone number
        is never stored or reverse-mapped."""
        tenant = _tenant(tenant_id)
        checked = validate_wa_username(username)
        if not checked["valid"]:
            return {"ok": False, "reason": "username_shape",
                    "claimed": False, **checked}
        if not owner_confirmed:
            return {"ok": False, "reason": "owner_confirmation_owed",
                    "claimed": False,
                    "detail": "claiming a username is an account "
                              "act; the owner confirms first"}
        if self.username_leg is None:
            # Wave-39 refusal, kept: unbound never fakes a claim.
            return self.unverified.claim_username(
                tenant, checked["username"])
        verdict = _result(self.username_leg.claim(
            checked["username"]))
        if verdict.get("ok") is False:
            return {"ok": False, "reason": "claim_refused",
                    "claimed": False,
                    "error": str(verdict.get("error") or "")}
        current = _result(self.username_leg.current())
        if str(current.get("username") or "").lower() \
                != checked["username"]:
            return {"ok": False, "reason": "verify_after_claim_failed",
                    "claimed": False,
                    "detail": "re-read does not show the claimed "
                              "username; not recorded as claimed"}
        lid = str(current.get("lid") or verdict.get("lid") or "")
        record = {"tenant_id": tenant,
                  "username": checked["username"],
                  "lid": lid or None, "phone_stored": False,
                  "claimed_at": time.time()}
        self._username_map[_hash(tenant, checked["username"])] = \
            record
        return {"ok": True, "claimed": True, "verified": True,
                **record}

    def resolve_username(self, tenant_id: str, username: str
                         ) -> dict[str, Any]:
        """Username -> LID from claimed mappings only.  Unknown
        usernames resolve to ``None``, never to a guessed phone."""
        tenant = _tenant(tenant_id)
        name = str(username or "").strip().lstrip("@").lower()
        record = self._username_map.get(_hash(tenant, name))
        return {"username": name,
                "lid": record["lid"] if record else None,
                "phone": None,
                "audit": audit_jid_assumptions(
                    [record["lid"]] if record and record["lid"]
                    else [])}

    # -- wa.avatar -----------------------------------------------------
    def render_persona_stickers(
            self, tenant_id: str, name: str, *, base_path: str,
            emotions: Sequence[str], description: str = "",
            traits: Optional[list[str]] = None) -> dict[str, Any]:
        """Render leg -> persona card with a sticker per emotion.

        The Devon persona surface is the labelled equivalent of
        the Meta avatar surface; the missing leg was producing
        the stickers.  Unbound renderer refuses -- a persona card
        pointing at unrendered paths is not an avatar surface.
        """
        _tenant(tenant_id)
        if not emotions or len(emotions) > 24:
            raise GapError("persona render needs 1..24 emotions")
        if self.renderer is None:
            return {"ok": False, "reason": "renderer_unbound",
                    "detail": "bind an avatar/persona render leg",
                    "registered": False, "native_avatar": False}
        stickers: dict[str, str] = {}
        for emotion in emotions:
            label = require_text(emotion, "emotion", max_len=32)
            rendered = self.renderer(
                ["persona-sticker", base_path, label],
                f"persona/{name}/{label}.webp")
            if isinstance(rendered, Mapping) \
                    and rendered.get("ok") is False:
                return {"ok": False, "reason": "render_failed",
                        "emotion": label, "registered": False,
                        "native_avatar": False}
            stickers[label] = str(
                rendered.get("path") if isinstance(rendered, Mapping)
                else rendered or f"persona/{name}/{label}.webp")
        card = self.remaining.register_persona(
            name, description=description, traits=traits,
            stickers=stickers)
        return {"ok": True, "registered": True, "persona": card,
                "native_avatar": False,
                "label": "Devon persona surface, not a Meta avatar"}

    def send_avatar_sticker(self, chat_id: Any, persona: str, *,
                            emotion: str) -> dict[str, Any]:
        return self.remaining.send_avatar_sticker(
            chat_id, persona, emotion=emotion)

    def record_avatar_message(self, tenant_id: str,
                              message: dict[str, Any]
                              ) -> Optional[dict[str, Any]]:
        """Native avatar/Meta-AI intake, deduped per tenant."""
        tenant = _tenant(tenant_id)
        parsed = parse_avatar_message(message)
        if parsed is None:
            return None
        key = _hash(tenant, parsed.get("message_id"),
                    parsed.get("kind"))
        if key in self._avatar_seen:
            return {**parsed, "duplicate": True}
        self._avatar_seen.add(key)
        self.remaining.avatar_sightings.append(parsed)
        return {**parsed, "duplicate": False}


# ================================================================ Telegram

def parse_monoforum_update(update: Any) -> Optional[dict[str, Any]]:
    """Monoforum (direct-messages channel) update -> intake row.

    A non-monoforum chat or a message-less update returns None:
    ordinary channel posts are never upgraded into direct
    messages.
    """
    if not isinstance(update, Mapping):
        return None
    message = update.get("message") or update.get("channel_post") \
        or update
    if not isinstance(message, Mapping):
        return None
    chat = message.get("chat")
    parsed_chat = parse_monoforum_chat(
        chat if isinstance(chat, dict) else {})
    if parsed_chat is None:
        return None
    sender = message.get("from") or {}
    text = str(message.get("text") or message.get("caption") or "")
    if not text.strip():
        return None
    return {"channel_id": parsed_chat["chat_id"],
            "channel_title": parsed_chat["title"],
            "message_id": str(message.get("message_id")
                              or message.get("id") or ""),
            "sender": str(sender.get("id")
                          or sender.get("username") or "")
            if isinstance(sender, Mapping) else "",
            "text": text[:4096],
            "native_direct_messages_channel": True,
            "shape_unverified": True}


class TelegramWave45Service:
    """tg.* wave-45 rows, composing the earlier TG services."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, live_story_leg: Optional[Any] = None) -> None:
        self.transport = transport or FakeTransport()
        self.live_story_leg = live_story_leg
        self.remaining = TelegramRemainingGapService(self.transport)
        self.extended = TelegramExtendedGapService(self.transport)
        self._live_stories: dict[str, dict[str, Any]] = {}
        self._dm_queue: dict[str, dict[str, Any]] = {}
        self._dm_seen: set[str] = set()
        self._labels: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    # -- tg.live_stories ---------------------------------------------
    def start_live_story_bound(self, tenant_id: str, chat_id: Any, *,
                               title: str) -> dict[str, Any]:
        """Injected MTProto live-story leg -> announce.

        Unbound, this refuses by name and the labelled Devon live
        session (wave-33) remains the equivalent -- Devon never
        fakes native live-story presence.
        """
        tenant = _tenant(tenant_id)
        title = require_text(title, "title", max_len=128)
        if self.live_story_leg is None:
            return {"ok": False, "reason": "live_story_leg_unbound",
                    "detail": "bind the MTProto live-story leg; "
                              "the Devon live session is the "
                              "labelled equivalent meanwhile",
                    "started": False, "native_live_story": False}
        verdict = _result(self.live_story_leg.start(
            require_id(chat_id, "chat_id"), title))
        if verdict.get("ok") is False or not verdict.get("story_id"):
            return {"ok": False, "reason": "live_story_refused",
                    "started": False,
                    "error": str(verdict.get("error") or "")}
        resp = self.transport.request("sendMessage", {
            "chat_id": require_id(chat_id, "chat_id"),
            "text": f"🔴 Live story now: {title}"})
        record = {"tenant_id": tenant,
                  "story_id": str(verdict["story_id"]),
                  "chat_id": require_id(chat_id, "chat_id"),
                  "title": title, "state": "live",
                  "viewers": _count(verdict.get("viewers")),
                  "started_at": time.time(), "ended_at": None,
                  "announce_message_id": response_id(resp),
                  "native_live_story": True,
                  "shape_unverified": True}
        self._live_stories[_hash(tenant, record["story_id"])] = \
            record
        return {"ok": True, "started": True, **record}

    def stop_live_story(self, tenant_id: str, story_id: str
                        ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        record = self._live_stories.get(_hash(tenant, story_id))
        if record is None:
            raise GapError(f"unknown live story {story_id!r}")
        if record["state"] == "ended":
            return {"ok": False, "reason": "already_ended",
                    **record}
        if self.live_story_leg is None:
            return {"ok": False, "reason": "live_story_leg_unbound",
                    "ended": False, **record}
        verdict = _result(self.live_story_leg.stop(str(story_id)))
        if verdict.get("ok") is False:
            return {"ok": False, "reason": "live_story_refused",
                    "ended": False,
                    "error": str(verdict.get("error") or "")}
        record["state"] = "ended"
        record["ended_at"] = time.time()
        if _count(verdict.get("viewers")) is not None:
            record["viewers"] = _count(verdict.get("viewers"))
        return {"ok": True, "ended": True, **record}

    def record_live_story(self, tenant_id: str,
                          payload: dict[str, Any]
                          ) -> Optional[dict[str, Any]]:
        """Native live-story intake: deduped, viewer updates fold
        into the known story instead of spawning sightings."""
        tenant = _tenant(tenant_id)
        parsed = parse_live_story(payload)
        if parsed is None:
            return None
        key = _hash(tenant, parsed.get("story_id"))
        known = self._live_stories.get(key)
        if known is not None:
            if _count(parsed.get("viewers")) is not None:
                known["viewers"] = _count(parsed.get("viewers"))
            return {**known, "duplicate": True}
        record = {"tenant_id": tenant, **parsed, "state": "live",
                  "seen_at": time.time()}
        self._live_stories[key] = record
        return {**record, "duplicate": False}

    # -- tg.direct_messages_channel ----------------------------------
    def ingest_direct_message(self, tenant_id: str, update: Any, *,
                              now: Optional[float] = None
                              ) -> dict[str, Any]:
        """Monoforum update intake with exactly-once queueing."""
        tenant = _tenant(tenant_id)
        parsed = parse_monoforum_update(update)
        if parsed is None:
            return {"ok": False, "reason": "not_monoforum_message",
                    "queued": False}
        seen_key = _hash(tenant, parsed["channel_id"],
                         parsed["message_id"])
        if parsed["message_id"] and seen_key in self._dm_seen:
            return {"ok": True, "duplicate": True, "queued": False,
                    **parsed}
        self._dm_seen.add(seen_key)
        record = {"id": self._next_id("dm"), "tenant_id": tenant,
                  **parsed, "state": "new", "assignee": "",
                  "received_at": time.time() if now is None else now,
                  "replies": 0}
        self._dm_queue[record["id"]] = record
        return {"ok": True, "duplicate": False, "queued": True,
                **record}

    def triage_direct_message(self, msg_id: str, *,
                              assignee: str = "",
                              state: str = "triaged"
                              ) -> dict[str, Any]:
        record = self._dm_queue.get(msg_id)
        if record is None:
            raise GapError(f"unknown direct message {msg_id!r}")
        if state not in ("triaged", "closed"):
            raise GapError("triage state must be triaged|closed "
                           "(replied is set by replying)")
        if record["state"] == "closed":
            raise GapError(f"direct message {msg_id!r} is closed")
        record["state"] = state
        if assignee:
            record["assignee"] = require_text(
                assignee, "assignee", max_len=128)
        return dict(record)

    def reply_direct_message(self, msg_id: str, *, text: str
                             ) -> dict[str, Any]:
        """Routed reply: Bot API sendMessage to the monoforum
        chat, threaded to the originating message id."""
        record = self._dm_queue.get(msg_id)
        if record is None:
            raise GapError(f"unknown direct message {msg_id!r}")
        if record["state"] == "closed":
            raise GapError(f"direct message {msg_id!r} is closed")
        payload: dict[str, Any] = {
            "chat_id": record["channel_id"],
            "text": require_text(text, "text", max_len=4096)}
        if record["message_id"].isdigit():
            payload["reply_to_message_id"] = \
                int(record["message_id"])
        resp = self.transport.request("sendMessage", payload)
        record["state"] = "replied"
        record["replies"] += 1
        return {**record, "reply_message_id": response_id(resp),
                "routed_to": record["channel_id"],
                "label": "Bot API reply routed to monoforum "
                         "chat; live routing proof owed"}

    def direct_message_report(self, tenant_id: str, *,
                              now: Optional[float] = None
                              ) -> dict[str, Any]:
        tenant = _tenant(tenant_id)
        now = time.time() if now is None else now
        rows = [r for r in self._dm_queue.values()
                if r["tenant_id"] == tenant]
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["state"]] = counts.get(row["state"], 0) + 1
        unanswered = [r for r in rows
                      if r["state"] in ("new", "triaged")]
        oldest = min((r["received_at"] for r in unanswered),
                     default=None)
        return {"tenant_id": tenant, "counts": counts,
                "total": len(rows),
                "unanswered": len(unanswered),
                "oldest_unanswered_age_s":
                    (now - oldest) if oldest is not None else None,
                "shape_unverified": True}

    # -- tg.fact_check -------------------------------------------------
    def record_fact_check(self, tenant_id: str,
                          message: dict[str, Any]
                          ) -> Optional[dict[str, Any]]:
        """Native label intake (recognition, as before)."""
        _tenant(tenant_id)
        sighting = self.extended.record_fact_check(message)
        return sighting

    def propose_devon_label(self, tenant_id: str, chat_id: Any,
                            message_id: Any, *, text: str,
                            source: str, proposer: str
                            ) -> dict[str, Any]:
        """Propose a Devon fact-check label for owner review.

        Devon labels are a reviewed, sourced, Devon-labelled
        reply -- never the native platform label, and never
        auto-applied: a second person must approve.
        """
        tenant = _tenant(tenant_id)
        record = {"id": self._next_id("label"), "tenant_id": tenant,
                  "chat_id": require_id(chat_id, "chat_id"),
                  "message_id": require_id(message_id, "message_id"),
                  "text": require_text(text, "label text",
                                       max_len=512),
                  "source": require_text(source, "source",
                                         max_len=512),
                  "proposer": require_text(proposer, "proposer",
                                           max_len=128),
                  "state": "proposed", "approver": "",
                  "native_fact_check": False,
                  "auto_applied": False}
        self._labels[record["id"]] = record
        return dict(record)

    def approve_and_send_label(self, label_id: str, *,
                               approver: str) -> dict[str, Any]:
        record = self._labels.get(label_id)
        if record is None:
            raise GapError(f"unknown label {label_id!r}")
        if record["state"] != "proposed":
            return {"ok": False, "reason": f"label_{record['state']}",
                    "sent": False, **record}
        who = require_text(approver, "approver", max_len=128)
        if who == record["proposer"]:
            return {"ok": False, "reason": "self_approval_refused",
                    "detail": "fact-check labels need a second "
                              "reviewer; never auto-applied",
                    "sent": False, **record}
        payload: dict[str, Any] = {
            "chat_id": record["chat_id"],
            "text": (f"Devon fact check (reviewed, not a "
                     f"Telegram label): {record['text']}\n"
                     f"Source: {record['source']}")}
        if record["message_id"].isdigit():
            payload["reply_to_message_id"] = \
                int(record["message_id"])
        resp = self.transport.request("sendMessage", payload)
        record["state"] = "sent"
        record["approver"] = who
        return {"ok": True, "sent": True,
                "label_message_id": response_id(resp), **record}

    def reject_label(self, label_id: str, *, approver: str
                     ) -> dict[str, Any]:
        record = self._labels.get(label_id)
        if record is None:
            raise GapError(f"unknown label {label_id!r}")
        if record["state"] != "proposed":
            return {"ok": False, "reason": f"label_{record['state']}",
                    **record}
        record["state"] = "rejected"
        record["approver"] = require_text(approver, "approver",
                                          max_len=128)
        return {"ok": True, **record}

    def apply_native_fact_check(self, *args: Any, **kwargs: Any
                                ) -> None:
        """Native apply still refuses (wave-32 law kept)."""
        return self.extended.apply_fact_check(*args, **kwargs)


# ================================================================ Discord

class DiscordWave45Service:
    """dc.* wave-45 rows, composing the earlier DC service."""

    def __init__(self, transport: Optional[GapTransport] = None,
                 *, effect_leg: Optional[Callable] = None,
                 llm: Optional[Callable] = None) -> None:
        self.transport = transport or FakeTransport()
        self.effect_leg = effect_leg
        self.llm = llm
        self.remaining = DiscordRemainingGapService(self.transport)
        self._effect_seen: set[str] = set()
        self._answered: dict[str, dict[str, Any]] = {}

    # -- dc.message_effects ------------------------------------------
    def send_message_effect(self, tenant_id: str, channel_id: Any,
                            message_id: Any, *, effect_id: str,
                            emoji_fallback: str = ""
                            ) -> dict[str, Any]:
        """Injected native-effect leg, echo-verified; unbound,
        the labelled reaction equivalent runs instead and says so.
        A leg that does not echo the requested effect is a
        failure, not a success."""
        _tenant(tenant_id)
        effect = require_text(effect_id, "effect_id", max_len=128)
        if self.effect_leg is None:
            if not emoji_fallback:
                return {"ok": False, "reason": "effect_leg_unbound",
                        "detail": "bind the native effect leg or "
                                  "name an emoji for the labelled "
                                  "reaction equivalent",
                        "sent": False,
                        "native_message_effect": False}
            out = self.remaining.send_effect_equivalent(
                channel_id, message_id, emoji=emoji_fallback)
            return {**out, "sent": True, "fallback": True}
        verdict = _result(self.effect_leg(
            require_id(channel_id, "channel_id"),
            require_id(message_id, "message_id"), effect))
        if verdict.get("ok") is False \
                or str(verdict.get("effect_id") or "") != effect:
            return {"ok": False, "reason": "effect_not_echoed",
                    "sent": False, "native_message_effect": False,
                    "error": str(verdict.get("error") or
                                 "leg did not echo effect_id")}
        return {"ok": True, "sent": True, "fallback": False,
                "channel_id": require_id(channel_id, "channel_id"),
                "message_id": require_id(message_id, "message_id"),
                "effect_id": effect,
                "native_message_effect": True,
                "shape_unverified": True}

    def record_message_effect(self, tenant_id: str,
                              message: dict[str, Any]
                              ) -> Optional[dict[str, Any]]:
        tenant = _tenant(tenant_id)
        parsed = parse_message_effect(message)
        if parsed is None:
            return None
        key = _hash(tenant, parsed.get("message_id"),
                    str(parsed.get("effect")))
        if key in self._effect_seen:
            return {**parsed, "duplicate": True}
        self._effect_seen.add(key)
        self.remaining.message_effect_sightings.append(parsed)
        return {**parsed, "duplicate": False}

    # -- dc.clyde_ai ---------------------------------------------------
    def record_clyde_message(self, tenant_id: str,
                             message: dict[str, Any]
                             ) -> Optional[dict[str, Any]]:
        _tenant(tenant_id)
        return self.remaining.record_clyde_message(message)

    def answer_ai_mention(self, tenant_id: str, channel_id: Any, *,
                          text: str, message_id: Any = "",
                          author_id: Any = "") -> dict[str, Any]:
        """Mention -> injected LLM -> Devon-labelled reply.

        Deduped per tenant+channel+message so a redelivered
        mention never double-answers.  Unbound LLM refuses by
        name.  The reply is Devon's surface, never Clyde's.
        """
        tenant = _tenant(tenant_id)
        routed = self.remaining.route_ai_mention(text=text)
        key = _hash(tenant, channel_id, message_id) \
            if str(message_id or "") else ""
        if key and key in self._answered:
            return {**self._answered[key], "duplicate": True}
        if self.llm is None:
            return {"ok": False, "reason": "llm_unbound",
                    "detail": "bind an LLM leg; Devon does not "
                              "fake an AI reply",
                    "sent": False, "native_clyde": False,
                    "surface": "devon"}
        reply = self.llm(routed["text"])
        if isinstance(reply, Mapping):
            reply = reply.get("text") or ""
        reply_text = require_text(reply, "llm reply", max_len=1900)
        out = self.remaining.send_devon_reply(
            channel_id,
            text=f"Devon: {reply_text}")
        record = {"ok": True, "sent": True, "duplicate": False,
                  "author_id": str(author_id or ""),
                  "native_clyde": False, "surface": "devon",
                  "impersonation": False, **out}
        if key:
            self._answered[key] = record
        return record


def build_wave45_services(
        whatsapp: Optional[GapTransport] = None,
        telegram: Optional[GapTransport] = None,
        discord: Optional[GapTransport] = None,
        **legs: Any) -> dict[str, Any]:
    """Assemble the wave-45 services over fake-able transports.

    Legs (all optional deployment bindings): ``renderer``,
    ``payment_verifier``, ``insights_leg``, ``username_leg``,
    ``live_story_leg``, ``effect_leg``, ``llm``.
    """
    return {
        "whatsapp": WhatsAppWave45Service(
            whatsapp,
            renderer=legs.get("renderer"),
            payment_verifier=legs.get("payment_verifier"),
            insights_leg=legs.get("insights_leg"),
            username_leg=legs.get("username_leg")),
        "telegram": TelegramWave45Service(
            telegram, live_story_leg=legs.get("live_story_leg")),
        "discord": DiscordWave45Service(
            discord, effect_leg=legs.get("effect_leg"),
            llm=legs.get("llm")),
        "features": WAVE45_FEATURES,
        "still_partial": WAVE45_STILL_PARTIAL,
    }
