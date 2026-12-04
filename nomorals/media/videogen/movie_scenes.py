"""Movie scenes for the code-video backend — the Anthropic shape, grown up.

A movie is an HTML scene like the other three formats — a real page,
every pixel a pure function of ``t`` via ``window.__devon_seek(t)``,
rendered frame by frame through a live headless-Chromium tab — but the
page is a FILM SET, not a layout: SVG human characters that move,
speak and emote, a drawn background per scene, a camera that pans and
zooms (the SVG viewBox), and dialogue spoken in turn. No video model
anywhere: the characters are code, the camera is math, the voice is
the narration ladder.

The scene dict carries ``"dialogue"`` (one entry per line, with its
window) and ``"duration"`` (computed from the dialogue) beside the
usual ``"html"`` / ``"seek"`` / ``"title"`` — the narration rung reads
``"dialogue"`` and returns one segment per line, so the voice lands
in the same windows the mouth moves in (see the slot math in
:func:`movie_html`).

The page carries no external resources: everything is inline, so a
render never waits on a network.
"""
from __future__ import annotations

import functools
import html as _html
import json
import re
from typing import Any

from .anime_characters import anime_character_svg
from .codegen import DEFAULT_SEEK_JS
from .html_scenes import ACCENT
from .movie_animation import (
    build_camera_table,
    build_character_document,
    evaluate_character_document,
)
from .narration import _speakable

#: Frames per second the character-motion tables are baked at. The
#: page's seek converts time to a table index (``floor(t * 12)``),
#: so the motion stays in step with the dialogue at ANY render
#: fps — the table is time-indexed, not render-indexed.
MOTION_FPS = 12.0


def _motion_tables(cast: list[dict[str, Any]], dialogue: list[dict[str, Any]],
                   *, duration: float, lead: float, enter: bool
                   ) -> dict[str, Any]:
    """One AniCraft document per character, evaluated to a table.

    ``enter`` walks the character in during the title lead (the
    film path); the flat path's characters stand at home. Each
    character's document gets the listener's home x, so the speaker
    steps toward the listener through their line.
    """
    tables: dict[str, Any] = {}
    homes = {member["slug"]: member["x"] for member in cast}
    for member in cast:
        facing = member["facing"]
        others = [x for slug, x in homes.items()
                  if slug != member["slug"]]
        doc = build_character_document(
            member["slug"], lines=dialogue, fps=MOTION_FPS,
            duration=duration, lead=lead, home_x=member["x"],
            enter_from=("left" if facing == "right" else "right")
            if enter else "none", facing=facing,
            other_x=others[0] if others else None)
        tables[member["slug"]] = evaluate_character_document(
            doc, int(round(duration * MOTION_FPS)) + 1)
    return tables

__all__ = [
    "movie_html",
    "parse_movie_script",
    "movie_characters_for",
    "EXPRESSIONS",
    "POSES",
    "SETS",
]

#: Words per second the narration voice speaks at, for the dialogue
#: layout estimate. Piper on this box speaks ~150 words a minute;
#: 2.4 wps is a touch slower than the voice, so the estimate leaves
#: room — and the slot padding below leaves more.
_WORDS_PER_SEC = 2.4
#: Seconds added to a line's estimated speak time before the slot is
#: sized — the voice finishing early is fine, finishing late pushes
#: the next line.
_EST_MARGIN_S = 0.6
#: Seconds added to the longest line's estimate to make the slot —
#: every line gets the same slot, so the narration layout (one step
#: per line, step_len = duration / n_lines) places each voice exactly
#: at its visual window's start.
_SLOT_PAD_S = 0.4
#: Shortest a line's speaking span can be, however few words it has.
_MIN_SPEAK_S = 1.2

EXPRESSIONS = ("neutral", "smile", "serious", "surprised")
POSES = ("standing", "pointing", "thinking")
SETS = ("park", "room")

_EXPRESSION_MARKERS = {
    "smile": "smile",
    "serious": "serious",
    "surprised": "surprised",
    "neutral": "neutral",
}
_POSE_MARKERS = {"thinking": "thinking", "pointing": "pointing"}

#: Auto-cast palette — speaker i gets row i (deterministic, so the
#: same script always casts the same faces).
_PALETTE: list[dict[str, str]] = [
    {"skin": "#f2c89b", "hair": "#3a2a1a", "hair_style": "short",
     "shirt": "#2e8b8b", "trousers": "#2b2f36"},
    {"skin": "#8d5a3b", "hair": "#14100c", "hair_style": "long",
     "shirt": "#b07a2e", "trousers": "#23232a"},
    {"skin": "#f7d7b0", "hair": "#6b3f1d", "hair_style": "bun",
     "shirt": "#2e6fb0", "trousers": "#2b2f36"},
]


