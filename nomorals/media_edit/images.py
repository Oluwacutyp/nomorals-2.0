"""God-tier image editing engine: Pillow-backed, pure composable ops.

Every transform is a pure function ``Image -> Image`` so op chains stay
predictable and testable. File IO (load/save) is separate from the pixel ops,
and :func:`edit_image` guarantees the original file is never overwritten.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.logging_setup import get_logger

_log = get_logger(__name__)


class MediaEditError(Exception):
    """Raised for any image-edit failure: bad input, bad op, corrupt file."""


# ---------------------------------------------------------------------------
# loading / saving
# ---------------------------------------------------------------------------

def _require_pillow() -> Any:
    try:
        import PIL  # noqa: F401
        from PIL import Image
    except ImportError as exc:
        raise MediaEditError(
            "Pillow is not installed. Install it with: pip install 'Pillow>=10.0' "
            "or: pip install nomorals[media-edit]"
        ) from exc
    return Image


def load_image(source: str | os.PathLike[str] | bytes | bytearray
               | memoryview | Any) -> Any:
    """Load an image with EXIF auto-orientation applied (phone photos).

    ``source`` is a filesystem path, raw image bytes, or a binary
    file-like stream (the chat makers hand over downloaded bytes, not
    paths — Pillow opens all three, so this loader does too).

    No size cap by default; NM_MEDIA_EDIT_MAX_IMAGE_BYTES opts into one
    (0/unset = unlimited, see :mod:`.limits`), and it applies to bytes
    and seekable streams exactly as it does to files."""
    import io

    from .limits import check_file_size, max_image_bytes
    cap = max_image_bytes()
    label: str
    if isinstance(source, (bytes, bytearray, memoryview)):
        data = bytes(source)
        label = f"<{len(data)} image bytes>"
        if cap and len(data) > cap:
            raise MediaEditError(
                f"image bytes are {len(data) / 1e6:.1f}MB, over the "
                f"owner-set {cap / 1e6:.1f}MB image cap (raise it or "
                f"set NM_MEDIA_EDIT_MAX_IMAGE_BYTES=0 for unlimited)")
        source = io.BytesIO(data)
    elif isinstance(source, (str, os.PathLike)):
        label = str(source)
        if Path(source).exists():
            check_file_size(source, cap, kind="image",
                            env_name="NM_MEDIA_EDIT_MAX_IMAGE_BYTES")
    elif hasattr(source, "read"):
        label = "<image stream>"
        if cap:
            # Measure a seekable stream without consuming it; a
            # non-seekable one is read once into memory so the cap
            # still binds and Pillow gets a rewindable buffer.
            try:
                pos = source.tell()
                source.seek(0, io.SEEK_END)
                size = source.tell()
                source.seek(pos)
            except (OSError, ValueError, AttributeError):
                data = source.read()
                if isinstance(data, str):
                    raise MediaEditError(
                        "could not load image <image stream>: stream "
                        "yielded text, not bytes")
                size = len(data)
                source = io.BytesIO(data)
            if size > cap:
                raise MediaEditError(
                    f"image stream is {size / 1e6:.1f}MB, over the "
                    f"owner-set {cap / 1e6:.1f}MB image cap (raise it "
                    f"or set NM_MEDIA_EDIT_MAX_IMAGE_BYTES=0 for "
                    f"unlimited)")
    else:
        raise MediaEditError(
            f"could not load image: expected a path, bytes, or a "
            f"binary stream, got {type(source).__name__}")
    Image = _require_pillow()
    from PIL import ImageOps
    try:
        img = Image.open(source)
        img.load()
    except Exception as exc:
        raise MediaEditError(
            f"could not load image {label}: {exc}") from exc
    img = ImageOps.exif_transpose(img)
    return img


_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF",
}


def _avif_supported() -> bool:
    Image = _require_pillow()
    return "AVIF" in Image.registered_extensions().values()


def save_image(
    img: Any,
    path: str | os.PathLike[str],
    *,
    fmt: str | None = None,
    quality: int = 90,
    strip_metadata: bool = True,
    lossless: bool = False,
) -> Path:
    """Save ``img`` to ``path``. Metadata is stripped by default (privacy).

    ``lossless`` saves WebP without loss (a lossy ``quality`` is
    ignored for WebP then); PNG is lossless already, JPEG/AVIF
    ignore the flag.
    """
    Image = _require_pillow()
    out = Path(path)
    ext = out.suffix.lower()
    if fmt is None:
        if ext == ".avif":
            if not _avif_supported():
                raise MediaEditError(
                    "AVIF output is not supported by this Pillow build; "
                    "use PNG, JPEG, or WebP instead."
                )
            fmt = "AVIF"
        else:
            fmt = _FORMATS.get(ext)
        if fmt is None:
            raise MediaEditError(f"unsupported output format for {out.name!r}")
    save_img = img
    if fmt == "JPEG" and save_img.mode in ("RGBA", "LA", "PA"):
        background = Image.new("RGB", save_img.size, (255, 255, 255))
        background.paste(save_img, mask=save_img.split()[-1])
        save_img = background
    elif fmt == "JPEG" and save_img.mode != "RGB":
        save_img = save_img.convert("RGB")
    kwargs: dict[str, Any] = {}
    if fmt in ("JPEG", "WEBP", "AVIF"):
        if fmt == "WEBP" and lossless:
            kwargs["lossless"] = True
        else:
            kwargs["quality"] = quality
    # strip_metadata: simply do not pass exif= — Pillow drops it by default.
    if not strip_metadata:
        exif = img.getexif()
        if exif:
            kwargs["exif"] = exif
    out.parent.mkdir(parents=True, exist_ok=True)
    save_img.save(out, fmt, **kwargs)
    return out


def image_probe(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Return dimensions, format, mode, EXIF summary, and file size."""
    Image = _require_pillow()
    p = Path(path)
    try:
        with Image.open(p) as img:
            img.load()
            exif = img.getexif()
            exif_summary = {
                "tag_count": len(exif),
                "has_gps": any(t in exif for t in (34853,)),
            }
            info = {
                "kind": "image",
                "path": str(p),
                "width": img.width,
                "height": img.height,
                "format": img.format,
                "mode": img.mode,
                "bytes": p.stat().st_size,
                "exif": exif_summary,
            }
    except Exception as exc:
        raise MediaEditError(f"could not probe image {path}: {exc}") from exc
    return info


