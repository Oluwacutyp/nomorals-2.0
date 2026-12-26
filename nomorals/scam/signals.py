"""General scam signals — descriptor-driven scoring over any text.

``nomorals.property.scam`` already owns rental-listing checks
(``check_listing``). This module generalises *around* it: it scores
arbitrary messages / listings / payment requests against a data table
of signal descriptors, and it delegates listing checks to
``property.scam`` instead of rebuilding them.

Scoring contract:

* :data:`SIGNAL_DESCRIPTORS` is *data*: a list of ``{id, kind,
  description, weight, examples}``. Kinds: ``listing``, ``message``,
  ``payment``, ``impersonation``, ``urgency``, ``too_good``,
  ``advance_fee``, ``off_platform``.
* Matching is **token overlap on descriptor example phrases** — the
  text is tokenised, each example phrase is tokenised, and a
  descriptor matches when an example phrase is (near-)fully covered
  by the text's tokens (or appears as a substring). There is no
  hardcoded keyword-regex list that decides the verdict on its own:
  the descriptors are the signal definitions, and matching is
  mechanical overlap against them.
* ``evidence`` (optional) names descriptor ids the caller already
  established (e.g. from a screenshot, a call, or a listing check);
  evidenced descriptors count as matched with an explicit reason.
* Score is the matched weight over a corroboration scale: one strong
  signal alone lands in ``review`` (corroboration discipline, same as
  the property module); two or more strong signals land in
  ``suspicious``.

:func:`assess_listing` delegates to ``property.scam.check_listing``
and merges its flags into the same report shape (``score`` 0..1 where
1 = most suspicious, ``flags``, ``verdict``, ``reasons``), so callers
handle messages and listings uniformly.
"""

from __future__ import annotations

import math
import os
import re
import urllib.parse
from typing import Any

from ..core.limits import register_cap

__all__ = [
    "BRAND_DOMAINS", "LINK_MODES", "SHORTENERS",
    "SIGNAL_DESCRIPTORS", "STRUCTURAL_CHECKS", "SUSPICIOUS_TLDS",
    "THRESHOLD_MODES", "assess",
    "assess_listing", "assess_url", "caps", "extract_urls",
    "merge_link_verdict", "status",
]

