"""Temp comms organ tests (Wave-1 temp-comms parity).

Fixture transports only — no network. The rungs are mail.tm /
mail.gw (Hydra protocol) for tempmail and Devon's existing
accounts.temp_sms providers for tempnumber; these tests pin the
honesty contract: no invented address/number, credentials shown
once and never stored, public-number warning on every result,
rung failures named, schema truth at registration.
"""

from __future__ import annotations

import inspect
import unittest
import urllib.error

from nomorals.tools import temp_comms


def _hydra(members):
    return {"hydra:member": members, "hydra:totalItems": len(members)}


class _MailTransport:
    """Scripted Hydra rung: domains -> account -> token -> inbox."""

    def __init__(self, domains=("example.test",), fail_hosts=(),
                 gw_domains=("gw.test",)):
        self.domains = domains
        self.gw_domains = gw_domains
        self.fail_hosts = fail_hosts
        self.calls = []

    def __call__(self, method, url, payload, token):
        self.calls.append((method, url, payload, token))
        if any(host in url for host in self.fail_hosts):
            raise OSError("rung down")
        if url.endswith("/domains"):
            domains = (self.gw_domains if "api.mail.gw" in url
                       else self.domains)
            return _hydra([{"domain": d, "isActive": True}
                           for d in domains])
        if url.endswith("/accounts") and method == "POST":
            return {"id": "acct-1", "address": payload["address"]}
        if url.endswith("/token"):
            if payload["password"] == "wrong":
                raise urllib.error.HTTPError(
                    url, 401, "unauthorized", {}, None)
            return {"token": "tok-1", "id": "acct-1"}
        if url.endswith("/messages") and method == "GET":
            assert token == "tok-1"
            return _hydra([{
                "id": "msg-1",
                "from": {"address": "noreply@svc.test"},
                "subject": "Your code is 482916",
                "intro": "Use 482916 to verify",
                "seen": False,
                "createdAt": "2026-12-25T00:00:00+00:00",
            }])
        if "/messages/" in url:
            return {"id": "msg-1",
                    "from": {"address": "noreply@svc.test"},
                    "subject": "Verify",
                    "text": "Your verification code is 482916.",
                    "attachments": [{"filename": "a.pdf",
                                     "contentType": "application/pdf",
                                     "size": 12}]}
        if "/accounts/" in url and method == "GET":
            return {"id": url.rsplit("/", 1)[-1],
                    "address": "abc@example.test"}
        if "/accounts/" in url and method == "DELETE":
            return {}
        raise AssertionError(f"unexpected call {method} {url}")


