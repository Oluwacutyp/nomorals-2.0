"""nomorals.richmsg — WhatsApp rich-message studio (wave 25).

Native typed builders + creative card engine + confirmation/audit ledger +
Telegram parity, over pure specs and a fake transport.  Proto claims are
unverified (see catalog.py); no real traffic, credentials, or payments.
"""
from .catalog import BY_KEY, CATALOG, catalog_summary
from .core import (
                   Mode,
                   Relation,
                   RichMsgError,
                   assert_label_intact,
                   build_contact,
                   build_document,
                   build_event,
                   build_interactive_buttons,
                   build_invoice,
                   build_list_message,
                   build_live_location,
                   build_location,
                   build_order,
                   build_poll,
                   build_product_card,
                   build_request_payment,
                   build_sticker_card,
                   build_template_message,
                   format_amount,
                   guard_payment,
                   to_interactive_spec,
                   wrap_ephemeral,
                   wrap_view_once,
)
from .creative import (
                   ANIMATIONS,
                   LAYOUTS,
                   MOTIFS,
                   PALETTES,
                   TYPOGRAPHY,
                   animated_variant,
                   best_text_on,
                   contrast_ratio,
                   design_card,
                   generative_variant,
                   generative_variants,
                   palette_contrast_report,
                   personalize,
)
from .ledger import Ledger
from .parity import to_telegram
from .preview import render_html_preview, render_text_preview
from .query import RICHMSG_QUERY_ACTIONS, format_richmsg_query, richmsg_is_write, richmsg_query
from .studio import FakeTransport, RichMessageStudio
from .templates import OCCASIONS, build_occasion_card, occasion_catalog

__all__ = [n for n in dir() if not n.startswith("_")]
