"""Parity probes organ (Wave-1 quality/reliability/speed slices).

``parity_probes`` — Devon's own thinnest complete slices for the
pakidev partial rows whose primary weakness was quality (21),
reliability (18) or speed (9) in the Wave-0 mapping. One tool,
three families, plain words:

* quality/info: dictionary, country, crypto spot, manga search,
  github profile, ip info, username presence — each row names its
  public rung and retrieval time; a rung that is down is named
  down, never filled with invented data.
* reliability/download: ``download_plan`` classifies a media URL
  into its family (aio/bilibili/capcut/facebook/instagram/threads/
  tiktok/twitter/applemusic/audiomack/spotify/mediafire/pinterest/
  youtube/tgdl/gdrive/internetarchive/telegram), extracts the
  canonical id where the URL carries one, and returns the rung
  chain Devon would try — a plan, honestly labelled, not a claim
  that bytes were fetched. ``media_probe`` does a capped,
  SSRF-guarded reachability probe of the URL itself.
* speed/network: dns, ssl certificate, email MX check, subdomain
  enumeration via certificate transparency, timed curl probe and
  page probe (title/meta/link census) — every probe reports its
  own elapsed milliseconds and timeout honesty.

Network safety: only http/https, host must resolve to public
addresses (private/loopback/link-local/reserved refused, checked
per redirect hop), response bodies capped, timeouts capped.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

__all__ = ["register", "parity_probes", "download_plan", "classify_url"]

_UA = "nomorals-devon-parity-probes/1.0"
_MAX_BYTES = 512_000
_MAX_TIMEOUT = 10.0
_MAX_REDIRECTS = 3

#: reliability families: host suffix -> (family, rung chain).
_FAMILIES: tuple[tuple[tuple[str, ...], str, tuple[str, ...]], ...] = (
    (("bilibili.com", "b23.tv"), "bilibili", ("yt-dlp", "page-meta")),
    (("capcut.com",), "capcut", ("page-meta", "yt-dlp")),
    (("facebook.com", "fb.watch", "fb.com"), "facebook",
     ("social-adapter", "yt-dlp", "page-meta")),
    (("instagram.com",), "instagram",
     ("social-adapter", "yt-dlp", "page-meta")),
    (("threads.net", "threads.com"), "threads",
     ("social-adapter", "page-meta")),
    (("tiktok.com", "vm.tiktok.com"), "tiktok", ("yt-dlp", "page-meta")),
    (("twitter.com", "x.com"), "twitter",
     ("social-adapter", "yt-dlp", "page-meta")),
    (("music.apple.com",), "applemusic", ("music-meta", "page-meta")),
    (("audiomack.com",), "audiomack", ("music-meta", "page-meta")),
    (("open.spotify.com", "spotify.com"), "spotify",
     ("spotify-connector", "music-meta")),
    (("mediafire.com",), "mediafire", ("page-meta", "direct-link")),
    (("pinterest.com", "pin.it"), "pinterest", ("yt-dlp", "page-meta")),
    (("youtube.com", "youtu.be", "music.youtube.com"), "youtube",
     ("youtube-connector", "yt-dlp", "page-meta")),
    (("t.me", "telegram.me", "telegram.org"), "telegram",
     ("telegram-adapter", "page-meta")),
    (("drive.google.com", "docs.google.com"), "gdrive",
     ("direct-link", "page-meta")),
    (("archive.org",), "internetarchive", ("archive-api", "direct-link")),
)

_ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "youtube": re.compile(
        r"(?:v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{6,20})"),
    "tiktok": re.compile(r"/video/(\d{6,25})"),
    "instagram": re.compile(r"/(?:p|reel|tv)/([A-Za-z0-9_-]{5,30})"),
    "twitter": re.compile(r"/status/(\d{6,25})"),
    "spotify": re.compile(r"/(?:track|album|playlist|episode)/"
                          r"([A-Za-z0-9]{10,40})"),
    "bilibili": re.compile(r"/video/(BV[A-Za-z0-9]{6,20}|av\d+)"),
    "telegram": re.compile(r"t\.me/(?:s/)?([A-Za-z0-9_]{3,64})"
                           r"(?:/(\d+))?"),
    "gdrive": re.compile(r"/d/([A-Za-z0-9_-]{10,80})"),
    "internetarchive": re.compile(r"/(?:details|download)/"
                                  r"([A-Za-z0-9._-]{2,120})"),
    "facebook": re.compile(r"/(?:videos|reel)/(\d{6,25})"),
}

Fetcher = Callable[[str, float], tuple[int, dict[str, str], bytes]]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _timeout(value: Any) -> float:
    try:
        return max(0.5, min(_MAX_TIMEOUT, float(value)))
    except (TypeError, ValueError):
        return 6.0


def _public_host(host: str) -> str | None:
    """Resolve and refuse non-public addresses (SSRF guard)."""
    if not host or len(host) > 253:
        return "host missing or too long"
    if host in ("localhost",) or host.endswith(".local"):
        return "local hosts are refused"
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        return f"dns resolution failed: {exc}"
    if not infos:
        return "dns resolution returned no addresses"
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if not addr.is_global:
            return f"host resolves to non-public address {addr}"
    return None


def _fetch(url: str, timeout: float,
           fetcher: Fetcher | None = None) -> tuple[int, dict, bytes]:
    """Capped GET with per-hop SSRF revalidation. Tests inject
    ``fetcher``; production uses urllib with redirects handled
    manually so every hop is re-checked."""
    if fetcher is not None:
        status, headers, body = fetcher(url, timeout)
        return status, headers, body[:_MAX_BYTES]
    current = url
    for _hop in range(_MAX_REDIRECTS + 1):
        parsed = urllib.parse.urlparse(current)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("only http/https URLs with a host")
        if parsed.username or parsed.password:
            raise ValueError("URLs with credentials are refused")
        problem = _public_host(parsed.hostname)
        if problem:
            raise ValueError(problem)
        request = urllib.request.Request(
            current, headers={"User-Agent": _UA,
                              "Accept": "application/json,text/html,*/*"})

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args: Any, **kw: Any) -> None:
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request, timeout=timeout) as response:
                return (response.status, dict(response.headers),
                        response.read(_MAX_BYTES))
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location") if exc.headers else None
            if exc.code in (301, 302, 303, 307, 308) and location:
                current = urllib.parse.urljoin(current, location)
                continue
            body = exc.read(_MAX_BYTES) if exc.fp else b""
            return exc.code, dict(exc.headers or {}), body
    raise ValueError("too many redirects")


def _get_json(url: str, timeout: float,
              fetcher: Fetcher | None) -> tuple[Any, str | None]:
    started = time.monotonic()
    try:
        status, _headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:  # rung down is named, never hidden
        return None, f"{type(exc).__name__}: {exc}"
    if status != 200:
        return None, f"rung answered HTTP {status}"
    try:
        return json.loads(body.decode("utf-8", "replace")), None
    except (ValueError, UnicodeDecodeError):
        return None, "rung answered non-JSON"
    finally:
        _ = started


def _row(rung: str, data: Any, **extra: Any) -> dict[str, Any]:
    out = {"ok": True, "rung": rung, "retrieved_at": _now(),
           "data": data}
    out.update(extra)
    return out


def classify_url(url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return _err("bad_input", "a full http/https URL is required")
    for suffixes, family, rungs in _FAMILIES:
        if any(host == s or host.endswith("." + s) for s in suffixes):
            match = _ID_PATTERNS.get(family, re.compile(r"$^")).search(
                host + parsed.path + "?" + parsed.query)
            return {"ok": True, "family": family, "host": host,
                    "canonical_id": match.group(1) if match else None,
                    "rungs": list(rungs)}
    return {"ok": True, "family": "aio", "host": host,
            "canonical_id": None,
            "rungs": ["yt-dlp", "page-meta", "direct-link"]}


def download_plan(url: str) -> dict[str, Any]:
    """Reliability slice: which family, which id, which rungs, in
    what order — a plan, not a download claim."""
    plan = classify_url(url)
    if not plan.get("ok"):
        return plan
    plan.update({
        "action": "download_plan",
        "url": str(url).strip(),
        "claim": "plan only — no bytes fetched; run the named rungs "
                 "in order and report the first that proves media",
        "fallback": "page-meta rung always last-resort: title/"
                    "thumbnail/duration from the page itself",
    })
    return plan


def _dictionary(query: str, timeout: float,
                fetcher: Fetcher | None) -> dict[str, Any]:
    word = query.strip().lower()
    if not re.fullmatch(r"[a-z][a-z'-]{0,63}", word):
        return _err("bad_input", "dictionary needs one English word")
    data, problem = _get_json(
        "https://api.dictionaryapi.dev/api/v2/entries/en/"
        + urllib.parse.quote(word), timeout, fetcher)
    if problem:
        if "HTTP 404" in problem:
            return _err("not_found",
                        f"no dictionary entry for {word!r}")
        return _err("rung_down", f"dictionaryapi.dev: {problem}")
    if not isinstance(data, list):
        return _err("rung_down",
                    "dictionaryapi.dev: unexpected response shape")
    entries = []
    for entry in (data or [])[:3]:
        meanings = []
        for meaning in entry.get("meanings", [])[:4]:
            definitions = [d.get("definition") for d in
                           meaning.get("definitions", [])[:3]
                           if d.get("definition")]
            if definitions:
                meanings.append({"part_of_speech":
                                 meaning.get("partOfSpeech"),
                                 "definitions": definitions})
        entries.append({"word": entry.get("word"),
                        "phonetic": entry.get("phonetic"),
                        "meanings": meanings})
    if not entries:
        return _err("not_found", f"no dictionary entry for {word!r}")
    return _row("dictionaryapi.dev", {"word": word, "entries": entries})


def _country(query: str, timeout: float,
             fetcher: Fetcher | None) -> dict[str, Any]:
    name = query.strip()
    if not name or len(name) > 80:
        return _err("bad_input", "country name or code required")
    data, problem = _get_json(
        "https://restcountries.com/v3.1/name/"
        + urllib.parse.quote(name)
        + "?fields=name,cca2,cca3,capital,region,subregion,population,"
          "languages,currencies,timezones,flags",
        timeout, fetcher)
    if problem:
        return _err("rung_down", f"restcountries.com: {problem}")
    if not isinstance(data, list):
        detail = ""
        if isinstance(data, dict):
            errors = data.get("errors") or []
            if errors and isinstance(errors[0], dict):
                detail = f": {errors[0].get('message', '')}"[:200]
        return _err("rung_down",
                    "restcountries.com: unexpected response "
                    f"shape (API may be deprecated){detail}")
    rows = [{"name": (r.get("name") or {}).get("common"),
             "official": (r.get("name") or {}).get("official"),
             "cca2": r.get("cca2"), "cca3": r.get("cca3"),
             "capital": r.get("capital"), "region": r.get("region"),
             "subregion": r.get("subregion"),
             "population": r.get("population"),
             "languages": r.get("languages"),
             "currencies": r.get("currencies"),
             "timezones": r.get("timezones")}
            for r in data[:5] if isinstance(r, dict)]
    if not rows:
        return _err("not_found", f"no country matching {name!r}")
    return _row("restcountries.com", {"matches": rows})


def _crypto(query: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    pair = query.strip().upper().replace("/", "-") or "BTC-USD"
    if not re.fullmatch(r"[A-Z0-9]{2,10}-[A-Z]{3}", pair):
        return _err("bad_input", "crypto pair like BTC-USD required")
    data, problem = _get_json(
        f"https://api.coinbase.com/v2/prices/{pair}/spot",
        timeout, fetcher)
    if problem:
        return _err("rung_down", f"coinbase spot: {problem}")
    spot = (data or {}).get("data") or {}
    if not spot.get("amount"):
        return _err("not_found", f"no spot price for {pair}")
    return _row("coinbase-spot", {"pair": pair,
                                  "amount": spot.get("amount"),
                                  "currency": spot.get("currency")},
                claim="spot quote at retrieval time, not a forecast")


def _manga(query: str, timeout: float,
           fetcher: Fetcher | None) -> dict[str, Any]:
    title = query.strip()
    if not title or len(title) > 120:
        return _err("bad_input", "manga title required")
    data, problem = _get_json(
        "https://api.mangadex.org/manga?limit=5&title="
        + urllib.parse.quote(title), timeout, fetcher)
    if problem:
        return _err("rung_down", f"mangadex: {problem}")
    if not isinstance(data, dict) or not isinstance(
            data.get("data"), list):
        return _err("rung_down", "mangadex: unexpected response shape")
    rows = []
    for item in data["data"][:5]:
        if not isinstance(item, dict):
            continue
        attrs = item.get("attributes") or {}
        titles = attrs.get("title") or {}
        rows.append({"id": item.get("id"),
                     "title": titles.get("en") or next(
                         iter(titles.values()), None),
                     "status": attrs.get("status"),
                     "year": attrs.get("year"),
                     "url": f"https://mangadex.org/title/{item.get('id')}"})
    return _row("mangadex", {"matches": rows})


def _github(query: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    user = query.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37})", user):
        return _err("bad_input", "github username required")
    data, problem = _get_json(f"https://api.github.com/users/{user}",
                              timeout, fetcher)
    if problem:
        return _err("rung_down", f"github api: {problem}")
    keys = ("login", "name", "bio", "public_repos", "followers",
            "following", "created_at", "html_url", "location",
            "company", "blog")
    return _row("github-api", {k: (data or {}).get(k) for k in keys})


def _ipinfo(query: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    ip = query.strip()
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return _err("bad_input", "a literal IP address is required")
    if not addr.is_global:
        return _row("local-classification",
                    {"ip": ip, "scope": "non-public",
                     "is_private": addr.is_private,
                     "is_loopback": addr.is_loopback,
                     "is_reserved": addr.is_reserved},
                    claim="non-public addresses are classified "
                          "locally, never sent to a rung")
    data, problem = _get_json(f"https://ipwho.is/{ip}", timeout, fetcher)
    if problem:
        return _err("rung_down", f"ipwho.is: {problem}")
    if not (data or {}).get("success", True):
        return _err("not_found", f"ipwho.is has no record for {ip}")
    keys = ("ip", "country", "region", "city", "latitude", "longitude",
            "connection", "timezone")
    return _row("ipwho.is", {k: data.get(k) for k in keys})


def _username(query: str, timeout: float,
              fetcher: Fetcher | None) -> dict[str, Any]:
    """Stalker-class slice, honest scope: presence on three public
    developer indexes only, each verdict from that rung's status."""
    name = query.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,38}", name):
        return _err("bad_input", "username required")
    checks = []
    for label, url in (("github", f"https://api.github.com/users/{name}"),
                       ("npm", f"https://registry.npmjs.org/-/user/"
                               f"org.couchdb.user:{name}"),
                       ("pypi", f"https://pypi.org/user/{name}/")):
        try:
            status, _h, _b = _fetch(url, timeout, fetcher)
            verdict = ("present" if status == 200 else
                       "absent" if status == 404 else f"http-{status}")
        except Exception as exc:
            verdict = f"rung-down: {type(exc).__name__}"
        checks.append({"site": label, "verdict": verdict, "url": url})
    return _row("public-indexes", {"username": name, "checks": checks},
                claim="presence on these indexes only — absence "
                      "elsewhere is not claimed")


