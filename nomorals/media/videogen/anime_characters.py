"""Anime characters for the movie path — human-like figures, drawn in
code and moved by AniCraft timelines.

The old movie characters were primitives — a circle head, a
rectangle torso, stick legs, three static poses — and the owner
judged the render "crap" and then set the bar: real human-like
characters, at minimum on par with great anime visuals. This module
is the answer, and it is built on the crafts, not beside them:

* ART — the figure is a :class:`VectorDocument
  <nomorals.media.vector.model.VectorDocument>` (VectorCraft): real
  anime anatomy (~6 heads tall, large lashed eyes with iris +
  highlights, layered hair with strands, tapered torso, elbows and
  knees, hands with fingers, shoes), cel shading with one fixed
  light direction, rim light on the lit edge. It serialises through
  :func:`serialize_svg <nomorals.media.vector.svg.serialize_svg>`
  with part ids intact, so the page's seek hook can move the parts.
  NO name tag anywhere — the caption bar already names the speaker.
* MOTION — every moving part is an AniCraft document
  (:mod:`nomorals.media.videogen.movie_animation`): one layer per
  part with motion tweens (Penner easings from
  :mod:`nomorals.media.animation.easing`) — walk-in during the
  title lead, walk cycles mid-take as the speaker steps toward the
  listener, breathing, gestures tied to the speaking window, head
  tilts, listener nods — plus a camera layer per scene (eased
  pans) and classic shape tweens for the mouths (closed <-> smile,
  closed <-> open <-> surprised). The document is evaluated per
  frame through :func:`evaluate
  <nomorals.media.animation.eval.evaluate>` and baked into the
  scene page as a compact table; the page's ``__devon_seek``
  applies it. The document is the source of motion truth; the
  page is the renderer.

The rig (local coords, origin at the ground between the feet, y
negative up; total height 360):

* ``root`` — the whole figure (walk x, breathing bob y)
* ``head`` — rotates about the neck joint (0, -262)
* ``torso`` — rotates about the hips (0, -152)
* ``arm-{l,r}-upper`` — rotates about the shoulder (+-50, -248);
  ``arm-{l,r}-fore`` — nested, rotates about the elbow (0, 52)
* ``leg-{l,r}-thigh`` — rotates about the hip (+-18, -152);
  ``leg-{l,r}-shin`` — nested, rotates about the knee (0, 72)

Light comes from the right in every set (park sun top-right, room
window right), so cel shade falls on the left sides and ground
shadows stretch left. The same light rule shades the sets.
"""

from __future__ import annotations

import base64
import io
from typing import Any

from PIL import Image

from ..material.library import fabric as _fabric_preset
from ..material.library import wood as _wood_preset
from ..textures.patterns import Procedural, ProceduralKind, procedural
from ..vector.geom import Affine
from ..vector.model import (
    CircleNode,
    EllipseNode,
    Fill,
    GroupNode,
    Layer,
    PathNode,
    Stroke,
    VectorDocument,
)
from ..vector.svg import serialize_svg

#: The rig: part -> base translate, in the parent group's coords.
#: Nested parts (fore/shin) are relative to their parent joint.
RIG: dict[str, tuple[float, float]] = {
    "head": (0.0, -262.0),
    "torso": (0.0, -152.0),
    "arm-l-upper": (-50.0, -248.0),
    "arm-l-fore": (0.0, 52.0),
    "arm-r-upper": (50.0, -248.0),
    "arm-r-fore": (0.0, 52.0),
    "leg-l-thigh": (-18.0, -152.0),
    "leg-l-shin": (0.0, 72.0),
    "leg-r-thigh": (18.0, -152.0),
    "leg-r-shin": (0.0, 72.0),
}

#: Parts the motion table rotates, in evaluation order.
MOVING_PARTS = (
    "head", "torso",
    "arm-l-upper", "arm-l-fore", "arm-r-upper", "arm-r-fore",
    "leg-l-thigh", "leg-l-shin", "leg-r-thigh", "leg-r-shin",
)

