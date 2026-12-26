"""Typed builders: pure dict proto-wire *specs*. No network, no credentials.

A spec is ``{"kind", "proto_name_claim", "provenance", "fields", "meta"}``.
Field names are unverified claims (see catalog.py); a route adapter (owned
elsewhere) must re-verify before encoding anything onto a real wire.
Money is always integer minor units; floats are rejected outright.
"""
from __future__ import annotations

import math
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
    TEST = "test"                       # labelled in-card
    REAL = "real"                       # genuine payment request, unlabelled


class Relation(str, Enum):
    OWNER_SELF = "owner_self"
    KNOWN_CONSENTING = "known_consenting"
    KNOWN = "known"
    STRANGER = "stranger"




def _req_str(value, label):
    if not isinstance(value, str) or not value.strip():
        raise RichMsgError(f"{label} required (non-empty string)")
    return value


def _opt_str(value, label):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RichMsgError(f"{label} must be a string")
    return value


def _pos_int(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise RichMsgError(f"{label} must be a positive int")
    return value


def _num(value, label):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)):
        raise RichMsgError(f"{label} must be a finite number")
    return value


def _mode_relation(mode, relation):
    if not isinstance(mode, Mode):
        raise RichMsgError("mode must be a richmsg Mode")
    if not isinstance(relation, Relation):
        raise RichMsgError("relation must be a richmsg Relation")


def exponent(currency: str) -> int:
    return EXPONENTS.get(currency, 2)


def format_amount(amount_minor: int, currency: str) -> str:
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        raise RichMsgError("amount must be integer minor units (no floats)")
    if not isinstance(currency, str) or not CURRENCY_RE.match(currency):
        raise RichMsgError("currency must be ISO-4217 alpha-3")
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
        raise RichMsgError("currency must be ISO-4217 alpha-3")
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
    """Label info for a payment/order amount. No moral gate (wave 57):
    no stranger refusal, no consent-context requirement, no amount
    caps — the owner directs, Devon builds. What stays is honesty
    labelling: creative/test cards always carry their in-card label
    (and label-stripping is refused at send), real cards are
    unlabelled. ``consent_context``/``owner_override`` are accepted
    and recorded by callers, never required."""
    _check_money(amount_minor, currency)
    _mode_relation(mode, relation)
    if not isinstance(consent_context, str):
        raise RichMsgError("consent_context must be a string")
    if not isinstance(owner_override, bool):
        raise RichMsgError("owner_override must be a boolean")
    label = label_for(mode)
    return {"mode": mode.value, "relation": relation.value, "label": label,
            "watermark": label, "labelled": label is not None}


def build_request_payment(*, amount_minor: int, currency: str, request_from: str,
                          item_count: int = 1, note: str = "", expiry_ts: float | None = None,
                          mode: Mode = Mode.TEST, relation: Relation = Relation.OWNER_SELF,
                          consent_context: str = "", owner_override: bool = False,
                          background: dict | None = None, now: float | None = None) -> dict:
    guard = guard_payment(amount_minor, currency, mode, relation,
                          consent_context=consent_context, owner_override=owner_override)
    _req_str(request_from, "request_from")
    _opt_str(note, "note")
    if background is not None and not isinstance(background, dict):
        raise RichMsgError("background must be an object")
    _pos_int(item_count, "item_count")
    now = time.time() if now is None else _num(now, "now")
    if expiry_ts is not None and _num(expiry_ts, "expiry_ts") <= now:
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
    _req_str(order_id, "order_id"); _req_str(title, "title")
    _req_str(seller_jid, "seller_jid"); _opt_str(message, "message")
    _pos_int(item_count, "item_count")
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
    _req_str(product_id, "product_id"); _req_str(name, "name")
    _opt_str(description, "description")
    _opt_str(business_owner_jid, "business_owner_jid")
    return _spec("product", {"product": {"productId": product_id, "title": name,
                                         "description": description, "currencyCode": currency,
                                         "priceAmount1000": price_minor * 10, "price_minor": price_minor},
                             "businessOwnerJid": business_owner_jid},
                 {"guard": guard, "amount_display": format_amount(price_minor, currency)})


def _buttons(buttons, limit=10):
    if isinstance(buttons,(str,bytes)) or not isinstance(buttons,(list,tuple)):
        raise RichMsgError("buttons must be a list of objects")
    if not buttons or len(buttons) > limit:
        raise RichMsgError(f"1..{limit} buttons required")
    if isinstance(buttons, (str, bytes)) or not isinstance(buttons, (list, tuple)):
        raise RichMsgError("buttons must be a list of objects")
    out, seen = [], set()
    for b in buttons:
        if not isinstance(b, dict):
            raise RichMsgError("each button must be an object")
        bid = _req_str(b.get("id"), "button id").strip()
        text = _req_str(b.get("text"), "button text").strip()
        if len(text) > 64:
            raise RichMsgError("each button needs id and text (<=64 chars)")
        kind = b.get("kind", "reply")
        if kind not in ("reply", "url", "phone"):
            raise RichMsgError("button kind must be reply, url or phone")
        url, phone = b.get("url"), b.get("phone")
        if kind == "url":
            _req_str(url, "button url")
        elif url is not None and not isinstance(url, str):
            raise RichMsgError("button url must be a string")
        if kind == "phone":
            _req_str(phone, "button phone")
        elif phone is not None and not isinstance(phone, str):
            raise RichMsgError("button phone must be a string")
        if bid in seen:
            raise RichMsgError("duplicate button id")
        seen.add(bid)
        out.append({"id": bid, "text": text, "kind": kind,
                    "url": url, "phone": phone})
    return out


