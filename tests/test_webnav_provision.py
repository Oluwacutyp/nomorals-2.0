"""Playwright/Chromium provisioning entry — present in /models registry."""
from __future__ import annotations


def test_playwright_chromium_entry_present():
    from nomorals.tools.provisioning_registry import entry_by_id

    entry = entry_by_id("playwright-chromium")
    assert entry is not None
    assert entry.kind == "pip"
    assert entry.pip == "playwright"
    assert entry.module == "playwright"
    assert entry.size_mb == 170
    assert entry.opt_in is False  # in the default working set
    assert "ensure_playwright" in entry.warm
    assert "nomorals.browser.provision" in entry.warm
    # The existing self-provisioner does the Chromium fetch — no
    # second installer, no new package.
    assert "playwright install" not in entry.warm
    assert entry_by_id("chromium") is entry


def test_playwright_chromium_in_default_install_set():
    from nomorals.tools import models_provision as mp

    assert "playwright-chromium" in mp.ALL_IDS
    assert "playwright-chromium" not in mp.OPT_IN_IDS
    wanted, unknown = mp.resolve_names(None)
    assert unknown == []
    assert "playwright-chromium" in wanted
    wanted2, unknown2 = mp.resolve_names(["playwright-chromium"])
    assert wanted2 == ["playwright-chromium"]
    assert unknown2 == []
    plan = mp.plan_models(["playwright-chromium"])
    assert plan["rows"] and plan["rows"][0]["id"] == "playwright-chromium"
    assert plan["rows"][0]["action"] != "opt-in"