def _dns(query: str, timeout: float,
         fetcher: Fetcher | None) -> dict[str, Any]:
    host = query.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", host):
        return _err("bad_input", "hostname required")
    started = time.monotonic()
    if fetcher is not None:
        data, problem = _get_json(
            f"https://dns.google/resolve?name={host}&type=A",
            timeout, fetcher)
        elapsed = round((time.monotonic() - started) * 1000, 1)
        if problem:
            return _err("rung_down", f"dns.google: {problem}")
        raw = (data or {}).get("Answer", []) if isinstance(
            data, dict) else []
        answers = [a.get("data") for a in raw
                   if isinstance(a, dict)]
        return _row("dns.google", {"host": host, "a_records": answers},
                    elapsed_ms=elapsed)
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        return _err("rung_down", f"resolver: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    addresses = sorted({info[4][0] for info in infos})
    return _row("system-resolver",
                {"host": host, "addresses": addresses},
                elapsed_ms=elapsed)


def _ssl(query: str, timeout: float,
         fetcher: Fetcher | None) -> dict[str, Any]:
    host = query.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", host):
        return _err("bad_input", "hostname required")
    if fetcher is not None:
        return _err("bad_input", "ssl probe needs a live socket")
    problem = _public_host(host)
    if problem:
        return _err("refused", problem)
    started = time.monotonic()
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host) as tls:
                cert = tls.getpeercert()
                version = tls.version()
    except (OSError, ssl.SSLError) as exc:
        return _err("rung_down", f"tls handshake: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    not_after = cert.get("notAfter")
    days_left = None
    if not_after:
        expiry = datetime.strptime(
            not_after, "%b %d %H:%M:%S %Y %Z").replace(
                tzinfo=timezone.utc)
        days_left = (expiry - datetime.now(timezone.utc)).days
    return _row("tls-handshake",
                {"host": host, "tls_version": version,
                 "not_before": cert.get("notBefore"),
                 "not_after": not_after, "days_left": days_left,
                 "subject": dict(x[0] for x in cert.get("subject", ())),
                 "issuer": dict(x[0] for x in cert.get("issuer", ()))},
                elapsed_ms=elapsed)


def _email(query: str, timeout: float,
           fetcher: Fetcher | None) -> dict[str, Any]:
    address = query.strip()
    match = re.fullmatch(
        r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
        r"([a-z0-9][a-z0-9.-]{0,252}\.[a-z]{2,24})", address.lower())
    if not match:
        return _err("bad_input", "a syntactically valid email required")
    domain = match.group(1)
    data, problem = _get_json(
        f"https://dns.google/resolve?name={domain}&type=MX",
        timeout, fetcher)
    if problem:
        return _err("rung_down", f"dns.google MX: {problem}")
    answers = (data or {}).get("Answer", []) if isinstance(
        data, dict) else []
    mx = sorted(str(a.get("data")) for a in answers
                if isinstance(a, dict) and a.get("data"))
    # RFC 7505 null MX ("0 ."): domain accepts no mail at all.
    null_mx = bool(mx) and all(
        record.split()[-1] == "." for record in mx)
    return _row("dns.google-mx",
                {"email_domain": domain, "mx_records": mx,
                 "null_mx": null_mx,
                 "deliverable_domain": bool(mx) and not null_mx},
                claim=("null MX (RFC 7505): this domain accepts "
                       "no mail" if null_mx else
                       "MX presence proves the domain accepts "
                       "mail; the mailbox itself is not probed"))


def _subdomains(query: str, timeout: float,
                fetcher: Fetcher | None) -> dict[str, Any]:
    domain = query.strip().lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}\.[a-z]{2,24}", domain):
        return _err("bad_input", "domain required")
    data, problem = _get_json(
        "https://crt.sh/?output=json&q=" + urllib.parse.quote(
            "%." + domain), timeout, fetcher)
    if problem:
        return _err("rung_down", f"crt.sh: {problem}")
    if not isinstance(data, list):
        return _err("rung_down", "crt.sh: unexpected response shape")
    names = set()
    for row in data:
        if not isinstance(row, dict):
            continue
        for name in str(row.get("name_value", "")).splitlines():
            name = name.strip().lower().lstrip("*.")
            if name.endswith("." + domain) or name == domain:
                names.add(name)
    ordered = sorted(names)
    return _row("crt.sh-certificate-transparency",
                {"domain": domain, "count": len(ordered),
                 "subdomains": ordered[:200],
                 "truncated": len(ordered) > 200},
                claim="names seen in issued certificates — a "
                      "subdomain may exist without a certificate")


