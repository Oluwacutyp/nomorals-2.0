"""Phone-OSINT all-sources adapters (feat/phone-osint-all-sources,
2026-12-18).

The follow-up to feat/phone-osint: every source the two research
rounds (black-market successors + free-tier/Truecaller, 2026-12-18)
traced, wired as rungs in the ``agents.phone_osint`` status
discipline (``found`` / ``not_found`` / ``down`` / ``skipped`` /
``blocked`` / ``error``) with a provenance label on every fact.
Nothing here invents a lookup: a rung with no key, no session, no
live capture, or no reachable endpoint says so and names the exact
step that would unlock it.

Sources, per research report (all tests with synthetic numbers
+15555550100 / +2348035550100 only — never a real person's number;
no paid calls, no account creation):

KEYLESS — work today, no signup, no key:
- libphonenumber offline (``libphonenumber_detail``): parse,
  validity, type, region, geo, original carrier, timezone.
  Pure offline; the repo's ``carrier_offline`` rung already
  covers carrier/region via ``PhoneIntelAdapter`` — this rung
  adds validity, line type and timezone from ``phonenumbers``
  directly, and degrades to ``skipped`` when the lib is absent.
- 6X Communications carrier lookup (``carrier_6x``): ``GET
  https://6xcom.com/api/carrier-lookup?number=...`` — live-tested
  2026-12-19 from this cell (NG +2348035550100 -> HTTP 200,
  confident:true, MTN, MCC 621; US 555 number -> confident:false,
  prefix data only).  UNDOCUMENTED endpoint (found in the page's
  own JS); wrapped best-effort, ``phonenumbers`` stays the
  fallback, and a future key/allowlist would turn this rung
  ``blocked``, never a silent wrong answer.  Original carrier
  by prefix only — portability can differ.

KEYED free-tier validators (free signup, key mandatory):
- Veriphone (``veriphone_lookup``): 1,000 credits/mo free, no
  card.  ``GET api.veriphone.io/v3/verify?phone=&key=``.
- IPQualityScore (``ipqualityscore_lookup``): 1,000 lookups/mo,
  capped 35/day, business email required.  ``GET
  www.ipqualityscore.com/api/json/phone/{key}/{phone}`` — adds
  fraud score, VOIP/prepaid, leaked/spammer flags.
- NumLookupAPI (``numlookup_lookup``): 100 req/mo free.
  ``GET api.numlookupapi.com/v1/validate?number=&api_key=``.
- AbstractAPI (``abstract_lookup``): 100 req/mo free.
  ``GET phonevalidation.abstractapi.com/v1/?api_key=&phone=``.
- Neutrino (``neutrino_lookup``): 50 req/day free, key is
  ``user-id|api-key``.  ``GET neutrinoapi.net/phone-validate``.
- Numverify free tier: the existing ``lookup_deepdig.
  numverify_lookup`` rung now handles the free tier — 100
  req/mo, no card; error code 104 (monthly limit reached)
  reads as ``blocked`` naming the quota, never a clean
  negative.  See ``lookup_deepdig``.
- 2Chat WhatsApp check (``twochat_check``): 7-day trial, 100
  checks; needs a 2Chat API key AND a WhatsApp number
  connected to 2Chat (the check runs through your own number).
  ``GET api.p.2chat.io/open/whatsapp/check-number/{own}/
  {number}`` with ``X-User-API-Key``.

CALLER ID — Truecaller via truecallerjs (``truecaller_js_*``):
- truecallerjs 3.0.1 speaks Truecaller's Android-app API:
  ``GET search5-noneu/eu.truecaller.com/v2/search?q=&
  countryCode=&type=2&encoding=json`` (single) and ``/v2/bulk``
  (bulk), ``Authorization: Bearer <installationId>``,
  User-Agent ``Truecaller/26.49.9 (Android;10)``.  Live-tested
  2026-12-19: no login -> "Please login"; dummy installationId
  -> HTTP 401 (endpoint live, token rejected); OTP login for
  +2348035550100 -> status ``20001`` "Truecaller requires Play
  Integrity attestation before sending the OTP" — OTP login
  from Node.js / a server is DEAD by server policy, not a bug.
  The ONLY working path: on a real Android with a real number
  the user controls, log into the Truecaller app, extract the
  installationId (documented route needs root:
  ``/data/data/com.truecaller/files/account.v2.bak``, strip
  the leading ``@``), then ``truecallerjs login -i`` / hand it
  over with ``/keys set truecaller`` (``NM_TRUECALLER_TOKEN``).
  ``checkCredentials`` validates an imported id before a
  search.  The older ``lookup_deepdig.caller_id`` rung (POST
  search.truecaller.com) is kept alongside; this rung is the
  truecallerjs-shaped one.

BREACH — LeakCheck phone rung (``leakcheck_phone``):
- Reuses the in-repo ``LeakCheckAdapter``: free public API
  ``GET leakcheck.io/api/public?check=<query>`` returns breach
  counts + source names only; full rows need the Pro API v2
  (``NM_LEAKCHECK_API_KEY``, Pro from $9.99/mo, $2.99/24h day
  pass).  Phone search on the free web form is a paid-tier
  feature; the free API route is what this rung uses.

NIGERIA NIN — licensed first, successor resellers second:
- Veripine (licensed, ₦200/call, consent-gated) stays the
  primary NIN rung in ``phone_osint.registration_identity``.
- YUSBAVERIFIER (``yusbaverifier_nin``): live storefront,
  NIN verification from ₦150, wallet-funded.  Public JS
  exposes ``POST api/process.php`` (action slugs incl.
  ``nin-verify``, ``bvn-verify``), ``POST api/auth.php`` and
  ``GET api/check_id_status.php?reference=`` polling.  The
  EXACT ``process.php`` POST body is UNCONFIRMED — it needs a
  live-browser capture (sign up, fund wallet, submit a
  ``nin-verify`` by phone with the synthetic number, capture
  the request).  Until then the adapter is built on the known
  shape, labelled ``scripted-only``, and never claims a live
  result.  No session token -> ``skipped`` naming the step.
- Validesk (``validesk_nin``): live storefront, NIN-by-phone
  ₦180-200, BVN-from-phone ₦205, wallet-funded, auto-refund.
  No public API endpoint is visible on the homepage — the
  lookup runs from the authenticated dashboard, so the
  adapter shape is a documented guess (``scripted-only``)
  pending the same live-browser capture.
- Marthington (``marthington_nin``): live, application-gated,
  ₦1,000/unit via Flutterwave wallet.  No public API visible;
  same ``scripted-only`` treatment.

PAKISTAN SIM-owner:
- ``paksim_lookup``: paksimdata.com.pk is bot-blocked (HTTP
  403 to every text fetch — do NOT re-probe by text fetch);
  paksimdetails.com.pk is a live SEO page whose widget has no
  visible API/form endpoint and redirects the check to
  paksimdata.  The rung is honest about both: without a live
  browser it ``skips`` naming the browser step and the
  official routes (PTA SIM Information System cnic.sims.pk —
  CNIC input only, CAPTCHA-gated; SMS your CNIC to 668 for a
  SIM count; ``N <number>`` to 76367 for the current network).
  No adapter here fakes a lookup result.

DEAD — no adapters, recorded with the test evidence
(``DEAD_NIN_SLIP_SITES`` / ``DEAD_PAKISTAN_GUIDES``):
- Every named 2024 NIN-slip site is dead, parked, for-sale or
  repurposed: XpressVerify (DNS/connect failure, domain
  suspended Mar 2024), AnyVerify (now a Pin Up Bet gambling
  affiliate page; .com parked), idfinder.com.ng (now Pin Up
  Bet), verify.ng (GoDaddy for-sale), championtech.com.ng
  (unreachable), trustyonline.com (parking page), plus the 14
  domains deactivated in the Aug 2025 NPF-NCCC sweep
  (verifymynin, goverify, trioplus, verify4me — now a default
  WordPress "Hello world!" post — subpoint, kremtech,
  inventures, verify.datashop, nikeverify.humanity).
- The Pakistani "guide" cluster (simsownerdetails.org.pk,
  checksimownerdetails.pk, simownerdetails.org,
  livetrackerpak.com) are WordPress guides that explicitly do
  NOT look up other people's numbers.
- TempPhoneNumber's keyless carrier API: HTTP 502 (tested).
  HaveIBeenPwned phone search: removed May 2025 relaunch
  (email-only now).  Neither gets a rung.

Every adapter takes an injectable ``opener`` with the same
shape as ``phone_osint._http_json`` (``opener(method, url,
headers=..., body=...) -> dict``) so tests stub the network;
production uses ``_http_json``.  No adapter ever raises: a
dead service is a status.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
from typing import Any

from .phone_osint import (
    CROWDSOURCED_HINT,
    PREFIX_DERIVED,
    SCRIPTED_ONLY,
    VERIFIED_LIVE,
    _clip,
    _digits,
    _http_json,
    _http_status,
    env_key,
)

#: Synthetic numbers only — the fictional 555-0100 range.  Used in
#: docstrings/tests; never a real person's number.
SYNTHETIC_NUMBERS = ("+15555550100", "+2348035550100")

_TRUECALLER_UA = "Truecaller/26.49.9 (Android;10)"
_EU_CC = {
    "44", "33", "49", "39", "34", "31", "46", "47", "41", "43", "32",
    "353", "351", "30", "36", "420", "48", "372", "371", "370",
    "385", "386", "421", "352", "356", "357", "358", "354", "355",
    "376", "377", "378", "423",  # EU/EEA/UK/CH/NO dial codes
}

# ── dead sources: recorded, never adapted ─────────────────────────


DEAD_NIN_SLIP_SITES: tuple[dict[str, str], ...] = (
    {"site": "XpressVerify", "domain": "xpressverify.com",
     "evidence": "DNS/connect failure (curl 000); domain suspended "
                 "17 Mar 2024 after the FIJ exposé; AfricaCheck "
                 "Jul 2024 confirms the site was taken down."},
    {"site": "AnyVerify", "domain": "anyverify.com.ng",
     "evidence": "Now a Pin Up Bet gambling-affiliate page "
                 "(fetched 2026-12-19); anyverify.com is a GoDaddy "
                 "parked page; deactivated in the Aug 2025 "
                 "NPF-NCCC sweep."},
    {"site": "idfinder.com.ng", "domain": "idfinder.com.ng",
     "evidence": "HTTP 200 but now a Pin Up Bet Nigeria "
                 "sports-betting site (fetched 2026-12-19)."},
    {"site": "verify.ng", "domain": "verify.ng",
     "evidence": 'HTTP 200, GoDaddy "domain is for sale" page.'},
    {"site": "championtech.com.ng", "domain": "championtech.com.ng",
     "evidence": "Unreachable (curl 000)."},
    {"site": "trustyonline.com", "domain": "trustyonline.com",
     "evidence": 'HTTP 200, "This domain is registered, but may '
                 "still be available\" parking page."},
    {"site": "verifymynin.com / goverify.com.ng / trioplus.ng / "
     "verify4me.com.ng / subpoint.com.ng / kremtech.com.ng / "
     "inventures.com.ng / verify.datashop.com.ng / "
     "nikeverify.humanity.com.ng",
     "domain": "NPF-NCCC Aug 2025 sweep (14 domains)",
     "evidence": "Deactivated 29 Aug 2025 (8 arrests); re-probed "
                 "Dec 2026: 000 / 404 / default WordPress "
                 '"Hello world!" post — all dead.'},
)

DEAD_PAKISTAN_GUIDES: tuple[dict[str, str], ...] = (
    {"site": "simsownerdetails.org.pk", "domain": "simsownerdetails.org.pk",
     "evidence": "WordPress guide; page itself says lookup sites "
                 '"show old leaked, partial or invented records".'},
    {"site": "checksimownerdetails.pk",
     "domain": "checksimownerdetails.pk",
     "evidence": '"Nothing you type leaves this page, and this site '
                 "does not look up other people's numbers\" — "
                 "official 667/668/76367 checks only."},
    {"site": "simownerdetails.org", "domain": "simownerdetails.org",
     "evidence": "WordPress guide; explains official checks only."},
    {"site": "livetrackerpak.com", "domain": "livetrackerpak.com",
     "evidence": 'WordPress guide: "no website… can legally show '
                 "you the owner of a number you don't own\"."},
)

DEAD_KEYLESS_APIS: tuple[dict[str, str], ...] = (
    {"site": "TempPhoneNumber carrier-lookup API",
     "domain": "temphonenumber.com",
     "evidence": "Documented keyless endpoint returns HTTP 502 "
                 "(tested on both hosts, Dec 2026)."},
    {"site": "HaveIBeenPwned phone search",
     "domain": "haveibeenpwned.com",
     "evidence": "Phone (and username) search removed in the "
                 "May 2025 relaunch — website is email-only; "
                 "paid API matches phones only against the single "
                 "2021 Facebook leak."},
)


def dead_sites_note() -> str:
    """One line naming the dead 2024 NIN-slip sites, for the
    dossier foot — the absence is a stated fact, never a gap."""
    names = ", ".join(d["site"].split(" / ")[0]
                      for d in DEAD_NIN_SLIP_SITES[:6])
    return (
        "The 2024 ₦100 NIN-slip sites are all dead — no adapters "
        "exist for them and none is pretended: " + names +
        " (DNS failures, parked/for-sale pages, or repurposed "
        "into gambling-affiliate SEO; the rest of the ring was "
        "deactivated in the Aug 2025 NPF-NCCC sweep).  The live "
        "successors are Validesk, YUSBAVERIFIER and Marthington "
        "(rungs above — account + funded wallet, exact dashboard "
        "API shapes still need a live-browser capture)."
    )


# ── helpers ──────────────────────────────────────────────────────


def _e164(phone: str) -> str:
    e164 = str(phone or "").strip()
    if e164 and not e164.startswith("+"):
        e164 = "+" + _digits(e164)
    return e164


def _blocked(rung: str, provenance: str, tried: str) -> dict[str, Any]:
    return {"rung": rung, "status": "blocked", "detail": {},
            "provenance": provenance, "tried": tried}


def _skipped(rung: str, provenance: str, tried: str) -> dict[str, Any]:
    return {"rung": rung, "status": "skipped", "detail": {},
            "provenance": provenance, "tried": tried}


def _call(opener: Any, method: str, url: str, *,
          headers: dict[str, str] | None = None,
          body: Any = None, timeout: float = 15.0) -> dict[str, Any]:
    """One fetch through the injectable opener or production HTTP."""
    if opener is not None:
        data = opener(method, url, headers=headers or {}, body=body)
        if isinstance(data, dict):
            return data
        return json.loads(data)
    return _http_json(method, url, headers=headers, body=body,
                      timeout=timeout)


def _country_iso(digits: str) -> str:
    """ISO country for a digit string, via lookup_deepdig's table."""
    from .lookup_deepdig import _TRUECALLER_CC

    for prefix in sorted(_TRUECALLER_CC, key=len, reverse=True):
        if digits.startswith(prefix):
            return _TRUECALLER_CC[prefix]
    return ""


