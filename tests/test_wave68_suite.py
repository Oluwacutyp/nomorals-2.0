"""Wave 68 suite: timeout-chunk slow leaves + post-plan inclusion.

* ``core.source_index`` negative caching / root-scoped merge /
  word counts — the shared cache the migrated rglob audits use.
* ``scripts/suite_shards.py --extend-plan``: post-plan files
  append as new chunks after the frozen plan (663 of them by
  wave 67), recorded in plan/campaign JSON; weight-scaled chunk
  budgets so meta-suite/render chunks are not strangled by a
  typical-chunk timeout.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from nomorals.core import source_index  # noqa: E402


def _suite_shards():
    spec = importlib.util.spec_from_file_location(
        "suite_shards_w68", ROOT / "scripts" / "suite_shards.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def cache_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    source_index._LOADED.clear()
    yield tmp_path
    source_index._LOADED.clear()


def _tree(base: Path, files: dict[str, str]) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    return base


# ── source_index ──────────────────────────────────────────────────────

def test_negative_entries_are_cached_not_reread(cache_home, monkeypatch):
    root = _tree(cache_home / "repo", {
        "a.py": "needle = 1\n", "b.py": "other = 2\n", "c.py": "x = 3\n"})
    paths = source_index.python_files(root)
    calls = []
    facts = source_index.cached_file_facts(
        "w68-neg", root, paths,
        prefilter=re.compile(rb"needle"),
        extract=lambda p, raw: calls.append(p.name) or ["hit"])
    assert facts == {"a.py": ["hit"]}
    assert calls == ["a.py"]

    reads = []
    real_read = Path.read_bytes

    def counting_read(self):
        reads.append(str(self))
        return real_read(self)

    monkeypatch.setattr(Path, "read_bytes", counting_read)
    again = source_index.cached_file_facts(
        "w68-neg", root, paths,
        prefilter=re.compile(rb"needle"),
        extract=lambda p, raw: calls.append(p.name) or ["hit"])
    assert again == facts
    # Warm audit stats only: prefilter rejects (b.py, c.py) are
    # cached negatives, not re-read to be rejected again.
    assert reads == []
    assert calls == ["a.py"]


def test_changed_content_reextracts(cache_home):
    root = _tree(cache_home / "repo", {"a.py": "needle = 1\n"})
    paths = source_index.python_files(root)
    extract = lambda _p, raw: [raw.decode().strip()]  # noqa: E731
    first = source_index.cached_file_facts(
        "w68-change", root, paths, prefilter=None, extract=extract)
    assert first == {"a.py": ["needle = 1"]}
    (root / "a.py").write_text("needle = 22222\n")
    second = source_index.cached_file_facts(
        "w68-change", root, paths, prefilter=None, extract=extract)
    assert second == {"a.py": ["needle = 22222"]}


def test_roots_merge_without_evicting_each_other(cache_home):
    one = _tree(cache_home / "one", {"a.py": "needle = 1\n"})
    two = _tree(cache_home / "two", {"a.py": "needle = 222\n"})
    for root, want in ((one, "needle = 1"), (two, "needle = 222"),
                       (one, "needle = 1")):
        facts = source_index.cached_file_facts(
            "w68-roots", root, source_index.python_files(root),
            prefilter=None,
            extract=lambda _p, raw: [raw.decode().strip()])
        assert facts == {"a.py": [want]}


def test_word_counts_and_presence(cache_home):
    root = _tree(cache_home / "repo", {
        "a.py": "MAX_ROWS = 1\nuse(MAX_ROWS, MAX_ROWS2)\n",
        "b.py": "# MAX_ROWS mentioned\n",
        "c.py": "nothing here\n"})
    paths = source_index.python_files(root)
    counts = source_index.cached_word_counts(
        "w68-words", root, paths, ["MAX_ROWS"])
    assert counts == {"a.py": {"MAX_ROWS": 2},
                      "b.py": {"MAX_ROWS": 1}}
    presence = source_index.cached_word_presence(
        "w68-words", root, paths, ["MAX_ROWS"])
    assert presence == {"a.py": ["MAX_ROWS"], "b.py": ["MAX_ROWS"]}
    # A different candidate set is a different namespace, never
    # served the first set's facts.
    other = source_index.cached_word_presence(
        "w68-words", root, paths, ["nothing"])
    assert other == {"c.py": ["nothing"]}


def test_python_files_prunes_caches(cache_home):
    root = _tree(cache_home / "repo", {
        "a.py": "", "pkg/b.py": "", "pkg/__pycache__/c.py": "",
        ".git/d.py": "", "notes.txt": ""})
    rel = [p.relative_to(root).as_posix()
           for p in source_index.python_files(root)]
    assert rel == ["a.py", "pkg/b.py"]


def test_corrupt_cache_is_a_cold_scan(cache_home):
    root = _tree(cache_home / "repo", {"a.py": "needle = 1\n"})
    cache_path = source_index.cache_dir() / "source-index-w68-bad-v1.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text("{not json")
    facts = source_index.cached_file_facts(
        "w68-bad", root, source_index.python_files(root),
        prefilter=None, extract=lambda _p, raw: ["ok"])
    assert facts == {"a.py": ["ok"]}


# ── suite_shards extension + budgets ──────────────────────────────────

def test_extension_chunks_continue_slugs_and_cover():
    ss = _suite_shards()
    existing = [ss.ChunkPlan(shard=0, chunk=0, files=["tests/test_a.py"],
                             weight=1),
                ss.ChunkPlan(shard=0, chunk=1, files=["tests/test_b.py"],
                             weight=1),
                ss.ChunkPlan(shard=1, chunk=0, files=["tests/test_c.py"],
                             weight=1)]
    gained = [f"tests/test_g{i}.py" for i in range(7)]
    weights = {f: 2 for f in gained}
    chunks = ss.extension_chunks(existing, 2, 2, gained, weights)
    covered = sorted(f for c in chunks for f in c.files)
    assert covered == gained
    slugs = [c.slug for c in chunks]
    assert len(set(slugs)) == len(slugs)
    assert not set(slugs) & {c.slug for c in existing}
    # Per-shard indices continue past the frozen maximum.
    assert min(c.chunk for c in chunks if c.shard == 0) == 2
    assert min(c.chunk for c in chunks if c.shard == 1) == 1
    assert ss.extension_chunks(existing, 2, 2, [], weights) == []


def test_chunk_budget_scales_up_never_down():
    ss = _suite_shards()
    plan = ss.Plan(
        root=".", shards=1, chunk_files=15,
        files=["tests/test_a.py", "tests/test_b.py"],
        weights={"tests/test_a.py": 900, "tests/test_b.py": 100},
        chunks=[ss.ChunkPlan(0, 0, ["tests/test_a.py"], 900),
                ss.ChunkPlan(0, 1, ["tests/test_b.py"], 100)])
    heavy, light = plan.chunks
    # Mean weight 500: heavy chunk earns 600*900/500, light keeps
    # the full typical budget (never scaled down).
    assert ss.chunk_budget(600, heavy, plan) == pytest.approx(1080.0)
    assert ss.chunk_budget(600, light, plan) == 600
    assert ss.chunk_budget(None, heavy, plan) is None


def _campaign_tree(tmp_path):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_a.py").write_text(
        "def test_a():\n    assert True\n")
    (root / "tests" / "test_b.py").write_text(
        "def test_b():\n    assert True\n")
    return root


def test_extend_plan_appends_post_plan_files(tmp_path, capsys):
    ss = _suite_shards()
    root = _campaign_tree(tmp_path)
    out = tmp_path / "campaign"
    ss.run_campaign(ss.build_plan(root, 1, 15), out,
                    Path(sys.executable), 1, [], chunk_timeout=60,
                    deadline_seconds=0, resume=False)
    frozen = json.loads((out / "plan.json").read_text())
    (root / "tests" / "test_c.py").write_text(
        "def test_c():\n    assert True\n")
    (root / "tests" / "test_d.py").write_text(
        "def test_d():\n    assert True\n")

    # Without --extend-plan: frozen identity, owed files recorded
    # in the campaign record (not only stdout).
    result = ss.run_campaign(ss.build_plan(root, 1, 15), out,
                             Path(sys.executable), 1, [],
                             chunk_timeout=60, deadline_seconds=0,
                             resume=True)
    assert result["files_planned"] == len(frozen["files"])
    assert result["post_plan_files"] == [
        "tests/test_c.py", "tests/test_d.py"]
    assert "extend-plan" in capsys.readouterr().out

    # With --extend-plan: appended chunks, frozen chunk untouched.
    result = ss.run_campaign(ss.build_plan(root, 1, 15), out,
                             Path(sys.executable), 1, [],
                             chunk_timeout=60, deadline_seconds=0,
                             resume=True, extend_plan=True)
    assert result["files_planned"] == 4
    assert result["post_plan_files"] == []
    assert len(result["extensions"]) == 1
    assert result["extensions"][0]["files"] == [
        "tests/test_c.py", "tests/test_d.py"]
    extended = json.loads((out / "plan.json").read_text())
    assert extended["chunks"][0] == frozen["chunks"][0]
    assert extended["chunks"][1]["slug"] == "shard0-chunk001"
    assert sorted(extended["chunks"][1]["files"]) == [
        "tests/test_c.py", "tests/test_d.py"]

    # Re-extending with nothing new gained is a no-op.
    result = ss.run_campaign(ss.build_plan(root, 1, 15), out,
                             Path(sys.executable), 1, [],
                             chunk_timeout=60, deadline_seconds=0,
                             resume=True, extend_plan=True)
    assert result["files_planned"] == 4
    assert len(result["extensions"]) == 1
    assert json.loads((out / "plan.json").read_text()) == extended
