from nomorals.tools.registry import ToolRegistry

def _reg(r, name="x"):
    r.register(name, lambda: 1, capability="none", read_only=True)

def test_duplicate_incident_recorded_first_stands():
    r = ToolRegistry(needs_brain_cache=False)
    _reg(r); r.register("x", lambda: 2, capability="none", read_only=True)
    assert r.incidents() == [{"kind": "duplicate", "name": "x", "reason": "first registration stands"}]

def test_override_requires_reason_and_replaces():
    r = ToolRegistry(needs_brain_cache=False)
    _reg(r)
    r.register("x", lambda: 2, capability="none", read_only=True, override_reason="agent impl wins")
    assert r.incidents()[0]["kind"] == "override"
    assert r.incidents()[0]["reason"] == "agent impl wins"

def test_record_incident_kinds():
    r = ToolRegistry(needs_brain_cache=False)
    for k in ("community-skip", "partial-module", "custom-collision", "adoption-skip"):
        r.record_incident(k, "m", "why")
    assert [i["kind"] for i in r.incidents()] == ["community-skip", "partial-module", "custom-collision", "adoption-skip"]