# ---------------------------------------------------------------------------
# transform ops (pure Image -> Image)
# ---------------------------------------------------------------------------


def _resample(name: str) -> int:
    from PIL import Image
    table = {
        "nearest": Image.Resampling.NEAREST,
        "box": Image.Resampling.BOX,
        "bilinear": Image.Resampling.BILINEAR,
        "hamming": Image.Resampling.HAMMING,
        "bicubic": Image.Resampling.BICUBIC,
        "lanczos": Image.Resampling.LANCZOS,
    }
    try:
        return table[name.lower()]
    except KeyError:
        raise MediaEditError(f"unknown resample filter {name!r}; "
                             f"choose from {sorted(table)}") from None


def op_resize(img: Any, width: int, height: int, *,
              mode: str = "fit", resample: str = "lanczos") -> Any:
    """Resize. mode=fit keeps aspect inside the box; fill covers then crops
    center; exact stretches."""
    if width <= 0 or height <= 0:
        raise MediaEditError("resize dimensions must be positive")
    rs = _resample(resample)
    if mode == "exact":
        return img.resize((width, height), rs)
    if mode == "fit":
        ratio = min(width / img.width, height / img.height)
        return img.resize((max(1, round(img.width * ratio)),
                           max(1, round(img.height * ratio))), rs)
    if mode == "fill":
        ratio = max(width / img.width, height / img.height)
        big = img.resize((max(1, round(img.width * ratio)),
                          max(1, round(img.height * ratio))), rs)
        left = (big.width - width) // 2
        top = (big.height - height) // 2
        return big.crop((left, top, left + width, top + height))
    raise MediaEditError(f"unknown resize mode {mode!r}; use fit/fill/exact")


def _parse_aspect(aspect: str) -> float:
    try:
        w, h = aspect.replace(":", "/").split("/")
        return float(w) / float(h)
    except (ValueError, ZeroDivisionError):
        raise MediaEditError(
            f"bad aspect ratio {aspect!r}; use e.g. '1:1' or '16:9'") from None


# ---------------------------------------------------------------------------
# smart crop: edge | saliency | center (NM_MEDIA_EDIT_SMART_CROP_MODE)
# ---------------------------------------------------------------------------
# "saliency" is a real visual-saliency signal, not edge density renamed:
# OpenCV-contrib StaticSaliencySpectralResidual when cv2.saliency is
# importable, else a Pillow center-surround map (local contrast vs a
# heavily blurred surround + colour saturation + a light edge term) —
# the classic Itti-style conspicuity combination, no ML model needed.
# "edge" keeps the old FIND_EDGES energy for anyone who prefers it;
# "center" is a centre-Gaussian prior.  smart_crop_info() reports
# honestly which engine served a given box.

_SALIENCY_GRID = 128  # analysis grid (long side); scoring is integral-image


def _saliency_engine() -> str:
    try:
        import cv2
        if hasattr(cv2, "saliency"):
            return "opencv-spectral-residual"
    except Exception:  # noqa: BLE001 - optional dep probe
        pass
    return "pillow-center-surround"


def saliency_map(img: Any, mode: str | None = None) -> tuple[Any, str]:
    """(grayscale saliency image on the analysis grid, engine name)."""
    from PIL import Image, ImageChops, ImageEnhance, ImageFilter

    from .limits import smart_crop_mode
    mode = smart_crop_mode(mode)
    w, h = img.width, img.height
    scale = _SALIENCY_GRID / max(w, h)
    gw, gh = max(8, round(w * scale)), max(8, round(h * scale))
    small = img.convert("RGB").resize((gw, gh))
    if mode == "center":
        import math
        grid = Image.new("L", (gw, gh))
        px = grid.load()
        for y in range(gh):
            for x in range(gw):
                d2 = ((x / gw - 0.5) ** 2 + (y / gh - 0.5) ** 2) / 0.08
                px[x, y] = int(255 * math.exp(-d2))
        return grid, "center-gaussian"
    if mode == "edge":
        return small.convert("L").filter(ImageFilter.FIND_EDGES), "edge-energy"
    # saliency: prefer OpenCV-contrib spectral residual when present.
    try:
        import cv2
        import numpy as np
        if hasattr(cv2, "saliency"):
            arr = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2BGR)
            sal = cv2.saliency.StaticSaliencySpectralResidual_create()
            ok, smap = sal.computeSaliency(arr)
            if ok:
                norm = cv2.normalize(smap, None, 0, 255,
                                     cv2.NORM_MINMAX).astype("uint8")
                return Image.fromarray(norm), "opencv-spectral-residual"
    except Exception as exc:  # noqa: BLE001 - fall back, honestly named
        _log.debug("cv2 saliency unavailable (%s); Pillow map", exc)
    gray = small.convert("L")
    surround = gray.filter(ImageFilter.GaussianBlur(max(2.0, gw / 16.0)))
    contrast = ImageChops.difference(gray, surround)  # center-surround
    saturation = small.convert("HSV").split()[1]
    edges = gray.filter(ImageFilter.FIND_EDGES)
    # conspicuity blend: contrast dominates, saturation next, edges light
    blend = ImageChops.add(
        ImageChops.add(ImageEnhance.Brightness(contrast).enhance(1.6),
                       ImageEnhance.Brightness(saturation).enhance(0.7)),
        ImageEnhance.Brightness(edges).enhance(0.35))
    return blend.filter(ImageFilter.GaussianBlur(1.5)), \
        "pillow-center-surround"


