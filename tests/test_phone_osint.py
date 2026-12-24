"""Phone-number OSINT (feat/phone-osint, 2026-12-16): the dossier
rungs, the consent/enterprise gates, the forward-only presence
recorder, the renderer, and the key-alias fix.

Synthetic numbers only — +15555550100 and +2348035550100 are in
the fictional 555-0100 range; no real person's number is used
anywhere here.  No live network in unit tests: every HTTP rung
takes an injectable opener, and the breach rung is stubbed.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

NG = "+2348035550100"
US = "+15555550100"


def _stub_opener(payload, *, status_error=None):
    """An opener returning one canned JSON payload (or raising)."""
    def opener(method, url, *, headers=None, body=None):
        if status_error is not None:
            import urllib.error

            raise urllib.error.HTTPError(url, status_error,
                                         "stubbed", {}, None)
        return dict(payload)

    return opener


class _FakeWaAdapter:
    """WhatsApp bridge stand-in: registered + About + business."""

    def __init__(self, exists=True, about="Hello", business=False):
        self._exists = exists
        self._about = about
        self._business = business

    def check_number(self, phone):
        return {"ok": True, "exists": self._exists,
                "jid": phone + "@s.whatsapp.net"}

    def contact_info(self, phone):
        return {"ok": True, "jid": phone + "@s.whatsapp.net",
                "registered": True, "about": self._about,
                "verified_name": "Ada Test",
                "business": {"name": "Ada Shop"} if self._business
                else None}


def _phonenumbers_present() -> bool:
    """Probe the optional ``osint`` extra (phonenumbers).

    The carrier rung self-provisions the lib at runtime; on a bare
    box where that install cannot land (campaign venv, no network)
    the honest contract is ``skipped`` naming the lib — never an
    invented carrier. Provisioned: found/MTN. Bare: skipped, named.
    Neither branch is a skip-as-pass.
    """
    try:
        import phonenumbers  # noqa: F401
    except ImportError:
        return False
    return True


def _assert_carrier_contract(case, rung):
    if _phonenumbers_present():
        case.assertEqual(rung["status"], "found")
        case.assertEqual(rung["detail"].get("carrier"), "MTN")
    else:
        case.assertEqual(rung["status"], "skipped")
        case.assertIn("phonenumbers", rung["tried"])
        case.assertNotEqual(rung["detail"].get("carrier"), "MTN")

class ParseTests(unittest.TestCase):
    def test_ng_number_normalises_and_names_mtn(self):
        from nomorals.agents.phone_osint import parse_number

        rung = parse_number(NG)
        self.assertEqual(rung["e164"], NG)
        _assert_carrier_contract(self, rung)
        if _phonenumbers_present():
            self.assertEqual(rung["detail"].get("region"), "Nigeria")
        self.assertEqual(rung["provenance"], "prefix-derived")

    def test_bare_national_number_gets_default_cc_234(self):
        from nomorals.agents.phone_osint import parse_number

        rung = parse_number("08035550100")
        self.assertEqual(rung["e164"], NG)

    def test_empty_and_garbage_are_statuses_not_raises(self):
        from nomorals.agents.phone_osint import parse_number

        self.assertEqual(parse_number("")["status"], "not_found")
        self.assertEqual(parse_number("not-a-number")["status"],
                         "error")
        self.assertEqual(parse_number("")["e164"], "")


class HlrTests(unittest.TestCase):
    def test_no_creds_skips_honestly(self):
        from nomorals.agents.phone_osint import hlr_lookup

        with mock.patch.dict(os.environ, {}, clear=False):
            for var in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"):
                os.environ.pop(var, None)
            rung = hlr_lookup(NG)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("TWILIO_ACCOUNT_SID", rung["tried"])

    def test_twilio_payload_parses_to_found(self):
        from nomorals.agents.phone_osint import hlr_lookup

        payload = {
            "valid": True, "country_code": "NG",
            "national_format": "0803 555 0100",
            "caller_name": {"name": "Ada Test"},
            "line_type_intelligence": {
                "type": "mobile", "carrier_name": "MTN",
                "mobile_country_code": "621",
                "mobile_network_code": "30"},
        }
        rung = hlr_lookup(
            NG, opener=_stub_opener(payload),
            account_sid="ACtest", auth_token="tokentest")
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["carrier"], "MTN")
        self.assertEqual(rung["detail"]["line_type"], "mobile")
        self.assertEqual(rung["detail"]["caller_name"], "Ada Test")
        self.assertEqual(rung["provenance"], "verified-live")

    def test_twilio_invalid_number_is_not_found(self):
        from nomorals.agents.phone_osint import hlr_lookup

        rung = hlr_lookup(
            US, opener=_stub_opener({"valid": False}),
            account_sid="ACtest", auth_token="tokentest")
        self.assertEqual(rung["status"], "not_found")

    def test_twilio_401_is_blocked_not_not_found(self):
        from nomorals.agents.phone_osint import hlr_lookup

        rung = hlr_lookup(
            NG, opener=_stub_opener({}, status_error=401),
            account_sid="ACtest", auth_token="badtoken")
        self.assertEqual(rung["status"], "blocked")
        self.assertIn("rejected", rung["tried"])

    def test_unknown_provider_skips(self):
        from nomorals.agents.phone_osint import hlr_lookup

        rung = hlr_lookup(NG, provider="neutrino")
        self.assertEqual(rung["status"], "skipped")

    def test_generic_hlr_shape(self):
        from nomorals.agents.phone_osint import hlr_generic

        payload = {"valid": True, "carrier": "Airtel",
                   "line_type": "mobile", "ported": False,
                   "country": "NG"}
        rung = hlr_generic(
            NG, endpoint="https://hlr.example/v1/{number}?key={key}",
            api_key="k", opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["carrier"], "Airtel")
        self.assertFalse(rung["detail"]["ported"])

    def test_generic_hlr_needs_a_template(self):
        from nomorals.agents.phone_osint import hlr_generic

        rung = hlr_generic(NG, endpoint="https://hlr.example/v1/")
        self.assertEqual(rung["status"], "error")

    def test_twilio_connector_parses_lookup_response(self):
        from nomorals.connectors.twilio import parse_lookup_response

        detail = parse_lookup_response({
            "valid": True, "country_code": "NG",
            "caller_name": {"name": "Ada"},
            "line_type_intelligence": {
                "type": "voip", "carrier_name": "Twilio"}})
        self.assertTrue(detail["valid"])
        self.assertEqual(detail["line_type"], "voip")
        self.assertEqual(parse_lookup_response(None)["valid"], False)
        self.assertEqual(parse_lookup_response({"valid": True})
                         ["carrier"], "")


class NinTests(unittest.TestCase):
    def test_no_consent_skips_and_names_ndpa(self):
        from nomorals.agents.phone_osint import registration_identity

        rung = registration_identity(NG, consent=False)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("consent", rung["tried"])

    def test_non_ng_number_skips_honestly(self):
        from nomorals.agents.phone_osint import registration_identity

        rung = registration_identity(US, consent=True)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("Nigeria only", rung["tried"])

    def test_no_key_skips_and_names_the_key(self):
        from nomorals.agents.phone_osint import registration_identity

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_VERIPINE_API_KEY", None)
            rung = registration_identity(NG, consent=True)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("NM_VERIPINE_API_KEY", rung["tried"])

    def test_veripine_record_found_and_nin_masked(self):
        from nomorals.agents.phone_osint import registration_identity

        payload = {"status": True, "data": {
            "firstname": "Ada", "surname": "Test",
            "gender": "female", "dob": "1990-01-01",
            "nin": "12345678901", "telephone": NG}}
        rung = registration_identity(
            NG, consent=True, api_key="k",
            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["name"], "Ada Test")
        self.assertEqual(rung["detail"]["nin_masked"], "•••••••8901")
        self.assertNotIn("12345678901", rung["tried"])

    def test_veripine_no_record_is_not_found(self):
        from nomorals.agents.phone_osint import registration_identity

        rung = registration_identity(
            NG, consent=True, api_key="k",
            opener=_stub_opener({"status": False, "data": {}}))
        self.assertEqual(rung["status"], "not_found")

    def test_unknown_provider_skips(self):
        from nomorals.agents.phone_osint import registration_identity

        rung = registration_identity(NG, consent=True, provider="mono")
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("Mono", rung["tried"])


class TelesignTests(unittest.TestCase):
    def test_no_creds_skips_as_enterprise_gated(self):
        from nomorals.agents.phone_osint import carrier_activation_date

        with mock.patch.dict(os.environ, {}, clear=False):
            for var in ("NM_TELESIGN_CUSTOMER_ID",
                        "NM_TELESIGN_API_KEY"):
                os.environ.pop(var, None)
            rung = carrier_activation_date(NG)
        self.assertEqual(rung["status"], "skipped")
        self.assertEqual(rung["provenance"], "enterprise-gated")
        self.assertIn("sales call", rung["tried"])

    def test_activation_date_found(self):
        from nomorals.agents.phone_osint import carrier_activation_date

        payload = {"subscriber_status": {
            "account_activation_date": "2019-04-02",
            "account_status": "active",
            "account_type": "postpaid",
            "account_tenure_min": 84, "account_tenure_max": 96}}
        rung = carrier_activation_date(
            NG, customer_id="cid", api_key="k",
            opener=_stub_opener(payload))
        self.assertEqual(rung["status"], "found")
        self.assertEqual(
            rung["detail"]["account_activation_date"], "2019-04-02")

    def test_answered_without_the_field_is_not_found(self):
        from nomorals.agents.phone_osint import carrier_activation_date

        rung = carrier_activation_date(
            NG, customer_id="cid", api_key="k",
            opener=_stub_opener({"subscriber_status": {}}))
        self.assertEqual(rung["status"], "not_found")
        self.assertIn("may not come back", rung["tried"])


class AdapterRungTests(unittest.TestCase):
    def test_telegram_no_adapters_is_down(self):
        from nomorals.agents.phone_osint import telegram_resolve_rung

        rung = telegram_resolve_rung(NG)
        self.assertEqual(rung["status"], "down")

    def test_telegram_resolve_hit(self):
        from nomorals.agents.phone_osint import telegram_resolve_rung

        rung = telegram_resolve_rung(
            NG, resolve_phone=lambda d: {"id": "7", "username": "ada",
                                         "name": "Ada Test"})
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["id"], "7")

    def test_telegram_import_fallback_when_resolve_misses(self):
        from nomorals.agents.phone_osint import telegram_resolve_rung

        rung = telegram_resolve_rung(
            NG, resolve_phone=lambda d: None,
            import_phone_contact=lambda d: {"id": "8", "username": "",
                                            "name": "Ada"})
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["id"], "8")

    def test_telegram_both_miss_is_not_found(self):
        from nomorals.agents.phone_osint import telegram_resolve_rung

        rung = telegram_resolve_rung(
            NG, resolve_phone=lambda d: None,
            import_phone_contact=lambda d: None)
        self.assertEqual(rung["status"], "not_found")

    def test_telegramdb_no_copy_skips(self):
        from nomorals.agents.phone_osint import telegramdb_rung

        with tempfile.TemporaryDirectory() as home:
            rung = telegramdb_rung(NG, home=home)
        self.assertEqual(rung["status"], "skipped")
        self.assertIn("telegramdb", rung["tried"])

    def test_whatsapp_no_adapter_is_down(self):
        from nomorals.agents.phone_osint import whatsapp_rung

        rung = whatsapp_rung(NG)
        self.assertEqual(rung["status"], "down")

    def test_whatsapp_registered_found(self):
        from nomorals.agents.phone_osint import whatsapp_rung

        rung = whatsapp_rung(NG, adapter=_FakeWaAdapter())
        self.assertEqual(rung["status"], "found")
        self.assertEqual(rung["detail"]["verified_name"], "Ada Test")
        self.assertIn("Hello", rung["tried"])

    def test_whatsapp_not_registered_is_not_found(self):
        from nomorals.agents.phone_osint import whatsapp_rung

        rung = whatsapp_rung(NG, adapter=_FakeWaAdapter(exists=False))
        self.assertEqual(rung["status"], "not_found")


class PresenceRecorderTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        from nomorals.agents.phone_osint import WhatsAppPresenceRecorder

        self.recorder = WhatsAppPresenceRecorder(
            db_path=str(Path(self._tmp.name) / "wa.sqlite"))

    def tearDown(self):
        self._tmp.cleanup()

    def test_untracked_summary_skips(self):
        summary = self.recorder.summary(NG)
        self.assertEqual(summary["status"], "skipped")

    def test_record_event_ignored_while_untracked(self):
        self.assertFalse(self.recorder.record_event(NG, "online"))
        self.assertEqual(self.recorder.summary(NG)["status"],
                         "skipped")

    def test_forward_only_sessions(self):
        started = self.recorder.start_tracking(NG)
        self.assertTrue(started["ok"])
        self.assertFalse(started["already"])
        self.assertTrue(self.recorder.is_tracking(NG))
        self.assertTrue(self.recorder.record_event(
            NG, "online", ts=1_700_000_000.0))
        self.assertTrue(self.recorder.record_event(
            NG, "offline", ts=1_700_000_300.0))
        self.assertTrue(self.recorder.record_event(
            NG, "online", ts=1_700_000_600.0))
        summary = self.recorder.summary(NG)
        self.assertEqual(summary["status"], "found")
        detail = summary["detail"]
        self.assertTrue(detail["forward_only"])
        self.assertEqual(detail["session_count"], 2)
        self.assertEqual(len(detail["sessions"]), 2)
        self.assertEqual(detail["sessions"][0]["seconds"], 300.0)
        self.assertTrue(detail["sessions"][1].get("open"))
        self.assertEqual(detail["event_count"], 3)

    def test_ingest_bridge_event_shape(self):
        self.recorder.start_tracking(NG)
        ok = self.recorder.ingest_bridge_event({
            "jid": "2348035550100@s.whatsapp.net",
            "state": "online", "ts": 1_700_001_000.0})
        self.assertTrue(ok)
        self.assertFalse(self.recorder.ingest_bridge_event(
            {"jid": "2348035550100@s.whatsapp.net",
             "state": "typing", "ts": 1_700_001_001.0}))
        self.assertEqual(
            self.recorder.summary(NG)["detail"]["event_count"], 1)

    def test_stop_keeps_the_record(self):
        self.recorder.start_tracking(NG)
        self.recorder.record_event(NG, "online",
                                   ts=1_700_002_000.0)
        self.recorder.record_event(NG, "offline",
                                   ts=1_700_002_060.0)
        stopped = self.recorder.stop_tracking(NG)
        self.assertTrue(stopped["stopped"])
        self.assertFalse(self.recorder.is_tracking(NG))
        # The record survives the stop; a fresh start re-reads it.
        summary = self.recorder.summary(NG)
        self.assertEqual(summary["status"], "skipped")
        self.assertTrue(self.recorder.start_tracking(NG)["ok"])
        self.assertEqual(
            self.recorder.summary(NG)["detail"]["session_count"], 1)

    def test_tracked_numbers_lists(self):
        self.recorder.start_tracking(NG)
        self.recorder.start_tracking(US)
        numbers = self.recorder.tracked_numbers()
        self.assertEqual([n["phone"] for n in numbers], [NG, US])


class DossierTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._home = mock.patch.dict(
            os.environ, {"NM_HOME": self._tmp.name})
        self._home.start()
        for var in ("NM_NUMVERIFY_API_KEY", "NM_TRUECALLER_TOKEN",
                    "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN",
                    "NM_VERIPINE_API_KEY", "NM_TELESIGN_CUSTOMER_ID",
                    "NM_TELESIGN_API_KEY"):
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
        return phone_dossier(NG, **kwargs)

    def test_offline_dossier_has_every_rung_and_a_tried_line(self):
        dossier = self._dossier()
        self.assertEqual(dossier["e164"], NG)
        for name in ("parse", "carrier", "numverify", "callerid",
                     "hlr", "telegram", "telegramdb", "whatsapp",
                     "breach", "nin", "activation", "wa_presence"):
            self.assertIn(name, dossier["rungs"], name)
            rung = dossier["rungs"][name]
            self.assertIn(rung["status"],
                          ("found", "not_found", "down", "skipped",
                           "blocked", "error"), name)
            self.assertTrue(rung.get("tried"), name)
            self.assertTrue(rung.get("provenance"), name)
        _assert_carrier_contract(self, dossier["rungs"]["carrier"])
        self.assertEqual(dossier["rungs"]["numverify"]["status"],
                         "skipped")
        self.assertEqual(dossier["rungs"]["nin"]["status"], "skipped")

    def test_dossier_with_live_adapters(self):
        dossier = self._dossier(
            telegram_resolve=lambda d: {"id": "7", "username": "ada",
                                        "name": "Ada Test"},
            whatsapp_adapter=_FakeWaAdapter())
        self.assertEqual(dossier["rungs"]["telegram"]["status"],
                         "found")
        self.assertEqual(dossier["rungs"]["whatsapp"]["status"],
                         "found")

    def test_dossier_with_recorder_and_consent(self):
        from nomorals.agents.phone_osint import WhatsAppPresenceRecorder

        recorder = WhatsAppPresenceRecorder(
            db_path=str(Path(self._tmp.name) / "wa.sqlite"))
        recorder.start_tracking(NG)
        recorder.record_event(NG, "online", ts=1_700_003_000.0)
        recorder.record_event(NG, "offline", ts=1_700_003_120.0)
        dossier = self._dossier(recorder=recorder, consent=True)
        presence = dossier["rungs"]["wa_presence"]
        self.assertEqual(presence["status"], "found")
        self.assertEqual(presence["detail"]["session_count"], 1)
        # Consent alone does not conjure a NIN without a key.
        self.assertEqual(dossier["rungs"]["nin"]["status"], "skipped")

    def test_render_names_sources_and_the_honest_block(self):
        from nomorals.agents.phone_osint import render_phone_dossier
        from nomorals.social.chat.design import section as _section

        dossier = self._dossier(
            telegram_resolve=lambda d: {"id": "7", "username": "ada",
                                        "name": "Ada Test"},
            whatsapp_adapter=_FakeWaAdapter())
        text = render_phone_dossier(dossier)
        self.assertIn("Phone dossier — +2348035550100", text)
        if _phonenumbers_present():
            self.assertIn("MTN", text)
        else:
            # bare box: the render names the missing lib instead
            # of inventing a carrier
            self.assertIn("phonenumbers", text)
        self.assertIn(_section("Telegram"), text)
        self.assertIn("id 7", text)
        self.assertIn(_section("WhatsApp"), text)
        self.assertIn(_section("Not available from any source"), text)
        self.assertIn("SpyHuman", text)
        self.assertIn("Bitdefender", text)
        self.assertIn("Telesign", text)
        self.assertIn("parse: +2348035550100", text)
        # Provenance labels ride every section.
        self.assertIn("prefix-derived", text)
        self.assertIn("verified-live", text)

    def test_render_marks_caller_name_a_hint(self):
        from nomorals.agents.phone_osint import render_phone_dossier

        dossier = self._dossier(
            callerid_fn=lambda phone: {
                "status": "found", "detail": {"name": "Ada Maybe"},
                "tried": "caller id: Ada Maybe"})
        text = render_phone_dossier(dossier)
        self.assertIn("Ada Maybe", text)
        self.assertIn("crowdsourced name tag", text)

    def test_render_marks_telegramdb_an_unverified_lead(self):
        from nomorals.agents.phone_osint import render_phone_dossier

        dossier = self._dossier()
        dossier["rungs"]["telegramdb"] = {
            "rung": "telegramdb", "status": "found",
            "detail": {"account_id": "7", "username": "ada"},
            "provenance": "unverified-lead",
            "tried": "telegramdb: row for id 7"}
        text = render_phone_dossier(dossier)
        self.assertIn("UNVERIFIED lead", text)

    def test_empty_number_is_not_found(self):
        from nomorals.agents.phone_osint import phone_dossier

        dossier = phone_dossier("")
        self.assertEqual(dossier["status"], "not_found")
        self.assertEqual(dossier["e164"], "")


class KeyAliasTests(unittest.TestCase):
    def test_env_key_prefers_canonical_then_alias(self):
        from nomorals.agents.phone_osint import env_key

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_DEHASHED_API_KEY", None)
            os.environ["NM_DEHASHED_KEY"] = "alias-key"
            self.assertEqual(
                env_key("NM_DEHASHED_API_KEY", "NM_DEHASHED_KEY"),
                "alias-key")
            os.environ["NM_DEHASHED_API_KEY"] = "canonical-key"
            self.assertEqual(
                env_key("NM_DEHASHED_API_KEY", "NM_DEHASHED_KEY"),
                "canonical-key")

    def test_leaks_accepts_either_spelling(self):
        from nomorals.security.leaks import _key_for

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NM_LEAKCHECK_API_KEY", None)
            os.environ["NM_LEAKCHECK_KEY"] = "alias-key"
            self.assertEqual(_key_for("NM_LEAKCHECK_KEY"),
                             "alias-key")


class ToolAndWiringTests(unittest.TestCase):
    def test_phone_lookup_tool_returns_dossier_and_text(self):
        from nomorals.tools.osint_people import phone_lookup

        with tempfile.TemporaryDirectory() as home, mock.patch.dict(
                os.environ, {"NM_HOME": home}):
            for var in ("NM_NUMVERIFY_API_KEY",
                        "NM_TRUECALLER_TOKEN", "TWILIO_ACCOUNT_SID",
                        "TWILIO_AUTH_TOKEN", "NM_VERIPINE_API_KEY",
                        "NM_TELESIGN_CUSTOMER_ID",
                        "NM_TELESIGN_API_KEY"):
                os.environ.pop(var, None)
            with mock.patch(
                    "nomorals.agents.lookup_deepdig.breach_check",
                    return_value={"status": "not_found",
                                  "rungs": [],
                                  "tried": "breach: stubbed"}):
                result = phone_lookup(None, NG)
        self.assertEqual(result["e164"], NG)
        if _phonenumbers_present():
            self.assertIn("MTN", result["text"])
        else:
            self.assertIn("phonenumbers", result["text"])
        self.assertIn("SpyHuman", result["text"])
        self.assertIn("Bitdefender", result["text"])
        self.assertIn("parse", result["rungs"])

    def test_phone_lookup_tool_needs_a_number(self):
        from nomorals.core.errors import ToolError
        from nomorals.tools.osint_people import phone_lookup

        with self.assertRaises(ToolError):
            phone_lookup(None, "")

    def test_phone_command_is_registered(self):
        from nomorals.social.chat.control import CONTROL_COMMANDS

        self.assertIn("phone", CONTROL_COMMANDS)
        min_args, max_args = CONTROL_COMMANDS["phone"]
        self.assertEqual((min_args, max_args), (0, 2))

    def test_phone_help_entry_exists(self):
        from nomorals.social.chat.control import COMMAND_DETAILS

        self.assertIn("phone", COMMAND_DETAILS)
        self.assertIn("/phone <number>",
                      COMMAND_DETAILS["phone"]["usage"])

    def test_devon_tool_table_and_grant(self):
        from nomorals.agents.devon import TOOL_CATALOG, DevonAgent

        names = [name for name, _ in TOOL_CATALOG]
        self.assertIn("phone_lookup", names)
        self.assertEqual(DevonAgent._DEVON_CAPS["phone_lookup"],
                         ("net.out", False))

    def test_provisioning_registers_new_services(self):
        from nomorals.accounts.provisioning import PROVISION_REGISTRY

        for service_id in ("telesign", "veripine", "idtra"):
            self.assertIn(service_id, PROVISION_REGISTRY)

    def test_cli_parses_osint_phone(self):
        from nomorals.cmdline.parser import _parser

        args = _parser().parse_args(
            ["osint", "phone", NG, "--consent"])
        self.assertEqual(args.subcommand, "phone")
        self.assertEqual(args.target, NG)
        self.assertTrue(args.consent)
        args = _parser().parse_args(
            ["osint", "presence", NG, "--start"])
        self.assertEqual(args.subcommand, "presence")
        self.assertTrue(args.start)


if __name__ == "__main__":
    unittest.main()
