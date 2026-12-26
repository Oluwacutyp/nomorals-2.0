"""Partial-parity organs (Wave-1 surface + formats, Devon-native).

Two tools close the surface-parity (15) and formats (13) partial
rows from the Wave-0 pakidev mapping, as Devon capability — no
third-party API key surface is issued or wrapped:

``surface_utilities`` — age, apps search, dev transforms, GitHub
(user/repo, two variants), npm, PyPI, password generate/check,
random, roman numerals, stats, status, timezone, tools catalog,
usage. Plain words: "how old is someone born 2000-01-15", "look up
the npm package react", "generate a strong password", "convert 2026
to roman numerals", "what time is it in Lagos".

``format_studio`` — voice clone, TTS, voices, AI video, APK
inspect, color, image, maker, PDF, screenrecord, screenshot,
emoji, fancytext. Plain words: "convert #ff8800 to rgb", "make
this text fancy", "find a fire emoji", "inspect this PDF".
Local deterministic formats run here; provision-dependent rungs
(clone/TTS/video/capture) name exactly what is missing instead of
faking output. Network rows carry provenance (source, canonical
URL, retrieved_at) and identity is verified against the request.
"""

from __future__ import annotations

import base64
import binascii
import colorsys
import datetime
import hashlib
import html
import io
import json
import math
import os
import platform
import re
import secrets
import shutil
import string
import struct
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = ["register", "surface_utilities", "format_studio",
           "SURFACE_ROWS", "FORMAT_ROWS"]

_UA = "nomorals-devon-partial-parity/1.0"
_TIMEOUT = 15
_FETCH_CAP = 2_000_000
_MAX_PIXELS = 40_000_000
_MAX_DIMENSION = 20_000
_TEXT_CAP = 200_000
_PDF_DICT_DEPTH_CAP = 100
#: Bounds on the structural page-count scan: a payload inside
#: the 8MB base64 cap can still carry ~250k minimal indirect
#: objects, and retaining/scanning all of them cost ~150MB
#: RSS / seconds of CPU. Refuse by name past these caps
#: instead of retaining every object dict.
_PDF_OBJECT_CAP = 20_000
_PDF_DICT_CAP = 50_000
_PDF_RETAINED_CAP = 4_096
#: Total-work budgets: count caps alone do not bound CPU --
#: token/name soup with no obj/<< tokens never trips them,
#: and both scanner passes then walk ~6MB byte-at-a-time
#: (measured 17s). The page-count pass refuses by name past
#: its step cap; the text-preview pass stops and labels the
#: preview truncated. 200k steps still admits the full
#: 20k-object / 50k-dict envelope above.
_PDF_SCAN_STEP_CAP = 200_000
_PDF_TEXT_STEP_CAP = 200_000
_PDF_LITERAL_TOKEN_CAP = 100_000
_EMOJI_QUERY_CAP = 200
#: Network rungs may only ever talk to these hosts, over https,
#: with no credentials in the URL.
_ALLOWED_HOSTS = {"api.github.com", "registry.npmjs.org", "pypi.org"}

SURFACE_ROWS = (
    "age", "apps search", "dev2", "github", "github2", "npm",
    "pypi", "password", "random", "roman", "stats", "status",
    "timezone", "tools catalog", "usage",
)
FORMAT_ROWS = (
    "clone", "tts2", "voices", "aivideo", "apk download", "color",
    "image", "maker", "pdf", "screenrecord", "screenshot",
    "emoji", "fancytext",
)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _ok(action: str, text: str, **extra: Any) -> dict[str, Any]:
    return {"ok": True, "action": action, "text": text, **extra}


def _sanitize(message: str) -> str:
    """Strip host filesystem paths from rung/error text."""
    return re.sub(r"(?:/[A-Za-z0-9._-]+)+", "<path>", str(message))


def _str_param(value: Any, name: str) -> str | dict[str, Any]:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _err("bad_input", f"{name} must be a string")
    if isinstance(value, float) and not math.isfinite(value):
        return _err("bad_input", f"{name} must be a finite number")
    return str(value)


def _coerce_int(value: Any, name: str,
                default: int) -> int | dict[str, Any]:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return _err("bad_input", f"{name} must be an integer")
    if isinstance(value, float) and not value.is_integer():
        return _err("bad_input", f"{name} must be an integer")
    if isinstance(value, str) and len(value.strip()) > 18:
        return _err("bad_input", f"{name} integer is too large")
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return _err("bad_input", f"{name} must be an integer")


def _rung_url_ok(parsed: urllib.parse.ParseResult) -> bool:
    """Allowlisted https rung URL: exact host, no credentials,
    and the port pinned to the https default (None/443) — a
    nonstandard port on an allowlisted host is a different
    service and is refused."""
    try:
        port = parsed.port
    except ValueError:
        return False
    return (parsed.scheme == "https"
            and parsed.hostname in _ALLOWED_HOSTS
            and not parsed.username and not parsed.password
            and port in (None, 443))


class _AllowlistRedirectHandler(
        urllib.request.HTTPRedirectHandler):
    """Re-validate every redirect hop against the allowlist.

    urlopen follows redirects by default, so checking only the
    initial URL let an allowlisted host bounce the rung to any
    host. A hop off the allowlist (or to http, or carrying
    credentials) is refused, never followed.
    """

    def redirect_request(self, req, fp, code, msg, headers,
                         newurl):  # type: ignore[no-untyped-def]
        parsed = urllib.parse.urlparse(newurl)
        if not _rung_url_ok(parsed):
            raise urllib.error.URLError(
                "redirect off the rung allowlist refused: "
                f"{parsed.hostname}")
        return super().redirect_request(
            req, fp, code, msg, headers, newurl)


def _fetch_json(url: str, fetcher: Any = None) -> dict[str, Any]:
    """One allowlisted https JSON rung; failures are named."""
    parsed = urllib.parse.urlparse(url)
    if parsed.username or parsed.password:
        return _err("refused", "credential-bearing rung URL refused")
    if not _rung_url_ok(parsed):
        return _err("refused", f"rung host not allowlisted: {url}")
    try:
        if fetcher is not None:
            data = fetcher(url)
        else:
            request = urllib.request.Request(
                url, headers={"User-Agent": _UA,
                              "Accept": "application/json"})
            opener = urllib.request.build_opener(
                _AllowlistRedirectHandler())
            with opener.open(
                    request, timeout=_TIMEOUT) as response:
                raw = response.read(_FETCH_CAP + 1)
                if len(raw) > _FETCH_CAP:
                    return _err(
                        "rung_failed",
                        f"{parsed.hostname} payload over the "
                        f"{_FETCH_CAP}-byte cap, refused unread")
                data = json.loads(raw.decode("utf-8", "replace"))
    except Exception as exc:  # rung down is named, never faked
        return _err("rung_failed",
                    _sanitize(f"{parsed.hostname} rung failed: "
                              f"{type(exc).__name__}: {exc}")[:300])
    try:
        if len(json.dumps(data)) > _FETCH_CAP:
            return _err("rung_failed",
                        f"{parsed.hostname} payload over the "
                        f"{_FETCH_CAP}-byte cap, refused")
    except (TypeError, ValueError, RecursionError):
        return _err("rung_failed",
                    f"{parsed.hostname} returned unserializable data")
    if not isinstance(data, dict):
        return _err("rung_failed",
                    f"{parsed.hostname} returned a non-object payload")
    return {"ok": True, "data": data, "source_url": url,
            "retrieved_at": _now()}


def _provenance(row: dict[str, Any], source: str) -> dict[str, Any]:
    return {"source": source, "source_url": row["source_url"],
            "retrieved_at": row["retrieved_at"]}


# ---------------------------------------------------------------------------
# surface_utilities
# ---------------------------------------------------------------------------

def _age(query: str, text: str) -> dict[str, Any]:
    try:
        born = datetime.date.fromisoformat((query or "").strip())
        on = (datetime.date.fromisoformat(text.strip())
              if text.strip() else datetime.date.today())
    except ValueError:
        return _err("bad_input",
                    "age needs query=YYYY-MM-DD birth date and "
                    "optional text=YYYY-MM-DD on-date")
    if born > on:
        return _err("bad_input", "birth date is after the on-date")
    # Leap-day convention, stated once: a 29 Feb birthday is
    # observed on 28 Feb in non-leap years, for both legs.
    def _anniv(year: int) -> datetime.date:
        try:
            return born.replace(year=year)
        except ValueError:
            return born.replace(year=year, day=28)
    years = on.year - born.year - (on < _anniv(on.year))
    anniversary = _anniv(born.year + years)
    rest = (on - anniversary).days
    return _ok("age",
               f"{years} years, {rest} days old on {on.isoformat()}",
               years=years, days_since_birthday=rest,
               total_days=(on - born).days, born=born.isoformat(),
               on=on.isoformat())


