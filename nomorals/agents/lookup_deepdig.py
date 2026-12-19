"""Deep-dig fetchers behind /lookup (slices 1+2, 2026-12-02).

The dossier used to stop at the Telegram surface + the local ledger:
identity, presence, phone routes, wa.me / fragment pivots, a pivot
confidence from ten signals.  The owner called that child's play — a
lookup should dig everything out.  These fetchers are the dig:

- message dig: what was SAID about / by the account, out of the
  userbot's server-side archive (``messages.SearchGlobal`` — the
  adapter already had it; the lookup never called it);
- stories: the account's live stories right now (userbot only);
- username sweep: the @handle's life on the rest of the internet
  (``search.osint.UsernameSweepAdapter`` — sherlock / maigret /
  25-site hand sweep — keyless, public pages only; the lookup never
  called it);
- numverify: carrier / line type / location for a number (keyed rung
  — ``NM_NUMVERIFY_API_KEY``; missing key skips honestly);
- local depth: detail the local DB already holds but the dossier never
  showed — warn reasons, strike rules, per-group activity, reputation
  records.

Every fetcher returns a dict with a ``status`` (``found`` /
``not_found`` / ``down`` / ``skipped`` / ``error``) and a ``tried``
line naming the rung hit-or-miss, so no dossier field ever ends at a
bare "not visible".  No fetcher ever raises: a dead rung is a status,
never a broken dossier.  The bot session cannot do the message dig or
stories (bots cannot call those) — the userbot is a BONUS there, never
a dependency.
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from typing import Any

from ..core.limits import register_cap, take, tail

#: Registered caps (slice 23); 0 = unlimited (see the call sites for
#: the per-backend translation — Telegram's SearchGlobal takes at
#: most 100 per request, the username sweep is bounded by its site
#: list, so "unlimited" means the backend's own maximum).
MESSAGE_DIG_LIMIT = register_cap(
    "NM_AGENTS_LOOKUP_MESSAGE_DIG_LIMIT", 5, area="agents",
    what="most message-dig hits per lookup (0 = unlimited)",
)
SWEEP_LIMIT = register_cap(
    "NM_AGENTS_LOOKUP_SWEEP_LIMIT", 8, area="agents",
    what="most username-sweep hits per lookup (0 = unlimited)",
)
LOCAL_DETAIL_LIMIT = register_cap(
    "NM_AGENTS_LOOKUP_LOCAL_DETAIL_LIMIT", 3, area="agents",
    what="most warns/strikes/activity records shown per local lookup (0 = unlimited)",
)
_SNIPPET_LEN = 120
# LeakCheck / Hudson Rock / Truecaller all bot-block plain-urllib
# requests from this box (Cloudflare 1010 / closed connections);
# a browser UA passes.  The repo's osint _get already sends one;
# the direct urlopen calls here send the same.
_BROWSER_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) "
               "AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/120.0 Safari/537.36"}


def _env_key(*names: str) -> str:
    """First set env var among ``names`` — the alias resolver.

    The repo drifted into two spellings for the same leak-service
    keys (``NM_DEHASHED_API_KEY`` vs ``NM_DEHASHED_KEY``, same for
    LeakCheck / IntelX).  The ``_API_KEY`` spelling is canonical
    (it is what provisioning registers); the ``_KEY`` spelling is
    kept as a backwards-compatible alias, never a third spelling.
    """
    for name in names:
        value = os.environ.get(name, "") or ""
        if value.strip():
            return value.strip()
    return ""


def _fmt_ts(ts: Any) -> str:
    """One date, UTC, no invented precision: ``2026-12-02``."""
    try:
        value = float(ts or 0)
    except (TypeError, ValueError):
        return "no date"
    if not value:
        return "no date"
    return time.strftime("%Y-%m-%d", time.gmtime(value))


def _clip(text: str, limit: int = _SNIPPET_LEN) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _msg_field(msg: Any, name: str, default: Any = "") -> Any:
    """One field off a ChatMessage (or a dict-shaped fake in tests)."""
    if isinstance(msg, dict):
        return msg.get(name, default)
    return getattr(msg, name, default)


def message_dig(adapter: Any, *, username: str = "",
                name: str = "", target_id: str = "") -> dict[str, Any]:
    """Mentions of the account across the userbot's archive.

    One ``search_global`` for the @handle when one is known, else the
    display name.  Hits carry chat title, sender, text and date; a hit
    whose sender id IS the target is marked "from them", the rest are
    "about them".  ``down`` when the userbot is absent or has no search
    — the dossier continues without it.
    """
    query = ("@" + str(username or "").strip().lstrip("@")
             if (username or "").strip() else str(name or "").strip())
    if not query:
        return {"status": "not_found", "hits": [], "query": "",
                "tried": "message dig: no handle or name to search"}
    if adapter is None:
        return {"status": "down", "hits": [], "query": query,
                "tried": "message dig: userbot down"}
    fn = getattr(adapter, "search_global", None)
    if fn is None:
        return {"status": "down", "hits": [], "query": query,
                "tried": "message dig: userbot has no search"}
    try:
        res = fn(query, limit=MESSAGE_DIG_LIMIT or 100) or {}
    except Exception as exc:  # noqa: BLE001 - a failed dig is a status
        return {"status": "error", "hits": [], "query": query,
                "tried": "message dig: failed (" +
                         _clip(str(exc), 60) + ")"}
    if not isinstance(res, dict) or not res.get("ok"):
        err = ""
        if isinstance(res, dict):
            err = str(res.get("error") or "")
        return {"status": "error", "hits": [], "query": query,
                "tried": "message dig: no answer" +
                         (f" ({_clip(err, 60)})" if err else "")}
    hits: list[dict[str, Any]] = []
    for msg in res.get("messages") or []:
        chat = _msg_field(msg, "chat", None)
        chat_title = ""
        if chat is not None:
            chat_title = str(_msg_field(chat, "title", "") or "")
        sender_id = str(_msg_field(msg, "sender_id", "") or "")
        sender = str(_msg_field(msg, "sender", "") or "")
        hits.append({
            "chat": chat_title or "unknown chat",
            "sender": sender or "unknown sender",
            "from_target": bool(target_id and sender_id
                               and sender_id == str(target_id)),
            "text": _clip(_msg_field(msg, "text", "")),
            "ts": _msg_field(msg, "ts", None),
            "date": _fmt_ts(_msg_field(msg, "ts", None)),
        })
    if hits:
        return {"status": "found", "hits": hits, "query": query,
                "total": res.get("total", len(hits)),
                "tried": f"message dig: {len(hits)} hit" +
                         ("s" if len(hits) != 1 else "")}
    return {"status": "not_found", "hits": [], "query": query,
            "total": 0,
            "tried": "message dig: no mentions of " + query}


def stories_now(adapter: Any, target_id: str) -> dict[str, Any]:
    """The account's live stories right now (userbot only).

    ``fetch_active_stories`` sweeps every peer's live stories; this
    filters to the target poster.  ``down`` when the userbot is absent
    or has no story sweep — the bot session cannot read stories at
    all, so there is no spine rung here, only the bonus.
    """
    if adapter is None:
        return {"status": "down", "stories": [],
                "tried": "stories: userbot down"}
    fn = getattr(adapter, "fetch_active_stories", None)
    if fn is None:
        return {"status": "down", "stories": [],
                "tried": "stories: userbot has no story sweep"}
    try:
        all_stories = fn() or []
    except Exception as exc:  # noqa: BLE001 - a failed sweep is a status
        return {"status": "error", "stories": [],
                "tried": "stories: failed (" +
                         _clip(str(exc), 60) + ")"}
    mine = [s for s in all_stories
            if isinstance(s, dict)
            and str(s.get("poster_id") or "") == str(target_id)]
    stories = [{
        "story_id": str(s.get("story_id") or ""),
        "kind": str(s.get("kind") or ""),
        "date": _fmt_ts(s.get("ts")),
        "ts": s.get("ts"),
    } for s in mine]
    if stories:
        return {"status": "found", "stories": stories,
                "tried": f"stories: {len(stories)} live"}
    return {"status": "not_found", "stories": [],
            "tried": "stories: none live for this account"}


def username_sweep(username: str) -> dict[str, Any]:
    """The @handle on the rest of the internet (keyless sweep).

    ``UsernameSweepAdapter`` — sherlock, then maigret, then the
    built-in 25-site hand sweep — public profile pages only.  Each hit
    names its site, URL and the engine that found it.
    """
    user = str(username or "").strip().lstrip("@")
    if not user:
        return {"status": "not_found", "hits": [], "engine": "",
                "tried": "username sweep: no handle to sweep"}
    try:
        from ..search.osint import UsernameSweepAdapter

        found = UsernameSweepAdapter().search(
            user, limit=SWEEP_LIMIT or 1_000_000) or []
    except Exception as exc:  # noqa: BLE001 - a failed sweep is a status
        return {"status": "error", "hits": [], "engine": "",
                "tried": "username sweep: failed (" +
                         _clip(str(exc), 60) + ")"}
    hits: list[dict[str, Any]] = []
    engines: list[str] = []
    for hit in found:
        provenance = getattr(hit, "provenance", None) or {}
        if isinstance(provenance, dict):
            url = str(provenance.get("url") or "")
            engine = str(provenance.get("engine") or "")
        else:
            url, engine = "", ""
        title = str(getattr(hit, "title", "") or "")
        site = (title.rsplit(" on ", 1)[-1].strip()
                if " on " in title else title)
        hits.append({"site": site or "unknown site",
                     "url": url, "title": title})
        if engine and engine not in engines:
            engines.append(engine)
    engine = engines[0] if engines else ""
    if hits:
        return {"status": "found", "hits": hits, "engine": engine,
                "tried": f"username sweep: {len(hits)} site" +
                         ("s" if len(hits) != 1 else "") +
                         (f" ({engine})" if engine else "")}
    return {"status": "not_found", "hits": [], "engine": engine,
            "tried": "username sweep: no public profiles for @" + user}


def numverify_lookup(phone: str, *, api_key: str | None = None,
                     opener: Any = None) -> dict[str, Any]:
    """Carrier / line type / location for a number (KEYED rung).

    ``GET api.numverify.com/v1/validate`` — needs
    ``NM_NUMVERIFY_API_KEY``.  No key: the rung skips honestly and
    says so; the dossier never pretends the check ran.  ``opener`` is
    the injectable fetch (tests stub it; production uses urlopen).

    FREE TIER: the same key works on Numverify's free plan —
    100 requests/month, $0, no credit card, non-commercial use
    (the paid validate endpoint is what this rung calls; there
    is no separate free endpoint, only the quota).  When the
    month's quota is spent Numverify answers ``success: false``
    with error code 104 ("monthly usage limit reached") — that
    reads as ``blocked`` naming the quota, never as a clean
    "not valid".  Error 101 is the missing-key shape.
    """
    key = (api_key if api_key is not None
           else os.environ.get("NM_NUMVERIFY_API_KEY", "") or "")
    if not key:
        return {"status": "skipped", "detail": {},
                "tried": "numverify: skipped — no key "
                         "(NM_NUMVERIFY_API_KEY)"}
    number = str(phone or "").strip()
    if not number:
        return {"status": "not_found", "detail": {},
                "tried": "numverify: no number on file to check"}
    url = ("https://api.numverify.com/v1/validate?access_key="
           + urllib.parse.quote(key)
           + "&number=" + urllib.parse.quote(number)
           + "&format=1")
    try:
        if opener is not None:
            raw = opener(url)
            data = raw if isinstance(raw, dict) else json.loads(raw)
        else:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Devon-lookup/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - a dead API is a status
        return {"status": "blocked", "detail": {},
                "tried": "numverify: no answer"}
    if not isinstance(data, dict) or not data.get("valid"):
        error = data.get("error") if isinstance(data, dict) else None
        code = None
        if isinstance(error, dict):
            try:
                code = int(error.get("code") or 0)
            except (TypeError, ValueError):
                code = None
        if code == 104:
            return {"status": "blocked", "detail": {},
                    "tried": "numverify: monthly quota reached "
                             "(free tier: 100 requests/month — the "
                             "quota renews next month; paid plans "
                             "start at $14.99/mo for 5,000)"}
        if code == 101:
            return {"status": "blocked", "detail": {},
                    "tried": "numverify: key rejected "
                             "(NM_NUMVERIFY_API_KEY)"}
        return {"status": "not_found", "detail": {},
                "tried": "numverify: number not valid"}
    detail = {
        "carrier": str(data.get("carrier") or ""),
        "line_type": str(data.get("line_type") or ""),
        "country": str(data.get("country_name") or ""),
        "location": str(data.get("location") or ""),
    }
    text = ", ".join(v for v in (
        detail["carrier"],
        detail["line_type"],
        detail["country"],
        detail["location"]) if v) or "valid number"
    return {"status": "found", "detail": detail,
            "tried": "numverify: " + text}


def breach_check(username: str = "", phone: str = "", *,
                 leakcheck_search: Any = None,
                 hudsonrock_fetch: Any = None,
                 dehashed_fetch: Any = None,
                 intelx_fetch: Any = None,
                 dehashed_email: str | None = None,
                 dehashed_key: str | None = None,
                 intelx_key: str | None = None,
                 leakcheck_pro_key: str | None = None,
                 ) -> dict[str, Any]:
    """Breach / leak exposure for a handle or a number (slice 2).

    Four rungs, each reporting its own status — a hit is never
    invented and a miss names the rung:

    - LeakCheck public API (KEYLESS, browser UA): the @handle and
      the number against the breach corpus.  Proven live from this
      box: ``john`` → 67 breaches; the prove target
      ``PRETONJosh10123`` → not found.  (A plain urllib UA gets
      Cloudflare 1010 from this box; the repo adapter already
      sends a browser UA, so the rung goes through it.)  An HTTP
      failure is now "blocked", never a clean "not found".
    - LeakCheck Pro API v2 (KEYED: ``NM_LEAKCHECK_API_KEY``, Pro
      from $9.99/mo): full breach RECORDS, not just names — a
      record for a @handle can carry a phone field, which is the
      route the Telegram number bots actually use (breach corpus,
      never the Telegram API).  Any phone from a record is
      surfaced as an UNVERIFIED lead, never as a confirmed
      number.  No key: skipped honestly, and the dossier says
      exactly which key unlocks it.
    - Hudson Rock username (KEYLESS, browser UA): is the @handle
      tied to a computer hit by an info-stealer.  Proven live:
      the prove target → "not associated with an info-stealer".
      There is NO search-by-phone endpoint (404, "Cannot GET
      .../search-by-phone") — the phone is not sent there.
    - Dehashed (KEYED: ``NM_DEHASHED_EMAIL`` + ``NM_DEHASHED_API_KEY``,
      Basic auth).  Unauthenticated the API 404s — that is its
      documented no-auth shape, and the route exists.  No key:
      skipped honestly.
    - IntelX phonebook (KEYED: ``NM_INTELX_API_KEY``, ``x-key``
      header).  Unauthenticated it 403s — the route exists.  No
      key: skipped honestly.

    HaveIBeenPwned has NO phone endpoint at all (email/domain
    only, keyed) — it is not a rung here, and a lookup never
    has an email on file anyway.  ``leakcheck_search`` /
    ``hudsonrock_fetch`` / ``dehashed_fetch`` / ``intelx_fetch``
    are the injectable fetches (tests stub them); production
    uses the repo adapter / urlopen.
    """
    rungs: list[dict[str, Any]] = []
    queries: list[tuple[str, str]] = []
    user = str(username or "").strip().lstrip("@")
    number = str(phone or "").strip()
    if user:
        queries.append(("username", user))
    if number:
        queries.append(("phone", number))
    if not queries:
        return {"status": "not_found", "rungs": [],
                "tried": "breach: nothing to check — no handle or "
                         "number on file"}
    # — LeakCheck (keyless) —
    for kind, query in queries:
        if leakcheck_search is not None:
            try:
                hits = leakcheck_search(query) or []
                found = len(hits) > 0
                if found:
                    first = hits[0]
                    snippet = str(getattr(first, "snippet", "") or "")
                    rungs.append({
                        "rung": "leakcheck", "kind": kind,
                        "status": "found", "count": len(hits),
                        "detail": _clip(snippet, 160),
                        "tried": "leakcheck: " + _clip(snippet, 100),
                    })
                else:
                    rungs.append({
                        "rung": "leakcheck", "kind": kind,
                        "status": "not_found", "count": 0, "detail": "",
                        "tried": f"leakcheck: no breach for {kind} "
                                 f"{query}",
                    })
            except Exception as exc:  # noqa: BLE001 - a rung is a status
                rungs.append({
                    "rung": "leakcheck", "kind": kind,
                    "status": "error", "count": 0, "detail": "",
                    "tried": "leakcheck: failed (" +
                             _clip(str(exc), 60) + ")",
                })
        else:
            try:
                from ..search.osint import LeakCheckAdapter

                hits, api_status = LeakCheckAdapter(
                    ).search_with_status(query, limit=5)
                if api_status == "blocked":
                    rungs.append({
                        "rung": "leakcheck", "kind": kind,
                        "status": "blocked", "count": 0, "detail": "",
                        "tried": "leakcheck: no answer — the API "
                                 "did not respond (not a clean "
                                 "negative)",
                    })
                elif hits:
                    snippet = str(
                        getattr(hits[0], "snippet", "") or "")
                    rungs.append({
                        "rung": "leakcheck", "kind": kind,
                        "status": "found", "count": len(hits),
                        "detail": _clip(snippet, 160),
                        "tried": "leakcheck: " + _clip(snippet, 100),
                    })
                else:
                    rungs.append({
                        "rung": "leakcheck", "kind": kind,
                        "status": "not_found", "count": 0, "detail": "",
                        "tried": f"leakcheck: no breach for {kind} "
                                 f"{query}",
                    })
            except Exception as exc:  # noqa: BLE001 - a rung is a status
                rungs.append({
                    "rung": "leakcheck", "kind": kind,
                    "status": "error", "count": 0, "detail": "",
                    "tried": "leakcheck: failed (" +
                             _clip(str(exc), 60) + ")",
                })
    # — LeakCheck Pro (keyed) — full records, may carry a phone —
    pro_key = (leakcheck_pro_key if leakcheck_pro_key is not None
               else _env_key("NM_LEAKCHECK_API_KEY",
                             "NM_LEAKCHECK_KEY"))
    if not pro_key:
        rungs.append({
            "rung": "leakcheck-pro", "kind": "both",
            "status": "skipped", "count": 0, "detail": "",
            "tried": "leakcheck-pro: skipped — no key "
                     "(NM_LEAKCHECK_API_KEY, Pro from $9.99/mo; "
                     "hand it over with /keys set leakcheck)",
        })
    else:
        for kind, query in queries:
            try:
                from ..search.osint import LeakCheckAdapter

                records, api_status = LeakCheckAdapter(
                    ).search_pro(query, api_key=pro_key, limit=5)
                rungs.append(_leakcheck_pro_rung(
                    records, api_status, kind, query))
            except Exception as exc:  # noqa: BLE001 - a rung is a status
                rungs.append({
                    "rung": "leakcheck-pro", "kind": kind,
                    "status": "error", "count": 0, "detail": "",
                    "tried": "leakcheck-pro: failed (" +
                             _clip(str(exc), 60) + ")",
                })
    # — Hudson Rock username (keyless) —
    if user:
        if hudsonrock_fetch is not None:
            try:
                data = hudsonrock_fetch(user)
                rungs.append(_hudsonrock_rung(data))
            except Exception as exc:  # noqa: BLE001 - a rung is a status
                rungs.append({
                    "rung": "hudsonrock", "kind": "username",
                    "status": "error", "count": 0, "detail": "",
                    "tried": "hudsonrock: failed (" +
                             _clip(str(exc), 60) + ")",
                })
        else:
            url = ("https://cavalier.hudsonrock.com/api/json/v2/"
                   "osint-tools/search-by-username?username="
                   + urllib.parse.quote(user))
            try:
                req = urllib.request.Request(url, headers=_BROWSER_UA)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode(
                        "utf-8", "replace"))
                rungs.append(_hudsonrock_rung(data))
            except Exception:  # noqa: BLE001 - a dead API is a status
                rungs.append({
                    "rung": "hudsonrock", "kind": "username",
                    "status": "blocked", "count": 0, "detail": "",
                    "tried": "hudsonrock: no answer",
                })
    # — Dehashed (keyed) —
    email = (dehashed_email if dehashed_email is not None
             else os.environ.get("NM_DEHASHED_EMAIL", "") or "")
    dkey = (dehashed_key if dehashed_key is not None
            else _env_key("NM_DEHASHED_API_KEY", "NM_DEHASHED_KEY"))
    if not (email and dkey):
        rungs.append({
            "rung": "dehashed", "kind": "both",
            "status": "skipped", "count": 0, "detail": "",
            "tried": "dehashed: skipped — no key "
                     "(NM_DEHASHED_EMAIL + NM_DEHASHED_API_KEY)",
        })
    else:
        for kind, query in queries:
            if dehashed_fetch is not None:
                try:
                    data = dehashed_fetch(query)
                    rungs.append(_dehashed_rung(data, kind, query))
                except Exception as exc:  # noqa: BLE001 - a rung is a status
                    rungs.append({
                        "rung": "dehashed", "kind": kind,
                        "status": "error", "count": 0, "detail": "",
                        "tried": "dehashed: failed (" +
                                 _clip(str(exc), 60) + ")",
                    })
            else:
                import base64

                url = ("https://api.dehashed.com/search?query="
                       + urllib.parse.quote(query) + "&size=5")
                creds = base64.b64encode(
                    f"{email}:{dkey}".encode()).decode()
                try:
                    req = urllib.request.Request(
                        url, headers={"Authorization": "Basic " + creds,
                                      "User-Agent": _BROWSER_UA[
                                          "User-Agent"]})
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        data = json.loads(resp.read().decode(
                            "utf-8", "replace"))
                    rungs.append(_dehashed_rung(data, kind, query))
                except urllib.error.HTTPError as exc:
                    if exc.code in (401, 403):
                        rungs.append({
                            "rung": "dehashed", "kind": kind,
                            "status": "blocked", "count": 0, "detail": "",
                            "tried": "dehashed: key rejected",
                        })
                    else:
                        rungs.append({
                            "rung": "dehashed", "kind": kind,
                            "status": "blocked", "count": 0, "detail": "",
                            "tried": "dehashed: no answer",
                        })
                except Exception:  # noqa: BLE001 - a dead API is a status
                    rungs.append({
                        "rung": "dehashed", "kind": kind,
                        "status": "blocked", "count": 0, "detail": "",
                        "tried": "dehashed: no answer",
                    })
    # — IntelX phonebook (keyed) —
    ikey = (intelx_key if intelx_key is not None
            else _env_key("NM_INTELX_API_KEY", "NM_INTELX_KEY"))
    if not ikey:
        rungs.append({
            "rung": "intelx", "kind": "both",
            "status": "skipped", "count": 0, "detail": "",
            "tried": "intelx: skipped — no key (NM_INTELX_API_KEY)",
        })
    else:
        for kind, query in queries:
            if intelx_fetch is not None:
                try:
                    data = intelx_fetch(query)
                    rungs.append(_intelx_rung(data, kind, query))
                except Exception as exc:  # noqa: BLE001 - a rung is a status
                    rungs.append({
                        "rung": "intelx", "kind": kind,
                        "status": "error", "count": 0, "detail": "",
                        "tried": "intelx: failed (" +
                                 _clip(str(exc), 60) + ")",
                    })
            else:
                url = "https://2.intelx.io/phonebook/search"
                payload = json.dumps({
                    "term": query, "maxresults": 5, "media": 0,
                    "terminate": [], "target": 0}).encode()
                try:
                    req = urllib.request.Request(
                        url, data=payload,
                        headers={"Content-Type": "application/json",
                                 "x-key": ikey,
                                 "User-Agent": _BROWSER_UA[
                                     "User-Agent"]},
                        method="POST")
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        data = json.loads(resp.read().decode(
                            "utf-8", "replace"))
                    rungs.append(_intelx_rung(data, kind, query))
                except urllib.error.HTTPError as exc:
                    if exc.code in (401, 403):
                        rungs.append({
                            "rung": "intelx", "kind": kind,
                            "status": "blocked", "count": 0, "detail": "",
                            "tried": "intelx: key rejected",
                        })
                    else:
                        rungs.append({
                            "rung": "intelx", "kind": kind,
                            "status": "blocked", "count": 0, "detail": "",
                            "tried": "intelx: no answer",
                        })
                except Exception:  # noqa: BLE001 - a dead API is a status
                    rungs.append({
                        "rung": "intelx", "kind": kind,
                        "status": "blocked", "count": 0, "detail": "",
                        "tried": "intelx: no answer",
                    })
    if not rungs:
        return {"status": "not_found", "rungs": [],
                "tried": "breach: nothing to check — no handle "
                         "or number on file"}
    found = [r for r in rungs if r["status"] == "found"]
    answered = [r for r in rungs
                if r["status"] in ("found", "not_found")]
    if found:
        status = "found"
    elif answered:
        status = "not_found"
    elif all(r["status"] == "skipped" for r in rungs):
        status = "skipped"
    else:
        status = "blocked"
    return {"status": status, "rungs": rungs,
            "tried": "breach: " + " · ".join(
                r["tried"] for r in rungs)}


def _leakcheck_pro_phone(record: Any) -> str:
    """One Pro breach record → a phone-looking value, or "".
    Records vary: a top-level "phone"/"telephone"/"mobile" key,
    or a nested "fields" dict.  Only digits (+, spaces, dashes)
    of 7–15 digits count — anything else is not a phone."""
    import re

    def _pick(mapping: Any) -> str:
        if not isinstance(mapping, dict):
            return ""
        for key in ("phone", "telephone", "mobile", "phone_number",
                    "msisdn"):
            value = str(mapping.get(key) or "").strip()
            digits = re.sub(r"[^0-9]", "", value)
            if 7 <= len(digits) <= 15:
                return "+" + digits
        return ""

    found = _pick(record)
    if found:
        return found
    if isinstance(record, dict):
        return _pick(record.get("fields"))
    return ""


def _leakcheck_pro_rung(records: Any, api_status: str, kind: str,
                        query: str) -> dict[str, Any]:
    """One LeakCheck Pro answer → a rung dict.  A record for a
    @handle that carries a phone is surfaced as an UNVERIFIED
    lead — the same mechanism the Telegram number bots use
    (breach corpus, not the Telegram API) — never as a
    confirmed number: it still needs the import-contacts
    verification the TelegramDB route uses before the dossier
    may call it the account's number."""
    if api_status == "blocked":
        return {"rung": "leakcheck-pro", "kind": kind,
                "status": "blocked", "count": 0, "detail": "",
                "tried": "leakcheck-pro: no answer — the API did "
                         "not respond or the key was rejected"}
    rows = records if isinstance(records, list) else []
    if not rows:
        return {"rung": "leakcheck-pro", "kind": kind,
                "status": "not_found", "count": 0, "detail": "",
                "tried": f"leakcheck-pro: no breach for {kind} "
                         f"{query}"}
    phones = []
    for row in rows:
        phone = _leakcheck_pro_phone(row)
        if phone and phone not in phones:
            phones.append(phone)
    sources = []
    for row in rows:
        if isinstance(row, dict):
            name = str(row.get("source") or row.get("breach")
                       or row.get("name") or "").strip()
            if name and name not in sources:
                sources.append(name)
    detail = f"{len(rows)} breach record(s)"
    if sources:
        detail += " in " + ", ".join(sources[:3])
    if phones:
        detail += (" — possible phone " + ", ".join(phones[:2])
                   + " (UNVERIFIED lead from a breach record, "
                   "not a confirmed number)")
    return {"rung": "leakcheck-pro", "kind": kind,
            "status": "found", "count": len(rows),
            "detail": _clip(detail, 200),
            "tried": "leakcheck-pro: " + _clip(detail, 120),
            "possible_phones": phones}


def _hudsonrock_rung(data: Any) -> dict[str, Any]:
    """One Hudson Rock username answer → a rung dict."""
    if not isinstance(data, dict):
        return {"rung": "hudsonrock", "kind": "username",
                "status": "error", "count": 0, "detail": "",
                "tried": "hudsonrock: bad answer"}
    stealers = data.get("stealers") or []
    total = int(data.get("total_corporate_services") or 0) + int(
        data.get("total_user_services") or 0)
    if stealers or total:
        names = ", ".join(str(s.get("computer_name") or s.get("name")
                              or "?") for s in stealers[:3]
                          if isinstance(s, dict))
        return {"rung": "hudsonrock", "kind": "username",
                "status": "found", "count": len(stealers),
                "detail": names or f"{total} services",
                "tried": "hudsonrock: info-stealer hit" +
                         (f" ({names})" if names else "")}
    return {"rung": "hudsonrock", "kind": "username",
            "status": "not_found", "count": 0, "detail": "",
            "tried": "hudsonrock: no info-stealer hit for this "
                     "username"}


def _dehashed_rung(data: Any, kind: str, query: str) -> dict[str, Any]:
    """One Dehashed answer → a rung dict."""
    if not isinstance(data, dict):
        return {"rung": "dehashed", "kind": kind,
                "status": "error", "count": 0, "detail": "",
                "tried": "dehashed: bad answer"}
    total = int(data.get("total") or 0)
    entries = data.get("entries") or []
    if total or entries:
        names = ", ".join(str(e.get("database_name") or "?")
                          for e in entries[:3]
                          if isinstance(e, dict))
        return {"rung": "dehashed", "kind": kind,
                "status": "found", "count": total or len(entries),
                "detail": names,
                "tried": f"dehashed: {total or len(entries)} hit"
                         f"{'s' if (total or len(entries)) != 1 else ''}"
                         + (f" ({names})" if names else "")}
    return {"rung": "dehashed", "kind": kind,
            "status": "not_found", "count": 0, "detail": "",
            "tried": f"dehashed: no breach for {kind} {query}"}


def _intelx_rung(data: Any, kind: str, query: str) -> dict[str, Any]:
    """One IntelX phonebook answer → a rung dict."""
    if not isinstance(data, dict):
        return {"rung": "intelx", "kind": kind,
                "status": "error", "count": 0, "detail": "",
                "tried": "intelx: bad answer"}
    records = data.get("records") or []
    if records:
        buckets = sorted({str(r.get("bucket") or "?")
                          for r in records[:5]
                          if isinstance(r, dict)})
        return {"rung": "intelx", "kind": kind,
                "status": "found", "count": len(records),
                "detail": ", ".join(buckets),
                "tried": f"intelx: {len(records)} record"
                         f"{'s' if len(records) != 1 else ''}"
                         + (f" ({', '.join(buckets)})"
                            if buckets else "")}
    return {"rung": "intelx", "kind": kind,
            "status": "not_found", "count": 0, "detail": "",
            "tried": f"intelx: no records for {kind} {query}"}


# Dialing-prefix → country code, for the Truecaller search call.
# Only the codes Devon is likely to meet; anything else is sent
# without a country hint and the API infers it from the number.
_TRUECALLER_CC = {
    "234": "NG", "1": "US", "44": "GB", "91": "IN", "33": "FR",
    "49": "DE", "7": "RU", "81": "JP", "86": "CN", "82": "KR",
    "61": "AU", "27": "ZA", "20": "EG", "254": "KE", "233": "GH",
    "225": "CI", "229": "BJ", "228": "TG", "221": "SN", "224": "GN",
    "231": "LR", "232": "SL", "226": "BF", "227": "NE", "223": "ML",
}


def caller_id(phone: str, *, api_key: str | None = None,
              opener: Any = None) -> dict[str, Any]:
    """Caller name for a number, Truecaller-style (KEYED rung).

    ``POST search.truecaller.com/v2/search`` with a Bearer token
    (``NM_TRUECALLER_TOKEN`` — the Android-app installation
    token).  The free route is dead from this box, proven live:
    the web search page 404s, ``api4.truecaller.com`` 404s, and
    ``search.truecaller.com`` closes the connection without
    answering — no key, no name.  sync.me / whoscall were probed
    too: their pages load but the lookup API is not reachable
    from a static fetch (no /api/ in the JS chunks), and full
    results need a login/app.  No key: the rung skips honestly.
    ``opener`` is the injectable fetch (tests stub it).
    """
    key = (api_key if api_key is not None
           else os.environ.get("NM_TRUECALLER_TOKEN", "") or "")
    if not key:
        return {"status": "skipped", "detail": {},
                "tried": "caller id: skipped — no key "
                         "(NM_TRUECALLER_TOKEN)"}
    digits = "".join(c for c in str(phone or "") if c.isdigit())
    if not digits:
        return {"status": "not_found", "detail": {},
                "tried": "caller id: no number on file to check"}
    country = ""
    for prefix in sorted(_TRUECALLER_CC, key=len, reverse=True):
        if digits.startswith(prefix):
            country = _TRUECALLER_CC[prefix]
            break
    payload = {"q": digits, "type": 4}
    if country:
        payload["countryCode"] = country
    url = "https://search.truecaller.com/v2/search"
    try:
        if opener is not None:
            raw = opener(url, payload)
            data = raw if isinstance(raw, dict) else json.loads(raw)
        else:
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json",
                         "Authorization": "Bearer " + key,
                         "User-Agent": _BROWSER_UA["User-Agent"]},
                method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return {"status": "blocked", "detail": {},
                    "tried": "caller id: token rejected"}
        return {"status": "blocked", "detail": {},
                "tried": "caller id: no answer"}
    except Exception:  # noqa: BLE001 - a dead API is a status
        return {"status": "blocked", "detail": {},
                "tried": "caller id: no answer"}
    if not isinstance(data, dict):
        return {"status": "not_found", "detail": {},
                "tried": "caller id: no name for this number"}
    entries = data.get("data") or []
    if not entries:
        return {"status": "not_found", "detail": {},
                "tried": "caller id: no name for this number"}
    first = entries[0] if isinstance(entries[0], dict) else {}
    name = str(first.get("name") or "")
    detail = {"name": name}
    if not name:
        return {"status": "not_found", "detail": {},
                "tried": "caller id: no name for this number"}
    return {"status": "found", "detail": detail,
            "tried": "caller id: " + name}


