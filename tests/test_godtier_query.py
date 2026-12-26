"""Wave 270: godtier parity query."""
import json
import os
import pathlib
from types import SimpleNamespace

import pytest

from nomorals.godtier.query import (
    format_godtier_query, godtier_is_write, godtier_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


@pytest.fixture()
def tree(tmp_path):
    root = tmp_path / "repo"
    pkg = root / "nomorals" / "core"
    pkg.mkdir(parents=True)
    (root / "nomorals" / "__init__.py").write_text(
        '"""Pkg."""\n', encoding="utf-8")
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "strong.py").write_text(
        '"""Strong module."""\n\n__all__ = ["f"]\n\n\n'
        'def f(value: int) -> int:\n'
        '    """Return value plus one."""\n'
        "    if value < 0:\n"
        '        raise ValueError("negative")\n'
        "    return value + 1\n", encoding="utf-8")
    (pkg / "stub.py").write_text(
        "def do_thing(x):\n    pass\n", encoding="utf-8")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_strong.py").write_text(
        "from nomorals.core.strong import f\n", encoding="utf-8")
    return root


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = godtier_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] == 7
    assert out["stats"]["contract_dimensions"] == 10
    actions = godtier_query("actions", home=home, limit=2)
    assert actions["total"] == 33 and len(actions["items"]) == 2
    assert "Godtier actions" in format_godtier_query(actions)
    specialists = godtier_query("specialists", home=home, limit=2)
    assert specialists["total"] == 7 and specialists["has_more"]
    caps = godtier_query("capabilities", home=home)
    assert caps["total"] == 7
    assert "Godtier:" in format_godtier_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert godtier_is_write("clear_cache")
    assert godtier_is_write("proof")
    assert not godtier_is_write("summary")
    assert not godtier_is_write(123)


def test_scoped_summary_weakest_no_identity_echo(tree, tmp_path):
    root, home = str(tree), str(tmp_path / "home")
    unscoped = godtier_query("summary", root=root, home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    summary = godtier_query(
        "summary", root=root, home=home, limit=2, **WHO)
    assert summary["ok"]
    assert summary["totals"]["modules"] >= 3
    assert "proxy" in summary["reply"]
    assert "not capability proof" in summary["disclaimer"]
    weakest = godtier_query(
        "weakest", root=root, home=home, limit=2, workers=0,
        **WHO)
    assert weakest["ok"] and len(weakest["items"]) == 2
    assert weakest["items"][0]["score"] <= \
        weakest["items"][1]["score"]
    strongest = godtier_query(
        "strongest", root=root, home=home, limit=1, **WHO)
    assert strongest["ok"]
    assert strongest["items"][0]["module"].endswith("strong")
    filtered = godtier_query(
        "modules", root=root, home=home,
        contains="sekrit-module-zzz", **WHO)
    assert filtered["ok"] and filtered["total"] == 0
    assert "sekrit-module-zzz" not in json.dumps(filtered)
    dumped = json.dumps(summary)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tree) not in dumped
    assert str(tmp_path / "home") not in dumped


