"""Identity + target parsing: JID/LID normalization, surface and
fromMe resolution, quoted-message keys and WhatsApp channel URLs.

WhatsApp addressing realities handled here:
- device-suffixed JIDs (``123:4@s.whatsapp.net``) normalize to the user;
- LID addressing (``123@lid``) with phone-number JID as the alternate
  (Baileys ``remoteJidAlt`` / ``participantAlt`` fields);
- groups (``@g.us``), channels/newsletters (``@newsletter``),
  broadcast/status (``@broadcast``), business chats (a normal user JID
  plus verified-business context -- there is no business JID domain).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import urlparse

from .models import SourceAnnotation, StickerError, SurfaceKind

USER_DOMAIN = "s.whatsapp.net"
LID_DOMAIN = "lid"
GROUP_DOMAIN = "g.us"
CHANNEL_DOMAIN = "newsletter"
BROADCAST_DOMAIN = "broadcast"

_JID_RE = re.compile(r"^([A-Za-z0-9._-]+)(?::(\d+))?@([A-Za-z0-9.-]+)$")
_PHONE_RE = re.compile(r"^\+?(\d{10,15})$")
_CHANNEL_URL_RE = re.compile(
    r"^https?://(?:www\.)?whatsapp\.com/channel/([A-Za-z0-9_-]+)"
    r"(?:/(\d+))?/?(?:\?.*)?$")


def normalize_jid(value: str | None) -> str | None:
    """Canonical JID: strip device suffix, lowercase domain, map the
    legacy ``c.us`` domain to ``s.whatsapp.net``.  Bare phone numbers
    become user JIDs.  Returns None for unparseable input."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    m = _JID_RE.match(text)
    if m:
        user, _device, domain = m.groups()
        domain = domain.lower()
        if domain == "c.us":
            domain = USER_DOMAIN
        return f"{user}@{domain}"
    digits = re.sub(r"[\s()-]", "", text)
    m = _PHONE_RE.match(digits)
    if m:
        return f"{m.group(1)}@{USER_DOMAIN}"
    return None


def is_lid(jid: str | None) -> bool:
    return bool(jid) and jid.endswith("@" + LID_DOMAIN)


def surface_of_jid(jid: str | None) -> SurfaceKind:
    if not jid:
        return SurfaceKind.UNKNOWN
    domain = jid.rpartition("@")[2]
    return {
        USER_DOMAIN: SurfaceKind.DM,
        LID_DOMAIN: SurfaceKind.DM,
        GROUP_DOMAIN: SurfaceKind.GROUP,
        CHANNEL_DOMAIN: SurfaceKind.CHANNEL,
        BROADCAST_DOMAIN: SurfaceKind.BROADCAST,
    }.get(domain, SurfaceKind.UNKNOWN)


class IdentityMap:
    """LID <-> phone-JID equivalence, fed by alt fields / integrator.

    Canonical form prefers the phone JID when a mapping is known, so
    the same human arriving via LID or PN lands in one collection.
    """

    def __init__(self, pairs: Mapping[str, str] | None = None) -> None:
        if pairs is not None and not isinstance(pairs, Mapping):
            raise StickerError("identity pairs must be a mapping")
        self._lid_to_pn: dict[str, str] = {}
        for lid, pn in (pairs or {}).items():
            self.learn(lid, pn)

    def learn(self, a: str | None, b: str | None) -> None:
        na, nb = normalize_jid(a), normalize_jid(b)
        if not na or not nb or na == nb:
            return
        lid, pn = (na, nb) if is_lid(na) else (nb, na)
        if is_lid(lid) and pn.endswith("@" + USER_DOMAIN):
            self._lid_to_pn[lid] = pn

    def canonical(self, jid: str | None) -> str | None:
        norm = normalize_jid(jid)
        if norm and is_lid(norm):
            return self._lid_to_pn.get(norm, norm)
        return norm

    def learn_from_key(self, key: Mapping[str, Any]) -> None:
        self.learn(key.get("remoteJid"), key.get("remoteJidAlt"))
        self.learn(key.get("participant"), key.get("participantAlt"))


@dataclass(frozen=True)
class ResolvedSender:
    """fromMe/sender resolution for one message key."""

    surface: SurfaceKind
    remote_jid: str | None       # canonical chat JID
    sender_jid: str | None       # canonical author (participant in groups)
    from_me: bool
    is_self: bool
    message_id: str | None
    annotation: SourceAnnotation


