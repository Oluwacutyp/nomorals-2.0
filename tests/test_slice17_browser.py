"""Slice 17 — browser: the attached vendor tab's silent ``html()`` (D1)
and Devon's own browser surfaced distinctly (D2).
"""

from types import SimpleNamespace

import pytest

from nomorals.browser.engines import EngineError, ExternalTabAdapter


def _adapter():
    # Unreachable CDP base: live reads fall back without network.
    return ExternalTabAdapter("http://127.0.0.1:9", "https://example.com",
                              engine="octo", profile_id="p1")


# ── D1: honest html() ───────────────────────────────────────────────


def test_external_tab_html_raises_like_its_siblings():
    tab = _adapter()
    with pytest.raises(EngineError, match="Node live view"):
        tab.html()
    for call in (lambda: tab.reload(),
                 lambda: tab.screenshot_png(),
                 lambda: tab.click_norm(0.5, 0.5),
                 lambda: tab.type_text("x"),
                 lambda: tab.press_key("Enter"),
                 lambda: tab.scroll_norm(0.0, 1.0)):
        with pytest.raises(EngineError, match="Node live view"):
            call()


def test_external_tab_reads_still_work():
    tab = _adapter()
    assert tab.url == "https://example.com"
    assert tab.title == ""
    assert tab.cdp_http_url == "http://127.0.0.1:9"
    assert tab.tab_id == "external-octo-p1"
    tab.close()  # nothing to close; must not raise


def test_solver_treats_raised_html_as_unreadable():
    # The one defensive consumer: a raise must read as "could not read",
    # never as "the wall is gone".
    from nomorals.browser.tab_tools import docs_for_tab_checked

    docs, main_read = docs_for_tab_checked(_adapter())
    assert main_read is False
    assert docs == [{"url": "https://example.com", "html": ""}]


# ── D2: Devon's own browser, distinctly surfaced ────────────────────


def _browser_registry(tmp_path):
    from nomorals.tools import browser as browser_tools
    from nomorals.tools.registry import ToolRegistry

    def _resolve(rel):
        return str(tmp_path / rel)

    settings = SimpleNamespace(resolve=_resolve)
    context = SimpleNamespace(settings=settings)
    registry = ToolRegistry(context=context)
    browser_tools.register(registry)
    return registry


def test_browser_status_profiles_lists_devons_own_profiles(tmp_path):
    from nomorals.browser.devon_browser import DevonBrowserStore

    store = DevonBrowserStore(tmp_path / "data" / "devon-browser")
    store.create("devon-main", preset="windows-chrome")
    store.create("devon-alt", preset="macos-chrome")
    registry = _browser_registry(tmp_path)
    spec = registry.get("browser_status")
    assert spec is not None
    out = spec.fn(action="profiles")
    assert out["action"] == "profiles"
    assert "windows-chrome" in out["fingerprint_presets"]
    names = {p["name"] for p in out["devon_profiles"]}
    assert names == {"devon-main", "devon-alt"}
    assert all(p["engine"] == "devon" for p in out["devon_profiles"])
    assert all(p["preset"] for p in out["devon_profiles"])


def test_browser_status_profiles_empty_store_is_honest(tmp_path):
    registry = _browser_registry(tmp_path)
    out = registry.get("browser_status").fn(action="profiles")
    assert out["devon_profiles"] == []
    assert "error" not in out
