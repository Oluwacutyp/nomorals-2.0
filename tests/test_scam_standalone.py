"""Scam standalone (census #16): brain tool, /scam chat verb, nm scam CLI.

Pins: scammy vs clean fixtures through the one scoring core,
structural URL heuristics, threshold modes + unlimited-default
caps, feed-verdict merging (group_scamlink delegation), listing
revival through surfaces (property delegation), designed chat
output with copyable commands + corresponding buttons, CLI parse.
"""
from __future__ import annotations

import argparse
import json

import pytest

from nomorals.scam.signals import (
    assess,
    assess_url,
    caps,
    merge_link_verdict,
    status,
)
from nomorals.scam.surface import control_scam, scam_buttons
from nomorals.tools.scam import composed_assess

SCAMMY = (
    "Your account will be closed! Act now, verify at "
    "http://paypa1-secure.xyz/login and send me the otp code. "
    "Do not tell anyone."
)
CLEAN = (
    "Hi Ada, invoice attached for the design work. Payment due "
    "in 30 days by transfer to our company account. Details at "
    "https://paypal.com/invoice/123 — thanks!"
)
LISTING = (
    "Unbelievably cheap 2 bedroom flat in Yaba, far below market "
    "price! Act now, pay before viewing, no viewing possible."
)


# ── core fixtures ────────────────────────────────────────────────

def test_scammy_message_is_suspicious_with_new_signals():
    result = assess(SCAMMY)
    assert result["verdict"] == "suspicious"
    for flag in ("account_threat", "credential_request",
                 "secrecy_pressure", "url_lookalike_brand",
                 "url_suspicious_tld", "url_credential_path"):
        assert flag in result["flags"], result["flags"]
    assert result["heuristic"] is True


def test_clean_message_is_ok():
    result = assess(CLEAN)
    assert result["verdict"] == "ok", result
    assert result["flags"] == []


def test_official_brand_domain_not_flagged():
    checked = assess_url("https://www.paypal.com/login")
    assert "url_lookalike_brand" not in checked["flags"]
    assert "url_brand_subdomain" not in checked["flags"]


@pytest.mark.parametrize("url,flag", [
    ("http://185.220.1.9/login", "url_ip_host"),
    ("https://paypal.com.evil-host.com/verify", "url_brand_subdomain"),
    ("https://xn--paypl-7ya.com/", "url_punycode"),
    ("https://bit.ly/3abcXYZ", "url_shortener"),
    ("https://a.b.c.d.example.com/", "url_many_subdomains"),
    ("https://gtbank-secure.example.com/", "url_lookalike_brand"),
])
def test_structural_url_checks(url, flag):
    assert flag in assess_url(url)["flags"]


def test_new_descriptor_families_fire():
    cases = {
        "credential_request": "Please share your otp with me",
        "remote_access": "Install anydesk so I can help",
        "job_task_scam": "Earn by liking videos, simple tasks daily income",
        "delivery_fee_scam": "Your parcel is held pay the fee now",
        "loan_fee_scam": "Loan approved pay the processing fee first",
        "authority_impersonation": "I am calling from efcc, pay now",
    }
    for flag, text in cases.items():
        assert flag in assess(text)["flags"], (flag, text)


def test_threshold_modes_are_configurable():
    text = "Please send money upfront to secure your slot."
    assert assess(text)["verdict"] == "review"          # corroboration
    assert assess(text, threshold_mode="strict")["verdict"] == "suspicious"
    assert assess(text, threshold_mode="lenient")["verdict"] == "review"
    assert assess(text, review_at=99, suspicious_at=100)["verdict"] == "ok"


def test_caps_unlimited_by_default_and_configurable(monkeypatch):
    monkeypatch.delenv("NM_SCAM_MAX_TEXT_CHARS", raising=False)
    assert caps()["max_text_chars"] == 0
    assert caps()["max_urls"] == 0
    assert caps()["max_reasons"] == 0
    monkeypatch.setenv("NM_SCAM_MAX_TEXT_CHARS", "10")
    result = assess(SCAMMY)
    assert any("truncated" in r for r in result["reasons"])
    monkeypatch.setenv("NM_SCAM_THRESHOLD_MODE", "strict")
    assert caps()["threshold_mode"] == "strict"


def test_link_mode_off_skips_structural():
    result = assess(SCAMMY, link_mode="off")
    assert not any(f.startswith("url_") for f in result["flags"])


def test_status_is_honest_about_heuristic_vs_verified():
    info = status()
    assert info["descriptors"] >= 22
    assert "heuristic" in info["heuristic_vs_verified"]
    assert "does not prove safety" in info["heuristic_vs_verified"]
    assert info["caps"]["max_urls"] == 0


# ── feed merging (group_scamlink delegation) ─────────────────────

def test_feed_bad_forces_suspicious_and_marks_verified():
    base = assess("check this https://example.com/page")
    merged = merge_link_verdict(base, {
        "url": "https://example.com/page", "verdict": "bad",
        "detail": "listed by urlhaus as phishing",
        "sources": ["urlhaus"]})
    assert merged["verdict"] == "suspicious"
    assert "link_feed_bad" in merged["flags"]
    assert merged["heuristic"] is False


def test_feed_unknown_never_clears_or_condemns():
    base = assess(CLEAN)
    merged = merge_link_verdict(base, {
        "url": "https://paypal.com/invoice/123",
        "verdict": "unknown", "detail": "all feeds failed",
        "sources": []})
    assert merged["verdict"] == "ok"
    assert any("NOT verified" in r for r in merged["reasons"])


