"""Studio facade: multi-tenant, fake transport, end-to-end flow.

Nothing here touches a real WhatsApp/Telegram route, credential, or payment.
``FakeTransport`` records specs per tenant; a real route adapter (Baileys /
whatsmeow / Cloud, owned by sibling departments) would consume confirmed
specs only, after re-verifying the unverified proto claims in catalog.py.
"""
from __future__ import annotations

import copy
import secrets

from . import core
from .core import Mode, Relation, RichMsgError, assert_label_intact
from .creative import design_card
from .ledger import Ledger
from .parity import to_telegram
from .preview import render_html_preview, render_text_preview
from .templates import build_occasion_card

COMMERCE_KINDS = {"request_payment", "order", "product", "invoice"}


class FakeTransport:
    def __init__(self):
        self.sent: list[dict] = []

    def send(self, tenant_id: str, spec: dict, to: str) -> dict:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise RichMsgError("tenant_id required (non-empty string)")
        if not isinstance(to, str) or not to.strip():
            raise RichMsgError("to required (non-empty string)")
        assert_label_intact(spec)
        receipt = {"transport": "fake", "tenant_id": tenant_id, "to": to,
                   "kind": spec["kind"], "message_id": "fake_" + secrets.token_hex(8)}
        self.sent.append({**receipt, "spec": copy.deepcopy(spec)})
        return receipt


class RichMessageStudio:
    def __init__(self, ledger: Ledger, transport: FakeTransport | None = None):
        self.ledger = ledger
        self.transport = transport or FakeTransport()
        self._templates: dict[str, dict] = {}  # (tenant, name) -> design kwargs

    # -- creative templates, tenant-isolated --
    def save_template(self, tenant_id: str, name: str, design_kwargs: dict) -> None:
        if not isinstance(tenant_id, str) or not tenant_id.strip() \
                or not isinstance(name, str) or not name.strip():
            raise RichMsgError("tenant_id and template name required")
        if not isinstance(design_kwargs, dict):
            raise RichMsgError("design_kwargs must be an object")
        self._templates[(tenant_id, name)] = dict(design_kwargs)

    def get_template(self, tenant_id: str, name: str) -> dict:
        try:
            return dict(self._templates[(tenant_id, name)])
        except KeyError:
            raise RichMsgError("template not found for tenant") from None

    # -- headline flow: the screenshot, beaten --
    def creative_payment_card(self, *, tenant_id: str, amount_minor: int, currency: str,
                              request_from: str, note: str = "", seed: str | None = None,
                              personal: dict | None = None, relation: Relation = Relation.OWNER_SELF,
                              **design_kwargs) -> dict:
        """Owner creative card: unlimited amount, always labelled + watermarked,
        generative design, text+HTML preview, TG parity — as one bundle."""
        spec = core.build_request_payment(
            amount_minor=amount_minor, currency=currency, request_from=request_from,
            note=note, mode=Mode.CREATIVE_OWNER, relation=relation)
        spec = design_card(spec, seed=seed, personal=personal, **design_kwargs)
        return {"spec": spec, "preview_text": render_text_preview(spec),
                "preview_html": render_html_preview(spec), "telegram": to_telegram(spec)}

    def occasion_card(self, occasion: str, fields: dict | None = None, **kwargs) -> dict:
        """Any wave-26 occasion as one bundle: spec + text/HTML preview +
        Telegram parity. Commerce occasions keep their labels/caps and
        still require the confirmation flow to send (``send_direct``
        refuses them); this only builds + previews."""
        spec = build_occasion_card(occasion, fields, **kwargs)
        try:
            telegram = to_telegram(spec)
        except RichMsgError as exc:
            telegram = {"method": None, "gaps": [str(exc)]}
        return {"spec": spec, "preview_text": render_text_preview(spec),
                "preview_html": render_html_preview(spec), "telegram": telegram}

    # -- confirmed send flow (commerce must confirm; others may too) --
    def draft(self, tenant_id: str, spec: dict, idempotency_key: str) -> dict:
        return self.ledger.create_draft(tenant_id, spec, idempotency_key)

    def request_confirmation(self, tenant_id: str, intent_id: str) -> dict:
        return self.ledger.request_confirmation(tenant_id, intent_id)

    def confirm_and_send(self, tenant_id: str, intent_id: str, token: str, to: str) -> dict:
        if self.ledger.state(tenant_id, intent_id) == "sent":
            return self.ledger.mark_sent(tenant_id, intent_id, {})  # replay, no resend
        self.ledger.confirm(tenant_id, intent_id, token)
        spec = self.ledger.get_spec(tenant_id, intent_id)
        receipt = self.transport.send(tenant_id, spec, to)
        return self.ledger.mark_sent(tenant_id, intent_id, receipt)

    def send_direct(self, tenant_id: str, spec: dict, to: str) -> dict:
        """Non-commerce only. Commerce/payment always goes through confirmation."""
        assert_label_intact(spec)
        if spec["kind"] in COMMERCE_KINDS:
            raise RichMsgError("commerce/payment specs require the confirmation flow")
        return self.transport.send(tenant_id, spec, to)
