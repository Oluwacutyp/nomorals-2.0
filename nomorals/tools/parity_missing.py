"""Parity missing-slices organ (pakidev live-list recovery).

``parity_missing`` — Devon's own slices for the pakidev rows the
Wave-0 mapping missed or mis-shaped, recovered from the live list
(149 rows; Tools 98). One tool, plain words, honest proof levels:

* URL families with no path on main: ``apple`` (alias of
  applemusic), ``dramaboxshare``, ``dramafren``, ``flextv``,
  ``flickreels``, ``senthamil``, ``xhs`` (alias of rednote) and
  ``cinesubz`` download URLs. Each is classified locally, its
  canonical id extracted where the URL carries one, and an ordered
  rung/download plan returned — a labelled plan only. No bytes are
  claimed fetched and no pirate source is ever returned; the rungs
  name lawful discovery (streaming organ, page metadata, the
  platform's own public page) in the order Devon would try them.
* ``senthamil`` search (q/page) and ``cinesubz`` base/search:
  labelled search plans over the same lawful rungs — no results
  are invented for a source Devon does not query.
* ``snapinfo``: username presence only where the public Snapchat
  profile page itself proves it (HTTP 200 and the username in the
  page). Anything else is ``unknown`` — absence is never claimed.
* ``apkversions`` / ``fdroid``: F-Droid's public repo surface —
  the per-package API (version history) and the public package
  search page (package ids parsed from its links). Shapes are
  fixture-pinned in tests; live proof is owed and named as such.
* ``shoob`` base/series/inventory/user: mapped onto the native
  ``card_arena`` organ (catalog search grouped by series,
  collection as inventory, profile as user). The shoob user_id is
  read as a Devon player name, never as a shoob.gg account — that
  identity gap is named on every such row.

Network safety: only http/https, host must resolve to public
addresses (private/loopback/link-local/reserved refused, checked
per redirect hop; fake-IP egress 198.18/15 only with DoH-verified
global A/AAAA answers, never trusted by itself), response bodies capped, timeouts capped.
Every row names its rung, retrieval time and proof level.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

__all__ = ["classify_url", "download_plan", "parity_missing", "register"]

_UA = "nomorals-devon-parity-missing/1.0"
_MAX_BYTES = 512_000
_MAX_TIMEOUT = 10.0
_MAX_REDIRECTS = 3

#: family -> (host suffixes, alias-of or None, ordered rung chain).
#: Rungs are lawful discovery only; a plan never names a pirate
#: source and never claims bytes.
_FAMILIES: dict[str, tuple[tuple[str, ...], str | None,
                           tuple[str, ...]]] = {
    "apple": (("music.apple.com", "apple.com"), "applemusic",
              ("music-meta", "page-meta")),
    "dramaboxshare": (("dramaboxshare.com", "dramabox.com"), None,
                      ("streaming-discovery", "page-meta")),
    "dramafren": (("dramafren.com",), None,
                  ("streaming-discovery", "page-meta")),
    "flextv": (("flextv.cc", "flextv.com"), None,
               ("streaming-discovery", "page-meta")),
    "flickreels": (("flickreels.com",), None,
                   ("streaming-discovery", "page-meta")),
    "senthamil": (("senthamil.com",), None,
                  ("streaming-discovery", "page-meta")),
    "xhs": (("xiaohongshu.com", "xhslink.com"), "rednote",
            ("social-adapter", "page-meta")),
    "cinesubz": (("cinesubz.co", "cinesubz.com"), None,
                 ("streaming-discovery", "subtitle-meta",
                  "page-meta")),
}

_ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "apple": re.compile(r"/(?:album|song|playlist|artist)/"
                        r"[^/]+/(\d{5,20})"),
    "dramaboxshare": re.compile(r"/(?:drama|episode|share|watch)/"
                                r"([A-Za-z0-9_-]{2,64})"),
    "dramafren": re.compile(r"/(?:drama|episode|watch)/"
                            r"([A-Za-z0-9_-]{2,64})"),
    "flextv": re.compile(r"/(?:drama|episode|watch|play)/"
                         r"([A-Za-z0-9_-]{2,64})"),
    "flickreels": re.compile(r"/(?:reel|episode|watch|play)/"
                             r"([A-Za-z0-9_-]{2,64})"),
    "senthamil": re.compile(r"/(?:movie|episode|watch)/"
                            r"([A-Za-z0-9_-]{3,96})"),
    "xhs": re.compile(r"/(?:explore|discovery/item)/"
                      r"([A-Za-z0-9]{8,40})"),
    "cinesubz": re.compile(r"/(?:movies|tvshows|download)/"
                           r"([A-Za-z0-9_-]{3,96})"),
}

Fetcher = Callable[[str, float], tuple[int, dict[str, str], bytes]]
Arena = Callable[..., dict[str, Any]]


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _timeout(value: Any) -> float:
    try:
        return max(0.5, min(_MAX_TIMEOUT, float(value)))
    except (TypeError, ValueError):
        return 6.0


def _page(value: Any) -> int:
    try:
        return max(1, min(1000, int(value)))
    except (TypeError, ValueError):
        return 1


#: Some egress proxies answer every public hostname with a fake IP
#: from benchmarking space and route by hostname/SNI. That range is
#: never public by itself: it may be used only when a trusted DoH
#: resolver independently proves every A/AAAA answer is global.
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_DOH_URL = "https://dns.google/resolve"
_HOST_RE = re.compile(
    r"(?=.{1,253}\Z)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")


def _doh_addresses(host: str, timeout: float) -> list[Any]:
    """A+AAAA answers from dns.google over HTTPS (TLS-verified,
    redirects refused, body capped). Raises ValueError on any
    malformed, error-status, or empty answer — fail closed."""
    addresses: list[Any] = []
    for qtype, rtype in (("A", 1), ("AAAA", 28)):
        url = (_DOH_URL + "?name=" + urllib.parse.quote(host)
               + "&type=" + qtype)
        request = urllib.request.Request(
            url, headers={"User-Agent": _UA,
                          "Accept": "application/dns-json"})

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args: Any, **kw: Any) -> None:
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(request,
                             timeout=max(0.5, min(3.0, timeout))) as resp:
                if resp.status != 200:
                    raise ValueError(f"DoH HTTP {resp.status}")
                payload = json.loads(resp.read(65_536).decode(
                    "utf-8", "replace"))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(
                f"DoH lookup failed: {type(exc).__name__}") from exc
        if not isinstance(payload, dict) or payload.get("Status") != 0:
            raise ValueError("DoH answer status is not NOERROR")
        question = payload.get("Question")
        if (not isinstance(question, list) or len(question) != 1
                or not isinstance(question[0], dict)
                or str(question[0].get("name", "")).rstrip(".").lower()
                != host or question[0].get("type") != rtype):
            raise ValueError("DoH answer question mismatch")
        answers = payload.get("Answer") or []
        if not isinstance(answers, list) or len(answers) > 64:
            raise ValueError("DoH answer shape invalid")
        for answer in answers:
            if not isinstance(answer, dict):
                raise ValueError("DoH answer shape invalid")
            if answer.get("type") == rtype:
                try:
                    addresses.append(
                        ipaddress.ip_address(str(answer.get("data"))))
                except ValueError as exc:
                    raise ValueError(
                        "DoH answer address invalid") from exc
            elif answer.get("type") != 5:  # CNAME chain: A/AAAA decides
                raise ValueError("DoH answer type unexpected")
    if not addresses:
        raise ValueError("DoH returned no A/AAAA addresses")
    return addresses


def _public_host(host: str, timeout: float = 3.0,
                 resolver: Any = None, doh: Any = None) -> str | None:
    """SSRF guard. Normally every locally resolved address must be
    global. Sole exception: a fake-IP egress proxy answers from
    198.18.0.0/15; then (and only then) trusted DoH must prove
    every public A/AAAA answer global. Any other non-public local
    address, a literal non-public IP, or a failed/private DoH
    answer refuses — the guard is never relaxed to the fake range.
    ``resolver``/``doh`` are test seams returning IP strings."""
    host = str(host or "").strip().lower().rstrip(".")
    if not host or len(host) > 253:
        return "host missing or too long"
    if host == "localhost" or host.endswith((".local", ".localhost")):
        return "local hosts are refused"
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return (None if literal.is_global else
                f"host resolves to non-public address {literal}")
    if not _HOST_RE.fullmatch(host):
        return "host is not a valid public hostname"
    try:
        if resolver is not None:
            raw = list(resolver(host))
        else:
            infos = socket.getaddrinfo(
                host, None, proto=socket.IPPROTO_TCP)
            raw = [info[4][0] for info in infos]
        local = [ipaddress.ip_address(str(addr)) for addr in raw]
    except (OSError, ValueError) as exc:
        return f"dns resolution failed: {exc}"
    if not local:
        return "dns resolution returned no addresses"
    fake = False
    for addr in local:
        if addr.is_global:
            continue
        if isinstance(addr, ipaddress.IPv4Address) and addr in _FAKE_IP_NET:
            fake = True
            continue
        return f"host resolves to non-public address {addr}"
    if not fake:
        return None
    try:
        verified = [ipaddress.ip_address(str(addr)) for addr in
                    (doh(host, timeout) if doh is not None
                     else _doh_addresses(host, timeout))]
    except Exception as exc:
        return ("host resolves via fake-IP egress and DoH public "
                f"verification failed: {exc}")
    if not verified:
        return ("host resolves via fake-IP egress and DoH returned "
                "no public addresses")
    for addr in verified:
        if not addr.is_global:
            return ("host resolves via fake-IP egress but DoH "
                    f"answer is non-public address {addr}")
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
        problem = _public_host(parsed.hostname, timeout)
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


def _row(rung: str, data: Any, proof: str, **extra: Any) -> dict[str, Any]:
    out = {"ok": True, "rung": rung, "retrieved_at": _now(),
           "proof_level": proof, "data": data}
    out.update(extra)
    return out


def classify_url(url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        return _err("bad_input", "a full http/https URL is required")
    if parsed.username or parsed.password:
        return _err("bad_input", "URLs with credentials are refused")
    for family, (suffixes, alias_of, rungs) in _FAMILIES.items():
        if any(host == s or host.endswith("." + s) for s in suffixes):
            match = _ID_PATTERNS[family].search(
                parsed.path + "?" + parsed.query)
            return {"ok": True, "family": family, "alias_of": alias_of,
                    "host": host,
                    "canonical_id": match.group(1) if match else None,
                    "rungs": list(rungs)}
    return _err("bad_input",
                f"host {host!r} is not a parity-missing family; "
                f"known: {', '.join(sorted(_FAMILIES))}")


def download_plan(url: str, family: str = "") -> dict[str, Any]:
    """Ordered rung plan for one URL — labelled plan, no bytes
    claimed, no pirate source returned, provenance on the row."""
    plan = classify_url(url)
    if not plan.get("ok"):
        return plan
    if family and plan["family"] != family:
        return _err("bad_input",
                    f"URL classifies as {plan['family']!r}, "
                    f"not {family!r}")
    plan.update({
        "action": "plan",
        "url": str(url).strip(),
        "rung": "local-classification",
        "retrieved_at": _now(),
        "proof_level": "local classification of the URL itself; "
                       "no rung has been run",
        "claim": "plan only — no bytes fetched and no download "
                 "source returned; run the named lawful rungs in "
                 "order and report the first that proves media",
        "provenance": "family/host/canonical_id read from the "
                      "supplied URL; rungs are Devon's declared "
                      "discovery order for this family",
    })
    return plan


def _search_plan(family: str, query: str, page: int) -> dict[str, Any]:
    """senthamil/cinesubz search slice: a labelled plan over lawful
    rungs. Devon does not query the pirate index, so no result
    rows are invented."""
    text = query.strip()
    if not text or len(text) > 160:
        return _err("bad_input", f"{family} search needs a query (q)")
    _suffixes, alias_of, rungs = _FAMILIES[family]
    return _row(
        "local-search-plan",
        {"family": family, "alias_of": alias_of, "query": text,
         "page": page, "rungs": list(rungs), "results": []},
        "labelled plan; no source queried, no results claimed",
        action=f"{family}_search",
        claim="search plan only — run streaming-discovery with "
              "this query for lawful sources; the third-party "
              "index itself is not queried and no pirate source "
              "is returned")


def _snapinfo(username: str, timeout: float,
              fetcher: Fetcher | None) -> dict[str, Any]:
    """Presence only where the public profile page proves it."""
    name = username.strip().lstrip("@").lower()
    if not re.fullmatch(r"[a-z][a-z0-9._-]{2,14}", name):
        return _err("bad_input",
                    "snapinfo needs a Snapchat username "
                    "(3-15 chars, starts with a letter)")
    url = f"https://www.snapchat.com/add/{name}"
    try:
        status, _headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:  # noqa: BLE001 - rung down is named
        return _err("rung_down",
                    f"snapchat public profile: "
                    f"{type(exc).__name__}: {exc}")
    proved = status == 200 and name.encode() in body.lower()
    return _row(
        "snapchat-public-profile",
        {"username": name, "url": url,
         "verdict": "present" if proved else "unknown",
         "http_status": status},
        "public page fetched; shape fixture-pinned, live proof owed",
        action="snapinfo",
        claim="present only where the public profile page itself "
              "proves it; anything else is unknown — absence is "
              "never claimed")


_PACKAGE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+")


def _apkversions(package: str, timeout: float,
                 fetcher: Fetcher | None) -> dict[str, Any]:
    pkg = package.strip()
    if not _PACKAGE.fullmatch(pkg) or len(pkg) > 160:
        return _err("bad_input",
                    "apkversions needs an Android package id "
                    "like org.example.app")
    url = f"https://f-droid.org/api/v1/packages/{pkg}"
    try:
        status, _headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:  # noqa: BLE001 - rung down is named
        return _err("rung_down",
                    f"f-droid package api: {type(exc).__name__}: {exc}")
    if status == 404:
        return _err("not_found",
                    f"{pkg} is not in the F-Droid repo index "
                    f"(other repos are not claimed checked)")
    if status != 200:
        return _err("rung_down", f"f-droid package api: HTTP {status}")
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return _err("rung_down", "f-droid package api: non-JSON")
    versions = []
    for row in (data or {}).get("packages", [])[:50]:
        versions.append({
            "version_name": row.get("versionName"),
            "version_code": row.get("versionCode"),
        })
    if not versions:
        return _err("not_found",
                    f"f-droid lists no versions for {pkg}")
    return _row(
        "f-droid-package-api",
        {"package": pkg, "suggested_version_code":
         (data or {}).get("suggestedVersionCode"),
         "versions": versions, "count": len(versions)},
        "public repo API; shape fixture-pinned, live proof owed",
        action="apkversions",
        claim="versions as the F-Droid repo index lists them; "
              "no APK bytes fetched or returned")


def _fdroid(query: str, package: str, timeout: float,
            fetcher: Fetcher | None) -> dict[str, Any]:
    if package.strip():
        return _apkversions(package, timeout, fetcher)
    text = query.strip()
    if _PACKAGE.fullmatch(text):
        return _apkversions(text, timeout, fetcher)
    if not text or len(text) > 120:
        return _err("bad_input",
                    "fdroid needs a search query (q) or a package id")
    # Live proof 2026-12-26: f-droid.org/en/packages/?q= ignores q
    # server-side (JS search) and returns the generic listing, so
    # parsing it fabricates unrelated "results". The dedicated
    # search host renders results server-side.
    url = ("https://search.f-droid.org/?q="
           + urllib.parse.quote(text))
    try:
        status, _headers, body = _fetch(url, timeout, fetcher)
    except Exception as exc:  # noqa: BLE001 - rung down is named
        return _err("rung_down",
                    f"f-droid search page: {type(exc).__name__}: {exc}")
    if status != 200:
        return _err("rung_down", f"f-droid search page: HTTP {status}")
    html = body.decode("utf-8", "replace")
    seen: list[str] = []
    for pkg in re.findall(
            r"/en/packages/([a-zA-Z0-9_.]+)/?(?=[\"\'\s<>])", html):
        if _PACKAGE.fullmatch(pkg) and pkg not in seen:
            seen.append(pkg)
    return _row(
        "f-droid-search",
        {"query": text,
         "packages": [{"package": pkg,
                       "url": f"https://f-droid.org/en/packages/{pkg}/"}
                      for pkg in seen[:25]],
         "count": min(len(seen), 25),
         "truncated": len(seen) > 25},
        "public search page parsed; shape fixture-pinned, "
        "live proof owed",
        action="fdroid",
        claim="package ids parsed from the public F-Droid search "
              "page links; ranking is F-Droid's, not Devon's")


def _arena(arena: Arena | None) -> Arena:
    if arena is not None:
        return arena
    from nomorals.tools.card_arena import card_arena_query

    return card_arena_query


_SHOOB_GAP = ("shoob user_id is read as a Devon card-arena player "
              "name; it is not a shoob.gg account and none is wrapped")


def _shoob(action: str, query: str, page: int, limit: int,
           offset: int, player: str,
           arena: Arena | None) -> dict[str, Any]:
    """shoob base/series/inventory/user over native card_arena."""
    call = _arena(arena)
    if action == "shoob":
        out = call(action="status", query="", limit=limit,
                   offset=offset)
        return _row("card-arena-native",
                    {"slice": "base", "page": page, "arena": out},
                    "native organ; no third-party account",
                    action="shoob", claim=_SHOOB_GAP)
    if action == "shoob_series":
        text = query.strip()
        if not text:
            return _err("bad_input", "shoob series needs a query (q)")
        out = call(action="search", query=text, limit=25, offset=0)
        if not out.get("ok"):
            return out
        cards = (out.get("data") or {}).get("cards") or out.get(
            "cards") or []
        series: dict[str, list[Any]] = {}
        for card in cards:
            if isinstance(card, dict):
                series.setdefault(
                    str(card.get("series") or "series unknown"),
                    []).append(card)
        rows = [{"series": name, "cards": group}
                for name, group in sorted(series.items())]
        start = offset + (page - 1) * limit
        return _row("card-arena-native",
                    {"slice": "series", "query": text, "page": page,
                     "series": rows[start:start + limit],
                     "count": len(rows)},
                    "native catalog (AniList rung inside card_arena)",
                    action="shoob_series", claim=_SHOOB_GAP)
    if action == "shoob_inventory":
        if not player.strip():
            return _err("bad_input",
                        "shoob inventory needs user_id (Devon player)")
        out = call(action="collection", query="", player=player,
                   limit=100, offset=0)
        if not out.get("ok"):
            return out
        cards = (out.get("data") or {}).get("cards") or out.get(
            "cards") or []
        text = query.strip().lower()
        if text:
            cards = [c for c in cards if isinstance(c, dict) and text
                     in str(c.get("name") or "").lower()]
        start = offset + (page - 1) * limit
        return _row("card-arena-native",
                    {"slice": "inventory", "user_id": player,
                     "search": query.strip() or None, "page": page,
                     "cards": cards[start:start + limit],
                     "count": len(cards)},
                    "native collection store", action="shoob_inventory",
                    claim=_SHOOB_GAP)
    if action == "shoob_user":
        if not player.strip():
            return _err("bad_input",
                        "shoob user needs id (Devon player)")
        out = call(action="profile", query="", player=player,
                   limit=limit, offset=offset)
        if not out.get("ok"):
            return out
        return _row("card-arena-native",
                    {"slice": "user", "id": player, "profile": out},
                    "native profile store", action="shoob_user",
                    claim=_SHOOB_GAP)
    return _err("bad_input", f"unknown shoob action {action!r}")


_ACTIONS = (
    "status", "plan", "apple", "dramaboxshare", "dramafren",
    "flextv", "flickreels", "senthamil", "xhs", "cinesubz",
    "cinesubz_search", "cinesubz_download", "snapinfo",
    "apkversions", "fdroid", "shoob", "shoob_series",
    "shoob_inventory", "shoob_user",
)


def parity_missing(action: str = "status", query: str = "",
                   url: str = "", username: str = "",
                   package: str = "", player: str = "",
                   page: int = 1, limit: int = 8, offset: int = 0,
                   timeout: float = 6.0,
                   fetcher: Fetcher | None = None,
                   arena: Arena | None = None) -> dict[str, Any]:
    act = str(action or "status").strip().lower()
    query = str(query or "")
    url = str(url or "").strip() or (
        query.strip() if query.strip().startswith(("http://", "https://"))
        else "")
    if len(query) > 2048 or len(url) > 2048:
        return _err("bad_input", "query/url too long (cap 2048)")
    limit = max(1, min(50, int(limit or 8)))
    offset = max(0, int(offset or 0))
    page = _page(page)
    if act == "status":
        return {"ok": True, "action": "status",
                "families": {
                    "url_plan": sorted(_FAMILIES),
                    "search_plan": ["senthamil", "cinesubz_search"],
                    "presence": ["snapinfo"],
                    "apps": ["apkversions", "fdroid"],
                    "shoob_native": ["shoob", "shoob_series",
                                     "shoob_inventory",
                                     "shoob_user"]},
                "actions": list(_ACTIONS),
                "proof_level": "plans are local classification; "
                               "snapinfo/fdroid shapes are "
                               "fixture-pinned with live proof "
                               "owed; shoob rows are the native "
                               "card_arena organ",
                "claim": "every row names rung + proof level; "
                         "plans claim no bytes and return no "
                         "pirate source; absence is never claimed"}
    if act == "plan":
        return download_plan(url)
    if act in _FAMILIES and act not in ("senthamil", "cinesubz"):
        return download_plan(url, family=act)
    if act == "senthamil":
        return (download_plan(url, family="senthamil") if url
                else _search_plan("senthamil", query, page))
    if act == "cinesubz":
        return (download_plan(url, family="cinesubz") if url
                else _row("local-search-plan",
                          {"family": "cinesubz", "page": page,
                           "slices": ["base", "search", "download"],
                           "rungs": list(_FAMILIES["cinesubz"][2])},
                          "labelled plan; no source queried",
                          action="cinesubz",
                          claim="base slice: use cinesubz_search "
                                "with q or cinesubz_download "
                                "with a URL for the ordered "
                                "lawful rung plan"))
    if act == "cinesubz_search":
        return _search_plan("cinesubz", query, page)
    if act == "cinesubz_download":
        return download_plan(url, family="cinesubz")
    if act == "snapinfo":
        return _snapinfo(username or query, _timeout(timeout), fetcher)
    if act == "apkversions":
        return _apkversions(package or query, _timeout(timeout),
                            fetcher)
    if act == "fdroid":
        return _fdroid(query, package, _timeout(timeout), fetcher)
    if act.startswith("shoob"):
        return _shoob(act, query, page, limit, offset,
                      player or username, arena)
    return _err("bad_input",
                f"unknown action {act!r}; try status")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "parity_missing",
        description=(
            "Pakidev missing-slices parity. Plain words: 'download "
            "plan for <apple music / dramaboxshare / dramafren / "
            "flextv / flickreels / senthamil / xhs / cinesubz url>' "
            "(labelled rung plan, no bytes claimed, no pirate "
            "source), 'senthamil search <title>', 'cinesubz search "
            "<title>', 'snapinfo <username>' (presence only where "
            "the public profile proves it, absence never claimed), "
            "'apk versions for org.example.app', 'fdroid search "
            "<app>', 'shoob series <title>', 'shoob inventory for "
            "<player>', 'shoob user <player>' (native card arena; "
            "user_id is a Devon player, not a shoob.gg account). "
            "Every row names its rung and proof level."),
        capability=Capability.NET_OUT,
        action_capabilities={
            "plan": Capability.NET_OUT,
            "snapinfo": Capability.NET_OUT,
            "apkversions": Capability.NET_OUT,
            "fdroid": Capability.NET_OUT,
            "shoob_inventory": Capability.DB_READ,
            "shoob_user": Capability.DB_READ,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "net.url", "app.package",
                       "game.player"],
            "outputs": ["media.plan", "info.record", "app.versions",
                        "game.collection", "game.profile"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|plan|apple|dramaboxshare|"
                      "dramafren|flextv|flickreels|senthamil|xhs|"
                      "cinesubz|cinesubz_search|cinesubz_download|"
                      "snapinfo|apkversions|fdroid|shoob|"
                      "shoob_series|shoob_inventory|shoob_user",
            "query": "str — title/search text or package id",
            "url": "str — family URL for plan actions",
            "username": "str — snapinfo username / shoob player",
            "package": "str — Android package id",
            "player": "str — Devon player for shoob slices",
            "page": "int — 1-based page (search/inventory)",
            "limit": "int — max rows (cap 50)",
            "offset": "int — row offset",
            "timeout": "float — seconds, capped at 10",
        },
        examples=["download plan for an xhs link",
                  "snapinfo octocat",
                  "apk versions for org.fdroid.fdroid",
                  "shoob inventory for Anu"],
    )
    def parity_missing_tool(action: str = "status", query: str = "",
                            url: str = "", username: str = "",
                            package: str = "", player: str = "",
                            page: int = 1, limit: int = 8,
                            offset: int = 0,
                            timeout: float = 6.0) -> dict[str, Any]:
        return parity_missing(action=action, query=query, url=url,
                              username=username, package=package,
                              player=player, page=page, limit=limit,
                              offset=offset, timeout=timeout)