def test_composed_feeds_mode_uses_injected_checker():
    def fake_checker(url):
        return {"url": url, "verdict": "suspicious",
                "detail": "domain registered 2 days ago",
                "sources": ["rdap"]}

    result = composed_assess(
        "assess", "see https://new-site.example.com",
        link_mode="feeds", link_checker=fake_checker)
    assert result["verdict"] == "review"
    assert "link_feed_suspicious" in result["flags"]


# ── brain tool ───────────────────────────────────────────────────

def test_brain_tool_actions():
    assert composed_assess("assess", SCAMMY)["verdict"] == "suspicious"
    assert composed_assess("assess", CLEAN)["verdict"] == "ok"
    assert composed_assess("status")["organ"] == "scam"
    assert composed_assess("caps")["max_text_chars"] == 0
    with pytest.raises(ValueError):
        composed_assess("bogus", "x")
    with pytest.raises(ValueError):
        composed_assess("assess", "")


def test_brain_tool_registered_in_registry_list():
    from pathlib import Path

    registry_src = Path("nomorals/tools/registry.py").read_text()
    assert '"scam",' in registry_src


def test_brain_tool_registers_on_a_registry():
    from types import SimpleNamespace

    from nomorals.tools.scam import register

    registered = {}

    class FakeRegistry:
        context = SimpleNamespace()

        def register(self, name, description="", capability=None):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(FakeRegistry())
    assert "scam_assess" in registered
    out = registered["scam_assess"](action="assess", text=SCAMMY)
    assert out["verdict"] == "suspicious"


def test_listing_revived_through_brain_tool():
    result = composed_assess("listing", LISTING)
    assert result["kind"] == "listing"
    assert result["verdict"] in ("review", "suspicious")
    assert "listing_verdict" in result  # property delegation ran


# ── chat surface ─────────────────────────────────────────────────

def test_chat_assess_designed_with_copyable_commands():
    out = control_scam(f"assess {SCAMMY}")
    assert "SUSPICIOUS" in out
    assert "`credential_request`" in out
    assert "`/scam assess <paste the message>`" in out
    assert "`/scam status`" in out
    assert "not proof" in out


def test_chat_status_caps_and_usage():
    assert "heuristic" in control_scam("status").lower()
    caps_out = control_scam("caps")
    assert "unlimited" in caps_out
    assert "`NM_SCAM_LINK_MODE`" in caps_out
    assert "`/scam assess" in control_scam("")
    # Bare text assesses.
    assert "SUSPICIOUS" in control_scam(SCAMMY)


def test_chat_listing_and_options():
    from nomorals.property.scam import check_listing

    out = control_scam(f"listing {LISTING}",
                       check_listing_fn=check_listing)
    assert "LISTING ASSESSMENT" in out
    assert "Property checks" in out
    strict = control_scam(
        "assess mode=strict send money upfront please")
    assert "SUSPICIOUS" in strict


def test_chat_feeds_without_checker_is_honest():
    out = control_scam("assess links=feeds see https://example.com")
    assert "NOT verified" in out


def test_buttons_correspond_and_fit_budget():
    for tail in ("", "status", "caps", "assess hi there",
                 f"assess {SCAMMY}"):
        rows = scam_buttons(tail)
        flat = [btn for row in rows for btn in row]
        assert ("🏠 Home", "menu") in flat
        for _label, payload in flat:
            assert len(payload.encode("utf-8")) <= 47
    # Short assess offers the exact listing re-check.
    flat = [b for row in scam_buttons("assess hi") for b in row]
    assert ("scam listing hi") in [p for _l, p in flat]


def test_chat_verb_registered_public_with_help():
    from nomorals.social.chat.control import (
        COMMAND_DETAILS,
        CONTROL_COMMANDS,
        LIST_ONELINERS,
        PUBLIC_COMMANDS,
        caller_may_run,
    )

    assert "scam" in CONTROL_COMMANDS
    assert "scam" in COMMAND_DETAILS
    assert "scam" in LIST_ONELINERS
    assert "scam" in PUBLIC_COMMANDS
    assert caller_may_run("scam", is_owner=False)
    assert caller_may_run("scamcheck", is_owner=False)


# ── CLI ──────────────────────────────────────────────────────────

def _cli(parts, **kw):
    from nomorals.cmdline.commands.scam import _cmd_scam

    args = argparse.Namespace(
        target=parts, json=kw.get("json", False),
        mode=kw.get("mode", ""), links=kw.get("links", ""))
    return _cmd_scam(args, None)


def test_cli_assess_status_caps(capsys):
    assert _cli(["assess", SCAMMY]) == 1  # suspicious
    assert "SUSPICIOUS" in capsys.readouterr().out
    assert _cli(["assess", CLEAN]) == 0
    capsys.readouterr()
    assert _cli(["status"]) == 0
    assert "Descriptors: 22" in capsys.readouterr().out
    assert _cli(["caps", ], json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["max_urls"] == 0
    assert _cli(["assess"]) == 2


def test_cli_parser_and_dispatch_wired():
    from nomorals.cmdline.dispatch import _COMMANDS
    from nomorals.cmdline.parser import CLI_ALIASES, _parser

    assert "scam" in CLI_ALIASES
    assert "scam" in _COMMANDS
    args = _parser().parse_args(
        ["scam", "assess", "act", "now", "--json"])
    assert args.target == ["assess", "act", "now"]
    assert args.json is True
