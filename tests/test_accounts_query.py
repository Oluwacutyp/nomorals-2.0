"""Wave 155: accounts parity composition."""
import os
from types import SimpleNamespace
from unittest import mock

from nomorals.accounts import CredentialVault
from nomorals.storage.db import Database
from nomorals.tools.accounts import (
    ACCOUNTS_QUERY_ACTIONS, accounts_query, format_accounts_query)


def _ctx(tmp_path):
    db_path = str(tmp_path / "nomorals.db")
    Database(db_path).migrate()  # mirror the runtime-migrated DB
    seed = CredentialVault(Database(db_path),
                           master_passphrase="test-pass")
    seed.store("github", "bot", "s3cret-password-long-enough",
               tags=["code"])
    seed.store("gmail", "bot@example.com",
               "another-long-secret-password", tags=["email"])
    seed.store("twitter", "newbot", "third-long-secret-password")
    return SimpleNamespace(
        db=Database(db_path),
        settings=SimpleNamespace(home_path=tmp_path))


def _env():
    return mock.patch.dict(
        os.environ, {"NM_VAULT_PASSPHRASE": "test-pass"})


def test_home_catalogue_paged_no_vault():
    home = accounts_query("home", limit=4)
    home2 = accounts_query("home", limit=4, offset=4)
    assert home["ok"] and home["has_more"]
    assert home["total"] == len(ACCOUNTS_QUERY_ACTIONS) == 18
    assert not {r["name"] for r in home["catalogue"]} & \
        {r["name"] for r in home2["catalogue"]}
    assert "list" in home["post_only"]
    assert "status" in home["reads"]
    lim = accounts_query("limits")
    assert lim["catalogue"][0]["name"] == "NM_ACCOUNTS_MAX_LIST"
    assert lim["catalogue"][0]["value"] == 0


def test_validation_before_store():
    touched = []
    factory = lambda: touched.append(1)  # noqa: E731
    for kwargs in ({"action": "nope"},
                   {"action": "home", "limit": True},
                   {"action": "home", "offset": -1},
                   {"action": "list", "active_only": "yes"},
                   {"action": "create"},
                   {"action": "rotate", "service": "github"},
                   {"action": "resume"},
                   {"action": "profile"},
                   {"action": "identity", "name": "Only Name"},
                   {"action": "rotate", "service": "g",
                    "username": "u", "length": 4},
                   {"action": "list", "service": 123}):
        out = accounts_query(context_factory=factory, **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            kwargs
    assert touched == []
    refused = accounts_query("create", service="github",
                             context_factory=factory)
    assert refused["error_kind"] == "refused"
    assert "confirm=true" in refused["error"]
    assert touched == []
    for act in ("store", "login"):
        out = accounts_query(act)
        assert out["error_kind"] == "refused"
        assert "nm account" in out["error"]


def test_status_and_list_paged_no_secrets(tmp_path):
    ctx = _ctx(tmp_path)
    with _env():
        status = accounts_query("status", context=ctx)
        assert status["ok"] and status["unlocked"]
        assert status["stats"]["active_credentials"] == 3
        page1 = accounts_query("list", context=ctx, limit=2)
        page2 = accounts_query("list", context=ctx, limit=2,
                               offset=2)
    assert page1["total"] == 3 and page1["has_more"]
    assert page2["count"] == 1 and not page2["has_more"]
    rows = {(r["service"], r["username"])
            for r in page1["accounts"] + page2["accounts"]}
    assert len(rows) == 3
    assert "s3cret" not in str(page1) + str(page2)
    assert "another-long-secret" not in str(page1)


def test_locked_and_unavailable_are_honest(tmp_path):
    ctx = _ctx(tmp_path)
    with mock.patch.dict(os.environ, {}, clear=False):
        os.environ.pop("NM_VAULT_PASSPHRASE", None)
        status = accounts_query("status", context=ctx)
        listed = accounts_query("list", context=ctx)
    assert status["ok"] and not status["unlocked"]
    assert status["locked_reason"]
    assert not listed["ok"]
    assert listed["error_kind"] == "unavailable"
    no_ctx = accounts_query("list")
    assert no_ctx["error_kind"] == "unavailable"
    assert "home/actions/limits" in no_ctx["error"]


def test_default_and_identity_confirm_gated(tmp_path):
    ctx = _ctx(tmp_path)
    with _env():
        got = accounts_query("default", service="github",
                             context=ctx)
        assert got["ok"] and got["default"] is None
        refused = accounts_query("default", service="github",
                                 username="bot", context=ctx)
        assert refused["error_kind"] == "refused"
        set_out = accounts_query("default", service="github",
                                 username="bot", confirm=True,
                                 context=ctx)
        assert set_out["ok"] and set_out["default"] == "bot"
        ident = accounts_query("identity", name="Stephanie",
                               email="owner@example.com",
                               confirm=True, context=ctx)
        assert ident["ok"]
        shown = accounts_query("identity", context=ctx)
        assert shown["identity"]["email"] == "owner@example.com"
        missing = accounts_query("profile", name="nope",
                                 context=ctx)
        assert not missing["ok"]
        assert missing["error_kind"] in ("not_found", "upstream")


def test_create_checkpoint_pending_cancel(tmp_path):
    ctx = _ctx(tmp_path)
    with _env():
        created = accounts_query("create", service="gitlab",
                                 username="newbot", confirm=True,
                                 context=ctx)
        assert created["ok"] and created["status"] == "checkpoint"
        pending = accounts_query("pending", context=ctx, limit=1)
        assert pending["total"] == 1
        assert pending["pending"][0]["kind"] == "identity"
        cancelled = accounts_query(
            "cancel", checkpoint_id=created["checkpoint_id"],
            confirm=True, context=ctx)
        assert cancelled["ok"] and cancelled["status"] == "cancelled"
        health = accounts_query("health", context=ctx)
        assert health["ok"] and "total" in health


def test_format_plain_words(tmp_path):
    home = format_accounts_query(accounts_query("home", limit=3))
    assert "Accounts" in home and "status:" in home
    ctx = _ctx(tmp_path)
    with _env():
        listed = format_accounts_query(
            accounts_query("list", context=ctx))
        status = format_accounts_query(
            accounts_query("status", context=ctx))
    assert "github/bot" in listed and "s3cret" not in listed
    assert "vault unlocked" in status and "3 active" in status
    err = format_accounts_query(accounts_query("nope"))
    assert err.startswith("Accounts:")
