"""Slice 196: the remaining ``nomorals/tools/`` home fallbacks honour NM_HOME.

Census (``docs/CAPS_SWEEP_SLICE196.md``) found fourteen genuine
NM_HOME-ignoring home resolutions in ``nomorals/tools/`` outside the
already-fixed ``commerce.py`` / ``price_history.py`` / ``deals.py``:
ten call-time defaults (one shared mechanism — resolve through the
home seam ``nomorals/core/paths.py`` at call time, the slice-194/195
shape) and the four ``*_standalone`` tools' ``_home_of``, which read
only the legacy ``NOMORALS_HOME`` env name and never ``NM_HOME``.
Each pin below drives the default with a sacrificial HOME and an
isolated NM_HOME; the unset tail asserts the default is byte-identical
to the old ``~/.nomorals`` location. No pin touches a PEP 562 lazy
constant (slice-166/168 freeze trap).
"""

from types import SimpleNamespace

import pytest


@pytest.fixture()
def _homes(tmp_path, monkeypatch):
    fakehome = tmp_path / "fakehome"
    fakehome.mkdir()
    monkeypatch.setenv("HOME", str(fakehome))
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    nmhome = tmp_path / "nmhome"
    monkeypatch.setenv("NM_HOME", str(nmhome))
    return SimpleNamespace(fakehome=fakehome, nmhome=nmhome,
                           monkeypatch=monkeypatch)


def test_tools_devon_os_snapshots_home_honours_nm_home(_homes):
    """Slice 196: ``devon_os._snapshot_manager()`` follows NM_HOME.

    Was ``Path.home() / ".nomorals"`` (frozen): snapshot home and DB
    always landed under the real home even with NM_HOME set.
    """
    from nomorals.tools.devon_os import _snapshot_manager

    m = _snapshot_manager()
    assert m.home == _homes.nmhome
    assert m.db_path == _homes.nmhome / "nomorals.db"
    moved = _homes.nmhome.parent / "nmhome_moved"
    _homes.monkeypatch.setenv("NM_HOME", str(moved))
    assert _snapshot_manager().home == moved
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    assert _snapshot_manager().home == _homes.fakehome / ".nomorals"


def test_tools_filesystem_media_allowlist_honours_nm_home(_homes):
    """Slice 196: ``filesystem.safe_media_path()`` follows NM_HOME.

    The media allowlist root was a frozen ``~/.nomorals`` literal, so
    inbound media under an isolated NM_HOME was rejected (fell through
    to ``safe_path`` and raised) while media under the real home was
    allowed. The allowlist root now resolves through the home seam.
    """
    from nomorals.core.errors import ValidationError
    from nomorals.tools.filesystem import safe_media_path

    ctx = SimpleNamespace(settings=SimpleNamespace(
        workspace_dir=str(_homes.nmhome.parent / "ws")))
    nm_media = str(_homes.nmhome / "data" / "media" / "telegram"
                   / "voice.ogg")
    fh_media = str(_homes.fakehome / ".nomorals" / "data" / "media"
                   / "telegram" / "voice.ogg")
    # NM_HOME set: only media under NM_HOME is allowlisted; media under
    # the real home is rejected (falls through to safe_path).
    assert safe_media_path(ctx, nm_media) == _homes.nmhome / "data" \
        / "media" / "telegram" / "voice.ogg"
    with pytest.raises(ValidationError):
        safe_media_path(ctx, fh_media)
    # NM_HOME unset: the allowlist is ~/.nomorals again, so the real-home
    # media path is allowed and the NM_HOME one is rejected.
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    assert safe_media_path(ctx, fh_media) == _homes.fakehome / ".nomorals" \
        / "data" / "media" / "telegram" / "voice.ogg"
    with pytest.raises(ValidationError):
        safe_media_path(ctx, nm_media)


