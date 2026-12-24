"""Card photo send lane: atelier PNG packet -> surface photo
(wave 52, builder C).

Wave 51 wired the three Card Atelier primaries and named the
owed leg: the packet rode the result, but the surface reply
lane carried only caption + buttons + numbered text — the PNG
photo leg never reached WhatsApp/Telegram.  This module is
that lane, domain-named (land card / rich-list card /
tournament card photo):

* **PNG bytes -> media head / gateway verb.**  A ``png_ready``
  packet's image bytes are verified (PNG magic + sha256 pin),
  spooled content-addressed (``<sha256>.png``, atomic write,
  re-render of the same card reuses the file), and handed to
  the surface as an ``ActionableMessage`` media head — the
  existing ``_send_control_reply`` lane then sends photo +
  caption + the reply's bound buttons through the adapter's
  ``send_media`` (WhatsApp image / Telegram photo), quoting
  the command it answers.  :func:`deliver_card_photo` is the
  same leg against an injected gateway/adapter directly
  (``gateway.send_file`` / ``adapter.send_photo`` /
  ``adapter.send_media``), which is how tests drive it with
  fake legs — nothing here opens a network route itself.
* **Exactly once.**  A claim ledger keyed by
  (surface, chat, card fingerprint, inbound message id) —
  the message id when the surface gave one, so asking for
  the same card again is a new send, while a redelivery of
  the same request stands down as ``deduped``.  The claim is
  taken before the attempt and kept on failure: the reply's
  caption + numbered picks are the fallback in that same
  reply, so a redelivery must never post a second photo
  beside the text that already answered.
* **Honest fallback, never a pretend photo.**  Raster
  unavailable (no Pillow), an SVG packet, corrupt/mismatched
  PNG bytes, no route injected, or a route that raises /
  refuses: the leg says so by name (``fallback`` / ``pending``
  with the reason) and carries the SVG + numbered-text twin.
  SVG is never dressed up as a photo — WhatsApp/Telegram do
  not render it as one.
* **Parity stays degraded.**  This wires the code lane; live
  photo + button-tap proof with Stephanie on WA/TG is still
  owed, so parity cells keep ``degraded`` with the lane named
  (see ``card_delivery.parity_cells`` / ``social.chat.parity``).

Domain naming only: card photo lane, land/rich-list/
tournament card.  No money, no state beyond the claim ledger
and the content-addressed spool.
"""
from __future__ import annotations

import base64
import hashlib
import inspect
import os
import tempfile
import threading
from collections import OrderedDict
from typing import Any, Iterable, Sequence

__all__ = [
    "CardPhotoLane", "default_lane", "card_photo_key",
    "packet_png_bytes", "spool_card_png",
    "card_photo_fallback", "card_photo_media_head",
    "deliver_card_photo", "photo_lane_note",
    "PHOTO_SURFACES",
]

#: Surfaces whose photo leg this lane carries.  Numbered text
#: always rides beside it; other surfaces keep the text card.
PHOTO_SURFACES = ("whatsapp", "telegram")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _surface_of(value: str) -> str:
    """Platform string -> photo surface (``telegram-bot`` /
    ``telegram-personal`` -> ``telegram``; ``whatsapp`` stays)."""
    plat = str(value or "").strip().lower()
    if plat.startswith("telegram"):
        return "telegram"
    if plat.startswith("whatsapp"):
        return "whatsapp"
    return plat


def card_photo_key(surface: str, chat: str, fingerprint: str,
                   op_id: str = "") -> str:
    """The exactly-once key for one card photo attempt.

    ``op_id`` is the inbound message id when the surface gave
    one; without it the card fingerprint itself scopes the
    claim (same card, same chat, no id = one photo, matching
    the atelier fake transport's law)."""
    raw = "|".join((_surface_of(surface), str(chat or ""),
                    str(fingerprint or ""),
                    str(op_id or "") or "packet"))
    return "card-photo:" + hashlib.sha256(
        raw.encode()).hexdigest()[:32]


