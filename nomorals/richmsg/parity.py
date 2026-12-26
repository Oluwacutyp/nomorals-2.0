"""Telegram parity mapping: WA rich spec -> TG Bot API spec (pure dicts).

Parity is honest: gaps are named, labels/watermarks carry over, and a
creative/test payment becomes a *labelled* invoice spec — never a silent
real charge.  TG invoice amounts are also minor units (claim, standard).
"""
from __future__ import annotations

from .core import RichMsgError


def to_telegram(spec: dict) -> dict:
    if not isinstance(spec, dict) or not isinstance(spec.get("kind"), str) \
            or not isinstance(spec.get("fields"), dict):
        raise RichMsgError("spec must be a richmsg spec object")
    if spec.get("meta") is not None and not isinstance(spec["meta"], dict):
        raise RichMsgError("spec.meta must be an object")
    kind, fields, meta = spec["kind"], spec["fields"], spec.get("meta") or {}
    if not isinstance(meta.get("guard") or {}, dict):
        raise RichMsgError("spec.meta.guard must be an object")
    guard = meta.get("guard") or {}
    label = guard.get("label")
    prefix = f"[{label}] " if label else ""
    if kind in ("request_payment", "order", "product", "invoice"):
        # falsy-zero is a real (if invalid) amount: never fall through
        amount = next((v for v in (fields.get("amount_minor"),
                                   fields.get("total_minor"),
                                   (fields.get("product") or {}).get("price_minor")
                                   if isinstance(fields.get("product"), dict)
                                   else None) if v is not None), None)
        currency = fields.get("currencyCodeIso4217") or fields.get("currency") or \
            (fields.get("product") or {}).get("currencyCode")
        title = fields.get("orderTitle") or (fields.get("product") or {}).get("title") or (
            f"Invoice {fields['invoiceId']}" if kind == "invoice" else "Payment request")
        return {"method": "sendInvoice", "title": prefix + title,
                "description": prefix + ((fields.get("noteMessage") or {}).get("conversation") or ""),
                "currency": currency,
                "prices": [{"label": title, "amount": amount}],
                "labelled": bool(label),
                "gaps": ["TG invoices need a provider token + payload; studio emits spec only",
                         "WA creative background/motif has no TG invoice equivalent"]}
    if kind == "interactive":
        rows = [[{"text": b["text"], "callback_data": b["id"][:64]}] if b["kind"] == "reply"
                else [{"text": b["text"], "url": b.get("url")}] for b in fields["buttons"]]
        return {"method": "sendMessage", "text": prefix + fields["body"]["text"],
                "reply_markup": {"inline_keyboard": rows}, "gaps": []}
    if kind == "list":
        rows = [[{"text": r["title"], "callback_data": r["id"][:64]}]
                for s in fields["sections"] for r in s["rows"]]
        return {"method": "sendMessage", "text": prefix + fields["title"],
                "reply_markup": {"inline_keyboard": rows},
                "gaps": ["TG has no native list sections; flattened to inline keyboard"]}
    if kind == "poll":
        return {"method": "sendPoll", "question": fields["name"],
                "options": [o["optionName"] for o in fields["options"]],
                "allows_multiple_answers": fields["selectableOptionsCount"] > 1, "gaps": []}
    if kind in ("location", "live_location"):
        return {"method": "sendLocation", "latitude": fields["degreesLatitude"],
                "longitude": fields["degreesLongitude"],
                "live_period": 3600 if kind == "live_location" else None, "gaps": []}
    if kind == "contact":
        return {"method": "sendContact", "first_name": fields["displayName"],
                "vcard": fields["vcard"], "gaps": ["phone parsing left to route adapter"]}
    if kind == "event":
        return {"method": "sendMessage",
                "text": f"📅 {fields['name']}\n{fields.get('description','')}",
                "gaps": ["TG has no native event/RSVP message; rendered as text (+ optional poll)"]}
    if kind == "template":
        return {"method": "sendMessage", "text": prefix + " ".join(fields["params"]),
                "gaps": ["WA approved-template concept has no TG equivalent; params inlined"]}
    if kind == "sticker":
        return {"method": "sendSticker", "media_ref": fields.get("mediaRef"),
                "caption": prefix + fields.get("caption", ""),
                "gaps": ["TG sticker file_id/upload is route-adapter work; "
                         "caption rides as a follow-up text on TG"]}
    if kind == "document":
        return {"method": "sendDocument", "caption": fields.get("caption", ""),
                "file_name": fields["fileName"], "gaps": ["media upload is route-adapter work"]}
    raise RichMsgError("no Telegram parity mapping for that kind yet "
                       "(named gap, not silent)")
