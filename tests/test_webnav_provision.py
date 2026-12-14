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


# ── status must not over-report the engine ─────────────────────────
#
# The pip-kind detector used to check only that the ``playwright``
# module is importable — a box with the package but no Chromium
# build on disk read as "installed", while ``/models verify``
# (whose warm step re-verifies with playwright_usable, i.e. the
# on-disk Chromium check) disagreed. Status now requires both
# halves and names them separately.

def _playwright_entry():
    from nomorals.tools.provisioning_registry import entry_by_id

    entry = entry_by_id("playwright-chromium")
    assert entry is not None
    return entry


def _fake_package_present(monkeypatch):
    """Simulate the pip package importable, no browser binary."""
    from nomorals.browser import provision as bp
    from nomorals.tools import provisioning_registry as pr

    monkeypatch.setattr(pr, "_module_present",
                        lambda m: m == "playwright")
    monkeypatch.setattr(bp, "chromium_present", lambda *a, **k: False)


def test_status_package_without_browser_is_missing(monkeypatch):
    from nomorals.tools.provisioning_registry import detect_entry

    _fake_package_present(monkeypatch)
    installed, detail = detect_entry(_playwright_entry())
    assert installed is False
    assert "module playwright present" in detail
    assert "Chromium browser missing" in detail
    assert "/models install playwright-chromium" in detail


def test_status_and_verify_agree_package_without_browser(monkeypatch):
    from nomorals.tools import models_provision as mp
    from nomorals.tools.provisioning_registry import (
        detect_entry,
        verify_entry,
    )

    _fake_package_present(monkeypatch)
    entry = _playwright_entry()
    installed, _detail = detect_entry(entry)
    assert installed is False
    # verify at quick depth is the same detect_entry — it must agree
    # with status instead of reporting the engine verified.
    verdict = verify_entry(entry, run=lambda *a, **k: None, depth="quick")
    assert verdict["ok"] is False
    assert verdict["status"] == "missing"
    # ... and so must the /models status surface itself.
    mp._invalidate_detect_cache("playwright-chromium")
    rows = mp.status_rows(["playwright-chromium"])
    assert len(rows) == 1
    assert rows[0]["installed"] is False
    assert "Chromium browser missing" in rows[0]["detail"]


def test_status_both_halves_present_is_installed(monkeypatch):
    from nomorals.browser import provision as bp
    from nomorals.tools import provisioning_registry as pr
    from nomorals.tools.provisioning_registry import detect_entry

    monkeypatch.setattr(pr, "_module_present", lambda m: True)
    monkeypatch.setattr(bp, "chromium_present", lambda *a, **k: True)
    installed, detail = detect_entry(_playwright_entry())
    assert installed is True
    assert "module playwright present" in detail
    assert "Chromium browser present" in detail


def test_status_neither_half_present_is_missing(monkeypatch):
    from nomorals.browser import provision as bp
    from nomorals.tools import provisioning_registry as pr
    from nomorals.tools.provisioning_registry import detect_entry

    monkeypatch.setattr(pr, "_module_present", lambda m: False)
    monkeypatch.setattr(bp, "chromium_present", lambda *a, **k: False)
    installed, detail = detect_entry(_playwright_entry())
    assert installed is False
    assert "module playwright missing" in detail
    assert "Chromium browser missing" in detail


def test_plain_pip_entry_still_module_only(monkeypatch):
    """Entries without a detect hook keep the old module-only read."""
    from nomorals.tools.provisioning_registry import (
        ProvisionEntry,
        detect_entry,
    )

    entry = ProvisionEntry(id="plain-pip", family="test", label="plain",
                           kind="pip", pip="fastembed", module="fastembed")
    from nomorals.tools import provisioning_registry as pr

    monkeypatch.setattr(pr, "_module_present",
                        lambda m: m == "fastembed")
    installed, detail = detect_entry(entry)
    assert installed is True
    assert detail == "module fastembed present"
