"""WhatsApp gap department, wave 32: the remaining feasible rows.

Status music/collage, sticker/text annotations, channel
monetization gating, WhatsApp Flows, click-to-WhatsApp ads intake,
and chat lock — code-side over the shared fake-able transport.

Honesty labels are part of the API, not decoration:

* Collage/annotation composition is a Devon-side *render plan*
  (ffmpeg argv, never executed here); the composed file then rides
  the bridges' real ``status_send`` / ``send_media`` verbs.  No
  native composer metadata is claimed.
* Channel monetization and chat lock are Devon-side equivalents
  (``native=False`` on every result): entitlement gating and a
  PIN-locked local view.  Neither charges anyone nor claims the
  native app lock / native subscription surface.
* Flows use the real Cloud API interactive-flow message shape and
  are Cloud-route only; companion bridges cannot express them, so
  the bridge translation refuses by name and a Devon form-in-chat
  session is the labelled fallback.
* Click-to-WhatsApp intake records referral attribution from the
  first message; the ``ctwa_clid`` click id is stored only as a
  SHA-256 fingerprint, never raw.

Nothing is live-proofed; catalog rows stay ``partial``.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from .common import (FakeTransport, GapError, GapTransport, require_id,
                     require_text, response_id)

__all__ = ["WhatsAppExtendedGapService", "Annotation", "CollagePlan",
           "ChannelTier", "WhatsAppChannelSubscription", "FlowMessage", "FormField",
           "FormSession", "CtwaReferral", "parse_ctwa_referral",
           "parse_flow_response", "FakeTransport"]

STATUS_CANVAS = (1080, 1920)            # 9:16 status canvas
MAX_COLLAGE_IMAGES = 9
MAX_MUSIC_CLIP_S = 60                   # status video ceiling
ANNOTATION_KINDS = ("text", "emoji", "sticker")
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_PIN = re.compile(r"^\d{4,12}$")
_FLOW_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _path(value: Any, name: str) -> str:
    path = require_text(value, name, max_len=512)
    if "\x00" in path or path.startswith("-"):
        raise GapError(f"{name} must be a plain file path, not a flag")
    return path


def _minor(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GapError(f"{name} must be a non-negative integer "
                       "(minor units; floats never touch money)")
    return value


# ------------------------------------------------- status music / collage

@dataclass(frozen=True)
class CollagePlan:
    """Devon-side status collage/music compose plan (argv only)."""
    images: tuple[str, ...]
    layout: str                          # grid | strip | single
    cells: tuple[dict[str, int], ...]    # x/y/w/h per image on canvas
    output_path: str
    music_path: str = ""
    music_start_s: float = 0.0
    music_duration_s: float = 0.0
    caption: str = ""
    native_composer: bool = False        # Devon-rendered, labelled

    def ffmpeg_argv(self) -> list[str]:
        """Render argv for the media leg; never executed here."""
        argv = ["ffmpeg", "-y"]
        for img in self.images:
            argv += ["-i", img]
        if self.music_path:
            argv += ["-ss", f"{self.music_start_s:g}",
                     "-t", f"{self.music_duration_s:g}",
                     "-i", self.music_path]
        w, h = STATUS_CANVAS
        filters = []
        for i, cell in enumerate(self.cells):
            filters.append(
                f"[{i}:v]scale={cell['w']}:{cell['h']}:"
                "force_original_aspect_ratio=increase,"
                f"crop={cell['w']}:{cell['h']}[c{i}]")
        if len(self.cells) == 1:
            filters.append("[c0]null[out]")
        else:
            layout = "|".join(f"{c['x']}_{c['y']}" for c in self.cells)
            inputs = "".join(f"[c{i}]" for i in range(len(self.cells)))
            filters.append(
                f"{inputs}xstack=inputs={len(self.cells)}:"
                f"layout={layout}:fill=black[out]")
        argv += ["-filter_complex", ";".join(filters),
                 "-map", "[out]"]
        if self.music_path:
            argv += ["-map", f"{len(self.images)}:a",
                     "-c:a", "aac", "-shortest"]
        argv += ["-frames:v", "1", self.output_path] \
            if not self.music_path else [self.output_path]
        return argv

    def summary(self) -> dict[str, Any]:
        return {"kind": "status_collage", "layout": self.layout,
                "images": list(self.images),
                "cells": [dict(c) for c in self.cells],
                "canvas": list(STATUS_CANVAS),
                "music": bool(self.music_path),
                "native_composer": self.native_composer}


def _collage_cells(n: int, layout: str) -> tuple[dict[str, int], ...]:
    w, h = STATUS_CANVAS
    if layout == "single" or n == 1:
        return ({"x": 0, "y": 0, "w": w, "h": h},)
    if layout == "strip":
        ch = h // n
        return tuple({"x": 0, "y": i * ch, "w": w,
                      "h": h - i * ch if i == n - 1 else ch}
                     for i in range(n))
    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    cw, ch = w // cols, h // rows
    cells = []
    for i in range(n):
        r, c = divmod(i, cols)
        cells.append({"x": c * cw, "y": r * ch,
                      "w": w - c * cw if c == cols - 1 else cw,
                      "h": h - r * ch if r == rows - 1 else ch})
    return tuple(cells)


# ------------------------------------------------------- annotations

@dataclass(frozen=True)
class Annotation:
    """One Devon-rendered overlay (sticker_annotations row)."""
    kind: str                            # text | emoji | sticker
    content: str                         # text/emoji, or sticker path
    x: float = 0.5                       # centre, 0..1 of frame
    y: float = 0.5
    scale: float = 1.0
    rotation_deg: float = 0.0
    color: str = "#ffffff"

    def __post_init__(self) -> None:
        if self.kind not in ANNOTATION_KINDS:
            raise GapError(f"annotation kind must be one of "
                           f"{ANNOTATION_KINDS}")
        require_text(self.content, "annotation content", max_len=200)
        for name in ("x", "y"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise GapError(f"annotation {name} must be in [0, 1]")
        if not 0.1 <= self.scale <= 4.0:
            raise GapError("annotation scale must be in [0.1, 4]")
        if not -180.0 <= self.rotation_deg <= 180.0:
            raise GapError("annotation rotation must be in [-180, 180]")
        if not _HEX_COLOR.match(self.color):
            raise GapError("annotation color must be #rrggbb")

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "content": self.content,
                "x": self.x, "y": self.y, "scale": self.scale,
                "rotation_deg": self.rotation_deg, "color": self.color,
                "native_annotation": False}


def _drawtext_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(":", "\\:")
            .replace("'", "\\'").replace("%", "\\%"))


# ------------------------------------------- channel monetization (Devon)

@dataclass(frozen=True)
class ChannelTier:
    channel_id: str
    name: str
    price_minor: int
    currency: str = "USD"
    period_days: int = 30
    perks: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.channel_id, "channel_id")
        require_text(self.name, "tier name", max_len=80)
        _minor(self.price_minor, "price_minor")
        if not re.match(r"^[A-Z]{3}$", self.currency):
            raise GapError("currency must be a 3-letter ISO code")
        if not 1 <= self.period_days <= 366:
            raise GapError("period_days must be in [1, 366]")


@dataclass
class WhatsAppChannelSubscription:
    member_id: str
    channel_id: str
    tier_name: str
    started_at: float
    expires_at: float
    payment_evidence_ref: str            # external receipt id, not a charge
    revoked: bool = False
    native_subscription: bool = False    # Devon-side gating, labelled

    def active(self, now: float) -> bool:
        return not self.revoked and now < self.expires_at


# ------------------------------------------------------------------ flows

@dataclass(frozen=True)
class FlowMessage:
    """Cloud API interactive flow message (whatsapp_flow row)."""
    chat_id: str
    flow_id: str
    cta: str
    body: str
    flow_token: str = ""
    header: str = ""
    footer: str = ""
    flow_action: str = "navigate"        # navigate | data_exchange
    screen: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    mode: str = "published"              # published | draft

    def __post_init__(self) -> None:
        require_id(self.chat_id, "chat_id")
        require_id(self.flow_id, "flow_id")
        require_text(self.cta, "flow cta", max_len=30)
        require_text(self.body, "flow body", max_len=1024)
        if self.flow_token and not _FLOW_TOKEN.match(self.flow_token):
            raise GapError("flow_token must be [A-Za-z0-9_-]{1,128}")
        if self.flow_action not in ("navigate", "data_exchange"):
            raise GapError("flow_action must be navigate|data_exchange")
        if self.flow_action == "navigate" and not self.screen:
            raise GapError("navigate flows need a starting screen")
        if self.mode not in ("published", "draft"):
            raise GapError("flow mode must be published|draft")

    def cloud_payload(self) -> dict[str, Any]:
        """The real Cloud API ``type: interactive`` flow shape."""
        action: dict[str, Any] = {
            "name": "flow",
            "parameters": {
                "flow_message_version": "3",
                "flow_id": self.flow_id,
                "flow_cta": self.cta,
                "flow_action": self.flow_action,
                "mode": self.mode}}
        if self.flow_token:
            action["parameters"]["flow_token"] = self.flow_token
        if self.flow_action == "navigate":
            action["parameters"]["flow_action_payload"] = {
                "screen": self.screen, "data": dict(self.data)}
        interactive: dict[str, Any] = {
            "type": "flow", "body": {"text": self.body},
            "action": action}
        if self.header:
            interactive["header"] = {"type": "text",
                                     "text": self.header}
        if self.footer:
            interactive["footer"] = {"text": self.footer}
        return {"messaging_product": "whatsapp",
                "recipient_type": "individual", "to": self.chat_id,
                "type": "interactive", "interactive": interactive}


def parse_flow_response(inbound: dict[str, Any]) -> dict[str, Any]:
    """Parse a Flow completion from either inbound shape.

    Cloud webhook: ``interactive.nfm_reply.response_json`` (JSON
    string).  Bridge: ``interactiveResponseMessage`` native-flow
    ``paramsJson``.  Unknown shapes refuse — never guess a form
    answer into existence.
    """
    if not isinstance(inbound, dict):
        raise GapError("flow response must be a dict")
    raw: Any = None
    interactive = inbound.get("interactive") or {}
    if isinstance(interactive, dict) and interactive.get("nfm_reply"):
        raw = (interactive["nfm_reply"] or {}).get("response_json")
    if raw is None:
        msg = inbound.get("interactiveResponseMessage") or inbound
        nfm = (msg.get("nativeFlowResponseMessage") or {}) \
            if isinstance(msg, dict) else {}
        raw = nfm.get("paramsJson") or nfm.get("params_json")
    if raw is None:
        raise GapError("no flow response (nfm_reply/paramsJson) found")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raise GapError("flow response_json is not valid JSON") \
                from None
    if not isinstance(raw, dict):
        raise GapError("flow response must decode to an object")
    return {"flow_token": str(raw.get("flow_token") or ""),
            "screen": str(raw.get("screen") or ""),
            "response": {k: v for k, v in raw.items()
                         if k not in ("flow_token", "screen")}}


@dataclass(frozen=True)
class FormField:
    name: str
    prompt: str
    kind: str = "text"                   # text | choice | number
    choices: tuple[str, ...] = ()
    required: bool = True

    def __post_init__(self) -> None:
        if not re.match(r"^[a-z][a-z0-9_]{0,40}$", self.name):
            raise GapError(f"form field name {self.name!r} invalid")
        require_text(self.prompt, "form prompt", max_len=300)
        if self.kind not in ("text", "choice", "number"):
            raise GapError("form field kind must be text|choice|number")
        if self.kind == "choice" and not 2 <= len(self.choices) <= 10:
            raise GapError("choice fields need 2..10 choices")

    def validate(self, answer: str) -> Any:
        answer = (answer or "").strip()
        if not answer:
            if self.required:
                raise GapError(f"{self.name} is required")
            return None
        if self.kind == "choice":
            for choice in self.choices:
                if answer.lower() == choice.lower():
                    return choice
            if answer.isdigit() and 1 <= int(answer) <= len(self.choices):
                return self.choices[int(answer) - 1]
            raise GapError(f"{self.name}: pick one of "
                           f"{', '.join(self.choices)}")
        if self.kind == "number":
            try:
                return float(answer) if "." in answer else int(answer)
            except ValueError:
                raise GapError(f"{self.name} must be a number") from None
        return require_text(answer, self.name, max_len=1000)


@dataclass
class FormSession:
    """Devon form-in-chat fallback when no Flow route exists."""
    chat_id: str
    title: str
    fields: tuple[FormField, ...]
    answers: dict[str, Any] = field(default_factory=dict)
    index: int = 0
    native_flow: bool = False            # labelled fallback

    @property
    def done(self) -> bool:
        return self.index >= len(self.fields)

    def current_prompt(self) -> str:
        if self.done:
            return ""
        f = self.fields[self.index]
        if f.kind == "choice":
            options = "\n".join(f"{i + 1}. {c}"
                                for i, c in enumerate(f.choices))
            return f"{f.prompt}\n{options}"
        return f.prompt

    def answer(self, text: str) -> dict[str, Any]:
        if self.done:
            raise GapError("form session already complete")
        f = self.fields[self.index]
        self.answers[f.name] = f.validate(text)   # raises: stay put
        self.index += 1
        return {"done": self.done, "answers": dict(self.answers),
                "next_prompt": self.current_prompt(),
                "native_flow": self.native_flow}


# ------------------------------------------------------ click-to-WhatsApp

@dataclass(frozen=True)
class CtwaReferral:
    source_type: str                     # ad | post | unknown
    source_id: str = ""
    source_url: str = ""
    headline: str = ""
    body: str = ""
    ctwa_clid_fingerprint: str = ""      # sha256 only, never the raw id
    welcome_message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"source_type": self.source_type,
                "source_id": self.source_id,
                "source_url": self.source_url,
                "headline": self.headline, "body": self.body,
                "ctwa_clid_fingerprint": self.ctwa_clid_fingerprint,
                "welcome_message": self.welcome_message}


def parse_ctwa_referral(message: dict[str, Any]) -> Optional[CtwaReferral]:
    """Referral/context intake from a first message (ctwa row).

    Cloud webhook shape: ``referral{source_url, source_type,
    source_id, headline, body, ctwa_clid, welcome_message}``.
    Returns None when the message carries no referral — an organic
    first message is not an ad click and is never labelled one.
    """
    if not isinstance(message, dict):
        return None
    ref = message.get("referral")
    if not ref and isinstance(message.get("context"), dict):
        ref = message["context"].get("referral")
    if not isinstance(ref, dict) or not ref:
        return None
    clid = str(ref.get("ctwa_clid") or "")
    welcome = ref.get("welcome_message") or {}
    return CtwaReferral(
        source_type=str(ref.get("source_type") or "unknown"),
        source_id=str(ref.get("source_id") or ""),
        source_url=str(ref.get("source_url") or ""),
        headline=str(ref.get("headline") or ""),
        body=str(ref.get("body") or ""),
        ctwa_clid_fingerprint=(
            hashlib.sha256(clid.encode()).hexdigest() if clid else ""),
        welcome_message=str(welcome.get("text") or "")
        if isinstance(welcome, dict) else str(welcome))


# ---------------------------------------------------------------- service

class WhatsAppExtendedGapService:
    """Wave-32 WhatsApp rows over one transport seam."""

    def __init__(self, transport: Optional[GapTransport] = None) -> None:
        self.transport = transport or FakeTransport()
        self.tiers: dict[tuple[str, str], ChannelTier] = {}
        self.subscriptions: dict[tuple[str, str], WhatsAppChannelSubscription] = {}
        self.forms: dict[str, FormSession] = {}
        self.attribution: dict[str, dict[str, Any]] = {}
        self._locks: dict[str, dict[str, Any]] = {}
        self._seq = 0

    # ------------------------------------------- status music / collage
    def collage_plan(self, images: list[str], output_path: str, *,
                     layout: str = "grid", music_path: str = "",
                     music_start_s: float = 0.0,
                     music_duration_s: float = 0.0,
                     caption: str = "") -> CollagePlan:
        if not images or len(images) > MAX_COLLAGE_IMAGES:
            raise GapError(f"collage needs 1..{MAX_COLLAGE_IMAGES} images")
        if layout not in ("grid", "strip", "single"):
            raise GapError("layout must be grid|strip|single")
        if layout == "single" and len(images) != 1:
            raise GapError("single layout takes exactly one image")
        if music_path:
            if not 0 < music_duration_s <= MAX_MUSIC_CLIP_S:
                raise GapError(f"music clip must be 1.."
                               f"{MAX_MUSIC_CLIP_S}s (status ceiling)")
            if music_start_s < 0:
                raise GapError("music_start_s cannot be negative")
        elif music_duration_s:
            raise GapError("music_duration_s without a music_path")
        return CollagePlan(
            images=tuple(_path(i, "image") for i in images),
            layout=layout, cells=_collage_cells(len(images), layout),
            output_path=_path(output_path, "output_path"),
            music_path=_path(music_path, "music_path") if music_path
            else "",
            music_start_s=float(music_start_s),
            music_duration_s=float(music_duration_s),
            caption=caption[:1024])

    def send_collage_status(self, plan: CollagePlan, *,
                            audience: Optional[list[str]] = None
                            ) -> dict[str, Any]:
        """Post the composed file via the bridges' ``status_send``."""
        resp = self.transport.request("wa.status_send", {
            "chat_id": "status@broadcast", "path": plan.output_path,
            "caption": plan.caption,
            "audience": list(audience or []),
            "compose_plan": plan.summary()})
        return {"ok": True, "message_id": response_id(resp),
                "native_composer": False,
                "label": "Devon-composed collage/music status"}

    # ---------------------------------------------------- annotations
    def annotation_plan(self, media_path: str,
                        annotations: list[Annotation],
                        output_path: str) -> dict[str, Any]:
        if not annotations or len(annotations) > 20:
            raise GapError("annotation plan needs 1..20 annotations")
        argv = ["ffmpeg", "-y", "-i", _path(media_path, "media_path")]
        stickers = [a for a in annotations if a.kind == "sticker"]
        for a in stickers:
            argv += ["-i", _path(a.content, "sticker path")]
        filters: list[str] = []
        current = "[0:v]"
        sticker_i = 0
        for i, a in enumerate(annotations):
            out = f"[v{i}]"
            if a.kind == "sticker":
                sticker_i += 1
                filters.append(
                    f"[{sticker_i}:v]scale=iw*{a.scale:g}:-1,"
                    f"rotate={math.radians(a.rotation_deg):g}:"
                    f"ow=rotw({math.radians(a.rotation_deg):g}):"
                    f"oh=roth({math.radians(a.rotation_deg):g})"
                    f":c=none[s{i}]")
                filters.append(
                    f"{current}[s{i}]overlay="
                    f"x=W*{a.x:g}-w/2:y=H*{a.y:g}-h/2{out}")
            else:
                size = int(48 * a.scale)
                filters.append(
                    f"{current}drawtext=text='"
                    f"{_drawtext_escape(a.content)}':fontsize={size}:"
                    f"fontcolor={a.color}:x=w*{a.x:g}-text_w/2:"
                    f"y=h*{a.y:g}-text_h/2{out}")
            current = out
        argv += ["-filter_complex", ";".join(filters),
                 "-map", current, "-map", "0:a?",
                 _path(output_path, "output_path")]
        return {"argv": argv, "output_path": output_path,
                "annotations": [a.to_dict() for a in annotations],
                "native_annotation": False,
                "label": "annotations rendered into media Devon-side; "
                         "native annotation metadata unverified"}

    def send_annotated_media(self, chat_id: str, plan: dict[str, Any],
                             *, caption: str = "") -> dict[str, Any]:
        resp = self.transport.request("wa.send_media_annotated", {
            "chat_id": require_id(chat_id, "chat_id"),
            "path": _path(plan.get("output_path"), "output_path"),
            "caption": caption,
            "annotations": plan.get("annotations") or []})
        return {"ok": True, "message_id": response_id(resp),
                "native_annotation": False}

    # -------------------------------------- channel monetization gating
    def create_tier(self, tier: ChannelTier) -> ChannelTier:
        key = (tier.channel_id, tier.name)
        if key in self.tiers:
            raise GapError(f"tier {tier.name!r} already exists on "
                           f"{tier.channel_id}")
        self.tiers[key] = tier
        return tier

    def grant_subscription(self, member_id: str, channel_id: str,
                           tier_name: str, *,
                           payment_evidence_ref: str,
                           now: Optional[float] = None) -> WhatsAppChannelSubscription:
        """Grant entitlement against external payment evidence.

        Devon never charges here: the caller names the receipt /
        order reference that proves payment happened elsewhere.
        Renewal extends from the later of now / current expiry.
        """
        tier = self.tiers.get((channel_id, tier_name))
        if tier is None:
            raise GapError(f"no tier {tier_name!r} on {channel_id}")
        evidence = require_text(payment_evidence_ref,
                                "payment_evidence_ref", max_len=128)
        now = time.time() if now is None else now
        key = (require_id(member_id, "member_id"), channel_id)
        existing = self.subscriptions.get(key)
        base = max(now, existing.expires_at) \
            if existing and existing.active(now) else now
        sub = WhatsAppChannelSubscription(
            member_id=key[0], channel_id=channel_id,
            tier_name=tier_name, started_at=now,
            expires_at=base + tier.period_days * 86400,
            payment_evidence_ref=evidence)
        self.subscriptions[key] = sub
        return sub

    def entitlement(self, member_id: str, channel_id: str, *,
                    now: Optional[float] = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        sub = self.subscriptions.get((str(member_id), channel_id))
        if sub is None:
            return {"entitled": False, "reason": "no subscription",
                    "native_subscription": False}
        if sub.revoked:
            return {"entitled": False, "reason": "revoked",
                    "native_subscription": False}
        if now >= sub.expires_at:
            return {"entitled": False, "reason": "expired",
                    "expires_at": sub.expires_at,
                    "native_subscription": False}
        tier = self.tiers.get((channel_id, sub.tier_name))
        return {"entitled": True, "tier": sub.tier_name,
                "perks": list(tier.perks) if tier else [],
                "expires_at": sub.expires_at,
                "native_subscription": False}

    def revoke_subscription(self, member_id: str,
                            channel_id: str) -> bool:
        sub = self.subscriptions.get((str(member_id), channel_id))
        if sub is None:
            return False
        sub.revoked = True
        return True

    def expiring(self, *, within_s: float = 3 * 86400,
                 now: Optional[float] = None) -> list[WhatsAppChannelSubscription]:
        now = time.time() if now is None else now
        return sorted(
            (s for s in self.subscriptions.values()
             if s.active(now) and s.expires_at - now <= within_s),
            key=lambda s: s.expires_at)

    # ------------------------------------------------------------ flows
    def send_flow(self, flow: FlowMessage) -> dict[str, Any]:
        """Cloud-route only; bridges refuse this verb by name."""
        resp = self.transport.request("wa.flow_message.send", {
            "chat_id": flow.chat_id, "cloud_payload": flow.cloud_payload(),
            "flow_message": {"flow_id": flow.flow_id,
                             "flow_token": flow.flow_token}})
        return {"ok": True, "message_id": response_id(resp),
                "route": "wa-cloud", "native_flow": True}

    def start_form(self, chat_id: str, title: str,
                   fields: list[FormField]) -> FormSession:
        if not fields or len(fields) > 20:
            raise GapError("form needs 1..20 fields")
        names = [f.name for f in fields]
        if len(set(names)) != len(names):
            raise GapError("form field names must be unique")
        session = FormSession(require_id(chat_id, "chat_id"),
                              require_text(title, "title", max_len=120),
                              tuple(fields))
        self.forms[session.chat_id] = session
        return session

    def form_prompt_send(self, chat_id: str) -> dict[str, Any]:
        session = self.forms.get(str(chat_id))
        if session is None or session.done:
            raise GapError(f"no open form for {chat_id}")
        resp = self.transport.request("wa.send_text", {
            "chat_id": session.chat_id,
            "text": session.current_prompt(),
            "form_fallback": {"title": session.title,
                              "native_flow": False}})
        return {"ok": True, "message_id": response_id(resp),
                "native_flow": False}

    # ---------------------------------------------- click-to-WhatsApp
    def record_first_contact(self, chat_id: str,
                             message: dict[str, Any], *,
                             now: Optional[float] = None
                             ) -> Optional[dict[str, Any]]:
        """First-touch attribution; later messages never rewrite it."""
        chat_id = require_id(chat_id, "chat_id")
        if chat_id in self.attribution:
            return dict(self.attribution[chat_id], duplicate=True)
        referral = parse_ctwa_referral(message)
        if referral is None:
            return None
        record = {"chat_id": chat_id, "referral": referral.to_dict(),
                  "first_seen_at": time.time() if now is None else now,
                  "source": "click_to_whatsapp"}
        self.attribution[chat_id] = record
        return dict(record)

    def attribution_funnel(self) -> dict[str, int]:
        funnel: dict[str, int] = {}
        for record in self.attribution.values():
            key = record["referral"]["source_id"] or \
                record["referral"]["source_type"]
            funnel[key] = funnel.get(key, 0) + 1
        return funnel

    # ------------------------------------------------------- chat lock
    def _pin_hash(self, pin: str, salt: bytes) -> str:
        return hashlib.pbkdf2_hmac(
            "sha256", pin.encode(), salt, 120_000).hex()

    def set_chat_lock(self, chat_id: str, pin: str) -> dict[str, Any]:
        """Devon-side lock; never claimed as the native chat lock."""
        chat_id = require_id(chat_id, "chat_id")
        if not _PIN.match(pin or ""):
            raise GapError("chat-lock PIN must be 4..12 digits")
        if chat_id in self._locks:
            raise GapError("chat already locked; unlock/remove first")
        salt = secrets.token_bytes(16)
        self._locks[chat_id] = {
            "salt": salt.hex(), "hash": self._pin_hash(pin, salt),
            "unlocked_until": 0.0, "failures": 0, "cooldown_until": 0.0}
        return {"chat_id": chat_id, "locked": True,
                "native_chat_lock": False}

    def unlock_chat(self, chat_id: str, pin: str, *,
                    ttl_s: float = 300,
                    now: Optional[float] = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        lock = self._locks.get(str(chat_id))
        if lock is None:
            raise GapError(f"{chat_id} has no Devon chat lock")
        if now < lock["cooldown_until"]:
            raise GapError("too many failed PIN attempts; "
                           "lock is cooling down")
        candidate = self._pin_hash(
            pin or "", bytes.fromhex(lock["salt"]))
        if not hmac.compare_digest(candidate, lock["hash"]):
            lock["failures"] += 1
            if lock["failures"] >= 5:
                lock["cooldown_until"] = now + 300
                lock["failures"] = 0
            raise GapError("wrong PIN")
        lock["failures"] = 0
        lock["unlocked_until"] = now + max(0.0, ttl_s)
        return {"chat_id": str(chat_id), "unlocked_until":
                lock["unlocked_until"], "native_chat_lock": False}

    def chat_visible(self, chat_id: str, *,
                     now: Optional[float] = None) -> bool:
        """Locked chats are hidden from Devon surfaces until unlock."""
        lock = self._locks.get(str(chat_id))
        if lock is None:
            return True
        now = time.time() if now is None else now
        return now < lock["unlocked_until"]

    def remove_chat_lock(self, chat_id: str, pin: str, *,
                         now: Optional[float] = None) -> bool:
        self.unlock_chat(chat_id, pin, ttl_s=0, now=now)
        del self._locks[str(chat_id)]
        return True

    def snapshot(self) -> dict[str, Any]:
        return {
            "tiers": [{"channel_id": t.channel_id, "name": t.name,
                       "price_minor": t.price_minor,
                       "currency": t.currency,
                       "period_days": t.period_days,
                       "perks": list(t.perks)}
                      for t in self.tiers.values()],
            "subscriptions": [
                {"member_id": s.member_id, "channel_id": s.channel_id,
                 "tier": s.tier_name, "expires_at": s.expires_at,
                 "revoked": s.revoked}
                for s in self.subscriptions.values()],
            "attribution": {k: dict(v)
                            for k, v in self.attribution.items()},
            "locked_chats": sorted(self._locks)}


#: Compatibility alias (slice-8 duplicate-name guard).
Subscription = WhatsAppChannelSubscription