def _slug(text: str) -> str:
    """A name as an HTML id fragment — lowercase, dashes, no spaces."""
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").strip().lower())
    return out.strip("-") or "char"


def _est_seconds(text: str) -> float:
    """A dialogue line's estimated speak time, in seconds."""
    words = len(_speakable(text).split())
    return max(_MIN_SPEAK_S, words / _WORDS_PER_SEC + _EST_MARGIN_S)


@functools.cache
def _tile_uri(kind: str, base: str, vary: str, seed: int,
              size: int = 64) -> str:
    """One cached texture tile (TextureCraft procedural -> data URI).

    Cached per (kind, base, vary, seed, size): a page builds its
    sets once, and every scene reuses the same tiles.
    """
    from .anime_characters import texture_tile_uri

    def _rgb(hex_color: str) -> tuple[int, int, int]:
        h = hex_color.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    return texture_tile_uri(kind, size=size, seed=seed,
                            base=_rgb(base), vary=_rgb(vary))


def _set_materials() -> dict[str, dict[str, str]]:
    """The sets' surface colours, read from the MaterialCraft
    preset graphs — the bench is the wood preset's wood, the rug
    the fabric preset's fabric."""
    from .anime_characters import material_colors

    return {"wood": material_colors("wood"),
            "fabric": material_colors("fabric")}


