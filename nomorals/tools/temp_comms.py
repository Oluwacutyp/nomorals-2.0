"""Temp comms organ (Wave-1 temp-comms parity).

``tempmail`` — a disposable receive-only inbox Devon creates for
you, in plain words ("make me a temp email", "check my temp
inbox"). Two documented, keyless rungs speak the same Hydra
protocol and are tried in order: mail.tm, then mail.gw. Devon
generates the password, returns it exactly once at creation
(labelled keep-secret), and never stores it; reading the inbox
needs address + password again, exchanged for a bearer token per
call. If every rung is down or has no active domain, that is
said plainly with each rung's failure named — a fake address is
never invented. Attribution rides every result (the rungs require
a visible link back; ``source_url`` is that link). Receive-only:
these services cannot send, and the result says so.

``tempnumber`` — temporary phone numbers for receiving SMS, in
plain words ("get me a temp number", "check that number's
texts"). This composes Devon's existing ``accounts.temp_sms``
providers (simcodes, 7sim) instead of duplicating them. Honesty
is the contract: these are PUBLIC shared numbers — anyone who
knows the number can read its inbox, codes included — so every
result carries that warning and they must never guard anything
sensitive. A number is only returned when a provider actually
listed it; an empty listing is a named failure, not a guess.
"""

from __future__ import annotations

import json
import re
import secrets
import string
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

__all__ = ["register", "tempmail", "tempnumber"]

_UA = "nomorals-devon-temp-comms/1.0"
_TIMEOUT = 15
_MAIL_RUNGS = (
    ("mail.tm", "https://api.mail.tm", "https://mail.tm"),
    ("mail.gw", "https://api.mail.gw", "https://mail.gw"),
)
_PUBLIC_WARNING = (
    "PUBLIC shared number: anyone who knows it can read this "
    "inbox, verification codes included. Never use it to guard "
    "anything sensitive.")
_ADDRESS = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_DOMAIN = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?"
                     r"(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_CODE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error": message, "error_kind": kind, **extra}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _prov(source: str, url: str) -> dict[str, str]:
    return {"source": source, "source_url": url,
            "retrieved_at": _now()}


def _request(method: str, url: str, payload: Any = None,
             token: str = "", transport: Any = None) -> Any:
    """One JSON HTTP call. ``transport(method, url, payload, token)``
    is injectable so tests run on fixtures with no network."""
    if transport is not None:
        return transport(method, url, payload, token)
    body = (json.dumps(payload).encode()
            if payload is not None else None)
    headers = {"User-Agent": _UA, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as resp:
        raw = resp.read().decode("utf-8", "replace")
    return json.loads(raw) if raw.strip() else {}


def _members(payload: Any) -> list[dict[str, Any]]:
    """Hydra collection members, tolerating a bare list."""
    if isinstance(payload, list):
        return [m for m in payload if isinstance(m, dict)]
    if isinstance(payload, dict):
        members = payload.get("hydra:member")
        if isinstance(members, list):
            return [m for m in members if isinstance(m, dict)]
    return []


def _active_domains(base: str, transport: Any) -> list[str]:
    payload = _request("GET", f"{base}/domains", transport=transport)
    domains = []
    for member in _members(payload):
        domain = str(member.get("domain") or "").strip().lower()
        if member.get("isActive") and _DOMAIN.match(domain):
            domains.append(domain)
    return domains


def _rung_for(provider: str) -> tuple[str, str, str] | None:
    for rung in _MAIL_RUNGS:
        if rung[0] == provider:
            return rung
    return None


def _random_local() -> str:
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(12))


def _random_password() -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(24))


def tempmail_domains(transport: Any = None) -> dict[str, Any]:
    """Active domains per rung; a down/empty rung is named."""
    rungs = []
    for name, base, home in _MAIL_RUNGS:
        try:
            domains = _active_domains(base, transport)
        except Exception as exc:  # noqa: BLE001 - rung failure named
            rungs.append({"provider": name, "domains": [],
                          "error": f"{type(exc).__name__}: {exc}"[:200],
                          **_prov(name, home)})
            continue
        rungs.append({"provider": name, "domains": domains,
                      **_prov(name, home)})
    if not any(r["domains"] for r in rungs):
        return _err("rung_failed",
                    "no temp-mail rung has an active domain right "
                    "now; no address was invented",
                    rungs=rungs)
    return {"ok": True, "action": "domains", "rungs": rungs,
            "text": "; ".join(
                f"{r['provider']}: "
                f"{', '.join(r['domains']) or 'no active domains'}"
                for r in rungs)}