class TempmailTests(unittest.TestCase):
    def test_create_returns_address_password_once_attributed(self):
        out = temp_comms.tempmail("create",
                                  transport=_MailTransport())
        self.assertTrue(out["ok"])
        self.assertTrue(out["address"].endswith("@example.test"))
        self.assertGreaterEqual(len(out["password"]), 20)
        self.assertEqual(out["provider"], "mail.tm")
        self.assertEqual(out["source_url"], "https://mail.tm")
        self.assertTrue(out["receive_only"])
        self.assertIn("shown once", out["warning"])

    def test_create_falls_through_empty_rung_to_next(self):
        transport = _MailTransport(fail_hosts=("api.mail.tm",))
        out = temp_comms.tempmail("create", transport=transport)
        self.assertTrue(out["ok"])
        self.assertEqual(out["provider"], "mail.gw")

    def test_create_all_rungs_down_named_no_fake_address(self):
        transport = _MailTransport(domains=(), gw_domains=())
        out = temp_comms.tempmail("create", transport=transport)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("no address was invented", out["error"])
        self.assertNotIn("address", out)

    def test_create_address_mismatch_refused(self):
        class Lying(_MailTransport):
            def __call__(self, method, url, payload, token):
                if url.endswith("/accounts") and method == "POST":
                    return {"id": "x", "address": "other@evil.test"}
                return super().__call__(method, url, payload, token)

        out = temp_comms.tempmail("create", transport=Lying())
        self.assertFalse(out["ok"])
        self.assertIn("mismatch", out["error"])

    def test_domains_names_empty_rungs(self):
        out = temp_comms.tempmail(
            "domains", transport=_MailTransport(domains=(), gw_domains=()))
        self.assertFalse(out["ok"])
        self.assertEqual(len(out["rungs"]), 2)

    def test_inbox_extracts_code_and_requires_password(self):
        out = temp_comms.tempmail(
            "inbox", address="abc@example.test", password="pw",
            transport=_MailTransport())
        self.assertTrue(out["ok"])
        self.assertEqual(out["messages"][0]["code"], "482916")
        missing = temp_comms.tempmail(
            "inbox", address="abc@example.test",
            transport=_MailTransport())
        self.assertEqual(missing["error_kind"], "bad_input")

    def test_inbox_wrong_password_is_refused_not_rung_failed(self):
        out = temp_comms.tempmail(
            "inbox", address="abc@example.test", password="wrong",
            transport=_MailTransport())
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "refused")

    def test_message_full_body_and_traversal_refused(self):
        out = temp_comms.tempmail(
            "message", address="abc@example.test", password="pw",
            message_id="msg-1", transport=_MailTransport())
        self.assertTrue(out["ok"])
        self.assertEqual(out["message"]["code"], "482916")
        self.assertEqual(out["message"]["attachments"][0]["filename"],
                         "a.pdf")
        bad = temp_comms.tempmail(
            "message", address="abc@example.test", password="pw",
            message_id="../accounts", transport=_MailTransport())
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_delete_and_unknown_action_and_provider(self):
        out = temp_comms.tempmail(
            "delete", address="abc@example.test", password="pw",
            account_id="acct-1", transport=_MailTransport())
        self.assertTrue(out["deleted"])
        self.assertEqual(
            temp_comms.tempmail("send")["error_kind"], "bad_input")
        self.assertEqual(
            temp_comms.tempmail("create", provider="nope")
            ["error_kind"], "bad_input")
        self.assertEqual(
            temp_comms.tempmail("inbox", address="not-an-email",
                                password="pw")["error_kind"],
            "bad_input")


class _FakeNumber:
    def __init__(self, number="+15304031584"):
        self.number = number
        self.masked = "+1530403****"
        self.country = "us"
        self.country_name = "United States"
        self.provider = "simcodes"
        self.inbox_id = "15304031584"
        self.online = True
        self.freshness = 0.9


class _FakeSmsProvider:
    name = "simcodes"

    def __init__(self, numbers=(_FakeNumber(),)):
        self._numbers = list(numbers)

    def probe(self):
        return True

    def list_numbers(self, country="us", limit=20):
        return self._numbers[:limit]

    def get_messages(self, number, limit=20):
        from nomorals.accounts.temp_sms import SmsMessage

        return [SmsMessage(sender="SVC", body="code 731204",
                           received="2 minutes ago")]


class TempnumberTests(unittest.TestCase):
    def test_list_carries_public_warning_everywhere(self):
        out = temp_comms.tempnumber(
            "list", providers={"simcodes": _FakeSmsProvider(),
                               "7sim": _FakeSmsProvider(())})
        self.assertTrue(out["ok"])
        self.assertIn("PUBLIC shared number", out["warning"])
        self.assertIn("PUBLIC shared number",
                      out["numbers"][0]["warning"])
        self.assertTrue(out["numbers"][0]["public"])

    def test_list_empty_everywhere_named_no_invented_number(self):
        out = temp_comms.tempnumber(
            "list", providers={"simcodes": _FakeSmsProvider(()),
                               "7sim": _FakeSmsProvider(())})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("none was invented", out["error"])

    def test_inbox_extracts_code_with_warning(self):
        out = temp_comms.tempnumber(
            "inbox", number="+15304031584",
            providers={"simcodes": _FakeSmsProvider()})
        self.assertTrue(out["ok"])
        self.assertEqual(out["messages"][0]["code"], "731204")
        self.assertIn("PUBLIC", out["warning"])

    def test_bad_country_number_action_named(self):
        self.assertEqual(temp_comms.tempnumber(
            "list", country="usa")["error_kind"], "bad_input")
        self.assertEqual(temp_comms.tempnumber(
            "inbox", number="call-me")["error_kind"], "bad_input")
        self.assertEqual(temp_comms.tempnumber(
            "send")["error_kind"], "bad_input")
        self.assertEqual(temp_comms.tempnumber(
            "list", provider="nope")["error_kind"], "bad_input")

    def test_providers_lists_existing_organ(self):
        out = temp_comms.tempnumber("providers")
        self.assertTrue(out["ok"])
        self.assertIn("simcodes", out["providers"])