#: Figure height in page coords (ground to head top).
FIGURE_HEIGHT = 360.0


def _shade(hex_color: str, factor: float) -> str:
    """A hex colour darkened (<1) or lightened (>1), clamped."""
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    f = float(factor)
    r = max(0, min(255, round(r * f)))
    g = max(0, min(255, round(g * f)))
    b = max(0, min(255, round(b * f)))
    return f"#{r:02x}{g:02x}{b:02x}"


def _rgba_to_hex(rgba: list[float]) -> str:
    """A 0..1 RGBA list (a material preset colour) -> hex."""
    vals = [max(0.0, min(1.0, float(v))) for v in rgba[:3]]
    return (f"#{round(vals[0] * 255):02x}{round(vals[1] * 255):02x}"
            f"{round(vals[2] * 255):02x}")


def material_colors(preset: str) -> dict[str, str]:
    """A MaterialCraft preset's colours as hex — the set's surfaces
    are painted from the same graphs the material tool edits, not
    from hand-picked swatches."""
    if preset == "wood":
        graph = _wood_preset()
        params = graph.nodes["planks"].params
        return {
            "base": _rgba_to_hex(params["color_a"]),
            "dark": _rgba_to_hex(params["color_b"]),
            "mortar": _rgba_to_hex(params["mortar_color"]),
        }
    if preset == "fabric":
        graph = _fabric_preset()
        params = graph.nodes["weave"].params
        return {
            "base": _rgba_to_hex(params["color_a"]),
            "dark": _rgba_to_hex(params["color_b"]),
            "gap": _rgba_to_hex(params["gap_color"]),
        }
    raise ValueError(f"anime set material {preset!r} is not a preset")


def texture_tile_uri(kind: str, *, size: int = 64, seed: int = 1,
                     base: tuple[int, int, int] = (120, 140, 90),
                     vary: tuple[int, int, int] = (40, 40, 30)
                     ) -> str:
    """A TextureCraft procedural tile as a data-URI PNG — the set's
    surfaces wear real procedural texture, not flat fills. The tile
    is sampled from :func:`procedural`, so the pattern is the
    organ's, not a hand-drawn fake."""
    pr_kind = ProceduralKind.parse(kind)
    if pr_kind is None:
        raise ValueError(f"anime texture kind {kind!r} is not known")
    pr = Procedural(kind=pr_kind, scale=2.0, seed=int(seed))
    img = Image.new("RGB", (int(size), int(size)))
    px = img.load()
    for y in range(int(size)):
        for x in range(int(size)):
            v = procedural(pr, x / size, y / size)
            v = max(0.0, min(1.0, v))
            px[x, y] = tuple(
                max(0, min(255, round(base[i] + (v - 0.5) * 2 * vary[i])))
                for i in range(3))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return ("data:image/png;base64,"
            + base64.b64encode(buf.getvalue()).decode("ascii"))


def _p(d: str, *, fill: str | None = None, opacity: float = 1.0,
       stroke: str | None = None, width: float = 1.0,
       node_id: str = "") -> PathNode:
    return PathNode(
        node_id=node_id, d=d,
        fill=Fill(color=fill, opacity=opacity) if fill
        else Fill(kind="none"),
        stroke=(Stroke(color=stroke, width=width, linecap="round")
                if stroke else Stroke()),
    )


def _e(cx: float, cy: float, rx: float, ry: float, *,
       fill: str | None = None, opacity: float = 1.0,
       node_id: str = "", gradient: str = "") -> EllipseNode:
    f = Fill(kind="gradient", gradient=gradient) if gradient else (
        Fill(color=fill, opacity=opacity) if fill else Fill(kind="none"))
    return EllipseNode(node_id=node_id, cx=cx, cy=cy, rx=rx, ry=ry,
                       fill=f)


