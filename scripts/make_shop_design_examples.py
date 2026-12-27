"""Worked examples for business-operator Devon, slice C (census gaps 7-8).

Generates, from a CODE-DRAWN sample product photo (no fetched or
copyrighted image):

1. a product shot (all five platforms + master), filed under SKU
   ANK-01 in a demo photo library;
2. a sale flyer for the sample product, priced from the demo shop
   record (never invented), with the product shot as its photo.

Usage: python3 scripts/make_shop_design_examples.py [--out DIR]
Outputs land in examples/shop-design/ by default, with a manifest.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from PIL import Image, ImageDraw  # noqa: E402


def sample_product_photo(path: Path) -> Path:
    """A code-drawn product photo: a red ankara dress on a busy
    two-tone background (the same builder the tests use)."""
    img = Image.new("RGB", (800, 1000), (200, 180, 140))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 400, 1000], fill=(90, 120, 200))
    draw.rectangle([400, 0, 800, 1000], fill=(200, 180, 90))
    draw.ellipse([300, 120, 500, 320], fill=(240, 200, 180))
    draw.polygon([(300, 320), (500, 320), (560, 920), (240, 920)],
                 fill=(220, 60, 90))
    draw.rectangle([240, 920, 560, 960], fill=(180, 40, 70))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def main() -> int:
    from nomorals.commerce.store import CommerceStore, default_commerce_path
    from nomorals.media.promo import BrandKit, make_flyer
    from nomorals.media_edit.productshot import (
        PhotoLibrary,
        default_photo_library_path,
        product_shot,
    )

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "examples" / "shop-design"))
    args = ap.parse_args()
    out = Path(args.out)
    home = out / "demo-home"
    (out / "shots").mkdir(parents=True, exist_ok=True)

    photo = sample_product_photo(out / "sample-product-photo.jpg")
    product = {"id": "ANK-01", "name": "Ankara Dress",
               "price_minor": 1250000, "currency": "NGN",
               "description": "A-line ankara dress", "tags": ["ankara"],
               "category": "dresses", "stock": 3}
    store = CommerceStore(default_commerce_path(home))
    catalog = store.catalog()
    catalog.upsert(product)
    store.save_catalog(catalog)

    shot = product_shot(photo, out_dir=out / "shots",
                        watermark="Ada Styles", price_text="₦12,500")
    lib = PhotoLibrary(default_photo_library_path(home))
    lib.link("ANK-01", shot["master"], role="master")
    for platform, path in shot["outputs"].items():
        lib.link("ANK-01", path, platform=platform, role=platform)

    flyer = make_flyer(
        product, template="sale", offer="20% off",
        brand_kit=BrandKit(shop_name="Ada Styles",
                           tagline="Wear the story"),
        photo_path=shot["outputs"]["instagram_portrait"],
        size="instagram_portrait", out_dir=out / "flyers")

    manifest = {
        "sample_photo": str(photo),
        "product": product,
        "product_shot": shot,
        "photo_library": str(default_photo_library_path(home)),
        "flyer": flyer,
    }
    (out / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    print(f"sample photo: {photo}")
    print(f"master shot:  {shot['master']}")
    for platform, path in shot["outputs"].items():
        with Image.open(path) as im:
            print(f"  {platform}: {path} {im.size}")
    print(f"background removal: {shot['background_removed']} "
          f"(rung {shot['bg_rung']}) — {shot['bg_detail']}")
    print(f"flyer:        {flyer['path']} "
          f"{flyer['dimensions']} price {flyer['price_text']} "
          f"stock {flyer['stock_text']}")
    print(f"design doc:   {flyer['design_path']}")
    print(f"manifest:     {out / 'MANIFEST.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