def _best_window(smap: Any, img_w: int, img_h: int,
                 target_w: int, target_h: int) -> tuple[int, int, int, int]:
    """Highest-saliency window of target size via an integral image."""
    gw, gh = smap.width, smap.height
    win_w = min(gw, max(1, round(target_w / img_w * gw)))
    win_h = min(gh, max(1, round(target_h / img_h * gh)))
    px = smap.load()
    integral = [[0.0] * (gw + 1) for _ in range(gh + 1)]
    for y in range(gh):
        row_sum = 0.0
        for x in range(gw):
            row_sum += px[x, y]
            integral[y + 1][x + 1] = integral[y][x + 1] + row_sum
    best, best_xy = -1.0, (0, 0)
    for y in range(gh - win_h + 1):
        for x in range(gw - win_w + 1):
            total = (integral[y + win_h][x + win_w] - integral[y][x + win_w]
                     - integral[y + win_h][x] + integral[y][x])
            # mean, not sum: equal windows, but keeps scores comparable
            score = total / (win_w * win_h)
            if score > best:
                best, best_xy = score, (x, y)
    bx, by = best_xy
    left = min(img_w - target_w, max(0, round(bx / gw * img_w)))
    top = min(img_h - target_h, max(0, round(by / gh * img_h)))
    return left, top, left + target_w, top + target_h


def smart_crop_info(img: Any, target_w: int, target_h: int,
                    mode: str | None = None) -> dict[str, Any]:
    """Crop box + which mode/engine actually produced it (honest)."""
    from .limits import smart_crop_mode
    resolved = smart_crop_mode(mode)
    smap, engine = saliency_map(img, resolved)
    box = _best_window(smap, img.width, img.height, target_w, target_h)
    return {"box": box, "mode": resolved, "engine": engine}


def _smart_crop_box(img: Any, target_w: int, target_h: int,
                    mode: str | None = None) -> tuple[int, int, int, int]:
    """Crop window by edge|saliency|center (default: env or saliency)."""
    return smart_crop_info(img, target_w, target_h, mode)["box"]

def op_crop(img: Any, *,
            box: tuple[int, int, int, int] | None = None,
            aspect: str | None = None,
            anchor: str = "center",
            smart_mode: str | None = None) -> Any:
    """Crop to an explicit box, or to an aspect ratio with an anchor.

    anchors: center, top, bottom, left, right, smart.  ``smart_mode``
    picks the smart signal: edge|saliency|center (default
    NM_MEDIA_EDIT_SMART_CROP_MODE or saliency).
    """
    if box is not None:
        l, t, r, b = (int(v) for v in box)
        if not (0 <= l < r <= img.width and 0 <= t < b <= img.height):
            raise MediaEditError(f"crop box {(l, t, r, b)} outside "
                                 f"{img.width}x{img.height}")
        return img.crop((l, t, r, b))
    if aspect is None:
        raise MediaEditError("crop needs box= or aspect=")
    target_ratio = _parse_aspect(aspect)
    img_ratio = img.width / img.height
    if img_ratio > target_ratio:  # too wide -> cut sides
        target_h = img.height
        target_w = round(target_h * target_ratio)
    else:  # too tall -> cut top/bottom
        target_w = img.width
        target_h = round(target_w / target_ratio)
    target_w, target_h = max(1, target_w), max(1, target_h)
    if anchor == "center":
        left = (img.width - target_w) // 2
        top = (img.height - target_h) // 2
    elif anchor == "top":
        left, top = (img.width - target_w) // 2, 0
    elif anchor == "bottom":
        left, top = (img.width - target_w) // 2, img.height - target_h
    elif anchor == "left":
        left, top = 0, (img.height - target_h) // 2
    elif anchor == "right":
        left, top = img.width - target_w, (img.height - target_h) // 2
    elif anchor == "smart":
        return img.crop(_smart_crop_box(img, target_w, target_h, smart_mode))
    else:
        raise MediaEditError(f"unknown crop anchor {anchor!r}")
    return img.crop((left, top, left + target_w, top + target_h))


def op_rotate(img: Any, angle: float, *, expand: bool = True) -> Any:
    from PIL import Image
    resample = Image.Resampling.BICUBIC
    return img.rotate(angle, resample=resample, expand=expand)


