"""Phone-OSINT all-sources (feat/phone-osint-all-sources,
2026-12-18): the new adapters — free-tier validators, 2Chat,
truecallerjs, LeakCheck phone rung, NIN successor resellers,
Pakistan SIM-owner, keyless 6X + libphonenumber — plus the
census-gap fixes (Twilio provision entry, LOOKUP_KEY_SERVICE_IDS,
Numverify free-tier quota, hlr_lookup sharing the connector call).

Synthetic numbers only — +15555550100 and +2348035550100 are in
the fictional 555-0100 range; no real person's number is used
anywhere here.  No live network in unit tests: every HTTP rung
takes an injectable opener, and the breach rung is stubbed.
"""
from __future__ import annotations

import os
import tempfile
import unittest
import urllib.error
from unittest import mock

NG = "+2348035550100"
US = "+15555550100"
PK = "+923035550100"


def _stub_opener(payload, *, status_error=None, calls=None):
    """An opener returning one canned JSON payload (or raising)."""
    def opener(method, url, *, headers=None, body=None):
        if calls is not None:
            calls.append((method, url, body))
        if status_error is not None:
            raise urllib.error.HTTPError(url, status_error,
                                         "stubbed", {}, None)
        return dict(payload)

    return opener


class _FakeHit:
    def __init__(self, snippet):
        self.snippet = snippet


def _phonenumbers_present() -> bool:
    try:
        import phonenumbers  # noqa: F401
    except ImportError:
        return False
    return True

class OfflineDetailTests(unittest.TestCase):
    def test_ng_number_is_valid_mobile_mtn_lagos(self):
        from nomorals.agents.phone_osint_all_sources import (
            libphonenumber_detail)

        rung = libphonenumber_detail(NG)
        if not _phonenumbers_present():
            # bare box: honest skipped naming the lib, no invention
            self.assertEqual(rung["status"], "skipped")
            self.assertIn("phonenumbers", rung["tried"])
            self.assertEqual(rung["provenance"], "prefix-derived")
            return
        self.assertEqual(rung["status"], "found")
        self.assertTrue(rung["detail"]["valid"])
        self.assertEqual(rung["detail"]["type"], "mobile")
        self.assertEqual(rung["detail"]["region"], "NG")
        self.assertEqual(rung["detail"]["carrier"], "MTN")
        self.assertEqual(rung["detail"]["geo"], "Nigeria")
        self.assertIn("Africa/Lagos", rung["detail"]["timezone"])
        self.assertEqual(rung["provenance"], "prefix-derived")

    def test_fictional_us_555_number_is_invalid(self):
        from nomorals.agents.phone_osint_all_sources import (
            libphonenumber_detail)

        rung = libphonenumber_detail(US)
        if not _phonenumbers_present():
            self.assertEqual(rung["status"], "skipped")
            self.assertIn("phonenumbers", rung["tried"])
            return
        self.assertEqual(rung["status"], "not_found")
        self.assertFalse(rung["detail"]["valid"])

    def test_empty_number_is_skipped(self):
        from nomorals.agents.phone_osint_all_sources import (
            libphonenumber_detail)

        self.assertEqual(libphonenumber_detail("")["status"], "skipped")


