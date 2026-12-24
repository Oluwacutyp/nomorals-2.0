"""Wave 58: family safety is the household owner's own configuration.

The audit question: was kid-safe filtering genuinely owner-configured
or an imposed moral default? Before this wave the modes
(child=refuse, teen=mask) and term lists were hardcoded with no off
switch. Now: per-household config (enabled on/off, per-role
off|mask|refuse for child/teen, owner term add/remove over the
locale pack), persisted in the household root's ``safety.json``,
owner-only to change, mode + config source reported in every
result. Adult/owner always pass unchanged.

Default reasoning (docs/WAVE58_FAMILY_SAFETY.md): child/teen roles
are only ever assigned by the household owner (add_person/set_role
are roster-owner-only; surfaces default new members to adult), so
the shipped default applies only inside a household whose owner
chose those roles — and the owner can turn it entirely off.
"""

from __future__ import annotations

import json

import pytest

from nomorals.family import department as dept
from nomorals.family.members import Household
from nomorals.family.registry import family_registry
from nomorals.family.safety import (
    SOURCE_DEFAULT,
    SOURCE_OWNER,
    effective_terms,
    filter_for_role,
    normalize_safety_config,
)
from nomorals.family.store import FamilyItem


def _household(root) -> Household:
    h = Household(root)
    h.add_person(actor_id="owner1", actor_role="owner",
                 person_id="owner1", display_name="Owner", role="owner")
    for pid, role in (("adult1", "adult"), ("teen1", "teen"),
                      ("kid1", "child")):
        h.add_person(actor_id="owner1", actor_role="owner",
                     person_id=pid, display_name=pid.title(), role=role)
    return h


def _set(h: Household, **changes):
    return h.set_safety_config(actor_id="owner1", actor_role="owner",
                               **changes)


# ── default: owner-assigned roles, source reported, never silent ────

def test_default_applies_to_owner_assigned_roles_with_source(tmp_path):
    h = _household(tmp_path / "fam")
    cfg = h.get_safety_config(actor_id="owner1", actor_role="owner")
    assert cfg["source"] == SOURCE_DEFAULT
    assert cfg["enabled"] is True
    assert cfg["child_mode"] == "refuse" and cfg["teen_mode"] == "mask"
    reg = family_registry(tmp_path / "fam")
    child = reg.call("family_kid_check", text="casino night",
                     role="child", locale="ng")
    assert child["allowed"] is False and child["mode"] == "refuse"
    assert child["config_source"] == SOURCE_DEFAULT
    teen = reg.call("family_kid_check", text="casino night",
                    role="teen", locale="ng")
    assert teen["allowed"] is True and teen["text"] == "*** night"
    assert teen["mode"] == "mask"


def test_child_role_is_owner_assigned_never_defaulted(tmp_path):
    """The justification for the default: only the owner creates a
    child/teen member; nobody is silently assigned one."""
    h = _household(tmp_path / "fam")
    with pytest.raises(PermissionError):
        h.add_person(actor_id="adult1", actor_role="owner",
                     person_id="kid2", display_name="Kid2", role="child")
    with pytest.raises(PermissionError):
        h.set_role(actor_id="teen1", actor_role="owner",
                   person_id="adult1", role="child")
    # Bootstrap: a household cannot even start as a child.
    fresh = Household(tmp_path / "fresh")
    with pytest.raises(ValueError):
        fresh.add_person(actor_id="x", actor_role="owner", person_id="x",
                         display_name="X", role="child")


# ── owner disables: no imposed filtering remains ────────────────────

def test_owner_disables_child_text_passes_everywhere(tmp_path):
    h = _household(tmp_path / "fam")
    reg = family_registry(tmp_path / "fam")
    # Adult stores flagged shared content (always unchanged).
    reg.call("family_item_put", actor_id="adult1", actor_role="adult",
             person_id="adult1", item_id="flagged", kind="note",
             title="casino night", body="betting talk",
             visibility="shared")
    # Default: child write refused, child read withheld.
    with pytest.raises(ValueError, match="mode=refuse"):
        reg.call("family_item_put", actor_id="kid1", actor_role="child",
                 person_id="kid1", item_id="k1", kind="note",
                 title="casino night", body="fun", visibility="private")
    with pytest.raises(PermissionError, match="mode=refuse"):
        reg.call("family_item_get", actor_id="kid1", actor_role="child",
                 person_id="adult1", item_id="flagged")

    saved = _set(h, enabled=False)
    assert saved["enabled"] is False and saved["source"] == SOURCE_OWNER

    check = reg.call("family_kid_check", text="casino night",
                     role="child", locale="ng")
    assert check["allowed"] is True and check["text"] == "casino night"
    assert check["mode"] == "off" and check["enabled"] is False
    assert check["config_source"] == SOURCE_OWNER
    # Child write now stores unchanged; child read receives it raw.
    stored = reg.call("family_item_put", actor_id="kid1",
                      actor_role="child", person_id="kid1", item_id="k1",
                      kind="note", title="casino night", body="fun",
                      visibility="private")
    assert stored["title"] == "casino night"
    got = reg.call("family_item_get", actor_id="kid1", actor_role="child",
                   person_id="adult1", item_id="flagged")
    assert got["title"] == "casino night"
    board = dept.shared_board(h, "kid1")
    assert any(it["id"] == "flagged" for it in board["items"])
    # Re-enabling restores the owner's modes.
    _set(h, enabled=True)
    assert reg.call("family_kid_check", text="casino night",
                    role="child")["allowed"] is False