def _c(cx: float, cy: float, r: float, *,
       fill: str | None = None, opacity: float = 1.0,
       node_id: str = "") -> CircleNode:
    return CircleNode(node_id=node_id, cx=cx, cy=cy, r=r,
                      fill=Fill(color=fill, opacity=opacity) if fill
                      else Fill(kind="none"))


def _g(node_id: str, children: list, *,
       transform: Affine | None = None,
       opacity: float = 1.0) -> GroupNode:
    return GroupNode(node_id=node_id, children=list(children),
                     transform=transform or Affine.identity(),
                     opacity=opacity)

# ---------------------------------------------------------------------------
# Character art — a real anime figure, drawn as a VectorDocument
# ---------------------------------------------------------------------------

#: Iris colours, picked deterministically per character.
_IRISES = ("#5a3a22", "#2e5a6b", "#6b5a2e")


def _iris_for(slug: str) -> str:
    return _IRISES[sum(slug.encode()) % len(_IRISES)]


def _eye(slug: str, side: int, iris: str) -> GroupNode:
    """One big anime eye: white, iris, pupil, two highlights, lash.

    Local coords, eye centre (0, 0); the caller translates it.
    ``side`` is -1 (left) / +1 (right) — the lash wings outward.
    """
    cx = side * 15.0
    return _g(f"eye-{'l' if side < 0 else 'r'}-{slug}", [
        _e(cx, -42.0, 8.5, 10.5, fill="#ffffff"),
        _e(cx, -41.0, 6.5, 9.0, fill=iris),
        _e(cx, -40.0, 3.2, 4.6, fill="#1a1210"),
        _c(cx - 2.4, -44.5, 2.2, fill="#ffffff"),
        _c(cx + 2.6, -38.5, 1.1, fill="#ffffff", opacity=0.85),
        _p(f"M{cx - 10.5:.0f},-50 Q{cx:.0f},-55.5 {cx + 10.5:.0f},-50",
           stroke="#1c1c22", width=3.2),
        _p(f"M{cx + side * 10.5:.0f},-50 l{side * 4:.0f},-2.5",
           stroke="#1c1c22", width=2.6),
        _p(f"M{cx - 8:.0f},-32 Q{cx:.0f},-30 {cx + 8:.0f},-32",
           stroke="#1c1c22", width=1.6, opacity=0.55),
    ])


def _brows(slug: str, hair: str) -> list[GroupNode]:
    """Three brow sets — the seek hook shows one at a time."""
    return [
        _g(f"brows-neutral-{slug}", [
            _p("M-26,-57 Q-17,-60.5 -8,-57", stroke=hair, width=3.0),
            _p("M8,-57 Q17,-60.5 26,-57", stroke=hair, width=3.0),
        ]),
        _g(f"brows-serious-{slug}", [
            _p("M-26,-54 L-8,-50.5", stroke=hair, width=3.0),
            _p("M8,-50.5 L26,-54", stroke=hair, width=3.0),
        ], opacity=0.0),
        _g(f"brows-surprised-{slug}", [
            _p("M-26,-62 Q-17,-66.5 -8,-62", stroke=hair, width=3.0),
            _p("M8,-62 Q17,-66.5 26,-62", stroke=hair, width=3.0),
        ], opacity=0.0),
    ]


#: Mouth states, as same-structure SVG paths so the organ's shape
#: tween accepts them (``_morph_paths`` needs equal segment counts,
#: ops and point counts). The closed curve is a straight line (its
#: control point sits on the line); the smile is the same quad with
#: its control point dropped. The open mouth is a 2-quad lens; the
#: closed lens is degenerate (zero area — invisible) so the same
#: element morphs closed <-> open <-> surprised. The document
#: (movie_animation) builds its mouth layers from these same
#: strings, so the SVG and the document can never disagree.
MOUTH_CURVE_CLOSED = "M-7,-20 Q0,-20 7,-20"
MOUTH_CURVE_SMILE = "M-8,-22 Q0,-13.5 8,-22"
MOUTH_OPEN_CLOSED = "M-7,-20 Q0,-20 7,-20 Q0,-20 -7,-20 Z"
MOUTH_OPEN_OPEN = "M-5,-21 Q0,-11 5,-21 Q0,-25 -5,-21 Z"
MOUTH_OPEN_SURPRISED = "M-6,-18 Q0,-12 6,-18 Q0,-24 -6,-18 Z"


