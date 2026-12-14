"""Product-shot pipeline + photo-to-SKU library (business-operator Devon).

The one-shot product-photo preset the census (§3) found missing, built
ON TOP of the working pieces — no second op library:

- background removal via the composed ladder
  (:mod:`nomorals.media.imggen.bgremove` — rembg first where provisioned,
  then the classical mask ladder, never a silent chroma-key downgrade);
- grading / filter presets via :mod:`nomorals.media_edit.studio`
  (``op_filter`` / ``op_grade``);
- smart crop / resize via :mod:`nomorals.media_edit.images`;
- text + logo watermark via ``op_watermark_text`` / ``op_watermark``.

Pipeline: ``remove background → clean background + soft shadow →
per-platform resize → watermark / price overlay`` in one call
(:func:`product_shot`), plus a batch entry (:func:`batch_product_shot`)
over :func:`nomorals.media_edit.images.batch_edit`'s shape.

Per-platform sizes are REAL (Instagram square 1080×1080, portrait
1080×1350, story 1080×1920, Facebook feed 1200×630, WhatsApp status
1080×1920) and configurable: pass ``platform_sizes`` overrides, or a
JSON file to :func:`load_platform_sizes`. There is no hard cap on how
many platforms or photos a run produces — ``platforms=None`` means
all of them, and a run may pass any number of platform names.

The photo-to-SKU library (:class:`PhotoLibrary`) links product photos
to SKUs in one durable JSON file (atomic writes, same shape as the
commerce store): every shot a run produces can be filed under its SKU
so a flyer, a listing, or a re-shoot finds the photo by product, not
by hunting through a folder.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .images import MediaEditError, load_image, save_image
from .studio import op_filter

_log = get_logger(__name__)

__all__ = [
    "PLATFORM_SIZES",
    "DEFAULT_PLATFORMS",
    "platform_sizes",
    "load_platform_sizes",
    "product_shot",
    "batch_product_shot",
    "PhotoLibrary",
    "default_photo_library_path",
]

#: Real per-platform canvas sizes (width, height). These are the
#: sizes the platforms themselves publish for feed/status art.
PLATFORM_SIZES: dict[str, tuple[int, int]] = {
    "instagram_square": (1080, 1080),
    "instagram_portrait": (1080, 1350),
    "instagram_story": (1080, 1920),
    "facebook_feed": (1200, 630),
    "whatsapp_status": (1080, 1920),
}

#: The default run: every platform.
DEFAULT_PLATFORMS: tuple[str, ...] = tuple(PLATFORM_SIZES)

#: Studio filter preset the pipeline grades with by default —
#: a clean, punchy product look. Empty string = no grade.
DEFAULT_GRADE_PRESET = "vibrant"


def platform_sizes(overrides: dict[str, Any] | None = None) -> dict[str, tuple[int, int]]:
    """The platform size table with ``overrides`` merged in.

    An override maps a platform name to ``[w, h]`` (or ``"WxH"``);
    a name not in the table is ADDED, so a shop can add its own
    surface (e.g. ``"jumia_listing": [1000, 1000]``) without
    forking the code. Nothing here caps the number of platforms.
    """
    sizes = dict(PLATFORM_SIZES)
    for name, spec in (overrides or {}).items():
        key = str(name).strip().lower()
        if not key:
            continue
        if isinstance(spec, str):
            m = re.match(r"^\s*(\d+)\s*[x×]\s*(\d+)\s*$", spec)
            if not m:
                raise MediaEditError(
                    f"bad platform size {spec!r} for {key!r}; use WxH")
            sizes[key] = (int(m.group(1)), int(m.group(2)))
            continue
        try:
            w, h = int(spec[0]), int(spec[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise MediaEditError(
                f"bad platform size {spec!r} for {key!r}; use [w, h]"
            ) from exc
        if w <= 0 or h <= 0:
            raise MediaEditError(
                f"bad platform size {spec!r} for {key!r}: sides must be > 0")
        sizes[key] = (w, h)
    return sizes


def load_platform_sizes(path: str | os.PathLike[str]) -> dict[str, tuple[int, int]]:
    """Load a platform-size table from a JSON file (``{name: [w, h]}``).

    Missing file → the built-in table (a shop with no config file
    still gets real sizes); malformed JSON → an honest error naming
    the file, never a silent fallback to wrong sizes.
    """
    p = Path(path)
    if not p.exists():
        return dict(PLATFORM_SIZES)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MediaEditError(
            f"platform sizes file {p} is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise MediaEditError(
            f"platform sizes file {p} must hold an object, found "
            f"{type(raw).__name__}")
    return platform_sizes(raw)


def _out_path(out_dir: Path, stem: str, suffix: str, ext: str,
              src: Path) -> Path:
    """An output path that can never equal the source, numbered
    when a previous run already wrote the same name."""
    candidate = out_dir / f"{stem}-{suffix}{ext}"
    n = 1
    src_resolved = src.resolve()
    while candidate.exists() or candidate.resolve() == src_resolved:
        n += 1
        candidate = out_dir / f"{stem}-{suffix}-{n}{ext}"
    return candidate


def _hex_to_rgb(spec: str) -> tuple[int, int, int]:
    from PIL import ImageColor

    try:
        return ImageColor.getrgb(str(spec).strip())
    except ValueError as exc:
        raise MediaEditError(
            f"bad background colour {spec!r}; use a hex colour like "
            f"#ffffff") from exc


def _fit_within(img: Any, max_w: int, max_h: int,
                max_upscale: float = 2.0) -> Any:
    """Scale ``img`` to fit inside (max_w, max_h). Downscales freely;
    upscales at most ``max_upscale``× — a small source photo gets a
    usable master without being blown up into mush (real phone
    photos are already larger than the master, so this only bites
    on small/trimmed cutouts)."""
    from PIL import Image

    w, h = img.size
    scale = min(max_w / w, max_h / h, max_upscale)
    if scale == 1.0:
        return img
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))),
                      Image.LANCZOS)


def _soft_shadow(cutout: Any, *, blur: int = 18,
                 offset: tuple[int, int] = (0, 14),
                 opacity: int = 90) -> Any:
    """A soft drop shadow for a transparent cutout, same size."""
    from PIL import Image, ImageFilter

    alpha = cutout.split()[3] if cutout.mode == "RGBA" else None
    if alpha is None:
        return cutout
    shadow = Image.new("RGBA", cutout.size, (0, 0, 0, 0))
    black = Image.new("RGBA", cutout.size, (0, 0, 0, opacity))
    shadow.paste(black, (0, 0), alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    base = Image.new("RGBA", cutout.size, (0, 0, 0, 0))
    base.alpha_composite(shadow, offset)
    base.alpha_composite(cutout, (0, 0))
    return base


def _compose_master(subject: Any, *, background: str,
                    pad_frac: float = 0.08) -> Any:
    """The studio master: subject on a clean background, centred,
    with a soft shadow. Fixed 1600×1600 working canvas — large
    enough that real phone photos downscale into it; a small or
    tightly-trimmed cutout is scaled up at most 2× (see
    ``_fit_within``) so the product still fills the frame."""
    from PIL import Image

    bg = _hex_to_rgb(background)
    canvas = Image.new("RGBA", (1600, 1600), bg + (255,))
    pad = int(1600 * pad_frac)
    fitted = _fit_within(subject.convert("RGBA"),
                         1600 - 2 * pad, 1600 - 2 * pad)
    framed = _soft_shadow(fitted)
    x = (1600 - framed.width) // 2
    y = (1600 - framed.height) // 2
    canvas.alpha_composite(framed, (x, y))
    return canvas.convert("RGB")


def _cover_resize(master: Any, size: tuple[int, int]) -> Any:
    """Cover-fit the master into ``size``: centre-crop to the
    platform aspect, then resize to the exact platform pixels."""
    from PIL import Image

    tw, th = size
    w, h = master.size
    target = tw / th
    ratio = w / h
    if ratio > target:  # too wide — crop sides
        cw = int(h * target)
        left = (w - cw) // 2
        box = (left, 0, left + cw, h)
    else:  # too tall — crop top/bottom
        ch = int(w / target)
        top = (h - ch) // 2
        box = (0, top, w, top + ch)
    return master.crop(box).resize((tw, th), Image.LANCZOS)


def _price_band(img: Any, price_text: str) -> Any:
    """A readable price strip along the bottom: a dark band with
    large white text, sized to the canvas (never a fixed pixel
    size that turns unreadable at story scale)."""
    from PIL import Image, ImageDraw, ImageFont

    from .studio import find_font

    out = img.convert("RGB")
    band_h = max(64, img.height // 12)
    band = Image.new("RGBA", (img.width, band_h), (0, 0, 0, 165))
    out_rgba = out.convert("RGBA")
    out_rgba.alpha_composite(band, (0, img.height - band_h))
    draw = ImageDraw.Draw(out_rgba)
    size = max(28, int(band_h * 0.55))
    try:
        font = find_font(None, size)
    except Exception:  # noqa: BLE001 - font discovery is best-effort
        font = ImageFont.load_default()
    text = str(price_text).strip()
    tw = draw.textlength(text, font=font)
    draw.text(((img.width - tw) / 2, img.height - band_h + (band_h - size) / 2),
              text, font=font, fill=(255, 255, 255, 255))
    return out_rgba.convert("RGB")


def _apply_watermark(img: Any, *, watermark: str | None,
                     logo: str | os.PathLike[str] | None) -> Any:
    """Text watermark, logo watermark, or both — on top of the
    existing ops, never a re-implementation of them."""
    from .images import op_watermark, op_watermark_text

    out = img
    if logo:
        out = op_watermark(out, logo)
    if watermark:
        out = op_watermark_text(out, str(watermark))
    return out


def product_shot(src: str | os.PathLike[str], *, background: str = "#ffffff",
                 platforms: list[str] | tuple[str, ...] | None = None,
                 watermark: str | None = None,
                 logo: str | os.PathLike[str] | None = None,
                 price_text: str | None = None,
                 grade_preset: str | None = DEFAULT_GRADE_PRESET,
                 remove_bg: bool = True,
                 out_dir: str | os.PathLike[str] | None = None,
                 stem: str | None = None,
                 platform_size_overrides: dict[str, Any] | None = None,
                 ) -> dict[str, Any]:
    """One-shot product photo: bg-remove → clean background →
    per-platform resize → watermark / price overlay.

    Returns ``{"master", "outputs": {platform: path}, "sizes",
    "background_removed", "bg_rung", "bg_detail", "platforms"}``.
    The source photo is never touched; every output is a new file.

    Background removal is honest about its rung: with rembg
    provisioned the model rung cuts the subject; without it the
    classical ladder runs; if even that cannot separate a subject
    from its background, the original photo is used as-is and the
    result says so (``background_removed=False`` + ``bg_detail``) —
    a shop shot with its real background is better than a mangled
    cutout passed off as clean.
    """
    from PIL import Image

    src_p = Path(src)
    if not src_p.exists():
        raise MediaEditError(f"no such photo: {src_p}")
    sizes = platform_sizes(platform_size_overrides)
    wanted = [str(p).strip().lower() for p in (platforms or DEFAULT_PLATFORMS)]
    unknown = [p for p in wanted if p not in sizes]
    if unknown:
        raise MediaEditError(
            f"unknown platform(s) {unknown}; choose from "
            f"{sorted(sizes)} or add them via platform_size_overrides")
    if not wanted:
        raise MediaEditError("product_shot needs at least one platform")

    img = load_image(src_p)
    bg_removed, rung, detail = False, "none", "background removal off"
    subject = img
    if remove_bg:
        try:
            from ..media.imggen.bgremove import remove_background
            result = remove_background(img.convert("RGB"), tier="auto")
            subject = result.image
            rung, detail = str(result.rung), str(result.detail)
            # A mask covering ~nothing (or everything) is not a
            # cutout — keep the original and say so.
            if 0.02 < float(result.coverage) < 0.98:
                bg_removed = True
            else:
                subject = img
                detail = (f"cutout rejected: mask covers "
                          f"{float(result.coverage):.0%} of the frame "
                          f"(rung {rung}) — original kept")
                rung = "rejected"
        except Exception as exc:  # noqa: BLE001 - ladder honesty
            subject = img
            rung, detail = "failed", f"background removal failed: {exc}"
            _log.warning("product_shot bg removal failed: %s", exc)

    if grade_preset:
        try:
            graded = op_filter(subject.convert("RGB"), str(grade_preset))
            if subject.mode == "RGBA":
                # Grade the colour channels only — reattaching the
                # cutout's alpha afterwards. (A bare convert("RGB")
                # resurrects the removed background: the RGB channels
                # under transparent pixels still hold the old photo.)
                from PIL import Image as _Image
                subject = _Image.merge(
                    "RGBA", (*graded.convert("RGB").split(),
                             subject.split()[3]))
            else:
                subject = graded
        except MediaEditError:
            raise
        except Exception as exc:  # noqa: BLE001 - grade is cosmetic
            _log.warning("product_shot grade %r failed: %s", grade_preset, exc)
    if subject.mode == "RGBA":
        subject = subject.convert("RGBA")
        # Trim empty transparent borders so the product fills the
        # frame instead of floating small in a sea of background
        # (a cutout's bbox is the subject, not the photo frame).
        bbox = subject.split()[3].getbbox()
        if bbox:
            pad = max(8, int(0.03 * max(subject.size)))
            left = max(0, bbox[0] - pad)
            top = max(0, bbox[1] - pad)
            right = min(subject.width, bbox[2] + pad)
            bottom = min(subject.height, bbox[3] + pad)
            if (right - left) * (bottom - top) > 0:
                subject = subject.crop((left, top, right, bottom))

    master = _compose_master(subject, background=background)
    out_base = Path(out_dir) if out_dir else src_p.parent
    out_base.mkdir(parents=True, exist_ok=True)
    base_stem = (stem or src_p.stem).strip() or "product"
    master_path = _out_path(out_base, base_stem, "master", ".jpg", src_p)
    save_image(master, master_path)

    outputs: dict[str, str] = {}
    for platform in wanted:
        shot = _cover_resize(master, sizes[platform])
        if price_text:
            shot = _price_band(shot, str(price_text))
        shot = _apply_watermark(shot, watermark=watermark, logo=logo)
        path = _out_path(out_base, base_stem, platform, ".jpg", src_p)
        save_image(shot, path)
        outputs[platform] = str(path)

    return {
        "master": str(master_path),
        "outputs": outputs,
        "sizes": {p: list(sizes[p]) for p in wanted},
        "background_removed": bg_removed,
        "bg_rung": rung,
        "bg_detail": detail,
        "platforms": wanted,
        "source": str(src_p),
    }


def batch_product_shot(src_dir: str | os.PathLike[str], *, background: str = "#ffffff",
                       platforms: list[str] | tuple[str, ...] | None = None,
                       watermark: str | None = None,
                       logo: str | os.PathLike[str] | None = None,
                       grade_preset: str | None = DEFAULT_GRADE_PRESET,
                       out_dir: str | os.PathLike[str] | None = None,
                       platform_size_overrides: dict[str, Any] | None = None,
                       ) -> dict[str, Any]:
    """Run :func:`product_shot` over every image in a folder.

    One file failing never kills the batch: its error is recorded
    under ``failures`` and the rest still ship. No cap on the
    number of photos — a shop shoot is as many as it is.
    """
    src_d = Path(src_dir)
    if not src_d.is_dir():
        raise MediaEditError(f"no such folder: {src_d}")
    exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff"}
    files = sorted(p for p in src_d.iterdir()
                   if p.is_file() and p.suffix.lower() in exts)
    done: dict[str, Any] = {}
    failures: dict[str, str] = {}
    for f in files:
        try:
            done[f.name] = product_shot(
                f, background=background, platforms=platforms,
                watermark=watermark, logo=logo,
                grade_preset=grade_preset, out_dir=out_dir,
                platform_size_overrides=platform_size_overrides)
        except Exception as exc:  # noqa: BLE001 - per-file honesty
            failures[f.name] = str(exc)
    return {"done": done, "failures": failures,
            "count": len(done), "failed": len(failures)}


# ---------------------------------------------------------------------------
# Photo-to-SKU library
# ---------------------------------------------------------------------------

def default_photo_library_path(home: str | os.PathLike[str] | None = None) -> Path:
    """``<home>/shop/photo_library.json`` — beside the commerce store
    (``<home>/data/commerce.json``), not inside it: photos are the
    shop's asset index, the store file is its money records."""
    base = Path(home) if home is not None else Path.home()
    return base / "shop" / "photo_library.json"


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class PhotoLibrary:
    """Product photos filed by SKU.

    One JSON file, atomic writes: ``{"photos": [{sku, path,
    platform, role, created, note}]}``. ``role`` is ``"master"``
    or a platform name. A photo may be filed under several SKUs
    (a flat-lay reused across variants) — the library never
    deduplicates away a real link.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path is not None else default_photo_library_path()
        self._rows: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            bad = self.path.with_name(
                f"{self.path.name}.corrupt-{int(time.time())}")
            try:
                os.replace(self.path, bad)
            except OSError:
                bad = self.path
            raise ValueError(
                f"photo library is corrupt — quarantined to {bad}: {exc}"
            ) from exc
        if isinstance(raw, dict):
            rows = raw.get("photos", [])
        elif isinstance(raw, list):
            rows = raw
        else:
            rows = []
        self._rows = [dict(r) for r in rows if isinstance(r, dict)
                      and r.get("sku") and r.get("path")]

    def _save(self) -> None:
        _atomic_write(self.path, json.dumps(
            {"photos": self._rows}, indent=2, sort_keys=True))

    def link(self, sku: str, path: str | os.PathLike[str], *,
             platform: str = "", role: str = "",
             note: str = "") -> dict[str, Any]:
        """File ``path`` under ``sku``. Re-linking the same
        (sku, path, platform) updates the note instead of
        duplicating the row."""
        sku = str(sku or "").strip()
        if not sku:
            raise MediaEditError("photo_library.link needs a SKU")
        row = {"sku": sku, "path": str(path),
               "platform": str(platform or "").strip().lower(),
               "role": str(role or "").strip().lower() or "master",
               "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "note": str(note or "")}
        for i, old in enumerate(self._rows):
            if (old.get("sku") == sku and old.get("path") == row["path"]
                    and old.get("platform") == row["platform"]):
                self._rows[i] = {**old, **row}
                self._save()
                return dict(self._rows[i])
        self._rows.append(row)
        self._save()
        return dict(row)

    def photos_for(self, sku: str, *,
                   platform: str | None = None) -> list[dict[str, Any]]:
        """Every photo filed under ``sku`` (optionally one platform),
        oldest first."""
        sku = str(sku or "").strip()
        rows = [dict(r) for r in self._rows if r.get("sku") == sku]
        if platform is not None:
            rows = [r for r in rows
                    if r.get("platform") == str(platform).strip().lower()]
        return rows

    def unlink(self, sku: str, path: str | os.PathLike[str]) -> bool:
        """Remove one (sku, path) link. Returns False when there
        was nothing to remove — never an error for a missing link."""
        sku = str(sku or "").strip()
        before = len(self._rows)
        self._rows = [r for r in self._rows
                      if not (r.get("sku") == sku
                              and r.get("path") == str(path))]
        if len(self._rows) != before:
            self._save()
            return True
        return False

    def skus(self) -> list[str]:
        """Every SKU with at least one photo, in first-seen order."""
        seen: list[str] = []
        for row in self._rows:
            if row.get("sku") not in seen:
                seen.append(str(row["sku"]))
        return seen

    def __len__(self) -> int:
        return len(self._rows)
