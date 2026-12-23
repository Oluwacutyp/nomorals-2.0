"""Occasion templates (wave 26): birthday / invite / menu / announcement /
invoice / event / poll-card / sticker-card / sale / thank-you / welcome /
reminder / congratulations / payment-card.

Each occasion is a complete little department: default design tokens
(palette/typography/layout/motif/animation), headline/body copy with
``{field}`` personalization, required fields, CTA buttons, and the typed
core builder it rides.  ``build_occasion_card`` validates required fields,
builds the underlying spec, applies the design (seed-generative overrides
allowed), and stamps ``meta.occasion`` + display lines for preview.

Safety is inherited, never re-invented: commerce occasions (invoice,
sale, payment_card) go through ``core.guard_payment`` — owner creative
unlimited but always labelled, test capped, stranger fake-payment
amounts refused even labelled, real mode needs consent context.
Non-commerce occasions carry ``not_a_payment_request`` in meta so a menu
price or birthday card can never be mistaken for a payment ask.
"""
from __future__ import annotations

from . import core
from .core import Mode, Relation, RichMsgError, format_amount
from .creative import design_card, personalize

# occasion -> defaults. ``kind`` names the core builder family.
OCCASIONS: dict[str, dict] = {
    "birthday": {
        "label": "Birthday", "kind": "interactive",
        "palette": "birthday_candy", "typography": "rounded",
        "layout": "center_stage", "motif": "balloons", "animation": "confetti_burst",
        "headline": "Happy birthday, {name}!", "body": "{message}",
        "required": ("name",), "cta": (("wish", "Send a wish"), ("gift", "Send a gift")),
        "commerce": False},
    "invite": {
        "label": "Invitation", "kind": "event",
        "palette": "royal", "typography": "display_serif",
        "layout": "poster", "motif": "laurel", "animation": "flip_card",
        "headline": "You're invited, {name}", "body": "{title} — {when} at {where}",
        "required": ("title", "start_ts"), "cta": (("rsvp_yes", "RSVP yes"), ("rsvp_no", "Can't make it")),
        "commerce": False},
    "menu": {
        "label": "Menu", "kind": "list",
        "palette": "sand_dune", "typography": "editorial",
        "layout": "menu_board", "motif": "none", "animation": "none",
        "headline": "{name} menu", "body": "{message}",
        "required": ("name", "items"), "cta": (("order", "Start an order"),),
        "commerce": False},
    "announcement": {
        "label": "Announcement", "kind": "interactive",
        "palette": "slate_pro", "typography": "grotesk",
        "layout": "banner_strip", "motif": "sunburst", "animation": "marquee",
        "headline": "{title}", "body": "{message}",
        "required": ("title", "message"), "cta": (("ack", "Got it"),),
        "commerce": False},
    "invoice": {
        "label": "Invoice", "kind": "invoice",
        "palette": "mono_ink", "typography": "mono_ticket",
        "layout": "invoice_sheet", "motif": "grid", "animation": "none",
        "headline": "Invoice {invoice_id}", "body": "{message}",
        "required": ("invoice_id", "items", "currency"),
        "cta": (("pay", "Pay invoice"), ("question", "Ask a question")),
        "commerce": True},
    "event": {
        "label": "Event", "kind": "event",
        "palette": "ocean_depth", "typography": "techno",
        "layout": "split_header", "motif": "topography", "animation": "pulse_ring",
        "headline": "{title}", "body": "{when} · {where}",
        "required": ("title", "start_ts"), "cta": (("join", "Join"), ("remind", "Remind me")),
        "commerce": False},
    "poll_card": {
        "label": "Poll card", "kind": "poll",
        "palette": "citrus_pop", "typography": "grotesk",
        "layout": "poll_bars", "motif": "checker", "animation": "bounce_in",
        "headline": "{question}", "body": "Tap to vote, {name}",
        "required": ("question", "options"), "cta": (),
        "commerce": False},
    "sticker_card": {
        "label": "Sticker card", "kind": "sticker",
        "palette": "lavender_mist", "typography": "handwritten_note",
        "layout": "sticker_square", "motif": "sparkles", "animation": "float",
        "headline": "{title}", "body": "{message}",
        "required": ("media_ref",), "cta": (("save", "Save sticker"),),
        "commerce": False},
    "sale": {
        "label": "Sale / product", "kind": "product",
        "palette": "crimson_stage", "typography": "condensed_poster",
        "layout": "hero_amount", "motif": "sunburst", "animation": "shimmer",
        "headline": "{title}", "body": "{message}",
        "required": ("product_id", "title", "price_minor", "currency"),
        "cta": (("buy", "Buy"), ("details", "Details")),
        "commerce": True},
    "payment_card": {
        "label": "Payment card", "kind": "request_payment",
        "palette": "midnight_gold", "typography": "grotesk",
        "layout": "hero_amount", "motif": "rings", "animation": "count_up",
        "headline": "{name}, this one's for you", "body": "{message}",
        "required": ("amount_minor", "currency", "request_from"),
        "cta": (("pay", "Pay"),),
        "commerce": True},
    "thank_you": {
        "label": "Thank you", "kind": "interactive",
        "palette": "rose_quartz", "typography": "editorial",
        "layout": "card_stack", "motif": "hearts", "animation": "float",
        "headline": "Thank you, {name}", "body": "{message}",
        "required": ("name",), "cta": (("reply", "Reply"),),
        "commerce": False},
    "welcome": {
        "label": "Welcome", "kind": "interactive",
        "palette": "forest_moss", "typography": "rounded",
        "layout": "center_stage", "motif": "waves", "animation": "bounce_in",
        "headline": "Welcome, {name}!", "body": "{message}",
        "required": ("name",), "cta": (("start", "Get started"), ("tour", "Take the tour")),
        "commerce": False},
    "reminder": {
        "label": "Reminder", "kind": "interactive",
        "palette": "pix_green", "typography": "grotesk",
        "layout": "ticket", "motif": "rings", "animation": "pulse_ring",
        "headline": "Reminder: {title}", "body": "{message}",
        "required": ("title",), "cta": (("done", "Done"), ("snooze", "Snooze")),
        "commerce": False},
    "congratulations": {
        "label": "Congratulations", "kind": "interactive",
        "palette": "sunset", "typography": "display_serif",
        "layout": "poster", "motif": "stars", "animation": "confetti_burst",
        "headline": "Congratulations, {name}!", "body": "{message}",
        "required": ("name",), "cta": (("celebrate", "Celebrate"),),
        "commerce": False},
}


