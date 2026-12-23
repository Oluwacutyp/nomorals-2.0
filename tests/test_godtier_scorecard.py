"""God-tier scorecard: synthetic-tree grading, ranking, JSON, tool, CLI."""

import json
from pathlib import Path

import pytest

from nomorals.godtier import (
    SCHEMA,
    SPECIALISTS,
    ScorecardStudio,
    build_scorecard,
    grade_for,
    layer_for,
    render_summary,
)
from nomorals.godtier.scorecard import main

STRONG = '''"""Strong organ: documented, typed, tested, error-aware."""

__all__ = ["Widget", "build_widget"]


class Widget:
    """A small complete widget."""

    def render(self, width: int) -> str:
        """Render at the given width."""
        if width <= 0:
            raise ValueError("width must be positive")
        return "x" * width


def build_widget(width: int) -> Widget:
    """Build a widget, validating width."""
    try:
        widget = Widget()
        widget.render(width)
    except ValueError:
        raise
    return widget
'''

STUB = '''# TODO: write this someday
# FIXME: everything


def do_thing(x):
    pass


def other(y):
    raise NotImplementedError


class Empty:
    pass
'''

DECENT_UNTESTED = '''"""Decent but nobody tests it."""

__all__ = ["double"]


def double(value: int) -> int:
    """Double a value."""
    if value < 0:
        raise ValueError("negative")
    return value * 2
'''


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    pkg = tmp_path / "nomorals" / "core"
    _write(tmp_path / "nomorals" / "__init__.py", '"""Fixture package."""\n')
    _write(pkg / "__init__.py", "")
    _write(pkg / "strong.py", STRONG)
    _write(pkg / "stub.py", STUB)
    _write(pkg / "decent.py", DECENT_UNTESTED)
    monolith = ['"""Monolith."""', "", '__all__ = ["f0"]', ""]
    for i in range(220):
        monolith += [
            f"def f{i}(value: int) -> int:",
            f'    """Function {i}."""',
            "    if value < 0:",
            '        raise ValueError("negative")',
            f"    return value + {i}",
            "",
            "",
        ]
    _write(pkg / "monolith.py", "\n".join(monolith))
    _write(pkg / "broken.py", "def broken(:\n")
    _write(tmp_path / "tests" / "test_strong.py",
           "from nomorals.core.strong import build_widget\n\n\n"
           "def test_build():\n    assert build_widget(2)\n")
    return tmp_path


def test_grades_and_layers():
    assert grade_for(95) == "god-tier"
    assert grade_for(10) == "stub-risk"
    assert layer_for("nomorals.core.policy") == "foundation"
    assert layer_for("nomorals.tools.x") == "surface"
    assert layer_for("nomorals.whatever.x") == "domain"
    assert layer_for("nomorals") == "root"


def test_strong_beats_stub_and_stub_is_weakest(tree):
    card = build_scorecard(tree)
    by_name = {m.module: m for m in card.modules}
    strong = by_name["nomorals.core.strong"]
    stub = by_name["nomorals.core.stub"]
    assert strong.score >= 85
    assert strong.tested
    assert strong.has_all and strong.has_docstring
    assert strong.typing_coverage == 1.0
    assert stub.score < 50
    assert stub.grade == "stub-risk"
    assert "stub-markers" in stub.flags
    assert "stub-bodies" in stub.flags
    assert "untested" in stub.flags
    assert stub.not_implemented == 1
    assert stub.stub_bodies >= 1
    weakest = card.weakest_modules(10)
    assert weakest[0].module == "nomorals.core.broken"  # syntax error = 0
    assert weakest[1].module == "nomorals.core.stub"
    assert card.strongest_modules(1)[0].module == "nomorals.core.strong"


def test_monolith_and_untested_signals(tree):
    card = build_scorecard(tree)
    by_name = {m.module: m for m in card.modules}
    mono = by_name["nomorals.core.monolith"]
    assert mono.lines > 1500
    assert "monolith" in mono.flags
    assert mono.components["size"] < 2.0
    assert mono.score < by_name["nomorals.core.strong"].score
    decent = by_name["nomorals.core.decent"]
    assert "untested" in decent.flags
    assert decent.components["tests"] == 0.0
    assert decent.next_actions  # tells the brain what to do next


def test_syntax_error_is_zero_not_crash(tree):
    card = build_scorecard(tree)
    broken = card.find_module("nomorals.core.broken")
    assert broken is not None
    assert broken.score == 0.0
    assert broken.parse_error
    assert "syntax-error" in broken.flags


def test_class_inventory_and_package_aggregate(tree):
    card = build_scorecard(tree)
    widget = [c for c in card.classes if c.name == "Widget"]
    assert len(widget) == 1
    assert widget[0].module == "nomorals.core.strong"
    assert widget[0].public_methods == 1
    assert widget[0].has_docstring
    pkg = card.find_package("nomorals.core")
    assert pkg is not None
    assert pkg.modules == 6  # init + strong/stub/decent/monolith/broken
    assert pkg.weakest_module == "nomorals.core.broken"
    assert pkg.untested >= 3
    assert card.weakest_packages(5)[0].package == "nomorals.core"


def test_json_shape_and_determinism(tree):
    card = build_scorecard(tree)
    summary = card.summary_dict()
    assert "proxies, not proof" in summary["disclaimer"]
    assert summary["totals"]["modules"] == len(card.modules)
    assert summary["totals"]["classes"] == len(card.classes)
    assert summary["weakest_modules"]
    assert summary["layers"]["foundation"]["modules"] >= 5
    full = card.to_dict()
    assert {m["module"] for m in full["modules"]} == {
        m.module for m in card.modules}
    json.dumps(full)  # must be JSON-serialisable
    again = build_scorecard(tree)
    assert again.to_dict() == full  # deterministic


