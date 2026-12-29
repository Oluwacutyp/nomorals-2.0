"""Xread — Devon's login-free public X reader.

Benchmark idea ported in Devon's own domain language (credit in docs
only): peer tools let the agent read X directly instead of the owner
copy-pasting posts.  Devon reads *public* posts and profiles through
public embed mirrors (FxTwitter, then VxTwitter) — no account, no
cookies, no API key, no burner login, ever.  A post the mirrors
cannot serve (private, deleted, login-walled) is reported honestly
as unavailable; Devon never quietly credentials up and never
fabricates post text, counts, or media.

Design rules:

* **Exact hosts only.**  Input links must be x.com/twitter.com;
  lookalikes (``x.com.evil.example``) refuse.  Fetch targets are a
  fixed allowlist of public mirror hosts — user input never becomes
  a fetch URL, so there is no SSRF surface.
* **No secrets in flight.**  Requests carry a plain User-Agent only:
  no Cookie, no Authorization, no tracking parameters.
* **Bounded.**  Response size, text length, media/link counts and
  timeout are capped; a hostile payload cannot hang the brief.
* **Injectable fetch.**  ``fetch`` is a seam: tests feed fixtures,
  the runtime uses the stdlib default.  Parsing/rendering is pure.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse

__all__ = [
    "XPost",
    "XProfile",
    "XReadError",
    "parse_target",
    "read_post",
    "read_profile",
    "render_post",
    "render_profile",
]

MAX_BYTES = 1_500_000
MAX_TEXT = 4_000
MAX_MEDIA = 8
MAX_LINKS = 10
TIMEOUT = 12

_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_STATUS = re.compile(r"^/([A-Za-z0-9_]{1,15})/status/(\d{1,25})")
_RESERVED = {"home", "explore", "search", "i", "settings", "login"}

#: Public embed mirrors, in preference order.  Fixed allowlist —
#: the only hosts this module will ever fetch.
MIRRORS = ("api.fxtwitter.com", "api.vxtwitter.com")

Fetch = Callable[[str], bytes]


class XReadError(Exception):
    """Honest failure: reason in plain words, nothing fabricated."""


@dataclass(frozen=True)
class XPost:
    post_id: str
    author_name: str
    author_handle: str
    text: str
    created: str = ""
    likes: int | None = None
    reposts: int | None = None
    replies: int | None = None
    views: int | None = None
    media: tuple[str, ...] = ()
    links: tuple[str, ...] = ()
    quote_handle: str = ""
    quote_text: str = ""
    reply_to: str = ""
    source: str = ""          # mirror that served it

    @property
    def canonical(self) -> str:
        return (f"https://x.com/{self.author_handle}"
                f"/status/{self.post_id}")


@dataclass(frozen=True)
class XProfile:
    handle: str
    name: str = ""
    bio: str = ""
    followers: int | None = None
    following: int | None = None
    posts: int | None = None
    source: str = ""

    @property
    def canonical(self) -> str:
        return f"https://x.com/{self.handle}"


def parse_target(raw: str) -> tuple[str, str, str]:
    """Classify owner input -> (kind, handle, post_id).

    Accepts a post link, a profile link, ``@handle`` or a bare
    handle.  Anything else raises XReadError with the reason.
    """
    text = (raw or "").strip().strip("<>")
    if not text:
        raise XReadError("nothing to read — paste an X post link "
                         "or @handle")
    if text.startswith("@"):
        handle = text[1:]
        if _HANDLE.match(handle) and handle.lower() not in _RESERVED:
            return ("profile", handle, "")
        raise XReadError(f"@{handle} is not a valid X handle")
    if "://" not in text and "/" not in text:
        if _HANDLE.match(text) and text.lower() not in _RESERVED:
            return ("profile", text, "")
        raise XReadError("paste an X post link or @handle")
    parsed = urlparse(text if "://" in text else "https://" + text)
    host = (parsed.hostname or "").lower()
    if host not in ("x.com", "www.x.com", "twitter.com",
                    "www.twitter.com", "mobile.twitter.com"):
        raise XReadError(f"{host or 'that host'} is not x.com — "
                         "lookalike and other hosts are refused")
    m = _STATUS.match(parsed.path or "")
    if m:
        return ("post", m.group(1), m.group(2))
    m = re.match(r"^/([A-Za-z0-9_]{1,15})/?$", parsed.path or "")
    if m and m.group(1).lower() not in _RESERVED:
        return ("profile", m.group(1), "")
    raise XReadError("that X link is not a post or profile — "
                     "search/trends have no login-free route yet, "
                     "said plainly instead of faked")


def _default_fetch(url: str) -> bytes:
    host = (urlparse(url).hostname or "").lower()
    if host not in MIRRORS:
        raise XReadError(f"refusing to fetch non-mirror host {host}")
    req = urllib.request.Request(
        url, headers={"User-Agent": "DevonXRead/1.0 (public read)",
                      "Accept": "application/json"})
    # Deliberately no Cookie / Authorization headers, ever.
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read(MAX_BYTES + 1)


def _get_json(fetch: Fetch, url: str) -> dict:
    raw = fetch(url)
    if len(raw) > MAX_BYTES:
        raise XReadError("mirror reply too large, refused")
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise XReadError("mirror reply was not JSON") from exc
    if not isinstance(data, dict):
        raise XReadError("mirror reply had no post object")
    return data


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def _clean(text: object, limit: int = MAX_TEXT) -> str:
    out = str(text or "").replace("\r\n", "\n").strip()
    return out[:limit]


def _media_urls(tweet: dict) -> tuple[str, ...]:
    urls: list[str] = []
    media = tweet.get("media")
    if isinstance(media, dict):
        for kind in ("photos", "videos", "all"):
            for item in media.get(kind) or []:
                if isinstance(item, dict):
                    url = item.get("url") or item.get("thumbnail_url")
                    if isinstance(url, str) and url.startswith("https://"):
                        urls.append(url)
    elif isinstance(media, list):  # VxTwitter media_extended shape
        for item in media:
            if isinstance(item, dict):
                url = item.get("url")
                if isinstance(url, str) and url.startswith("https://"):
                    urls.append(url)
    seen: list[str] = []
    for url in urls:
        if url not in seen:
            seen.append(url)
    return tuple(seen[:MAX_MEDIA])


def _links_in(text: str) -> tuple[str, ...]:
    found = re.findall(r"https?://[^\s<>\"']+", text)
    out: list[str] = []
    for link in found:
        link = link.rstrip(").,]")
        # Drop the post's own t.co/media stubs; keep real destinations.
        if "t.co/" in link:
            continue
        if link not in out:
            out.append(link)
    return tuple(out[:MAX_LINKS])


def _post_from_fx(data: dict, handle: str, post_id: str) -> XPost:
    tweet = data.get("tweet")
    if not isinstance(tweet, dict) or not tweet.get("text"):
        raise XReadError("mirror had no public text for that post")
    author = tweet.get("author") or {}
    quote = tweet.get("quote") or {}
    qauthor = quote.get("author") or {} if isinstance(quote, dict) else {}
    text = _clean(tweet.get("text"))
    return XPost(
        post_id=str(tweet.get("id") or post_id),
        author_name=_clean(author.get("name"), 120),
        author_handle=_clean(author.get("screen_name") or handle, 15),
        text=text,
        created=_clean(tweet.get("created_at"), 80),
        likes=_int(tweet.get("likes")),
        reposts=_int(tweet.get("retweets")),
        replies=_int(tweet.get("replies")),
        views=_int(tweet.get("views")),
        media=_media_urls(tweet),
        links=_links_in(text),
        quote_handle=_clean(qauthor.get("screen_name"), 15),
        quote_text=_clean(quote.get("text"), 1000)
        if isinstance(quote, dict) else "",
        reply_to=_clean((tweet.get("replying_to") or {}).get(
            "screen_name")
            if isinstance(tweet.get("replying_to"), dict) else "", 15),
        source="fxtwitter public mirror")


def _post_from_vx(data: dict, handle: str, post_id: str) -> XPost:
    if not data.get("text"):
        raise XReadError("mirror had no public text for that post")
    text = _clean(data.get("text"))
    media = data.get("media_extended") or data.get("mediaURLs") or []
    urls = tuple(
        u for u in (m.get("url") if isinstance(m, dict) else m
                    for m in media if isinstance(m, (dict, str)))
        if isinstance(u, str) and u.startswith("https://"))[:MAX_MEDIA]
    return XPost(
        post_id=str(data.get("tweetID") or post_id),
        author_name=_clean(data.get("user_name"), 120),
        author_handle=_clean(data.get("user_screen_name") or handle, 15),
        text=text,
        created=_clean(data.get("date"), 80),
        likes=_int(data.get("likes")),
        reposts=_int(data.get("retweets")),
        replies=_int(data.get("replies")),
        media=urls,
        links=_links_in(text),
        source="vxtwitter public mirror")


def read_post(handle: str, post_id: str,
              fetch: Fetch | None = None) -> XPost:
    """Read one public post, mirrors in order.  Raises XReadError
    honestly when no public route serves it."""
    if not _HANDLE.match(handle or "") or not str(post_id).isdigit():
        raise XReadError("bad handle or post id")
    fetch = fetch or _default_fetch
    errors: list[str] = []
    legs = (
        (f"https://api.fxtwitter.com/{handle}/status/{post_id}",
         _post_from_fx),
        (f"https://api.vxtwitter.com/{handle}/status/{post_id}",
         _post_from_vx),
    )
    for url, parse in legs:
        try:
            return parse(_get_json(fetch, url), handle, post_id)
        except Exception as exc:  # mirror down/private/deleted
            errors.append(f"{urlparse(url).hostname}: "
                          f"{type(exc).__name__}")
    raise XReadError(
        "no login-free public route served that post (private, "
        "deleted, or mirrors down: " + "; ".join(errors) + "). "
        "Devon does not use cookies or a login for this.")


def read_profile(handle: str, fetch: Fetch | None = None) -> XProfile:
    if not _HANDLE.match(handle or ""):
        raise XReadError("bad handle")
    fetch = fetch or _default_fetch
    try:
        data = _get_json(fetch, f"https://api.fxtwitter.com/{handle}")
    except Exception as exc:
        raise XReadError(
            f"no login-free public route served @{handle} "
            f"({type(exc).__name__}); nothing fabricated") from exc
    user = data.get("user") if isinstance(data.get("user"), dict) else data
    if not isinstance(user, dict) or not (
            user.get("screen_name") or user.get("name")):
        raise XReadError(f"mirror had no public profile for @{handle}")
    return XProfile(
        handle=_clean(user.get("screen_name") or handle, 15),
        name=_clean(user.get("name"), 120),
        bio=_clean(user.get("description"), 500),
        followers=_int(user.get("followers")),
        following=_int(user.get("following")),
        posts=_int(user.get("tweets") or user.get("statuses_count")),
        source="fxtwitter public mirror")


def _counts(post: XPost) -> str:
    parts = []
    for label, value in (("likes", post.likes),
                         ("reposts", post.reposts),
                         ("replies", post.replies),
                         ("views", post.views)):
        if value is not None:
            parts.append(f"{value:,} {label}")
    return " · ".join(parts)


def render_post(post: XPost) -> str:
    lines = [f"𝕏 {post.author_name or post.author_handle} "
             f"(@{post.author_handle})"]
    if post.created:
        lines.append(post.created)
    lines.append("")
    lines.append(post.text)
    if post.quote_text:
        lines.append("")
        lines.append(f"Quoting @{post.quote_handle}: "
                     f"{post.quote_text}")
    if post.reply_to:
        lines.append(f"(reply to @{post.reply_to})")
    counts = _counts(post)
    if counts:
        lines.append("")
        lines.append(counts)
    if post.media:
        lines.append(f"Media: {len(post.media)} item(s), noted "
                     "not downloaded:")
        lines += [f"• {url}" for url in post.media]
    if post.links:
        lines.append("Links:")
        lines += [f"• {url}" for url in post.links]
    lines.append("")
    lines.append(f"{post.canonical} — read login-free via "
                 f"{post.source}; no cookies, no key.")
    return "\n".join(lines)


def render_profile(profile: XProfile) -> str:
    lines = [f"𝕏 {profile.name or profile.handle} "
             f"(@{profile.handle})"]
    if profile.bio:
        lines.append(profile.bio)
    parts = []
    for label, value in (("followers", profile.followers),
                         ("following", profile.following),
                         ("posts", profile.posts)):
        if value is not None:
            parts.append(f"{value:,} {label}")
    if parts:
        lines.append(" · ".join(parts))
    lines.append(f"{profile.canonical} — read login-free via "
                 f"{profile.source}; no cookies, no key.")
    return "\n".join(lines)