def _mouths(slug: str) -> list[GroupNode]:
    """Two mouths, both shape-tweened — the seek hook sets their path
    ``d`` and opacity per frame from the motion table, it never swaps
    them. The two paths in each element share one structure (the
    organ's shape tween needs equal segments), so the curve morphs
    closed <-> smile and the open lens morphs closed <-> open <->
    surprised: the closed curve is a straight line (its control
    point sits on the line), the closed lens is degenerate (zero
    area — invisible). The tongue rides inside the open group, so
    it fades with the lens. Brows stay opacity-swapped — they are
    three separate shapes, not a morph.
    """
    return [
        _p(MOUTH_CURVE_CLOSED, stroke="#5a2d20", width=2.8,
           node_id=f"mouth-curve-{slug}"),
        _g(f"mouth-open-{slug}", [
            _p(MOUTH_OPEN_CLOSED, fill="#7a1f1f",
               node_id=f"mouth-open-path-{slug}"),
            _e(0.0, -15.5, 3.0, 2.2, fill="#c25a5a",
               node_id=f"mouth-tongue-{slug}"),
        ], opacity=0.0),
    ]


def _hair(slug: str, hair: str, hair_dark: str, hair_light: str,
          style: str) -> tuple[GroupNode, GroupNode]:
    """Hair in two layers: back (behind the head, to the shoulders)
    and front (fringe + side locks + top volume, over the face).

    Head-local coords: neck joint (0, 0), face centre (0, -40),
    chin (0, -10), skull top (0, -70).
    """
    long = style == "long"
    bottom = 16.0 if long else 8.0
    back = _g(f"hair-back-{slug}", [
        _p(f"M-32,-70 C-37,-30 -31,-2 -25,{bottom:.0f} "
           f"L-17,4 L-9,{bottom:.0f} L-1,4 L7,{bottom:.0f} "
           f"L15,4 L23,{bottom:.0f} L29,-2 C35,-30 37,-30 32,-70 "
           f"C20,-80 -20,-80 -32,-70 Z", fill=hair_dark),
        _p("M-30,-68 C-32,-40 -30,-16 -26,2 L-22,2 C-26,-18 -27,-42 "
           "-25,-64 Z", fill=hair, opacity=0.7),
        _p("M30,-68 C32,-40 30,-16 26,2 L22,2 C26,-18 27,-42 25,-64 Z",
           fill=hair, opacity=0.7),
    ])
    fringe = [
        _p("M-30,-58 C-33,-74 -18,-82 0,-82 C18,-82 33,-74 30,-58 "
           "C28,-50 24,-46 20,-50 C22,-58 18,-64 12,-62 "
           "C10,-68 -4,-68 -8,-63 C-14,-67 -20,-62 -18,-54 "
           "C-22,-48 -28,-50 -30,-58 Z", fill=hair),
        _p("M-24,-76 C-14,-80 14,-80 24,-76 C16,-70 -16,-70 -24,-76 Z",
           fill=hair_light, opacity=0.8),
        _p("M-30,-60 L-26,-18 L-20,-52 Z", fill=hair),
        _p("M30,-60 L26,-18 L20,-52 Z", fill=hair),
        _p("M-8,-64 L-4,-50 L0,-64 Z", fill=hair_dark, opacity=0.6),
        _p("M8,-64 L12,-50 L16,-64 Z", fill=hair_dark, opacity=0.6),
    ]
    if style == "bun":
        fringe.append(_c(0.0, -84.0, 13.0, fill=hair))
        fringe.append(_c(0.0, -84.0, 13.0, fill=hair_light, opacity=0.35))
    front = _g(f"hair-front-{slug}", fringe)
    return back, front


