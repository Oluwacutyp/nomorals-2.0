"""Wave-1 quality/reliability/speed parity probes tests.

Network is injected: every rung answer below is a fixture, and the
tests assert provenance labelling, SSRF refusal shapes, plan-not-
bytes honesty and elapsed reporting — never live third parties.
"""
import copy
import hashlib
import json
import sys
import threading
import unittest

from nomorals.tools.parity_probes import (
    _doh_alert_ack, _doh_alert_ack_chain_verify,
    _doh_alert_digest, _doh_alert_evaluate,
    _doh_alert_status, _doh_cache_clear,
    _doh_delivery_ack, _doh_delivery_attempt,
    _doh_delivery_chain_verify, _doh_delivery_plan,
    _doh_delivery_audit, _doh_delivery_audit_verify,
    _doh_delivery_audit_watch,
    _doh_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify,
    _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    _doh_delivery_audit_watch_digest,
    _doh_delivery_status,
    _doh_cache_observability,
    _doh_cache_stats, _public_host,
    _public_host_detail, classify_url, download_plan,
    parity_probes)


def fetcher_for(payload, status=200, headers=None):
    body = payload if isinstance(payload, bytes) else json.dumps(
        payload).encode()

    def fetch(url, timeout):
        return status, headers or {"Content-Type": "application/json"}, body

    return fetch


class QualityTests(unittest.TestCase):
    def test_dictionary_row_names_rung(self):
        out = parity_probes(
            "dictionary", "serendipity",
            fetcher=fetcher_for([{
                "word": "serendipity", "phonetic": "/s/",
                "meanings": [{"partOfSpeech": "noun", "definitions": [
                    {"definition": "happy chance"}]}]}]))
        self.assertTrue(out["ok"])
        self.assertEqual(out["rung"], "dictionaryapi.dev")
        self.assertIn("retrieved_at", out)

    def test_dictionary_rejects_phrase(self):
        out = parity_probes("dictionary", "two words",
                            fetcher=fetcher_for([]))
        self.assertFalse(out["ok"])

    def test_country_and_crypto(self):
        def fetch(url, timeout):
            if "indicator/SP.POP.TOTL" in url:
                payload = [{"page": 1}, [
                    {"date": "2026", "value": None},
                    {"date": "2025", "value": 237527782}]]
            else:
                payload = [{"page": 1}, [
                    {"id": "NGA", "iso2Code": "NG", "name": "Nigeria",
                     "region": {"id": "SSF",
                                "value": "Sub-Saharan Africa "},
                     "adminregion": {"value": "SSA "},
                     "incomeLevel": {"value": "Lower middle income"},
                     "capitalCity": "Abuja", "latitude": "9.05804",
                     "longitude": "7.48906"},
                    {"id": "SSF", "iso2Code": "ZG",
                     "name": "Sub-Saharan Africa",
                     "region": {"id": "NA", "value": "Aggregates"}}]]
            return 200, {}, json.dumps(payload).encode()

        out = parity_probes("country", "Nigeria", fetcher=fetch)
        match = out["data"]["matches"][0]
        self.assertEqual(out["rung"], "worldbank.org")
        self.assertEqual(match["cca2"], "NG")
        self.assertEqual(match["cca3"], "NGA")
        self.assertEqual(match["capital"], ["Abuja"])
        self.assertEqual(match["population"], 237527782)
        self.assertEqual(match["population_year"], "2025")
        self.assertIsNone(match["languages"])
        out = parity_probes("country", "NG", fetcher=fetch)
        self.assertEqual(len(out["data"]["matches"]), 1)
        self.assertEqual(out["data"]["matches"][0]["name"], "Nigeria")
        out = parity_probes("country", "Sub-Saharan", fetcher=fetch)
        self.assertEqual(out["error_kind"], "not_found")
        out = parity_probes("crypto", "btc/usd", fetcher=fetcher_for(
            {"data": {"amount": "100", "currency": "USD"}}))
        self.assertEqual(out["data"]["pair"], "BTC-USD")
        self.assertIn("not a forecast", out["claim"])

    def test_manga_github_ipinfo(self):
        out = parity_probes("manga", "Berserk", fetcher=fetcher_for(
            {"data": [{"id": "x1", "attributes": {
                "title": {"en": "Berserk"}, "status": "ongoing"}}]}))
        self.assertEqual(out["data"]["matches"][0]["title"], "Berserk")
        out = parity_probes("github", "@octocat", fetcher=fetcher_for(
            {"login": "octocat", "public_repos": 8}))
        self.assertEqual(out["data"]["login"], "octocat")
        out = parity_probes("ipinfo", "127.0.0.1",
                            fetcher=fetcher_for({}))
        self.assertEqual(out["data"]["scope"], "non-public")
        out = parity_probes("ipinfo", "8.8.8.8", fetcher=fetcher_for(
            {"success": True, "ip": "8.8.8.8", "country": "US"}))
        self.assertEqual(out["rung"], "ipwho.is")

    def test_username_presence_scoped(self):
        def fetch(url, timeout):
            return (200 if "github" in url else 404), {}, b"{}"

        out = parity_probes("username", "octocat", fetcher=fetch)
        verdicts = {c["site"]: c["verdict"]
                    for c in out["data"]["checks"]}
        self.assertEqual(verdicts["github"], "present")
        self.assertEqual(verdicts["pypi"], "absent")
        self.assertIn("not claimed", out["claim"])

    def test_rung_down_named(self):
        out = parity_probes("country", "Nigeria",
                            fetcher=fetcher_for({}, status=503))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_down")


class ReliabilityTests(unittest.TestCase):
    def test_classify_families_and_ids(self):
        cases = [
            ("https://www.tiktok.com/@a/video/1234567890", "tiktok",
             "1234567890"),
            ("https://youtu.be/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
            ("https://www.instagram.com/reel/ABC123xyz/", "instagram",
             "ABC123xyz"),
            ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC",
             "spotify", "4uLU6hMCjMI75M1A2tKUQC"),
            ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili",
             "BV1xx411c7mD"),
            ("https://t.me/somechannel/42", "telegram", "somechannel"),
            ("https://example.com/video.mp4", "aio", None),
        ]
        for url, family, canonical in cases:
            out = classify_url(url)
            self.assertEqual(out["family"], family, url)
            self.assertEqual(out["canonical_id"], canonical, url)
            self.assertTrue(out["rungs"])

    def test_plan_is_not_bytes(self):
        out = download_plan("https://www.tiktok.com/@a/video/1234567")
        self.assertIn("plan only", out["claim"])
        self.assertNotIn("data", out)

    def test_bad_url_refused(self):
        self.assertFalse(classify_url("ftp://x/y")["ok"])
        self.assertFalse(download_plan("not a url")["ok"])


class SpeedTests(unittest.TestCase):
    def test_dns_email_subdomains(self):
        out = parity_probes("dns", "example.com", fetcher=fetcher_for(
            {"Answer": [{"data": "93.184.216.34"}]}))
        self.assertEqual(out["data"]["a_records"], ["93.184.216.34"])
        self.assertIn("elapsed_ms", out)
        out = parity_probes("email", "a@example.com",
                            fetcher=fetcher_for(
                                {"Answer": [{"data": "10 mx.example."}]}))
        self.assertTrue(out["data"]["deliverable_domain"])
        self.assertIn("not probed", out["claim"])
        out = parity_probes("subdomains", "example.com",
                            fetcher=fetcher_for(
                                [{"name_value": "www.example.com\n"
                                                "*.api.example.com\n"
                                                "evil.other.com"}]))
        self.assertEqual(out["data"]["subdomains"],
                         ["api.example.com", "www.example.com"])

    def test_curl_and_page_probes(self):
        html = (b"<html><head><title> Hi </title>"
                b'<meta name="description" content="desc"></head>'
                b'<body><a href="/x">x</a><img src="i">'
                b"<script src='s'></script></body></html>")
        out = parity_probes("page", "https://example.com/",
                            fetcher=fetcher_for(html))
        self.assertEqual(out["data"]["title"], "Hi")
        self.assertEqual(out["data"]["links"], 1)
        self.assertIn("not executed", out["claim"])
        out = parity_probes("curl", "https://example.com/",
                            fetcher=fetcher_for(b"ok"))
        self.assertEqual(out["data"]["status"], 200)
        self.assertIn("elapsed_ms", out)

    def test_status_and_unknown(self):
        out = parity_probes("status")
        self.assertEqual(set(out["families"]),
                         {"quality", "reliability", "speed"})
        self.assertEqual(out["doh_cache"]["max_entries"], 256)
        self.assertFalse(parity_probes("nope")["ok"])
        self.assertFalse(parity_probes("dns", "x" * 3000)["ok"])



