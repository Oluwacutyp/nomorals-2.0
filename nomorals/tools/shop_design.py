"""Shop-design brain tools: product shots, flyers, promo calendar,
photo library (business-operator Devon, census gaps 7–8).

Thin surfaces over :mod:`nomorals.media_edit.productshot` and
:mod:`nomorals.media.promo` — the tools own no pixels and no
layout. Prices and stock on a flyer always come from the real shop
data (the commerce store's catalog); a product the shop does not
carry is an honest error naming the near-matches, never a flyer
with an invented price.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def _home_of(context: Any) -> Path:
    settings = getattr(context, "settings", None)
    home = getattr(settings, "home", None) if settings is not None else None
    if home:
        return Path(str(home))
    return Path(os.path.expanduser("~/.nomorals"))


def _out_dir(context: Any, kind: str) -> Path:
    base = Path(getattr(context, "workspace", None) or ".")
    d = base / "generated" / kind
    d.mkdir(parents=True, exist_ok=True)
    return d


def _shop_products(home: Path) -> list[dict[str, Any]]:
    """The shop's catalog rows from the commerce store (the same
    file /store reads). An absent store is an empty catalog — a
    shop that never listed a product has no product to flyer."""
    from ..commerce.store import CommerceStore, default_commerce_path

    store = CommerceStore(default_commerce_path(home))
    try:
        return [dict(p) for p in store.catalog().list()]
    except Exception:  # noqa: BLE001 - an unreadable catalog is empty
        return []


def _parse_platforms(raw: str) -> list[str]:
    parts = [p.strip().lower() for p in str(raw or "").split(",")]
    return [p for p in parts if p]


def register(registry: Any) -> None:
    """Attach the shop-design tools."""
    context = registry.context

    @registry.register(
        "product_shot",
        description=(
            "One-shot product photo: remove the background, put the "
            "product on a clean studio background with a soft shadow, "
            "grade it, and resize it per platform (Instagram square / "
            "portrait / story, Facebook feed, WhatsApp status) with an "
            "optional watermark and price overlay. Call this when the "
            "owner sends a product photo and wants it shop-ready, or "
            "says 'product shot' / 'make this a listing photo'. "
            "image_path=<saved photo path>; sku=<SKU to file it under>; "
            "background=<hex, default #ffffff>; platforms=<comma list, "
            "default all>; watermark=<text>; logo=<logo file path>; "
            "price_text=<e.g. ₦12,500, shown as a bottom band>; "
            "grade_preset=<studio filter, default vibrant>. Returns the "
            "per-platform file paths and which background-removal rung "
            "ran. With sku set, every output is filed in the photo "
            "library under that SKU."),
        capability=Capability.FS_WRITE,
    )
    def product_shot(image_path: str, *, sku: str = "",
                     background: str = "#ffffff", platforms: str = "",
                     watermark: str = "", logo: str = "",
                     price_text: str = "",
                     grade_preset: str = "vibrant") -> dict[str, Any]:
        from ..media_edit.productshot import PhotoLibrary, default_photo_library_path
        from ..media_edit.productshot import product_shot as _shot

        src = Path(str(image_path or "")).expanduser()
        if not src.exists():
            raise ValueError(f"no such photo: {src}")
        out = _out_dir(context, "product_shots")
        result = _shot(src, background=background or "#ffffff",
                       platforms=_parse_platforms(platforms) or None,
                       watermark=watermark or None,
                       logo=str(logo) or None,
                       price_text=price_text or None,
                       grade_preset=grade_preset or None,
                       out_dir=out)
        linked: list[dict[str, Any]] = []
        if sku:
            lib = PhotoLibrary(default_photo_library_path(_home_of(context)))
            linked.append(lib.link(sku, result["master"], role="master"))
            for platform, path in result["outputs"].items():
                linked.append(lib.link(sku, path, platform=platform,
                                       role=platform))
            result["library"] = {"sku": sku, "linked": len(linked)}
        return result

    @registry.register(
        "make_flyer",
        description=(
            "Generate a post-ready promo flyer for a shop product: "
            "sale / new_arrival / restock template, brand kit colours "
            "and fonts, the product's photo, and — only when the shop "
            "record actually carries them — its real price and stock. "
            "A price is never invented: a product with no price in the "
            "shop gets a flyer with no price on it. product=<product id "
            "or name as listed in the shop>; template=<sale|new_arrival|"
            "restock>; offer=<e.g. '20% off', 'buy 2 get 1 free'>; "
            "size=<instagram_portrait|instagram_square|instagram_story|"
            "facebook_feed|whatsapp_status>; art_prompt=<optional AI-art "
            "background prompt>; photo_path=<optional product photo, "
            "defaults to the photo library's shot for the SKU>. Returns "
            "the flyer PNG path, its editable .figcraft design document, "
            "and whether price/stock were shown."),
        capability=Capability.FS_WRITE,
    )
    def make_flyer(product: str, *, template: str = "sale",
                   offer: str = "", size: str = "instagram_portrait",
                   art_prompt: str = "", photo_path: str = "") -> dict[str, Any]:
        from ..media.promo import (
            BrandKit,
            default_brand_kit_path,
            find_product_candidates,
            resolve_product,
        )
        from ..media.promo import make_flyer as _flyer
        from ..media_edit.productshot import PhotoLibrary, default_photo_library_path

        home = _home_of(context)
        products = _shop_products(home)
        row = resolve_product(products, product)
        if row is None:
            cands = find_product_candidates(products, product)
            if cands:
                names = ", ".join(str(c.get("name") or c.get("id"))
                                  for c in cands[:5])
                raise ValueError(
                    f"no single product matches {product!r}; did you mean "
                    f"one of: {names}?")
            raise ValueError(
                f"no product {product!r} in the shop — list it with "
                f"/store products add first; a flyer never invents a "
                f"product or a price")
        photo = str(photo_path or "").strip()
        if not photo:
            lib = PhotoLibrary(default_photo_library_path(home))
            shots = lib.photos_for(str(row.get("id") or ""),
                                   platform="instagram_portrait")
            if not shots:
                shots = lib.photos_for(str(row.get("id") or ""))
            if shots:
                photo = str(shots[-1].get("path") or "")
        kit = BrandKit.load(default_brand_kit_path(home))
        out = _out_dir(context, "flyers")
        return _flyer(row, template=template, offer=offer,
                      brand_kit=kit,
                      photo_path=photo or None, size=size,
                      out_dir=out, art_prompt=art_prompt or None)

    @registry.register(
        "promo_calendar",
        description=(
            "The promo calendar: plan sale / new-arrival / restock "
            "flyers ahead. action=add schedules one (date=YYYY-MM-DD, "
            "template=sale|new_arrival|restock, product=<product id or "
            "name>, offer=<offer text>, size=<flyer size>); action=list "
            "shows planned (or all) entries; action=due lists entries "
            "due on or before a date (default today) — the flyers to "
            "make and post; action=mark_posted / mark_skipped closes an "
            "entry (entry_id=<id>). Nothing here posts by itself."),
        capability=Capability.FS_WRITE,
    )
    def promo_calendar(action: str = "list", *, date: str = "",
                       template: str = "sale", product: str = "",
                       offer: str = "", size: str = "instagram_portrait",
                       entry_id: str = "", status: str = "") -> dict[str, Any]:
        from ..media.promo import PromoCalendar, default_promo_calendar_path

        cal = PromoCalendar(default_promo_calendar_path(_home_of(context)))
        verb = (action or "list").strip().lower()
        if verb == "add":
            return {"entry": cal.add(date, template, product, offer=offer,
                                     size=size)}
        if verb == "list":
            return {"entries": cal.list(status=status or None)}
        if verb == "due":
            return {"due": cal.due(date or None), "date": date or "today"}
        if verb in ("mark_posted", "mark_skipped"):
            marked = cal.mark(entry_id, "posted" if verb == "mark_posted"
                              else "skipped")
            if marked is None:
                raise ValueError(f"no promo entry {entry_id!r}")
            return {"entry": marked}
        raise ValueError(
            f"unknown promo_calendar action {action!r}; use "
            f"add|list|due|mark_posted|mark_skipped")

    @registry.register(
        "photo_library",
        description=(
            "The photo-to-SKU library: which product photos belong to "
            "which SKU. action=link files a photo under a SKU "
            "(sku=<SKU>, path=<photo path>, platform=<platform or ''>, "
            "note=<note>); action=list shows a SKU's photos "
            "(sku=<SKU>, platform=<optional>); action=skus lists every "
            "SKU with photos; action=unlink removes one link "
            "(sku=<SKU>, path=<photo path>)."),
        capability=Capability.FS_READ,
    )
    def photo_library(action: str = "list", *, sku: str = "",
                      path: str = "", platform: str = "",
                      note: str = "") -> dict[str, Any]:
        from ..media_edit.productshot import PhotoLibrary, default_photo_library_path

        lib = PhotoLibrary(default_photo_library_path(_home_of(context)))
        verb = (action or "list").strip().lower()
        if verb == "link":
            return {"photo": lib.link(sku, path, platform=platform,
                                      note=note)}
        if verb == "list":
            return {"sku": sku, "photos": lib.photos_for(
                sku, platform=platform or None)}
        if verb == "skus":
            return {"skus": lib.skus(), "total_photos": len(lib)}
        if verb == "unlink":
            return {"removed": lib.unlink(sku, path)}
        raise ValueError(
            f"unknown photo_library action {action!r}; use "
            f"link|list|skus|unlink")
