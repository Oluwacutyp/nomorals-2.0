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

import html as _html
import json
import re
from typing import Any

from .codegen import DEFAULT_SEEK_JS
from .html_scenes import ACCENT
from .narration import _speakable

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


def _hair_svg(hair: str, style: str) -> str:
    """A head of hair — a cap over the skull, plus the style."""
    cap = (
        '<path d="M-44,-304 A44,44 0 0 1 44,-304 L44,-314 '
        'Q34,-352 0,-352 Q-34,-352 -44,-314 Z" '
        f'fill="{hair}"/>')
    if style == "long":
        return cap + (
            f'<rect x="-47" y="-332" width="11" height="82" rx="5" '
            f'fill="{hair}"/><rect x="36" y="-332" width="11" '
            f'height="82" rx="5" fill="{hair}"/>')
    if style == "bun":
        return cap + (
            f'<circle cx="0" cy="-357" r="14" fill="{hair}"/>')
    return cap


def _character_svg(slug: str, *, name: str, skin: str, hair: str,
                   hair_style: str, shirt: str, trousers: str,
                   facing: str, x: float, ground_y: float = 560.0
                   ) -> str:
    """One human figure as pure SVG — head, face, body, addressable parts.

    Every part the seek hook moves carries an id: the four mouths
    (``mouth-closed|open|smile|surprised-<slug>``), the three brow
    sets (``brows-neutral|serious|surprised-<slug>``) and the three
    arm sets (``arm-rest|point|think-<slug>``). The figure is drawn
    facing right; ``facing="left"`` mirrors it (the name label is
    outside the mirror, so it never reads backwards).
    """
    flip = '<g transform="scale(-1,1)">' if facing == "left" else "<g>"
    return f"""<g id="char-{slug}" transform="translate({x:.0f},{ground_y:.0f})">
  <ellipse cx="0" cy="2" rx="70" ry="10" fill="#000000" opacity="0.35"/>
  {flip}
    <circle cx="-42" cy="-300" r="8" fill="{skin}"/>
    <circle cx="42" cy="-300" r="8" fill="{skin}"/>
    <circle cx="0" cy="-302" r="44" fill="{skin}"/>
    {_hair_svg(hair, hair_style)}
    <circle cx="-17" cy="-306" r="8" fill="#ffffff"/>
    <circle cx="17" cy="-306" r="8" fill="#ffffff"/>
    <circle cx="-15" cy="-306" r="3.6" fill="#1c1c22"/>
    <circle cx="19" cy="-306" r="3.6" fill="#1c1c22"/>
    <g id="brows-neutral-{slug}">
      <path d="M-26,-320 Q-17,-324 -8,-320" stroke="{hair}" stroke-width="3" fill="none" stroke-linecap="round"/>
      <path d="M8,-320 Q17,-324 26,-320" stroke="{hair}" stroke-width="3" fill="none" stroke-linecap="round"/>
    </g>
    <g id="brows-serious-{slug}" opacity="0">
      <path d="M-26,-317 L-8,-313" stroke="{hair}" stroke-width="3" fill="none" stroke-linecap="round"/>
      <path d="M8,-313 L26,-317" stroke="{hair}" stroke-width="3" fill="none" stroke-linecap="round"/>
    </g>
    <g id="brows-surprised-{slug}" opacity="0">
      <path d="M-26,-327 Q-17,-333 -8,-327" stroke="{hair}" stroke-width="3" fill="none" stroke-linecap="round"/>
      <path d="M8,-327 Q17,-333 26,-327" stroke="{hair}" stroke-width="3" fill="none" stroke-linecap="round"/>
    </g>
    <path d="M4,-298 Q11,-288 2,-284" stroke="#000000" stroke-width="2.5" fill="none" stroke-linecap="round" opacity="0.25"/>
    <g id="mouth-closed-{slug}"><line x1="-12" y1="-280" x2="12" y2="-280" stroke="#5a2d20" stroke-width="3" stroke-linecap="round"/></g>
    <g id="mouth-open-{slug}" opacity="0"><ellipse cx="0" cy="-278" rx="10" ry="13" fill="#7a1f1f"/></g>
    <g id="mouth-smile-{slug}" opacity="0"><path d="M-14,-282 Q0,-268 14,-282" stroke="#5a2d20" stroke-width="3" fill="none" stroke-linecap="round"/></g>
    <g id="mouth-surprised-{slug}" opacity="0"><circle cx="0" cy="-278" r="12" fill="#7a1f1f"/></g>
    <rect x="-30" y="-150" width="22" height="142" fill="{trousers}"/>
    <rect x="8" y="-150" width="22" height="142" fill="{trousers}"/>
    <ellipse cx="-19" cy="-4" rx="17" ry="7" fill="#1c1c22"/>
    <ellipse cx="19" cy="-4" rx="17" ry="7" fill="#1c1c22"/>
    <path d="M-58,-258 Q-58,-268 -46,-268 L46,-268 Q58,-268 58,-258 L52,-148 L-52,-148 Z" fill="{shirt}"/>
    <path d="M-14,-268 L0,-252 L14,-268" fill="#f5f5f5" opacity="0.9"/>
    <g id="arm-rest-{slug}">
      <line x1="-52" y1="-248" x2="-62" y2="-164" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <circle cx="-62" cy="-164" r="10" fill="{skin}"/>
      <line x1="52" y1="-248" x2="62" y2="-164" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <circle cx="62" cy="-164" r="10" fill="{skin}"/>
    </g>
    <g id="arm-point-{slug}" opacity="0">
      <line x1="-52" y1="-248" x2="-62" y2="-164" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <circle cx="-62" cy="-164" r="10" fill="{skin}"/>
      <line x1="52" y1="-248" x2="128" y2="-272" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <circle cx="128" cy="-272" r="10" fill="{skin}"/>
    </g>
    <g id="arm-think-{slug}" opacity="0">
      <line x1="-52" y1="-248" x2="-62" y2="-164" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <circle cx="-62" cy="-164" r="10" fill="{skin}"/>
      <line x1="52" y1="-248" x2="72" y2="-208" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <line x1="72" y1="-208" x2="30" y2="-276" stroke="{shirt}" stroke-width="17" stroke-linecap="round"/>
      <circle cx="30" cy="-276" r="10" fill="{skin}"/>
    </g>
  </g>
  <text x="0" y="-372" text-anchor="middle" font-size="22" fill="#b9b9c4">{_html.escape(name)}</text>
</g>"""


