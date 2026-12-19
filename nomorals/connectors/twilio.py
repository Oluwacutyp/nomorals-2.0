"""Twilio connector (SMS + voice).

Drives Twilio's REST API (https://www.twilio.com/docs) with the framework
HttpClient — no twilio helper library dependency.

Auth: HTTP Basic (``BASIC``) with the Account SID as the username and the
auth token as the password. The Authorization header is built manually
with base64, since the framework HttpClient has no basic-auth mode.
``connect()`` validates against ``GET
/2010-04-01/Accounts/{sid}.json`` and vaults both parts together.

SMS is ``POST /2010-04-01/Accounts/{sid}/Messages.json`` (form-encoded,
``From``/``To``/``Body``); calls are ``POST .../Calls.json``
(``From``/``To``/``Url`` pointing at a TwiML document). Both cost real
money per segment/minute and are confirmation-gated.

Numbers use E.164 (``+15551234567``). Twilio trial accounts can only
message verified numbers and prepend a trial notice — that is Twilio's
rule, not this connector's.
"""

from __future__ import annotations

import base64
import time
from typing import Any

from ..core.errors import NoMoralsError, RateLimited
from ..core.http import HttpClient
from ..core.logging_setup import get_logger
from ._confirm import confirm_or_checkpoint
from .auth import prompt_secret
from .base import (
    AuthMethod,
    Connector,
    ConnectorError,
    ConnectorStatus,
    ConnectResult,
)
from .registry import register_connector

__all__ = ["TwilioConnector", "TwilioError"]

_log = get_logger(__name__)

API_BASE = "https://api.twilio.com"
SID_ENV = "TWILIO_ACCOUNT_SID"
TOKEN_ENV = "TWILIO_AUTH_TOKEN"
DOCS_URL = "https://www.twilio.com/docs"


def _max_sms_chars() -> int:
    """Effective SMS length guard (``NM_TWILIO_MAX_SMS_CHARS``; 0 = none).

    The constant above stays as the documented default (ten segments).
    """
    from .limits import twilio_max_sms_chars

    return twilio_max_sms_chars()


class TwilioError(ConnectorError):
    """A Twilio REST call failed."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        twilio_code: int = 0,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.twilio_code = twilio_code


def _basic_auth_header(sid: str, secret: str) -> dict[str, str]:
    """HTTP Basic: base64(Account SID : auth token)."""
    pair = f"{sid}:{secret}".encode("utf-8")
    return {"Authorization": f"Basic {base64.b64encode(pair).decode()}"}


def lookup_number_with_creds(sid: str, token: str, phone: str, *,
                             http: HttpClient | None = None
                             ) -> dict[str, Any]:
    """One shared Twilio Lookup v2 call — the single implementation.

    ``GET lookups.twilio.com/v2/PhoneNumbers/{e164}?fields=
    line_type_intelligence,caller_name``.  ``TwilioConnector.
    lookup_number`` (vault creds) and ``agents.phone_osint.
    hlr_lookup`` (env creds) both call this — there used to be
    two parallel copies of the same call, and they drifted.
    Failures become ``TwilioError`` with ``status_code`` on it;
    callers translate that into their own status discipline.
    Billed ~$0.008/lookup, read-only, no bulk use.
    """
    e164 = (phone or "").strip()
    if not e164:
        raise TwilioError("a phone number is required")
    if not e164.startswith("+"):
        e164 = "+" + "".join(c for c in e164 if c.isdigit())
    client = http or HttpClient()
    url = ("https://lookups.twilio.com/v2/PhoneNumbers/"
           + e164)
    try:
        resp = client.get(
            url, headers=_basic_auth_header(sid, token),
            params={"fields": "line_type_intelligence,caller_name"})
    except RateLimited as exc:
        raise TwilioError(
            "twilio rate limited (429) — back off "
            f"~{exc.retry_after:.0f}s before retrying",
            status_code=429) from exc
    except NoMoralsError as exc:
        raise TwilioError(f"twilio request failed: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - network layer is opaque
        raise TwilioError(f"twilio request failed: {exc}") from exc
    if resp.status == 401:
        detail, code = _error_detail(resp)
        raise TwilioError(
            "twilio rejected the credentials (401): "
            f"{detail or 'bad Account SID or auth token'} — rotate "
            "the token in the Twilio console and reconnect",
            status_code=401, twilio_code=code)
    if resp.status == 429:
        raise TwilioError(
            "twilio rate limited (429) — back off before retrying",
            status_code=429)
    if not resp.ok:
        detail, code = _error_detail(resp)
        raise TwilioError(
            f"twilio Lookup failed ({resp.status}): "
            f"{detail or resp.text[:200]}",
            status_code=resp.status, twilio_code=code)
    try:
        return parse_lookup_response(resp.json())
    except Exception as exc:  # noqa: BLE001 - invalid JSON is an error
        raise TwilioError(
            "twilio Lookup returned invalid JSON") from exc


def _error_detail(resp: Any) -> tuple[str, int]:
    """One Twilio error body -> (message, code).  Defined here so
    both ``lookup_number_with_creds`` (module level) and the
    connector's ``_api`` use the same unwrapping."""
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001 - fall back to raw text
        return resp.text[:200], 0
    if isinstance(body, dict):
        message = str(body.get("message", ""))[:200]
        try:
            code = int(body.get("code", 0))
        except (TypeError, ValueError):
            code = 0
        return message or resp.text[:200], code
    return resp.text[:200], 0


