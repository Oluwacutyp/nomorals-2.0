"""Intake — Devon's multi-platform link intake department.

Benchmark idea ported in Devon's own domain language (credit in docs
only): peer agent ecosystems centralize information intake from many
platforms — video subtitles, social posts, forums — so the agent can
research autonomously instead of the owner copy-pasting.  Devon
already owns media download, transcription, browser, and research
departments; intake is the missing front door that turns *any* link
into a canonical target, an honest route plan, and — once a route
returns captions/text — a grounded brief.

Design rules, learned from the benchmark audit:

* **No cookies, no logged-in scraping.**  Every route here is a
  public read or Devon's own media/transcription pipeline.  A
  platform that only yields to a cookie jar is reported honestly as
  unavailable, never quietly credentialed.
* **Lookalike hosts are refused.**  ``youtube.com.evil.example`` is
  not YouTube; classification matches exact host suffixes only.
* **Exactly-once.**  The same canonical link + content fingerprint
  claimed twice is a duplicate, so redelivered messages and retries
  never re-ingest or double-brief.
* **Honest routes.**  A route plan names the seam that would serve
  the link and whether it is wired; intake never fabricates
  subtitles, transcripts, or post text it did not receive.

This module is pure stdlib and performs no network or file I/O:
routes fetch, intake classifies, parses, dedupes, and briefs.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

__all__ = [
    "Cue",
    "IntakeLedger",
    "IntakeTarget",
    "Route",
    "classify",
    "fingerprint",
    "key_points",
    "parse_subtitles",
    "render_brief",
    "transcript",
]

#: Hard caps so a hostile caption file cannot hang the brief.
MAX_CUES = 20_000
MAX_CUE_CHARS = 500
MAX_BRIEF_POINTS = 12


@dataclass(frozen=True)
class Route:
    """One way Devon could serve a target, in preference order."""

    seam: str          # Devon department/route that would fetch it
    wired: bool        # True only when that seam exists today
    note: str = ""


@dataclass(frozen=True)
class IntakeTarget:
    platform: str      # youtube|x|reddit|bilibili|xiaohongshu|...
    kind: str          # video|post|profile|repo|note|page|invalid
    item_id: str       # platform-native id, "" when none
    canonical: str     # normalized URL, tracking params stripped
    routes: tuple[Route, ...] = ()
    refusal: str = ""  # non-empty: intake refuses, with the reason

    @property
    def servable(self) -> bool:
        return not self.refusal and any(r.wired for r in self.routes)


@dataclass(frozen=True)
class Cue:
    start: float       # seconds
    end: float
    text: str


# ---------------------------------------------------------------- hosts

def _host_is(host: str, *domains: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


_YT_ID = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
_BV_ID = re.compile(r"^BV[A-Za-z0-9]{8,14}$")


def classify(url: str) -> IntakeTarget:
    """Classify one link into a canonical target + honest route plan."""
    raw = (url or "").strip()
    parsed = urlparse(raw if "://" in raw else "https://" + raw)
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    query = parse_qs(parsed.query)

    if parsed.scheme not in ("http", "https") or not host:
        return IntakeTarget("invalid", "invalid", "", raw,
                            refusal="not an http(s) link")
    if host in ("localhost",) or host.replace(".", "").isdigit():
        return IntakeTarget("invalid", "invalid", "", raw,
                            refusal="local address, not a public link")

    if _host_is(host, "youtube.com", "youtube-nocookie.com"):
        vid = (query.get("v") or [""])[0]
        m = re.match(r"^/(?:shorts|live|embed)/([A-Za-z0-9_-]+)", path)
        if m:
            vid = m.group(1)
        if _YT_ID.match(vid):
            return IntakeTarget(
                "youtube", "video", vid,
                f"https://www.youtube.com/watch?v={vid}",
                (Route("media captions", True,
                       "caption track first, no download needed"),
                 Route("media download + voice transcription", True,
                       "fallback when no caption track exists")))
        return IntakeTarget("youtube", "page", "", f"https://{host}{path}",
                            (Route("browser read", True),))
    if host == "youtu.be":
        vid = path.strip("/").split("/")[0]
        if _YT_ID.match(vid):
            return IntakeTarget(
                "youtube", "video", vid,
                f"https://www.youtube.com/watch?v={vid}",
                (Route("media captions", True),
                 Route("media download + voice transcription", True)))
        return IntakeTarget("youtube", "invalid", "", raw,
                            refusal="youtu.be link without a video id")

    if _host_is(host, "x.com", "twitter.com"):
        m = re.match(r"^/([A-Za-z0-9_]{1,15})/status/(\d+)", path)
        if m:
            return IntakeTarget(
                "x", "post", m.group(2),
                f"https://x.com/{m.group(1)}/status/{m.group(2)}",
                (Route("public post read", True,
                       "login-free read; media noted, not fetched "
                       "behind a login"),))
        m = re.match(r"^/([A-Za-z0-9_]{1,15})/?$", path)
        if m and m.group(1) not in ("home", "explore", "search"):
            return IntakeTarget("x", "profile", m.group(1),
                                f"https://x.com/{m.group(1)}",
                                (Route("public profile read", True),))
        return IntakeTarget("x", "page", "", f"https://x.com{path}",
                            (Route("browser read", True),))

    if _host_is(host, "reddit.com", "redd.it"):
        m = re.search(r"/comments/([a-z0-9]+)", path)
        if m:
            return IntakeTarget(
                "reddit", "post", m.group(1),
                f"https://www.reddit.com{path.rstrip('/')}",
                (Route("public JSON read", True,
                       "post + top comments, no account"),))
        return IntakeTarget("reddit", "page", "",
                            f"https://www.reddit.com{path}",
                            (Route("browser read", True),))

    if _host_is(host, "bilibili.com", "b23.tv"):
        m = re.search(r"/video/(BV[A-Za-z0-9]+)", path)
        if m and _BV_ID.match(m.group(1)):
            return IntakeTarget(
                "bilibili", "video", m.group(1),
                f"https://www.bilibili.com/video/{m.group(1)}",
                (Route("media captions", False,
                       "caption seam not wired for this platform yet"),
                 Route("media download + voice transcription", False,
                       "download seam not wired for this platform yet")))
        return IntakeTarget("bilibili", "page", "", f"https://{host}{path}",
                            (Route("browser read", True),))

    if _host_is(host, "xiaohongshu.com", "xhslink.com"):
        m = re.search(r"/(?:explore|discovery/item)/([A-Za-z0-9]+)", path)
        return IntakeTarget(
            "xiaohongshu", "note", m.group(1) if m else "",
            f"https://www.xiaohongshu.com{path}",
            (Route("browser read", False,
                   "platform walls public reads; no cookie route "
                   "by design"),))

    if _host_is(host, "github.com"):
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2:
            return IntakeTarget(
                "github", "repo", f"{parts[0]}/{parts[1]}",
                f"https://github.com/{parts[0]}/{parts[1]}",
                (Route("repo read", True,
                       "README/tree first; vet before any install "
                       "via the skill ward"),))
        return IntakeTarget("github", "page", "", f"https://github.com{path}",
                            (Route("browser read", True),))

    if _host_is(host, "tiktok.com", "instagram.com"):
        platform = "tiktok" if "tiktok" in host else "instagram"
        return IntakeTarget(
            platform, "post", path.strip("/").split("/")[-1],
            f"https://{host}{path}",
            (Route("media download + voice transcription", True,
                   "public media only; login-walled items reported "
                   "honestly"),))

    return IntakeTarget("web", "page", "", f"https://{host}{path}",
                        (Route("browser read", True,
                               "readable text extraction"),))


# ------------------------------------------------------------ subtitles

_TS = re.compile(
    r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*"
    r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_TAG = re.compile(r"<[^>]+>")


def _seconds(h: str | None, m: str, s: str, ms: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_subtitles(text: str) -> list[Cue]:
    """Parse SRT or WebVTT into deduped cues.

    Rolling auto-captions repeat the previous line inside the next
    cue; those repeats collapse so the transcript reads once.
    """
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n"))
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        ts_at = next((i for i, ln in enumerate(lines) if _TS.search(ln)), None)
        if ts_at is None:
            continue
        m = _TS.search(lines[ts_at])
        body = " ".join(_TAG.sub("", ln) for ln in lines[ts_at + 1:])
        body = re.sub(r"\s+", " ", body).strip()[:MAX_CUE_CHARS]
        if not body:
            continue
        cue = Cue(_seconds(*m.groups()[:4]), _seconds(*m.groups()[4:]), body)
        if cues and cue.text == cues[-1].text:
            cues[-1] = Cue(cues[-1].start, cue.end, cue.text)
        elif cues and cue.text.startswith(cues[-1].text + " "):
            cues[-1] = Cue(cues[-1].start, cue.end, cue.text)
        else:
            cues.append(cue)
        if len(cues) >= MAX_CUES:
            break
    return cues


def _stamp(seconds: float) -> str:
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def transcript(cues: list[Cue]) -> str:
    """Plain timestamped transcript, one cue per line."""
    return "\n".join(f"[{_stamp(c.start)}] {c.text}" for c in cues)


_STEP = re.compile(
    r"(?i)\b(first|second|third|then|next|finally|step \d+|"
    r"in summary|the key|important|remember)\b")


def key_points(cues: list[Cue], limit: int = MAX_BRIEF_POINTS) -> list[Cue]:
    """Extractive key points: step-marked cues first, then the most
    informative cue per time window.  Deterministic, no model call —
    the brain may refine, intake never invents."""
    if not cues:
        return []
    limit = max(1, min(limit, MAX_BRIEF_POINTS))
    picked: dict[float, Cue] = {}
    for cue in cues:
        if _STEP.search(cue.text):
            picked[cue.start] = cue
    if len(picked) < limit:
        span = max(cues[-1].end - cues[0].start, 1.0)
        windows = limit - len(picked)
        width = span / windows
        for i in range(windows):
            lo, hi = cues[0].start + i * width, cues[0].start + (i + 1) * width
            inside = [c for c in cues if lo <= c.start < hi
                      and c.start not in picked]
            if inside:
                best = max(inside, key=lambda c: len(c.text.split()))
                picked[best.start] = best
    return [picked[k] for k in sorted(picked)][:limit]


# ------------------------------------------------------------- ledger

def fingerprint(target: IntakeTarget, content: str = "") -> str:
    """Exactly-once key: canonical link + content hash."""
    digest = hashlib.sha256(
        (target.canonical + "\n" + content).encode("utf-8")).hexdigest()
    return digest[:24]


@dataclass
class IntakeLedger:
    """In-memory exactly-once ledger; persistence is the caller's
    journal seam.  ``claim`` returns True once per fingerprint."""

    _seen: set[str] = field(default_factory=set)

    def claim(self, target: IntakeTarget, content: str = "") -> bool:
        key = fingerprint(target, content)
        if key in self._seen:
            return False
        self._seen.add(key)
        return True

    def __len__(self) -> int:
        return len(self._seen)


# -------------------------------------------------------------- brief

def render_brief(target: IntakeTarget, cues: list[Cue] | None = None) -> str:
    """Phone-first brief.  Without fetched content it says exactly
    which route would serve the link — or that none is wired."""
    head = f"📥 {target.platform} {target.kind}"
    if target.item_id:
        head += f" · {target.item_id}"
    lines = [head, target.canonical]
    if target.refusal:
        lines.append(f"Refused: {target.refusal}.")
        return "\n".join(lines)
    if cues:
        lines.append(f"Transcript: {len(cues)} cues, "
                     f"{_stamp(cues[0].start)}–{_stamp(cues[-1].end)}.")
        lines.append("Key points:")
        lines += [f"• [{_stamp(c.start)}] {c.text}"
                  for c in key_points(cues)]
        return "\n".join(lines)
    wired = [r for r in target.routes if r.wired]
    if wired:
        lines.append("Route: " + " → ".join(r.seam for r in wired) + ".")
        for route in wired:
            if route.note:
                lines.append(f"• {route.seam}: {route.note}")
    else:
        lines.append("No wired route yet — reported honestly, "
                     "nothing fabricated:")
        lines += [f"• {r.seam}: {r.note}" for r in target.routes]
    return "\n".join(lines)