# ── per-role modes ───────────────────────────────────────────────────

@pytest.mark.parametrize("mode,allowed,text", [
    ("off", True, "casino night"),
    ("mask", True, "*** night"),
    ("refuse", False, ""),
])
def test_teen_mode_off_mask_refuse(tmp_path, mode, allowed, text):
    h = _household(tmp_path / "fam")
    _set(h, teen_mode=mode)
    reg = family_registry(tmp_path / "fam")
    result = reg.call("family_kid_check", text="casino night",
                      role="teen", locale="ng")
    assert result["allowed"] is allowed and result["text"] == text
    assert result["mode"] == mode
    assert result["config_source"] == SOURCE_OWNER
    # Child mode is untouched by the teen change.
    assert reg.call("family_kid_check", text="casino night",
                    role="child")["mode"] == "refuse"


def test_teen_refuse_and_child_mask_on_write_and_read(tmp_path):
    h = _household(tmp_path / "fam")
    _set(h, teen_mode="refuse", child_mode="mask")
    reg = family_registry(tmp_path / "fam")
    with pytest.raises(ValueError, match="mode=refuse"):
        reg.call("family_item_put", actor_id="teen1", actor_role="teen",
                 person_id="teen1", item_id="t1", kind="note",
                 title="casino night", body="fun", visibility="private")
    stored = reg.call("family_item_put", actor_id="kid1",
                      actor_role="child", person_id="kid1", item_id="k1",
                      kind="note", title="casino night", body="fun",
                      visibility="shared")
    assert stored["title"] == "*** night"
    # flags/kid_safe describe the ORIGINAL text, not the masked copy.
    assert stored["flags"] == ["casino"] and stored["kid_safe"] is False
    # Read side: teen (refuse) is withheld a flagged shared item;
    # child (mask) receives a masked copy; stored item unmutated.
    reg.call("family_item_put", actor_id="adult1", actor_role="adult",
             person_id="adult1", item_id="flagged", kind="note",
             title="casino night", body="betting", visibility="shared")
    with pytest.raises(PermissionError, match="mode=refuse"):
        reg.call("family_item_get", actor_id="teen1", actor_role="teen",
                 person_id="adult1", item_id="flagged")
    kid_view = reg.call("family_item_get", actor_id="kid1",
                        actor_role="child", person_id="adult1",
                        item_id="flagged")
    assert kid_view["title"] == "*** night" and kid_view["body"] == "***"
    # The masked copy must not hand the term back via flags.
    assert kid_view["flags"] == [] and kid_view["kid_safe"] is True
    owner_view = reg.call("family_item_get", actor_id="owner1",
                          actor_role="owner", person_id="adult1",
                          item_id="flagged")
    assert owner_view["title"] == "casino night"


def test_teen_read_masked_by_default_not_raw(tmp_path):
    """Sibling fix: teen writes were masked but teen reads of shared
    flagged content arrived raw. Store read enforcement fixes both."""
    h = _household(tmp_path / "fam")
    reg = family_registry(tmp_path / "fam")
    reg.call("family_item_put", actor_id="adult1", actor_role="adult",
             person_id="adult1", item_id="flagged", kind="note",
             title="casino night", body="betting", visibility="shared")
    teen_view = reg.call("family_item_get", actor_id="teen1",
                         actor_role="teen", person_id="adult1",
                         item_id="flagged")
    assert teen_view["title"] == "*** night"
    listed = reg.call("family_item_list", actor_id="teen1",
                      actor_role="teen", person_id="adult1")
    assert listed[0]["title"] == "*** night"
    board = dept.shared_board(h, "teen1")
    assert board["items"][0]["title"] == "*** night"


# ── owner terms override the locale pack ─────────────────────────────