def parse_lookup_response(data: Any) -> dict[str, Any]:
    """One Twilio Lookup v2 answer → the dossier's HLR detail.

    ``GET lookups.twilio.com/v2/PhoneNumbers/{e164}?fields=
    line_type_intelligence,caller_name`` returns ``valid``,
    ``country_code``, ``national_format``, ``caller_name`` and
    ``line_type_intelligence`` (``type``, ``carrier_name``,
    ``mobile_country_code``, ``mobile_network_code``).  Unknown
    shapes yield an empty-ish detail, never a guess.
    """
    if not isinstance(data, dict):
        return {"valid": False}
    lti = data.get("line_type_intelligence") or {}
    if not isinstance(lti, dict):
        lti = {}
    caller = data.get("caller_name") or {}
    if not isinstance(caller, dict):
        caller = {}
    return {
        "valid": bool(data.get("valid")),
        "country_code": str(data.get("country_code") or ""),
        "national_format": str(data.get("national_format") or ""),
        "caller_name": str(caller.get("name") or ""),
        "line_type": str(lti.get("type") or ""),
        "carrier": str(lti.get("carrier_name") or ""),
        "mcc": str(lti.get("mobile_country_code") or ""),
        "mnc": str(lti.get("mobile_network_code") or ""),
    }


