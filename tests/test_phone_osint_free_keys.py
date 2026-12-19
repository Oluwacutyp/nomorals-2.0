"""Self-provisioning pins for the free-tier phone-OSINT keys.

Covers the registry entries, the live key validators, the signup
URL map, the vault→env bridge for the new services, the Neutrino
page/signup flows, and the image-captcha text fill in the signup
driver. All network access is stubbed; no real account, key or
number appears here — the probe number is the fictional 555-01xx
range and every key value is a fake fixture.
"""

import asyncio
import json
import random

import pytest

from nomorals.accounts import provisioning as pv
from nomorals.accounts.identity_bank import IdentityBank
from nomorals.accounts.signup_driver import (
    KNOWN_SIGNUP_URLS,
    SignupAttemptStore,
    SignupDriver,
)
from nomorals.accounts.vault import CredentialVault
from nomorals.storage.db import Database

FAKE_KEY_32 = "a" * 32
PROBE = "+15555550100"


# ── registry ─────────────────────────────────────────────────────────

SERVICES = ("veriphone", "numverify", "ipqualityscore", "numlookupapi",
            "abstractapi", "neutrino")


def test_free_key_services_registered_with_signup_flow():
    for sid in SERVICES:
        svc = pv.get_provision_service(sid)
        assert svc is not None, f"no registry entry for {sid}"
        assert svc.signup_url, f"{sid} has no signup_url"
        assert svc.signup_url.startswith("https://"), svc.signup_url
        assert svc.flow, f"{sid} has no page flow"
        assert svc.signup_flow, f"{sid} has no signup flow"
        assert svc.validator, f"{sid} has no validator"
        assert svc.validator in pv._VALIDATORS, svc.validator
        assert svc.env_keys, f"{sid} has no env keys"


def test_free_key_services_in_lookup_key_ids():
    for sid in ("veriphone", "ipqualityscore", "numlookupapi",
                "abstractapi", "neutrino"):
        assert sid in pv.LOOKUP_KEY_SERVICE_IDS


def test_signup_urls_known_to_the_driver():
    for sid in SERVICES:
        assert KNOWN_SIGNUP_URLS[sid].startswith("https://")
    assert KNOWN_SIGNUP_URLS["veriphone"] == "https://veriphone.io/signup"
    assert KNOWN_SIGNUP_URLS["numverify"] == "https://numverify.com/signup"
    assert KNOWN_SIGNUP_URLS["neutrino"] == "https://www.neutrinoapi.com/signup/"
    assert KNOWN_SIGNUP_URLS["ipqs"] == KNOWN_SIGNUP_URLS["ipqualityscore"]


def test_numverify_key_lives_on_the_apilayer_dashboard():
    svc = pv.get_provision_service("numverify")
    assert svc is not None
    assert "apilayer.com" in svc.token_url
    assert svc.login_url == "https://app.apilayer.com/login"


# ── validators (stubbed transport) ────────────────────────────────────

def _stub(status, body):
    def _get(url, headers):
        return status, body
    return _get


def _validate(validator, token, stub):
    svc = pv.ProvisionService(id="t", display="T",
                              validator=validator)
    return pv.validate_service_token(svc, token, http_get=stub)


def test_veriphone_validator_ok_and_rejected():
    ok = _validate("veriphone_key", FAKE_KEY_32,
                   _stub(200, json.dumps({"status": "success",
                                          "valid": False})))
    assert ok.status == "ok"
    bad = _validate("veriphone_key", "bad",
                    _stub(401, json.dumps({"status": "error"})))
    assert bad.status == "rejected"


def test_veriphone_validator_uses_bearer_header():
    seen = {}

    def _get(url, headers):
        seen.update(headers)
        return 200, "{}"

    _validate("veriphone_key", FAKE_KEY_32, _get)
    assert seen.get("Authorization") == "Bearer " + FAKE_KEY_32


def test_numverify_validator_ok_and_rejected():
    ok = _validate("numverify_key", FAKE_KEY_32,
                   _stub(200, json.dumps({"valid": False,
                                          "country_code": "US"})))
    assert ok.status == "ok"
    bad = _validate("numverify_key", "bad",
                    _stub(200, json.dumps(
                        {"success": False,
                         "error": {"code": 101,
                                   "type": "missing_access_key"}})))
    assert bad.status == "rejected"