def test_custom_term_and_removed_term(tmp_path):
    h = _household(tmp_path / "fam")
    reg = family_registry(tmp_path / "fam")
    # "vaping" is in no locale pack: passes by default.
    assert reg.call("family_kid_check", text="vaping now",
                    role="child")["allowed"] is True
    _set(h, add_terms=["Vaping"], remove_terms=["casino", "betting"])
    # Custom term now refuses for child / masks for teen.
    child = reg.call("family_kid_check", text="vaping now", role="child")
    assert child["allowed"] is False and child["flags"] == ["vaping"]
    teen = reg.call("family_kid_check", text="vaping now", role="teen")
    assert teen["text"] == "*** now"
    # Removed pack terms pass unchanged for child.
    removed = reg.call("family_kid_check", text="casino betting night",
                       role="child")
    assert removed["allowed"] is True
    assert removed["text"] == "casino betting night"
    assert removed["flags"] == []
    # Other pack terms still apply.
    assert reg.call("family_kid_check", text="porn video",
                    role="child")["allowed"] is False
    # Adding a removed term back restores it; removing a custom
    # term drops it.
    _set(h, add_terms=["casino"], remove_terms=["vaping"])
    assert reg.call("family_kid_check", text="casino night",
                    role="child")["allowed"] is False
    assert reg.call("family_kid_check", text="vaping now",
                    role="child")["allowed"] is True
    cfg = h.get_safety_config(actor_id="owner1", actor_role="owner")
    assert "casino" in effective_terms("ng", cfg)
    assert "vaping" not in effective_terms("ng", cfg)


def test_extra_and_removed_terms_replace_wholesale(tmp_path):
    h = _household(tmp_path / "fam")
    _set(h, extra_terms=["alpha"], removed_terms=["casino"])
    _set(h, extra_terms=["beta"])
    cfg = h.get_safety_config(actor_id="owner1", actor_role="owner")
    assert cfg["extra_terms"] == ["beta"]
    assert cfg["removed_terms"] == ["casino"]  # partial update keeps it


# ── adult / owner always unchanged ───────────────────────────────────

def test_adult_and_owner_unchanged_always(tmp_path):
    h = _household(tmp_path / "fam")
    _set(h, child_mode="refuse", teen_mode="refuse",
         add_terms=["vaping"])
    reg = family_registry(tmp_path / "fam")
    for role in ("adult", "owner"):
        result = reg.call("family_kid_check", text="casino vaping porn",
                          role=role, locale="ng")
        assert result["allowed"] is True
        assert result["text"] == "casino vaping porn"
        assert result["mode"] == "off"
        assert set(result["flags"]) == {"casino", "vaping", "porn"}
    stored = reg.call("family_item_put", actor_id="adult1",
                      actor_role="adult", person_id="adult1",
                      item_id="a1", kind="note", title="casino vaping",
                      body="porn", visibility="private")
    assert stored["title"] == "casino vaping"
    assert stored["kid_safe"] is False  # reported, not filtered
    # Pure-function path agrees.
    pure = filter_for_role("casino", "owner", "ng",
                           {"child_mode": "refuse", "teen_mode": "refuse"})
    assert pure["allowed"] is True and pure["text"] == "casino"


# ── household isolation ──────────────────────────────────────────────

def test_household_isolation_config_a_never_affects_b(tmp_path):
    a = _household(tmp_path / "a")
    b = _household(tmp_path / "b")
    _set(a, enabled=False, add_terms=["vaping"])
    reg_a = family_registry(tmp_path / "a")
    reg_b = family_registry(tmp_path / "b")
    assert reg_a.call("family_kid_check", text="casino night",
                      role="child")["allowed"] is True
    assert reg_b.call("family_kid_check", text="casino night",
                      role="child")["allowed"] is False
    assert reg_b.call("family_kid_check", text="vaping now",
                      role="child")["allowed"] is True
    assert b.get_safety_config(actor_id="owner1",
                               actor_role="owner")["source"] \
        == SOURCE_DEFAULT
    assert not (tmp_path / "b" / "safety.json").exists()
    assert (tmp_path / "a" / "safety.json").exists()


def test_config_persists_across_instances(tmp_path):
    h = _household(tmp_path / "fam")
    _set(h, enabled=False, child_mode="mask", add_terms=["vaping"])
    reopened = Household(tmp_path / "fam")
    cfg = reopened.get_safety_config(actor_id="owner1",
                                     actor_role="owner")
    assert cfg["enabled"] is False and cfg["child_mode"] == "mask"
    assert cfg["extra_terms"] == ["vaping"]
    assert cfg["source"] == SOURCE_OWNER
    assert cfg["configured_by"] == "owner1"


# ── authority: roster owner only, audited ────────────────────────────