def test_trivial_init_not_in_weakest(tree):
    card = build_scorecard(tree)
    names = [m.module for m in card.weakest_modules(50)]
    assert "nomorals.core" not in names  # empty __init__ is trivial
    with_trivial = [m.module for m in
                    card.weakest_modules(50, include_trivial=True)]
    assert "nomorals.core" in with_trivial


def test_cache_returns_same_card(tree):
    first = build_scorecard(tree, use_cache=True)
    second = build_scorecard(tree, use_cache=True)
    assert first is second


class _FakeRegistry:
    def __init__(self):
        self.registered = {}

    def register(self, name, **kwargs):
        def deco(fn):
            self.registered[name] = (kwargs, fn)
            return fn
        return deco


def test_tool_registration_and_actions(tree):
    from nomorals.tools.godtier import register

    registry = _FakeRegistry()
    register(registry)
    kwargs, fn = registry.registered["godtier_scorecard"]
    assert kwargs["capability"] == "fs.read"
    assert kwargs["annotations"]["read_only"] is True
    assert kwargs["result_protocol"] == "dict_ok"

    summary = fn("summary", root=str(tree))
    assert summary["ok"] and "GOD-TIER SCORECARD" in summary["text"]
    assert summary["scorecard"]["totals"]["modules"] >= 6

    weakest = fn("weakest", root=str(tree), limit=3)
    assert weakest["ok"] and len(weakest["weakest"]) == 3

    module = fn("module", root=str(tree), name="nomorals.core.stub")
    assert module["ok"] and module["module"]["grade"] == "stub-risk"

    package = fn("package", root=str(tree), name="nomorals.core")
    assert package["ok"] and package["package"]["modules"] == 6

    payload = fn("json", root=str(tree), full=True)
    assert payload["ok"] and payload["scorecard"]["classes"]
    json.dumps(payload)

    assert fn("module", root=str(tree), name="nope.nope")["ok"] is False
    assert fn("bogus", root=str(tree))["ok"] is False
    assert fn("summary", root=str(tree / "missing"))["ok"] is False


def test_cli_main(tree, capsys):
    assert main(["summary", "--root", str(tree)]) == 0
    out = capsys.readouterr().out
    assert "GOD-TIER SCORECARD STUDIO" in out
    assert "proxies, not proof" in out

    assert main(["json", "--root", str(tree)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["totals"]["modules"] >= 6

    assert main(["module", "--root", str(tree),
                 "--name", "nomorals.core.strong"]) == 0
    assert "Components (specialist verdicts):" in capsys.readouterr().out

    assert main(["module", "--root", str(tree),
                 "--name", "nomorals.nope"]) == 2


def test_studio_departments_pipeline_and_qa(tree):
    """The organ is a studio: departments, pipeline, QA in output."""
    card = ScorecardStudio().run(tree)
    summary = card.summary_dict()
    assert summary["schema"] == SCHEMA == "nomorals.godtier.scorecard/v1"
    studio = summary["studio"]
    dept_names = [d["name"] for d in studio["departments"]]
    assert dept_names == ["direction", "inventory", "grading",
                          "aggregation", "qa", "reporting"]
    grading = studio["departments"][2]
    assert [s["component"] for s in grading["specialists"]] == [
        s.component for s in SPECIALISTS]
    assert sum(s["max_score"] for s in grading["specialists"]) == 100
    stages = [step["stage"] for step in studio["pipeline"]]
    assert stages == [
        "direction:brief", "inventory:discover",
        "inventory:test-evidence", "inventory:ast-parse",
        "grading:specialists", "aggregation:packages-layers",
        "qa:verify-proxies", "reporting:rank-and-recommend"]
    assert studio["pipeline"][3]["outputs"]["modules"] == len(card.modules)
    qa = studio["qa"]
    assert qa["ok"] is True
    check_names = {c["check"] for c in qa["checks"]}
    assert {"weights-sum-100", "specialists-cover-components",
            "component-sums-match-scores", "deterministic-ordering",
            "parse-errors-flagged", "rankings-consistent"} <= check_names
    assert all(c["ok"] for c in qa["checks"])
    text = render_summary(card)
    assert "Studio departments:" in text
    assert "qa:verify-proxies" in text
    assert "QA: ok=True" in text


def test_work_queue_is_consumable_and_paths_are_repo_truth(tree):
    """Evolution/failure organs consume work_queue without re-inventory."""
    card = build_scorecard(tree)
    queue = card.summary_dict()["work_queue"]
    assert queue[0]["module"] == "nomorals.core.broken"
    assert queue[0]["path"] == "nomorals/core/broken.py"
    assert (tree / queue[0]["path"]).is_file()
    assert queue[0]["rank"] == 1
    assert queue[0]["priority"] == 100.0
    priorities = [item["priority"] for item in queue]
    assert priorities == sorted(priorities, reverse=True)
    for item in queue:
        assert set(item) >= {"rank", "module", "path", "package",
                             "layer", "score", "grade", "priority",
                             "flags", "next_actions", "tested"}
        assert (tree / item["path"]).is_file()


def test_specialists_grade_independently(tree):
    """Each specialist owns exactly one component and can grade alone."""
    from nomorals.godtier.scorecard import ModuleFacts

    facts = ModuleFacts(module="nomorals.x.y", path="nomorals/x/y.py",
                        package="nomorals.x", layer="domain",
                        kind="module", lines=10)
    components = [s.grade(facts).component for s in SPECIALISTS]
    assert sorted(components) == sorted(
        ["documentation", "public_api", "typing", "error_handling",
         "completeness", "size", "tests"])
    untested = [s for s in SPECIALISTS if s.component == "tests"][0]
    assert untested.grade(facts).flags == ("untested",)
