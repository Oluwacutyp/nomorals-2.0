"""Write-size caps for generated media — configurable, unlimited default.

Every media write path in :mod:`nomorals.media` that checks size does so
*before* opening the file, and a refusal is honest: nothing written, a
human-readable reason returned, nothing raises.

No hard caps (standing rule): the default for every media type is
**unlimited**.  A cap exists only when the user sets one:

* ``NM_MEDIA_MAX_AUDIO_WRITE_BYTES``
* ``NM_MEDIA_MAX_VIDEO_WRITE_BYTES``
* ``NM_MEDIA_MAX_IMAGE_WRITE_BYTES``
* ``NM_MEDIA_MAX_WRITE_BYTES`` (generic fallback for all types)

Values are bytes; ``0`` (or unset/empty/invalid) means unlimited.  The
legacy ``MAX_*_WRITE_BYTES`` constants remain as the *suggested* finite
values a user can opt into, and as explicit arguments callers may still
pass — but passing one of those constants no longer imposes it unless
the matching env knob is set, because the constants are recognised as
the old defaults.  Passing any other explicit ``cap`` is honoured as-is.
"""

from __future__ import annotations

import logging
import os

_log = logging.getLogger(__name__)

#: Legacy suggested cap for generated audio: 500 MiB (opt-in via env).
MAX_AUDIO_WRITE_BYTES = 500 * 1024 * 1024

#: Legacy suggested cap for generated video: 4 GiB (opt-in via env).
MAX_VIDEO_WRITE_BYTES = 4 * 1024 * 1024 * 1024

#: Legacy suggested cap for generated images: 200 MiB (opt-in via env).
MAX_IMAGE_WRITE_BYTES = 200 * 1024 * 1024

#: Generic legacy suggested cap.
MAX_WRITE_BYTES = MAX_AUDIO_WRITE_BYTES

#: Bytes of RIFF/WAVE container overhead added by ``wave`` around raw frames.
WAV_HEADER_BYTES = 44

_ENV_BY_LEGACY = {
    MAX_AUDIO_WRITE_BYTES: "NM_MEDIA_MAX_AUDIO_WRITE_BYTES",
    MAX_VIDEO_WRITE_BYTES: "NM_MEDIA_MAX_VIDEO_WRITE_BYTES",
    MAX_IMAGE_WRITE_BYTES: "NM_MEDIA_MAX_IMAGE_WRITE_BYTES",
}

#: All cap env knobs, for status surfaces / config registration.
CAP_ENV_KEYS = (
    "NM_MEDIA_MAX_AUDIO_WRITE_BYTES",
    "NM_MEDIA_MAX_VIDEO_WRITE_BYTES",
    "NM_MEDIA_MAX_IMAGE_WRITE_BYTES",
    "NM_MEDIA_MAX_WRITE_BYTES",
)


