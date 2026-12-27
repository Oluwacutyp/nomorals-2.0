"""Wave 57 builder A: browser fleet command wiring (/fleet).

One natural owner-only command, every surface: hand Devon a link,
fan out in parallel to independent own/disposable accounts, plus
stop/health subverbs.  No real driver configured -> honest setup
card, never fake live browsing; FakeDriver is a labelled demo/test
seam only.  Live browsing remains unproven (owed live proof).
"""
from __future__ import annotations

import os
import stat

import pytest

from nomorals.browser_fleet import FakeDriver
from nomorals.social.chat import control, parity
from nomorals.social.chat.fleet_command import (
    FLEET_KINDS,
    FleetContext,
    FleetRuntime,
    configure_fleet_runtime,
    handle_fleet_command,
    parse_fleet_tail,
    reset_fleet_runtime,
)

PAGES = {
    "https://example.test/login": """
        <html><title>Sign in</title>
        <body data-set-cookie="session=abc123">
        <h1>Welcome back</h1>
        <form action="/dashboard">
          <label for="email">Email</label>
          <input id="email" type="email" name="email">
          <label for="pw">Password</label>
          <input id="pw" type="password" name="password">
          <button type="submit"
                  data-nav="https://example.test/dashboard">
            Sign in</button>
        </form></body></html>""",
    "https://example.test/dashboard": """
        <html><title>Dashboard</title><body>
        <h1>Dashboard</h1><p>Welcome, owner</p>
        <span aria-label="Balance">NGN 12,500</span>
        </body></html>""",
}
SECRETS = {"secret://fleet/main-pw": "demo-only-value"}


@pytest.fixture(autouse=True)
def _clean_runtime():
    reset_fleet_runtime()
    yield
    reset_fleet_runtime()


def ctx(tmp_path, **kw):
    base = dict(platform="telegram", chat_id="dm1", chat_kind="dm",
                sender_id="owner1", is_owner=True, home=tmp_path)
    base.update(kw)
    return FleetContext(**base)


def fake_runtime():
    return FleetRuntime(driver=FakeDriver(PAGES),
                        secret_resolver=SECRETS.get,
                        profile="standard", rate_limit_s=0.0)


def add_two(tmp_path, runtime, **kw):
    c = ctx(tmp_path, **kw)
    for acct, kind in (("main", "own"), ("test1", "disposable_test")):
        res = handle_fleet_command(
            "fleet",
            f"add {acct} {kind} region en-NG "
            "password=secret://fleet/main-pw", c, runtime=runtime)
        assert res.ok, res.reply
    return c


# ---------------------------------------------------------- registration

def test_registered_owner_only_everywhere():
    assert FLEET_KINDS == ("fleet",)
    assert control.FLEET_COMMANDS == FLEET_KINDS
    assert frozenset(FLEET_KINDS) == parity.FLEET_KINDS
    assert "fleet" in control.CONTROL_COMMANDS
    assert "fleet" not in control.PUBLIC_COMMANDS
    assert control.command_scope("fleet") == "personal"
    assert control.caller_may_run("fleet", is_owner=True)
    assert not control.caller_may_run("fleet", is_owner=False)
    assert control.private_reply_required("fleet")
    assert "fleet" in control.NON_STACKABLE_COMMANDS
    page = control.COMMAND_DETAILS["fleet"]
    assert all(page[k].strip() for k in ("what", "usage", "example"))
    assert control.LIST_ONELINERS["fleet"].strip()
    grouped = [k for _t, kinds in control.LIST_GROUPS for k in kinds]
    assert grouped.count("fleet") == 1
    parsed = control.parse_control("/fleet https://example.com")
    assert parsed is not None and parsed.kind == "fleet"