def op_flip(img: Any, direction: str = "horizontal") -> Any:
    from PIL import ImageOps
    if direction == "horizontal":
        return ImageOps.mirror(img)
    if direction == "vertical":
        return ImageOps.flip(img)
    raise MediaEditError(f"unknown flip direction {direction!r}")


def op_blur(img: Any, radius: float = 2.0) -> Any:
    """Gaussian blur. radius=0 is a no-op (returns a copy)."""
    from PIL import ImageFilter
    if radius < 0:
        raise MediaEditError(f"blur radius must be >= 0, got {radius}")
    if radius == 0:
        return img.copy()
    return img.filter(ImageFilter.GaussianBlur(radius))


def op_border(img: Any, width: int = 10, color: str = "black") -> Any:
    """Add a solid-color border/frame around the image."""
    from PIL import ImageOps
    if width < 0:
        raise MediaEditError(f"border width must be >= 0, got {width}")
    if width == 0:
        return img.copy()
    return ImageOps.expand(img, border=int(width), fill=color)


# ---------------------------------------------------------------------------
# enhance ops
# ---------------------------------------------------------------------------

def op_enhance(img: Any, *,
               brightness: float = 1.0,
               contrast: float = 1.0,
               sharpness: float = 1.0,
               color: float = 1.0,
               autocontrast: bool = False,
               grayscale: bool = False) -> Any:
    from PIL import ImageEnhance, ImageOps
    out = img
    if grayscale:
        out = ImageOps.grayscale(out)
    if autocontrast:
        out = ImageOps.autocontrast(out)
    if brightness != 1.0:
        out = ImageEnhance.Brightness(out).enhance(brightness)
    if contrast != 1.0:
        out = ImageEnhance.Contrast(out).enhance(contrast)
    if sharpness != 1.0:
        out = ImageEnhance.Sharpness(out).enhance(sharpness)
    if color != 1.0 and out.mode != "L":
        out = ImageEnhance.Color(out).enhance(color)
    return out


def op_thumbnail(img: Any, size: int = 256) -> Any:
    """Resize-aware thumbnail: downscale in one high-quality step."""
    from PIL import Image
    out = img.copy()
    out.thumbnail((size, size), Image.Resampling.LANCZOS)
    return out


# ---------------------------------------------------------------------------
# annotate ops
# ---------------------------------------------------------------------------

def _load_font(size: int) -> Any:
    """The annotate face through the ONE door: the typography
    service's ``poster`` context policy over the stocked
    registry.  The old private DejaVu path ladder is gone;
    should the registry ever report a total miss, the miss is
    logged by name and Pillow's default carries the
    annotation (this helper has never raised)."""
    from PIL import ImageFont
    try:
        from ..media.typography import get_service, pil_font_for
        return pil_font_for(get_service(), "poster", size,
                            weight=700)
    except Exception as exc:  # noqa: BLE001 - logged miss
        _log.warning("images annotate: stocked library miss "
                     "(%s); annotating in Pillow's default "
                     "face", exc)
        return ImageFont.load_default()


def _text_position(img: Any, text: str, font: Any, position: str,
                   margin: int) -> tuple[int, int]:
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=2)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    if position == "top":
        return (img.width - tw) // 2, margin
    if position == "bottom":
        return (img.width - tw) // 2, img.height - th - margin
    if position == "center":
        return (img.width - tw) // 2, (img.height - th) // 2
    if position == "top-left":
        return margin, margin
    if position == "top-right":
        return img.width - tw - margin, margin
    if position == "bottom-left":
        return margin, img.height - th - margin
    if position == "bottom-right":
        return img.width - tw - margin, img.height - th - margin
    raise MediaEditError(f"unknown text position {position!r}")


# ---------------------------------------------------------------------------
# object locate hook ("circle the <thing>")
# ---------------------------------------------------------------------------

#: An object locator maps (image, description) -> (l, t, r, b) box or None.
#: No locator is bundled (no vision model ships with this package); the
#: tool layer resolves ``locate`` earlier with its own path-based hook,
#: and direct engine users wire one here.
_ObjectLocator = Callable[[Any, str],
                           "tuple[int, int, int, int] | None"]
_object_locators: list[_ObjectLocator] = []


def register_object_locator(fn: _ObjectLocator) -> None:
    """Register a vision object-locator for ``locate=`` annotations.

    ``fn(image, description)`` returns an ``(l, t, r, b)`` box or None.
    Locators run in registration order; the first non-None box wins.
    """
    if not callable(fn):
        raise MediaEditError("object locator must be callable")
    _object_locators.append(fn)


def clear_object_locators() -> None:
    """Remove all registered object locators (mainly for tests)."""
    _object_locators.clear()


def locate_object(img: Any, query: str) -> tuple[int, int, int, int] | None:
    """Resolve ``query`` to an (l, t, r, b) box via registered locators.

    Returns None when nothing is registered or no locator matched —
    callers turn that into a clear MediaEditError, never a silent skip.
    """
    for fn in list(_object_locators):
        try:
            box = fn(img, query)
        except Exception as exc:  # noqa: BLE001 - one bad locator
            _log.warning("object locator %r failed: %s", fn, exc)
            continue
        if box:
            l, t, r, b = (int(v) for v in box)
            if r > l and b > t:
                return (l, t, r, b)
            _log.warning("object locator %r returned degenerate box %r",
                         fn, box)
    return None


