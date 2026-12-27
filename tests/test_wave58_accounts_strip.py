"""Wave 58: accounts identity-bank moral/artificial strip.

Regression pins (fake legs only, no live traffic):

* second account for a service allowed by default everywhere
  (creator, signup driver, trial flow, trial binder, provisioning);
* owner cap=1 refuses with an owner-configured label;
* personas use any name shape (owner-supplied verbatim, realistic
  generated default, disposable-labelled on request);
* standing owner authorization bypasses per-persona confirmation,
  while the default gate still requires explicit confirmation and
  stays one-shot.
"""

from __future__ import annotations

import asyncio
import os
import random
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.accounts.creator import (
    AccountCheckpointPending,
    AccountCreator,
    AccountExistsError,
    AccountOwnerOptions,
    CreatedAccount,
    resolve_account_owner_options,
)
from nomorals.accounts.identity_bank import (
    DISPOSABLE_SURNAMES,
    ConfirmationGate,
    ConfirmationRequired,
    IdentityBank,
    render_persona_card,
)
from nomorals.accounts.signup_driver import (
    SignupAttemptStore,
    SignupDriver,
    SignupStage,
)
from nomorals.accounts.vault import CredentialVault
from nomorals.agents.trial.flow import TrialFlow
from nomorals.agents.trial.identity import (
    TrialIdentityBinder,
    generate_trial_identity,
)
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


def _vault(db=None) -> CredentialVault:
    return CredentialVault(db or _db(), master_passphrase="test-pass")


class FakePage:
    def __init__(self):
        self.fills = []
        self.navigated = []

    def navigate(self, url):
        self.navigated.append(url)
        return {}

    def fill(self, name, value):
        self.fills.append((name, value))
        return {"ok": True}

    def click(self, target):
        return {}

    def submit(self, target=""):
        return {}

    def text(self, max_chars=40000):
        return ""

    def html(self):
        return ""

    def check_captcha(self, *, fetch_bytes=False):
        return {"count": 0, "challenges": []}


async def _no_sleep(delay):
    return None


def _driver(creator, db):
    driver = SignupDriver(creator, SignupAttemptStore(db))

    async def fake_email(*a, **k):
        return CreatedAccount(
            service="email_tempmail", username="tmp@tempmail.plus",
            password="", email="tmp@tempmail.plus", status="created")

    driver.creator.create_email_account = fake_email
    driver._read_inbox = lambda cred, provider: [{
        "subject": "verify",
        "text": "confirm: https://example.com/verify?token=x",
        "html": "",
    }]
    return driver


