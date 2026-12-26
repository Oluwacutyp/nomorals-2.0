from nomorals.agents.timeout_ratchet import (
    scan_timeouts, check_ratchet, validate_baseline_transition, make_baseline)

NOW = 1_800_000_000

def test_seeded_missing_red_bounded_green():
    r = scan_timeouts({"a.py": "import requests\nrequests.get(u)\nrequests.get(u, timeout=5)\n"})
    assert r["verdict"] == "unbounded_found" and len(r["sites"]) == 1
    assert r["counts"]["bounded_calls"] == 1
    assert scan_timeouts({"a.py": "import requests\nrequests.get(u, timeout=5)\n"})["verdict"] == "clean"

def test_none_is_unbounded_not_clean():
    r = scan_timeouts({"a.py": "import requests\nrequests.get(u, timeout=None)\n"})
    assert r["sites"][0]["state"] == "unbounded_none"

def test_nonpositive_invalid():
    r = scan_timeouts({"a.py": "import subprocess\nsubprocess.run(c, timeout=0)\n"})
    assert r["sites"][0]["state"] == "invalid_nonpositive"

def test_aliases_and_from_import():
    src = ("import requests as rq\nfrom urllib.request import urlopen\n"
           "from subprocess import run\nrq.post(u)\nurlopen(u)\nrun(c)\n")
    r = scan_timeouts({"a.py": src})
    assert {s["call"] for s in r["sites"]} == {"requests.post", "urllib.request.urlopen", "subprocess.run"}

def test_positional_timeout():
    r = scan_timeouts({"a.py": "from urllib.request import urlopen\nurlopen(u, None, 10)\n"})
    assert r["verdict"] == "clean"

def test_kwargs_unknown_not_guessed():
    r = scan_timeouts({"a.py": "import requests\nrequests.get(u, **kw)\n"})
    assert r["verdict"] == "unknown" and r["unknown_sites"] and not r["sites"]

def test_shadowed_root_skipped_counted():
    r = scan_timeouts({"a.py": "import requests\ndef f(requests):\n    requests.get(u)\n"})
    assert r["counts"]["shadowed_skips"] == 1 and not r["sites"]

def test_unknown_receiver_not_guessed():
    r = scan_timeouts({"a.py": "session.get(u)\nclient.post(u)\n"})
    assert r["verdict"] == "no_catalogue_calls"

def test_garbage_empty_parse():
    assert scan_timeouts("x")["verdict"] == "bad_input"
    assert scan_timeouts({})["verdict"] == "no_sources"
    r = scan_timeouts({"a.py": "def broken(:\n"})
    assert r["verdict"] == "unknown" and r["parse_errors"]

def test_exclusions_counted_unused_named():
    r = scan_timeouts({"vendor/x.py": "import requests\nrequests.get(u)\n"},
                      exclusions=["vendor/", "nope/"])
    assert r["counts"]["excluded_files"] == 1
    assert r["counts"]["unused_exclusions"] == ["nope/"]

def test_ratchet_new_site_regresses_despite_falling_total():
    base_scan = scan_timeouts({"a.py": "import requests\nrequests.get(u)\nrequests.post(u)\n"})
    base = make_baseline(base_scan, recorded_at=NOW)
    cur = scan_timeouts({"b.py": "import httpx\nhttpx.get(u)\n"})
    r = check_ratchet(cur, base, now=NOW + 10)
    assert r["verdict"] == "regression" and len(r["new_sites"]) == 1 and r["total"] < r["ceiling"]

def test_ratchet_ok_and_stale():
    s = scan_timeouts({"a.py": "import requests\nrequests.get(u)\n"})
    base = make_baseline(s, recorded_at=NOW)
    assert check_ratchet(s, base, now=NOW + 10)["verdict"] == "ok"
    assert check_ratchet(s, base, now=NOW - 10)["verdict"] == "stale_baseline"
    assert check_ratchet(s, base, now=NOW + 200 * 86400)["verdict"] == "stale_baseline"

def test_transition_tighten_only():
    s = scan_timeouts({"a.py": "import requests\nrequests.get(u)\n"})
    old = make_baseline(s, recorded_at=NOW)
    wider = dict(old, ceiling=old["ceiling"] + 1, exclusions=["x/"])
    assert validate_baseline_transition(old, wider)["verdict"] == "widening_refused"
    assert validate_baseline_transition(old, old)["verdict"] == "tighten_only_ok"

def test_qualname_and_httpx_socket():
    src = ("import httpx, socket\nclass C:\n    def go(self):\n"
           "        httpx.get(u)\n        socket.create_connection(a)\n")
    r = scan_timeouts({"a.py": src})
    assert {s["qualname"] for s in r["sites"]} == {"C.go"} and len(r["sites"]) == 2
