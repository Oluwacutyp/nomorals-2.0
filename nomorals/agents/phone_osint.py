"""Phone-number OSINT orchestration (feat/phone-osint, 2026-12-16).

One dedicated entry point for looking a phone number up — the thing
the repo never had.  Phone lookup used to happen only as one leg
inside ``/lookup`` or as an adapter hit inside federated search; this
module is the spine a ``/phone`` command, an ``nm osint phone`` call
and a ``phone_lookup`` agent tool all share.

REUSED, never rebuilt (census 2026-12-16):

- ``osint_pivots.normalize_number`` — E.164, default country code 234;
- ``lookup_deepdig.carrier_offline`` / ``numverify_lookup`` /
  ``caller_id`` / ``breach_check`` — the offline carrier rung, the
  keyed Numverify rung, the keyed Truecaller rung, the breach rungs;
- ``osint_telegramdb.lookup_telegramdb_by_phone`` — the local leaked
  Telegram user database (stale ~Mar 2020, UNVERIFIED lead until a
  live contact import confirms it);
- ``tools.osint_people.phone_investigate`` — offline E.164 + country;
- userbot ``resolve_phone`` / ``import_phone_contact`` and the
  WhatsApp bridge ``check_number`` / ``contact_info`` — passed in as
  adapters by the caller, never a second session here.

NEW rungs (the genuinely missing ones):

- HLR lookup — Twilio Lookup v2 via ``connectors.twilio`` (the
  connector's ``lookup_number`` is the natural home; this module's
  ``hlr_lookup`` is the same call with env creds + an injectable
  opener), plus ``hlr_generic`` — the adapter shape any other HLR
  vendor (Telnyx, Neutrino, HLR-Lookups.com) plugs into;
- registration identity — Nigeria phone → NIN via LICENSED KYC APIs
  only (Veripine ``/api/nin-phone``, ₦200/call, consent-gated, off
  unless the subject-consent flag is set).  NEVER the ₦100
  black-market NIN-slip sites or the Pakistani SIM-owner sites:
  those are recycled leaked dumps / abused-insider access, and
  Devon does not build on them;
- carrier account-activation date — Telesign PhoneID Subscriber
  Status ``account_activation_date`` (research v2: a real, named,
  documented source — enterprise/full-service account, quote-priced,
  consent may be required, the field "may not come back in every
  response", Nigerian-carrier coverage UNCONFIRMED — Tier 4, needs
  the user's sales/coverage call.  The rung is present and labelled
  ``enterprise-gated``; it never fakes the field);
- a forward-only WhatsApp presence recorder
  (``WhatsAppPresenceRecorder``) — Devon's own linked-device session
  timestamps online/offline from the moment tracking starts, never
  retrospective, never hidden status, never messages.  The bridge
  does NOT run presence subscription today (see the recorder's
  docstring for the exact gap), so the recorder side is built and
  the bridge verb is documented, not pretended.

ALL-SOURCES ROUND (feat/phone-osint-all-sources, 2026-12-18) —
``agents.phone_osint_all_sources``: the free-tier validators
(Veriphone, IPQualityScore, NumLookupAPI, AbstractAPI,
Neutrino — all keyed free tiers), the 2Chat WhatsApp check,
the LeakCheck phone rung (free counts + Pro rows, reusing the
in-repo adapter), the truecallerjs caller-ID rung (Android-app
API; OTP login dead by Play Integrity 20001 — the working
path is an imported installationId), the keyless 6X carrier
lookup (undocumented endpoint, best-effort) and the direct
libphonenumber offline detail, the Nigeria NIN successor
resellers (YUSBAVERIFIER / Validesk / Marthington — consent-
gated, scripted-only shapes pending a live-browser capture),
and the Pakistan SIM-owner rung (honest: bot-blocked / no API).
The dead 2024 NIN-slip sites get NO adapters — they are
recorded with the test evidence in that module
(``DEAD_NIN_SLIP_SITES``) and in the dossier foot.  The four
census gaps are fixed here too: Twilio has a provision entry,
``/phone`` passes consent through, ``hlr_lookup`` uses the
one shared ``TwilioConnector`` call, and telesign/veripine/
idtra joined ``LOOKUP_KEY_SERVICE_IDS``.

DELIBERATELY NOT BUILT (named tests behind each):

- WhatsApp message/media counts for a stranger's number — disproven
  remotely: SpyHuman tested 12+ such sites in 2026 (progress bar,
  then a "human verification" survey; no messages ever appear) and
  Bitdefender, 22 Oct 2026, found apps promoted in 3,000+ TikTok
  ads did not provide the promised features.  The only real paths
  are own participation, a QR-authorised linked device, or
  on-device monitoring;
- a stranger's WhatsApp account-creation date — the field exists,
  owner-only, in WhatsApp's own "Request Account Info" report
  (~3-day wait, sample creation date 2017-03-14); no API or protocol
  route exposes someone else's;
- a free/open registration-date lookup — no such tool exists; the
  only legitimate route is the Telesign rung above;
- extra caller-ID sources — none with a real reachable API exists:
  Truecaller free is dead (proven in ``lookup_deepdig``), sync.me /
  whoscall have no reachable lookup API and need login/app, and the
  crowdsourced directories (GetContact, Eyecon) have no public API.
  The truecallerjs route (Android-app API with an imported
  installationId) IS now wired as ``phone_osint_all_sources.
  truecaller_js_search`` — OTP login from a server is dead by
  Play Integrity policy (status 20001, live-tested), so the rung
  only runs with an imported installationId.

Every rung returns ``{status, detail, tried, provenance}`` in the
``lookup_deepdig`` discipline (``found`` / ``not_found`` / ``down`` /
``skipped`` / ``blocked`` / ``error``) plus a ``tried`` line naming
the rung hit-or-miss.  Every fact names its source and carries a
provenance label: ``verified-live`` / ``prefix-derived`` /
``crowdsourced-hint`` / ``leak-dependent`` / ``unverified-lead`` /
``scripted-only`` / ``enterprise-gated`` / ``owner-only`` /
``not-possible``.  A miss is never a guess; a blocked API is never a
clean negative; a corpus phone is an UNVERIFIED lead until live
contact import confirms it.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..core.limits import register_cap

#: Most WhatsApp presence sessions shown per number in a summary
#: (0 = unlimited — the standing no-caps rule: a limit is a knob,
#: never a ceiling).
PRESENCE_SESSION_LIMIT = register_cap(
    "NM_AGENTS_PHONE_PRESENCE_LIMIT", 0, area="agents",
    what="most WhatsApp presence sessions shown per number (0 = unlimited)",
)

# ── provenance labels ────────────────────────────────────────────
VERIFIED_LIVE = "verified-live"      # a named API answered live
PREFIX_DERIVED = "prefix-derived"    # libphonenumber prefix tables
CROWDSOURCED_HINT = "crowdsourced-hint"  # Truecaller-style name tags
LEAK_DEPENDENT = "leak-dependent"    # breach rows — only if leaked
UNVERIFIED_LEAD = "unverified-lead"  # corpus phone, not live-confirmed
SCRIPTED_ONLY = "scripted-only"      # proven only against scripted HTTP
ENTERPRISE_GATED = "enterprise-gated"  # real, needs a sales account
OWNER_ONLY = "owner-only"            # only the account holder can see it
NOT_POSSIBLE = "not-possible"        # a named test disproves it remotely

_BROWSER_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
               "AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/120.0 Safari/537.36"}
_SNIPPET_LEN = 120


def env_key(*names: str) -> str:
    """First set env var among ``names`` — the alias resolver.

    The repo drifted into two spellings for the same leak-service
    keys (``NM_DEHASHED_API_KEY`` vs ``NM_DEHASHED_KEY`` and the
    same for LeakCheck / IntelX).  The ``_API_KEY`` spelling is
    canonical (it is what provisioning registers); the ``_KEY``
    spelling is kept as a backwards-compatible alias, never a
    third spelling.  Callers pass canonical first.
    """
    for name in names:
        value = os.environ.get(name, "") or ""
        if value.strip():
            return value.strip()
    return ""


def _clip(text: str, limit: int = _SNIPPET_LEN) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _fmt_ts(ts: Any) -> str:
    """One date, UTC, no invented precision: ``2026-12-16``."""
    try:
        value = float(ts or 0)
    except (TypeError, ValueError):
        return "no date"
    if not value:
        return "no date"
    return time.strftime("%Y-%m-%d", time.gmtime(value))


def _fmt_dt(ts: Any) -> str:
    """One datetime, UTC: ``2026-12-16 14:03``."""
    try:
        value = float(ts or 0)
    except (TypeError, ValueError):
        return "no date"
    if not value:
        return "no date"
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(value))


def _digits(phone: str) -> str:
    return re.sub(r"\D", "", str(phone or ""))


def _http_json(method: str, url: str, *, headers: dict | None = None,
               body: Any = None, timeout: float = 15.0) -> dict[str, Any]:
    """One production HTTP call returning parsed JSON.

    ``body`` is a dict (sent as JSON) or bytes.  HTTP errors raise
    ``urllib.error.HTTPError`` with the status on them — the rungs
    translate that into ``blocked``.  Tests inject an ``opener``
    with the same shape instead: ``opener(method, url, headers=…,
    body=…) -> dict``.
    """
    data: bytes | None = None
    hdrs = dict(_BROWSER_UA)
    if headers:
        hdrs.update(headers)
    if body is not None:
        if isinstance(body, dict):
            data = json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, (bytes, bytearray)):
            data = bytes(body)
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        parsed = json.loads(resp.read().decode("utf-8", "replace"))
    if not isinstance(parsed, dict):
        return {"value": parsed}
    return parsed


def _http_status(exc: Exception) -> int | None:
    if isinstance(exc, urllib.error.HTTPError):
        return int(exc.code)
    return None


# ── parse rung ───────────────────────────────────────────────────


def parse_number(raw: str) -> dict[str, Any]:
    """Normalise + offline carrier detail for one number.

    ``normalize_number`` (E.164, default country code 234) plus the
    offline carrier rung — prefix-derived, no network, no key.
    """
    from .lookup_deepdig import carrier_offline
    from .osint_pivots import normalize_number

    text = str(raw or "").strip()
    if not text:
        return {"rung": "parse", "status": "not_found", "detail": {},
                "e164": "", "provenance": PREFIX_DERIVED,
                "tried": "parse: no number given"}
    try:
        e164 = normalize_number(text)
    except Exception as exc:  # noqa: BLE001 - a bad number is a status
        return {"rung": "parse", "status": "error", "detail": {},
                "e164": "", "provenance": PREFIX_DERIVED,
                "tried": "parse: not a number (" +
                         _clip(str(exc), 60) + ")"}
    carrier = carrier_offline(e164)
    detail = dict(carrier.get("detail") or {})
    detail.setdefault("e164", e164)
    status = carrier.get("status") or "not_found"
    if status == "found":
        tried = "parse: " + e164 + " — " + _clip(
            ", ".join(f"{k}: {v}" for k, v in detail.items()
                      if k != "e164" and v), 100)
    else:
        tried = "parse: " + e164 + " (" + str(
            carrier.get("tried") or "no carrier data") + ")"
    return {"rung": "parse", "status": status, "detail": detail,
            "e164": e164, "provenance": PREFIX_DERIVED,
            "tried": tried}


# ── HLR rungs ────────────────────────────────────────────────────


def hlr_lookup(phone: str, *, provider: str = "twilio",
               opener: Any = None, account_sid: str | None = None,
               auth_token: str | None = None) -> dict[str, Any]:
    """Live HLR dip for a number — current carrier, line type,
    ported/live status (KEYED rung).

    Twilio Lookup v2, via the ONE shared call —
    ``connectors.twilio.lookup_number_with_creds`` (the same
    call ``TwilioConnector.lookup_number`` uses with vault
    creds; this rung passes env creds).  There used to be two
    parallel copies of this call; the rung no longer
    re-implements the HTTP.  ``opener`` keeps the injectable
    fetch for tests (it stubs the HTTP and the response is
    still parsed by ``connectors.twilio.parse_lookup_response``).
    No creds: skipped honestly.
    """
    if (provider or "").strip().lower() != "twilio":
        return {"rung": "hlr", "status": "skipped", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": f"hlr: provider {provider!r} is not wired — "
                         "use hlr_generic with its endpoint, or "
                         "twilio"}
    sid = (account_sid if account_sid is not None
           else env_key("TWILIO_ACCOUNT_SID"))
    token = (auth_token if auth_token is not None
             else env_key("TWILIO_AUTH_TOKEN"))
    if not (sid and token):
        return {"rung": "hlr", "status": "skipped", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "hlr: skipped — no Twilio creds "
                         "(TWILIO_ACCOUNT_SID + TWILIO_AUTH_TOKEN; "
                         "connect Twilio or hand them over with "
                         "/keys set twilio)"}
    e164 = str(phone or "").strip()
    if not e164.startswith("+"):
        e164 = "+" + _digits(e164)
    from ..connectors.twilio import parse_lookup_response

    if opener is not None:
        url = ("https://lookups.twilio.com/v2/PhoneNumbers/"
               + urllib.parse.quote(e164)
               + "?fields=line_type_intelligence,caller_name")
        creds = base64.b64encode(f"{sid}:{token}".encode()).decode()
        headers = {"Authorization": "Basic " + creds}
        try:
            data = opener("GET", url, headers=headers)
            if not isinstance(data, dict):
                data = json.loads(data)
        except Exception as exc:  # noqa: BLE001 - a dead API is a status
            code = _http_status(exc)
            if code in (401, 403):
                return {"rung": "hlr", "status": "blocked", "detail": {},
                        "provenance": VERIFIED_LIVE,
                        "tried": "hlr: Twilio rejected the credentials"}
            return {"rung": "hlr", "status": "blocked", "detail": {},
                    "provenance": VERIFIED_LIVE,
                    "tried": "hlr: no answer from Twilio Lookup"}
        detail = parse_lookup_response(data)
    else:
        from ..connectors.twilio import TwilioError
        from ..connectors.twilio import lookup_number_with_creds

        try:
            detail = lookup_number_with_creds(sid, token, e164)
        except TwilioError as exc:
            if exc.status_code in (401, 403):
                return {"rung": "hlr", "status": "blocked", "detail": {},
                        "provenance": VERIFIED_LIVE,
                        "tried": "hlr: Twilio rejected the credentials"}
            return {"rung": "hlr", "status": "blocked", "detail": {},
                    "provenance": VERIFIED_LIVE,
                    "tried": "hlr: no answer from Twilio Lookup"}
        except Exception:  # noqa: BLE001 - a dead API is a status
            return {"rung": "hlr", "status": "blocked", "detail": {},
                    "provenance": VERIFIED_LIVE,
                    "tried": "hlr: no answer from Twilio Lookup"}
    if not detail.get("valid"):
        return {"rung": "hlr", "status": "not_found", "detail": detail,
                "provenance": VERIFIED_LIVE,
                "tried": "hlr: Twilio Lookup says this number is "
                         "not valid"}
    text = ", ".join(v for v in (
        str(detail.get("carrier") or ""),
        str(detail.get("line_type") or ""),
        str(detail.get("caller_name") or ""),
        str(detail.get("country_code") or "")) if v) or "valid number"
    return {"rung": "hlr", "status": "found", "detail": detail,
            "provenance": VERIFIED_LIVE, "tried": "hlr: " + text}


def hlr_generic(phone: str, *, endpoint: str, api_key: str | None = None,
                api_key_header: str = "x-api-key",
                opener: Any = None) -> dict[str, Any]:
    """The generic HLR-provider adapter shape.

    ``endpoint`` is a URL template with ``{number}`` (E.164, URL
    encoded) and ``{key}`` placeholders — the shape Telnyx,
    Neutrino and HLR-Lookups.com all fit: a GET that returns
    validity / carrier / line type / ported / roaming.  No
    vendor is hardcoded here; the caller names the vendor in the
    endpoint.  The response is returned as ``detail["raw"]`` plus
    the common fields when they are present under their usual
    names — a vendor whose field names differ needs a thin
    mapping at the call site, not a guess here.
    """
    template = str(endpoint or "").strip()
    if not template or "{number}" not in template:
        return {"rung": "hlr-generic", "status": "error", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "hlr: no endpoint template given "
                         "(needs {number})"}
    e164 = str(phone or "").strip()
    if not e164.startswith("+"):
        e164 = "+" + _digits(e164)
    key = api_key if api_key is not None else ""
    url = template.replace("{number}", urllib.parse.quote(e164))
    url = url.replace("{key}", urllib.parse.quote(key))
    headers: dict[str, str] = {}
    if key and "{key}" not in template:
        headers[api_key_header] = key
    try:
        if opener is not None:
            data = opener("GET", url, headers=headers)
            if not isinstance(data, dict):
                data = json.loads(data)
        else:
            data = _http_json("GET", url, headers=headers)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return {"rung": "hlr-generic", "status": "blocked",
                    "detail": {}, "provenance": VERIFIED_LIVE,
                    "tried": "hlr: provider rejected the key"}
        return {"rung": "hlr-generic", "status": "blocked",
                "detail": {}, "provenance": VERIFIED_LIVE,
                "tried": "hlr: no answer from the HLR provider"}
    if not isinstance(data, dict):
        return {"rung": "hlr-generic", "status": "error", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "hlr: provider answered in an unknown shape"}
    detail: dict[str, Any] = {"raw": data}
    for src, dst in (("carrier", "carrier"),
                     ("carrier_name", "carrier"),
                     ("line_type", "line_type"),
                     ("type", "line_type"),
                     ("ported", "ported"),
                     ("roaming", "roaming"),
                     ("valid", "valid"),
                     ("country", "country")):
        if data.get(src) not in (None, "") and dst not in detail:
            detail[dst] = data.get(src)
    valid = data.get("valid")
    if valid is False:
        return {"rung": "hlr-generic", "status": "not_found",
                "detail": detail, "provenance": VERIFIED_LIVE,
                "tried": "hlr: provider says this number is not valid"}
    text = ", ".join(str(detail[k]) for k in
                     ("carrier", "line_type", "country")
                     if detail.get(k)) or "answered"
    return {"rung": "hlr-generic", "status": "found", "detail": detail,
            "provenance": VERIFIED_LIVE, "tried": "hlr: " + text}


# ── registration-identity rung (Nigeria phone → NIN) ─────────────


#: Country codes with a known licensed phone → national-ID source.
#: Nigeria only, today: Veripine / Mono / Idtra are licensed KYC
#: aggregators reselling NIMC access.  Every other country is
#: labelled honestly per country — no public registry maps phone →
#: national ID anywhere else the research could trace.
_KYC_COUNTRIES = {"234": "Nigeria"}


def registration_identity(phone: str, *, provider: str = "veripine",
                          consent: bool = False,
                          api_key: str | None = None,
                          opener: Any = None,
                          base_url: str = "https://veripine.com"
                          ) -> dict[str, Any]:
    """Registration identity for a number — Nigeria phone → NIN
    via a LICENSED KYC API (KEYED + CONSENT-GATED rung).

    Veripine ``POST {base}/api/nin-phone`` (``x-api-key`` header,
    ₦200/call, prepaid wallet): returns firstname, surname,
    gender, birth country, telephone, DOB and NIN for the number's
    registered owner.  The rung runs ONLY with the subject's
    consent (``consent=True`` — the NDPA consent requirement is
    surfaced in the UI, never silently assumed) and only for
    Nigerian numbers; any other country is labelled honestly,
    not guessed.  The NIN is masked in the rendered dossier
    (last 4 visible); the full value stays in ``detail`` for the
    operator's own record.

    NEVER the black-market route: the ₦100 NIN-slip sites
    (AnyVerify → XpressVerify → NimcVerify → Bexlo → Nuvra
    lineage, named illegal by NIMC, BusinessDay 2024-06-23) and
    the Pakistani SIM-owner sites are recycled leaked dumps /
    abused-insider access.  Real data, illegitimate source —
    Devon does not build on them.  Those 2024 sites are all
    DEAD now anyway (recorded with the test evidence in
    ``phone_osint_all_sources.DEAD_NIN_SLIP_SITES`` — no
    adapters exist for them).  Their live successors
    (YUSBAVERIFIER / Validesk / Marthington) are wired as
    separate consent-gated rungs in ``phone_osint_all_sources``
    with scripted-only shapes, never as silent replacements
    for this licensed rung.  Mono Lookup and Idtra are
    named in the research as licensed alternatives, but their
    phone-endpoint shapes were not traced to a doc line this
    round — they wire in through this same consent-gated shape
    once confirmed, they are not guessed here.
    """
    if not consent:
        return {"rung": "nin", "status": "skipped", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "nin: skipped — subject consent required "
                         "(NDPA); run with consent=true once the "
                         "number's owner has agreed"}
    digits = _digits(phone)
    country = ""
    for prefix in sorted(_KYC_COUNTRIES, key=len, reverse=True):
        if digits.startswith(prefix):
            country = _KYC_COUNTRIES[prefix]
            break
    if not country:
        return {"rung": "nin", "status": "skipped", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "nin: skipped — no licensed phone → "
                         "national-ID source is known for this "
                         "country (Nigeria only, today)"}
    if (provider or "").strip().lower() != "veripine":
        return {"rung": "nin", "status": "skipped", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": f"nin: provider {provider!r} is not wired — "
                         "Veripine is the confirmed licensed route; "
                         "Mono / Idtra wire in once their endpoint "
                         "shapes are confirmed in docs"}
    key = (api_key if api_key is not None
           else env_key("NM_VERIPINE_API_KEY"))
    if not key:
        return {"rung": "nin", "status": "skipped", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "nin: skipped — no key (NM_VERIPINE_API_KEY, "
                         "₦200/call; hand it over with "
                         "/keys set veripine)"}
    url = (str(base_url or "").rstrip("/") + "/api/nin-phone")
    headers = {"x-api-key": key}
    body = {"phone": "+" + digits}
    try:
        if opener is not None:
            data = opener("POST", url, headers=headers, body=body)
            if not isinstance(data, dict):
                data = json.loads(data)
        else:
            data = _http_json("POST", url, headers=headers, body=body)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return {"rung": "nin", "status": "blocked", "detail": {},
                    "provenance": VERIFIED_LIVE,
                    "tried": "nin: Veripine rejected the key"}
        return {"rung": "nin", "status": "blocked", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "nin: no answer from Veripine"}
    record: dict[str, Any] = {}
    if isinstance(data.get("data"), dict):
        record = dict(data["data"])
    elif isinstance(data, dict):
        record = {k: v for k, v in data.items()
                  if k in ("nin", "firstname", "first_name", "surname",
                           "last_name", "gender", "dob",
                           "date_of_birth", "birth_country",
                           "telephone", "phone")}
    nin = str(record.get("nin") or "")
    if not nin and not record:
        ok = data.get("status")
        if ok is False:
            return {"rung": "nin", "status": "not_found", "detail": {},
                    "provenance": VERIFIED_LIVE,
                    "tried": "nin: Veripine has no NIN record for "
                             "this number"}
        return {"rung": "nin", "status": "error", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "nin: Veripine answered in an unknown shape"}
    first = str(record.get("firstname") or record.get("first_name")
                or "")
    last = str(record.get("surname") or record.get("last_name") or "")
    name = " ".join(p for p in (first, last) if p)
    detail = {
        "name": name,
        "nin": nin,
        "nin_masked": ("•••••••" + nin[-4:] if len(nin) > 4
                       else "•••••••"),
        "gender": str(record.get("gender") or ""),
        "dob": str(record.get("dob") or record.get("date_of_birth")
                   or ""),
        "phone": str(record.get("telephone") or record.get("phone")
                     or ""),
    }
    text = name or "NIN record found"
    if nin:
        text += f" — NIN {detail['nin_masked']}"
    return {"rung": "nin", "status": "found", "detail": detail,
            "provenance": VERIFIED_LIVE, "tried": "nin: " + text}


# ── carrier account-activation date (Telesign, Tier 4) ───────────


def carrier_activation_date(phone: str, *, customer_id: str | None = None,
                            api_key: str | None = None,
                            opener: Any = None) -> dict[str, Any]:
    """Carrier account-activation date — Telesign PhoneID
    Subscriber Status (ENTERPRISE-GATED rung).

    ``GET rest-ww.telesign.com/v1/phoneid/{phone}`` with Basic auth
    (customer id + API key) returns ``subscriber_status.
    account_activation_date`` — "the date the account first became
    active", drawn from direct carrier subscriber data.  This is
    the ONE real, named, documented source the research found for
    anything resembling a registration date — and it is gated:
    full-service (sales) accounts only, quote-priced, explicit
    consent may be required, the field "may not come back in every
    response", and whether it is populated for Nigerian carriers
    is UNCONFIRMED — needs the user's sales/coverage call before
    anyone promises the field.  The rung is present and labelled
    ``enterprise-gated``; it never fakes the date.  Note it is a
    carrier *account* activation date, not a SIM-registration date.
    """
    cid = (customer_id if customer_id is not None
           else env_key("NM_TELESIGN_CUSTOMER_ID"))
    key = (api_key if api_key is not None
           else env_key("NM_TELESIGN_API_KEY"))
    if not (cid and key):
        return {"rung": "activation", "status": "skipped", "detail": {},
                "provenance": ENTERPRISE_GATED,
                "tried": "activation date: skipped — enterprise-gated "
                         "(Telesign PhoneID, full-service account; "
                         "NM_TELESIGN_CUSTOMER_ID + NM_TELESIGN_API_KEY; "
                         "Nigerian-carrier coverage unconfirmed — "
                         "needs the user's sales call)"}
    digits = _digits(phone)
    url = ("https://rest-ww.telesign.com/v1/phoneid/" + digits)
    creds = base64.b64encode(f"{cid}:{key}".encode()).decode()
    headers = {"Authorization": "Basic " + creds}
    try:
        if opener is not None:
            data = opener("GET", url, headers=headers)
            if not isinstance(data, dict):
                data = json.loads(data)
        else:
            data = _http_json("GET", url, headers=headers)
    except Exception as exc:  # noqa: BLE001 - a dead API is a status
        code = _http_status(exc)
        if code in (401, 403):
            return {"rung": "activation", "status": "blocked",
                    "detail": {}, "provenance": ENTERPRISE_GATED,
                    "tried": "activation date: Telesign rejected "
                             "the credentials"}
        return {"rung": "activation", "status": "blocked",
                "detail": {}, "provenance": ENTERPRISE_GATED,
                "tried": "activation date: no answer from Telesign"}
    status_block: dict[str, Any] = {}
    if isinstance(data.get("subscriber_status"), dict):
        status_block = dict(data["subscriber_status"])
    elif isinstance(data.get("phoneid"), dict) and isinstance(
            data["phoneid"].get("subscriber_status"), dict):
        status_block = dict(data["phoneid"]["subscriber_status"])
    date = str(status_block.get("account_activation_date") or "")
    if not date:
        date = str(data.get("account_activation_date") or "")
    if not date:
        return {"rung": "activation", "status": "not_found",
                "detail": {}, "provenance": ENTERPRISE_GATED,
                "tried": "activation date: Telesign answered but "
                         "returned no activation date for this "
                         "number (the field may not come back in "
                         "every response)"}
    detail = {
        "account_activation_date": date,
        "account_status": str(status_block.get("account_status") or ""),
        "account_type": str(status_block.get("account_type") or ""),
        "tenure_min": status_block.get("account_tenure_min"),
        "tenure_max": status_block.get("account_tenure_max"),
    }
    return {"rung": "activation", "status": "found", "detail": detail,
            "provenance": ENTERPRISE_GATED,
            "tried": "activation date: account active since " + date}


# ── Telegram / WhatsApp adapter rungs ────────────────────────────


def telegram_resolve_rung(phone: str, *, resolve_phone: Any = None,
                          import_phone_contact: Any = None
                          ) -> dict[str, Any]:
    """The Telegram account behind one number — the userbot's
    ``resolve_phone`` then ``import_phone_contact`` (same route
    order as ``_lookup_resolve_number``), then nothing else.

    A bot session cannot call either; no adapters → ``down``.
    A hit returns the live id + username/name — verified-live,
    the strongest Telegram signal there is.  ``resolve_phone``
    reads without adding a contact; ``import_phone_contact``
    deletes the contact right after (the Bellingcat shape), so
    the lookup never pollutes the owner's contact list.
    """
    digits = _digits(phone)
    if len(digits) < 10:
        return {"rung": "telegram", "status": "not_found", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "telegram: number too short to resolve"}
    if resolve_phone is None and import_phone_contact is None:
        return {"rung": "telegram", "status": "down", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "telegram: userbot down — resolvePhone / "
                         "importContacts need the userbot session"}
    for name, fn in (("resolve_phone", resolve_phone),
                     ("import_phone_contact", import_phone_contact)):
        if fn is None:
            continue
        try:
            found = fn(digits) or {}
        except Exception:  # noqa: BLE001 - no proof, no hit
            found = {}
        if isinstance(found, dict) and found.get("id"):
            return {"rung": "telegram", "status": "found",
                    "detail": {
                        "id": str(found.get("id") or ""),
                        "username": str(found.get("username") or ""),
                        "name": str(found.get("name") or ""),
                    },
                    "provenance": VERIFIED_LIVE,
                    "tried": f"telegram: {name} hit — id "
                             f"{found.get('id')}"}
    return {"rung": "telegram", "status": "not_found", "detail": {},
            "provenance": VERIFIED_LIVE,
            "tried": "telegram: no account behind this number "
                     "(resolvePhone + importContacts both missed)"}


def telegramdb_rung(phone: str, *, home: Any = None) -> dict[str, Any]:
    """The local Telegram user database by phone — the leaked
    corpus (frozen ~Mar 2020, ~9.7M usable rows of 187.7M).

    A hit is an UNVERIFIED lead, never a confirmed number: the
    corpus is stale and the row only becomes a fact when a live
    contact import returns the SAME id (``_lookup_verify_db_phone``
    in the lookup runtime).  Absence means nothing — the corpus
    is frozen, not live.  No copy stocked → skipped with the
    stocking command named.
    """
    from .osint_telegramdb import lookup_telegramdb_by_phone, telegramdb_path

    digits = _digits(phone)
    try:
        path = telegramdb_path(home)
    except Exception:  # noqa: BLE001 - no path, no copy
        path = None
    if path is None or not Path(path).is_file():
        return {"rung": "telegramdb", "status": "skipped", "detail": {},
                "provenance": UNVERIFIED_LEAD,
                "tried": "telegramdb: skipped — the local copy is "
                         "not stocked (run /lookup provision "
                         "telegramdb, operator-only)"}
    try:
        hit = lookup_telegramdb_by_phone(digits, home=home)
    except Exception:  # noqa: BLE001 - a bad copy is a status
        return {"rung": "telegramdb", "status": "error", "detail": {},
                "provenance": UNVERIFIED_LEAD,
                "tried": "telegramdb: the local copy could not be read"}
    if not hit:
        return {"rung": "telegramdb", "status": "not_found",
                "detail": {}, "provenance": UNVERIFIED_LEAD,
                "tried": "telegramdb: no row for this number "
                         "(corpus frozen ~Mar 2020 — absence means "
                         "nothing)"}
    account_id, username = hit
    return {"rung": "telegramdb", "status": "found",
            "detail": {"account_id": str(account_id or ""),
                       "username": str(username or "")},
            "provenance": UNVERIFIED_LEAD,
            "tried": f"telegramdb: row for id {account_id} "
                     f"(@{username or '?'}) — UNVERIFIED lead, "
                     "confirm live by contact import before "
                     "trusting it"}


def whatsapp_rung(phone: str, *, adapter: Any = None) -> dict[str, Any]:
    """WhatsApp registration + profile for a number — the bridge's
    ``check_number`` + ``contact_info`` (the AUTHORITATIVE check).

    ``wa.me`` alone cannot confirm registration (proven
    2026-12-10: the send page 200s for real and nonsense numbers
    alike), so there is no wa.me fallback here — bridge down
    means the rung is down, not a pivot guess.  Last seen is NOT
    fetchable and is never rendered (see the not-possible notes).
    """
    if adapter is None:
        return {"rung": "whatsapp", "status": "down", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "whatsapp: bridge down — check_number / "
                         "contact_info need the WhatsApp bridge"}
    try:
        checked = adapter.check_number(str(phone)) or {}
    except Exception:  # noqa: BLE001 - no bridge, no detail
        return {"rung": "whatsapp", "status": "down", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "whatsapp: bridge did not answer"}
    if not isinstance(checked, dict) or not checked.get("ok"):
        return {"rung": "whatsapp", "status": "down", "detail": {},
                "provenance": VERIFIED_LIVE,
                "tried": "whatsapp: bridge did not answer"}
    if not checked.get("exists"):
        return {"rung": "whatsapp", "status": "not_found", "detail": {
                    "registered": False},
                "provenance": VERIFIED_LIVE,
                "tried": "whatsapp: not registered on WhatsApp"}
    detail: dict[str, Any] = {"registered": True}
    try:
        info = adapter.contact_info(str(phone)) or {}
    except Exception:  # noqa: BLE001 - registered is enough
        info = {}
    if isinstance(info, dict) and info.get("ok"):
        for key in ("about", "photo_url", "verified_name", "lid",
                    "business", "name"):
            if info.get(key):
                detail[key] = info[key]
    text = "whatsapp: registered"
    if detail.get("verified_name"):
        text += f" — {detail['verified_name']}"
    if detail.get("about"):
        text += f" — “{_clip(str(detail['about']), 60)}”"
    return {"rung": "whatsapp", "status": "found", "detail": detail,
            "provenance": VERIFIED_LIVE, "tried": text}


# ── WhatsApp presence recorder (forward-only) ────────────────────


def _default_home() -> Path:
    env = os.environ.get("NM_HOME", "")
    if env.strip():
        return Path(env).expanduser()
    return Path.home() / ".nomorals"


def presence_db_path(home: Any = None) -> Path:
    """Where the presence record lives in Devon's data estate."""
    base = Path(home).expanduser() if home else _default_home()
    return base / "osint" / "wa_presence.sqlite"


