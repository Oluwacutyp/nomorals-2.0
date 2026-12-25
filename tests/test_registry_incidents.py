
def test_refuse_ledgers_before_raise():
    import pytest
    r = ToolRegistry(needs_brain_cache=False, duplicate_mode="refuse")
    _reg(r)
    with pytest.raises(Exception):
        r.register("x", lambda: 2, capability="none", read_only=True)
    assert r.incidents()[0]["kind"] == "duplicate"

def test_allow_without_reason_does_not_replace():
    r = ToolRegistry(needs_brain_cache=False, duplicate_mode="allow")
    f = lambda: 1
    r.register("x", f, capability="none", read_only=True)
    r.register("x", lambda: 2, capability="none", read_only=True)
    assert r._tools["x"].fn is f

def test_same_fn_reload_no_incident():
    r = ToolRegistry(needs_brain_cache=False)
    f = lambda: 1
    r.register("x", f, capability="none", read_only=True)
    r.register("x", f, capability="none", read_only=True)
    assert r.incidents() == ()

def test_snapshot_immutable():
    r = ToolRegistry(needs_brain_cache=False)
    r.record_incident("duplicate", "x", "why")
    snap = r.incidents(); snap[0]["kind"] = "hacked"
    assert r.incidents()[0]["kind"] == "duplicate"