#: Signal descriptors — data, not code. ``weight`` is 1 (weak) to 3
#: (fires towards a verdict with corroboration). ``examples`` are the
#: phrases token-overlap matching runs against.
SIGNAL_DESCRIPTORS: list[dict[str, Any]] = [
    {"id": "too_good_price", "kind": "too_good", "weight": 3,
     "description": "Price far below the going rate for the same thing — classic bait.",
     "examples": ["far below market price", "half the usual price",
                  "unbelievably cheap", "too good to be true",
                  "price far below market", "fraction of the normal price"]},
    {"id": "guaranteed_returns", "kind": "too_good", "weight": 3,
     "description": "Guaranteed or risk-free outsized returns.",
     "examples": ["guaranteed returns", "double your money",
                  "risk free profit", "guaranteed profit",
                  "earn money fast with no risk"]},
    {"id": "urgency_pressure", "kind": "urgency", "weight": 2,
     "description": "Artificial urgency pushing a fast decision.",
     "examples": ["act now", "limited time only", "urgent hurry",
                  "offer ends today", "first come first served",
                  "decide today or lose it", "going fast"]},
    {"id": "advance_fee", "kind": "advance_fee", "weight": 3,
     "description": "Money demanded before anything is delivered or shown.",
     "examples": ["pay before viewing", "pay upfront fee",
                  "send money upfront", "pay before you receive",
                  "money before delivery", "registration fee to unlock",
                  "pay a fee to release your prize"]},
    {"id": "irreversible_payment", "kind": "payment", "weight": 3,
     "description": "Payment via an irreversible route (crypto, gift card, wire).",
     "examples": ["pay with gift card", "pay in crypto",
                  "pay with bitcoin", "western union transfer",
                  "send crypto", "pay by gift cards"]},
    {"id": "personal_account_payment", "kind": "payment", "weight": 2,
     "description": "Payment to a personal account instead of a verifiable business account.",
     "examples": ["pay to my personal account", "send to my personal account",
                  "pay directly to me", "pay into my own account"]},
    {"id": "impersonation", "kind": "impersonation", "weight": 3,
     "description": "Claims to be an official, a known person, or support — unverified.",
     "examples": ["i am from the bank", "this is customer support",
                  "i am a police officer", "official from the government",
                  "your account will be closed by support"]},
    {"id": "account_threat", "kind": "impersonation", "weight": 2,
     "description": "Threat that an account will be closed/suspended unless you act.",
     "examples": ["your account will be closed", "account suspended unless",
                  "verify your account now or lose access",
                  "your account is compromised"]},
    {"id": "off_platform", "kind": "off_platform", "weight": 2,
     "description": "Push to move chat or payment off the platform / off traceable channels.",
     "examples": ["move to whatsapp", "chat outside the platform",
                  "contact me directly off platform",
                  "do not use the platform payment",
                  "pay outside the platform"]},
    {"id": "no_viewing", "kind": "listing", "weight": 3,
     "description": "No viewing / inspection possible before payment.",
     "examples": ["no viewing possible", "cannot view the property",
                  "money before viewing", "keys will be sent by post",
                  "i am abroad and cannot show it"]},
    {"id": "vague_listing", "kind": "listing", "weight": 1,
     "description": "Listing with landmark-only address and no verifiable details.",
     "examples": ["near the landmark", "address on request only",
                  "no full address given", "landmark only address"]},
    {"id": "prize_fee", "kind": "message", "weight": 3,
     "description": "A prize / inheritance / windfall that needs a fee to claim.",
     "examples": ["you won a prize", "claim your prize",
                  "inheritance waiting for you", "you have won the lottery",
                  "pay to claim your winnings"]},
    {"id": "credential_request", "kind": "impersonation", "weight": 3,
     "description": "Asks for an OTP, PIN, password or verification code — no real bank/service does.",
     "examples": ["send me the otp code", "share your otp",
                  "tell me your pin", "send your password",
                  "read out the verification code",
                  "forward the code we sent you"]},
    {"id": "secrecy_pressure", "kind": "urgency", "weight": 2,
     "description": "Demands secrecy from family/bank — isolates the victim from a sanity check.",
     "examples": ["do not tell anyone", "keep this secret",
                  "do not tell your bank", "tell nobody about this",
                  "keep it between us"]},
    {"id": "remote_access", "kind": "impersonation", "weight": 3,
     "description": "Pushes remote-access / screen-sharing software so they can drive your device.",
     "examples": ["install anydesk", "download teamviewer",
                  "share your screen with me", "install the remote access app",
                  "let me control your phone"]},
    {"id": "job_task_scam", "kind": "too_good", "weight": 3,
     "description": "Easy-task / like-and-earn job that later demands deposits to withdraw 'earnings'.",
     "examples": ["earn by liking videos", "simple tasks daily income",
                  "pay a deposit to withdraw your earnings",
                  "work from home liking posts", "task commission job"]},
    {"id": "delivery_fee_scam", "kind": "advance_fee", "weight": 3,
     "description": "Parcel/customs/redelivery fee demanded by message link.",
     "examples": ["pay the customs fee to release your parcel",
                  "redelivery fee for your package",
                  "your parcel is held pay the fee",
                  "clearance fee for your shipment"]},
    {"id": "loan_fee_scam", "kind": "advance_fee", "weight": 3,
     "description": "Loan approved instantly, but a processing/insurance fee must be paid first.",
     "examples": ["loan approved pay the processing fee",
                  "instant loan no collateral pay first",
                  "pay the insurance fee to release your loan",
                  "guaranteed loan approval fee"]},
    {"id": "crypto_investment_pitch", "kind": "too_good", "weight": 2,
     "description": "Unsolicited crypto/forex investment pitch with a mentor or signal group.",
     "examples": ["join my crypto signal group",
                  "forex mentor guaranteed signals",
                  "invest in bitcoin with my platform",
                  "crypto investment platform daily profit"]},
    {"id": "qr_payment_push", "kind": "payment", "weight": 2,
     "description": "Push to scan a QR code to pay/receive — QR codes can authorise payments out.",
     "examples": ["scan this qr code to receive",
                  "scan the qr to get your refund",
                  "scan this code to verify payment"]},
    {"id": "phone_only_contact", "kind": "off_platform", "weight": 1,
     "description": "Only a personal phone/WhatsApp number is offered — no verifiable business identity.",
     "examples": ["call or whatsapp only", "whatsapp me only",
                  "call this number only", "reach me on whatsapp only"]},
    {"id": "authority_impersonation", "kind": "impersonation", "weight": 3,
     "description": "Claims police/EFCC/court/tax authority to frighten payment out of you.",
     "examples": ["i am calling from efcc", "this is the police pay now",
                  "court order pay the fine now",
                  "tax authority arrest warrant pay",
                  "customs officer pay the duty now"]},
]

#: Descriptor ids by kind, for callers that want one kind's signals.
_DESCRIPTORS_BY_ID = {d["id"]: d for d in SIGNAL_DESCRIPTORS}

#: Corroboration scale: matched weight >= this → suspicious.
_SUSPICIOUS_AT = 6.0
#: Matched weight >= this → review.
_REVIEW_AT = 2.0
#: Token-overlap threshold for an example phrase to count as matched.
#: 0.75 means a 3-token phrase needs all 3 tokens (2/3 generic tokens
#: like "your money" must NOT fire "double your money").
_OVERLAP_AT = 0.75

_TOKEN_RE = re.compile(r"[a-z0-9]+")

#: Threshold modes (all configurable; corroboration is the default
#: discipline — one strong signal alone is review, not suspicious).
THRESHOLD_MODES: dict[str, tuple[float, float]] = {
    "corroboration": (_REVIEW_AT, _SUSPICIOUS_AT),
    "strict": (1.0, 3.0),
    "lenient": (3.0, 9.0),
}

