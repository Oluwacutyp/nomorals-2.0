"""Devon's style-agnostic video edit engine.

Composable primitives with no aesthetic baked in — timeline model,
parameterized effects/transitions, text layers, layered audio, and an
ffmpeg renderer. Styles (phonk, documentary, vlog, …) live in
:mod:`nomorals.media.contentops.styles` and compose these primitives.
"""

from .audio import (
    AudioLayer,
    AudioMix,
    detect_onsets,
    make_music_bed,
    mix_layers,
    normalize_loudness,
)
from .audio_ops import (
    EMOTIONS,
    EmotionOp,
    LoudnessSpec,
    SpatialParams,
    StemSet,
    ambience_filter,
    check_loudness,
    emotion_op_for_line,
    emotion_timeline,
    loudness_spec_for,
    neural_emotion_available,
    separate_stems,
    spatial_filter,
    stem_mix,
)
from .beat_cut import (
    beat_cut_segments,
    beat_grid,
    cut_to_beats,
    plan_beat_cuts,
    snap_to_beat,
)
from .board import (
    SHAPE_TYPES,
    THEMES,
    BoardBinding,
    BoardDocument,
    BoardError,
    BoardShape,
    BoardStore,
    board_from_diagram,
    board_live_html,
    default_boards_dir,
    render_board,
    write_board_page,
)
from .document import (
    TRACK_KINDS,
    DocTrack,
    Document,
    UndoStack,
    audio_document,
    diff_documents,
    image_document,
    transcript_document,
    voiceover_document,
)
from .effects import (
    DEFERRED_EFFECTS,
    EFFECT_PROPERTIES,
    EFFECTS,
    KEYFRAMABLE_PARAMS,
    PROPERTY_EFFECTS,
    ParamSpec,
    _effect_filter,
    effect_properties,
    effect_property_path,
    effect_rung,
    keyframable_family,
    keyframable_params,
    list_effects,
    validate_effect_params,
)
from .formats import (
    FormatError,
    FormatSpec,
    ResolvedFormat,
    apply_format,
    formats_data,
    get_format,
    list_formats,
    load_format_file,
    pack_for_format,
    register_format,
    resolve_format,
    scaffold_format,
    validate_format,
)
from .frametime import (
    FrameGrid,
    frame_grid,
    quantize_seconds,
    sum_frame_durations,
)
from .genops import GEN_OPS, apply_genop, execute_genop, genop_to_spec, validate_genop
from .host import HostCapabilities, LocalHost, RenderHost, probe_host
from .image_four import (
    finish_pass,
    multi_ref_identity,
    neural_relight_available,
    pose_control,
    pose_control_image,
    relight_after_composite,
    text_fidelity_finish,
)
from .keyframes import Keyframe, KeyframeTrack
from .pure_render import (
    PROXY_HEIGHT,
    apply_pack,
    canonical_spec_dict,
    proxy_spec,
    render_cache_key,
    render_proxy_then_full,
    render_pure,
    source_fingerprint,
)
from .qa_measure import (
    check_lighting_palette,
    check_typography,
    check_word_sync,
    detect_duplicated_frames,
    measure_beat_sync,
    measure_lighting_signalstats,
    measure_loudness,
    measure_motion_smoothness,
    ocr_engine_name,
    ocr_image,
)
from .qc import (
    CONTACT_SHEET_PASSES,
    MEASURER_RUNGS,
    build_contact_sheet,
    measure_render,
    qc_render,
)
from .quality_gate import QualityGate, auto_fix, quality_gate
from .render import (
    HEIGHT,
    WIDTH,
    apply_effect,
    assemble_segments,
    plan_from_cut_points,
    render_document,
    render_timeline,
    render_vertical,
)
from .render_queue import (
    PROXY_HEIGHT as RENDER_PROXY_HEIGHT,
)
from .render_queue import (
    RenderFailure,
    RenderQueue,
    Segment,
    resolve_render_profile,
    segments_for_ranges,
)
from .scene import SCENE_KINDS, Scene, scenes_to_edit_spec
from .scene3d import (
    ANIMATED_PROPS,
    LIGHT_KINDS,
    MATERIAL_KINDS,
    MESH_KINDS,
    NODE_KINDS,
    PRIMITIVES,
    RENDERER_SURFACES,
    AnimKey,
    AnimTrack,
    Camera,
    FrameState,
    Light,
    Material,
    Mesh,
    RendererCapabilities,
    RendererProbe,
    Rotation,
    Scene3D,
    Scene3DError,
    SceneNode,
    SceneRenderer,
    Transform,
    capability_gaps,
    get_renderer,
    register_renderer,
    registered_renderers,
    render_scene,
    renderer_status,
    reset_renderers,
    resolve_renderer,
    scene_requirements,
    scene_state_at,
    scene_state_dict,
    unregister_renderer,
)
from .spec import EditSpec, render, render_report
from .text import (
    STTTranscriber,
    TextLayer,
    Transcriber,
    build_captions,
    burn_text_layers,
    captions_from_audio,
    captions_sidecar,
    estimate_word_timings,
    karaoke_layer,
    layer_to_ass,
    words_to_ass,
)
from .timeline import (
    Clip,
    Effect,
    OverlayTrack,
    Timeline,
    Track,
    Transition,
    canonical_effect,
)
from .transcript import compile_transcript_edit, keeps_for
from .transitions import is_overlap, list_transitions, validate_transition
from .video_four import (
    ASPECTS,
    auto_broll,
    match_cut_score,
    match_cuts,
    reframe,
    reframe_dims,
    tighten,
    tighten_keeps,
)