class CardPhotoLane:
    """Bounded claim ledger for card photo attempts.

    ``claim`` is atomic: True exactly once per key.  Outcomes
    are recorded for honesty (sent / deduped / fallback /
    pending) but a recorded failure never releases the claim —
    see the module docstring.  Bounded FIFO so a long-lived
    process does not grow the ledger without limit; eviction
    only weakens dedupe for very old requests, whose platform
    redelivery window has long closed."""

    def __init__(self, max_entries: int = 4096):
        self._max = max(16, int(max_entries))
        self._seen: OrderedDict[str, dict[str, Any]] = \
            OrderedDict()
        self._lock = threading.Lock()

    def claim(self, key: str) -> bool:
        with self._lock:
            if key in self._seen:
                return False
            self._seen[key] = {"status": "claimed"}
            while len(self._seen) > self._max:
                self._seen.popitem(last=False)
            return True

    def record(self, key: str, leg: dict[str, Any]) -> None:
        with self._lock:
            if key in self._seen:
                self._seen[key] = {
                    "status": leg.get("status"),
                    "surface": leg.get("surface"),
                    "fingerprint": leg.get("fingerprint"),
                    "reason": leg.get("reason")}

    def release(self, key: str) -> None:
        """Drop a claim that was never attempted (no route
        injected / no photo verb): pending is not an attempt,
        so a later call with a real route may still send.
        Attempted legs (sent, refused, raised, spool-failed
        beside a text fallback) are never released."""
        with self._lock:
            self._seen.pop(key, None)

    def outcome(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._seen.get(key)
            return dict(row) if row else None

    def __len__(self) -> int:
        with self._lock:
            return len(self._seen)


_DEFAULT_LANE = CardPhotoLane()


def default_lane() -> CardPhotoLane:
    """The process-wide lane the runtime reply path claims on."""
    return _DEFAULT_LANE


# ── packet -> verified PNG bytes / honest fallback ───────────

def packet_png_bytes(packet: dict[str, Any] | None
                     ) -> tuple[bytes | None, str]:
    """Verified PNG bytes from an atelier packet, or
    ``(None, reason)`` naming exactly why there is no photo:
    no packet, raster unavailable, SVG packet, bad base64,
    wrong magic, or a sha256 that does not match the pin.
    Corrupt bytes are never handed to a surface."""
    if not isinstance(packet, dict) or not packet:
        return None, "no card packet"
    raster = str(packet.get("raster_status") or "")
    image = packet.get("image") or {}
    fmt = str(image.get("format") or "").lower()
    if raster != "png_ready" or fmt != "png":
        return None, (raster or f"image format {fmt or 'unknown'}"
                      " — no PNG photo leg")
    try:
        raw = base64.b64decode(str(image.get("b64") or ""),
                               validate=True)
    except Exception:  # noqa: BLE001 - named, not raised
        return None, "png_ready claimed but image bytes undecodable"
    if not raw.startswith(_PNG_MAGIC):
        return None, "png_ready claimed but bytes are not a PNG"
    pin = str(image.get("sha256") or "")
    if pin and hashlib.sha256(raw).hexdigest() != pin:
        return None, "PNG bytes do not match the packet sha256 pin"
    return raw, ""


def spool_card_png(png: bytes, *, spool_dir: str | None = None
                   ) -> str:
    """Content-addressed spool: ``<sha256>.png`` written
    atomically (tmp + rename); the same card re-rendered
    reuses the file.  Adapters/bridges read a path, so the
    packet's bytes land on disk exactly once per card."""
    sha = hashlib.sha256(png).hexdigest()
    root = spool_dir or os.path.join(
        tempfile.gettempdir(), "nomorals-card-photos")
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, sha + ".png")
    if os.path.exists(path) and os.path.getsize(path) == len(png):
        return path
    fd, tmp = tempfile.mkstemp(dir=root, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(png)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def _numbered_text(packet: dict[str, Any]) -> str:
    legs = packet.get("legs") or {}
    numbered = (legs.get("numbered") or {}).get("text")
    if numbered:
        return str(numbered)
    for surface in PHOTO_SURFACES:
        leg = legs.get(surface) or {}
        if leg.get("fallback_text"):
            return str(leg["fallback_text"])
    return str(packet.get("plain_caption")
               or packet.get("caption") or "")


def card_photo_fallback(packet: dict[str, Any] | None,
                        reason: str) -> dict[str, Any]:
    """The honest non-photo leg: SVG (when the packet carries
    one) + the numbered-text twin, labelled with the reason
    the photo did not go.  Never claims a photo was sent."""
    packet = packet if isinstance(packet, dict) else {}
    svg = str(packet.get("svg") or "")
    return {
        "kind": "svg_text" if svg else "text",
        "svg_available": bool(svg),
        "svg_sha256": (hashlib.sha256(svg.encode()).hexdigest()
                       if svg else ""),
        "text": _numbered_text(packet),
        "alt_text": str(packet.get("alt_text") or ""),
        "reason": reason,
    }


def _packet_buttons(packet: dict[str, Any], surface: str
                    ) -> list[list[tuple[str, str]]]:
    """Button rows from the packet's own surface leg, used
    when the caller did not author bound rows (the runtime
    passes its bound ``ix:`` rows; direct/fake legs get the
    packet's ``arena:<id>`` ids)."""
    leg = (packet.get("legs") or {}).get(surface) or {}
    pairs: list[tuple[str, str]] = []
    if surface == "telegram":
        for row in (leg.get("reply_markup") or {}).get(
                "inline_keyboard") or []:
            for btn in row or []:
                pairs.append((str(btn.get("text") or ""),
                              str(btn.get("callback_data")
                                  or "")))
    else:
        for btn in leg.get("buttons") or leg.get("rows") or []:
            pairs.append((str(btn.get("title") or ""),
                          str(btn.get("id") or "")))
    pairs = [(label, data) for label, data in pairs
             if label and data]
    return [pairs[i:i + 2] for i in range(0, len(pairs), 2)]


def _leg(packet: dict[str, Any], surface: str, chat: str,
         key: str, status: str, **extra: Any) -> dict[str, Any]:
    leg = {"channel": surface, "surface": surface,
           "kind": "photo", "status": status,
           "recipient": chat, "chat": chat,
           "fingerprint": str(packet.get("fingerprint") or ""),
           "card_kind": str(packet.get("kind") or ""),
           "dedupe_key": key,
           "raster_status": str(packet.get("raster_status")
                                or "")}
    leg.update(extra)
    return leg


# ── media head for the runtime reply lane ────────────────────

def card_photo_media_head(
        packet: dict[str, Any] | None, *, surface: str,
        chat: str, op_id: str = "",
        lane: CardPhotoLane | None = None,
        spool_dir: str | None = None
        ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Claim + build the ``ActionableMessage`` media head for
    one card reply.

    Returns ``(media, leg)``: ``media`` is the
    ``{path, kind, name, caption}`` head the existing send
    lane carries (photo + reply caption + bound buttons;
    ``caption`` is the packet's short headline for the
    over-caption-cap branch, where the photo goes first and
    the full text + buttons follow).  ``media`` is ``None``
    with a labelled leg when the surface has no photo leg,
    the raster is unavailable/corrupt (SVG/text fallback
    attached), or this request already claimed its photo
    (``deduped``).  The claim is taken here, before the send
    attempt, per the exactly-once law above."""
    packet = packet if isinstance(packet, dict) else {}
    surface = _surface_of(surface)
    lane = lane or default_lane()
    key = card_photo_key(surface, chat,
                         str(packet.get("fingerprint") or ""),
                         op_id)
    if surface not in PHOTO_SURFACES:
        leg = _leg(packet, surface, chat, key, "fallback",
                   reason=f"no photo leg on {surface or 'this'}"
                          " surface; text card rides",
                   fallback=card_photo_fallback(
                       packet, "surface has no photo leg"))
        return None, leg
    png, reason = packet_png_bytes(packet)
    if png is None:
        leg = _leg(packet, surface, chat, key, "fallback",
                   reason=reason,
                   fallback=card_photo_fallback(packet, reason))
        return None, leg
    if not lane.claim(key):
        leg = _leg(packet, surface, chat, key, "deduped",
                   reason="card photo already claimed for this "
                          "request; caption + numbered picks "
                          "ride, no second photo",
                   fallback=card_photo_fallback(
                       packet, "deduped"))
        return None, leg
    try:
        path = spool_card_png(png, spool_dir=spool_dir)
    except Exception as exc:  # noqa: BLE001 - honest fallback
        reason = f"card photo spool failed: {type(exc).__name__}"
        leg = _leg(packet, surface, chat, key, "fallback",
                   reason=reason,
                   fallback=card_photo_fallback(packet, reason))
        lane.record(key, leg)
        return None, leg
    headline = str(packet.get("plain_caption")
                   or packet.get("caption") or "").strip()
    media = {"path": path, "kind": "image",
             "name": f"{packet.get('kind') or 'card'}-card.png",
             "caption": headline[:900],
             "fingerprint": str(packet.get("fingerprint") or ""),
             "sha256": hashlib.sha256(png).hexdigest(),
             "dedupe_key": key}
    leg = _leg(packet, surface, chat, key, "ready",
               path=path, sha256=media["sha256"],
               bytes=len(png),
               reason="PNG photo head attached; surface send "
                      "lane carries caption + buttons, live "
                      "proof still owed")
    lane.record(key, leg)
    return media, leg


def photo_lane_note(leg: dict[str, Any]) -> str:
    """The one honest line the reply text carries about its
    photo leg — worded pre-send, so it stays true whether
    the route carries the photo or falls back to the text
    in the same reply."""
    status = str(leg.get("status") or "")
    if status in ("ready", "sent"):
        return ("🖼 Card photo rides this reply where the "
                "route carries it — if it can't, this caption "
                "+ numbered picks are the card. Live photo/"
                "tap proof still owed.")
    if status == "deduped":
        return ("🖼 That card photo already went for this "
                "request — caption + numbered picks below, "
                "no second photo.")
    if status == "pending":
        return ("🖼 Card photo packet ready; no photo route "
                "injected here — caption + numbered picks "
                "below work now.")
    reason = str(leg.get("reason") or "photo unavailable")
    return (f"🖼 No card photo this time ({reason}) — the "
            "SVG/text card below is the card; caption + "
            "numbered picks work now.")


# ── direct gateway/adapter leg (fake legs in tests) ──────────

def _result_ok(result: Any) -> tuple[bool, str]:
    if result is None:
        return False, "route returned no result"
    if isinstance(result, dict):
        if result.get("ok") or result.get("status") == "sent":
            return True, str(result.get("message_id") or "")
        return False, str(result.get("error")
                          or result.get("reason")
                          or "route refused")
    if getattr(result, "ok", None):
        return True, str(getattr(result, "message_id", "") or "")
    return False, str(getattr(result, "error", "")
                      or "route refused")


def _call_route(gateway: Any, adapter: Any, *, surface: str,
                platform: str, chat: Any, path: str,
                caption: str,
                buttons: Sequence[Sequence[tuple[str, str]]],
                name: str, key: str) -> tuple[Any, str]:
    """One route attempt, verb resolved by what was injected:
    gateway ``send_file`` (the gateway's media verb, buttons +
    send_id dedupe riding it) > adapter ``send_photo`` >
    adapter ``send_media``.  Only declared kwargs are passed,
    so a route that cannot carry buttons is named by the
    caller from the returned verb, never silently stripped
    here without a trace."""
    if gateway is not None and hasattr(gateway, "send_file"):
        return gateway.send_file(
            platform or surface, chat, path, caption=caption,
            kind="image", name=name,
            buttons=[list(row) for row in buttons] or None,
            send_id=key), "gateway.send_file"
    if adapter is not None and hasattr(adapter, "send_photo"):
        fn = adapter.send_photo
        params = inspect.signature(fn).parameters
        kwargs: dict[str, Any] = {}
        if "caption" in params:
            kwargs["caption"] = caption
        if "buttons" in params:
            kwargs["buttons"] = [list(r) for r in buttons] or None
        return fn(chat, path, **kwargs), "adapter.send_photo"
    if adapter is not None and hasattr(adapter, "send_media"):
        fn = adapter.send_media
        try:
            from ..social.chat.base import MediaRef
            ref: Any = MediaRef(path=path, kind="image",
                                mime="image/png", name=name)
        except Exception:  # noqa: BLE001 - duck-typed ref
            ref = {"path": path, "kind": "image",
                   "mime": "image/png", "name": name}
        params = inspect.signature(fn).parameters
        kwargs = {}
        if "caption" in params:
            kwargs["caption"] = caption
        if "buttons" in params:
            kwargs["buttons"] = [list(r) for r in buttons] or None
        return fn(chat, ref, **kwargs), "adapter.send_media"
    return None, ""


def deliver_card_photo(
        packet: dict[str, Any] | None, *, surface: str,
        chat: Any, gateway: Any = None, adapter: Any = None,
        platform: str = "", caption: str | None = None,
        buttons: Sequence[Sequence[tuple[str, str]]] | None = None,
        op_id: str = "", lane: CardPhotoLane | None = None,
        spool_dir: str | None = None) -> dict[str, Any]:
    """Deliver one card packet's PNG photo leg through an
    injected gateway/adapter only (fake legs in tests; the
    runtime reply lane uses :func:`card_photo_media_head` +
    the existing send lane instead).

    Caption defaults to the packet caption and buttons to the
    packet's surface-leg rows, so caption + buttons attach to
    the photo unless the caller authored bound rows.  No
    route injected = ``pending`` labelled; raster
    unavailable/corrupt or a raising/refusing route =
    ``fallback`` with the SVG/text twin attached; a repeat of
    the same request = ``deduped`` and the route is not
    called again.  Nothing is faked sent."""
    packet = packet if isinstance(packet, dict) else {}
    surface = _surface_of(surface)
    chat_key = str(getattr(chat, "key", "") or chat or "")
    lane = lane or default_lane()
    media, leg = card_photo_media_head(
        packet, surface=surface, chat=chat_key, op_id=op_id,
        lane=lane, spool_dir=spool_dir)
    if media is None:
        if leg["status"] == "fallback" and gateway is None \
                and adapter is None \
                and surface in PHOTO_SURFACES \
                and packet_png_bytes(packet)[0] is not None:
            leg = {**leg, "status": "pending",
                   "reason": "no photo route injected"}
        lane.record(leg["dedupe_key"], leg)
        return leg
    if gateway is None and adapter is None:
        leg = {**leg, "status": "pending",
               "reason": "no photo route injected; PNG packet "
                         "ready, caption + numbered picks ride",
               "fallback": card_photo_fallback(
                   packet, "no photo route injected")}
        lane.release(leg["dedupe_key"])
        return leg
    rows = ([list(row) for row in buttons] if buttons is not None
            else _packet_buttons(packet, surface))
    text = caption if caption is not None else str(
        packet.get("caption") or packet.get("plain_caption")
        or "")
    try:
        result, verb = _call_route(
            gateway, adapter, surface=surface, platform=platform,
            chat=chat, path=media["path"], caption=text,
            buttons=rows, name=media["name"],
            key=leg["dedupe_key"])
    except Exception as exc:  # noqa: BLE001 - fallback leg
        reason = (f"photo route failed: "
                  f"{type(exc).__name__}: {exc}")
        leg = {**leg, "status": "fallback", "reason": reason,
               "fallback": card_photo_fallback(packet, reason)}
        lane.record(leg["dedupe_key"], leg)
        return leg
    if not verb:
        leg = {**leg, "status": "pending",
               "reason": "injected route has no send_file/"
                         "send_photo/send_media verb",
               "fallback": card_photo_fallback(
                   packet, "no photo verb on route")}
        lane.release(leg["dedupe_key"])
        return leg
    ok, detail = _result_ok(result)
    if not ok:
        reason = f"photo route refused: {detail}"
        leg = {**leg, "status": "fallback", "verb": verb,
               "reason": reason,
               "fallback": card_photo_fallback(packet, reason)}
        lane.record(leg["dedupe_key"], leg)
        return leg
    leg = {**leg, "status": "sent", "verb": verb,
           "message_id": detail, "caption": text,
           "buttons": rows,
           "reason": "PNG photo sent through injected route; "
                     "live WA/TG proof still owed"}
    lane.record(leg["dedupe_key"], leg)
    return leg