def _background_svg(set_name: str) -> str:
    """A drawn set with depth — light, shadow, texture, distance.

    Light comes from the right in both sets (park sun top-right,
    room window right), so every shadow stretches left and every
    lit edge faces right — the same rule shades the characters.
    Surfaces wear TextureCraft tiles; wood and fabric come from
    the MaterialCraft presets. No photo, no external file.
    """
    mats = _set_materials()
    wood = mats["wood"]
    fabric = mats["fabric"]
    if set_name == "park":
        return f"""<rect width="1280" height="560" fill="url(#sky-park)"/>
  <circle cx="1100" cy="90" r="120" fill="#ffd94a" opacity="0.18"/>
  <circle cx="1100" cy="90" r="45" fill="#ffd94a"/>
  <ellipse cx="300" cy="110" rx="90" ry="26" fill="#ffffff" opacity="0.85"/>
  <ellipse cx="330" cy="102" rx="55" ry="18" fill="#ffffff" opacity="0.9"/>
  <ellipse cx="700" cy="70" rx="110" ry="30" fill="#ffffff" opacity="0.7"/>
  <ellipse cx="640" cy="590" rx="900" ry="70" fill="#8fb8d8" opacity="0.25"/>
  <ellipse cx="120" cy="560" rx="420" ry="90" fill="#6fa860"/>
  <ellipse cx="1180" cy="560" rx="420" ry="90" fill="#659e58"/>
  <rect y="560" width="1280" height="160" fill="#5da24a"/>
  <rect y="560" width="1280" height="160" fill="url(#tex-grass)" opacity="0.35"/>
  <polygon points="560,720 640,720 660,560 620,560" fill="#c9b18a"/>
  <polygon points="560,720 640,720 652,620 628,620" fill="#b89a6e" opacity="0.6"/>
  <g><ellipse cx="100" cy="556" rx="110" ry="10" fill="#000000" opacity="0.18"/><rect x="150" y="380" width="18" height="180" fill="{wood['dark']}"/><circle cx="159" cy="350" r="70" fill="#2e5d24"/><circle cx="159" cy="342" r="62" fill="#3f7d33"/><circle cx="110" cy="390" r="48" fill="#4c8f3e"/><circle cx="205" cy="390" r="48" fill="#4c8f3e"/><circle cx="159" cy="330" r="34" fill="#57a047" opacity="0.8"/></g>
  <g><ellipse cx="1080" cy="556" rx="100" ry="10" fill="#000000" opacity="0.18"/><rect x="1120" y="400" width="16" height="160" fill="{wood['dark']}"/><circle cx="1128" cy="375" r="62" fill="#2e5d24"/><circle cx="1128" cy="368" r="54" fill="#3f7d33"/><circle cx="1085" cy="410" r="42" fill="#4c8f3e"/><circle cx="1128" cy="358" r="30" fill="#57a047" opacity="0.8"/></g>
  <g><ellipse cx="980" cy="562" rx="110" ry="9" fill="#000000" opacity="0.2"/><rect x="1020" y="500" width="150" height="14" fill="{wood['base']}"/><rect x="1020" y="470" width="150" height="12" fill="{wood['dark']}"/><rect x="1032" y="514" width="10" height="46" fill="{wood['mortar']}"/><rect x="1148" y="514" width="10" height="46" fill="{wood['mortar']}"/></g>
  <g fill="#3f7d33"><path d="M60,720 q4,-18 8,0 q4,-18 8,0 Z"/><path d="M1180,720 q4,-16 8,0 q4,-16 8,0 Z"/><path d="M1240,720 q4,-20 8,0 q4,-20 8,0 Z"/></g>
  <g stroke="#1c1c22" stroke-width="2.5" fill="none" stroke-linecap="round" opacity="0.8"><path d="M480,90 q8,-8 16,0 q8,-8 16,0"/><path d="M540,70 q6,-6 12,0 q6,-6 12,0"/></g>"""
    if set_name == "room":
        return f"""<rect width="1280" height="560" fill="#a9714b"/>
  <rect width="1280" height="560" fill="url(#tex-plaster)" opacity="0.35"/>
  <rect y="528" width="1280" height="32" fill="#7a4a28"/>
  <rect y="560" width="1280" height="160" fill="{wood['dark']}"/>
  <rect y="560" width="1280" height="160" fill="url(#tex-floor)" opacity="0.6"/>
  <ellipse cx="640" cy="650" rx="320" ry="30" fill="{fabric['base']}"/>
  <ellipse cx="640" cy="650" rx="320" ry="30" fill="url(#tex-rug)" opacity="0.5"/>
  <ellipse cx="640" cy="650" rx="280" ry="22" fill="none" stroke="{fabric['dark']}" stroke-width="4" opacity="0.7"/>
  <polygon points="880,310 1160,310 980,560 700,560" fill="#cfe0f7" opacity="0.10"/>
  <ellipse cx="830" cy="560" rx="180" ry="14" fill="#cfe0f7" opacity="0.12"/>
  <g><rect x="880" y="90" width="280" height="220" fill="#f5f5f5"/><rect x="896" y="106" width="248" height="188" fill="#141a30"/><circle cx="1060" cy="160" r="26" fill="#f5f5dc"/><circle cx="1060" cy="160" r="40" fill="#f5f5dc" opacity="0.25"/><circle cx="940" cy="140" r="3" fill="#ffffff"/><circle cx="1000" cy="200" r="3" fill="#ffffff"/><circle cx="1100" cy="230" r="3" fill="#ffffff"/><circle cx="920" cy="230" r="2" fill="#ffffff"/><rect x="1012" y="106" width="8" height="188" fill="#f5f5f5"/><rect x="896" y="196" width="248" height="8" fill="#f5f5f5"/></g>
  <g><rect x="180" y="120" width="180" height="140" fill="{wood['dark']}"/><rect x="192" y="132" width="156" height="116" fill="#2e6fb0"/><circle cx="270" cy="180" r="34" fill="#ffd94a"/><circle cx="270" cy="180" r="48" fill="#ffd94a" opacity="0.2"/><polygon points="230,248 270,200 310,248" fill="#3f7d33"/><ellipse cx="270" cy="205" rx="40" ry="14" fill="#ffffff" opacity="0.7"/></g>
  <g><ellipse cx="600" cy="556" rx="150" ry="9" fill="#000000" opacity="0.22"/><rect x="480" y="470" width="320" height="24" fill="{wood['base']}"/><rect x="500" y="494" width="14" height="66" fill="{wood['mortar']}"/><rect x="766" y="494" width="14" height="66" fill="{wood['mortar']}"/><rect x="700" y="420" width="10" height="50" fill="#3a2c1c"/><polygon points="672,420 738,420 726,380 684,380" fill="#ffd94a"/><circle cx="705" cy="400" r="26" fill="#ffd94a" opacity="0.35"/><circle cx="705" cy="400" r="70" fill="#ffd94a" opacity="0.12"/></g>"""
    raise ValueError(
        f"movie set {set_name!r} is not a set — known sets: "
        f"{', '.join(SETS)}")


#: SVG <pattern> defs for the set textures — the page's own defs
#: block carries them; the pattern ids match _background_svg.
SET_PATTERN_DEFS = """<pattern id="tex-grass" width="128" height="128" patternUnits="userSpaceOnUse"><image href="{grass}" width="128" height="128"/></pattern>
  <pattern id="tex-plaster" width="64" height="64" patternUnits="userSpaceOnUse"><image href="{plaster}" width="64" height="64"/></pattern>
  <pattern id="tex-floor" width="64" height="64" patternUnits="userSpaceOnUse"><image href="{floor}" width="64" height="64"/></pattern>
  <pattern id="tex-rug" width="64" height="64" patternUnits="userSpaceOnUse"><image href="{rug}" width="64" height="64"/></pattern>"""