__all__ = [
    # timeline model
    "Clip", "Effect", "Track", "Timeline", "Transition",
    "canonical_effect",
    # rational time (Wave 1.2a) + keyframes (1.2c)
    "FrameGrid", "frame_grid", "quantize_seconds", "sum_frame_durations",
    "Keyframe", "KeyframeTrack", "KEYFRAMABLE_PARAMS",
    "keyframable_params",
    # multi-track model (Wave 1.2b)
    "OverlayTrack",
    # render host seam (Wave 1.2d)
    "HostCapabilities", "RenderHost", "LocalHost", "probe_host",
    # effects / transitions
    "EFFECTS", "list_effects", "is_overlap", "list_transitions",
    "validate_transition",
    # effect property registry (Wave 5 — EffectCraft property paths)
    "EFFECT_PROPERTIES", "PROPERTY_EFFECTS", "DEFERRED_EFFECTS",
    "ParamSpec", "effect_properties", "effect_property_path",
    "effect_rung", "keyframable_family", "validate_effect_params",
    # text
    "TextLayer", "words_to_ass", "layer_to_ass", "estimate_word_timings",
    "build_captions", "burn_text_layers",
    # caption timing provenance (§2.4)
    "Transcriber", "STTTranscriber", "captions_from_audio",
    "captions_sidecar", "karaoke_layer",
    # audio
    "AudioLayer", "AudioMix", "mix_layers", "normalize_loudness",
    "make_music_bed", "detect_onsets",
    # render
    "WIDTH", "HEIGHT", "apply_effect", "assemble_segments",
    "plan_from_cut_points", "render_timeline", "render_vertical",
    "render_document",
    # beat-grid cutting (the T3 rung: measure → plan → assemble)
    "beat_grid", "snap_to_beat", "plan_beat_cuts",
    "beat_cut_segments", "cut_to_beats",
    # spec
    "EditSpec", "render", "render_report",
    # transcript → spec compiler (the one transcript-edit path)
    "compile_transcript_edit", "keeps_for",
    # pure render: (sources, spec, pack) → cached output
    "canonical_spec_dict", "source_fingerprint", "render_cache_key",
    "proxy_spec", "apply_pack", "render_pure", "render_proxy_then_full",
    "PROXY_HEIGHT",
    # generative ops as spec ops
    "GEN_OPS", "validate_genop", "genop_to_spec", "apply_genop",
    "execute_genop",
    # EDIT_GEN_UPGRADE: one unified document (2.1 + 2.3)
    "TRACK_KINDS", "DocTrack", "Document", "UndoStack", "diff_documents",
    "image_document", "audio_document", "voiceover_document",
    "transcript_document",
    # whiteboard organ (52-websites #18 Excalidraw + #44 Tldraw) —
    # the editable cousin of the document: shapes, strokes, text
    "THEMES", "SHAPE_TYPES", "BoardShape", "BoardBinding",
    "BoardDocument", "BoardError", "BoardStore", "board_from_diagram",
    "board_live_html", "default_boards_dir", "render_board",
    "write_board_page",
    # render queue first-class (2.4)
    "RenderFailure", "RenderQueue", "Segment", "resolve_render_profile",
    "segments_for_ranges", "RENDER_PROXY_HEIGHT",
    # audio missing middle (2.7)
    "EMOTIONS", "EmotionOp", "emotion_op_for_line", "emotion_timeline",
    "neural_emotion_available", "StemSet", "separate_stems", "stem_mix",
    "LoudnessSpec", "loudness_spec_for", "check_loudness",
    "SpatialParams", "spatial_filter", "ambience_filter",
    # image four (2.8)
    "relight_after_composite", "neural_relight_available", "pose_control",
    "pose_control_image", "multi_ref_identity", "text_fidelity_finish",
    "finish_pass",
    # video four (2.9)
    "ASPECTS", "reframe", "reframe_dims", "match_cut_score", "match_cuts",
    "auto_broll", "tighten", "tighten_keeps",
    # quality gate (2.10)
    "QualityGate", "quality_gate", "auto_fix",
    # QC measurers + five-pass contact sheet (§1.5c tail)
    "CONTACT_SHEET_PASSES", "MEASURER_RUNGS", "measure_render",
    "build_contact_sheet", "qc_render",
    # shared real-QA measurements (slice B — the one measurement
    # path the lyric QA and the edit-engine QC both use)
    "check_word_sync", "check_lighting_palette", "check_typography",
    "detect_duplicated_frames", "measure_motion_smoothness",
    "measure_beat_sync", "measure_loudness",
    "measure_lighting_signalstats", "ocr_engine_name", "ocr_image",
    # format registry (§1.5b — formats as parameterized data)
    "FormatError", "FormatSpec", "ResolvedFormat", "validate_format",
    "register_format", "get_format", "list_formats", "resolve_format",
    "apply_format", "pack_for_format", "formats_data", "scaffold_format",
    "load_format_file",
    # scene3d spine (§1.5e — the document + frame function + registry
    # both 3D engine rungs plug into)
    "Scene3DError", "Rotation", "Transform", "Camera", "Light",
    "Material", "Mesh", "SceneNode", "AnimKey", "AnimTrack",
    "ANIMATED_PROPS", "Scene3D", "FrameState", "scene_state_at",
    "scene_state_dict", "NODE_KINDS", "MESH_KINDS", "PRIMITIVES",
    "MATERIAL_KINDS", "LIGHT_KINDS", "RENDERER_SURFACES",
    "RendererCapabilities", "RendererProbe", "SceneRenderer",
    "register_renderer", "unregister_renderer", "reset_renderers",
    "registered_renderers", "get_renderer", "renderer_status",
    "scene_requirements", "capability_gaps", "resolve_renderer",
    "render_scene",
    # the native 3D engine rungs (§1.5e engines 1 + 2 of 2)
    "RustSceneRenderer", "register_rust_renderer",
    "BlenderRenderer", "register_blender_renderer",
    # the headless software rung (no GPU, no Blender, no network)
    "SoftwareSceneRenderer", "register_software_renderer",
    "scene3d_to_motion_spec", "ensure_renderers_registered",
    "RENDERER_BOOTSTRAP_ISSUES",
    # private-but-stable (tests + compat shims)
    "_effect_filter",
]