def occasion_catalog() -> list[dict]:
    """Public occasion list (defaults + required fields), for pickers."""
    return [{"id": oid, "label": o["label"], "kind": o["kind"],
             "commerce": o["commerce"], "required": list(o["required"]),
             "palette": o["palette"], "layout": o["layout"],
             "motif": o["motif"], "animation": o["animation"]}
            for oid, o in sorted(OCCASIONS.items())]


def _display_lines(occasion: str, fields: dict, spec: dict) -> list[str]:
    lines: list[str] = []
    if occasion == "menu":
        cur = fields.get("currency", "USD")
        for it in fields["items"]:
            price = (format_amount(it["price_minor"], cur)
                     if isinstance(it.get("price_minor"), int) else "")
            lines.append(f"{it['label']} — {price}".rstrip(" —"))
    elif occasion == "invoice":
        cur = fields["currency"]
        for it in spec["fields"]["items"]:
            lines.append(f"{it['qty']} × {it['label']} — "
                         f"{format_amount(it['line_minor'], cur)}")
        lines.append(f"Total — {format_amount(spec['fields']['total_minor'], cur)}")
    elif occasion == "poll_card":
        lines.extend(f"• {o}" for o in fields["options"])
    return lines


def build_occasion_card(occasion: str, fields: dict | None = None, *,
                        seed: str | None = None, personal: dict | None = None,
                        mode: Mode = Mode.CREATIVE_OWNER,
                        relation: Relation = Relation.OWNER_SELF,
                        consent_context: str = "", owner_override: bool = False,
                        **design_overrides) -> dict:
    """Build a designed occasion card spec.

    ``fields`` carries occasion data (see ``occasion_catalog`` required
    lists) plus optional ``message``/``name``/``title`` copy fields.
    Commerce occasions default to owner-creative (unlimited, labelled);
    pass ``mode``/``relation`` explicitly for test/real/stranger paths —
    the wave-25 safety gate decides, this layer never bypasses it.
    Design defaults come from the occasion; ``seed`` makes them
    generative; explicit design overrides win over both.
    """
    if occasion not in OCCASIONS:
        raise RichMsgError(f"unknown occasion {occasion!r} "
                           f"(known: {', '.join(sorted(OCCASIONS))})")
    occ = OCCASIONS[occasion]
    fields = dict(fields or {})
    missing = [f for f in occ["required"]
               if fields.get(f) in (None, "", [])]
    if missing:
        raise RichMsgError(f"occasion {occasion} missing required fields: "
                           f"{', '.join(missing)}")
    copy_fields = {**fields, **(personal or {}),
                   "message": fields.get("message", "")}
    headline = personalize(occ["headline"], copy_fields)
    body = personalize(occ["body"], copy_fields).strip(" —·")
    guard_kw = dict(mode=mode, relation=relation,
                    consent_context=consent_context,
                    owner_override=owner_override)

    kind = occ["kind"]
    if kind == "interactive":
        spec = core.build_interactive_buttons(
            body="\n".join(x for x in (headline, body) if x),
            buttons=[{"id": bid, "text": text} for bid, text in occ["cta"]],
            header=occ["label"], footer=fields.get("footer", ""))
    elif kind == "event":
        spec = core.build_event(
            name=str(fields["title"]), start_ts=fields["start_ts"],
            end_ts=fields.get("end_ts"), description=body,
            location_name=str(fields.get("where", "")),
            join_link=str(fields.get("join_link", "")))
    elif kind == "list":  # menu
        cur = fields.get("currency", "USD")
        rows = []
        for i, it in enumerate(fields["items"]):
            if not str(it.get("label", "")).strip():
                raise RichMsgError("menu item label required")
            desc = (format_amount(it["price_minor"], cur)
                    if isinstance(it.get("price_minor"), int)
                    else str(it.get("description", "")))
            rows.append({"id": str(it.get("id", f"item-{i}")),
                         "title": str(it["label"]), "description": desc})
        spec = core.build_list_message(
            title=headline, button_text="View menu",
            sections=[{"title": str(fields.get("section", "Menu")), "rows": rows}],
            description=body)
    elif kind == "invoice":
        spec = core.build_invoice(
            invoice_id=str(fields["invoice_id"]), items=fields["items"],
            currency=fields["currency"], issuer=str(fields.get("issuer", "")),
            note=str(fields.get("message", "")), due_ts=fields.get("due_ts"),
            total_minor=fields.get("total_minor"), **guard_kw)
    elif kind == "poll":
        spec = core.build_poll(question=str(fields["question"]),
                               options=list(fields["options"]),
                               selectable=int(fields.get("selectable", 1)))
    elif kind == "sticker":
        spec = core.build_sticker_card(
            media_ref=str(fields["media_ref"]),
            caption=body or headline,
            animated=bool(fields.get("animated", False)),
            pack=str(fields.get("pack", "")))
    elif kind == "product":
        spec = core.build_product_card(
            product_id=str(fields["product_id"]), name=str(fields["title"]),
            price_minor=fields["price_minor"], currency=fields["currency"],
            description=body, business_owner_jid=str(fields.get("seller_jid", "")),
            mode=mode, relation=relation, consent_context=consent_context)
    elif kind == "request_payment":
        spec = core.build_request_payment(
            amount_minor=fields["amount_minor"], currency=fields["currency"],
            request_from=str(fields["request_from"]),
            note=str(fields.get("message", "")), **guard_kw)
    else:  # pragma: no cover - catalog is closed above
        raise RichMsgError(f"occasion {occasion} kind {kind} unimplemented")

    design_kw = {"palette": occ["palette"], "typography": occ["typography"],
                 "layout": occ["layout"], "motif": occ["motif"],
                 "animation": occ["animation"]}
    if seed:  # generative seed replaces occasion defaults wholesale
        design_kw = {}
    design_kw.update(design_overrides)
    spec = design_card(spec, seed=seed, personal=copy_fields,
                       headline=occ["headline"], occasion=occasion, **design_kw)
    spec["meta"] = {**spec["meta"],
                    "occasion": occasion,
                    "occasion_label": occ["label"],
                    "headline": spec["meta"]["design"]["headline"],
                    "body": body,
                    "cta": [{"id": bid, "text": text} for bid, text in occ["cta"]],
                    "display_lines": _display_lines(occasion, fields, spec),
                    "commerce": occ["commerce"],
                    "not_a_payment_request": not occ["commerce"]}
    return spec
