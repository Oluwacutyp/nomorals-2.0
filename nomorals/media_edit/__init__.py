"""The ``nomorals.media_edit`` package: god-tier image + video editing.

Pure Pillow image ops (:mod:`.images`), an ffmpeg video engine
(:mod:`.videos`), OpenCV frame-level video processing (:mod:`.cv_video`),
background jobs (:mod:`.jobs`), a deterministic
natural-language intent parser (:mod:`.intent`), the pro session layer
(:mod:`.studio` — EditStudio), and pluggable generative/AI instruction
edits (:mod:`.generate`).
"""

from __future__ import annotations

from .images import (
    OP_ALLOWLIST,
    MediaEditError,
    WatermarkSpec,
    apply_chain,
    batch_edit,
    clear_object_locators,
    edit_image,
    image_probe,
    load_image,
    locate_object,
    register_object_locator,
    saliency_map,
    save_image,
    smart_crop_info,
    validate_ops,
)
from .layers import LayerStack
from .limits import limits_status
from .standalone import media_edit_status
from .studio import EditStudio, build_template, list_templates, studio_presets

# Registers the Pillow advanced image ops into the engine.
try:
    from . import cv_ops  # noqa: F401
    _cv_ops_error = None
except ImportError as _exc:  # zero-deps default: package imports fine
    _cv_ops_error = _exc
from .generate import (
    CONTRACT_OPS,
    ERROR_KINDS,
    JOB_STATES,
    Estimate,
    GenerativeBackend,
    GenerativeEditError,
    JobRef,
    JobStatus,
    ModelInfo,
    backend_status,
    contract_error_kind,
    get_backend,
)

_CV_VIDEO_NAMES = (
    "cv2_available",
    "cv_extract_frames",
    "grab_frame_at",
    "apply_filter_to_video",
    "create_timelapse",
    "stabilize_basic",
    "frame_diff_highlights",
    "slow_motion",
    "reverse_video",
    "boomerang",
    "find_blurry_frames",
    "motion_heatmap",
    "split_on_scenes",
    "kenburns",
    "slideshow",
    "chroma_key",
    "pip",
    "freeze_frame",
    "denoise_video",
    "CV_FILTERS",
    "CV_FILTER_BACKENDS",
)

try:
    from .cv_video import (
        FILTER_BACKENDS as CV_FILTER_BACKENDS,
    )
    from .cv_video import (
        FILTERS as CV_FILTERS,
    )
    from .cv_video import (  # noqa: F401
        apply_filter_to_video,
        boomerang,
        chroma_key,
        create_timelapse,
        cv2_available,
        denoise_video,
        find_blurry_frames,
        frame_diff_highlights,
        freeze_frame,
        grab_frame_at,
        kenburns,
        motion_heatmap,
        pip,
        reverse_video,
        slideshow,
        slow_motion,
        split_on_scenes,
        stabilize_basic,
    )
    from .cv_video import (
        extract_frames as cv_extract_frames,
    )
    _cv_video_error = None
except ImportError as _exc:  # zero-deps default: package imports fine
    _cv_video_error = _exc


def __getattr__(name: str):
    # PEP 562: accessing a missing optional dependency raises the original
    # helpful ImportError instead of AttributeError.
    if name == "cv_ops" and _cv_ops_error is not None:
        raise _cv_ops_error
    if name in _CV_VIDEO_NAMES and _cv_video_error is not None:
        raise _cv_video_error
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "MediaEditError",
    "WatermarkSpec",
    "edit_image",
    "batch_edit",
    "image_probe",
    "load_image",
    "save_image",
    "apply_chain",
    "validate_ops",
    "locate_object",
    "register_object_locator",
    "clear_object_locators",
    "OP_ALLOWLIST",
    "EditStudio",
    "build_template",
    "list_templates",
    "studio_presets",
    "LayerStack",
    "cv_ops",
    "GenerativeBackend",
    "GenerativeEditError",
    "CONTRACT_OPS",
    "ERROR_KINDS",
    "JOB_STATES",
    "Estimate",
    "JobRef",
    "JobStatus",
    "ModelInfo",
    "contract_error_kind",
    "get_backend",
    "backend_status",
    "cv2_available",
    "cv_extract_frames",
    "grab_frame_at",
    "apply_filter_to_video",
    "create_timelapse",
    "stabilize_basic",
    "frame_diff_highlights",
    "slow_motion",
    "reverse_video",
    "boomerang",
    "find_blurry_frames",
    "motion_heatmap",
    "split_on_scenes",
    "kenburns",
    "slideshow",
    "chroma_key",
    "pip",
    "freeze_frame",
    "denoise_video",
    "CV_FILTERS",
    "CV_FILTER_BACKENDS",
    "media_edit_status",
    "limits_status",
    "smart_crop_info",
    "saliency_map",
]

from .department import capability_matrix as media_edit_capability_matrix
from .department import health as media_edit_health
from .department import record_media_edit_outcome

__all__ += ["record_media_edit_outcome", "media_edit_health",
            "media_edit_capability_matrix"]