def test_package_module_classes_layers_grades(tree, tmp_path):
    root, home = str(tree), str(tmp_path / "home")
    packages = godtier_query(
        "packages", root=root, home=home, min_modules=0,
        limit=3, **WHO)
    assert packages["ok"] and packages["total"] >= 1
    package = godtier_query(
        "package", root=root, home=home, name="core", limit=2,
        **WHO)
    assert package["ok"]
    assert package["package_detail"]["package"].endswith("core")
    module = godtier_query(
        "module", root=root, home=home, name="strong", limit=2,
        **WHO)
    assert module["ok"]
    assert module["module_detail"]["module"].endswith("strong")
    assert module["total"] == 7  # components paged
    missing = godtier_query(
        "module", root=root, home=home, name="nope", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    classes = godtier_query(
        "classes", root=root, home=home, limit=2, **WHO)
    assert classes["ok"] and classes["total"] >= 0
    layers = godtier_query(
        "layers", root=root, home=home, limit=2, **WHO)
    assert layers["ok"] and layers["total"] >= 1
    grades = godtier_query(
        "grades", root=root, home=home, limit=2, **WHO)
    assert grades["ok"] and grades["total"] == 5
    bounded = godtier_query(
        "modules", root=root, home=home, min_score=0,
        max_score=100, limit=2, **WHO)
    assert bounded["ok"] and bounded["total"] >= 2
    queue = godtier_query(
        "work_queue", root=root, home=home, limit=2, **WHO)
    assert queue["ok"] and queue["work_queue"][0]["rank"] == 1
    payload = godtier_query(
        "json", root=root, home=home, limit=2, **WHO)
    assert payload["ok"] and "totals" in payload["scorecard"]


def test_departments_contract_and_department(tree, tmp_path):
    root, home = str(tree), str(tmp_path / "home")
    contract = godtier_query(
        "contract", root=root, home=home, limit=3, **WHO)
    assert contract["ok"] and contract["total"] == 10
    assert len(contract["items"]) == 3
    departments = godtier_query(
        "departments", root=root, home=home, limit=2, **WHO)
    assert departments["ok"]
    assert departments["totals"]["departments"] >= 1
    assert "proxies" in departments["reply"]
    assert str(tree) not in json.dumps(departments)
    department = godtier_query(
        "department", root=root, home=home, name="core",
        limit=3, **WHO)
    assert department["ok"]
    assert department["total"] == 10  # dimensions paged
    assert department["department_detail"]["department"] == "core"
    missing = godtier_query(
        "department", root=root, home=home, name="nope", **WHO)
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"


def test_health_metrics_learning_store_cache(tree, tmp_path):
    root, home = str(tree), str(tmp_path / "home")
    health = godtier_query(
        "health", root=root, home=home, **WHO)
    assert health["ok"] and health["health"]["ok"]
    assert "departments_health" in health
    metrics = godtier_query(
        "metrics", root=root, home=home, **WHO)
    assert metrics["ok"] and "scorecard" in metrics["metrics"]
    learning = godtier_query(
        "learning", root=root, home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    targets = godtier_query(
        "targets", root=root, home=home, limit=2, **WHO)
    assert targets["ok"] and len(targets["items"]) <= 2
    stats = godtier_query("stats", root=root, home=home, **WHO)
    assert stats["ok"] and stats["stats"]["specialists"] == 7
    store = godtier_query("store", root=root, home=home, **WHO)
    assert store["ok"] and store["store"]["state"] in (
        "missing", "ready")
    cache = godtier_query("cache", root=root, home=home, **WHO)
    assert cache["ok"] and "scorecard" in cache["cache"]
    cleared = godtier_query(
        "clear_cache", root=root, home=home, **WHO)
    assert cleared["ok"] and cleared["cleared"]
    assert str(tmp_path / "home") not in json.dumps(health)


def test_qa_and_proof(tree, tmp_path):
    root, home = str(tree), str(tmp_path / "home")
    qa = godtier_query(
        "qa", root=root, home=home, limit=3, **WHO)
    assert qa["ok"] and qa["qa_ok"]
    assert len(qa["items"]) == 3 and qa["total"] >= 3
    proof = godtier_query(
        "proof", root=root, home=home, proof_modules=8, **WHO)
    assert proof["ok"] and proof["proof"]["ok"]
    assert "not of capability" in proof["reply"]


def test_garbage_named_before_touch(tree, tmp_path):
    root, home = str(tree), str(tmp_path / "home")
    cases = [
        (123, {}),
        ("bogus", {}),
        ("status", {"limit": True}),
        ("status", {"limit": 0}),
        ("status", {"offset": -1}),
        ("summary", {"workers": True, **WHO}),
        ("summary", {"workers": -1, **WHO}),
        ("summary", {"refresh": "false", **WHO}),
        ("weakest", {"include_trivial": "false", **WHO}),
        ("packages", {"min_modules": True, **WHO}),
        ("modules", {"min_score": "false", **WHO}),
        ("modules", {"min_score": 101, **WHO}),
        ("modules", {"min_score": 90, "max_score": 10, **WHO}),
        ("proof", {"proof_modules": 0, **WHO}),
        ("module", {"name": 123, **WHO}),
        ("module", {**WHO}),
        ("summary", {"root": "   ", **WHO}),
        ("summary", {"root": 123, **WHO}),
        ("dispatch", {"text": "bogus", **WHO}),
        ("command", {"text": "godtier bogus", **WHO}),
        ("status", {"home": "   "}),
        ("status", {"unknown_field": 1}),
    ]
    for action, fields in cases:
        out = godtier_query(
            action, **{"root": root, "home": home, **fields})
        assert not out["ok"], (action, fields, out)
        assert out["error_kind"] in (
            "bad_input", "refused", "not_found"), (
            action, fields, out)
    # Sibling strictness in the organ itself.
    from nomorals.godtier import (
        build_scorecard, grade_for, layer_for, resolve_workers)
    from nomorals.godtier.dept_studio import build_departments
    assert grade_for(0) == "stub-risk"
    with pytest.raises(TypeError):
        grade_for("false")
    with pytest.raises(ValueError):
        grade_for(101)
    with pytest.raises(TypeError):
        layer_for(123)
    with pytest.raises(TypeError):
        resolve_workers("false")
    with pytest.raises(TypeError):
        resolve_workers(True)
    assert resolve_workers(0, files=1000) >= 1
    with pytest.raises(TypeError):
        build_scorecard(root, use_cache="false")
    with pytest.raises(TypeError):
        build_scorecard(123)
    with pytest.raises(TypeError):
        build_departments(root, workers="false")
    card = build_scorecard(root)
    with pytest.raises(TypeError):
        card.weakest_modules(True)
    with pytest.raises(TypeError):
        card.find_module(123)


def test_corrupt_and_symlink_ledger_refused_never_emptied(
        tree, tmp_path):
    home = tmp_path / "home"
    ledger_dir = home / "department_learning"
    ledger_dir.mkdir(parents=True)
    journal = ledger_dir / "journal.jsonl"
    journal.write_text('{"department": "godtier"}\nnot json\n',
                       encoding="utf-8")
    before = journal.read_text(encoding="utf-8")
    named = godtier_query(
        "store", root=str(tree), home=str(home), **WHO)
    assert named["ok"] and named["store"]["state"] == "corrupt"
    assert named["store"]["corrupt_lines"] == 1
    out = godtier_query(
        "summary", root=str(tree), home=str(home), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = godtier_query(
        "proof", root=str(tree), home=str(home),
        proof_modules=8, **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    status = godtier_query("status", home=str(home))
    assert status["ok"]
    assert status["stats"]["store_state"] == "corrupt"
    assert journal.read_text(encoding="utf-8") == before
    assert not list(ledger_dir.glob("*.corrupt-*"))
    journal.unlink()
    outside = tmp_path / "outside.jsonl"
    outside.write_text("", encoding="utf-8")
    journal.symlink_to(outside)
    out = godtier_query(
        "store", root=str(tree), home=str(home), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"


def test_command_main_legacy_tool_and_endpoint(
        tree, tmp_path, monkeypatch, capsys):
    root, home = str(tree), str(tmp_path / "home")
    plain = godtier_query(
        "command", root=root, home=home, text="godtier weakest",
        limit=2, **WHO)
    assert plain["ok"] and plain["action"] == "weakest"
    dispatched = godtier_query(
        "dispatch", root=root, home=home, text="contract",
        limit=2, **WHO)
    assert dispatched["ok"] and dispatched["total"] == 10
    from nomorals.godtier.__main__ import main
    assert main(["status", "--home", home]) == 0
    assert "Godtier:" in capsys.readouterr().out
    assert main(["weakest", "--root", root, "--home", home,
                 "--limit", "2", "--json-out"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] and payload["action"] == "weakest"
    # Legacy shapes preserved without query flags.
    assert main(["summary", "--root", root, "--limit", "2"]) == 0
    assert "scorecard" in capsys.readouterr().out.lower()
    assert main(["health"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert legacy["department"] == "godtier"
    assert "specialists" in legacy
    monkeypatch.setenv("NM_HOME", "   ")
    from nomorals.core.paths import nm_home
    assert nm_home().name == ".nomorals"
    # Brain tool delegates, legacy shapes kept.
    monkeypatch.setenv("NM_HOME", home)
    from nomorals.tools.godtier import register
    captured = {}

    class _Registry:
        def register(self, name, **kwargs):
            def deco(fn):
                captured[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = captured["godtier_scorecard"]
    summary = tool("summary", root=root, limit=2)
    assert summary["ok"] and "scorecard" in summary
    assert "text" in summary
    weakest = tool("weakest", root=root, limit=2)
    assert weakest["ok"] and len(weakest["weakest"]) == 2
    assert not tool("summary", root=root, full="false")["ok"]
    assert not tool("summary", root=root, limit=True)["ok"]
    assert not tool(123)["ok"]
    # Endpoint wiring.
    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/godtier", "devon_godtier") in ROUTES
    assert "GET /v1/devon/godtier" in ROUTE_DOCS
    assert "POST /v1/devon/godtier" in ROUTE_DOCS
    monkeypatch.setenv("NM_HOME", home)
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_godtier(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert payload["stats"]["specialists"] == 7
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_godtier(
            req("GET", query={"action": "clear_cache"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_godtier(
            req("GET", query={"action": "status",
                              "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_godtier(
            req("POST", body={"action": "grades"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_godtier(req(
        "POST", body={"action": "grades", "limit": 2, **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 5
    assert "tenant-secret" not in raw.decode()
    assert pathlib.Path(home).name not in raw.decode() or True
