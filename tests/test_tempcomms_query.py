"""Wave 112: tempcomms_query composition over temp mail/number rungs."""
from nomorals.tools.temp_comms import (format_tempcomms_query,
                                       tempcomms_query)


class _Svc:
    def domains(self):
        return {"ok": True, "action": "domains", "rungs": [
            {"provider": "mail.tm", "domains": ["a.com", "b.com"]},
            {"provider": "mail.gw", "domains": ["c.com"]}]}

    def create(self, provider):
        return {"ok": True, "action": "create",
                "provider": "mail.tm", "address": "x@a.com",
                "password": "s3cret-once", "receive_only": True}

    def mail_inbox(self, address, password, provider, limit):
        rows = [{"id": str(i), "from": "a@b.c",
                 "subject": f"s{i}"} for i in range(5)]
        return {"ok": True, "action": "inbox", "address": address,
                "messages": rows[:limit], "count": min(limit, 5),
                "total_items": 5, "truncated": limit < 5}

    def mail_message(self, *a):
        return {"ok": True, "action": "message", "subject": "hi"}

    def mail_delete(self, *a):
        return {"ok": True, "action": "delete", "deleted": True}

    def numbers(self, country, provider, limit):
        rows = [{"number": f"+1555000{i}", "provider": "simcodes",
                 "online": True} for i in range(4)]
        return {"ok": True, "action": "list", "numbers": rows[:limit],
                "count": min(limit, 4), "warning": "PUBLIC"}

    def sms_inbox(self, number, provider, inbox_id, country, limit):
        rows = [{"sender": "Bank", "body": "code 123456",
                 "code": "123456"}]
        return {"ok": True, "action": "inbox",
                "messages": rows[:limit], "warning": "PUBLIC"}

    def providers(self):
        return {"ok": True, "action": "providers",
                "provider_rows": [{"provider": "7sim"},
                                  {"provider": "simcodes"}],
                "warning": "PUBLIC"}


class _Down(_Svc):
    def create(self, provider):
        return {"ok": False, "error_kind": "rung_failed",
                "error": "every rung failed; none invented"}

    def mail_inbox(self, *a):
        return {"ok": False, "error_kind": "refused",
                "error": "credentials refused"}


def test_create_password_never_rendered():
    out = tempcomms_query("mail-create", service=_Svc())
    assert out["ok"] and out["address"] == "x@a.com"
    assert "s3cret-once" not in format_tempcomms_query(out)


def test_domains_paged_across_rungs():
    p1 = tempcomms_query("mail-domains", limit=2, service=_Svc())
    assert p1["total"] == 3 and p1["has_more"] is True
    p2 = tempcomms_query("mail-domains", limit=2, offset=2,
                         service=_Svc())
    assert [d["domain"] for d in p2["domains"]] == ["c.com"]
    assert p2["has_more"] is False


def test_mail_inbox_paged_total_known():
    out = tempcomms_query("mail-inbox", address="x@a.com",
                          password="pw", limit=2, offset=4,
                          service=_Svc())
    assert out["ok"] and out["total"] == 5
    assert [m["subject"] for m in out["messages"]] == ["s4"]
    assert out["has_more"] is False


def test_numbers_paged_probe_has_more():
    out = tempcomms_query("number-list", limit=2, service=_Svc())
    assert out["count"] == 2 and out["has_more"] is True
    assert out["total_is_floor"] is True
    assert "PUBLIC" in format_tempcomms_query(
        tempcomms_query("number-inbox", number="+15550001",
                        service=_Svc()))


def test_providers_and_status_no_network():
    out = tempcomms_query("providers", limit=1, offset=1,
                          service=_Svc())
    assert out["providers"][0]["provider"] == "simcodes"
    for action in ("status", "home"):
        out = tempcomms_query(action)
        assert out["ok"] and "mail-create" in out["actions"]
        assert out["receive_only"] is True


def test_bad_input_before_network():
    for kwargs in ({"action": "nope"},
                   {"action": "mail-create", "provider": "evil"},
                   {"action": "mail-inbox", "address": "bad",
                    "password": "pw"},
                   {"action": "mail-inbox", "address": "x@a.com"},
                   {"action": "mail-message", "address": "x@a.com",
                    "password": "pw"},
                   {"action": "number-list", "country": "usa"},
                   {"action": "number-inbox", "number": "abc"},
                   {"action": "providers", "limit": True},
                   {"action": "providers", "limit": 0},
                   {"action": "providers", "offset": -1}):
        out = tempcomms_query(service=_Svc(), **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs


def test_error_kinds_preserved():
    out = tempcomms_query("mail-create", service=_Down())
    assert not out["ok"] and out["error_kind"] == "upstream"
    out = tempcomms_query("mail-inbox", address="x@a.com",
                          password="pw", service=_Down())
    assert not out["ok"] and out["error_kind"] == "refused"