#: Link-check modes: ``heuristic`` (offline structural URL scoring,
#: default), ``feeds`` (surfaces additionally run the group
#: scam-link feed ladder and merge its verdict), ``off``.
LINK_MODES = ("heuristic", "feeds", "off")


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    # nan/inf from the environment must never reach the scoring
    # scale: nan comparisons are all False (everything "ok"),
    # inf makes a threshold unreachable. Fall back, named in
    # caps()["env_warnings"].
    return value if math.isfinite(value) else default


def _env_int(name: str, default: int) -> int:
    try:
        value = float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return int(value)


#: Scam caps already env-driven via :func:`caps` (defaults 0 =
#: unlimited, enforced with ``if cap and ...`` guards there) but
#: invisible to the caps-status view. Registration only
#: (slice 24) — call sites keep their own resolution, so
#: behaviour is unchanged.
SCAM_CAPS: tuple[tuple[str, int, str], ...] = (
    ("NM_SCAM_MAX_TEXT_CHARS", 0,
     "most chars of a message assessed for scam signals (0 = unlimited)"),
    ("NM_SCAM_MAX_URLS", 0,
     "most links assessed in one message (0 = unlimited)"),
    ("NM_SCAM_MAX_REASONS", 0,
     "most scam reasons reported (0 = unlimited)"),
)
for _key, _default, _what in SCAM_CAPS:
    register_cap(_key, _default, area="scam", what=_what)


def caps() -> dict[str, Any]:
    """Effective limits/thresholds. Every cap is configurable via
    ``NM_SCAM_*`` and defaults to unlimited (0) — nothing here
    silently truncates an assessment."""
    warnings: list[str] = []
    mode = (os.environ.get("NM_SCAM_THRESHOLD_MODE")
            or "corroboration").strip().lower()
    if mode not in THRESHOLD_MODES and mode != "custom":
        warnings.append(
            f"NM_SCAM_THRESHOLD_MODE={mode!r} is not "
            "corroboration|strict|lenient|custom — using "
            "corroboration")
        mode = "corroboration"
    review_at, suspicious_at = THRESHOLD_MODES.get(
        mode, (_REVIEW_AT, _SUSPICIOUS_AT))
    link_mode = (os.environ.get("NM_SCAM_LINK_MODE")
                 or "heuristic").strip().lower()
    if link_mode not in LINK_MODES:
        warnings.append(
            f"NM_SCAM_LINK_MODE={link_mode!r} is not "
            "heuristic|feeds|off — using heuristic")
        link_mode = "heuristic"
    eff_review = _env_float("NM_SCAM_REVIEW_AT", review_at)
    eff_suspicious = _env_float("NM_SCAM_SUSPICIOUS_AT",
                                 suspicious_at)
    if eff_review <= 0 or eff_suspicious <= 0 \
            or eff_review > eff_suspicious:
        warnings.append(
            "NM_SCAM_REVIEW_AT/NM_SCAM_SUSPICIOUS_AT must satisfy "
            f"0 < review <= suspicious (got {eff_review}/"
            f"{eff_suspicious}) — using the {mode} scale "
            f"{review_at}/{suspicious_at}")
        eff_review, eff_suspicious = review_at, suspicious_at
    eff_overlap = _env_float("NM_SCAM_OVERLAP_AT", _OVERLAP_AT)
    if not 0 < eff_overlap <= 1:
        warnings.append(
            f"NM_SCAM_OVERLAP_AT={eff_overlap} is outside (0, 1] "
            f"— using {_OVERLAP_AT}")
        eff_overlap = _OVERLAP_AT
    caps_out: dict[str, int] = {}
    for key in ("NM_SCAM_MAX_TEXT_CHARS", "NM_SCAM_MAX_URLS",
                "NM_SCAM_MAX_REASONS"):
        value = _env_int(key, 0)
        if value < 0:
            warnings.append(
                f"{key}={value} is negative — caps are >= 0 "
                "(0 = unlimited); using 0")
            value = 0
        caps_out[key] = value
    return {
        "threshold_mode": mode,
        "review_at": eff_review,
        "suspicious_at": eff_suspicious,
        "overlap_at": eff_overlap,
        "link_mode": link_mode,
        # 0 = unlimited (the default for every cap).
        "max_text_chars": caps_out["NM_SCAM_MAX_TEXT_CHARS"],
        "max_urls": caps_out["NM_SCAM_MAX_URLS"],
        "max_reasons": caps_out["NM_SCAM_MAX_REASONS"],
        "env_warnings": warnings,
        "env": {
            "NM_SCAM_THRESHOLD_MODE":
                "corroboration|strict|lenient|custom",
            "NM_SCAM_REVIEW_AT": "matched weight for review",
            "NM_SCAM_SUSPICIOUS_AT": "matched weight for suspicious",
            "NM_SCAM_OVERLAP_AT": "descriptor example token overlap",
            "NM_SCAM_LINK_MODE": "heuristic|feeds|off",
            "NM_SCAM_MAX_TEXT_CHARS": "0 = unlimited (default)",
            "NM_SCAM_MAX_URLS": "0 = unlimited (default)",
            "NM_SCAM_MAX_REASONS": "0 = unlimited (default)",
        },
    }