def _head(slug: str, *, skin: str, skin_shade: str, hair: str,
          hair_dark: str, hair_light: str, hair_style: str,
          iris: str) -> GroupNode:
    """The head — face, ears, neck, eyes, brows, mouths, hair.

    Head-local coords: neck joint (0, 0); the group sits at
    (0, -262) in figure coords. Light comes from the right, so the
    cel shade falls on the face's left side.
    """
    back, front = _hair(slug, hair, hair_dark, hair_light, hair_style)
    return _g(f"head-{slug}", [
        back,
        # Neck + shadow under the chin — a thin ellipse tucked right
        # under the jaw (it sits on the neck top, never across it).
        _p("M-9,-6 L9,-6 L9,14 L-9,14 Z", fill=skin),
        _e(0.0, -4.0, 8.0, 2.5, fill="#000000", opacity=0.18),
        # Face: tapered anime jaw, pointed chin.
        _p("M-24,-64 C-28,-48 -27,-28 -19,-15 C-13,-7 -6,-5 0,-5 "
           "C6,-5 13,-7 19,-15 C27,-28 28,-48 24,-64 "
           "C14,-70 -14,-70 -24,-64 Z", fill=skin),
        # Cel shade on the left side (light is from the right).
        _p("M-24,-60 C-27,-44 -26,-28 -19,-15 C-14,-8 -7,-6 0,-6 "
           "L0,-66 L-16,-68 Z", fill=skin_shade, opacity=0.55),
        # Ears.
        _e(-26.5, -40.0, 3.5, 6.0, fill=skin),
        _e(26.5, -40.0, 3.5, 6.0, fill=skin),
        # Blush.
        _e(-19.0, -28.0, 4.5, 2.6, fill="#e88a7a", opacity=0.35),
        _e(19.0, -28.0, 4.5, 2.6, fill="#e88a7a", opacity=0.35),
        # Nose — one short line, anime style.
        _p("M1,-31 Q4,-27 1,-25", stroke=skin_shade, width=2.0,
           opacity=0.7),
        _eye(slug, -1, iris),
        _eye(slug, 1, iris),
        *_brows(slug, hair),
        *_mouths(slug),
        # Rim light on the lit (right) edge of the face.
        _p("M24,-60 C27,-46 26,-30 20,-17", stroke="#fff2cc",
           width=2.0, opacity=0.55),
        front,
    ], transform=Affine.translate(*RIG["head"]))


def _torso(slug: str, *, shirt: str, shirt_dark: str,
           shirt_shade: str) -> GroupNode:
    """The torso — tapered shirt, collar, folds, sleeves.

    Torso-local coords: hips (0, 0), shoulders (0, -104).
    """
    return _g(f"torso-{slug}", [
        # Shirt: shoulders wide, waist narrow, hips out again.
        _p("M-46,-104 C-48,-90 -42,-80 -36,-72 L-32,-40 L-36,0 "
           "L36,0 L32,-40 L36,-72 L42,-80 L48,-90 L46,-104 "
           "C26,-110 -26,-110 -46,-104 Z", fill=shirt),
        # Cel shade on the left side.
        _p("M-46,-104 C-48,-90 -42,-80 -36,-72 L-32,-40 L-36,0 "
           "L-24,0 L-26,-40 L-30,-72 L-36,-82 L-42,-92 Z",
           fill=shirt_shade, opacity=0.5),
        # Collar + V-neck.
        _p("M-13,-104 L0,-88 L13,-104 L7,-104 L0,-95 L-7,-104 Z",
           fill="#f5f5f5", opacity=0.95),
        _p("M-13,-104 L0,-88 L-7,-104 Z", fill=shirt_dark, opacity=0.4),
        _p("M13,-104 L0,-88 L7,-104 Z", fill=shirt_dark, opacity=0.4),
        # Folds.
        _p("M-18,-60 Q-14,-30 -18,-6", stroke=shirt_dark, width=2.0,
           opacity=0.35),
        _p("M12,-70 Q16,-40 12,-8", stroke=shirt_dark, width=2.0,
           opacity=0.35),
        # Short sleeves at the shoulders.
        _p("M-46,-104 L-60,-90 L-54,-68 L-40,-78 Z", fill=shirt),
        _p("M46,-104 L60,-90 L54,-68 L40,-78 Z", fill=shirt),
        # Hem.
        _p("M-36,0 L36,0", stroke=shirt_dark, width=2.0, opacity=0.5),
        # Rim light on the lit (right) shoulder edge.
        _p("M46,-102 C48,-90 43,-80 39,-72", stroke="#fff2cc",
           width=2.0, opacity=0.5),
    ], transform=Affine.translate(*RIG["torso"]))