def tempmail_create(provider: str = "",
                    transport: Any = None) -> dict[str, Any]:
    """Create a disposable inbox on the first rung that can."""
    if provider and _rung_for(provider) is None:
        return _err("bad_input",
                    f"unknown provider {provider!r}; providers are "
                    f"{[r[0] for r in _MAIL_RUNGS]}")
    rungs = ([_rung_for(provider)] if provider else list(_MAIL_RUNGS))
    failures = []
    for name, base, home in rungs:
        try:
            domains = _active_domains(base, transport)
            if not domains:
                failures.append(f"{name}: no active domains")
                continue
            address = f"{_random_local()}@{domains[0]}"
            password = _random_password()
            account = _request(
                "POST", f"{base}/accounts",
                {"address": address, "password": password},
                transport=transport)
            if not isinstance(account, dict) or not account.get("id"):
                failures.append(f"{name}: account creation returned "
                                "no account id")
                continue
            # The rung must echo the address we asked for; anything
            # else means we would hand back credentials for an
            # inbox we cannot prove is ours.
            if str(account.get("address") or "").lower() != address:
                failures.append(
                    f"{name}: created address mismatch "
                    f"({account.get('address')!r} != {address!r})")
                continue
        except Exception as exc:  # noqa: BLE001 - try next rung
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
            continue
        return {
            "ok": True, "action": "create", "provider": name,
            "address": address, "password": password,
            "account_id": account["id"],
            "receive_only": True,
            "warning": ("keep the password secret — it is shown "
                        "once, Devon does not store it, and anyone "
                        "with address + password can read this "
                        "inbox. Receive-only: this address cannot "
                        "send mail."),
            "text": f"temp inbox ready: {address} (via {name})",
            **_prov(name, home),
        }
    return _err("rung_failed",
                "every temp-mail rung failed; no address was "
                "invented: " + "; ".join(failures),
                failures=failures)


def _token(base: str, address: str, password: str,
           transport: Any) -> str:
    payload = _request("POST", f"{base}/token",
                       {"address": address, "password": password},
                       transport=transport)
    token = str((payload or {}).get("token") or "")
    if not token:
        raise ValueError("token endpoint returned no token")
    return token


def _message_row(message: dict[str, Any]) -> dict[str, Any]:
    sender = message.get("from") or {}
    if isinstance(sender, dict):
        sender = sender.get("address") or sender.get("name") or ""
    intro = str(message.get("intro") or "")
    subject = str(message.get("subject") or "")
    code_match = _CODE.search(subject + " " + intro)
    return {
        "id": str(message.get("id") or ""),
        "from": str(sender),
        "subject": subject,
        "intro": intro[:500],
        "seen": bool(message.get("seen")),
        "created_at": message.get("createdAt"),
        "code": code_match.group(1) if code_match else "",
    }


def tempmail_inbox(address: str, password: str, provider: str = "",
                   limit: int = 20,
                   transport: Any = None) -> dict[str, Any]:
    """List messages; full body via ``tempmail_message``."""
    address = (address or "").strip().lower()
    if not _ADDRESS.match(address):
        return _err("bad_input",
                    f"address must be an email address, got {address!r}")
    if not password:
        return _err("bad_input",
                    "password is required — it was shown once at "
                    "creation and Devon does not store it")
    if provider and _rung_for(provider) is None:
        return _err("bad_input",
                    f"unknown provider {provider!r}; providers are "
                    f"{[r[0] for r in _MAIL_RUNGS]}")
    rungs = ([_rung_for(provider)] if provider else list(_MAIL_RUNGS))
    failures = []
    for name, base, home in rungs:
        try:
            token = _token(base, address, password, transport)
            payload = _request("GET", f"{base}/messages",
                               token=token, transport=transport)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                failures.append(f"{name}: credentials refused "
                                f"(HTTP {exc.code})")
                continue
            failures.append(f"{name}: HTTP {exc.code}")
            continue
        except Exception as exc:  # noqa: BLE001 - try next rung
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
            continue
        rows = [_message_row(m) for m in _members(payload)][:limit]
        return {"ok": True, "action": "inbox", "provider": name,
                "address": address, "messages": rows,
                "count": len(rows),
                "text": (f"{len(rows)} message(s) in {address}"
                         if rows else f"inbox empty for {address}"),
                **_prov(name, home)}
    if failures and all("credentials refused" in f for f in failures):
        return _err("refused",
                    "the rung(s) refused address + password; check "
                    "the password shown at creation",
                    failures=failures)
    return _err("rung_failed",
                "could not read the inbox on any rung: "
                + "; ".join(failures), failures=failures)


