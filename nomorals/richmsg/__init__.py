"""nomorals.richmsg — WhatsApp rich-message studio (wave 25).

Native typed builders + creative card engine + confirmation/audit ledger +
Telegram parity, over pure specs and a fake transport.  Proto claims are
unverified (see catalog.py); no real traffic, credentials, or payments.
"""
from .catalog import BY_KEY, CATALOG, catalog_summary
from .core import (Mode, Relation, RichMsgError, assert_label_intact, build_contact,
                   build_document, build_event, build_interactive_buttons, build_list_message,
                   build_live_location, build_location, build_order, build_poll,
                   build_product_card, build_request_payment, build_template_message,
                   format_amount, guard_payment, wrap_ephemeral, wrap_view_once)
from .creative import (LAYOUTS, PALETTES, TYPOGRAPHY, animated_variant, contrast_ratio,
                       design_card, generative_variant, personalize)
from .ledger import Ledger
from .parity import to_telegram
from .preview import render_html_preview, render_text_preview
from .studio import FakeTransport, RichMessageStudio

__all__ = [n for n in dir() if not n.startswith("_")]
