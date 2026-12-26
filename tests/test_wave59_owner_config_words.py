"""Wave 59 builder B: chat words for owner configuration.

Family-safety config + accounts config, natural language and command
surface, every surface (existing owner-only primaries — no new
catalog kinds, counts do not move), buttons + numbered fallback, no
silent no-reply, tenant isolation, honest owner-config refusals.
Fake legs only.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.accounts.creator import AccountOwnerOptions, resolve_account_owner_options
from nomorals.accounts.vault import CredentialVault
from nomorals.family.registry import family_registry
from nomorals.social.chat import control, parity
from nomorals.social.chat.owner_config_command import (
    OWNER_CONFIG_KINDS,
    OwnerConfigContext,
    handle_owner_config_command,
    parse_owner_config_text,
    parse_provision_tail,
    parse_trial_assist_tail,
)
from nomorals.social.chat.tgbot_buttons import check_callback_data
from nomorals.storage.db import Database

_KV_DDL = (
    "CREATE TABLE IF NOT EXISTS kv_store ("
    "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
    "kind TEXT NOT NULL DEFAULT 'json', updated_at REAL NOT NULL, "
    "expires_at REAL)")


def _db() -> Database:
    db = Database(":memory:")
    db.execute(_KV_DDL)
    return db


def _household(tmp_path, name="fam"):
    reg = family_registry(Path(tmp_path) / name)
    reg.call("family_person_add", actor_id="owner",
             actor_role="owner", person_id="owner",
             display_name="Owner", role="owner", locale="ng")
    reg.call("family_person_add", actor_id="owner",
             actor_role="owner", person_id="kid",
             display_name="Kid", role="child", locale="ng")
    return reg.household


def _fam_ctx(hh, **kw):
    base = dict(is_owner=True, household=hh, actor_id="owner")
    base.update(kw)
    return OwnerConfigContext(**base)


def _acct_ctx(db, **kw):
    base = dict(is_owner=True, db=db, environ={})
    base.update(kw)
    return OwnerConfigContext(**base)


# ---------------------------------------------------------- parity

def test_no_new_primaries_owner_only_everywhere():
    assert OWNER_CONFIG_KINDS == ("family", "account")
    for kind in ("family", "account", "trial", "provision"):
        assert kind in control.CONTROL_COMMANDS
        assert kind not in control.PUBLIC_COMMANDS
        assert control.command_scope(kind) == "personal"
        assert control.caller_may_run(kind, is_owner=True)
        assert not control.caller_may_run(kind, is_owner=False)
        assert control.private_reply_required(kind)
        assert control.COMMAND_DETAILS[kind]["usage"].strip()
        assert control.LIST_ONELINERS[kind].strip()
    assert "safety" in control.COMMAND_DETAILS["family"]["usage"]
    assert "config" in control.COMMAND_DETAILS["account"]["usage"]
    assert "force-new" in control.COMMAND_DETAILS["trial"]["usage"]
    assert "force-new" in \
        control.COMMAND_DETAILS["provision"]["usage"]
    # long assist tails parse (arity widened, no usage-error silence)
    parsed = control.parse_control(
        "/trial assist github force-new persona "
        "name-shape=disposable --yes")
    assert parsed is not None and parsed.kind == "trial"
    parsed = control.parse_control("/family safety teen mask")
    assert parsed is not None and parsed.kind == "family"
    parsed = control.parse_control("/account config cap unlimited")
    assert parsed is not None and parsed.kind == "account"


def test_parity_matrix_cells_no_missing():
    matrix = parity.build_matrix(
        handler_kinds=set(control.CONTROL_COMMANDS))
    for kind in ("family", "account", "trial", "provision"):
        cells = {s: matrix.cell(kind, s) for s in matrix.surfaces}
        assert all(c.verdict is not parity.Verdict.MISSING
                   for c in cells.values()), kind
        assert cells["telegram-personal"].verdict is \
            parity.Verdict.WORKS
        assert cells["whatsapp-self"].verdict is parity.Verdict.WORKS
        assert cells["web"].verdict is parity.Verdict.WORKS
        assert cells["cli"].verdict is parity.Verdict.WORKS
        for cell in cells.values():
            if cell.verdict is not parity.Verdict.WORKS:
                assert cell.remedy.strip(), cell


# ---------------------------------------------------------- family

def test_family_safety_show_default_source_buttons_numbered(tmp_path):
    hh = _household(tmp_path)
    res = handle_owner_config_command("family", "safety", _fam_ctx(hh))
    assert res.ok and res.reply.strip()
    assert "filtering: ON" in res.reply
    assert "child: refuse" in res.reply and "teen: mask" in res.reply
    assert "source: default:owner-assigned-role" in res.reply
    assert res.buttons
    for i, (label, cb) in enumerate(res.buttons, 1):
        check_callback_data(cb)
        assert f"{i}. /{cb} — {label}" in res.reply


def test_family_safety_off_on_per_role_terms(tmp_path):
    hh = _household(tmp_path)
    ctx = _fam_ctx(hh)
    res = handle_owner_config_command("family", "safety off", ctx)
    assert res.ok and "filtering: OFF" in res.reply
    assert "source: owner-configured" in res.reply
    # off means off at the organ: child check passes flagged text
    reg = family_registry(Path(tmp_path) / "fam")
    out = reg.call("family_kid_check", text="casino night",
                   role="child", locale="ng")
    assert out["allowed"] and out["text"] == "casino night"
    res = handle_owner_config_command(
        "family", "safety on", ctx)
    assert "filtering: ON" in res.reply
    res = handle_owner_config_command(
        "family", "safety child mask", ctx)
    assert "child: mask" in res.reply
    res = handle_owner_config_command(
        "family", "safety teen off", ctx)
    assert "teen: off" in res.reply
    res = handle_owner_config_command(
        "family", "safety add-term vaping", ctx)
    assert "vaping" in res.data["config"]["extra_terms"]
    res = handle_owner_config_command(
        "family", "safety remove-term casino", ctx)
    assert "casino" in res.data["config"]["removed_terms"]
    # removed term now passes for a child (mask mode, unmasked)
    out = reg.call("family_kid_check", text="casino night",
                   role="child", locale="ng")
    assert out["text"] == "casino night"
    # extra/removed replace wholesale; clear; reset
    res = handle_owner_config_command(
        "family", "safety extra alpha,beta", ctx)
    assert res.data["config"]["extra_terms"] == ["alpha", "beta"]
    res = handle_owner_config_command(
        "family", "safety clear-terms", ctx)
    assert res.data["config"]["extra_terms"] == []
    assert res.data["config"]["removed_terms"] == []
    res = handle_owner_config_command("family", "safety reset", ctx)
    cfg = res.data["config"]
    assert (cfg["enabled"], cfg["child_mode"], cfg["teen_mode"]) == \
        (True, "refuse", "mask")
    # key=value combined form
    res = handle_owner_config_command(
        "family", "safety child=off teen=refuse enabled=on", ctx)
    assert res.ok and res.data["config"]["child_mode"] == "off"


def test_family_safety_refusals_honest_nothing_persisted(tmp_path):
    hh = _household(tmp_path)
    ctx = _fam_ctx(hh)
    before = handle_owner_config_command(
        "family", "safety", ctx).data["config"]
    for tail in ("safety child bogus", "safety frobnicate",
                 "safety add-term"):
        res = handle_owner_config_command("family", tail, ctx)
        assert not res.ok and res.reply.strip(), tail
        assert "Nothing changed" in res.reply
    after = handle_owner_config_command(
        "family", "safety", ctx).data["config"]
    assert after == before
    # non-owner + non-roster actor: denied, labelled, no change
    res = handle_owner_config_command(
        "family", "safety off", _fam_ctx(hh, is_owner=False))
    assert not res.ok and "just for the owner" in res.reply
    res = handle_owner_config_command(
        "family", "safety off", _fam_ctx(hh, actor_id="kid"))
    assert not res.ok and "owner-config" in res.reply
    # other family verbs are not claimed
    assert handle_owner_config_command(
        "family", "list", ctx) is None
    # no household yet: honest setup card, never silence
    res = handle_owner_config_command(
        "family", "safety",
        OwnerConfigContext(is_owner=True, household=None))
    assert not res.ok and "/family add owner" in res.reply


def test_family_safety_tenant_isolation(tmp_path):
    a = _household(tmp_path, "a")
    b = _household(tmp_path, "b")
    handle_owner_config_command("family", "safety off", _fam_ctx(a))
    res_b = handle_owner_config_command(
        "family", "safety", _fam_ctx(b))
    assert "filtering: ON" in res_b.reply
    assert "default:owner-assigned-role" in res_b.reply


# ---------------------------------------------------------- accounts

def test_account_config_show_default_unlimited_source():
    res = handle_owner_config_command(
        "account", "config", _acct_ctx(_db()))
    assert res.ok
    assert "max accounts per service: unlimited" in res.reply
    assert "auto-confirm personas: off" in res.reply
    assert "force new account: off" in res.reply
    assert "persona name shape: realistic (default)" in res.reply
    assert "source: default" in res.reply
    assert res.buttons
    for i, (label, cb) in enumerate(res.buttons, 1):
        check_callback_data(cb)
        assert f"{i}. /{cb} — {label}" in res.reply


def test_account_config_set_all_fields_persisted():
    db = _db()
    ctx = _acct_ctx(db)
    res = handle_owner_config_command(
        "account",
        "config cap 3 auto-confirm on force-new on "
        "name-shape disposable", ctx)
    assert res.ok, res.reply
    opts = resolve_account_owner_options(db, environ={})
    assert opts.max_accounts_per_service == 3
    assert opts.auto_confirm_personas is True
    assert opts.force_new_account is True
    assert opts.persona_name_shape == "disposable"
    assert "source: owner-configured" in res.reply
    # cap back to unlimited, key=value forms, short verb form
    res = handle_owner_config_command(
        "account", "cap unlimited", ctx)
    assert res.ok
    assert resolve_account_owner_options(
        db, environ={}).max_accounts_per_service is None
    res = handle_owner_config_command(
        "account", "config auto_confirm=off name_shape=default", ctx)
    assert res.ok, res.reply
    opts = resolve_account_owner_options(db, environ={})
    assert opts.auto_confirm_personas is False
    assert opts.persona_name_shape is None
    # other fields survive partial updates
    assert opts.force_new_account is True


def test_account_config_refusals_and_isolation():
    db, other = _db(), _db()
    ctx = _acct_ctx(db)
    for tail in ("config cap banana", "config cap -1",
                 "config auto-confirm maybe",
                 "config name-shape fancy", "config frobnicate on"):
        res = handle_owner_config_command("account", tail, ctx)
        assert not res.ok and "Nothing changed" in res.reply, tail
    assert resolve_account_owner_options(
        db, environ={}) == AccountOwnerOptions()
    res = handle_owner_config_command(
        "account", "config cap 1", _acct_ctx(db, is_owner=False))
    assert not res.ok and "just for the owner" in res.reply
    handle_owner_config_command("account", "config cap 1", ctx)
    assert resolve_account_owner_options(
        other, environ={}).max_accounts_per_service is None
    # no db: honest refusal, not a silent pretend-save
    res = handle_owner_config_command(
        "account", "config cap 2",
        OwnerConfigContext(is_owner=True, db=None, environ={}))
    assert not res.ok and "nothing was changed" in res.reply
    # env source labelled when nothing saved
    res = handle_owner_config_command(
        "account", "config",
        _acct_ctx(_db(), environ={"NM_ACCOUNTS_MAX_PER_SERVICE": "4"}))
    assert "max accounts per service: 4" in res.reply
    assert "source: environment" in res.reply
    # other account verbs not claimed
    assert handle_owner_config_command(
        "account", "status", ctx) is None


def test_standing_defaults_reach_trial_and_provision(tmp_path):
    db = _db()
    handle_owner_config_command(
        "account",
        "config auto-confirm on force-new on name-shape disposable",
        _acct_ctx(db))
    # trial flow resolves the saved standing choices
    from nomorals.agents.trial.flow import TrialFlow
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home=str(tmp_path)), db=db)
    flow = TrialFlow(ctx)
    assert flow.owner_options.force_new_account is True
    assert flow.owner_options.persona_name_shape == "disposable"
    launched = {}
    flow._launch_assist = lambda platform, **kw: launched.update(
        platform=platform, **kw) or "launched"
    flow._existing_accounts = lambda p: ("found", [("personal", "x")])
    out = flow.assist("github")
    assert out == "launched"
    # force-new standing default: fresh persona, not owner identity,
    # disposable-labelled shape, no confirmation ask (auto-confirm)
    assert launched["identity"]["disposable"] == "true"
    from nomorals.accounts.identity_bank import DISPOSABLE_SURNAMES
    assert launched["identity"]["name"].split()[-1] in \
        DISPOSABLE_SURNAMES
    # provision driver resolves the same standing choices
    from nomorals.accounts.provisioning import ProvisionDriver
    vault = CredentialVault(db, master_passphrase="test-pass")
    driver = ProvisionDriver(vault, open_tab=lambda svc: None,
                             environ={})
    assert driver.owner_options.force_new_account is True
    assert driver.owner_options.persona_name_shape == "disposable"


# ------------------------------------------------- natural language

@pytest.mark.parametrize("text,expected", [
    ("turn off kid-safe filtering", ("family", "safety off")),
    ("turn family safety on", ("family", "safety on")),
    ("disable content filtering for the kids",
     ("family", "safety off")),
    ("mask teens", ("family", "safety teen mask")),
    ("children should be masked", ("family", "safety child mask")),
    ("set teen safety to refuse", ("family", "safety teen refuse")),
    ("add vaping to the safety terms",
     ("family", "safety add-term vaping")),
    ("remove casino from the blocked terms",
     ("family", "safety remove-term casino")),
    ("show family safety config", ("family", "safety show")),
    ("cap accounts at 2 per service", ("account", "config cap 2")),
    ("limit accounts to 3", ("account", "config cap 3")),
    ("allow unlimited accounts per service",
     ("account", "config cap unlimited")),
    ("auto-confirm personas from now on",
     ("account", "config auto-confirm on")),
    ("stop auto-confirming personas",
     ("account", "config auto-confirm off")),
    ("always create a new account",
     ("account", "config force-new on")),
    ("use disposable persona names",
     ("account", "config name-shape disposable")),
    ("persona names should be realistic",
     ("account", "config name-shape realistic")),
    ("show account config", ("account", "config show")),
    ("Devon, please turn off kid-safe filtering",
     ("family", "safety off")),
])
def test_natural_language_words(text, expected):
    assert parse_owner_config_text(text) == expected


@pytest.mark.parametrize("text", [
    "the kids are at school",
    "my account is locked",
    "what time is dinner",
    "mask up, we're going out",
    "/family safety off",
    "",
])
def test_natural_language_never_eats_chat(text):
    assert parse_owner_config_text(text) is None


def test_per_call_option_words():
    opts = parse_trial_assist_tail(
        ["github", "force-new", "name-shape=disposable", "--yes"])
    assert opts["platform"] == "github"
    assert opts["force_new_account"] is True
    assert opts["name_shape"] == "disposable"
    assert opts["auto_yes"] is True and not opts["error"]
    opts = parse_trial_assist_tail(["my", "service", "persona"])
    assert opts["platform"] == "my service"
    assert opts["use_persona"] is True
    assert opts["force_new_account"] is None  # standing default
    assert parse_trial_assist_tail(["x", "--bogus"])["error"]
    assert parse_trial_assist_tail(
        ["x", "name-shape=fancy"])["error"]
    prov = parse_provision_tail(["hf", "force-new"])
    assert prov == {"rest": ["hf"], "force_new_account": True,
                    "error": ""}
    prov = parse_provision_tail(["hf"])
    assert prov["force_new_account"] is None
    assert parse_provision_tail(["hf", "--bogus"])["error"]


# ------------------------------------------- runtime + CLI wiring

def _reach_host(tmp_path, db=None):
    from nomorals.agents.partner.runtime_reach import RuntimeReachMixin
    host = RuntimeReachMixin()
    host.context = SimpleNamespace(
        settings=SimpleNamespace(home_path=Path(tmp_path)), db=db)
    return host


def test_runtime_family_and_account_delegation(tmp_path):
    host = _reach_host(tmp_path, db=_db())
    assert "no household here yet" in str(
        host._control_family("safety"))
    host._control_family("add owner Owner")
    out = str(host._control_family("safety off"))
    assert "filtering: OFF" in out and "1. /family safety on" in out
    out = str(host._control_account("config cap 2"))
    assert "max accounts per service: 2" in out
    assert "owner-configured cap" in out
    out = str(host._control_account("config"))
    assert "source: owner-configured" in out


def test_runtime_nl_hook_owner_dm_only(tmp_path):
    host = _reach_host(tmp_path, db=_db())
    host._control_family("add owner Owner")
    dm = SimpleNamespace(
        text="turn off kid-safe filtering",
        chat=SimpleNamespace(kind="dm"))
    out = host._owner_config_nl_hook(dm)
    assert out is not None and "filtering: OFF" in str(out)
    group = SimpleNamespace(
        text="turn on kid-safe filtering",
        chat=SimpleNamespace(kind="group"))
    assert host._owner_config_nl_hook(group) is None
    ordinary = SimpleNamespace(
        text="what's for dinner",
        chat=SimpleNamespace(kind="dm"))
    assert host._owner_config_nl_hook(ordinary) is None
    acct = SimpleNamespace(
        text="cap accounts at 5 per service",
        chat=SimpleNamespace(kind="dm"))
    out = host._owner_config_nl_hook(acct)
    assert out is not None and "max accounts per service: 5" in str(out)


def test_cli_parity_family_safety_and_account_config(tmp_path, capsys):
    from nomorals.cmdline.commands.account import _cmd_account
    from nomorals.cmdline.commands.family import run_family_cli
    root = Path(tmp_path) / "fam"
    code, _ = run_family_cli(["add", "owner", "Owner"], root)
    assert code == 0
    code, payload = run_family_cli(["safety", "teen", "refuse"], root)
    assert code == 0 and "teen: refuse" in payload["text"]
    code, payload = run_family_cli(["safety", "child", "bogus"], root)
    assert code == 2 and "Nothing changed" in payload["text"]
    db = _db()
    args = SimpleNamespace(account_action="config",
                           config_args=["cap", "unlimited",
                                        "auto-confirm", "on"])
    context = SimpleNamespace(db=db, settings=None)
    assert _cmd_account(args, context) == 0
    out = capsys.readouterr().out
    assert "unlimited" in out and "auto-confirm personas: ON" in out
    assert resolve_account_owner_options(
        db, environ={}).auto_confirm_personas is True