def test_only_roster_owner_can_read_or_change_config(tmp_path):
    h = _household(tmp_path / "fam")
    for actor in ("adult1", "teen1", "kid1"):
        with pytest.raises(PermissionError):
            h.set_safety_config(actor_id=actor, actor_role="owner",
                                enabled=False)
        with pytest.raises(PermissionError):
            h.get_safety_config(actor_id=actor, actor_role="owner")
    # Nothing was changed by the attempts.
    assert h.store.get_safety_config()["enabled"] is True
    _set(h, enabled=False, add_terms=["vaping"])
    entries = h.audit_log(actor_role="owner", actor_id="owner1")
    safety_entries = [e for e in entries
                      if e["action"] == "safety_config"]
    assert len(safety_entries) == 1
    assert "enabled=False" in safety_entries[0]["detail"]
    # Counts/modes only: the owner's term list does not ride the log.
    assert "vaping" not in safety_entries[0]["detail"]


# ── store-level enforcement + corrupt config honesty ─────────────────

def test_store_put_item_enforces_config_directly(tmp_path):
    h = _household(tmp_path / "fam")
    item = FamilyItem(id="t1", owner_id="teen1", kind="note",
                      title="casino night", body="fun")
    stored = h.store.put_item(item, requester_role="teen")
    assert stored.title == "*** night"  # masked at the store itself
    assert stored.flags == ["casino"]
    _set(h, teen_mode="off")
    item2 = FamilyItem(id="t2", owner_id="teen1", kind="note",
                       title="casino night", body="fun")
    assert h.store.put_item(item2, requester_role="teen").title \
        == "casino night"


def test_corrupt_or_invalid_config_never_silently_defaults(tmp_path):
    h = _household(tmp_path / "fam")
    _set(h, enabled=False)
    (tmp_path / "fam" / "safety.json").write_text(
        "{corrupt", encoding="utf-8")
    with pytest.raises(ValueError, match="safety.json.*corrupt"):
        h.store.get_safety_config()
    report = dept.integrity_check(h)
    assert any(i["kind"] == "safety-config-corrupt"
               for i in report["issues"])
    (tmp_path / "fam" / "safety.json").write_text(
        json.dumps({"child_mode": "banish"}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid"):
        h.store.get_safety_config()


def test_invalid_config_values_refuse_cleanly(tmp_path):
    h = _household(tmp_path / "fam")
    with pytest.raises(ValueError, match="child_mode"):
        _set(h, child_mode="banish")
    with pytest.raises(ValueError, match="enabled.*bool"):
        _set(h, enabled="no")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown safety config"):
        normalize_safety_config({"enabeld": False})
    with pytest.raises(ValueError, match="both added and removed"):
        normalize_safety_config(
            {"extra_terms": ["casino"], "removed_terms": ["casino"]})
    # Refusals persist nothing.
    assert not (tmp_path / "fam" / "safety.json").exists()


def test_safety_json_is_reserved_person_id(tmp_path):
    h = _household(tmp_path / "fam")
    with pytest.raises(ValueError, match="collides"):
        h.add_person(actor_id="owner1", actor_role="owner",
                     person_id="safety.json", display_name="S",
                     role="adult")


# ── department surface ───────────────────────────────────────────────

def test_department_safety_surface(tmp_path):
    h = _household(tmp_path / "fam")
    got = dept.run_department_action(
        "safety_config", household=h, actor_id="owner1")
    assert got["safety"]["source"] == SOURCE_DEFAULT
    with pytest.raises(PermissionError):
        dept.run_department_action(
            "set_safety_config", household=h, actor_id="adult1",
            enabled=False)
    changed = dept.run_department_action(
        "set_safety_config", household=h, actor_id="owner1",
        enabled=False)
    assert changed["safety"]["enabled"] is False
    scan = dept.kid_safe_scan_many(["casino night"], role="child",
                                   household=h)
    assert scan["refused"] == 0 and scan["enabled"] is False
    assert scan["config_source"] == SOURCE_OWNER
    assert scan["results"][0]["mode"] == "off"
    health = dept.family_health(h)
    assert health["household"]["safety"]["enabled"] is False
    assert health["household"]["safety"]["config_source"] == SOURCE_OWNER
    with pytest.raises(ValueError, match="unknown safety config"):
        dept.run_department_action(
            "set_safety_config", household=h, actor_id="owner1",
            banish=True)


def test_digest_cache_invalidated_by_config_change(tmp_path):
    h = _household(tmp_path / "fam")
    reg = family_registry(tmp_path / "fam")
    reg.call("family_item_put", actor_id="adult1", actor_role="adult",
             person_id="adult1", item_id="flagged", kind="note",
             title="casino night", body="betting", visibility="shared")
    cache = dept.DigestCache()
    before = dept.member_digests(h, "kid1", cache=cache)
    total_before = sum(d["visible_items"] for d in before["digests"])
    _set(h, enabled=False)
    after = dept.member_digests(h, "kid1", cache=cache)
    total_after = sum(d["visible_items"] for d in after["digests"])
    assert total_after == total_before + 1
