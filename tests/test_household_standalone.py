"""Census #15: household reachable end-to-end + family CLI parity.

Probe: bootstrap family → create commitment via service/tool/chat/CLI
→ list → complete → audit trail → role-visibility denial (teen audit,
stranger, non-owner commitment transition, private item hidden).
"""

import pytest

from nomorals.cmdline.commands.family import run_family_cli
from nomorals.cmdline.commands.household import run_household_cli
from nomorals.family.registry import family_registry
from nomorals.household.service import (
    HouseholdService,
    buttons_for_household,
    handle_household_command,
)
from nomorals.tools.household_standalone import household_tool, register


@pytest.fixture()
def root(tmp_path):
    reg = family_registry(tmp_path / "fam")
    for pid, name, role in [("owner1", "Owner", "owner"),
                            ("ada", "Adaeze", "adult"),
                            ("kid", "Kid", "teen")]:
        reg.call("family_person_add", actor_id="owner1",
                 actor_role="owner", person_id=pid,
                 display_name=name, role=role)
    return tmp_path / "fam"


@pytest.fixture()
def svc(root):
    service = HouseholdService.at_root(root)
    yield service
    service.close()


def test_e2e_create_list_complete_audit(svc):
    entry = svc.add_commitment("Pay the rent", owner_person="ada",
                               due=1_800_000_000.0)
    listed = svc.list_kind("commitments", actor="kid")  # shared: teen sees
    assert [r["id"] for r in listed["rows"]] == [entry["id"]]
    done = svc.complete(entry["id"], actor="ada")  # commitment owner
    assert done["status"] == "done"
    assert svc.status()["commitments_done"] == 1
    actions = [e["action"] for e in svc.audit()["rows"]]
    assert "shared_commitment_add" in actions
    assert "shared_commitment_done" in actions


def test_role_visibility_denials(svc):
    entry = svc.add_commitment("Owner task", owner_person="owner1")
    with pytest.raises(PermissionError):
        svc.audit(actor="kid")            # audit is owner-only
    with pytest.raises(PermissionError):
        svc.complete(entry["id"], actor="kid")   # not owner/creator
    with pytest.raises(PermissionError):
        svc.list_kind("commitments", actor="stranger")
    # private per-person item: teen sees only ada's shared items
    svc.household.registry.call(
        "family_item_put", actor_id="ada", actor_role="adult",
        person_id="ada", item_id="priv1", kind="note", title="Diary",
        body="secret", visibility="private")
    assert svc.visible("ada", actor="kid") == []
    assert [i["id"] for i in svc.visible("ada")] == ["priv1"]  # owner audit


def test_chat_handler_designed_and_copyable(svc):
    out = handle_household_command(
        "add commitment Buy milk | ada | 2030-01-02", svc)
    assert "𝗛𝗢𝗨𝗦𝗘𝗛𝗢𝗟𝗗" in out and "Buy milk" in out
    assert "`/household done " in out  # individually copyable
    listing = handle_household_command("commitments", svc)
    assert "Buy milk" in listing
    cid = svc.list_kind("commitments")["rows"][0]["id"]
    assert "now done" in handle_household_command(f"done {cid}", svc)
    # member viewpoint preview: teen audit refused, honestly rendered
    refused = handle_household_command("as kid audit", svc)
    assert "refused" in refused
    cal = handle_household_command(
        "add calendar Dentist | 2030-01-03 10:00 | kid", svc)
    assert "Dentist" in cal
    assert "Family car" in handle_household_command(
        "add asset Family car | owner1", svc)
    assert "open" in handle_household_command("status", svc)


def test_buttons_correspond_and_fit_budget(svc):
    entry = svc.add_commitment("Chore")
    rows = buttons_for_household(
        "commitments", svc.list_kind("commitments")["rows"])
    callbacks = [cb for row in rows for _, cb in row]
    assert f"household done {entry['id']}" in callbacks
    assert all(len(cb.encode()) <= 47 for cb in callbacks)


def test_brain_tool_owner_context_only(root):
    added = household_tool("add", {"root": str(root), "kind": "commitment",
                                   "what": "Tool task",
                                   "owner_person": "ada"})
    cid = added["added"]["id"]
    assert household_tool("list", {"root": str(root)})["total"] == 1
    assert household_tool("complete", {"root": str(root), "id": cid}
                          )["commitment"]["status"] == "done"
    audit = household_tool("audit", {"root": str(root)})
    assert any(e["action"] == "shared_commitment_done"
               for e in audit["rows"])
    with pytest.raises(PermissionError):
        household_tool("status", {"root": str(root), "actor": "kid"})

    class FakeRegistry:
        def __init__(self):
            self.tools = {}

        def register(self, name, description="", capability=None):
            def deco(fn):
                self.tools[name] = (fn, capability)
                return fn
            return deco

    reg = FakeRegistry()
    register(reg)
    assert "household" in reg.tools
    assert reg.tools["household"][0]("status", {"root": str(root)})["ready"]


def test_cli_household_and_family_parity(root, tmp_path):
    code, text = run_household_cli(
        ["add", "commitment", "CLI task", "|", "ada"], root)
    assert code == 0 and "CLI task" in text
    code, text = run_household_cli(["commitments"], root)
    assert code == 0 and "CLI task" in text
    code, payload = run_family_cli(["list"], root)
    assert code == 0 and "ada — Adaeze (adult" in payload["text"]
    code, payload = run_family_cli(["policy"], root)
    assert code == 0 and "family.profile" in payload["text"]
    code, payload = run_family_cli(["audit"], root)
    assert code == 0 and payload["total"] >= 3
    # family CLI bootstrap on a fresh root + item round-trip
    fresh = tmp_path / "fresh"
    code, _ = run_family_cli(["add", "boss", "Boss"], fresh)
    assert code == 0
    code, payload = run_family_cli(
        ["item", "boss", "note", "Hello", "|", "body", "|", "shared"], fresh)
    assert code == 0
    code, payload = run_family_cli(["items", "boss"], fresh)
    assert payload["total"] == 1
    code, payload = run_family_cli(["revoke", "boss"], fresh)
    assert code == 1 and "last owner" in payload["text"]


def test_no_caps_by_default_env_cap_reported(svc, monkeypatch):
    for i in range(5):
        svc.add_commitment(f"task {i}")
    assert svc.list_kind("commitments")["truncated"] is False
    monkeypatch.setenv("NM_HOUSEHOLD_MAX_LIST", "2")
    got = svc.list_kind("commitments")
    assert got["truncated"] is True and got["total"] == 5
    assert len(got["rows"]) == 2
    monkeypatch.setenv("NM_HOUSEHOLD_MAX_LIST", "0")  # 0 = unlimited
    assert svc.list_kind("commitments")["truncated"] is False


def test_empty_household_honest_status(tmp_path):
    svc = HouseholdService.at_root(tmp_path / "empty")
    try:
        st = svc.status()
        assert st["ready"] is False and "/family add owner" in st["hint"]
        assert "/family add owner" in handle_household_command("", svc)
    finally:
        svc.close()
