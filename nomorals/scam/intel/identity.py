"""Identity department: impersonation evidence beyond keywords.

Descriptor scoring reads what a message *says*; this department
checks who it *claims to be*: homoglyph/typosquat domain
analysis (confusable Unicode, edit distance to known brands,
punycode decoding), email-header authentication parsing
(SPF/DKIM/DMARC verdicts, From vs Reply-To vs Return-Path
mismatch, display-name impersonation), and indicator extraction
(emails, phones, crypto wallets, IBANs) so verdicts can be
clustered and listed.  All offline and deterministic — no DNS,
no network, no feed; absence of evidence is reported as such.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping, Optional, Sequence

__all__ = [
    "BRAND_DOMAINS",
    "assess_domain",
    "assess_email_headers",
    "edit_distance",
    "extract_indicators",
    "homoglyph_normalize",
]

#: Known brands -> official registrable domains (owner-extensible
#: by passing ``brands=``; defaults cover common impersonation).
BRAND_DOMAINS: dict[str, tuple[str, ...]] = {
    "paypal": ("paypal.com",),
    "apple": ("apple.com", "icloud.com"),
    "microsoft": ("microsoft.com", "outlook.com", "live.com"),
    "google": ("google.com", "gmail.com"),
    "amazon": ("amazon.com",),
    "facebook": ("facebook.com", "fb.com"),
    "instagram": ("instagram.com",),
    "whatsapp": ("whatsapp.com",),
    "telegram": ("telegram.org",),
    "binance": ("binance.com",),
    "coinbase": ("coinbase.com",),
    "netflix": ("netflix.com",),
    "chase": ("chase.com",),
    "wellsfargo": ("wellsfargo.com",),
    "bankofamerica": ("bankofamerica.com",),
}

# Confusable characters -> ASCII lookalike (Cyrillic/Greek/fullwidth
# and common digit substitutions used in homoglyph domains).
_CONFUSABLES = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y",
    "х": "x", "і": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d",
    "α": "a", "ο": "o", "ρ": "p", "τ": "t", "ν": "v", "κ": "k",
    "0": "o", "1": "l", "3": "e", "5": "s", "7": "t",
    "rn": "m", "vv": "w", "cl": "d",
}


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def homoglyph_normalize(text: str) -> str:
    """Fold confusable characters to their ASCII lookalikes."""
    folded = unicodedata.normalize("NFKC", text or "").lower()
    for confusable in ("rn", "vv", "cl"):
        folded = folded.replace(confusable, _CONFUSABLES[confusable])
    return "".join(_CONFUSABLES.get(ch, ch) for ch in folded)


def edit_distance(a: str, b: str) -> int:
    """Levenshtein distance (typosquat measurement)."""
    if a == b:
        return 0
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(
                previous[j] + 1, current[j - 1] + 1,
                previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _registrable(host: str) -> str:
    labels = [label for label in host.lower().rstrip(".").split(".")
              if label]
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


def assess_domain(domain: str, *,
                  brands: Optional[Mapping[str, Sequence[str]]]
                  = None) -> dict[str, Any]:
    """Impersonation analysis of one domain/host.

    Flags: official brand domain (clean), homoglyph of a brand,
    typosquat (edit distance 1-2), brand embedded in a longer
    label, punycode, digit substitution.  Weight is evidence
    strength, not proof — a flag says "looks like", never "is".
    """
    host = (domain or "").strip().lower()
    host = re.sub(r"^[a-z]+://", "", host).split("/")[0]
    host = host.split("@")[-1].split(":")[0].rstrip(".")
    flags: list[str] = []
    reasons: list[str] = []
    brand_map = brands or BRAND_DOMAINS
    registrable = _registrable(host)
    core = registrable.split(".")[0] if registrable else ""
    decoded = host
    if "xn--" in host:
        flags.append("punycode")
        try:
            decoded = host.encode("ascii").decode("idna")
            reasons.append(f"punycode decodes to {decoded}")
        except (UnicodeError, ValueError):
            reasons.append("punycode label does not decode")
    normalized_core = homoglyph_normalize(
        _registrable(decoded).split(".")[0])
    official_brand = ""
    for brand, officials in brand_map.items():
        if registrable in officials or host in officials or \
                any(host.endswith("." + official)
                    for official in officials):
            official_brand = brand
            break
    if official_brand:
        return {"domain": host, "registrable": registrable,
                "flags": [], "reasons": [
                    f"official {official_brand} domain"],
                "weight": 0, "official_brand": official_brand}
    for brand in brand_map:
        if normalized_core == brand and core != brand:
            flags.append("homoglyph_brand")
            reasons.append(
                f"{core!r} folds to brand {brand!r} via "
                f"confusable characters")
        elif core == brand:
            flags.append("brand_on_wrong_tld")
            reasons.append(
                f"brand {brand!r} on non-official domain "
                f"{registrable}")
        elif brand in core and len(core) > len(brand):
            flags.append("brand_embedded")
            reasons.append(
                f"brand {brand!r} embedded in {core!r}")
        elif len(brand) >= 5 and \
                edit_distance(normalized_core, brand) <= 2 and \
                normalized_core != brand:
            flags.append("typosquat_brand")
            reasons.append(
                f"{core!r} is edit-distance "
                f"{edit_distance(normalized_core, brand)} from "
                f"brand {brand!r}")
    if any(ch.isdigit() for ch in core) and \
            homoglyph_normalize(core) != core:
        flags.append("digit_substitution")
        reasons.append(f"digits substitute letters in {core!r}")
    weights = {"homoglyph_brand": 3, "brand_on_wrong_tld": 3,
               "typosquat_brand": 2, "brand_embedded": 2,
               "punycode": 1, "digit_substitution": 1}
    weight = sum(weights.get(flag, 1) for flag in set(flags))
    _record("assess_domain", True,
            detail=f"{host} flags={sorted(set(flags))}")
    return {"domain": host, "registrable": registrable,
            "decoded": decoded, "flags": sorted(set(flags)),
            "reasons": reasons, "weight": weight,
            "official_brand": ""}


_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+\d[\d\s().-]{7,}\d|\b\d{10,15}\b)")
_BTC_RE = re.compile(r"\b(?:bc1|[13])[a-zA-HJ-NP-Z0-9]{25,39}\b")
_ETH_RE = re.compile(r"\b0x[a-fA-F0-9]{40}\b")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")


def extract_indicators(text: str) -> dict[str, list[str]]:
    """Emails, phones, wallets, IBANs, domains in ``text``.

    Indicators are the join keys for campaign clustering and
    allow/block lists.  Deduped, order preserved, lowercased
    where case-insensitive.
    """
    body = text or ""

    def dedupe(values: Any) -> list[str]:
        seen: list[str] = []
        for value in values:
            if value not in seen:
                seen.append(value)
        return seen

    emails = dedupe(m.group(0).lower()
                    for m in _EMAIL_RE.finditer(body))
    domains = dedupe(email.split("@", 1)[1] for email in emails)
    try:
        from ..signals import extract_urls

        for url in extract_urls(body):
            host = re.sub(r"^[a-z]+://", "", url).split("/")[0]
            host = host.split("@")[-1].split(":")[0].lower()
            if host and host not in domains:
                domains.append(host)
    except Exception:  # noqa: BLE001 — extraction stays useful
        pass
    return {
        "emails": emails,
        "domains": domains,
        "phones": dedupe(re.sub(r"[\s().-]", "", m.group(0))
                         for m in _PHONE_RE.finditer(body)),
        "btc_wallets": dedupe(m.group(0)
                              for m in _BTC_RE.finditer(body)),
        "eth_wallets": dedupe(m.group(0).lower()
                              for m in _ETH_RE.finditer(body)),
        "ibans": dedupe(m.group(0) for m in _IBAN_RE.finditer(body)),
    }


def _header_domain(value: str) -> str:
    match = _EMAIL_RE.search(value or "")
    return match.group(0).split("@", 1)[1].lower() if match else ""


def assess_email_headers(headers: Mapping[str, str], *,
                         brands: Optional[Mapping[str, Sequence[str]]]
                         = None) -> dict[str, Any]:
    """Authentication + impersonation analysis of email headers.

    Reads ``Authentication-Results`` (SPF/DKIM/DMARC), From /
    Reply-To / Return-Path domain alignment, and display-name
    brand claims against the actual From domain.  Missing
    authentication results are reported unverified — absence is
    not a pass.
    """
    lowered = {k.lower(): v for k, v in headers.items()}
    flags: list[str] = []
    reasons: list[str] = []
    auth = lowered.get("authentication-results", "").lower()
    auth_verdicts: dict[str, str] = {}
    for mechanism in ("spf", "dkim", "dmarc"):
        match = re.search(rf"{mechanism}=(\w+)", auth)
        auth_verdicts[mechanism] = match.group(1) if match else ""
        if match and match.group(1) in ("fail", "softfail",
                                        "permerror"):
            flags.append(f"{mechanism}_fail")
            reasons.append(
                f"{mechanism}={match.group(1)} in "
                f"Authentication-Results")
    if not auth:
        flags.append("auth_results_missing")
        reasons.append("no Authentication-Results header; "
                       "authentication unverified")
    from_value = lowered.get("from", "")
    from_domain = _header_domain(from_value)
    for name in ("reply-to", "return-path"):
        other = _header_domain(lowered.get(name, ""))
        if other and from_domain and \
                _registrable(other) != _registrable(from_domain):
            flags.append(f"{name}_mismatch")
            reasons.append(
                f"{name} domain {other} != From domain "
                f"{from_domain}")
    display = from_value.split("<")[0].strip().strip('"').lower()
    brand_map = brands or BRAND_DOMAINS
    for brand, officials in brand_map.items():
        if brand in display.replace(" ", "") and from_domain and \
                _registrable(from_domain) not in officials:
            flags.append("display_name_impersonation")
            reasons.append(
                f"display name claims {brand!r} but From domain "
                f"is {from_domain}")
    domain_report = assess_domain(from_domain, brands=brands) \
        if from_domain else {"flags": [], "weight": 0}
    flags.extend(domain_report["flags"])
    reasons.extend(domain_report.get("reasons") or [])
    weights = {"spf_fail": 2, "dkim_fail": 2, "dmarc_fail": 3,
               "reply-to_mismatch": 2, "return-path_mismatch": 1,
               "display_name_impersonation": 3,
               "auth_results_missing": 1}
    weight = sum(weights.get(flag, 1) for flag in set(flags))
    _record("assess_email_headers", True,
            detail=f"from={from_domain} flags={sorted(set(flags))}")
    return {"from_domain": from_domain,
            "auth": auth_verdicts,
            "flags": sorted(set(flags)), "reasons": reasons,
            "weight": weight,
            "verified_auth": bool(auth) and all(
                auth_verdicts[m] == "pass"
                for m in ("spf", "dkim", "dmarc"))}
