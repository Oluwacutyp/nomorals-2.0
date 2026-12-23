"""Wave-14 scam intel: identity evidence (domains/headers/indicators)."""

from __future__ import annotations

from nomorals.scam.intel import identity
from nomorals.scam.intel.identity import (
    assess_domain,
    assess_email_headers,
    edit_distance,
    extract_indicators,
    homoglyph_normalize,
)


def test_homoglyph_typosquat_and_official():
    assert homoglyph_normalize("pаypal") == "paypal"  # Cyrillic а
    assert edit_distance("paypal", "paypa1") == 1
    assert edit_distance("same", "same") == 0
    official = assess_domain("https://www.paypal.com/login")
    assert official["flags"] == []
    assert official["official_brand"] == "paypal"
    lookalike = assess_domain("paypa1.com")
    assert lookalike["flags"]
    assert lookalike["weight"] >= 2
    embedded = assess_domain("paypal-secure-login.example")
    assert "brand_embedded" in embedded["flags"]
    wrong_tld = assess_domain("paypal.xyz")
    assert "brand_on_wrong_tld" in wrong_tld["flags"]
    puny = assess_domain("xn--pypal-4ve.com")
    assert "punycode" in puny["flags"]
    clean = assess_domain("example.com")
    assert clean["weight"] == 0
    assert identity.BRAND_DOMAINS["paypal"] == ("paypal.com",)


def test_email_header_authentication_and_impersonation():
    bad = assess_email_headers({
        "From": "PayPal Support <alerts@paypa1-secure.example>",
        "Reply-To": "help@other.example",
        "Return-Path": "<bounce@third.example>",
        "Authentication-Results":
            "mx.example; spf=fail dkim=fail dmarc=fail"})
    assert {"spf_fail", "dkim_fail", "dmarc_fail",
            "reply-to_mismatch", "return-path_mismatch",
            "display_name_impersonation"} <= set(bad["flags"])
    assert not bad["verified_auth"]
    good = assess_email_headers({
        "From": "PayPal <service@paypal.com>",
        "Authentication-Results":
            "mx; spf=pass dkim=pass dmarc=pass"})
    assert good["verified_auth"]
    assert good["flags"] == []
    missing = assess_email_headers({"From": "a@example.com"})
    assert "auth_results_missing" in missing["flags"]
    assert not missing["verified_auth"]  # absence is not a pass


def test_indicator_extraction():
    eth = "0x" + "ab" * 20
    indicators = extract_indicators(
        f"mail Help@Evil.Example, call +1 (555) 123-4567, "
        f"send to {eth}, see https://evil.example/login")
    assert indicators["emails"] == ["help@evil.example"]
    assert "evil.example" in indicators["domains"]
    assert indicators["eth_wallets"] == [eth]
    assert indicators["phones"]
    assert extract_indicators("")["emails"] == []
