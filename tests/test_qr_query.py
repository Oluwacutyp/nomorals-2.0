"""Wave 98: qr_query composition over the maker rungs."""
from nomorals.tools.qr import build_payload, qr_query


def test_status_and_types_paged():
    out = qr_query("status")
    assert out["ok"] and "wifi" in out["kinds"]
    page1 = qr_query("types", limit=3)
    page2 = qr_query("types", limit=3, offset=3)
    assert page1["total"] == 8 and page1["has_more"]
    kinds = [r["kind"] for r in page1["types"] + page2["types"]]
    assert len(kinds) == len(set(kinds)) == 6


def test_wifi_payload_escaping_and_validation():
    out = qr_query("payload", kind="wifi",
                   fields={"ssid": "Home;Net", "password": "p:w"})
    assert out["payload"] == r"WIFI:T:WPA;S:Home\;Net;P:p\:w;;"
    assert qr_query("payload", kind="wifi",
                    fields={"ssid": "x"})["error_kind"] == "bad_input"
    open_net = qr_query("payload", kind="wifi",
                        fields={"ssid": "Cafe",
                                "security": "nopass"})
    assert open_net["payload"] == "WIFI:T:NOPASS;S:Cafe;;"


def test_vcard_email_geo_payloads():
    card = build_payload("vcard", {"name": "Ada Lovelace",
                                   "phone": "+2348000000000"})
    assert card.startswith("BEGIN:VCARD") and "FN:Ada" in card
    mail = build_payload("email", {"to": "a@b.c",
                                   "subject": "hi there"})
    assert mail == "mailto:a@b.c?subject=hi%20there"
    assert build_payload("geo", {"lat": "6.52", "lon": "3.38"}) \
        == "geo:6.52,3.38"
    bad = qr_query("payload", kind="geo",
                   fields={"lat": "999", "lon": "0"})
    assert bad["error_kind"] == "bad_input"


def test_make_uses_seam_and_names_unavailable():
    out = qr_query("make", text="https://example.com",
                   kind="url", make_fn=lambda p: b"PNG:" + p.encode())
    assert out["ok"] and out["png"].startswith(b"PNG:https://")
    def boom(_p):
        raise RuntimeError("qrcode library absent")
    down = qr_query("make", text="x", make_fn=boom)
    assert down["error_kind"] == "unavailable"
    assert qr_query("make", text="")["error_kind"] == "bad_input"


def test_decode_paged_and_empty_honest():
    codes = [{"type": "QRCODE", "data": f"code-{i}"}
             for i in range(5)]
    out = qr_query("decode", image=b"img", limit=2, offset=4,
                   read_fn=lambda _d: codes)
    assert out["total"] == 5 and out["count"] == 1
    assert not out["has_more"]
    empty = qr_query("decode", image=b"img",
                     read_fn=lambda _d: [])
    assert "No QR code found" in empty["text"]
    assert qr_query("decode")["error_kind"] == "bad_input"


def test_bad_action_and_paging_rejected():
    assert qr_query("nope")["error_kind"] == "bad_input"
    assert qr_query("types", limit=True)["error_kind"] == "bad_input"
    assert qr_query("types", offset=-1)["error_kind"] == "bad_input"
    assert qr_query("payload", kind="nope",
                    fields={})["error_kind"] == "bad_input"


def test_url_scheme_added_text_kept():
    assert build_payload("url", {"url": "example.com"}) \
        == "https://example.com"
    assert build_payload("text", {"text": "hello"}) == "hello"
    assert build_payload("sms", {"number": "+123",
                                 "body": "hi"}) == "SMSTO:+123:hi"