class CreatorCapTests(unittest.TestCase):
    def _creator(self, **kw):
        db = _db()
        creator = AccountCreator(_vault(db), db=db, **kw)
        creator.set_owner_identity("Owner Name", "owner@example.com")
        return creator

    def test_second_and_third_account_allowed_by_default(self):
        creator = self._creator()
        for username in ("bot-one", "bot-two", "bot-three"):
            with self.assertRaises(AccountCheckpointPending) as ctx:
                asyncio.run(creator.create_account(
                    "github", username=username))
            creator.resume_checkpoint(ctx.exception.checkpoint.id)
        self.assertEqual(
            sorted(creator.existing_account_usernames("github")),
            ["bot-one", "bot-three", "bot-two"])

    def test_owner_cap_one_label_and_clearing(self):
        creator = self._creator(max_accounts_per_service=1)
        creator.finalize_account("github", "bot-one", "pw",
                                 email="owner@example.com")
        with self.assertRaises(AccountExistsError) as caught:
            asyncio.run(creator.create_account("github"))
        self.assertIn("owner-configured cap", str(caught.exception))
        self.assertEqual(caught.exception.cap, 1)
        self.assertEqual(caught.exception.existing, 1)
        # Clearing the cap (owner choice) allows another immediately.
        creator.set_owner_options(max_accounts_per_service=None)
        with self.assertRaises(AccountCheckpointPending):
            asyncio.run(creator.create_account("github",
                                               username="bot-two"))

    def test_owner_cap_two_allows_exactly_two(self):
        creator = self._creator(max_accounts_per_service=2)
        creator.finalize_account("github", "a", "pw")
        with self.assertRaises(AccountCheckpointPending) as ctx:
            asyncio.run(creator.create_account("github", username="b"))
        creator.resume_checkpoint(ctx.exception.checkpoint.id)
        with self.assertRaises(AccountExistsError):
            asyncio.run(creator.create_account("github", username="c"))

    def test_cap_counts_distinct_usernames_not_credential_copies(self):
        creator = self._creator(max_accounts_per_service=1)
        creator.finalize_account("github", "bot", "pw")
        # provisioning registers the same account as a password login
        creator.vault.store("github", "bot", "pw",
                            credential_type="password")
        creator.vault.store("github", "api-key", "k",
                            credential_type="api_key")
        self.assertEqual(creator.existing_account_usernames("github"),
                         ["bot"])

    def test_options_env_and_kv_resolution(self):
        db = _db()
        env = {"NM_ACCOUNTS_MAX_PER_SERVICE": "3",
               "NM_ACCOUNTS_AUTO_CONFIRM_PERSONAS": "1"}
        opts = resolve_account_owner_options(db, environ=env)
        self.assertEqual(opts.max_accounts_per_service, 3)
        self.assertTrue(opts.auto_confirm_personas)
        # persisted owner choice beats env; explicit beats both
        creator = AccountCreator(_vault(db), db=db)
        creator.set_owner_options(max_accounts_per_service=1,
                                  auto_confirm_personas=False)
        opts = resolve_account_owner_options(db, environ=env)
        self.assertEqual(opts.max_accounts_per_service, 1)
        self.assertFalse(opts.auto_confirm_personas)
        opts = resolve_account_owner_options(
            db, environ=env, max_accounts_per_service=None)
        self.assertIsNone(opts.max_accounts_per_service)
        # unlimited spellings
        for raw in ("", "0", "none", "unlimited"):
            self.assertIsNone(AccountOwnerOptions(
                max_accounts_per_service=raw).max_accounts_per_service)

    def test_supplied_identity_any_shape(self):
        creator = AccountCreator(_vault(_db()), db=_db())
        with self.assertRaises(AccountCheckpointPending) as ctx:
            asyncio.run(creator.create_account(
                "somesvc",
                identity={"name": "Zainab Custom-Name",
                          "email": "z@example.org"}))
        state = ctx.exception.checkpoint.resume_state
        self.assertEqual(state["identity_name"], "Zainab Custom-Name")
        self.assertEqual(state["email"], "z@example.org")


class PersonaShapeTests(unittest.TestCase):
    def test_realistic_default_disposable_on_request_owner_verbatim(self):
        bank = IdentityBank()
        p = bank.mint("github", rng=random.Random(5))
        self.assertEqual(p.name_shape, "realistic")
        self.assertNotIn(p.last_name, DISPOSABLE_SURNAMES)
        self.assertTrue(p.disposable)  # honesty label, not a gate

        p = bank.mint("github", rng=random.Random(5),
                      name_shape="disposable")
        self.assertIn(p.last_name, DISPOSABLE_SURNAMES)
        self.assertEqual(p.name_shape, "disposable")

        p = bank.mint("github", name="Zainab Custom-Name")
        self.assertEqual(p.name, "Zainab Custom-Name")
        self.assertEqual(p.name_shape, "owner")
        self.assertFalse(p.disposable)
        card = render_persona_card(p, "github")
        self.assertIn("owner-chosen", card)
        self.assertNotIn("One account per service", card)

        p = bank.mint("github", first_name="Ada", last_name="Trial")
        self.assertEqual(p.name, "Ada Trial")

    def test_get_or_mint_fresh_is_distinct_never_refused(self):
        bank = IdentityBank(db=_db())
        first = bank.get_or_mint("github", rng=random.Random(1))
        again = bank.get_or_mint("github", rng=random.Random(2))
        self.assertEqual(first.id, again.id)  # one flow's retries
        fresh = bank.get_or_mint("github", rng=random.Random(3),
                                 fresh=True)
        self.assertNotEqual(first.id, fresh.id)
        self.assertEqual(len(bank.list("github")), 2)

    def test_trial_identity_any_shape(self):
        ident = generate_trial_identity("svc", rng=random.Random(1))
        self.assertNotIn(ident["last_name"], DISPOSABLE_SURNAMES)
        ident = generate_trial_identity(
            "svc", name="Owner Picked", email="me@example.com")
        self.assertEqual(ident["first_name"], "Owner")
        self.assertEqual(ident["email"], "me@example.com")
        self.assertFalse(ident["disposable"])
        ident = generate_trial_identity("svc", rng=random.Random(1),
                                        name_shape="disposable")
        self.assertIn(ident["last_name"], DISPOSABLE_SURNAMES)