class WhatsAppPresenceRecorder:
    """Forward-only WhatsApp presence record for Devon's own account.

    The WP Tracker mechanism, built in: Devon's WhatsApp account
    as a linked device subscribes to a contact's presence, and
    WhatsApp pushes online/offline updates the account is
    allowed to see — the recorder timestamps and stores them.
    History exists ONLY from the moment tracking started; it can
    never show anything before that, never shows a hidden status
    ("Nobody" hides it from everyone), and never touches
    messages.  Sessions are online → offline pairs; an open
    session counts up to now.

    THE BRIDGE GAP (precise): neither bridge runs presence
    subscription today.  ``bridge/whatsapp-bridge.mjs`` says so
    in its own comment — "Last seen is NOT here: Baileys
    publishes no last-seen fetch — it only arrives through
    presence subscription, which this bridge does not run" — and
    the Go bridge has no presence-subscription verb either;
    ``whatsapp.py`` only ever SENDS presence (``set_presence`` /
    typing), never subscribes.  What the bridge needs is a new
    ``subscribe_presence`` verb (Baileys ``subscribePresence`` +
    ``presence.update`` events, or the whatsmeow equivalent)
    plus an event channel that pushes ``{jid, state, ts}``
    up to Python.  Until that lands, feed events in through
    :meth:`ingest_bridge_event` — that IS the shape the bridge
    will push — and the recorder, the summary and the commands
    are all real.  Nothing here pretends a live feed exists
    before the bridge grows one.
    """

    def __init__(self, *, home: Any = None, db_path: Any = None):
        self.db_path = (Path(db_path) if db_path
                        else presence_db_path(home))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path))
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _init(self) -> None:
        con = self._connect()
        try:
            con.execute(
                "CREATE TABLE IF NOT EXISTS tracked ("
                " jid TEXT PRIMARY KEY, since REAL NOT NULL, "
                " label TEXT NOT NULL DEFAULT '')")
            con.execute(
                "CREATE TABLE IF NOT EXISTS events ("
                " id INTEGER PRIMARY KEY AUTOINCREMENT, "
                " jid TEXT NOT NULL, state TEXT NOT NULL, "
                " ts REAL NOT NULL)")
            con.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_jid_ts "
                "ON events (jid, ts)")
            con.commit()
        finally:
            con.close()

    @staticmethod
    def _jid(phone: str) -> str:
        digits = _digits(phone)
        return digits + "@s.whatsapp.net" if digits else ""

    def start_tracking(self, phone: str, *, label: str = "") -> dict:
        """Begin recording presence for one number, from now."""
        jid = self._jid(phone)
        if not jid:
            return {"ok": False, "error": "no digits in that number"}
        now = time.time()
        con = self._connect()
        try:
            row = con.execute(
                "SELECT since FROM tracked WHERE jid = ?",
                (jid,)).fetchone()
            if row:
                return {"ok": True, "jid": jid, "since": row[0],
                        "already": True}
            con.execute(
                "INSERT INTO tracked (jid, since, label) "
                "VALUES (?, ?, ?)", (jid, now, label or ""))
            con.commit()
        finally:
            con.close()
        return {"ok": True, "jid": jid, "since": now, "already": False}

    def stop_tracking(self, phone: str) -> dict:
        """Stop recording (the record so far is kept)."""
        jid = self._jid(phone)
        if not jid:
            return {"ok": False, "error": "no digits in that number"}
        con = self._connect()
        try:
            cur = con.execute(
                "DELETE FROM tracked WHERE jid = ?", (jid,))
            con.commit()
            removed = cur.rowcount > 0
        finally:
            con.close()
        return {"ok": True, "jid": jid, "stopped": removed}

    def is_tracking(self, phone: str) -> bool:
        jid = self._jid(phone)
        if not jid:
            return False
        con = self._connect()
        try:
            row = con.execute(
                "SELECT 1 FROM tracked WHERE jid = ?",
                (jid,)).fetchone()
            return row is not None
        finally:
            con.close()

    def record_event(self, phone: str, state: str,
                     ts: float | None = None) -> bool:
        """One presence event: ``online`` / ``offline`` at ``ts``.

        Only recorded while the number is tracked — an event for
        an untracked number is ignored, never silently tracked.
        Returns False when nothing was recorded.
        """
        state = str(state or "").strip().lower()
        if state not in ("online", "offline"):
            return False
        jid = self._jid(phone)
        if not jid or not self.is_tracking(phone):
            return False
        when = float(ts) if ts else time.time()
        con = self._connect()
        try:
            con.execute(
                "INSERT INTO events (jid, state, ts) VALUES (?, ?, ?)",
                (jid, state, when))
            con.commit()
        finally:
            con.close()
        return True

    def ingest_bridge_event(self, event: dict[str, Any]) -> bool:
        """The bridge's future presence push, in its shape.

        ``{"jid": "<digits>@s.whatsapp.net", "state": "online" |
        "offline", "ts": <epoch>}`` — exactly what a
        ``subscribe_presence`` bridge verb would emit.  The
        recorder is the sink today; the bridge verb is the gap.
        """
        if not isinstance(event, dict):
            return False
        jid = str(event.get("jid") or "")
        phone = jid.split("@")[0] if "@" in jid else jid
        state = str(event.get("state") or "")
        ts = event.get("ts")
        try:
            when = float(ts) if ts is not None else None
        except (TypeError, ValueError):
            when = None
        return self.record_event(phone, state, when)

    def tracked_numbers(self) -> list[dict[str, Any]]:
        """Every number currently tracked, with its start date."""
        con = self._connect()
        try:
            rows = con.execute(
                "SELECT jid, since, label FROM tracked "
                "ORDER BY since").fetchall()
        finally:
            con.close()
        return [{"jid": jid, "phone": "+" + jid.split("@")[0],
                 "since": since, "label": label}
                for jid, since, label in rows]

    def summary(self, phone: str, *,
                limit: int | None = None) -> dict[str, Any]:
        """The presence record for one number, forward-only.

        ``status`` is ``found`` when at least one session exists,
        ``not_found`` when tracked but silent so far, ``skipped``
        when never tracked.  ``tracked_since`` is always named —
        the record starts there and there is no history before it.
        """
        jid = self._jid(phone)
        if not jid:
            return {"rung": "wa_presence", "status": "not_found",
                    "detail": {}, "provenance": VERIFIED_LIVE,
                    "tried": "whatsapp presence: no number given"}
        con = self._connect()
        try:
            row = con.execute(
                "SELECT since FROM tracked WHERE jid = ?",
                (jid,)).fetchone()
            if not row:
                return {"rung": "wa_presence", "status": "skipped",
                        "detail": {}, "provenance": VERIFIED_LIVE,
                        "tried": "whatsapp presence: not tracking "
                                 "this number — start with "
                                 f"/phone track +{jid.split('@')[0]}"}
            since = float(row[0])
            events = con.execute(
                "SELECT state, ts FROM events WHERE jid = ? "
                "ORDER BY ts", (jid,)).fetchall()
        finally:
            con.close()
        sessions: list[dict[str, Any]] = []
        total_online = 0.0
        open_since: float | None = None
        for state, ts in events:
            ts = float(ts)
            if state == "online" and open_since is None:
                open_since = ts
            elif state == "offline" and open_since is not None:
                sessions.append({"online_at": open_since,
                                 "offline_at": ts,
                                 "seconds": max(0.0, ts - open_since)})
                total_online += max(0.0, ts - open_since)
                open_since = None
        if open_since is not None:
            now = time.time()
            sessions.append({"online_at": open_since,
                             "offline_at": None,
                             "seconds": max(0.0, now - open_since),
                             "open": True})
            total_online += max(0.0, now - open_since)
        shown = sessions
        cap = PRESENCE_SESSION_LIMIT if limit is None else limit
        if cap:
            shown = sessions[-int(cap):]
        detail = {
            "tracked_since": since,
            "tracked_since_date": _fmt_dt(since),
            "sessions": shown,
            "session_count": len(sessions),
            "total_online_seconds": round(total_online, 1),
            "event_count": len(events),
            "forward_only": True,
        }
        if not sessions:
            return {"rung": "wa_presence", "status": "not_found",
                    "detail": detail, "provenance": VERIFIED_LIVE,
                    "tried": "whatsapp presence: tracking since "
                             f"{_fmt_dt(since)}, no online sessions "
                             "seen yet (forward-only — nothing "
                             "before tracking started)"}
        return {"rung": "wa_presence", "status": "found",
                "detail": detail, "provenance": VERIFIED_LIVE,
                "tried": f"whatsapp presence: {len(sessions)} session"
                         f"{'s' if len(sessions) != 1 else ''} since "
                         f"{_fmt_dt(since)} "
                         f"({round(total_online / 60, 1)} min online)"}