def test_tools_imagedb_inbound_dir_honours_nm_home(_homes):
    """Slice 196: ``imagedb._resolve_image()`` follows NM_HOME.

    The ``settings.home`` fallback was the literal ``"~/.nomorals"``,
    so a URL download with no settings landed its inbound file under
    the real home. The fallback now resolves through the home seam.
    """
    from nomorals.tools.imagedb import _resolve_image

    class FakeResp:
        body = b"fake-png-bytes"

    class FakeClient:
        def get(self, ref):
            return FakeResp()

    target, _url = _resolve_image(
        None, "https://example.invalid/x.png", FakeClient())
    assert target is not None
    assert target.parent == _homes.nmhome / "media" / "inbound"
    assert target.exists()
    assert not (_homes.fakehome / ".nomorals").exists()
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    target2, _url = _resolve_image(
        None, "https://example.invalid/x.png", FakeClient())
    assert target2 is not None
    assert target2.parent == _homes.fakehome / ".nomorals" / "media" \
        / "inbound"


def test_tools_native_loader_cache_honours_nm_home(_homes):
    """Slice 196: ``tools/native/loader.py`` cache follows NM_HOME.

    Both ``_candidates()`` and ``_build_out()`` used a frozen
    ``~/.nomorals/cache`` literal for the nmhash .so cache. Both now
    resolve through the home seam (``nm_path("cache")``).
    """
    from nomorals.tools.native import loader

    cands = loader._candidates()
    assert cands[1] == _homes.nmhome / "cache" / "nmhash.so"
    assert loader._build_out() == _homes.nmhome / "cache" / "nmhash.so"
    assert (_homes.nmhome / "cache").is_dir()
    assert not (_homes.fakehome / ".nomorals").exists()
    moved = _homes.nmhome.parent / "nmhome_moved"
    _homes.monkeypatch.setenv("NM_HOME", str(moved))
    assert loader._build_out() == moved / "cache" / "nmhash.so"
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    assert loader._build_out() == _homes.fakehome / ".nomorals" / "cache" \
        / "nmhash.so"


def test_tools_proxylab_store_honours_nm_home(_homes):
    """Slice 196: ``ProxyLab`` store dir follows NM_HOME.

    The ``settings.home`` fallback was the literal ``"~/.nomorals"``,
    so a context without settings put the proxy pool under the real
    home. The fallback now resolves through the home seam.
    """
    from nomorals.tools.proxylab import ProxyLab

    lab = ProxyLab(SimpleNamespace())
    assert lab.store.dir == _homes.nmhome / "proxies"
    assert (_homes.nmhome / "proxies").is_dir()
    assert not (_homes.fakehome / ".nomorals").exists()
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    lab2 = ProxyLab(SimpleNamespace())
    assert lab2.store.dir == _homes.fakehome / ".nomorals" / "proxies"


def test_tools_regex_lab_store_honours_nm_home(_homes):
    """Slice 196: ``RegexLabStore`` default path follows NM_HOME.

    ``_default_home()`` was ``Path.home() / ".nomorals"`` (frozen), so
    the no-path store landed at ``~/.nomorals/data/regex_sessions.json``
    regardless of NM_HOME. It now resolves through the home seam.
    """
    from nomorals.tools.regex_lab import RegexLabStore

    store = RegexLabStore()
    assert store.path == str(_homes.nmhome / "data"
                             / "regex_sessions.json")
    explicit = _homes.nmhome.parent / "explicit.json"
    assert RegexLabStore(str(explicit)).path == str(explicit)
    moved = _homes.nmhome.parent / "nmhome_moved"
    _homes.monkeypatch.setenv("NM_HOME", str(moved))
    assert RegexLabStore().path == str(moved / "data"
                                       / "regex_sessions.json")
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    assert RegexLabStore().path == str(_homes.fakehome / ".nomorals"
                                       / "data" / "regex_sessions.json")


def test_tools_smarthome_db_honours_nm_home(_homes, monkeypatch):
    """Slice 196: ``smarthome._build_integration()`` follows NM_HOME.

    The no-DB fallback was ``os.path.expanduser("~/.nomorals")`` +
    ``smarthome.db`` (the deals/price-history shape), so the smart-home
    DB landed under the real home. It now resolves through the seam.
    """
    from nomorals.tools import smarthome

    monkeypatch.setattr(smarthome, "_integration", None)
    monkeypatch.setattr(smarthome, "_lazy_context", None)
    smarthome._build_integration()
    assert (_homes.nmhome / "smarthome.db").exists()
    assert not (_homes.fakehome / ".nomorals").exists()
    monkeypatch.setattr(smarthome, "_integration", None)
    monkeypatch.setattr(smarthome, "_lazy_context", None)
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    smarthome._build_integration()
    assert (_homes.fakehome / ".nomorals" / "smarthome.db").exists()