# §1.5e engine rungs register at import — registration is pure
# data (capabilities + a probe handle); toolchain provisioning
# waits for the rung's probe(). A rung module that fails to import
# is recorded here, never fatal, never silent (the formats
# bootstrap_issues discipline).
RENDERER_BOOTSTRAP_ISSUES: list[str] = []
_BOOTSTRAP_ISSUES_SEEN: set[str] = set()


def _record_bootstrap_issue(rung: str, exc: Exception) -> None:
    issue = f"{rung}: {exc}"
    if issue not in _BOOTSTRAP_ISSUES_SEEN:
        _BOOTSTRAP_ISSUES_SEEN.add(issue)
        RENDERER_BOOTSTRAP_ISSUES.append(issue)


def ensure_renderers_registered() -> list[str]:
    """(Re)register the bootstrap rungs; returns registered names.

    Registration is idempotent per rung, so this is safe to call
    before every render — and necessary: ``reset_renderers()``
    (test support, embedder resets) drops the bootstrap rungs,
    and import-time registration alone never brings them back in
    a long-lived process. A rung that fails to import is recorded
    in :data:`RENDERER_BOOTSTRAP_ISSUES` once, never fatal.
    """
    global RustSceneRenderer, register_rust_renderer
    global BlenderRenderer, register_blender_renderer
    global SoftwareSceneRenderer, register_software_renderer
    global scene3d_to_motion_spec
    try:
        from .render3d_rust import (
            RustSceneRenderer,
            register_rust_renderer,
        )

        register_rust_renderer()
    except Exception as exc:  # noqa: BLE001 — recorded, not raised
        _record_bootstrap_issue("render3d_rust", exc)
    try:
        from .render3d_blender import (
            BlenderRenderer,
            register_blender_renderer,
        )

        register_blender_renderer()
    except Exception as exc:  # noqa: BLE001 — recorded, not raised
        _record_bootstrap_issue("render3d_blender", exc)
    try:
        from .render3d_software import (
            SoftwareSceneRenderer,
            register_software_renderer,
            scene3d_to_motion_spec,
        )

        register_software_renderer()
    except Exception as exc:  # noqa: BLE001 — recorded, not raised
        _record_bootstrap_issue("render3d_software", exc)
    return registered_renderers()


ensure_renderers_registered()

# Universal learner plug-in (slice B): importing the video organ
# registers "video" with the learner — interests + verify + implement
# — so the hourly tick sees it with no extra wiring. Same
# bootstrap-issues discipline as the 3D rungs: a learn import
# failure is recorded here, never fatal, never silent.
try:
    from . import learn as _learn  # noqa: F401
except Exception as _learn_exc:  # noqa: BLE001 — recorded, not raised
    RENDERER_BOOTSTRAP_ISSUES.append(f"learn: {_learn_exc}")
