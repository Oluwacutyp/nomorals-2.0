"""Baileys-route payload builder.

A sticker sent *as a reaction* to a parent message travels as an
association envelope: ``associationType=11`` (sticker reaction) with a
``parentMessageKey`` identifying the message being reacted to.  This
module emits that envelope as a plain dict; the integrator's Baileys
route maps it onto the wire proto.  No traffic happens here.
"""
from __future__ import annotations

import hashlib
from typing import Any

from .identity import Target
from .models import Sticker, StickerError

ASSOCIATION_TYPE_STICKER_REACTION = 11


def build_sticker_reaction_payload(target: Target, sticker: Sticker,
                                   data: bytes) -> dict[str, Any]:
    """Envelope for reacting to ``target`` with a saved sticker."""
    if not isinstance(data, (bytes, bytearray)):
        raise StickerError("sticker data must be bytes")
    data = bytes(data)
    if not target.resolved:
        raise StickerError(
            "target unresolved (channel code has no known newsletter "
            "JID); refusing to guess a destination")
    if not target.message_id:
        raise StickerError("sticker reaction needs a parent message id")
    digest = hashlib.sha256(data).digest()
    return {
        "remoteJid": target.remote_jid,
        "messageAssociation": {
            "associationType": ASSOCIATION_TYPE_STICKER_REACTION,
            "parentMessageKey": target.parent_message_key(),
        },
        # Flat mirrors for routes that read the envelope top-level.
        "associationType": ASSOCIATION_TYPE_STICKER_REACTION,
        "parentMessageKey": target.parent_message_key(),
        "stickerMessage": {
            "mimetype": sticker.meta.mime,
            "fileLength": len(data),
            "fileSha256": digest.hex(),
            "isAnimated": sticker.meta.animated,
            "width": sticker.meta.width,
            "height": sticker.meta.height,
            "stickerId": sticker.id,
            "pack": sticker.pack,
        },
        "channelAnnotation": (
            {"channelJid": target.annotation.channel_jid,
             "channelName": target.channel_name
             or target.annotation.channel_name,
             "surface": target.surface.value}
            if target.surface.value == "channel" else None),
        "_blobSha256": sticker.sha256,  # route resolves bytes from CAS
    }


def build_emoji_reaction_payload(target: Target, emoji: str) -> dict[str, Any]:
    """Classic emoji reaction payload for the same target shape."""
    if not target.resolved:
        raise StickerError("target unresolved (channel code unmapped)")
    if not target.message_id:
        raise StickerError("emoji reaction needs a parent message id")
    if not isinstance(emoji, str) or not emoji.strip():
        raise StickerError("emoji reaction needs an emoji")
    return {
        "remoteJid": target.remote_jid,
        "reactionMessage": {
            "key": target.parent_message_key(),
            "text": emoji,
        },
        "channelAnnotation": (
            {"channelJid": target.annotation.channel_jid,
             "surface": target.surface.value}
            if target.surface.value == "channel" else None),
    }
