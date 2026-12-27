"""Wave-17 J: community member registry.

Pins the owner-reported bug and its root-cause fix: a member used
to register only when they texted, so /rminactive scanned a
speakers-only roster and reported "nothing".  Now: join/service
events register immediately, roster reconcile enumerates silent
members, coverage/unknown is labelled truthfully (Bot API limits
named, never "no inactive" on incomplete coverage), identity
dedupes across surfaces by strong keys with phone never rendered,
and rminactive is dry-run + confirm-token with exactly-once audit.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nomorals.community.member_registry import (
    BotApiLimitedRosterAdapter,
    CallableRosterAdapter,
    MemberRegistry,
    PlatformRosterAdapter,
    RosterFetch,
    declared_actions,
    normalize_name,
    normalize_phone,
    render_rminactive,
)

NOW = 1_800_000_000.0
DAY = 86400.0
G = "telegram:-100123"


def _reg(tmp_path):
    return MemberRegistry(data_dir=tmp_path)


def _roster(rows, **kw):
    kw.setdefault("source", "the userbot's full member list")
    kw.setdefault("complete", True)
    kw.setdefault("roster_total", len(rows))
    return RosterFetch(available=True, rows=rows, **kw)


# -- registration: join/service/activity, before any text ----------

def test_join_registers_silent_member_before_they_text(tmp_path):
    reg = _reg(tmp_path)
    member = reg.observe_join(G, platform="telegram", user_id="11",
                              name="Quiet Quinn", at=NOW)
    assert member["status"] == "present"
    assert member["joined_at"] == NOW
    assert member["last_group_activity_kind"] == "join"
    assert [m["label"] for m in reg.members(G)] == ["Quiet Quinn"]


def test_service_event_shapes(tmp_path):
    reg = _reg(tmp_path)
    out = reg.observe_service_event(
        G, {"new_chat_members": [
            {"id": 21, "first_name": "Ada", "username": "ada"},
            {"id": 22, "first_name": "Ben"}]},
        platform="telegram", at=NOW)
    assert len(out) == 2
    reg.observe_service_event(
        G, {"left_chat_member": {"id": 22, "first_name": "Ben"}},
        platform="telegram", at=NOW + DAY)
    assert [m["label"] for m in reg.members(G)] == ["Ada"]
    everyone = reg.members(G, include_left=True)
    ben = [m for m in everyone if m["label"] == "Ben"][0]
    assert ben["status"] == "left" and ben["left_at"] == NOW + DAY
    # chat_member transition + unknown type ignored, never guessed
    reg.observe_service_event(
        G, {"chat_member": {"new_chat_member": {
            "status": "kicked", "user": {"id": 21}}}},
        platform="telegram", at=NOW + 2 * DAY)
    assert reg.members(G) == []
    assert reg.observe_service_event(
        G, {"type": "pinned_message"}, platform="telegram") == []


def test_activity_kinds_register_and_touch(tmp_path):
    reg = _reg(tmp_path)
    for kind in ("message", "reaction", "button"):
        m = reg.observe_activity(
            G, platform="telegram", user_id="31", kind=kind,
            name="Rae", at=NOW)
        assert m["last_group_activity_kind"] == kind
        assert m["silent_never_texted"] is False
    assert m["activity_count"] == 3
    assert m["joined_at"] is None
    assert "unknown" in m["joined_unknown_reason"]
    assert m["account_last_seen_at"] is None  # never 0/epoch
    assert "does not expose" in \
        m["account_last_seen_unknown_reason"]


# -- roster reconcile: silent members, join/leave, truncation ------

def test_reconcile_registers_silent_never_texted(tmp_path):
    reg = _reg(tmp_path)
    rows = [
        {"id": "1", "name": "Owner", "role": "creator"},
        {"id": "2", "name": "Silent Sue",
         "joined_ts": NOW - 100 * DAY},
        {"id": "3", "name": "Speaker Sam",
         "was_online": NOW - DAY},
    ]
    out = reg.reconcile_roster(G, _roster(rows),
                               platform="telegram", at=NOW)
    assert out["ok"] and out["added"] == 3
    sue = reg.find_member(G, platform="telegram", user_id="2")
    assert sue["silent_never_texted"] is True
    assert sue["registered_via"] == "reconcile"
    cov = reg.coverage(G)
    assert cov["known"] == 3 and cov["roster_total"] == 3
    assert cov["complete"] is True and cov["unknown_count"] == 0


def test_reconcile_join_leave_and_truncated_never_infers_leave(
        tmp_path):
    reg = _reg(tmp_path)
    reg.reconcile_roster(G, _roster([
        {"id": "1", "name": "Ada"}, {"id": "2", "name": "Ben"}]),
        platform="telegram", at=NOW)
    out = reg.reconcile_roster(G, _roster([
        {"id": "1", "name": "Ada"}, {"id": "3", "name": "Cid"}]),
        platform="telegram", at=NOW + DAY)
    assert out["left_inferred"] == 1 and out["added"] == 1
    assert [m["label"] for m in reg.members(G)] == ["Ada", "Cid"]
    # Truncated list: absence proves nothing.
    out = reg.reconcile_roster(
        G, _roster([{"id": "1", "name": "Ada"}], complete=False,
                   truncated=True, roster_total=None,
                   limitation="member list truncated"),
        platform="telegram", at=NOW + 2 * DAY)
    assert out["left_inferred"] == 0
    assert [m["label"] for m in reg.members(G)] == ["Ada", "Cid"]
    cov = reg.coverage(G)
    assert cov["complete"] is False
    assert cov["unknown_count"] is None  # unknown, never 0
    assert "unknown" in cov["unknown_label"]


def test_unavailable_roster_changes_nobody_and_labels_coverage(
        tmp_path):
    reg = _reg(tmp_path)
    reg.observe_activity(G, platform="telegram-bot", user_id="7",
                         name="Speaker", at=NOW)
    out = reg.reconcile_with_adapter(
        G, BotApiLimitedRosterAdapter(), at=NOW)
    assert out["ok"] is False and out["available"] is False
    assert "no member list" in out["limitation"]
    assert [m["label"] for m in reg.members(G)] == ["Speaker"]
    cov = reg.coverage(G)
    assert cov["complete"] is False
    assert cov["roster_total"] is None
    assert cov["unknown_count"] is None


def test_platform_adapter_mtproto_and_whatsapp_shapes(tmp_path):
    class MTProto:
        def admin_members_full(self, chat):
            return {"ok": True, "truncated": False, "members": [
                {"id": "5", "name": "Silent Sue", "deleted": False,
                 "status_kind": "last_month",
                 "was_online": NOW - 40 * DAY},
                {"id": "6", "name": "Deleted Account",
                 "deleted": True}]}
        def admin_administrators(self, chat):
            return {"ok": True, "administrators": [
                {"id": "5", "status": "administrator"}]}
        def admin_member_count(self, chat):
            return {"ok": True, "count": 2}

    reg = _reg(tmp_path)
    out = reg.reconcile_with_adapter(
        G, PlatformRosterAdapter(MTProto(), chat=object()),
        platform="telegram", at=NOW)
    assert out["ok"] and out["added"] == 2
    sue = reg.find_member(G, platform="telegram", user_id="5")
    assert sue["role"] == "admin"
    assert sue["account_last_seen_at"] == NOW - 40 * DAY

    class WhatsApp:
        def group_participants(self, chat):
            return [{"jid": "15550102030@s.whatsapp.net",
                     "name": "Wanda", "role": "superadmin"},
                    {"jid": "998877@lid", "name": "Lid Lou",
                     "role": ""}]

    out = reg.reconcile_with_adapter(
        "whatsapp:123@g.us",
        PlatformRosterAdapter(WhatsApp(), chat=object()),
        platform="whatsapp", at=NOW)
    assert out["ok"] and out["added"] == 2
    wanda = [m for m in reg.members("whatsapp:123@g.us")
             if m["label"] == "Wanda"][0]
    assert wanda["role"] == "owner"
    assert "15550102030" not in render_rminactive(
        reg.rminactive("whatsapp:123@g.us", 25, at=NOW))


def test_backfill_existing_group_ledger_plus_roster(tmp_path):
    reg = _reg(tmp_path)
    ledger = {"9": {"name": "Old Speaker", "username": "old",
                    "last_seen": NOW - 200 * DAY,
                    "joined_ts": NOW - 300 * DAY,
                    "message_count": 42}}
    adapter = CallableRosterAdapter(lambda g: _roster([
        {"id": "9", "name": "Old Speaker"},
        {"id": "10", "name": "Silent Sue",
         "joined_ts": NOW - 100 * DAY}]))
    out = reg.backfill_group(G, adapter=adapter, ledger=ledger,
                             platform="telegram", at=NOW)
    assert out["sources"] == ["ledger", "roster"]
    assert out["coverage"]["complete"] is True
    old = reg.find_member(G, platform="telegram", user_id="9")
    assert old["last_group_activity_at"] == NOW - 200 * DAY
    assert old["activity_count"] >= 42
    res = reg.rminactive(G, 25, at=NOW)
    assert {c["label"] for c in res["candidates"]} == \
        {"Old Speaker", "Silent Sue"}


# -- canonical identity dedupe ---------------------------------------

def test_dedupe_across_surfaces_by_phone_name_variants(tmp_path):
    reg = _reg(tmp_path)
    reg.observe_activity(G, platform="telegram", user_id="100",
                         name="Stephanie 🌸", phone="+1 555 010 2030",
                         at=NOW)
    reg.observe_join("whatsapp:1@g.us", platform="whatsapp",
                     user_id="15550102030@s.whatsapp.net",
                     name="stephanie", at=NOW)
    tg = reg.find_member(G, platform="telegram", user_id="100")
    wa = reg.find_member("whatsapp:1@g.us", platform="whatsapp",
                         user_id="15550102030@s.whatsapp.net")
    assert tg["canonical_id"] == wa["canonical_id"]
    assert "Stephanie 🌸" in tg["aliases"]
    assert "stephanie" in wa["aliases"]
    # Phone never rendered, never stored in clear in labels.
    assert "5550102030" not in tg["label"]
    assert normalize_phone("+1 (555) 010-2030") == "15550102030"
    assert normalize_name("Stephanie 🌸") == \
        normalize_name("stephanie")


def test_name_alone_never_auto_merges_but_is_a_candidate(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member(G, platform="telegram", user_id="1",
                        name="Alex 🌸", at=NOW)
    reg.register_member(G, platform="telegram", user_id="2",
                        name="alex", at=NOW)
    assert len(reg.members(G)) == 2
    candidates = reg.merge_candidates(G)
    assert len(candidates) == 1
    out = reg.merge_identities(candidates[0]["a"],
                               candidates[0]["b"],
                               reason="owner confirmed")
    assert out["ok"] and len(reg.members(G)) == 1


def test_numeric_platform_id_is_not_a_phone_key(tmp_path):
    reg = _reg(tmp_path)
    reg.register_member(G, platform="telegram", user_id="1555010203",
                        name="Telegram User", at=NOW)
    reg.register_member(G, platform="whatsapp",
                        user_id="1555010203@s.whatsapp.net",
                        name="WhatsApp User", at=NOW)
    assert len(reg.members(G)) == 2  # no false phone merge


# -- rminactive classification truth ---------------------------------

def _seed_cleanup_group(reg):
    rows = [
        {"id": "1", "name": "Owner", "role": "creator",
         "joined_ts": NOW - 500 * DAY},
        {"id": "2", "name": "Admin Ann", "role": "administrator",
         "joined_ts": NOW - 500 * DAY},
        {"id": "3", "name": "Silent Sue",
         "joined_ts": NOW - 100 * DAY},
        {"id": "4", "name": "Quiet Bot", "is_bot": True,
         "joined_ts": NOW - 500 * DAY},
        {"id": "5", "name": "Deleted Account", "deleted": True},
        {"id": "6", "name": "Active Al",
         "was_online": NOW - DAY},
        {"id": "7", "name": "New Ned"},  # backfilled today: unknown
        {"id": "8", "name": "Recent Rosa",
         "status_kind": "recently"},
        {"id": "9", "name": "Gone Gail",
         "was_online": NOW - 90 * DAY},
    ]
    reg.reconcile_roster(G, _roster(rows), platform="telegram",
                         at=NOW)


def test_rminactive_dry_run_classification_and_coverage(tmp_path):
    reg = _reg(tmp_path)
    _seed_cleanup_group(reg)
    res = reg.rminactive(G, 25, at=NOW)
    assert res["dry_run"] is True
    assert res["verdict"] == "candidates_found"
    assert res["scanned_known"] == 9 and res["roster_total"] == 9
    assert res["unknown_count"] == 0
    cand = {c["label"]: c for c in res["candidates"]}
    assert set(cand) == {"Silent Sue", "Gone Gail"}
    assert cand["Silent Sue"]["silent_never_texted"] is True
    assert cand["Silent Sue"]["days_inactive"] == 100
    assert "joined" in cand["Silent Sue"]["basis"]
    assert "last-seen" in cand["Gone Gail"]["basis"]
    assert [c["label"] for c in res["deleted"]] == \
        ["Deleted Account"]
    assert {c["label"] for c in res["exempt"]} == \
        {"Owner", "Admin Ann", "Quiet Bot"}
    unknown = {c["label"]: c for c in res["unknown"]}
    assert set(unknown) == {"New Ned"}
    assert unknown["New Ned"]["days_inactive"] is None
    assert "cannot be judged" in unknown["New Ned"]["reason"]
    assert res["active_count"] == 2  # Active Al + Recent Rosa
    assert res["confirm_token"]
    actions = declared_actions(res)
    assert actions[0][0][1] == \
        f"rminactive confirm {res['confirm_token']}"
    assert actions[0][1][1].startswith("rminactive cancel ")
    text = render_rminactive(res)
    assert "scanned 9 known" in text and "Silent Sue" in text
    assert "dry run" in text
    # Dry run removed nobody.
    assert len(reg.members(G)) == 9


def test_rminactive_incomplete_coverage_verdict_is_unknown(
        tmp_path):
    """The exact owner bug: speakers-only roster, /rminactive 25
    found nothing and said so.  Now it says unknown."""
    reg = _reg(tmp_path)
    reg.observe_activity(G, platform="telegram-bot", user_id="7",
                         name="Only Speaker", at=NOW)
    reg.reconcile_with_adapter(G, BotApiLimitedRosterAdapter(),
                               at=NOW)
    res = reg.rminactive(G, 25, at=NOW)
    assert res["candidates"] == []
    assert res["verdict"] == "unknown"
    assert res["unknown_count"] is None
    text = render_rminactive(res)
    assert "unknown" in text
    assert "no inactive" not in text.lower()
    assert "nothing to remove" not in text.lower()
    assert declared_actions(res) == []


def test_rminactive_none_inactive_only_on_complete_coverage(
        tmp_path):
    reg = _reg(tmp_path)
    reg.reconcile_roster(G, _roster([
        {"id": "1", "name": "Active Al",
         "was_online": NOW - DAY}]),
        platform="telegram", at=NOW)
    res = reg.rminactive(G, 25, at=NOW)
    assert res["verdict"] == "none_inactive"


def test_silent_member_becomes_candidate_after_observed_window(
        tmp_path):
    reg = _reg(tmp_path)
    reg.reconcile_roster(G, _roster([{"id": "7", "name": "New Ned"}]),
                         platform="telegram", at=NOW)
    assert reg.rminactive(G, 25, at=NOW)["verdict"] == "unknown"
    later = reg.rminactive(G, 25, at=NOW + 26 * DAY)
    assert [c["label"] for c in later["candidates"]] == ["New Ned"]
    assert "no group activity since" in \
        later["candidates"][0]["basis"]


def test_exempt_unless_explicit(tmp_path):
    reg = _reg(tmp_path)
    _seed_cleanup_group(reg)
    res = reg.rminactive(G, 25, at=NOW, include_admins=True,
                         include_bots=True, include_deleted=True)
    labels = {c["label"] for c in res["candidates"]}
    assert {"Admin Ann", "Quiet Bot", "Deleted Account"} <= labels
    assert "Owner" not in labels
    res = reg.rminactive(G, 25, at=NOW, include_owner=True,
                         self_ids={"3"})
    labels = {c["label"] for c in res["candidates"]}
    assert "Owner" in labels and "Silent Sue" not in labels


# -- confirm execution: exactly once, revalidated, audited -----------

def test_confirm_executes_once_and_audits(tmp_path):
    reg = _reg(tmp_path)
    _seed_cleanup_group(reg)
    res = reg.rminactive(G, 25, at=NOW)
    calls = []

    def remover(group_key, member):
        calls.append(member["label"])
        return {"ok": True}

    out = reg.rminactive(G, 25, confirm_token=res["confirm_token"],
                         remover=remover, actor="admin-1", at=NOW)
    assert out["ok"] and len(out["removed"]) == 2
    assert sorted(calls) == ["Gone Gail", "Silent Sue"]
    assert reg.find_member(G, platform="telegram",
                           user_id="3")["status"] == "kicked"
    # Re-confirm: replay, remover never called again.
    out2 = reg.rminactive(G, 25, confirm_token=res["confirm_token"],
                          remover=remover, at=NOW)
    assert out2["already_executed"] is True
    assert len(out2["removed"]) == 2
    assert len(calls) == 2
    audit = reg.removal_audit(G)
    assert len(audit) == 2
    assert {a["outcome"] for a in audit} == {"removed"}
    assert {a["actor"] for a in audit} == {"admin-1"}


def test_confirm_revalidates_and_failures_are_audited(tmp_path):
    reg = _reg(tmp_path)
    _seed_cleanup_group(reg)
    res = reg.rminactive(G, 25, at=NOW)
    # Sue speaks after the scan: no longer a candidate at act time.
    reg.observe_activity(G, platform="telegram", user_id="3",
                         name="Silent Sue", at=NOW + 60)
    calls = []

    def remover(group_key, member):
        calls.append(member["label"])
        return {"ok": False, "error": "platform refused"}

    out = reg.rminactive(G, 25, confirm_token=res["confirm_token"],
                         remover=remover, at=NOW + 120)
    assert calls == ["Gone Gail"]
    assert [s["label"] for s in out["skipped"]] == ["Silent Sue"]
    assert [f["label"] for f in out["failed"]] == ["Gone Gail"]
    assert reg.find_member(G, platform="telegram",
                           user_id="9")["status"] == "present"
    assert {a["outcome"] for a in reg.removal_audit(G)} == \
        {"skipped", "failed"}


def test_bad_expired_and_cancelled_tokens_remove_nobody(tmp_path):
    reg = _reg(tmp_path)
    _seed_cleanup_group(reg)
    calls = []
    remover = lambda g, m: calls.append(m) or True  # noqa: E731
    out = reg.rminactive(G, 25, confirm_token="nope",
                         remover=remover, at=NOW)
    assert out["ok"] is False and calls == []
    res = reg.rminactive(G, 25, at=NOW)
    out = reg.rminactive(G, 25, confirm_token=res["confirm_token"],
                         remover=remover, at=NOW + 100000)
    assert out["ok"] is False and "expired" in out["error"]
    res = reg.rminactive(G, 25, at=NOW)
    assert reg.cancel_plan(G, res["confirm_token"])["ok"]
    out = reg.rminactive(G, 25, confirm_token=res["confirm_token"],
                         remover=remover, at=NOW)
    assert out["ok"] is False and calls == []
    assert len(reg.members(G)) == 9


def test_store_is_durable_across_instances(tmp_path):
    reg = _reg(tmp_path)
    _seed_cleanup_group(reg)
    res = reg.rminactive(G, 25, at=NOW)
    reg.close()
    reg2 = MemberRegistry(data_dir=tmp_path)
    assert len(reg2.members(G)) == 9
    assert reg2.coverage(G)["complete"] is True
    calls = []
    out = reg2.rminactive(
        G, 25, confirm_token=res["confirm_token"],
        remover=lambda g, m: calls.append(m["label"]) or True,
        at=NOW)
    assert len(out["removed"]) == 2 and len(calls) == 2
    assert reg2.doctor()["removal_audit"] == {"removed": 2}
    assert reg2.needs_reconcile(G, 3600, at=NOW) is False
    assert reg2.needs_reconcile(G, 3600, at=NOW + 7200) is True
    assert reg2.needs_reconcile("telegram:-new", 3600, at=NOW)


def test_default_path_uses_nm_home_data(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    reg = MemberRegistry()
    assert reg.path == tmp_path / "data" / \
        "member-registry.sqlite3"
    reg.close()


def test_display_name_is_per_group_tenant_isolated(tmp_path):
    """Public-first multi-tenant: the same canonical person may
    carry different names in different groups; one tenant's name
    never renders in another tenant's group."""
    reg = _reg(tmp_path)
    reg.observe_activity(G, platform="telegram", user_id="50",
                         name="Name In Group A",
                         phone="+1 555 010 9999", at=NOW)
    reg.observe_join("whatsapp:2@g.us", platform="whatsapp",
                     user_id="15550109999@s.whatsapp.net",
                     name="Name In Group B", at=NOW)
    a = reg.members(G)[0]
    b = reg.members("whatsapp:2@g.us")[0]
    assert a["canonical_id"] == b["canonical_id"]
    assert a["label"] == "Name In Group A"
    assert b["label"] == "Name In Group B"