def _env_cap(name: str) -> int:
    """Configured cap in bytes for ``name``; 0 = unlimited."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return 0
    try:
        value = int(float(raw))
    except ValueError:
        _log.warning("%s=%r is not a byte count; treating as unlimited",
                     name, raw)
        return 0
    return max(0, value)


def effective_cap(cap: int | None = None, *, kind: str = "") -> int:
    """Resolve the cap that actually applies; 0 = unlimited.

    ``kind`` (``audio``/``video``/``image``) selects the env knob.
    An explicit non-legacy ``cap`` wins; a legacy constant (or None)
    defers to env, defaulting to unlimited.
    """
    if kind:
        env = _env_cap(f"NM_MEDIA_MAX_{kind.upper()}_WRITE_BYTES")
        if env:
            return env
        generic = _env_cap("NM_MEDIA_MAX_WRITE_BYTES")
        if generic:
            return generic
        if cap is not None and int(cap) not in _ENV_BY_LEGACY and int(cap) > 0:
            return int(cap)
        return 0
    if cap is not None and int(cap) in _ENV_BY_LEGACY:
        env = _env_cap(_ENV_BY_LEGACY[int(cap)])
        if env:
            return env
        return _env_cap("NM_MEDIA_MAX_WRITE_BYTES")
    if cap is not None and int(cap) > 0:
        return int(cap)
    return _env_cap("NM_MEDIA_MAX_WRITE_BYTES")


def env_cap(name: str, default: int = 0) -> int:
    """Generic media cap knob: env ``name`` bytes/count, 0 = unlimited.

    Unset → ``default`` (0 = unlimited unless a protective finite
    default is deliberately chosen and documented at the call site).
    """
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(0, int(float(raw)))
    except ValueError:
        _log.warning("%s=%r is not a number; using default %s",
                     name, raw, default)
        return default


def cap_status() -> dict[str, dict[str, object]]:
    """Honest cap report for status surfaces: env knob → effective."""
    out: dict[str, dict[str, object]] = {}
    for kind, legacy in (("audio", MAX_AUDIO_WRITE_BYTES),
                         ("video", MAX_VIDEO_WRITE_BYTES),
                         ("image", MAX_IMAGE_WRITE_BYTES)):
        eff = effective_cap(legacy, kind=kind)
        out[kind] = {
            "env": f"NM_MEDIA_MAX_{kind.upper()}_WRITE_BYTES",
            "effective_bytes": eff,
            "unlimited": eff == 0,
            "legacy_suggested_bytes": legacy,
        }
    return out


def check_write_size(nbytes: int, cap: int | None = None,
                     *, kind: str = "") -> tuple[bool, str]:
    """Return ``(True, "")`` if ``nbytes`` fits the effective cap.

    Unlimited (the default) always fits.  Otherwise a refusal reason
    naming the cap and the env knob that set it.  Never raises.
    """
    try:
        n = int(nbytes)
    except (TypeError, ValueError):
        return False, f"write refused: {nbytes!s} is not a byte count"
    eff = effective_cap(cap, kind=kind)
    if eff == 0 or (0 <= n <= eff):
        return True, ""
    mib = eff / (1024 * 1024)
    return False, (
        f"write refused: {n:,} byte(s) requested exceeds the "
        f"{mib:.0f} MiB ({eff:,} bytes) write cap "
        f"(set via NM_MEDIA_MAX_*_WRITE_BYTES; 0 = unlimited)"
    )


def wav_expected_bytes(frames_bytes: int) -> int:
    """Total on-disk bytes for a ``wave``-written frame buffer."""
    return int(frames_bytes) + WAV_HEADER_BYTES


def refuse_write(what: str, reason: str) -> None:
    """Log an honest refusal; shared so every site phrases it the same."""
    _log.warning("%s: %s; nothing was written", what, reason)


# ── caps registry (hard-cap sweep) ─────────────────────────────────────
# The write-byte knobs above are already env-driven (effective_cap()
# is the reader, default unlimited); registering the specs here makes
# them visible in the caps-status view (/core caps, nm core caps).
# Default 0 = unlimited, per the module docstring — the legacy
# constants are suggested opt-in values, not defaults.
_MEDIA_WRITE_CAP_SPECS: tuple[tuple[str, str], ...] = (
    ("NM_MEDIA_MAX_AUDIO_WRITE_BYTES", "largest generated audio write, bytes"),
    ("NM_MEDIA_MAX_VIDEO_WRITE_BYTES", "largest generated video write, bytes"),
    ("NM_MEDIA_MAX_IMAGE_WRITE_BYTES", "largest generated image write, bytes"),
    ("NM_MEDIA_MAX_WRITE_BYTES", "largest generated media write, bytes (any kind)"),
)

for _key, _what in _MEDIA_WRITE_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, 0, area="media", what=_what)
del _key, _what, _register_cap


# ── media cap resolvers (hard-cap sweep) ─────────────────────────────
# One resolver per converted cap, data-driven from _MEDIA_CAP_SPECS so
# the table is the single definition of every media knob: (resolver
# name, env key, default, what, protective).  A resolver returns the
# live value (env read at call time, 0 = unlimited); calling it also
# registers the spec in the central registry (core/limits) so the
# caps-status view sees it.  The population loop at the bottom calls
# every resolver once at import, so the view is complete without a
# prior call.  Defaults reproduce today's behaviour unless noted
# (``default 0`` on a silently-truncating cap = the bug fix).
_MEDIA_CAP_SPECS: tuple[tuple[str, str, int | float, str, bool], ...] = (
    # animation
    ("max_ease_points", "NM_MEDIA_EASE_MAX_POINTS", 64,
     "most points in a custom ease curve", True),
    ("max_ease_y", "NM_MEDIA_EASE_MAX_Y", 10.0,
     "largest |y| in a custom ease curve", True),
    ("max_layer_depth", "NM_MEDIA_ANIMATION_MAX_LAYER_DEPTH", 16,
     "deepest animation layer nesting", True),
    ("max_symbol_depth", "NM_MEDIA_ANIMATION_MAX_SYMBOL_DEPTH", 32,
     "deepest animation symbol nesting", True),
    ("max_blender_iterations", "NM_MEDIA_BLENDER_MAX_ITERATIONS", 3,
     "most steering passes per Blender session", True),
    # cad/solver (all protective work bounds)
    ("max_cad_params", "NM_MEDIA_CAD_MAX_PARAMS", 4000,
     "most solver parameters in one model", True),
    ("max_cad_rows", "NM_MEDIA_CAD_MAX_ROWS", 800,
     "most solver matrix rows", True),
    ("max_cad_constraints", "NM_MEDIA_CAD_MAX_CONSTRAINTS", 5000,
     "most constraints in one solve", True),
    ("max_cad_iter", "NM_MEDIA_CAD_MAX_ITER", 200,
     "most solver iterations per solve", True),
    ("max_cad_eval_work", "NM_MEDIA_CAD_MAX_EVAL_WORK", 2e9,
     "most solver evaluation work per solve", True),
    ("max_cad_null_cols", "NM_MEDIA_CAD_MAX_NULL_COLS", 600,
     "most null-space columns in one solve", True),
    ("max_cad_rank_work", "NM_MEDIA_CAD_MAX_RANK_WORK", 4e8,
     "most solver rank work per solve", True),
    # camwall/fetch
    ("max_frame_bytes", "NM_MEDIA_CAMWALL_MAX_FRAME_BYTES", 8 * 1024 * 1024,
     "largest camera frame, bytes", True),
    ("max_mjpeg_read_bytes", "NM_MEDIA_CAMWALL_MAX_MJPEG_READ_BYTES",
     16 * 1024 * 1024, "largest MJPEG read buffer, bytes", True),
    # cloudcam
    ("max_points_per_packet", "NM_MEDIA_CLOUDCAM_MAX_POINTS_PER_PACKET",
     500_000, "most points in one cloudcam packet", True),
    ("max_points_per_frame", "NM_MEDIA_CLOUDCAM_MAX_POINTS_PER_FRAME",
     1_000_000, "most points in one cloudcam frame", True),
    # contentops
    ("max_journal_runs", "NM_MEDIA_AUTOPOST_MAX_JOURNAL_RUNS", 0,
     "most autopost journal runs kept (0 = keep all; old code silently "
     "dropped runs past 200)", False),
    ("max_clip_bytes", "NM_MEDIA_STOCK_MAX_CLIP_BYTES", 200_000_000,
     "largest stock clip, bytes", True),
    ("max_topics_per_apply", "NM_MEDIA_TEMPLATES_MAX_TOPICS_PER_APPLY", 10,
     "most topics per template apply", False),
    # design
    ("max_key_len", "NM_MEDIA_DESIGN_MAX_KEY_LEN", 48,
     "longest design collab key, chars", True),
    ("max_package_bytes_design", "NM_MEDIA_DESIGN_MAX_PACKAGE_BYTES",
     64 * 1024 * 1024, "largest design package, bytes", True),
    ("max_part_bytes_design", "NM_MEDIA_DESIGN_MAX_PART_BYTES",
     32 * 1024 * 1024, "largest design package part, bytes", True),
    ("max_nodes_design", "NM_MEDIA_DESIGN_MAX_NODES", 500_000,
     "most nodes in one design package", True),
    ("max_json_depth_design", "NM_MEDIA_DESIGN_MAX_JSON_DEPTH", 100,
     "deepest design package JSON nesting", True),
    # director
    ("sample_fps_cap", "NM_MEDIA_DIRECTOR_SAMPLE_FPS_CAP", 30,
     "most frames per second sampled from a video", False),
    # edit engine
    ("max_track_frames", "NM_MEDIA_EDIT_MAX_TRACK_FRAMES", 1800,
     "most frames one mask track may play", True),
    ("max_per_frame_frames", "NM_MEDIA_EDIT_MAX_PER_FRAME_FRAMES", 600,
     "most frames rendered per frame", True),
    ("max_actors", "NM_MEDIA_SPAWN_MAX_ACTORS", 32,
     "most live actors in one scene", True),
    # effects
    ("max_aep_chunks", "NM_MEDIA_AEP_MAX_CHUNKS", 200_000,
     "most chunks in one AEP file", True),
    ("max_lut_lattice", "NM_MEDIA_LUT_MAX_LATTICE", 129,
     "largest LUT lattice size", True),
    ("max_lut_1d", "NM_MEDIA_LUT_MAX_1D", 1 << 24,
     "largest 1D LUT size", True),
    # facemesh
    ("max_detect_width", "NM_MEDIA_FACEMESH_MAX_DETECT_WIDTH", 640,
     "widest frame face detection runs on, px", False),
    # imggen
    ("max_t5_tokens", "NM_MEDIA_T5_MAX_TOKENS", 512,
     "most tokens in one T5 prompt encoding (0 = no truncation)", True),
    ("max_code_lines", "NM_MEDIA_CODECARD_MAX_CODE_LINES", 500,
     "most lines in one code card", True),
    ("max_wrap_columns", "NM_MEDIA_CODECARD_MAX_WRAP_COLUMNS", 120,
     "most columns when wrapping code card text", False),
    ("max_remote_image_bytes", "NM_MEDIA_REMOTE_MAX_IMAGE_BYTES",
     64 * 1024 * 1024, "largest remote image, bytes", True),
    ("max_timing_samples", "NM_MEDIA_TIMING_MAX_SAMPLES", 0,
     "most timing samples kept (0 = keep all; old code silently "
     "dropped samples past 50)", False),
    # material
    ("max_package_bytes_material", "NM_MEDIA_MATERIAL_MAX_PACKAGE_BYTES",
     64 * 1024 * 1024, "largest material package, bytes", True),
    ("max_part_bytes_material", "NM_MEDIA_MATERIAL_MAX_PART_BYTES",
     32 * 1024 * 1024, "largest material package part, bytes", True),
    ("max_json_depth_material", "NM_MEDIA_MATERIAL_MAX_JSON_DEPTH", 100,
     "deepest material package JSON nesting", True),
    ("max_nodes_material", "NM_MEDIA_MATERIAL_MAX_NODES", 500_000,
     "most nodes in one material package", True),
    # mocap
    ("max_mocap_frames", "NM_MEDIA_MOCAP_MAX_FRAMES", 600,
     "most kinect playback frames kept", False),
    ("max_mocap_deltas", "NM_MEDIA_MOCAP_MAX_DELTAS", 64,
     "most deltas kept per mocap record", True),
    ("max_send_points_per_packet", "NM_MEDIA_WIRE_MAX_SEND_POINTS_PER_PACKET",
     3000, "most points sent in one mocap packet", False),
    # photo editor
    ("max_photo_depth", "NM_MEDIA_PHOTO_MAX_DEPTH", 64,
     "deepest photo descriptor nesting", True),
    ("max_photo_items", "NM_MEDIA_PHOTO_MAX_ITEMS", 1_000_000,
     "most items in one photo descriptor", True),
    ("max_photo_reach", "NM_MEDIA_PHOTO_MAX_REACH", 512.0,
     "farthest photo effect reach, px", False),
    ("max_psd_dimension", "NM_MEDIA_PSD_MAX_DIMENSION", 30_000,
     "largest PSD dimension, px", True),
    ("max_psd_channels", "NM_MEDIA_PSD_MAX_CHANNELS", 56,
     "most channels in one PSD", True),
    ("max_psd_decoded_bytes", "NM_MEDIA_PSD_MAX_DECODED_BYTES",
     512 * 1024 * 1024, "largest decoded PSD, bytes", True),
    # resolver
    ("sweep_per_source_cap", "NM_MEDIA_RESOLVER_SWEEP_PER_SOURCE_CAP", 3,
     "most same-kind results one source may contribute to a sweep", False),
    # show
    ("max_show_events", "NM_MEDIA_SHOW_MAX_EVENTS", 256,
     "most show events kept", False),
    ("max_show_posed", "NM_MEDIA_SHOW_MAX_POSED", 900,
     "most posed frames kept per show", False),
    ("max_export_frames", "NM_MEDIA_SHOW_MAX_EXPORT_FRAMES", 450,
     "most frames exported per web demo", False),
    ("max_export_size", "NM_MEDIA_SHOW_MAX_EXPORT_SIZE", 1920,
     "largest web-export frame edge, px", False),
    # sound
    ("max_package_bytes_sound", "NM_MEDIA_SOUND_MAX_PACKAGE_BYTES",
     64 * 1024 * 1024, "largest sound package, bytes", True),
    ("max_part_bytes_sound", "NM_MEDIA_SOUND_MAX_PART_BYTES",
     32 * 1024 * 1024, "largest sound package part, bytes", True),
    # textures
    ("max_textures_dimension", "NM_MEDIA_TEXTURES_MAX_DIMENSION", 8192,
     "largest texture dimension, px", True),
    ("max_textures_sets", "NM_MEDIA_TEXTURES_MAX_SETS", 64,
     "most texture sets in one package", True),
    ("max_textures_layers", "NM_MEDIA_TEXTURES_MAX_LAYERS", 512,
     "most layers in one texture package", True),
    # trellis / trendclip / typography cache / vector / video
    ("trellis_simplify_limit", "NM_MEDIA_TRELLIS_SIMPLIFY_LIMIT", 16_777_216,
     "mesh simplify limit passed to the TRELLIS runner", True),
    ("max_trendclip_picks", "NM_MEDIA_TRENDCLIP_MAX_PICKS", 3,
     "most clips the trendclip brain picks", False),
    ("font_cache_cap_bytes", "NM_MEDIA_FONT_CACHE_CAP_BYTES",
     128 * 1024 * 1024, "largest typography render cache, bytes", True),
    ("max_svg_bytes", "NM_MEDIA_SVG_MAX_BYTES", 32 * 1024 * 1024,
     "largest SVG document, bytes", True),
    ("max_svg_elements", "NM_MEDIA_SVG_MAX_ELEMENTS", 100_000,
     "most elements in one SVG document", True),
    ("max_svg_depth", "NM_MEDIA_SVG_MAX_DEPTH", 200,
     "deepest SVG nesting", True),
    ("telegram_video_cap_bytes", "NM_MEDIA_TELEGRAM_VIDEO_CAP_BYTES",
     50 * 1024 * 1024, "largest video Telegram will take, bytes", False),
    ("max_watch_frames", "NM_MEDIA_WATCH_MAX_FRAMES", 12,
     "most frames sampled when watching a video", False),
    ("material_cache_max_entries", "NM_MEDIA_MATERIAL_CACHE_MAX_ENTRIES", 64,
     "most entries in the material cache", True),
    # download swarm — the worker cap was registered before with a
    # 0 default, but the enforcement sites still hard-clamped to 8,
    # so the knob could never raise the ceiling; it is a genuine
    # resource guard (concurrent range requests), so it keeps the
    # shipped finite default 8 as a *protective* default — still
    # configurable, still 0 = unlimited.
    ("max_swarm_workers", "NM_DOWNLOAD_SWARM_MAX_WORKERS", 8,
     "most download swarm workers (protective: concurrent range "
     "requests)", True),
    ("min_swarm_segment_bytes", "NM_DOWNLOAD_SWARM_MIN_SEGMENT_BYTES",
     1 << 20, "smallest download swarm segment, bytes", False),
    # layout / show / taste / explore floors — minimums, not caps,
    # but hard-coded all the same; 0 = no minimum.
    ("max_layout_columns", "NM_MEDIA_LAYOUT_MAX_COLUMNS", 216,
     "most columns in a layout grid", False),
    ("min_show_export_size", "NM_MEDIA_SHOW_MIN_EXPORT_SIZE", 64,
     "smallest show web export frame edge, px", False),
    ("min_taste_examples", "NM_MEDIA_TASTE_MIN_EXAMPLES", 10,
     "fewest examples before the taste model scores", False),
    ("min_explore_members", "NM_EXPLORE_MIN_MEMBERS", 2,
     "fewest members for a niche cluster", False),
    ("min_explore_sightings", "NM_EXPLORE_MIN_SIGHTINGS", 3,
     "fewest sightings for a niche cluster", False),
    ("min_explore_sweeps", "NM_EXPLORE_MIN_SWEEPS", 2,
     "fewest sweeps for a niche cluster", False),
    # explore store (slice 11): the store silently truncated its own
    # history — sweeps past 60, observations past 500, candidates
    # past 200 (oldest evicted), claims past 300 — with no report.
    # Default 0 = keep all (the slice-6 rule for silently-truncating
    # history caps); set a finite value to bound the persisted store.
    ("max_explore_store_sweeps", "NM_EXPLORE_STORE_MAX_SWEEPS", 0,
     "most sweep records kept in the explore store (0 = keep all; "
     "old code silently dropped sweeps past 60)", False),
    ("max_explore_store_observations",
     "NM_EXPLORE_STORE_MAX_OBSERVATIONS", 0,
     "most observation rows kept in the explore store (0 = keep all; "
     "old code silently dropped observations past 500)", False),
    ("max_explore_store_candidates", "NM_EXPLORE_STORE_MAX_CANDIDATES", 0,
     "most watched candidates kept in the explore store (0 = keep "
     "all; old code evicted the oldest past 200)", False),
    ("max_explore_store_shed", "NM_EXPLORE_STORE_MAX_SHED", 0,
     "most shed-candidate records kept (0 = keep all; old code "
     "silently dropped shed records past 50)", False),
    ("max_explore_store_claims", "NM_EXPLORE_STORE_MAX_CLAIMS", 0,
     "most claim records kept in the explore store (0 = keep all; "
     "old code silently dropped claims past 300)", False),
    ("max_explore_store_claim_outcomes",
     "NM_EXPLORE_STORE_MAX_CLAIM_OUTCOMES", 0,
     "most claim-outcome records kept (0 = keep all; old code "
     "silently dropped outcomes past 300)", False),
    ("max_explore_store_niche_proposals",
     "NM_EXPLORE_STORE_MAX_NICHE_PROPOSALS", 0,
     "most niche-proposal records kept (0 = keep all; old code "
     "silently dropped proposals past 100)", False),
    ("max_explore_store_eliminated_branches",
     "NM_EXPLORE_STORE_MAX_ELIMINATED_BRANCHES", 0,
     "most eliminated-branch records kept (0 = keep all; old code "
     "silently dropped branches past 300)", False),
    ("max_explore_store_delivery_log",
     "NM_EXPLORE_STORE_MAX_DELIVERY_LOG", 0,
     "most delivery-log rows kept (0 = keep all; old code silently "
     "dropped log rows past 2000)", False),
    ("max_explore_store_evidence_per_candidate",
     "NM_EXPLORE_STORE_MAX_EVIDENCE_PER_CANDIDATE", 0,
     "most evidence items kept per candidate (0 = keep all; old "
     "code silently dropped evidence past 10)", False),
)


def _make_resolver(name: str, env_key: str, default: int | float,
                   what: str, protective: bool):
    """Build one media cap resolver; 0 = unlimited, live env read."""
    if isinstance(default, float):
        def resolver() -> float:
            from ..core.limits import register_cap
            return register_cap(env_key, default, area="media",
                                what=what, protective=protective)
    else:
        def resolver() -> int:
            from ..core.limits import register_cap
            return register_cap(env_key, default, area="media",
                                what=what, protective=protective)
    resolver.__name__ = name
    resolver.__doc__ = (f"Live value of ``{env_key}`` ({what}); "
                        f"default {default}, 0 = unlimited.")
    return resolver


for _name, _key, _default, _what, _protective in _MEDIA_CAP_SPECS:
    globals()[_name] = _make_resolver(_name, _key, _default, _what,
                                      _protective)
del _name, _key, _default, _what, _protective, _make_resolver

# Populate the registry at import so the caps-status view sees every
# media knob without a prior call.
for _spec in _MEDIA_CAP_SPECS:
    globals()[_spec[0]]()
del _spec

# ── already-converted media knobs (registration only) ─────────────────
# These call sites already read their env knob at call time (0 =
# unlimited); they are registered here so the caps-status view and
# config surfaces see them without touching their working code.
_ALREADY_CONVERTED_SPECS: tuple[
    tuple[str, int | float, str] | tuple[str, int | float, str, bool], ...
] = (
    ("NM_DJ_MIXDROP_MAX_TRACKS", 0, "most tracks in one DJ mixdrop"),
    ("NM_DJ_MIXDROP_MAX_MINUTES", 0, "longest DJ mixdrop, minutes"),
    ("NM_PICK_LIMIT", 0, "most picks shown"),
    ("NM_RESOLVER_MAX_CANDIDATES", 0, "most resolver candidates"),
    # NM_DOWNLOAD_SWARM_MAX_WORKERS moved to _MEDIA_CAP_SPECS above
    # (protective default 8, 0 = unlimited) — it was registered here
    # with default 0 while the enforcement sites still clamped to 8,
    # so the knob could never raise the ceiling.
    ("NM_EXPLORE_MAX_BEATS", 12, "most explore beats per run"),
    ("NM_EXPLORE_MAX_RESULTS_PER_BEAT", 10,
     "most explore results per beat"),
    ("NM_EXPLORE_MAX_CANDIDATES", 40, "most explore candidates"),
    ("NM_EXPLORE_MAX_SWEEPS_PER_DAY", 2, "most explore sweeps per day"),
    ("NM_MATERIAL_PREVIEW_CAP", 0, "most material preview entries"),
    ("NM_MATERIAL_MAX_SIZE", 8192, "largest material value, bytes"),
    ("NM_ANIMATION_UNDO_CAP", 0, "most animation undo steps"),
    ("NM_FONT_PREVIEW_MAX_SIZE", 512, "largest font preview, bytes"),
    ("NM_FONT_PREVIEW_MAX_CHARS", 2000, "most font preview chars"),
    ("NM_FONT_PREVIEW_MAX_DIMENSION", 4096,
     "largest font preview dimension, px"),
    ("NM_TEXTURES_UNDO_CAP", 0, "most texture undo steps"),
    ("NM_CAMWALL_MAX_ROWS", 0, "most camwall rows"),
    ("NM_ARTIST_MAX_SHOT_S", 0, "longest artist shot, seconds"),
    ("NM_AEP_MAX_FILE_BYTES", 0, "largest AEP file, bytes"),
    ("NM_DIRECTOR_READ_BUDGET", 36_000, "most script chars read"),
    ("NM_DIRECTOR_MAX_DIALOGUE_S", 9, "longest dialogue beat, seconds"),
    ("NM_DIRECTOR_MAX_ACTION_S", 8, "longest action beat, seconds"),
    ("NM_DIRECTOR_SCRIPT_CHARS", 30_000, "most script chars kept"),
    ("NM_DOWNLOAD_MAX_MB", 0, "largest download, MiB (0 = unlimited)"),
    ("NM_DOWNLOAD_PLATFORM_MAX_MB", 50.0,
     "platform download cap, MiB (0 = unlimited)"),
    ("NM_DOWNLOAD_PLAYLIST_CAP", 0, "most playlist entries downloaded"),
    ("NM_TYPOGRAPHY_CACHE_MB", 128.0,
     "typography render cache cap, MiB (wins over "
     "NM_MEDIA_FONT_CACHE_CAP_BYTES when set)"),
    # Slice 20: chat-conversion + pipeline knobs whose resolvers live
    # in other modules (social/chat/media_convert.py,
    # tools/media_pipeline.py) but belong to the media area. The
    # pipeline size gate (NM_MEDIA_MAX_MB, default 200 MiB) is
    # protective: it refuses multi-GB sends; slice 20 also taught
    # run_pipeline that 0 = unlimited (gate lifted), so the registry
    # contract holds. The optional 4th element is the protective flag.
    ("NM_MEDIA_CONVERT_MAX_INPUT_BYTES", 0,
     "most input bytes accepted for a chat conversion"),
    ("NM_MEDIA_CONVERT_TIMEOUT_S", 0.0,
     "seconds before one chat conversion is killed"),
    ("NM_MEDIA_MAX_MB", 200.0,
     "largest pipeline input, MiB (0 = unlimited; protective: "
     "refuses multi-GB sends)", True),
)

for _spec in _ALREADY_CONVERTED_SPECS:
    from ..core.limits import register_cap as _register_cap

    _key, _default, _what = _spec[:3]
    _protective = _spec[3] if len(_spec) > 3 else False
    _register_cap(_key, _default, area="media", what=_what,
                  protective=_protective)
del _spec, _key, _default, _what, _protective, _register_cap