def test_tools_trace_view_out_dir_honours_nm_home(_homes):
    """Slice 196: ``trace_view.write_trace_page()`` follows NM_HOME.

    The no-``out_dir`` default was ``Path.home() / ".nomorals" /
    "traces"`` (frozen). It now resolves through the home seam.
    """
    from nomorals.tools.trace_view import write_trace_page

    p = write_trace_page("<html>pin</html>", "pin-page")
    assert p == _homes.nmhome / "traces" / "pin-page.html"
    assert p.read_text(encoding="utf-8") == "<html>pin</html>"
    assert not (_homes.fakehome / ".nomorals").exists()
    out = _homes.nmhome.parent / "elsewhere"
    assert write_trace_page("<html>pin</html>", "pin-page",
                            out_dir=out) == out / "pin-page.html"
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    assert write_trace_page("<html>pin</html>", "pin-page") == \
        _homes.fakehome / ".nomorals" / "traces" / "pin-page.html"


def test_tools_union_catalog_export_honours_nm_home(_homes):
    """Slice 196: ``union_catalog`` export default follows NM_HOME.

    The no-path export default was ``Path.home() / ".nomorals"`` +
    ``data/union_catalog.jsonl`` (frozen) when no settings home was
    available. It now resolves through the home seam.
    """
    from nomorals.tools import union_catalog

    fns = {}

    def _register(name, **kwargs):
        def deco(fn):
            fns[name] = fn
            return fn
        return deco

    registry = SimpleNamespace(context=None, register=_register)
    union_catalog.register(registry)
    out = fns["union_catalog"](action="export")
    assert out["ok"] is True, out
    assert out["path"] == str(_homes.nmhome / "data"
                              / "union_catalog.jsonl")
    assert (_homes.nmhome / "data" / "union_catalog.jsonl").exists()
    assert not (_homes.fakehome / ".nomorals").exists()
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    out2 = fns["union_catalog"](action="export")
    assert out2["path"] == str(_homes.fakehome / ".nomorals" / "data"
                               / "union_catalog.jsonl")


def test_tools_standalone_home_of_honours_nm_home(_homes, monkeypatch):
    """Slice 196: the ``*_standalone`` tools' ``_home_of`` follows NM_HOME.

    All four (commitments, decisions, focus, planning) read only the
    legacy ``NOMORALS_HOME`` env name and never ``NM_HOME``, so with
    NM_HOME set and no params/settings they returned None and the tool
    raised "needs a home". They now also consult NM_HOME (legacy name
    still wins when set, matching ``health/form.py``). The no-home
    contract is unchanged: with neither env set they still return
    None and the tool still raises.
    """
    import importlib

    mods = [importlib.import_module(f"nomorals.tools.{name}") for name in
            ("commitments_standalone", "decisions_standalone",
             "focus_standalone", "planning_standalone")]
    for mod in mods:
        assert mod._home_of(None, {}) == _homes.nmhome, mod.__name__
        # Explicit params still win.
        assert mod._home_of(None, {"home": "/tmp/explicit"}) is not None
        assert str(mod._home_of(None, {"home": "/tmp/explicit"})) == \
            "/tmp/explicit"
        # Context settings still win over env.
        ctx = SimpleNamespace(settings=SimpleNamespace(
            home_path="/tmp/from-settings"))
        assert str(mod._home_of(ctx, {})) == "/tmp/from-settings"
        # Legacy NOMORALS_HOME still wins over NM_HOME.
        monkeypatch.setenv("NOMORALS_HOME", "/tmp/legacy")
        assert str(mod._home_of(None, {})) == "/tmp/legacy"
        monkeypatch.delenv("NOMORALS_HOME", raising=False)
        assert mod._home_of(None, {}) == _homes.nmhome
    # Neither env set: still no home (the tool still raises).
    _homes.monkeypatch.delenv("NM_HOME", raising=False)
    for mod in mods:
        assert mod._home_of(None, {}) is None, mod.__name__
