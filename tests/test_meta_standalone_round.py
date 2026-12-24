"""Meta standalone round: honest catalogue status + non-vacuous scan.

Covers the three fixes that made ``nm organs`` trustworthy:

* the catalogue (``meta/expose_dormant.py``) carries a per-entry
  status — 41 wired / 2 dormant / 2 partial (mesh/hub entries removed when wired) — with evidence, and
  ``verify_all`` AST-checks symbols, not just file existence;
* the mechanical scan (``meta/dormant_inventory.py``) no longer counts
  the meta catalogue's own string literals as wiring evidence, runs
  in a single pass (with caching / progress / limit), and emits only
  repo-relative paths;
* ``nm organs`` list/find/verify/scan surfaces all of that honestly.
"""

import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.meta import expose_dormant
from nomorals.meta.dormant_inventory import clear_cache, scan


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _args(action="list", keyword="", as_json=False):
    return SimpleNamespace(action=action, keyword=keyword, json=as_json)


# ── catalogue status census ─────────────────────────────────────────────────


def test_catalogue_status_counts_41_2_2():
    assert expose_dormant.status_counts() == {
        "wired": 41, "dormant": 2, "partial": 2}
    assert len(expose_dormant.entries()) == 45
    assert expose_dormant.SKIPPED == []


def test_catalogue_dormant_and_partial_are_the_census_ones():
    assert {e.name for e in expose_dormant.entries(status="dormant")} == {
        "integrations payments", "integrations MQTT"}
    assert {e.name for e in expose_dormant.entries(status="partial")} == {
        "context engine", "context budget"}
    for entry in expose_dormant.entries():
        assert entry.status in expose_dormant.STATUSES
        assert entry.evidence.strip(), entry.name
        assert entry.symbols, entry.name
    # Budget invoke example must match the real fit(sections) signature.
    budget = expose_dormant.find("context budget")[0]
    assert "fit(sections)" in budget.invoke


def test_entries_status_filter_and_validation():
    wired = expose_dormant.entries(status="wired")
    assert len(wired) == 41
    assert all(e.status == "wired" for e in wired)
    with pytest.raises(ValueError):
        expose_dormant.entries(status="sorta-wired")


def test_find_with_status_filter():
    assert [e.name for e in expose_dormant.find("mqtt")] == ["integrations MQTT"]
    assert expose_dormant.find("mqtt", status="wired") == []
    assert {e.name for e in expose_dormant.find("context", status="partial")} == {
        "context engine", "context budget"}
    # Evidence is searchable: entry-point handles find their organs.
    assert expose_dormant.find("nm serve")


def test_verify_all_checks_symbols_and_status():
    ok, problems = expose_dormant.verify_all()
    assert problems == []
    assert len(ok) == 45


def test_top_level_symbol_check_is_real(tmp_path):
    module = tmp_path / "mod.py"
    _write(module, "import os as _os\nVALUE = 1\n\ndef run():\n    pass\n\n"
                   "class Thing:\n    pass\n")
    defined = expose_dormant._top_level_symbols(module)
    assert {"VALUE", "run", "Thing"} <= defined
    assert "missing_symbol" not in defined
    broken = tmp_path / "broken.py"
    _write(broken, "def nope(:\n")
    assert expose_dormant._top_level_symbols(broken) is None


def test_meta_package_exports_catalogue_api():
    from nomorals import meta

    assert meta.Entry is expose_dormant.Entry
    assert meta.entries is expose_dormant.entries
    assert meta.verify_all is expose_dormant.verify_all
    assert meta.find is expose_dormant.find
    assert meta.scan is scan


# ── scan: self-reference exclusion ──────────────────────────────────────────


def _catalogue_tree(root: Path) -> Path:
    """Catalogue strings must not rescue organs; real refs still do."""
    _write(root / "nomorals" / "__init__.py", "")
    _write(root / "nomorals" / "engines" / "__init__.py", "")
    for name in ("catalogued", "stringwired", "metaimported", "plain"):
        _write(root / "nomorals" / "engines" / f"{name}.py",
               "def run():\n    return 1\n")
    # The catalogue: dotted-name string literals for every organ.
    _write(root / "nomorals" / "meta" / "__init__.py", "")
    _write(root / "nomorals" / "meta" / "expose_dormant.py",
           "CATALOGUE = [\n"
           "    'nomorals.engines.catalogued',\n"
           "    'nomorals.engines.plain',\n"
           "]\n")
    # Another meta module: string ref (excluded) + real import (counts).
    _write(root / "nomorals" / "meta" / "other.py",
           "from nomorals.engines import metaimported\n"
           "REF = 'nomorals.engines.plain'\n")
    # A non-meta production string reference still counts as wiring.
    _write(root / "nomorals" / "cmdline" / "__init__.py", "")
    _write(root / "nomorals" / "cmdline" / "dispatch.py",
           "import importlib\n"
           "importlib.import_module('nomorals.engines.stringwired')\n")
    return root