# ── (d) keyless: libphonenumber offline detail ───────────────────


def libphonenumber_detail(phone: str) -> dict[str, Any]:
    """Offline parse/validate/type/geo/carrier/timezone (keyless).

    ``phonenumbers`` (Google's libphonenumber) directly — the
    repo's ``carrier_offline`` rung covers carrier/region via
    ``PhoneIntelAdapter``; this rung adds validity, line type
    and timezone, and names the lib when it is absent instead
    of guessing.  Carrier here is the ORIGINAL assignee of the
    range, never a ported carrier; it cannot say if a number
    is live.  Provenance: prefix-derived.
    """
    e164 = _e164(phone)
    if not e164:
        return _skipped("offline", PREFIX_DERIVED,
                        "offline: no number given")
    try:
        import phonenumbers
        from phonenumbers import carrier as _carrier
        from phonenumbers import geocoder as _geocoder
        from phonenumbers import timezone as _tz
    except ImportError:
        return _skipped(
            "offline", PREFIX_DERIVED,
            "offline: skipped — phonenumbers lib not installed "
            "(self-provision failed or unavailable in this cell)")
    try:
        parsed = phonenumbers.parse(e164, None)
    except Exception as exc:  # noqa: BLE001 - a bad number is a status
        return {"rung": "offline", "status": "error", "detail": {},
                "provenance": PREFIX_DERIVED,
                "tried": "offline: not a parseable number (" +
                         _clip(str(exc), 60) + ")"}
    valid = bool(phonenumbers.is_valid_number(parsed))
    possible = bool(phonenumbers.is_possible_number(parsed))
    ntype = phonenumbers.number_type(parsed)
    type_names = {0: "fixed-line", 1: "mobile", 2: "fixed-line-or-mobile",
                  3: "toll-free", 4: "premium-rate", 5: "shared-cost",
                  6: "voip", 7: "personal", 8: "pager", 9: "uan",
                  10: "voicemail", 99: "unknown"}
    region = str(phonenumbers.region_code_for_number(parsed) or "")
    detail = {
        "e164": e164,
        "valid": valid,
        "possible": possible,
        "type": type_names.get(int(ntype), "unknown"),
        "region": region,
        "geo": str(_geocoder.description_for_number(parsed, "en") or ""),
        "carrier": str(_carrier.name_for_number(parsed, "en") or ""),
        "timezone": list(_tz.time_zones_for_number(parsed) or []),
    }
    if not valid:
        return {"rung": "offline", "status": "not_found",
                "detail": detail, "provenance": PREFIX_DERIVED,
                "tried": "offline: " + e164 + " is not a valid number "
                         "(libphonenumber — the fictional 555-01xx "
                         "range is invalid, as expected)"}
    text = ", ".join(v for v in (
        detail["carrier"], detail["type"], detail["geo"],
        detail["timezone"][0] if detail["timezone"] else "") if v)
    return {"rung": "offline", "status": "found", "detail": detail,
            "provenance": PREFIX_DERIVED,
            "tried": "offline: " + (text or "valid number")}