def _apps(query: str, limit: int) -> dict[str, Any]:
    needle = (query or "").strip().lower()
    # Plain name fragment only: a slash would turn shutil.which
    # into an arbitrary-path existence oracle, and a 1-2 char
    # fragment enumerates the whole host inventory.
    if not re.fullmatch(r"[a-z0-9][a-z0-9._+-]{2,63}", needle):
        return _err("bad_input",
                    "apps needs query=<plain name fragment, "
                    "3-64 chars, no path separators>")
    rows: list[dict[str, Any]] = []
    try:
        from importlib import metadata
        for dist in metadata.distributions():
            name = str(dist.metadata.get("Name") or "")
            if needle in name.lower():
                rows.append({"name": name,
                             "version": str(dist.version or ""),
                             "kind": "python-distribution",
                             "source": "local importlib.metadata"})
    except Exception as exc:
        return _err("rung_failed",
                    _sanitize("installed-apps rung failed: "
                              f"{exc}")[:300])
    exe = shutil.which(needle)
    if exe:
        # Presence only: the host path is never disclosed.
        rows.append({"name": needle, "kind": "executable",
                     "source": "local PATH"})
    rows.sort(key=lambda r: r["name"].lower())
    total = len(rows)
    rows = rows[:limit]
    return _ok("apps",
               f"{len(rows)} installed app/package match(es) for "
               f"{needle!r} on this Devon host (local inventory, "
               "not a store catalog)",
               apps=rows, total=total,
               truncated=total > len(rows), retrieved_at=_now())


def _dev(query: str, text: str) -> dict[str, Any]:
    op = (query or "hash").strip().lower()
    raw = text or ""
    if len(raw) > _TEXT_CAP:
        return _err("bad_input",
                    f"dev input over {_TEXT_CAP}-char cap")
    if op == "hash":
        if not raw:
            return _err("bad_input", "dev hash needs text=")
        return _ok("dev", "sha256/sha1/md5 of the text",
                   sha256=hashlib.sha256(raw.encode()).hexdigest(),
                   sha1=hashlib.sha1(raw.encode()).hexdigest(),
                   md5=hashlib.md5(raw.encode()).hexdigest())
    if op == "base64":
        return _ok("dev", "base64 of the text",
                   base64=base64.b64encode(raw.encode()).decode())
    if op == "base64-decode":
        try:
            decoded = base64.b64decode(raw, validate=True)
            return _ok("dev", "base64 decoded",
                       decoded=decoded.decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return _err("bad_input", "text is not valid base64 UTF-8")
    if op == "url":
        return _ok("dev", "URL encode/decode",
                   encoded=urllib.parse.quote(raw, safe=""),
                   decoded=urllib.parse.unquote(raw))
    if op == "json":
        if len(raw) > 200_000:
            return _err("bad_input", "dev json input over 200k cap")
        depth = peak = 0
        in_str = escaped = False
        for char in raw:
            if in_str:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_str = False
            elif char == '"':
                in_str = True
            elif char in "[{":
                depth += 1
                peak = max(peak, depth)
            elif char in "]}":
                depth -= 1
        if peak > 100:
            return _err("bad_input",
                        "dev json nesting over depth 100 refused")
        try:
            def _reject_const(name: str) -> Any:
                raise ValueError(f"{name} is not valid JSON")
            parsed = json.loads(raw, parse_constant=_reject_const)
        except (ValueError, RecursionError) as exc:
            return _err("bad_input",
                        _sanitize(f"invalid JSON: {exc}")[:300])
        return _ok("dev", "valid JSON, pretty-printed",
                   pretty=json.dumps(parsed, indent=2, sort_keys=True),
                   type=type(parsed).__name__)
    return _err("bad_input",
                "dev query must be hash|base64|base64-decode|url|json")


def _github(query: str, variant: str,
            fetcher: Any) -> dict[str, Any]:
    target = (query or "").strip().strip("/")
    _seg = r"[A-Za-z0-9](?:[A-Za-z0-9_-]|\.(?=[A-Za-z0-9]))*"
    if not re.fullmatch(_seg + r"(/" + _seg + r")?", target):
        return _err("bad_input",
                    "github needs query=<user> or <owner>/<repo>")
    var = (variant or "1").strip().lower()
    if var not in ("1", "2", "info"):
        return _err("bad_input", "github variant must be 1|2|info")
    if "/" in target:
        url = f"https://api.github.com/repos/{target}"
    else:
        url = f"https://api.github.com/users/{target}"
    row = _fetch_json(url, fetcher)
    if not row.get("ok"):
        return row
    data = row["data"]
    identity = str(data.get("full_name") or data.get("login") or "")
    if identity.lower() != target.lower():
        return _err("rung_failed",
                    f"github identity mismatch: asked {target!r}, "
                    f"rung returned {identity!r}")
    html_url = data.get("html_url")
    _hp = urllib.parse.urlparse(html_url) if isinstance(
        html_url, str) else None
    if not (_hp and _hp.scheme == "https"
            and _hp.hostname == "github.com"
            and not _hp.username and not _hp.password):
        html_url = None
    out: dict[str, Any] = {
        "identity": identity,
        "html_url": html_url,
        "description": data.get("description") or data.get("bio"),
        **_provenance(row, "GitHub public API (keyless)"),
    }
    if "/" in target:
        out.update(stars=data.get("stargazers_count"),
                   forks=data.get("forks_count"),
                   language=data.get("language"),
                   open_issues=data.get("open_issues_count"))
    else:
        out.update(public_repos=data.get("public_repos"),
                   followers=data.get("followers"),
                   following=data.get("following"))
    if var == "2":  # second variant: the activity/depth view
        out["variant"] = "2 (depth)"
        out.update(created_at=data.get("created_at"),
                   updated_at=data.get("updated_at"),
                   pushed_at=data.get("pushed_at"))
    return _ok("github", f"GitHub {identity}", **out)


def _npm(query: str, fetcher: Any) -> dict[str, Any]:
    name = (query or "").strip().lower()
    _seg = r"[a-z0-9](?:[a-z0-9_-]|\.(?=[a-z0-9]))*"
    if not re.fullmatch(r"(@" + _seg + r"/)?" + _seg, name):
        return _err("bad_input", "npm needs query=<package name>")
    # Live proof 2026-12-25: the full packument for a popular
    # package (react, @types/node) exceeds the 2MB fetch cap, so
    # the rung failed for exactly the packages people ask about.
    # The /latest version document is ~2KB and carries
    # name/version/description/license.
    url = ("https://registry.npmjs.org/"
           + urllib.parse.quote(name, safe="@") + "/latest")
    row = _fetch_json(url, fetcher)
    if not row.get("ok"):
        return row
    data = row["data"]
    if str(data.get("name") or "").lower() != name:
        return _err("rung_failed",
                    f"npm identity mismatch: asked {name!r}, rung "
                    f"returned {data.get('name')!r}")
    latest = str(data.get("version")
                 or (data.get("dist-tags") or {}).get("latest")
                 or "")
    return _ok("npm", f"npm {name} latest {latest or 'unknown'}",
               name=name, latest=latest or None,
               description=data.get("description"),
               license=data.get("license"),
               **_provenance(row, "npm registry (keyless)"))


def _pypi(query: str, fetcher: Any) -> dict[str, Any]:
    name = (query or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9_-]|\.(?=[a-z0-9]))*",
                        name):
        return _err("bad_input", "pypi needs query=<package name>")
    url = f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json"
    row = _fetch_json(url, fetcher)
    if not row.get("ok"):
        return row
    info = row["data"].get("info")
    if not isinstance(info, dict):
        return _err("rung_failed", "pypi payload has no info object")
    if str(info.get("name") or "").lower().replace(
            "_", "-") != name.replace("_", "-"):
        return _err("rung_failed",
                    f"pypi identity mismatch: asked {name!r}, rung "
                    f"returned {info.get('name')!r}")
    return _ok("pypi",
               f"PyPI {info.get('name')} {info.get('version')}",
               name=info.get("name"), version=info.get("version"),
               summary=info.get("summary"),
               requires_python=info.get("requires_python"),
               payload_note=("full PyPI project document; "
                             "very large projects can exceed "
                             "the 2MB fetch cap and then fail "
                             "named rung_failed, never "
                             "truncated silently"),
               **_provenance(row, "PyPI JSON API (keyless)"))


