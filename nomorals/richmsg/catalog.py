"""Audit catalog of WhatsApp proto message types.

PROVENANCE DISCIPLINE: every proto name / field claim below is labelled
``unverified``.  These names come from public reverse-engineering folklore
(Baileys / whatsmeow type names as commonly cited) and from the Silent Tech
screenshot that motivated this wave (a ``requestPaymentMessage`` creative
card).  Nothing here was verified against a live WhatsApp client, a captured
wire frame, or official Meta documentation in this wave, and no field
numbers are asserted.  Route-support values are likewise claims to be
re-verified per route before any real send; ``unknown`` means exactly that.
"""
from __future__ import annotations

from dataclasses import dataclass, field

UNVERIFIED = "unverified: public RE folklore / screenshot claim, not wire-verified in wave25"
ROUTES = ("baileys", "whatsmeow", "cloud_api")
# support vocabulary: claimed-supported | claimed-partial | claimed-unsupported | unknown
DEVON_STATUSES = ("studio-builder", "studio-spec-only", "planned", "elsewhere-unverified", "not-implemented")


@dataclass(frozen=True)
class CatalogEntry:
    key: str
    category: str
    proto_name: str            # claimed proto message name (unverified)
    claimed_fields: tuple      # claimed field names (unverified, no numbers asserted)
    routes: dict               # route -> claimed support
    devon_status: str
    builder: str | None = None
    notes: str = ""
    provenance: str = UNVERIFIED

    def __post_init__(self):
        assert set(self.routes) == set(ROUTES), self.key
        assert self.devon_status in DEVON_STATUSES, self.key
        assert "unverified" in self.provenance

    def to_dict(self) -> dict:
        return {"key": self.key, "category": self.category, "proto_name": self.proto_name,
                "claimed_fields": list(self.claimed_fields), "routes": dict(self.routes),
                "devon_status": self.devon_status, "builder": self.builder,
                "notes": self.notes, "provenance": self.provenance}


def _e(key, cat, proto, fields, b, w, c, status, builder=None, notes=""):
    return CatalogEntry(key, cat, proto, tuple(fields),
                        {"baileys": b, "whatsmeow": w, "cloud_api": c}, status, builder, notes)


S, P, U, K = "claimed-supported", "claimed-partial", "claimed-unsupported", "unknown"