# ── (d) keyless: 6X Communications carrier lookup ───────────────


def carrier_6x(phone: str, *, opener: Any = None) -> dict[str, Any]:
    """Live carrier-by-prefix lookup, keyless (best-effort).

    ``GET https://6xcom.com/api/carrier-lookup?number=<e164>``
    — the front-end endpoint of 6xcom.com/carrier-lookup, found
    in the page's own JS.  Live-tested 2026-12-19 from this
    cell: NG +2348035550100 -> HTTP 200, ``found:true,
    confident:true``, MTN, MCC 621; US +15555550100 ->
    ``confident:false`` (prefix data only — 555-01xx is not a
    real assigned range).  UNDOCUMENTED: the programmatic API
    is officially "free for approved wholesale accounts", so
    this endpoint may gain a key/allowlist later; heavy
    automated use may trip abuse limits.  Original carrier by
    prefix only — portability can differ.  A non-200 / empty
    answer is ``blocked`` (the rung is best-effort, never a
    clean negative); ``phonenumbers`` stays the fallback.
    """
    e164 = _e164(phone)
    if not e164:
        return _skipped("carrier6x", VERIFIED_LIVE,
                        "carrier (6X): no number given")
    url = ("https://6xcom.com/api/carrier-lookup?number="
           + urllib.parse.quote(e164))
    try:
        data = _call(opener, "GET", url, timeout=8.0)
    except Exception as exc:  # noqa: BLE001 - a dead endpoint is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked(
                "carrier6x", VERIFIED_LIVE,
                "carrier (6X): the endpoint rejected the request "
                "(undocumented front-end endpoint — it may now "
                "need a wholesale account; phonenumbers offline "
                "stays the fallback)")
        return _blocked("carrier6x", VERIFIED_LIVE,
                        "carrier (6X): no answer from 6xcom "
                        "(undocumented endpoint, best-effort)")
    if not isinstance(data, dict) or not data.get("found"):
        return {"rung": "carrier6x", "status": "not_found",
                "detail": {}, "provenance": VERIFIED_LIVE,
                "tried": "carrier (6X): no carrier match for "
                         + e164}
    matches = data.get("matches") or []
    first = matches[0] if isinstance(matches, list) and matches else {}
    if not isinstance(first, dict):
        first = {}
    operators = first.get("operators") or []
    detail = {
        "country": str(first.get("country_name") or first.get("country")
                       or ""),
        "network": str(first.get("network") or ""),
        "mcc": str(first.get("mcc") or ""),
        "confident": bool(data.get("confident")),
        "operators": [str(o.get("network") or "")
                      for o in operators if isinstance(o, dict)],
    }
    network = detail["network"]
    if not network:
        return {"rung": "carrier6x", "status": "not_found",
                "detail": detail, "provenance": VERIFIED_LIVE,
                "tried": "carrier (6X): answered but named no "
                         "network for " + e164}
    confidence = ("confident" if detail["confident"]
                  else "low-confidence prefix match")
    return {"rung": "carrier6x", "status": "found", "detail": detail,
            "provenance": VERIFIED_LIVE,
            "tried": f"carrier (6X): {network} "
                     f"({detail['country']}, MCC {detail['mcc']}) — "
                     f"{confidence}, undocumented endpoint, "
                     "best-effort"}


# ── (c) keyed free-tier validators ───────────────────────────────


def _keyed_validate(rung: str, phone: str, *, key: str | None,
                    env_names: tuple[str, ...],
                    signup: str, quota: str, url: str,
                    headers: dict[str, str] | None = None,
                    body: Any = None, method: str = "GET",
                    opener: Any = None,
                    parse: Any = None) -> dict[str, Any]:
    """One keyed validation adapter, shared shape.

    No key -> ``skipped`` naming the signup + free quota (the
    key is mandatory even on the free tier — every one of these
    endpoints was live-tested without a key in Dec 2026 and
    answered with a well-formed "key missing" error).  401/403
    -> ``blocked`` (key rejected).  ``parse`` maps the vendor
    JSON to ``(valid, detail, text)``; the default mapping reads
    the usual field names.
    """
    api_key = (key if key is not None
               else env_key(*env_names))
    if not api_key:
        return _skipped(
            rung, VERIFIED_LIVE,
            f"{rung}: skipped — no key ({' / '.join(env_names)}; "
            f"free tier {quota} — sign up at {signup}, copy the "
            "key from the dashboard, hand it over with "
            f"/keys set {rung})")
    try:
        data = _call(opener, method, url, headers=headers or {},
                     body=body)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked(rung, VERIFIED_LIVE,
                            f"{rung}: the key was rejected")
        return _blocked(rung, VERIFIED_LIVE,
                        f"{rung}: no answer from the provider")
    if not isinstance(data, dict):
        return {"rung": rung, "status": "error", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": f"{rung}: provider answered in an unknown "
                         "shape"}
    if parse is not None:
        valid, detail, text = parse(data)
    else:
        valid = data.get("valid")
        if valid is None:
            valid = data.get("success")
        detail = {
            "carrier": str(data.get("carrier") or ""),
            "line_type": str(data.get("line_type") or
                             data.get("lineType") or ""),
            "country": str(data.get("country_name") or
                           data.get("country") or ""),
            "location": str(data.get("location") or ""),
        }
        text = ", ".join(v for v in detail.values() if v)
    if valid is False:
        return {"rung": rung, "status": "not_found", "detail": detail,
                "provenance": VERIFIED_LIVE,
                "tried": f"{rung}: provider says this number is "
                         "not valid"}
    return {"rung": rung, "status": "found", "detail": detail,
            "provenance": VERIFIED_LIVE,
            "tried": f"{rung}: " + (text or "valid number")}


