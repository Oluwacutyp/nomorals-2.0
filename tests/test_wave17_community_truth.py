"""Wave17 builder K: community decoration audit.

Pins the truth matrix complete against the live catalog (every
groups & communities command + every game command classified, no
unlabelled decoration), the generated doc identical to the data,
principal/tenant/rights/onboarding sections honest, and synthetic
enforcement for every root fix made inside community/.
"""

import ast
import time
from pathlib import Path

import pytest

from nomorals.community.group_economy import GroupEconomy
from nomorals.community.group_growth import ADMIN_RIGHTS_PRESETS
from nomorals.community.groups import GroupStore, _control_cgroup
from nomorals.community.truth_matrix import (
    BOT_RIGHTS_CHECKLIST,
    DOMAIN_TRUTH,
    ONBOARDING_TRUTH,
    PRINCIPAL_TRUTH,
    ROWS,
    SETTING_TRUTH,
    TENANT_ISOLATION,
    VERDICTS,
    games_allowed,
    onboarding_checklist,
    render_markdown,
    verdict_counts,
)
from nomorals.community.welcome_moderation import (
    BanList,
    CaptchaGate,
    ModerationConfig,
    Moderator,
    WelcomeConfig,
    link_domains,
    moderation_truth_lines,
    render_welcome,
)

ROOT = Path(__file__).resolve().parent.parent


def _catalog_commands():
    """LIST_GROUPS['groups & communities'] + GAME_COMMANDS, parsed
    from control.py without importing the whole runtime."""
    tree = ast.parse(
        (ROOT / "nomorals/social/chat/control.py").read_text(
            encoding="utf-8"))
    group_cmds, game_cmds = [], []
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        target = (node.targets[0] if isinstance(node, ast.Assign)
                  else node.target)
        if not isinstance(target, ast.Name):
            continue
        if target.id == "GAME_COMMANDS":
            game_cmds = [e.value for e in node.value.elts
                         if isinstance(e, ast.Constant)]
        elif target.id == "LIST_GROUPS":
            for elt in node.value.elts:
                title = elt.elts[0].value
                if title == "groups & communities":
                    group_cmds = [e.value for e in elt.elts[1].elts
                                  if isinstance(e, ast.Constant)]
    return group_cmds, game_cmds


# ── matrix completeness / honesty ──────────────────────────────

def test_every_group_and_game_command_classified():
    group_cmds, game_cmds = _catalog_commands()
    assert len(group_cmds) >= 100 and len(game_cmds) >= 50
    rows = {r.command for r in ROWS}
    assert rows == set(group_cmds) | set(game_cmds)
    assert len(ROWS) == len(rows)  # no duplicates


def test_no_unlabelled_decoration():
    for row in ROWS:
        assert row.verdict in VERDICTS, row
        assert row.declared and row.handler and row.enforcement
        assert row.persistence and row.proof_test
        if row.verdict in ("partial", "decoration",
                           "platform-limited"):
            assert row.note or row.seam, row
        if row.verdict == "decoration":
            assert row.seam, row
    for section in (SETTING_TRUTH, PRINCIPAL_TRUTH,
                    TENANT_ISOLATION, ONBOARDING_TRUTH):
        for row in section:
            assert row["verdict"] in VERDICTS, row
            assert row["evidence"], row
            if row["verdict"] in ("partial", "decoration"):
                assert row["seam"], row
    for row in DOMAIN_TRUTH:
        assert row["verdict"] in VERDICTS and row["evidence"]


def test_evidence_paths_exist():
    for row in ROWS:
        for ref in (row.declared, row.handler):
            path = ref.rsplit(":", 1)[0]
            assert (ROOT / path).is_file(), (row.command, ref)
        assert (ROOT / row.proof_test).is_file(), row


def test_doc_is_generated_from_data():
    doc = (ROOT / "docs/COMMUNITY_TRUTH_MATRIX.md").read_text(
        encoding="utf-8")
    assert doc == render_markdown()
    for row in ROWS:
        assert f"| /{row.command} |" in doc


def test_verdict_counts_cover_all_rows():
    counts = verdict_counts()
    assert sum(counts.values()) == len(ROWS)
    assert counts["decoration"] == 0  # commands; settings differ
    dead = [r for r in SETTING_TRUTH
            if r["verdict"] == "decoration"]
    assert dead == []  # wave19: no decoration settings remain


def test_audited_domains_present():
    domains = {r["domain"] for r in DOMAIN_TRUTH}
    assert domains == {
        "rules", "games", "quests", "treasury", "settings",
        "audit", "welcome", "warn", "mute", "ban", "flood",
        "captcha"}


# ── principals / tenant isolation / rights / onboarding ────────

def test_principal_and_tenant_sections_cover_correction():
    principals = " ".join(r["assumption"]
                          for r in PRINCIPAL_TRUTH).lower()
    for needle in ("group admin", "group owner", "operator",
                   "unmoderatable", "designation", "fed",
                   "console"):
        assert needle in principals
    surfaces = " ".join(r["surface"]
                        for r in TENANT_ISOLATION).lower()
    for needle in ("settings", "economy", "bans", "reputation",
                   "directory"):
        assert needle in surfaces


