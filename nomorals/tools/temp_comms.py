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
_CODE_CONTEXT = re.compile(
    r"code|otp|one[- ]?time|verification|verify|passcode|\bpin\b",
    re.IGNORECASE)


def _extract_code(text: str) -> str:
    """A digit run is a code only with verification context near
    it — an order number or a year is never dressed up as one."""
    for match in _CODE.finditer(text or ""):
        window = text[max(0, match.start() - 48):match.end() + 48]
        if _CODE_CONTEXT.search(window):
            return match.group(1)
    return ""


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


def _domain_page(base: str, transport: Any) -> dict[str, Any]:
    payload = _request("GET", f"{base}/domains", transport=transport)
    members = _members(payload)
    domains = []
    for member in members:
        domain = str(member.get("domain") or "").strip().lower()
        # Strictly boolean True: a string "false" is not active.
        if member.get("isActive") is True and _DOMAIN.match(domain):
            domains.append(domain)
    total = payload.get("hydra:totalItems") \
        if isinstance(payload, dict) else None
    total = total if isinstance(total, int) else len(members)
    return {"domains": domains, "total_items": total,
            "returned": len(members),
            "truncated": total > len(members)}


def _active_domains(base: str, transport: Any) -> list[str]:
    return _domain_page(base, transport)["domains"]