def veriphone_lookup(phone: str, *, api_key: str | None = None,
                     opener: Any = None) -> dict[str, Any]:
    """Veriphone phone validation (KEYED, free tier 1,000/mo).

    ``GET https://api.veriphone.io/v3/verify?phone=<e164>&key=
    <key>`` (key also accepted as ``Authorization: Bearer``).
    Free: 1,000 credits/mo, no card, no rollover; a "Current
    Carrier Lookup" (ported-number carrier) costs 10 credits.
    Returns validity, line type, carrier, region, country,
    E.164/local formats, timezone.  Tested without a key Dec
    2026: ``Missing Parameter: key`` — the endpoint is live,
    the key is mandatory.
    """
    e164 = _e164(phone)
    url = ("https://api.veriphone.io/v3/verify?phone="
           + urllib.parse.quote(e164) + "&key="
           + urllib.parse.quote(
               api_key if api_key is not None
               else env_key("NM_VERIPHONE_API_KEY")))
    return _keyed_validate(
        "veriphone", e164, key=api_key,
        env_names=("NM_VERIPHONE_API_KEY",),
        signup="https://veriphone.io", quota="1,000 credits/mo",
        url=url, opener=opener)


def ipqualityscore_lookup(phone: str, *, api_key: str | None = None,
                          opener: Any = None) -> dict[str, Any]:
    """IPQualityScore phone validation (KEYED, free 1,000/mo).

    ``GET https://www.ipqualityscore.com/api/json/phone/{key}/
    {phone}``.  Free: 1,000 lookups/mo, capped 35/day, renews
    monthly; a BUSINESS email is required for signup.  Adds
    fraud score (0-100), VOIP/prepaid, risky, recent abuse,
    leaked and spammer flags — the only validator here that
    scores fraud.  Tested with a dummy key Dec 2026: "Invalid
    or unauthorized key" — endpoint live, key mandatory.
    """
    e164 = _e164(phone)
    key = (api_key if api_key is not None
           else env_key("NM_IPQUALITYSCORE_API_KEY",
                        "NM_IPQS_API_KEY"))
    url = ("https://www.ipqualityscore.com/api/json/phone/"
           + urllib.parse.quote(key) + "/"
           + urllib.parse.quote(e164))

    def _parse(data: dict[str, Any]) -> tuple[Any, dict[str, Any], str]:
        detail = {
            "carrier": str(data.get("carrier") or ""),
            "line_type": str(data.get("line_type") or ""),
            "country": str(data.get("country") or ""),
            "fraud_score": data.get("fraud_score"),
            "voip": bool(data.get("VOIP")),
            "prepaid": bool(data.get("prepaid")),
            "risky": bool(data.get("risky")),
            "leaked": bool(data.get("leaked")),
            "spammer": bool(data.get("spammer")),
        }
        text = ", ".join(v for v in (
            detail["carrier"], detail["line_type"],
            detail["country"]) if v)
        if detail["fraud_score"] is not None:
            text += f" — fraud score {detail['fraud_score']}/100"
        return data.get("valid"), detail, text

    return _keyed_validate(
        "ipqs", e164, key=api_key,
        env_names=("NM_IPQUALITYSCORE_API_KEY", "NM_IPQS_API_KEY"),
        signup="https://www.ipqualityscore.com/create-account",
        quota="1,000 lookups/mo (35/day)", url=url, opener=opener,
        parse=_parse)


def numlookup_lookup(phone: str, *, api_key: str | None = None,
                     opener: Any = None) -> dict[str, Any]:
    """NumLookupAPI phone validation (KEYED, free 100 req/mo).

    ``GET https://api.numlookupapi.com/v1/validate?number=
    <e164>&api_key=<key>``.  Tested without a key Dec 2026:
    ``missing_api_key`` — endpoint live, key mandatory.
    """
    e164 = _e164(phone)
    key = (api_key if api_key is not None
           else env_key("NM_NUMLOOKUP_API_KEY"))
    url = ("https://api.numlookupapi.com/v1/validate?number="
           + urllib.parse.quote(e164) + "&api_key="
           + urllib.parse.quote(key))
    return _keyed_validate(
        "numlookup", e164, key=api_key,
        env_names=("NM_NUMLOOKUP_API_KEY",),
        signup="https://app.numlookupapi.com",
        quota="100 req/mo", url=url, opener=opener)


def abstract_lookup(phone: str, *, api_key: str | None = None,
                    opener: Any = None) -> dict[str, Any]:
    """AbstractAPI phone validation (KEYED, free 100 req/mo).

    ``GET https://phonevalidation.abstractapi.com/v1/?api_key=
    <key>&phone=<e164>``.  Tested without a key Dec 2026:
    ``api_key required`` — endpoint live, key mandatory.
    """
    e164 = _e164(phone)
    key = (api_key if api_key is not None
           else env_key("NM_ABSTRACT_API_KEY"))
    url = ("https://phonevalidation.abstractapi.com/v1/?api_key="
           + urllib.parse.quote(key) + "&phone="
           + urllib.parse.quote(e164))
    return _keyed_validate(
        "abstract", e164, key=api_key,
        env_names=("NM_ABSTRACT_API_KEY",),
        signup="https://www.abstractapi.com",
        quota="100 req/mo", url=url, opener=opener)


def neutrino_lookup(phone: str, *, api_key: str | None = None,
                    opener: Any = None) -> dict[str, Any]:
    """Neutrino phone-validate (KEYED, free 50 req/day).

    ``GET https://neutrinoapi.net/phone-validate?user-id=
    <id>&api-key=<key>&number=<e164>`` — the key is a
    ``user-id|api-key`` pair (``NM_NEUTRINO_USER_ID`` +
    ``NM_NEUTRINO_API_KEY``, or one ``NM_NEUTRINO_KEY`` in
    that form).  Tested without a key Dec 2026: ``ACCESS
    DENIED. USER ID OR API KEY INVALID`` — endpoint live, key
    mandatory.
    """
    e164 = _e164(phone)
    raw = (api_key if api_key is not None
           else env_key("NM_NEUTRINO_KEY"))
    user_id = env_key("NM_NEUTRINO_USER_ID")
    secret = env_key("NM_NEUTRINO_API_KEY")
    if not raw and user_id and secret:
        raw = user_id + "|" + secret
    if raw and "|" in raw:
        user_id, secret = raw.split("|", 1)
    url = ("https://neutrinoapi.net/phone-validate?user-id="
           + urllib.parse.quote(user_id or "")
           + "&api-key=" + urllib.parse.quote(secret or "")
           + "&number=" + urllib.parse.quote(e164))
    return _keyed_validate(
        "neutrino", e164, key=(raw or None),
        env_names=("NM_NEUTRINO_KEY",
                   "NM_NEUTRINO_USER_ID", "NM_NEUTRINO_API_KEY"),
        signup="https://www.neutrinoapi.com",
        quota="50 req/day", url=url, opener=opener)


