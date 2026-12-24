"""Wave 59 sibling strips: connectors' second-connected-account refusals
and TrialVault one-completed-credential-per-platform.

Multiple connected accounts per connector and many completed trial
accounts per platform are the default; the only count limits are
owner-configured caps (labelled as such), unlimited unless set.
Fake legs only — no network, no live credentials.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from nomorals.accounts.vault import CredentialVault
from nomorals.agents.trial.flow import TrialFlow
from nomorals.agents.trial.identity import TrialIdentityBinder
from nomorals.agents.trial.vault import TrialVault, TrialVaultCapError
from nomorals.connectors.base import (
    AuthMethod,
    Connector,
    ConnectorAccountCapError,
    ConnectorError,
    ConnectorStatus,
    ConnectResult,
)
from nomorals.connectors.plaid import PlaidConnector
from nomorals.connectors.registry import create_connector
from nomorals.connectors.wise import WiseConnector
from nomorals.storage.db import Database

CAP_ENV = "NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE"
TRIAL_CAP_ENV = "NM_TRIAL_VAULT_MAX_PER_PLATFORM"


def _vault() -> CredentialVault:
    return CredentialVault(Database(":memory:"), master_passphrase="test")


class _FakeConnector(Connector):
    id = "wave59fake"
    name = "Wave59Fake"
    description = "fake"
    auth_methods = (AuthMethod.API_KEY,)

    def connect(self, *, username: str = "", secret: str = "",
                placeholder: bool = False, **kw: Any) -> ConnectResult:
        self._check_connect_allowed()
        cred = self._store_credential(
            username, secret, credential_type="api_key",
            placeholder_username=placeholder)
        return ConnectResult(ok=True, account=cred.username)

    def disconnect(self) -> None:
        self._clear_credential()

    def status(self) -> ConnectorStatus:
        cred = self._load_credential()
        return ConnectorStatus(connected=cred is not None,
                               account=cred.username if cred else None)

    def test_connection(self) -> bool:
        return self._load_credential() is not None


class ConnectorMultiAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = _FakeConnector(_vault())

    def test_second_and_third_identity_accounts_accumulate(self) -> None:
        self.conn.connect(username="alice", secret="s1")
        self.conn.connect(username="bob", secret="s2")
        result = self.conn.connect(username="carol", secret="s3")
        self.assertTrue(result.ok)
        accounts = self.conn.connected_accounts()
        self.assertEqual([a["username"] for a in accounts],
                         ["alice", "bob", "carol"])
        # Secret-free listing; most recent is the default.
        self.assertNotIn("s1", json.dumps(accounts))
        self.assertEqual([a["default"] for a in accounts],
                         [False, False, True])
        self.assertEqual(self.conn._load_credential().username, "carol")
        self.assertEqual(self.conn._load_credential().password, "s3")

    def test_select_account_pins_and_reconnect_updates_in_place(self) -> None:
        self.conn.connect(username="alice", secret="s1")
        self.conn.connect(username="bob", secret="s2")
        self.conn.select_account("alice")
        self.assertEqual(self.conn._load_credential().password, "s1")
        # Rotating the same identity is exactly-once, not a new row.
        self.conn.connect(username="alice", secret="s1-rotated")
        self.assertEqual(len(self.conn.connected_accounts()), 2)
        self.assertEqual(self.conn._load_credential().password, "s1-rotated")
        self.conn.select_account(None)
        self.assertEqual(self.conn._load_credential().username, "alice")

    def test_placeholder_slots_never_overwrite(self) -> None:
        self.conn.connect(username="svc", secret="key1", placeholder=True)
        self.conn.connect(username="svc", secret="key2", placeholder=True)
        # Identical reconnect is idempotent — no third slot.
        self.conn.connect(username="svc", secret="key2", placeholder=True)
        names = [a["username"] for a in self.conn.connected_accounts()]
        self.assertEqual(names, ["svc", "svc#2"])
        self.assertEqual(
            self.conn._load_credential("svc").password, "key1")
        self.assertEqual(self.conn._load_credential().password, "key2")
        self.conn.connect(username="svc", secret="key3", placeholder=True)
        names = [a["username"] for a in self.conn.connected_accounts()]
        self.assertEqual(names, ["svc", "svc#2", "svc#3"])

    def test_owner_cap_refuses_labelled_and_updates_still_allowed(self) -> None:
        self.conn.connect(username="alice", secret="s1")
        self.conn.connect(username="bob", secret="s2")
        with mock.patch.dict(os.environ, {CAP_ENV: "2"}):
            with self.assertRaises(ConnectorAccountCapError) as ctx:
                self.conn.connect(username="carol", secret="s3")
            self.assertIn("owner-configured cap", str(ctx.exception))
            self.assertEqual(ctx.exception.cap, 2)
            self.assertEqual(ctx.exception.existing, ["alice", "bob"])
            # Updating an existing account under the cap still works.
            self.conn._store_credential("alice", "s1b",
                                        credential_type="api_key")
        # Clearing the cap restores unlimited.
        with mock.patch.dict(os.environ, {CAP_ENV: "0"}):
            self.assertTrue(
                self.conn.connect(username="carol", secret="s3").ok)

    def test_owner_cap_one_restores_one_per_service(self) -> None:
        self.conn.connect(username="alice", secret="s1")
        with mock.patch.dict(os.environ, {CAP_ENV: "1"}):
            with self.assertRaises(ConnectorError) as ctx:
                self.conn.connect(username="bob", secret="s2")
        self.assertIn("owner-configured cap", str(ctx.exception))
        self.assertIn(f"{CAP_ENV}=1", str(ctx.exception))

    def test_disconnect_pinned_removes_only_that_account(self) -> None:
        self.conn.connect(username="alice", secret="s1")
        self.conn.connect(username="bob", secret="s2")
        self.conn.select_account("alice")
        self.conn.disconnect()
        self.assertEqual(
            [a["username"] for a in self.conn.connected_accounts()],
            ["bob"])
        # Unpinned disconnect removes everything (legacy behaviour).
        self.conn.select_account(None)
        self.conn.disconnect()
        self.assertEqual(self.conn.connected_accounts(), [])


class _FakeResponse:
    def __init__(self, payload: Any) -> None:
        self.status = 200
        self.ok = True
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self) -> Any:
        return self._payload


class _FakeHttp:
    def get(self, url: str, **kw: Any) -> _FakeResponse:
        return _FakeResponse([{"fullName": "Adaeze Obi", "id": 1}])


class RealConnectorMultiAccountTests(unittest.TestCase):
    def test_wise_second_token_slots_beside_first(self) -> None:
        conn = WiseConnector(_vault(), http=_FakeHttp())  # type: ignore[arg-type]
        self.assertTrue(conn.connect(token="tok1").ok)
        self.assertTrue(conn.connect(token="tok2").ok)
        names = [a["username"] for a in conn.connected_accounts()]
        self.assertEqual(names, ["wise", "wise#2"])
        self.assertEqual(conn._load_credential().password, "tok2")
        conn.select_account("wise")
        self.assertEqual(conn._load_credential().password, "tok1")

    def test_plaid_client_slots_and_items_not_accounts(self) -> None:
        conn = PlaidConnector(_vault(), http=_FakeHttp())  # type: ignore[arg-type]
        conn._store_credential("__client__", '{"client_id":"c1"}',
                               credential_type="api_key",
                               placeholder_username=True)
        conn._store_credential("__client__", '{"client_id":"c2"}',
                               credential_type="api_key",
                               placeholder_username=True)
        conn._store_credential("item:bank1", "access-1",
                               credential_type="access_token")
        names = [a["username"] for a in conn.connected_accounts()]
        self.assertEqual(names, ["__client__", "__client__#2"])
        self.assertIn("c2", conn._client_credential().password)
        conn.select_account("__client__")
        self.assertIn("c1", conn._client_credential().password)

    def test_create_connector_account_pin(self) -> None:
        vault = _vault()
        conn = WiseConnector(vault, http=_FakeHttp())  # type: ignore[arg-type]
        conn.connect(token="tok1")
        conn.connect(token="tok2")
        pinned = create_connector("wise", vault, account="wise")
        self.assertEqual(pinned._load_credential().password, "tok1")


class TrialVaultMultiAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.vault = TrialVault(self.home)

    def test_second_login_accumulates_never_overwrites(self) -> None:
        first = self.vault.store("github", "octocat", "pw1")
        second = self.vault.store("github", "hubot", "pw2")
        self.assertFalse(first["overwrote"])
        self.assertFalse(second["overwrote"])
        self.assertEqual(second["count"], 2)
        self.assertEqual(second["logins"], ["octocat", "hubot"])
        # Default get = most recent; named get = that account.
        self.assertEqual(self.vault.get("github")["login"], "hubot")
        self.assertEqual(
            self.vault.get("github", login="octocat")["secret"], "pw1")
        self.assertEqual(
            [e["login"] for e in self.vault.get_all("github")],
            ["octocat", "hubot"])
        rows = [r for r in self.vault.list()
                if r["platform"] == "github"]
        self.assertEqual([r["login"] for r in rows],
                         ["octocat", "hubot"])
        self.assertNotIn("pw1", json.dumps(rows))

    def test_same_login_updates_in_place(self) -> None:
        self.vault.store("github", "octocat", "pw1")
        self.vault.store("github", "hubot", "pw2")
        again = self.vault.store("github", "OctoCat", "pw1-rotated")
        self.assertTrue(again["overwrote"])
        self.assertEqual(again["count"], 2)
        self.assertEqual(self.vault.get("github")["secret"], "pw1-rotated")
        self.assertEqual(
            self.vault.get("github", login="hubot")["secret"], "pw2")

    def test_delete_one_login_leaves_others(self) -> None:
        self.vault.store("github", "octocat", "pw1")
        self.vault.store("github", "hubot", "pw2")
        self.assertTrue(self.vault.delete("github", login="octocat"))
        self.assertEqual(
            [e["login"] for e in self.vault.get_all("github")], ["hubot"])
        self.assertFalse(self.vault.delete("github", login="octocat"))
        self.assertTrue(self.vault.delete("github"))
        self.assertEqual(self.vault.get_all("github"), [])

    def test_legacy_single_row_shape_reads_and_migrates(self) -> None:
        self.vault.store("github", "octocat", "pw1")
        path = self.home / "trial_accounts.json"
        data = json.loads(path.read_text("utf-8"))
        data["github"] = data["github"][0]  # legacy {platform: entry}
        path.write_text(json.dumps(data), "utf-8")
        self.assertEqual(self.vault.get("github")["secret"], "pw1")
        self.vault.store("github", "hubot", "pw2")
        data = json.loads(path.read_text("utf-8"))
        self.assertIsInstance(data["github"], list)
        self.assertEqual(len(data["github"]), 2)

    def test_owner_cap_labelled_updates_allowed(self) -> None:
        capped = TrialVault(self.home, max_per_platform=1)
        capped.store("github", "octocat", "pw1")
        with self.assertRaises(TrialVaultCapError) as ctx:
            capped.store("github", "hubot", "pw2")
        self.assertIn("owner-configured cap", str(ctx.exception))
        self.assertEqual(ctx.exception.existing, ["octocat"])
        capped.store("github", "octocat", "pw1b")  # update allowed
        with mock.patch.dict(os.environ, {TRIAL_CAP_ENV: "1"}):
            with self.assertRaises(TrialVaultCapError):
                self.vault.store("github", "hubot", "pw2")
        with mock.patch.dict(os.environ, {TRIAL_CAP_ENV: "unlimited"}):
            self.assertEqual(
                self.vault.store("github", "hubot", "pw2")["count"], 2)

    def test_replace_keeps_binder_wrapper_single_row(self) -> None:
        self.vault.store("svc#identities", "trial-svc-aaaa", "{}",
                         note="draft", replace=True)
        self.vault.store("svc#identities", "trial-svc-bbbb", "{}",
                         note="draft", replace=True)
        rows = self.vault.get_all("svc#identities")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["login"], "trial-svc-bbbb")

    def test_binder_draft_beside_completed_accounts(self) -> None:
        binder = TrialIdentityBinder(self.home)
        binder.bind("svc")
        self.vault.store("svc", "realuser", "realpw")
        self.vault.store("svc", "seconduser", "pw2")
        # Clearing drafts never touches completed accounts.
        self.assertTrue(binder.clear("svc"))
        self.assertEqual(
            [e["login"] for e in self.vault.get_all("svc")],
            ["realuser", "seconduser"])


def _flow() -> tuple[TrialFlow, str]:
    tmp = tempfile.mkdtemp()
    db = Database(":memory:")
    db.execute(
        "CREATE TABLE IF NOT EXISTS kv_store ("
        "key TEXT PRIMARY KEY, value TEXT NOT NULL, "
        "kind TEXT NOT NULL DEFAULT 'json', updated_at REAL NOT NULL, "
        "expires_at REAL)")
    ctx = SimpleNamespace(settings=SimpleNamespace(home=tmp), db=db)
    return TrialFlow(ctx), tmp


class TrialFlowMultiAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.flow, self.tmp = _flow()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_save_second_account_accumulates(self) -> None:
        self.flow.save("github", "octocat", "pw1")
        saved = self.flow.save("github", "hubot", "pw2")
        self.assertFalse(saved["overwrote"])
        self.assertEqual(saved["count"], 2)
        listing = self.flow.list()
        self.assertIn("octocat", listing)
        self.assertIn("hubot", listing)

    def test_deliver_named_login_and_names_others(self) -> None:
        self.flow.save("github", "octocat", "pw1")
        self.flow.save("github", "hubot", "pw2")
        text = self.flow.deliver("github", login="octocat")
        self.assertIn("pw1", text)
        self.assertIn("also stored for github: hubot", text)
        self.assertNotIn("pw2", text)
        latest = self.flow.deliver("github")
        self.assertIn("pw2", latest)

    def test_remove_one_login_leaves_other(self) -> None:
        self.flow.save("github", "octocat", "pw1")
        self.flow.save("github", "hubot", "pw2")
        out = self.flow.remove("github", login="octocat")
        self.assertIn("octocat", out)
        self.assertIn("hubot", self.flow.list())
        self.assertNotIn("octocat", self.flow.list())

    def test_existing_accounts_counts_every_trial_row(self) -> None:
        self.flow.save("github", "octocat", "pw1")
        self.flow.save("github", "hubot", "pw2")
        _state, existing = self.flow._existing_accounts("github")
        self.assertEqual(sorted(login for _src, login in existing),
                         ["hubot", "octocat"])


if __name__ == "__main__":
    unittest.main()