def set_pattern_defs() -> str:
    """The set textures' <pattern> defs, filled with the cached
    TextureCraft tiles (the rug tile wears the fabric preset)."""
    from .anime_characters import material_colors

    rug_base = material_colors("fabric")["base"]
    return SET_PATTERN_DEFS.format(
        grass=_tile_uri("perlin", "#5da24a", "#3a4a28", 7, size=128),
        plaster=_tile_uri("noise", "#a9714b", "#241608", 3),
        floor=_tile_uri("wood", "#7a5a3a", "#2a1a0c", 5),
        rug=_tile_uri("weave", rug_base, "#100a18", 9))


def parse_movie_script(script: Any) -> list[dict[str, Any]]:
    """A chat script as dialogue lines.

    ``"Ana: hello | Ben (smile): hi"`` → one line per ``|`` chunk,
    each ``Name: <text>`` with an optional ``(marker)`` after the
    name — ``(smile)`` / ``(serious)`` / ``(surprised)`` /
    ``(neutral)`` sets the line's expression, ``(thinking)`` /
    ``(pointing)`` sets its pose. A chunk without ``Name:`` or with
    an unknown marker raises :class:`ValueError` naming it.
    """
    if script is None:
        return []
    if isinstance(script, (list, tuple)):
        chunks: list[str] = [str(c) for c in script]
    else:
        chunks = str(script).split("|")
    lines: list[dict[str, Any]] = []
    for raw in chunks:
        chunk = (raw or "").strip()
        if not chunk:
            continue
        m = re.match(r"^\s*([A-Za-z][\w ]*?)\s*(?:\((\w+)\))?\s*:\s*(.+?)\s*$",
                     chunk)
        if not m:
            raise ValueError(
                f"movie script needs 'Name: <line>' — got {chunk!r}")
        speaker, marker, text = m.group(1).strip(), m.group(2), m.group(3)
        expression, pose = "neutral", "standing"
        if marker:
            key = marker.strip().lower()
            if key in _EXPRESSION_MARKERS:
                expression = _EXPRESSION_MARKERS[key]
            elif key in _POSE_MARKERS:
                pose = _POSE_MARKERS[key]
            else:
                raise ValueError(
                    f"movie script marker ({marker}) is not known — "
                    f"expressions: {', '.join(_EXPRESSION_MARKERS)}; "
                    f"poses: {', '.join(_POSE_MARKERS)}")
        lines.append({"speaker": speaker, "text": text,
                      "expression": expression, "pose": pose})
    return lines


def movie_characters_for(speakers: list[str]) -> list[dict[str, Any]]:
    """Speakers as cast — palette faces, blocked evenly, facing in."""
    chars: list[dict[str, Any]] = []
    n = len(speakers)
    for i, name in enumerate(speakers):
        row = _PALETTE[i % len(_PALETTE)]
        x = 1280.0 * (i + 1) / (n + 1)
        chars.append({"name": name, "skin": row["skin"],
                      "hair": row["hair"],
                      "hair_style": row["hair_style"],
                      "shirt": row["shirt"],
                      "trousers": row["trousers"],
                      "facing": "right" if x < 640 else "left", "x": x})
    return chars


def _validate_cast(characters: list[dict[str, Any]]) -> list[str]:
    """Cast names, validated: at least one character, every one named,
    names distinct."""
    if not characters:
        raise ValueError("movie_html needs at least one character")
    names = [str(c.get("name", "") or "").strip() for c in characters]
    if any(not n for n in names):
        raise ValueError("movie_html needs every character named")
    if len(set(names)) != len(names):
        raise ValueError(
            f"movie_html needs distinct character names — got {names!r}")
    return names