#: A failed phonenumbers self-provision is remembered for the
#: process: pip's timeout is long, and a lookup must never stall on
#: a retry that already failed.
_PHONENUMBERS_PROVISION_FAILED = False


def carrier_offline(phone: str) -> dict[str, Any]:
    """Carrier / region / validity for a number, offline (keyless).

    The repo's ``PhoneIntelAdapter`` — ``phonenumbers`` metadata,
    no network, no key.  The adapter's own import was fixed in
    this slice: plain ``import phonenumbers`` no longer exposes
    ``.carrier`` on phonenumbers 9.x, so it silently returned
    nothing.  When the lib is absent Devon self-provisions it
    (her own dependency rule) and the rung answers; a failed
    install is a status, never retried in this process (the
    keyed Numverify rung stays the guaranteed carrier path).
    """
    number = str(phone or "").strip()
    if not number:
        return {"status": "not_found", "detail": {},
                "tried": "carrier: no number on file to check"}
    try:
        import phonenumbers  # noqa: F401 - presence check only
    except ImportError:
        global _PHONENUMBERS_PROVISION_FAILED
        if _PHONENUMBERS_PROVISION_FAILED:
            return {"status": "skipped", "detail": {},
                    "tried": "carrier: skipped — phonenumbers lib not "
                             "installed"}
        try:
            from ..core.provision import ensure_package

            ensure_package("phonenumbers")
            import phonenumbers  # noqa: F401 - retry after install
        except Exception:  # noqa: BLE001 - install failure is a status
            _PHONENUMBERS_PROVISION_FAILED = True
            return {"status": "skipped", "detail": {},
                    "tried": "carrier: skipped — phonenumbers install "
                             "failed (self-provision)"}
    try:
        from ..search.osint import PhoneIntelAdapter

        hits = PhoneIntelAdapter().search(number, limit=1) or []
    except Exception:  # noqa: BLE001 - a failed parse is a status
        return {"status": "error", "detail": {},
                "tried": "carrier: failed to parse this number"}
    if not hits:
        return {"status": "not_found", "detail": {},
                "tried": "carrier: no carrier data for this number"}
    snippet = str(getattr(hits[0], "snippet", "") or "")
    detail: dict[str, Any] = {}
    for part in snippet.split(", "):
        if ": " in part:
            key, value = part.split(": ", 1)
            detail[key.strip().lower()] = value.strip()
    return {"status": "found", "detail": detail,
            "tried": "carrier: " + _clip(snippet, 100)}


