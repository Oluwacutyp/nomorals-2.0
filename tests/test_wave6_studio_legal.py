"""Wave 6: studio + legal departments as complete corporations.

Specialists registry, pipeline lanes (parallel, per-key FIFO,
owner lane, owner-unlimited override, profile-invariant
capability), durable state + integrity audit/recovery (studio),
batch pipelines + parallel ticks (legal), metrics/health,
department learning success+failure with true labels, QA gates,
standalone proofs, honest not-a-lawyer labeling, and the real
store/chat/tool wiring. No network, no credentials.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from nomorals.legal import department as legal_dept
from nomorals.studio import department as studio_dept

TENANCY = (
    "TENANCY AGREEMENT\n"
    "1. RENT\nThe rent is NGN 1,200,000 per year. The landlord may "
    "increase the rent at any time.\n"
    "2. WAIVER\nThe tenant agrees to waive all statutory rights.\n"
    "3. RENEWAL\nThis tenancy shall automatically renew each year.\n"
)


def _package(ext_id, kind, files, point):
    manifest = {
        "schema": 1, "id": ext_id, "name": "Test " + kind,
        "version": "1.0.0", "kind": kind,
        "publisher": {"name": "Tests"},
        "description": "Wave-6 test package.",
        "compat": {"studio": ({"interface": 1}
                              if kind == "plugin" else {})},
        "files": [{"path": name,
                   "sha256": hashlib.sha256(data).hexdigest(),
                   "size": len(data)}
                  for name, data in sorted(files.items())],
        "permissions": [], "extension_points": [point],
    }
    files = dict(files)
    files["craft-extension.json"] = json.dumps(manifest).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in sorted(files.items()):
            zf.writestr(name, data)
    return buf.getvalue()


THEME = {"schema": 1, "palette": {
    "dark": True, "background": "#111111", "surface": "#1a1a1a",
    "text": "#f2f2f2", "muted_text": "#c8c8c8", "line": "#333333",
    "accent": "#7fb3ff", "good": "#5fd35f", "warn": "#ffcf5c",
    "bad": "#ff7a7a"}}
PANEL = {"schema": 1, "page": "photo", "slot": "below",
         "title": "Notes",
         "blocks": [{"kind": "text", "text": "hello"}]}


def _theme_pkg(ext_id="org.example.w6-midnight"):
    return _package(ext_id, "theme",
                    {"theme.json": json.dumps(THEME).encode()},
                    "studio.theme")


def _panel_pkg(ext_id="org.example.w6-notes"):
    return _package(ext_id, "plugin",
                    {"panel.json": json.dumps(PANEL).encode()},
                    "photo.panel")


def _resource_pkg(ext_id="org.example.w6-textures"):
    return _package(ext_id, "resource",
                    {"assets/grain.bin": b"grain" * 256},
                    "studio.resource")


# ---------------------------------------------------------------------------
# Corporation shape: specialists, actions, capability invariance
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("dept,name", [(studio_dept, "studio"),
                                       (legal_dept, "legal")])
def test_specialists_registry_complete(dept, name):
    assert dept.DEPARTMENT == name
    assert len(dept.SPECIALISTS) >= 10
    for spec in dept.SPECIALISTS.values():
        assert spec["module"].startswith(f"nomorals.{name}")
        assert spec["responsibility"]
    result = dept.department_action("specialists")
    assert result["ok"] and result["specialists"] == dept.SPECIALISTS
    assert dept.department_action("help")["actions"] == list(dept.ACTIONS)


@pytest.mark.parametrize("dept", [studio_dept, legal_dept])
def test_unknown_action_fails_named_and_teaches(dept):
    before = dept.metrics()["failures"]
    result = dept.department_action("definitely-not-an-action")
    assert result["ok"] is False
    assert "unknown" in result["error"]
    assert dept.metrics()["failures"] > before


@pytest.mark.parametrize(
    "dept,env", [(studio_dept, "NM_STUDIO_WORKERS"),
                 (legal_dept, "NM_LEGAL_WORKERS")])
def test_owner_workers_override_unlimited(dept, env, monkeypatch):
    monkeypatch.setenv(env, "64")
    assert dept.resolve_workers(items=100) == 64
    monkeypatch.setenv(env, "0")  # unlimited: sized to the work
    assert dept.resolve_workers(items=500) >= 500
    assert dept.resolve_workers(0, items=500) >= 500
    monkeypatch.setenv(env, "not-a-number")  # typo never caps/crashes
    assert dept.resolve_workers(items=4) >= 1


@pytest.mark.parametrize("dept", [studio_dept, legal_dept])
def test_lanes_ordered_error_isolated_per_key_fifo(dept):
    assert dept.parallel_map(lambda n: n * n, range(40),
                             workers=8) == [n * n for n in range(40)]
    captured = dept.parallel_map(lambda n: 1 // n, [2, 0, 1],
                                 workers=3, capture_errors=True)
    assert captured[0] == 0 and captured[1]["ok"] is False
    assert captured[2] == 1
    seen = []

    def keyed(item):
        seen.append(item)
        return item[1]

    dept.parallel_map(keyed,
                      [("a", i) for i in range(8)]
                      + [("b", i) for i in range(8)],
                      workers=8, key=lambda item: item[0])
    assert [n for k, n in seen if k == "a"] == list(range(8))
    # Owner lane: same contract, reserved interactive priority.
    assert dept.parallel_map(lambda n: n + 1, range(5),
                             owner=True) == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("dept", [studio_dept, legal_dept])
def test_learning_success_and_failure_true_labels(dept):
    ok = dept.record_outcome("wave6_probe", True, detail="ok")
    bad = dept.record_outcome("wave6_probe", False,
                              detail="errored: boom", status="errored")
    assert isinstance(ok, dict) and isinstance(bad, dict)
    if bad.get("recorded"):
        assert bad["label"] in ("failure", "errored")
        assert bad["success"] is False
    stats = dept.learning_stats()
    assert stats["department"] == dept.DEPARTMENT
    assert "shared" in stats and "evolution_targets" in stats
    local = stats["local"]["actions"]["wave6_probe"]
    assert local["success"] >= 1 and local["failure"] >= 1


# ---------------------------------------------------------------------------
# Studio: batch pipeline, integrity audit, recovery, store wiring
# ---------------------------------------------------------------------------

def test_studio_audit_package_preflight():
    assert studio_dept.audit_package(_theme_pkg())["ok"]
    broken = studio_dept.audit_package(b"not a zip")
    assert broken["ok"] is False and broken["problems"]
    batch = studio_dept.audit_batch(
        [_theme_pkg(), _panel_pkg(), b"junk"], workers=3)
    assert batch["count"] == 3 and batch["ok"] is False
    assert [r["ok"] for r in batch["results"]] == [True, True, False]


def test_studio_install_batch_isolates_failures(tmp_path):
    from nomorals.studio.store import StudioStore

    store = StudioStore(root=str(tmp_path / "ext"))
    batch = studio_dept.install_batch(
        store, [_theme_pkg(), _panel_pkg(), _resource_pkg(),
                b"truncated"], owner=True)
    assert len(batch["installed"]) == 3
    assert len(batch["failed"]) == 1
    assert {i["kind"] for i in batch["installed"]} == {
        "theme", "plugin", "resource"}
    # Manifest persisted beside payload -> later audit can verify.
    pkg = store.package_dir("org.example.w6-midnight", "1.0.0")
    assert (pkg / "craft-extension.json").is_file()
    assert (pkg / "theme.json").is_file()
    audit = studio_dept.verify_store(store)
    assert audit["ok"], audit
    assert len(audit["installed"]) == 3


def test_studio_verify_detects_corruption_and_dangling(tmp_path):
    from nomorals.studio.store import StudioStore

    store = StudioStore(root=str(tmp_path / "ext"))
    store.install_zip(_resource_pkg())
    payload = (store.package_dir("org.example.w6-textures", "1.0.0")
               / "assets" / "grain.bin")
    original = payload.read_bytes()
    payload.write_bytes(b"X" + original[1:])
    audit = studio_dept.verify_store(store)
    assert audit["ok"] is False
    assert any("sha256 mismatch" in p
               for a in audit["installed"] for p in a["problems"])
    payload.write_bytes(original)
    assert studio_dept.verify_store(store)["ok"]
    # Dangling reference: hand-edit state, audit names it, recovery
    # prunes it in one atomic generation-bumped write.
    state_path = tmp_path / "ext" / "state.json"
    state = json.loads(state_path.read_text())
    state["enabled"].setdefault("studio", []).append("org.example.gone")
    state_path.write_text(json.dumps(state))
    audit = studio_dept.verify_store(store)
    assert any("dangles" in p for p in audit["problems"])
    generation = store.state().generation
    recovered = studio_dept.recover_store(store, prune_dangling=True)
    assert recovered["ok"], recovered
    assert store.state().generation > generation


def test_studio_recover_quarantines_damaged_state(tmp_path):
    from nomorals.studio.store import StudioStore

    root = tmp_path / "ext"
    store = StudioStore(root=str(root))
    store.install_zip(_theme_pkg())
    (root / "state.json").write_bytes(b"{damaged")
    audit = studio_dept.verify_store(store)
    assert audit["ok"] is False and "state_error" in audit
    # Dry by default: nothing touched.
    dry = studio_dept.recover_store(store)
    assert dry["actions"] == [] and (root / "state.json").exists()
    recovered = studio_dept.recover_store(store, quarantine_state=True)
    assert any("quarantined" in a for a in recovered["actions"])
    assert list(root.glob("state.json.quarantine-*"))  # kept, not deleted
    # Store usable again from a clean state.
    assert StudioStore(root=str(root)).state().installed == []


def test_studio_store_records_learning(tmp_path):
    from nomorals.studio.store import StoreError, StudioStore

    store = StudioStore(root=str(tmp_path / "ext"))
    before = studio_dept.metrics()["actions"].get("install", {})
    store.install_zip(_theme_pkg())
    with pytest.raises(StoreError):
        store.install_zip(b"junk")
    store.set_enabled("studio", "org.example.w6-midnight", True)
    store.set_active_theme("studio", "org.example.w6-midnight")
    store.uninstall("org.example.w6-midnight")
    actions = studio_dept.metrics()["actions"]
    assert actions["install"]["success"] > before.get("success", 0)
    assert actions["install"]["failure"] > before.get("failure", 0)
    assert actions["set_enabled"]["success"] >= 1
    assert actions["set_active_theme"]["success"] >= 1
    assert actions["uninstall"]["success"] >= 1


def test_studio_version_ordering_both_directions():
    from nomorals.studio.version import Version

    assert Version.parse("1.10.0") > Version.parse("1.9.9")
    assert Version.parse("1.9.9") < Version.parse("1.10.0")
    assert Version.parse("2.0.0") >= Version.parse("2.0.0")
    assert Version.parse("1.0.0") <= Version.parse("1.0.1")


def test_studio_health_and_qa(tmp_path):
    from nomorals.studio.store import StudioStore

    store = StudioStore(root=str(tmp_path / "ext"))
    store.install_zip(_theme_pkg())
    health = studio_dept.studio_health(store)
    assert health["status"] == "ok"
    assert health["integrity"]["ok"] is True
    assert health["caps"] and health["lanes"]["per_key_ordering"]
    assert health["lanes"]["owner_override_env"] == "NM_STUDIO_WORKERS"
    qa = studio_dept.qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]


def test_studio_standalone_proof():
    proof = studio_dept.self_proof()
    assert proof["ok"] and len(proof["installed"]) == 3
    assert proof["batch_failed_isolated"] == 1
    assert proof["integrity_ok"] and proof["corruption_detected"]
    assert proof["speed"]["results_equal"] is True
    assert proof["qa"]["ok"]


# ---------------------------------------------------------------------------
# Legal: batch pipelines, parallel ticks, honesty, chat/tool wiring
# ---------------------------------------------------------------------------

def test_legal_review_batch_parallel_with_disclaimer():
    batch = legal_dept.review_batch(
        [TENANCY, TENANCY.replace("1,200,000", "900,000"),
         "EMPLOYMENT CONTRACT\nProbation is 12 months."],
        contract_type="auto", owner=True)
    assert batch["ok"] and batch["count"] == 3
    assert "not legal advice" in batch["disclaimer"]
    assert "T-99" in batch["results"][0]["finding_ids"]
    # Serial truth equals parallel truth.
    from nomorals.legal.contracts import review_contract

    serial = review_contract(TENANCY, "auto")
    assert batch["results"][0]["grade"] == serial.grade
    assert batch["results"][0]["score"] == serial.score


def test_legal_aid_and_research_batches():
    aid = legal_dept.aid_batch(
        ["What is notice to quit in Lagos?",
         "My landlord locked me out"], owner=True)
    assert aid["ok"] and aid["count"] == 2
    assert all(r["text"] for r in aid["results"])
    assert "not legal advice" in aid["disclaimer"]
    research = legal_dept.research_batch(
        ["notice to quit Lagos tenancy"], owner=True)
    assert research["ok"] and research["count"] == 1
    assert 0.0 <= research["results"][0]["groundedness"] <= 1.0


def test_legal_parallel_ticks_isolated(tmp_path):
    from nomorals.legal.portfolio import ContractPortfolio
    from nomorals.legal.regulatory import RegulatoryWatch

    portfolio = ContractPortfolio(db_path=str(tmp_path / "p.db"))
    regwatch = RegulatoryWatch(db_path=str(tmp_path / "r.db"))
    regwatch.watch("CBN", ["payments"])
    ticks = legal_dept.run_ticks_parallel(portfolio=portfolio,
                                          store=regwatch)
    assert ticks["ok"], ticks
    assert set(ticks["ticks"]) == {"portfolio", "regulatory"}
    assert "not legal advice" in ticks["disclaimer"]


def test_legal_health_qa_and_honesty(tmp_path):
    from nomorals.legal.contracts import DISCLAIMER
    from nomorals.legal.portfolio import ContractPortfolio
    from nomorals.legal.regulatory import RegulatoryWatch

    assert "not legal advice" in DISCLAIMER
    assert "not a lawyer" in DISCLAIMER
    health = legal_dept.legal_health(
        portfolio=ContractPortfolio(db_path=str(tmp_path / "p.db")),
        regwatch=RegulatoryWatch(db_path=str(tmp_path / "r.db")))
    assert health["status"] == "ok"
    assert health["corpus"]["files"]
    assert health["disclaimer"] == DISCLAIMER
    assert health["lanes"]["owner_override_env"] == "NM_LEGAL_WORKERS"
    qa = legal_dept.qa_self_check()
    assert qa["ok"], [c for c in qa["checks"] if not c["ok"]]


def test_legal_chat_and_tool_surface():
    from nomorals.legal.chat import control_legal_full
    from nomorals.legal.tools import ACTIONS

    for verb in ("health", "doctor", "metrics", "learning",
                 "specialists"):
        assert verb in ACTIONS
        reply = control_legal_full(verb)
        assert "not legal advice" in reply
    # Bare question still routes to aid, unchanged.
    reply = control_legal_full("What is notice to quit?")
    assert "not legal advice" in reply
    actions = legal_dept.metrics()["actions"]
    assert actions["control:health"]["success"] >= 1
    assert actions["control:aid"]["success"] >= 1


def test_legal_standalone_proof():
    proof = legal_dept.self_proof()
    assert proof["ok"] and proof["portfolio_contracts"] == 1
    assert proof["ticks_ok"] and proof["aid_answered"] == 3
    assert proof["speed"]["results_equal"] is True
    assert proof["qa"]["ok"]
    assert "not legal advice" in proof["disclaimer"]


def test_package_exports():
    import nomorals.legal as legal
    import nomorals.studio as studio

    assert studio.STUDIO_SPECIALISTS is studio_dept.SPECIALISTS
    assert studio.verify_store is studio_dept.verify_store
    assert legal.LEGAL_SPECIALISTS is legal_dept.SPECIALISTS
    assert legal.review_batch is legal_dept.review_batch
    assert Path(studio.__file__).parent.joinpath(
        "__main__.py").is_file()
    assert Path(legal.__file__).parent.joinpath(
        "__main__.py").is_file()
