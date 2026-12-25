from nomorals.tools.registry import ToolRegistry

def _reg(r, name="x"):
    r.register(name, lambda: 1, capability="none", read_only=True)

def test_duplicate_incident_recorded_first_stands():
    r = ToolRegistry(needs_brain_cache=False)
    _reg(r); r.register("x", lambda: 2, capability="none", read_only=True)
    inc = r.incidents()
    assert len(inc) == 1 and inc[0]["kind"] == "duplicate" and inc[0]["seq"] == 1

def test_override_reason_replaces_and_dedupes():
    r = ToolRegistry(needs_brain_cache=False)
    _reg(r)
    r.register("x", lambda: 2, capability="none", read_only=True, override_reason="agent impl wins")
    r.record_incident("override", "x", "agent impl wins")
    assert len(r.incidents()) == 1
    assert r.incidents()[0]["reason"] == "agent impl wins"

def test_record_incident_kinds_gapless():
    r = ToolRegistry(needs_brain_cache=False)
    for k in ("community-skip", "partial-module", "custom-collision", "adoption-skip"):
        r.record_incident(k, "m", "why")
    assert [i["seq"] for i in r.incidents()] == [1, 2, 3, 4]