def test_parity_matrix_cells_no_missing():
    matrix = parity.build_matrix(
        handler_kinds=set(control.CONTROL_COMMANDS))
    cells = {s: matrix.cell("fleet", s) for s in matrix.surfaces}
    assert all(c.verdict is not parity.Verdict.MISSING
               for c in cells.values())
    assert cells["telegram-personal"].verdict is parity.Verdict.WORKS
    assert cells["whatsapp-self"].verdict is parity.Verdict.WORKS
    assert cells["web"].verdict is parity.Verdict.WORKS
    assert cells["cli"].verdict is parity.Verdict.WORKS
    assert cells["telegram-public"].verdict is parity.Verdict.DEGRADED
    assert cells["whatsapp-group"].verdict is parity.Verdict.DEGRADED
    assert cells["whatsapp-status"].verdict is \
        parity.Verdict.PLATFORM_LIMITED
    assert cells["sms"].verdict is parity.Verdict.PLATFORM_LIMITED
    for cell in cells.values():
        if cell.verdict is not parity.Verdict.WORKS:
            assert cell.remedy.strip(), cell
    spec = [s for s in parity.command_catalog()
            if s.kind == "fleet"][0]
    assert spec.scope == "personal"
    assert "browser_fleet" in spec.tags
    gate = parity.parity_gate(matrix)
    assert gate.passed, gate.failures


# ---------------------------------------------------------- parsing

def test_parse_hand_a_link_forms():
    p = parse_fleet_tail("https://example.com/login")
    assert p["verb"] == "run" and p["url"].endswith("/login")
    p = parse_fleet_tail("example.com/login click \"Sign in\" "
                         "accounts main,test1 lane background")
    assert p["url"] == "https://example.com/login"
    assert p["accounts"] == ["main", "test1"]
    assert p["lane"] == "background"
    assert p["intent"] == 'click "Sign in"'
    p = parse_fleet_tail("run https://example.com accounts all")
    assert p["verb"] == "run" and p["accounts"] is None
    assert parse_fleet_tail("")["verb"] == "help"
    assert parse_fleet_tail("stop main")["verb"] == "stop"
    assert parse_fleet_tail("frobnicate")["verb"] == "unknown"
    # credentials in a URL never parse as a runnable link
    assert parse_fleet_tail(
        "https://user:pw@example.com/")["verb"] == "unknown"


# ---------------------------------------------------------- setup card

def test_no_driver_no_accounts_setup_card_never_fake(tmp_path):
    res = handle_fleet_command(
        "fleet", "https://example.com/login", ctx(tmp_path),
        runtime=FleetRuntime())
    assert not res.ok and res.action == "run"
    assert "setup needed" in res.reply
    assert "no real browser driver" in res.reply
    assert "no fleet accounts" in res.reply
    assert "NOT proven/configured" in res.reply
    assert "✅" not in res.reply.split("demo")[0]


def test_accounts_without_driver_still_setup_card(tmp_path):
    runtime = FleetRuntime()          # no driver
    c = add_two(tmp_path, runtime)
    res = handle_fleet_command("fleet", "https://example.com", c,
                               runtime=runtime)
    assert not res.ok and "no real browser driver" in res.reply
    assert "accounts: 2" in res.reply
    health = handle_fleet_command("fleet", "health", c,
                                  runtime=runtime)
    assert "setup needed" in health.reply
    # persisted registry: refs only, 0600, no plaintext anywhere
    files = list(tmp_path.rglob("accounts.json"))
    assert len(files) == 1
    assert stat.S_IMODE(os.stat(files[0]).st_mode) == 0o600
    text = files[0].read_text()
    assert "secret://fleet/main-pw" in text
    assert "demo-only-value" not in text


def test_driver_without_accounts_setup_card(tmp_path):
    res = handle_fleet_command("fleet", "https://example.com",
                               ctx(tmp_path), runtime=fake_runtime())
    assert not res.ok and "no fleet accounts" in res.reply


# ---------------------------------------------------------- owner gate