def _curl(query: str, timeout: float,
          fetcher: Fetcher | None) -> dict[str, Any]:
    url = query.strip()
    started = time.monotonic()
    try:
        status, headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:
        return _err("rung_down", f"{type(exc).__name__}: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    return _row("timed-fetch",
                {"url": url, "status": status,
                 "content_type": headers.get("Content-Type"),
                 "bytes_read": len(body),
                 "body_capped": len(body) >= _MAX_BYTES},
                elapsed_ms=elapsed)


def _page(query: str, timeout: float,
          fetcher: Fetcher | None) -> dict[str, Any]:
    """devtools/silentscraper slice: static page census, no JS
    execution claimed."""
    url = query.strip()
    started = time.monotonic()
    try:
        status, headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:
        return _err("rung_down", f"{type(exc).__name__}: {exc}")
    elapsed = round((time.monotonic() - started) * 1000, 1)
    text = body.decode("utf-8", "replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    description = re.search(
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']'
        r'([^"\']*)', text, re.I)
    return _row("static-page-probe",
                {"url": url, "status": status,
                 "title": (" ".join(title.group(1).split())[:300]
                           if title else None),
                 "description": (description.group(1)[:500]
                                 if description else None),
                 "links": len(re.findall(r"<a\s[^>]*href=", text, re.I)),
                 "images": len(re.findall(r"<img\s", text, re.I)),
                 "scripts": len(re.findall(r"<script\s", text, re.I)),
                 "bytes_read": len(body)},
                elapsed_ms=elapsed,
                claim="static HTML only — JavaScript was not executed")


_ACTIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "dictionary": _dictionary, "country": _country, "crypto": _crypto,
    "manga": _manga, "github": _github, "ipinfo": _ipinfo,
    "username": _username, "dns": _dns, "ssl": _ssl, "email": _email,
    "subdomains": _subdomains, "curl": _curl, "page": _page,
}


def parity_probes(action: str = "status", query: str = "",
                  timeout: float = 6.0,
                  fetcher: Fetcher | None = None) -> dict[str, Any]:
    action = str(action or "status").strip().lower()
    query = str(query or "")
    if len(query) > 2048:
        return _err("bad_input", "query too long (cap 2048)")
    if action == "status":
        return {"ok": True, "action": "status",
                "families": {
                    "quality": ["dictionary", "country", "crypto",
                                "manga", "github", "ipinfo",
                                "username"],
                    "reliability": ["download_plan", "media_probe"],
                    "speed": ["dns", "ssl", "email", "subdomains",
                              "curl", "page"]},
                "claim": "every row names its rung; plans are "
                         "labelled plans, probes report elapsed ms"}
    if action == "download_plan":
        return download_plan(query)
    if action == "media_probe":
        return _curl(query, _timeout(timeout), fetcher)
    handler = _ACTIONS.get(action)
    if handler is None:
        return _err("bad_input",
                    f"unknown action {action!r}; try status")
    return handler(query, _timeout(timeout), fetcher)


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "parity_probes",
        description=(
            "Quality/reliability/speed parity probes. Plain words: "
            "'define serendipity', 'country info for Nigeria', "
            "'BTC price', 'find manga Berserk', 'github info for "
            "torvalds', 'ip info for 8.8.8.8', 'username check "
            "octocat', 'download plan for <tiktok url>', 'dns for "
            "example.com', 'ssl check example.com', 'email check "
            "a@b.com', 'subdomains of example.com', 'curl probe "
            "<url>', 'page probe <url>'. Every row names its rung "
            "and retrieval time; download_plan is a labelled plan, "
            "not fetched bytes."),
        capability=Capability.NET_OUT,
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "net.url", "net.host"],
            "outputs": ["info.record", "net.probe", "media.plan"],
            "cost": ["network"],
            "latency": ["network"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|dictionary|country|crypto|manga|"
                      "github|ipinfo|username|download_plan|"
                      "media_probe|dns|ssl|email|subdomains|curl|page",
            "query": "str — word/country/pair/title/user/ip/url/host",
            "timeout": "float — seconds, capped at 10",
        },
        examples=["define serendipity", "dns for example.com",
                  "download plan for a tiktok link"],
    )
    def parity_probes_tool(action: str = "status", query: str = "",
                           timeout: float = 6.0) -> dict[str, Any]:
        return parity_probes(action=action, query=query,
                             timeout=timeout)