# ── (c) 2Chat WhatsApp check ─────────────────────────────────────


def twochat_check(phone: str, *, api_key: str | None = None,
                  own_number: str | None = None,
                  opener: Any = None) -> dict[str, Any]:
    """2Chat WhatsApp number check (KEYED + connected number).

    ``GET https://api.p.2chat.io/open/whatsapp/check-number/
    {own-number}/{number-to-check}`` with ``X-User-API-Key``.
    Needs a free 2Chat account (7-day trial, 100 checks,
    10 req/min) AND a WhatsApp number connected to 2Chat — the
    check runs through your own number, with ban risk if run
    fast or in bulk.  No key -> HTTP 403 "Not authenticated"
    (tested Dec 2026).  The free single-number web checker is
    browser-only, not an API.
    """
    e164 = _e164(phone)
    key = (api_key if api_key is not None
           else env_key("NM_TWOCHAT_API_KEY"))
    own = (own_number if own_number is not None
           else env_key("NM_TWOCHAT_NUMBER"))
    if not key or not own:
        missing = "key (NM_TWOCHAT_API_KEY)" if not key else \
            "your connected WhatsApp number (NM_TWOCHAT_NUMBER)"
        return _skipped(
            "twochat", VERIFIED_LIVE,
            "2chat whatsapp check: skipped — no " + missing +
            " (free 2Chat account, 7-day trial, 100 checks; the "
            "check runs through your own connected WhatsApp "
            "number — hand the key over with /keys set twochat)")
    own_digits = _digits(own)
    url = ("https://api.p.2chat.io/open/whatsapp/check-number/"
           + urllib.parse.quote(own_digits) + "/"
           + urllib.parse.quote(_digits(e164)))
    headers = {"X-User-API-Key": key}
    try:
        data = _call(opener, "GET", url, headers=headers)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked("twochat", VERIFIED_LIVE,
                            "2chat whatsapp check: not authenticated "
                            "(key rejected)")
        return _blocked("twochat", VERIFIED_LIVE,
                        "2chat whatsapp check: no answer from 2Chat")
    exists = data.get("exists")
    if exists is None:
        exists = data.get("is_whatsapp")
    if exists is None:
        exists = data.get("on_whatsapp")
    if exists is False:
        return {"rung": "twochat", "status": "not_found",
                "detail": {"registered": False},
                "provenance": VERIFIED_LIVE,
                "tried": "2chat whatsapp check: not on WhatsApp"}
    if exists is True:
        return {"rung": "twochat", "status": "found",
                "detail": {"registered": True},
                "provenance": VERIFIED_LIVE,
                "tried": "2chat whatsapp check: registered on "
                         "WhatsApp (via your connected number)"}
    return {"rung": "twochat", "status": "error", "detail": {},
            "provenance": VERIFIED_LIVE,
            "tried": "2chat whatsapp check: answered in an unknown "
                     "shape"}


# ── (b) Truecaller via truecallerjs ──────────────────────────────


TRUECALLER_IMPORT_STEP = (
    "import the installationId from a logged-in Truecaller "
    "Android app — root route: read "
    "/data/data/com.truecaller/files/account.v2.bak, take the "
    "@-prefixed value, strip the @, hand it over with "
    "/keys set truecaller (NM_TRUECALLER_TOKEN); non-root: test "
    "the Truecaller-Web network-inspection route (unverified). "
    "OTP login from Node.js/a server is dead by server policy: "
    "Truecaller demands Play Integrity attestation (live-tested "
    "status 20001)."
)


def _truecaller_region(digits: str) -> str:
    """search5 host region: ``eu`` for EU/EEA/UK/CH/NO etc."""
    iso = _country_iso(digits)
    return "eu" if iso in _EU_CC else "noneu"


def truecaller_check_credentials(installation_id: str | None = None,
                                 *, opener: Any = None) -> dict[str, Any]:
    """Validate an imported Truecaller installationId (keyed).

    ``POST account-noneu.truecaller.com/v1/credentials`` with
    ``Authorization: Bearer <installationId>`` — the
    truecallerjs ``checkCredentials`` step.  Run this right
    after an import, before any search: the live 401 test
    (Dec 2026) proves the search path only needs a valid
    token, and this is how you learn whether yours is one.
    """
    token = (installation_id if installation_id is not None
             else env_key("NM_TRUECALLER_TOKEN"))
    if not token:
        return {"status": "skipped", "detail": {},
                "tried": "truecaller credentials: skipped — no "
                         "installationId (" + TRUECALLER_IMPORT_STEP + ")"}
    url = "https://account-noneu.truecaller.com/v1/credentials"
    headers = {"Authorization": "Bearer " + token,
               "User-Agent": _TRUECALLER_UA}
    try:
        data = _call(opener, "POST", url, headers=headers, body={})
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return {"status": "blocked", "detail": {},
                    "tried": "truecaller credentials: token rejected "
                             "(HTTP 401 — re-import the "
                             "installationId from the logged-in app)"}
        return {"status": "blocked", "detail": {},
                "tried": "truecaller credentials: no answer from "
                         "Truecaller"}
    return {"status": "found" if isinstance(data, dict) else "error",
            "detail": data if isinstance(data, dict) else {},
            "tried": "truecaller credentials: installationId "
                     "accepted" if isinstance(data, dict)
                     else "truecaller credentials: answered in an "
                     "unknown shape"}


def _truecaller_parse(data: dict[str, Any]) -> tuple[str, dict, str]:
    """One truecallerjs search payload -> (name, detail, text)."""
    if isinstance(data.get("status"), int) and data["status"] == 20001:
        raise _PlayIntegrity(data)
    entries = data.get("data") or []
    if not entries or not isinstance(entries[0], dict):
        return "", {}, ""
    first = entries[0]
    name = str(first.get("name") or "")
    detail: dict[str, Any] = {"name": name}
    alt = str(first.get("altName") or "")
    if alt:
        detail["alt_name"] = alt
    addresses = first.get("addresses") or []
    if isinstance(addresses, list) and addresses:
        detail["addresses"] = addresses
    emails = first.get("internetAddresses") or []
    if isinstance(emails, list) and emails:
        detail["emails"] = [str(e.get("id") or e)
                            for e in emails
                            if isinstance(e, (dict, str))]
    image = str(first.get("image") or "")
    if image:
        detail["image"] = image
    return name, detail, name


class _PlayIntegrity(Exception):
    """Truecaller status 20001 — Play Integrity wall (no OTP)."""

    def __init__(self, payload: dict[str, Any]):
        super().__init__("20001")
        self.payload = payload