def test_catalogue_string_literals_are_not_wiring(tmp_path):
    clear_cache()
    result = scan(_catalogue_tree(tmp_path))
    dormant = {d.module for d in result.dormant}
    # Named only by the meta catalogue / meta string: still dormant.
    assert "nomorals.engines.catalogued" in dormant
    assert "nomorals.engines.plain" in dormant
    # Real production string reference outside meta: wired.
    assert "nomorals.engines.stringwired" not in dormant
    # Real import from a meta module still counts (only strings excluded).
    assert "nomorals.engines.metaimported" not in dormant


def test_to_dict_paths_are_repo_relative(tmp_path):
    clear_cache()
    result = scan(_catalogue_tree(tmp_path))
    payload = result.to_dict()
    assert payload["root"] == "."
    assert str(tmp_path) not in json.dumps(payload)
    for entry in payload["dormant"]:
        assert not Path(entry["path"]).is_absolute()
        assert entry["path"].startswith("nomorals/")


# ── scan: speed, progress, limit, cache ─────────────────────────────────────


def _big_tree(root: Path, modules: int = 60, functions: int = 40) -> Path:
    _write(root / "nomorals" / "__init__.py", "")
    _write(root / "nomorals" / "pkg" / "__init__.py", "")
    for m in range(modules):
        body = [f'"""Module {m}."""', "import os", ""]
        for f in range(functions):
            body.append(f"def fn_{m}_{f}(x):")
            body.append(f"    return {{'k': x + {f}, 's': 'text {m} {f}'}}")
            body.append("")
        _write(root / "nomorals" / "pkg" / f"mod{m}.py", "\n".join(body))
    # One function-dense file: the old O(functions x file) walk died here.
    dense = []
    for f in range(400):
        dense.append(f"def dense_{f}():\n    return 'nomorals.pkg.mod0'\n")
    _write(root / "nomorals" / "pkg" / "dense.py", "\n".join(dense))
    return root


def test_scan_speed_on_fixture_tree(tmp_path):
    clear_cache()
    root = _big_tree(tmp_path)
    started = time.time()
    result = scan(root)
    elapsed = time.time() - started
    assert result.scanned >= 60
    assert elapsed < 10, f"fixture scan took {elapsed:.2f}s"


def test_scan_progress_and_limit(tmp_path):
    clear_cache()
    root = _big_tree(tmp_path, modules=10, functions=5)
    seen = []
    result = scan(root, progress=lambda d, t, m: seen.append((d, t)))
    assert seen and seen[-1][0] == seen[-1][1]
    assert result.truncated is False

    limited = scan(root, limit=3)
    assert limited.truncated is True
    assert limited.to_dict()["truncated"] is True
    assert limited.scanned <= 3


def test_scan_cache_file_and_invalidation(tmp_path):
    clear_cache()
    root = _catalogue_tree(tmp_path)
    cache_file = tmp_path / "facts-cache.json"
    first = scan(root, cache_file=cache_file)
    assert "nomorals.engines.plain" in {d.module for d in first.dormant}
    assert cache_file.is_file()
    # Cache file keys are repo-relative too.
    assert str(tmp_path) not in cache_file.read_text()

    clear_cache()  # force the file-cache path
    second = scan(root, cache_file=cache_file)
    assert {d.module for d in second.dormant} == {d.module for d in first.dormant}

    # Mutating a file (size changes) invalidates its cached facts.
    _write(root / "nomorals" / "cmdline" / "dispatch.py",
           "import importlib\n"
           "importlib.import_module('nomorals.engines.stringwired')\n"
           "importlib.import_module('nomorals.engines.plain')\n")
    third = scan(root, cache_file=cache_file)
    assert "nomorals.engines.plain" not in {d.module for d in third.dormant}


# ── nm organs CLI ────────────────────────────────────────────────────────────


def test_organs_list_json_carries_status_evidence_symbols(capsys):
    from nomorals.cmdline.commands.organs import _cmd_organs

    assert _cmd_organs(_args("list", as_json=True), SimpleNamespace()) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["counts"] == {"wired": 41, "dormant": 2, "partial": 2}
    assert len(payload["organs"]) == 45
    for organ in payload["organs"]:
        assert organ["status"] in ("wired", "dormant", "partial")
        assert organ["evidence"]
        assert organ["symbols"]


def test_organs_list_status_filter_and_verify(capsys):
    from nomorals.cmdline.commands.organs import _cmd_organs

    assert _cmd_organs(_args("list", "dormant"), SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert "integrations payments" in out
    assert "integrations MQTT" in out
    assert "health coach" not in out
    assert "[dormant]" in out
    # Copyable command lines, each on its own line.
    assert "\nnm organs find <keyword>\n" in out

    # Parser choices are list/scan/find, so verify rides on list.
    assert _cmd_organs(_args("list", "verify"), SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert "45 verified" in out
    assert "41 wired" in out

    assert _cmd_organs(_args("verify", as_json=True), SimpleNamespace()) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["verified"] == 45
    assert payload["problems"] == []


def test_organs_find_json_and_unknown_action(capsys):
    from nomorals.cmdline.commands.organs import _cmd_organs

    assert _cmd_organs(_args("find", "mqtt", as_json=True),
                       SimpleNamespace()) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [o["name"] for o in payload["found"]] == ["integrations MQTT"]
    assert payload["found"][0]["status"] == "dormant"
    assert payload["found"][0]["symbols"]

    assert _cmd_organs(_args("bogus"), SimpleNamespace()) == 2
