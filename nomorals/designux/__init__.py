"""Design/UX department (Wave 32) — typography, visual identity
per tenant/season, rich cards with image/sticker/audio hooks,
message formatting, emoji/icon system, animation specs, delight/
easter eggs, fun-mechanics eval, A/B attractiveness, accessibility.

Standalone stdlib-only package: lifts out whole, imports nothing
from the rest of nomorals.  Fake transport only; no push from here.
Docs: ``git history``.
"""
from .accessibility import Audit, Finding, accessible_text, audit_card, audit_identity, audit_text
from .atelier_tokens import (
                            CHECKLIST,
                            CHECKLIST_CATEGORIES,
                            Check,
                            Mark,
                            MarkError,
                            MarkSet,
                            apply_overrides,
                            audit_mark_set,
                            audit_surface,
                            checklist_markdown,
                            diff_marks,
                            house_marks,
                            marks_card,
                            marks_for_theme,
                            validate_marks,
)
from .benchmark import ARCHETYPES, benchmark_report, score_identity_card, surpasses
from .card_atelier import (
                            CARD_KINDS,
                            CardArtError,
                            CardArtSpec,
                            FakeCardArtTransport,
                            atelier_integrator_bundle,
                            audit_card_art,
                            build_card_packet,
                            cache_stats,
                            card_art_for_day,
                            clear_cache,
                            deliver_card_art,
                            land_card_art,
                            pillow_status,
                            render_png,
                            render_svg,
                            rich_list_card_art,
                            scrub_name,
                            tournament_card_art,
)
from .cards import (
                            FakeMediaTransport,
                            MediaHook,
                            RichCard,
                            audio_cue_spec,
                            card_kinds,
                            sticker_pack_spec,
)
from .delight import EGGS, DelightEngine, EasterEgg, FunState, daily_surprise, seasonal_event
from .department import DECLARED_ACTIONS, DesignUXDepartment, parse_command
from .experiment import Experiment, Variant, attractiveness_score, evaluate_fun, wilson_interval
from .formatting import PLATFORMS, Block, Button, Message, Platform, button_tone, chunk, render
from .icons import ICONS, icon, kaomoji_for, labelled, strip_emoji
from .identity import (
                            SEASONS,
                            THEME_FAMILIES,
                            THEME_NAMES,
                            THEME_PICK,
                            Palette,
                            RotationPolicy,
                            RotationSlot,
                            ThemeDecision,
                            ThemeFamily,
                            VisualIdentity,
                            audit_theme,
                            contrast_ratio,
                            harmony,
                            identity_for,
                            repair_contrast,
                            rotation_schedule,
                            season_for,
                            theme_family,
                            theme_for_day,
                            theme_palette,
                            themed_identity,
)
from .motion import AnimationSpec, Keyframe, ease, preset, ticker_frames
from .motion_cards import (
                            ARENA_MOMENTS,
                            COMPOSITION_KINDS,
                            FakeMotionTransport,
                            FunExperiment,
                            MotionCardError,
                            Scene,
                            Storyboard,
                            analyse_flash,
                            arena_card,
                            audit_storyboard,
                            build_preview_packet,
                            critique_storyboard,
                            deliver_motion_packet,
                            festival_card,
                            generate_choreography,
                            generation_diversity,
                            kinetic_type_plan,
                            luminance_series,
                            motion_integrator_bundle,
                            motion_variants,
                            plan_fun_experiment,
                            reading_time_ms,
                            required_sample_size,
                            scene_dwell_ms,
                            vestibular_load,
)

# The declared command name for the arena composition (wave 53
# bundle / wave 54 wiring): same builder, command-shaped alias.
from .motion_cards import arena_card as arena_moment_card
from .themes import ThemePreview, preview_all, preview_theme, record_pick
from .typography import (
                            FONTS,
                            apply_font,
                            coverage,
                            display_width,
                            font_names,
                            plain,
                            readability,
                            style_text,
                            wrap_display,
)
from .wave46_design import (
                            ARENA_EVENTS,
                            PURPOSES,
                            AnimatedCardSpec,
                            ArenaDelightEngine,
                            DelightMoment,
                            EvolvedIdentity,
                            FakeDesignTransport,
                            PreviewPacket,
                            TypographyPairing,
                            animated_card_spec,
                            arena_event_names,
                            best_pairing,
                            continuity,
                            critique_design,
                            delight_moment,
                            evolution_timeline,
                            evolve_identity,
                            pair_typography,
                            particle_spec,
                            preview_all_themes,
                            preview_packet,
                            season_phase,
                            type_scale,
)

__all__ = [
    "DesignUXDepartment", "DECLARED_ACTIONS", "parse_command",
    "FONTS", "apply_font", "style_text", "plain", "coverage",
    "readability", "font_names", "display_width", "wrap_display",
    "Palette", "VisualIdentity", "identity_for", "season_for",
    "SEASONS",
    "contrast_ratio", "repair_contrast", "harmony",
    "ThemeFamily", "THEME_FAMILIES", "THEME_NAMES", "theme_family",
    "theme_palette", "themed_identity", "audit_theme",
    "RotationPolicy", "RotationSlot", "ThemeDecision",
    "rotation_schedule", "theme_for_day", "THEME_PICK",
    "ThemePreview", "preview_theme", "preview_all", "record_pick",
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
    # Wave 46 design deeper
    "ARENA_EVENTS", "PURPOSES", "arena_event_names",
    "EvolvedIdentity", "season_phase", "evolve_identity",
    "evolution_timeline", "continuity",
    "TypographyPairing", "pair_typography", "best_pairing", "type_scale",
    "AnimatedCardSpec", "animated_card_spec", "particle_spec",
    "DelightMoment", "delight_moment", "ArenaDelightEngine",
    "PreviewPacket", "preview_packet", "preview_all_themes",
    "critique_design", "FakeDesignTransport",
    # Card Atelier (generated card art -> PNG)
    "CARD_KINDS", "CardArtError", "CardArtSpec", "scrub_name",
    "land_card_art", "rich_list_card_art", "tournament_card_art",
    "card_art_for_day", "render_svg", "render_png", "pillow_status",
    "build_card_packet", "FakeCardArtTransport", "deliver_card_art",
    "audit_card_art", "cache_stats", "clear_cache",
    "atelier_integrator_bundle",
    # Motion Cards (generated storyboards; wave 54 wiring in
    # arena.motion_card_delivery — photo + TG live-edit lanes)
    "MotionCardError", "COMPOSITION_KINDS", "ARENA_MOMENTS",
    "Scene", "Storyboard", "festival_card", "arena_card",
    "arena_moment_card",
    "generate_choreography", "generation_diversity",
    "kinetic_type_plan", "reading_time_ms", "scene_dwell_ms",
    "analyse_flash", "luminance_series", "vestibular_load",
    "audit_storyboard", "critique_storyboard",
    "build_preview_packet", "FakeMotionTransport",
    "deliver_motion_packet",
    "motion_variants", "required_sample_size",
    "plan_fun_experiment", "FunExperiment",
    "motion_integrator_bundle",
    # House Marks (design tokens) + surface audit checklist
    "Mark", "MarkSet", "MarkError", "marks_for_theme", "house_marks",
    "apply_overrides", "diff_marks", "validate_marks",
    "Check", "CHECKLIST", "CHECKLIST_CATEGORIES", "audit_surface",
    "audit_mark_set", "checklist_markdown", "marks_card",
]