def test_rights_checklist_exact_remedies_and_preset_coverage():
    assert len(BOT_RIGHTS_CHECKLIST) >= 15
    recommended = set(ADMIN_RIGHTS_PRESETS["recommended"])
    for item in BOT_RIGHTS_CHECKLIST:
        assert item["feature"] and item["remedy"]
        assert item["degraded"]
        # Every right a feature needs is requested by the
        # recommended addbot preset (slowmode/log/boosters need
        # none — their remedy says why).
        for right in item["rights"]:
            assert right in recommended, item
    # The wave17 find: /tag's right was in no preset.
    assert "manage_tags" in recommended
    assert "manage_tags" in ADMIN_RIGHTS_PRESETS["full"]


def test_onboarding_checklist_synthetic():
    steps = onboarding_checklist(
        platform="telegram",
        rights={"can_delete_messages": True,
                "can_restrict_members": False},
        claimed=True)
    by_step = {s["step"]: s for s in steps}
    assert by_step["add Devon + promote to admin"]["status"] == "ok"
    mute = [s for s in steps if "mute/unmute" in s["step"]][0]
    assert mute["status"] == "missing"
    assert "Administrators" in mute["remedy"]
    assert "Without it:" in mute["remedy"]
    flood = [s for s in steps if "flood/link" in s["step"]][0]
    assert flood["status"] == "ok" and flood["remedy"] == ""
    assert steps[-1]["status"] == "info"  # disclosures

    unknown = onboarding_checklist(platform="telegram",
                                   rights=None, claimed=False)
    assert unknown[0]["status"] == "missing"
    assert all(s["status"] in ("missing", "unknown", "info")
               for s in unknown)

    wa = onboarding_checklist(platform="whatsapp",
                              designated=False)
    assert wa[0]["status"] == "missing"
    assert "owner" in wa[0]["remedy"]
    wa_ok = onboarding_checklist(platform="whatsapp",
                                 designated=True)
    assert wa_ok[0]["status"] == "ok"


def test_games_allowed_predicate():
    assert games_allowed(None) is True
    assert games_allowed({}) is True
    assert games_allowed({"games_enabled": True}) is True
    assert games_allowed({"games_enabled": False}) is False


# ── synthetic enforcement: moderation organ ────────────────────

def test_bare_domain_links_enforced():
    mod = Moderator(config=ModerationConfig(
        link_allowlist=["example.com"]))
    for text in ("join t.me/spamgroup", "see www.evil.com/x",
                 "go evil.xyz now", "https://evil.com/x",
                 "mirror evil.example/path"):
        actions = mod.check_message("g", "u1", text)
        assert actions and actions[0].rule == "link_allowlist", text
    for text in ("see example.com/docs", "https://sub.example.com",
                 "mail me at ada@example.com", "read notes.txt",
                 "e.g. this one"):
        assert mod.check_message("g", "u2", text) == [], text
    assert link_domains("t.me/x and https://www.a.com/y") == [
        "a.com", "t.me"] or set(
        link_domains("t.me/x and https://www.a.com/y")) == {
            "a.com", "t.me"}


def test_broken_regex_word_filter_still_filters():
    mod = Moderator(config=ModerationConfig(
        word_filters=["/[free money/"]))
    actions = mod.check_message("g", "u", "get [free money here")
    assert actions and actions[0].rule == "word_filter"


def test_moderator_log_is_bounded_ring(monkeypatch):
    monkeypatch.setattr(Moderator, "LOG_RING", 5)
    mod = Moderator(config=ModerationConfig(
        word_filters=["spamword"]))
    for i in range(12):
        mod.check_message("g", f"u{i}", "spamword")
    assert len(mod.log) == 5


def test_moderation_truth_lines_name_off_stages():
    lines = moderation_truth_lines(ModerationConfig())
    joined = "\n".join(lines)
    assert "Links: open" in joined
    assert "Word filters: none" in joined
    lines = moderation_truth_lines(ModerationConfig(
        link_allowlist=["example.com"], word_filters=["x"],
        flood_action="tban", flood_action_seconds=60))
    joined = "\n".join(lines)
    assert "example.com" in joined and "tban for 60s" in joined


def test_welcome_template_brace_safe():
    cfg = WelcomeConfig(
        group_name="Lagos Devs",
        welcome_template="Hi {member}, welcome to {group}! "
                         "{name} {unclosed and {} stay literal")
    out = render_welcome("Ada", cfg)
    assert "Hi Ada, welcome to Lagos Devs!" in out
    assert "{name}" in out


def test_captcha_release_unknown_does_not_admit():
    gate = CaptchaGate()
    assert gate.release("nobody") == {"released": False}
    assert not gate.is_admitted("nobody")
    assert gate.request_join("nobody")["state"] == "pending_captcha"
    assert gate.release("nobody") == {"released": True}
    assert gate.is_admitted("nobody")