def build_interactive_buttons(*, body: str, buttons: list, header: str = "", footer: str = "") -> dict:
    _req_str(body, "body"); _opt_str(header, "header")
    _opt_str(footer, "footer")
    return _spec("interactive", {"header": {"text": header} if header else None,
                                 "body": {"text": body}, "footer": {"text": footer} if footer else None,
                                 "buttons": _buttons(buttons)})


def build_list_message(*, title: str, button_text: str, sections: list, description: str = "",
                       footer: str = "") -> dict:
    _req_str(title, "title"); _req_str(button_text, "button_text")
    _opt_str(description, "description"); _opt_str(footer, "footer")
    if isinstance(sections, (str, bytes)) or not isinstance(sections, (list, tuple)) or not sections:
        raise RichMsgError("title, button_text and >=1 section required")
    total = 0
    norm, seen_ids = [], set()
    for s in sections:
        if not isinstance(s, dict):
            raise RichMsgError("each section must be an object")
        rows = s.get("rows")
        if isinstance(rows, (str, bytes)) or not isinstance(rows, (list, tuple)) or not rows:
            raise RichMsgError("each section needs rows")
        total += len(rows)
        norm_rows = []
        for r in rows:
            if not isinstance(r, dict):
                raise RichMsgError("each list row must be an object")
            rid = _req_str(r.get("id"), "row id")
            if rid in seen_ids:
                raise RichMsgError("duplicate list row id")
            seen_ids.add(rid)
            norm_rows.append({"id": rid,
                              "title": _req_str(r.get("title"), "row title"),
                              "description": _opt_str(r.get("description", ""), "row description")})
        norm.append({"title": _opt_str(s.get("title", ""), "section title"),
                     "rows": norm_rows})
    if total > 100:
        raise RichMsgError("list rows capped at 100")
    return _spec("list", {"title": title, "description": description, "buttonText": button_text,
                          "sections": norm, "footerText": footer})


def build_template_message(*, template_name: str, language: str, params: list | None = None) -> dict:
    if not re.match(r"^[a-z0-9_]+$", template_name or ""):
        raise RichMsgError("template_name must be snake_case")
    if not re.match(r"^[a-z]{2}(_[A-Z]{2})?$", language or ""):
        raise RichMsgError("language must look like en or pt_BR")
    if params is None:
        params = []
    if isinstance(params, (str, bytes)) or not isinstance(params, (list, tuple)) \
            or any(not isinstance(p, str) for p in params):
        raise RichMsgError("params must be a list of strings")
    return _spec("template", {"name": template_name, "language": language,
                              "params": list(params)})


def _latlon(lat, lon):
    _num(lat, "lat"); _num(lon, "lon")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise RichMsgError("lat/lon out of range")


def build_location(*, lat: float, lon: float, name: str = "", address: str = "") -> dict:
    _latlon(lat, lon); _opt_str(name, "name"); _opt_str(address, "address")
    return _spec("location", {"degreesLatitude": lat, "degreesLongitude": lon,
                              "name": name, "address": address})


def build_live_location(*, lat: float, lon: float, caption: str = "", sequence: int = 0,
                        accuracy_m: float | None = None) -> dict:
    _latlon(lat, lon); _opt_str(caption, "caption")
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
        raise RichMsgError("sequence must be an int >= 0")
    if accuracy_m is not None and _num(accuracy_m, "accuracy_m") < 0:
        raise RichMsgError("accuracy_m must be >= 0")
    return _spec("live_location", {"degreesLatitude": lat, "degreesLongitude": lon,
                                   "caption": caption, "sequenceNumber": sequence,
                                   "accuracyInMeters": accuracy_m})


def build_contact(*, display_name: str, phone: str, org: str = "", email: str = "") -> dict:
    _req_str(display_name, "display_name"); _req_str(phone, "phone")
    _opt_str(org, "org"); _opt_str(email, "email")
    for label, value in (("display_name", display_name), ("org", org),
                         ("email", email)):
        if any(c in value for c in "\r\n"):
            raise RichMsgError(f"{label} must not contain newlines")
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 7:
        raise RichMsgError("display_name and a plausible phone required")
    vcard = "\r\n".join(["BEGIN:VCARD", "VERSION:3.0", f"FN:{display_name}",
                         f"TEL;type=CELL;waid={digits}:+{digits}"] +
                        ([f"ORG:{org}"] if org else []) + ([f"EMAIL:{email}"] if email else []) +
                        ["END:VCARD"])
    return _spec("contact", {"displayName": display_name, "vcard": vcard})