def truecaller_js_search(phone: str, *,
                         installation_id: str | None = None,
                         opener: Any = None) -> dict[str, Any]:
    """Caller name via truecallerjs' Android-app API (KEYED rung).

    ``GET search5-{noneu,eu}.truecaller.com/v2/search?q=<e164>
    &countryCode=<ISO>&type=2&encoding=json``, ``Authorization:
    Bearer <installationId>``, User-Agent ``Truecaller/26.49.9
    (Android;10)`` — the truecallerjs 3.0.1 search path.  The
    token is the Android app's installationId
    (``NM_TRUECALLER_TOKEN``); see ``TRUECALLER_IMPORT_STEP``
    for the exact Android step.  Status 20001 in the payload
    means the server wants Play Integrity attestation before
    sending an OTP — that path is dead from a server, so it
    reads as ``blocked``, never as "no name".  A name here is
    a crowdsourced hint, never a fact.
    """
    e164 = _e164(phone)
    token = (installation_id if installation_id is not None
             else env_key("NM_TRUECALLER_TOKEN"))
    if not token:
        return _skipped(
            "callerid_js", CROWDSOURCED_HINT,
            "caller name (truecallerjs): skipped — no "
            "installationId (" + TRUECALLER_IMPORT_STEP + ")")
    digits = _digits(e164)
    iso = _country_iso(digits)
    region = _truecaller_region(digits)
    url = ("https://search5-" + region + ".truecaller.com/v2/search?q="
           + urllib.parse.quote(e164)
           + "&countryCode=" + urllib.parse.quote(iso)
           + "&type=2&encoding=json")
    headers = {"Authorization": "Bearer " + token,
               "User-Agent": _TRUECALLER_UA}
    try:
        data = _call(opener, "GET", url, headers=headers)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked(
                "callerid_js", CROWDSOURCED_HINT,
                "caller name (truecallerjs): token rejected "
                "(HTTP 401 — the installationId is stale; "
                "re-import it from the logged-in app)")
        return _blocked("callerid_js", CROWDSOURCED_HINT,
                        "caller name (truecallerjs): no answer from "
                        "Truecaller")
    try:
        name, detail, _text = _truecaller_parse(data)
    except _PlayIntegrity:
        return _blocked(
            "callerid_js", CROWDSOURCED_HINT,
            "caller name (truecallerjs): Truecaller demands Play "
            "Integrity attestation before sending an OTP (status "
            "20001, live-tested) — OTP login from a server is "
            "dead; import the installationId from the logged-in "
            "Android app instead")
    if not name:
        return {"rung": "callerid_js", "status": "not_found",
                "detail": {}, "provenance": CROWDSOURCED_HINT,
                "tried": "caller name (truecallerjs): no name for "
                         "this number"}
    return {"rung": "callerid_js", "status": "found", "detail": detail,
            "provenance": CROWDSOURCED_HINT,
            "tried": "caller name (truecallerjs): " + name +
                     " (crowdsourced name tag — a hint, often "
                     "wrong/stale, never a fact)"}


def truecaller_js_bulk(numbers: list[str], *,
                       installation_id: str | None = None,
                       opener: Any = None) -> dict[str, Any]:
    """Bulk caller-name search (truecallerjs ``/v2/bulk``).

    ``GET search5-noneu.truecaller.com/v2/bulk?q=<e164,comma-
    separated>&countryCode=<ISO>&type=14``.  Same token, same
    Play Integrity wall, same import step as the single search.
    No caps: the caller decides the batch; Truecaller's own
    server limits still apply and read as ``blocked``.
    """
    token = (installation_id if installation_id is not None
             else env_key("NM_TRUECALLER_TOKEN"))
    if not token:
        return {"status": "skipped", "detail": {}, "results": [],
                "tried": "truecaller bulk: skipped — no "
                         "installationId (" + TRUECALLER_IMPORT_STEP + ")"}
    cleaned = [_e164(n) for n in (numbers or []) if _digits(n)]
    if not cleaned:
        return {"status": "not_found", "detail": {}, "results": [],
                "tried": "truecaller bulk: no numbers given"}
    url = ("https://search5-noneu.truecaller.com/v2/bulk?q="
           + urllib.parse.quote(",".join(cleaned))
           + "&countryCode="
           + urllib.parse.quote(_country_iso(_digits(cleaned[0])))
           + "&type=14")
    headers = {"Authorization": "Bearer " + token,
               "User-Agent": _TRUECALLER_UA}
    try:
        data = _call(opener, "GET", url, headers=headers)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return {"status": "blocked", "detail": {}, "results": [],
                    "tried": "truecaller bulk: token rejected "
                             "(HTTP 401 — re-import the "
                             "installationId)"}
        return {"status": "blocked", "detail": {}, "results": [],
                "tried": "truecaller bulk: no answer from Truecaller"}
    try:
        _name, _detail, _text = _truecaller_parse(data)
    except _PlayIntegrity:
        return {"status": "blocked", "detail": {}, "results": [],
                "tried": "truecaller bulk: Play Integrity "
                         "attestation required (status 20001)"}
    entries = data.get("data") or []
    results = []
    for entry in entries:
        if isinstance(entry, dict):
            results.append({"name": str(entry.get("name") or ""),
                            "detail": entry})
    return {"status": "found" if results else "not_found",
            "detail": {}, "results": results,
            "tried": f"truecaller bulk: {len(results)} name"
                     f"{'s' if len(results) != 1 else ''} for "
                     f"{len(cleaned)} numbers"}


# ── breach: LeakCheck phone rung (free counts + paid rows) ───────


def leakcheck_phone(phone: str, *, api_key: str | None = None,
                    search_fn: Any = None,
                    pro_fn: Any = None) -> dict[str, Any]:
    """Breach exposure for one phone number via LeakCheck.

    Free counts first: the public API ``GET leakcheck.io/api/
    public?check=<query>`` (in-repo ``LeakCheckAdapter.
    search_with_status``) returns breach NAMES + source names
    only — never values.  Full rows need the Pro API v2
    (``NM_LEAKCHECK_API_KEY``, Pro from $9.99/mo, $2.99/24h
    day pass) via ``LeakCheckAdapter.search_pro``.  The free
    web check is a JS form and phone search there is a
    paid-tier feature, so the API route is the rung.  A hit is
    leak-dependent, never a confirmed identity; a blocked call
    is never a clean negative.
    """
    e164 = _e164(phone)
    if not e164:
        return _skipped("leakcheck", "leak-dependent",
                        "leakcheck (phone): no number given")
    if search_fn is not None:
        try:
            hits, api_status = search_fn(e164)
        except Exception as exc:  # noqa: BLE001 - a rung is a status
            return {"rung": "leakcheck", "status": "error",
                    "detail": {}, "provenance": "leak-dependent",
                    "tried": "leakcheck (phone): failed (" +
                             _clip(str(exc), 60) + ")"}
    else:
        try:
            from ..search.osint import LeakCheckAdapter

            hits, api_status = LeakCheckAdapter(
                ).search_with_status(e164, limit=5)
        except Exception as exc:  # noqa: BLE001 - a rung is a status
            return {"rung": "leakcheck", "status": "error",
                    "detail": {}, "provenance": "leak-dependent",
                    "tried": "leakcheck (phone): failed (" +
                             _clip(str(exc), 60) + ")"}
    if api_status == "blocked":
        return _blocked("leakcheck", "leak-dependent",
                        "leakcheck (phone): no answer — the API did "
                        "not respond (not a clean negative)")
    sources: list[str] = []
    if hits:
        first = hits[0]
        snippet = str(getattr(first, "snippet", "") or "")
        for part in snippet.replace("Found in ", "").split(":")[-1].split(","):
            name = part.strip().strip("()")
            if name:
                sources.append(name)
    key = (api_key if api_key is not None
           else env_key("NM_LEAKCHECK_API_KEY", "NM_LEAKCHECK_KEY"))
    pro_note = ("full rows need the Pro key (NM_LEAKCHECK_API_KEY, "
                "Pro from $9.99/mo; hand it over with "
                "/keys set leakcheck)")
    if not hits:
        tried = ("leakcheck (phone): no breach for " + e164)
        if not key:
            tried += " — " + pro_note
        return {"rung": "leakcheck", "status": "not_found",
                "detail": {"sources": []},
                "provenance": "leak-dependent", "tried": tried}
    detail: dict[str, Any] = {"sources": sources[:5],
                              "count": len(hits)}
    if key:
        if pro_fn is not None:
            try:
                records, pro_status = pro_fn(e164, api_key=key)
            except Exception:  # noqa: BLE001 - Pro is a bonus, not the rung
                records, pro_status = [], "blocked"
        else:
            try:
                from ..search.osint import LeakCheckAdapter

                records, pro_status = LeakCheckAdapter(
                    ).search_pro(e164, api_key=key, limit=5)
            except Exception:  # noqa: BLE001 - Pro is a bonus
                records, pro_status = [], "blocked"
        if pro_status == "ok" and records:
            detail["records"] = len(records)
            detail["pro"] = True
    return {"rung": "leakcheck", "status": "found", "detail": detail,
            "provenance": "leak-dependent",
            "tried": "leakcheck (phone): found in "
                     f"{len(sources) or len(hits)} breach source"
                     f"{'s' if (len(sources) or len(hits)) != 1 else ''}"
                     + (f" ({', '.join(sources[:5])})"
                        if sources else "")
                     + (" — full rows via Pro" if detail.get("pro")
                        else " — " + pro_note)}