def _arm(slug: str, side: int, *, shirt: str, shirt_shade: str,
         skin: str) -> GroupNode:
    """One arm — upper (shoulder -> elbow) with a nested forearm
    (elbow -> wrist) and hand. Long sleeves; the hand is skin.

    Upper-local coords: shoulder (0, 0), elbow (0, 52).
    Forearm-local: elbow (0, 0), wrist (0, 48), hand to (0, 64).
    """
    tag = "l" if side < 0 else "r"
    fore = _g(f"arm-{tag}-fore-{slug}", [
        _p("M-7,0 C-8,16 -7,32 -5,48 L5,48 C7,32 8,16 7,0 Z",
           fill=shirt),
        _p("M-7,0 C-8,16 -7,32 -5,48 L-2,48 C-4,32 -4,16 -3,0 Z",
           fill=shirt_shade, opacity=0.45),
        # Hand: palm + fingers.
        _e(0.0, 55.0, 7.0, 8.5, fill=skin),
        _p("M-5,60 L-5,66 M-1.5,61 L-1.5,67 M2,61 L2,67 M5.5,60 L5.5,65",
           stroke=_shade(skin, 0.75), width=1.4),
        _p("M-6,52 Q-12,56 -10,60", stroke=skin, width=3.0),
    ], transform=Affine.translate(*RIG[f"arm-{tag}-fore"]))
    upper = _g(f"arm-{tag}-upper-{slug}", [
        _p("M-8,0 C-9,18 -8,36 -6,52 L6,52 C8,36 9,18 8,0 Z",
           fill=shirt),
        _p("M-8,0 C-9,18 -8,36 -6,52 L-2,52 C-4,36 -4,18 -3,0 Z",
           fill=shirt_shade, opacity=0.45),
        fore,
    ], transform=Affine.translate(*RIG[f"arm-{tag}-upper"]))
    return upper


def _leg(slug: str, side: int, *, trousers: str, trousers_shade: str,
         shoe: str) -> GroupNode:
    """One leg — thigh (hip -> knee) with a nested shin (knee ->
    ankle) and shoe. Thigh-local: hip (0, 0), knee (0, 72).
    Shin-local: knee (0, 0), ankle (0, 70)."""
    tag = "l" if side < 0 else "r"
    shin = _g(f"leg-{tag}-shin-{slug}", [
        _p("M-9,0 C-10,24 -9,48 -7,70 L7,70 C9,48 10,24 9,0 Z",
           fill=trousers),
        _p("M-9,0 C-10,24 -9,48 -7,70 L-2,70 C-4,48 -4,24 -3,0 Z",
           fill=trousers_shade, opacity=0.45),
        # Crease.
        _p("M0,4 L0,64", stroke=trousers_shade, width=1.6,
           opacity=0.4),
        # Shoe, pointing in the facing direction (+x).
        _p("M-9,64 L-9,72 L20,72 C25,72 25,66 20,64 L8,60 L-6,60 Z",
           fill=shoe),
        _p("M-9,72 L20,72", stroke="#000000", width=1.6,
           opacity=0.5),
    ], transform=Affine.translate(*RIG[f"leg-{tag}-shin"]))
    thigh = _g(f"leg-{tag}-thigh-{slug}", [
        _p("M-11,0 C-12,24 -11,48 -9,72 L9,72 C11,48 12,24 11,0 Z",
           fill=trousers),
        _p("M-11,0 C-12,24 -11,48 -9,72 L-2,72 C-4,48 -4,24 -3,0 Z",
           fill=trousers_shade, opacity=0.45),
        shin,
    ], transform=Affine.translate(*RIG[f"leg-{tag}-thigh"]))
    return thigh