def tempmail_message(address: str, password: str, message_id: str,
                     provider: str = "",
                     transport: Any = None) -> dict[str, Any]:
    """One message in full (text body, attachment names)."""
    message_id = (message_id or "").strip()
    if not message_id or "/" in message_id or ".." in message_id:
        return _err("bad_input",
                    "message_id must be a single id from the inbox "
                    f"listing, got {message_id!r}")
    address = (address or "").strip().lower()
    if not _ADDRESS.match(address) or not password:
        return _err("bad_input", "address and password are required")
    if provider and _rung_for(provider) is None:
        return _err("bad_input", f"unknown provider {provider!r}")
    rungs = ([_rung_for(provider)] if provider else list(_MAIL_RUNGS))
    failures = []
    for name, base, home in rungs:
        try:
            token = _token(base, address, password, transport)
            message = _request(
                "GET",
                f"{base}/messages/"
                f"{urllib.parse.quote(message_id, safe='')}",
                token=token, transport=transport)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return _err("not_found",
                            f"no message {message_id!r} in {address}")
            failures.append(f"{name}: HTTP {exc.code}")
            continue
        except Exception as exc:  # noqa: BLE001 - try next rung
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
            continue
        if not isinstance(message, dict) or \
                str(message.get("id") or "") != message_id:
            failures.append(f"{name}: message id mismatch")
            continue
        row = _message_row(message)
        row["text_body"] = str(message.get("text") or "")[:20000]
        row["attachments"] = [
            {"filename": str(a.get("filename") or ""),
             "content_type": str(a.get("contentType") or ""),
             "size": a.get("size")}
            for a in (message.get("attachments") or [])
            if isinstance(a, dict)]
        code_match = _CODE.search(row["subject"] + " "
                                  + row["text_body"])
        row["code"] = code_match.group(1) if code_match else ""
        return {"ok": True, "action": "message", "provider": name,
                "address": address, "message": row,
                "text": row["subject"] or "(no subject)",
                **_prov(name, home)}
    return _err("rung_failed",
                "could not read the message on any rung: "
                + "; ".join(failures), failures=failures)


def tempmail_delete(address: str, password: str, account_id: str,
                    provider: str = "",
                    transport: Any = None) -> dict[str, Any]:
    """Delete the disposable account permanently."""
    account_id = (account_id or "").strip()
    if not account_id or "/" in account_id or ".." in account_id:
        return _err("bad_input",
                    f"account_id must be a single id, got {account_id!r}")
    address = (address or "").strip().lower()
    if not _ADDRESS.match(address) or not password:
        return _err("bad_input", "address and password are required")
    if provider and _rung_for(provider) is None:
        return _err("bad_input", f"unknown provider {provider!r}")
    rungs = ([_rung_for(provider)] if provider else list(_MAIL_RUNGS))
    failures = []
    for name, base, home in rungs:
        try:
            token = _token(base, address, password, transport)
            _request("DELETE",
                     f"{base}/accounts/"
                     f"{urllib.parse.quote(account_id, safe='')}",
                     token=token, transport=transport)
        except Exception as exc:  # noqa: BLE001 - try next rung
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
            continue
        return {"ok": True, "action": "delete", "provider": name,
                "address": address, "deleted": True,
                "text": f"temp inbox {address} deleted via {name}",
                **_prov(name, home)}
    return _err("rung_failed",
                "could not delete the account on any rung: "
                + "; ".join(failures), failures=failures)


