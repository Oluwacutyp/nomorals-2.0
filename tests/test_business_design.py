"""Tests for business-operator Devon, slice C (census gaps 7–8):
product-shot pipeline + photo-to-SKU library, promo/flyer generator
+ brand kit + promo calendar, brain tools, and chat tail parsing.

The sample product photo is DRAWN WITH CODE (a dress shape on a
busy background) — no fetched or copyrighted image anywhere.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from nomorals.commerce.store import CommerceStore, default_commerce_path
from nomorals.media.design.model import DesignDocument
from nomorals.media.promo import (
    BrandKit,
    PromoCalendar,
    build_flyer_document,
    find_product_candidates,
    format_price,
    make_flyer,
    resolve_product,
)
from nomorals.media_edit.images import MediaEditError
from nomorals.media_edit.productshot import (
    PLATFORM_SIZES,
    PhotoLibrary,
    batch_product_shot,
    load_platform_sizes,
    platform_sizes,
    product_shot,
)

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

def sample_product_photo(path: Path, size: tuple[int, int] = (800, 1000)) -> Path:
    """A code-drawn product photo: a red dress shape (ellipse head,
    trapezoid body) on a busy two-tone background. Deterministic,
    no external image."""
    img = Image.new("RGB", size, (200, 180, 140))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, size[0] // 2, size[1]], fill=(90, 120, 200))
    draw.rectangle([size[0] // 2, 0, size[0], size[1]], fill=(200, 180, 90))
    cx = size[0] // 2
    draw.ellipse([cx - 100, 120, cx + 100, 320], fill=(240, 200, 180))
    draw.polygon([(cx - 100, 320), (cx + 100, 320),
                  (cx + 160, size[1] - 80), (cx - 160, size[1] - 80)],
                 fill=(220, 60, 90))
    draw.rectangle([cx - 160, size[1] - 80, cx + 160, size[1] - 40],
                   fill=(180, 40, 70))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


@pytest.fixture()
def photo(tmp_path: Path) -> Path:
    return sample_product_photo(tmp_path / "dress.jpg")


@pytest.fixture()
def product() -> dict:
    return {"id": "ANK-01", "name": "Ankara Dress",
            "price_minor": 1250000, "currency": "NGN",
            "description": "A-line ankara dress", "tags": ["ankara"],
            "category": "dresses", "stock": 3}


# ---------------------------------------------------------------------------
# product-shot pipeline
# ---------------------------------------------------------------------------

def test_platform_sizes_are_real_and_configurable():
    assert PLATFORM_SIZES["instagram_square"] == (1080, 1080)
    assert PLATFORM_SIZES["instagram_portrait"] == (1080, 1350)
    assert PLATFORM_SIZES["instagram_story"] == (1080, 1920)
    assert PLATFORM_SIZES["facebook_feed"] == (1200, 630)
    assert PLATFORM_SIZES["whatsapp_status"] == (1080, 1920)
    merged = platform_sizes({"jumia_listing": [1000, 1000],
                             "instagram_square": "720x720"})
    assert merged["jumia_listing"] == (1000, 1000)
    assert merged["instagram_square"] == (720, 720)
    with pytest.raises(MediaEditError):
        platform_sizes({"bad": "not-a-size"})


def test_load_platform_sizes_missing_file_is_builtin(tmp_path: Path):
    assert load_platform_sizes(tmp_path / "nope.json") == PLATFORM_SIZES
    cfg = tmp_path / "sizes.json"
    cfg.write_text(json.dumps({"instagram_square": [500, 500]}))
    assert load_platform_sizes(cfg)["instagram_square"] == (500, 500)
    cfg.write_text("{not json")
    with pytest.raises(MediaEditError):
        load_platform_sizes(cfg)


def test_product_shot_all_platforms_exact_sizes(photo: Path, tmp_path: Path):
    out = tmp_path / "shots"
    result = product_shot(photo, out_dir=out, watermark="Ada Styles",
                          price_text="₦12,500")
    assert set(result["outputs"]) == set(PLATFORM_SIZES)
    for platform, (w, h) in PLATFORM_SIZES.items():
        p = Path(result["outputs"][platform])
        assert p.exists(), platform
        with Image.open(p) as im:
            assert im.size == (w, h), platform
    master = Path(result["master"])
    assert master.exists()
    with Image.open(master) as im:
        assert im.size == (1600, 1600)
        # The removed background is really gone: the master is
        # mostly the clean background colour, not the photo's busy
        # backdrop (regression: grading once resurrected the
        # background by dropping the cutout's alpha).
        px = im.convert("RGB")
        white = sum(1 for p in px.getdata() if p == (255, 255, 255))
        assert white / (1600 * 1600) > 0.2
        assert px.getpixel((10, 10)) == (255, 255, 255)
    # The rung is always named — never a silent fallback.
    assert result["bg_rung"]
    assert result["bg_detail"]
    assert isinstance(result["background_removed"], bool)
    assert Path(result["source"]) == photo


def test_product_shot_price_band_and_watermark_change_pixels(
        photo: Path, tmp_path: Path):
    plain = product_shot(photo, out_dir=tmp_path / "a", grade_preset=None,
                         remove_bg=False)
    priced = product_shot(photo, out_dir=tmp_path / "b", grade_preset=None,
                          remove_bg=False, price_text="₦12,500",
                          watermark="Ada Styles")
    sq = "instagram_square"
    with Image.open(plain["outputs"][sq]) as a, \
            Image.open(priced["outputs"][sq]) as b:
        assert a.size == b.size
        diff = sum(1 for x, y in zip(a.convert("RGB").getdata(),
                                     b.convert("RGB").getdata()) if x != y)
        assert diff > 1000  # the band + watermark really drew


def test_product_shot_subset_and_unknown_platform(photo: Path, tmp_path: Path):
    result = product_shot(photo, platforms=["instagram_square"],
                          out_dir=tmp_path)
    assert list(result["outputs"]) == ["instagram_square"]
    with pytest.raises(MediaEditError):
        product_shot(photo, platforms=["myspace"], out_dir=tmp_path)
    with pytest.raises(MediaEditError):
        product_shot(tmp_path / "missing.jpg", out_dir=tmp_path)


def test_product_shot_source_never_touched(photo: Path, tmp_path: Path):
    before = photo.read_bytes()
    product_shot(photo, out_dir=tmp_path)
    assert photo.read_bytes() == before


def test_batch_product_shot_records_failures(tmp_path: Path):
    src = tmp_path / "in"
    sample_product_photo(src / "ok.jpg")
    (src / "broken.jpg").write_bytes(b"not an image at all")
    result = batch_product_shot(src, out_dir=tmp_path / "out",
                                platforms=["instagram_square"])
    assert result["count"] == 1
    assert result["failed"] == 1
    assert "broken.jpg" in result["failures"]
    assert "ok.jpg" in result["done"]


# ---------------------------------------------------------------------------
# photo-to-SKU library
# ---------------------------------------------------------------------------

def test_photo_library_link_list_unlink(tmp_path: Path, photo: Path):
    lib = PhotoLibrary(tmp_path / "lib.json")
    row = lib.link("ANK-01", photo, platform="instagram_square")
    assert row["sku"] == "ANK-01"
    assert lib.photos_for("ANK-01")[0]["path"] == str(photo)
    assert lib.photos_for("ANK-01", platform="instagram_story") == []
    assert lib.photos_for("ANK-01", platform="instagram_square")[0] == row
    assert lib.skus() == ["ANK-01"]
    # Re-linking the same (sku, path, platform) updates, not duplicates.
    lib.link("ANK-01", photo, platform="instagram_square", note="hero")
    assert len(lib) == 1
    assert lib.photos_for("ANK-01")[0]["note"] == "hero"
    # Persistence across instances.
    assert PhotoLibrary(tmp_path / "lib.json").photos_for("ANK-01")
    assert lib.unlink("ANK-01", photo) is True
    assert lib.unlink("ANK-01", photo) is False
    assert lib.photos_for("ANK-01") == []
    with pytest.raises(MediaEditError):
        lib.link("", photo)


def test_photo_library_corrupt_file_quarantined(tmp_path: Path):
    bad = tmp_path / "lib.json"
    bad.write_text("{broken")
    with pytest.raises(ValueError):
        PhotoLibrary(bad)
    assert bad.with_name(bad.name + ".corrupt-1").exists() or \
        len(list(tmp_path.glob("lib.json.corrupt-*"))) == 1


# ---------------------------------------------------------------------------
# brand kit + price formatting + product resolution
# ---------------------------------------------------------------------------

def test_brand_kit_roundtrip_and_bad_json(tmp_path: Path):
    kit = BrandKit(shop_name="Ada Styles", primary="#111111",
                   accent="#e94560", tagline="Wear the story")
    p = tmp_path / "kit.json"
    kit.save(p)
    loaded = BrandKit.load(p)
    assert loaded == kit
    assert BrandKit.load(tmp_path / "missing.json") == BrandKit()
    p.write_text("nope")
    with pytest.raises(ValueError):
        BrandKit.load(p)


def test_format_price_never_invents():
    assert format_price(None) is None
    assert format_price(1250000, "NGN") == "₦12,500"
    assert format_price(129950, "NGN") == "₦1,299.50"
    assert format_price(2500, "USD") == "$25"
    assert format_price("not-a-number") is None


def test_resolve_product(product: dict):
    rows = [product,
            {"id": "ANK-02", "name": "Ankara Skirt", "price_minor": 800000,
             "currency": "NGN", "stock": 0}]
    assert resolve_product(rows, "ANK-01")["name"] == "Ankara Dress"
    assert resolve_product(rows, "ankara dress")["id"] == "ANK-01"
    assert resolve_product(rows, "ankara") is None  # ambiguous
    assert [c["id"] for c in find_product_candidates(rows, "ankara")] == \
        ["ANK-01", "ANK-02"]
    assert resolve_product(rows, "nope") is None
    assert resolve_product(rows, "") is None


# ---------------------------------------------------------------------------
# flyer generator
# ---------------------------------------------------------------------------

def test_flyer_design_path_dimensions_and_readable_type(
        product: dict, photo: Path, tmp_path: Path):
    from nomorals.media_edit.productshot import product_shot as _shot
    shot = _shot(photo, platforms=["instagram_portrait"],
                 out_dir=tmp_path / "shots")
    result = make_flyer(product, template="sale", offer="20% off",
                        brand_kit=BrandKit(shop_name="Ada Styles"),
                        photo_path=shot["outputs"]["instagram_portrait"],
                        size="instagram_portrait",
                        out_dir=tmp_path / "flyers")
    assert result["price_shown"] is True
    assert result["price_text"] == "₦12,500"
    assert result["stock_shown"] is True
    assert result["stock_text"] == "Only 3 left in stock"
    assert result["photo_used"] is True
    assert result["dimensions"] == [1080, 1350]
    assert result["unrendered"] == []
    png = Path(result["path"])
    assert png.exists()
    with Image.open(png) as im:
        assert im.size == (1080, 1350)
        # Readability: the badge strip is the accent colour, the
        # photo area is not blank, the footer area is not blank.
        px = im.convert("RGB")
        assert px.getpixel((540, 20)) != px.getpixel((540, 700))
    design = Path(str(result["design_path"]))
    assert design.exists()
    doc = DesignDocument.from_bytes(design.read_bytes())
    assert "Ankara Dress" in json.dumps(doc.to_dict())


def test_flyer_all_sizes_and_templates(product: dict, tmp_path: Path):
    for size, (w, h) in {"instagram_square": (1080, 1080),
                         "facebook_feed": (1200, 630),
                         "instagram_story": (1080, 1920)}.items():
        for template in ("sale", "new_arrival", "restock"):
            result = make_flyer(product, template=template,
                                offer="20% off", size=size,
                                out_dir=tmp_path / "f")
            with Image.open(result["path"]) as im:
                assert im.size == (w, h), (size, template)
            assert result["template"] == template


def test_flyer_never_invents_price_or_stock(tmp_path: Path):
    bare = {"id": "X-9", "name": "Mystery Top", "price_minor": None,
            "stock": 0}
    result = make_flyer(bare, template="new_arrival", offer="",
                        out_dir=tmp_path)
    assert result["price_shown"] is False
    assert result["price_text"] is None
    assert result["stock_shown"] is False
    assert Path(result["path"]).exists()
    with pytest.raises(ValueError):
        make_flyer(bare, template="black-friday", out_dir=tmp_path)
    with pytest.raises(ValueError):
        make_flyer(bare, template="sale", size="a4", out_dir=tmp_path)


def test_flyer_document_without_photo_still_renders(product: dict):
    doc = build_flyer_document(product, template="restock", offer="",
                               price_text="₦12,500", stock_text="In stock")
    from nomorals.media.design.render import render_frame
    frame_id = int(doc.children(int(doc.current_page))[0]["id"])
    png_bytes, info = render_frame(doc, frame_id)
    assert info["unrendered"] == []
    assert len(png_bytes) > 1000


def test_flyer_art_path_uses_make_poster(product: dict, tmp_path: Path):
    from tests.test_poster_pipeline import _fake_generate_factory
    seen: dict = {}
    result = make_flyer(product, template="sale", offer="20% off",
                        art_prompt="bright market stall, ankara fabric",
                        generate=_fake_generate_factory(tmp_path, seen),
                        out_dir=tmp_path)
    assert result["photo_used"] is False
    assert result["price_shown"] is True
    assert seen["prompt"] == "bright market stall, ankara fabric"
    assert seen["kwargs"]["aspect_ratio"] == "4:5"
    assert Path(result["path"]).exists()
    with Image.open(result["path"]) as im:
        assert im.size == (360, 640)  # the fake art's size, composited


# ---------------------------------------------------------------------------
# promo calendar
# ---------------------------------------------------------------------------

def test_promo_calendar_add_due_mark(tmp_path: Path):
    cal = PromoCalendar(tmp_path / "cal.json")
    e1 = cal.add("2026-12-20", "sale", "ANK-01", offer="20% off")
    e2 = cal.add("2026-12-25", "new_arrival", "ANK-02")
    assert cal.due("2026-12-19") == []
    assert [e["id"] for e in cal.due("2026-12-20")] == [e1["id"]]
    assert len(cal.due("2026-12-26")) == 2
    assert cal.list(status="planned")[0]["template"] == "sale"
    marked = cal.mark(e1["id"], "posted")
    assert marked is not None and marked["status"] == "posted"
    assert cal.due("2026-12-26") == [e2]
    assert cal.mark("nope", "posted") is None
    with pytest.raises(ValueError):
        cal.mark(e2["id"], "done")
    with pytest.raises(ValueError):
        cal.add("20 Dec", "sale", "ANK-01")
    with pytest.raises(ValueError):
        cal.add("2026-12-20", "black-friday", "ANK-01")
    # Persistence.
    assert len(PromoCalendar(tmp_path / "cal.json").list()) == 2


# ---------------------------------------------------------------------------
# brain tools (via a capturing fake registry)
# ---------------------------------------------------------------------------

class _FakeRegistry:
    def __init__(self, context):
        self.context = context
        self.tools: dict[str, object] = {}

    def register(self, name, *, description="", capability=None, **_kw):
        def deco(fn):
            self.tools[name] = fn
            return fn
        return deco


class _Ctx:
    def __init__(self, home: Path, workspace: Path):
        self.workspace = str(workspace)
        self.settings = type("S", (), {"home": str(home)})()


def _register_tools(home: Path, workspace: Path) -> dict[str, object]:
    from nomorals.tools.shop_design import register
    reg = _FakeRegistry(_Ctx(home, workspace))
    register(reg)
    return reg.tools


def _seed_store(home: Path, product: dict) -> None:
    store = CommerceStore(default_commerce_path(home))
    catalog = store.catalog()
    catalog.upsert(product)
    store.save_catalog(catalog)


def test_tools_registered_and_product_shot_tool(
        photo: Path, tmp_path: Path):
    tools = _register_tools(tmp_path / "home", tmp_path / "ws")
    assert set(tools) == {"product_shot", "make_flyer",
                          "promo_calendar", "photo_library"}
    result = tools["product_shot"](str(photo), sku="ANK-01",
                                   platforms="instagram_square",
                                   price_text="₦12,500")
    assert result["outputs"]["instagram_square"]
    lib = PhotoLibrary(tmp_path / "home" / "shop" / "photo_library.json")
    assert lib.photos_for("ANK-01")
    assert tools["photo_library"]("skus")["skus"] == ["ANK-01"]


def test_make_flyer_tool_reads_real_shop_data(
        photo: Path, product: dict, tmp_path: Path):
    home, ws = tmp_path / "home", tmp_path / "ws"
    _seed_store(home, product)
    tools = _register_tools(home, ws)
    shot = tools["product_shot"](str(photo), sku="ANK-01",
                                 platforms="instagram_portrait")
    assert shot["outputs"]
    result = tools["make_flyer"]("ankara dress", template="sale",
                                 offer="20% off")
    assert result["price_shown"] is True
    assert result["price_text"] == "₦12,500"
    assert result["photo_used"] is True
    assert Path(result["path"]).exists()
    with pytest.raises(ValueError, match="no product"):
        tools["make_flyer"]("not a real product")
    with pytest.raises(ValueError, match="did you mean"):
        _seed_store(home, {"id": "ANK-02", "name": "Ankara Skirt",
                           "price_minor": 800000, "currency": "NGN",
                           "stock": 5})
        tools["make_flyer"]("ankara")


def test_promo_calendar_tool(tmp_path: Path):
    tools = _register_tools(tmp_path / "home", tmp_path / "ws")
    added = tools["promo_calendar"]("add", date="2026-12-20",
                                    template="restock", product="ANK-01",
                                    offer="back soon")
    assert added["entry"]["status"] == "planned"
    assert len(tools["promo_calendar"]("due", date="2026-12-20")["due"]) == 1
    marked = tools["promo_calendar"](
        "mark_posted", entry_id=added["entry"]["id"])
    assert marked["entry"]["status"] == "posted"
    assert tools["promo_calendar"]("due", date="2026-12-20")["due"] == []
    with pytest.raises(ValueError):
        tools["promo_calendar"]("explode")


# ---------------------------------------------------------------------------
# chat tail parsing
# ---------------------------------------------------------------------------

def test_parse_productshot_tail():
    from nomorals.agents.partner.runtime_makers import _parse_productshot_tail
    opts = _parse_productshot_tail(
        "sku ANK-01 bg #111111 platforms instagram_square,facebook_feed "
        "price ₦12,500 watermark Ada Styles")
    assert opts["sku"] == "ANK-01"
    assert opts["background"] == "#111111"
    assert opts["platforms"] == ["instagram_square", "facebook_feed"]
    assert opts["price"] == "₦12,500"
    assert opts["watermark"] == "Ada Styles"
    assert _parse_productshot_tail("")["background"] == "#ffffff"


def test_parse_flyer_tail():
    from nomorals.agents.partner.runtime_makers import _parse_flyer_tail
    assert _parse_flyer_tail("ankara dress | 20% off template=sale") == (
        "ankara dress", "20% off", "sale", "instagram_portrait", None)
    assert _parse_flyer_tail("ankara dress | 20% off size=instagram_square "
                             "art=bright stall") == (
        "ankara dress", "20% off", "sale", "instagram_square",
        "bright stall")
    assert _parse_flyer_tail("ankara dress") == (
        "ankara dress", "", "sale", "instagram_portrait", None)