class DohDeliveryAuditWatchDeliveryTests(unittest.TestCase):
    """DoH delivery audit watch delivery: verified watch ->
    strict authorize plan (dedupe/cooldown) -> injected
    sender only, ack hashes, fixture never live proof, ack
    is not fixed. Mirrored verbatim in the sibling organ's
    suite."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def plan_delivery(self, **overrides):
        plan = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0], **overrides)
        self.assertTrue(plan["ok"], plan)
        return plan

    def alert_watch(self):
        planned = self.plan_delivery()
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        return watch

    def plan(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=64, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def test_host_ack_all_chunks_ack_not_fixed(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertNotIn("ops-secret-recipient",
                         json.dumps(plan))
        self.assertNotIn("watch-secret", json.dumps(plan))
        seen = []

        def sender(text, index, count):
            seen.append((index, count, text))
            return {"ack_ref": f"ack-secret-{index}"}

        out = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind="host", now=10000.0)
        self.assertEqual(out["status"], "sender_acknowledged")
        self.assertTrue(out["external_send_performed"])
        self.assertFalse(out["fixed"])
        self.assertEqual(
            "".join(t for _i, _c, t in seen),
            _doh_delivery_audit_watch_digest(watch))
        self.assertNotIn("ack-secret", json.dumps(out))
        checked = \
            _doh_delivery_audit_watch_delivery_receipt_verify(
                out, plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_fixture_sender_never_live_proof(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "fixture-ack",
            sender_kind="fixture", now=10000.0)
        self.assertEqual(out["status"], "fixture_delivered")
        self.assertEqual(out["proof_level"], "fixture")
        self.assertFalse(out["external_send_performed"])
        forged = dict(out, proof_level="sender_acknowledged",
                      external_send_performed=True)
        checked = \
            _doh_delivery_audit_watch_delivery_receipt_verify(
                forged, plan, watch)
        self.assertFalse(checked["ok"])

    def test_strict_authorize_channel_caps(self):
        watch = self.alert_watch()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False),
                 "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(recipient_ref=""), "recipient_ref_invalid"),
                (dict(chunk_chars=8), "chunk_cap_below_minimum"),
                (dict(chunk_chars=2000), "chunk_cap_exceeded"),
                (dict(cooldown_s=-1), "cooldown_negative"),
                (dict(cooldown_s=90000), "cooldown_cap_exceeded"),
                (dict(deliver_statuses=("quiet",)),
                 "watch_status_not_deliverable")]:
            out = self.plan(watch, **overrides)
            self.assertEqual(out["error_kind"], kind, overrides)
            self.assertFalse(out["external_send_performed"])

    def test_dedupe_and_cooldown(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        dup = self.plan(watch, receipt, now=20000.0)
        self.assertEqual(dup["error_kind"], "duplicate_delivery")
        prev = _doh_delivery_audit(now=self.now[0])
        watch2 = _doh_delivery_audit_watch(
            prev, now=self.now[0])
        cool = self.plan(watch2, receipt, cooldown_s=3600.0,
                         now=11000.0,
                         deliver_statuses=("alert", "changed",
                                           "quiet"))
        self.assertEqual(cool["error_kind"],
                         "delivery_cooldown_active")
        later = self.plan(watch2, receipt, cooldown_s=3600.0,
                          now=20000.0,
                          deliver_statuses=("alert", "changed",
                                            "quiet"))
        self.assertEqual(later["status"], "planned")
        tampered = dict(receipt, fixed=True)
        out = self.plan(watch2, tampered, now=20000.0,
                        deliver_statuses=("alert", "changed",
                                          "quiet"))
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")

    def test_tampered_watch_and_plan_sender_never_called(self):
        watch = self.alert_watch()
        forged = dict(watch)
        forged["events"] = []
        forged["api_key"] = "sk-secret-value"
        out = self.plan(forged)
        self.assertEqual(out["error_kind"],
                         "watch_receipt_tampered")
        self.assertNotIn("sk-secret", json.dumps(out))
        self.assertEqual(
            _doh_delivery_audit_watch_digest(forged), "")
        plan = self.plan(watch)
        bad_plan = dict(plan, event_count=0)
        calls = []
        out = _doh_delivery_audit_watch_delivery_execute(
            bad_plan, watch, authorize=True,
            sender=lambda t, i, c: calls.append(i) or "ack",
            sender_kind="host")
        self.assertEqual(out["error_kind"], "plan_tampered")
        self.assertEqual(calls, [])

    def test_sender_raise_partial_no_raw_error_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-detail")
            return "ack-0"

        out = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind="host", now=10000.0)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["error_kind"], "sender_raised")
        self.assertEqual(out["proof_level"], "encoded")
        self.assertNotIn("boom-secret", json.dumps(out))
        checked = \
            _doh_delivery_audit_watch_delivery_receipt_verify(
                out, plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_ack_shape_invalid_stops_no_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: {"ack_ref": "x",
                                    "token": "sk-secret"},
            sender_kind="host")
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["error_kind"], "ack_shape_invalid")
        self.assertNotIn("sk-secret", json.dumps(out))

    def test_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_verify(
                plan, watch)["ok"])
        receipt = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        for mutate in (
                lambda r: r.update(fixed=True),
                lambda r: r.update(event_count=0),
                lambda r: r.update(status="fixture_delivered"),
                lambda r: r.update(extra_key="sk-secret")):
            forged = dict(receipt)
            mutate(forged)
            checked = \
                _doh_delivery_audit_watch_delivery_receipt_verify(
                    forged, plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("sk-secret", json.dumps(checked))


class DohDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over execute receipts.

    Mirrored verbatim in the sibling organ's suite.
    Fixtures mirror the delivery suite.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def plan_delivery(self, **overrides):
        plan = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0], **overrides)
        self.assertTrue(plan["ok"], plan)
        return plan

    def alert_watch(self):
        planned = self.plan_delivery()
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        return watch

    def plan(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=64, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)


    def host_receipt(self, plan, watch, now=10000.0,
                     ack="ack"):
        return _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: ack, sender_kind="host",
            now=now)

    def test_audit_clean_host_ack_not_fixed(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = _doh_delivery_audit_watch_delivery_audit(
            [receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["host_acknowledged"], 1)
        self.assertNotIn("ops-secret", json.dumps(audit))
        checked = \
            _doh_delivery_audit_watch_delivery_audit_verify(
                audit, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)

    def test_audit_fixture_only_and_claimed_live_critical(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        fixture = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "fixture-ack",
            sender_kind="fixture", now=10000.0)
        audit = _doh_delivery_audit_watch_delivery_audit(
            [fixture], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True,
                      fixed=True, api_key="sk-secret-value")
        audit = _doh_delivery_audit_watch_delivery_audit(
            [forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertNotIn("sk-secret", json.dumps(audit))

    def test_audit_partial_failed_and_empty(self):
        watch = self.alert_watch()
        plan = self.plan(watch)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret")
            return "ack-0"

        partial = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind="host", now=10000.0)
        audit = _doh_delivery_audit_watch_delivery_audit(
            [partial], plan, watch)
        self.assertIn("partial_delivery_present",
                      audit["findings"])
        self.assertNotIn("boom-secret", json.dumps(audit))
        empty = _doh_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        self.assertEqual(empty["status"], "attention")
        self.assertIn("no_host_acknowledged_delivery",
                      empty["findings"])

    def test_audit_duplicate_and_cooldown_violation(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        first = self.host_receipt(plan, watch, ack="ack-a")
        second = self.host_receipt(
            plan, watch, now=11000.0, ack="ack-b")
        audit = _doh_delivery_audit_watch_delivery_audit(
            [first, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        dup = _doh_delivery_audit_watch_delivery_audit(
            [first, first], plan, watch)
        self.assertIn("duplicate_receipt_id", dup["findings"])

    def test_audit_caps_and_tampered_plan_refuse(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = _doh_delivery_audit_watch_delivery_audit(
            [{}] * 65, plan, watch)
        self.assertEqual(out["error_kind"],
                         "receipt_count_cap_exceeded")
        out = _doh_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)
        self.assertEqual(out["error_kind"],
                         "receipts_not_a_list")
        bad = dict(plan, event_count=0)
        out = _doh_delivery_audit_watch_delivery_audit(
            [], bad, watch)
        self.assertEqual(out["error_kind"], "plan_tampered")

    def test_audit_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = _doh_delivery_audit_watch_delivery_audit(
            [receipt], plan, watch)
        for mutate in (
                lambda a: a.update(status="attention"),
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(fixed=True),
                lambda a: a.update(extra_key="sk-secret"),
                lambda a: a.update(host_acknowledged=0)):
            forged = dict(audit)
            mutate(forged)
            checked = \
                _doh_delivery_audit_watch_delivery_audit_verify(
                    forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("sk-secret", json.dumps(checked))

    def test_audit_watch_baseline_change_and_alert(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        base = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(base["status"], "alert")
        self.assertIn("baseline", base["events"])
        self.assertIn("host_acknowledged_missing",
                      base["events"])
        prev_audit = _doh_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        gained = _doh_delivery_audit_watch_delivery_audit_watch(
            prev_audit, [receipt], plan, watch)
        self.assertEqual(gained["status"], "changed", gained)
        self.assertIn("host_acknowledged_gained",
                      gained["events"])
        self.assertIn("resolved_finding", gained["events"])
        self.assertFalse(gained["fixed"])
        checked = \
            _doh_delivery_audit_watch_delivery_audit_watch_verify(
                gained, prev_audit, [receipt], plan, watch)
        self.assertTrue(checked["ok"], checked)
        quiet = _doh_delivery_audit_watch_delivery_audit_watch(
            gained["current_audit"], [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet")
        self.assertEqual(quiet["events"], ["no_change"])

    def test_audit_watch_tampered_previous_and_thresholds(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        receipt = self.host_receipt(plan, watch)
        audit = _doh_delivery_audit_watch_delivery_audit(
            [receipt], plan, watch)
        forged = dict(audit, findings=[],
                      token="sk-secret-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch(
            forged, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("sk-secret", json.dumps(out))
        for overrides, kind in [
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(max_tampered=True), "max_tampered_not_int"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool")]:
            out = \
                _doh_delivery_audit_watch_delivery_audit_watch(
                    audit, [receipt], plan, watch, **overrides)
            self.assertEqual(out["error_kind"], kind)
        good = _doh_delivery_audit_watch_delivery_audit_watch(
            audit, [receipt], plan, watch)
        softened = dict(good, status="quiet",
                        thresholds={
                            "max_tampered": 64,
                            "require_host_acknowledged": False})
        checked = \
            _doh_delivery_audit_watch_delivery_audit_watch_verify(
                softened, audit, [receipt], plan, watch)
        self.assertFalse(checked["ok"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR209/PR210 audit-watch.

    Mirrored verbatim in the sibling organ's suite.
    Fixtures mirror the delivery-audit suite.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        receipt = _doh_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self._chain = (watch, plan, receipt)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)

    def test_plan_host_execute_verify_not_fixed(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["status"], "planned")
        self.assertFalse(plan["fixed"])
        self.assertFalse(plan["external_send_performed"])
        self.assertEqual(plan["proof_level"], "encoded")
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertIn("not fixed", _doh_delivery_audit_watch_delivery_audit_watch_digest(watch))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack-ref")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-ref", json.dumps(receipt))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])

    def test_fixture_labelled_never_live(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"], "fixture_delivered")
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True, fixed=True)
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
        self.assertFalse(checked["ok"])

    def test_partial_failed_and_ack_shape_no_echo(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-marker")
            return "ack-0"

        partial = self.execute2(plan, watch, sender)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["error_kind"], "sender_raised")
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(partial, plan, watch)["ok"])
        bad_ack = self.execute2(
            plan, watch,
            lambda t, i, c: {"ack_ref": "x",
                             "token": "secret-marker-value"})
        self.assertEqual(bad_ack["status"], "failed")
        self.assertEqual(bad_ack["error_kind"],
                         "ack_shape_invalid")
        self.assertNotIn("secret-marker-value",
                         json.dumps(bad_ack))

    def test_dedupe_cooldown_and_tampered_previous(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack")
        dup = self.plan2(watch, previous=receipt, now=20000.0)
        self.assertEqual(dup["error_kind"], "duplicate_delivery")
        changed = self.audit_watch_changed()
        cooled = self.plan2(changed, previous=receipt,
                            now=11000.0)
        self.assertEqual(cooled["error_kind"],
                         "delivery_cooldown_active")
        later = self.plan2(changed, previous=receipt,
                           now=20000.0)
        self.assertTrue(later["ok"], later)
        forged = dict(receipt, token="secret-marker-value")
        out = self.plan2(changed, previous=forged, now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value", json.dumps(out))

    def test_caps_authorize_channel_and_status_gate(self):
        watch = self.audit_watch_alert()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False), "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(recipient_ref=""), "recipient_ref_invalid"),
                (dict(chunk_chars=15), "chunk_cap_below_minimum"),
                (dict(chunk_chars=1001), "chunk_cap_exceeded"),
                (dict(chunk_chars=True), "chunk_chars_not_int"),
                (dict(cooldown_s=-1), "cooldown_negative"),
                (dict(cooldown_s=90000), "cooldown_cap_exceeded"),
                (dict(deliver_statuses=("loud",)),
                 "deliver_statuses_invalid"),
                (dict(deliver_statuses=()),
                 "deliver_statuses_invalid")]:
            out = self.plan2(watch, **overrides)
            self.assertEqual(out["error_kind"], kind, overrides)
            self.assertFalse(out["external_send_performed"])
        quiet = self.audit_watch_quiet()
        out = self.plan2(quiet)
        self.assertEqual(
            out["error_kind"],
            "audit_watch_status_not_deliverable")
        planned = self.plan2(quiet, deliver_statuses=("quiet",))
        self.assertTrue(planned["ok"], planned)

    def test_tampered_audit_watch_refused_no_echo(self):
        watch = self.audit_watch_alert()
        for mutate in (
                lambda w: w.update(status="quiet", ok=True),
                lambda w: w.update(events=[]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(token="secret-marker-value"),
                lambda w: w["current_audit"].update(
                    findings=[], status="clean", ok=True),
                lambda w: w.update(thresholds={
                    "max_tampered": 64,
                    "require_host_acknowledged": False})):
            forged = copy.deepcopy(watch)
            mutate(forged)
            out = self.plan2(forged)
            self.assertEqual(
                out["error_kind"],
                "audit_watch_receipt_tampered")
            self.assertNotIn("secret-marker-value",
                             json.dumps(out))
            self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_digest(forged), "")

    def test_verify_plan_and_receipt_tamper_matrix(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack")
        for mutate in (
                lambda p: p.update(event_count=0),
                lambda p: p.update(fixed=True),
                lambda p: p.update(proof_level="live"),
                lambda p: p.update(channel="sms"),
                lambda p: p.update(extra_key="secret-marker"),
                lambda p: p["chunks"][0].update(text="softened")):
            forged = copy.deepcopy(plan)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker", json.dumps(checked))
            out = self.execute2(forged, watch,
                                lambda t, i, c: "ack")
            self.assertEqual(out["error_kind"], "plan_tampered")
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(acknowledged_chunks=0),
                lambda r: r.update(fixed=True),
                lambda r: r.update(extra_key="secret-marker")):
            forged = dict(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker", json.dumps(checked))

    def test_changed_watch_delivery_digest_closed(self):
        watch = self.audit_watch_changed()
        self.assertEqual(watch["status"], "changed")
        plan = self.plan2(watch)
        self.assertTrue(plan["ok"], plan)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_digest(watch)
        self.assertIn("host_acknowledged_gained", digest)
        self.assertNotIn("ops-secret", digest)
        receipt = self.execute2(
            plan, watch, lambda t, i, c: {"ack_ref": "ack-x"})
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertFalse(receipt["resolved"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR225/PR226 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Fixtures mirror the delivery-audit suite.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain2(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def execute2(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def test_clean_host_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.chain2()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["resolved"])
        self.assertFalse(audit["external_send_performed"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["host_acknowledged"], 1)
        self.assertEqual(
            audit["acknowledged_chunks_total"],
            plan["chunk_count"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, [receipt], plan, watch)["ok"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertEqual(out["events"], ["baseline"])
        self.assertFalse(out["fixed"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(out, None, [receipt], plan,
                         watch)["ok"])

    def test_fixture_only_never_live_never_host(self):
        watch, plan, _r = self.chain2()
        fixture = self.execute2(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(fixture["status"],
                         "fixture_delivered")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertEqual(audit["fixture_delivered"], 1)
        self.assertEqual(audit["host_acknowledged"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [fixture], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("host_acknowledged_missing",
                      out["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [fixture], plan, watch,
            require_host_acknowledged=False)
        self.assertNotEqual(relaxed["status"], "alert")

    def test_tampered_receipt_critical_no_echo(self):
        watch, plan, receipt = self.chain2()
        forged = dict(receipt, fixed=True,
                      token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertIn("ack_claimed_fixed", audit["findings"])
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertEqual(audit["tampered"], 1)
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [forged], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("critical_finding_present",
                      out["events"])
        self.assertIn("tampered_threshold_exceeded",
                      out["events"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_duplicate_cooldown_and_ack_replay(self):
        watch, plan, receipt = self.chain2()
        again = self.execute2(
            plan, watch, lambda t, i, c: "ack",
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, again], plan, watch)
        for finding in (
                "duplicate_host_acknowledged_delivery",
                "duplicate_ack_hash_set",
                "multiple_host_attempts",
                "cooldown_violation"):
            self.assertIn(finding, audit["findings"])
            self.assertIn(finding,
                          audit["critical_findings"]
                          if finding !=
                          "multiple_host_attempts"
                          else audit["findings"])
        same = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      same["findings"])

    def test_partial_chunk_gap_host_and_fixture(self):
        watch, plan, _r = self.chain2()
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-marker")
            return "ack-0"

        partial = self.execute2(plan, watch, sender)
        self.assertEqual(partial["status"], "partial")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        self.assertIn("partial_delivery_present",
                      audit["findings"])
        self.assertIn("acknowledged_chunk_gap",
                      audit["findings"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        fixture_partial = self.execute2(
            plan, watch, sender, kind="fixture")
        self.assertEqual(fixture_partial["status"],
                         "fixture_partial")
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture_partial], plan, watch)
        self.assertIn("acknowledged_chunk_gap",
                      audit2["findings"])
        self.assertNotIn("partial_delivery_present",
                         audit2["findings"])

    def test_caps_and_refusals_named_never_clamped(self):
        watch, plan, receipt = self.chain2()
        self.assertEqual(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit("nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        forged_plan = dict(plan, fixed=True)
        self.assertEqual(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], forged_plan,
                  watch)["error_kind"], "plan_tampered")
        for overrides, kind in [
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded")]:
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                        **overrides)
            self.assertEqual(out["error_kind"], kind,
                             overrides)
            self.assertFalse(out["external_send_performed"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_verify_tamper_matrix_no_echo(self):
        watch, plan, receipt = self.chain2()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(status="attention",
                                   ok=False),
                lambda a: a.update(fixed=True),
                lambda a: a.update(host_acknowledged=0),
                lambda a: a.update(extra_key="secret-marker")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
                forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        for mutate in (
                lambda w: w.update(status="alert", ok=False),
                lambda w: w.update(events=[]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(extra_key="secret-marker"),
                lambda w: w["current_audit"].update(
                    findings=[], status="clean", ok=True,
                    host_acknowledged=99)):
            forged = copy.deepcopy(out)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
                forged, None, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_watch_changed_resolved_and_critical_cleared(self):
        watch, plan, receipt = self.chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        self.assertEqual(prev["status"], "attention")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        self.assertIn("host_acknowledged_gained",
                      out["events"])
        self.assertIn("resolved_finding", out["events"])
        self.assertIn("no_host_acknowledged_delivery",
                      out["resolved_findings"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(out, prev, [receipt], plan,
                         watch)["ok"])
        forged = dict(receipt, fixed=True)
        prev_critical = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertTrue(prev_critical["critical_findings"])
        cleared = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev_critical, [receipt], plan,
                        watch)
        self.assertIn("critical_finding_cleared",
                      cleared["events"])
        self.assertNotIn("critical_finding_present",
                         cleared["events"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(out["current_audit"], [receipt],
                      plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertEqual(quiet["events"], ["no_change"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR245/PR246 audit-watch.

    Mirrored verbatim in the sibling organ's suite.
    Fixtures mirror the delivery-audit suite.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)

    def test_plan_host_execute_verify_not_fixed(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        self.assertTrue(plan["ok"], plan)
        self.assertEqual(plan["status"], "planned")
        self.assertFalse(plan["fixed"])
        self.assertFalse(plan["external_send_performed"])
        self.assertEqual(plan["proof_level"], "encoded")
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertIn("not fixed", _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack-ref")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-ref", json.dumps(receipt))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])

    def test_fixture_labelled_never_live(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"], "fixture_delivered")
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True, fixed=True)
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
        self.assertFalse(checked["ok"])

    def test_partial_failed_and_ack_shape_no_echo(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-marker")
            return "ack-0"

        partial = self.execute2(plan, watch, sender)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["error_kind"], "sender_raised")
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(partial, plan, watch)["ok"])
        bad_ack = self.execute2(
            plan, watch,
            lambda t, i, c: {"ack_ref": "x",
                             "token": "secret-marker-value"})
        self.assertEqual(bad_ack["status"], "failed")
        self.assertEqual(bad_ack["error_kind"],
                         "ack_shape_invalid")
        self.assertNotIn("secret-marker-value",
                         json.dumps(bad_ack))

    def test_dedupe_cooldown_and_tampered_previous(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack")
        dup = self.plan2(watch, previous=receipt, now=20000.0)
        self.assertEqual(dup["error_kind"], "duplicate_delivery")
        changed = self.audit_watch_changed()
        cooled = self.plan2(changed, previous=receipt,
                            now=11000.0)
        self.assertEqual(cooled["error_kind"],
                         "delivery_cooldown_active")
        later = self.plan2(changed, previous=receipt,
                           now=20000.0)
        self.assertTrue(later["ok"], later)
        forged = dict(receipt, token="secret-marker-value")
        out = self.plan2(changed, previous=forged, now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value", json.dumps(out))

    def test_caps_authorize_channel_and_status_gate(self):
        watch = self.audit_watch_alert()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False), "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(recipient_ref=""), "recipient_ref_invalid"),
                (dict(chunk_chars=15), "chunk_cap_below_minimum"),
                (dict(chunk_chars=1001), "chunk_cap_exceeded"),
                (dict(chunk_chars=True), "chunk_chars_not_int"),
                (dict(cooldown_s=-1), "cooldown_negative"),
                (dict(cooldown_s=90000), "cooldown_cap_exceeded"),
                (dict(deliver_statuses=("loud",)),
                 "deliver_statuses_invalid"),
                (dict(deliver_statuses=()),
                 "deliver_statuses_invalid")]:
            out = self.plan2(watch, **overrides)
            self.assertEqual(out["error_kind"], kind, overrides)
            self.assertFalse(out["external_send_performed"])
        quiet = self.audit_watch_quiet()
        out = self.plan2(quiet)
        self.assertEqual(
            out["error_kind"],
            "audit_watch_status_not_deliverable")
        planned = self.plan2(quiet, deliver_statuses=("quiet",))
        self.assertTrue(planned["ok"], planned)

    def test_tampered_audit_watch_refused_no_echo(self):
        watch = self.audit_watch_alert()
        for mutate in (
                lambda w: w.update(status="quiet", ok=True),
                lambda w: w.update(events=[]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(token="secret-marker-value"),
                lambda w: w["current_audit"].update(
                    findings=[], status="clean", ok=True),
                lambda w: w.update(thresholds={
                    "max_tampered": 64,
                    "require_host_acknowledged": False})):
            forged = copy.deepcopy(watch)
            mutate(forged)
            out = self.plan2(forged)
            self.assertEqual(
                out["error_kind"],
                "audit_watch_receipt_tampered")
            self.assertNotIn("secret-marker-value",
                             json.dumps(out))
            self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged), "")

    def test_verify_plan_and_receipt_tamper_matrix(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute2(plan, watch,
                                lambda t, i, c: "ack")
        for mutate in (
                lambda p: p.update(event_count=0),
                lambda p: p.update(fixed=True),
                lambda p: p.update(proof_level="live"),
                lambda p: p.update(channel="sms"),
                lambda p: p.update(extra_key="secret-marker"),
                lambda p: p["chunks"][0].update(text="softened")):
            forged = copy.deepcopy(plan)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker", json.dumps(checked))
            out = self.execute2(forged, watch,
                                lambda t, i, c: "ack")
            self.assertEqual(out["error_kind"], "plan_tampered")
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(acknowledged_chunks=0),
                lambda r: r.update(fixed=True),
                lambda r: r.update(extra_key="secret-marker")):
            forged = dict(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker", json.dumps(checked))

    def test_changed_watch_delivery_digest_closed(self):
        watch = self.audit_watch_changed()
        self.assertEqual(watch["status"], "changed")
        plan = self.plan2(watch)
        self.assertTrue(plan["ok"], plan)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
        self.assertIn("host_acknowledged_gained", digest)
        self.assertNotIn("ops-secret", digest)
        receipt = self.execute2(
            plan, watch, lambda t, i, c: {"ack_ref": "ack-x"})
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertFalse(receipt["resolved"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR259/PR260 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Fixtures mirror the delivery-audit suite.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_host_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.chain3()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["resolved"])
        self.assertFalse(audit["external_send_performed"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["host_acknowledged"], 1)
        self.assertEqual(
            audit["acknowledged_chunks_total"],
            plan["chunk_count"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(audit, [receipt], plan, watch)["ok"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertEqual(out["events"], ["baseline"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["resolved"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(out, None, [receipt], plan,
                         watch)["ok"])

    def test_fixture_only_never_live_never_host(self):
        watch, plan, _r = self.chain3()
        fixture = self.execute3(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(fixture["status"],
                         "fixture_delivered")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertEqual(audit["fixture_delivered"], 1)
        self.assertEqual(audit["host_acknowledged"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [fixture], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("host_acknowledged_missing",
                      out["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [fixture], plan, watch,
            require_host_acknowledged=False)
        self.assertNotEqual(relaxed["status"], "alert")

    def test_tampered_receipt_critical_no_echo(self):
        watch, plan, receipt = self.chain3()
        forged = dict(receipt, fixed=True,
                      token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertIn("ack_claimed_fixed", audit["findings"])
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertEqual(audit["tampered"], 1)
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [forged], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("critical_finding_present",
                      out["events"])
        self.assertIn("tampered_threshold_exceeded",
                      out["events"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_duplicate_cooldown_and_ack_replay(self):
        watch, plan, receipt = self.chain3()
        again = self.execute3(
            plan, watch, lambda t, i, c: "ack",
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, again], plan, watch)
        for finding in (
                "duplicate_host_acknowledged_delivery",
                "duplicate_ack_hash_set",
                "multiple_host_attempts",
                "cooldown_violation"):
            self.assertIn(finding, audit["findings"])
            self.assertIn(finding,
                          audit["critical_findings"]
                          if finding !=
                          "multiple_host_attempts"
                          else audit["findings"])
        same = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      same["findings"])

    def test_partial_chunk_gap_host_and_fixture(self):
        watch, plan, _r = self.chain3()
        self.assertGreater(plan["chunk_count"], 1)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom-secret-marker")
            return "ack-0"

        partial = self.execute3(plan, watch, sender)
        self.assertEqual(partial["status"], "partial")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        self.assertIn("partial_delivery_present",
                      audit["findings"])
        self.assertIn("acknowledged_chunk_gap",
                      audit["findings"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        fixture_partial = self.execute3(
            plan, watch, sender, kind="fixture")
        self.assertEqual(fixture_partial["status"],
                         "fixture_partial")
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture_partial], plan, watch)
        self.assertIn("acknowledged_chunk_gap",
                      audit2["findings"])
        self.assertNotIn("partial_delivery_present",
                         audit2["findings"])

    def test_caps_and_refusals_named_never_clamped(self):
        watch, plan, receipt = self.chain3()
        self.assertEqual(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit("nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        forged_plan = dict(plan, fixed=True)
        self.assertEqual(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], forged_plan,
                  watch)["error_kind"], "plan_tampered")
        for overrides, kind in [
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded")]:
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                        **overrides)
            self.assertEqual(out["error_kind"], kind,
                             overrides)
            self.assertFalse(out["external_send_performed"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_verify_tamper_matrix_no_echo(self):
        watch, plan, receipt = self.chain3()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(status="attention",
                                   ok=False),
                lambda a: a.update(fixed=True),
                lambda a: a.update(host_acknowledged=0),
                lambda a: a.update(extra_key="secret-marker")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
                forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        for mutate in (
                lambda w: w.update(status="alert", ok=False),
                lambda w: w.update(events=[]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(extra_key="secret-marker"),
                lambda w: w["current_audit"].update(
                    findings=[], status="clean", ok=True,
                    host_acknowledged=99)):
            forged = copy.deepcopy(out)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
                forged, None, [receipt], plan, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_watch_changed_resolved_and_critical_cleared(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        self.assertEqual(prev["status"], "attention")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        self.assertIn("host_acknowledged_gained",
                      out["events"])
        self.assertIn("resolved_finding", out["events"])
        self.assertIn("no_host_acknowledged_delivery",
                      out["resolved_findings"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(out, prev, [receipt], plan,
                         watch)["ok"])
        forged = dict(receipt, fixed=True)
        prev_critical = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertTrue(prev_critical["critical_findings"])
        cleared = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev_critical, [receipt], plan,
                        watch)
        self.assertIn("critical_finding_cleared",
                      cleared["events"])
        self.assertNotIn("critical_finding_present",
                         cleared["events"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(out["current_audit"], [receipt],
                      plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertEqual(quiet["events"], ["no_change"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR276/PR278 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, bounded retry/dead-letter,
    fixture never live, ack never fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["fixed"])
        self.assertFalse(plan["external_send_performed"])
        self.assertEqual(plan["max_attempts"], 3)
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertFalse(receipt["fixed"])
        self.assertFalse(receipt["resolved"])
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"])
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_never_live_never_host(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered")
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])

    def test_strict_bool_and_caps_refuse_named(self):
        watch = self.audit_watch2_alert()
        for overrides, kind in [
                (dict(authorize=1), "authorize_must_be_bool"),
                (dict(authorize=False),
                 "delivery_not_authorized"),
                (dict(channel="sms"), "unknown_channel"),
                (dict(chunk_chars=15),
                 "chunk_cap_below_minimum"),
                (dict(chunk_chars=1001), "chunk_cap_exceeded"),
                (dict(max_attempts=True),
                 "max_attempts_not_int"),
                (dict(max_attempts=0),
                 "max_attempts_below_minimum"),
                (dict(max_attempts=4),
                 "max_attempts_cap_exceeded"),
                (dict(cooldown_s=86401),
                 "cooldown_cap_exceeded"),
                (dict(recipient_ref=""),
                 "recipient_ref_invalid")]:
            out = self.plan3(watch, **overrides)
            self.assertEqual(out["error_kind"], kind,
                             overrides)
            self.assertFalse(out["external_send_performed"])
        plan = self.plan3(watch)
        out = self.execute4(plan, watch, None)
        self.assertEqual(out["error_kind"],
                         "sender_not_callable")
        out = self.execute4(plan, watch,
                            lambda t, i, c: "ack",
                            authorize=1)
        self.assertEqual(out["error_kind"],
                         "authorize_must_be_bool")

    def test_tamper_dedupe_cooldown_no_echo(self):
        watch = self.audit_watch2_alert()
        forged = dict(watch, fixed=True,
                      token="secret-marker-value")
        out = self.plan3(forged)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        dup = self.plan3(watch, previous=receipt)
        self.assertEqual(dup["error_kind"],
                         "duplicate_delivery")
        changed = self.audit_watch2_changed()
        cool = self.plan3(changed, previous=receipt,
                          now=10100.0)
        self.assertEqual(cool["error_kind"],
                         "delivery_cooldown_active")
        forged_prev = dict(receipt,
                           token="secret-marker-value")
        out = self.plan3(changed, previous=forged_prev,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_then_ack(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch, chunk_chars=1000,
                          max_attempts=3)
        self.assertEqual(plan["chunk_count"], 1)
        calls = [0]

        def flaky(text, index, count):
            calls[0] += 1
            if calls[0] < 3:
                raise RuntimeError("boom-secret-marker")
            return "ack"

        receipt = self.execute4(plan, watch, flaky)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"], 3)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])

    def test_dead_letter_after_retry_exhausted(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch, chunk_chars=1000,
                          max_attempts=2)

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        receipt = self.execute4(plan, watch, always_fail)
        self.assertEqual(receipt["status"], "failed")
        self.assertEqual(receipt["attempts_total"], 2)
        self.assertEqual(receipt["dead_letter_chunks"], [0])
        self.assertEqual(receipt["error_kind"],
                         "sender_raised")
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))
        self.assertTrue(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(receipt, plan, watch)["ok"])
        fixture = self.execute4(plan, watch, always_fail,
                                kind="fixture")
        self.assertEqual(fixture["status"],
                         "fixture_failed")
        self.assertFalse(fixture["external_send_performed"])

    def test_verify_tamper_matrix_no_echo(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        for mutate in (
                lambda p: p.update(max_attempts=99),
                lambda p: p.update(fixed=True),
                lambda p: p.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(plan)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, watch)
            self.assertFalse(checked["ok"])
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        for mutate in (
                lambda r: r.update(dead_letter_chunks=[0]),
                lambda r: r.update(attempts_total=999),
                lambda r: r.update(max_attempts=1),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
                forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_quiet_not_deliverable_by_default(self):
        watch = self.audit_watch2_quiet()
        out = self.plan3(watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_status_not_deliverable")
        plan = self.plan3(
            watch, deliver_statuses=("quiet",))
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged")
        self.assertFalse(receipt["fixed"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR292/PR293 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-chain/envelope recomputation, dead-letter
    completeness, dedupe/cooldown/ack-replay,
    fixture-as-live/ack-as-fixed critical, receipt-
    only, fixture never live, ack never fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_baseline_not_fixed(self):
        watch, plan, receipt = self.clean_chain()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["host_acknowledged"], 1)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["max_attempts"], 3)
        self.assertEqual(audit["attempts_total"],
                         plan["chunk_count"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertEqual(out["events"], ["baseline"])
        self.assertFalse(out["fixed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            out, None, [receipt], plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("dead_letter_present",
                      spec["watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_only_and_fixture_claimed_live(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention")
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("host_acknowledged_missing",
                      out["events"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit2["critical_findings"])
        self.assertIn("receipt_tampered", audit2["findings"])

    def test_ack_claimed_fixed_and_secret_no_echo(self):
        watch, plan, receipt = self.clean_chain()
        forged = dict(receipt, fixed=True,
                      token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [forged], plan, watch)
        self.assertEqual(out["status"], "alert")
        self.assertIn("critical_finding_present",
                      out["events"])
        self.assertIn("tampered_threshold_exceeded",
                      out["events"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_duplicate_ack_replay_cooldown(self):
        watch, plan, receipt = self.clean_chain()
        second = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        for finding in (
                "duplicate_host_acknowledged_delivery",
                "duplicate_ack_hash_set",
                "multiple_host_attempts",
                "cooldown_violation"):
            self.assertIn(finding, audit["findings"], audit)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])

    def test_partial_dead_letter_completeness(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def flaky(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        receipt = self.execute4(plan, watch, flaky)
        self.assertEqual(receipt["status"], "partial", receipt)
        self.assertEqual(receipt["dead_letter_chunks"], [1])
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        for finding in ("partial_delivery_present",
                        "acknowledged_chunk_gap",
                        "dead_letter_present",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"], audit)
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_host_acknowledged=False,
            require_no_dead_letter=False)
        self.assertNotEqual(relaxed["status"], "alert",
                            relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])

    def test_caps_and_thresholds_refuse_named(self):
        watch, plan, receipt = self.clean_chain()
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        forged_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], forged_plan, watch)["error_kind"],
            "plan_tampered")
        for kwargs, kind in [
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded")]:
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_verify_tamper_matrix_no_echo(self):
        watch, plan, receipt = self.clean_chain()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        for mutate in (
                lambda a: a.update(findings=["receipt_tampered"]),
                lambda a: a.update(status="attention"),
                lambda a: a.update(fixed=True),
                lambda a: a.update(
                    dead_letter_chunks_total=9),
                lambda a: a.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(audit)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
                forged, [receipt], plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        for mutate in (
                lambda w: w.update(status="alert"),
                lambda w: w.update(events=["no_change"]),
                lambda w: w.update(fixed=True),
                lambda w: w.update(
                    thresholds={"max_tampered": 0}),
                lambda w: w.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(out)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
                forged, None, [receipt], plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))
        tampered_prev = dict(audit,
                             token="secret-marker-value")
        out2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(tampered_prev, [receipt], plan, watch)
        self.assertEqual(out2["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out2))

    def test_changed_resolved_findings_watch(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        self.assertEqual(prev["status"], "attention")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        self.assertIn("resolved_finding", out["events"])
        self.assertIn("host_acknowledged_gained",
                      out["events"])
        self.assertIn("no_host_acknowledged_delivery",
                      out["resolved_findings"])
        self.assertFalse(out["fixed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            out, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(out["current_audit"], [receipt],
                          plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertEqual(quiet["events"], ["no_change"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR307/PR308 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    sealed spec/thresholds, dedupe/cooldown,
    bounded retry/dead-letter, receipt-only,
    fixture never live, ack never fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch3_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan4(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan4(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan4(watch)
        self.assertEqual(self.execute5(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute5(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute5(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute5(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan4(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch3_changed()
        self.assertEqual(self.plan4(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan4(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute5(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute5(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch3_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan4(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan4(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute5(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch3_changed()
        plan = self.plan4(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch3_quiet()
        self.assertEqual(self.plan4(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan4(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertNotIn("ops-secret", digest)



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR322/PR324 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-chain/envelope recomputation, ack/nack/
    partial/dead-letter/retry completeness, dedupe/
    cooldown/ack-replay, fixture-as-live and ack-as-
    fixed critical, secret refusal no echo, caps
    refuse named, sealed thresholds incl.
    require_no_retry_attempts, receipt-only.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch)
        fixture = self.execute5(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain()
        second = self.execute5(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute5(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute5(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute5(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute5(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch3_changed()
        other_plan = self.plan4(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Audit-watch delivery over PR338/PR339 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    sealed spec/thresholds incl.
    require_no_retry_attempts re-derived in
    audit-watch intact/digest/spec, dedupe/
    cooldown, bounded retry/dead-letter,
    receipt-only, fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain2()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch)
        fixture = self.execute6(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain2()
        fixture2 = self.execute6(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain2()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain2()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain2()
        second = self.execute6(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute6(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute6(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute6(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute6(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch4_changed()
        other_plan = self.plan5(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR338/PR339 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    sealed spec/thresholds incl.
    require_no_retry_attempts re-derived in
    audit-watch intact/digest/spec, dedupe/
    cooldown, bounded retry/dead-letter,
    receipt-only, fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch5_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan6(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan6(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan6(watch)
        self.assertEqual(self.execute7(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute7(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute7(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute7(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan6(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch5_changed()
        self.assertEqual(self.plan6(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan6(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute7(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute7(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch5_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan6(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan6(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute7(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch5_changed()
        plan = self.plan6(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch5_quiet()
        self.assertEqual(self.plan6(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan6(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)




class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR392/PR393 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-chain/envelope recomputation vs hash-
    verified watch + sealed spec/plan, ack/nack/
    partial/dead-letter completeness incl. new
    nack_present + require_no_nack_delivery,
    dedupe/cooldown/ack-replay, fixture-as-live
    and ack-as-fixed critical, secret refusal no
    echo, caps refuse named, closed findings/
    events, hash receipt + verify re-derives,
    receipt-only, fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain3()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["nack_receipts_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch)
        fixture = self.execute7(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain3()
        fixture2 = self.execute7(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain3()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain3()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain3()
        second = self.execute7(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute7(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute7(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "nack_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertEqual(audit["nack_receipts_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        self.assertIn("nack_present", out["events"])
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute7(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute7(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch5_changed()
        other_plan = self.plan6(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(require_no_nack_delivery=1),
                 "require_no_nack_delivery_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present", spec["findings"])
        self.assertIn("nack_present",
                      spec["watch_events"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR410/PR411 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    hash-verified audit-watch + previous, sealed
    spec/thresholds incl. require_no_nack_delivery
    and nack_present re-derived, dedupe/cooldown
    named refusals, bounded retry/dead-letter,
    masked/hashed, secret refusal no echo, closed
    findings/events, hash receipt + verify
    re-derives, receipt-only, fixture != live,
    ack/watch/cleared != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch6_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan7(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan7(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan7(watch)
        self.assertEqual(self.execute8(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute8(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute8(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute8(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan7(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch6_changed()
        self.assertEqual(self.plan7(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan7(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute8(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute8(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch6_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan7(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan7(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute8(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch6_changed()
        plan = self.plan7(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch6_quiet()
        self.assertEqual(self.plan7(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan7(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR450 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    hash-verified audit-watch + previous, sealed
    spec/thresholds incl. require_no_partial_delivery
    and partial_present/partial_receipts_total
    re-derived, dedupe/cooldown named refusals,
    bounded retry/dead-letter, masked/hashed,
    secret refusal no echo, closed findings/events,
    hash receipt + verify re-derives, receipt-only,
    fixture != live, ack/watch/cleared != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present",
                      spec["audit_findings"])
        self.assertIn("partial_present",
                      spec["audit_watch_events"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch7_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan8(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan8(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan8(watch)
        self.assertEqual(self.execute9(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute9(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute9(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute9(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan8(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch7_changed()
        self.assertEqual(self.plan8(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan8(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute9(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute9(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch7_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan8(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan8(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute9(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch7_changed()
        plan = self.plan8(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch7_quiet()
        self.assertEqual(self.plan8(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan8(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("require_no_partial_delivery:",
                      digest)
        self.assertIn("partial_receipts_total:", digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR464 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Read-only hash recomputation, completeness incl.
    retry_exhausted_present/
    retry_exhausted_receipts_total and sealed
    strict-bool require_no_retry_exhausted_delivery
    (partial fields likewise still carried),
    dedupe/cooldown/ack-replay, fixture-as-live/
    ack-as-fixed critical, secret refusal no echo,
    caps refuse named, closed findings/events,
    verify re-derives, receipt-only, library-only
    sealed spec, fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain5()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["nack_receipts_total"], 0)
        self.assertEqual(
            audit["partial_receipts_total"], 0)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch)
        fixture = self.execute9(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain5()
        fixture2 = self.execute9(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain5()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain5()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain5()
        second = self.execute9(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute9(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute9(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "partial_present",
                        "retry_exhausted_present",
                        "nack_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertEqual(audit["nack_receipts_total"], 1)
        self.assertEqual(
            audit["partial_receipts_total"], 1)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        self.assertIn("nack_present", out["events"])
        self.assertIn("partial_present", out["events"])
        self.assertIn("retry_exhausted_present",
                      out["events"])
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute9(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute9(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch7_changed()
        other_plan = self.plan8(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(require_no_nack_delivery=1),
                 "require_no_nack_delivery_must_be_bool"),
                (dict(require_no_partial_delivery=1),
                 "require_no_partial_delivery_must_be_bool"),
                (dict(
                    require_no_retry_exhausted_delivery=1),
                 "require_no_retry_exhausted_delivery_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present", spec["findings"])
        self.assertIn("nack_present",
                      spec["watch_events"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present", spec["findings"])
        self.assertIn("partial_present",
                      spec["watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["findings"])
        self.assertIn("retry_exhausted_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR524 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Read-only hash recomputation, completeness incl.
    cooldown_violation_present/
    cooldown_violation_pairs_total and sealed
    strict-bool require_no_cooldown_violation_delivery
    (nack/partial/retry_exhausted still carried;
    suppression never receipt-claimed),
    dedupe/cooldown/ack-replay, fixture-as-live/
    ack-as-fixed critical, secret refusal no echo,
    caps refuse named, closed findings/events,
    verify re-derives, receipt-only, library-only
    sealed spec, fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain6()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["nack_receipts_total"], 0)
        self.assertEqual(
            audit["partial_receipts_total"], 0)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 0)
        self.assertEqual(
            audit["cooldown_violation_pairs_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch)
        fixture = self.execute10(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain6()
        fixture2 = self.execute10(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain6()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain6()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain6()
        second = self.execute10(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute10(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        self.assertIn("cooldown_violation_present",
                      audit["findings"])
        self.assertEqual(
            audit["cooldown_violation_pairs_total"], 1)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute10(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "partial_present",
                        "retry_exhausted_present",
                        "nack_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertEqual(audit["nack_receipts_total"], 1)
        self.assertEqual(
            audit["partial_receipts_total"], 1)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        self.assertIn("nack_present", out["events"])
        self.assertIn("partial_present", out["events"])
        self.assertIn("retry_exhausted_present",
                      out["events"])
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertNotIn("cooldown_violation_present",
                         out["events"])
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute10(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute10(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch8_changed()
        other_plan = self.plan9(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(require_no_nack_delivery=1),
                 "require_no_nack_delivery_must_be_bool"),
                (dict(require_no_partial_delivery=1),
                 "require_no_partial_delivery_must_be_bool"),
                (dict(
                    require_no_retry_exhausted_delivery=1),
                 "require_no_retry_exhausted_delivery_must_be_bool"),
                (dict(
                    require_no_cooldown_violation_delivery=1),
                 "require_no_cooldown_violation_delivery_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present", spec["findings"])
        self.assertIn("nack_present",
                      spec["watch_events"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present", spec["findings"])
        self.assertIn("partial_present",
                      spec["watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["findings"])
        self.assertIn("retry_exhausted_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["findings"])
        self.assertIn("cooldown_violation_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR565 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    hash-verified audit-watch + previous receipt
    (tamper refused, sender not called),
    dedupe/cooldown named refusals, bounded
    retry/dead-letter, hashed targets, secret
    refusal no echo, closed findings/events, hash
    receipt + verify re-derives, receipt-only,
    library-only sealed spec (verify/spec GET
    pure-read, delivery POST-only, HTTP/plain
    sender_not_injected). Carries nack/partial/
    retry_exhausted/cooldown_violation re-derived
    (unknown never zero-filled; suppression never
    receipt-claimed). New delta: ack_replay_present
    sealed in plan+receipt core with strict-bool
    require_no_ack_replay_delivery, re-derived only
    from verified duplicate-ack findings (no total
    sealed upstream, none claimed). Fixture != live,
    ack/watch/cleared != fixed, unkeyed sha256 =
    consistency not authenticity.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["ack_replay_present"])
        self.assertTrue(
            plan["require_no_ack_replay_delivery"])
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertFalse(receipt["ack_replay_present"])
        self.assertTrue(
            receipt["require_no_ack_replay_delivery"])
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present",
                      spec["audit_findings"])
        self.assertIn("partial_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_findings"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_findings"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["delivery_guards"])
        self.assertIn("duplicate_ack_hash_set",
                      spec["ack_replay_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            spec["ack_replay_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch9_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan10(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan10(
            watch,
            require_no_ack_replay_delivery=1)["error_kind"],
            "require_no_ack_replay_delivery_must_be_bool")
        self.assertEqual(self.plan10(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan10(watch)
        self.assertEqual(self.execute11(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute11(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute11(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute11(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan10(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch9_changed()
        self.assertEqual(self.plan10(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan10(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        replay = self.audit_watch9_ack_replay()
        self.assertEqual(self.plan10(
            replay)["error_kind"],
            "ack_replay_delivery_refused")
        allowed = self.plan10(
            replay, chunk_chars=256,
            require_no_ack_replay_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(allowed["ack_replay_present"])
        self.assertFalse(
            allowed["require_no_ack_replay_delivery"])
        replay_receipt = self.execute11(
            allowed, replay, lambda t, i, c: "ack-%d" % i)
        self.assertTrue(
            replay_receipt["ack_replay_present"])
        forged = dict(allowed, ack_replay_present=False)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, replay)["ok"])

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, chunk_chars=160,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute11(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute11(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch9_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan10(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan10(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute11(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch9_changed()
        plan = self.plan10(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch9_quiet()
        self.assertEqual(self.plan10(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan10(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("require_no_partial_delivery:",
                      digest)
        self.assertIn("partial_receipts_total:", digest)
        self.assertIn(
            "require_no_retry_exhausted_delivery:",
            digest)
        self.assertIn(
            "retry_exhausted_receipts_total:", digest)
        self.assertIn(
            "require_no_cooldown_violation_delivery:",
            digest)
        self.assertIn(
            "cooldown_violation_pairs_total:", digest)
        self.assertIn("ack_replay_present:", digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR581 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Read-only hash recomputation, completeness incl.
    ack_replay_present/ack_replay_receipts_total
    carried from sealed plan+receipt core and
    unattempted_chunks_present/
    unattempted_chunks_total re-derived from
    verified receipts (unknown never counted or
    zero-filled) with sealed strict-bool
    require_no_ack_replay_delivery and
    require_no_unattempted_chunks_delivery
    (nack/partial/retry_exhausted/cooldown_violation
    still carried; suppression never
    receipt-claimed), dedupe/cooldown/ack-replay,
    fixture-as-live/ack-as-fixed critical, secret
    refusal no echo, caps refuse named, closed
    findings/events, verify re-derives,
    receipt-only, library-only sealed spec,
    fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain7(self, **plan_overrides):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain7()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["nack_receipts_total"], 0)
        self.assertEqual(
            audit["partial_receipts_total"], 0)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 0)
        self.assertEqual(
            audit["cooldown_violation_pairs_total"], 0)
        self.assertFalse(audit["ack_replay_present"])
        self.assertEqual(
            audit["ack_replay_receipts_total"], 0)
        self.assertEqual(
            audit["unattempted_chunks_total"], 0)
        self.assertNotIn("unattempted_chunks_present",
                         audit["findings"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch)
        fixture = self.execute11(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain7()
        fixture2 = self.execute11(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain7()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain7()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain7()
        second = self.execute11(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute11(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        self.assertIn("cooldown_violation_present",
                      audit["findings"])
        self.assertEqual(
            audit["cooldown_violation_pairs_total"], 1)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])
        replay_watch = self.audit_watch9_ack_replay()
        replay_plan = self.plan10(
            replay_watch,
            chunk_chars=256,
            require_no_ack_replay_delivery=False)
        self.assertEqual(replay_plan["status"], "planned",
                         replay_plan)
        self.assertTrue(replay_plan["ack_replay_present"])
        replay_receipt = self.execute11(
            replay_plan, replay_watch,
            lambda t, i, c: "fresh-%d" % i)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [replay_receipt], replay_plan, replay_watch)
        self.assertTrue(audit["ack_replay_present"])
        self.assertEqual(
            audit["ack_replay_receipts_total"], 1)
        self.assertIn("ack_replay_present",
                      audit["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [replay_receipt], replay_plan,
            replay_watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("ack_replay_present",
                      alert["events"])
        self.assertIn("require_no_ack_replay_delivery",
                      alert["thresholds"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute11(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "partial_present",
                        "retry_exhausted_present",
                        "nack_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertEqual(audit["nack_receipts_total"], 1)
        self.assertEqual(
            audit["partial_receipts_total"], 1)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        self.assertIn("nack_present", out["events"])
        self.assertIn("partial_present", out["events"])
        self.assertIn("retry_exhausted_present",
                      out["events"])
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertNotIn("cooldown_violation_present",
                         out["events"])
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute11(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])
        self.assertIn("unattempted_chunks_present",
                      audit["findings"])
        self.assertEqual(
            audit["unattempted_chunks_total"],
            failed["chunk_count"] - failed["attempted_chunks"])
        self.assertGreaterEqual(
            audit["unattempted_chunks_total"], 1)
        self.assertNotIn("partial_present",
                         audit["findings"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            out, None, [failed], plan, watch)["ok"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute11(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain7()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch9_changed()
        other_plan = self.plan10(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(require_no_nack_delivery=1),
                 "require_no_nack_delivery_must_be_bool"),
                (dict(require_no_partial_delivery=1),
                 "require_no_partial_delivery_must_be_bool"),
                (dict(
                    require_no_retry_exhausted_delivery=1),
                 "require_no_retry_exhausted_delivery_must_be_bool"),
                (dict(
                    require_no_cooldown_violation_delivery=1),
                 "require_no_cooldown_violation_delivery_must_be_bool"),
                (dict(
                    require_no_ack_replay_delivery=1),
                 "require_no_ack_replay_delivery_must_be_bool"),
                (dict(
                    require_no_unattempted_chunks_delivery=1),
                 "require_no_unattempted_chunks_delivery_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present", spec["findings"])
        self.assertIn("nack_present",
                      spec["watch_events"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present", spec["findings"])
        self.assertIn("partial_present",
                      spec["watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["findings"])
        self.assertIn("retry_exhausted_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["findings"])
        self.assertIn("cooldown_violation_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("ack_replay_present",
                      spec["findings"])
        self.assertIn("ack_replay_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_ack_replay_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("unattempted_chunks_present",
                      spec["findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR597 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-verified prior/watch, injected sender
    only, strict-bool authorize, dedupe/cooldown,
    bounded retry/dead-letter, masked/hashed
    targets, secret refusal no echo, closed
    findings/events, hash receipt + verify
    re-derives, receipt-only/no external send
    unless host sender injected, library-only
    sealed spec, verify/spec GET pure-read,
    delivery POST-only, HTTP/plain
    sender_not_injected. Carries nack/partial/
    retry_exhausted/cooldown_violation/ack_replay/
    unattempted_chunks re-derived (sealed in
    plan+receipt core with strict-bool guards;
    unknown totals refuse intact, never
    zero-filled), fixture != live,
    ack/watch/cleared != fixed, unkeyed sha256 =
    consistency not authenticity.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain7(self, **plan_overrides):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch10_alert(self):
        watch, plan, _r = self.delivery_chain7()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "unattempted_chunks_total"], 0)
        return out

    def audit_watch10_changed(self):
        watch, plan, receipt = self.delivery_chain7()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch10_quiet(self):
        watch, plan, receipt = self.delivery_chain7()
        changed = self.audit_watch10_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch10_ack_replay(self):
        watch, plan, receipt = self.delivery_chain7()
        replay_receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch10_unattempted(self):
        watch, plan, _r = self.delivery_chain7()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute11(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        return out

    def plan11(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute12(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["ack_replay_present"])
        self.assertEqual(
            plan["ack_replay_receipts_total"], 0)
        self.assertTrue(
            plan["require_no_ack_replay_delivery"])
        self.assertFalse(
            plan["unattempted_chunks_present"])
        self.assertEqual(
            plan["unattempted_chunks_total"], 0)
        self.assertTrue(plan[
            "require_no_unattempted_chunks_delivery"])
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertFalse(receipt["ack_replay_present"])
        self.assertEqual(
            receipt["ack_replay_receipts_total"], 0)
        self.assertTrue(
            receipt["require_no_ack_replay_delivery"])
        self.assertFalse(
            receipt["unattempted_chunks_present"])
        self.assertEqual(
            receipt["unattempted_chunks_total"], 0)
        self.assertTrue(receipt[
            "require_no_unattempted_chunks_delivery"])
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present",
                      spec["audit_findings"])
        self.assertIn("partial_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_findings"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_findings"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["delivery_guards"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["delivery_guards"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("ack_replay_present",
                      spec["audit_findings"])
        self.assertIn("ack_replay_present",
                      spec["audit_watch_events"])
        self.assertIn("ack_replay_present",
                      spec["ack_replay_findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["audit_findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["audit_watch_events"])
        self.assertIn("unattempted_chunks_present",
                      spec["unattempted_chunks_findings"])
        self.assertIn("duplicate_ack_hash_set",
                      spec["ack_replay_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            spec["ack_replay_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch10_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan11(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan11(
            watch,
            require_no_ack_replay_delivery=1)["error_kind"],
            "require_no_ack_replay_delivery_must_be_bool")
        self.assertEqual(self.plan11(
            watch,
            require_no_unattempted_chunks_delivery=1
            )["error_kind"],
            "require_no_unattempted_chunks_delivery_must_be_bool")
        self.assertEqual(self.plan11(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan11(watch)
        self.assertEqual(self.execute12(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute12(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute12(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute12(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan11(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch10_changed()
        self.assertEqual(self.plan11(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan11(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        replay = self.audit_watch10_ack_replay()
        self.assertEqual(self.plan11(
            replay)["error_kind"],
            "ack_replay_delivery_refused")
        allowed = self.plan11(
            replay, chunk_chars=256,
            require_no_ack_replay_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(allowed["ack_replay_present"])
        self.assertFalse(
            allowed["require_no_ack_replay_delivery"])
        replay_receipt = self.execute12(
            allowed, replay, lambda t, i, c: "ack-%d" % i)
        self.assertTrue(
            replay_receipt["ack_replay_present"])
        forged = dict(allowed, ack_replay_present=False)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, replay)["ok"])
        self.assertEqual(
            allowed["ack_replay_receipts_total"],
            replay["current_audit"][
                "ack_replay_receipts_total"])
        unattempted = self.audit_watch10_unattempted()
        self.assertEqual(self.plan11(
            unattempted)["error_kind"],
            "unattempted_chunks_delivery_refused")
        allowed = self.plan11(
            unattempted, chunk_chars=256,
            require_no_unattempted_chunks_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(
            allowed["unattempted_chunks_present"])
        self.assertEqual(
            allowed["unattempted_chunks_total"],
            unattempted["current_audit"][
                "unattempted_chunks_total"])
        self.assertGreater(
            allowed["unattempted_chunks_total"], 0)
        self.assertFalse(allowed[
            "require_no_unattempted_chunks_delivery"])
        unattempted_receipt = self.execute12(
            allowed, unattempted,
            lambda t, i, c: "ack-%d" % i)
        self.assertTrue(unattempted_receipt[
            "unattempted_chunks_present"])
        self.assertEqual(
            unattempted_receipt[
                "unattempted_chunks_total"],
            allowed["unattempted_chunks_total"])
        forged = dict(
            allowed, unattempted_chunks_present=False,
            unattempted_chunks_total=0)
        self.assertFalse(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, unattempted)["ok"])

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, chunk_chars=192,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute12(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute12(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch10_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan11(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan11(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute12(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch10_changed()
        plan = self.plan11(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute12(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch10_quiet()
        self.assertEqual(self.plan11(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan11(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("require_no_partial_delivery:",
                      digest)
        self.assertIn("partial_receipts_total:", digest)
        self.assertIn(
            "require_no_retry_exhausted_delivery:",
            digest)
        self.assertIn(
            "retry_exhausted_receipts_total:", digest)
        self.assertIn(
            "require_no_cooldown_violation_delivery:",
            digest)
        self.assertIn(
            "cooldown_violation_pairs_total:", digest)
        self.assertIn("ack_replay_present:", digest)
        self.assertIn("ack_replay_receipts_total:", digest)
        self.assertIn(
            "require_no_ack_replay_delivery:", digest)
        self.assertIn(
            "unattempted_chunks_present:", digest)
        self.assertIn("unattempted_chunks_total:", digest)
        self.assertIn(
            "require_no_unattempted_chunks_delivery:",
            digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR615 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-verified prior/watch, injected sender
    only, strict-bool authorize, dedupe/cooldown,
    bounded retry/dead-letter, masked/hashed
    targets, secret refusal no echo, closed
    findings/events, hash receipt + verify
    re-derives, receipt-only/no external send
    unless host sender injected, library-only
    sealed spec, verify/spec GET pure-read,
    delivery POST-only, HTTP/plain
    sender_not_injected. Carries nack/partial/
    retry_exhausted/cooldown_violation/ack_replay/
    unattempted_chunks re-derived (sealed in
    plan+receipt core with strict-bool guards;
    unknown totals refuse intact, never
    zero-filled), fixture != live,
    ack/watch/cleared != fixed, unkeyed sha256 =
    consistency not authenticity.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain7(self, **plan_overrides):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch10_alert(self):
        watch, plan, _r = self.delivery_chain7()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "unattempted_chunks_total"], 0)
        return out

    def audit_watch10_changed(self):
        watch, plan, receipt = self.delivery_chain7()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch10_quiet(self):
        watch, plan, receipt = self.delivery_chain7()
        changed = self.audit_watch10_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch10_ack_replay(self):
        watch, plan, receipt = self.delivery_chain7()
        replay_receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch10_unattempted(self):
        watch, plan, _r = self.delivery_chain7()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute11(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        return out

    def plan11(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute12(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain8(self, **plan_overrides):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain8()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["findings"], [], audit)
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["resolved"])
        self.assertFalse(audit["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(audit, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertTrue(out["thresholds"][
            "require_no_zero_ack_delivery"])
        self.assertFalse(out["fixed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            out, audit, [receipt], plan, watch)["ok"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True, fixed=True)
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit2["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      audit2["critical_findings"])
        self.assertFalse(audit2["fixed"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain8()
        tampered = dict(receipt, acknowledged_chunks=0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([tampered], plan, watch)
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertEqual(audit["tampered"], 1)
        secret = dict(receipt)
        secret["api_key"] = "sk-" + "live-" + "x" * 24
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([secret], plan, watch)
        self.assertIn("receipt_tampered", audit2["findings"])
        self.assertNotIn("sk-live", json.dumps(audit2))
        capped = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt] * 65, plan, watch)
        self.assertEqual(capped["status"], "refused", capped)
        self.assertEqual(capped["error_kind"],
                         "receipt_count_cap_exceeded")
        bad_plan = dict(plan, chunk_count=99)
        refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], bad_plan, watch)
        self.assertEqual(refused["status"], "refused", refused)
        self.assertEqual(refused["error_kind"], "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain8()
        replay = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        self.assertGreaterEqual(
            audit["cooldown_violation_pairs_total"], 1)
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt, replay], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("cooldown_violation_present",
                      out["events"])

    def test_zero_ack_partial_dead_letter_completeness(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute12(plan, watch, raiser)
        self.assertEqual(failed["acknowledged_chunks"], 0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("zero_ack_present", audit["findings"])
        self.assertEqual(audit["zero_ack_receipts_total"], 1)
        self.assertNotIn("partial_present", audit["findings"])
        self.assertIn("nack_present", audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])
        self.assertIn("unattempted_chunks_present",
                      audit["findings"])
        self.assertNotIn("boom-secret", json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("zero_ack_present", out["events"])
        self.assertTrue(out["thresholds"][
            "require_no_zero_ack_delivery"])
        softened = json.loads(json.dumps(audit))
        softened["zero_ack_receipts_total"] = 0
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            softened, [failed], plan, watch)["ok"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        state = {"n": 0}
        def flaky_once(text, index, count):
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("flaky")
            return "ack-%d" % index
        receipt = self.execute12(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertGreaterEqual(audit["retry_attempts_total"], 1)
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("retry_attempts_present", out["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertNotEqual(relaxed["status"], "alert", relaxed)

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain8()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        forged_prev = dict(prev, verdict="forged")
        refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(refused["status"], "refused", refused)
        for bad in (1, "true", None):
            refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                None, [receipt], plan, watch,
                require_no_zero_ack_delivery=bad)
            self.assertEqual(refused["status"], "refused", bad)
            self.assertEqual(
                refused["error_kind"],
                "require_no_zero_ack_delivery_must_be_bool")
        refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch, max_tampered=65)
        self.assertEqual(refused["error_kind"],
                         "max_tampered_cap_exceeded")
        softened = json.loads(json.dumps(out))
        softened["thresholds"][
            "require_no_zero_ack_delivery"] = False
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            softened, prev, [receipt], plan, watch)["ok"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertIn("zero_ack_present", spec["findings"])
        self.assertIn("zero_ack_present", spec["watch_events"])
        self.assertIn("require_no_zero_ack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("zero_ack_receipts_total", spec["zero_ack"])
        self.assertEqual(spec["audit_surface"], "GET pure read")
        self.assertEqual(spec["watch_surface"], "GET pure read")
        self.assertEqual(spec["delivery_surface"], "POST only")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])
        self.assertFalse(spec["fixed"])
        self.assertFalse(spec["resolved"])



if __name__ == "__main__":
    unittest.main()



if __name__ == "__main__":
    unittest.main()



if __name__ == "__main__":
    unittest.main()



if __name__ == "__main__":
    unittest.main()



class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR629 audit-watch receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-verified prior/watch, injected sender
    only, strict-bool authorize, dedupe/cooldown,
    bounded retry/dead-letter, masked/hashed
    targets, secret refusal no echo, closed
    findings/events, hash receipt + verify
    re-derives, receipt-only/no external send
    unless host sender injected, library-only
    sealed spec, verify/spec GET pure-read,
    delivery POST-only, HTTP/plain
    sender_not_injected. Carries nack/partial/
    retry_exhausted/cooldown_violation/ack_replay/
    unattempted_chunks re-derived (sealed in
    plan+receipt core with strict-bool guards;
    unknown totals refuse intact, never
    zero-filled), fixture != live,
    ack/watch/cleared != fixed, unkeyed sha256 =
    consistency not authenticity.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain7(self, **plan_overrides):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch10_alert(self):
        watch, plan, _r = self.delivery_chain7()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "unattempted_chunks_total"], 0)
        return out

    def audit_watch10_changed(self):
        watch, plan, receipt = self.delivery_chain7()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch10_quiet(self):
        watch, plan, receipt = self.delivery_chain7()
        changed = self.audit_watch10_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch10_ack_replay(self):
        watch, plan, receipt = self.delivery_chain7()
        replay_receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch10_unattempted(self):
        watch, plan, _r = self.delivery_chain7()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute11(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        return out

    def plan11(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute12(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain8(self, **plan_overrides):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def audit_watch11_alert(self):
        watch, plan, _r = self.delivery_chain8()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_zero_ack_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "zero_ack_receipts_total"], 0)
        return out

    def audit_watch11_changed(self):
        watch, plan, receipt = self.delivery_chain8()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch11_quiet(self):
        watch, plan, receipt = self.delivery_chain8()
        changed = self.audit_watch11_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch11_ack_replay(self):
        watch, plan, receipt = self.delivery_chain8()
        replay_receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch11_unattempted(self):
        watch, plan, _r = self.delivery_chain8()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute12(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        return out

    def audit_watch11_zero_ack(self):
        watch, plan, _r = self.delivery_chain8()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute12(plan, watch, raiser)
        self.assertEqual(failed["acknowledged_chunks"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("zero_ack_present",
                      out["current_audit"]["findings"])
        self.assertEqual(
            out["current_audit"]["zero_ack_receipts_total"], 1)
        self.assertIn("zero_ack_present", out["events"])
        return out

    def plan12(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute13(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["ack_replay_present"])
        self.assertEqual(
            plan["ack_replay_receipts_total"], 0)
        self.assertTrue(
            plan["require_no_ack_replay_delivery"])
        self.assertFalse(
            plan["unattempted_chunks_present"])
        self.assertEqual(
            plan["unattempted_chunks_total"], 0)
        self.assertTrue(plan[
            "require_no_unattempted_chunks_delivery"])
        self.assertFalse(plan["zero_ack_present"])
        self.assertEqual(plan["zero_ack_receipts_total"], 0)
        self.assertTrue(
            plan["require_no_zero_ack_delivery"])
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertFalse(receipt["ack_replay_present"])
        self.assertEqual(
            receipt["ack_replay_receipts_total"], 0)
        self.assertTrue(
            receipt["require_no_ack_replay_delivery"])
        self.assertFalse(
            receipt["unattempted_chunks_present"])
        self.assertEqual(
            receipt["unattempted_chunks_total"], 0)
        self.assertTrue(receipt[
            "require_no_unattempted_chunks_delivery"])
        self.assertFalse(receipt["zero_ack_present"])
        self.assertEqual(
            receipt["zero_ack_receipts_total"], 0)
        self.assertTrue(
            receipt["require_no_zero_ack_delivery"])
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present",
                      spec["audit_findings"])
        self.assertIn("partial_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_findings"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_findings"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["delivery_guards"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["delivery_guards"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("ack_replay_present",
                      spec["audit_findings"])
        self.assertIn("ack_replay_present",
                      spec["audit_watch_events"])
        self.assertIn("ack_replay_present",
                      spec["ack_replay_findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["audit_findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["audit_watch_events"])
        self.assertIn("unattempted_chunks_present",
                      spec["unattempted_chunks_findings"])
        self.assertIn("duplicate_ack_hash_set",
                      spec["ack_replay_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            spec["ack_replay_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch11_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan12(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan12(
            watch,
            require_no_ack_replay_delivery=1)["error_kind"],
            "require_no_ack_replay_delivery_must_be_bool")
        self.assertEqual(self.plan12(
            watch,
            require_no_unattempted_chunks_delivery=1
            )["error_kind"],
            "require_no_unattempted_chunks_delivery_must_be_bool")
        self.assertEqual(self.plan12(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan12(watch)
        self.assertEqual(self.execute13(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute13(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute13(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute13(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan12(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch11_changed()
        self.assertEqual(self.plan12(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan12(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        replay = self.audit_watch11_ack_replay()
        self.assertEqual(self.plan12(
            replay)["error_kind"],
            "ack_replay_delivery_refused")
        allowed = self.plan12(
            replay, chunk_chars=256,
            require_no_ack_replay_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(allowed["ack_replay_present"])
        self.assertFalse(
            allowed["require_no_ack_replay_delivery"])
        replay_receipt = self.execute13(
            allowed, replay, lambda t, i, c: "ack-%d" % i)
        self.assertTrue(
            replay_receipt["ack_replay_present"])
        forged = dict(allowed, ack_replay_present=False)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, replay)["ok"])
        self.assertEqual(
            allowed["ack_replay_receipts_total"],
            replay["current_audit"][
                "ack_replay_receipts_total"])
        unattempted = self.audit_watch11_unattempted()
        self.assertEqual(self.plan12(
            unattempted,
            require_no_zero_ack_delivery=False
            )["error_kind"],
            "unattempted_chunks_delivery_refused")
        allowed = self.plan12(
            unattempted, chunk_chars=384,
            require_no_zero_ack_delivery=False,
            require_no_unattempted_chunks_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(
            allowed["unattempted_chunks_present"])
        self.assertEqual(
            allowed["unattempted_chunks_total"],
            unattempted["current_audit"][
                "unattempted_chunks_total"])
        self.assertGreater(
            allowed["unattempted_chunks_total"], 0)
        self.assertFalse(allowed[
            "require_no_unattempted_chunks_delivery"])
        unattempted_receipt = self.execute13(
            allowed, unattempted,
            lambda t, i, c: "ack-%d" % i)
        self.assertTrue(unattempted_receipt[
            "unattempted_chunks_present"])
        self.assertEqual(
            unattempted_receipt[
                "unattempted_chunks_total"],
            allowed["unattempted_chunks_total"])
        forged = dict(
            allowed, unattempted_chunks_present=False,
            unattempted_chunks_total=0)
        self.assertFalse(
            _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(forged, unattempted)["ok"])

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch, chunk_chars=192,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute13(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute13(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch11_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan12(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan12(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute13(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch11_changed()
        plan = self.plan12(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute13(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch11_quiet()
        self.assertEqual(self.plan12(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan12(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("require_no_partial_delivery:",
                      digest)
        self.assertIn("partial_receipts_total:", digest)
        self.assertIn(
            "require_no_retry_exhausted_delivery:",
            digest)
        self.assertIn(
            "retry_exhausted_receipts_total:", digest)
        self.assertIn(
            "require_no_cooldown_violation_delivery:",
            digest)
        self.assertIn(
            "cooldown_violation_pairs_total:", digest)
        self.assertIn("ack_replay_present:", digest)
        self.assertIn("ack_replay_receipts_total:", digest)
        self.assertIn(
            "require_no_ack_replay_delivery:", digest)
        self.assertIn(
            "unattempted_chunks_present:", digest)
        self.assertIn("unattempted_chunks_total:", digest)
        self.assertIn(
            "require_no_unattempted_chunks_delivery:",
            digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)

    def test_zero_ack_guard_refuses_named(self):
        watch = self.audit_watch11_zero_ack()
        out = self.plan12(watch)
        self.assertEqual(out["error_kind"],
                         "zero_ack_delivery_refused")
        self.assertFalse(out["external_send_performed"])
        self.assertEqual(self.plan12(
            watch, require_no_zero_ack_delivery=1
            )["error_kind"],
            "require_no_zero_ack_delivery_must_be_bool")
        planned = self.plan12(
            watch, require_no_zero_ack_delivery=False,
            require_no_unattempted_chunks_delivery=False,
            chunk_chars=384)
        self.assertEqual(planned["status"], "planned",
                         planned)
        self.assertTrue(planned["zero_ack_present"])
        self.assertEqual(
            planned["zero_ack_receipts_total"], 1)
        self.assertFalse(
            planned["require_no_zero_ack_delivery"])
        receipt = self.execute13(
            planned, watch, lambda t, i, c: "ack-%d" % i)
        self.assertTrue(receipt["zero_ack_present"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, planned, watch)["ok"])
        forged = dict(planned, zero_ack_present=False,
                      zero_ack_receipts_total=0)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged, watch)["ok"])
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
        self.assertIn("zero_ack_present: True", digest)
        self.assertIn("zero_ack_receipts_total: 1", digest)
        self.assertIn(
            "require_no_zero_ack_delivery: True", digest)
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertIn("zero_ack_receipts_total",
                      spec["zero_ack"])
        self.assertIn("require_no_zero_ack_delivery",
                      spec["audit_watch_thresholds"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Audit-watch delivery over PR629 audit-watch receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-verified prior/watch, injected sender
    only, strict-bool authorize, dedupe/cooldown,
    bounded retry/dead-letter, masked/hashed
    targets, secret refusal no echo, closed
    findings/events, hash receipt + verify
    re-derives, receipt-only/no external send
    unless host sender injected, library-only
    sealed spec, verify/spec GET pure-read,
    delivery POST-only, HTTP/plain
    sender_not_injected. Carries nack/partial/
    retry_exhausted/cooldown_violation/ack_replay/
    unattempted_chunks re-derived (sealed in
    plan+receipt core with strict-bool guards;
    unknown totals refuse intact, never
    zero-filled), fixture != live,
    ack/watch/cleared != fixed, unkeyed sha256 =
    consistency not authenticity.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain7(self, **plan_overrides):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch10_alert(self):
        watch, plan, _r = self.delivery_chain7()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "unattempted_chunks_total"], 0)
        return out

    def audit_watch10_changed(self):
        watch, plan, receipt = self.delivery_chain7()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch10_quiet(self):
        watch, plan, receipt = self.delivery_chain7()
        changed = self.audit_watch10_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch10_ack_replay(self):
        watch, plan, receipt = self.delivery_chain7()
        replay_receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch10_unattempted(self):
        watch, plan, _r = self.delivery_chain7()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute11(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        return out

    def plan11(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute12(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain8(self, **plan_overrides):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def audit_watch11_alert(self):
        watch, plan, _r = self.delivery_chain8()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_zero_ack_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "zero_ack_receipts_total"], 0)
        return out

    def audit_watch11_changed(self):
        watch, plan, receipt = self.delivery_chain8()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch11_quiet(self):
        watch, plan, receipt = self.delivery_chain8()
        changed = self.audit_watch11_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch11_ack_replay(self):
        watch, plan, receipt = self.delivery_chain8()
        replay_receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch11_unattempted(self):
        watch, plan, _r = self.delivery_chain8()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute12(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        return out

    def audit_watch11_zero_ack(self):
        watch, plan, _r = self.delivery_chain8()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute12(plan, watch, raiser)
        self.assertEqual(failed["acknowledged_chunks"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("zero_ack_present",
                      out["current_audit"]["findings"])
        self.assertEqual(
            out["current_audit"]["zero_ack_receipts_total"], 1)
        self.assertIn("zero_ack_present", out["events"])
        return out

    def plan12(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute13(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def delivery_chain9(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def audit_watch12_alert(self):
        watch, plan, _r = self.delivery_chain9()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_fixture_receipt_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "fixture_receipts_total"], 0)
        self.assertFalse(out["current_audit"][
            "fixture_receipt_present"])
        return out

    def audit_watch12_changed(self):
        watch, plan, receipt = self.delivery_chain9()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch12_quiet(self):
        watch, plan, receipt = self.delivery_chain9()
        changed = self.audit_watch12_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch12_ack_replay(self):
        watch, plan, receipt = self.delivery_chain9()
        replay_receipt = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch12_unattempted(self):
        watch, plan, _r = self.delivery_chain9()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute13(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        return out

    def audit_watch12_zero_ack(self):
        watch, plan, _r = self.delivery_chain9()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute13(plan, watch, raiser)
        self.assertEqual(failed["acknowledged_chunks"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("zero_ack_present",
                      out["current_audit"]["findings"])
        self.assertEqual(
            out["current_audit"]["zero_ack_receipts_total"], 1)
        self.assertIn("zero_ack_present", out["events"])
        return out

    def audit_watch12_fixture(self):
        watch, plan, _r = self.delivery_chain9()
        fixture = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            kind="fixture")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [fixture], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("fixture_receipt_present",
                      out["current_audit"]["findings"])
        self.assertEqual(
            out["current_audit"]["fixture_receipts_total"], 1)
        self.assertTrue(out["current_audit"][
            "fixture_receipt_present"])
        self.assertIn("fixture_receipt_present",
                      out["events"])
        return out


    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain9()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["findings"], [], audit)
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["resolved"])
        self.assertFalse(audit["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(audit, [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        self.assertTrue(out["thresholds"][
            "require_no_zero_ack_delivery"])
        self.assertFalse(out["fixed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            out, audit, [receipt], plan, watch)["ok"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True, fixed=True)
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit2["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      audit2["critical_findings"])
        self.assertFalse(audit2["fixed"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain9()
        tampered = dict(receipt, acknowledged_chunks=0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([tampered], plan, watch)
        self.assertIn("receipt_tampered", audit["findings"])
        self.assertEqual(audit["tampered"], 1)
        secret = dict(receipt)
        secret["api_key"] = "sk-" + "live-" + "x" * 24
        audit2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([secret], plan, watch)
        self.assertIn("receipt_tampered", audit2["findings"])
        self.assertNotIn("sk-live", json.dumps(audit2))
        capped = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt] * 65, plan, watch)
        self.assertEqual(capped["status"], "refused", capped)
        self.assertEqual(capped["error_kind"],
                         "receipt_count_cap_exceeded")
        bad_plan = dict(plan, chunk_count=99)
        refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], bad_plan, watch)
        self.assertEqual(refused["status"], "refused", refused)
        self.assertEqual(refused["error_kind"], "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain9()
        replay = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        self.assertGreaterEqual(
            audit["cooldown_violation_pairs_total"], 1)
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt, replay], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("cooldown_violation_present",
                      out["events"])

    def test_zero_ack_partial_dead_letter_completeness(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute13(plan, watch, raiser)
        self.assertEqual(failed["acknowledged_chunks"], 0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("zero_ack_present", audit["findings"])
        self.assertEqual(audit["zero_ack_receipts_total"], 1)
        self.assertNotIn("partial_present", audit["findings"])
        self.assertIn("nack_present", audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])
        self.assertIn("unattempted_chunks_present",
                      audit["findings"])
        self.assertNotIn("boom-secret", json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("zero_ack_present", out["events"])
        self.assertTrue(out["thresholds"][
            "require_no_zero_ack_delivery"])
        softened = json.loads(json.dumps(audit))
        softened["zero_ack_receipts_total"] = 0
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            softened, [failed], plan, watch)["ok"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        state = {"n": 0}
        def flaky_once(text, index, count):
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("flaky")
            return "ack-%d" % index
        receipt = self.execute13(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertGreaterEqual(audit["retry_attempts_total"], 1)
        self.assertEqual(audit["zero_ack_receipts_total"], 0)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("retry_attempts_present", out["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertNotEqual(relaxed["status"], "alert", relaxed)

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain9()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        forged_prev = dict(prev, verdict="forged")
        refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(refused["status"], "refused", refused)
        for bad in (1, "true", None):
            refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                None, [receipt], plan, watch,
                require_no_zero_ack_delivery=bad)
            self.assertEqual(refused["status"], "refused", bad)
            self.assertEqual(
                refused["error_kind"],
                "require_no_zero_ack_delivery_must_be_bool")
        refused = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch, max_tampered=65)
        self.assertEqual(refused["error_kind"],
                         "max_tampered_cap_exceeded")
        softened = json.loads(json.dumps(out))
        softened["thresholds"][
            "require_no_zero_ack_delivery"] = False
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            softened, prev, [receipt], plan, watch)["ok"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertIn("zero_ack_present", spec["findings"])
        self.assertIn("zero_ack_present", spec["watch_events"])
        self.assertIn("require_no_zero_ack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("zero_ack_receipts_total", spec["zero_ack"])
        self.assertEqual(spec["audit_surface"], "GET pure read")
        self.assertEqual(spec["watch_surface"], "GET pure read")
        self.assertEqual(spec["delivery_surface"], "POST only")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])
        self.assertFalse(spec["fixed"])
        self.assertFalse(spec["resolved"])

    def test_fixture_receipt_guard_named(self):
        watch = self.audit_watch12_fixture()
        audit = watch["current_audit"]
        watch0, plan0, _r0 = self.delivery_chain9()
        fixture = self.execute13(
            plan0, watch0, lambda t, i, c: "ack-%d" % i,
            kind="fixture")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [fixture], plan0, watch0)["ok"])
        forged = dict(audit, fixture_receipt_present=False,
                      fixture_receipts_total=0)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            forged, [fixture], plan0, watch0)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertIn("fixture_receipts_total",
                      spec["fixture_receipt"])
        self.assertIn(
            "require_no_fixture_receipt_delivery",
            spec["audit_watch_thresholds"])
        watch2, plan, _r = self.delivery_chain9()
        bad = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch2,
            require_no_fixture_receipt_delivery=1)
        self.assertEqual(bad["error_kind"],
            "require_no_fixture_receipt_delivery_must_be_bool")
        self.assertFalse(bad["external_send_performed"])
        self.assertFalse(bad["fixed"])

class LiveProofRegressionTests(unittest.TestCase):
    """Shapes captured live 2026-12-26 (see live-proof report)."""

    def test_country_deprecated_shape_named_not_crash(self):
        # The old restcountries envelope must never crash the rung;
        # on the World Bank rung it is an unexpected shape, named.
        out = parity_probes("country", "Nigeria", fetcher=fetcher_for(
            {"success": False, "data": None, "errors": [
                {"message": "This API version has been deprecated."}]}))
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_down")
        self.assertIn("worldbank.org", out["error"])

    def test_dictionary_404_is_not_found(self):
        out = parity_probes("dictionary", "zzqxnonexist",
                            fetcher=fetcher_for({}, status=404))
        self.assertEqual(out["error_kind"], "not_found")

    def test_null_mx_not_deliverable(self):
        out = parity_probes("email", "a@example.com",
                            fetcher=fetcher_for(
                                {"Answer": [{"data": "0 ."}]}))
        self.assertTrue(out["data"]["null_mx"])
        self.assertFalse(out["data"]["deliverable_domain"])
        self.assertIn("no mail", out["claim"])

    def test_manga_and_subdomains_shape_guards(self):
        out = parity_probes("manga", "Berserk",
                            fetcher=fetcher_for({"data": "nope"}))
        self.assertEqual(out["error_kind"], "rung_down")
        out = parity_probes("subdomains", "example.com",
                            fetcher=fetcher_for({"error": "x"}))
        self.assertEqual(out["error_kind"], "rung_down")


class DohGuardTests(unittest.TestCase):
    def setUp(self):
        _doh_cache_clear()

    """Fake-IP egress: 198.18/15 only with DoH-verified global."""

    def test_global_local_needs_no_doh(self):
        def doh(host, timeout):
            raise AssertionError("DoH must not be called")

        self.assertIsNone(_public_host(
            "example.com", resolver=lambda h: ["93.184.216.34"],
            doh=doh))

    def test_fake_ip_with_public_doh_passes(self):
        self.assertIsNone(_public_host(
            "example.com", resolver=lambda h: ["198.18.192.219"],
            doh=lambda h, t: ["93.184.216.34",
                              "2606:2800:21f:cb07::1"]))

    def test_fake_ip_with_private_doh_refused(self):
        problem = _public_host(
            "evil.example.com", resolver=lambda h: ["198.18.0.7"],
            doh=lambda h, t: ["10.0.0.5"])
        self.assertIn("DoH", problem)
        self.assertIn("non-public", problem)

    def test_fake_ip_with_doh_failure_refused(self):
        def doh(host, timeout):
            raise ValueError("DoH lookup failed: URLError")

        problem = _public_host(
            "example.com", resolver=lambda h: ["198.19.0.7"], doh=doh)
        self.assertIn("verification failed", problem)

    def test_private_local_never_rescued_by_doh(self):
        problem = _public_host(
            "internal.example.com",
            resolver=lambda h: ["192.168.1.10"],
            doh=lambda h, t: ["93.184.216.34"])
        self.assertIn("non-public", problem)

    def test_literal_fake_and_loopback_refused(self):
        self.assertIn("non-public", _public_host("198.18.192.219"))
        self.assertIn("non-public", _public_host("127.0.0.1"))
        self.assertIn("local", _public_host("localhost"))


class DohPinTests(unittest.TestCase):
    """Cache pinning over the DoH guard: fresh pin hits, expired
    re-verify, mismatch/private/failure negative caching, caps
    refused by name, pins never rescue local refusals. Mirrored
    verbatim in the sibling organ's suite to pin parity."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [1000.0]
        self.clock = lambda: self.now[0]
        self.fake = lambda h: ["198.18.192.219"]
        self.calls = [0]

    def doh_returning(self, answers):
        def doh(host, timeout):
            self.calls[0] += 1
            return list(answers)
        return doh

    def guard(self, host="example.com", doh=None, resolver=None):
        return _public_host_detail(
            host, resolver=resolver or self.fake, doh=doh,
            clock=self.clock)

    def test_pin_hit_skips_doh_and_names_provenance(self):
        doh = self.doh_returning(
            ["93.184.216.34", "2606:2800:21f:cb07::1"])
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-verified")
        self.assertEqual(prov["families"], [4, 6])

        def forbidden(host, timeout):
            raise AssertionError("fresh pin must not re-query DoH")

        problem, prov = self.guard(doh=forbidden)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-cache-pin")
        self.assertIn("93.184.216.34", prov["addresses"])
        stats = _doh_cache_stats()
        self.assertEqual(
            (stats["hits"], stats["misses"], stats["entries"],
             stats["positive"], stats["negative"]),
            (1, 1, 2, 2, 0))

    def test_expired_pin_reverifies_same_set(self):
        doh = self.doh_returning(["93.184.216.34"])
        self.assertIsNone(self.guard(doh=doh)[0])
        self.now[0] += 61.0  # past the 60s default seam TTL
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-reverify")
        self.assertEqual(self.calls[0], 2)
        self.assertEqual(_doh_cache_stats()["expired_reverify"], 1)

    def test_mismatch_negative_cached_then_stable_repin(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        self.now[0] += 61.0
        rotated = self.doh_returning(["93.184.216.35"])
        problem, prov = self.guard(doh=rotated)
        self.assertIn("pin mismatch", problem)
        self.assertEqual(prov["source"], "doh-pin-mismatch")
        calls = self.calls[0]

        def forbidden(host, timeout):
            raise AssertionError("negative cache must not re-query")

        problem, prov = self.guard(doh=forbidden)
        self.assertIn("negative cache", problem)
        self.assertEqual(prov["source"], "doh-negative-cache")
        self.assertEqual(self.calls[0], calls)
        self.now[0] += 31.0  # past the 30s negative TTL
        problem, prov = self.guard(doh=rotated)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"],
                         "doh-repin-after-stable-mismatch")
        stats = _doh_cache_stats()
        self.assertEqual(
            (stats["pin_mismatches"], stats["repins"],
             stats["negative_hits"]), (1, 1, 1))

    def test_private_reanswer_refused_and_negative_cached(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        self.now[0] += 61.0
        problem, prov = self.guard(
            doh=self.doh_returning(["10.0.0.5"]))
        self.assertIn("non-public", problem)
        self.assertEqual(prov["source"], "doh-private-reanswer")
        problem, prov = self.guard(
            doh=self.doh_returning(["93.184.216.34"]))
        self.assertIn("negative cache", problem)
        self.assertEqual(prov["source"], "doh-negative-cache")

    def test_doh_failure_negative_cached_then_recovers(self):
        def broken(host, timeout):
            self.calls[0] += 1
            raise ValueError("DoH lookup failed: URLError")

        problem, _prov = self.guard(doh=broken)
        self.assertIn("verification failed", problem)
        problem, prov = self.guard(doh=broken)
        self.assertIn("negative cache", problem)
        self.assertEqual(self.calls[0], 1)  # second call cached
        self.now[0] += 31.0
        problem, prov = self.guard(
            doh=self.doh_returning(["93.184.216.34"]))
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-verified")

    def test_pin_never_rescues_private_local_or_literal(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        problem, _prov = self.guard(
            doh=self.doh_returning(["93.184.216.34"]),
            resolver=lambda h: ["192.168.1.10"])
        self.assertIn("non-public", problem)
        self.assertIn("non-public", _public_host("198.18.192.219"))
        self.assertIn("local", _public_host("localhost"))

    def test_caps_refuse_named_not_clamped(self):
        many = [f"93.184.216.{n}" for n in range(1, 34)]  # 33 > 32
        problem, prov = self.guard(doh=self.doh_returning(many))
        self.assertIn("pin cap", problem)
        self.assertIn("not clamped", problem)
        self.assertEqual(prov["source"], "doh-pin-cap-refused")
        _doh_cache_clear()
        doh = self.doh_returning(
            ["93.184.216.34", "2606:2800:21f:cb07::1"])
        for n in range(128):  # 128 hosts x 2 families = 256 cap
            self.assertIsNone(self.guard(
                host=f"h{n}.example.com", doh=doh)[0])
        problem, prov = self.guard(host="overflow.example.com",
                                   doh=doh)
        self.assertIn("pin cache cap", problem)
        self.assertIn("not clamped or evicted", problem)
        self.assertEqual(prov["source"], "doh-cache-cap-refused")
        self.assertGreaterEqual(_doh_cache_stats()["cap_refusals"], 1)

    def test_ttl_bounded_and_family_keyed(self):
        doh = self.doh_returning(
            [("93.184.216.34", 100_000), ("2606:2800:21f:cb07::1", 10)])
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["pin_ttl_s"], {"4": 300.0, "6": 10.0})
        self.now[0] += 11.0  # IPv6 pin expired, IPv4 still fresh
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-reverify")
        self.assertEqual(self.calls[0], 2)

    def test_thread_safe_concurrent_pin_hits(self):
        self.assertIsNone(self.guard(
            doh=self.doh_returning(["93.184.216.34"]))[0])
        results = []

        def hit():
            results.append(self.guard(
                doh=self.doh_returning(["93.184.216.34"]))[0])

        threads = [threading.Thread(target=hit) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, [None] * 16)
        self.assertEqual(_doh_cache_stats()["hits"], 16)


class DohObservabilityTests(unittest.TestCase):
    """DoH pin observability: bounded hashed event ring, refusal
    histogram, honest hit ratio, capped hashed inventory, clear
    resets, status exposure; recording failure never breaks the
    guard. Mirrored verbatim in the sibling organ's suite."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [1000.0]
        self.clock = lambda: self.now[0]
        self.fake = lambda h: ["198.18.192.219"]

    def guard(self, host="example.com", doh=None):
        return _public_host_detail(
            host, resolver=self.fake, doh=doh, clock=self.clock)

    def obs(self):
        return _doh_cache_observability(now=self.now[0])

    def test_events_hit_miss_negative_mismatch_repin(self):
        doh = lambda h, t: ["93.184.216.34"]
        self.assertIsNone(self.guard(doh=doh)[0])       # miss+verified
        self.assertIsNone(self.guard(doh=doh)[0])       # pin_hit
        self.now[0] += 61.0
        rotated = lambda h, t: ["93.184.216.35"]
        self.assertIn("pin mismatch", self.guard(doh=rotated)[0])
        self.assertIn("negative cache", self.guard(doh=rotated)[0])
        self.now[0] += 31.0
        problem, prov = self.guard(doh=rotated)         # repin
        self.assertIsNone(problem)
        self.assertEqual(prov["source"],
                         "doh-repin-after-stable-mismatch")
        obs = self.obs()
        counts = obs["event_counts_by_kind"]
        for kind in ("miss", "verified", "pin_hit",
                      "expired_reverify", "pin_mismatch",
                      "negative_hit", "repin", "expired_purged"):
            self.assertGreaterEqual(counts.get(kind, 0), 1, kind)
        self.assertEqual(counts["miss"], 3)
        self.assertEqual(obs["last_event_kind"], "repin")
        self.assertEqual(obs["recent_event_kinds"][-1], "repin")
        # mismatch refusal + negative hit serving it
        self.assertEqual(obs["reason_histogram"], {"pin_mismatch": 2})
        # hits 1 / (1 + misses 3 + negative_hits 1)
        self.assertEqual(obs["hit_ratio"], 0.2)
        self.assertEqual(obs["hit_ratio_basis"],
                         {"hits": 1, "misses": 3, "negative_hits": 1})
        expected = hashlib.sha256(
            b"example.com").hexdigest()[:16]
        self.assertTrue(all(e["host_hash"] == expected
                            for e in obs["events"]))
        self.assertTrue(all("at_monotonic" in e
                            for e in obs["events"]))
        self.assertEqual(obs["age_basis"], "monotonic")

    def test_hit_ratio_null_then_real_zero_and_histogram(self):
        obs = self.obs()
        self.assertIsNone(obs["hit_ratio"])  # never fabricated 0/1
        self.assertEqual(obs["reason_histogram"], {})
        self.assertIsNone(obs["last_event_kind"])
        self.assertEqual(obs["events"], [])

        def broken(host, timeout):
            raise ValueError("DoH lookup failed: URLError")

        self.assertIn("verification failed",
                      self.guard(doh=broken)[0])
        self.assertIn("negative cache", self.guard(doh=broken)[0])
        obs = self.obs()
        self.assertEqual(obs["hit_ratio"], 0.0)  # denominator is real
        self.assertEqual(obs["reason_histogram"],
                         {"verification_failed": 2})
        self.assertEqual(
            obs["event_counts_by_kind"]["verification_failed"], 1)
        self.assertEqual(
            obs["event_counts_by_kind"]["negative_hit"], 1)

    def test_empty_and_private_events(self):
        problem, prov = self.guard(doh=lambda h, t: [])
        self.assertEqual(prov["source"], "doh-empty")
        obs = self.obs()
        self.assertEqual(obs["event_counts_by_kind"]["empty"], 1)
        self.assertEqual(obs["reason_histogram"],
                         {"empty_answer": 1})
        _doh_cache_clear()
        problem, prov = self.guard(doh=lambda h, t: ["10.0.0.5"])
        self.assertEqual(prov["source"], "doh-private-reanswer")
        obs = self.obs()
        self.assertEqual(
            obs["event_counts_by_kind"]["private_reanswer"], 1)
        self.assertEqual(obs["reason_histogram"],
                         {"private_reanswer": 1})

    def test_ring_cap_and_dropped_counted(self):
        doh = lambda h, t: ["93.184.216.34"]
        for n in range(70):  # miss+verified each = 140 events
            self.assertIsNone(self.guard(
                host=f"h{n}.example.com", doh=doh)[0])
        obs = self.obs()
        self.assertEqual(obs["events_cap"], 128)
        self.assertEqual(len(obs["events"]), 128)
        self.assertEqual(obs["events_recorded"], 140)
        self.assertEqual(obs["events_dropped"], 12)
        self.assertEqual(obs["events"][0]["seq"], 13)
        self.assertEqual(obs["events"][-1]["seq"], 140)
        # cumulative counts survive ring drops
        self.assertEqual(obs["event_counts_by_kind"]["miss"], 70)
        self.assertEqual(obs["event_counts_by_kind"]["verified"], 70)

    def test_inventory_hashed_no_leakage_age_ttl(self):
        self.assertIsNone(self.guard(
            host="secret.example.com",
            doh=lambda h, t: ["93.184.216.34",
                              "2606:2800:21f:cb07::1"])[0])
        self.now[0] += 5.0
        self.assertIn("non-public", self.guard(
            host="evil.example.com",
            doh=lambda h, t: ["10.0.0.5"])[0])
        self.now[0] += 5.0  # t=1010; pins aged 10, negative aged 5
        obs = self.obs()
        blob = json.dumps(obs)
        for leaked in ("secret.example.com", "evil.example.com",
                       "93.184.216.34", "2606:2800", "10.0.0.5",
                       "198.18.192.219"):
            self.assertNotIn(leaked, blob)
        rows = {(r["host_hash"], r["family"]): r
                for r in obs["inventory"]}
        secret = hashlib.sha256(
            b"secret.example.com").hexdigest()[:16]
        evil = hashlib.sha256(b"evil.example.com").hexdigest()[:16]
        self.assertEqual(rows[(secret, 4)]["kind"], "positive")
        self.assertEqual(rows[(secret, 4)]["address_count"], 1)
        self.assertEqual(rows[(secret, 4)]["ttl_s"], 60.0)
        self.assertEqual(rows[(secret, 4)]["age_s"], 10.0)
        self.assertEqual(rows[(secret, 4)]["expires_in_s"], 50.0)
        self.assertEqual(rows[(secret, 6)]["address_count"], 1)
        self.assertEqual(rows[(evil, 0)]["kind"], "negative")
        self.assertEqual(rows[(evil, 0)]["address_count"], 0)
        self.assertEqual(rows[(evil, 0)]["reason_kind"],
                         "private_reanswer")
        self.assertEqual(rows[(evil, 0)]["ttl_s"], 30.0)
        self.assertEqual(rows[(evil, 0)]["age_s"], 5.0)
        self.assertEqual(rows[(evil, 0)]["expires_in_s"], 25.0)
        self.assertEqual(obs["inventory_total"], 3)
        self.assertFalse(obs["inventory_truncated"])
        hashes = [r["host_hash"] for r in obs["inventory"]]
        self.assertEqual(hashes, sorted(hashes))

    def test_inventory_capped_with_total_named(self):
        doh = lambda h, t: ["93.184.216.34"]
        for n in range(70):
            self.assertIsNone(self.guard(
                host=f"h{n}.example.com", doh=doh)[0])
        obs = self.obs()
        self.assertEqual(obs["inventory_cap"], 64)
        self.assertEqual(len(obs["inventory"]), 64)
        self.assertEqual(obs["inventory_total"], 70)
        self.assertTrue(obs["inventory_truncated"])

    def test_cap_refusal_events_address_entry_negative_store(self):
        many = [f"93.184.216.{n}" for n in range(1, 34)]  # 33 > 32
        problem, prov = self.guard(doh=lambda h, t: many)
        self.assertEqual(prov["source"], "doh-pin-cap-refused")
        obs = self.obs()
        self.assertEqual(
            obs["event_counts_by_kind"]["cap_refusal"], 1)
        self.assertEqual(obs["reason_histogram"],
                         {"address_cap": 1})
        _doh_cache_clear()
        doh = lambda h, t: ["93.184.216.34",
                            "2606:2800:21f:cb07::1"]
        for n in range(128):  # 256 entries = cap
            self.assertIsNone(self.guard(
                host=f"h{n}.example.com", doh=doh)[0])
        problem, prov = self.guard(host="overflow.example.com",
                                   doh=doh)
        self.assertEqual(prov["source"], "doh-cache-cap-refused")

        def broken(host, timeout):
            raise ValueError("DoH lookup failed: URLError")

        problem, prov = self.guard(host="unstored.example.com",
                                   doh=broken)
        self.assertIn("negative cache cap reached", problem)
        obs = self.obs()
        self.assertEqual(obs["reason_histogram"]["entry_cap"], 1)
        self.assertEqual(
            obs["reason_histogram"]["negative_store_cap"], 1)
        self.assertEqual(
            obs["reason_histogram"]["verification_failed"], 1)
        self.assertEqual(
            obs["event_counts_by_kind"]["cap_refusal"], 2)

    def test_expired_purged_event_and_age_reset(self):
        doh = lambda h, t: [("93.184.216.34", 10)]
        self.assertIsNone(self.guard(doh=doh)[0])
        self.now[0] += 11.0
        problem, prov = self.guard(doh=doh)
        self.assertIsNone(problem)
        self.assertEqual(prov["source"], "doh-reverify")
        obs = self.obs()
        self.assertEqual(
            obs["event_counts_by_kind"]["expired_reverify"], 1)
        self.assertEqual(
            obs["event_counts_by_kind"]["expired_purged"], 1)
        row = obs["inventory"][0]
        self.assertEqual((row["age_s"], row["ttl_s"],
                          row["expires_in_s"]), (0.0, 10.0, 10.0))

    def test_clear_resets_and_status_exposes(self):
        self.assertIsNone(self.guard(
            doh=lambda h, t: ["93.184.216.34"])[0])
        self.assertIsNone(self.guard(
            doh=lambda h, t: ["93.184.216.34"])[0])
        organ = sys.modules[_public_host.__module__]
        status = getattr(organ, "parity_probes", None) or getattr(
            organ, "parity_missing")
        out = status("status")
        self.assertIn("doh_cache", out)  # existing shape kept
        self.assertIn("doh_observability", out)
        self.assertEqual(
            out["doh_observability"]["hit_ratio"], 0.5)
        _doh_cache_clear()
        obs = self.obs()
        self.assertEqual(obs["events"], [])
        self.assertEqual(obs["events_dropped"], 0)
        self.assertEqual(obs["event_counts_by_kind"], {})
        self.assertEqual(obs["reason_histogram"], {})
        self.assertIsNone(obs["hit_ratio"])
        self.assertEqual(obs["inventory"], [])
        self.assertEqual(_doh_cache_stats()["hits"], 0)

    def test_recording_failure_never_breaks_guard(self):
        organ = sys.modules[_public_host.__module__]
        saved = organ._DOH_EVENTS
        organ._DOH_EVENTS = object()  # append will fail
        try:
            problem, prov = self.guard(
                doh=lambda h, t: ["93.184.216.34"])
            self.assertIsNone(problem)
            self.assertEqual(prov["source"], "doh-verified")
            problem, prov = self.guard(
                doh=lambda h, t: ["93.184.216.34"])
            self.assertIsNone(problem)
            self.assertEqual(prov["source"], "doh-cache-pin")
        finally:
            organ._DOH_EVENTS = saved
        _doh_cache_clear()
        self.assertEqual(self.obs()["events"], [])


class DohAlertingTests(unittest.TestCase):
    """DoH alerting over observability: threshold rules, closed
    vocabulary, dedupe/cooldown, hash-chained acks (ack is not
    fixed), escaped digest-only delivery, status surface.
    Mirrored verbatim in the sibling organ's suite."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [1000.0]
        self.clock = lambda: self.now[0]
        self.fake = lambda h: ["198.18.192.219"]
        self.recorded = [0]

    def event(self, kind, reason, at=None, host="example.com",
              seq=None):
        self.recorded[0] += 1
        return {"seq": seq or self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0] if at is None else at}

    def snap(self, events, basis=None):
        self.recorded[0] += 1
        return {"events": events, "events_recorded":
                self.recorded[0],
                "hit_ratio_basis": basis or {
                    "hits": 0, "misses": 0, "negative_hits": 0}}

    def evaluate(self, events, basis=None, now=None):
        return _doh_alert_evaluate(
            now=self.now[0] if now is None else now,
            observability=self.snap(events, basis))

    def fired_rules(self, result):
        return {row["rule_id"] for row in result["fired"]}

    def test_threshold_rules_fire_at_threshold_not_below(self):
        cases = [
            ("private_reanswer", "private_reanswer", 1),
            ("verification_failed", "verification_failed", 3),
            ("pin_mismatch", "pin_mismatch", 2),
            ("cap_refusal", "cap_refusal", 3)]
        for kind, reason, threshold in cases:
            _doh_cache_clear()
            below = [self.event(kind, reason)
                     for _ in range(threshold - 1)]
            self.assertNotIn(kind, self.fired_rules(
                self.evaluate(below)), kind)
            at = [self.event(kind, reason)
                  for _ in range(threshold)]
            result = self.evaluate(at)
            self.assertIn(kind, self.fired_rules(result), kind)
            alert = next(row for row in result["fired"]
                         if row["rule_id"] == kind)
            self.assertEqual(alert["observed_count"], threshold)
            self.assertEqual(alert["threshold"], threshold)
            self.assertEqual(
                alert["delivery"],
                "digest_only_no_external_send")
            self.assertFalse(alert["fixed"])
            self.assertFalse(alert["resolved"])
        # Refusal spike counts refusal-reason events (negative
        # hits serving a refusal included), 5 in the window.
        _doh_cache_clear()
        four = [self.event("negative_hit", "unknown_refusal")
                for _ in range(4)]
        self.assertNotIn("refusal_spike", self.fired_rules(
            self.evaluate(four)))
        five = [self.event("negative_hit", "unknown_refusal")
                for _ in range(5)]
        result = self.evaluate(five)
        self.assertEqual(self.fired_rules(result),
                         {"refusal_spike"})
        self.assertEqual(result["fired"][0]["basis"]
                         ["basis_kind"],
                         "refusal_reason_events_in_window")
        # private_reanswer is the critical rule.
        _doh_cache_clear()
        result = self.evaluate([self.event(
            "private_reanswer", "private_reanswer")])
        self.assertEqual(result["fired"][0]["severity"],
                         "critical")

    def test_hit_ratio_floor_needs_denominator_basis(self):
        # Ratio 0 but denominator 9 < 10: insufficient basis,
        # named silence rather than an alert on thin data.
        result = self.evaluate([], basis={
            "hits": 0, "misses": 9, "negative_hits": 0})
        self.assertNotIn("hit_ratio_floor",
                         self.fired_rules(result))
        result = self.evaluate([], basis={
            "hits": 1, "misses": 8, "negative_hits": 1})
        self.assertIn("hit_ratio_floor",
                      self.fired_rules(result))
        alert = result["fired"][0]
        self.assertEqual(alert["observed_value"], 0.1)
        self.assertEqual(alert["basis"]["denominator"], 10)
        self.assertEqual(alert["basis"]["min_denominator"], 10)
        self.assertEqual(
            alert["basis"]["basis_kind"],
            "hits/(hits+misses+negative_hits)")
        self.assertIsNone(alert["window_s"])
        # Exactly at the floor is not below it.
        _doh_cache_clear()
        result = self.evaluate([], basis={
            "hits": 2, "misses": 8, "negative_hits": 0})
        self.assertNotIn("hit_ratio_floor",
                         self.fired_rules(result))

    def test_window_bounds_and_future_events_never_count(self):
        stale = [self.event("private_reanswer",
                            "private_reanswer", at=699.0)]
        self.assertEqual(self.evaluate(stale)["fired"], [])
        boundary = [self.event("private_reanswer",
                               "private_reanswer", at=700.0)]
        self.assertEqual(self.evaluate(boundary)["fired"], [])
        future = [self.event("private_reanswer",
                             "private_reanswer", at=1010.0)]
        self.assertEqual(self.evaluate(future)["fired"], [])
        fresh = [self.event("private_reanswer",
                            "private_reanswer", at=701.0)]
        self.assertIn("private_reanswer", self.fired_rules(
            self.evaluate(fresh)))

    def test_dedupe_cooldown_suppression_and_refire(self):
        events = [self.event("private_reanswer",
                             "private_reanswer")]
        snapshot = self.snap(events)
        first = _doh_alert_evaluate(
            now=self.now[0], observability=snapshot)
        self.assertEqual(len(first["fired"]), 1)
        # Same snapshot again (repeated status poll): deduped,
        # no refire and no suppression inflation.
        again = _doh_alert_evaluate(
            now=self.now[0], observability=snapshot)
        self.assertEqual(again["fired"], [])
        self.assertEqual(again["deduped_rules"],
                         ["private_reanswer"])
        self.assertEqual(again["conditions_active"],
                         ["private_reanswer"])
        status = _doh_alert_status(
            now=self.now[0], observability=snapshot)
        self.assertEqual(status["suppressed_by_rule"], {})
        # New data inside the cooldown: suppressed and counted.
        self.now[0] += 60.0
        result = self.evaluate([self.event(
            "private_reanswer", "private_reanswer")])
        self.assertEqual(result["fired"], [])
        self.assertEqual(result["suppressed"][0]
                         ["suppressed_count"], 1)
        self.assertEqual(result["suppressed"][0]
                         ["cooldown_until_monotonic"], 1900.0)
        # After the cooldown, new data refires.
        self.now[0] = 1900.0
        result = self.evaluate([self.event(
            "private_reanswer", "private_reanswer")])
        self.assertEqual(len(result["fired"]), 1)
        status = _doh_alert_status(
            now=self.now[0],
            observability=self.snap([]))
        self.assertEqual(status["alerts_total_fired"], 2)
        self.assertEqual(status["suppressed_by_rule"],
                         {"private_reanswer": 1})

    def test_ack_receipts_hash_chained_and_never_fixed(self):
        result = self.evaluate(
            [self.event("private_reanswer", "private_reanswer")]
            + [self.event("cap_refusal", "entry_cap")
               for _ in range(3)])
        self.assertEqual(self.fired_rules(result),
                         {"private_reanswer", "cap_refusal"})
        ids = [row["alert_id"] for row in result["fired"]]
        first = _doh_alert_ack(ids[0], now=self.now[0])
        self.assertTrue(first["ok"])
        self.assertFalse(first["already_acked"])
        self.assertEqual(first["meaning"],
                         "acknowledged_not_fixed")
        self.assertFalse(first["fixed"])
        second = _doh_alert_ack(
            ids[1], actor_kind="reviewer", now=self.now[0] + 1)
        self.assertEqual(second["receipt"]["prev_hash"],
                         first["receipt"]["receipt_hash"])
        self.assertTrue(_doh_alert_ack_chain_verify())
        # Re-ack is idempotent: same receipt, no new chain entry.
        repeat = _doh_alert_ack(ids[0], now=self.now[0] + 2)
        self.assertTrue(repeat["already_acked"])
        self.assertEqual(repeat["receipt"]["receipt_hash"],
                         first["receipt"]["receipt_hash"])
        # Unknown alert / actor refuse by closed name.
        self.assertEqual(
            _doh_alert_ack("0" * 16)["error_kind"],
            "unknown_alert")
        self.assertEqual(
            _doh_alert_ack(ids[0], actor_kind="mallory")
            ["error_kind"], "unknown_actor_kind")
        # Acked alerts stay listed, unresolved and not fixed.
        status = _doh_alert_status(
            now=self.now[0], observability=self.snap([]))
        self.assertEqual(len(status["ack_receipts"]), 2)
        self.assertTrue(status["ack_chain_valid"])
        self.assertEqual(status["ack_meaning"],
                         "acknowledged_not_fixed")
        for alert in status["alerts"]:
            self.assertTrue(alert["acked"])
            self.assertFalse(alert["resolved"])
            self.assertFalse(alert["fixed"])

    def test_poisoned_snapshot_cannot_leak_into_alerts(self):
        poisoned = [{
            "seq": 1, "kind": "private_reanswer",
            "host_hash": "evil.example.com<script>",
            "families": [4],
            "reason_kind": "raw reason 10.0.0.1 <b>x</b>",
            "at_monotonic": self.now[0]}]
        result = self.evaluate(poisoned)
        self.assertEqual(result["fired"], [])
        # A valid event with a raw reason coerces to the closed
        # vocabulary; no hostname/address/raw text anywhere.
        event = self.event("private_reanswer",
                           "private_reanswer")
        event["reason_kind"] = "non-public 10.0.0.1 evil.test"
        result = self.evaluate([event])
        self.assertEqual(result["fired"][0]["reason_kinds"],
                         ["unknown_refusal"])
        status = _doh_alert_status(
            now=self.now[0], observability=self.snap([]))
        blob = json.dumps(status) + _doh_alert_digest(
            status=status)["text"]
        for leaked in ("example.com", "10.0.0.1", "evil.test",
                       "<script>", "non-public"):
            self.assertNotIn(leaked, blob)

    def test_digest_render_escaped_and_digest_only(self):
        crafted = {"alerts": [{
            "rule_id": '"><script>alert(1)</script>',
            "severity": "critical\"><svg",
            "observed_count": 3, "threshold": 1,
            "window_s": 300.0,
            "host_hashes": ['"><script>alert(2)</script>'],
            "reason_kinds": ["<b>private_reanswer</b>"],
            "acked": False}]}
        digest = _doh_alert_digest(status=crafted)
        self.assertEqual(digest["delivery"],
                         "digest_only_no_external_send")
        self.assertNotIn("<script>", digest["text"])
        self.assertNotIn("<svg", digest["text"])
        self.assertIn("&lt;script&gt;", digest["text"])
        self.assertIn("rule=unknown_rule", digest["text"])
        self.assertIn("fixed=false", digest["text"])
        self.assertIn(
            "delivery=digest_only_no_external_send",
            digest["text"])
        empty = _doh_alert_digest(status={"alerts": []})
        self.assertEqual(empty["alert_count"], 0)
        self.assertIn("no doh alerts fired", empty["text"])

    def test_status_surface_rules_closed_vocab_and_clear(self):
        self.evaluate([self.event("private_reanswer",
                                  "private_reanswer")])
        status = _doh_alert_status(
            now=self.now[0], observability=self.snap([]))
        self.assertEqual(status["delivery"],
                         "digest_only_no_external_send")
        self.assertEqual(
            {rule["rule_id"] for rule in status["rules"]},
            {"refusal_spike", "private_reanswer",
             "verification_failed", "pin_mismatch",
             "cap_refusal", "hit_ratio_floor"})
        self.assertTrue(all(
            rule["severity"] in ("warning", "critical")
            for rule in status["rules"]))
        self.assertIn("private_reanswer",
                      status["cooldown_until_by_rule"])
        digest = _doh_alert_digest(status=status)
        self.assertEqual(digest["alert_count"], 1)
        self.assertIn("[critical]", digest["text"])
        self.assertIn("acked=false", digest["text"])
        _doh_cache_clear()
        status = _doh_alert_status(
            now=self.now[0], observability=self.snap([]))
        self.assertEqual(status["alerts"], [])
        self.assertEqual(status["alerts_total_fired"], 0)
        self.assertEqual(status["ack_receipts"], [])
        self.assertTrue(status["ack_chain_valid"])
        self.assertEqual(status["suppressed_by_rule"], {})

    def test_host_hashes_capped_with_total_named(self):
        events = [self.event("pin_mismatch", "pin_mismatch",
                             host=f"host{i}.example.com")
                  for i in range(10)]
        result = self.evaluate(events)
        alert = next(row for row in result["fired"]
                     if row["rule_id"] == "pin_mismatch")
        self.assertEqual(len(alert["host_hashes"]), 8)
        self.assertEqual(alert["host_hashes_total"], 10)
        self.assertTrue(alert["host_hashes_truncated"])
        self.assertEqual(alert["reason_kinds"],
                         ["pin_mismatch"])
        self.assertEqual(alert["basis"]["basis_kind"],
                         "kind_events_in_window")
        blob = json.dumps(result)
        self.assertNotIn("host0.example.com", blob)

    def test_alert_and_ack_caps_keep_chain_verifiable(self):
        for step in range(70):
            self.now[0] = 1000.0 + step * 901.0
            result = self.evaluate([self.event(
                "private_reanswer", "private_reanswer")])
            self.assertEqual(len(result["fired"]), 1)
            ack = _doh_alert_ack(
                result["fired"][0]["alert_id"],
                now=self.now[0])
            self.assertTrue(ack["ok"])
        status = _doh_alert_status(
            now=self.now[0], observability=self.snap([]))
        self.assertEqual(len(status["alerts"]), 32)
        self.assertEqual(status["alerts_total_fired"], 70)
        self.assertEqual(len(status["ack_receipts"]), 64)
        self.assertTrue(status["ack_chain_valid"])
        self.assertTrue(_doh_alert_ack_chain_verify())

    def test_real_guard_private_reanswer_alerts_and_status(self):
        problem, prov = _public_host_detail(
            "example.com", resolver=self.fake,
            doh=lambda h, t: ["10.0.0.9"], clock=self.clock)
        self.assertEqual(prov["source"],
                         "doh-private-reanswer")
        result = _doh_alert_evaluate(now=self.now[0])
        self.assertIn("private_reanswer",
                      self.fired_rules(result))
        alert = next(row for row in result["fired"]
                     if row["rule_id"] == "private_reanswer")
        self.assertEqual(alert["host_hashes"], [hashlib.sha256(
            b"example.com").hexdigest()[:16]])
        organ = sys.modules[_public_host.__module__]
        status_fn = getattr(organ, "parity_probes", None) or \
            getattr(organ, "parity_missing")
        out = status_fn("status")
        self.assertIn("doh_cache", out)
        self.assertIn("doh_observability", out)
        self.assertIn("doh_alerting", out)
        self.assertEqual(
            out["doh_alerting"]["delivery"],
            "digest_only_no_external_send")
        blob = json.dumps(out["doh_alerting"])
        self.assertNotIn("example.com", blob)
        self.assertNotIn("10.0.0.9", blob)