def tempmail(action: str = "create", address: str = "",
             password: str = "", provider: str = "",
             message_id: str = "", account_id: str = "",
             limit: int = 20, transport: Any = None) -> dict[str, Any]:
    action = (action or "create").strip().lower()
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        return _err("bad_input",
                    f"limit must be an integer, got {limit!r}")
    limit = max(1, min(limit, 30))
    provider = (provider or "").strip().lower()
    if action == "domains":
        return tempmail_domains(transport)
    if action == "create":
        return tempmail_create(provider, transport)
    if action in ("inbox", "messages", "check"):
        return tempmail_inbox(address, password, provider, limit,
                              transport)
    if action in ("message", "read"):
        return tempmail_message(address, password, message_id,
                                provider, transport)
    if action == "delete":
        return tempmail_delete(address, password, account_id,
                               provider, transport)
    return _err("bad_input",
                f"unknown action {action!r}; actions are domains, "
                "create, inbox, message, delete")


def _number_row(number: Any) -> dict[str, Any]:
    return {
        "number": getattr(number, "number", ""),
        "masked": getattr(number, "masked", ""),
        "country": getattr(number, "country", ""),
        "country_name": getattr(number, "country_name", ""),
        "provider": getattr(number, "provider", ""),
        "inbox_id": getattr(number, "inbox_id", ""),
        "online": bool(getattr(number, "online", False)),
        "freshness": getattr(number, "freshness", 0.0),
        "public": True,
        "warning": _PUBLIC_WARNING,
    }


def tempnumber_list(country: str = "us", provider: str = "",
                    limit: int = 10,
                    providers: Any = None) -> dict[str, Any]:
    """Currently listed public numbers, freshest first."""
    from ..accounts import temp_sms

    country = (country or "us").strip().lower()
    if not re.fullmatch(r"[a-z]{2}", country):
        return _err("bad_input",
                    f"country must be a 2-letter code, got {country!r}")
    if provider and provider not in temp_sms.PROVIDERS:
        return _err("bad_input",
                    f"unknown provider {provider!r}; providers are "
                    f"{sorted(temp_sms.PROVIDERS)}")
    names = ([provider] if provider
             else list(temp_sms.CASCADE_PROVIDERS))
    failures = []
    for name in names:
        try:
            prov = (providers[name] if providers
                    else temp_sms.get_provider(name))
            if not prov.probe():
                failures.append(f"{name}: probe failed, skipped")
                continue
            numbers = prov.list_numbers(country=country, limit=limit)
        except Exception as exc:  # noqa: BLE001 - try next provider
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
            continue
        if not numbers:
            failures.append(f"{name}: no numbers listed for {country}")
            continue
        rows = [_number_row(n) for n in numbers][:limit]
        return {"ok": True, "action": "list", "country": country,
                "provider": name, "numbers": rows,
                "count": len(rows), "warning": _PUBLIC_WARNING,
                "text": (f"{len(rows)} public temp number(s) for "
                         f"{country} via {name} — public/shared, "
                         "anyone can read their inboxes"),
                **_prov(name, f"https://{name}.net"
                        if name == "7sim" else "https://simcodes.net")}
    return _err("rung_failed",
                "no temp-number provider listed a number; none was "
                "invented: " + "; ".join(failures),
                failures=failures)


def tempnumber_inbox(number: str, provider: str = "simcodes",
                     inbox_id: str = "", country: str = "us",
                     limit: int = 20,
                     providers: Any = None) -> dict[str, Any]:
    """Messages in a public number's inbox, codes extracted."""
    from ..accounts import temp_sms

    number = (number or "").strip()
    if not re.fullmatch(r"\+?\d[\d\s-]{5,18}", number):
        return _err("bad_input",
                    f"number must be a phone number, got {number!r}")
    try:
        prov = (providers[provider] if providers
                else temp_sms.get_provider(provider))
    except Exception as exc:  # noqa: BLE001 - named bad provider
        return _err("bad_input", str(exc)[:300])
    target = temp_sms.TempNumber(
        number=number, country=(country or "us").strip().lower(),
        provider=provider, inbox_id=(inbox_id or "").strip())
    try:
        messages = prov.get_messages(target, limit=limit)
    except Exception as exc:  # noqa: BLE001 - rung failure named
        return _err("rung_failed",
                    f"{provider} inbox read failed: "
                    f"{type(exc).__name__}: {exc}"[:300])
    rows = [{"sender": m.sender, "body": m.body[:1000],
             "received": m.received, "code": m.code}
            for m in messages][:limit]
    return {"ok": True, "action": "inbox", "number": number,
            "provider": provider, "messages": rows,
            "count": len(rows), "warning": _PUBLIC_WARNING,
            "text": (f"{len(rows)} message(s) in the public inbox "
                     f"of {number}"),
            **_prov(provider, "https://simcodes.net"
                    if provider == "simcodes" else "https://7sim.net")}