# ── the honest block: what no source can do ──────────────────────


def not_possible_notes() -> list[str]:
    """Capabilities no source can deliver, with the named test
    behind each — rendered at the foot of every dossier so the
    absence is a stated fact, never a silent gap."""
    notes = [
        "WhatsApp message / media counts for a stranger's number — "
        "not possible remotely: SpyHuman tested 12+ such sites in "
        "2026 (progress bar, then a 'human verification' survey; "
        "no messages ever appear) and Bitdefender, 22 Oct 2026, "
        "found apps promoted in 3,000+ TikTok ads did not provide "
        "the promised features. Real only via own participation, "
        "a QR-authorised linked device, or on-device monitoring.",
        "How long a stranger has been on WhatsApp — owner-only: "
        "the date exists only in WhatsApp's own 'Request Account "
        "Info' report (Settings → Account, ~3-day wait; sample "
        "creation date 2017-03-14). No API or protocol route "
        "exposes someone else's.",
        "SIM registration date from a free/open tool — does not "
        "exist; the only legitimate route is the Telesign "
        "activation-date rung above (enterprise-gated, Nigerian-"
        "carrier coverage unconfirmed).",
        "₦100 NIN-slip sites and Pakistani SIM-owner sites — never "
        "used: recycled leaked subscriber dumps / abused-insider "
        "access (PTA/NCCIA, 15 Jul 2026: BVS devices seized; NIMC "
        "named the NIN sites illegal, BusinessDay 2024-06-23).",
        "Truecaller caller-ID without an imported installationId — "
        "OTP login from a server is dead by server policy "
        "(Truecaller status 20001, Play Integrity attestation "
        "required, live-tested Dec 2026); the working path is an "
        "installationId imported from a logged-in Truecaller "
        "Android app (see the caller-name rung).",
    ]
    try:
        from .phone_osint_all_sources import dead_sites_note

        notes.append(dead_sites_note())
    except Exception:  # noqa: BLE001 - the foot never breaks the dossier
        pass
    return notes