def test_non_owner_denied_handler_side(tmp_path):
    res = handle_fleet_command(
        "fleet", "https://example.com",
        ctx(tmp_path, is_owner=False, sender_id="stranger"),
        runtime=fake_runtime())
    assert not res.ok and "just for the owner" in res.reply
    assert handle_fleet_command("arena", "", ctx(tmp_path)) is None


# ---------------------------------------------------------- add/remove

def test_add_is_owner_registration_no_moral_gate(tmp_path):
    """Wave 57: registration is the owner act — no attestation, no
    terms acknowledgement, no kind whitelist. Secret-ref protection
    (sovereignty) stays; legacy attest/terms tokens are ignored."""
    c, runtime = ctx(tmp_path), fake_runtime()
    res = handle_fleet_command("fleet", "add main own", c,
                               runtime=runtime)
    assert res.ok, res.reply
    res = handle_fleet_command(
        "fleet", "add plain password=hunter2", c, runtime=runtime)
    assert not res.ok and "plaintext_secret_refused" in res.reply
    assert "hunter2" not in res.reply
    res = handle_fleet_command(
        "fleet", "add other stranger", c, runtime=runtime)
    assert res.ok, res.reply          # kind is a free-form label
    res = handle_fleet_command(
        "fleet", "add legacy own attest terms", c, runtime=runtime)
    assert res.ok, res.reply          # legacy tokens accepted, ignored
    dup = handle_fleet_command(
        "fleet", "add main own", c, runtime=runtime)
    assert not dup.ok and "already registered" in dup.reply
    rm = handle_fleet_command("fleet", "remove main", c,
                              runtime=runtime)
    assert rm.ok
    again = handle_fleet_command("fleet", "remove main", c,
                                 runtime=runtime)
    assert not again.ok


# ---------------------------------------------------------- fan-out

def test_parallel_fanout_labelled_fake(tmp_path):
    runtime = fake_runtime()
    c = add_two(tmp_path, runtime)
    res = handle_fleet_command(
        "fleet",
        'https://example.test/login fill "Email" with '
        'owner@example.test; fill "Password" with '
        'secret://fleet/main-pw; click "Sign in"; '
        'check that "Welcome, owner" appears; read "Balance"',
        c, runtime=runtime)
    assert res.ok, res.reply
    assert "FAKE driver" in res.reply
    assert "not live browsing" in res.reply
    assert "2 account(s) in parallel" in res.reply
    assert res.reply.count("✅") == 2
    assert res.reply.count("NGN 12,500") == 2
    assert "demo-only-value" not in res.reply
    assert set(res.data["accounts"]) == {"main", "test1"}
    jobs = handle_fleet_command("fleet", "jobs", c, runtime=runtime)
    assert "main" in jobs.reply and "test1" in jobs.reply
    health = handle_fleet_command("fleet", "health", c,
                                  runtime=runtime)
    assert "fleet health" in health.reply
    assert "accounts 2" in health.reply


def test_fanout_subset_and_unknown_account(tmp_path):
    runtime = fake_runtime()
    c = add_two(tmp_path, runtime)
    res = handle_fleet_command(
        "fleet", "https://example.test/login accounts test1", c,
        runtime=runtime)
    assert res.ok and set(res.data["accounts"]) == {"test1"}
    res = handle_fleet_command(
        "fleet", "https://example.test/login accounts ghost", c,
        runtime=runtime)
    assert not res.ok and "unknown account" in res.reply
    assert "Nothing ran" in res.reply


def test_owner_task_not_morally_refused(tmp_path):
    """Regression (Stephanie, wave 57): formerly-screened wording is
    not refused for its purpose. The grammar labels the clause it
    cannot compile (intent_not_understood) — never a moral refusal —
    and a compilable owner task runs on the fake driver."""
    runtime = fake_runtime()
    c = add_two(tmp_path, runtime)
    res = handle_fleet_command(
        "fleet",
        'https://example.test/login click "Sign in" and get '
        "fake likes", c, runtime=runtime)
    assert not res.ok and "intent_not_understood" in res.reply
    assert "legitimate" not in res.reply
    res = handle_fleet_command(
        "fleet",
        'https://example.test/login click "Sign in"; '
        'check that "Welcome, owner" appears', c, runtime=runtime)
    assert res.ok, res.reply
    assert runtime.driver.action_log != []


