"""Real free feed sources for the Devon living floor (wave7).

Every kind reads a real free source over HTTPS — no key, no
invented data.  A dead/unreachable source returns None and the
floor refuses by name.  Sources:

* livescore/score/scores — TheSportsDB free tier (key ``3``):
  team search -> last/next real fixture with real score/status.
* music/play — iTunes Search API (real track, artist, preview
  stream); yt-dlp when present resolves a real audio stream.
* image/img — Openverse (CC image search), Wikimedia Commons
  fallback.
* youtube/threads download — oEmbed for real metadata plus
  yt-dlp (module or binary, profile-gated heavy rung) for the
  real media URL; without yt-dlp the metadata is real and the
  download leg is named unavailable, never a fake link.
* apk/mod — APKPure + Uptodown search (official), HappyMod
  search for mod builds; version/size/source parsed from the
  real listing, sha256 shown only when the source publishes
  one (otherwise named not-published, computed on download).
* define/urban/ip/stackoverflow/movie/country — dictionaryapi,
  Urban Dictionary API, ip-api, StackExchange API, TVmaze /
  OMDB-free fallback named, REST Countries.
"""
from __future__ import annotations

import hashlib as _hashlib
import html
import json
import os as _os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path as _Path
from typing import Any

__all__ = ["default_feed", "FEED_KINDS", "provision_tool",
           "provision_status", "provision_rehearsal",
           "tools_dir"]

FEED_KINDS = ("livescore", "music", "image", "youtube",
              "threads", "apk", "mod", "define", "urban", "ip",
              "stackoverflow", "movie", "country")

_UA = {"User-Agent": "devon-arena/1.0 (+septorch-floor)"}
_MAX_BYTES = 2_000_000


def _http_get(url: str, max_bytes: int = _MAX_BYTES) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read(max_bytes)


def _json(opener, url):
    return json.loads(opener(url).decode("utf-8", "replace"))