# ── orchestration: the unified dossier ───────────────────────────


def phone_dossier(phone: str, *, consent: bool = False,
                  telegram_resolve: Any = None,
                  telegram_import: Any = None,
                  whatsapp_adapter: Any = None,
                  telegramdb: bool = True,
                  recorder: WhatsAppPresenceRecorder | None = None,
                  openers: dict[str, Any] | None = None,
                  breach_check_fn: Any = None,
                  numverify_fn: Any = None,
                  callerid_fn: Any = None,
                  carrier_fn: Any = None,
                  hlr_fn: Any = None,
                  telesign_fn: Any = None,
                  veripine_fn: Any = None,
                  offline_fn: Any = None,
                  carrier6x_fn: Any = None,
                  veriphone_fn: Any = None,
                  ipqs_fn: Any = None,
                  numlookup_fn: Any = None,
                  abstract_fn: Any = None,
                  neutrino_fn: Any = None,
                  callerid_js_fn: Any = None,
                  twochat_fn: Any = None,
                  leakcheck_fn: Any = None,
                  yusba_fn: Any = None,
                  validesk_fn: Any = None,
                  marthington_fn: Any = None,
                  paksim_fn: Any = None,
                  include_breach: bool = True,
                  include_presence: bool = True,
                  ) -> dict[str, Any]:
    """The unified phone dossier: every rung the repo can run,
    one report, the ``lookup_deepdig`` status discipline.

    Rungs run in order: parse → carrier (offline) → offline
    detail (libphonenumber: validity, type, timezone) → carrier
    (6X, live keyless) → numverify → veriphone → IPQualityScore
    → NumLookupAPI → AbstractAPI → Neutrino → caller id →
    caller id (truecallerjs) → HLR → Telegram resolve →
    TelegramDB → WhatsApp bridge → 2Chat WhatsApp check →
    breach → LeakCheck (phone) → NIN (consent-gated) → NIN
    successors YUSBAVERIFIER / Validesk / Marthington
    (consent-gated, scripted-only shapes) → Pakistan SIM-owner
    → Telesign activation date (enterprise-gated) → WhatsApp
    presence record.  The ``*_fn`` parameters are the
    injectable rungs (tests stub them; production uses the real
    ones).  ``openers`` maps rung names (``hlr``, ``telesign``,
    ``veripine``, ``carrier6x``, ``veriphone``, ``ipqs``,
    ``numlookup``, ``abstract``, ``neutrino``, ``truecaller_js``,
    ``twochat``, ``yusba``, ``validesk``, ``marthington``,
    ``paksim``) to injectable HTTP fetchers.  Nothing here
    raises: a dead rung is a status.
    """
    from .lookup_deepdig import breach_check as _breach_check
    from .lookup_deepdig import caller_id as _caller_id
    from .lookup_deepdig import carrier_offline as _carrier_offline
    from .lookup_deepdig import numverify_lookup as _numverify
    from .phone_osint_all_sources import abstract_lookup as _abstract
    from .phone_osint_all_sources import carrier_6x as _carrier_6x
    from .phone_osint_all_sources import ipqualityscore_lookup as _ipqs
    from .phone_osint_all_sources import leakcheck_phone as _leakcheck
    from .phone_osint_all_sources import libphonenumber_detail as _offline
    from .phone_osint_all_sources import marthington_nin as _marthington
    from .phone_osint_all_sources import neutrino_lookup as _neutrino
    from .phone_osint_all_sources import numlookup_lookup as _numlookup
    from .phone_osint_all_sources import paksim_lookup as _paksim
    from .phone_osint_all_sources import truecaller_js_search as _caller_js
    from .phone_osint_all_sources import twochat_check as _twochat
    from .phone_osint_all_sources import validesk_nin as _validesk
    from .phone_osint_all_sources import veriphone_lookup as _veriphone
    from .phone_osint_all_sources import yusbaverifier_nin as _yusba

    openers = openers or {}
    rungs: dict[str, dict[str, Any]] = {}
    tried: list[str] = []

    def _consent_skipped(rung: str, name: str) -> dict[str, Any]:
        return {"rung": rung, "status": "skipped", "detail": {},
                "provenance": "scripted-only",
                "tried": f"{name}: skipped — subject consent "
                         "required (NDPA); run with consent=true "
                         "once the number's owner has agreed"}

    def _run(name: str, rung: dict[str, Any]) -> dict[str, Any]:
        rungs[name] = rung
        line = str(rung.get("tried") or "")
        if line:
            tried.append(line)
        return rung

    parsed = parse_number(phone)
    _run("parse", parsed)
    e164 = str(parsed.get("e164") or "")
    if not e164:
        return {"phone": str(phone or ""), "e164": "", "rungs": rungs,
                "tried": tried, "status": "not_found",
                "provenance": {k: v.get("provenance", "")
                               for k, v in rungs.items()}}
    carrier = (carrier_fn(e164) if carrier_fn is not None
               else _carrier_offline(e164))
    _run("carrier", dict(carrier, rung="carrier",
                         provenance=PREFIX_DERIVED))
    offline = (offline_fn(e164) if offline_fn is not None
               else _offline(e164))
    _run("offline", dict(offline, rung="offline",
                         provenance=PREFIX_DERIVED))
    carrier6x = (carrier6x_fn(e164) if carrier6x_fn is not None
                 else _carrier_6x(e164, opener=openers.get("carrier6x")))
    _run("carrier6x", dict(carrier6x, rung="carrier6x"))
    numverify = (numverify_fn(e164) if numverify_fn is not None
                 else _numverify(e164))
    _run("numverify", dict(numverify, rung="numverify",
                           provenance=VERIFIED_LIVE))
    veriphone = (veriphone_fn(e164) if veriphone_fn is not None
                 else _veriphone(e164, opener=openers.get("veriphone")))
    _run("veriphone", dict(veriphone, rung="veriphone"))
    ipqs = (ipqs_fn(e164) if ipqs_fn is not None
            else _ipqs(e164, opener=openers.get("ipqs")))
    _run("ipqs", dict(ipqs, rung="ipqs"))
    numlookup = (numlookup_fn(e164) if numlookup_fn is not None
                 else _numlookup(e164, opener=openers.get("numlookup")))
    _run("numlookup", dict(numlookup, rung="numlookup"))
    abstract = (abstract_fn(e164) if abstract_fn is not None
                else _abstract(e164, opener=openers.get("abstract")))
    _run("abstract", dict(abstract, rung="abstract"))
    neutrino = (neutrino_fn(e164) if neutrino_fn is not None
                else _neutrino(e164, opener=openers.get("neutrino")))
    _run("neutrino", dict(neutrino, rung="neutrino"))
    callerid = (callerid_fn(e164) if callerid_fn is not None
                else _caller_id(e164))
    _run("callerid", dict(callerid, rung="callerid",
                          provenance=CROWDSOURCED_HINT))
    callerid_js = (callerid_js_fn(e164) if callerid_js_fn is not None
                   else _caller_js(e164,
                                   opener=openers.get("truecaller_js")))
    _run("callerid_js", dict(callerid_js, rung="callerid_js"))
    hlr = (hlr_fn(e164) if hlr_fn is not None
           else hlr_lookup(e164, opener=openers.get("hlr")))
    _run("hlr", dict(hlr, rung="hlr"))
    tg = telegram_resolve_rung(
        e164, resolve_phone=telegram_resolve,
        import_phone_contact=telegram_import)
    _run("telegram", tg)
    if telegramdb:
        _run("telegramdb", telegramdb_rung(e164))
    else:
        _run("telegramdb", {"rung": "telegramdb", "status": "skipped",
                            "detail": {},
                            "provenance": UNVERIFIED_LEAD,
                            "tried": "telegramdb: skipped by caller"})
    wa = whatsapp_rung(e164, adapter=whatsapp_adapter)
    _run("whatsapp", wa)
    twochat = (twochat_fn(e164) if twochat_fn is not None
               else _twochat(e164, opener=openers.get("twochat")))
    _run("twochat", dict(twochat, rung="twochat"))
    if include_breach:
        try:
            breach = (breach_check_fn(e164)
                      if breach_check_fn is not None
                      else _breach_check(phone=e164))
        except Exception as exc:  # noqa: BLE001 - a rung is a status
            breach = {"status": "error", "rungs": [],
                      "tried": "breach: failed (" +
                               _clip(str(exc), 60) + ")"}
        _run("breach", dict(breach, rung="breach",
                            provenance=LEAK_DEPENDENT))
    leakcheck = (leakcheck_fn(e164) if leakcheck_fn is not None
                 else _leakcheck(e164))
    _run("leakcheck", dict(leakcheck, rung="leakcheck"))
    nin = (veripine_fn(e164) if veripine_fn is not None
           else registration_identity(
               e164, consent=consent,
               opener=openers.get("veripine")))
    _run("nin", dict(nin, rung="nin"))
    if consent:
        yusba = (yusba_fn(e164) if yusba_fn is not None
                 else _yusba(e164, opener=openers.get("yusba")))
        _run("nin_yusba", dict(yusba, rung="nin_yusba"))
        validesk = (validesk_fn(e164) if validesk_fn is not None
                    else _validesk(e164,
                                   opener=openers.get("validesk")))
        _run("nin_validesk", dict(validesk, rung="nin_validesk"))
        marthington = (marthington_fn(e164)
                       if marthington_fn is not None
                       else _marthington(
                           e164, opener=openers.get("marthington")))
        _run("nin_marthington",
             dict(marthington, rung="nin_marthington"))
    else:
        _run("nin_yusba",
             _consent_skipped("nin_yusba", "yusbaverifier"))
        _run("nin_validesk",
             _consent_skipped("nin_validesk", "validesk"))
        _run("nin_marthington",
             _consent_skipped("nin_marthington", "marthington"))
    paksim = (paksim_fn(e164) if paksim_fn is not None
              else _paksim(e164, opener=openers.get("paksim")))
    _run("paksim", dict(paksim, rung="paksim"))
    activation = (telesign_fn(e164) if telesign_fn is not None
                  else carrier_activation_date(
                      e164, opener=openers.get("telesign")))
    _run("activation", dict(activation, rung="activation"))
    if include_presence:
        if recorder is not None:
            _run("wa_presence", recorder.summary(e164))
        else:
            _run("wa_presence", {
                "rung": "wa_presence", "status": "skipped",
                "detail": {}, "provenance": VERIFIED_LIVE,
                "tried": "whatsapp presence: no recorder attached "
                         "(start tracking with /phone track "
                         f"{e164})"})
    found = [r for r in rungs.values()
             if r.get("status") == "found"]
    answered = [r for r in rungs.values()
                if r.get("status") in ("found", "not_found")]
    if found:
        status = "found"
    elif answered:
        status = "not_found"
    elif all(r.get("status") == "skipped" for r in rungs.values()):
        status = "skipped"
    else:
        status = "blocked"
    return {"phone": str(phone or ""), "e164": e164, "rungs": rungs,
            "tried": tried, "status": status,
            "provenance": {k: v.get("provenance", "")
                           for k, v in rungs.items()}}