def _password_rungs(address: str, provider: str,
                    transport: Any) -> tuple[list, list[str]]:
    """Rungs that may receive the password.

    Explicit provider pins one rung. Otherwise the rung is
    derived from the address domain via each rung's (password-
    free) domain list, and the password is sent only to the
    single owning rung — never sprayed at both. No match or an
    ambiguous match sends the password nowhere."""
    if provider:
        rung = _rung_for(provider)
        return ([rung] if rung else []), []
    domain = address.rsplit("@", 1)[-1]
    matches, failures = [], []
    for rung in _MAIL_RUNGS:
        try:
            if domain in _active_domains(rung[1], transport):
                matches.append(rung)
        except Exception as exc:  # noqa: BLE001 - named, no spray
            failures.append(
                f"{rung[0]}: domain lookup failed "
                f"({type(exc).__name__}: {exc})"[:200])
    if len(matches) == 1:
        return matches, failures
    if len(matches) > 1:
        failures.append(
            f"domain {domain} is active on "
            f"{[m[0] for m in matches]}; pass provider explicitly "
            "so the password goes to one rung only")
    else:
        failures.append(
            f"domain {domain} is not active on any temp-mail "
            "rung; pass provider explicitly if it was created "
            "there — the password was sent nowhere")
    return [], failures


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
            page = _domain_page(base, transport)
        except Exception as exc:  # noqa: BLE001 - rung failure named
            rungs.append({"provider": name, "domains": [],
                          "error": f"{type(exc).__name__}: {exc}"[:200],
                          **_prov(name, home)})
            continue
        rungs.append({"provider": name, **page,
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
                # Never orphan the mismatched account: delete it
                # with the password we just generated, on the
                # rung that created it, before falling through.
                cleanup = _delete_orphan(base, account, password,
                                         transport)
                failures.append(
                    f"{name}: created address mismatch "
                    f"({account.get('address')!r} != {address!r}); "
                    f"orphan cleanup: {cleanup}")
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


def _delete_orphan(base: str, account: dict[str, Any],
                   password: str, transport: Any) -> str:
    account_id = str(account.get("id") or "")
    returned = str(account.get("address") or "").strip().lower()
    if not account_id or not _ADDRESS.match(returned):
        return "impossible (no usable id/address returned)"
    try:
        token = _token(base, returned, password, transport)
        _request("DELETE",
                 f"{base}/accounts/"
                 f"{urllib.parse.quote(account_id, safe='')}",
                 token=token, transport=transport)
    except Exception as exc:  # noqa: BLE001 - named in failure
        return f"failed ({type(exc).__name__}: {exc})"[:200]
    return "deleted"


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
    code = _extract_code(subject + " " + intro)
    return {
        "id": str(message.get("id") or ""),
        "from": str(sender),
        "subject": subject,
        "intro": intro[:500],
        "seen": bool(message.get("seen")),
        "created_at": message.get("createdAt"),
        "code": code,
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
    rungs, failures = _password_rungs(address, provider, transport)
    if not rungs:
        return _err("bad_input",
                    "cannot derive the owning rung; "
                    + "; ".join(failures), failures=failures)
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
        members = _members(payload)
        rows = [_message_row(m) for m in members][:limit]
        total = payload.get("hydra:totalItems") \
            if isinstance(payload, dict) else None
        total = total if isinstance(total, int) else len(members)
        truncated = total > len(rows)
        return {"ok": True, "action": "inbox", "provider": name,
                "address": address, "messages": rows,
                "count": len(rows), "total_items": total,
                "truncated": truncated,
                "text": (f"showing {len(rows)} of {total} "
                         f"message(s) in {address}"
                         + (" (truncated)" if truncated else "")
                         if rows else f"inbox empty for {address}"),
                **_prov(name, home)}
    if failures and any("credentials refused" in f
                        for f in failures) and all(
            "credentials refused" in f or "domain lookup" in f
            for f in failures):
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
    rungs, failures = _password_rungs(address, provider, transport)
    if not rungs:
        return _err("bad_input",
                    "cannot derive the owning rung; "
                    + "; ".join(failures), failures=failures)
    not_found = []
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
                # Cascade: another rung may own this message.
                not_found.append(name)
                failures.append(f"{name}: message not found")
                continue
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
        full_body = str(message.get("text") or "")
        row["text_body"] = full_body[:20000]
        row["text_body_truncated"] = len(full_body) > 20000
        row["text_body_length"] = len(full_body)
        row["attachments"] = [
            {"filename": str(a.get("filename") or ""),
             "content_type": str(a.get("contentType") or ""),
             "size": a.get("size")}
            for a in (message.get("attachments") or [])
            if isinstance(a, dict)]
        row["code"] = _extract_code(row["subject"] + " "
                                    + row["text_body"])
        return {"ok": True, "action": "message", "provider": name,
                "address": address, "message": row,
                "text": row["subject"] or "(no subject)",
                **_prov(name, home)}
    if not_found and len(not_found) == len(rungs):
        return _err("not_found",
                    f"no message {message_id!r} in {address} "
                    f"(checked {', '.join(not_found)})",
                    failures=failures)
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
    rungs, failures = _password_rungs(address, provider, transport)
    if not rungs:
        return _err("bad_input",
                    "cannot derive the owning rung; "
                    + "; ".join(failures), failures=failures)
    for name, base, home in rungs:
        try:
            token = _token(base, address, password, transport)
            # Ownership proof before any DELETE: the account
            # behind account_id must be this address's account.
            account = _request(
                "GET",
                f"{base}/accounts/"
                f"{urllib.parse.quote(account_id, safe='')}",
                token=token, transport=transport)
            if not isinstance(account, dict) or \
                    str(account.get("id") or "") != account_id or \
                    str(account.get("address") or "").lower() \
                    != address:
                return _err(
                    "refused",
                    f"account_id {account_id!r} does not belong "
                    f"to {address}; nothing was deleted")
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
    failures, rows, consulted = [], [], []
    for name in names:
        try:
            prov = (providers[name] if providers
                    else temp_sms.get_provider(name))
            if not prov.probe():
                failures.append(f"{name}: probe failed, skipped")
                continue
            numbers = prov.list_numbers(country=country,
                                        limit=limit)
        except Exception as exc:  # noqa: BLE001 - merge the rest
            failures.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
            continue
        consulted.append(name)
        if not numbers:
            failures.append(f"{name}: no numbers listed for {country}")
            continue
        for number in numbers:
            row = _number_row(number)
            row["provider"] = name  # listing provider, not a guess
            rows.append(row)
    if rows:
        # Freshest online first across every provider consulted;
        # offline numbers sink and are caveated in the text.
        rows.sort(key=lambda r: (r["online"],
                                 float(r["freshness"] or 0)),
                  reverse=True)
        seen, deduped = set(), []
        for row in rows:
            key = (row["provider"], row["number"])
            if key not in seen:
                seen.add(key)
                deduped.append(row)
        rows = deduped[:limit]
        offline = sum(1 for r in rows if not r["online"])
        caveat = (f"; {offline} listed offline — may not receive"
                  if offline else "")
        return {"ok": True, "action": "list", "country": country,
                "provider": rows[0]["provider"],
                "providers_consulted": consulted,
                "provider_failures": failures,
                "numbers": rows,
                "count": len(rows), "warning": _PUBLIC_WARNING,
                "text": (f"{len(rows)} public temp number(s) for "
                         f"{country} via "
                         f"{', '.join(consulted)} (freshest online "
                         "first) — public/shared, anyone can read "
                         f"their inboxes{caveat}"),
                **_prov(", ".join(consulted),
                        "https://simcodes.net")}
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
             "body_truncated": len(m.body or "") > 1000,
             "received": m.received,
             # Provider-extracted code kept only with context.
             "code": (m.code if m.code
                      and _extract_code(m.body or "") == m.code
                      else _extract_code(m.body or "")),
             "public": True, "warning": _PUBLIC_WARNING}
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

        homes = {"simcodes": "https://simcodes.net",
                 "7sim": "https://7sim.net"}
        return {"ok": True, "action": "providers",
                "providers": sorted(temp_sms.PROVIDERS),
                "provider_rows": [
                    {"provider": name,
                     "source_url": homes.get(name, ""),
                     "public": True, "warning": _PUBLIC_WARNING}
                    for name in sorted(temp_sms.PROVIDERS)],
                "warning": _PUBLIC_WARNING,
                "text": ("temp-number providers: "
                         + ", ".join(sorted(temp_sms.PROVIDERS))
                         + " — all public/shared numbers"),
                **_prov("Devon accounts.temp_sms provider registry",
                        "https://simcodes.net")}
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
            "provider": "str — mail.tm|mail.gw (default: derived "
                       "from address domain; password sent "
                       "to the owning rung only)",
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


# --- Wave-112 query composition -------------------------------------
# One query surface over both halves of this organ, composed the way
# waves 83-111 composed the other parity departments: paged
# domains/inbox/numbers/SMS/providers, no-network status/home,
# validation before any network, error kinds preserved from the
# rungs (bad_input/refused/not_found) vs upstream, provenance and
# the public-number warning carried through, plain-words rendering
# for TG/WA parity. The create password is returned once in the
# result dict (as before) and never rendered by the formatter.

TEMPCOMMS_QUERY_ACTIONS = (
    "mail-domains", "mail-create", "mail-inbox", "mail-message",
    "mail-delete", "number-list", "number-inbox", "providers",
    "status", "home")
_MAIL_PROVIDERS = tuple(r[0] for r in _MAIL_RUNGS)
_SOURCE = ("mail.tm -> mail.gw (keyless Hydra, receive-only); "
           "temp numbers via accounts.temp_sms (simcodes, 7sim), "
           "public/shared")


def _qerr(message, kind="bad_input"):
    return {"ok": False, "error": message, "error_kind": kind}


def _qint(name, value):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def _qpage(rows, limit, offset, total=None):
    page = rows[offset:offset + limit]
    known = len(rows) if total is None else total
    return page, {"count": len(page), "total": known,
                  "has_more": offset + len(page) < known,
                  "limit": limit, "offset": offset}


class _TempCommsService:
    """Default adapter over this module's own rungs (injectable)."""

    def domains(self):
        return tempmail_domains()

    def create(self, provider):
        return tempmail_create(provider)

    def mail_inbox(self, address, password, provider, limit):
        return tempmail_inbox(address, password, provider, limit)

    def mail_message(self, address, password, message_id, provider):
        return tempmail_message(address, password, message_id,
                                provider)

    def mail_delete(self, address, password, account_id, provider):
        return tempmail_delete(address, password, account_id,
                               provider)

    def numbers(self, country, provider, limit):
        return tempnumber_list(country, provider, limit)

    def sms_inbox(self, number, provider, inbox_id, country, limit):
        return tempnumber_inbox(number, provider or "simcodes",
                                inbox_id, country, limit)

    def providers(self):
        return tempnumber("providers")


def _unwrap(out, action):
    if not out.get("ok"):
        kind = str(out.get("error_kind") or "upstream")
        if kind == "rung_failed":
            kind = "upstream"
        return _qerr(str(out.get("error") or "temp-comms rung "
                         "failed"), kind=kind)
    result = {k: v for k, v in out.items()
              if k not in ("ok", "action")}
    return {"ok": True, "action": action, **result}


def tempcomms_query(action="status", *, address="", password="",
                    provider="", message_id="", account_id="",
                    country="us", number="", inbox_id="",
                    limit=10, offset=0, service=None):
    """Compose temp mail + temp numbers. ``service`` injectable."""
    action = str(action or "").strip().lower()
    if action not in TEMPCOMMS_QUERY_ACTIONS:
        return _qerr(f"unknown action {action!r} — one of "
                     f"{', '.join(TEMPCOMMS_QUERY_ACTIONS)}")
    try:
        limit = _qint("limit", limit)
        offset = _qint("offset", offset)
    except ValueError as exc:
        return _qerr(str(exc))
    if not 1 <= limit <= 30 or offset < 0:
        return _qerr("limit must be 1..30 and offset >= 0")
    provider = str(provider or "").strip().lower()
    address = str(address or "").strip().lower()
    country = str(country or "us").strip().lower()
    number = str(number or "").strip()

    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(TEMPCOMMS_QUERY_ACTIONS),
                "mail_providers": list(_MAIL_PROVIDERS),
                "receive_only": True, "warning": _PUBLIC_WARNING,
                "source": _SOURCE}
    # Validation before any network.
    if action.startswith("mail-") and provider \
            and provider not in _MAIL_PROVIDERS:
        return _qerr(f"unknown mail provider {provider!r}; "
                     f"providers are {list(_MAIL_PROVIDERS)}")
    if action in ("mail-inbox", "mail-message", "mail-delete"):
        if not _ADDRESS.match(address):
            return _qerr("address must be an email address")
        if not password:
            return _qerr("password is required — shown once at "
                         "creation, never stored by Devon")
    if action == "mail-message" and not str(message_id).strip():
        return _qerr("message_id is required (from mail-inbox)")
    if action == "number-list" and not re.fullmatch(r"[a-z]{2}",
                                                    country):
        return _qerr("country must be a 2-letter code")
    if action == "number-inbox" and not re.fullmatch(
            r"\+?\d[\d\s-]{5,18}", number):
        return _qerr("number must be a phone number")

    svc = service if service is not None else _TempCommsService()
    fetch = offset + limit + 1  # one probe row: honest has_more
    if action == "providers":
        out = _unwrap(svc.providers(), action)
        if not out["ok"]:
            return out
        rows = out.pop("provider_rows", [])
        page, meta = _qpage(rows, limit, offset)
        return {**out, "providers": page, **meta}
    if action == "mail-domains":
        out = _unwrap(svc.domains(), action)
        if not out["ok"]:
            return out
        rows = [{"provider": r["provider"], "domain": d}
                for r in out.get("rungs", [])
                for d in r.get("domains", [])]
        page, meta = _qpage(rows, limit, offset)
        return {**out, "domains": page, **meta}
    if action == "mail-create":
        return _unwrap(svc.create(provider), action)
    if action == "mail-inbox":
        out = _unwrap(svc.mail_inbox(address, password, provider,
                                     fetch), action)
        if not out["ok"]:
            return out
        rows = out.pop("messages", [])
        total = out.pop("total_items", len(rows))
        out.pop("truncated", None)
        page, meta = _qpage(rows, limit, offset, total=total)
        return {**out, "messages": page, **meta}
    if action == "mail-message":
        return _unwrap(svc.mail_message(address, password,
                                        str(message_id).strip(),
                                        provider), action)
    if action == "mail-delete":
        return _unwrap(svc.mail_delete(address, password,
                                       account_id, provider),
                       action)
    if action == "number-list":
        out = _unwrap(svc.numbers(country, provider, fetch), action)
        if not out["ok"]:
            return out
        rows = out.pop("numbers", [])
        page, meta = _qpage(rows, limit, offset)
        return {**out, "numbers": page, **meta,
                "total_is_floor": meta["has_more"]}
    out = _unwrap(svc.sms_inbox(number, provider, inbox_id,
                                country, fetch), action)
    if not out["ok"]:
        return out
    rows = out.pop("messages", [])
    page, meta = _qpage(rows, limit, offset)
    return {**out, "messages": page, **meta,
            "total_is_floor": meta["has_more"]}


def format_tempcomms_query(out):
    """Plain-words rendering, same on TG and WA. Never prints the
    create password."""
    if not out.get("ok"):
        return str(out.get("error") or "that didn't work")
    action = out.get("action")
    if action == "mail-create":
        return (f"temp inbox ready: {out.get('address')} "
                f"(via {out.get('provider')}, receive-only)\n"
                "password shown once in the result — keep it "
                "secret, Devon does not store it")
    if action == "mail-domains":
        return "\n".join(f"{d['domain']} ({d['provider']})"
                         for d in out.get("domains", [])) \
            or "no active temp-mail domains right now"
    if action == "mail-inbox":
        lines = [f"{out.get('count', 0)} of {out.get('total', 0)} "
                 f"message(s) in {out.get('address')}"]
        lines += [f"  {m.get('subject') or '(no subject)'} — "
                  f"{m.get('from') or m.get('sender') or ''}"
                  for m in out.get("messages", [])]
        return "\n".join(lines)
    if action == "number-list":
        lines = [f"{n.get('number')} ({n.get('provider')}, "
                 f"{'online' if n.get('online') else 'offline'})"
                 for n in out.get("numbers", [])]
        lines.append(_PUBLIC_WARNING)
        return "\n".join(lines)
    if action == "number-inbox":
        lines = [f"{m.get('sender')}: {m.get('body', '')[:120]}"
                 + (f" [code {m['code']}]" if m.get("code")
                    else "")
                 for m in out.get("messages", [])]
        lines.append(_PUBLIC_WARNING)
        return "\n".join(lines)
    if action == "providers":
        return "\n".join(f"{p['provider']} — public/shared"
                         for p in out.get("providers", []))
    return (f"Temp comms: {', '.join(out.get('actions', []))} — "
            f"{out.get('source', '')}")