# ── (a) Nigeria NIN successor resellers ──────────────────────────


def _reseller_skipped(rung: str, name: str, cost: str, step: str,
                      env_name: str) -> dict[str, Any]:
    return _skipped(
        rung, SCRIPTED_ONLY,
        f"{name}: skipped — needs an account + funded wallet "
        f"({cost}; hand the session over with /keys set "
        f"{rung} once logged in, {env_name}) — {step}")


def yusbaverifier_nin(phone: str, *, session: str | None = None,
                      slip_type: str = "standard",
                      opener: Any = None) -> dict[str, Any]:
    """NIN-by-phone via YUSBAVERIFIER (BEST adapter lead).

    Live storefront (yusbaverifier.com.ng): NIN verification
    from ₦150, BVN verification from ₦180, wallet funded by
    bank transfer.  Public JS (``assets/js/script.js``)
    exposes ``POST api/process.php`` (action slugs incl.
    ``nin-verify``, ``bvn-verify``), ``POST api/auth.php``
    and ``GET api/check_id_status.php?reference=`` polling
    (first poll after 3s, then every 5s).  The EXACT
    ``process.php`` POST body is UNCONFIRMED — it needs a
    live-browser capture (sign up, fund wallet ~₦500, submit
    a ``nin-verify`` by phone with +2348035550100, capture the
    request + the status-poll payload).  Until that capture
    this adapter is built on the known shape and labelled
    ``scripted-only``: it never claims a live result.  The
    rung is consent-gated like the licensed NIN rung — the
    caller passes ``consent`` through ``phone_dossier``;
    without it the rung skips (see ``registration_identity``
    for the NDPA note).  Consent is enforced by the dossier,
    not re-checked here, so a direct call must be made with
    the subject's consent.
    """
    e164 = _e164(phone)
    digits = _digits(e164)
    if not digits.startswith("234"):
        return _skipped(
            "nin_yusba", SCRIPTED_ONLY,
            "yusbaverifier: skipped — Nigeria NIN only "
            "(this number is not Nigerian)")
    token = (session if session is not None
             else env_key("NM_YUSBAVERIFIER_SESSION"))
    if not token:
        return _reseller_skipped(
            "nin_yusba", "yusbaverifier", "NIN from ₦150",
            "exact process.php POST body still needs a "
            "live-browser capture — sign up, fund the wallet, "
            "submit nin-verify by phone, capture the request",
            "NM_YUSBAVERIFIER_SESSION")
    body = {"action": "nin-verify", "phone": e164,
            "slip_type": slip_type}
    headers = {"Authorization": "Bearer " + token}
    try:
        data = _call(opener, "POST",
                     "https://yusbaverifier.com.ng/api/process.php",
                     headers=headers, body=body)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked("nin_yusba", SCRIPTED_ONLY,
                            "yusbaverifier: session rejected — log "
                            "in again and hand over a fresh session")
        return _blocked("nin_yusba", SCRIPTED_ONLY,
                        "yusbaverifier: no answer (endpoint shape "
                        "is scripted-only until the live-browser "
                        "capture confirms the POST body)")
    reference = str(data.get("reference") or data.get("ref") or "")
    if reference:
        try:
            status_data = _call(
                opener, "GET",
                "https://yusbaverifier.com.ng/api/check_id_status.php"
                "?reference=" + urllib.parse.quote(reference),
                headers=headers)
        except Exception:  # noqa: BLE001 - the submit is the fact
            status_data = {}
        if isinstance(status_data, dict) and status_data:
            data = status_data
    record: dict[str, Any] = {}
    if isinstance(data.get("data"), dict):
        record = dict(data["data"])
    elif isinstance(data, dict):
        record = {k: v for k, v in data.items()
                  if k in ("nin", "firstname", "first_name", "surname",
                           "last_name", "name", "phone")}
    nin = str(record.get("nin") or "")
    name = str(record.get("name") or
               " ".join(p for p in (
                   str(record.get("firstname") or
                       record.get("first_name") or ""),
                   str(record.get("surname") or
                       record.get("last_name") or "")) if p))
    if not nin and not name:
        return {"rung": "nin_yusba", "status": "not_found",
                "detail": {}, "provenance": SCRIPTED_ONLY,
                "tried": "yusbaverifier: no NIN record for this "
                         "number (scripted-only shape — confirm "
                         "live before trusting it)"}
    detail = {"name": name, "nin": nin,
              "nin_masked": ("•••••••" + nin[-4:] if len(nin) > 4
                             else "•••••••")}
    return {"rung": "nin_yusba", "status": "found", "detail": detail,
            "provenance": SCRIPTED_ONLY,
            "tried": "yusbaverifier: " + (name or "NIN record found")
                     + (f" — NIN {detail['nin_masked']}" if nin else "")
                     + " (scripted-only shape — confirm live)"}


