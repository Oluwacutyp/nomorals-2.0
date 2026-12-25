"""Wave 132: power_query composition over battery/scheduler organ."""
from nomorals.tools import power as power_mod
from nomorals.tools.power import format_power_query, power_query


def test_home_no_organ_touch():
    out = power_query("home")
    assert out["ok"] and "enqueue" in out["actions"]
    assert out["classes"] == ["light", "medium", "heavy"]
    assert "Power ready" in format_power_query(out)


def test_validation_before_organ():
    assert power_query("bogus")["error_kind"] == "bad_input"
    assert power_query("classes", limit=True)["ok"] is False
    assert power_query("classes", offset=-1)["ok"] is False
    assert power_query("deferred", power_class="ultra")["ok"] is False
    assert power_query("enqueue", tier="nope")["ok"] is False
    assert power_query("enqueue")["ok"] is False
    assert power_query("complete")["ok"] is False
    assert power_query("poll", params={"batch": True})["ok"] is False
    assert power_query("poll", params={"batch": 0})["ok"] is False


def test_classes_paged():
    page = power_query("classes", limit=2)
    assert page["ok"] and page["count"] == 2
    assert page["total"] == 3 and page["has_more"] is True
    rest = power_query("classes", limit=1, offset=2)
    names = [r["name"] for r in page["classes"] + rest["classes"]]
    assert names == ["light", "medium", "heavy"]
    assert "power classes (3)" in format_power_query(
        power_query("classes"))


def test_tiers_and_constraints_paged():
    tiers = power_query("tiers", limit=3)
    assert tiers["ok"] and tiers["total"] == 4
    assert tiers["has_more"] is True
    cons = power_query("constraints")
    assert cons["total"] == 3
    assert "requires_charging" in format_power_query(cons)


def test_status_delegates(monkeypatch):
    seen = {}

    def fake_power(action, params=None):
        seen.update(action=action, params=params)
        return {"ok": True, "level": "low",
                "should_defer_heavy": True,
                "should_defer_medium": False}

    monkeypatch.setattr(power_mod, "power", fake_power)
    out = power_query("status")
    assert out["ok"] and out["should_defer_heavy"] is True
    assert seen["action"] == "status"
    assert "defer heavy: True" in format_power_query(out)


def test_deferred_paged(monkeypatch):
    tasks = [{"task_type": f"t{i}", "power_class": "heavy",
              "reason": "low battery"} for i in range(5)]
    monkeypatch.setattr(
        power_mod, "power",
        lambda action, params=None: {"ok": True, "tasks": tasks,
                                     "count": 5})
    page = power_query("deferred", power_class="heavy",
                       limit=2, offset=2)
    assert page["ok"] and page["count"] == 2
    assert page["total"] == 5 and page["has_more"] is True
    assert page["tasks"][0]["task_type"] == "t2"
    assert "deferred power tasks (5)" in format_power_query(
        power_query("deferred"))


def test_enqueue_and_upstream(monkeypatch):
    seen = {}

    def fake_power(action, params=None):
        seen.update(params or {})
        return {"ok": True, "job_id": "job-1",
                "task_type": params["task_type"]}

    monkeypatch.setattr(power_mod, "power", fake_power)
    out = power_query("enqueue", task_type="render",
                      power_class="heavy", tier="bulk")
    assert out["ok"] and out["job_id"] == "job-1"
    assert seen["power_class"] == "heavy" and seen["tier"] == "bulk"
    assert "queued render as job-1" in format_power_query(out)
    monkeypatch.setattr(
        power_mod, "power",
        lambda action, params=None: {"ok": False,
                                     "error": "scheduler down"})
    bad = power_query("scheduler")
    assert bad["error_kind"] == "upstream"
    assert "scheduler down" in format_power_query(bad)
