"""peacethefirst house registry: real channels, products, assets."""
from pathlib import Path

from nomorals.core.branding import (
    HOUSE_ASSETS, HOUSE_LINKS, HOUSE_PRODUCTS, house_card,
)

ROOT = Path(__file__).resolve().parents[1]


def test_house_channels_real():
    assert HOUSE_LINKS["telegram"] == "https://t.me/mjhmtgrg"
    assert HOUSE_LINKS["whatsapp"] == (
        "https://whatsapp.com/channel/0029Vb98gZO1noz9cuVDbo47")


def test_house_card_and_products():
    card = house_card()
    for name, _desc, repo in HOUSE_PRODUCTS:
        assert name in card and repo in card
    assert "t.me/mjhmtgrg" in house_card("channel")
    assert "Think Creativity" in card


def test_house_assets_ship():
    for rel in HOUSE_ASSETS.values():
        p = ROOT / rel
        assert p.is_file() and p.stat().st_size > 10_000, rel
