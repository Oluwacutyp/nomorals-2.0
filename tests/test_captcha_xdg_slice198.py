"""Slice 198 pins: captcha state honours NM_HOME.

The three no-settings fallbacks in ``nomorals/tools/captcha.py``
(``_rate_limit_path`` / ``_audit_path`` / ``_budget_path``) used to
land under the hardcoded XDG-ish ``~/.config/nomorals/captcha``,
ignoring ``NM_HOME`` — while the same three files, same names, same
formats, already landed under ``$NM_HOME/data/captcha/`` whenever a
settings object was passed. One logical state lived in two places
depending on the call path. Slice 198 unifies the fallback on
``nm_path("data", "captcha", ...)`` (explicit ``NOMORALS_CAPTCHA_DIR``
still wins); the old ``~/.config/nomorals/captcha`` is NOT migrated.

Deliberate move, recorded in docs/CAPS_SWEEP_SLICE198.md: with
NM_HOME unset the new default is ``~/.nomorals/data/captcha/``,
not the old XDG dir.
"""

import json

import pytest

import nomorals.tools.captcha as cap


@pytest.fixture
def homes(monkeypatch, tmp_path):
    """Sacrificial HOME + isolated NM_HOME; no NOMORALS_CAPTCHA_DIR."""
    fake_home = tmp_path / "fakehome"
    nm_home = tmp_path / "nmhome"
    fake_home.mkdir()
    nm_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("NM_HOME", str(nm_home))
    monkeypatch.delenv("NOMORALS_CAPTCHA_DIR", raising=False)
    cap._LIMITERS.clear()
    yield fake_home, nm_home
    cap._LIMITERS.clear()


def test_rate_limit_path_follows_nm_home(homes):
    _, nm_home = homes
    assert cap._rate_limit_path(None) == str(
        nm_home / "data" / "captcha" / "rate_limit.json")


def test_audit_path_follows_nm_home(homes):
    _, nm_home = homes
    assert cap._audit_path(None) == str(
        nm_home / "data" / "captcha" / "audit.jsonl")


def test_budget_path_follows_nm_home(homes):
    _, nm_home = homes
    assert cap._budget_path(None) == str(
        nm_home / "data" / "captcha" / "budget.json")


def test_writes_land_under_nm_home_not_xdg(homes):
    fake_home, nm_home = homes
    lim = cap.SolverRateLimiter(settings=None)
    lim.record_submit()
    bud = cap.SolveBudget(settings=None)
    bud.record_spend(0.003, task_id="pin", kind="recaptcha_v2")
    cap._audit({"ts": "pin", "kind": "recaptcha_v2", "ok": True}, None)
    assert (nm_home / "data" / "captcha" / "rate_limit.json").exists()
    assert (nm_home / "data" / "captcha" / "budget.json").exists()
    assert (nm_home / "data" / "captcha" / "audit.jsonl").exists()
    assert not (fake_home / ".config" / "nomorals" / "captcha").exists()
    state = json.loads(
        (nm_home / "data" / "captcha" / "rate_limit.json").read_text())
    assert len(state["submits"]) == 1
    ledger = json.loads(
        (nm_home / "data" / "captcha" / "budget.json").read_text())
    assert ledger["day_spend"] == pytest.approx(0.003)


def test_explicit_captcha_dir_still_wins(homes, monkeypatch, tmp_path):
    custom = tmp_path / "custom-cap"
    monkeypatch.setenv("NOMORALS_CAPTCHA_DIR", str(custom))
    assert cap._rate_limit_path(None) == str(custom / "rate_limit.json")
    assert cap._audit_path(None) == str(custom / "audit.jsonl")
    assert cap._budget_path(None) == str(custom / "budget.json")


def test_settings_and_no_settings_agree(homes):
    """The split-brain fix: settings and no-settings now point at the
    same files, so state written one way is read the other."""
    from nomorals.core.config import load_settings

    _, nm_home = homes
    settings = load_settings()
    assert settings.home == str(nm_home)
    for fn, name in ((cap._rate_limit_path, "rate_limit.json"),
                     (cap._audit_path, "audit.jsonl"),
                     (cap._budget_path, "budget.json")):
        assert fn(settings) == fn(None) == str(
            nm_home / "data" / "captcha" / name)


def test_nm_home_move_followed(homes, monkeypatch, tmp_path):
    """Call-time resolution: a moved NM_HOME is followed."""
    moved = tmp_path / "nmhome-moved"
    moved.mkdir()
    assert cap._rate_limit_path(None).startswith(str(homes[1]))
    monkeypatch.setenv("NM_HOME", str(moved))
    assert cap._rate_limit_path(None) == str(
        moved / "data" / "captcha" / "rate_limit.json")
    assert cap._audit_path(None) == str(
        moved / "data" / "captcha" / "audit.jsonl")
    assert cap._budget_path(None) == str(
        moved / "data" / "captcha" / "budget.json")


def test_unset_default_is_data_home_not_xdg(monkeypatch, tmp_path):
    """Deliberate move (slice 198): with NM_HOME unset the default is
    ``~/.nomorals/data/captcha/``, not the old ``~/.config`` dir."""
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("NM_HOME", raising=False)
    monkeypatch.delenv("NOMORALS_CAPTCHA_DIR", raising=False)
    assert cap._rate_limit_path(None) == str(
        fake_home / ".nomorals" / "data" / "captcha" / "rate_limit.json")
    assert cap._audit_path(None) == str(
        fake_home / ".nomorals" / "data" / "captcha" / "audit.jsonl")
    assert cap._budget_path(None) == str(
        fake_home / ".nomorals" / "data" / "captcha" / "budget.json")
    assert not (fake_home / ".config").exists()