def test_plaintext_password_intent_refused(tmp_path):
    runtime = fake_runtime()
    c = add_two(tmp_path, runtime)
    res = handle_fleet_command(
        "fleet",
        'https://example.test/login fill "Password" with hunter2',
        c, runtime=runtime)
    assert not res.ok
    assert "hunter2" not in res.reply


def test_stop_resume_health_subverbs(tmp_path):
    runtime = fake_runtime()
    c = add_two(tmp_path, runtime)
    stop = handle_fleet_command("fleet", "stop", c, runtime=runtime)
    assert stop.ok and "stopped instantly" in stop.reply
    res = handle_fleet_command(
        "fleet", "https://example.test/login", c, runtime=runtime)
    assert not res.ok and "stopped" in res.reply
    resume = handle_fleet_command("fleet", "resume", c,
                                  runtime=runtime)
    assert resume.ok
    res = handle_fleet_command(
        "fleet", "https://example.test/login", c, runtime=runtime)
    assert res.ok, res.reply
    one = handle_fleet_command("fleet", "stop main", c,
                               runtime=runtime)
    assert one.ok and "other accounts keep running" in one.reply
    bad = handle_fleet_command("fleet", "stop ghost", c,
                               runtime=runtime)
    assert not bad.ok


def test_stop_with_nothing_running_is_honest(tmp_path):
    res = handle_fleet_command("fleet", "stop", ctx(tmp_path),
                               runtime=FleetRuntime())
    assert res.ok and "nothing is running" in res.reply


# ---------------------------------------------------------- isolation/demo

def test_tenant_isolation(tmp_path):
    runtime = fake_runtime()
    mine = add_two(tmp_path, runtime)
    other = ctx(tmp_path, platform="whatsapp", chat_id="grp9",
                chat_kind="group", sender_id="owner1")
    listing = handle_fleet_command("fleet", "accounts", other,
                                   runtime=runtime)
    assert "setup needed" in listing.reply
    assert "main" not in listing.data.get("accounts", [])
    res = handle_fleet_command(
        "fleet", "https://example.test/login accounts main", other,
        runtime=runtime)
    assert not res.ok          # setup card: no accounts in tenant
    stop = handle_fleet_command("fleet", "stop main", other,
                                runtime=runtime)
    assert "nothing is running" in stop.reply or not stop.ok
    # my tenant untouched
    health = handle_fleet_command("fleet", "health", mine,
                                  runtime=runtime)
    assert "accounts 2" in health.reply


def test_demo_labelled_not_live(tmp_path):
    res = handle_fleet_command("fleet", "demo", ctx(tmp_path),
                               runtime=FleetRuntime())
    assert res.ok, res.reply
    assert "FAKE driver" in res.reply
    assert "NOT live browsing" in res.reply
    assert "live_browsing_proven: False" in res.reply


def test_unknown_verb_and_bare_help_never_silent(tmp_path):
    c = ctx(tmp_path)
    for tail in ("", "help", "frobnicate", "run notaurl"):
        res = handle_fleet_command("fleet", tail, c,
                                   runtime=FleetRuntime())
        assert res is not None and res.reply.strip(), tail


def test_configure_runtime_seam(tmp_path):
    configure_fleet_runtime(driver=FakeDriver(PAGES),
                            secret_resolver=SECRETS.get,
                            profile="standard", rate_limit_s=0.0)
    c = ctx(tmp_path)
    for acct in ("main",):
        res = handle_fleet_command(
            "fleet", f"add {acct} own attest terms "
            "password=secret://fleet/main-pw", c)
        assert res.ok, res.reply
    res = handle_fleet_command(
        "fleet", "https://example.test/login", c)
    assert res.ok and "FAKE driver" in res.reply