class BreakerRegressionTests(unittest.TestCase):
    def test_password_only_to_owning_rung(self):
        transport = _MailTransport()
        out = temp_comms.tempmail(
            "inbox", address="abc@gw.test", password="pw",
            transport=transport)
        self.assertTrue(out["ok"])
        token_hosts = [u for m, u, _, _ in transport.calls
                       if u.endswith("/token")]
        self.assertEqual(token_hosts, ["https://api.mail.gw/token"])

    def test_unknown_domain_password_sent_nowhere(self):
        transport = _MailTransport()
        out = temp_comms.tempmail(
            "inbox", address="abc@nowhere.test", password="pw",
            transport=transport)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertFalse(any(u.endswith("/token")
                             for _, u, _, _ in transport.calls))

    def test_ambiguous_domain_requires_provider(self):
        transport = _MailTransport(gw_domains=("example.test",))
        out = temp_comms.tempmail(
            "inbox", address="abc@example.test", password="pw",
            transport=transport)
        self.assertEqual(out["error_kind"], "bad_input")
        self.assertFalse(any(u.endswith("/token")
                             for _, u, _, _ in transport.calls))

    def test_mismatch_orphan_deleted(self):
        class Lying(_MailTransport):
            def __call__(self, method, url, payload, token):
                if url.endswith("/accounts") and method == "POST":
                    return {"id": "orphan-1",
                            "address": "other@example.test"}
                return super().__call__(method, url, payload, token)

        transport = Lying()
        out = temp_comms.tempmail("create", transport=transport)
        self.assertFalse(out["ok"])
        deletes = [u for m, u, _, _ in transport.calls
                   if m == "DELETE"]
        self.assertEqual(len(deletes), 2)  # one per rung attempt
        self.assertIn("orphan cleanup: deleted", out["error"])

    def test_delete_ownership_refused(self):
        out = temp_comms.tempmail(
            "delete", address="abc@example.test", password="pw",
            account_id="someone-else", transport=_MailTransport())
        # Fixture GET echoes id but address abc@ matches; use a
        # transport whose account belongs to another address.
        class Other(_MailTransport):
            def __call__(self, method, url, payload, token):
                if "/accounts/" in url and method == "GET":
                    return {"id": "someone-else",
                            "address": "victim@example.test"}
                return super().__call__(method, url, payload, token)

        transport = Other()
        out = temp_comms.tempmail(
            "delete", address="abc@example.test", password="pw",
            account_id="someone-else", transport=transport)
        self.assertEqual(out["error_kind"], "refused")
        self.assertFalse(any(m == "DELETE"
                             for m, _, _, _ in transport.calls))

    def test_message_404_cascades(self):
        class First404(_MailTransport):
            def __call__(self, method, url, payload, token):
                if "/messages/" in url and "api.mail.tm" in url:
                    raise urllib.error.HTTPError(
                        url, 404, "not found", {}, None)
                return super().__call__(method, url, payload, token)

        original = temp_comms._password_rungs
        temp_comms._password_rungs = lambda a, p, t: (
            list(temp_comms._MAIL_RUNGS), [])
        try:
            out = temp_comms.tempmail(
                "message", address="abc@example.test",
                password="pw", message_id="msg-1",
                transport=First404())
        finally:
            temp_comms._password_rungs = original
        self.assertTrue(out["ok"])
        self.assertEqual(out["provider"], "mail.gw")

    def test_isactive_string_false_not_active(self):
        class Stringy(_MailTransport):
            def __call__(self, method, url, payload, token):
                if url.endswith("/domains"):
                    return _hydra([{"domain": "example.test",
                                    "isActive": "false"}])
                return super().__call__(method, url, payload, token)

        out = temp_comms.tempmail("domains", transport=Stringy())
        self.assertFalse(out["ok"])

    def test_inbox_pagination_labelled(self):
        class Many(_MailTransport):
            def __call__(self, method, url, payload, token):
                if url.endswith("/messages") and method == "GET":
                    return {"hydra:member": [{
                        "id": "m1", "from": {"address": "a@b.test"},
                        "subject": "hi", "intro": "",
                        "seen": False}],
                        "hydra:totalItems": 250}
                return super().__call__(method, url, payload, token)

        out = temp_comms.tempmail(
            "inbox", address="abc@example.test", password="pw",
            transport=Many())
        self.assertEqual(out["total_items"], 250)
        self.assertTrue(out["truncated"])
        self.assertIn("showing 1 of 250", out["text"])

    def test_code_needs_context(self):
        self.assertEqual(
            temp_comms._extract_code("Order 87654321 confirmed"), "")
        self.assertEqual(
            temp_comms._extract_code("Your code is 482916"),
            "482916")
        self.assertEqual(
            temp_comms._extract_code("482916 is your OTP"), "482916")

    def test_tempnumber_merges_sorts_freshest_online(self):
        stale = _FakeNumber("+10000000001")
        stale.online, stale.freshness = False, 0.99
        fresh = _FakeNumber("+10000000002")
        fresh.online, fresh.freshness = True, 0.5
        out = temp_comms.tempnumber(
            "list",
            providers={"simcodes": _FakeSmsProvider((stale,)),
                       "7sim": _FakeSmsProvider((fresh,))})
        self.assertTrue(out["ok"])
        self.assertEqual(out["numbers"][0]["number"],
                         "+10000000002")
        self.assertEqual(out["numbers"][0]["provider"], "7sim")
        self.assertIn("offline", out["text"])
        self.assertEqual(out["providers_consulted"],
                         ["simcodes", "7sim"])

    def test_tempnumber_inbox_rows_carry_warning(self):
        out = temp_comms.tempnumber(
            "inbox", number="+15304031584",
            providers={"simcodes": _FakeSmsProvider()})
        self.assertIn("PUBLIC", out["messages"][0]["warning"])
        self.assertTrue(out["messages"][0]["public"])

    def test_providers_action_has_provenance(self):
        out = temp_comms.tempnumber("providers")
        self.assertTrue(out["source"])
        self.assertTrue(out["retrieved_at"])
        self.assertIn("PUBLIC",
                      out["provider_rows"][0]["warning"])



class RegistrationTests(unittest.TestCase):
    def test_schema_truth_declared_params_match_handlers(self):
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured[name] = kwargs

                def deco(fn):
                    captured[name]["handler"] = fn
                    return fn
                return deco

        temp_comms.register(FakeRegistry())
        self.assertEqual(sorted(captured),
                         ["tempmail", "tempnumber"])
        for name, spec in captured.items():
            declared = set(spec["parameters"])
            params = set(inspect.signature(
                spec["handler"]).parameters)
            self.assertEqual(declared, params, name)
            self.assertIs(spec["needs_brain"], False, name)
        self.assertIs(captured["tempmail"]["annotations"]
                      ["idempotent"], False)
        self.assertIs(captured["tempnumber"]["annotations"]
                      ["idempotent"], True)
        self.assertTrue(captured["tempnumber"]["read_only"])


if __name__ == "__main__":
    unittest.main()