def build_poll(*, question: str, options: list, selectable: int = 1) -> dict:
    _req_str(question, "question")
    if isinstance(options, (str, bytes)) or not isinstance(options, (list, tuple)) \
            or any(not isinstance(o, str) for o in options):
        raise RichMsgError("options must be a list of strings")
    if isinstance(selectable, bool) or not isinstance(selectable, int):
        raise RichMsgError("selectable must be an int")
    opts = [o.strip() for o in options if o.strip()]
    if not (2 <= len(opts) <= 12):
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
    _req_str(name, "event name"); _opt_str(description, "description")
    _opt_str(location_name, "location_name"); _opt_str(join_link, "join_link")
    _num(start_ts, "start_ts")
    if end_ts is not None and _num(end_ts, "end_ts") <= start_ts:
        raise RichMsgError("end_ts must be after start_ts")
    return _spec("event", {"name": name, "description": description,
                           "location": {"name": location_name} if location_name else None,
                           "joinLink": join_link or None, "startTime": int(start_ts),
                           "endTime": int(end_ts) if end_ts else None, "isCanceled": False})


def build_document(*, file_name: str, mimetype: str, caption: str = "", page_count: int | None = None) -> dict:
    _req_str(file_name, "file_name"); _opt_str(caption, "caption")
    if "/" in file_name or "\\" in file_name or ".." in file_name:
        raise RichMsgError("file_name must be a plain name, no path")
    if not isinstance(mimetype, str) or "/" not in mimetype:
        raise RichMsgError("file_name and mimetype required")
    if page_count is not None:
        _pos_int(page_count, "page_count")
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
    refused. Same labelling as payment requests: creative/test
    labelled in-card, real unlabelled; no moral gate on amount,
    relation, or consent context (wave 57)."""
    _req_str(invoice_id, "invoice_id"); _opt_str(issuer, "issuer")
    _opt_str(note, "note")
    if isinstance(items, (str, bytes, dict)) or not isinstance(items, (list, tuple)) or not items:
        raise RichMsgError("invoice_id and >=1 line item required")
    if due_ts is not None:
        _num(due_ts, "due_ts")
    if total_minor is not None and (isinstance(total_minor, bool)
                                    or not isinstance(total_minor, int)):
        raise RichMsgError("total_minor must be integer minor units")
    norm, computed = [], 0
    for it in items:
        if not isinstance(it, dict):
            raise RichMsgError("each line item must be an object")
        qty, unit = it.get("qty", 1), it.get("unit_minor")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            raise RichMsgError("line item qty must be a positive int")
        _check_money(unit, currency)
        if not isinstance(it.get("label"), str) or not it["label"].strip():
            raise RichMsgError("line item label required")
        computed += qty * unit
        norm.append({"label": it["label"], "qty": qty, "unit_minor": unit,
                     "line_minor": qty * unit})
    if total_minor is not None and total_minor != computed:
        raise RichMsgError("invoice total_minor does not match computed total")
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
    _req_str(media_ref, "media_ref"); _opt_str(caption, "caption")
    _opt_str(pack, "pack")
    if "/" in media_ref or "\\" in media_ref or ".." in media_ref:
        raise RichMsgError("media_ref must be a plain reference, no path")
    if not isinstance(animated, bool):
        raise RichMsgError("animated must be a boolean")
    return _spec("sticker",
                 {"mimetype": "image/webp", "mediaRef": media_ref,
                  "isAnimated": animated, "caption": caption, "pack": pack},
                 {"note": "media upload/keys are a route-adapter concern; spec only"})


def _inner_spec(inner):
    if not isinstance(inner, dict) or inner.get("kind") not in BY_KEY \
            or not isinstance(inner.get("fields"), dict):
        raise RichMsgError("inner must be a richmsg spec object")
    return inner


def wrap_view_once(inner: dict) -> dict:
    return _spec("view_once", {"message": _inner_spec(inner)})


def wrap_ephemeral(inner: dict, expiration_s: int) -> dict:
    _pos_int(expiration_s, "expiration_s")
    return _spec("ephemeral", {"message": _inner_spec(inner),
                               "expiration": expiration_s})


def assert_label_intact(spec: dict) -> None:
    """A labelled (creative/test) payment spec must still carry its label
    in-card; stripping it is a hard error, checked again at send time."""
    if not isinstance(spec, dict) or spec.get("kind") not in BY_KEY \
            or not isinstance(spec.get("fields"), dict):
        raise RichMsgError("spec must be a richmsg spec object")
    if spec.get("meta") is not None and not isinstance(spec["meta"], dict):
        raise RichMsgError("spec.meta must be an object")
    guard = (spec.get("meta") or {}).get("guard") or {}
    if not isinstance(guard, dict):
        raise RichMsgError("spec.meta.guard must be an object")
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
                raise RichMsgError("no interactive mapping for button kind")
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
    raise RichMsgError("no interactive conversion for that kind")
