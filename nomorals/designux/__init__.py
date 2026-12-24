"""Design/UX department (Wave 32) — typography, visual identity
per tenant/season, rich cards with image/sticker/audio hooks,
message formatting, emoji/icon system, animation specs, delight/
easter eggs, fun-mechanics eval, A/B attractiveness, accessibility.

Standalone stdlib-only package: lifts out whole, imports nothing
from the rest of nomorals.  Fake transport only; no push from here.
Docs: ``docs/WAVE32_DESIGN.md``.
"""
from .accessibility import (Audit, Finding, accessible_text, audit_card,
                            audit_identity, audit_text)
from .benchmark import ARCHETYPES, benchmark_report, score_identity_card, surpasses
from .cards import (FakeMediaTransport, MediaHook, RichCard,
                    audio_cue_spec, card_kinds, sticker_pack_spec)
from .delight import (EGGS, DelightEngine, EasterEgg, FunState,
                      daily_surprise, seasonal_event)
from .department import DECLARED_ACTIONS, DesignUXDepartment, parse_command
from .experiment import (Experiment, Variant, attractiveness_score,
                         evaluate_fun, wilson_interval)
from .formatting import (PLATFORMS, Block, Button, Message, Platform,
                         button_tone, chunk, render)
from .icons import ICONS, icon, kaomoji_for, labelled, strip_emoji
from .identity import (Palette, VisualIdentity, contrast_ratio,
                       harmony, identity_for, repair_contrast, season_for)
from .motion import AnimationSpec, Keyframe, ease, preset, ticker_frames
from .typography import (FONTS, apply_font, coverage, display_width,
                         font_names, plain, readability, style_text,
                         wrap_display)

__all__ = [
    "DesignUXDepartment", "DECLARED_ACTIONS", "parse_command",
    "FONTS", "apply_font", "style_text", "plain", "coverage",
    "readability", "font_names", "display_width", "wrap_display",
    "Palette", "VisualIdentity", "identity_for", "season_for",
    "contrast_ratio", "repair_contrast", "harmony",
    "RichCard", "MediaHook", "FakeMediaTransport", "card_kinds",
    "sticker_pack_spec", "audio_cue_spec",
    "Message", "Block", "Button", "Platform", "PLATFORMS", "render",
    "chunk", "button_tone",
    "ICONS", "icon", "labelled", "strip_emoji", "kaomoji_for",
    "AnimationSpec", "Keyframe", "preset", "ease", "ticker_frames",
    "EasterEgg", "EGGS", "DelightEngine", "FunState",
    "seasonal_event", "daily_surprise",
    "Experiment", "Variant", "evaluate_fun", "attractiveness_score",
    "wilson_interval",
    "Audit", "Finding", "audit_text", "audit_identity", "audit_card",
    "accessible_text",
    "ARCHETYPES", "benchmark_report", "score_identity_card", "surpasses",
]