def render_phone_dossier(dossier: dict[str, Any]) -> str:
    """One phone dossier as text — the designed system-message
    treatment (``lookup_deepdig.render_deepdig`` lane): section
    labels in monospace, key counts in double-struck digits.
    Facts never change — rung text stays byte-identical; only
    the label prefixes wear the style.  Every line names its
    source; the foot names what no source can do, with the
    tests behind it."""
    from ..social.chat.design import number as _d_number
    from ..social.chat.design import section as _d_section

    rungs = dossier.get("rungs") or {}
    e164 = str(dossier.get("e164") or dossier.get("phone") or "")
    lines: list[str] = [f"Phone dossier — {e164 or 'no number'}"]

    def _line(name: str, rung: dict[str, Any],
              found_fmt: Any = None) -> None:
        if not rung:
            return
        status = str(rung.get("status") or "")
        prov = str(rung.get("provenance") or "")
        label = f"{_d_section(name)} [{prov}]" if prov else _d_section(name)
        if status == "found" and found_fmt is not None:
            lines.append(f"{label} — {found_fmt(rung)}")
        else:
            lines.append(f"{label} — {rung.get('tried') or status}")

    def _detail(rung: dict[str, Any], keys: list[str]) -> str:
        detail = rung.get("detail") or {}
        return ", ".join(str(detail.get(k) or "")
                         for k in keys if detail.get(k))

    _line("Number", rungs.get("parse") or {},
          lambda r: _detail(r, ["e164", "carrier", "region", "type"])
          or str(r.get("tried") or ""))
    _line("Carrier (offline)", rungs.get("carrier") or {},
          lambda r: _detail(r, ["carrier", "region", "type"]))
    _line("Offline detail", rungs.get("offline") or {},
          lambda r: _detail(r, ["type", "region", "carrier"])
          + (f" — {', '.join(r.get('detail', {}).get('timezone') or [])}"
             if (r.get("detail") or {}).get("timezone") else ""))
    _line("Carrier (6X, live)", rungs.get("carrier6x") or {},
          lambda r: _detail(r, ["network", "country", "mcc"]))
    _line("Number intel", rungs.get("numverify") or {},
          lambda r: _detail(r, ["carrier", "line_type", "country",
                                "location"]))
    for _name, _key in (("Number intel (Veriphone)", "veriphone"),
                        ("Number intel (IPQualityScore)", "ipqs"),
                        ("Number intel (NumLookupAPI)", "numlookup"),
                        ("Number intel (AbstractAPI)", "abstract"),
                        ("Number intel (Neutrino)", "neutrino")):
        _line(_name, rungs.get(_key) or {},
              lambda r: _detail(r, ["carrier", "line_type", "country",
                                    "location"]))
    _line("HLR — live network", rungs.get("hlr") or {},
          lambda r: _detail(r, ["carrier", "line_type", "caller_name",
                                "country_code"]))
    callerid = rungs.get("callerid") or {}
    if callerid.get("status") == "found":
        name = str((callerid.get("detail") or {}).get("name") or "")
        lines.append(f"{_d_section('Caller name')} "
                     f"[{CROWDSOURCED_HINT}] — {name} "
                     "(crowdsourced name tag — a hint, often "
                     "wrong/stale, never a fact)")
    elif callerid:
        _line("Caller name", callerid)
    callerid_js = rungs.get("callerid_js") or {}
    if callerid_js.get("status") == "found":
        name = str((callerid_js.get("detail") or {}).get("name") or "")
        lines.append(f"{_d_section('Caller name (Truecaller app)')} "
                     f"[{CROWDSOURCED_HINT}] — {name} "
                     "(crowdsourced name tag — a hint, often "
                     "wrong/stale, never a fact)")
    elif callerid_js:
        _line("Caller name (Truecaller app)", callerid_js)
    telegram = rungs.get("telegram") or {}
    if telegram.get("status") == "found":
        detail = telegram.get("detail") or {}
        lines.append(f"{_d_section('Telegram')} [{VERIFIED_LIVE}] — "
                     f"id {detail.get('id')}"
                     + (f" (@{detail.get('username')})"
                        if detail.get("username") else "")
                     + (f" — {detail.get('name')}"
                        if detail.get("name") else ""))
    elif telegram:
        _line("Telegram", telegram)
    tdb = rungs.get("telegramdb") or {}
    if tdb.get("status") == "found":
        detail = tdb.get("detail") or {}
        lines.append(f"{_d_section('Telegram database')} "
                     f"[{UNVERIFIED_LEAD}] — id "
                     f"{detail.get('account_id')}"
                     + (f" (@{detail.get('username')})"
                        if detail.get("username") else "")
                     + " — UNVERIFIED lead (corpus frozen ~Mar "
                       "2020; confirm live by contact import)")
    elif tdb:
        _line("Telegram database", tdb)
    whatsapp = rungs.get("whatsapp") or {}
    if whatsapp.get("status") == "found":
        detail = whatsapp.get("detail") or {}
        text = "registered on WhatsApp"
        if detail.get("verified_name"):
            text += f" — {detail['verified_name']}"
        if detail.get("about"):
            text += f" — “{_clip(str(detail['about']), 80)}”"
        if detail.get("business"):
            text += " — business profile"
        lines.append(f"{_d_section('WhatsApp')} [{VERIFIED_LIVE}] — "
                     + text)
    elif whatsapp:
        _line("WhatsApp", whatsapp)
    _line("WhatsApp (2Chat)", rungs.get("twochat") or {})
    breach = rungs.get("breach") or {}
    breach_rungs = breach.get("rungs") or []
    found_breach = [r for r in breach_rungs
                    if r.get("status") == "found"]
    if found_breach:
        lines.append(_d_section("Breaches — appears in leaked data:")
                     + f" [{LEAK_DEPENDENT}]")
        for rung in found_breach:
            lines.append(f"· {rung.get('rung')} ({rung.get('kind')}): "
                         f"{rung.get('detail') or rung.get('tried')}")
        for rung in breach_rungs:
            if rung.get("status") != "found":
                lines.append(f"· {rung.get('tried')}")
    elif breach_rungs:
        lines.append(f"{_d_section('Breaches')} [{LEAK_DEPENDENT}] — "
                     "no breach found on the rungs that answered")
        for rung in breach_rungs:
            lines.append(f"· {rung.get('tried')}")
    elif breach:
        _line("Breaches", breach)
    leakcheck = rungs.get("leakcheck") or {}
    if leakcheck.get("status") == "found":
        detail = leakcheck.get("detail") or {}
        sources = detail.get("sources") or []
        lines.append(f"{_d_section('LeakCheck (phone)')} "
                     f"[leak-dependent] — found in "
                     f"{len(sources) or detail.get('count') or '?'} "
                     "breach source(s)"
                     + (f" ({', '.join(sources)})" if sources else "")
                     + (" — full rows via Pro"
                        if detail.get("pro") else ""))
    elif leakcheck:
        _line("LeakCheck (phone)", leakcheck)
    nin = rungs.get("nin") or {}
    if nin.get("status") == "found":
        detail = nin.get("detail") or {}
        text = str(detail.get("name") or "NIN record found")
        if detail.get("nin_masked"):
            text += f" — NIN {detail['nin_masked']}"
        if detail.get("dob"):
            text += f" — DOB {detail['dob']}"
        lines.append(f"{_d_section('Registration identity (NIN)')} "
                     f"[{VERIFIED_LIVE}] — {text} (licensed KYC, "
                     "consent-gated)")
    elif nin:
        _line("Registration identity (NIN)", nin)
    for _key, _label in (("nin_yusba", "Registration identity — "
                          "YUSBAVERIFIER"),
                         ("nin_validesk", "Registration identity — "
                          "Validesk"),
                         ("nin_marthington", "Registration identity — "
                          "Marthington")):
        _rung = rungs.get(_key) or {}
        if _rung.get("status") == "found":
            _detail = _rung.get("detail") or {}
            _text = str(_detail.get("name") or "NIN record found")
            if _detail.get("nin_masked"):
                _text += f" — NIN {_detail['nin_masked']}"
            lines.append(f"{_d_section(_label)} [scripted-only] — "
                         f"{_text} (reseller, consent-gated — "
                         "confirm live before trusting it)")
        elif _rung:
            _line(_label, _rung)
    _line("Pakistan SIM-owner", rungs.get("paksim") or {})
    activation = rungs.get("activation") or {}
    if activation.get("status") == "found":
        detail = activation.get("detail") or {}
        text = ("account active since "
                f"{detail.get('account_activation_date')}")
        if detail.get("account_status"):
            text += f" — {detail['account_status']}"
        lines.append(f"{_d_section('Carrier activation date')} "
                     f"[{ENTERPRISE_GATED}] — {text}")
    elif activation:
        _line("Carrier activation date", activation)
    presence = rungs.get("wa_presence") or {}
    if presence.get("status") == "found":
        detail = presence.get("detail") or {}
        sessions = detail.get("sessions") or []
        text = (f"{_d_number(len(sessions))} online session"
                f"{'s' if len(sessions) != 1 else ''} since "
                f"{detail.get('tracked_since_date')}")
        if detail.get("total_online_seconds") is not None:
            text += (f" — {round(float(detail['total_online_seconds']) / 60, 1)} "
                     "min online")
        lines.append(f"{_d_section('WhatsApp presence')} "
                     f"[{VERIFIED_LIVE}] — {text} (forward-only "
                     "record — nothing before tracking started)")
    elif presence:
        _line("WhatsApp presence", presence)
    lines.append(_d_section("Not available from any source:"))
    for note in not_possible_notes():
        lines.append(f"· {note}")
    lines.append(f"{_d_section('Sources')} — "
                 + (" · ".join(dossier.get("tried") or []) or "none"))
    return "\n".join(lines)
