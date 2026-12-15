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

import os
import re
import urllib.parse
from typing import Any

from ..core.limits import register_cap

__all__ = [
    "SIGNAL_DESCRIPTORS", "STRUCTURAL_CHECKS", "assess",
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
        return float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(float(os.environ.get(name, "") or default))
    except (TypeError, ValueError):
        return default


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
    mode = (os.environ.get("NM_SCAM_THRESHOLD_MODE")
            or "corroboration").strip().lower()
    if mode not in THRESHOLD_MODES and mode != "custom":
        mode = "corroboration"
    review_at, suspicious_at = THRESHOLD_MODES.get(
        mode, (_REVIEW_AT, _SUSPICIOUS_AT))
    link_mode = (os.environ.get("NM_SCAM_LINK_MODE")
                 or "heuristic").strip().lower()
    if link_mode not in LINK_MODES:
        link_mode = "heuristic"
    return {
        "threshold_mode": mode,
        "review_at": _env_float("NM_SCAM_REVIEW_AT", review_at),
        "suspicious_at": _env_float("NM_SCAM_SUSPICIOUS_AT",
                                     suspicious_at),
        "overlap_at": _env_float("NM_SCAM_OVERLAP_AT", _OVERLAP_AT),
        "link_mode": link_mode,
        # 0 = unlimited (the default for every cap).
        "max_text_chars": _env_int("NM_SCAM_MAX_TEXT_CHARS", 0),
        "max_urls": _env_int("NM_SCAM_MAX_URLS", 0),
        "max_reasons": _env_int("NM_SCAM_MAX_REASONS", 0),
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
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+|www\.[^\s<>\"')\]]+",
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


def extract_urls(text: str) -> list[str]:
    """Every http(s)/www URL in ``text``, deduped, in order."""
    seen: list[str] = []
    for match in _URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(".,;:!?)]}\u201d\u2019")
        if url and url not in seen:
            seen.append(url)
    return seen


def assess_url(url: str) -> dict[str, Any]:
    """Offline structural scoring of one URL (heuristic only — no
    feed, no fetch; the feed ladder lives in group_scamlink)."""
    raw = (url or "").strip()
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
        return {"url": raw, "host": "", "flags": flags,
                "reasons": reasons, "weight": 0}
    labels = host.split(".")
    registrable = ".".join(labels[-2:]) if len(labels) >= 2 else host
    if _IP_HOST_RE.match(host):
        _flag("url_ip_host", host)
    if any(label.startswith("xn--") for label in labels):
        _flag("url_punycode", host)
    if "@" in (parsed.netloc or ""):
        _flag("url_at_sign", raw[:80])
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
        if brand in core_parts and core != brand:
            _flag("url_lookalike_brand", f"{brand} in {host}")
        elif core.translate(_LEET) == brand and core != brand:
            _flag("url_lookalike_brand", f"{core} imitates {brand}")
        elif any(p.translate(_LEET) == brand and p != brand
                 for p in core_parts):
            _flag("url_lookalike_brand", f"{core} imitates {brand}")
    weight = sum(STRUCTURAL_CHECKS[f][0] for f in flags)
    return {"url": raw, "host": host, "flags": flags,
            "reasons": reasons, "weight": weight}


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
    for ev in evidence or []:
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
    cfg = caps()
    if threshold_mode:
        mode = threshold_mode.strip().lower()
        if mode in THRESHOLD_MODES:
            cfg["threshold_mode"] = mode
            cfg["review_at"], cfg["suspicious_at"] = THRESHOLD_MODES[mode]
    if review_at is not None:
        cfg["review_at"] = float(review_at)
    if suspicious_at is not None:
        cfg["suspicious_at"] = float(suspicious_at)
    if overlap_at is not None:
        cfg["overlap_at"] = float(overlap_at)
    if link_mode and link_mode.strip().lower() in LINK_MODES:
        cfg["link_mode"] = link_mode.strip().lower()
    for key, value in (("max_text_chars", max_text_chars),
                       ("max_urls", max_urls),
                       ("max_reasons", max_reasons)):
        if value is not None:
            cfg[key] = int(value)

    body = text or ""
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
    if isinstance(verdict, dict):
        get = verdict.get
    else:
        get = lambda k, d=None: getattr(verdict, k, d)  # noqa: E731
    state = str(get("verdict") or "unknown")
    detail = str(get("detail") or "")
    sources = list(get("sources") or [])
    url = str(get("url") or "")
    out = dict(result)
    out["flags"] = list(result.get("flags") or [])
    out["reasons"] = list(result.get("reasons") or [])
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
        out["score"] = max(float(out.get("score") or 0.0), 0.95)
        out["heuristic"] = False
    elif state == "suspicious":
        if "link_feed_suspicious" not in out["flags"]:
            out["flags"].append("link_feed_suspicious")
        out["reasons"].append(
            f"link_feed_suspicious (feed): {url} — {detail} "
            f"[sources: {', '.join(sources) or 'feed'}]")
        if out.get("verdict") == "ok":
            out["verdict"] = "review"
        out["score"] = max(float(out.get("score") or 0.0), 0.4)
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
    generic = assess(url_or_text or "", kind="listing",
                     **(assess_kwargs or {}))
    if check_listing_fn is None:
        generic = dict(generic)
        generic["reasons"] = generic["reasons"] + [
            "property.scam.check_listing not supplied "
            "(pass check_listing_fn=...); generic signals only"]
        return generic
    try:
        report = check_listing_fn(url_or_text or "", **kwargs)
    except Exception as exc:  # noqa: BLE001 — property module unavailable
        generic = dict(generic)
        generic["reasons"] = generic["reasons"] + [
            f"property.scam.check_listing unavailable ({exc}); generic signals only"]
        return generic
    listing_flags = [f.code for f in report.flags]
    # Merge: generic descriptor flags + property check codes, deduped.
    flags: list[str] = list(generic["flags"])
    for code in listing_flags:
        if code not in flags:
            flags.append(code)
    reasons = list(generic["reasons"])
    for f in report.flags:
        reasons.append(
            f"property:{f.code} ({f.severity}): {f.message}"
            + (f" — {f.evidence}" if f.evidence else ""))
    # Property score is 0..100 with higher = safer; invert it.
    listing_score = round(1.0 - max(0, min(100, report.score)) / 100.0, 4)
    combined = round(min(1.0, max(generic["score"], listing_score)), 4)
    if report.verdict.startswith("likely scam"):
        verdict = "suspicious"
    elif report.verdict.startswith("check carefully"):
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
        "listing_score": report.score,
        "listing_verdict": report.verdict,
        "listing_url": report.url,
        "urls": generic.get("urls", []),
        "threshold_mode": generic.get("threshold_mode"),
        "link_mode": generic.get("link_mode"),
        "heuristic": generic.get("heuristic", True),
    }