def _validate_scene(scene: dict[str, Any],
                    names: list[str]) -> list[dict[str, Any]]:
    """One scene's lines, validated, as flat line dicts (with set)."""
    set_name = str(scene.get("set", "") or "").strip()
    if set_name not in SETS:
        raise ValueError(
            f"movie set {set_name!r} is not a set — known sets: "
            f"{', '.join(SETS)}")
    flat: list[dict[str, Any]] = []
    for line in scene.get("lines") or []:
        speaker = str(line.get("speaker", "") or "").strip()
        if speaker not in names:
            raise ValueError(
                f"movie line speaks as {speaker!r}, who is not in "
                f"the cast — cast: {', '.join(names)}")
        text = str(line.get("text", "") or "").strip()
        if not text:
            raise ValueError(
                f"movie line from {speaker!r} has no text")
        expr = str(line.get("expression", "neutral") or "neutral")
        if expr not in EXPRESSIONS:
            raise ValueError(
                f"movie expression {expr!r} is not known — "
                f"{', '.join(EXPRESSIONS)}")
        pose = str(line.get("pose", "standing") or "standing")
        if pose not in POSES:
            raise ValueError(
                f"movie pose {pose!r} is not known — "
                f"{', '.join(POSES)}")
        flat.append({"speaker": speaker, "text": text,
                     "expression": expr, "pose": pose,
                     "set": set_name})
    return flat


def _cast_members(characters: list[dict[str, Any]]
                  ) -> list[dict[str, Any]]:
    """Cast dicts with resolved looks, blocking and facing."""
    names = [str(c.get("name", "") or "").strip() for c in characters]
    slugs = [_slug(n) for n in names]
    cast: list[dict[str, Any]] = []
    for i, c in enumerate(characters):
        x = c.get("x")
        if x is None:
            x = 1280.0 * (i + 1) / (len(characters) + 1)
        facing = str(c.get("facing") or "").strip().lower()
        if facing not in ("left", "right"):
            facing = "right" if float(x) < 640 else "left"
        cast.append({"slug": slugs[i], "name": names[i],
                     "skin": str(c.get("skin") or _PALETTE[i % 3]["skin"]),
                     "hair": str(c.get("hair") or _PALETTE[i % 3]["hair"]),
                     "hair_style": str(c.get("hair_style")
                                       or _PALETTE[i % 3]["hair_style"]),
                     "shirt": str(c.get("shirt")
                                  or _PALETTE[i % 3]["shirt"]),
                     "trousers": str(c.get("trousers")
                                     or _PALETTE[i % 3]["trousers"]),
                     "facing": facing, "x": float(x)})
    return cast


