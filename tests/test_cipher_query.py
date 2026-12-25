"""Wave 122: cipher_query composition over classic/HMAC/core AES."""
from __future__ import annotations

from nomorals.tools.cipher import (cipher_query, cipher_tool,
                                   format_cipher_query)


def test_status_algorithms_paged():
    out = cipher_query("status")
    assert out["ok"] and out["format"] == "nmc1:v1"
    assert "caesar" in out["classic"] and "sha256" in out["hashes"]
    assert "Cipher ready" in format_cipher_query(out)
    p1 = cipher_query("algorithms", limit=5)
    p2 = cipher_query("algorithms", limit=5, offset=5)
    assert p1["count"] == 5 and p1["has_more"] is True
    names = [r["algorithm"]
             for r in p1["algorithms"] + p2["algorithms"]]
    assert len(names) == len(set(names))  # no repeat/skip
    assert p1["total"] == 14
    assert "more" in format_cipher_query(p1)


def test_classic_round_trips():
    enc = cipher_query("classic", data="hello", algorithm="caesar",
                       shift=3)
    assert enc["data"] == "khoor"
    dec = cipher_query("classic", data=enc["data"],
                       algorithm="caesar", shift=3, decrypt=True)
    assert dec["data"] == "hello"
    vig = cipher_query("classic", data="attack",
                       algorithm="vigenere", keyword="key")
    back = cipher_query("classic", data=vig["data"],
                        algorithm="vigenere", keyword="key",
                        decrypt=True)
    assert back["data"] == "attack"
    assert "key" not in str(vig)  # keyword never echoed
    b64 = cipher_query("classic", data="hi", algorithm="b64")
    assert cipher_query("classic", data=b64["data"],
                        algorithm="b64",
                        decrypt=True)["data"] == "hi"
    xor = cipher_query("classic", data="hello", algorithm="xor",
                       key="k")
    assert cipher_query("classic", data=xor["data"],
                        algorithm="xor", key="k",
                        decrypt=True)["data"] == "hello"


def test_classic_unknown_never_plaintext():
    # Root fix: unknown classic algorithm used to return the
    # plaintext dressed as ciphertext.
    out = cipher_query("classic", data="secret",
                       algorithm="rot99")
    assert not out["ok"] and out["error_kind"] == "bad_input"
    assert "secret" not in str(out)
    legacy = cipher_tool("classic", data="secret",
                         algorithm="rot99")
    assert "error" in legacy and legacy.get("data") != "secret"
    bad = cipher_query("classic", data="!!!not-b64!!!",
                       algorithm="b64", decrypt=True)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    nokey = cipher_query("classic", data="x",
                         algorithm="vigenere")
    assert not nokey["ok"]


def test_hash_hmac_known_vectors():
    out = cipher_query("hash", data="abc")
    assert out["digest"].startswith("ba7816bf")
    assert cipher_query("hash", data="abc",
                        algorithm="md5")["digest"].startswith(
                            "90015098")
    assert not cipher_query("hash", data="abc",
                            algorithm="crc99")["ok"]
    mac = cipher_query("hmac", data="msg", key="k")
    assert mac["ok"] and len(mac["digest"]) == 64
    assert "k" != mac["digest"] and mac["digest"] in \
        format_cipher_query(mac)
    assert not cipher_query("hmac", data="msg")["ok"]


def test_encrypt_decrypt_round_trip_no_secret_echo():
    enc = cipher_query("encrypt", data="secret text",
                       passphrase="pw123", iterations=1000)
    assert enc["ok"] and enc["blob"].startswith("nmc1:v1:")
    assert "pw123" not in str(enc)
    assert "pw123" not in format_cipher_query(enc)
    dec = cipher_query("decrypt", blob=enc["blob"],
                       passphrase="pw123")
    assert dec["data"] == "secret text"
    cbc = cipher_query("encrypt", data="cbc me",
                       passphrase="pw123", mode="cbc",
                       iterations=1000)
    assert cbc["mode"] == "cbc"
    assert cipher_query("decrypt", blob=cbc["blob"],
                        passphrase="pw123")["data"] == "cbc me"


def test_decrypt_wrong_secret_refused_no_plaintext():
    enc = cipher_query("encrypt", data="secret text",
                       passphrase="pw123", iterations=1000)
    out = cipher_query("decrypt", blob=enc["blob"],
                       passphrase="wrong")
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "secret text" not in str(out)
    malformed = cipher_query("decrypt", blob="not-a-blob",
                             passphrase="pw123")
    assert not malformed["ok"]
    assert malformed["error_kind"] == "bad_input"
    assert not cipher_query("encrypt", data="x")["ok"]
    gcm = cipher_query("encrypt", data="x", passphrase="pw",
                       mode="gcm")
    assert not gcm["ok"] and "gcm" in gcm["error"]


def test_validation_before_work():
    assert not cipher_query("nope")["ok"]
    assert not cipher_query("algorithms", limit=True)["ok"]
    assert not cipher_query("algorithms", limit=0)["ok"]
    assert not cipher_query("algorithms", offset=-1)["ok"]
    assert not cipher_query("classic", data="x",
                            algorithm="caesar", shift=True)["ok"]
    assert not cipher_query("classic", data="x",
                            algorithm="caesar",
                            decrypt="yes")["ok"]
    assert not cipher_query("encrypt", data="x",
                            passphrase="pw",
                            iterations=-5)["ok"]
    assert not cipher_query("hash")["ok"]