def op_annotate_text(img: Any, text: str, *,
                     position: str = "bottom",
                     font_size: int | None = None,
                     color: str = "white",
                     stroke_width: int = 2,
                     stroke_fill: str = "black",
                     margin: int = 20) -> Any:
    from PIL import ImageDraw
    out = img.copy()
    size = font_size or max(16, out.height // 20)
    font = _load_font(size)
    draw = ImageDraw.Draw(out)
    x, y = _text_position(out, text, font, position, margin)
    draw.text((x, y), text, font=font, fill=color,
              stroke_width=stroke_width, stroke_fill=stroke_fill)
    return out


def op_annotate_shape(img: Any, shape: str, *,
                      box: tuple[int, int, int, int] | None = None,
                      locate: str | None = None,
                      outline: str = "red", width: int = 4) -> Any:
    """Draw a rectangle, circle (ellipse), or arrow. ``box`` defaults to a
    centered box covering the middle third.

    ``locate`` names an object ("the login button") instead of a box: it is
    resolved through a locator registered with
    :func:`register_object_locator` (a vision model hook — none is bundled).
    With no locator wired this fails fast with a clear error, never a
    silent no-op or a TypeError."""
    if locate is not None:
        if box is not None:
            raise MediaEditError("annotate_shape takes box= or locate=, "
                                 "not both")
        resolved = locate_object(img, locate)
        if resolved is None:
            raise MediaEditError(
                f"cannot locate {locate!r}: "
                + ("no object locator is registered — wire one with "
                   "nomorals.media_edit.images.register_object_locator(), "
                   "or pass an explicit box= instead."
                   if not _object_locators else
                   f"no registered locator found {locate!r} in the image"))
        box = resolved
    from PIL import ImageDraw
    out = img.copy()
    draw = ImageDraw.Draw(out)
    if box is None:
        w, h = out.width // 3, out.height // 3
        box = ((out.width - w) // 2, (out.height - h) // 2,
               (out.width + w) // 2, (out.height + h) // 2)
    l, t, r, b = (int(v) for v in box)
    if shape in ("rectangle", "rect"):
        draw.rectangle([l, t, r, b], outline=outline, width=width)
    elif shape in ("circle", "ellipse"):
        draw.ellipse([l, t, r, b], outline=outline, width=width)
    elif shape == "arrow":
        # shaft from left-center to right-center with a head
        y = (t + b) // 2
        head = max(width * 3, (r - l) // 6)
        draw.line([l, y, r - head, y], fill=outline, width=width)
        draw.polygon([(r, y), (r - head, y - head // 2),
                      (r - head, y + head // 2)], fill=outline)
    else:
        raise MediaEditError(f"unknown shape {shape!r}; "
                             "use rectangle/circle/arrow")
    return out


# ---------------------------------------------------------------------------
# composite ops
# ---------------------------------------------------------------------------

def _to_rgb(img: Any) -> Any:
    return img.convert("RGB") if img.mode in ("RGBA", "LA", "PA") else img


def op_stack(images: list[Any], *, direction: str = "horizontal",
             bg: str = "black", gap: int = 0) -> Any:
    """Stack images horizontally or vertically, aligned on the long edge."""
    Image = _require_pillow()
    if not images:
        raise MediaEditError("stack needs at least one image")
    imgs = [_to_rgb(i) for i in images]
    if direction == "horizontal":
        h = max(i.height for i in imgs)
        scaled = [op_resize(i, round(i.width * h / i.height), h, mode="exact")
                  if i.height != h else i for i in imgs]
        total_w = sum(i.width for i in scaled) + gap * (len(scaled) - 1)
        canvas = Image.new("RGB", (total_w, h), bg)
        x = 0
        for i in scaled:
            canvas.paste(i, (x, (h - i.height) // 2))
            x += i.width + gap
        return canvas
    if direction == "vertical":
        w = max(i.width for i in imgs)
        scaled = [op_resize(i, w, round(i.height * w / i.width), mode="exact")
                  if i.width != w else i for i in imgs]
        total_h = sum(i.height for i in scaled) + gap * (len(scaled) - 1)
        canvas = Image.new("RGB", (w, total_h), bg)
        y = 0
        for i in scaled:
            canvas.paste(i, ((w - i.width) // 2, y))
            y += i.height + gap
        return canvas
    raise MediaEditError(f"unknown stack direction {direction!r}")


def op_grid(images: list[Any], *, cols: int = 3, bg: str = "black",
            gap: int = 4, cell: int | None = None) -> Any:
    """Contact sheet: uniform cells in a grid."""
    Image = _require_pillow()
    if not images:
        raise MediaEditError("grid needs at least one image")
    if cols <= 0:
        raise MediaEditError("grid cols must be positive")
    cell = cell or 320
    thumbs = [op_resize(_to_rgb(i), cell, cell, mode="fill") for i in images]
    rows = math.ceil(len(thumbs) / cols)
    canvas = Image.new("RGB",
                       (cols * cell + gap * (cols - 1),
                        rows * cell + gap * (rows - 1)), bg)
    for idx, th in enumerate(thumbs):
        r, c = divmod(idx, cols)
        canvas.paste(th, (c * (cell + gap), r * (cell + gap)))
    return canvas


def op_meme(img: Any, *, top: str = "", bottom: str = "",
            color: str = "white") -> Any:
    """Meme-style top/bottom captions with auto-shrinking type."""
    from PIL import ImageDraw
    out = img.copy()
    draw = ImageDraw.Draw(out)
    for text, y_frac in ((top, 0.03), (bottom, 0.97)):
        if not text:
            continue
        size = max(16, out.height // 12)
        font = _load_font(size)
        # shrink until it fits 94% of the width
        while size > 12:
            bbox = draw.textbbox((0, 0), text, font=font, stroke_width=2)
            if bbox[2] - bbox[0] <= out.width * 0.94:
                break
            size -= 2
            font = _load_font(size)
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=2)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = (out.width - tw) // 2
        y = int(out.height * y_frac) if y_frac < 0.5 else int(out.height * y_frac) - th
        draw.text((x, y), text.upper(), font=font, fill=color,
                  stroke_width=max(1, size // 15), stroke_fill="black")
    return out


# ---------------------------------------------------------------------------
# duotone / rounded corners / gradient overlay
# ---------------------------------------------------------------------------

def op_invert(img: Any) -> Any:
    """Invert the colours (photographic negative). RGBA keeps its alpha."""
    from PIL import Image, ImageOps
    if img.mode in ("RGB", "L"):
        return ImageOps.invert(img)
    if img.mode == "RGBA":
        r, g, b, a = img.split()
        inv = ImageOps.invert(Image.merge("RGB", (r, g, b)))
        r2, g2, b2 = inv.split()
        return Image.merge("RGBA", (r2, g2, b2, a))
    return ImageOps.invert(img.convert("RGB"))


def op_watermark_text(img: Any, text: str, *,
                      position: str = "bottom-right",
                      opacity: float = 0.5,
                      margin: int = 20,
                      color: str = "white") -> Any:
    """Text watermark: ``text`` drawn semi-transparent over the image.

    The logo-based :func:`op_watermark` needs an image file; this is the
    text half — what ``/imgedit watermark <words>`` and "add a watermark
    saying …" use. Empty text raises honestly instead of stamping a
    blank mark (the chat handler turns that into "what should it say?").
    """
    if not str(text or "").strip():
        raise MediaEditError(
            "watermark needs words (or a logo file) — "
            "say what the watermark should read")
    from PIL import Image, ImageDraw
    text = str(text)
    size = max(14, img.height // 25)
    font = _load_font(size)
    x, y = _text_position(img, text, font, position, margin)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    alpha = max(0, min(255, round(255 * float(opacity))))
    from PIL import ImageColor
    rgb = ImageColor.getrgb(color)
    draw.text((x, y), text, font=font, fill=(*rgb, alpha),
              stroke_width=2, stroke_fill=(0, 0, 0, alpha))
    out = img.convert("RGBA")
    out.alpha_composite(overlay)
    return out.convert("RGB") if img.mode == "RGB" else out


def op_duotone(img: Any, *, dark: str = "black",
               light: str = "#f5c518") -> Any:
    """Two-tone duotone grade (dark shadows → light highlights).

    The Spotify-album-cover look: luminance is remapped between ``dark``
    and ``light``. Pure Pillow, works on any image.
    """
    Image = _require_pillow()
    from PIL import ImageColor
    base = img.convert("L")
    dr, dg, db = ImageColor.getrgb(dark)
    lr, lg, lb = ImageColor.getrgb(light)
    # PIL RGB point() wants 768 entries: 256 per channel (R block,
    # G block, B block) — NOT interleaved.
    lut: list[int] = []
    for c0, c1 in ((dr, lr), (dg, lg), (db, lb)):
        for i in range(256):
            lut.append(round(c0 + (c1 - c0) * (i / 255.0)))
    return base.convert("RGB").point(lut)


def op_round_corners(img: Any, *, radius: int = 48) -> Any:
    """Round the image corners → RGBA with transparent corners.

    ``radius`` is clamped to half the smallest side. Handy for avatars,
    cards and social crops.
    """
    Image = _require_pillow()
    from PIL import ImageDraw
    radius = max(0, int(radius))
    w, h = img.size
    radius = min(radius, w // 2, h // 2)
    out = img.convert("RGBA")
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
    out.putalpha(mask)
    return out


def op_gradient_overlay(img: Any, *, colors: list[str] | tuple[str, ...] = ("#00000000", "#000000cc"),
                        direction: str = "vertical",
                        opacity: float = 1.0) -> Any:
    """Paint a multi-stop color gradient over the image (RGBA composite).

    ``colors`` are CSS-style hex (alpha allowed: ``#rrggbbaa``);
    ``direction`` is "vertical", "horizontal" or "diagonal". Used for
    cinematic fades, text-legibility scrims and story backgrounds.
    """
    Image = _require_pillow()
    from PIL import ImageColor
    direction = (direction or "vertical").lower()
    if direction not in ("vertical", "horizontal", "diagonal"):
        raise MediaEditError(
            f"unknown gradient direction {direction!r}; use "
            "vertical|horizontal|diagonal")
    if not isinstance(colors, (list, tuple)) or len(colors) < 2:
        raise MediaEditError("gradient_overlay needs at least 2 colors")
    stops = [ImageColor.getrgb(c) for c in colors]
    stops = [s if len(s) == 4 else (*s, 255) for s in stops]
    opacity = max(0.0, min(1.0, float(opacity)))
    w, h = img.size
    grad = Image.new("RGBA", (w, h))
    px = grad.load()
    n = len(stops) - 1
    for y in range(h):
        for x in range(w):
            if direction == "vertical":
                t = y / max(1, h - 1)
            elif direction == "horizontal":
                t = x / max(1, w - 1)
            else:
                t = (x + y) / max(1, w + h - 2)
            seg = min(int(t * n), n - 1)
            f = t * n - seg
            c0, c1 = stops[seg], stops[seg + 1]
            r = round(c0[0] + (c1[0] - c0[0]) * f)
            g = round(c0[1] + (c1[1] - c0[1]) * f)
            b = round(c0[2] + (c1[2] - c0[2]) * f)
            a = round((c0[3] + (c1[3] - c0[3]) * f) * opacity)
            px[x, y] = (r, g, b, a)
    out = img.convert("RGBA")
    out.alpha_composite(grad)
    return out.convert("RGB") if img.mode == "RGB" else out


# ---------------------------------------------------------------------------
# op chain + file-level edit
# ---------------------------------------------------------------------------

OP_ALLOWLIST = {
    "resize", "crop", "rotate", "flip",
    "blur", "border",
    "enhance", "thumbnail",
    "annotate_text", "annotate_shape",
    "stack", "grid", "meme",
    "duotone", "round_corners", "gradient_overlay",
    "invert", "watermark_text",
    "convert",
}

_OP_FUNCS = {
    "resize": op_resize,
    "crop": op_crop,
    "rotate": op_rotate,
    "flip": op_flip,
    "blur": op_blur,
    "border": op_border,
    "enhance": op_enhance,
    "thumbnail": op_thumbnail,
    "annotate_text": op_annotate_text,
    "annotate_shape": op_annotate_shape,
    "stack": op_stack,
    "grid": op_grid,
    "meme": op_meme,
    "duotone": op_duotone,
    "round_corners": op_round_corners,
    "gradient_overlay": op_gradient_overlay,
    "invert": op_invert,
    "watermark_text": op_watermark_text,
}


def validate_ops(ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate an explicit op chain against the allowlist."""
    if not isinstance(ops, list) or not ops:
        raise MediaEditError("ops must be a non-empty list of op dicts")
    clean: list[dict[str, Any]] = []
    for op in ops:
        if not isinstance(op, dict) or "op" not in op:
            raise MediaEditError(f"bad op entry {op!r}: needs an 'op' key")
        name = op["op"]
        if not isinstance(name, str):
            raise MediaEditError("op name must be a string")
        if name not in OP_ALLOWLIST:
            raise MediaEditError(
                f"op {name!r} is not allowed; allowed: {sorted(OP_ALLOWLIST)}")
        # Parameter honesty: a chain that validates must be runnable.
        # Non-finite numbers and non-positive dimensions used to pass
        # validation and explode (or silently no-op) inside Pillow.
        for key, value in op.items():
            if key == "op":
                continue
            if isinstance(value, bool):
                raise MediaEditError(
                    f"op {name!r} parameter {key!r} must not be "
                    "a boolean ('false' is never a number)")
            if key in ("width", "height", "size", "cols",
                       "target_w", "target_h", "radius",
                       "border_width", "angle") and not isinstance(
                           value, (int, float)):
                raise MediaEditError(
                    f"op {name!r} parameter {key!r} must be "
                    "a number")
            if isinstance(value, (int, float)):
                if not math.isfinite(float(value)):
                    raise MediaEditError(
                        f"op {name!r} parameter {key!r} must be "
                        f"finite, got {value!r}")
                if key in ("width", "height", "size", "cols",
                           "target_w", "target_h") and value <= 0:
                    raise MediaEditError(
                        f"op {name!r} parameter {key!r} must be "
                        f"positive, got {value!r}")
                if key in ("radius", "border_width") and value < 0:
                    raise MediaEditError(
                        f"op {name!r} parameter {key!r} must be "
                        f">= 0, got {value!r}")
        clean.append(dict(op))
    return clean


def apply_chain(img: Any, ops: list[dict[str, Any]]) -> Any:
    """Apply a validated op chain to an image (pure, no IO)."""
    ops = validate_ops(ops)
    out = img
    extra_images: list[Any] = []
    for op in ops:
        name = op["op"]
        params = {k: v for k, v in op.items() if k != "op"}
        if name == "convert":
            continue  # handled at save time
        if name in ("stack", "grid"):
            others = params.pop("images", [])
            if not isinstance(others, list):
                raise MediaEditError(f"{name} needs an 'images' list")
            loaded = [load_image(p) if isinstance(p, (str, Path)) else p
                      for p in others]
            extra_images.extend(loaded)
            out = _OP_FUNCS[name]([out] + loaded, **params)
        elif name == "panorama":
            # panorama(img, images=[...]): img is the first frame
            others = params.pop("images", [])
            if not isinstance(others, list):
                raise MediaEditError("panorama needs an 'images' list")
            loaded = [load_image(p) if isinstance(p, (str, Path)) else p
                      for p in others]
            extra_images.extend(loaded)
            out = _OP_FUNCS[name](out, images=loaded, **params)
        else:
            out = _OP_FUNCS[name](out, **params)
    for extra in extra_images:
        try:
            extra.close()
        except Exception:  # noqa: BLE001 - best effort cleanup
            pass
    return out


def _unique_output(src: Path, out_dir: Path, suffix: str, ext: str) -> Path:
    """Build an output path that can never equal the source."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"{src.stem}-{suffix}{ext}"
    candidate = out_dir / base
    n = 1
    src_resolved = src.resolve()
    while candidate.exists() or candidate.resolve() == src_resolved:
        n += 1
        candidate = out_dir / f"{src.stem}-{suffix}-{n}{ext}"
    return candidate


def edit_image(src: str | os.PathLike[str],
               ops: list[dict[str, Any]],
               *,
               out_dir: str | os.PathLike[str] | None = None,
               suffix: str = "edited",
               fmt: str | None = None,
               ext: str | None = None,
               quality: int = 90,
               strip_metadata: bool = True) -> dict[str, Any]:
    """Apply ``ops`` to ``src`` and write a NEW file. The original is never
    touched — the output path is forced to differ from the source."""
    src_p = Path(src)
    if not src_p.exists():
        raise MediaEditError(f"no such image: {src}")
    img = load_image(src_p)
    try:
        out_img = apply_chain(img, ops)
    except Exception:
        img.close()
        raise
    if out_img is not img:
        img.close()  # pixel ops produced a new image; drop the source handle
    convert_ops = [o for o in ops if o.get("op") == "convert"]
    if fmt is None and convert_ops:
        fmt = str(convert_ops[-1].get("format", "")).upper() or None
    out_ext = ext or (f".{fmt.lower()}" if fmt else src_p.suffix.lower())
    if out_ext == ".jpg":
        out_ext = ".jpeg"
    target_dir = Path(out_dir) if out_dir else src_p.parent / "edited"
    out_path = _unique_output(src_p, target_dir, suffix, out_ext)
    save_image(out_img, out_path, fmt=fmt, quality=quality,
               strip_metadata=strip_metadata)
    try:
        out_img.close()
    except Exception:  # noqa: BLE001
        pass
    return {
        "input": str(src_p),
        "output": str(out_path),
        "ops": [o["op"] for o in ops],
        "bytes": out_path.stat().st_size,
        "suffix": suffix,
    }


def batch_edit(src_dir: str | os.PathLike[str],
               ops: list[dict[str, Any]],
               *,
               pattern: str = "*.jpg",
               out_dir: str | os.PathLike[str] | None = None,
               suffix: str = "edited") -> list[dict[str, Any]]:
    """Apply an op chain to every image in a directory matching ``pattern``."""
    src_d = Path(src_dir)
    results = []
    for path in sorted(src_d.glob(pattern)):
        if path.is_file():
            try:
                results.append(edit_image(path, ops, out_dir=out_dir,
                                          suffix=suffix))
            except MediaEditError as exc:
                _log.warning("batch_edit skipped %s: %s", path, exc)
                results.append({"input": str(path), "error": str(exc)})
    return results


@dataclass
class WatermarkSpec:
    logo_path: str
    position: str = "bottom-right"
    scale: float = 0.15
    opacity: float = 0.85
    margin: int = 20

    def apply(self, img: Any) -> Any:
        """Composite this watermark spec onto ``img`` (pure)."""
        return op_watermark(img, self.logo_path, position=self.position,
                            scale=self.scale, opacity=self.opacity,
                            margin=self.margin)


def op_watermark(img: Any, logo: Any, *,
                 position: str = "bottom-right",
                 scale: float = 0.15,
                 opacity: float = 0.85,
                 margin: int = 20) -> Any:
    """Composite a logo onto the image. ``logo`` is an Image, a path, or a
    :class:`WatermarkSpec` (whose fields fill any unset kwargs)."""
    if isinstance(logo, WatermarkSpec):
        spec = logo
        logo, position, scale, opacity, margin = (
            spec.logo_path, spec.position, spec.scale, spec.opacity,
            spec.margin)
    if isinstance(logo, (str, Path)):
        logo_img = load_image(logo)
    else:
        logo_img = logo
    lw = max(1, round(img.width * scale))
    lh = max(1, round(logo_img.height * lw / logo_img.width))
    mark = op_resize(logo_img.convert("RGBA"), lw, lh, mode="exact")
    if opacity < 1.0:
        alpha = mark.split()[-1].point(lambda a: int(a * opacity))
        mark.putalpha(alpha)
    positions = {
        "top-left": (margin, margin),
        "top-right": (img.width - lw - margin, margin),
        "bottom-left": (margin, img.height - lh - margin),
        "bottom-right": (img.width - lw - margin, img.height - lh - margin),
        "center": ((img.width - lw) // 2, (img.height - lh) // 2),
    }
    if position not in positions:
        raise MediaEditError(f"unknown watermark position {position!r}")
    out = img.convert("RGBA")
    out.alpha_composite(mark, positions[position])
    result = out.convert("RGB") if img.mode == "RGB" else out
    if isinstance(logo, (str, Path)):
        logo_img.close()
    return result


_OP_FUNCS["watermark"] = op_watermark
OP_ALLOWLIST.add("watermark")


@dataclass
class EditPlan:
    """A validated, human-readable edit plan (used for dry-run output)."""
    ops: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    kind: str = "image"

    def describe(self) -> str:
        lines = [f"plan: {self.summary or self.kind + ' edit'}"]
        for i, op in enumerate(self.ops, 1):
            params = ", ".join(f"{k}={v}" for k, v in op.items() if k != "op")
            lines.append(f"  {i}. {op['op']}({params})")
        return "\n".join(lines)