def movie_html(title: str, characters: list[dict[str, Any]],
               scenes: list[dict[str, Any]], *,
               accent: str = ACCENT) -> dict[str, Any]:
    """A short movie as an HTML scene.

    ``characters`` are cast dicts (``name`` + looks — see
    :func:`movie_characters_for`); ``scenes`` are ``{"set": "park" |
    "room", "lines": [...], "camera": [(offset, x, y, w, h), ...]}``
    — each line ``{"speaker", "text", "expression", "pose"}``. The
    builder lays the dialogue out on equal slots (see the module
    docstring): every line's voice starts exactly at its visual
    window's start, and the duration is the dialogue's own length —
    ``n_lines * slot`` seconds.

    Returns the scene dict the code backend renders —
    ``{"title", "html", "seek", "dialogue", "duration", "kind"}`` —
    where ``"dialogue"`` carries each line with its window
    (``start`` / ``end`` / ``speak`` seconds), so the narration
    record can be checked against it.
    """
    head = (title or "").strip()
    if not head:
        raise ValueError("movie_html needs a non-empty title")
    names = _validate_cast(characters)
    if not scenes:
        raise ValueError("movie_html needs at least one scene")
    flat: list[dict[str, Any]] = []
    for s in scenes:
        flat.extend(_validate_scene(s, names))
    if not flat:
        raise ValueError("movie_html needs at least one dialogue line")
    ests = [_est_seconds(line["text"]) for line in flat]
    slot = max(ests) + _SLOT_PAD_S
    dur = max(0.5, slot * len(flat))
    dialogue: list[dict[str, Any]] = []
    for i, line in enumerate(flat):
        dialogue.append({**line, "start": i * slot,
                         "end": (i + 1) * slot, "speak": ests[i]})
    # Scene windows — scene j starts at its first line's window.
    scene_windows: list[dict[str, Any]] = []
    idx = 0
    for s in scenes:
        count = len(s.get("lines") or [])
        scene_windows.append({"set": str(s.get("set")),
                              "start": idx * slot,
                              "end": (idx + count) * slot})
        idx += count
    # Camera keys — per-scene offsets to absolute times; a wide key
    # opens every scene unless the scene opens on one itself.
    cam: list[list[float]] = []
    for j, s in enumerate(scenes):
        keys = list(s.get("camera") or [])
        base = scene_windows[j]["start"]
        if not keys or float(keys[0][0]) > 0:
            cam.append([base, 0.0, 0.0, 1280.0, 720.0])
        for key in keys:
            off, x, y, w, h = (float(v) for v in key)
            if w <= 0 or h <= 0:
                raise ValueError(
                    f"movie camera box needs positive size — got {key!r}")
            cam.append([base + off, x, y, w, h])
    cam.sort(key=lambda k: k[0])
    slugs = [_slug(n) for n in names]
    cast = _cast_members(characters)
    chars_svg = "".join(anime_character_svg(c) for c in cast)
    motion = _motion_tables(cast, dialogue, duration=dur, lead=0.0,
                            enter=False)
    motion_json = json.dumps(motion)
    sets_svg = "".join(
        f'<g id="scene-{j}" opacity="{1 if j == 0 else 0}">'
        f"{_background_svg(w['set'])}</g>"
        for j, w in enumerate(scene_windows))
    lines_json = json.dumps(dialogue)
    scenes_json = json.dumps(scene_windows)
    # The camera is a baked per-frame table, eased quad-in-out by the
    # AniCraft camera layer (movie_animation.build_camera_table) —
    # the page looks the box up by frame, it never lerps linearly.
    cam_table = build_camera_table(cam, duration=dur, fps=MOTION_FPS)
    cam_json = json.dumps(cam_table)
    chars_json = json.dumps(slugs)
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #0a0a0e; color: #f5f5f5; width: 100vw; height: 100vh;
         font-family: sans-serif; position: relative; overflow: hidden; }}
  #stage {{ position: absolute; inset: 0; width: 100vw; height: 100vh; }}
  .mast {{ position: absolute; left: 3%; top: 3%; z-index: 3; font-size: 20px;
          letter-spacing: 4px; color: #d8d8e0; text-transform: uppercase;
          text-shadow: 0 1px 6px #000000; }}
  #subtitle {{ position: absolute; left: 50%; bottom: 9%; transform: translateX(-50%);
             z-index: 3; max-width: 1000px; padding: 14px 26px; border-radius: 12px;
             background: rgba(0,0,0,0.72); font-size: 26px; line-height: 1.35;
             text-align: center; opacity: 0; }}
  #subtitle .who {{ color: {accent}; font-weight: bold; margin-right: 10px; }}
  #bar {{ position: absolute; left: 8%; bottom: 3.5%; height: 10px; width: 0px;
        background: {accent}; z-index: 3; }}
  #clock {{ position: absolute; right: 3%; bottom: 2.5%; font-size: 20px;
          color: #d8d8e0; z-index: 3; text-shadow: 0 1px 6px #000000; }}
