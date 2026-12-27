"""The bot's voice: neural TTS backends behind one interface.

`nomorals/voice/tts.py` is the port of the owner's universal_tts.py:
swappable free/open-source backends (Chatterbox, F5-TTS, OmniVoice,
Qwen3-TTS, Bark, XTTS v2, Kokoro, Piper, CosyVoice, Orpheus, Dia,
hf-endpoint, and the stdlib-only `system` fallback) with
a tag system for emotion / pauses / non-speech sounds, persisted voice
profiles with consent gating for cloning, and a mood bridge into the
partner's existing mood system.

`nomorals/voice/director.py` is the performance director: 30 vocal
bursts, 53 emotion tags, delivery styles, fillers, stutters, pacing —
rendered per backend in its native vocabulary (Fish free-form tags,
Dia parens, Orpheus angle tags, Chatterbox bracket tags, OmniVoice
non-verbals, CosyVoice instruct tokens, Bark tags, or speakable
onomatopoeia for plain backends).

`nomorals/voice/stt.py` is the transcription mirror: faster-whisper
(primary), NVIDIA Parakeet (fastest free English dictation),
whisper.cpp, classic whisper, and an HF serverless fallback behind
``UniversalSTT``. :func:`nomorals.voice.session.make_local_stt`
adapts it straight into the live ``VoiceSession`` loop — no cloud, no
bridge.
"""
from __future__ import annotations

from .accent import convert_accent, list_accents, normalize_accent
from .ambience import (
    AmbienceScene,
    apply_room,
    describe_scene,
    generate_ambience,
    mix_under,
    with_ambience,
)
from .biometrics import (
    check_liveness_response,
    decide,
    liveness_challenge,
    register_owner_voice,
    spoof_score,
    verify_voice,
)
from .cache import (
    ConversionCache,
    CorruptCacheEntry,
    ModelLoadCache,
    cache_status_text,
    default_cache_dir,
    default_conversion_cache,
    executor_identity,
    shared_model_cache,
)
from .catalogue import VoiceCatalogue, default_catalogue
from .design import (
    VoiceDesign,
    blend_voices,
    describe_to_params,
    design_voice,
)
from .dialogue import (
    dialogue_needs_backend_split,
    estimate_duration,
    parse_dialogue,
    render_dialogue,
)
from .director import (
    CANONICAL_BURSTS,
    CANONICAL_DELIVERY,
    CANONICAL_EMOTIONS,
    CANONICAL_FILLERS,
    ONOMATOPOEIA,
    STYLE_PRESETS,
    direct,
    render_bark,
    render_chatterbox,
    render_cosyvoice,
    render_dia,
    render_fish,
    render_for,
    render_kitten,
    render_omnivoice,
    render_orpheus,
    render_plain,
    render_spark,
    render_zonos,
    supported_backends,
)
from .efficiency import RESOURCE_BUDGETS, SegmentCache
from .failures import (
    Failure,
    clear_failures,
    failure_count,
    format_failures,
    recent_failures,
    record_failure,
)
from .fetch import (
    fetch_chatterbox_model,
    fetch_kitten_model,
    fetch_kokoro_model,
    fetch_model,
    fetch_spark_model,
    fetch_zonos_model,
)
from .lifecycle import (
    LifecyclePolicy,
    ModelEntry,
    ModelLifecycleManager,
)
from .longform import synthesize_long
from .mastering import master
from .model_bundle import (
    BundleMetadata,
    FastMetadata,
    ModelBundleError,
    VoiceModel,
    control_model_bundle,
    read_fast,
    read_full,
    read_metadata,
    register_model_bundle,
    validate_bundle,
    write_bundle,
)
from .model_files import (
    IngestPolicy,
    ModelFileError,
    ModelFileInfo,
    sniff_format,
    validate_model_file,
    validate_reference_audio,
)
from .money import (
    format_confirmation,
    handle_voice_money,
    parse_voice_money,
)
from .neural_emotion import render_emotional
from .nl_director import Direction, parse_direction
from .pingpong import (
    has_voice_media,
    ogg_duration,
    synthesize_voice_reply,
    to_ogg,
    transcribe_voice_media,
    transcribe_voice_media_with_reason,
    voice_note_info,
)
from .realtime import (
    AudioFrameQueue,
    ConversionParams,
    ConversionServer,
    ConversionUnavailable,
    Converter,
    InProcessClient,
    RealtimeConverter,
    RegistryExecutor,
    SpeechGate,
    TcpClient,
    TorchScriptExecutor,
    VocodeAudioRequest,
    VocodeAudioResponse,
    VocodeParams,
    build_probe_converter,
    control_convert,
    conversion_status,
    convert_file,
    default_probe_path,
    export_probe_model,
    make_client,
    resolve_executor,
    serve_tcp,
    serve_zeromq,
    status_text,
)
from .rvc_bridge import (
    RVCUnavailable,
    detect_rvc,
)
from .rvc_bridge import (
    convert as rvc_convert,
)
from .rvc_bridge import (
    list_models as rvc_list_models,
)
from .rvc_bridge import (
    model_info as rvc_model_info,
)
from .services import (
    ContainerSpec,
    ModelArtifact,
    ModelServer,
    ServiceDeclaration,
    ServiceRegistry,
    TensorSpec,
    default_services_dir,
    export_torchscript_service,
    export_vits_probe_service,
    service_executor,
)
from .services import (
    health as service_health,
)
from .session import (
    EnergyVAD,
    SessionReport,
    SileroVAD,
    VoiceSession,
    make_local_stt,
    make_vad,
)
from .singing import (
    Note,
    export_midi,
    humanize,
    parse_melody,
    sing,
)
from .stt import (
    StreamingSTT,
    UniversalSTT,
    available_stt_backends,
    diarize,
    format_transcript,
    make_session_stt,
    to_srt,
    to_vtt,
)
from .tts import (
    TagProcessor,
    UniversalTTS,
    VoiceLibrary,
    VoiceProfile,
    available_backends,
    mood_to_tagged_text,
    probe_reference_audio,
    voice_print,
    voice_print_distance,
)
from .vits import list_configs, load_config, prepare_run
from .vits.backend import VITSBackend, list_vits_models, vits_model_dir