CATALOG: tuple[CatalogEntry, ...] = (
    # --- commerce / payments ---
    _e("request_payment", "commerce", "requestPaymentMessage",
       ("currencyCodeIso4217", "amount1000", "requestFrom", "noteMessage", "expiryTimestamp", "amount", "background"),
       S, S, U, "studio-builder", "build_request_payment",
       "Motivating screenshot: creative card, huge BRL amount. amount1000 = milli-units claim."),
    _e("send_payment", "commerce", "sendPaymentMessage",
       ("currencyCodeIso4217", "amount1000", "requestMessageKey", "noteMessage", "transactionTimestamp"),
       P, P, U, "studio-spec-only", None, "Real money movement: spec only, never sent by studio."),
    _e("decline_payment", "commerce", "declinePaymentRequestMessage",
       ("key",), P, P, U, "planned"),
    _e("order", "commerce", "orderMessage",
       ("orderId", "thumbnail", "itemCount", "status", "surface", "message", "orderTitle", "sellerJid", "token", "totalAmount1000"),
       S, P, P, "studio-builder", "build_order"),
    _e("product", "commerce", "productMessage",
       ("product", "businessOwnerJid"), S, P, P, "studio-builder", "build_product_card"),
    _e("catalog", "commerce", "catalogMessage", ("catalog",), P, K, P, "planned"),
    _e("invoice", "commerce", "invoiceMessage", ("note", "attachmentMimetype", "attachmentMediaKey"),
       P, K, U, "studio-builder", "build_invoice",
       "Wave 26: typed builder with line items + payment safety gate; wire claims still unverified."),
    # --- interactive ---
    _e("interactive", "interactive", "interactiveMessage",
       ("header", "body", "footer", "nativeFlowMessage", "carouselMessage"), S, S, P,
       "studio-builder", "build_interactive_buttons"),
    _e("buttons", "interactive", "buttonsMessage",
       ("contentText", "footerText", "buttons", "headerType"), P, P, P,
       "studio-builder", "build_interactive_buttons", "Legacy; often degraded/blocked for unofficial routes (claim)."),
    _e("list", "interactive", "listMessage",
       ("title", "description", "buttonText", "listType", "sections", "footerText"), P, P, P,
       "studio-builder", "build_list_message"),
    _e("template", "interactive", "templateMessage",
       ("hydratedTemplate", "hydratedFourRowTemplate"), P, P, S, "studio-builder", "build_template_message",
       "Cloud API template messages are the officially documented route (claim)."),
    _e("buttons_response", "interactive", "buttonsResponseMessage",
       ("selectedButtonId", "contextInfo"), S, S, P, "planned"),
    _e("list_response", "interactive", "listResponseMessage",
       ("title", "listType", "singleSelectReply", "contextInfo"), S, S, P, "planned"),
    _e("interactive_response", "interactive", "interactiveResponseMessage",
       ("body", "nativeFlowResponseMessage", "contextInfo"), S, S, P, "planned"),
    # --- place / people / time ---
    _e("location", "place", "locationMessage",
       ("degreesLatitude", "degreesLongitude", "name", "address", "url", "jpegThumbnail"),
       S, S, S, "studio-builder", "build_location"),
    _e("live_location", "place", "liveLocationMessage",
       ("degreesLatitude", "degreesLongitude", "accuracyInMeters", "speedInMps", "degreesClockwiseFromMagneticNorth", "caption", "sequenceNumber", "timeOffset"),
       S, S, U, "studio-builder", "build_live_location"),
    _e("contact", "people", "contactMessage", ("displayName", "vcard"), S, S, S,
       "studio-builder", "build_contact"),
    _e("contacts_array", "people", "contactsArrayMessage", ("displayName", "contacts", "contextInfo"),
       S, S, U, "planned"),
    _e("poll", "social", "pollCreationMessage",
       ("name", "options", "selectableOptionsCount", "contextInfo"), S, S, U,
       "studio-builder", "build_poll"),
    _e("poll_update", "social", "pollUpdateMessage", ("pollCreationMessageKey", "vote", "senderTimestampMs"),
       S, S, U, "planned"),
    _e("event", "social", "eventMessage",
       ("name", "description", "location", "joinLink", "startTime", "endTime", "isCanceled"),
       P, P, U, "studio-builder", "build_event"),
    _e("group_invite", "social", "groupInviteMessage",
       ("groupJid", "inviteCode", "inviteExpiration", "groupName", "caption", "jpegThumbnail"),
       S, S, U, "studio-spec-only"),
    _e("newsletter_invite", "channel", "newsletterAdminInviteMessage", ("newsletterJid", "newsletterName"),
       P, K, U, "planned"),
    # --- media ---
    _e("image", "media", "imageMessage", ("url", "mimetype", "caption", "fileSha256", "mediaKey", "width", "height"),
       S, S, S, "elsewhere-unverified"),
    _e("video", "media", "videoMessage", ("url", "mimetype", "caption", "seconds", "gifPlayback", "mediaKey"),
       S, S, S, "elsewhere-unverified"),
    _e("video_note", "media", "ptvMessage", ("url", "mimetype", "seconds", "mediaKey"),
       P, P, U, "planned", None, "Round video note; ptv = push-to-video claim."),
    _e("audio_voice", "media", "audioMessage", ("url", "mimetype", "seconds", "ptt", "waveform", "mediaKey"),
       S, S, S, "elsewhere-unverified", None, "ptt=true claim distinguishes voice note."),
    _e("document", "media", "documentMessage",
       ("url", "mimetype", "title", "fileName", "pageCount", "caption", "mediaKey"),
       S, S, S, "studio-builder", "build_document"),
    _e("sticker", "media", "stickerMessage",
       ("url", "mimetype", "isAnimated", "isAvatar", "isAiSticker", "mediaKey"),
       S, S, S, "studio-builder", "build_sticker_card",
       "Wave 26 card spec here; pack/save/react operations owned by stickers department."),
    _e("album", "media", "albumMessage", ("expectedImageCount", "expectedVideoCount", "contextInfo"),
       P, P, U, "planned"),
    _e("view_once", "media", "viewOnceMessage", ("message",), S, S, U, "studio-spec-only",
       None, "Wrapper claim; studio emits spec, route decides."),
    _e("ephemeral", "media", "ephemeralMessage", ("message",), S, S, U, "studio-spec-only",
       None, "Disappearing-message wrapper claim."),
    # --- message control ---
    _e("reaction", "control", "reactionMessage", ("key", "text", "senderTimestampMs"),
       S, S, S, "elsewhere-unverified"),
    _e("edit", "control", "protocolMessage: MESSAGE_EDIT", ("key", "editedMessage", "timestampMs"),
       S, S, U, "elsewhere-unverified"),
    _e("revoke", "control", "protocolMessage: REVOKE", ("key",), S, S, U, "elsewhere-unverified"),
    _e("pin", "control", "pinInChatMessage", ("key", "type", "senderTimestampMs"), P, P, U, "planned"),
    _e("keep", "control", "keepInChatMessage", ("key", "keepType", "timestampMs"), P, K, U, "planned"),
    _e("protocol", "control", "protocolMessage", ("type", "key", "ephemeralExpiration", "historySyncNotification"),
       S, S, U, "planned"),
    _e("device_sent", "control", "deviceSentMessage", ("destinationJid", "message"), S, S, U, "planned"),
    _e("bot_invoke", "control", "botInvokeMessage", ("message",), K, K, U, "not-implemented"),
    # --- text / rich text ---
    _e("text", "text", "conversation / extendedTextMessage",
       ("text", "matchedText", "description", "title", "previewType", "jpegThumbnail", "contextInfo"),
       S, S, S, "elsewhere-unverified"),
    _e("newsletter_status", "channel", "status / newsletter message variants",
       ("text", "backgroundArgb", "font"), P, P, U, "planned", None,
       "Status + channel posts; background/font claims unverified."),
    _e("scheduled_call", "social", "scheduledCallCreationMessage",
       ("scheduledTimestampMs", "callType", "title", "description"), K, K, U, "not-implemented"),
    _e("payment_invite", "commerce", "paymentInviteMessage", ("serviceType", "expiryTimestamp"),
       K, K, U, "not-implemented"),
    _e("rich_response_ai", "interactive", "richResponseMessage", ("messageType", "submessages"),
       K, K, U, "not-implemented", None, "AI rich-response claim; watch item for tech radar."),
)

BY_KEY = {e.key: e for e in CATALOG}


def catalog_summary() -> dict:
    from collections import Counter
    return {"total": len(CATALOG), "by_category": dict(Counter(e.category for e in CATALOG)),
            "by_devon_status": dict(Counter(e.devon_status for e in CATALOG)),
            "provenance": UNVERIFIED}