</style></head><body>
  <div class="mast">Devon &mdash; {_html.escape(head)}</div>
  <svg id="stage" viewBox="0 0 1280 720" preserveAspectRatio="xMidYMid slice">
    <defs>
      <linearGradient id="sky-park" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#7fb2e5"/><stop offset="1" stop-color="#cfe8f7"/>
      </linearGradient>
      {set_pattern_defs()}
    </defs>
    {sets_svg}
    {chars_svg}
  </svg>
  <div id="subtitle"><span class="who" id="sub-name"></span><span id="sub-text"></span></div>
  <div id="bar"></div><div id="clock">0.00s</div>
  <script>
    const LINES = {lines_json};
    const SCENES = {scenes_json};
    const CAM = {cam_json};
    const CHARS = {chars_json};
    const MOTION = {motion_json};
    const MOTION_FPS = {MOTION_FPS};
    const LEAD = 0.0;
    const SLOT = {slot:.3f};
    const DUR = {dur:.3f};
    const MOTION_FRAMES = MOTION[CHARS[0]].root.length;
    function applyMotion(t) {{
      const fi = Math.min(MOTION_FRAMES - 1,
                          Math.max(0, Math.floor(t * MOTION_FPS)));
      for (const slug of CHARS) {{
        const m = MOTION[slug];
        if (!m) continue;
        const r = m.root[fi];
        const root = document.getElementById('char-' + slug);
        if (root) root.setAttribute('transform',
                                    'translate(' + r[0] + ' ' + r[1] + ')');
        for (const part in m.rot) {{
          const el = document.getElementById(part + '-' + slug);
          if (!el) continue;
          const b = m.base[part];
          el.setAttribute('transform', 'translate(' + b[0] + ' ' + b[1]
                          + ') rotate(' + m.rot[part][fi] + ')');
        }}
      }}
    }}
    function setOp(id, v) {{
      const el = document.getElementById(id);
      if (el) el.setAttribute('opacity', v ? '1' : '0');
    }}
    window.__devon_seek = (t) => {{
      const p = Math.min(1, Math.max(0, t / DUR));
      let si = 0;
      SCENES.forEach((s, i) => {{ if (t >= s.start) si = i; }});
      SCENES.forEach((s, i) => {{ setOp('scene-' + i, i === si); }});
      let li = -1;
      if (t >= LEAD && t < DUR) li = Math.min(LINES.length - 1, Math.floor((t - LEAD) / SLOT));
      const line = li >= 0 ? LINES[li] : null;
      const fi = Math.min(MOTION_FRAMES - 1,
                          Math.max(0, Math.floor(t * MOTION_FPS)));
      applyMotion(t);
      const sub = document.getElementById('subtitle');
      if (line) {{
        document.getElementById('sub-name').textContent = line.speaker + ':';
        document.getElementById('sub-text').textContent = ' ' + line.text;
        sub.style.opacity = '1';
      }} else {{
        sub.style.opacity = '0';
      }}
      CHARS.forEach((slug) => {{
        const mine = line && _slug(line.speaker) === slug;
        const speaking = mine && t < line.start + line.speak;
        const expr = mine ? line.expression : 'neutral';
        // The mouth is a shape tween baked in the motion table: one
        // curve path morphing closed <-> smile, one open path
        // morphing closed <-> open <-> surprised, cross-faded.
        const mo = MOTION[slug].mouth[fi];
        if (mo) {{
          const curve = document.getElementById('mouth-curve-' + slug);
          if (curve) {{ curve.setAttribute('d', mo.curve);
                        curve.setAttribute('opacity', mo.curve_op); }}
          const openPath = document.getElementById('mouth-open-path-' + slug);
          if (openPath) openPath.setAttribute('d', mo.open);
          const openG = document.getElementById('mouth-open-' + slug);
          if (openG) openG.setAttribute('opacity', mo.open_op);
        }}
        setOp('brows-neutral-' + slug,
              (expr === 'neutral' || expr === 'smile') ? 1 : 0);
        setOp('brows-serious-' + slug, expr === 'serious' ? 1 : 0);
        setOp('brows-surprised-' + slug, expr === 'surprised' ? 1 : 0);
      }});
      const vb = CAM[fi] || CAM[CAM.length - 1];
      document.getElementById('stage').setAttribute(
        'viewBox', vb.map((v) => v.toFixed(1)).join(' '));
      document.getElementById('bar').style.width = (p * 84).toFixed(1) + 'vw';
      document.getElementById('clock').textContent = t.toFixed(2) + 's';
    }};
    function _slug(s) {{
      return String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-')
        .replace(/^-|-$/g, '') || 'char';
    }}
  </script>