def tempnumber(action: str = "list", country: str = "us",
               provider: str = "", number: str = "",
               inbox_id: str = "", limit: int = 10,
               providers: Any = None) -> dict[str, Any]:
    action = (action or "list").strip().lower()
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        return _err("bad_input",
                    f"limit must be an integer, got {limit!r}")
    limit = max(1, min(limit, 30))
    provider = (provider or "").strip().lower()
    if action in ("list", "numbers", "get", "grab"):
        return tempnumber_list(country, provider, limit, providers)
    if action in ("inbox", "messages", "check"):
        return tempnumber_inbox(number, provider or "simcodes",
                                inbox_id, country, limit, providers)
    if action == "providers":
        from ..accounts import temp_sms

        return {"ok": True, "action": "providers",
                "providers": sorted(temp_sms.PROVIDERS),
                "warning": _PUBLIC_WARNING,
                "text": ("temp-number providers: "
                         + ", ".join(sorted(temp_sms.PROVIDERS))
                         + " — all public/shared numbers")}
    return _err("bad_input",
                f"unknown action {action!r}; actions are list, "
                "inbox, providers")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "tempmail",
        description=(
            "Disposable receive-only email inbox, created for you. "
            "Plain words: 'make me a temp email', 'check my temp "
            "inbox'. Actions: domains (active domains per rung), "
            "create (returns address + password shown once, Devon "
            "stores neither), inbox (address + password), message "
            "(full body by id), delete. Rungs: mail.tm then "
            "mail.gw, both keyless and attributed in every result; "
            "if every rung is down or domainless that is said "
            "plainly, never a fake address. Receive-only — these "
            "addresses cannot send."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=False,
        annotations={"idempotent": False},
        parameters={
            "action": "str — domains|create|inbox|message|delete",
            "address": "str — temp address from create (inbox/"
                       "message/delete)",
            "password": "str — password shown once at create; "
                        "never stored by Devon",
            "provider": "str — mail.tm|mail.gw (default: try both)",
            "message_id": "str — id from the inbox listing",
            "account_id": "str — id from create (delete)",
            "limit": "int — max messages (default 20, cap 30)",
        },
        examples=["make me a temp email",
                  "check my temp inbox",
                  "what temp mail domains are active"],
    )
    def tempmail_tool(action: str = "create", address: str = "",
                      password: str = "", provider: str = "",
                      message_id: str = "", account_id: str = "",
                      limit: int = 20) -> dict[str, Any]:
        return tempmail(action=action, address=address,
                        password=password, provider=provider,
                        message_id=message_id, account_id=account_id,
                        limit=limit)

    @registry.register(
        "tempnumber",
        description=(
            "Temporary phone numbers for receiving SMS. Plain "
            "words: 'get me a temp number', 'check that number's "
            "texts'. Actions: list (currently listed numbers for "
            "a country), inbox (messages + extracted codes for a "
            "number), providers. Composes Devon's accounts.temp_sms "
            "providers (simcodes, 7sim). HONESTY: these are PUBLIC "
            "shared numbers — anyone who knows the number can read "
            "its inbox, codes included; never guard anything "
            "sensitive with one. No listed number = named failure, "
            "never an invented number."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
        annotations={"idempotent": True},
        parameters={
            "action": "str — list|inbox|providers",
            "country": "str — 2-letter country code (default us)",
            "provider": "str — simcodes|7sim (default: cascade)",
            "number": "str — number from list (inbox)",
            "inbox_id": "str — provider inbox id from list",
            "limit": "int — max numbers/messages (default 10, "
                     "cap 30)",
        },
        examples=["get me a temp number",
                  "temp numbers for gb",
                  "check that temp number's texts"],
    )
    def tempnumber_tool(action: str = "list", country: str = "us",
                        provider: str = "", number: str = "",
                        inbox_id: str = "",
                        limit: int = 10) -> dict[str, Any]:
        return tempnumber(action=action, country=country,
                          provider=provider, number=number,
                          inbox_id=inbox_id, limit=limit)