def validesk_nin(phone: str, *, session: str | None = None,
                 slip_type: str = "premium",
                 opener: Any = None) -> dict[str, Any]:
    """NIN-by-phone via Validesk (live storefront, no public API).

    validesk.com.ng: NIN search by phone — Premium ₦200,
    Standard ₦180, Regular ₦180; BVN slip from phone ₦205;
    wallet-funded, auto-refund if no record.  No public
    unauthenticated API endpoint is visible on the homepage
    (the lookup runs from the authenticated dashboard), so
    the adapter shape below is a DOCUMENTED GUESS, labelled
    ``scripted-only``: the live-browser step is to create an
    account, fund the wallet (min. ₦200), run "Search by
    Phone" with +2348035550100 and capture the dashboard
    request — that capture is the adapter spec.
    """
    e164 = _e164(phone)
    digits = _digits(e164)
    if not digits.startswith("234"):
        return _skipped(
            "nin_validesk", SCRIPTED_ONLY,
            "validesk: skipped — Nigeria NIN only "
            "(this number is not Nigerian)")
    token = (session if session is not None
             else env_key("NM_VALIDESK_SESSION"))
    if not token:
        return _reseller_skipped(
            "nin_validesk", "validesk", "NIN-by-phone ₦180–200",
            "no public API endpoint is visible — the dashboard "
            "API call still needs a live-browser capture",
            "NM_VALIDESK_SESSION")
    body = {"search_type": "phone", "phone": e164,
            "slip_type": slip_type}
    headers = {"Authorization": "Bearer " + token}
    try:
        data = _call(opener, "POST",
                     "https://validesk.com.ng/api/search",
                     headers=headers, body=body)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked("nin_validesk", SCRIPTED_ONLY,
                            "validesk: session rejected — log in "
                            "again and hand over a fresh session")
        return _blocked("nin_validesk", SCRIPTED_ONLY,
                        "validesk: no answer (dashboard API shape "
                        "is a documented guess until the "
                        "live-browser capture)")
    record: dict[str, Any] = {}
    if isinstance(data.get("data"), dict):
        record = dict(data["data"])
    elif isinstance(data, dict):
        record = {k: v for k, v in data.items()
                  if k in ("nin", "firstname", "first_name", "surname",
                           "last_name", "name", "phone")}
    nin = str(record.get("nin") or "")
    name = str(record.get("name") or
               " ".join(p for p in (
                   str(record.get("firstname") or
                       record.get("first_name") or ""),
                   str(record.get("surname") or
                       record.get("last_name") or "")) if p))
    if not nin and not name:
        return {"rung": "nin_validesk", "status": "not_found",
                "detail": {}, "provenance": SCRIPTED_ONLY,
                "tried": "validesk: no NIN record for this number "
                         "(scripted-only shape — confirm live "
                         "before trusting it)"}
    detail = {"name": name, "nin": nin,
              "nin_masked": ("•••••••" + nin[-4:] if len(nin) > 4
                             else "•••••••")}
    return {"rung": "nin_validesk", "status": "found",
            "detail": detail, "provenance": SCRIPTED_ONLY,
            "tried": "validesk: " + (name or "NIN record found")
                     + (f" — NIN {detail['nin_masked']}" if nin else "")
                     + " (scripted-only shape — confirm live)"}


def marthington_nin(phone: str, *, session: str | None = None,
                    opener: Any = None) -> dict[str, Any]:
    """NIN verification via Marthington (application-gated).

    ds.marthington.com.ng: NIN verification ₦1,000/unit
    (~5x Validesk/YUSBAVERIFIER), wallet funded through
    Flutterwave; applications are reviewed before portal
    access, so there is no self-serve signup.  No public API
    surface is visible (SPA); the adapter shape is a
    documented guess, ``scripted-only``, pending the
    live-browser step (apply, get approved, capture the
    dashboard requests).
    """
    e164 = _e164(phone)
    digits = _digits(e164)
    if not digits.startswith("234"):
        return _skipped(
            "nin_marthington", SCRIPTED_ONLY,
            "marthington: skipped — Nigeria NIN only "
            "(this number is not Nigerian)")
    token = (session if session is not None
             else env_key("NM_MARTHINGTON_SESSION"))
    if not token:
        return _reseller_skipped(
            "nin_marthington", "marthington", "NIN ₦1,000/unit",
            "application-gated — apply for portal access first; "
            "no public API surface is visible",
            "NM_MARTHINGTON_SESSION")
    body = {"phone": e164}
    headers = {"Authorization": "Bearer " + token}
    try:
        data = _call(opener, "POST",
                     "https://ds.marthington.com.ng/api/nin-verify",
                     headers=headers, body=body)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return _blocked("nin_marthington", SCRIPTED_ONLY,
                            "marthington: session rejected — log in "
                            "again and hand over a fresh session")
        return _blocked("nin_marthington", SCRIPTED_ONLY,
                        "marthington: no answer (API shape is a "
                        "documented guess until the live-browser "
                        "capture)")
    record: dict[str, Any] = {}
    if isinstance(data.get("data"), dict):
        record = dict(data["data"])
    elif isinstance(data, dict):
        record = {k: v for k, v in data.items()
                  if k in ("nin", "firstname", "first_name", "surname",
                           "last_name", "name", "phone")}
    nin = str(record.get("nin") or "")
    name = str(record.get("name") or "")
    if not nin and not name:
        return {"rung": "nin_marthington", "status": "not_found",
                "detail": {}, "provenance": SCRIPTED_ONLY,
                "tried": "marthington: no NIN record for this "
                         "number (scripted-only shape — confirm "
                         "live before trusting it)"}
    detail = {"name": name, "nin": nin,
              "nin_masked": ("•••••••" + nin[-4:] if len(nin) > 4
                             else "•••••••")}
    return {"rung": "nin_marthington", "status": "found",
            "detail": detail, "provenance": SCRIPTED_ONLY,
            "tried": "marthington: " + (name or "NIN record found")
                     + (f" — NIN {detail['nin_masked']}" if nin else "")
                     + " (scripted-only shape — confirm live)"}


# ── (a) Pakistan SIM-owner ───────────────────────────────────────


def paksim_lookup(phone: str, *, opener: Any = None) -> dict[str, Any]:
    """Pakistan SIM-owner detail — honest about having no API.

    paksimdata.com.pk is bot-blocked: HTTP 403 to every text
    fetch (do NOT re-probe by text fetch — use the live
    browser).  paksimdetails.com.pk is a live SEO page whose
    lookup widget has no visible API/form endpoint and
    redirects the check to paksimdata.  The guide cluster
    (simsownerdetails.org.pk etc.) explicitly does NOT look
    numbers up.  The official routes are CNIC-only (PTA SIM
    Information System cnic.sims.pk, CAPTCHA-gated) or SMS
    (your CNIC to 668 for a SIM count; ``N <number>`` to
    76367 for the current network, Rs 2 + tax) — none of them
    turns a stranger's number into a name.  With an opener
    the rung probes the paksimdata homepage once (a 403 there
    is ``blocked``, proving the wall again); without one it
    ``skips`` naming the live-browser step.  It NEVER returns
    a faked owner record.
    """
    e164 = _e164(phone)
    digits = _digits(e164)
    if not digits.startswith("92"):
        return _skipped(
            "paksim", SCRIPTED_ONLY,
            "pakistan sim-owner: skipped — Pakistan numbers "
            "only (this number is not Pakistani)")
    official = ("official routes are CNIC-only: cnic.sims.pk "
                "(CAPTCHA-gated) or SMS your CNIC to 668; "
                "N <number> to 76367 gives the current network "
                "only")
    if opener is None:
        return _skipped(
            "paksim", SCRIPTED_ONLY,
            "pakistan sim-owner: skipped — paksimdata.com.pk is "
            "bot-blocked (HTTP 403 to text fetch) and "
            "paksimdetails.com.pk exposes no API endpoint; "
            "needs a live browser (open paksimdata, submit "
            "03035550100, record result vs paywall vs WhatsApp "
            "redirect vs fabricated data, capture the form's "
            "network request) — " + official)
    try:
        data = _call(opener, "GET", "https://paksimdata.com.pk/")
    except Exception as exc:  # noqa: BLE001 - the wall is a status
        code = _http_status(exc)
        if code == 403:
            return _blocked(
                "paksim", SCRIPTED_ONLY,
                "pakistan sim-owner: paksimdata.com.pk answered "
                "HTTP 403 (bot wall, as tested) — use the live "
                "browser; " + official)
        return _blocked("paksim", SCRIPTED_ONLY,
                        "pakistan sim-owner: no answer from "
                        "paksimdata.com.pk; " + official)
    if isinstance(data, dict) and data.get("found"):
        return {"rung": "paksim", "status": "found",
                "detail": dict(data), "provenance": SCRIPTED_ONLY,
                "tried": "pakistan sim-owner: paksimdata answered "
                         "(scripted-only — confirm live before "
                         "trusting it)"}
    return {"rung": "paksim", "status": "not_found", "detail": {},
            "provenance": SCRIPTED_ONLY,
            "tried": "pakistan sim-owner: paksimdata answered but "
                     "returned no owner record — " + official}