def anime_character_svg(cast: dict[str, Any], *,
                        ground_y: float = 560.0) -> str:
    """One anime character as SVG — a VectorDocument serialised with
    its part ids intact, ready for the scene page's seek hook.

    ``cast`` is a cast dict (``name`` + looks — see
    :func:`movie_characters_for`); the slug comes from the name.
    NO name tag: the caption bar already names the speaker.
    """
    from .movie_scenes import _slug

    slug = _slug(str(cast.get("name", "char")))
    skin = str(cast.get("skin") or "#e8b98a")
    hair = str(cast.get("hair") or "#1c1c22")
    hair_style = str(cast.get("hair_style") or "short")
    shirt = str(cast.get("shirt") or "#3a7d8c")
    trousers = str(cast.get("trousers") or "#1c1c22")
    facing = str(cast.get("facing") or "right").strip().lower()
    x = float(cast.get("x") or 640.0)
    skin_shade = _shade(skin, 0.82)
    hair_dark = _shade(hair, 0.65)
    hair_light = _shade(hair, 1.45)
    shirt_dark = _shade(shirt, 0.7)
    shirt_shade = _shade(shirt, 0.8)
    trousers_shade = _shade(trousers, 0.75)
    iris = _iris_for(slug)
    shoe = "#241f1c"
    body = _g(f"body-{slug}", [
        # Ground shadow — light from the right, shadow stretches left.
        _e(-32.0, 4.0, 74.0, 8.0, fill="#000000", opacity=0.26),
        _e(-20.0, 4.0, 50.0, 6.0, fill="#000000", opacity=0.18),
        _leg(slug, -1, trousers=trousers,
             trousers_shade=trousers_shade, shoe=shoe),
        _leg(slug, 1, trousers=trousers,
             trousers_shade=trousers_shade, shoe=shoe),
        _torso(slug, shirt=shirt, shirt_dark=shirt_dark,
               shirt_shade=shirt_shade),
        _arm(slug, -1, shirt=shirt, shirt_shade=shirt_shade,
             skin=skin),
        _arm(slug, 1, shirt=shirt, shirt_shade=shirt_shade,
             skin=skin),
        _head(slug, skin=skin, skin_shade=skin_shade, hair=hair,
              hair_dark=hair_dark, hair_light=hair_light,
              hair_style=hair_style, iris=iris),
    ], transform=(Affine.scale(-1.0, 1.0)
                  if facing == "left" else Affine.identity()))
    char = _g(f"char-{slug}", [body],
              transform=Affine.translate(x, ground_y))
    doc = VectorDocument.blank(1280.0, 720.0)
    doc.layers.append(Layer(name=f"char-{slug}", children=[char]))
    inner = _extract_group(serialize_svg(doc), f"char-{slug}")
    return inner


def _extract_group(svg_bytes: bytes, group_id: str) -> str:
    """The serialised document's one group, as an SVG string —
    the scene page embeds groups, not whole documents."""
    import xml.etree.ElementTree as ET

    root = ET.fromstring(svg_bytes)
    ns = "{http://www.w3.org/2000/svg}"
    for el in root.iter(f"{ns}g"):
        if el.get("id") == group_id:
            return ET.tostring(el, encoding="unicode")
    raise ValueError(f"anime character group {group_id!r} did not "
                     "survive serialisation")