def resolve_sender(key: Mapping[str, Any], *, self_ids: Any = (),
                   identity: IdentityMap | None = None,
                   context: Mapping[str, Any] | None = None) -> ResolvedSender:
    """Resolve who sent a message and on which surface.

    ``key`` is a Baileys-style message key (remoteJid, fromMe, id,
    participant, *Alt variants).  ``self_ids`` are our own JID/LID
    forms; fromMe is trusted only when consistent with them when both
    are known -- a fromMe flag on a key whose participant is someone
    else does not make it ours.  Business surface is detected from
    context flags (verifiedBizName / isBusiness), since business
    numbers share the user JID domain.
    """
    if not isinstance(key, Mapping):
        raise StickerError("message key must be an object")
    if context is not None and not isinstance(context, Mapping):
        raise StickerError("message context must be an object")
    identity = identity or IdentityMap()
    identity.learn_from_key(key)
    ctx = context or {}
    remote = identity.canonical(key.get("remoteJid"))
    participant = identity.canonical(key.get("participant"))
    surface = surface_of_jid(remote)
    if surface is SurfaceKind.DM and (
            ctx.get("isBusiness") is True
            or (isinstance(ctx.get("verifiedBizName"), str)
                and ctx["verifiedBizName"].strip())
            or key.get("isBusiness") is True):
        surface = SurfaceKind.BUSINESS
    if isinstance(self_ids, (str, bytes)):
        self_ids = (self_ids,)
    self_set = {identity.canonical(s) for s in self_ids if s}
    self_set.discard(None)
    flag = key.get("fromMe") is True
    author = participant or remote
    if flag and participant and self_set and participant not in self_set:
        # Inconsistent key: flag says us, participant says someone else.
        from_me = False
    elif flag:
        from_me = True
    else:
        from_me = bool(author and author in self_set)
    sender = (next(iter(self_set), author) if from_me and self_set else author)
    if surface in (SurfaceKind.DM, SurfaceKind.BUSINESS) and not from_me:
        sender = remote
    msg_id = key.get("id") if isinstance(key.get("id"), str) else None
    channel_name = next(
        (ctx[k] for k in ("channelName", "newsletterName")
         if isinstance(ctx.get(k), str) and ctx[k].strip()), None)
    annotation = SourceAnnotation(
        surface=surface, remote_jid=remote,
        message_id=msg_id, participant=participant,
        channel_jid=remote if surface is SurfaceKind.CHANNEL else None,
        channel_name=channel_name,
        from_me=from_me)
    return ResolvedSender(surface=surface, remote_jid=remote,
                          sender_jid=sender, from_me=from_me,
                          is_self=from_me, message_id=msg_id,
                          annotation=annotation)


@dataclass(frozen=True)
class Target:
    """A parsed reaction/send target."""

    surface: SurfaceKind
    remote_jid: str | None = None
    message_id: str | None = None
    participant: str | None = None
    from_me: bool = False
    channel_code: str | None = None   # invite code from a channel URL
    channel_name: str | None = None
    raw: str = ""
    annotation: SourceAnnotation = field(default_factory=SourceAnnotation)

    @property
    def lock_key(self) -> str:
        """Per-target lock identity: same message == same lock."""
        base = self.remote_jid or f"channel-code:{self.channel_code}"
        return f"{base}#{self.message_id or ''}"

    @property
    def resolved(self) -> bool:
        """False when only a channel invite code is known (the code is
        not a newsletter JID; an integrator mapping must resolve it)."""
        return self.remote_jid is not None

    def parent_message_key(self) -> dict[str, Any]:
        key: dict[str, Any] = {
            "remoteJid": self.remote_jid,
            "fromMe": self.from_me,
            "id": self.message_id,
        }
        if self.participant:
            key["participant"] = self.participant
        return key


def parse_target(value: Any, *, identity: IdentityMap | None = None,
                 channel_codes: Mapping[str, str] | None = None,
                 context: Mapping[str, Any] | None = None) -> Target:
    """Parse a target from any of the shapes surfaces actually produce:

    - quoted message key dict (Baileys key, optionally wrapped in
      ``{"key": {...}}``);
    - JSON string of such a key;
    - WhatsApp channel URL ``whatsapp.com/channel/<code>[/<msgId>]``
      (``channel_codes`` maps invite code -> newsletter JID when the
      integrator knows it; otherwise the target stays unresolved but
      annotated, never guessed);
    - ``<jid>#<messageId>`` / ``<jid>/<messageId>``;
    - bare JID or phone number.
    """
    identity = identity or IdentityMap()
    if isinstance(value, Target):
        return value
    if isinstance(value, Mapping):
        key = value.get("key") if isinstance(value.get("key"), Mapping) else value
        resolved = resolve_sender(key, identity=identity, context=context)
        if not resolved.remote_jid:
            raise StickerError("quoted message key has no remoteJid")
        return Target(surface=resolved.surface, remote_jid=resolved.remote_jid,
                      message_id=resolved.message_id,
                      participant=normalize_jid(key.get("participant")),
                      from_me=resolved.from_me, raw=json.dumps(dict(key)),
                      annotation=resolved.annotation)
    if not isinstance(value, str) or not value.strip():
        raise StickerError("unparseable target")
    text = value.strip()
    if text.startswith("{"):
        try:
            return parse_target(json.loads(text), identity=identity,
                                channel_codes=channel_codes, context=context)
        except (json.JSONDecodeError, StickerError):
            raise StickerError(
                "unparseable quoted message key") from None
    m = _CHANNEL_URL_RE.match(text)
    if m:
        code, msg_id = m.groups()
        jid = normalize_jid((channel_codes or {}).get(code))
        annotation = SourceAnnotation(
            surface=SurfaceKind.CHANNEL, remote_jid=jid,
            message_id=msg_id, channel_jid=jid,
            channel_name=(context or {}).get("channelName")
            if isinstance((context or {}).get("channelName"), str)
            else None)
        return Target(surface=SurfaceKind.CHANNEL, remote_jid=jid,
                      message_id=msg_id, channel_code=code, raw=text,
                      annotation=annotation)
    if urlparse(text).scheme in ("http", "https"):
        raise StickerError("unsupported target URL")
    for sep in ("#", "/"):
        if sep in text:
            jid_part, _, msg_id = text.partition(sep)
            jid = identity.canonical(jid_part)
            if jid and msg_id:
                surface = surface_of_jid(jid)
                return Target(
                    surface=surface, remote_jid=jid, message_id=msg_id,
                    raw=text,
                    annotation=SourceAnnotation(
                        surface=surface, remote_jid=jid, message_id=msg_id,
                        channel_jid=jid if surface is SurfaceKind.CHANNEL else None))
    jid = identity.canonical(text)
    if jid:
        surface = surface_of_jid(jid)
        return Target(surface=surface, remote_jid=jid, raw=text,
                      annotation=SourceAnnotation(
                          surface=surface, remote_jid=jid,
                          channel_jid=jid if surface is SurfaceKind.CHANNEL else None))
    raise StickerError("unparseable target")