# ── structural URL checks (offline heuristics, labelled as such) ──

#: Brand -> official registrable domains. A brand string anywhere
#: else in a host is a lookalike/impersonation tell.
_BRAND_DOMAINS: dict[str, tuple[str, ...]] = {
    "paypal": ("paypal.com",), "google": ("google.com",),
    "apple": ("apple.com",), "microsoft": ("microsoft.com",),
    "amazon": ("amazon.com",), "facebook": ("facebook.com", "fb.com"),
    "instagram": ("instagram.com",), "whatsapp": ("whatsapp.com",),
    "telegram": ("telegram.org", "t.me"), "netflix": ("netflix.com",),
    "binance": ("binance.com",), "gtbank": ("gtbank.com",),
    "accessbank": ("accessbankplc.com",),
    "firstbank": ("firstbanknigeria.com",),
    "zenithbank": ("zenithbank.com",), "opay": ("opayweb.com",),
    "palmpay": ("palmpay.com",), "moniepoint": ("moniepoint.com",),
    "kuda": ("kuda.com",), "dhl": ("dhl.com",),
    "fedex": ("fedex.com",), "uba": ("ubagroup.com",),
}
_SHORTENERS = frozenset({
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "rb.gy", "cutt.ly",
    "shorturl.at", "is.gd", "ow.ly", "rebrand.ly", "s.id",
})
_SUSPICIOUS_TLDS = frozenset({
    "xyz", "top", "click", "loan", "work", "zip", "mov", "gq",
    "tk", "ml", "cf", "ga", "buzz", "rest", "quest", "sbs",
})
_CREDENTIAL_PATH_RE = re.compile(
    r"/(login|signin|sign-in|verify|verification|secure|account|"
    r"update|confirm|wallet|otp)\b", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s<>\"'\]]+|www\.[^\s<>\"'\]]+",
                     re.IGNORECASE)
_IP_HOST_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
_LEET = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a",
                       "5": "s", "7": "t", "@": "a"})

#: Structural check catalogue: id -> (weight, description).
STRUCTURAL_CHECKS: dict[str, tuple[int, str]] = {
    "url_ip_host": (3, "Link host is a raw IP address, not a named site."),
    "url_lookalike_brand": (3, "Link host imitates a known brand (digit-swapped or brand-named domain that is not the brand's)."),
    "url_brand_subdomain": (3, "Known brand appears as a subdomain of an unrelated domain."),
    "url_punycode": (2, "Punycode (xn--) host — can render as a lookalike name."),
    "url_at_sign": (2, "'@' in the link hides the real host behind a fake one."),
    "url_shortener": (1, "Shortened link hides its destination."),
    "url_suspicious_tld": (1, "Link uses a TLD heavily abused by throwaway scam sites."),
    "url_many_subdomains": (1, "Link stacks many subdomains to bury the real domain."),
    "url_credential_path": (1, "Link path asks for login/verification/OTP."),
}


#: Public read-only views of the structural catalogues, for
#: surfaces that page them (the organ stays the one owner).
BRAND_DOMAINS = _BRAND_DOMAINS
SHORTENERS = _SHORTENERS
SUSPICIOUS_TLDS = _SUSPICIOUS_TLDS