def local_depth(surface: Any, group_key: str, target_id: str, *,
                groups: list[dict[str, Any]] | None = None
                ) -> dict[str, Any]:
    """Detail the local DB already holds but the dossier never showed.

    Latest warns (reason + date + by), latest strikes (rule + date),
    the groups the account is most active in, latest reputation
    records.  Everything here is Devon's own record — no new fetch,
    no new credential.
    """
    out: dict[str, Any] = {"warns": [], "strikes": [],
                           "activity": [], "reputation": []}
    if surface is None or not group_key:
        return out
    try:
        member = surface.member(group_key, target_id) or {}
    except Exception:  # noqa: BLE001 - no record, no detail
        member = {}
    for warn in take(list(reversed(member.get("warns") or [])),
                    LOCAL_DETAIL_LIMIT):
        if not isinstance(warn, dict):
            continue
        out["warns"].append({
            "reason": str(warn.get("reason") or "no reason given"),
            "by": str(warn.get("by") or ""),
            "date": _fmt_ts(warn.get("ts")),
        })
    try:
        strikes = (surface.strikes_for(group_key, target_id)
                   .get("strikes") or [])
    except Exception:  # noqa: BLE001 - no ledger, no detail
        strikes = []
    for strike in take(list(reversed(strikes)), LOCAL_DETAIL_LIMIT):
        if not isinstance(strike, dict):
            continue
        out["strikes"].append({
            "rule": str(strike.get("rule") or strike.get("action")
                        or "strike"),
            "date": _fmt_ts(strike.get("ts")),
        })
    activity: list[dict[str, Any]] = []
    for entry in groups or []:
        key = str(entry.get("key") or "")
        if not key:
            continue
        try:
            rec = surface.member(key, target_id) or {}
        except Exception:  # noqa: BLE001 - no record, no row
            continue
        count = int(rec.get("message_count") or 0)
        if count:
            activity.append({
                "title": str(entry.get("title") or key),
                "count": count,
            })
    activity.sort(key=lambda row: row["count"], reverse=True)
    out["activity"] = take(activity, LOCAL_DETAIL_LIMIT)
    try:
        records = (surface.reputation_view(group_key, target_id)
                   .get("records") or [])
    except Exception:  # noqa: BLE001 - no book, no detail
        records = []
    for rec in tail(list(records), LOCAL_DETAIL_LIMIT):
        if not isinstance(rec, dict):
            continue
        text = (str(rec.get("text") or rec.get("reason")
                    or rec.get("summary") or "").strip())
        out["reputation"].append({
            "text": _clip(text, 100) if text else "record on file",
            "date": _fmt_ts(rec.get("ts")),
        })
    return out