def test_ipqualityscore_validator_ok_and_rejected():
    ok = _validate("ipqualityscore_key", FAKE_KEY_32,
                   _stub(200, json.dumps({"success": True,
                                          "valid": False})))
    assert ok.status == "ok"
    bad = _validate("ipqualityscore_key", "bad",
                    _stub(200, json.dumps(
                        {"success": False,
                         "message": "Invalid or unauthorized key. "
                                    "Please check the API key."})))
    assert bad.status == "rejected"


def test_numlookupapi_validator_ok_and_rejected():
    ok = _validate("numlookupapi_key", FAKE_KEY_32,
                   _stub(200, json.dumps({"valid": False})))
    assert ok.status == "ok"
    bad = _validate("numlookupapi_key", "bad",
                    _stub(403, json.dumps({"message": "Forbidden"})))
    assert bad.status == "rejected"


def test_abstractapi_validator_ok_and_rejected():
    ok = _validate("abstractapi_key", FAKE_KEY_32,
                   _stub(200, json.dumps({"valid": False})))
    assert ok.status == "ok"
    bad = _validate("abstractapi_key", "bad",
                    _stub(401, json.dumps({"error": "unauthorized"})))
    assert bad.status == "rejected"


def test_neutrino_validator_pair_ok_rejected_and_bare():
    pair = "devon-test|" + FAKE_KEY_32
    ok = _validate("neutrino_key", pair,
                   _stub(200, json.dumps({"valid": False})))
    assert ok.status == "ok"
    bad = _validate("neutrino_key", "devon-test|bad",
                    _stub(200, json.dumps(
                        {"api-error": 43,
                         "api-error-msg": "ACCESS DENIED. USER ID OR "
                                          "API KEY INVALID"})))
    assert bad.status == "rejected"
    bare = _validate("neutrino_key", FAKE_KEY_32,
                     _stub(200, "{}"))
    assert bare.status == "inconclusive"


def test_validators_inconclusive_on_transport_failure():
    def _boom(url, headers):
        raise ConnectionError("no network")

    for validator in ("veriphone_key", "numverify_key",
                      "ipqualityscore_key", "numlookupapi_key",
                      "abstractapi_key", "neutrino_key"):
        token = "u|" + FAKE_KEY_32 if validator == "neutrino_key" \
            else FAKE_KEY_32
        result = _validate(validator, token, _boom)
        assert result.status == "inconclusive", validator


# ── vault → env bridge for a provisioned free key ─────────────────────

def test_bridge_populates_veriphone_env_from_vault():
    db = Database(":memory:")
    vault = CredentialVault(db, master_passphrase="test-pass")
    vault.store("veriphone", "api-key", FAKE_KEY_32,
                credential_type="api_key")
    env: dict[str, str] = {}
    applied = pv.bridge_vault_credentials(vault, environ=env)
    assert "NM_VERIPHONE_API_KEY" in applied
    assert env["NM_VERIPHONE_API_KEY"] == FAKE_KEY_32


def test_bridge_populates_neutrino_pair_from_vault():
    db = Database(":memory:")
    vault = CredentialVault(db, master_passphrase="test-pass")
    vault.store("neutrino", "api-key", "devon-test|" + FAKE_KEY_32,
                credential_type="api_key")
    env: dict[str, str] = {}
    applied = pv.bridge_vault_credentials(vault, environ=env)
    assert "NM_NEUTRINO_KEY" in applied
    assert env["NM_NEUTRINO_KEY"] == "devon-test|" + FAKE_KEY_32


# ── Neutrino flows (scripted tab) ─────────────────────────────────────

class _FakeTab:
    def __init__(self, text="", *, challenges=()):
        self.text_value = text
        self.challenges = list(challenges)
        self.filled: list[tuple[str, str]] = []
        self.clicked: list[str] = []
        self.url = ""
        self.submitted = False

    def navigate(self, url):
        self.url = url
        return {}

    def fill(self, name, value):
        self.filled.append((name, value))
        return {}

    def click(self, target):
        self.clicked.append(target)
        return {}

    def submit(self, target=""):
        self.submitted = True
        return {}

    def text(self, max_chars=40000):
        return {"text": self.text_value}

    def check_captcha(self, *, fetch_bytes=False):
        return {"challenges": list(self.challenges)}

    def evaluate(self, js):
        return None