def extract_urls(text: str) -> list[str]:
    """Every http(s)/www URL in ``text``, deduped, in order."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    seen: list[str] = []
    for match in _URL_RE.finditer(text):
        url = match.group(0)
        # Strip sentence punctuation, but keep a closing paren
        # that balances an opening one inside the URL itself.
        while url and url[-1] in ".,;:!?]}\u201d\u2019":
            url = url[:-1]
        while url.endswith(")") \
                and url.count(")") > url.count("("):
            url = url[:-1]
        if url and url not in seen:
            seen.append(url)
    return seen


def _redact_url(raw: str) -> str:
    """URL with any userinfo stripped — a link the owner pastes
    may carry credentials (user:password@host) that must never
    echo into results, reasons or feed records."""
    parsed = urllib.parse.urlparse(
        raw if "://" in raw else "https://" + raw)
    if not parsed.netloc or "@" not in parsed.netloc:
        return raw
    host = parsed.hostname or ""
    netloc = host
    try:
        if parsed.port:
            netloc = f"{host}:{parsed.port}"
    except ValueError:
        netloc = host
    return urllib.parse.urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params,
         parsed.query, parsed.fragment))


def assess_url(url: str) -> dict[str, Any]:
    """Offline structural scoring of one URL (heuristic only — no
    feed, no fetch; the feed ladder lives in group_scamlink)."""
    if not isinstance(url, str):
        raise TypeError("url must be a string")
    raw = url.strip()
    parsed = urllib.parse.urlparse(
        raw if "://" in raw else "https://" + raw)
    host = (parsed.hostname or "").lower().rstrip(".")
    flags: list[str] = []
    reasons: list[str] = []

    def _flag(check_id: str, detail: str) -> None:
        if check_id not in flags:
            flags.append(check_id)
            reasons.append(
                f"{check_id} (url): {detail} — "
                f"{STRUCTURAL_CHECKS[check_id][1]}")

    if not host:
        return {"url": _redact_url(raw), "host": "", "flags": flags,
                "reasons": reasons, "weight": 0, "valid": False}
    labels = host.split(".")
    registrable = ".".join(labels[-2:]) if len(labels) >= 2 else host
    if _IP_HOST_RE.match(host):
        _flag("url_ip_host", host)
    if any(label.startswith("xn--") for label in labels):
        _flag("url_punycode", host)
    if "@" in (parsed.netloc or ""):
        # Host only: the raw URL may carry userinfo credentials
        # (user:password@host) that must never echo into reasons.
        _flag("url_at_sign", host)
    if registrable in _SHORTENERS:
        _flag("url_shortener", host)
    if labels[-1] in _SUSPICIOUS_TLDS:
        _flag("url_suspicious_tld", host)
    if len(labels) >= 5:
        _flag("url_many_subdomains", host)
    if _CREDENTIAL_PATH_RE.search(parsed.path or ""):
        _flag("url_credential_path", (parsed.path or "")[:60])
    for brand, officials in _BRAND_DOMAINS.items():
        if any(host == d or host.endswith("." + d) for d in officials):
            continue
        sub_labels = labels[:-2] if len(labels) > 2 else []
        if brand in sub_labels:
            _flag("url_brand_subdomain", f"{brand} in {host}")
            continue
        if any(brand in label.split("-") for label in sub_labels):
            _flag("url_lookalike_brand", f"{brand} in {host}")
            continue
        core = labels[-2] if len(labels) >= 2 else labels[0]
        core_parts = core.split("-")
        if core == brand:
            # The brand itself on a registrable domain that is
            # not the brand's (paypal.xyz, google.top): the
            # official-domain check above already continued for
            # the real domains, so this is a lookalike.
            _flag("url_lookalike_brand", f"{brand} in {host}")
        elif brand in core_parts and core != brand:
            _flag("url_lookalike_brand", f"{brand} in {host}")
        elif core.translate(_LEET) == brand and core != brand:
            _flag("url_lookalike_brand", f"{core} imitates {brand}")
        elif any(p.translate(_LEET) == brand and p != brand
                 for p in core_parts):
            _flag("url_lookalike_brand", f"{core} imitates {brand}")
    weight = sum(STRUCTURAL_CHECKS[f][0] for f in flags)
    return {"url": _redact_url(raw), "host": host, "flags": flags,
            "reasons": reasons, "weight": weight, "valid": True}


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def _example_matches(example: str, text_lower: str, text_tokens: set[str],
                     overlap_at: float = _OVERLAP_AT) -> bool:
    """True when an example phrase is covered by the text.

    Substring hit (the whole phrase appears) or token overlap >=
    threshold. Both are mechanical overlap against descriptor data —
    not a hand-written keyword list.
    """
    example_lower = example.lower().strip()
    if not example_lower:
        return False
    if example_lower in text_lower:
        return True
    example_tokens = _tokens(example_lower)
    if not example_tokens:
        return False
    overlap = len(example_tokens & text_tokens) / len(example_tokens)
    return overlap >= overlap_at


def _matched_descriptors(text: str, evidence: list[str] | None,
                         overlap_at: float = _OVERLAP_AT) -> tuple[list[dict[str, Any]], list[str]]:
    text_lower = (text or "").lower()
    text_tokens = _tokens(text or "")
    matched: list[dict[str, Any]] = []
    reasons: list[str] = []
    for descriptor in SIGNAL_DESCRIPTORS:
        hit_example = None
        for example in descriptor["examples"]:
            if _example_matches(example, text_lower, text_tokens, overlap_at):
                hit_example = example
                break
        if hit_example is not None:
            matched.append(descriptor)
            reasons.append(
                f"{descriptor['id']} ({descriptor['kind']}): matched example "
                f"{hit_example!r} — {descriptor['description']}")
    seen_evidence: set[str] = set()
    for ev in evidence or []:
        if str(ev) in seen_evidence:
            continue
        seen_evidence.add(str(ev))
        descriptor = _DESCRIPTORS_BY_ID.get(str(ev))
        if descriptor is None:
            reasons.append(f"unknown evidence {ev!r} ignored")
            continue
        if descriptor not in matched:
            matched.append(descriptor)
            reasons.append(
                f"{descriptor['id']} ({descriptor['kind']}): supplied as evidence — "
                f"{descriptor['description']}")
    return matched, reasons


def assess(text: str, kind: str = "message",
           evidence: list[str] | None = None, *,
           threshold_mode: str | None = None,
           review_at: float | None = None,
           suspicious_at: float | None = None,
           overlap_at: float | None = None,
           link_mode: str | None = None,
           max_text_chars: int | None = None,
           max_urls: int | None = None,
           max_reasons: int | None = None) -> dict[str, Any]:
    """Score ``text`` against the signal descriptors + structural
    URL checks.

    Returns ``{score 0..1, flags, verdict, reasons, …}`` where
    ``verdict`` is ``suspicious`` | ``review`` | ``ok`` and ``flags``
    are the matched descriptor / structural-check ids. ``kind``
    records the caller's context (``"message"``, ``"listing"``, …)
    — every descriptor is evaluated regardless, because a message
    can carry payment, urgency and impersonation signals at once.

    Thresholds/caps default to :func:`caps` (env ``NM_SCAM_*``,
    unlimited caps); explicit arguments win. ``link_mode="off"``
    skips structural URL scoring; ``"feeds"`` is composed by the
    surfaces (they merge the group scam-link feed verdict via
    :func:`merge_link_verdict`) — this core never touches network.
    """
    # Validation before any scoring: garbage types and silent
    # defaults are refused by name. A bare-string evidence would
    # iterate characters, a bogus mode used to fall back quietly,
    # suspicious_at=0 made clean text "suspicious", and a negative
    # overlap matched every descriptor.
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if not isinstance(kind, str) or not kind.strip():
        raise TypeError("kind must be a non-empty string")
    if evidence is not None:
        if isinstance(evidence, (str, bytes)) \
                or not isinstance(evidence, (list, tuple)):
            raise TypeError(
                "evidence must be a list of descriptor ids")
        for item in evidence:
            if not isinstance(item, str):
                raise TypeError(
                    "evidence entries must be descriptor id strings")
    cfg = caps()
    if threshold_mode is not None and threshold_mode != "":
        if not isinstance(threshold_mode, str):
            raise TypeError("threshold_mode must be a string")
        mode = threshold_mode.strip().lower()
        if mode not in THRESHOLD_MODES and mode != "custom":
            raise ValueError(
                f"unknown threshold_mode {threshold_mode!r} "
                "(want corroboration|strict|lenient|custom)")
        cfg["threshold_mode"] = mode
        if mode in THRESHOLD_MODES:
            cfg["review_at"], cfg["suspicious_at"] = THRESHOLD_MODES[mode]
    for label, value in (("review_at", review_at),
                         ("suspicious_at", suspicious_at),
                         ("overlap_at", overlap_at)):
        if value is None:
            continue
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            raise TypeError(f"{label} must be a finite number")
        cfg[label] = float(value)
    if cfg["review_at"] <= 0 or cfg["suspicious_at"] <= 0 \
            or cfg["review_at"] > cfg["suspicious_at"]:
        raise ValueError(
            "thresholds must satisfy 0 < review_at <= "
            f"suspicious_at (got {cfg['review_at']}/"
            f"{cfg['suspicious_at']})")
    if not 0 < cfg["overlap_at"] <= 1:
        raise ValueError("overlap_at must be in (0, 1]")
    if link_mode is not None and link_mode != "":
        if not isinstance(link_mode, str):
            raise TypeError("link_mode must be a string")
        mode = link_mode.strip().lower()
        if mode not in LINK_MODES:
            raise ValueError(
                f"unknown link_mode {link_mode!r} "
                "(want heuristic|feeds|off)")
        cfg["link_mode"] = mode
    for key, value in (("max_text_chars", max_text_chars),
                       ("max_urls", max_urls),
                       ("max_reasons", max_reasons)):
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{key} must be an integer")
        if value < 0:
            raise ValueError(f"{key} must be >= 0 (0 = unlimited)")
        cfg[key] = value

    body = text
    notes: list[str] = []
    cap_chars = cfg["max_text_chars"]
    if cap_chars and len(body) > cap_chars:
        notes.append(
            f"text truncated to NM_SCAM_MAX_TEXT_CHARS={cap_chars} "
            f"of {len(body)} chars — the rest was not assessed")
        body = body[:cap_chars]

    matched, reasons = _matched_descriptors(
        body, evidence, cfg["overlap_at"])
    flags = [d["id"] for d in matched]
    matched_weight = sum(d["weight"] for d in matched)

    urls: list[dict[str, Any]] = []
    if cfg["link_mode"] != "off":
        found = extract_urls(body)
        if cfg["max_urls"] and len(found) > cfg["max_urls"]:
            notes.append(
                f"only first {cfg['max_urls']} of {len(found)} links "
                f"assessed (NM_SCAM_MAX_URLS)")
            found = found[:cfg["max_urls"]]
        seen_structural: set[str] = set()
        for url in found:
            checked = assess_url(url)
            urls.append(checked)
            for flag in checked["flags"]:
                if flag not in flags:
                    flags.append(flag)
                # A structural flag type counts once, however many
                # links carry it — repetition is not corroboration.
                if flag not in seen_structural:
                    seen_structural.add(flag)
                    matched_weight += STRUCTURAL_CHECKS[flag][0]
            reasons.extend(checked["reasons"])

    reasons = notes + reasons
    if cfg["max_reasons"] and len(reasons) > cfg["max_reasons"]:
        reasons = reasons[:cfg["max_reasons"]] + [
            f"… further reasons omitted (NM_SCAM_MAX_REASONS="
            f"{cfg['max_reasons']})"]

    # Corroboration scale (default): one weight-3 signal alone →
    # review, not suspicious; two strong signals (or a strong +
    # corroboration) → suspicious. Normalised to 0..1.
    denom = cfg["suspicious_at"] or _SUSPICIOUS_AT
    score = round(min(1.0, matched_weight / denom), 4)
    if matched_weight >= cfg["suspicious_at"]:
        verdict = "suspicious"
    elif matched_weight >= cfg["review_at"]:
        verdict = "review"
    else:
        verdict = "ok"
    return {
        "score": score,
        "flags": flags,
        "verdict": verdict,
        "reasons": reasons,
        "kind": kind,
        "matched_weight": matched_weight,
        "urls": urls,
        "threshold_mode": cfg["threshold_mode"],
        "review_at": cfg["review_at"],
        "suspicious_at": cfg["suspicious_at"],
        "link_mode": cfg["link_mode"],
        "heuristic": True,
    }


def _safe_score(value: Any) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return score if math.isfinite(score) else 0.0


def merge_link_verdict(result: dict[str, Any],
                       verdict: Any) -> dict[str, Any]:
    """Merge a group scam-link feed verdict into an assessment.

    ``verdict`` is a ``group_scamlink.LinkVerdict`` or a dict with
    ``verdict``/``detail``/``sources``/``url``. Feed evidence is the
    one non-heuristic input: ``bad`` (a feed names the link) forces
    ``suspicious``; ``suspicious`` lifts to at least ``review``;
    ``clean``/``unknown`` are recorded honestly and never upgrade
    or clear the heuristic verdict on their own.
    """
    if not isinstance(result, dict):
        raise TypeError("result must be an assessment dict")
    if isinstance(verdict, dict):
        get = verdict.get
    else:
        get = lambda k, d=None: getattr(verdict, k, d)  # noqa: E731
    state = str(get("verdict") or "unknown").strip().lower()
    detail = str(get("detail") or "")
    raw_sources = get("sources") or []
    if isinstance(raw_sources, str):
        # One source name, not an iterable of characters.
        sources = [raw_sources] if raw_sources else []
    elif isinstance(raw_sources, (list, tuple)):
        sources = [str(item) for item in raw_sources]
    else:
        sources = []
    url = _redact_url(str(get("url") or ""))
    if state not in ("bad", "suspicious", "clean", "unknown"):
        detail = (f"unrecognised feed verdict {state!r} treated "
                  f"as unknown; {detail}").strip()
        state = "unknown"
    out = dict(result)
    raw_flags = result.get("flags")
    out["flags"] = list(raw_flags) \
        if isinstance(raw_flags, (list, tuple)) else []
    raw_reasons = result.get("reasons")
    out["reasons"] = [str(r) for r in raw_reasons] \
        if isinstance(raw_reasons, (list, tuple)) else []
    feeds = list(result.get("link_feeds") or [])
    feeds.append({"url": url, "verdict": state, "detail": detail,
                  "sources": sources})
    out["link_feeds"] = feeds
    if state == "bad":
        if "link_feed_bad" not in out["flags"]:
            out["flags"].append("link_feed_bad")
        out["reasons"].append(
            f"link_feed_bad (feed): {url} — {detail} "
            f"[sources: {', '.join(sources) or 'feed'}]")
        out["verdict"] = "suspicious"
        out["score"] = max(_safe_score(out.get("score")), 0.95)
        out["heuristic"] = False
    elif state == "suspicious":
        if "link_feed_suspicious" not in out["flags"]:
            out["flags"].append("link_feed_suspicious")
        out["reasons"].append(
            f"link_feed_suspicious (feed): {url} — {detail} "
            f"[sources: {', '.join(sources) or 'feed'}]")
        if out.get("verdict") == "ok":
            out["verdict"] = "review"
        out["score"] = max(_safe_score(out.get("score")), 0.4)
    elif state == "clean":
        out["reasons"].append(
            f"link feeds clean for {url} "
            f"[answered: {', '.join(sources) or 'none'}] — "
            f"no feed fired; heuristic verdict stands")
    else:
        out["reasons"].append(
            f"link feeds unknown for {url} — {detail or 'feeds did not answer'}; "
            f"link NOT verified")
    return out


def status() -> dict[str, Any]:
    """Honest organ status: what scores, from what, and what is
    heuristic vs verified."""
    cfg = caps()
    kinds: dict[str, int] = {}
    for d in SIGNAL_DESCRIPTORS:
        kinds[d["kind"]] = kinds.get(d["kind"], 0) + 1
    return {
        "ok": True,
        "organ": "scam",
        "descriptors": len(SIGNAL_DESCRIPTORS),
        "descriptor_kinds": kinds,
        "structural_url_checks": sorted(STRUCTURAL_CHECKS),
        "threshold_mode": cfg["threshold_mode"],
        "review_at": cfg["review_at"],
        "suspicious_at": cfg["suspicious_at"],
        "link_mode": cfg["link_mode"],
        "caps": {k: cfg[k] for k in
                 ("max_text_chars", "max_urls", "max_reasons")},
        "sources": [
            "descriptor table in nomorals/scam/signals.py "
            "(in-tree data, token-overlap matching)",
            "offline structural URL checks (host shape only, "
            "no fetch)",
            "property.scam.check_listing for listing checks "
            "(delegated, via assess_listing)",
            "group scam-link feed ladder (urlhaus/ThreatFox/"
            "urlscan/DNS/RDAP) only when link_mode=feeds",
        ],
        "heuristic_vs_verified": (
            "Descriptor + structural scoring is heuristic: it "
            "flags patterns, it does not prove a scam, and a clean "
            "score does not prove safety. Verified evidence only "
            "arrives via the feed ladder (link_mode=feeds) naming "
            "a link, or the property checks' duplicate/price data. "
            "Sender identity is not checked here."),
        "surfaces": {
            "brain_tool": "scam_assess (assess|listing|status|caps)",
            "chat": "/scam assess|listing|status|caps "
                    "(/scamcheck stays the rental-listing verb)",
            "cli": "nm scam assess|listing|status|caps",
        },
    }


def assess_listing(url_or_text: str, *, check_listing_fn: Any = None,
                   assess_kwargs: dict[str, Any] | None = None,
                   **kwargs: Any) -> dict[str, Any]:
    """Score a listing: generic signals + ``property.scam`` delegation.

    The listing-specific checks come from the injected
    ``check_listing_fn`` — normally
    ``nomorals.property.scam.check_listing``, passed by the caller.
    This module deliberately does NOT import the property module
    itself: ``scam`` is L0 and property is L4, so a static import
    would be an upward layer violation. Without a checker the generic
    signals still run, with a reason saying the property check was
    not supplied.
    """
    if not isinstance(url_or_text, str):
        raise TypeError("url_or_text must be a string")
    if assess_kwargs is not None \
            and not isinstance(assess_kwargs, dict):
        raise TypeError("assess_kwargs must be a dict")
    generic = assess(url_or_text, kind="listing",
                     **(assess_kwargs or {}))
    if check_listing_fn is None:
        generic = dict(generic)
        generic["reasons"] = generic["reasons"] + [
            "property.scam.check_listing not supplied "
            "(pass check_listing_fn=...); generic signals only"]
        return generic
    try:
        report = check_listing_fn(url_or_text, **kwargs)
    except Exception as exc:  # noqa: BLE001 — property module unavailable
        generic = dict(generic)
        generic["reasons"] = generic["reasons"] + [
            f"property.scam.check_listing unavailable ({exc}); generic signals only"]
        return generic
    report_flags = getattr(report, "flags", None)
    if not isinstance(report_flags, (list, tuple)):
        generic = dict(generic)
        generic["reasons"] = generic["reasons"] + [
            "property.scam.check_listing returned no flag list; "
            "generic signals only"]
        return generic
    listing_flags = [str(getattr(f, "code", "") or "")
                     for f in report_flags]
    listing_flags = [code for code in listing_flags if code]
    # Merge: generic descriptor flags + property check codes, deduped.
    flags: list[str] = list(generic["flags"])
    for code in listing_flags:
        if code not in flags:
            flags.append(code)
    reasons = list(generic["reasons"])
    for f in report_flags:
        evidence_text = str(getattr(f, "evidence", "") or "")
        reasons.append(
            f"property:{getattr(f, 'code', '')} "
            f"({getattr(f, 'severity', '')}): "
            f"{getattr(f, 'message', '')}"
            + (f" — {evidence_text}" if evidence_text else ""))
    # Property score is 0..100 with higher = safer; invert it.
    raw_listing_score = _safe_score(getattr(report, "score", 0))
    listing_score = round(
        1.0 - max(0.0, min(100.0, raw_listing_score)) / 100.0, 4)
    combined = round(min(1.0, max(generic["score"], listing_score)), 4)
    report_verdict = str(getattr(report, "verdict", "") or "")
    if report_verdict.startswith("likely scam"):
        verdict = "suspicious"
    elif report_verdict.startswith("check carefully"):
        verdict = "review" if combined < 0.6 else "suspicious"
    elif generic["verdict"] == "suspicious":
        verdict = "suspicious"
    elif generic["verdict"] == "review" or combined >= 0.3:
        verdict = "review"
    else:
        verdict = "ok"
    return {
        "score": combined,
        "flags": flags,
        "verdict": verdict,
        "reasons": reasons,
        "kind": "listing",
        "matched_weight": generic["matched_weight"],
        "listing_score": getattr(report, "score", None),
        "listing_verdict": report_verdict,
        "listing_url": str(getattr(report, "url", "") or ""),
        "urls": generic.get("urls", []),
        "threshold_mode": generic.get("threshold_mode"),
        "link_mode": generic.get("link_mode"),
        "heuristic": generic.get("heuristic", True),
    }