def render_deepdig(dig: dict[str, Any]) -> str:
    """One "Deep dig" board from the fetcher dicts (pure text).

    Styled with the design system (lookup-format lane,
    2026-12-03): sub-header labels in monospace, key counts in
    double-struck digits.  The facts never change — fetcher
    text, URLs, names and tried lines stay byte-identical;
    only the label prefixes and the counts wear the style.
    """
    from ..social.chat.design import number as _d_number
    from ..social.chat.design import section as _d_section

    lines: list[str] = []
    messages = dig.get("messages") or {}
    hits = messages.get("hits") or []
    if hits:
        lines.append(_d_section("Messages — what was said:"))
        for hit in hits:
            who = ("from them" if hit.get("from_target")
                   else "about them")
            lines.append(f"· {hit.get('chat')}: "
                         f"{hit.get('sender')} ({who}) — "
                         f"“{hit.get('text')}” ({hit.get('date')})")
        total = messages.get("total")
        if isinstance(total, int) and total > len(hits):
            lines.append(f"  ({_d_number(total)} mentions in the "
                         f"archive, showing {_d_number(len(hits))})")
    else:
        lines.append(f"{_d_section('Messages')} — " +
                     {"down": "userbot down, archive not searched",
                      "error": "the archive search failed",
                      "not_found": "no mentions found"}.get(
                         str(messages.get("status") or ""), "none"))
    stories = dig.get("stories") or {}
    found_stories = stories.get("stories") or []
    if found_stories:
        kinds = ", ".join(sorted({str(s.get("kind") or "story")
                                  for s in found_stories if s.get("kind")}))
        latest = max((str(s.get("date") or "") for s in found_stories),
                     default="")
        lines.append(f"{_d_section('Stories')} — "
                     f"{_d_number(len(found_stories))} live"
                     + (f" ({kinds})" if kinds else "")
                     + (f", latest {latest}" if latest else ""))
    else:
        lines.append(f"{_d_section('Stories')} — " +
                     {"down": "userbot down, stories not checked",
                      "error": "the story sweep failed",
                      "not_found": "none live right now"}.get(
                         str(stories.get("status") or ""), "none"))
    sweep = dig.get("sweep") or {}
    sweep_hits = sweep.get("hits") or []
    if sweep_hits:
        lines.append(_d_section("Also on — the @handle elsewhere:"))
        for hit in sweep_hits:
            url = hit.get("url") or ""
            lines.append(f"· {hit.get('site')}" +
                         (f" — {url}" if url else ""))
    else:
        lines.append(f"{_d_section('Also on')} — " +
                     {"error": "the sweep failed",
                      "not_found": "no public profiles on the "
                                   "swept sites"}.get(
                         str(sweep.get("status") or ""),
                         "not swept (no handle)"))
    numverify = dig.get("numverify") or {}
    if numverify.get("status") == "found":
        detail = numverify.get("detail") or {}
        lines.append(f"{_d_section('Number intel')} — " +
                     ", ".join(v for v in (
                         str(detail.get("carrier") or ""),
                         str(detail.get("line_type") or ""),
                         str(detail.get("country") or ""),
                         str(detail.get("location") or "")) if v))
    else:
        lines.append(f"{_d_section('Number intel')} — " +
                     {"skipped": "skipped — no key "
                                "(NM_NUMVERIFY_API_KEY)",
                      "blocked": "no answer from numverify",
                      "not_found": "number not valid per numverify",
                      "error": "the check failed"}.get(
                         str(numverify.get("status") or ""),
                         "not checked"))
    carrier = dig.get("carrier") or {}
    if carrier.get("status") == "found":
        detail = carrier.get("detail") or {}
        lines.append(f"{_d_section('Carrier (offline)')} — " +
                     ", ".join(v for v in (
                         str(detail.get("carrier") or ""),
                         str(detail.get("region") or ""),
                         str(detail.get("type") or "")) if v))
    elif str(carrier.get("status") or ""):
        lines.append(f"{_d_section('Carrier (offline)')} — " +
                     {"skipped": "skipped — phonenumbers lib not "
                                "installed",
                      "blocked": "no answer",
                      "not_found": "no carrier data for this number",
                      "error": "the check failed"}.get(
                         str(carrier.get("status") or ""),
                         "not checked"))
    callerid = dig.get("callerid") or {}
    if callerid.get("status") == "found":
        detail = callerid.get("detail") or {}
        lines.append(f"{_d_section('Caller name')} — " +
                     str(detail.get("name") or ""))
    elif str(callerid.get("status") or ""):
        lines.append(f"{_d_section('Caller name')} — " +
                     {"skipped": "skipped — no key "
                                "(NM_TRUECALLER_TOKEN)",
                      "blocked": "no answer from truecaller",
                      "not_found": "no name for this number",
                      "error": "the check failed"}.get(
                         str(callerid.get("status") or ""),
                         "not checked"))
    breach = dig.get("breach") or {}
    breach_rungs = breach.get("rungs") or []
    found_rungs = [r for r in breach_rungs
                   if r.get("status") == "found"]
    if found_rungs:
        lines.append(_d_section("Breaches — appears in leaked data:"))
        for rung in found_rungs:
            lines.append(f"· {rung.get('rung')} ({rung.get('kind')}): "
                         f"{rung.get('detail') or rung.get('tried')}")
        # Every other rung is named too — a clean negative or a
        # blocked/skipped rung used to vanish from the board,
        # which is why the dossier read as "nothing ran".
        for rung in breach_rungs:
            if rung.get("status") != "found":
                lines.append(f"· {rung.get('tried')}")
    elif breach_rungs:
        lines.append(f"{_d_section('Breaches')} — " +
                     {"not_found": "no breach found on the rungs "
                                   "that answered",
                      "skipped": "not checked — keyed rungs need "
                                "keys, keyless rungs had nothing "
                                "to check",
                      "blocked": "no answer from the breach rungs",
                      "error": "the breach check failed"}.get(
                         str(breach.get("status") or ""),
                         "not checked"))
        for rung in breach_rungs:
            lines.append(f"· {rung.get('tried')}")
    else:
        lines.append(f"{_d_section('Breaches')} — "
                     "not checked (no handle or number)")
    lines.append(f"{_d_section('Past usernames')} — no keyless "
                 "endpoint returns a user's past names: "
                 "telemetr/tgstat are keyed and "
                 "cover channels only, tginfo.me has no user pages, "
                 "t.me/s is channels only; Devon's own identity "
                 "history (above) is the only record")
    local = dig.get("local") or {}
    warns = local.get("warns") or []
    strikes = local.get("strikes") or []
    activity = local.get("activity") or []
    reputation = local.get("reputation") or []
    if warns:
        lines.append(_d_section("Warnings — latest:"))
        for warn in warns:
            by = f" by {warn['by']}" if warn.get("by") else ""
            lines.append(f"· {warn.get('reason')}{by} "
                         f"({warn.get('date')})")
    if strikes:
        lines.append(_d_section("Strikes — latest:"))
        for strike in strikes:
            lines.append(f"· {strike.get('rule')} "
                         f"({strike.get('date')})")
    if activity:
        lines.append(_d_section("Most active in:"))
        for row in activity:
            lines.append(f"· {row.get('title')} — "
                         f"{_d_number(row.get('count'))} messages")
    if reputation:
        lines.append(_d_section("Reputation — latest:"))
        for rec in reputation:
            lines.append(f"· {rec.get('text')} ({rec.get('date')})")
    if not (warns or strikes or activity or reputation):
        lines.append(f"{_d_section('Local depth')} — nothing beyond "
                     "the dossier rows")
    # Keyed rungs that skipped for want of a key: name the handoff,
    # so the next lookup answers instead of skipping.
    missing: list[str] = []
    if str(numverify.get("status") or "") == "skipped":
        missing.append("numverify")
    if str(callerid.get("status") or "") == "skipped":
        missing.append("truecaller")
    for rung in breach_rungs:
        if rung.get("status") == "skipped" and \
                rung.get("rung") in ("dehashed", "intelx",
                                     "leakcheck-pro") and \
                rung.get("rung") not in missing:
            missing.append(str(rung.get("rung")))
    if missing:
        lines.append("Keys — hand one over in chat and re-run: " +
                     ", ".join(f"/keys set {svc}" for svc in missing))
    return "\n".join(lines)