def test_ban_dedupe_unban_actually_lifts(tmp_path):
    bans = BanList(tmp_path / "bans.json")
    first = bans.ban("u1", reason="spam", group_id="g1")
    again = bans.ban("u1", reason="spam again", group_id="g1")
    assert again.id == first.id  # no stacked duplicate
    bans.lift(first.id, by="admin")
    assert bans.is_banned("u1", "g1") is None
    # Re-ban after lift is a fresh record; temp expiry extends.
    temp = bans.ban("u1", reason="temp", group_id="g1",
                    expires_at=time.time() + 60)
    extended = bans.ban("u1", reason="longer", group_id="g1",
                        expires_at=time.time() + 3600)
    assert extended.id == temp.id
    assert extended.expires_at > time.time() + 3000
    permanent = bans.ban("u1", reason="perm", group_id="g1")
    assert permanent.expires_at is None
    # A different scope is a different record.
    glob = bans.ban("u1", reason="global", scope="global")
    assert glob.id != permanent.id


# ── synthetic enforcement: themed groups ───────────────────────

def test_private_group_join_list_show_add(tmp_path):
    store = GroupStore(data_dir=tmp_path)
    g = store.create_group("Secret", "topic", created_by="Ada",
                           visibility="private")
    assert store.join_group(g.id, "Bob") is None  # id != invite
    assert "Bob" not in store.get(g.id).members
    assert store.add_member(g.id, "Bob", "Bob") is False
    assert store.add_member(g.id, "Ada", "Bob") is True
    assert "Bob" in store.get(g.id).members
    # Handler hides private rooms from non-members.
    ctx = type("C", (), {"settings": type(
        "S", (), {"community_dir": str(tmp_path)})()})()
    # _control_cgroup roots at community_dir/themed_groups; use
    # the store-level checks above plus a same-root handler call.
    store2 = GroupStore(data_dir=tmp_path / "themed_groups")
    g2 = store2.create_group("Hidden", "t", created_by="Ada",
                             visibility="private")
    listing = _control_cgroup("list", ctx, None, "Stranger", "")
    assert "Hidden" not in listing
    shown = _control_cgroup(f"show {g2.id}", ctx, None,
                            "Stranger", "")
    assert shown == "No such group."
    joined = _control_cgroup(f"join {g2.id}", ctx, None,
                             "Stranger", "")
    assert "private" in joined
    added = _control_cgroup(f"add {g2.id} Stranger", ctx, None,
                            "Ada", "")
    assert "added" in added


def test_join_gate_blocks_posting_until_answer(tmp_path):
    store = GroupStore(data_dir=tmp_path)
    g = store.create_group("Runners", "pace", created_by="Ada")
    assert store.set_join_question(g.id, "Ada", "Your pace?")
    msg = store.join_group(g.id, "Cara")
    assert "Your pace?" in msg
    assert store.post(g.id, "Cara", "hello") is None  # gated
    assert store.answer_join_question(g.id, "Nobody", "fast") \
        is False  # honest, was True
    assert store.answer_join_question(g.id, "Cara", "slow") is True
    assert store.post(g.id, "Cara", "hello") is not None
    # Clearing the gate releases anyone still held.
    store.join_group(g.id, "Dan")
    assert store.post(g.id, "Dan", "hi") is None
    assert store.set_join_question(g.id, "Ada", "")
    assert store.post(g.id, "Dan", "hi") is not None
    # Members who predated the question are never held.
    assert store.set_join_question(g.id, "Ada", "Again?")
    assert store.post(g.id, "Ada", "owner post") is not None


def test_cgroup_language_requires_admin(tmp_path):
    store = GroupStore(data_dir=tmp_path)
    g = store.create_group("Lagos", "devs", created_by="Ada")
    store.join_group(g.id, "Bob")
    assert store.set_language(g.id, "es", actor="Bob") is False
    assert store.set_language(g.id, "es", actor="Stranger") is False
    assert store.get(g.id).language == ""
    assert store.set_language(g.id, "es", actor="Ada") is True
    assert store.get(g.id).language == "es"


def test_treasury_pseudo_member_guards(tmp_path):
    econ = GroupEconomy(data_dir=tmp_path)
    econ.verify_member("g1", "ada")
    econ.award("g1", "ada", 100, "seed")
    assert econ.contribute_treasury("g1", "ada", 40) is True
    assert econ.treasury_balance("g1") == 40
    assert econ.treasury_grant("g1", "", 10) is False
    assert econ.treasury_grant("g1", "bank:ada", 10) is False
    assert econ.contribute_treasury("g1", "", 10) is False
    assert econ.contribute_treasury("g1", "jackpot:", 10) is False
    assert econ.treasury_balance("g1") == 40
    assert econ.treasury_grant("g1", "bob", 15) is True
    assert econ.balance("g1", "bob") == 15


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