class Carrier6XTests(unittest.TestCase):
    def test_confident_mtn_match(self):
        from nomorals.agents.phone_osint_all_sources import carrier_6x

        payload = {"found": True, "confident": True, "matches": [
            {"country": "NG", "country_name": "Nigeria",
             "dial_code": "234", "network": "MTN", "mcc": "621",
             "operators": [{"mnc": "30", "network": "MTN"}]}]}
        rung = carrier_6x(NG, opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["network"], "MTN")
        self.assertEqual(rung["detail"]["mcc"], "621")
        self.assertTrue(rung["detail"]["confident"])
        self.assertIn("undocumented", rung["tried"])

    def test_low_confidence_prefix_match_still_found(self):
        from nomorals.agents.phone_osint_all_sources import carrier_6x

        payload = {"found": True, "confident": False, "matches": [
            {"country": "CA", "country_name": "Canada",
             "network": "Various", "mcc": "302", "operators": []}]}
        rung = carrier_6x(US, opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertFalse(rung["detail"]["confident"])
        self.assertIn("low-confidence", rung["tried"])

    def test_no_match_is_not_found(self):
        from nomorals.agents.phone_osint_all_sources import carrier_6x

        rung = carrier_6x(NG, opener=_stub_opener({"found": False}))
        self.assertEqual(rung["status"], "not_found")

    def test_403_is_blocked_not_not_found(self):
        from nomorals.agents.phone_osint_all_sources import carrier_6x

        rung = carrier_6x(NG, opener=_stub_opener({}, status_error=403))
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("wholesale account", rung["tried"])


class FreeTierValidatorTests(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for var in ("NM_VERIPHONE_API_KEY",
                    "NM_IPQUALITYSCORE_API_KEY", "NM_IPQS_API_KEY",
                    "NM_NUMLOOKUP_API_KEY", "NM_ABSTRACT_API_KEY",
                    "NM_NEUTRINO_KEY", "NM_NEUTRINO_USER_ID",
                    "NM_NEUTRINO_API_KEY", "NM_TWOCHAT_API_KEY",
                    "NM_TWOCHAT_NUMBER"):
            os.environ.pop(var, None)

    def tearDown(self):
        self._env.stop()

    def test_no_key_skips_and_names_quota(self):
        from nomorals.agents import phone_osint_all_sources as mod

        cases = [
            (mod.veriphone_lookup, "1,000 credits/mo"),
            (mod.ipqualityscore_lookup, "1,000 lookups/mo"),
            (mod.numlookup_lookup, "100 req/mo"),
            (mod.abstract_lookup, "100 req/mo"),
            (mod.neutrino_lookup, "50 req/day"),
        ]
        for fn, quota in cases:
            with self.subTest(fn=fn.__name__):
                rung = fn(NG)
                self.assertEqual(rung["status"], "skipped", fn.__name__)
                self.assertIn(quota, rung["tried"], fn.__name__)
                self.assertIn("/keys set", rung["tried"], fn.__name__)

    def test_veriphone_found(self):
        from nomorals.agents.phone_osint_all_sources import (
            veriphone_lookup)

        payload = {"valid": True, "carrier": "MTN",
                   "line_type": "mobile", "country": "Nigeria",
                   "location": "Lagos"}
        rung = veriphone_lookup(
            NG, api_key="k",
            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["carrier"], "MTN")

    def test_ipqs_found_with_fraud_score(self):
        from nomorals.agents.phone_osint_all_sources import (
            ipqualityscore_lookup)

        payload = {"valid": True, "carrier": "MTN",
                   "line_type": "mobile", "country": "NG",
                   "fraud_score": 12, "VOIP": False,
                   "prepaid": True, "risky": False,
                   "leaked": False, "spammer": False}
        rung = ipqualityscore_lookup(
            NG, api_key="k", opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["fraud_score"], 12)
        self.assertIn("fraud score 12/100", rung["tried"])

    def test_neutrino_found_with_pair_key(self):
        from nomorals.agents.phone_osint_all_sources import (
            neutrino_lookup)

        payload = {"valid": True, "carrier": "MTN",
                   "line_type": "mobile", "country": "Nigeria"}
        rung = neutrino_lookup(
            NG, api_key="user-1|secret-1",
            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")

    def test_invalid_number_is_not_found(self):
        from nomorals.agents.phone_osint_all_sources import (
            numlookup_lookup)

        rung = numlookup_lookup(
            NG, api_key="k",
            opener=_stub_opener({"valid": False}))
        self.assertEqual(rung["status"], "not_found")

    def test_401_is_blocked(self):
        from nomorals.agents.phone_osint_all_sources import (
            abstract_lookup)

        rung = abstract_lookup(
            NG, api_key="bad",
            opener=_stub_opener({}, status_error=401))
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("key was rejected", rung["tried"])


class TwoChatTests(unittest.TestCase):
    def test_no_key_or_number_skips(self):
        from nomorals.agents.phone_osint_all_sources import twochat_check

        with mock.patch.dict(os.environ, {}, clear=False):
            for var in ("NM_TWOCHAT_API_KEY", "NM_TWOCHAT_NUMBER"):
                os.environ.pop(var, None)
            rung = twochat_check(NG)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("7-day trial", rung["tried"])

    def test_registered_found(self):
        from nomorals.agents.phone_osint_all_sources import twochat_check

        rung = twochat_check(
            NG, api_key="k", own_number="+2348035550101",
            opener=_stub_opener({"exists": True}))
        self.assertEqual(rung["status"], "found")
        self.assertTrue(rung["detail"]["registered"])

    def test_not_registered_is_not_found(self):
        from nomorals.agents.phone_osint_all_sources import twochat_check

        rung = twochat_check(
            NG, api_key="k", own_number="+2348035550101",
            opener=_stub_opener({"exists": False}))
        self.assertEqual(rung["status"], "not_found")


class TruecallerJsTests(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("NM_TRUECALLER_TOKEN", None)

    def tearDown(self):
        self._env.stop()

    def test_no_token_skips_with_android_step(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_js_search)

        rung = truecaller_js_search(NG)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("installationId", rung["tried"])
        self.assertIn("account.v2.bak", rung["tried"])
        self.assertIn("20001", rung["tried"])

    def test_found_name_and_email(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_js_search)

        payload = {"data": [
            {"name": "Ada Maybe", "altName": "Ada",
             "internetAddresses": [{"id": "ada@example.com"}]}]}
        rung = truecaller_js_search(
            NG, installation_id="tok",
            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["name"], "Ada Maybe")
        self.assertIn("ada@example.com", rung["detail"]["emails"])
        self.assertIn("crowdsourced name tag", rung["tried"])
        self.assertEqual(rung["provenance"], "crowdsourced-hint")

    def test_dummy_token_401_is_blocked(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_js_search)

        rung = truecaller_js_search(
            NG, installation_id="dummy",
            opener=_stub_opener({}, status_error=401))
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("token rejected", rung["tried"])

    def test_play_integrity_20001_is_blocked(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_js_search)

        payload = {"status": 20001,
                   "message": "attestation-nonce",
                   "domain": "noneu",
                   "parsedPhoneNumber": 2348035550100,
                   "parsedCountryCode": "NG",
                   "requestId": "5a5519f4-7c18-4c09-9475-1dc116f38d76"}
        rung = truecaller_js_search(
            NG, installation_id="tok",
            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("Play Integrity", rung["tried"])
        self.assertIn("20001", rung["tried"])

    def test_no_name_is_not_found(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_js_search)

        rung = truecaller_js_search(
            NG, installation_id="tok",
            opener=_stub_opener({"data": []}))
        self.assertEqual(rung["status"], "not_found")

    def test_check_credentials_no_token_skips(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_check_credentials)

        result = truecaller_check_credentials()
        self.assertEqual(result["status"], "skipped")

    def test_check_credentials_accepted(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_check_credentials)

        result = truecaller_check_credentials(
            "tok", opener=_stub_opener({"ok": True}))
        self.assertEqual(result["status"], "found")

    def test_check_credentials_401_blocked(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_check_credentials)

        result = truecaller_check_credentials(
            "dummy", opener=_stub_opener({}, status_error=401))
        self.assertEqual(result["status"], "blocked")

    def test_bulk_search(self):
        from nomorals.agents.phone_osint_all_sources import (
            truecaller_js_bulk)

        payload = {"data": [{"name": "Ada Maybe"},
                            {"name": "Bob Maybe"}]}
        result = truecaller_js_bulk(
            [NG, US], installation_id="tok",
            opener=_stub_opener(payload))
        self.assertEqual(result["status"], "found")
        self.assertEqual(len(result["results"]), 2)


class LeakCheckPhoneTests(unittest.TestCase):
    def test_no_breach_is_not_found(self):
        from nomorals.agents.phone_osint_all_sources import (
            leakcheck_phone)

        rung = leakcheck_phone(
            NG, search_fn=lambda phone: ([], "ok"))
        self.assertEqual(rung["status"], "not_found")
        self.assertIn("Pro from $9.99/mo", rung["tried"])

    def test_breach_found_names_sources(self):
        from nomorals.agents.phone_osint_all_sources import (
            leakcheck_phone)

        hits = [_FakeHit("Found in 2 breach(es): SourceA, SourceB")]
        rung = leakcheck_phone(
            NG, search_fn=lambda phone: (hits, "ok"))
        self.assertEqual(rung["status"], "found")
        self.assertIn("SourceA", rung["detail"]["sources"])
        self.assertEqual(rung["provenance"], "leak-dependent")

    def test_blocked_api_is_blocked_not_not_found(self):
        from nomorals.agents.phone_osint_all_sources import (
            leakcheck_phone)

        rung = leakcheck_phone(
            NG, search_fn=lambda phone: ([], "blocked"))
        self.assertEqual(rung["status"], "blocked")


class NinResellerTests(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for var in ("NM_YUSBAVERIFIER_SESSION", "NM_VALIDESK_SESSION",
                    "NM_MARTHINGTON_SESSION"):
            os.environ.pop(var, None)

    def tearDown(self):
        self._env.stop()

    def test_no_session_skips_and_names_cost(self):
        from nomorals.agents import phone_osint_all_sources as mod

        cases = [
            (mod.yusbaverifier_nin, "₦150"),
            (mod.validesk_nin, "₦180–200"),
            (mod.marthington_nin, "₦1,000/unit"),
        ]
        for fn, cost in cases:
            with self.subTest(fn=fn.__name__):
                rung = fn(NG)
                self.assertEqual(rung["status"], "skipped", fn.__name__)
                self.assertIn(cost, rung["tried"], fn.__name__)
                self.assertEqual(rung["provenance"], "scripted-only",
                                 fn.__name__)

    def test_non_ng_number_skips(self):
        from nomorals.agents import phone_osint_all_sources as mod

        for fn in (mod.yusbaverifier_nin, mod.validesk_nin,
                   mod.marthington_nin):
            self.assertEqual(fn(US)["status"], "skipped", fn.__name__)

    def test_yusbaverifier_submit_then_poll_finds_nin(self):
        from nomorals.agents.phone_osint_all_sources import (
            yusbaverifier_nin)

        calls = []

        def opener(method, url, *, headers=None, body=None):
            calls.append((method, url, body))
            if "process.php" in url:
                self.assertEqual(body.get("action"), "nin-verify")
                return {"reference": "REF123"}
            if "check_id_status.php" in url:
                self.assertIn("REF123", url)
                return {"data": {"nin": "12345678901",
                                 "firstname": "Ada",
                                 "surname": "Test"}}
            raise AssertionError("unexpected url " + url)

        rung = yusbaverifier_nin(NG, session="sess", opener=opener)
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["nin_masked"], "•••••••8901")
        self.assertEqual(rung["detail"]["name"], "Ada Test")
        self.assertIn("scripted-only", rung["tried"])
        self.assertEqual(len(calls), 2)

    def test_validesk_found_and_masked(self):
        from nomorals.agents.phone_osint_all_sources import (
            validesk_nin)

        payload = {"data": {"nin": "12345678901", "name": "Ada Test"}}
        rung = validesk_nin(NG, session="sess",
                            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["nin_masked"], "•••••••8901")

    def test_marthington_401_is_blocked(self):
        from nomorals.agents.phone_osint_all_sources import (
            marthington_nin)

        rung = marthington_nin(
            NG, session="stale",
            opener=_stub_opener({}, status_error=401))
        self.assertEqual(rung["status"], "blocked")


class PaksimTests(unittest.TestCase):
    def test_non_pk_number_skips(self):
        from nomorals.agents.phone_osint_all_sources import paksim_lookup

        rung = paksim_lookup(NG)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("Pakistan numbers only", rung["tried"])

    def test_pk_number_without_browser_skips_honestly(self):
        from nomorals.agents.phone_osint_all_sources import paksim_lookup

        rung = paksim_lookup(PK)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("bot-blocked", rung["tried"])
        self.assertIn("live browser", rung["tried"])
        self.assertIn("cnic.sims.pk", rung["tried"])
        self.assertIn("76367", rung["tried"])
        self.assertNotIn("name:", rung["tried"])

    def test_bot_wall_403_is_blocked(self):
        from nomorals.agents.phone_osint_all_sources import paksim_lookup

        rung = paksim_lookup(PK, opener=_stub_opener(
            {}, status_error=403))
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("HTTP 403", rung["tried"])


class DeadSitesTests(unittest.TestCase):
    def test_dead_nin_slip_sites_recorded_with_evidence(self):
        from nomorals.agents.phone_osint_all_sources import (
            DEAD_NIN_SLIP_SITES, DEAD_PAKISTAN_GUIDES,
            DEAD_KEYLESS_APIS, dead_sites_note)

        sites = " ".join(d["site"] for d in DEAD_NIN_SLIP_SITES)
        for name in ("XpressVerify", "AnyVerify", "idfinder.com.ng",
                     "verify.ng", "championtech.com.ng",
                     "trustyonline.com"):
            self.assertIn(name, sites, name)
        for entry in DEAD_NIN_SLIP_SITES:
            self.assertTrue(entry["evidence"], entry["site"])
        self.assertTrue(DEAD_PAKISTAN_GUIDES)
        self.assertTrue(DEAD_KEYLESS_APIS)
        note = dead_sites_note()
        self.assertIn("XpressVerify", note)
        self.assertIn("no adapters", note.lower())

    def test_no_adapter_function_exists_for_dead_sites(self):
        import nomorals.agents.phone_osint_all_sources as mod

        for name in ("xpressverify", "anyverify", "idfinder",
                     "nimcverify", "bexlo", "nuvra"):
            self.assertFalse(
                hasattr(mod, name + "_lookup"), name)
            self.assertFalse(
                hasattr(mod, name), name)


class NumverifyFreeTierTests(unittest.TestCase):
    def test_monthly_quota_104_is_blocked(self):
        from nomorals.agents.lookup_deepdig import numverify_lookup

        payload = {"success": False, "valid": False,
                   "error": {"code": 104,
                             "type": "usage_limit_reached",
                             "info": "monthly limit reached"}}
        rung = numverify_lookup(
            NG, api_key="k", opener=lambda url: dict(payload))
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("100 requests/month", rung["tried"])

    def test_missing_key_error_101_is_blocked(self):
        from nomorals.agents.lookup_deepdig import numverify_lookup

        payload = {"success": False, "valid": False,
                   "error": {"code": 101, "type": "missing_access_key",
                             "info": "no key"}}
        rung = numverify_lookup(
            NG, api_key="k", opener=lambda url: dict(payload))
        self.assertEqual(rung["status"], "blocked")


class TwilioSharedCallTests(unittest.TestCase):
    def test_lookup_number_with_creds_uses_one_call(self):
        from nomorals.connectors.twilio import (
            lookup_number_with_creds)

        seen = {}

        class _Resp:
            status = 200
            ok = True
            text = ""

            def json(self):
                return {"valid": True, "country_code": "NG",
                        "national_format": "0803 555 0100",
                        "caller_name": {"name": "Ada"},
                        "line_type_intelligence": {
                            "type": "mobile", "carrier_name": "MTN",
                            "mobile_country_code": "621",
                            "mobile_network_code": "30"}}

        class _Http:
            def get(self, url, *, headers=None, params=None):
                seen["url"] = url
                seen["headers"] = headers
                seen["params"] = params
                return _Resp()

        detail = lookup_number_with_creds(
            "AC123", "tok", NG, http=_Http())
        self.assertTrue(detail["valid"])
        self.assertEqual(detail["carrier"], "MTN")
        self.assertEqual(detail["line_type"], "mobile")
        self.assertEqual(detail["mcc"], "621")
        self.assertIn("lookups.twilio.com", seen["url"])
        self.assertIn(NG, seen["url"])
        self.assertEqual(seen["params"]["fields"],
                         "line_type_intelligence,caller_name")
        self.assertTrue(seen["headers"]["Authorization"]
                        .startswith("Basic "))

    def test_lookup_number_with_creds_401_becomes_twilio_error(self):
        from nomorals.connectors.twilio import (
            TwilioError, lookup_number_with_creds)

        class _Resp:
            status = 401
            ok = False
            text = "unauthorized"

            def json(self):
                return {"code": 20003, "message": "bad credentials"}

        class _Http:
            def get(self, url, *, headers=None, params=None):
                return _Resp()

        with self.assertRaises(TwilioError) as caught:
            lookup_number_with_creds("AC123", "bad", NG, http=_Http())
        self.assertEqual(caught.exception.status_code, 401)

    def test_hlr_lookup_still_parses_via_opener(self):
        from nomorals.agents.phone_osint import hlr_lookup

        payload = {"valid": True, "country_code": "NG",
                   "caller_name": {"name": "Ada"},
                   "line_type_intelligence": {
                       "type": "mobile", "carrier_name": "MTN"}}
        rung = hlr_lookup(NG, account_sid="AC1", auth_token="t",
                          opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["carrier"], "MTN")


class ProvisioningTests(unittest.TestCase):
    def test_new_services_registered(self):
        from nomorals.accounts.provisioning import PROVISION_REGISTRY

        for service_id in ("twilio", "veriphone", "ipqualityscore",
                           "numlookupapi", "abstractapi", "neutrino",
                           "twochat", "yusbaverifier", "validesk",
                           "marthington"):
            self.assertIn(service_id, PROVISION_REGISTRY, service_id)

    def test_lookup_key_ordering_includes_census_gaps(self):
        from nomorals.accounts.provisioning import (
            LOOKUP_KEY_SERVICE_IDS, lookup_key_services)

        for service_id in ("twilio", "telesign", "veripine", "idtra",
                           "veriphone", "ipqualityscore"):
            self.assertIn(service_id, LOOKUP_KEY_SERVICE_IDS,
                          service_id)
        ids = [svc.id for svc in lookup_key_services()]
        for service_id in ("twilio", "telesign", "veripine", "idtra"):
            self.assertIn(service_id, ids, service_id)

    def test_twilio_entry_names_both_env_keys(self):
        from nomorals.accounts.provisioning import (
            get_provision_service)

        svc = get_provision_service("twilio")
        self.assertIsNotNone(svc)
        self.assertIn("TWILIO_ACCOUNT_SID", svc.env_keys)
        self.assertIn("TWILIO_AUTH_TOKEN", svc.env_keys)


class DossierWiringTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._home = mock.patch.dict(
            os.environ, {"NM_HOME": self._tmp.name})
        self._home.start()
        for var in ("NM_NUMVERIFY_API_KEY", "NM_TRUECALLER_TOKEN",
                    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                    "NM_VERIPINE_API_KEY", "NM_TELESIGN_CUSTOMER_ID",
                    "NM_TELESIGN_API_KEY", "NM_VERIPHONE_API_KEY",
                    "NM_IPQUALITYSCORE_API_KEY",
                    "NM_NUMLOOKUP_API_KEY", "NM_ABSTRACT_API_KEY",
                    "NM_NEUTRINO_KEY", "NM_TWOCHAT_API_KEY",
                    "NM_LEAKCHECK_API_KEY",
                    "NM_YUSBAVERIFIER_SESSION", "NM_VALIDESK_SESSION",
                    "NM_MARTHINGTON_SESSION"):
            os.environ.pop(var, None)

    def tearDown(self):
        self._home.stop()
        self._tmp.cleanup()

    def _dossier(self, **kwargs):
        from nomorals.agents.phone_osint import phone_dossier

        kwargs.setdefault("breach_check_fn",
                          lambda phone: {"status": "not_found",
                                         "rungs": [],
                                         "tried": "breach: stubbed"})
        kwargs.setdefault("leakcheck_fn",
                          lambda phone: {"status": "not_found",
                                         "detail": {},
                                         "provenance": "leak-dependent",
                                         "tried": "leakcheck: stubbed"})
        kwargs.setdefault("carrier6x_fn",
                          lambda phone: {"status": "skipped",
                                         "detail": {},
                                         "provenance": "verified-live",
                                         "tried": "carrier6x: stubbed"})
        return phone_dossier(NG, **kwargs)

    def test_dossier_has_every_new_rung(self):
        dossier = self._dossier()
        for name in ("offline", "carrier6x", "veriphone", "ipqs",
                     "numlookup", "abstract", "neutrino",
                     "callerid_js", "twochat", "leakcheck",
                     "nin_yusba", "nin_validesk", "nin_marthington",
                     "paksim"):
            self.assertIn(name, dossier["rungs"], name)
            rung = dossier["rungs"][name]
            self.assertIn(rung["status"],
                          ("found", "not_found", "down", "skipped",
                           "blocked", "error"), name)
            self.assertTrue(rung.get("tried"), name)
            self.assertTrue(rung.get("provenance"), name)

    def test_reseller_rungs_need_consent(self):
        dossier = self._dossier()
        for name in ("nin_yusba", "nin_validesk", "nin_marthington"):
            self.assertEqual(dossier["rungs"][name]["status"],
                             "skipped", name)
            self.assertIn("consent",
                          dossier["rungs"][name]["tried"], name)
        dossier = self._dossier(
            consent=True,
            yusba_fn=lambda phone: {"status": "skipped", "detail": {},
                                    "tried": "yusbaverifier: stubbed"})
        self.assertEqual(
            dossier["rungs"]["nin_yusba"]["tried"],
            "yusbaverifier: stubbed")

    def test_render_names_new_sections_and_dead_sites(self):
        from nomorals.agents.phone_osint import render_phone_dossier
        from nomorals.social.chat.design import section as _section

        dossier = self._dossier(
            callerid_js_fn=lambda phone: {
                "status": "found", "detail": {"name": "Ada Maybe"},
                "tried": "caller name (truecallerjs): Ada Maybe"},
            yusba_fn=lambda phone: {
                "status": "found",
                "detail": {"name": "Ada Test",
                           "nin_masked": "•••••••8901"},
                "tried": "yusbaverifier: Ada Test"},
            consent=True)
        text = render_phone_dossier(dossier)
        for label in ("Offline detail", "Carrier (6X, live)",
                      "Number intel (Veriphone)",
                      "Caller name (Truecaller app)",
                      "WhatsApp (2Chat)", "LeakCheck (phone)",
                      "Registration identity — YUSBAVERIFIER",
                      "Pakistan SIM-owner"):
            self.assertIn(_section(label), text, label)
        self.assertIn("Ada Maybe", text)
        self.assertIn("•••••••8901", text)
        self.assertIn("XpressVerify", text)
        self.assertIn("20001", text)


if __name__ == "__main__":
    unittest.main()