def _livescore(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    if not q:
        return None
    data = _json(opener, "https://www.thesportsdb.com/api/v1/"
                 f"json/3/searchteams.php?t={q}")
    teams = data.get("teams") or []
    if not teams:
        return None
    team = teams[0]
    tid = team.get("idTeam")
    for endpoint, key in (("eventslast", "results"),
                          ("eventsnext", "events")):
        try:
            got = _json(opener, "https://www.thesportsdb.com/"
                        f"api/v1/json/3/{endpoint}.php?id={tid}")
        except Exception:  # noqa: BLE001 - try next endpoint
            continue
        rows = got.get(key) or []
        if not rows:
            continue
        ev = rows[0]
        home, away = ev.get("intHomeScore"), ev.get("intAwayScore")
        status = str(ev.get("strStatus") or "")
        if home is not None and away is not None and \
                status in ("", "Match Finished"):
            status = "FT"
        return {"home_team": ev.get("strHomeTeam"),
                "away_team": ev.get("strAwayTeam"),
                "home": int(home) if home is not None else None,
                "away": int(away) if away is not None else None,
                "status": status or "scheduled",
                "date": ev.get("dateEvent"),
                "league": ev.get("strLeague"),
                "source": "thesportsdb"}
    return {"home_team": team.get("strTeam"), "away_team": None,
            "home": None, "away": None, "status": "no fixture",
            "source": "thesportsdb"}


def _music(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    data = _json(opener, "https://itunes.apple.com/search?"
                 f"term={q}&media=music&limit=1")
    rows = data.get("results") or []
    if not rows:
        return None
    r = rows[0]
    return {"title": f"{r.get('trackName')} — "
            f"{r.get('artistName')}",
            "track": r.get("trackName"),
            "artist": r.get("artistName"),
            "preview_url": r.get("previewUrl"),
            "url": r.get("previewUrl"),
            "duration_s": int((r.get("trackTimeMillis") or 0)
                              / 1000),
            "source": "itunes"}


def _image(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    try:
        data = _json(opener, "https://api.openverse.org/v1/"
                     f"images/?q={q}&page_size=1")
        rows = data.get("results") or []
        if rows:
            r = rows[0]
            return {"title": r.get("title"), "url": r.get("url"),
                    "page": r.get("foreign_landing_url"),
                    "license": r.get("license"),
                    "source": "openverse"}
    except Exception:  # noqa: BLE001 - commons fallback
        pass
    data = _json(opener, "https://commons.wikimedia.org/w/"
                 "api.php?action=query&format=json&generator="
                 f"search&gsrsearch={q}&gsrnamespace=6&gsrlimit=1"
                 "&prop=imageinfo&iiprop=url")
    pages = (data.get("query") or {}).get("pages") or {}
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("url"):
            return {"title": page.get("title"),
                    "url": info["url"], "source": "wikimedia"}
    return None


def _ytdlp_url(url):
    """Real media URL via yt-dlp when the profile has it."""
    exe = shutil.which("yt-dlp")
    if not exe:
        local = tools_dir() / "yt-dlp"
        if local.exists():
            exe = str(local)
    cmd = None
    if exe:
        cmd = [exe, "-g", "-f", "bestaudio/best", "--no-playlist",
               url]
    else:
        try:
            import yt_dlp  # noqa: F401
        except Exception:  # noqa: BLE001
            return None
        cmd = ["python3", "-m", "yt_dlp", "-g", "-f",
               "bestaudio/best", "--no-playlist", url]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [ln.strip() for ln in out.stdout.splitlines()
             if ln.strip().startswith("http")]
    return lines[0] if lines else None


def _download(opener, kind, url):
    meta = {}
    if kind == "youtube":
        oembed = ("https://www.youtube.com/oembed?url="
                  + urllib.parse.quote(url, safe="")
                  + "&format=json")
    else:
        oembed = ("https://graph.threads.net/v1.0/oembed?url="
                  + urllib.parse.quote(url, safe=""))
    try:
        data = _json(opener, oembed)
        meta = {"title": data.get("title"),
                "author": data.get("author_name"),
                "thumbnail": data.get("thumbnail_url")}
    except Exception:  # noqa: BLE001 - metadata leg named below
        meta = {}
    media = _ytdlp_url(url)
    if not meta and not media:
        return None
    out = {"url": url, "source": f"{kind}-oembed", **meta}
    if media:
        out["download_url"] = media
        out["source"] = "yt-dlp"
    else:
        out["download_unavailable"] = (
            "yt-dlp rung not present on this profile — real "
            "metadata above, no fake download link")
    return out


_APK_ROW = re.compile(
    r'href="(?P<url>/[^"]+/com\.[^"]+|https?://[^"]+)"[^>]*>'
    r'.*?(?P<name>[A-Z][^<]{2,60})', re.S)
_VERSION = re.compile(r"(\d+\.\d+(?:\.\d+){0,3})")
_SIZE = re.compile(r"(\d+(?:\.\d+)?\s*(?:MB|GB|KB))", re.I)
_SHA = re.compile(r"\b([a-f0-9]{64})\b")


def _parse_apk_listing(page: str, source: str, base: str,
                       mod: bool):
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    text = re.sub(r"\s+", " ", text)
    version = _VERSION.search(text)
    size = _SIZE.search(text)
    sha = _SHA.search(page.lower())
    link = re.search(r'href="((?:https?://|/)[^"]*(?:apk|mod)'
                     r'[^"]*)"', page, re.I)
    title = re.search(r"<title>([^<|]{3,80})", page)
    if not (version or link):
        return None
    url = link.group(1) if link else base
    if url.startswith("/"):
        url = base.rstrip("/") + url
    return {"name": (title.group(1).strip() if title
                     else "APK result"),
            "version": version.group(1) if version else None,
            "size": size.group(1).upper() if size else None,
            "url": url, "source": source, "mod": mod,
            "sha256": sha.group(1) if sha else None,
            "hash_note": (None if sha else
                          "sha256 not published by source — "
                          "computed on download, never invented")}


def _apk(opener, query, mod):
    q = str(query or "").strip()
    if not q:
        return None
    slug = urllib.parse.quote(q.replace(" ", "-").lower())
    sources = []
    if mod:
        sources.append((
            "happymod",
            f"https://www.happymod.com/search.html?q="
            f"{urllib.parse.quote(q)}",
            "https://www.happymod.com"))
        sources.append((
            "apkpure-mod",
            f"https://apkpure.com/search?q="
            f"{urllib.parse.quote(q + ' mod')}",
            "https://apkpure.com"))
    sources.append((
        "apkpure",
        f"https://apkpure.com/search?q={urllib.parse.quote(q)}",
        "https://apkpure.com"))
    sources.append((
        "uptodown",
        f"https://en.uptodown.com/android/search/{slug}",
        "https://en.uptodown.com"))
    for source, url, base in sources:
        try:
            page = opener(url).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - next source
            continue
        got = _parse_apk_listing(page, source, base, mod)
        if got:
            got["query"] = q
            return got
    return None


def _define(opener, query):
    word = urllib.parse.quote(str(query or "").strip().lower())
    data = _json(opener, "https://api.dictionaryapi.dev/api/v2/"
                 f"entries/en/{word}")
    if not isinstance(data, list) or not data:
        return None
    meanings = data[0].get("meanings") or []
    defs = [d.get("definition") for m in meanings
            for d in (m.get("definitions") or [])]
    if not defs:
        return None
    return {"word": data[0].get("word"), "definition": defs[0], "meaning": defs[0],
            "source": "dictionaryapi"}


def _urban(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    data = _json(opener, "https://api.urbandictionary.com/v0/"
                 f"define?term={q}")
    rows = data.get("list") or []
    if not rows:
        return None
    return {"word": rows[0].get("word"),
            "meaning": re.sub(r"[\[\]]", "",
                                 rows[0].get("definition") or ""),
            "source": "urbandictionary"}


def _ip(opener, query):
    data = _json(opener, f"http://ip-api.com/json/{query}")
    if data.get("status") != "success":
        return None
    return {"geo": f"{data.get('city')}, {data.get('country')}",
            "isp": data.get("isp"), "source": "ip-api"}


def _stackoverflow(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    data = _json(opener, "https://api.stackexchange.com/2.3/"
                 f"search/advanced?order=desc&sort=relevance&q={q}"
                 "&site=stackoverflow&pagesize=3")
    rows = data.get("items") or []
    if not rows:
        return None
    return {"title": html.unescape(rows[0].get("title") or ""),
            "url": rows[0].get("link"),
            "answered": rows[0].get("is_answered"),
            "source": "stackexchange"}


def _movie(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    data = _json(opener, "https://api.tvmaze.com/search/shows?"
                 f"q={q}")
    if not data:
        return None
    show = data[0].get("show") or {}
    return {"title": show.get("name"),
            "year": (show.get("premiered") or "")[:4],
            "genre": ", ".join(show.get("genres") or []),
            "rating": (show.get("rating") or {}).get("average"),
            "source": "tvmaze"}


def _country(opener, query):
    q = urllib.parse.quote(str(query or "").strip())
    data = _json(opener, f"https://restcountries.com/v3.1/name/{q}")
    if not isinstance(data, list) or not data:
        return None
    c = data[0]
    return {"name": (c.get("name") or {}).get("common"),
            "capital": (c.get("capital") or [None])[0],
            "population": c.get("population"),
            "source": "restcountries"}


def default_feed(opener: Callable[[str], bytes] | None = None):
    """feed_fn(kind, query) -> dict|None over real free sources."""
    open_url = opener or _http_get

    def feed(kind: str, query: str) -> dict[str, Any] | None:
        try:
            if kind in ("livescore", "score", "scores",
                        "livematch", "nextmatch"):
                return _livescore(open_url, query)
            if kind in ("music", "play", "song"):
                return _music(open_url, query)
            if kind in ("image", "img"):
                return _image(open_url, query)
            if kind in ("youtube", "threads"):
                return _download(open_url, kind, query)
            if kind in ("apk", "mod"):
                return _apk(open_url, query, kind == "mod")
            if kind == "define":
                return _define(open_url, query)
            if kind == "urban":
                return _urban(open_url, query)
            if kind == "ip":
                return _ip(open_url, query)
            if kind == "stackoverflow":
                return _stackoverflow(open_url, query)
            if kind == "movie":
                return _movie(open_url, query)
            if kind == "country":
                return _country(open_url, query)
        except Exception:  # noqa: BLE001 - dead source = None
            return None
        return None

    return feed


# ── wave8: tool provisioning rung (profile runtime, free) ────
# Devon self-provisions the heavy rungs she needs: yt-dlp (the
# official single-file zipapp, checksum-verified against the
# release SHA2-256SUMS) and apktool (official jar; needs Java,
# named unavailable without it).  No paid tools, no fake install:
# a dead network or checksum mismatch installs nothing and the
# refusal names why.
_TOOLS = {
    "yt-dlp": {
        "url": "https://github.com/yt-dlp/yt-dlp/releases/latest/"
               "download/yt-dlp",
        "sums": "https://github.com/yt-dlp/yt-dlp/releases/"
                "latest/download/SHA2-256SUMS",
        "file": "yt-dlp", "needs": "python3"},
    "apktool": {
        "url": "https://github.com/iBotPeaches/Apktool/releases/"
               "download/v2.10.0/apktool_2.10.0.jar",
        "sums": None, "file": "apktool.jar", "needs": "java"},
}


def tools_dir() -> _Path:
    env = _os.environ.get("DEVON_TOOLS_DIR")
    if env:
        return _Path(env)
    return _Path.home() / ".local" / "share" / "devon" / "tools"


def provision_status(dest=None, *, which=None) -> dict[str, Any]:
    dest = _Path(dest) if dest else tools_dir()
    which = which or shutil.which
    out: dict[str, Any] = {}
    for name, meta in _TOOLS.items():
        local = dest / meta["file"]
        out[name] = {
            "present": bool(which(name) or local.exists()),
            "path": str(local) if local.exists()
                    else which(name),
            "needs": meta["needs"],
            "needs_present": bool(which(meta["needs"])),
        }
    return out


def provision_tool(name: str, dest=None, *, opener=None,
                   which=None) -> dict[str, Any]:
    """Install one free tool into the profile tools dir.

    Checksum-verified when the release publishes sums; a mismatch
    or dead source installs nothing and names the failure."""
    meta = _TOOLS.get(str(name).lower())
    if meta is None:
        return {"ok": False, "tool": name,
                "error": f"unknown tool {name} — "
                         f"{', '.join(_TOOLS)}"}
    which = which or shutil.which
    if meta["needs"] == "java" and not which("java"):
        return {"ok": False, "tool": name,
                "error": "apktool unavailable on this profile — "
                         "needs java, not present; light rung "
                         "(binary manifest patch) still runs"}
    if meta["needs"] == "python3" and not which("python3"):
        return {"ok": False, "tool": name,
                "error": "yt-dlp unavailable on this profile — "
                         "needs python3, not present"}
    dest = _Path(dest) if dest else tools_dir()
    open_url = opener or (lambda url: _http_get(
        url, max_bytes=64_000_000))
    try:
        payload = open_url(meta["url"])
        expected = None
        if meta["sums"]:
            sums = open_url(meta["sums"]).decode(
                "utf-8", "replace")
            for line in sums.splitlines():
                parts = line.split()
                if len(parts) == 2 and \
                        parts[1].lstrip("*") == meta["file"]:
                    expected = parts[0].lower()
    except Exception as exc:  # noqa: BLE001 - named refusal
        return {"ok": False, "tool": name,
                "error": f"{name} download unavailable "
                         f"({type(exc).__name__}: {exc}) — "
                         "nothing installed, download leg "
                         "named unavailable, never a fake link"}
    digest = _hashlib.sha256(payload).hexdigest()
    if expected and digest != expected:
        return {"ok": False, "tool": name,
                "error": f"{name} checksum mismatch "
                         f"(got {digest[:16]}…, release "
                         f"{expected[:16]}…) — refused, "
                         "nothing installed"}
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / meta["file"]
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(payload)
    tmp.chmod(0o755)
    _os.replace(tmp, target)
    return {"ok": True, "tool": name, "path": str(target),
            "size": len(payload), "sha256": digest,
            "verified": bool(expected),
            "source": meta["url"]}


def provision_rehearsal(dest=None, *, opener=None,
                        which=None) -> dict[str, Any]:
    """First-download rehearsal (wave9): empty tools dir ->
    download both tools (mocked network in tests, real HTTPS
    live), checksum-verify, then actually run yt-dlp
    --version so 'installed' means executable, not just bytes
    on disk.  A dead source installs nothing and names why;
    apktool without java is a named unavailable step, not a
    rehearsal failure of the whole rung."""
    dest = _Path(dest) if dest else tools_dir()
    steps = []
    for name in ("yt-dlp", "apktool"):
        out = provision_tool(name, dest, opener=opener,
                             which=which)
        step = {"tool": name, "ok": bool(out.get("ok")),
                "verified": bool(out.get("verified")),
                "size": out.get("size"),
                "error": out.get("error")}
        if name == "yt-dlp" and out.get("ok"):
            try:
                run = subprocess.run(
                    [str(dest / "yt-dlp"), "--version"],
                    capture_output=True, text=True, timeout=20)
                step["version"] = (run.stdout or "").strip()
                step["ok"] = run.returncode == 0 and \
                    bool(step["version"])
                if not step["ok"]:
                    step["error"] = (
                        "yt-dlp installed but --version "
                        f"failed rc={run.returncode}: "
                        f"{(run.stderr or '')[:200]}")
            except Exception as exc:  # noqa: BLE001
                step["ok"] = False
                step["error"] = (f"yt-dlp --version "
                                 f"{type(exc).__name__}: {exc}")
        steps.append(step)
    hard = [s for s in steps if s["tool"] == "yt-dlp"]
    return {"ok": all(s["ok"] for s in hard),
            "steps": steps, "dest": str(dest),
            "status": provision_status(dest, which=which)}
