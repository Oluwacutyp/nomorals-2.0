"""Render → perceive → understand: the brain's headless 3D loop.

Devon renders a 3D diagram of something she is reasoning about
— no visible window — looks at the render, and uses what she
sees to reason further. The loop has two perception rungs:

1. **Structural perception** (always available, deterministic):
   the rendered PNG is measured — size, background, dominant
   colours, how much of the frame is not background — and the
   rasterizer's own projected object boxes are turned into
   spatial sentences ("the gold box sits centre, above the dark
   plane; the blue sphere is left of it"). This rung reads the
   render, not the spec: an object the camera cannot see is
   reported as not visible, even though the spec lists it.
2. **Vision-model description** (when a vision provider is
   wired): the same PNG goes to the ``vision`` tool's describe
   path and the model's words join the understanding. When no
   provider is configured the loop says so and keeps the
   structural rung — it never invents a description.

``vision_describe`` is a caller-supplied callable
``(png_bytes, prompt) -> str``; the brain tool wires it to the
real vision path, the CLI/chat surfaces pass ``None``. Errors
from the callable are caught and reported as
``vision: {available: False, reason}`` — a missing model is a
fact, not a crash.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

__all__ = [
    "analyse_png",
    "spatial_notes",
    "understand_scene",
]

_VISION_PROMPT = (
    "Describe this 3D diagram render: what objects are visible, "
    "their colours, their relative positions (left/right, "
    "above/below, in front/behind), and what the arrangement "
    "shows. Say plainly if an object you would expect is missing."
)


def _hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"#{r:02X}{g:02X}{b:02X}"


#: Hex colours the brain authors most, by name — so the
#: understanding reads "the gold box", not "the #FFCC33 box".
#: Unknown colours stay hex; nothing is guessed.
_COLOUR_NAMES: dict[str, str] = {
    "#FFCC33": "gold",
    "#38BDF8": "blue",
    "#F472B6": "pink",
    "#A3E635": "lime green",
    "#FBBF24": "amber",
    "#A78BFA": "purple",
    "#FB923C": "orange",
    "#F8FAFC": "white",
    "#0F172A": "dark navy",
    "#1C1C28": "dark",
    "#101018": "dark",
    "#22C55E": "green",
    "#EF4444": "red",
    "#94A3B8": "grey",
}


def _colour_name(value: str) -> str:
    return _COLOUR_NAMES.get((value or "").upper(), value or "")


def analyse_png(path: str | Path) -> dict[str, Any]:
    """Measure a rendered PNG — the pixel facts, no model needed.

    ``background`` is the modal colour of the four corner pixels
    (the frame's backdrop, not the most common colour — a big
    ground plane can outnumber the sky). ``top_colours`` is the
    overall most-common list.
    """
    from PIL import Image

    target = Path(path)
    with Image.open(target) as image:
        image = image.convert("RGB")
        width, height = image.size
        corners = [image.getpixel((0, 0)),
                   image.getpixel((width - 1, 0)),
                   image.getpixel((0, height - 1)),
                   image.getpixel((width - 1, height - 1))]
        counts = Counter(image.getdata())
    total = width * height
    background = Counter(corners).most_common(1)[0][0]
    bg_count = counts.get(background, 0)
    top = [{"color": _hex(rgb), "pixels": n,
            "fraction": round(n / total, 3)}
           for rgb, n in counts.most_common(5)]
    return {
        "path": str(target),
        "size": [width, height],
        "background": _hex(background),
        "background_fraction": round(bg_count / total, 3),
        "non_background_fraction": round(1 - bg_count / total, 3),
        "distinct_colours": len(counts),
        "top_colours": top,
    }


def _third(value: float, low: str, mid: str, high: str) -> str:
    if value < 1 / 3:
        return low
    if value > 2 / 3:
        return high
    return mid


def _size_word(fraction: float) -> str:
    if fraction > 0.25:
        return "large"
    if fraction > 0.05:
        return "medium"
    return "small"


def spatial_notes(objects: list[dict[str, Any]]) -> list[str]:
    """Projected object boxes → spatial sentences.

    ``objects`` are the rasterizer's per-object entries (screen
    box in 0..1, mean depth, visible flag). Invisible objects are
    named as such — the loop reports what the render shows.
    """
    notes: list[str] = []
    visible = [o for o in objects if o.get("visible") and o.get("box")]
    for obj in objects:
        name = (f"{_colour_name(obj.get('color', ''))} "
                f"{obj.get('type', 'object')}").strip()
        if not obj.get("visible") or not obj.get("box"):
            notes.append(f"the {name} is in the spec but not "
                         "visible in the render")
            continue
        box = obj["box"]
        cx = (box[0] + box[2]) / 2
        cy = (box[1] + box[3]) / 2
        area = (box[2] - box[0]) * (box[3] - box[1])
        notes.append(
            f"the {name} is {_size_word(area)} and sits "
            f"{_third(cx, 'left', 'centre', 'right')} / "
            f"{_third(cy, 'top', 'middle', 'bottom')} "
            f"(screen box {box[0]:.2f},{box[1]:.2f}–"
            f"{box[2]:.2f},{box[3]:.2f})")
    # Pairwise relations between the two most prominent visible
    # objects, ordered front-to-back by mean depth.
    if len(visible) >= 2:
        ordered = sorted(visible, key=lambda o: o.get("mean_depth", 0))
        front, back = ordered[0], ordered[1]
        fa = front["box"]
        ba = back["box"]
        fcx = (fa[0] + fa[2]) / 2
        bcx = (ba[0] + ba[2]) / 2
        fcy = (fa[1] + fa[3]) / 2
        bcy = (ba[1] + ba[3]) / 2
        horizontal = ("left of" if fcx < bcx - 0.05 else
                      "right of" if fcx > bcx + 0.05 else
                      "aligned with")
        vertical = ("above" if fcy < bcy - 0.05 else
                    "below" if fcy > bcy + 0.05 else
                    "level with")
        overlap = (fa[0] < ba[2] and ba[0] < fa[2]
                   and fa[1] < ba[3] and ba[1] < fa[3])
        notes.append(
            f"the {_colour_name(front.get('color', ''))} "
            f"{front.get('type', '')} "
            f"is in front of the {_colour_name(back.get('color', ''))} "
            f"{back.get('type', '')}, {horizontal} it and "
            f"{vertical} it"
            + (" — their screen boxes overlap" if overlap else ""))
    return notes


def understand_scene(spec: dict[str, Any], *, out_dir: str | Path | None = None,
                     engine: str = "auto", t: float = 0.0,
                     size: tuple[int, int] = (1280, 720),
                     question: str = "",
                     vision_describe: Callable[[bytes, str], str] | None = None
                     ) -> dict[str, Any]:
    """Render a 3D scene headlessly, look at it, understand it.

    Returns the render record, the pixel + spatial perception,
    the vision-model description when one could be obtained (and
    the honest reason when it could not), and the composed
    ``understanding`` text — the brain's next reasoning step.
    """
    from .render import render_scene

    record = render_scene(spec, target="chat", out_dir=out_dir,
                          size=size, engine=engine, t=t)
    path = record["path"]
    perception: dict[str, Any] = {
        "pixels": analyse_png(path),
        "objects": record.get("objects_3d", []),
        "spatial": spatial_notes(record.get("objects_3d", [])),
        "notes": record.get("notes", []),
    }
    vision: dict[str, Any] = {"available": False, "text": "",
                              "reason": ""}
    if vision_describe is None:
        vision["reason"] = ("no vision describe callable was "
                            "supplied — structural perception only; "
                            "wire the vision tool to add a model "
                            "description")
    else:
        try:
            data = Path(path).read_bytes()
            prompt = (question.strip() + "\n" + _VISION_PROMPT
                      if question.strip() else _VISION_PROMPT)
            text = vision_describe(data, prompt)
            vision = {"available": True, "text": str(text or "").strip(),
                      "reason": ""}
            if not vision["text"]:
                vision = {"available": False, "text": "",
                          "reason": "the vision model returned no text"}
        except Exception as exc:  # noqa: BLE001 - a missing model
            vision = {"available": False, "text": "",
                      "reason": f"vision describe failed: {exc}"}
    lines = [f"Rendered {record['title'] or 'the 3D scene'} "
             f"headlessly ({record['render_engine']}, "
             f"{size[0]}x{size[1]}"
             f" — {'deterministic' if record['deterministic'] else 'not deterministic'}) "
             f"to {path}."]
    lines.extend(f"- {note}" for note in perception["spatial"])
    pixels = perception["pixels"]
    lines.append(
        f"- The frame is {pixels['background']} background with "
        f"{pixels['non_background_fraction']:.0%} non-background "
        f"pixels in {pixels['distinct_colours']} colours.")
    for note in perception["notes"]:
        lines.append(f"- {note}")
    if vision["available"]:
        lines.append(f"Vision model: {vision['text']}")
    else:
        lines.append(f"Vision model: unavailable — {vision['reason']}")
    return {
        "ok": True,
        "render": record,
        "perception": perception,
        "vision": vision,
        "understanding": "\n".join(lines),
    }
