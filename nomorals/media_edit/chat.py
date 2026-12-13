"""``/imgedit`` — the chat front door over the media-edit op library.

Pure (transport-free) parsing + running: a tail string and a photo path
in, an op chain and a fresh edited file out. The runtime handler in
``nomorals/agents/partner/runtime_makers.py`` owns the live wiring
(photo resolution, media send); this module owns the verbs so they are
testable without a runtime.

Verbs (all reuse ``nomorals.media_edit.images`` / ``studio`` ops — no
second op library):

- ``filter <name>`` — a studio preset, or the plain-English aliases
  grayscale / sepia / invert / blur / sharpen / duotone
- ``crop [square|16:9|4:3|9:16|WxH]`` — aspect crop, square by default
- ``resize <WxH>`` / ``resize <N>`` — exact box, or fit inside NxN
- ``rotate <deg>|left|right`` / ``flip [h|v]``
- ``blur [radius]`` / ``sharpen`` / ``invert`` / ``sepia`` / ``duotone``
- ``text [top|bottom] <words>`` — overlay text, bottom by default
- ``watermark <words>`` — semi-transparent text mark; a path to an
  existing logo file instead stamps that logo (``op_watermark``)
- ``meme <top> | <bottom>`` — a meme from the user's own photo
  (``op_meme``; the existing ``/meme`` command only *fetches* memes)
- ``<free text>`` — natural language via ``parse_instruction``:
  "make it black and white and crop square" works in chat

WhatsApp cannot edit media in place (``supports_media_edit=False``),
so the edited photo is always delivered as a fresh media send — this
module only produces the file; the handler sends it.

AI re-imagining ("make a bird sit on the tree") parses to the
``generative_edit`` op, which needs a configured generative backend
the chat path does not wire up — it is refused here with a plain
explanation instead of failing deep inside the op chain. Background
removal ("remove the background") goes through ``bg_remove_v2`` and
keeps its honest behaviour: without rembg installed it raises the
segmentation error (with the self-provisioning path), never a silent
chroma-key downgrade.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .images import MediaEditError, edit_image
from .intent import AmbiguousInstructionError, parse_instruction
from . import studio as _studio  # noqa: F401  (registers filter/grade/... ops)

#: WhatsApp's per-file cap — an edited photo over this is flagged, not
#: silently handed to a send that will fail.
WHATSAPP_MAX_BYTES = 16 * 1024 * 1024

#: Studio presets (from ``studio.FILTER_PRESETS``) plus the plain-English
#: aliases users actually type. Alias value: the op chain it expands to.
FILTER_ALIASES: dict[str, list[dict[str, Any]]] = {
    "grayscale": [{"op": "enhance", "grayscale": True}],
    "black-and-white": [{"op": "enhance", "grayscale": True}],
    "bw": [{"op": "enhance", "grayscale": True}],
    "sepia": [{"op": "duotone", "dark": "#3a2410", "light": "#f2e3c6"}],
    "invert": [{"op": "invert"}],
    "negative": [{"op": "invert"}],
    "blur": [{"op": "blur", "radius": 2.0}],
    "sharpen": [{"op": "enhance", "sharpness": 1.8}],
    "duotone": [{"op": "duotone"}],
}

FILTER_NAMES: list[str] = sorted(
    set(_studio.FILTER_PRESETS) | set(FILTER_ALIASES))

IMGEDIT_USAGE = (
    "imgedit — edit a photo: reply to it, or send it with /imgedit "
    "as the caption.\n"
    "/imgedit filter <name> — " + ", ".join(FILTER_NAMES) + "\n"
    "/imgedit crop [square|16:9|4:3|9:16|WxH]\n"
    "/imgedit resize <WxH> — or /imgedit resize <N> (fit inside NxN)\n"
    "/imgedit rotate <degrees>|left|right\n"
    "/imgedit flip [h|v]\n"
    "/imgedit blur [radius] · /imgedit sharpen · /imgedit invert · "
    "/imgedit sepia · /imgedit duotone\n"
    "/imgedit text [top|bottom] <words>\n"
    "/imgedit watermark <words> — or a logo file path\n"
    "/imgedit meme <top text> | <bottom text>\n"
    "/imgedit <free text> — e.g. make it black and white and crop square\n"
    "the edited photo comes back as a fresh picture — WhatsApp can't "
    "edit media in place."
)

#: aspect words users type -> the crop aspect they mean.
_ASPECT_WORDS = {
    "square": "1:1", "1:1": "1:1",
    "16:9": "16:9", "widescreen": "16:9",
    "9:16": "9:16", "portrait": "9:16", "story": "9:16",
    "4:3": "4:3", "3:4": "3:4", "3:2": "3:2", "2:3": "2:3",
    "21:9": "21:9", "5:4": "5:4", "4:5": "4:5",
}


class ImgeditError(MediaEditError):
    """Bad tail / unparseable instruction — the message is chat-ready."""


def _aspect_arg(arg: str) -> str:
    """'square' / '16:9' / '800x600' -> a crop aspect like '1:1'."""
    arg = (arg or "").strip().lower()
    if arg in _ASPECT_WORDS:
        return _ASPECT_WORDS[arg]
    m = re.fullmatch(r"(\d+)\s*x\s*(\d+)", arg)
    if m:
        return f"{m.group(1)}:{m.group(2)}"
    raise ImgeditError(
        f"can't crop to {arg!r} — try square, 16:9, 4:3, 9:16 or WxH.\n"
        + IMGEDIT_USAGE)


def _filter_ops(name: str) -> list[dict[str, Any]]:
    key = (name or "").strip().lower().replace(" ", "-").replace("_", "-")
    if key in FILTER_ALIASES:
        return [dict(o) for o in FILTER_ALIASES[key]]
    if key in _studio.FILTER_PRESETS:
        return [{"op": "filter", "preset": key, "strength": 1.0}]
    raise ImgeditError(
        f"no filter called {name!r} — try one of: "
        + ", ".join(FILTER_NAMES))


def parse_imgedit_tail(tail: str) -> dict[str, Any]:
    """Tail -> ``{"ops": [...], "summary": str}``. Raises ImgeditError
    with a chat-ready message (usage included) on bad input."""
    tail = (tail or "").strip()
    if not tail:
        raise ImgeditError(IMGEDIT_USAGE)
    words = tail.split(None, 1)
    verb = words[0].lower()
    rest = words[1].strip() if len(words) > 1 else ""

    if verb in ("help", "?"):
        raise ImgeditError(IMGEDIT_USAGE)

    if verb == "filter":
        if not rest:
            raise ImgeditError(
                "which filter? e.g. /imgedit filter vintage\n"
                "filters: " + ", ".join(FILTER_NAMES))
        return {"ops": _filter_ops(rest.split()[0]),
                "summary": f"filter: {rest.split()[0].lower()}"}

    if verb == "crop":
        # An unparseable crop arg ("crop it square") falls through to
        # the NL path below instead of erroring here — the intent
        # parser understands it; gibberish still ends in the usage.
        try:
            aspect = _aspect_arg(rest) if rest else "1:1"
        except ImgeditError:
            aspect = None
        if aspect is not None:
            return {"ops": [{"op": "crop", "aspect": aspect,
                             "anchor": "center"}],
                    "summary": f"crop to {aspect}"}

    if verb == "resize":
        m = re.fullmatch(r"(\d+)\s*x\s*(\d+)", rest)
        if m:
            w, h = int(m.group(1)), int(m.group(2))
            return {"ops": [{"op": "resize", "width": w, "height": h,
                             "mode": "exact"}],
                    "summary": f"resize to {w}x{h}"}
        if rest.isdigit():
            n = int(rest)
            return {"ops": [{"op": "resize", "width": n, "height": n,
                             "mode": "fit"}],
                    "summary": f"resize to fit {n}x{n}"}
        # Unparseable ("resize banana", "resize it to 800") -> NL
        # below; the intent parser takes "resize to …", gibberish
        # still ends in the usage.
        if rest:
            pass
        else:
            raise ImgeditError(
                "resize needs WxH or one number — e.g. /imgedit resize "
                "800x600 or /imgedit resize 1080")

    if verb == "rotate":
        if rest.lower() in ("left",):
            return {"ops": [{"op": "rotate", "angle": 90.0}],
                    "summary": "rotate 90° left"}
        if rest.lower() in ("right",):
            return {"ops": [{"op": "rotate", "angle": -90.0}],
                    "summary": "rotate 90° right"}
        m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:deg(?:rees)?)?",
                         rest.strip())
        if m:
            angle = float(m.group(1))
            return {"ops": [{"op": "rotate", "angle": angle}],
                    "summary": f"rotate {angle:g}°"}
        if rest:
            pass  # "rotate it" etc. -> NL below
        else:
            raise ImgeditError(
                "rotate needs degrees — e.g. /imgedit rotate 90, "
                "/imgedit rotate left")

    if verb == "flip":
        direction = (rest or "horizontal").strip().lower()
        if direction in ("h", "horizontal", "left-right", "it", ""):
            return {"ops": [{"op": "flip", "direction": "horizontal"}],
                    "summary": "flip horizontal"}
        if direction in ("v", "vertical", "up-down"):
            return {"ops": [{"op": "flip", "direction": "vertical"}],
                    "summary": "flip vertical"}
        # Anything else ("flip the image") -> NL below.

    if verb == "blur":
        radius: float | None = None
        if not rest:
            radius = 2.0
        else:
            try:
                radius = float(rest.split()[0])
            except ValueError:
                radius = None  # "blur it" -> NL below
        if radius is not None:
            return {"ops": [{"op": "blur", "radius": radius}],
                    "summary": f"blur {radius:g}"}

    if verb == "sharpen":
        return {"ops": [{"op": "enhance", "sharpness": 1.8}],
                "summary": "sharpen"}

    if verb == "invert":
        return {"ops": [{"op": "invert"}], "summary": "invert colours"}

    if verb == "sepia":
        return {"ops": [{"op": "duotone", "dark": "#3a2410",
                         "light": "#f2e3c6"}],
                "summary": "sepia tone"}

    if verb == "duotone":
        return {"ops": [{"op": "duotone"}], "summary": "duotone grade"}

    if verb == "text":
        position = "bottom"
        body = rest
        first, _, remainder = rest.partition(" ")
        if first.lower() in ("top", "bottom"):
            position, body = first.lower(), remainder.strip()
        if not body:
            raise ImgeditError(
                "text needs words — e.g. /imgedit text top hello there")
        return {"ops": [{"op": "annotate_text", "text": body,
                         "position": position}],
                "summary": f"text ({position}): {body!r}"}

    if verb == "watermark":
        if not rest:
            raise ImgeditError(
                "watermark needs words — e.g. /imgedit watermark my name\n"
                "or a logo file: /imgedit watermark /path/to/logo.png")
        candidate = Path(rest)
        if candidate.is_file():
            return {"ops": [{"op": "watermark", "logo": str(candidate)}],
                    "summary": f"watermark with {candidate.name}"}
        return {"ops": [{"op": "watermark_text", "text": rest}],
                "summary": f"watermark: {rest!r}"}

    if verb == "meme":
        if not rest:
            raise ImgeditError(
                "meme needs text — e.g. /imgedit meme when the code "
                "works | first try")
        top, sep, bottom = rest.partition("|")
        top, bottom = top.strip(), bottom.strip()
        if not sep and not top:
            raise ImgeditError(
                "meme needs text — e.g. /imgedit meme top words | "
                "bottom words")
        return {"ops": [{"op": "meme", "top": top, "bottom": bottom}],
                "summary": f"meme: {top!r} / {bottom!r}"}

    # -- free text: the natural-language path -------------------------
    try:
        intent = parse_instruction(tail, kind="image")
    except AmbiguousInstructionError as exc:
        raise ImgeditError(
            f"couldn't work out that edit ({exc})\n{IMGEDIT_USAGE}") \
            from exc
    if intent.kind != "image":
        raise ImgeditError(
            f"that one is a {intent.kind} edit — /imgedit works on "
            f"photos.\n{IMGEDIT_USAGE}")
    if any(o.get("op") == "generative_edit" for o in intent.ops):
        raise ImgeditError(
            "that's an AI re-imagining ('make a bird sit on the tree') "
            "and /imgedit can't do those in chat yet — it does "
            "mechanical edits: crop, resize, rotate, filters, text, "
            "watermark, meme. Try e.g. /imgedit filter vintage, or "
            "say it as a plain edit: 'make it square'.")
    return {"ops": list(intent.ops), "summary": intent.summary}


def run_imgedit(src: str | Path, tail: str, *,
                out_dir: str | Path | None = None,
                suffix: str = "imgedit") -> dict[str, Any]:
    """Run ``tail`` on the photo at ``src``; write a NEW file.

    Returns the ``edit_image`` dict plus ``summary`` and a plain-text
    ``caption`` for the send. The source photo is never touched.
    Raises :class:`ImgeditError` / :class:`MediaEditError` with
    chat-ready messages — including the honest rembg error when a
    background removal is asked for and rembg is not installed.
    """
    src_p = Path(src)
    if not src_p.exists():
        raise ImgeditError(f"no such photo: {src}")
    parsed = parse_imgedit_tail(tail)
    try:
        result = edit_image(src_p, parsed["ops"], out_dir=out_dir,
                            suffix=suffix)
    except MediaEditError:
        raise
    except Exception as exc:  # noqa: BLE001 - the segmentation organ's
        # SegmentationError is a plain Exception, not a MediaEditError,
        # but its message is already chat-ready ("background removal
        # needs rembg: pip install rembg …") — re-raise it as an
        # ImgeditError so the chat handler's MediaEditError catch
        # sees it instead of crashing the room.
        from .segment import SegmentationError
        if isinstance(exc, SegmentationError):
            raise ImgeditError(str(exc)) from exc
        raise
    caption = f"edited — {parsed['summary']}"
    result["summary"] = parsed["summary"]
    result["caption"] = caption
    result["whatsapp_oversize"] = bool(
        result.get("bytes", 0) > WHATSAPP_MAX_BYTES)
    if result["whatsapp_oversize"]:
        result["caption"] += (" (over WhatsApp's 16 MB file cap — "
                              "try /imgedit resize 1080 first)")
    return result
