"""WhatsApp audio stickers (wave 25, Builder F).

Feature idea + headline protocol claims come from a third-party snippet
(credit: Rabbit); implementation here is original and every protocol claim
is labelled unverified until checked against a real client.  See
git history.
"""
from .commands import ALIASES, DeclaredIntent, IntentKind, ParityPlan, parity_plan, parse_command
from .exif import PackMetadata, read_pack_metadata, write_pack_metadata
from .media import (
                       MAX_AUDIO_SECONDS,
                       MAX_WEBP_BYTES,
                       STICKER_SIZE,
                       MediaPipeline,
                       probe_ffmpeg,
                       waveform_from_pcm_s16le,
)
from .protocol import (
                       ALL_CLAIMS,
                       AudioMedia,
                       AudioStickerMessage,
                       FieldClaim,
                       ProtoExtensionPlan,
                       Provenance,
                       StickerMedia,
                       decode_future_proof,
                       encode_future_proof,
)
from .query import (
                       AUDIOSTICKER_QUERY_ACTIONS,
                       audiosticker_is_write,
                       audiosticker_query,
                       format_audiosticker_query,
)
from .service import AudioStickerService, BuildResult
from .session import Principal, Session, SessionState, SessionStore

__all__ = [
    "ALIASES", "ALL_CLAIMS", "AUDIOSTICKER_QUERY_ACTIONS",
    "AudioMedia", "AudioStickerMessage",
    "AudioStickerService", "BuildResult", "DeclaredIntent", "FieldClaim",
    "IntentKind", "MAX_AUDIO_SECONDS", "MAX_WEBP_BYTES", "MediaPipeline",
    "PackMetadata", "ParityPlan", "Principal", "Provenance",
    "ProtoExtensionPlan", "STICKER_SIZE", "Session", "SessionState",
    "SessionStore", "StickerMedia", "decode_future_proof",
    "audiosticker_is_write", "audiosticker_query", "encode_future_proof",
    "format_audiosticker_query", "parity_plan", "parse_command",
    "probe_ffmpeg", "read_pack_metadata", "waveform_from_pcm_s16le",
    "write_pack_metadata",
]
