"""Wave 156: pulses parity composition."""
from __future__ import annotations

from types import SimpleNamespace

from nomorals.tools.pulses import format_pulses_query, pulses_query


def _ctx(tmp_path):
    settings = SimpleNamespace(
        home_path=tmp_path, workspace_dir=str(tmp_path / "ws"),
        owner_timezone="Africa/Lagos")
    return SimpleNamespace(settings=settings)


def test_home_actions_paged_no_store(tmp_path):
    out = pulses_query("actions", home=str(tmp_path),
                       limit=4, offset=4)
    assert out["ok"] and out["total"] == 10
    assert out["count"] == 4 and out["has_more"]
    names = [r["name"] for r in out["catalogue"]]
    page1 = pulses_query("actions", limit=4)
    assert not set(names) & {r["name"] for r in page1["catalogue"]}
    assert out["post_only"] == ["adopt"]
    assert not (tmp_path / "data").exists()
    assert "Pulses" in format_pulses_query(out)


def test_status_schedule_slots(tmp_path):
    out = pulses_query("status", context=_ctx(tmp_path),
                       home=str(tmp_path), on_date="2026-12-25")
    assert out["ok"] and out["owner_tz"] == "Africa/Lagos"
    assert out["total"] == 3 and out["adopted"] is None
    morning = out["schedule"][0]
    assert morning["slot"] == "morning"
    assert morning["wall"] == "06:00"
    assert morning["utc"].startswith("2026-12-25T05:00")
    slots = pulses_query("slots", limit=2, offset=2)
    assert slots["count"] == 1 and not slots["has_more"]
    assert "no schedule adopted" in format_pulses_query(out)


def test_confirm_and_drift(tmp_path):
    out = pulses_query("confirm", timezone="Africa/Lagos",
                       on_date="2026-12-25")
    assert out["ok"] and out["needs_confirmation"]
    assert any(f["slot"] == "evening" for f in out["flags"])
    drift = pulses_query("drift", timezone="Africa/Lagos")
    assert drift["ok"]
    assert drift["slots"]["evening"]["shift_minutes"] == 60
    assert "drift" in format_pulses_query(drift)


def test_fire_slot_and_time_strict(tmp_path):
    out = pulses_query("fire", slot="evening",
                       timezone="Africa/Lagos",
                       on_date="2026-12-25")
    assert out["ok"] and out["utc"].startswith("2026-12-25T18:00")
    out = pulses_query("fire", slot="07:30",
                       timezone="Africa/Lagos",
                       on_date="2026-12-25")
    assert out["ok"] and out["utc"].startswith("2026-12-25T06:30")
    for bad in ("", "noon", "24:00", "7:30", "07:60"):
        out = pulses_query("fire", slot=bad)
        assert not out["ok"] and out["error_kind"] == "bad_input", bad


def test_validation_before_touch(tmp_path):
    for kw in ({"action": "nope"},
               {"action": "status", "limit": True},
               {"action": "status", "offset": -1},
               {"action": "status", "on_date": "25-12-2026"},
               {"action": "drift", "before": "2026-11-10",
                "after": "2026-10-20"},
               {"action": "adopt", "confirm": "yes"}):
        out = pulses_query(home=str(tmp_path), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert not (tmp_path / "data").exists()


def test_adopted_not_found_then_adopt(tmp_path):
    ctx = _ctx(tmp_path)
    out = pulses_query("adopted", context=ctx, home=str(tmp_path))
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = pulses_query("adopt", context=ctx, home=str(tmp_path))
    assert not out["ok"] and out["error_kind"] == "refused"
    out = pulses_query("adopt", context=ctx, home=str(tmp_path),
                       confirm=True, on_date="2026-12-25")
    assert out["ok"] and out["changed"]
    assert out["adopted"]["schedule"]["evening"] == "19:00"
    again = pulses_query("adopted", context=ctx,
                         home=str(tmp_path))
    assert again["ok"]
    assert again["adopted"]["owner_tz"] == "Africa/Lagos"
    assert "19:00" in format_pulses_query(again)


def test_timezone_override_named(tmp_path):
    out = pulses_query("fire", slot="morning",
                       timezone="America/Denver",
                       on_date="2026-12-25")
    assert out["ok"] and out["owner_tz"] == "America/Denver"
    # 06:00 MST = 13:00 UTC
    assert out["utc"].startswith("2026-12-25T13:00")
    assert "America/Denver" in format_pulses_query(out)
