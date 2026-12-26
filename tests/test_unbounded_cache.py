import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.agents.unbounded_cache import (  # noqa: E402
    check_ratchet,
    make_baseline,
    scan_unbounded_caches,
    validate_baseline_transition,
)

NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)


def scan(src, path="nomorals/x.py", **kw):
    return scan_unbounded_caches({path: src}, **kw)


def test_seeded_unbounded_red_bounded_green():
    bad = scan("from functools import cache\n@cache\ndef f(x):\n    return x\n")
    assert bad["verdict"] == "unbounded_found"
    assert bad["sites"][0]["kind"] == "unbounded_cache"
    good = scan(
        "from functools import lru_cache\n@lru_cache(maxsize=128)\ndef f(x):\n    return x\n"
    )
    assert good["verdict"] == "clean" and len(good["bounded"]) == 1
    default = scan(
        "from functools import lru_cache\n@lru_cache()\ndef f(x):\n    return x\n"
    )
    assert default["verdict"] == "clean"


def test_maxsize_none_and_positional():
    r = scan(
        "import functools\n@functools.lru_cache(maxsize=None)\ndef f(x):\n    return x\n"
        "@functools.lru_cache(None)\ndef g(x):\n    return x\n"
        "@functools.lru_cache(64)\ndef h(x):\n    return x\n"
    )
    assert r["total"] == 2 and len(r["bounded"]) == 1


def test_method_self_leak_and_async():
    r = scan(
        "from functools import lru_cache, cache\n"
        "class A:\n    @lru_cache(maxsize=None)\n    def m(self, x):\n        return x\n"
        "@cache\nasync def fetch(url):\n    return url\n"
    )
    kinds = {s["kind"] for s in r["sites"]}
    assert kinds == {"method_self_leak", "async_coroutine_cache"}


def test_zero_arg_and_cached_property_exempt():
    r = scan(
        "from functools import cache, cached_property\n"
        "@cache\ndef config():\n    return {}\n"
        "class A:\n    @cached_property\n    def v(self):\n        return 1\n"
    )
    assert r["verdict"] == "clean" and len(r["exempt"]) == 2


def test_alias_resolution():
    r = scan(
        "import functools as ft\nfrom functools import cache as memo\n"
        "@ft.cache\ndef f(x):\n    return x\n@memo\ndef g(x):\n    return x\n"
    )
    assert r["total"] == 2


def test_unknown_maxsize_named_not_clean():
    r = scan(
        "from functools import lru_cache\nSIZE = None\n"
        "@lru_cache(maxsize=SIZE)\ndef f(x):\n    return x\n"
    )
    assert r["verdict"] == "unknown" and r["unknown"][0]["kind"] == "maxsize_unknown"
    kw = scan(
        "from functools import lru_cache\n@lru_cache(**opts)\ndef f(x):\n    return x\n"
    )
    assert kw["verdict"] == "unknown"


def test_invalid_maxsize():
    r = scan(
        "from functools import lru_cache\n@lru_cache(maxsize=0)\ndef f(x):\n    return x\n"
        "@lru_cache(maxsize=-1)\ndef g(x):\n    return x\n"
    )
    assert r["counts"] == {"invalid_maxsize": 2}


def test_shadowed_root_and_unknown_receiver_not_guessed():
    r = scan(
        "import functools\nfunctools = make_fake()\n"
        "@functools.cache\ndef f(x):\n    return x\n"
        "@other.cache\ndef g(x):\n    return x\n"
    )
    assert r["total"] == 0 and r["shadowed_roots"] == 1


def test_test_files_exempt_counted():
    r = scan(
        "from functools import cache\n@cache\ndef f(x):\n    return x\n",
        path="tests/test_x.py",
    )
    assert r["verdict"] == "unknown"  # nothing scanned, never clean
    r2 = scan_unbounded_caches(
        {
            "tests/test_x.py": "from functools import cache\n@cache\ndef f(x):\n    return x\n",
            "nomorals/x.py": "x = 1\n",
        }
    )
    assert r2["verdict"] == "clean"
    assert any(e["kind"] == "test_file" for e in r2["exempt"])


def test_garbage_empty_parse():
    assert scan_unbounded_caches(None)["verdict"] == "bad_input"
    assert scan_unbounded_caches({})["verdict"] == "no_sources"
    assert scan("def broken(:\n")["verdict"] == "unknown"


def test_exclusions_counted_unused_named():
    src = "from functools import cache\n@cache\ndef f(x):\n    return x\n"
    r = scan(src, exclusions=["nomorals/x.py", "nomorals/nope.py"])
    assert r["excluded_files"] == ["nomorals/x.py"]
    assert r["unused_exclusions"] == ["nomorals/nope.py"]


def test_ratchet_new_site_despite_falling_total():
    old = scan(
        "from functools import cache\n@cache\ndef a(x):\n    return x\n"
        "@cache\ndef b(x):\n    return x\n"
    )
    base = make_baseline(old, recorded_at=NOW.isoformat())
    new = scan("from functools import cache\n@cache\ndef c(x):\n    return x\n")
    r = check_ratchet(new, base, now=NOW)
    assert r["verdict"] == "regression" and len(r["new_sites"]) == 1
    assert r["total"] < r["baseline_total"]


def test_ratchet_ok_stale_and_exclusion_widening():
    src = "from functools import cache\n@cache\ndef a(x):\n    return x\n"
    base = make_baseline(scan(src), recorded_at=NOW.isoformat())
    assert check_ratchet(scan(src), base, now=NOW)["verdict"] == "ok"
    stale = make_baseline(
        scan(src), recorded_at=(NOW - timedelta(days=200)).isoformat()
    )
    assert check_ratchet(scan(src), stale, now=NOW)["verdict"] == "stale_baseline"
    future = make_baseline(
        scan(src), recorded_at=(NOW + timedelta(days=2)).isoformat()
    )
    assert check_ratchet(scan(src), future, now=NOW)["verdict"] == "stale_baseline"
    wide = check_ratchet(scan(src), base, now=NOW, exclusions=["nomorals/"])
    assert wide["verdict"] == "regression" and wide["reason"] == "exclusion_widening"


def test_baseline_transition_tighten_only():
    src = "from functools import cache\n@cache\ndef a(x):\n    return x\n"
    base = make_baseline(scan(src), recorded_at=NOW.isoformat())
    assert validate_baseline_transition(base, base)["verdict"] == "ok"
    blessed = dict(base, site_ids=base["site_ids"] + ["nomorals/y.py:g:unbounded_cache#0"])
    r = validate_baseline_transition(base, blessed)
    assert r["verdict"] == "regression" and r["reason"] == "blessed_new_sites"
    assert validate_baseline_transition(base, {})["verdict"] == "bad_input"


def test_site_identity_stable_across_line_moves():
    a = scan("from functools import cache\n@cache\ndef f(x):\n    return x\n")
    b = scan("\n\n\nfrom functools import cache\n@cache\ndef f(x):\n    return x\n")
    assert a["sites"][0]["id"] == b["sites"][0]["id"]