class ConfirmationTests(unittest.TestCase):
    def test_default_gate_requires_explicit_yes_one_shot(self):
        gate = ConfirmationGate()
        token = gate.request(subject="s", card="c", payload={"a": 1})
        self.assertIsNone(gate.consume(token))

    def test_standing_authorization_bypasses_magic_words_one_shot(self):
        gate = ConfirmationGate(standing_authorization=True)
        token = gate.request(subject="s", card="c", payload={"a": 1})
        self.assertEqual(gate.consume(token), {"a": 1})
        self.assertIsNone(gate.consume(token))  # exactly-once
        gate.set_standing_authorization(False)
        token = gate.request(subject="s", card="c", payload={"a": 2})
        self.assertIsNone(gate.consume(token))

    def test_driver_standing_authorization_and_default_gate(self):
        db = _db()
        creator = AccountCreator(_vault(db), db=db,
                                 auto_confirm_personas=True)
        driver = _driver(creator, db)
        persona = IdentityBank().mint("github", name="Owner Picked")
        with mock.patch("asyncio.sleep", new=_no_sleep):
            attempt = asyncio.run(driver.adrive(
                service="github", persona=persona, page=FakePage()))
        self.assertEqual(attempt.stage, SignupStage.COMPLETE)

        db2 = _db()
        driver2 = _driver(AccountCreator(_vault(db2), db=db2), db2)
        with self.assertRaises(ConfirmationRequired):
            asyncio.run(driver2.adrive(
                service="github", persona=persona, page=FakePage()))

    def test_driver_second_account_and_owner_cap(self):
        db = _db()
        creator = AccountCreator(_vault(db), db=db)
        creator.finalize_account("github", "existing-bot", "pw")
        driver = _driver(creator, db)
        persona = IdentityBank().mint("github", rng=random.Random(9))
        with mock.patch("asyncio.sleep", new=_no_sleep):
            attempt = asyncio.run(driver.adrive(
                service="github", persona=persona, confirmed=True,
                page=FakePage()))
        self.assertEqual(attempt.stage, SignupStage.COMPLETE)

        db2 = _db()
        capped = AccountCreator(_vault(db2), db=db2,
                                max_accounts_per_service=1)
        capped.finalize_account("github", "existing-bot", "pw")
        driver2 = _driver(capped, db2)
        with self.assertRaises(AccountExistsError) as caught:
            asyncio.run(driver2.adrive(
                service="github", persona=persona, confirmed=True,
                page=FakePage()))
        self.assertIn("owner-configured cap", str(caught.exception))

    def test_owner_contact_protection_is_owner_liftable(self):
        db = _db()
        creator = AccountCreator(_vault(db), db=db,
                                 allow_owner_contacts=True)
        driver = _driver(creator, db)
        persona = IdentityBank().mint(
            "github", name="Owner Picked", email="owner@example.com")
        persona.email_provider = "example.com"
        with mock.patch("asyncio.sleep", new=_no_sleep):
            attempt = asyncio.run(driver.adrive(
                service="github", persona=persona, confirmed=True,
                page=FakePage(),
                owner_contacts={"emails": ["owner@example.com"],
                                "phones": []}))
        self.assertEqual(attempt.stage, SignupStage.COMPLETE)


class BinderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_fresh_identities_accumulate_without_clobbering_account(self):
        binder = TrialIdentityBinder(self.tmp)
        first = binder.bind("github", rng=random.Random(1))
        again = binder.bind("github", rng=random.Random(2))
        self.assertEqual(first["username"], again["username"])
        # a completed account under the service key…
        binder.vault.store("github", "realuser", "realpw")
        second = binder.bind("github", rng=random.Random(3), fresh=True)
        self.assertNotEqual(first["username"], second["username"])
        self.assertEqual(len(binder.identities_for("github")), 2)
        # …is untouched by identity minting
        entry = binder.vault.get("github")
        self.assertEqual(entry["login"], "realuser")
        self.assertEqual(entry["secret"], "realpw")

    def test_bind_supplied_identity_any_service(self):
        binder = TrialIdentityBinder(self.tmp)
        ident = generate_trial_identity("elsewhere", name="Owner Picked")
        bound = binder.bind("github", identity=ident)
        self.assertEqual(bound["service"], "github")
        self.assertEqual(binder.identity_for("github")["first_name"],
                         "Owner")


class TrialFlowStripTests(unittest.TestCase):
    def setUp(self):
        TrialFlow._assist_recovery_done = True
        TrialFlow._sms_recovery_done = True
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = mock.patch.dict(
            os.environ, {"NM_VAULT_PASSPHRASE": "test-pass"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def _flow(self, **kw):
        ctx = SimpleNamespace(
            settings=SimpleNamespace(home=self.tmp), db=_db())
        return TrialFlow(ctx, **kw)

    def test_assist_second_account_drafts_fresh_persona(self):
        flow = self._flow()
        flow.save("github", "octocat", "pw123")
        # default: no refusal — a fresh persona card is drafted
        card = flow.assist("github")
        self.assertIn("SIGNUP IDENTITY DRAFT", card)
        self.assertNotIn("owner-configured cap", card)
        binder = TrialIdentityBinder(self.tmp)
        self.assertTrue(binder.has("github"))

    def test_assist_standing_authorization_skips_card(self):
        flow = self._flow(auto_confirm_personas=True)
        with mock.patch.object(
                TrialFlow, "_launch_assist",
                return_value="launched") as launch:
            text = flow.assist("github")
        self.assertEqual(text, "launched")
        self.assertTrue(launch.call_args.kwargs["persona_id"])

    def test_assist_owner_name_shape(self):
        flow = self._flow()
        card = flow.assist("github", name="Zainab Custom-Name")
        self.assertIn("Zainab Custom-Name", card)
        self.assertIn("owner-chosen", card)


class ProvisioningStripTests(unittest.TestCase):
    def test_force_new_account_bypasses_known_account_handoff(self):
        from nomorals.accounts.provisioning import (
            ProvisionDriver,
            ProvisionOutcome,
            ProvisionService,
            register_provision_service,
        )

        # Fake-leg service: no signup flow/URL, so creation reaches
        # the creator checkpoint path — no live traffic.
        svc = register_provision_service(ProvisionService(
            id="wave58svc", display="Wave58", vault_service="wave58svc",
            env_keys=("WAVE58_KEY",),
            known_account_env="NM_WAVE58_ACCOUNT"))
        db = _db()
        vault = _vault(db)
        AccountCreator(vault, db=db).set_owner_identity(
            "Owner Name", "owner@example.com")
        environ = {svc.known_account_env: "knownuser"}
        driver = ProvisionDriver(
            vault, open_tab=lambda service: FakePage(),
            environ=dict(environ))
        # default exactly-once objective: handoff to the known login
        result = driver.provision(svc.id)
        self.assertEqual(result.outcome,
                         ProvisionOutcome.NEEDS_OWNER_LOGIN)
        self.assertIn("knownuser", result.message)

        seen = {}

        def factory(vault_, db=None, captcha_solver=None,
                    owner_options=None):
            seen["owner_options"] = owner_options
            return AccountCreator(vault_, db=db,
                                  owner_options=owner_options)

        driver2 = ProvisionDriver(
            vault, open_tab=lambda service: FakePage(),
            environ=dict(environ), creator_factory=factory,
            max_accounts_per_service=5)
        # owner explicitly wants an additional account: creation runs
        # past the known-account handoff to the creator checkpoint,
        # with the owner cap wired into the creator
        result2 = driver2.provision(svc.id, force_new_account=True)
        self.assertEqual(result2.outcome,
                         ProvisionOutcome.CREATION_CHECKPOINT)
        self.assertEqual(
            seen["owner_options"].max_accounts_per_service, 5)


if __name__ == "__main__":
    unittest.main()