def test_neutrino_user_id_extraction():
    assert pv._neutrino_user_id("User ID: devon-test42") == "devon-test42"
    assert pv._neutrino_user_id("no id here") == ""
    assert pv._neutrino_user_id("User ID is your login name") == ""


def test_neutrino_signup_flow_fills_id_and_code():
    svc = pv.get_provision_service("neutrino")
    assert svc is not None
    tab = _FakeTab(
        "Welcome! Your API key is " + "b" * 32,
        challenges=[{"kind": "image_captcha", "image_bytes": b"img"}])

    def _solver(challenge):
        assert challenge["kind"] == "image_captcha"
        return {"ok": True, "text": "AB12C"}

    result = pv.neutrino_signup_flow(
        tab, svc, name="Devon Trial", email="devon-trial@example.test",
        username="devon-test42", password="unused", captcha_solver=_solver)
    assert result.status == "created"
    filled = dict(tab.filled)
    assert filled.get("user id") == "devon-test42"
    assert filled.get("security code") == "AB12C"
    assert tab.submitted or tab.clicked


def test_neutrino_key_flow_returns_pair():
    svc = pv.get_provision_service("neutrino")
    assert svc is not None
    key = "c" * 32
    tab = _FakeTab(f"User ID: devon-test42\nAPI Key: {key}")
    pair = pv.neutrino_key_flow(tab, svc, token_name="devon-20261218")
    assert pair == "devon-test42|" + key


def test_neutrino_key_flow_missing_user_id_fails_by_step():
    svc = pv.get_provision_service("neutrino")
    assert svc is not None
    tab = _FakeTab("API Key: " + "d" * 32)
    with pytest.raises(pv.FlowStepError) as excinfo:
        pv.neutrino_key_flow(tab, svc, token_name="devon-20261218")
    assert excinfo.value.step == "find_user_id"


# ── signup driver: solved image-captcha text is typed in ──────────────

def test_driver_types_solved_image_captcha_text():
    db = Database(":memory:")
    attempts = SignupAttemptStore(db)
    persona = IdentityBank(db=Database(":memory:")).mint(
        "testsvc", rng=random.Random(42))
    attempt = attempts.create(service="testsvc", persona=persona)

    class FakeCreator:
        def attempt_captcha_solve(self, **kw):
            return "AB12C"

    class FakeTab:
        def __init__(self):
            self.filled: list[tuple[str, str]] = []

        def check_captcha(self, *, fetch_bytes=False):
            return {"challenges": [{"kind": "image_captcha",
                                    "image_bytes": b"img"}]}

        def fill(self, name, value):
            self.filled.append((name, value))
            return {}

    tab = FakeTab()
    driver = SignupDriver(FakeCreator(), attempts,
                          notify=lambda *a: None)
    asyncio.run(driver._handle_captcha_wall(
        attempt, tab, "image captcha", "https://example.test/signup"))
    assert ("security code", "AB12C") in tab.filled


def test_driver_does_not_type_token_captcha_solves():
    db = Database(":memory:")
    attempts = SignupAttemptStore(db)
    persona = IdentityBank(db=Database(":memory:")).mint(
        "testsvc", rng=random.Random(42))
    attempt = attempts.create(service="testsvc", persona=persona)

    class FakeCreator:
        def attempt_captcha_solve(self, **kw):
            return "03ABC-token"

    class FakeTab:
        def __init__(self):
            self.filled: list[tuple[str, str]] = []

        def check_captcha(self, *, fetch_bytes=False):
            return {"challenges": [{"kind": "recaptcha_v2",
                                    "sitekey": "site"}]}

        def fill(self, name, value):
            self.filled.append((name, value))
            return {}

    tab = FakeTab()
    driver = SignupDriver(FakeCreator(), attempts,
                          notify=lambda *a: None)
    asyncio.run(driver._handle_captcha_wall(
        attempt, tab, "recaptcha", "https://example.test/signup"))
    assert tab.filled == []