__all__ = [
    "CANONICAL_BURSTS",
    "CANONICAL_DELIVERY",
    "CANONICAL_EMOTIONS",
    "CANONICAL_FILLERS",
    "ONOMATOPOEIA",
    "RESOURCE_BUDGETS",
    "RVCUnavailable",
    "STYLE_PRESETS",
    "AmbienceScene",
    "AudioFrameQueue",
    "ConversionCache",
    "ConversionParams",
    "ConversionServer",
    "ConversionUnavailable",
    "Converter",
    "CorruptCacheEntry",
    "Direction",
    "EnergyVAD",
    "Failure",
    "InProcessClient",
    "Note",
    "RealtimeConverter",
    "RegistryExecutor",
    "SegmentCache",
    "SessionReport",
    "SileroVAD",
    "SpeechGate",
    "StreamingSTT",
    "TagProcessor",
    "TcpClient",
    "TorchScriptExecutor",
    "UniversalSTT",
    "UniversalTTS",
    "VocodeAudioRequest",
    "VocodeAudioResponse",
    "VocodeParams",
    "VoiceCatalogue",
    "VoiceDesign",
    "VoiceLibrary",
    "VoiceProfile",
    "VoiceSession",
    "apply_room",
    "available_backends",
    "available_stt_backends",
    "blend_voices",
    "build_probe_converter",
    "cache_status_text",
    "check_liveness_response",
    "clear_failures",
    "control_convert",
    "conversion_status",
    "convert_accent",
    "convert_file",
    "decide",
    "default_cache_dir",
    "default_catalogue",
    "default_conversion_cache",
    "default_probe_path",
    "describe_scene",
    "describe_to_params",
    "design_voice",
    "detect_rvc",
    "dialogue_needs_backend_split",
    "diarize",
    "direct",
    "estimate_duration",
    "executor_identity",
    "export_midi",
    "export_probe_model",
    "failure_count",
    "fetch_chatterbox_model",
    "fetch_kitten_model",
    "fetch_kokoro_model",
    "fetch_model",
    "fetch_spark_model",
    "fetch_zonos_model",
    "format_confirmation",
    "format_failures",
    "format_transcript",
    "generate_ambience",
    "handle_voice_money",
    "has_voice_media",
    "humanize",
    "list_accents",
    "liveness_challenge",
    "make_client",
    "make_local_stt",
    "make_session_stt",
    "make_vad",
    "master",
    "mix_under",
    "mood_to_tagged_text",
    "normalize_accent",
    "ogg_duration",
    "parse_dialogue",
    "parse_direction",
    "parse_melody",
    "parse_voice_money",
    "probe_reference_audio",
    "recent_failures",
    "record_failure",
    "register_owner_voice",
    "render_bark",
    "render_chatterbox",
    "render_cosyvoice",
    "render_dia",
    "render_emotional",
    "render_fish",
    "render_for",
    "render_kitten",
    "render_omnivoice",
    "render_orpheus",
    "render_plain",
    "render_spark",
    "render_zonos",
    "resolve_executor",
    "rvc_convert",
    "rvc_list_models",
    "rvc_model_info",
    "serve_tcp",
    "serve_zeromq",
    "shared_model_cache",
    "sing",
    "spoof_score",
    "status_text",
    "supported_backends",
    "synthesize_long",
    "synthesize_voice_reply",
    "to_ogg",
    "to_srt",
    "to_vtt",
    "transcribe_voice_media",
    "transcribe_voice_media_with_reason",
    "verify_voice",
    "voice_note_info",
    "voice_print",
    "voice_print_distance",
    "with_ambience",
    "VITSBackend",
    "list_configs",
    "list_vits_models",
    "load_config",
    "prepare_run",
    "vits_model_dir",
    "ContainerSpec",
    "ModelArtifact",
    "ModelLoadCache",
    "ModelServer",
    "ServiceDeclaration",
    "ServiceRegistry",
    "TensorSpec",
    "default_services_dir",
    "export_torchscript_service",
    "export_vits_probe_service",
    "service_executor",
    "service_health",
    "BundleMetadata",
    "FastMetadata",
    "ModelBundleError",
    "VoiceModel",
    "control_model_bundle",
    "read_fast",
    "read_full",
    "read_metadata",
    "register_model_bundle",
    "validate_bundle",
    "write_bundle",
]