class DohDeliveryTests(unittest.TestCase):
    """DoH alert delivery seam: strict authorize + channel
    allowlist, hashed recipients, digest-only payload,
    chunking caps, hash-chained receipts, bounded retry,
    dead letters, dedupe/cooldown, fixture never received.
    Mirrored verbatim in the sibling organ's suite."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [2000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]

    def event(self, kind, reason, host="secret-host.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def plan(self, **overrides):
        kwargs = {"channel": "telegram",
                  "recipient_ref": "chat-998877-secret",
                  "authorize": True, "now": self.now[0]}
        kwargs.update(overrides)
        return _doh_delivery_plan(self.alert_id, **kwargs)

    def test_strict_authorize_and_channel_allowlist(self):
        for bad in (False, 1, "true", None):
            out = self.plan(authorize=bad)
            self.assertFalse(out["ok"], bad)
            self.assertFalse(out["external_send_performed"])
        self.assertEqual(self.plan(authorize=1)["error_kind"],
                         "authorize_must_be_bool")
        self.assertEqual(self.plan(authorize=False)["error_kind"],
                         "delivery_not_authorized")
        out = self.plan(channel="sms-pigeon")
        self.assertEqual(out["error_kind"], "unknown_channel")
        self.assertNotIn("sms-pigeon", json.dumps(out))
        for channel in ("telegram", "whatsapp", "http", "file",
                        "digest"):
            _doh_cache_clear()
            self.setUp()
            self.assertTrue(self.plan(channel=channel)["ok"],
                            channel)

    def test_recipient_hashed_never_echoed_payload_closed(self):
        out = self.plan()
        self.assertTrue(out["ok"])
        blob = json.dumps(out) + json.dumps(_doh_delivery_status(
            now=self.now[0]))
        self.assertNotIn("chat-998877-secret", blob)
        self.assertNotIn("secret-host.example", blob)
        self.assertEqual(
            out["delivery"]["recipient_hash"],
            hashlib.sha256(b"chat-998877-secret")
            .hexdigest()[:16])
        payload = "".join(c["text"] for c in out["chunks"])
        self.assertIn("rule=private_reanswer", payload)
        self.assertIn("fixed=false", payload)
        self.assertEqual(out["proof_level"], "encoded")
        self.assertEqual(out["receipt"]["receipt_kind"], "planned")
        self.assertTrue(_doh_delivery_chain_verify())

    def test_chunking_and_caps_refuse_named(self):
        out = self.plan(chunk_chars=64)
        self.assertTrue(out["ok"])
        self.assertGreater(len(out["chunks"]), 1)
        self.assertTrue(all(len(c["text"]) <= 64
                            for c in out["chunks"]))
        self.assertEqual(
            "".join(c["text"] for c in out["chunks"]),
            _doh_alert_digest(status={"alerts": [
                _doh_alert_status(
                    now=self.now[0])["alerts"][0]]})["text"])
        _doh_cache_clear(); self.setUp()
        self.assertEqual(self.plan(chunk_chars=1001)["error_kind"],
                         "chunk_cap_exceeded")
        self.assertEqual(self.plan(chunk_chars=8)["error_kind"],
                         "chunk_cap_below_minimum")
        self.assertEqual(self.plan(chunk_chars=16)["error_kind"],
                         "chunk_count_cap_exceeded")
        self.assertEqual(self.plan(chunk_chars=True)["error_kind"],
                         "chunk_chars_not_int")

    def test_no_sender_no_send_and_unknowns(self):
        delivery_id = self.plan()["delivery"]["delivery_id"]
        out = _doh_delivery_attempt(
            delivery_id, authorize=True, now=self.now[0])
        self.assertEqual(out["error_kind"], "no_sender_injected")
        self.assertFalse(out["external_send_performed"])
        out = _doh_delivery_attempt(
            "0" * 16, sender=lambda *a: {"ok": True},
            authorize=True, now=self.now[0])
        self.assertEqual(out["error_kind"], "unknown_delivery")
        self.assertEqual(
            _doh_delivery_plan("0" * 16, "telegram", "x",
                               authorize=True,
                               now=self.now[0])["error_kind"],
            "unknown_alert")

    def test_injected_sender_proof_levels_ack_not_fixed(self):
        delivery_id = self.plan()["delivery"]["delivery_id"]
        seen = []

        def sender(channel, text, index, count):
            seen.append((channel, text, index, count))
            return {"ok": True, "proof_level": "handed_off"}

        out = _doh_delivery_attempt(
            delivery_id, sender=sender, authorize=True,
            now=self.now[0])
        self.assertTrue(out["ok"])
        self.assertEqual(out["proof_level"], "handed_off")
        self.assertEqual(out["delivery"]["state"], "acked")
        self.assertFalse(out["fixed"])
        self.assertNotIn("chat-998877-secret", json.dumps(seen))
        ack = _doh_delivery_ack(
            delivery_id, "received", authorize=True,
            now=self.now[0] + 1)
        self.assertTrue(ack["ok"])
        self.assertEqual(ack["proof_level"], "received")
        self.assertFalse(ack["fixed"])
        self.assertEqual(
            _doh_delivery_ack(delivery_id, "handed_off",
                              authorize=True,
                              now=self.now[0] + 2)["error_kind"],
            "proof_level_regression")
        status = _doh_alert_status(now=self.now[0] + 3)
        self.assertFalse(status["alerts"][0]["fixed"])
        self.assertFalse(status["alerts"][0]["resolved"])
        self.assertTrue(_doh_delivery_chain_verify())

    def test_fixture_sender_never_received(self):
        delivery_id = self.plan()["delivery"]["delivery_id"]
        out = _doh_delivery_attempt(
            delivery_id,
            sender=lambda *a: {"ok": True,
                               "proof_level": "received"},
            authorize=True, now=self.now[0],
            sender_kind="fixture")
        self.assertTrue(out["ok"])
        self.assertTrue(out["fixture"])
        self.assertEqual(out["proof_level"], "encoded")
        self.assertFalse(out["external_send_performed"])
        self.assertEqual(out["receipt"]["sender_kind"], "fixture")
        ack = _doh_delivery_ack(
            delivery_id, "received", authorize=True,
            now=self.now[0] + 1)
        self.assertEqual(ack["error_kind"],
                         "fixture_cannot_prove_received")

    def test_retry_bounded_sleeper_and_dead_letter(self):
        delivery_id = self.plan()["delivery"]["delivery_id"]
        sleeps = []
        calls = [0]

        def failing(*args):
            calls[0] += 1
            return {"ok": False, "error_kind": "timeout",
                    "detail": "raw secret detail"}

        out = _doh_delivery_attempt(
            delivery_id, sender=failing, authorize=True,
            now=self.now[0], sleeper=sleeps.append)
        self.assertFalse(out["ok"])
        self.assertTrue(out["dead_lettered"])
        self.assertEqual(calls[0], 3)
        self.assertEqual(sleeps, [5.0, 30.0])
        self.assertNotIn("raw secret detail", json.dumps(out))
        status = _doh_delivery_status(now=self.now[0])
        self.assertEqual(len(status["dead_letters"]), 1)
        self.assertEqual(status["dead_letters"][0]
                         ["last_error_kind"], "timeout")
        self.assertTrue(status["receipt_chain_valid"])
        kinds = [r["receipt_kind"] for r in status["receipts"]]
        self.assertEqual(kinds, ["planned", "attempted", "failed",
                                 "attempted", "failed",
                                 "attempted", "failed"])

    def test_retry_plan_only_without_sleeper(self):
        delivery_id = self.plan()["delivery"]["delivery_id"]

        def raiser(*args):
            raise RuntimeError("secret-host.example exploded")

        out = _doh_delivery_attempt(
            delivery_id, sender=raiser, authorize=True,
            now=self.now[0])
        self.assertEqual(out["error_kind"], "sender_raised")
        self.assertNotIn("secret-host", json.dumps(out))
        self.assertEqual(out["retry_plan"]["next_retry_delay_s"],
                         5.0)
        self.assertEqual(out["retry_plan"]["attempts_remaining"],
                         2)
        self.assertEqual(out["delivery"]["attempts"], 1)

    def test_dedupe_and_cooldown(self):
        first = self.plan()
        again = self.plan(now=self.now[0] + 10)
        self.assertTrue(again["deduped"])
        self.assertEqual(again["delivery"]["delivery_id"],
                         first["delivery"]["delivery_id"])
        other = self.plan(recipient_ref="other-chat",
                          now=self.now[0] + 10)
        self.assertFalse(other["deduped"])
        after = self.plan(now=self.now[0] + 901)
        self.assertFalse(after["deduped"])
        self.assertNotEqual(after["delivery"]["delivery_id"],
                            first["delivery"]["delivery_id"])
        status = _doh_delivery_status(now=self.now[0] + 901)
        self.assertEqual(status["counters"]["deduped"], 1)

    def test_status_surface_and_clear_reset(self):
        self.plan()
        status = _doh_delivery_status(now=self.now[0])
        self.assertFalse(status["external_send_by_default"])
        self.assertEqual(status["proof_levels"],
                         ["encoded", "handed_off", "received"])
        self.assertIn("telegram", status["channels"])
        self.assertTrue(status["receipt_chain_valid"])
        _doh_cache_clear()
        cleared = _doh_delivery_status(now=self.now[0])
        self.assertEqual(cleared["deliveries"], [])
        self.assertEqual(cleared["receipts"], [])
        self.assertEqual(cleared["counters"]["planned"], 0)


class DohDeliveryAuditTests(unittest.TestCase):
    """DoH delivery audit: read-only closed findings over
    delivery state, stale/encoded bounds, dead letters,
    fixture labelling, chain validity, verify re-derives.
    Mirrored verbatim in the sibling organ's suite."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [3000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]

    def event(self, kind, reason, host="audit-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def plan(self, **overrides):
        kwargs = {"channel": "telegram",
                  "recipient_ref": "chat-audit-secret",
                  "authorize": True, "now": self.now[0]}
        kwargs.update(overrides)
        return _doh_delivery_plan(self.alert_id, **kwargs)

    def test_empty_audit_clean_and_verify(self):
        out = _doh_delivery_audit(now=self.now[0])
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "clean")
        self.assertEqual(out["findings"], [])
        self.assertFalse(out["fixed"])
        self.assertTrue(_doh_delivery_audit_verify(
            out, now=self.now[0])["ok"])

    def test_planned_counts_no_leakage(self):
        self.plan()
        out = _doh_delivery_audit(now=self.now[0])
        self.assertEqual(out["deliveries"], 1)
        self.assertEqual(out["by_state"], {"planned": 1})
        self.assertEqual(out["by_proof_level"], {"encoded": 1})
        self.assertEqual(out["by_channel"], {"telegram": 1})
        blob = json.dumps(out)
        self.assertNotIn("chat-audit-secret", blob)
        self.assertNotIn("audit-secret.example", blob)
        self.assertTrue(out["receipt_chain_valid"])

    def test_stale_and_encoded_bounds(self):
        planned = self.plan()
        fresh = _doh_delivery_audit(
            now=self.now[0] + 899, stale_after_s=900)
        self.assertEqual(fresh["findings"], [])
        stale = _doh_delivery_audit(
            now=self.now[0] + 901, stale_after_s=900)
        self.assertIn("delivery_stale", stale["findings"])
        self.assertIn("encoded_proof_stale", stale["findings"])
        self.assertEqual(
            stale["stale_delivery_ids"],
            [planned["delivery"]["delivery_id"]])
        self.assertEqual(stale["status"], "attention")
        self.assertFalse(stale["ok"])

    def test_acked_received_not_stale(self):
        planned = self.plan()
        delivery_id = planned["delivery"]["delivery_id"]
        _doh_delivery_attempt(
            delivery_id, authorize=True, now=self.now[0],
            sender=lambda *a: {"ok": True,
                               "proof_level": "received"})
        out = _doh_delivery_audit(
            now=self.now[0] + 5000, stale_after_s=900)
        self.assertNotIn("delivery_stale", out["findings"])
        self.assertNotIn("encoded_proof_stale", out["findings"])

    def test_bounds_refuse_named(self):
        for bad, kind in (
                (-1, "stale_after_negative"),
                (True, "stale_after_not_finite_number"),
                (float("inf"), "stale_after_not_finite_number"),
                (999999, "stale_after_cap_exceeded")):
            out = _doh_delivery_audit(
                now=self.now[0], stale_after_s=bad)
            self.assertEqual(out["error_kind"], kind, bad)
            self.assertFalse(out["external_send_performed"])

    def test_fixture_labelled_in_audit(self):
        planned = self.plan()
        delivery_id = planned["delivery"]["delivery_id"]
        _doh_delivery_attempt(
            delivery_id, authorize=True, now=self.now[0],
            sender_kind="fixture",
            sender=lambda *a: {"ok": True,
                               "proof_level": "handed_off"})
        out = _doh_delivery_audit(now=self.now[0])
        self.assertIn("fixture_delivery_present",
                      out["findings"])
        self.assertEqual(out["fixture_delivery_ids"],
                         [delivery_id])

    def test_dead_letter_finding(self):
        planned = self.plan()
        delivery_id = planned["delivery"]["delivery_id"]
        _doh_delivery_attempt(
            delivery_id, authorize=True, now=self.now[0],
            sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        out = _doh_delivery_audit(now=self.now[0] + 60)
        self.assertIn("dead_letter_present", out["findings"])
        self.assertGreaterEqual(out["dead_letters"], 1)

    def test_verify_tamper_and_stale(self):
        self.plan()
        out = _doh_delivery_audit(now=self.now[0])
        for mutate in (
                lambda r: r.update(findings=["dead_letter_present"]),
                lambda r: r.update(fixed=True),
                lambda r: r.update(resolved=True),
                lambda r: r.update(
                    external_send_performed=True),
                lambda r: r.update(audit_id="0" * 16),
                lambda r: r.update(surprise=1)):
            forged = dict(out)
            mutate(forged)
            self.assertFalse(_doh_delivery_audit_verify(
                forged, now=self.now[0])["ok"], forged)
        self.assertFalse(_doh_delivery_audit_verify(
            "nope", now=self.now[0])["ok"])
        self.plan(channel="whatsapp",
                  recipient_ref="other-secret")
        self.assertFalse(_doh_delivery_audit_verify(
            out, now=self.now[0])["ok"])

    def test_audit_read_only(self):
        self.plan()
        before = _doh_delivery_status(now=self.now[0])
        _doh_delivery_audit(now=self.now[0] + 5000)
        after = _doh_delivery_status(now=self.now[0])
        self.assertEqual(before["deliveries"],
                         after["deliveries"])
        self.assertEqual(before["receipts"], after["receipts"])
        self.assertEqual(before["counters"], after["counters"])


class DohDeliveryAuditWatchTests(unittest.TestCase):
    """DoH delivery audit watch: previous receipt hash-
    verified, fresh audit re-derived, closed movement events,
    alert/changed/quiet, verify re-derives. Mirrored verbatim
    in the sibling organ's suite."""

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def plan(self, **overrides):
        kwargs = {"channel": "telegram",
                  "recipient_ref": "chat-watch-secret",
                  "authorize": True, "now": self.now[0]}
        kwargs.update(overrides)
        return _doh_delivery_plan(self.alert_id, **kwargs)

    def test_quiet_watch_and_verify(self):
        self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        out = _doh_delivery_audit_watch(prev, now=self.now[0])
        self.assertEqual(out["status"], "quiet", out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["events"], [])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["resolved"])
        self.assertTrue(_doh_delivery_audit_watch_verify(
            out, prev, now=self.now[0])["ok"])

    def test_stale_movement_alerts_no_leakage(self):
        self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        out = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 5000)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("new_finding", out["events"])
        self.assertIn("delivery_stale", out["new_findings"])
        self.assertIn("stale_increased", out["events"])
        blob = json.dumps(out)
        self.assertNotIn("chat-watch-secret", blob)
        self.assertNotIn("watch-secret.example", blob)
        self.assertTrue(_doh_delivery_audit_watch_verify(
            out, prev, now=self.now[0] + 5000)["ok"])

    def test_new_delivery_is_changed_not_alert(self):
        prev = _doh_delivery_audit(now=self.now[0])
        self.plan()
        out = _doh_delivery_audit_watch(prev, now=self.now[0])
        self.assertEqual(out["status"], "changed", out)
        self.assertEqual(out["events"], ["deliveries_changed"])
        self.assertEqual(out["deliveries_delta"], 1)

    def test_dead_letter_increase_alerts(self):
        planned = self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        out = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letters_increased", out["events"])
        self.assertIn("dead_letter_present",
                      out["new_findings"])
        self.assertGreaterEqual(out["dead_letters_delta"], 1)

    def test_fixture_increase_labelled_not_live(self):
        planned = self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sender_kind="fixture",
            sender=lambda *a: {"ok": True,
                               "proof_level": "handed_off"})
        out = _doh_delivery_audit_watch(prev, now=self.now[0])
        self.assertIn("fixture_increased", out["events"])
        self.assertIn("fixture_delivery_present",
                      out["new_findings"])
        self.assertFalse(out["external_send_performed"])

    def test_tampered_previous_refused_no_echo(self):
        self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        for mutate in (
                lambda r: r.update(deliveries=99),
                lambda r: r.update(fixed=True),
                lambda r: r.update(findings=["surprise_finding"]),
                lambda r: r.update(
                    secret_token="hunter2-secret-value"),
                lambda r: r.update(audit_id="0" * 16)):
            forged = dict(prev)
            mutate(forged)
            out = _doh_delivery_audit_watch(
                forged, now=self.now[0])
            self.assertEqual(out["status"], "refused", out)
            self.assertEqual(
                out["error_kind"], "previous_receipt_tampered")
            self.assertNotIn("hunter2-secret-value",
                             json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch(
            "nope", now=self.now[0])["error_kind"],
            "previous_receipt_tampered")

    def test_verify_tamper_and_stale(self):
        self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        out = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 5000)
        for mutate in (
                lambda r: r.update(events=[]),
                lambda r: r.update(status="quiet"),
                lambda r: r.update(new_findings=[]),
                lambda r: r.update(fixed=True),
                lambda r: r.update(resolved=True),
                lambda r: r.update(
                    external_send_performed=True),
                lambda r: r.update(watch_id="0" * 16),
                lambda r: r.update(surprise=1)):
            forged = dict(out)
            mutate(forged)
            self.assertFalse(_doh_delivery_audit_watch_verify(
                forged, prev, now=self.now[0] + 5000)["ok"],
                forged)
        self.assertFalse(_doh_delivery_audit_watch_verify(
            out, prev, now=self.now[0])["ok"])
        self.assertFalse(_doh_delivery_audit_watch_verify(
            "nope", prev, now=self.now[0])["ok"])

    def test_watch_read_only(self):
        self.plan()
        prev = _doh_delivery_audit(now=self.now[0])
        before = _doh_delivery_status(now=self.now[0])
        _doh_delivery_audit_watch(prev, now=self.now[0] + 5000)
        after = _doh_delivery_status(now=self.now[0])
        self.assertEqual(before["deliveries"],
                         after["deliveries"])
        self.assertEqual(before["receipts"], after["receipts"])
        self.assertEqual(before["counters"], after["counters"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR355/PR356 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Hash-chain/envelope recomputation, ack/nack/
    partial/dead-letter/retry/fixture completeness,
    dedupe/cooldown/ack-replay, fixture-as-live and
    ack-as-fixed critical, secret refusal no echo,
    caps refuse named, sealed thresholds incl.
    require_no_fixture_delivery, receipt-only.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch4_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan5(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan5(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan5(watch)
        self.assertEqual(self.execute6(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute6(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute6(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute6(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan5(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch4_changed()
        self.assertEqual(self.plan5(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan5(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute6(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute6(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch4_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan5(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan5(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute6(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch4_changed()
        plan = self.plan5(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch4_quiet()
        self.assertEqual(self.plan5(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan5(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(
        unittest.TestCase):
    """Delivery audit + audit-watch over PR430/PR431 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Read-only hash recomputation, completeness incl.
    partial_present/partial_receipts_total and sealed
    strict-bool require_no_partial_delivery,
    dedupe/cooldown/ack-replay, fixture-as-live/
    ack-as-fixed critical, secret refusal no echo,
    caps refuse named, closed findings/events,
    verify re-derives, receipt-only, library-only
    sealed spec, fixture != live, ack != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain4()
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["nack_receipts_total"], 0)
        self.assertEqual(
            audit["partial_receipts_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        changed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch)
        fixture = self.execute8(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain4()
        fixture2 = self.execute8(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain4()
        claimed = dict(receipt, fixed=True)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain4()
        forged = dict(receipt, token="secret-marker-value")
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain4()
        second = self.execute8(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute8(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute8(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "partial_present",
                        "nack_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertEqual(audit["nack_receipts_total"], 1)
        self.assertEqual(
            audit["partial_receipts_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        self.assertIn("nack_present", out["events"])
        self.assertIn("partial_present", out["events"])
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute8(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute8(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify(
            audit, [receipt], plan, watch)["ok"])
        alert = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch6_changed()
        other_plan = self.plan7(other_watch)
        other_prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], other_plan, other_watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(require_no_nack_delivery=1),
                 "require_no_nack_delivery_must_be_bool"),
                (dict(require_no_partial_delivery=1),
                 "require_no_partial_delivery_must_be_bool")):
            out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present", spec["findings"])
        self.assertIn("nack_present",
                      spec["watch_events"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present", spec["findings"])
        self.assertIn("partial_present",
                      spec["watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])


class DohDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(
        unittest.TestCase):
    """Audit-watch delivery over PR484 receipts.

    Mirrored verbatim in the sibling organ's suite.
    Injected sender only, strict-bool authorize,
    hash-verified audit-watch + previous, sealed
    spec/thresholds incl.
    require_no_retry_exhausted_delivery and
    retry_exhausted_present/
    retry_exhausted_receipts_total re-derived
    (partial/nack fields likewise still carried),
    dedupe/cooldown named refusals, bounded
    retry/dead-letter, masked/hashed, secret
    refusal no echo, closed findings/events,
    hash receipt + verify re-derives, receipt-only,
    fixture != live, ack/watch/cleared != fixed.
    """

    def setUp(self):
        _doh_cache_clear()
        self.now = [4000.0]
        self.recorded = [0]
        result = _doh_alert_evaluate(
            now=self.now[0], observability=self.snap([
                self.event("private_reanswer",
                           "private_reanswer")]))
        self.alert_id = result["fired"][0]["alert_id"]
        self._chain = None

    def event(self, kind, reason, host="watch-secret.example"):
        self.recorded[0] += 1
        return {"seq": self.recorded[0], "kind": kind,
                "host_hash": hashlib.sha256(
                    host.encode()).hexdigest()[:16],
                "families": [4], "reason_kind": reason,
                "at_monotonic": self.now[0]}

    def snap(self, events):
        self.recorded[0] += 1
        return {"events": events,
                "events_recorded": self.recorded[0],
                "hit_ratio_basis": {"hits": 0, "misses": 0,
                                    "negative_hits": 0}}

    def chain(self):
        if self._chain is not None:
            return self._chain
        planned = _doh_delivery_plan(
            self.alert_id, channel="telegram",
            recipient_ref="ops-secret-recipient",
            authorize=True, now=self.now[0])
        prev = _doh_delivery_audit(now=self.now[0])
        _doh_delivery_attempt(
            planned["delivery"]["delivery_id"], authorize=True,
            now=self.now[0], sleeper=lambda seconds: None,
            sender=lambda *a: {"ok": False,
                               "error_kind": "timeout"})
        watch = _doh_delivery_audit_watch(
            prev, now=self.now[0] + 60)
        self.assertEqual(watch["status"], "alert", watch)
        plan = _doh_delivery_audit_watch_delivery_plan(
            watch, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=64, now=10000.0)
        watch2 = _doh_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = _doh_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            [], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit([], plan, watch)
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_execute(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(plan, watch)["ok"])
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        spec = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present",
                      spec["audit_findings"])
        self.assertIn("partial_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_findings"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_watch_events"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch8_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan9(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan9(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan9(watch)
        self.assertEqual(self.execute10(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute10(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute10(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute10(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan9(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch8_changed()
        self.assertEqual(self.plan9(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan9(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, chunk_chars=128,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute10(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute10(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch8_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan9(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan9(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(_doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            forged_plan, watch)["ok"])
        refused = self.execute10(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt_verify(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch8_changed()
        plan = self.plan9(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch8_quiet()
        self.assertEqual(self.plan9(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan9(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = _doh_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("require_no_partial_delivery:",
                      digest)
        self.assertIn("partial_receipts_total:", digest)
        self.assertIn(
            "require_no_retry_exhausted_delivery:",
            digest)
        self.assertIn(
            "retry_exhausted_receipts_total:", digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)