def _password(query: str, text: str, value: Any) -> dict[str, Any]:
    mode = (query or "generate").strip().lower()
    if mode == "generate":
        length = _coerce_int(value, "value (length)", 20)
        if isinstance(length, dict):
            return length
        if not 8 <= length <= 128:
            return _err("bad_input", "password length must be 8-128")
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*_-"
        made = "".join(secrets.choice(alphabet)
                       for _ in range(length))
        entropy = round(length * math.log2(len(alphabet)), 1)
        return _ok("password",
                   "generated password (shown once, never stored)",
                   password=made, length=length,
                   entropy_bits=entropy,
                   note="shown once, never stored; save it in a "
                   "password manager now")
    if mode == "check":
        candidate = text or ""
        if not candidate:
            return _err("bad_input",
                        "password check needs text= (body only, "
                        "never a query string)")
        if len(candidate) > 1024:
            return _err("bad_input",
                        "password candidate over the 1024-char "
                        "cap, refused unchecked")
        classes = sum(bool(re.search(p, candidate)) for p in
                      (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
        pool = sum((26, 26, 10, 32)[i] for i, p in enumerate(
            (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
            if re.search(p, candidate))
        raw_entropy = len(candidate) * math.log2(pool or 1)
        notes = []
        unique = len(set(candidate))
        if unique < len(candidate):
            # Repetition carries no new entropy per repeat.
            raw_entropy *= unique / len(candidate)
            notes.append("repeated characters discounted")
        lowered = candidate.lower()
        common = ("password", "qwerty", "letmein", "admin",
                  "welcome", "123456", "abcdef", "iloveyou",
                  "monkey", "dragon", "football", "sunshine")
        hits = sum(lowered.count(word) for word in common)
        if hits:
            raw_entropy = max(0.0, raw_entropy - 35 * hits)
            notes.append("common word/sequence discounted")
        # Ordered sequences (abcd, 5678, qwerty rows, reversed
        # too) are guessed as units, not per character.
        rows = ("abcdefghijklmnopqrstuvwxyz", "0123456789",
                "qwertyuiop", "asdfghjkl", "zxcvbnm")
        seq_discount = 0
        for row in rows:
            pos = {ch: i for i, ch in enumerate(row)}
            i = 0
            while i < len(lowered):
                if lowered[i] not in pos:
                    i += 1
                    continue
                step = 0
                j = i + 1
                while j < len(lowered) and lowered[j] in pos:
                    delta = pos[lowered[j]] - pos[lowered[j - 1]]
                    if delta not in (1, -1) or (step
                                                and delta != step):
                        break
                    step = delta
                    j += 1
                if j - i >= 4:
                    seq_discount += (j - i - 3) * 8
                    i = j
                else:
                    i += 1
        if seq_discount:
            raw_entropy = max(0.0, raw_entropy - seq_discount)
            notes.append("ordered/keyboard sequences discounted")
        run_discount = sum((len(m.group(0)) - 2) * 4 for m in
                           re.finditer(r"(.)\1{2,}", candidate,
                                       flags=re.S))
        if run_discount:
            raw_entropy = max(0.0, raw_entropy - run_discount)
            notes.append("character runs discounted")
        entropy = round(raw_entropy, 1)
        verdict = ("strong" if entropy >= 80 else
                   "fair" if entropy >= 50 else "weak")
        # The candidate itself is never echoed back.
        return _ok("password", f"password strength: {verdict}",
                   length=len(candidate), classes=classes,
                   entropy_bits=entropy, verdict=verdict,
                   entropy_model="pool-size with repetition/"
                   "commonness discounts (estimate, not a "
                   "crack-time guarantee)",
                   notes=notes,
                   note="candidate was not echoed or stored")
    return _err("bad_input", "password query must be generate|check")


def _random(query: str, text: str, value: Any) -> dict[str, Any]:
    mode = (query or "int").strip().lower()
    if mode == "int":
        high = _coerce_int(value, "value (max)", 100)
        if isinstance(high, dict):
            return high
        if high < 1 or high > 10**12:
            return _err("bad_input", "random max must be 1..10^12")
        return _ok("random", f"random integer 1..{high}",
                   value=secrets.randbelow(high) + 1, max=high)
    if mode == "choice":
        if len(text or "") > _TEXT_CAP:
            return _err("bad_input",
                        f"random choice input over "
                        f"{_TEXT_CAP}-char cap")
        options = [o.strip() for o in (text or "").split(",")
                   if o.strip()]
        if len(options) > 1000:
            return _err("bad_input",
                        "random choice over 1000 options")
        if len(options) < 2:
            return _err("bad_input",
                        "random choice needs text=a,b,c (2+ options)")
        return _ok("random", "random choice",
                   value=secrets.choice(options), options=options)
    if mode == "uuid":
        return _ok("random", "random UUID4", value=str(uuid.uuid4()))
    if mode == "hex":
        count = _coerce_int(value, "value (bytes)", 16)
        if isinstance(count, dict):
            return count
        if not 1 <= count <= 64:
            return _err("bad_input", "random hex bytes must be 1-64")
        return _ok("random", "random hex token",
                   value=secrets.token_hex(count))
    return _err("bad_input",
                "random query must be int|choice|uuid|hex")


_ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
          (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
          (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def _roman(query: str) -> dict[str, Any]:
    raw = (query or "").strip()
    if len(raw) > 18:
        return _err("bad_input", "roman input too long")
    if raw.isascii() and raw.isdigit():
        number = int(raw)
        if not 1 <= number <= 3999:
            return _err("bad_input", "roman range is 1-3999")
        out, rest = "", number
        for amount, glyph in _ROMAN:
            while rest >= amount:
                out += glyph
                rest -= amount
        return _ok("roman", f"{number} = {out}",
                   number=number, roman=out)
    upper = raw.upper()
    if not re.fullmatch(r"M{0,3}(CM|CD|D?C{0,3})"
                        r"(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", upper) \
            or not upper:
        return _err("bad_input",
                    "roman needs query=<1-3999 or a roman numeral>")
    values = {glyph: amount for amount, glyph in _ROMAN
              if len(glyph) == 1}
    total, previous = 0, 0
    for glyph in reversed(upper):
        amount = values[glyph]
        total += -amount if amount < previous else amount
        previous = max(previous, amount)
    return _ok("roman", f"{upper} = {total}",
               number=total, roman=upper)


def _timezone(query: str, text: str, value: Any) -> dict[str, Any]:
    zone_name = (query or "UTC").strip()
    if len(zone_name) > 100:
        return _err("bad_input", "timezone name too long")
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError):
        return _err("bad_input",
                    f"unknown timezone {zone_name!r} "
                    "(use an IANA name like Africa/Lagos)")
    if text.strip():
        try:
            moment = datetime.datetime.fromisoformat(
                text.strip().replace("Z", "+00:00"))
        except ValueError:
            return _err("bad_input",
                        "timezone text must be an ISO datetime")
        assumed_utc = moment.tzinfo is None
        if assumed_utc:
            moment = moment.replace(tzinfo=datetime.UTC)
        converted = moment.astimezone(zone)
        return _ok("timezone",
                   f"{text.strip()} is {converted.isoformat()} "
                   f"in {zone_name}",
                   timezone=zone_name, assumed_utc=assumed_utc,
                   converted=converted.isoformat(),
                   utc_offset=str(converted.utcoffset()))
    now = datetime.datetime.now(zone)
    return _ok("timezone",
               f"now in {zone_name}: {now.isoformat()}",
               timezone=zone_name, now=now.isoformat(),
               utc_offset=str(now.utcoffset()))


def _self_rows(action: str) -> dict[str, Any]:
    if action == "catalog":
        return _ok("catalog",
                   "Devon partial-parity catalog: "
                   f"{len(SURFACE_ROWS)} surface rows, "
                   f"{len(FORMAT_ROWS)} format rows",
                   surface_rows=list(SURFACE_ROWS),
                   format_rows=list(FORMAT_ROWS),
                   tools=["surface_utilities", "format_studio"],
                   retrieved_at=_now())
    if action == "status":
        return _ok("status", "Devon partial-parity organ is up",
                   python=platform.python_version(),
                   platform=platform.system(),
                   retrieved_at=_now())
    if action == "stats":
        return _ok("stats", "Devon host + parity stats",
                   cpu_count=os.cpu_count(),
                   python=platform.python_version(),
                   surface_rows=len(SURFACE_ROWS),
                   format_rows=len(FORMAT_ROWS),
                   retrieved_at=_now())
    # usage
    usage: dict[str, Any] = {"retrieved_at": _now()}
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # ru_maxrss is KiB on Linux, bytes on macOS — label the unit
        # honestly instead of dressing one as the other.
        usage["max_rss_raw"] = rss
        usage["max_rss_unit"] = ("KiB" if sys.platform.startswith(
            "linux") else "bytes (platform-defined)")
    except Exception:
        usage["max_rss_raw"] = None
    return _ok("usage", "Devon process usage (this organ's process)",
               **usage)


def surface_utilities(action: str = "catalog", query: str = "",
                      text: str = "", value: str = "",
                      variant: str = "", limit: int = 10,
                      fetcher: Any = None) -> dict[str, Any]:
    coerced = {}
    for _name, _val in (("action", action), ("query", query),
                        ("text", text), ("value", value),
                        ("variant", variant)):
        _got = _str_param(_val, _name)
        if isinstance(_got, dict):
            return _got
        coerced[_name] = _got
    action, query, text = (coerced["action"], coerced["query"],
                           coerced["text"])
    value, variant = coerced["value"], coerced["variant"]
    act = str(action or "catalog").strip().lower()
    limit_i = _coerce_int(limit, "limit", 10)
    if isinstance(limit_i, dict):
        return limit_i
    limit_i = max(1, min(limit_i, 50))
    if act == "age":
        return _age(query, text)
    if act == "apps":
        return _apps(query, limit_i)
    if act == "dev":
        return _dev(query, text)
    if act == "github":
        return _github(query, variant, fetcher)
    if act == "npm":
        return _npm(query, fetcher)
    if act == "pypi":
        return _pypi(query, fetcher)
    if act == "password":
        return _password(query, text, value)
    if act == "random":
        return _random(query, text, value)
    if act == "roman":
        return _roman(query)
    if act == "timezone":
        return _timezone(query, text, value)
    if act in ("catalog", "status", "stats", "usage"):
        return _self_rows(act)
    return _err("bad_input",
                "action must be age|apps|dev|github|npm|pypi|"
                "password|random|roman|timezone|catalog|status|"
                "stats|usage")


# ---------------------------------------------------------------------------
# format_studio
# ---------------------------------------------------------------------------

def _b64_bytes(text: str, what: str) -> bytes | dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        return _err("bad_input", f"{what} needs text=<base64 bytes>")
    if len(raw) > 8_000_000:
        return _err("bad_input", f"{what} payload over the 8MB cap")
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return _err("bad_input", f"{what} text is not valid base64")


def _color(query: str) -> dict[str, Any]:
    raw = (query or "").strip().lower()
    match = re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", raw)
    rgb_match = re.fullmatch(
        r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", raw)
    if match:
        hexpart = match.group(1)
        if len(hexpart) == 3:
            hexpart = "".join(c * 2 for c in hexpart)
        red, green, blue = (int(hexpart[i:i + 2], 16)
                            for i in (0, 2, 4))
    elif rgb_match:
        red, green, blue = (int(rgb_match.group(i)) for i in (1, 2, 3))
        if max(red, green, blue) > 255:
            return _err("bad_input", "rgb channels must be 0-255")
    else:
        return _err("bad_input",
                    "color needs query=#rrggbb or rgb(r,g,b)")
    hue, light, sat = colorsys.rgb_to_hls(
        red / 255, green / 255, blue / 255)
    return _ok("color", f"#{red:02x}{green:02x}{blue:02x}",
               hex=f"#{red:02x}{green:02x}{blue:02x}",
               rgb=[red, green, blue],
               hsl=[round(hue * 360), round(sat * 100),
                    round(light * 100)])


_FANCY_MAPS = {
    "bold": (0x1D400, 0x1D41A, 0x1D7CE),
    "italic": (0x1D434, 0x1D44E, None),
    "mono": (0x1D670, 0x1D68A, 0x1D7F6),
    "script": (0x1D49C, 0x1D4B6, None),
    "fraktur": (0x1D504, 0x1D51E, None),
    "double": (0x1D538, 0x1D552, 0x1D7D8),
}
#: Codepoints the math alphabets skip (already in Letterlike).
_FANCY_EXCEPTIONS = {
    "script": {"B": "ℬ", "E": "ℰ", "F": "ℱ", "H": "ℋ", "I": "ℐ",
               "L": "ℒ", "M": "ℳ", "R": "ℛ", "e": "ℯ", "g": "ℊ",
               "o": "ℴ"},
    "fraktur": {"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"},
    "double": {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ",
               "R": "ℝ", "Z": "ℤ"},
    "italic": {"h": "ℎ"},
}


def _fancytext(query: str, text: str) -> dict[str, Any]:
    style = (query or "bold").strip().lower()
    if style not in _FANCY_MAPS:
        return _err("bad_input",
                    "fancytext query must be "
                    + "|".join(sorted(_FANCY_MAPS)))
    if not text:
        return _err("bad_input", "fancytext needs text=")
    if len(text) > _TEXT_CAP:
        return _err("bad_input",
                    f"fancytext input over {_TEXT_CAP}-char cap")
    upper, lower, digit = _FANCY_MAPS[style]
    exceptions = _FANCY_EXCEPTIONS.get(style, {})
    out = []
    for char in text:
        if char in exceptions:
            out.append(exceptions[char])
        elif "A" <= char <= "Z":
            out.append(chr(upper + ord(char) - 65))
        elif "a" <= char <= "z":
            out.append(chr(lower + ord(char) - 97))
        elif digit and char in string.digits:
            out.append(chr(digit + int(char)))
        else:
            out.append(char)
    styled = "".join(out)
    return _ok("fancytext", styled, style=style, styled=styled)


def _emoji(query: str, limit: int) -> dict[str, Any]:
    needle = (query or "").strip().lower()
    if not needle:
        return _err("bad_input", "emoji needs query=<name fragment>")
    if len(needle) > _EMOJI_QUERY_CAP:
        return _err("bad_input",
                    "emoji query over "
                    f"{_EMOJI_QUERY_CAP}-char cap")
    rows = []
    ranges = ((0x203C, 0x204A), (0x2122, 0x2123),
              (0x2139, 0x213A), (0x2194, 0x21AB),
              (0x231A, 0x23FB), (0x24C2, 0x24C3),
              (0x25AA, 0x27C0), (0x2934, 0x2936),
              (0x2B05, 0x2B56), (0x3030, 0x3031),
              (0x303D, 0x303E), (0x3297, 0x3298),
              (0x3299, 0x329A), (0x1F000, 0x1FB00))
    for low, high in ranges:
        for codepoint in range(low, high):
            char = chr(codepoint)
            name = unicodedata.name(char, "")
            if needle in name.lower():
                rows.append({"emoji": char, "name": name.title(),
                             "codepoint": f"U+{codepoint:04X}"})
    total = len(rows)
    rows = rows[:limit]
    return _ok("emoji", f"{len(rows)} of {total} emoji matching "
               f"{needle!r}",
               emoji=rows, total=total,
               truncated=total > len(rows),
               source="Unicode character database "
               "(local unicodedata)", retrieved_at=_now())


def _pdf(text: str) -> dict[str, Any]:
    data = _b64_bytes(text, "pdf")
    if isinstance(data, dict):
        return data
    header = re.match(rb"%PDF-(\d\.\d)(?![0-9])", data)
    if not header:
        return _err("bad_input", "payload is not a PDF (no "
                                 "%PDF-<digit>.<digit> header)")
    if b"%%EOF" not in data[-2048:]:
        return _err("bad_input", "PDF has no %%EOF trailer in "
                                 "the last 2048 bytes (truncated?)")
    version = header.group(1).decode("ascii")
    # Content-string scanner: literal strings with balanced
    # nested parens, hex strings, TJ arrays (a "]" inside a
    # string does not close the array), and Tj / TJ / ' / "
    # operators. A regex cannot do balanced parens, and the
    # old {1,1000} literal cap silently dropped long strings.
    _literal_token_re = re.compile(rb"\\.|[()]", re.S)

    def _literal_at(i: int) -> tuple[bytes, int, bool]:
        # Regex-token scan, not byte-at-a-time: a multi-MB
        # literal with no parens/escapes is one C-level pass.
        # Escape/paren tokens themselves are capped, so
        # paren/escape soup refuses by name instead of
        # walking millions of matches.
        depth, out, truncated = 1, bytearray(), False
        seg = i + 1
        tokens = 0

        def _take(chunk: bytes) -> None:
            nonlocal truncated
            if not chunk:
                return
            if len(out) >= 4000:
                truncated = True
                return
            room = 4000 - len(out)
            out.extend(chunk[:room])
            if len(chunk) > room:
                truncated = True

        for match in _literal_token_re.finditer(data, seg):
            tokens += 1
            if tokens > _PDF_LITERAL_TOKEN_CAP:
                raise ValueError(
                    "pdf literal string scan over "
                    f"{_PDF_LITERAL_TOKEN_CAP} token cap refused")
            # Span, not slice: copying a multi-MB plain
            # segment just to keep 4000 bytes is the cost
            # this scanner exists to avoid.
            if match.start() > seg:
                if len(out) >= 4000:
                    truncated = True
                else:
                    room = 4000 - len(out)
                    out.extend(data[seg:min(match.start(),
                                            seg + room)])
                    if match.start() - seg > room:
                        truncated = True
            token = match.group()
            seg = match.end()
            if token[:1] == b"\\":
                _take(token)
                continue
            if token == b"(":
                depth += 1
                _take(token)
                continue
            depth -= 1
            if not depth:
                return bytes(out), seg, truncated
            _take(token)
        if len(data) > seg:
            if len(out) >= 4000:
                truncated = True
            else:
                room = 4000 - len(out)
                out.extend(data[seg:seg + room])
                if len(data) - seg > room:
                    truncated = True
        return bytes(out), len(data), truncated

    def _hex_at(i: int) -> tuple[bytes, int, bool]:
        end = data.find(b">", i + 1)
        if end < 0:
            end = len(data)
        # Only the first chunk is digit-filtered: the preview
        # keeps 8000 digits, and filtering a multi-MB span
        # just to slice it is wasted work (labelled truncated
        # below when the span exceeds the kept digits).
        digits = re.sub(rb"[^0-9A-Fa-f]", b"",
                        data[i + 1:min(end, i + 16385)])
        if len(digits) % 2:
            digits += b"0"
        truncated = len(digits) > 8000 or end - i > 16385
        raw = bytes.fromhex(digits[:8000].decode("ascii"))
        # Re-escape so the shared unescape path is a no-op.
        raw = raw.replace(b"\\", b"\\\\")
        return raw, min(end + 1, len(data)), truncated

    def _page_count() -> tuple[int, int, int | None]:
        # Structural scanner, not a regex over raw bytes: a
        # regex counts "/Type /Page" inside literal strings,
        # comments and stream data as pages, and misses the
        # /Pages /Count tree total when page dicts omit the
        # optional /Type entry or hide in object streams.
        # Skip strings/comments/streams, decode #xx name
        # escapes, and track dict nesting so /Count binds to
        # its own /Type /Pages dict.
        whitespace = b"\x00\t\n\f\r "
        stack: list[dict[str, Any]] = []
        page_objects = 0
        declared: int | None = None
        # Only catalog/Pages-relevant dicts are retained (the
        # trailer-root resolution needs nothing else), and
        # retention itself is capped: an attacker can mint
        # relevant-looking dicts as cheaply as empty ones.
        objects: dict[tuple[int, int], dict[str, Any]] = {}
        dicts_seen = 0
        objects_seen = 0
        trailer_root: tuple[int, int] | None = None
        current_obj: tuple[int, int] | None = None
        prev_a = prev_b = b""
        steps = 0
        i = 0
        whitespace_re = re.compile(rb"[\x00\t\n\f\r ]+")
        name_re = re.compile(
            rb"/[^\x00\t\n\f\r ()<>\[\]{}/%]*")
        token_re = re.compile(
            rb"[^\x00\t\n\f\r ()<>\[\]{}/%]+")
        indirect_re = re.compile(rb"\s+\d+\s+R(?![A-Za-z])")

        def _value_done() -> None:
            if stack:
                stack[-1]["pending"] = None

        while i < len(data):
            byte = data[i:i + 1]
            if byte in whitespace:
                # Skip the whole run at C speed and off-budget:
                # whitespace soup must not cost a Python step
                # per byte, and legit object spacing must not
                # eat the token budget.
                i = whitespace_re.match(data, i).end()
                continue
            steps += 1
            if steps > _PDF_SCAN_STEP_CAP:
                raise ValueError(
                    "pdf page-count scan over "
                    f"{_PDF_SCAN_STEP_CAP} step cap refused "
                    "(token soup / oversized structure)")
            if byte == b"%":
                end = data.find(b"\n", i)
                i = len(data) if end < 0 else end + 1
                continue
            if byte == b"(":
                _, i, _cut = _literal_at(i)
                _value_done()
                continue
            if data[i:i + 2] == b"<<":
                dicts_seen += 1
                if dicts_seen > _PDF_DICT_CAP:
                    raise ValueError(
                        "pdf dict count over "
                        f"{_PDF_DICT_CAP} cap refused")
                if len(stack) >= _PDF_DICT_DEPTH_CAP:
                    raise ValueError(
                        "pdf dict nesting over depth "
                        f"{_PDF_DICT_DEPTH_CAP} refused")
                stack.append({"type": None, "count": None,
                              "pending": None, "ref": None,
                              "pages_ref": None,
                              "root_ref": None})
                i += 2
                continue
            if data[i:i + 2] == b">>":
                if stack:
                    ctx = stack.pop()
                    if ctx["type"] == "Page":
                        page_objects += 1
                    elif ctx["type"] == "Pages" and \
                            isinstance(ctx["count"], int) and \
                            ctx["count"] >= 0:
                        declared = max(declared or 0,
                                       ctx["count"])
                    if not stack and current_obj is not None and \
                            (ctx["pages_ref"] is not None or
                             ctx["type"] in ("Catalog", "Pages")):
                        if current_obj not in objects and \
                                len(objects) >= _PDF_RETAINED_CAP:
                            raise ValueError(
                                "pdf catalog/Pages dict count "
                                f"over {_PDF_RETAINED_CAP} cap "
                                "refused")
                        objects[current_obj] = ctx
                    if ctx["root_ref"] is not None:
                        trailer_root = ctx["root_ref"]
                _value_done()
                i += 2
                continue
            if byte == b"<":
                _, i, _cut = _hex_at(i)
                _value_done()
                continue
            if byte == b"/":
                end = name_re.match(data, i).end()
                if stack:
                    raw_name = data[i + 1:end]
                    # Names only bind inside a dict; outside
                    # one (name soup) decoding is pure cost.
                    name = (re.sub(
                        rb"#([0-9A-Fa-f]{2})",
                        lambda m: bytes([int(m.group(1), 16)]),
                        raw_name) if b"#" in raw_name
                        else raw_name).decode("latin-1")
                    pending = stack[-1]["pending"]
                    if pending is None:
                        stack[-1]["pending"] = name
                    else:
                        if pending == "Type":
                            stack[-1]["type"] = name
                        stack[-1]["pending"] = None
                i = end
                continue
            if byte in b"[]{}":
                _value_done()
                i += 1
                continue
            match = token_re.match(data, i)
            end = match.end() if match else i
            token = data[i:end]
            if token == b"stream" and \
                    data[end:end + 1] in (b"\r", b"\n"):
                stop = data.find(b"endstream", end)
                i = len(data) if stop < 0 else stop + 9
                _value_done()
                continue
            if token == b"obj":
                objects_seen += 1
                if objects_seen > _PDF_OBJECT_CAP:
                    raise ValueError(
                        "pdf indirect object count over "
                        f"{_PDF_OBJECT_CAP} cap refused")
            if token == b"obj" and prev_a:
                try:
                    current_obj = (int(prev_a), int(prev_b))
                except ValueError:
                    current_obj = None
            elif token == b"endobj":
                current_obj = None
            prev_a, prev_b = prev_b, token
            if stack and stack[-1]["pending"] in \
                    ("Pages", "Root"):
                ctx = stack[-1]
                ref = ctx["ref"]
                if token.isdigit() and ref is None:
                    ctx["ref"] = [int(token)]
                    i = end
                    continue
                if token.isdigit() and ref is not None and \
                        len(ref) == 1:
                    ref.append(int(token))
                    i = end
                    continue
                if token == b"R" and ref is not None and \
                        len(ref) == 2:
                    key = ("pages_ref" if ctx["pending"]
                           == "Pages" else "root_ref")
                    ctx[key] = (ref[0], ref[1])
                    ctx["ref"] = None
                    _value_done()
                    i = end
                    continue
                ctx["ref"] = None
            if stack and stack[-1]["pending"] == "Count":
                # An indirect /Count 5 0 R is a reference, not
                # the number 5.
                # pos=, not data[end:]: slicing copies the
                # whole remaining payload per /Count token.
                indirect = indirect_re.match(data, end)
                if not indirect and \
                        token.lstrip(b"-").isdigit():
                    stack[-1]["count"] = int(token)
            _value_done()
            i = end if end > i else i + 1
        # Prefer the catalog-root /Pages /Count over any
        # unreferenced /Pages dict claiming a total.
        if trailer_root is not None:
            catalog = objects.get(trailer_root, {})
            pages_ref = catalog.get("pages_ref")
            root_pages = objects.get(pages_ref, {}) \
                if pages_ref else {}
            if root_pages.get("type") == "Pages" and \
                    isinstance(root_pages.get("count"), int) \
                    and root_pages["count"] >= 0:
                declared = root_pages["count"]
        pages = max(page_objects, declared or 0)
        return pages, page_objects, declared

    try:
        pages, page_objects, declared_pages = _page_count()
    except ValueError as exc:
        return _err("bad_input", str(exc))
    found: list[bytes] = []
    string_truncated = False
    scan_truncated = False
    last_string: bytes | None = None
    last_array: list[bytes] | None = None
    index = 0
    text_steps = 0
    alpha_re = re.compile(rb"[A-Za-z]+")
    # Runs with no string/array/operator start are skipped
    # at C speed instead of a Python step per byte.
    skip_re = re.compile(rb"[^[(<\'\"A-Za-z]+")
    array_skip_re = re.compile(rb"[^[(<\]]+")
    try:
        while index < len(data) and len(found) < 200:
            text_steps += 1
            if text_steps > _PDF_TEXT_STEP_CAP:
                scan_truncated = True
                break
            byte = data[index:index + 1]
            if byte == b"(":
                last_string, index, cut = _literal_at(index)
                string_truncated = string_truncated or cut
                last_array = None
            elif byte == b"<" and data[index + 1:index + 2] != b"<":
                last_string, index, cut = _hex_at(index)
                string_truncated = string_truncated or cut
                last_array = None
            elif byte == b"[":
                array: list[bytes] = []
                index += 1
                while index < len(data) and \
                        data[index:index + 1] != b"]":
                    text_steps += 1
                    if text_steps > _PDF_TEXT_STEP_CAP:
                        scan_truncated = True
                        break
                    inner = data[index:index + 1]
                    if inner == b"(":
                        raw, index, cut = _literal_at(index)
                        string_truncated = \
                            string_truncated or cut
                        if len(array) < 200:
                            array.append(raw)
                        else:
                            string_truncated = True
                    elif inner == b"<" and \
                            data[index + 1:index + 2] != b"<":
                        raw, index, cut = _hex_at(index)
                        string_truncated = \
                            string_truncated or cut
                        if len(array) < 200:
                            array.append(raw)
                        else:
                            string_truncated = True
                    else:
                        skipped = array_skip_re.match(data, index)
                        index = skipped.end() if skipped \
                            else index + 1
                index += 1
                last_array, last_string = array, None
            elif byte in (b"'", b'"'):
                if last_string is not None:
                    found.append(last_string)
                    last_string = None
                index += 1
            elif byte.isalpha():
                end = alpha_re.match(data, index).end()
                operator = data[index:end]
                if operator == b"Tj" and last_string is not None:
                    found.append(last_string)
                    last_string = None
                elif operator == b"TJ" and \
                        last_array is not None:
                    found.extend(last_array[:200 - len(found)])
                    last_array = None
                index = end
            else:
                skipped = skip_re.match(data, index)
                index = skipped.end() if skipped else index + 1
    except ValueError as exc:
        return _err("bad_input", str(exc))
    preview_truncated = (len(found) > 50 or string_truncated
                         or scan_truncated)
    strings = found[:50]

    def _unescape(raw: bytes) -> str:
        def _sub(match: re.Match[bytes]) -> bytes:
            esc = match.group(1)
            if esc[:1].isdigit():
                return bytes([int(esc, 8) & 0xFF])
            return {b"n": b"\n", b"r": b"\r", b"t": b"\t",
                    b"b": b"\b", b"f": b"\f"}.get(esc, esc)
        raw = re.sub(rb"\\(\r\n|\r|\n)", b"", raw)
        raw = re.sub(rb"\\([0-7]{1,3}|.)", _sub, raw, flags=re.S)
        return raw.decode("utf-8", "replace")

    extracted = " ".join(_unescape(s) for s in strings)
    if len(extracted) > 1000:
        preview_truncated = True
    pages_source = ("pages_count" if declared_pages is not None
                    and declared_pages > page_objects
                    else "page_objects")
    return _ok("pdf",
               f"PDF {version}, {pages} page(s) "
               f"({page_objects} page object(s) visible, "
               f"source {pages_source}), {len(data)} bytes",
               version=version, pages=pages,
               page_objects=page_objects,
               declared_pages_count=declared_pages,
               pages_source=pages_source,
               pages_mismatch=(declared_pages is not None
                               and declared_pages != page_objects),
               bytes=len(data),
               text_preview=extracted[:1000] or None,
               preview_truncated=preview_truncated,
               scan_truncated=scan_truncated,
               strings_extracted=len(strings),
               text_note=(("text scan stopped at the "
                           f"{_PDF_TEXT_STEP_CAP} step budget; "
                           "preview is partial. "
                           if scan_truncated else "")
                          + "preview only: uncompressed "
                          "Tj/TJ/'/\" literal and hex content "
                          "strings (first 50); compressed "
                          "streams are not extracted"))

def _image(text: str, value: str) -> dict[str, Any]:
    data = _b64_bytes(text, "image")
    if isinstance(data, dict):
        return data
    fmt, width, height = None, None, None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        # First chunk must be a 13-byte IHDR; dimensions read
        # from an unvalidated header are not a PNG claim.
        if len(data) < 29 or data[8:12] != b"\x00\x00\x00\r" \
                or data[12:16] != b"IHDR":
            return _err("bad_input",
                        "png signature without a valid "
                        "13-byte IHDR first chunk")
        fmt = "png"
        width, height = struct.unpack(">II", data[16:24])
    elif data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        fmt = "gif"
        width, height = struct.unpack("<HH", data[6:10])
    elif data.startswith(b"\xff\xd8"):
        fmt = "jpeg"
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                break
            # Skip 0xFF padding bytes before the marker code.
            while index + 1 < len(data) and \
                    data[index + 1] == 0xFF:
                index += 1
            if index + 9 >= len(data):
                break
            marker = data[index + 1]
            if marker == 0x00 or marker == 0xD8:
                index += 2
                continue
            if 0xD0 <= marker <= 0xD9 or marker == 0x01:
                # Standalone markers carry no length field.
                index += 2
                continue
            size = struct.unpack(">H", data[index + 2:index + 4])[0]
            if size < 2:
                break
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(
                    ">HH", data[index + 5:index + 9])
                break
            index += 2 + size
    if fmt is None:
        return _err("bad_input",
                    "image payload is not PNG/GIF/JPEG by header")
    if not width or not height:
        return _err("bad_input",
                    f"{fmt} header is truncated or declares "
                    f"invalid dimensions {width}x{height}")
    pixels = width * height
    bomb = pixels > _MAX_PIXELS or max(width, height) > _MAX_DIMENSION
    out: dict[str, Any] = {"format": fmt, "width": width,
                           "height": height, "bytes": len(data),
                           "pixels": pixels,
                           "pixel_cap_exceeded": bomb}
    target = (value or "").strip().lower()
    if target:
        if target not in ("png", "jpeg", "webp"):
            return _err("bad_input",
                        "image value (convert target) must be "
                        "png|jpeg|webp")
        if bomb:
            return _err("bad_input",
                        f"image {width}x{height} exceeds the "
                        f"{_MAX_PIXELS}-pixel convert cap; "
                        "decompression-bomb shape refused")
        try:
            from PIL import Image
        except ImportError:
            return _err("provision_required",
                        "image conversion needs Pillow, not "
                        "installed on this host; header inspect "
                        "above still holds")
        buffer = io.BytesIO()
        try:
            Image.MAX_IMAGE_PIXELS = _MAX_PIXELS
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > _MAX_PIXELS:
                    return _err("bad_input",
                                "decoded image exceeds the "
                                "pixel convert cap")
                image.convert("RGB").save(
                    buffer, format={"jpeg": "JPEG"}.get(
                        target, target.upper()))
        except Exception as exc:
            return _err("bad_input",
                        _sanitize("image decode/convert failed: "
                                  f"{type(exc).__name__}")[:300])
        converted = buffer.getvalue()
        too_big = len(converted) > 2_000_000
        out.update(converted_to=target,
                   converted_bytes=len(converted),
                   converted_base64=None if too_big else
                   base64.b64encode(converted).decode(),
                   converted_note=("converted image over the 2MB "
                                   "inline cap; bytes counted, "
                                   "base64 withheld")
                   if too_big else None)
    return _ok("image", f"{fmt} {width}x{height}", **out)


def _maker(query: str, text: str) -> dict[str, Any]:
    template = (query or "poster").strip().lower()
    if template not in ("poster", "badge", "quote"):
        return _err("bad_input",
                    "maker query must be poster|badge|quote")
    full = " ".join((text or "").split())
    words = full[:120]
    truncated = len(full) > 120
    if not words:
        return _err("bad_input", "maker needs text=<the words>")
    sizes = {"poster": (1080, 1350), "badge": (800, 800),
             "quote": (1200, 630)}
    width, height = sizes[template]

    def _em(chunk: str) -> float:
        # Advance estimate in em: wide/fullwidth glyphs (CJK,
        # emoji) take a full em, combining marks none, the
        # rest ~0.6em. A flat 0.6 overflowed on CJK text.
        total = 0.0
        for ch in chunk:
            if unicodedata.combining(ch):
                continue
            total += 1.0 if unicodedata.east_asian_width(ch) \
                in ("W", "F") else 0.6
        return total

    budget = 24 * 0.6  # em per line, as before for ASCII
    lines: list[str] = []
    line = ""
    for word in words.split():
        chunks: list[str] = []
        chunk = ""
        for ch in word:
            if chunk and _em(chunk + ch) > budget:
                chunks.append(chunk)
                chunk = ch
            else:
                chunk += ch
        if chunk:
            chunks.append(chunk)
        for chunk in chunks:
            if line and _em(line) + 0.6 + _em(chunk) > budget:
                lines.append(line)
                line = chunk
            else:
                line = f"{line} {chunk}".strip()
    if line:
        lines.append(line)
    longest = max(_em(x) for x in lines)
    font = int(min(64, (width * 0.9) / max(1.0, longest),
                   (height * 0.8) / max(1, len(lines) * 1.2)))
    font = max(8, font)
    tspans = "".join(
        f'<tspan x="50%" dy="{"0" if i == 0 else "1.2em"}">'
        f'{html.escape(x)}</tspan>' for i, x in enumerate(lines))
    block = len(lines) * 1.2 * font
    y = max(5.0, (height - block) / 2 / height * 100)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}">'
        f'<rect width="100%" height="100%" fill="#101418"/>'
        f'<text x="50%" y="{y}%" fill="#f5f7fa" '
        f'font-family="sans-serif" font-size="{font}" '
        f'text-anchor="middle">{tspans}</text></svg>')
    return _ok("maker", f"{template} SVG {width}x{height}"
               + (" (text truncated at 120 chars)" if truncated
                  else ""),
               template=template, width=width, height=height,
               svg=svg, format="svg", truncated=truncated,
               original_length=len(full))

def _apk_signing_block(data: bytes) -> bool:
    """True only for a real APK Signing Block.

    The block sits immediately before the ZIP central
    directory: footer is block-size (8 bytes LE) + magic
    "APK Sig Block 42", and the header repeats the size.
    The magic string inside an ordinary entry proves
    nothing and must not set signed=True.
    """
    eocd = data.rfind(b"PK\x05\x06")
    if eocd < 0 or eocd + 22 > len(data):
        return False
    cd_offset = struct.unpack("<I", data[eocd + 16:eocd + 20])[0]
    if cd_offset < 32 or cd_offset > len(data):
        return False
    footer = data[cd_offset - 24:cd_offset]
    if footer[8:] != b"APK Sig Block 42":
        return False
    size = struct.unpack("<Q", footer[:8])[0]
    start = cd_offset - (size + 8)
    if size < 24 or start < 0:
        return False
    header_size = struct.unpack("<Q", data[start:start + 8])[0]
    return header_size == size


def _apk(text: str) -> dict[str, Any]:
    data = _b64_bytes(text, "apk")
    if isinstance(data, dict):
        return data
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = archive.namelist()
    except zipfile.BadZipFile:
        return _err("bad_input", "apk payload is not a zip/APK")
    if "AndroidManifest.xml" not in names:
        return _err("bad_input",
                    "zip payload has no AndroidManifest.xml — "
                    "not an APK")
    v1 = any(n.startswith("META-INF/")
             and n.endswith((".RSA", ".DSA", ".EC")) for n in names)
    v2v3 = _apk_signing_block(data)
    return _ok("apk",
               f"APK with {len(names)} entries",
               entries=len(names),
               has_manifest=True,
               has_dex=any(n.endswith(".dex") for n in names),
               signed=v1 or v2v3, signed_v1=v1,
               signed_v2_v3_block=v2v3,
               signed_semantics="signing block/entry presence "
               "only; signatures are not cryptographically "
               "verified",
               bytes=len(data),
               sha256=hashlib.sha256(data).hexdigest())


def _provision(action: str, need: str,
               matrix: list[str]) -> dict[str, Any]:
    return {"ok": False, "error_kind": "provision_required",
            "error": f"{action} needs {need} — not provisioned on "
                     "this host, nothing was generated",
            "action": action, "formats": matrix,
            "retrieved_at": _now()}


def _tts(text: str, value: str) -> dict[str, Any]:
    if not (text or "").strip():
        return _err("bad_input", "tts needs text=<words to speak>")
    if "\x00" in text:
        return _err("bad_input", "tts text contains NUL")
    voice = (value or "en-US-AriaNeural").strip()
    if not re.fullmatch(r"[A-Za-z]{2,3}-[A-Za-z]{2,4}-"
                        r"[A-Za-z]+Neural", voice):
        return _err("bad_input", f"unknown voice shape {voice!r}")
    binary = shutil.which("edge-tts")
    if not binary or not os.path.isabs(binary):
        # A relative PATH hit (e.g. PATH containing ".") would
        # execute whatever sits in the working directory.
        return _provision(
            "tts", "edge-tts (utilities extra) on an absolute "
            "PATH entry, or a keyed voice rung", ["mp3"])
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        out_path = os.path.join(tmp, "speech.mp3")
        text_path = os.path.join(tmp, "speech.txt")
        with open(text_path, "w", encoding="utf-8") as fh:
            fh.write(text[:2000])
        try:
            # Text rides a file, never argv: it cannot parse as
            # an option and is not visible in the process list.
            proc = subprocess.run(
                [binary, f"--voice={voice}",
                 f"--file={text_path}",
                 f"--write-media={out_path}"],
                capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return _err("rung_failed",
                        "edge-tts rung timed out after 120s")
        if proc.returncode != 0 or not os.path.exists(out_path):
            # Live proof: stderr is a traceback whose cause is
            # the LAST line; the first 300 chars named nothing.
            tail = [ln.strip() for ln in
                    (proc.stderr or "").splitlines() if ln.strip()]
            cause = tail[-1] if tail else "no stderr"
            return _err("rung_failed",
                        _sanitize("edge-tts rung failed: "
                                  + cause)[:300])
        if os.path.getsize(out_path) > 4_000_000:
            return _err("rung_failed",
                        "edge-tts audio over the 4MB cap, refused")
        with open(out_path, "rb") as fh:
            audio = fh.read(4_000_001)
    if not audio:
        return _err("rung_failed",
                    "edge-tts produced empty audio, refused")
    is_mp3 = audio.startswith(b"ID3") or (
        len(audio) > 1 and audio[0] == 0xFF
        and audio[1] & 0xE0 == 0xE0)
    if not is_mp3:
        return _err("rung_failed",
                    "edge-tts output is not mp3 by header, "
                    "refused")
    truncated = len(text) > 2000
    withheld = len(audio) > 2_000_000
    return _ok("tts", f"speech mp3, {len(audio)} bytes, {voice}"
               + (" (text truncated at 2000 chars)" if truncated
                  else ""),
               voice=voice, format="mp3", bytes=len(audio),
               truncated=truncated, original_length=len(text),
               audio_base64=None if withheld else
               base64.b64encode(audio).decode(),
               audio_note=("audio over the 2MB inline cap; "
                           "base64 withheld, byte count is "
                           "exact") if withheld else None,
               source="edge-tts (local binary)",
               retrieved_at=_now())

def _capture(action: str) -> dict[str, Any]:
    tools = ("grim", "scrot", "import", "screencapture")
    found = next((t for t in tools if shutil.which(t)), None)
    if action == "screenrecord":
        found = shutil.which("ffmpeg")
        if not found:
            return _provision("screenrecord",
                              "ffmpeg with a display capture "
                              "source", ["mp4", "webm", "gif"])
        return _provision(
            "screenrecord",
            "a live display session to record (ffmpeg is present; "
            "recording is a session action, not a one-shot call)",
            ["mp4", "webm", "gif"])
    if not found:
        return _provision("screenshot",
                          "a capture tool (grim/scrot/ImageMagick) "
                          "and a display session",
                          ["png", "jpeg", "webp"])
    return _provision(
        "screenshot",
        f"a live display session ({found} is present; capture is "
        "a session action, not a one-shot call)",
        ["png", "jpeg", "webp"])


def format_studio(action: str = "color", query: str = "",
                  text: str = "", value: str = "",
                  variant: str = "", limit: int = 10) -> dict[str, Any]:
    coerced = {}
    for _name, _val in (("action", action), ("query", query),
                        ("text", text), ("value", value),
                        ("variant", variant)):
        _got = _str_param(_val, _name)
        if isinstance(_got, dict):
            return _got
        coerced[_name] = _got
    action, query, text = (coerced["action"], coerced["query"],
                           coerced["text"])
    value, variant = coerced["value"], coerced["variant"]
    act = str(action or "color").strip().lower()
    limit_i = _coerce_int(limit, "limit", 10)
    if isinstance(limit_i, dict):
        return limit_i
    limit_i = max(1, min(limit_i, 50))
    if act == "color":
        return _color(query)
    if act == "fancytext":
        return _fancytext(query, text)
    if act == "emoji":
        return _emoji(query, limit_i)
    if act == "pdf":
        return _pdf(text)
    if act == "image":
        return _image(text, value)
    if act == "maker":
        return _maker(query, text)
    if act == "apk":
        return _apk(text)
    if act == "tts":
        return _tts(text, value)
    if act == "voices":
        present = bool(shutil.which("edge-tts"))
        return _ok("voices",
                   "voice rung " + ("edge-tts present"
                                     if present else
                                     "edge-tts not provisioned"),
                   rung="edge-tts" if present else None,
                   provisioned=present,
                   example_voices=["en-US-AriaNeural",
                                   "en-GB-SoniaNeural",
                                   "en-NG-EzinneNeural"],
                   example_voices_note="static examples, not a "
                   "live voice catalog; availability unverified",
                   formats=["mp3"], retrieved_at=_now())
    if act == "clone":
        return _provision(
            "clone",
            "a voice-clone rung (local model or keyed provider) "
            "plus a consented reference sample",
            ["wav", "mp3"])
    if act == "aivideo":
        if not (text or "").strip():
            return _err("bad_input",
                        "aivideo needs text=<the scene prompt>")
        return _provision(
            "aivideo",
            "a video-generation rung (local pipeline or keyed "
            "provider); the prompt was not rendered",
            ["mp4", "webm"])
    if act in ("screenshot", "screenrecord"):
        return _capture(act)
    return _err("bad_input",
                "action must be clone|tts|voices|aivideo|apk|"
                "color|image|maker|pdf|screenrecord|screenshot|"
                "emoji|fancytext")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "surface_utilities",
        description=(
            "Devon's surface-parity utilities (pakidev partial "
            "rows, native). Plain words: 'how old is someone born "
            "2000-01-15', 'look up the npm package react', "
            "'generate a strong password', 'convert 2026 to roman "
            "numerals', 'what time is it in Lagos'. Actions: age "
            "(query=birth date), apps (query), dev "
            "(query=hash|base64|url|json, text), github "
            "(query=user or owner/repo, variant=1|2), npm/pypi "
            "(query), password (query=generate|check), random "
            "(query=int|choice|uuid|hex), roman (query), "
            "timezone (query=IANA zone, text=ISO), catalog, "
            "status, stats, usage. Network rows carry provenance "
            "and verified identity."
        ),
        capability=Capability.NET_OUT,
        action_capabilities={
            "age": Capability.DB_READ, "apps": Capability.DB_READ,
            "dev": Capability.DB_READ, "github": Capability.NET_OUT,
            "npm": Capability.NET_OUT, "pypi": Capability.NET_OUT,
            "password": Capability.DB_READ,
            "random": Capability.DB_READ, "roman": Capability.DB_READ,
            "timezone": Capability.DB_READ,
            "catalog": Capability.DB_READ,
            "status": Capability.DB_READ, "stats": Capability.DB_READ,
            "usage": Capability.DB_READ,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "date.birth", "package.name"],
            "outputs": ["utility.result", "package.info",
                        "time.converted"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — age|apps|dev|github|npm|pypi|password|"
                      "random|roman|timezone|catalog|status|stats|"
                      "usage",
            "query": "str — the lookup / mode / date / zone",
            "text": "str — payload text (dev/password-check/"
                    "random-choice/timezone ISO)",
            "value": "str — numeric knob as text (length/max/bytes)",
            "variant": "str — github variant 1|2|info",
            "limit": "int — max rows (cap 50)",
        },
        examples=["how old is someone born 2000-01-15",
                  "look up the npm package react",
                  "generate a strong password",
                  "what time is it in Lagos"],
    )
    def surface_utilities_tool(action: str = "catalog",
                               query: str = "", text: str = "",
                               value: str = "", variant: str = "",
                               limit: int = 10) -> dict[str, Any]:
        return surface_utilities(action=action, query=query,
                                 text=text, value=value,
                                 variant=variant, limit=limit)

    @registry.register(
        "format_studio",
        description=(
            "Devon's formats-parity studio (pakidev partial rows, "
            "native). Plain words: 'convert #ff8800 to rgb', "
            "'make this text fancy', 'find a fire emoji', "
            "'inspect this PDF', 'speak this text'. Actions: "
            "color (query), fancytext (query=style, text), emoji "
            "(query), pdf/image/apk (text=base64, image "
            "value=convert target), maker (query=template, text), "
            "tts (text, value=voice), voices, clone, aivideo "
            "(text=prompt), screenshot, screenrecord. Local "
            "formats run here; provision-dependent rungs name "
            "what is missing, never fake output."
        ),
        capability=Capability.EXEC_SHELL,
        # tts execs the edge-tts binary: exec.shell rung, not
        # media.gen, same as screenshot/screenrecord.
        action_capabilities={
            "color": Capability.DB_READ,
            "fancytext": Capability.DB_READ,
            "emoji": Capability.DB_READ, "pdf": Capability.DB_READ,
            "image": Capability.MEDIA, "maker": Capability.MEDIA,
            "apk": Capability.DB_READ, "tts": Capability.EXEC_SHELL,
            "voices": Capability.DB_READ, "clone": Capability.MEDIA,
            "aivideo": Capability.MEDIA,
            "screenshot": Capability.EXEC_SHELL,
            "screenrecord": Capability.EXEC_SHELL,
        },
        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["text.query", "media.base64", "color.value"],
            "outputs": ["media.artifact", "format.info",
                        "text.styled"],
            "cost": ["local", "provision"],
            "latency": ["local", "provision"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — clone|tts|voices|aivideo|apk|color|"
                      "image|maker|pdf|screenrecord|screenshot|"
                      "emoji|fancytext",
            "query": "str — color / style / emoji fragment / "
                     "maker template",
            "text": "str — words, prompt, or base64 payload",
            "value": "str — voice name or image convert target",
            "variant": "str — reserved variant knob",
            "limit": "int — max rows (cap 50)",
        },
        examples=["convert #ff8800 to rgb",
                  "make this text fancy",
                  "find a fire emoji",
                  "inspect this PDF"],
    )
    def format_studio_tool(action: str = "color", query: str = "",
                           text: str = "", value: str = "",
                           variant: str = "",
                           limit: int = 10) -> dict[str, Any]:
        return format_studio(action=action, query=query, text=text,
                             value=value, variant=variant,
                             limit=limit)
