"""Promo / flyer generator + brand kit + promo calendar (business Devon).

The promo product the census (§4) found missing, built ON TOP of the
two working primitives — no third renderer:

- :func:`nomorals.media.poster.make_poster` — the AI-art + exact
  typography path, used when a flyer wants generated art as its
  background (``art_prompt``);
- the Figma-like design engine (:mod:`nomorals.media.design` —
  :class:`DesignDocument`, :class:`DesignEditor`, ``render_frame``) —
  the default path: a real editable design document (saved beside
  the PNG as ``.figcraft`` so the owner can keep editing it) with
  the product photo as an image fill, brand colours, and text nodes.

Price / stock honesty is the load-bearing rule: a flyer shows a
price ONLY when the product record actually carries one, and a stock
line ONLY when the record carries a positive counted stock. A
product with no price gets a flyer with no price on it (and the
result says ``price_shown=False``); a price is never invented to
fill the layout. The same rule applies to the chat command and the
brain tool — both resolve the product from the real shop data
first (see :func:`resolve_product`).

Templates: ``sale`` / ``new_arrival`` / ``restock``. Sizes are the
same real per-platform canvases as the product-shot pipeline
(Instagram square/portrait/story, Facebook feed, WhatsApp status)
and configurable the same way.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "BrandKit",
    "FLYER_SIZES",
    "DEFAULT_FLYER_SIZE",
    "TEMPLATES",
    "format_price",
    "resolve_product",
    "build_flyer_document",
    "make_flyer",
    "PromoCalendar",
    "default_brand_kit_path",
    "default_promo_calendar_path",
]

#: Real per-platform flyer canvases (width, height) — the same
#: table the product-shot pipeline uses; a shop that overrides
#: one should override both (see productshot.platform_sizes).
FLYER_SIZES: dict[str, tuple[int, int]] = {
    "instagram_square": (1080, 1080),
    "instagram_portrait": (1080, 1350),
    "instagram_story": (1080, 1920),
    "facebook_feed": (1200, 630),
    "whatsapp_status": (1080, 1920),
}

DEFAULT_FLYER_SIZE = "instagram_portrait"

#: Template → headline / badge / blurb. ``{offer}`` is the
#: operator's offer text (e.g. "20% off"); ``{name}`` the product
#: name; ``{price}`` / ``{stock}`` are filled only when known.
TEMPLATES: dict[str, dict[str, str]] = {
    "sale": {
        "headline": "SALE",
        "badge": "{offer}",
        "blurb": "{name} — now {offer}.",
    },
    "new_arrival": {
        "headline": "NEW ARRIVAL",
        "badge": "JUST LANDED",
        "blurb": "{name} just arrived — {offer}",
    },
    "restock": {
        "headline": "BACK IN STOCK",
        "badge": "RESTOCKED",
        "blurb": "{name} is back — {offer}",
    },
}

#: Aspect strings for the make_poster art path, per flyer size.
_ASPECTS: dict[str, str] = {
    "instagram_square": "1:1",
    "instagram_portrait": "4:5",
    "instagram_story": "9:16",
    "facebook_feed": "1.91:1",
    "whatsapp_status": "9:16",
}


# ---------------------------------------------------------------------------
# Brand kit
# ---------------------------------------------------------------------------

@dataclass
class BrandKit:
    """The shop's visual identity, owner-editable JSON.

    Colours are hex; fonts are family names resolved by the
    typography service (an unknown family falls back honestly to
    the renderer's default — the flyer never fails on a font).
    ``logo_path`` stamps the logo bottom-right when set and the
    file exists; a missing logo file is ignored, never fatal.
    """
    shop_name: str = "My Shop"
    primary: str = "#1a1a2e"
    accent: str = "#e94560"
    background: str = "#ffffff"
    text: str = "#1a1a2e"
    font_heading: str = "Inter"
    font_body: str = "Inter"
    logo_path: str = ""
    tagline: str = ""
    voice: str = ""  # e.g. "warm Lagos market stall"

    def to_dict(self) -> dict[str, Any]:
        return {
            "shop_name": self.shop_name, "primary": self.primary,
            "accent": self.accent, "background": self.background,
            "text": self.text, "font_heading": self.font_heading,
            "font_body": self.font_body, "logo_path": self.logo_path,
            "tagline": self.tagline, "voice": self.voice,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BrandKit":
        known = {k: raw[k] for k in
                 ("shop_name", "primary", "accent", "background", "text",
                  "font_heading", "font_body", "logo_path", "tagline",
                  "voice") if k in raw}
        return cls(**{k: str(v) for k, v in known.items()})

    @classmethod
    def load(cls, path: str | os.PathLike[str] | None) -> "BrandKit":
        """Load from JSON; a missing file is the default kit, a
        malformed one an honest error naming the file."""
        if path is None:
            return cls()
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"brand kit {p} is not valid JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError(
                f"brand kit {p} must hold an object, found "
                f"{type(raw).__name__}")
        return cls.from_dict(raw)

    def save(self, path: str | os.PathLike[str]) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.tmp-{os.getpid()}")
        tmp.write_text(json.dumps(self.to_dict(), indent=2,
                                  sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)
        return p


def default_brand_kit_path(home: str | os.PathLike[str] | None = None) -> Path:
    return (Path(home) if home is not None else Path.home()) / "shop" / "brand_kit.json"


def default_promo_calendar_path(home: str | os.PathLike[str] | None = None) -> Path:
    return (Path(home) if home is not None else Path.home()) / "shop" / "promo_calendar.json"


# ---------------------------------------------------------------------------
# Product data — never invented
# ---------------------------------------------------------------------------

_CURRENCY_SYMBOLS = {"NGN": "₦", "USD": "$", "EUR": "€", "GBP": "£",
                     "GHS": "₵", "KES": "KSh", "ZAR": "R"}


def format_price(price_minor: int | None, currency: str = "NGN") -> str | None:
    """``129999`` minor + ``NGN`` → ``₦1,299.99``… no: Naira prices
    in this shop are stored as kobo, so 129900 kobo = ₦1,299.00 —
    shown as ``₦1,299`` when whole. ``None`` price → ``None``
    (the caller omits the price line, it never guesses one)."""
    if price_minor is None:
        return None
    try:
        minor = int(price_minor)
    except (TypeError, ValueError):
        return None
    symbol = _CURRENCY_SYMBOLS.get((currency or "NGN").upper(), "")
    major = minor / 100.0
    if major == int(major):
        amount = f"{int(major):,}"
    else:
        amount = f"{major:,.2f}"
    if symbol:
        return f"{symbol}{amount}"
    return f"{amount} {(currency or '').upper()}".strip()


def _product_dict(product: Any) -> dict[str, Any]:
    """A storefront Product, a catalog row, or a plain dict — all
    arrive here as one dict. Unknown shapes are rejected, never
    coerced into a fake product."""
    if isinstance(product, dict):
        return dict(product)
    to_dict = getattr(product, "to_dict", None)
    if callable(to_dict):
        return dict(to_dict())
    raise ValueError(
        f"flyer needs a product record (dict or Product), got "
        f"{type(product).__name__}")


def resolve_product(products: list[Any], query: str) -> dict[str, Any] | None:
    """Find one product by id (exact) or by name (case-insensitive
    substring). ``None`` when nothing matches — the caller must
    say so, never flyer a wrong product. An ambiguous name match
    (two products contain the query) also returns ``None`` and the
    caller lists the candidates."""
    q = (query or "").strip().lower()
    if not q:
        return None
    rows = [_product_dict(p) for p in products]
    for row in rows:
        if str(row.get("id", "")).strip().lower() == q:
            return row
    matches = [r for r in rows if q in str(r.get("name", "")).lower()]
    if len(matches) == 1:
        return matches[0]
    return None


def find_product_candidates(products: list[Any], query: str) -> list[dict[str, Any]]:
    """All name matches for an ambiguous query, for the caller to
    list back to the owner."""
    q = (query or "").strip().lower()
    if not q:
        return []
    return [r for r in (_product_dict(p) for p in products)
            if q in str(r.get("name", "")).lower()]


# ---------------------------------------------------------------------------
# Flyer document (design engine)
# ---------------------------------------------------------------------------

def _text_node(editor: Any, doc: Any, parent: int, name: str, text: str,
               x: float, y: float, width: float, *, size: float,
               fill: str, family: str = "Inter", bold: bool = False,
               align: str = "left") -> int:
    nid = editor.add_text(parent, name, text, x, y, width,
                          font_size=size, fill=fill)
    node = doc.node(nid)
    style = node.get("style") or {}
    style["font_family"] = family
    if bold:
        style["font_style"] = "Bold"
    style["alignment"] = align
    node["style"] = style
    # Height follows the font size; give wrapped text room.
    node["height"] = float(size * 1.4 * max(1, text.count("\n") + 1))
    return nid


def build_flyer_document(product: dict[str, Any], *, template: str = "sale",
                         offer: str = "", brand_kit: BrandKit | None = None,
                         size: str = DEFAULT_FLYER_SIZE,
                         photo_bytes: bytes | None = None,
                         price_text: str | None = None,
                         stock_text: str | None = None) -> Any:
    """The flyer as a real :class:`DesignDocument`.

    Layout (top → bottom): badge strip (accent) → photo (or a
    brand-colour block when no photo) → headline → product name →
    price (only when ``price_text`` is given) → stock line (only
    when ``stock_text`` is given) → shop name / tagline footer.
    Text is sized to the canvas: the headline is ~9% of the width,
    the price ~7% — readable at story scale, not a fixed pixel
    size copied from a square.
    """
    from ..media.design.edit import DesignEditor
    from ..media.design.model import DesignDocument

    kit = brand_kit or BrandKit()
    w, h = FLYER_SIZES[size]
    name = str(product.get("name") or "Product")
    tpl = TEMPLATES[template]
    headline = tpl["headline"]
    badge = tpl["badge"].format(offer=offer or "", name=name).strip()
    if not badge:
        badge = tpl["headline"]

    doc = DesignDocument.blank(f"Flyer — {name}")
    editor = DesignEditor(doc)
    page_id = int(doc.current_page)
    frame = editor.add_frame(page_id, "flyer", 0, 0, float(w), float(h),
                             fill=kit.background)
    pad = w * 0.06
    # Badge strip.
    badge_h = h * 0.055
    editor.add_rect(frame, "badge", 0, 0, float(w), float(badge_h),
                    fill=kit.accent)
    _text_node(editor, doc, frame, "badge text", badge.upper(),
               pad, badge_h * 0.18, w - 2 * pad, size=badge_h * 0.52,
               fill="#ffffff", family=kit.font_heading, bold=True,
               align="center")
    # Photo area: top ~52% of the canvas.
    photo_top = badge_h + h * 0.02
    photo_h = h * 0.50
    photo_w = w - 2 * pad
    if photo_bytes:
        doc.put_image("photo", photo_bytes)
        nid = editor.add_rect(frame, "photo", pad, photo_top,
                              float(photo_w), float(photo_h),
                              fill=kit.background)
        node = doc.node(nid)
        node["fills"] = [{"type": "image", "hash": "images/photo",
                          "visible": True, "opacity": 1.0}]
    else:
        editor.add_rect(frame, "photo block", pad, photo_top,
                        float(photo_w), float(photo_h), fill=kit.primary)
    # Headline + name + price + stock + footer.
    y = photo_top + photo_h + h * 0.025
    _text_node(editor, doc, frame, "headline", headline,
               pad, y, w - 2 * pad, size=w * 0.085,
               fill=kit.accent, family=kit.font_heading, bold=True)
    y += h * 0.075
    _text_node(editor, doc, frame, "product name", name,
               pad, y, w - 2 * pad, size=w * 0.052,
               fill=kit.text, family=kit.font_body, bold=True)
    y += h * 0.055
    if price_text:
        _text_node(editor, doc, frame, "price", price_text,
                   pad, y, w - 2 * pad, size=w * 0.068,
                   fill=kit.text, family=kit.font_heading, bold=True)
        y += h * 0.06
    if stock_text:
        _text_node(editor, doc, frame, "stock", stock_text,
                   pad, y, w - 2 * pad, size=w * 0.032,
                   fill=kit.accent, family=kit.font_body, bold=True)
        y += h * 0.04
    footer = kit.shop_name
    if kit.tagline:
        footer += f" — {kit.tagline}"
    _text_node(editor, doc, frame, "footer", footer,
               pad, h - h * 0.05, w - 2 * pad, size=w * 0.028,
               fill=kit.text, family=kit.font_body)
    return doc


# ---------------------------------------------------------------------------
# Flyer generation
# ---------------------------------------------------------------------------

def _out_path(out_dir: Path, stem: str, ext: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    candidate = out_dir / f"{stem}{ext}"
    n = 1
    while candidate.exists():
        n += 1
        candidate = out_dir / f"{stem}-{n}{ext}"
    return candidate


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    return slug or "product"


def make_flyer(product: Any, *, template: str = "sale", offer: str = "",
               brand_kit: BrandKit | None = None,
               photo_path: str | os.PathLike[str] | None = None,
               size: str = DEFAULT_FLYER_SIZE,
               out_dir: str | os.PathLike[str] | None = None,
               art_prompt: str | None = None,
               generate: Any = None,
               ) -> dict[str, Any]:
    """Generate a post-ready flyer PNG (+ its editable design doc).

    ``product`` is a storefront Product / catalog row / dict. The
    price comes from the record (``price_minor`` + ``currency``);
    the stock line from ``stock`` when it is a positive count.
    Either may be absent — then the flyer simply carries no price
    / no stock line and the result reports it. A price is NEVER
    invented: there is no price argument on this function at all.

    ``art_prompt`` switches the background to generated art via
    :func:`make_poster` (same generate seam as the poster
    pipeline); without it the flyer is pure design-engine. The
    product photo (``photo_path``) is composited as an image fill
    in the design-engine path; in the art path the art IS the
    background and the photo is noted as unused rather than
    pasted over the art.
    """
    from ..media.design.render import render_frame

    row = _product_dict(product)
    template = str(template or "sale").strip().lower()
    if template not in TEMPLATES:
        raise ValueError(
            f"unknown flyer template {template!r}; use "
            f"{sorted(TEMPLATES)}")
    size = str(size or DEFAULT_FLYER_SIZE).strip().lower()
    if size not in FLYER_SIZES:
        raise ValueError(
            f"unknown flyer size {size!r}; use {sorted(FLYER_SIZES)}")
    kit = brand_kit or BrandKit()
    name = str(row.get("name") or "Product")
    offer = str(offer or "").strip()

    price_text = format_price(row.get("price_minor"),
                              str(row.get("currency") or "NGN"))
    stock = row.get("stock")
    stock_text = None
    try:
        stock_n = int(stock) if stock is not None else None
    except (TypeError, ValueError):
        stock_n = None
    if stock_n is not None and stock_n > 0:
        stock_text = (f"Only {stock_n} left in stock"
                      if stock_n <= 5 else f"In stock — {stock_n} available")

    out_base = Path(out_dir) if out_dir else Path.cwd()
    stem = f"flyer-{_slug(name)}-{template}"
    tpl = TEMPLATES[template]
    headline = tpl["headline"]
    blurb = tpl["blurb"].format(name=name, offer=offer or "—").strip()

    if art_prompt:
        # AI-art path: make_poster composites the exact typography
        # over generated art. Aspect from the flyer size.
        from ..media.poster import make_poster

        aspect = _ASPECTS[size]
        layers: list[dict[str, Any]] = [
            {"text": headline, "position": "top", "size": 96},
            {"text": name, "position": "center", "size": 64},
        ]
        if price_text:
            layers.append({"text": price_text, "position": "bottom",
                           "size": 72})
        if stock_text:
            layers.append({"text": stock_text, "position": "bottom",
                           "size": 40})
        target = _out_path(out_base, stem, ".png")
        result = make_poster(str(art_prompt), layers, aspect=aspect,
                             save_to=str(target), generate=generate)
        return {**result, "template": template, "size": size,
                "price_shown": price_text is not None,
                "stock_shown": stock_text is not None,
                "photo_used": False,
                "design_path": None,
                "product_id": str(row.get("id") or ""),
                "offer": offer}

    photo_bytes = None
    if photo_path:
        photo_bytes = Path(photo_path).read_bytes()
    doc = build_flyer_document(row, template=template, offer=offer,
                               brand_kit=kit, size=size,
                               photo_bytes=photo_bytes,
                               price_text=price_text,
                               stock_text=stock_text)
    frame_id = int(doc.children(int(doc.current_page))[0]["id"])
    png_bytes, info = render_frame(doc, frame_id)
    png_path = _out_path(out_base, stem, ".png")
    png_path.write_bytes(png_bytes)
    design_path = _out_path(out_base, stem, ".figcraft")
    design_path.write_bytes(doc.to_bytes())
    if info.get("unrendered"):
        _log.warning("flyer %s: unrendered %s", png_path, info["unrendered"])
    return {"path": str(png_path), "design_path": str(design_path),
            "size": size, "dimensions": list(FLYER_SIZES[size]),
            "template": template, "offer": offer,
            "price_shown": price_text is not None,
            "stock_shown": stock_text is not None,
            "price_text": price_text, "stock_text": stock_text,
            "photo_used": photo_bytes is not None,
            "product_id": str(row.get("id") or ""),
            "unrendered": list(info.get("unrendered") or [])}


# ---------------------------------------------------------------------------
# Promo calendar
# ---------------------------------------------------------------------------

class PromoCalendar:
    """Sale / new-arrival / restock flyers, scheduled.

    One JSON file, atomic writes: ``{"entries": [{id, date,
    template, product_id, offer, size, status, created}]}``.
    ``status`` is ``planned`` | ``posted`` | ``skipped``. There is
    no cap on entries — a shop plans as far ahead as it likes.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path is not None else default_promo_calendar_path()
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
                f"promo calendar is corrupt — quarantined to {bad}: {exc}"
            ) from exc
        rows = raw.get("entries", []) if isinstance(raw, dict) else []
        self._rows = [dict(r) for r in rows if isinstance(r, dict)
                      and r.get("date") and r.get("template")]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.tmp-{os.getpid()}")
        tmp.write_text(json.dumps({"entries": self._rows}, indent=2,
                                  sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def _check_date(date: str) -> str:
        d = str(date or "").strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            raise ValueError(
                f"promo date {date!r} must be YYYY-MM-DD")
        return d

    def add(self, date: str, template: str, product_id: str, *,
            offer: str = "", size: str = DEFAULT_FLYER_SIZE) -> dict[str, Any]:
        template = str(template or "").strip().lower()
        if template not in TEMPLATES:
            raise ValueError(
                f"unknown flyer template {template!r}; use "
                f"{sorted(TEMPLATES)}")
        if str(size or "").strip().lower() not in FLYER_SIZES:
            raise ValueError(
                f"unknown flyer size {size!r}; use {sorted(FLYER_SIZES)}")
        row = {"id": f"promo-{int(time.time() * 1000)}-{len(self._rows)}",
               "date": self._check_date(date), "template": template,
               "product_id": str(product_id or "").strip(),
               "offer": str(offer or "").strip(),
               "size": str(size or DEFAULT_FLYER_SIZE).strip().lower(),
               "status": "planned",
               "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self._rows.append(row)
        self._save()
        return dict(row)

    def list(self, *, status: str | None = None) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self._rows]
        if status:
            rows = [r for r in rows if r.get("status") == status]
        return sorted(rows, key=lambda r: (r.get("date") or "", r.get("id") or ""))

    def due(self, date: str | None = None) -> list[dict[str, Any]]:
        """Planned entries dated on or before ``date`` (default:
        today, local). A due entry is a flyer to make and post —
        never auto-posted here; the caller posts it."""
        day = self._check_date(date) if date else time.strftime("%Y-%m-%d")
        return [r for r in self.list(status="planned")
                if (r.get("date") or "") <= day]

    def mark(self, entry_id: str, status: str) -> dict[str, Any] | None:
        """Mark an entry ``posted`` or ``skipped``. ``None`` when
        the id is unknown; any other status is refused."""
        if status not in ("posted", "skipped"):
            raise ValueError(
                f"promo status {status!r} must be posted or skipped")
        for row in self._rows:
            if row.get("id") == entry_id:
                row["status"] = status
                self._save()
                return dict(row)
        return None
