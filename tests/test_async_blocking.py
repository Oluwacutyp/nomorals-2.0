"""Workshop 13: async blocking-call ratchet.

Seed faults: a seeded ``time.sleep`` on the loop must go red, the
asyncio-correct form must stay green, a new site must regress the
ratchet even when the total falls, and widening exclusions must be
refused. A gate never proven able to fail does not merge.
"""

from nomorals.agents.async_blocking import (
    check_ratchet,
    make_baseline,
    scan_async_blocking,
    validate_baseline_transition,
)


def _scan(text, path="nomorals/gateway/mod.py", **kw):
    return scan_async_blocking({path: text}, **kw)


def test_seeded_sleep_on_loop_is_red_asyncio_sleep_is_green():
    red = _scan("import time\nasync def f():\n    time.sleep(1)\n")
    assert red["verdict"] == "blocking_found"
    assert red["sites"][0]["call"] == "time.sleep"
    assert red["sites"][0]["category"] == "sleep"
    assert red["sites"][0]["qualname"] == "f"
    green = _scan("import asyncio\nasync def f():\n    await asyncio.sleep(1)\n")
    assert green["verdict"] == "clean"
    assert green["async_functions"] == 1


def test_import_aliases_resolve():
    result = _scan(
        "from time import sleep\n"
        "import subprocess as sp\n"
        "async def f():\n"
        "    sleep(1)\n"
        "    sp.run(['ls'])\n"
    )
    calls = {s["call"] for s in result["sites"]}
    assert calls == {"time.sleep", "subprocess.run"}
    assert all(s["resolution"] == "import" for s in result["sites"])


def test_sync_body_and_deferred_bodies_are_not_inline():
    result = _scan(
        "import time\n"
        "def sync_f():\n"
        "    time.sleep(1)\n"
        "async def f():\n"
        "    def helper():\n"
        "        time.sleep(1)\n"
        "    cb = lambda: time.sleep(1)\n"
        "    return helper, cb\n"
    )
    assert result["verdict"] == "clean"
    assert result["deferred_bodies"] == 2


def test_to_thread_reference_is_not_a_call():
    result = _scan(
        "import asyncio, time\n"
        "async def f():\n"
        "    await asyncio.to_thread(time.sleep, 1)\n"
    )
    assert result["verdict"] == "clean"


def test_nested_async_and_class_body_count_inline():
    result = _scan(
        "import time\n"
        "async def outer():\n"
        "    async def inner():\n"
        "        time.sleep(1)\n"
        "    class C:\n"
        "        x = input('?')\n"
        "    return inner, C\n"
    )
    by_call = {s["call"]: s for s in result["sites"]}
    assert by_call["time.sleep"]["qualname"] == "outer.inner"
    assert by_call["input"]["qualname"] == "outer.C"


def test_awaited_sync_call_still_blocks_and_is_named():
    result = _scan("import time\nasync def f():\n    await time.sleep(1)\n")
    assert result["verdict"] == "blocking_found"
    assert result["sites"][0]["awaited"] is True


def test_network_file_and_attribute_calls():
    result = _scan(
        "import requests\n"
        "async def f(p):\n"
        "    requests.get('https://example.invalid')\n"
        "    data = open('x').read()\n"
        "    text = p.read_text()\n"
        "    return data, text\n"
    )
    calls = {s["call"] for s in result["sites"]}
    assert calls == {"requests.get", "open", ".read_text"}
    attr = [s for s in result["sites"] if s["call"] == ".read_text"][0]
    assert attr["resolution"] == "attribute_name"
    assert result["by_category"] == {"network": 1, "file_io": 2}
    assert result["by_department"] == {"gateway": 3}


def test_shadowed_catalogue_root_is_skipped_and_counted():
    result = _scan(
        "def input(prompt):\n"
        "    return 'x'\n"
        "async def f():\n"
        "    return input('?')\n"
    )
    assert result["verdict"] == "clean"
    assert result["shadowed_skipped"] == 1


def test_empty_no_async_parse_error_and_garbage_are_named():
    assert scan_async_blocking({})["verdict"] == "no_sources"
    assert _scan("def f():\n    pass\n")["verdict"] == "no_async_functions"
    broken = _scan("async def f(:\n")
    assert broken["verdict"] == "unknown"
    assert broken["parse_errors"]
    assert scan_async_blocking("nope")["verdict"] == "bad_input"
    assert scan_async_blocking({"a.py": 3})["field"] == "sources"
    assert _scan("async def f():\n    pass\n",
                 exclusions="x")["verdict"] == "bad_input"


def test_exclusions_counted_and_unused_named():
    result = scan_async_blocking(
        {"nomorals/gateway/mod.py":
         "import time\nasync def f():\n    time.sleep(1)\n"},
        exclusions=["nomorals/gateway/", "nomorals/nope/"],
    )
    assert result["verdict"] == "clean"
    assert result["excluded_sites"] == 1
    assert result["excluded_files"] == ["nomorals/gateway/mod.py"]
    assert result["unused_exclusions"] == ["nomorals/nope/"]


def test_new_site_regresses_even_when_total_falls():
    before = scan_async_blocking({
        "nomorals/a/m.py":
            "import time\nasync def f():\n    time.sleep(1)\n"
            "async def g():\n    time.sleep(1)\n",
    })
    baseline = make_baseline(before, recorded_at=1000)
    after = scan_async_blocking({
        "nomorals/a/m.py":
            "import requests\nasync def f():\n"
            "    requests.get('https://example.invalid')\n",
    })
    result = check_ratchet(after, baseline)
    assert result["current_total"] < result["baseline_total"]
    assert result["verdict"] == "regression"
    assert result["new_sites"] == ["nomorals/a/m.py::f::requests.get"]
    assert len(result["removed_sites"]) == 2


def test_ratchet_pass_stale_and_exclusion_widening():
    scan = _scan("import time\nasync def f():\n    time.sleep(1)\n")
    baseline = make_baseline(scan, recorded_at=1000)
    assert check_ratchet(scan, baseline)["verdict"] == "pass"
    stale = check_ratchet(scan, baseline, now_s=1000 + 10_000,
                          max_age_s=3600)
    assert stale["verdict"] == "stale_baseline"
    widened = _scan("import time\nasync def f():\n    time.sleep(1)\n",
                    exclusions=["nomorals/gateway/"])
    result = check_ratchet(widened, baseline)
    assert result["verdict"] == "regression"
    assert result["added_exclusions"] == ["nomorals/gateway/"]


def test_baseline_transition_only_tightens():
    scan = _scan("import time\nasync def f():\n    time.sleep(1)\n")
    baseline = make_baseline(scan, recorded_at=1000)
    tighter = {"sites": {}, "exclusions": [], "recorded_at": 2000}
    assert validate_baseline_transition(baseline, tighter)["verdict"] == "pass"
    looser = {"sites": {**baseline["sites"],
                        "nomorals/x.py::f::input": 1},
              "exclusions": [], "recorded_at": 2000}
    result = validate_baseline_transition(baseline, looser)
    assert result["verdict"] == "regression"
    assert result["added_sites"] == ["nomorals/x.py::f::input"]


def test_unknown_scan_cannot_prove_ratchet():
    broken = _scan("async def f(:\n")
    result = check_ratchet(broken, {"sites": {}, "exclusions": []})
    assert result["verdict"] == "unknown"