def _background_svg(set_name: str) -> str:
    """A drawn set — a park, or a room. No photo, no external file."""
    if set_name == "park":
        return """<rect width="1280" height="560" fill="url(#sky-park)"/>
  <circle cx="1100" cy="90" r="45" fill="#ffd94a"/>
  <ellipse cx="300" cy="110" rx="90" ry="26" fill="#ffffff" opacity="0.85"/>
  <ellipse cx="700" cy="70" rx="110" ry="30" fill="#ffffff" opacity="0.7"/>
  <ellipse cx="120" cy="560" rx="420" ry="90" fill="#6fa860"/>
  <ellipse cx="1180" cy="560" rx="420" ry="90" fill="#659e58"/>
  <rect y="560" width="1280" height="160" fill="#5da24a"/>
  <polygon points="560,720 640,720 660,560 620,560" fill="#c9b18a"/>
  <g><rect x="150" y="380" width="18" height="180" fill="#6b4a2f"/><circle cx="159" cy="350" r="70" fill="#3f7d33"/><circle cx="110" cy="390" r="48" fill="#4c8f3e"/><circle cx="205" cy="390" r="48" fill="#4c8f3e"/></g>
  <g><rect x="1120" y="400" width="16" height="160" fill="#6b4a2f"/><circle cx="1128" cy="375" r="62" fill="#3f7d33"/><circle cx="1085" cy="410" r="42" fill="#4c8f3e"/></g>
  <g><rect x="1020" y="500" width="150" height="14" fill="#7a5a3a"/><rect x="1020" y="470" width="150" height="12" fill="#8a6a44"/><rect x="1032" y="514" width="10" height="46" fill="#5a4028"/><rect x="1148" y="514" width="10" height="46" fill="#5a4028"/></g>"""
    if set_name == "room":
        return """<rect width="1280" height="560" fill="#a9714b"/>
  <rect y="560" width="1280" height="160" fill="#6b4a2f"/>
  <ellipse cx="640" cy="650" rx="320" ry="30" fill="#8a2f2f" opacity="0.8"/>
  <g><rect x="880" y="90" width="280" height="220" fill="#f5f5f5"/><rect x="896" y="106" width="248" height="188" fill="#1c2440"/><circle cx="1060" cy="160" r="26" fill="#f5f5dc"/><circle cx="940" cy="140" r="3" fill="#ffffff"/><circle cx="1000" cy="200" r="3" fill="#ffffff"/><circle cx="1100" cy="230" r="3" fill="#ffffff"/><rect x="1012" y="106" width="8" height="188" fill="#f5f5f5"/><rect x="896" y="196" width="248" height="8" fill="#f5f5f5"/></g>
  <g><rect x="180" y="120" width="180" height="140" fill="#7a5a3a"/><rect x="192" y="132" width="156" height="116" fill="#2e6fb0"/><circle cx="270" cy="180" r="34" fill="#ffd94a"/><polygon points="230,248 270,200 310,248" fill="#3f7d33"/></g>
  <g><rect x="480" y="470" width="320" height="24" fill="#7a5a3a"/><rect x="500" y="494" width="14" height="66" fill="#5a4028"/><rect x="766" y="494" width="14" height="66" fill="#5a4028"/><rect x="700" y="420" width="10" height="50" fill="#3a2c1c"/><polygon points="672,420 738,420 726,380 684,380" fill="#ffd94a"/><circle cx="705" cy="400" r="26" fill="#ffd94a" opacity="0.35"/></g>"""
    raise ValueError(
        f"movie set {set_name!r} is not a set — known sets: "
        f"{', '.join(SETS)}")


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
    chars_svg = "".join(
        _character_svg(c["slug"], name=c["name"], skin=c["skin"],
                       hair=c["hair"], hair_style=c["hair_style"],
                       shirt=c["shirt"], trousers=c["trousers"],
                       facing=c["facing"], x=c["x"])
        for c in cast)
    sets_svg = "".join(
        f'<g id="scene-{j}" opacity="{1 if j == 0 else 0}">'
        f"{_background_svg(w['set'])}</g>"
        for j, w in enumerate(scene_windows))
    lines_json = json.dumps(dialogue)
    scenes_json = json.dumps(scene_windows)
    cam_json = json.dumps(cam)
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
    const SLOT = {slot:.3f};
    const DUR = {dur:.3f};
    function setOp(id, v) {{
      const el = document.getElementById(id);
      if (el) el.setAttribute('opacity', v ? '1' : '0');
    }}
    function camAt(t) {{
      let k = CAM[0];
      for (let i = 0; i < CAM.length; i++) {{
        if (CAM[i][0] <= t) k = CAM[i]; else break;
      }}
      const j = CAM.indexOf(k) + 1;
      if (j >= CAM.length) return k.slice(1);
      const n = CAM[j];
      const f = Math.min(1, Math.max(0, (t - k[0]) / (n[0] - k[0])));
      return [k[1] + (n[1] - k[1]) * f, k[2] + (n[2] - k[2]) * f,
              k[3] + (n[3] - k[3]) * f, k[4] + (n[4] - k[4]) * f];
    }}
    window.__devon_seek = (t) => {{
      const p = Math.min(1, Math.max(0, t / DUR));
      let si = 0;
      SCENES.forEach((s, i) => {{ if (t >= s.start) si = i; }});
      SCENES.forEach((s, i) => {{ setOp('scene-' + i, i === si); }});
      let li = -1;
      if (t < DUR) li = Math.min(LINES.length - 1, Math.floor(t / SLOT));
      const line = li >= 0 ? LINES[li] : null;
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
        const pose = mine ? line.pose : 'standing';
        const flap = speaking && (((t - line.start) * 5) % 1 < 0.55);
        setOp('mouth-open-' + slug, flap ? 1 : 0);
        setOp('mouth-closed-' + slug,
              (!flap && expr !== 'smile' && expr !== 'surprised') ? 1 : 0);
        setOp('mouth-smile-' + slug, (!flap && expr === 'smile') ? 1 : 0);
        setOp('mouth-surprised-' + slug,
              (!flap && expr === 'surprised') ? 1 : 0);
        setOp('brows-neutral-' + slug,
              (expr === 'neutral' || expr === 'smile') ? 1 : 0);
        setOp('brows-serious-' + slug, expr === 'serious' ? 1 : 0);
        setOp('brows-surprised-' + slug, expr === 'surprised' ? 1 : 0);
        setOp('arm-rest-' + slug, pose === 'standing' ? 1 : 0);
        setOp('arm-point-' + slug, pose === 'pointing' ? 1 : 0);
        setOp('arm-think-' + slug, pose === 'thinking' ? 1 : 0);
      }});
      const vb = camAt(t);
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
                     slot: float | None = None) -> dict[str, Any]:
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
    dur = max(0.5, slot * len(flat))
    dialogue: list[dict[str, Any]] = []
    for i, line in enumerate(flat):
        dialogue.append({**line, "start": i * slot,
                         "end": (i + 1) * slot,
                         "speak": _est_seconds(line["text"])})
    cast = _cast_members(characters)
    chars_svg = "".join(
        _character_svg(c["slug"], name=c["name"], skin=c["skin"],
                       hair=c["hair"], hair_style=c["hair_style"],
                       shirt=c["shirt"], trousers=c["trousers"],
                       facing=c["facing"], x=c["x"])
        for c in cast)
    sets_svg = _background_svg(flat[0]["set"])
    lines_json = json.dumps(dialogue)
    chars_json = json.dumps([c["slug"] for c in cast])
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
    </defs>
    {sets_svg}
    {chars_svg}
  </svg>
  <script>
    const LINES = {lines_json};
    const CHARS = {chars_json};
    const SLOT = {slot:.3f};
    const DUR = {dur:.3f};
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
      if (t < DUR) li = Math.min(LINES.length - 1, Math.floor(t / SLOT));
      const line = li >= 0 ? LINES[li] : null;
      CHARS.forEach((slug) => {{
        const mine = line && _slug(line.speaker) === slug;
        const speaking = mine && t < line.start + line.speak;
        const expr = mine ? line.expression : 'neutral';
        const pose = mine ? line.pose : 'standing';
        const flap = speaking && (((t - line.start) * 5) % 1 < 0.55);
        setOp('mouth-open-' + slug, flap ? 1 : 0);
        setOp('mouth-closed-' + slug,
              (!flap && expr !== 'smile' && expr !== 'surprised') ? 1 : 0);
        setOp('mouth-smile-' + slug, (!flap && expr === 'smile') ? 1 : 0);
        setOp('mouth-surprised-' + slug,
              (!flap && expr === 'surprised') ? 1 : 0);
        setOp('brows-neutral-' + slug,
              (expr === 'neutral' || expr === 'smile') ? 1 : 0);
        setOp('brows-serious-' + slug, expr === 'serious' ? 1 : 0);
        setOp('brows-surprised-' + slug, expr === 'surprised' ? 1 : 0);
        setOp('arm-rest-' + slug, pose === 'standing' ? 1 : 0);
        setOp('arm-point-' + slug, pose === 'pointing' ? 1 : 0);
        setOp('arm-think-' + slug, pose === 'thinking' ? 1 : 0);
      }});
    }};
  </script>
</body></html>"""
    return {"title": head, "html": page, "seek": DEFAULT_SEEK_JS,
            "dialogue": dialogue, "duration": float(dur),
            "kind": "movie-scene"}
