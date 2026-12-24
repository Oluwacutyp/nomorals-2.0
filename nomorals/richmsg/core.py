"""Typed builders: pure dict proto-wire *specs*. No network, no credentials.

A spec is ``{"kind", "proto_name_claim", "provenance", "fields", "meta"}``.
Field names are unverified claims (see catalog.py); a route adapter (owned
elsewhere) must re-verify before encoding anything onto a real wire.
Money is always integer minor units; floats are rejected outright.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from enum import Enum

from .catalog import BY_KEY, UNVERIFIED

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
# minor-unit exponents for common currencies (default 2)
EXPONENTS = {"JPY": 0, "KRW": 0, "VND": 0, "BHD": 3, "KWD": 3, "OMR": 3}


class RichMsgError(ValueError):
    pass


class Mode(str, Enum):
    CREATIVE_OWNER = "creative_owner"   # owner creative play, always labelled, unlimited amount
    TEST = "test"                       # labelled + capped
    REAL = "real"                       # genuine intent: consent + confirmation flow required


class Relation(str, Enum):
    OWNER_SELF = "owner_self"
    KNOWN_CONSENTING = "known_consenting"
    KNOWN = "known"
    STRANGER = "stranger"


TEST_CAP_MINOR = 100_00          # 100.00 major units in test mode (exp-2 currencies)
REAL_SANITY_CAP_MINOR = 10_000_000_00  # above this, real mode needs owner override flag


def exponent(currency: str) -> int:
    return EXPONENTS.get(currency, 2)


def format_amount(amount_minor: int, currency: str) -> str:
    exp = exponent(currency)
    sign = "-" if amount_minor < 0 else ""
    a = abs(amount_minor)
    if exp == 0:
        return f"{sign}{a:,} {currency}"
    major, minor = divmod(a, 10 ** exp)
    return f"{sign}{major:,}.{minor:0{exp}d} {currency}"


def _check_money(amount_minor, currency):
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise RichMsgError("amount must be integer minor units (no floats)")
    if not isinstance(currency, str) or not CURRENCY_RE.match(currency):
        raise RichMsgError(f"currency must be ISO-4217 alpha-3, got {currency!r}")
    if amount_minor <= 0:
        raise RichMsgError("amount must be positive")


def _spec(kind, fields, meta=None):
    entry = BY_KEY[kind]
    return {"kind": kind, "proto_name_claim": entry.proto_name, "provenance": UNVERIFIED,
            "fields": fields, "meta": meta or {}}


def label_for(mode: Mode) -> str | None:
    return {Mode.CREATIVE_OWNER: "CREATIVE / NOT A REAL PAYMENT REQUEST",
            Mode.TEST: "TEST / NOT A REAL PAYMENT REQUEST", Mode.REAL: None}[mode]


def guard_payment(amount_minor: int, currency: str, mode: Mode, relation: Relation,
                  *, consent_context: str = "", owner_override: bool = False) -> dict:
    """Safety-by-design gate for payment/order amounts. Returns label info.

    Rules (task-mandated): no deceptive fake amounts to strangers; creative/
    test always labelled in-card; test capped; owner creative unlimited but
    labelled; real requires recipient consent context and sane amounts.
    """
    _check_money(amount_minor, currency)
    label = label_for(mode)
    if mode is Mode.TEST and amount_minor > TEST_CAP_MINOR:
        raise RichMsgError(
            f"test-mode amount {format_amount(amount_minor, currency)} exceeds cap "
            f"{format_amount(TEST_CAP_MINOR, currency)}; use owner creative (labelled) "
            "or real mode with consent + confirmation")
    if mode is Mode.CREATIVE_OWNER and relation is Relation.STRANGER and amount_minor > TEST_CAP_MINOR:
        raise RichMsgError("creative payment cards above the test cap may not target strangers, "
                           "even labelled; owner/self or known recipients only")
    if mode is Mode.REAL:
        if relation is Relation.STRANGER:
            raise RichMsgError("real payment requests to strangers are refused by design")
        if not consent_context.strip():
            raise RichMsgError("real mode requires an explicit recipient consent context")
        if amount_minor > REAL_SANITY_CAP_MINOR and not owner_override:
            raise RichMsgError("amount above sanity cap requires explicit owner override")
    return {"mode": mode.value, "relation": relation.value, "label": label,
            "watermark": label, "labelled": label is not None}


def build_request_payment(*, amount_minor: int, currency: str, request_from: str,
                          item_count: int = 1, note: str = "", expiry_ts: float | None = None,
                          mode: Mode = Mode.TEST, relation: Relation = Relation.OWNER_SELF,
                          consent_context: str = "", owner_override: bool = False,
                          background: dict | None = None, now: float | None = None) -> dict:
    guard = guard_payment(amount_minor, currency, mode, relation,
                          consent_context=consent_context, owner_override=owner_override)
    if not request_from.strip():
        raise RichMsgError("request_from required")
    if isinstance(item_count, bool) or not isinstance(item_count, int) or item_count < 1:
        raise RichMsgError("item_count must be a positive int")
    now = time.time() if now is None else now
    if expiry_ts is not None and expiry_ts <= now:
        raise RichMsgError("expiry_ts must be in the future")
    # amount1000 claim: milli-units. minor->milli depends on exponent; keep both explicit.
    exp = exponent(currency)
    amount1000 = amount_minor * (10 ** (3 - exp)) if exp <= 3 else amount_minor // (10 ** (exp - 3))
    note_text = note.strip()
    if guard["label"]:
        note_text = f"[{guard['label']}] {note_text}".strip()
    fields = {"currencyCodeIso4217": currency, "amount1000": amount1000,
              "amount_minor": amount_minor, "requestFrom": request_from,
              "itemCount": item_count, "noteMessage": {"conversation": note_text},
              "expiryTimestamp": int(expiry_ts) if expiry_ts else None,
              "background": background}
    return _spec("request_payment", fields,
                 {"guard": guard, "amount_display": format_amount(amount_minor, currency),
                  "consent_context": consent_context or None})


def build_order(*, order_id: str, title: str, item_count: int, total_minor: int, currency: str,
                seller_jid: str, message: str = "", mode: Mode = Mode.TEST,
                relation: Relation = Relation.OWNER_SELF, consent_context: str = "",
                owner_override: bool = False) -> dict:
    guard = guard_payment(total_minor, currency, mode, relation,
                          consent_context=consent_context, owner_override=owner_override)
    if not order_id.strip() or not title.strip() or item_count < 1:
        raise RichMsgError("order_id, title and positive item_count required")
    return _spec("order", {"orderId": order_id, "orderTitle": title, "itemCount": item_count,
                           "totalAmount1000": total_minor * 10, "total_minor": total_minor,
                           "currency": currency, "sellerJid": seller_jid, "message": message,
                           "status": "INQUIRY"},
                 {"guard": guard, "amount_display": format_amount(total_minor, currency)})


def build_product_card(*, product_id: str, name: str, price_minor: int, currency: str,
                       description: str = "", business_owner_jid: str = "",
                       mode: Mode = Mode.TEST, relation: Relation = Relation.OWNER_SELF,
                       consent_context: str = "") -> dict:
    guard = guard_payment(price_minor, currency, mode, relation, consent_context=consent_context)
    if not product_id.strip() or not name.strip():
        raise RichMsgError("product_id and name required")
    return _spec("product", {"product": {"productId": product_id, "title": name,
                                         "description": description, "currencyCode": currency,
                                         "priceAmount1000": price_minor * 10, "price_minor": price_minor},
                             "businessOwnerJid": business_owner_jid},
                 {"guard": guard, "amount_display": format_amount(price_minor, currency)})


def _buttons(buttons, limit=10):
    if not buttons or len(buttons) > limit:
        raise RichMsgError(f"1..{limit} buttons required")
    out, seen = [], set()
    for b in buttons:
        bid, text = str(b.get("id", "")).strip(), str(b.get("text", "")).strip()
        if not bid or not text or len(text) > 64:
            raise RichMsgError("each button needs id and text (<=64 chars)")
        if bid in seen:
            raise RichMsgError(f"duplicate button id {bid!r}")
        seen.add(bid)
        out.append({"id": bid, "text": text, "kind": b.get("kind", "reply"),
                    "url": b.get("url"), "phone": b.get("phone")})
    return out


def build_interactive_buttons(*, body: str, buttons: list, header: str = "", footer: str = "") -> dict:
    if not body.strip():
        raise RichMsgError("body required")
    return _spec("interactive", {"header": {"text": header} if header else None,
                                 "body": {"text": body}, "footer": {"text": footer} if footer else None,
                                 "buttons": _buttons(buttons)})


def build_list_message(*, title: str, button_text: str, sections: list, description: str = "",
                       footer: str = "") -> dict:
    if not title.strip() or not button_text.strip() or not sections:
        raise RichMsgError("title, button_text and >=1 section required")
    total = 0
    norm = []
    for s in sections:
        rows = s.get("rows") or []
        if not rows:
            raise RichMsgError("each section needs rows")
        total += len(rows)
        norm.append({"title": str(s.get("title", "")),
                     "rows": [{"id": str(r["id"]), "title": str(r["title"]),
                               "description": str(r.get("description", ""))} for r in rows]})
    if total > 100:
        raise RichMsgError("list rows capped at 100")
    return _spec("list", {"title": title, "description": description, "buttonText": button_text,
                          "sections": norm, "footerText": footer})


def build_template_message(*, template_name: str, language: str, params: list | None = None) -> dict:
    if not re.match(r"^[a-z0-9_]+$", template_name or ""):
        raise RichMsgError("template_name must be snake_case")
    if not re.match(r"^[a-z]{2}(_[A-Z]{2})?$", language or ""):
        raise RichMsgError("language must look like en or pt_BR")
    return _spec("template", {"name": template_name, "language": language,
                              "params": [str(p) for p in (params or [])]})


def _latlon(lat, lon):
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise RichMsgError("lat/lon out of range")


def build_location(*, lat: float, lon: float, name: str = "", address: str = "") -> dict:
    _latlon(lat, lon)
    return _spec("location", {"degreesLatitude": lat, "degreesLongitude": lon,
                              "name": name, "address": address})


def build_live_location(*, lat: float, lon: float, caption: str = "", sequence: int = 0,
                        accuracy_m: float | None = None) -> dict:
    _latlon(lat, lon)
    if sequence < 0:
        raise RichMsgError("sequence must be >= 0")
    return _spec("live_location", {"degreesLatitude": lat, "degreesLongitude": lon,
                                   "caption": caption, "sequenceNumber": sequence,
                                   "accuracyInMeters": accuracy_m})


def build_contact(*, display_name: str, phone: str, org: str = "", email: str = "") -> dict:
    digits = re.sub(r"\D", "", phone or "")
    if not display_name.strip() or len(digits) < 7:
        raise RichMsgError("display_name and a plausible phone required")
    vcard = "\r\n".join(["BEGIN:VCARD", "VERSION:3.0", f"FN:{display_name}",
                         f"TEL;type=CELL;waid={digits}:+{digits}"] +
                        ([f"ORG:{org}"] if org else []) + ([f"EMAIL:{email}"] if email else []) +
                        ["END:VCARD"])
    return _spec("contact", {"displayName": display_name, "vcard": vcard})


def build_poll(*, question: str, options: list, selectable: int = 1) -> dict:
    opts = [str(o).strip() for o in options if str(o).strip()]
    if not question.strip() or not (2 <= len(opts) <= 12):
        raise RichMsgError("poll needs a question and 2..12 options")
    if len(set(opts)) != len(opts):
        raise RichMsgError("poll options must be unique")
    if not (1 <= selectable <= len(opts)):
        raise RichMsgError("selectable out of range")
    return _spec("poll", {"name": question, "options": [{"optionName": o} for o in opts],
                          "selectableOptionsCount": selectable})


def build_event(*, name: str, start_ts: float, end_ts: float | None = None,
                description: str = "", location_name: str = "", join_link: str = "",
                now: float | None = None) -> dict:
    if not name.strip():
        raise RichMsgError("event name required")
    if end_ts is not None and end_ts <= start_ts:
        raise RichMsgError("end_ts must be after start_ts")
    return _spec("event", {"name": name, "description": description,
                           "location": {"name": location_name} if location_name else None,
                           "joinLink": join_link or None, "startTime": int(start_ts),
                           "endTime": int(end_ts) if end_ts else None, "isCanceled": False})


def build_document(*, file_name: str, mimetype: str, caption: str = "", page_count: int | None = None) -> dict:
    if not file_name.strip() or "/" not in (mimetype or ""):
        raise RichMsgError("file_name and mimetype required")
    return _spec("document", {"fileName": file_name, "mimetype": mimetype, "caption": caption,
                              "pageCount": page_count, "media": None},
                 {"note": "media bytes/keys are a route-adapter concern; spec only"})


def build_invoice(*, invoice_id: str, items: list, currency: str, issuer: str = "",
                  note: str = "", due_ts: float | None = None,
                  mode: Mode = Mode.TEST, relation: Relation = Relation.OWNER_SELF,
                  consent_context: str = "", owner_override: bool = False,
                  total_minor: int | None = None) -> dict:
    """Invoice card (wave 26). Line items are integer minor units; the
    total is computed, and a caller-supplied total that disagrees is
    refused. Same safety gate as payment requests: creative/test
    labelled in-card + capped, stranger fake amounts refused, owner
    creative unlimited-but-labelled, real needs consent context."""
    if not invoice_id.strip() or not items:
        raise RichMsgError("invoice_id and >=1 line item required")
    norm, computed = [], 0
    for it in items:
        qty, unit = it.get("qty", 1), it.get("unit_minor")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise RichMsgError("line item qty must be a positive int")
        _check_money(unit, currency)
        if not str(it.get("label", "")).strip():
            raise RichMsgError("line item label required")
        computed += qty * unit
        norm.append({"label": str(it["label"]), "qty": qty, "unit_minor": unit,
                     "line_minor": qty * unit})
    if total_minor is not None and total_minor != computed:
        raise RichMsgError(f"invoice total_minor {total_minor} != computed {computed}")
    guard = guard_payment(computed, currency, mode, relation,
                          consent_context=consent_context, owner_override=owner_override)
    note_text = note.strip()
    if guard["label"]:
        note_text = f"[{guard['label']}] {note_text}".strip()
    return _spec("invoice",
                 {"invoiceId": invoice_id, "issuer": issuer, "currency": currency,
                  "items": norm, "total_minor": computed,
                  "totalAmount1000": computed * (10 ** (3 - exponent(currency))),
                  "note": note_text, "dueTimestamp": int(due_ts) if due_ts else None,
                  "attachmentMimetype": None, "attachmentMediaKey": None},
                 {"guard": guard, "amount_display": format_amount(computed, currency),
                  "consent_context": consent_context or None})


def build_sticker_card(*, media_ref: str, caption: str = "", animated: bool = False,
                       pack: str = "") -> dict:
    """Sticker-card spec (wave 26): a sticker presented as a card.
    Media bytes/keys stay a route-adapter concern; ``media_ref`` is an
    opaque local reference, never inline bytes."""
    if not media_ref.strip():
        raise RichMsgError("media_ref required (opaque local reference)")
    return _spec("sticker",
                 {"mimetype": "image/webp", "mediaRef": media_ref,
                  "isAnimated": bool(animated), "caption": caption, "pack": pack},
                 {"note": "media upload/keys are a route-adapter concern; spec only"})


def wrap_view_once(inner: dict) -> dict:
    return _spec("view_once", {"message": inner})


def wrap_ephemeral(inner: dict, expiration_s: int) -> dict:
    if expiration_s <= 0:
        raise RichMsgError("expiration must be positive")
    return _spec("ephemeral", {"message": inner, "expiration": expiration_s})


def assert_label_intact(spec: dict) -> None:
    """A labelled (creative/test) payment spec must still carry its label
    in-card; stripping it is a hard error, checked again at send time."""
    guard = (spec.get("meta") or {}).get("guard") or {}
    label = guard.get("label")
    if label:
        note = ((spec["fields"].get("noteMessage") or {}).get("conversation")
                or spec["fields"].get("note") or "")
        if spec["kind"] in ("request_payment", "invoice") and label not in note:
            raise RichMsgError("in-card creative/test label was stripped; refusing")
        if guard.get("watermark") != label:
            raise RichMsgError("watermark mismatch; refusing")


def to_interactive_spec(spec: dict):
    """Convert a richmsg interactive/list spec to the typed native
    button layer (social/chat/interactive.py, wave 28) so studio
    cards get bound taps, route renders and numbered fallback.
    Button kinds map reply->quick_reply, url->cta_url,
    phone->cta_call; ids become the routing command."""
    from ..social.chat import interactive as ix
    kind, fields = spec.get("kind"), spec.get("fields") or {}
    if kind == "interactive":
        body = (fields.get("body") or {}).get("text", "")
        header = (fields.get("header") or {}).get("text", "")
        footer = (fields.get("footer") or {}).get("text", "")
        actions = []
        for b in fields.get("buttons") or []:
            bkind = {"reply": ix.ButtonKind.QUICK_REPLY,
                     "url": ix.ButtonKind.CTA_URL,
                     "phone": ix.ButtonKind.CTA_CALL}.get(
                         b.get("kind", "reply"))
            if bkind is None:
                raise RichMsgError(
                    f"no interactive mapping for button kind "
                    f"{b.get('kind')!r}")
            actions.append(ix.Action(
                id=str(b["id"]), label=str(b["text"]), kind=bkind,
                command=str(b["id"]) if bkind is
                ix.ButtonKind.QUICK_REPLY else "",
                url=b.get("url") or "", phone=b.get("phone") or ""))
        if all(a.kind is ix.ButtonKind.QUICK_REPLY for a in actions) \
                and len(actions) <= 3:
            return ix.quick_reply_message(body, actions,
                                          header=header, footer=footer)
        return ix.cta_message(body, actions, header=header,
                              footer=footer)
    if kind == "list":
        return ix.list_message(
            fields.get("description") or fields.get("title", ""),
            [{"title": s.get("title", ""),
              "rows": [ix.Action(id=str(r["id"]),
                                 label=str(r["title"]),
                                 command=str(r["id"]),
                                 description=str(
                                     r.get("description", "")),
                                 kind=ix.ButtonKind.LIST)
                       for r in s.get("rows") or []]}
             for s in fields.get("sections") or []],
            title=fields.get("title", ""),
            button_text=fields.get("buttonText", "Choose"),
            footer=fields.get("footerText", ""))
    raise RichMsgError(f"no interactive conversion for kind {kind!r}")