@register_connector
class TwilioConnector(Connector):
    """Devon's Twilio SMS + voice adapter."""

    id = "twilio"
    name = "Twilio"
    description = (
        "Twilio REST API: send SMS, place voice calls via a TwiML URL, "
        "list recent messages, and dip a number's live HLR record "
        "(Lookup v2: validity, current carrier, line type, caller "
        "name). Authenticates with HTTP Basic (Account SID + auth "
        "token)."
    )
    auth_methods = (AuthMethod.BASIC,)

    # ── lifecycle ────────────────────────────────────────────────

    def connect(
        self,
        *,
        account_sid: str | None = None,
        auth_token: str | None = None,
        db: Any = None,
        context: Any = None,
    ) -> ConnectResult:
        """Validate an Account SID + auth token pair and vault them."""
        existing = self._load_credential()
        if existing is not None:
            raise ConnectorError(
                "twilio is already connected — one account per service. "
                "Disconnect first to switch accounts."
            )
        sid = (account_sid or "").strip() or prompt_secret(
            "Twilio Account SID (AC…)", env_var=SID_ENV
        )
        secret = (auth_token or "").strip() or prompt_secret(
            "Twilio auth token", env_var=TOKEN_ENV
        )
        if not sid or not secret:
            raise ConnectorError(
                "need both the Account SID and the auth token — nothing "
                "to connect with"
            )
        account = self._api(
            "GET", f"/2010-04-01/Accounts/{sid}.json",
            basic=(sid, secret),
        )
        friendly = str(account.get("friendly_name", sid))
        status = str(account.get("status", ""))
        self._store_credential(
            sid,
            secret,
            credential_type="basic",
            scopes=["sms.send", "calls.make", "messages.read",
                    "lookup.read"],
            metadata={"friendly_name": friendly, "status": status},
        )
        _log.info("twilio connected for account %s", sid)
        return ConnectResult(
            ok=True,
            account=friendly,
            scopes=["sms.send", "calls.make", "messages.read",
                    "lookup.read"],
            message=(
                f"connected to Twilio account {friendly} (SID {sid}, "
                f"status {status}). Both parts are in the encrypted vault. "
                "SMS and calls cost real money — every send is gated "
                "behind explicit owner confirmation."
            ),
        )

    def disconnect(self) -> None:
        self._clear_credential()

    def status(self) -> ConnectorStatus:
        cred = self._load_credential()
        if cred is None:
            return ConnectorStatus(
                connected=False,
                detail="not connected — run `nm connectors connect "
                       "--name twilio`",
            )
        try:
            account = self._api(
                "GET", f"/2010-04-01/Accounts/{cred.username}.json"
            )
        except TwilioError as exc:
            return ConnectorStatus(
                connected=False,
                account=cred.username,
                scopes=list((cred.metadata or {}).get("scopes", [])),
                last_checked=time.time(),
                detail=f"credential rejected ({exc}): rotate the auth "
                       "token in the Twilio console and reconnect",
            )
        return ConnectorStatus(
            connected=True,
            account=str(account.get("friendly_name", cred.username)),
            scopes=list((cred.metadata or {}).get("scopes", [])),
            last_checked=time.time(),
            detail=f"account status {account.get('status')}",
        )

    def test_connection(self) -> bool:
        cred = self._load_credential()
        if cred is None:
            return False
        try:
            self._api("GET", f"/2010-04-01/Accounts/{cred.username}.json")
            return True
        except ConnectorError:
            return False

    # ── Twilio API ───────────────────────────────────────────────

    def get_account(self) -> dict[str, Any]:
        """Account details (``GET /2010-04-01/Accounts/{sid}.json``)."""
        data = self._api(
            "GET",
            f"/2010-04-01/Accounts/{self._require_credential().username}.json",
        )
        return data if isinstance(data, dict) else {}

    def send_sms(
        self,
        to: str,
        body: str,
        *,
        from_number: str = "",
        confirmed: bool = False,
        db: Any = None,
        context: Any = None,
    ) -> dict[str, Any]:
        """Send an SMS (``POST .../Messages.json``, form-encoded).

        Numbers are E.164. Caps at 1600 characters (longer becomes many
        billed segments — refused, not silently split). ``from_number``
        defaults to the first owned number; pass it explicitly when the
        account owns several. Consequential: gated behind explicit owner
        confirmation.
        """
        to = (to or "").strip()
        if not to:
            raise ConnectorError("a destination number is required")
        if not (body or ""):
            raise ConnectorError("refusing to send an empty SMS")
        cap = _max_sms_chars()
        if cap and len(body) > cap:
            raise ConnectorError(
                f"SMS is {len(body)} chars; refusing above "
                f"{cap} — it would bill as many segments"
            )
        sender = from_number or ""
        confirm_or_checkpoint(
            self,
            confirmed=confirmed,
            db=db,
            context=context,
            stage="send_sms",
            title=f"Send SMS to {to}",
            instructions="\n".join([
                "Devon wants to send this SMS via your Twilio account.",
                "Review it — sending costs money and is final.",
                f"From: {sender or '(first owned Twilio number)'}",
                f"To: {to}",
                "",
                body,
            ]),
            resume_state={"to": to, "body": body, "from_number": from_number},
        )
        sender = sender or self._default_from_number()
        cred = self._require_credential()
        data = self._api(
            "POST",
            f"/2010-04-01/Accounts/{cred.username}/Messages.json",
            form={"From": sender, "To": to, "Body": body},
        )
        try:
            from ..cognition.representation import log_representation_action
            sid = data.get("sid", "") if isinstance(data, dict) else ""
            log_representation_action(
                "message", f"SMS sent to {to}: {body[:80]}",
                outcome="success",
                metadata={"to": to, "sid": sid,
                          "counterparty": to,
                          "segments": (len(body) // 160) + 1},
                # This runs only after confirm_or_checkpoint passed
                # above: the exact SMS was owner-approved.
                authority="owner-confirmed",
            )
        except Exception:  # noqa: BLE001 — ledger never breaks the action
            pass
        return data if isinstance(data, dict) else {}

    def make_call(
        self,
        to: str,
        twiml_url: str,
        *,
        from_number: str = "",
        confirmed: bool = False,
        db: Any = None,
        context: Any = None,
    ) -> dict[str, Any]:
        """Place a voice call (``POST .../Calls.json``, form-encoded).

        Twilio fetches TwiML from ``twiml_url`` when the call is answered
        — it must be a public HTTPS URL serving valid TwiML. Calls bill
        per minute. Consequential: gated behind explicit owner
        confirmation.
        """
        to = (to or "").strip()
        twiml_url = (twiml_url or "").strip()
        if not to:
            raise ConnectorError("a destination number is required")
        if not twiml_url:
            raise ConnectorError(
                "twiml_url is required — Twilio needs a public TwiML "
                "document to know what to say on the call"
            )
        if not twiml_url.lower().startswith("https://"):
            raise ConnectorError(
                "twiml_url must be a public https URL"
            )
        sender = from_number or ""
        confirm_or_checkpoint(
            self,
            confirmed=confirmed,
            db=db,
            context=context,
            stage="make_call",
            title=f"Call {to} via Twilio",
            instructions="\n".join([
                "Devon wants to place this voice call via your Twilio "
                "account.",
                "Review it — calls cost money per minute and the "
                "recipient will be called.",
                f"From: {sender or '(first owned Twilio number)'}",
                f"To: {to}",
                f"TwiML URL: {twiml_url}",
            ]),
            resume_state={"to": to, "twiml_url": twiml_url,
                          "from_number": from_number},
        )
        sender = sender or self._default_from_number()
        cred = self._require_credential()
        data = self._api(
            "POST",
            f"/2010-04-01/Accounts/{cred.username}/Calls.json",
            form={"From": sender, "To": to, "Url": twiml_url},
        )
        return data if isinstance(data, dict) else {}

    def list_messages(
        self,
        *,
        limit: int = 20,
        to: str = "",
        from_number: str = "",
    ) -> list[dict[str, Any]]:
        """Recent messages (``GET .../Messages.json``)."""
        params: dict[str, Any] = {"PageSize": max(1, min(limit, 1000))}
        if to:
            params["To"] = to
        if from_number:
            params["From"] = from_number
        cred = self._require_credential()
        data = self._api(
            "GET",
            f"/2010-04-01/Accounts/{cred.username}/Messages.json",
            params=params,
        )
        messages = data.get("messages") if isinstance(data, dict) else None
        return messages if isinstance(messages, list) else []

    def lookup_number(self, phone: str) -> dict[str, Any]:
        """HLR dip for one number — Twilio Lookup v2.

        ``GET lookups.twilio.com/v2/PhoneNumbers/{e164}?fields=
        line_type_intelligence,caller_name``: validity, current
        carrier, line type, caller name, MCC/MNC.  Read-only and
        billed per lookup (~$0.008) — no confirmation gate (it
        spends pennies and changes nothing), but no bulk use:
        one number per call, exactly like the SMS guard.  This is
        the natural home of the phone-OSINT HLR rung
        (``agents.phone_osint.hlr_lookup`` is the same call with
        env creds + an injectable opener for the dossier).
        """
        e164 = (phone or "").strip()
        if not e164:
            raise ConnectorError("a phone number is required")
        cred = self._require_credential()
        # One shared call — see lookup_number_with_creds above.
        return lookup_number_with_creds(
            cred.username, cred.password, e164, http=self.http)

    def list_numbers(self) -> list[dict[str, Any]]:
        """Owned phone numbers (``GET .../IncomingPhoneNumbers.json``)."""
        cred = self._require_credential()
        data = self._api(
            "GET",
            f"/2010-04-01/Accounts/{cred.username}/IncomingPhoneNumbers.json",
        )
        numbers = data.get("incoming_phone_numbers") \
            if isinstance(data, dict) else None
        return numbers if isinstance(numbers, list) else []

    # ── HTTP plumbing ────────────────────────────────────────────

    def _require_credential(self):
        cred = self._load_credential()
        if cred is None:
            raise ConnectorError(
                "twilio is not connected — run "
                "`nm connectors connect --name twilio` first"
            )
        return cred

    def _basic_auth_header(self, sid: str, secret: str) -> dict[str, str]:
        """HTTP Basic: base64(Account SID : auth token)."""
        return _basic_auth_header(sid, secret)

    def _default_from_number(self) -> str:
        """First owned number — fail fast when the account has none."""
        numbers = self.list_numbers()
        for number in numbers:
            phone = str(number.get("phone_number", ""))
            if phone:
                return phone
        raise ConnectorError(
            "no owned Twilio number to send from — buy or port one in "
            "the Twilio console, or pass from_number= explicitly"
        )

    def _api(
        self,
        method: str,
        path: str,
        form: dict[str, Any] | None = None,
        *,
        params: dict[str, Any] | None = None,
        basic: tuple[str, str] | None = None,
        base: str = API_BASE,
    ) -> Any:
        """One Twilio REST call; failures become TwilioError.

        Twilio errors arrive as ``{"code", "message", "status",
        "more_info"}`` — unwrapped below.  ``base`` defaults to
        the main REST host; Lookup v2 lives on
        ``lookups.twilio.com``.
        """
        cred = self._require_credential() if basic is None else None
        sid, secret = basic or (cred.username, cred.password)
        url = f"{base}{path}"
        headers = self._basic_auth_header(sid, secret)
        try:
            if method == "GET":
                resp = self.http.get(url, headers=headers, params=params)
            elif method == "POST":
                resp = self.http.post_form(url, form or {}, headers=headers)
            else:
                raise ConnectorError(f"unsupported method {method}")
        except RateLimited as exc:
            raise TwilioError(
                "twilio rate limited (429) — back off "
                f"~{exc.retry_after:.0f}s before retrying",
                status_code=429,
            ) from exc
        except NoMoralsError as exc:
            raise TwilioError(f"twilio request failed: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - network layer is opaque
            raise TwilioError(f"twilio request failed: {exc}") from exc
        if resp.status == 401:
            detail, code = self._error_detail(resp)
            raise TwilioError(
                "twilio rejected the credentials (401): "
                f"{detail or 'bad Account SID or auth token'} — rotate "
                "the token in the Twilio console and reconnect",
                status_code=401,
                twilio_code=code,
            )
        if resp.status == 429:
            raise TwilioError(
                "twilio rate limited (429) — back off before retrying",
                status_code=429,
            )
        if not resp.ok:
            detail, code = self._error_detail(resp)
            raise TwilioError(
                f"twilio {method} {path} failed ({resp.status}): "
                f"{detail or resp.text[:200]}",
                status_code=resp.status,
                twilio_code=code,
            )
        try:
            return resp.json()
        except Exception as exc:  # noqa: BLE001 - invalid JSON is an error
            raise TwilioError(
                f"twilio {method} {path} returned invalid JSON"
            ) from exc

    @staticmethod
    def _error_detail(resp: Any) -> tuple[str, int]:
        # One unwrapping — the module-level _error_detail above.
        return _error_detail(resp)
