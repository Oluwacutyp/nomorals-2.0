"""Scene-spec organ: the brain's visual surface.

Devon composes a structured scene spec and uses it to drive her
own outputs — a PNG image, a live HTML page, a scene handed to the
code-video rung — instead of only prompting a diffusion model with
text and hoping. The display ladder (live page, PNG snapshot,
terminal text) is the second half, co-equal: the Clicky approach,
kept, with the organ built natively underneath it.

The spec is the interchange format. Everything in this package is
pure data in, deliverable out.
"""

from __future__ import annotations

from .annotations import Annotation, AnnotationBoard, get_board
from .bridge import (
    DEFAULT_BRIDGE_PORT,
    SceneBridgeServer,
    bridge_fingerprint,
    bridge_status,
    load_or_create_token,
    start_bridge,
    stop_bridge,
    token_path,
)
from .codegraph import callgraph_scene
from .chromium3d import (
    Chromium3DError,
    ensure_motion_vendor,
    find_chromium_binary,
    probe_chromium,
    render_scene_chromium,
    vendor_dir,
)
from .limits import default_3d_engine, visuals_limits
from .flight import flight_duration, flight_frames
from .idle import (
    DEFAULT_IDLE_SECONDS,
    IdleTrigger,
    ensure_visual_idle_job,
    get_idle_trigger,
    run_visual_idle_tick_once,
)
from .impossible import dossier_scene, render_dossier_png
from .interactive import (
    page_for_board,
    render_interactive_page,
    write_interactive_page,
)
from .profile import pick_target
from .raster3d import (
    Raster3DError,
    default_3d_spec,
    render_scene_image,
    render_scene_png,
)
from .render import (
    default_output_dir,
    render_live_html,
    render_png,
    render_png_detailed,
    render_scene,
    render_text,
    write_live_page,
)
from .standalone import (
    format_status_text,
    render_probe,
    run_visuals_command,
    visuals_action,
    visuals_status,
)
from .spec import (
    SceneSpecError,
    auto_layout,
    diagram_from_parts,
    validate_scene_spec,
)
from .understand import analyse_png, spatial_notes, understand_scene
from .tags import ParsedTags, Tag, parse_tags, strip_tags, tags_to_annotations

__all__ = [
    "DEFAULT_BRIDGE_PORT",
    "DEFAULT_IDLE_SECONDS",
    "Annotation",
    "AnnotationBoard",
    "Chromium3DError",
    "Raster3DError",
    "analyse_png",
    "auto_layout",
    "bridge_fingerprint",
    "bridge_status",
    "callgraph_scene",
    "default_3d_engine",
    "default_3d_spec",
    "default_output_dir",
    "diagram_from_parts",
    "dossier_scene",
    "ensure_motion_vendor",
    "ensure_visual_idle_job",
    "find_chromium_binary",
    "flight_duration",
    "flight_frames",
    "format_status_text",
    "get_board",
    "get_idle_trigger",
    "IdleTrigger",
    "load_or_create_token",
    "page_for_board",
    "parse_tags",
    "ParsedTags",
    "pick_target",
    "probe_chromium",
    "render_dossier_png",
    "render_interactive_page",
    "render_live_html",
    "render_png",
    "render_png_detailed",
    "render_probe",
    "render_scene",
    "render_scene_chromium",
    "render_scene_image",
    "render_scene_png",
    "render_text",
    "run_visual_idle_tick_once",
    "run_visuals_command",
    "SceneBridgeServer",
    "SceneSpecError",
    "spatial_notes",
    "start_bridge",
    "stop_bridge",
    "strip_tags",
    "Tag",
    "tags_to_annotations",
    "token_path",
    "understand_scene",
    "validate_scene_spec",
    "vendor_dir",
    "visuals_action",
    "visuals_limits",
    "visuals_status",
    "write_interactive_page",
    "write_live_page",
]

# Department corporation: learning/health/QA/speed.
from .department import capability_matrix as visuals_capability_matrix
from .department import health as visuals_health
from .department import learning_stats as visuals_learning_stats
from .department import qa_self_check as visuals_qa_self_check
from .department import record_visuals_outcome

__all__ += [
    "record_visuals_outcome",
    "visuals_capability_matrix",
    "visuals_health",
    "visuals_learning_stats",
    "visuals_qa_self_check",
]