</body></html>"""
    return {"title": head, "html": page, "seek": DEFAULT_SEEK_JS,
            "dialogue": dialogue, "duration": float(dur),
            "kind": "movie"}


def movie_scene_page(title: str, characters: list[dict[str, Any]],
                     scene: dict[str, Any], *,
                     slot: float | None = None,
                     lead: float = 0.0) -> dict[str, Any]:
    """One scene as a standalone HTML page — one clip source inside
    the film timeline, not the whole movie.

    The page is the scene's drawn world at its own time: the set
    background and the cast, with ``__devon_seek(t)`` moving mouths,
    brows and arms through the scene's lines. It carries NO mast, NO
    subtitle pill, NO clock/bar, and NO camera JavaScript — those
    jobs belong to the film timeline now (title track, caption track,
    keyframed layer tracks). ``slot`` is the movie-wide line slot so
    the scene's dialogue windows match the flat path's; omitted, it
    is computed from this scene's lines alone.

    Returns the scene dict the frame session renders —
    ``{"title", "html", "seek", "dialogue", "duration", "kind"}`` —
    where ``"dialogue"`` carries each line with its scene-local
    window (``start`` / ``end`` / ``speak`` seconds).
    """
    head = (title or "").strip()
    if not head:
        raise ValueError("movie_scene_page needs a non-empty title")
    names = _validate_cast(characters)
    flat = _validate_scene(scene, names)
    if not flat:
        raise ValueError(
            "movie_scene_page needs at least one dialogue line")
    if slot is None:
        slot = max(_est_seconds(ln["text"]) for ln in flat) + _SLOT_PAD_S
    slot = float(slot)
    if slot <= 0:
        raise ValueError(f"movie_scene_page needs a positive slot — {slot}")
    dur = max(0.5, slot * len(flat)) + lead
    dialogue: list[dict[str, Any]] = []
    for i, line in enumerate(flat):
        dialogue.append({**line, "start": lead + i * slot,
                         "end": lead + (i + 1) * slot,
                         "speak": _est_seconds(line["text"])})
    cast = _cast_members(characters)
    chars_svg = "".join(anime_character_svg(c) for c in cast)
    motion = _motion_tables(cast, dialogue, duration=dur, lead=lead,
                            enter=lead > 0)
    motion_json = json.dumps(motion)
    sets_svg = _background_svg(flat[0]["set"])
    lines_json = json.dumps(dialogue)
    chars_json = json.dumps([c["slug"] for c in cast])
    lead_json = f"{lead:.3f}"
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ background: #0a0a0e; color: #f5f5f5; width: 100vw; height: 100vh;
         font-family: sans-serif; position: relative; overflow: hidden; }}
  #stage {{ position: absolute; inset: 0; width: 100vw; height: 100vh; }}
</style></head><body>
  <svg id="stage" viewBox="0 0 1280 720" preserveAspectRatio="xMidYMid slice">
    <defs>
      <linearGradient id="sky-park" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#7fb2e5"/><stop offset="1" stop-color="#cfe8f7"/>
      </linearGradient>
      {set_pattern_defs()}
    </defs>
    {sets_svg}
    {chars_svg}
  </svg>
  <script>
    const LINES = {lines_json};
    const CHARS = {chars_json};
    const MOTION = {motion_json};
    const MOTION_FPS = {MOTION_FPS};
    const LEAD = {lead_json};
    const SLOT = {slot:.3f};
    const DUR = {dur:.3f};
    const MOTION_FRAMES = MOTION[CHARS[0]].root.length;
    function applyMotion(t) {{
      const fi = Math.min(MOTION_FRAMES - 1,
                          Math.max(0, Math.floor(t * MOTION_FPS)));
      for (const slug of CHARS) {{
        const m = MOTION[slug];
        if (!m) continue;
        const r = m.root[fi];
        const root = document.getElementById('char-' + slug);
        if (root) root.setAttribute('transform',
                                    'translate(' + r[0] + ' ' + r[1] + ')');
        for (const part in m.rot) {{
          const el = document.getElementById(part + '-' + slug);
          if (!el) continue;
          const b = m.base[part];
          el.setAttribute('transform', 'translate(' + b[0] + ' ' + b[1]
                          + ') rotate(' + m.rot[part][fi] + ')');
        }}
      }}
    }}
    function setOp(id, v) {{
      const el = document.getElementById(id);
      if (el) el.setAttribute('opacity', v ? '1' : '0');
    }}
    function _slug(s) {{
      return String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-')
        .replace(/^-|-$/g, '') || 'char';
    }}
    window.__devon_seek = (t) => {{
      let li = -1;
      if (t >= LEAD && t < DUR) li = Math.min(LINES.length - 1, Math.floor((t - LEAD) / SLOT));
      const line = li >= 0 ? LINES[li] : null;
      const fi = Math.min(MOTION_FRAMES - 1,
                          Math.max(0, Math.floor(t * MOTION_FPS)));
      applyMotion(t);
      CHARS.forEach((slug) => {{
        const mine = line && _slug(line.speaker) === slug;
        const speaking = mine && t < line.start + line.speak;
        const expr = mine ? line.expression : 'neutral';
        // The mouth is a shape tween baked in the motion table: one
        // curve path morphing closed <-> smile, one open path
        // morphing closed <-> open <-> surprised, cross-faded.
        const mo = MOTION[slug].mouth[fi];
        if (mo) {{
          const curve = document.getElementById('mouth-curve-' + slug);
          if (curve) {{ curve.setAttribute('d', mo.curve);
                        curve.setAttribute('opacity', mo.curve_op); }}
          const openPath = document.getElementById('mouth-open-path-' + slug);
          if (openPath) openPath.setAttribute('d', mo.open);
          const openG = document.getElementById('mouth-open-' + slug);
          if (openG) openG.setAttribute('opacity', mo.open_op);
        }}
        setOp('brows-neutral-' + slug,
              (expr === 'neutral' || expr === 'smile') ? 1 : 0);
        setOp('brows-serious-' + slug, expr === 'serious' ? 1 : 0);
        setOp('brows-surprised-' + slug, expr === 'surprised' ? 1 : 0);
      }});
    }};
  </script>
</body></html>"""
    return {"title": head, "html": page, "seek": DEFAULT_SEEK_JS,
            "dialogue": dialogue, "duration": float(dur),
            "kind": "movie-scene"}
