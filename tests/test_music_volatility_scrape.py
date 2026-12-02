"""platform_scrape volatility: a scraped page is a real volatility class.

Regression test for the 2026-12-02 boot defect: the lyrics ship
(7ae85e09) registered notjustok with volatility="platform_scrape"
but the taxonomy had no such value, so MusicSource.__post_init__
raised ValueError at import time, the whole music_sources package
failed to import, and the radio + focus_mix tool modules failed to
register at boot. The gap that let it ship: no test imported the
registry through the tool path — the lane's tests and the parent
spot-run never touched it. These tests close that gap.
"""

from nomorals.music_sources.registry import (
    MUSIC_REGISTRY,
    VALID_VOLATILITIES,
    VOLATILITY_HEALTH_HOURS,
    MusicSource,
    by_id,
    validate,
)
from nomorals.tools.registry import ToolRegistry


def _make_source(volatility="platform_scrape", **overrides):
    kwargs = {
        "id": "t",
        "name": "T",
        "source_class": "metadata",
        "auth": "none",
        "formats": [],
        "quality_ceiling": "metadata only",
        "licence": "Open (MIT-style)",
        "volatility": volatility,
        "bulk": False,
        "api": False,
        "bot_wall": False,
        "etiquette": "Fetch politely.",
        "notes": "Test row.",
    }
    kwargs.update(overrides)
    return MusicSource(**kwargs)


class TestPlatformScrape:
    def test_platform_scrape_is_a_valid_volatility(self):
        assert "platform_scrape" in VALID_VOLATILITIES
        src = _make_source("platform_scrape")
        assert src.health_check_hours == 6

    def test_platform_scrape_health_cadence_matches_platform_api(self):
        # A scraped page can change without notice (layout, bot wall),
        # so it is checked as often as an API: every 6 hours.
        assert VOLATILITY_HEALTH_HOURS["platform_scrape"] == 6
        assert (VOLATILITY_HEALTH_HOURS["platform_scrape"]
                == VOLATILITY_HEALTH_HOURS["platform_api"])

    def test_notjustok_row_is_scrape_not_api(self):
        # notjustok is a scraped page (api=False), never an API — the
        # distinction is real and must not be relabelled away.
        row = by_id("notjustok")
        assert row is not None
        assert row.volatility == "platform_scrape"
        assert row.api is False
        assert row.health_check_hours == 6

    def test_every_registry_entry_validates(self):
        # The registry is built at import time: one bad row breaks the
        # whole package import, so every row must validate.
        for source in MUSIC_REGISTRY:
            validate(source)


class TestToolRegistration:
    def test_radio_and_focus_mix_register(self):
        # The exact boot path: register_builtins() imports every tool
        # module and records failures instead of raising. The 2026-12-02
        # boot log showed radio + focus_mix down; soundtrack imports
        # the same package (lazily) so it is pinned too.
        registry = ToolRegistry().register_builtins()
        failed = {entry["module"]: entry["error"]
                  for entry in registry.failed_modules()}
        assert "radio" not in failed, failed.get("radio")
        assert "focus_mix" not in failed, failed.get("focus_mix")
        assert "soundtrack" not in failed, failed.get("soundtrack")
