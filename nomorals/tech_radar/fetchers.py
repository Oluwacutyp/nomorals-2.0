"""Live tech-radar fetchers (wave 23): real signals, opt-in only.

Wave 22 left :class:`~.producers.LiveFetcherProducer` as an adapter
nobody wired: no concrete fetchers, so the radar still only saw the
box itself.  This module is the concrete layer:

* :class:`PyPIFetcher` -- PyPI JSON for the declared dependencies
  (``pyproject.toml``) -> new-version signals with ``published_at``
  from the release files, breaking when the newest release leaves
  the declared bounds or jumps a major over the installed version.
* :class:`GitHubReleasesFetcher` -- GitHub releases JSON (or the
  releases Atom feed) for owner-watched repos, unauthenticated,
  rate-limit honest (remaining/reset surfaced, 403/429 classified
  ``rate_limited``, never retried blind past a long ``Retry-After``).
* :class:`FeedFetcher` -- generic changelog / RSS / Atom fetcher.
  Telegram Bot API changelog and WhatsApp platform changes are
  *config entries* (:class:`FeedWatch`), not hardcoded scraping:
  RSS 2.0, Atom, generic HTML-heading changelogs and Markdown
  changelogs all parse through the same code path.
* :class:`ProviderModelsFetcher` -- OpenAI-compatible ``/models``
  listing shape.  The key is read from the env var *named* in config
  at fetch time, sent only in the Authorization header, and never
  logged, signalled or error-embedded.

Transport is injectable (tests use a fake; no test opens a socket).
The default transport is stdlib ``urllib`` with a timeout, a named
User-Agent, a response size cap and bounded retry/backoff on
429/5xx/network errors.  Failures are honest :class:`FetchError`s
with a classified ``kind`` -- a failed fetch is never an empty
"all quiet" result.

Network is opt-in: :class:`WatchlistConfig` defaults
``enabled=False`` and :func:`build_live_producers` /
:func:`run_live_fetchers` return no producers and make no requests
until the owner enables it (config flag or
``NM_TECH_RADAR_LIVE_FETCH=1``).  Nothing here auto-registers.
Signals carry provenance (``raw``: producer / provenance /
fetcher / url) and ``published_at`` so the adoption-lag inputs in
:func:`~.producers.ladder_inputs` measure real external lag.
Dedupe is the radar ledger's job, as with every producer.

Wave 24 fills :func:`default_watchlist` with research-verified
entries only (every URL opened live 2026-12-23; evidence table in
``docs/WAVE24_RADAR.md``): platform changelogs (Telegram Bot API,
Discord), model-provider changelogs (Anthropic, Gemini, OpenAI,
OpenRouter RSS), Python/FFmpeg/Chrome feeds, commit/tag Atom feeds
for upstreams that publish no GitHub releases (whatsmeow, TDLib,
discord.py), and tagged :class:`RepoWatch` entries for real
upstream repos (Baileys, aiogram, yt-dlp, Playwright, tdesktop).
Entries that could not be verified as fetchable official feeds
(WhatsApp changelog -- 403 to automated fetch; MTProto layer page
-- heading shape unproven; MT5 -- forum topics only, no feed;
Telethon -- moved off GitHub) ship disabled with honest notes
instead of guessed URLs.  Network stays OFF by default.
"""
from __future__ import annotations

import hashlib
import html as _html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional
from xml.etree import ElementTree

from .models import Maturity, Signal, SignalKind
from .producers import (PROVENANCE_LIVE, LiveFetcherProducer,
                        ProducerContext, ladder_inputs, run_producers)

__all__ = [
    "FetchError", "FetchRequest", "FetchResponse", "UrllibTransport",
    "HttpClient", "parse_datetime", "PackageWatch", "FeedWatch",
    "RepoWatch",
    "ProviderWatch", "WatchlistConfig", "default_watchlist",
    "declared_packages", "load_watchlist", "config_from_env",
    "PyPIFetcher", "GitHubReleasesFetcher", "FeedFetcher",
    "ProviderModelsFetcher", "parse_feed", "build_live_producers",
    "WhatsAppBetaFeature", "parse_whatsapp_beta_feature",
    "run_live_fetchers", "ENABLE_ENV", "WATCHLIST_ENV",
]

ENABLE_ENV = "NM_TECH_RADAR_LIVE_FETCH"
WATCHLIST_ENV = "NM_TECH_RADAR_WATCHLIST"
_DEFAULT_UA = "nomorals-tech-radar/0.1 (+owner-configured watchlist)"
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")


# ------------------------------------------------------------ errors

class FetchError(RuntimeError):
    """One honest fetch failure.  ``kind`` is machine-readable:
    ``http`` | ``rate_limited`` | ``network`` | ``timeout`` |
    ``size_cap`` | ``parse`` | ``config``.  URLs are sanitized
    (no query/userinfo) and headers/keys never appear here."""

    def __init__(self, kind: str, url: str, detail: str, *,
                 status: int = 0, retry_after: float = 0.0) -> None:
        self.kind = kind
        self.url = _sanitize_url(url)
        self.detail = detail
        self.status = status
        self.retry_after = retry_after
        super().__init__(
            f"{kind} fetch failed for {self.url}: {detail}"
            + (f" (HTTP {status})" if status else "")
            + (f" retry_after={retry_after:g}s" if retry_after else ""))

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "url": self.url,
                "detail": self.detail, "status": self.status,
                "retry_after": self.retry_after}


def _sanitize_url(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(str(url))
    except ValueError:
        return "<unparseable url>"
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urllib.parse.urlunsplit(
        (parts.scheme, host, parts.path, "", ""))


def _validate_url(url: str, what: str) -> str:
    url = str(url or "").strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"{what} url must be http(s) with a host: "
                         f"{_sanitize_url(url)!r}")
    if parts.username or parts.password:
        raise ValueError(f"{what} url must not embed credentials; "
                         "keys come from a named env var only")
    return url


# ---------------------------------------------------------- transport

@dataclass(frozen=True)
class FetchRequest:
    url: str
    headers: tuple[tuple[str, str], ...] = ()
    timeout_s: float = 15.0
    max_bytes: int = 2_000_000

    def header(self, name: str) -> str:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return ""


@dataclass(frozen=True)
class FetchResponse:
    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)
    url: str = ""

    def header(self, name: str) -> str:
        for key, value in self.headers.items():
            if key.lower() == name.lower():
                return str(value)
        return ""

    def text(self) -> str:
        charset = "utf-8"
        ctype = self.header("content-type")
        match = re.search(r"charset=([\w.-]+)", ctype)
        if match:
            charset = match.group(1)
        return self.body.decode(charset, errors="replace")

    def json(self, url: str) -> Any:
        try:
            return json.loads(self.text())
        except (ValueError, UnicodeDecodeError) as exc:
            raise FetchError("parse", url,
                             f"invalid JSON body: {exc}") from exc


Transport = Callable[[FetchRequest], FetchResponse]


class UrllibTransport:
    """Default transport: stdlib urllib, size-capped read.

    HTTP error statuses come back as responses (the client
    classifies/retries them); connection failures raise
    :class:`FetchError` kind ``network``/``timeout``."""

    def __call__(self, request: FetchRequest) -> FetchResponse:
        _validate_url(request.url, "fetch")
        req = urllib.request.Request(
            request.url, method="GET",
            headers=dict(request.headers))
        try:
            with urllib.request.urlopen(
                    req, timeout=request.timeout_s) as resp:
                body = resp.read(request.max_bytes + 1)
                return FetchResponse(
                    status=int(resp.status), body=body,
                    headers={k.lower(): v
                             for k, v in resp.headers.items()},
                    url=resp.geturl() or request.url)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(request.max_bytes + 1)
            except Exception:  # noqa: BLE001 - body is diagnostic only
                body = b""
            headers = {}
            if exc.headers is not None:
                headers = {k.lower(): v
                           for k, v in exc.headers.items()}
            return FetchResponse(status=int(exc.code), body=body,
                                 headers=headers, url=request.url)
        except TimeoutError as exc:
            raise FetchError("timeout", request.url,
                             f"timed out after {request.timeout_s:g}s"
                             ) from exc
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            kind = ("timeout" if isinstance(reason, TimeoutError)
                    else "network")
            raise FetchError(kind, request.url,
                             f"{type(reason).__name__}: {reason}"
                             ) from exc


class HttpClient:
    """Bounded retry/backoff over an injectable transport.

    Retries 429/5xx and network/timeout errors up to
    ``max_retries`` extra attempts, exponential backoff capped at
    ``backoff_cap_s``; a ``Retry-After`` longer than the cap is
    surfaced immediately as ``rate_limited`` (the next scheduled
    cycle retries -- sleeping for an hour in a producer is not
    backoff, it is a wedge).  Other 4xx fail at once."""

    def __init__(self, transport: Optional[Transport] = None, *,
                 timeout_s: float = 15.0, max_bytes: int = 2_000_000,
                 max_retries: int = 2, backoff_base_s: float = 0.5,
                 backoff_cap_s: float = 8.0,
                 user_agent: str = _DEFAULT_UA,
                 sleeper: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.time) -> None:
        self._transport = transport or UrllibTransport()
        self.timeout_s = float(timeout_s)
        self.max_bytes = int(max_bytes)
        self.max_retries = max(0, int(max_retries))
        self.backoff_base_s = float(backoff_base_s)
        self.backoff_cap_s = float(backoff_cap_s)
        self.user_agent = user_agent
        self._sleeper = sleeper
        self._clock = clock
        self.requests_made = 0

    def get(self, url: str, *, headers: Mapping[str, str] | None = None,
            accept: str = "*/*") -> FetchResponse:
        _validate_url(url, "fetch")
        merged = {"User-Agent": self.user_agent, "Accept": accept}
        merged.update(headers or {})
        request = FetchRequest(url=url, headers=tuple(merged.items()),
                               timeout_s=self.timeout_s,
                               max_bytes=self.max_bytes)
        last_error: Optional[FetchError] = None
        for attempt in range(self.max_retries + 1):
            if attempt:
                delay = min(self.backoff_cap_s,
                            self.backoff_base_s * (2 ** (attempt - 1)))
                if last_error is not None and last_error.retry_after:
                    delay = max(delay, min(last_error.retry_after,
                                           self.backoff_cap_s))
                if delay > 0:
                    self._sleeper(delay)
            self.requests_made += 1
            try:
                response = self._transport(request)
            except FetchError as exc:
                last_error = exc
                if exc.kind in ("network", "timeout"):
                    continue
                raise
            if len(response.body) > self.max_bytes:
                raise FetchError(
                    "size_cap", url,
                    f"response exceeds {self.max_bytes} byte cap "
                    f"({len(response.body)} bytes); refusing to parse "
                    "an unbounded body", status=response.status)
            if 200 <= response.status < 300:
                return response
            error = self._classify(url, response)
            last_error = error
            retryable = (response.status in _RETRY_STATUSES
                         or error.kind == "rate_limited")
            if not retryable:
                raise error
            if error.retry_after > self.backoff_cap_s:
                raise error  # honest rate limit; next cycle retries
        assert last_error is not None
        raise last_error

    def _classify(self, url: str,
                  response: FetchResponse) -> FetchError:
        retry_after = _retry_after(response, self._clock())
        remaining = response.header("x-ratelimit-remaining").strip()
        rate_limited = (
            response.status == 429
            or (response.status == 403
                and (remaining == "0" or retry_after > 0)))
        if rate_limited:
            reset = response.header("x-ratelimit-reset").strip()
            detail = "rate limited by provider"
            if remaining:
                detail += f" (x-ratelimit-remaining={remaining}"
                detail += f", reset={reset})" if reset else ")"
            return FetchError("rate_limited", url, detail,
                              status=response.status,
                              retry_after=retry_after)
        snippet = response.text()[:200].strip()
        return FetchError("http", url,
                          snippet or f"HTTP {response.status}",
                          status=response.status,
                          retry_after=retry_after)


def _retry_after(response: FetchResponse, now: float) -> float:
    raw = response.header("retry-after").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            parsed = parse_datetime(raw)
            if parsed:
                return max(0.0, parsed - now)
    reset = response.header("x-ratelimit-reset").strip()
    if reset and response.header(
            "x-ratelimit-remaining").strip() == "0":
        try:
            return max(0.0, float(reset) - now)
        except ValueError:
            return 0.0
    return 0.0


# ------------------------------------------------------------- parsing

def parse_datetime(value: Any) -> float:
    """Epoch seconds from ISO-8601 / RFC-822 / epoch / date-only
    strings; 0.0 when unparseable (never invented)."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    iso = text.replace("Z", "+00:00") if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(text)
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
    except (TypeError, ValueError):
        pass
    # Ordinal days ("November 20th, 2026", FFmpeg news titles) and
    # month-year headings ("December, 2026", OpenAI changelog)
    # are real changelog shapes; normalize, never invent a day
    # beyond the month start the heading itself states.
    cleaned = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", text)
    for fmt in ("%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%Y-%m-%d",
                "%B, %Y", "%B %Y", "%b %Y"):
        try:
            return datetime.strptime(cleaned, fmt).replace(
                tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    match = re.search(
        r"(\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2}(?:st|nd|rd|th)?, "
        r"\d{4}|\d{1,2}(?:st|nd|rd|th)? [A-Z][a-z]+ \d{4}|"
        r"(?:January|February|March|April|May|June|July|August|"
        r"September|October|November|December),? \d{4})", text)
    if match and match.group(1) != text:
        return parse_datetime(match.group(1))
    return 0.0


def _version_tuple(version: str) -> tuple[int, ...]:
    parts = []
    for chunk in re.split(r"[.\-+_]", str(version)):
        match = re.match(r"\d+", chunk)
        parts.append(int(match.group()) if match else 0)
    return tuple(parts) or (0,)


def _is_prerelease(version: str) -> bool:
    return bool(re.search(r"(a|b|c|rc|alpha|beta|dev|pre)\d*$",
                          str(version).lower()))


_SPEC_RE = re.compile(r"(>=|<=|==|!=|~=|>|<)\s*([0-9][\w.+-]*)")


def _satisfies(version: str, spec: str) -> bool:
    vt = _version_tuple(version)
    for op, bound in _SPEC_RE.findall(spec or ""):
        bt = _version_tuple(bound)
        width = max(len(vt), len(bt))
        left = vt + (0,) * (width - len(vt))
        right = bt + (0,) * (width - len(bt))
        ok = {">=": left >= right, ">": left > right,
              "<=": left <= right, "<": left < right,
              "==": left == right, "!=": left != right,
              "~=": left >= right and left[:1] == right[:1]}[op]
        if not ok:
            return False
    return True


def _strip_markup(text: str, limit: int = 600) -> str:
    cleaned = _html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    cleaned = re.sub(r"[#>*`_]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()[:limit]


# -------------------------------------------------------------- config

@dataclass(frozen=True)
class PackageWatch:
    name: str
    declared_spec: str = ""        # e.g. ">=1.36,<2" from pyproject
    installed_version: str = ""    # "" = unknown / not installed
    groups: tuple[str, ...] = ()


@dataclass(frozen=True)
class FeedWatch:
    """One changelog/feed config entry.  ``url=""`` or
    ``enabled=False`` keeps the entry visible in config without
    fetching it (e.g. an official URL the owner still has to set)."""

    name: str
    url: str = ""
    kind: str = "platform"         # SignalKind value
    departments: tuple[str, ...] = ("community",)
    capabilities: tuple[str, ...] = ()
    trust: float = 0.85
    enabled: bool = True
    note: str = ""
    # "" = generic feed signal; "whatsapp_beta" = enrich each item
    # with the beta-feature parser (feature/status/platform/version,
    # wave 32).  Unknown parsers are refused, never silently generic.
    parser: str = ""

    def __post_init__(self) -> None:
        if self.url:
            _validate_url(self.url, f"feed {self.name!r}")
        SignalKind(str(self.kind).lower())  # validate kind early
        if self.parser not in ("", "whatsapp_beta"):
            raise ValueError(
                f"feed {self.name!r}: unknown parser {self.parser!r}")


@dataclass(frozen=True)
class RepoWatch:
    """One watched GitHub repo with department/capability tags
    (wave 24).  A bare ``"owner/repo"`` string in config still
    works and normalizes to this with core defaults."""

    repo: str                      # "owner/repo"
    kind: str = "tool"             # SignalKind value
    departments: tuple[str, ...] = ("core",)
    capabilities: tuple[str, ...] = ()
    trust: float = 0.9
    enabled: bool = True
    note: str = ""

    def __post_init__(self) -> None:
        if not _REPO_RE.match(str(self.repo)):
            raise ValueError(
                f"github repo must be 'owner/repo', got {self.repo!r}")
        SignalKind(str(self.kind).lower())  # validate kind early


@dataclass(frozen=True)
class ProviderWatch:
    """OpenAI-compatible provider.  ``api_key_env`` is the env var
    NAME only -- the value is read at fetch time and never stored
    in config, signals or errors."""

    name: str
    base_url: str
    api_key_env: str = ""
    models_path: str = "/models"
    departments: tuple[str, ...] = ("llm",)
    trust: float = 0.9
    known_models: tuple[str, ...] = ()   # emit only models not listed
    enabled: bool = True

    def __post_init__(self) -> None:
        _validate_url(self.base_url, f"provider {self.name!r}")
        if self.api_key_env and not _ENV_NAME_RE.match(self.api_key_env):
            raise ValueError(
                f"provider {self.name!r}: api_key_env must be an env "
                f"var NAME, got {self.api_key_env!r}")

    @property
    def models_url(self) -> str:
        return (self.base_url.rstrip("/")
                + "/" + self.models_path.lstrip("/"))


@dataclass(frozen=True)
class WatchlistConfig:
    """Owner-configurable watchlist.  Network is OFF by default."""

    enabled: bool = False
    # None = declared deps from pyproject; () = watch no packages.
    pypi_packages: Optional[tuple[PackageWatch, ...]] = None
    # Entries may be bare "owner/repo" strings (wave 23 shape);
    # they normalize to RepoWatch in __post_init__.
    github_repos: tuple[RepoWatch, ...] = ()
    github_format: str = "json"    # json | atom
    feeds: tuple[FeedWatch, ...] = ()
    providers: tuple[ProviderWatch, ...] = ()
    timeout_s: float = 15.0
    max_bytes: int = 2_000_000
    max_retries: int = 2
    backoff_base_s: float = 0.5
    backoff_cap_s: float = 8.0
    user_agent: str = _DEFAULT_UA
    max_items_per_source: int = 20
    max_age_days: float = 180.0    # feed/github window; 0 = no window

    def __post_init__(self) -> None:
        if self.github_format not in ("json", "atom"):
            raise ValueError("github_format must be 'json' or 'atom'")
        object.__setattr__(self, "github_repos", tuple(
            repo if isinstance(repo, RepoWatch)
            else RepoWatch(repo=str(repo))
            for repo in self.github_repos))

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "pypi_packages": (
                None if self.pypi_packages is None else
                [{"name": p.name, "declared_spec": p.declared_spec,
                  "installed_version": p.installed_version,
                  "groups": list(p.groups)}
                 for p in self.pypi_packages]),
            "github_repos": [
                {"repo": r.repo, "kind": r.kind,
                 "departments": list(r.departments),
                 "capabilities": list(r.capabilities),
                 "trust": r.trust, "enabled": r.enabled,
                 "note": r.note} for r in self.github_repos],
            "github_format": self.github_format,
            "feeds": [{"name": f.name, "url": f.url, "kind": f.kind,
                       "departments": list(f.departments),
                       "capabilities": list(f.capabilities),
                       "trust": f.trust, "enabled": f.enabled,
                       "note": f.note, "parser": f.parser}
                      for f in self.feeds],
            "providers": [{"name": p.name, "base_url": p.base_url,
                           "api_key_env": p.api_key_env,
                           "models_path": p.models_path,
                           "departments": list(p.departments),
                           "trust": p.trust,
                           "known_models": list(p.known_models),
                           "enabled": p.enabled}
                          for p in self.providers],
            "timeout_s": self.timeout_s, "max_bytes": self.max_bytes,
            "max_retries": self.max_retries,
            "backoff_base_s": self.backoff_base_s,
            "backoff_cap_s": self.backoff_cap_s,
            "user_agent": self.user_agent,
            "max_items_per_source": self.max_items_per_source,
            "max_age_days": self.max_age_days,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "WatchlistConfig":
        packages = data.get("pypi_packages", None)
        if packages is not None:
            packages = tuple(
                p if isinstance(p, PackageWatch) else PackageWatch(
                    name=str(p["name"]) if isinstance(p, Mapping)
                    else str(p),
                    declared_spec=str(p.get("declared_spec", ""))
                    if isinstance(p, Mapping) else "",
                    installed_version=str(p.get("installed_version", ""))
                    if isinstance(p, Mapping) else "",
                    groups=tuple(p.get("groups", ()))
                    if isinstance(p, Mapping) else ())
                for p in packages)
        return cls(
            enabled=bool(data.get("enabled", False)),
            pypi_packages=packages,
            github_repos=tuple(
                r if isinstance(r, RepoWatch)
                else RepoWatch(
                    repo=str(r["repo"]),
                    kind=str(r.get("kind", "tool")),
                    departments=tuple(r.get("departments", ("core",))),
                    capabilities=tuple(r.get("capabilities", ())),
                    trust=float(r.get("trust", 0.9)),
                    enabled=bool(r.get("enabled", True)),
                    note=str(r.get("note", "")))
                if isinstance(r, Mapping) else RepoWatch(repo=str(r))
                for r in data.get("github_repos", ())),
            github_format=str(data.get("github_format", "json")),
            feeds=tuple(
                f if isinstance(f, FeedWatch) else FeedWatch(
                    name=str(f["name"]), url=str(f.get("url", "")),
                    kind=str(f.get("kind", "platform")),
                    departments=tuple(f.get("departments",
                                            ("community",))),
                    capabilities=tuple(f.get("capabilities", ())),
                    trust=float(f.get("trust", 0.85)),
                    enabled=bool(f.get("enabled", True)),
                    note=str(f.get("note", "")),
                    parser=str(f.get("parser", "")))
                for f in data.get("feeds", ())),
            providers=tuple(
                p if isinstance(p, ProviderWatch) else ProviderWatch(
                    name=str(p["name"]),
                    base_url=str(p["base_url"]),
                    api_key_env=str(p.get("api_key_env", "")),
                    models_path=str(p.get("models_path", "/models")),
                    departments=tuple(p.get("departments", ("llm",))),
                    trust=float(p.get("trust", 0.9)),
                    known_models=tuple(p.get("known_models", ())),
                    enabled=bool(p.get("enabled", True)))
                for p in data.get("providers", ())),
            timeout_s=float(data.get("timeout_s", 15.0)),
            max_bytes=int(data.get("max_bytes", 2_000_000)),
            max_retries=int(data.get("max_retries", 2)),
            backoff_base_s=float(data.get("backoff_base_s", 0.5)),
            backoff_cap_s=float(data.get("backoff_cap_s", 8.0)),
            user_agent=str(data.get("user_agent", _DEFAULT_UA)),
            max_items_per_source=int(
                data.get("max_items_per_source", 20)),
            max_age_days=float(data.get("max_age_days", 180.0)),
        )


def default_watchlist() -> WatchlistConfig:
    """Research-verified defaults, network OFF (wave 24).

    Every URL below was opened live on 2026-12-23 and confirmed
    as the official changelog/feed/releases source for its entry;
    the evidence table (URL, source, verified how/date, format,
    parser route) is ``docs/WAVE24_RADAR.md``.  Nothing here is a
    guessed URL: sources that could not be verified as fetchable
    official feeds ship disabled with an honest note instead
    (WhatsApp changelog 403s automated fetch; the MTProto layer
    page's heading shape is unproven; MT5 updates are forum topics
    with no feed; Telethon moved off GitHub to Codeberg and is
    covered by the PyPI declared-dep watch).

    PyPI watches the declared deps (which already cover Telethon,
    discord.py, yt-dlp and Playwright version signals); GitHub
    repo watches add release notes for verified real upstreams;
    upstreams with zero GitHub releases (whatsmeow, TDLib) and
    discord.py (tags only) are watched via their Atom feeds.
    Providers are the OpenAI-compatible shapes keyed by env var
    name; a provider with no key in env is skipped without a
    request.  Enabling the watchlist is still the owner's opt-in.
    """
    return WatchlistConfig(
        enabled=False,
        pypi_packages=None,
        github_repos=(
            RepoWatch(
                repo="WhiskeySockets/Baileys",
                departments=("community", "social"),
                capabilities=("whatsapp protocol", "whatsapp web"),
                trust=0.8,
                note="verified real upstream (active releases, "
                     "v7.3.0 2026-12-22); UNOFFICIAL WhatsApp "
                     "protocol library -- protocol-breakage and "
                     "account-risk signal, not Meta-official"),
            RepoWatch(
                repo="aiogram/aiogram",
                departments=("community",),
                capabilities=("telegram bot api",),
                trust=0.9,
                note="verified real upstream; releases track Bot "
                     "API versions (Bot API 10.5 support release "
                     "seen 2026-12-23); not a declared dep"),
            RepoWatch(
                repo="yt-dlp/yt-dlp",
                departments=("voice", "core"),
                capabilities=("media extraction", "extractor fixes"),
                trust=0.9,
                note="verified official repo; release notes carry "
                     "extractor changes the PyPI version signal "
                     "does not"),
            RepoWatch(
                repo="microsoft/playwright",
                departments=("browser",),
                capabilities=("browser automation", "chromium roll"),
                trust=0.9,
                note="verified official repo; release notes name "
                     "bundled Chromium/Firefox/WebKit versions"),
            RepoWatch(
                repo="telegramdesktop/tdesktop",
                departments=("community", "social"),
                capabilities=("mtproto layer", "telegram client"),
                trust=0.9,
                note="verified official Telegram Desktop repo; "
                     "frequent releases carry MTProto layer bumps "
                     "ahead of the layer docs"),
        ),
        feeds=(
            FeedWatch(
                name="telegram-bot-api-changelog",
                url="https://core.telegram.org/bots/api-changelog",
                kind="platform", departments=("community", "social"),
                capabilities=("telegram bot api", "mtproto"),
                trust=0.95,
                note="official Bot API changelog, dated HTML "
                     "headings (Bot API 10.5, 2026-11-22, seen "
                     "2026-12-23)"),
            FeedWatch(
                name="discord-developer-change-log",
                url="https://docs.discord.com/developers/change-log",
                kind="platform", departments=("community", "social"),
                capabilities=("discord api", "discord gateway"),
                trust=0.95,
                note="official Discord developer change log; "
                     "undated h2 entry titles (top-level-heading "
                     "parse), verified 2026-12-23"),
            FeedWatch(
                name="anthropic-release-notes",
                url="https://platform.claude.com/docs/en/"
                    "release-notes/overview",
                kind="provider", departments=("llm",),
                capabilities=("claude models", "anthropic api"),
                trust=0.95,
                note="official Claude Platform release notes, "
                     "dated headings newest-first, verified "
                     "2026-12-23"),
            FeedWatch(
                name="gemini-api-changelog",
                url="https://ai.google.dev/gemini-api/docs/changelog",
                kind="provider", departments=("llm",),
                capabilities=("gemini models", "gemini api"),
                trust=0.95,
                note="official Gemini API changelog, dated "
                     "headings, verified 2026-12-23"),
            FeedWatch(
                name="openai-api-changelog",
                url="https://platform.openai.com/docs/changelog",
                kind="provider", departments=("llm",),
                capabilities=("openai models", "openai api"),
                trust=0.95,
                note="official OpenAI API changelog; month "
                     "headings with dated entries in section text "
                     "(summary digest re-emits intra-month "
                     "updates), verified 2026-12-23"),
            FeedWatch(
                name="openrouter-changelog-rss",
                url="https://openrouter.ai/docs/changelog/rss.xml",
                kind="provider", departments=("llm",),
                capabilities=("openrouter models", "openrouter api"),
                trust=0.9,
                note="official OpenRouter changelog RSS, dated "
                     "items with guids, verified 2026-12-23"),
            FeedWatch(
                name="python-insider-rss",
                url="https://blog.python.org/rss.xml",
                kind="library", departments=("core",),
                capabilities=("python releases", "cpython"),
                trust=0.95,
                note="official Python Insider RSS (release posts "
                     "incl. alphas), verified 2026-12-23"),
            FeedWatch(
                name="ffmpeg-news-rss",
                url="https://ffmpeg.org/main.rss",
                kind="tool", departments=("voice", "core"),
                capabilities=("ffmpeg", "media transcoding"),
                trust=0.95,
                note="official FFmpeg news RSS linked from "
                     "ffmpeg.org, verified 2026-12-23"),
            FeedWatch(
                name="chrome-releases-atom",
                url="https://chromereleases.googleblog.com/feeds/"
                    "posts/default?redirect=false",
                kind="platform", departments=("browser",),
                capabilities=("chrome releases", "chromium"),
                trust=0.9,
                note="official Chrome Releases Atom; the plain "
                     "feed URL redirects to a stale Feedburner "
                     "copy, ?redirect=false serves the live feed "
                     "(verified current 2026-12-23)"),
            FeedWatch(
                name="whatsmeow-commits-atom",
                url="https://github.com/tulir/whatsmeow/commits.atom",
                kind="protocol_layer",
                departments=("community", "social"),
                capabilities=("whatsapp protocol", "whatsmeow"),
                trust=0.8,
                note="verified real upstream but ZERO GitHub "
                     "releases/tags, so commits Atom is the "
                     "working route; UNOFFICIAL WhatsApp protocol "
                     "library, noisy by nature"),
            FeedWatch(
                name="tdlib-commits-atom",
                url="https://github.com/tdlib/td/commits.atom",
                kind="protocol_layer",
                departments=("community", "social"),
                capabilities=("mtproto layer", "tdlib"),
                trust=0.85,
                note="official TDLib repo but ZERO GitHub "
                     "releases, so commits Atom is the working "
                     "route; noisy by nature"),
            FeedWatch(
                name="discord-py-tags-atom",
                url="https://github.com/Rapptz/discord.py/tags.atom",
                kind="library", departments=("community",),
                capabilities=("discord.py", "discord api"),
                trust=0.85,
                note="verified real upstream; publishes NO GitHub "
                     "releases (tags only), so tags Atom; version "
                     "signal also covered by PyPI declared deps"),
            # ---- disabled: honest gaps, never guessed URLs ----
            FeedWatch(
                name="whatsapp-platform-changes",
                url="https://developers.facebook.com/documentation/"
                    "business-messaging/whatsapp/changelog",
                kind="platform", departments=("community", "social"),
                capabilities=("whatsapp platform",),
                trust=0.95, enabled=False,
                note="official Meta WhatsApp changelog URL "
                     "corroborated by multiple sources citing it "
                     "verbatim, BUT automated fetch returned HTTP "
                     "403 on 2026-12-23; enable only if deployment "
                     "egress passes, else this would error every "
                     "cycle"),
            FeedWatch(
                name="telegram-mtproto-layer-changelog",
                url="https://core.telegram.org/api/layers",
                kind="protocol_layer",
                departments=("community", "social"),
                capabilities=("mtproto layer",),
                trust=0.95, enabled=False,
                note="official layer changelog page verified to "
                     "exist 2026-12-23, but its heading shape is "
                     "unproven for the generic parser (prose + "
                     "constructor lists, no dated headings "
                     "observed); layer signal meanwhile via "
                     "tdesktop releases + tdlib commits"),
            FeedWatch(
                name="mt5-platform-updates",
                url="", kind="platform", departments=("core",),
                capabilities=("metatrader 5", "mql5"),
                trust=0.9, enabled=False,
                note="no official MT5/MetaQuotes feed found "
                     "2026-12-23: platform updates are MQL5 forum "
                     "topics (e.g. build 6410, 2026-12-11); the "
                     "mql5 blogs RSS is community trading blogs, "
                     "not platform updates -- do not use it"),
            # ---- wave-25 birthdays sources, wave-32 verified ----
            # WABetaInfo: feed + article opened live 2026-12-23
            # (docs/WAVE32_RADAR.md) -> enabled with the beta
            # parser.  Help Center: official, but root 403s
            # automated fetch and no feed shape verified -> stays
            # disabled.  Beta changelogs: still no canonical URL.
            FeedWatch(
                name="wabetainfo-whatsapp-beta",
                url="https://wabetainfo.com/feed",
                kind="platform", departments=("community", "social"),
                capabilities=("whatsapp beta", "whatsapp birthdays"),
                trust=0.7, parser="whatsapp_beta",
                note="UNOFFICIAL WhatsApp beta tracker; RSS feed "
                     "verified live 2026-12-23 (current items "
                     "2026-12-15..23, title/link/pubDate/guid; "
                     "article Key Points table gives feature/"
                     "status/compatibility/availability, parsed "
                     "by parser='whatsapp_beta'). Trust below "
                     "official sources: beta teardown, not Meta "
                     "confirmation. Evidence: docs/WAVE32_RADAR.md"),
            FeedWatch(
                name="whatsapp-help-center",
                url="https://faq.whatsapp.com/",
                kind="platform", departments=("community", "social"),
                capabilities=("whatsapp help", "whatsapp birthdays"),
                trust=0.95, enabled=False,
                note="official WhatsApp Help Center; article/"
                     "category pages verified to exist 2026-12-23 "
                     "via search + opened category page, BUT the "
                     "root returned HTTP 403 to automated fetch "
                     "and no RSS/sitemap feed shape was verified "
                     "-- enabling would error or guess. A "
                     "birthday-reminders article, if/when "
                     "published, remains the official rollout "
                     "confirmation. Evidence: docs/WAVE32_RADAR.md"),
            FeedWatch(
                name="whatsapp-beta-changelogs",
                url="", kind="platform",
                departments=("community", "social"),
                capabilities=("whatsapp beta", "whatsapp birthdays"),
                trust=0.85, enabled=False,
                note="WhatsApp Android/iOS beta changelogs (store "
                     "beta notes / in-app what's-new); no canonical "
                     "public URL verified 2026-12-23 -- beta signal "
                     "meanwhile via the verified WABetaInfo feed "
                     "above; do not guess a store URL"),
            FeedWatch(
                name="telethon-upstream",
                url="", kind="library", departments=("community",),
                capabilities=("telethon", "mtproto"),
                trust=0.85, enabled=False,
                note="LonamiWebs/Telethon archived on GitHub "
                     "2026-02-21 and moved to Codeberg "
                     "(codeberg.org/Lonami/Telethon); no verified "
                     "releases feed there -- release signal "
                     "covered by the PyPI declared-dep watch"),
        ),
        providers=(
            ProviderWatch(name="openai",
                          base_url="https://api.openai.com/v1",
                          api_key_env="OPENAI_API_KEY"),
            ProviderWatch(name="openrouter",
                          base_url="https://openrouter.ai/api/v1",
                          api_key_env="OPENROUTER_API_KEY"),
        ),
    )


def load_watchlist(path: str | Path) -> WatchlistConfig:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        raise ValueError("watchlist file must contain a JSON object")
    return WatchlistConfig.from_dict(data)


def config_from_env(env: Optional[Mapping[str, str]] = None,
                    base: Optional[WatchlistConfig] = None,
                    ) -> WatchlistConfig:
    """Watchlist from ``NM_TECH_RADAR_WATCHLIST`` (JSON path) or the
    defaults, with ``NM_TECH_RADAR_LIVE_FETCH=1`` as the opt-in."""
    env = os.environ if env is None else env
    config = base
    if config is None:
        path = (env.get(WATCHLIST_ENV) or "").strip()
        config = load_watchlist(path) if path else default_watchlist()
    flag = (env.get(ENABLE_ENV) or "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        config = replace(config, enabled=True)
    elif flag in ("0", "false", "no", "off"):
        config = replace(config, enabled=False)
    return config


_REQ_RE = re.compile(r"^\s*([A-Za-z0-9._-]+)\s*(?:\[[^\]]*\])?\s*(.*)$")


def declared_packages(repo_root: str | Path, *,
                      installed: Optional[Callable[[str],
                                                   Optional[str]]] = None,
                      ) -> tuple[PackageWatch, ...]:
    """Declared deps from ``pyproject.toml`` (core + extras), with
    installed versions from local metadata when available."""
    root = Path(repo_root)
    pyproject = root / "pyproject.toml"
    if not pyproject.exists():
        return ()
    import tomllib
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    project = data.get("project", {})
    groups: dict[str, Any] = {"core": project.get("dependencies", [])}
    groups.update(project.get("optional-dependencies", {}) or {})
    slots: dict[str, dict[str, Any]] = {}
    for group, reqs in groups.items():
        for req in reqs or []:
            match = _REQ_RE.match(str(req).split(";")[0])
            if not match:
                continue
            name = match.group(1).lower().replace("_", "-")
            slot = slots.setdefault(name, {"specs": [], "groups": set()})
            spec = (match.group(2) or "").strip()
            if spec and spec not in slot["specs"]:
                slot["specs"].append(spec)
            slot["groups"].add(group)
    if installed is None:
        def installed(name: str) -> Optional[str]:  # noqa: F811
            from importlib import metadata
            try:
                return metadata.version(name)
            except metadata.PackageNotFoundError:
                return None
    return tuple(
        PackageWatch(name=name,
                     declared_spec=",".join(slot["specs"]),
                     installed_version=installed(name) or "",
                     groups=tuple(sorted(slot["groups"])))
        for name, slot in sorted(slots.items()))


# ------------------------------------------------------------- signals

def _live_signal(*, fetcher: str, fetch_url: str, now: float,
                 extra_raw: Iterable[tuple[str, str]] = (),
                 **kw: Any) -> Signal:
    raw = (("producer", f"live:{fetcher}"),
           ("provenance", PROVENANCE_LIVE),
           ("fetcher", fetcher),
           ("url", _sanitize_url(fetch_url)),
           *tuple(extra_raw))
    kw.setdefault("source", f"live:{fetcher}")
    kw.setdefault("discovered_at", now)
    kw.setdefault("evidence", (fetch_url,) if fetch_url else ())
    return Signal(raw=raw, **kw)


class _BaseFetcher:
    name = "base"

    def __init__(self, client: HttpClient, *,
                 clock: Callable[[], float] = time.time,
                 max_items: int = 20,
                 max_age_days: float = 180.0) -> None:
        self._client = client
        self._clock = clock
        self.max_items = max(1, int(max_items))
        self.max_age_days = float(max_age_days)
        self.last_scan: dict[str, Any] = {}
        self.errors: list[dict[str, Any]] = []

    def _too_old(self, published_at: float, now: float) -> bool:
        return bool(self.max_age_days and published_at
                    and now - published_at
                    > self.max_age_days * 86400.0)


# ---------------------------------------------------------------- PyPI

class PyPIFetcher(_BaseFetcher):
    name = "pypi"

    def __init__(self, client: HttpClient,
                 packages: Iterable[PackageWatch], **kw: Any) -> None:
        super().__init__(client, **kw)
        self.packages = tuple(packages)

    def __call__(self) -> list[Signal]:
        now = self._clock()
        signals: list[Signal] = []
        self.errors = []
        counts = {"watched": len(self.packages), "new_versions": 0,
                  "up_to_date": 0, "errors": 0}
        for package in self.packages:
            url = ("https://pypi.org/pypi/"
                   f"{urllib.parse.quote(package.name)}/json")
            try:
                payload = self._client.get(
                    url, accept="application/json").json(url)
                signal = self._signal_for(package, payload, url, now)
            except FetchError as exc:
                counts["errors"] += 1
                self.errors.append({"package": package.name,
                                    **exc.to_dict()})
                continue
            if signal is None:
                counts["up_to_date"] += 1
            else:
                counts["new_versions"] += 1
                signals.append(signal)
        self.last_scan = {**counts, "errors_detail": self.errors}
        if counts["errors"] and not signals \
                and counts["up_to_date"] == 0 and self.packages:
            first = self.errors[0]
            raise FetchError(first["kind"], first["url"],
                             f"all {counts['errors']} PyPI fetches "
                             f"failed; first: {first['detail']}",
                             status=first["status"],
                             retry_after=first["retry_after"])
        return signals

    def _signal_for(self, package: PackageWatch, payload: Any,
                    url: str, now: float) -> Optional[Signal]:
        if not isinstance(payload, Mapping):
            raise FetchError("parse", url, "PyPI payload not an object")
        info = payload.get("info") or {}
        version = str(info.get("version") or "")
        if not version:
            raise FetchError("parse", url,
                             "PyPI payload missing info.version")
        installed = package.installed_version
        if installed and _version_tuple(installed) \
                >= _version_tuple(version) \
                and not _is_prerelease(version):
            return None  # already on (or past) the newest release
        releases = payload.get("releases") or {}
        files = releases.get(version) or payload.get("urls") or []
        published = 0.0
        yanked_only = bool(files)
        for entry in files:
            if not isinstance(entry, Mapping):
                continue
            if not entry.get("yanked"):
                yanked_only = False
            stamp = parse_datetime(entry.get("upload_time_iso_8601")
                                   or entry.get("upload_time"))
            if stamp and (not published or stamp < published):
                published = stamp
        outside = bool(package.declared_spec) and not _satisfies(
            version, package.declared_spec)
        major_jump = bool(installed) and _version_tuple(version)[:1] \
            > _version_tuple(installed)[:1]
        prerelease = _is_prerelease(version)
        summary = str(info.get("summary") or "")
        detail = (f"PyPI newest {package.name} {version}"
                  + (f" (installed {installed})" if installed
                     else " (not installed / version unknown)")
                  + (f"; declared {package.declared_spec}"
                     if package.declared_spec else "")
                  + ("; OUTSIDE declared bounds -- upgrading needs a "
                     "bound change + canary, not a blind bump"
                     if outside else "")
                  + ("; yanked-only release files" if yanked_only
                     else "")
                  + (f". {summary}" if summary else ""))
        return _live_signal(
            fetcher=self.name, fetch_url=url, now=now,
            name=f"new release: {package.name} {version}",
            kind=SignalKind.LIBRARY,
            external_id=f"pypi:{package.name}:{version}",
            version=version,
            url=str(info.get("project_url")
                    or f"https://pypi.org/project/{package.name}/"),
            summary=detail,
            capabilities=(f"upgrade {package.name}",),
            departments=("core",),
            maturity=(Maturity.BETA if prerelease else Maturity.STABLE),
            trust=0.95, breaking=outside or major_jump, cost=0.3,
            published_at=published)


# -------------------------------------------------------------- GitHub

class GitHubReleasesFetcher(_BaseFetcher):
    """One watched repo.  Unauthenticated: the public rate limit is
    surfaced in ``last_scan`` and a 403/429 is ``rate_limited``,
    never an empty release list."""

    def __init__(self, client: HttpClient,
                 repo: "str | RepoWatch", *,
                 fmt: str = "json", **kw: Any) -> None:
        super().__init__(client, **kw)
        self.watch = (repo if isinstance(repo, RepoWatch)
                      else RepoWatch(repo=str(repo)))
        self.repo = self.watch.repo
        self.fmt = fmt
        self.name = f"github:{self.repo}"

    def __call__(self) -> list[Signal]:
        now = self._clock()
        self.errors = []
        if self.fmt == "atom":
            url = f"https://github.com/{self.repo}/releases.atom"
            response = self._client.get(
                url, accept="application/atom+xml")
            items = parse_feed(response.text(), url)
            releases = [{
                "tag": item["title"], "title": item["title"],
                "published_at": item["published_at"],
                "url": item["link"], "summary": item["summary"],
                "prerelease": False,
            } for item in items]
            rate: dict[str, Any] = {}
        else:
            url = (f"https://api.github.com/repos/{self.repo}"
                   f"/releases?per_page={self.max_items}")
            response = self._client.get(url, headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28"})
            payload = response.json(url)
            if not isinstance(payload, list):
                raise FetchError("parse", url,
                                 "GitHub releases payload not a list")
            rate = {
                "rate_limit_remaining":
                    response.header("x-ratelimit-remaining"),
                "rate_limit_reset":
                    response.header("x-ratelimit-reset"),
            }
            releases = []
            for entry in payload:
                if not isinstance(entry, Mapping) \
                        or entry.get("draft"):
                    continue
                releases.append({
                    "tag": str(entry.get("tag_name") or ""),
                    "title": str(entry.get("name")
                                 or entry.get("tag_name") or ""),
                    "published_at": parse_datetime(
                        entry.get("published_at")),
                    "url": str(entry.get("html_url") or ""),
                    "summary": _strip_markup(
                        str(entry.get("body") or "")),
                    "prerelease": bool(entry.get("prerelease")),
                })
        signals: list[Signal] = []
        skipped_old = 0
        for release in releases:
            if self._too_old(release["published_at"], now):
                skipped_old += 1
                continue
            tag = release["tag"] or release["title"]
            signals.append(_live_signal(
                fetcher=self.name, fetch_url=url, now=now,
                name=f"release: {self.repo} {tag}",
                kind=SignalKind(str(self.watch.kind).lower()),
                external_id=f"github:{self.repo}:{tag}",
                version=tag.lstrip("v"),
                url=release["url"],
                summary=release["summary"]
                        or f"{self.repo} released {tag}",
                capabilities=self.watch.capabilities or
                (f"upgrade {self.repo.split('/')[-1]}",),
                departments=self.watch.departments,
                maturity=(Maturity.BETA if release["prerelease"]
                          else Maturity.STABLE),
                trust=self.watch.trust, cost=0.3,
                published_at=release["published_at"]))
            if len(signals) >= self.max_items:
                break
        self.last_scan = {"repo": self.repo, "format": self.fmt,
                          "releases_seen": len(releases),
                          "emitted": len(signals),
                          "skipped_old": skipped_old, **rate}
        return signals


# ---------------------------------------------------------------- feed

def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(text: str, url: str = "") -> list[dict[str, Any]]:
    """Parse RSS 2.0 / Atom / generic HTML-heading changelog /
    Markdown changelog into ``{title, link, guid, summary,
    published_at}`` items, newest first.  Generic by shape, never
    site-specific selectors.  Unparseable input is a ``parse``
    FetchError, not an empty feed."""
    body = str(text or "").strip()
    if not body:
        raise FetchError("parse", url, "empty feed body")
    if body.startswith("<") and ("<rss" in body[:2000].lower()
                                 or "<feed" in body[:2000].lower()
                                 or body.startswith("<?xml")):
        items = _parse_xml_feed(body, url)
    elif re.search(r"<h[2-4][\s>]", body, re.IGNORECASE):
        items = _parse_html_changelog(body, url)
    elif re.search(r"^#{2,4}\s", body, re.MULTILINE):
        items = _parse_markdown_changelog(body, url)
    else:
        raise FetchError(
            "parse", url,
            "body is not RSS/Atom, an HTML-heading changelog or a "
            "Markdown changelog; refusing to guess at its shape")
    items.sort(key=lambda item: item["published_at"], reverse=True)
    return items


def _parse_xml_feed(body: str, url: str) -> list[dict[str, Any]]:
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as exc:
        raise FetchError("parse", url, f"invalid feed XML: {exc}"
                         ) from exc
    items = []
    for node in root.iter():
        if _localname(node.tag) not in ("item", "entry"):
            continue
        fields: dict[str, str] = {}
        link = ""
        for child in node:
            name = _localname(child.tag)
            if name == "link":
                link = (child.get("href") or child.text or "").strip()
            elif name in ("title", "guid", "id", "description",
                          "summary", "content", "encoded", "pubdate",
                          "published", "updated", "date"):
                fields.setdefault(name, (child.text or "").strip())
        title = _strip_markup(fields.get("title", ""), 300)
        if not title:
            continue
        items.append({
            "title": title,
            "link": link,
            "guid": fields.get("guid") or fields.get("id") or link,
            "summary": _strip_markup(fields.get("description")
                                     or fields.get("summary")
                                     or fields.get("content")
                                     or fields.get("encoded") or ""),
            # Full body (WordPress content:encoded) for structured
            # parsers; summary above stays the short excerpt.
            "content": _strip_markup(
                fields.get("encoded") or fields.get("content")
                or fields.get("description")
                or fields.get("summary") or "", 8000),
            "published_at": parse_datetime(
                fields.get("pubdate") or fields.get("published")
                or fields.get("updated") or fields.get("date")),
        })
    if not items:
        raise FetchError("parse", url, "feed XML has no items/entries")
    return items


_HEADING_RE = re.compile(
    r"<h([2-4])\b([^>]*)>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)


def _dated_or_top_level(
        levelled: list[tuple[int, dict[str, Any]]],
        ) -> list[dict[str, Any]]:
    """Changelog heading filter, generic by shape.

    Dated entries are the signal; undated navigation headings
    ("Recent changes") are not -- keep dated ones when any exist.
    When nothing is dated (e.g. Discord's change log, whose entry
    titles are undated h2s with h3/h4 subheadings), keep only the
    top heading level present so subheadings ("Why Are We Making
    This Change?") do not become fake entries."""
    dated = [item for _level, item in levelled
             if item["published_at"]]
    if dated:
        return dated
    if not levelled:
        return []
    top = min(level for level, _item in levelled)
    return [item for level, item in levelled if level == top]


def _parse_html_changelog(body: str,
                          url: str) -> list[dict[str, Any]]:
    matches = list(_HEADING_RE.finditer(body))
    levelled: list[tuple[int, dict[str, Any]]] = []
    for index, match in enumerate(matches):
        title = _strip_markup(match.group(3), 300)
        if not title:
            continue
        end = (matches[index + 1].start()
               if index + 1 < len(matches) else len(body))
        section = body[match.end():end]
        anchor = re.search(r'id=["\']([^"\']+)["\']', match.group(2))
        link = url + (f"#{anchor.group(1)}" if anchor and url else "")
        levelled.append((int(match.group(1)), {
            "title": title, "link": link,
            "guid": link or title,
            "summary": _strip_markup(section),
            "published_at": parse_datetime(title),
        }))
    return _dated_or_top_level(levelled)


def _parse_markdown_changelog(body: str,
                              url: str) -> list[dict[str, Any]]:
    parts = re.split(r"^(#{2,4})\s+(.+)$", body, flags=re.MULTILINE)
    levelled: list[tuple[int, dict[str, Any]]] = []
    # parts: [prelude, hashes, title, section, hashes, title, ...]
    for index in range(1, len(parts) - 2, 3):
        title = _strip_markup(parts[index + 1], 300)
        if not title:
            continue
        levelled.append((len(parts[index]), {
            "title": title, "link": url, "guid": title,
            "summary": _strip_markup(parts[index + 2]),
            "published_at": parse_datetime(title),
        }))
    return _dated_or_top_level(levelled)


# ------------------------------------------------- WhatsApp beta items
#
# Wave 32, verified 2026-12-23 by opening the live WABetaInfo RSS
# feed (https://wabetainfo.com/feed -- current items, title/link/
# pubDate/guid) and a current article, whose body carries a
# structured "Key Points" table: Feature / Status / Compatibility
# ("WhatsApp beta for Android 2.27.1.6 is a compatible update") /
# Availability info.  WordPress puts that body in content:encoded,
# captured as item["content"] above.  The parser below reads that
# table when present and falls back to the title's own shape
# ("WhatsApp is rolling out X on Android and iOS", "WhatsApp is
# working on X", "WhatsApp introduces X") -- it never invents a
# status, platform or version the item does not state.

_BETA_PLATFORMS = ("Android", "iOS", "Web", "Desktop", "Windows",
                   "macOS")
_BETA_STATUS_PATTERNS = (
    ("under_development",
     r"under development|working on|in development"),
    ("rolling_out", r"rolling out|rolled out|rollout"),
    ("testing", r"\btesting\b|\btests?\b|beta testers can (?:now )?try"),
    ("announced", r"announc|introduc|unveil"),
)


@dataclass(frozen=True)
class WhatsAppBetaFeature:
    """Structured beta-feature facts extracted from one feed item.
    Empty fields mean the item did not state them -- not a guess."""

    feature: str = ""
    status: str = ""        # rolling_out|testing|under_development|announced|""
    platforms: tuple[str, ...] = ()
    versions: tuple[str, ...] = ()
    availability: str = ""

    @property
    def maturity(self) -> Maturity:
        return {
            "under_development": Maturity.EXPERIMENTAL,
            "testing": Maturity.BETA,
            "rolling_out": Maturity.BETA,   # to beta testers first
            "announced": Maturity.BETA,
        }.get(self.status, Maturity.BETA)

    def capabilities(self) -> tuple[str, ...]:
        caps = ["whatsapp beta"]
        if self.feature:
            caps.append(f"whatsapp {self.feature.lower()}")
        caps.extend(f"whatsapp {p.lower()}" for p in self.platforms)
        if self.status:
            caps.append(f"beta {self.status.replace('_', ' ')}")
        return tuple(dict.fromkeys(caps))

    def describe(self) -> str:
        bits = [f"feature={self.feature or '?'}",
                f"status={self.status or 'unstated'}"]
        if self.platforms:
            bits.append("platforms=" + ",".join(self.platforms))
        if self.versions:
            bits.append("versions=" + ",".join(self.versions))
        if self.availability:
            bits.append(f"availability={self.availability}")
        return "WhatsApp beta [" + "; ".join(bits) + "]"


def _beta_field(body: str, label: str) -> str:
    """One Key-Points field from stripped article text, e.g.
    'Feature: Scheduled messages shortcut Status: Rolling out'."""
    match = re.search(
        rf"\b{label}\s*:\s*(.+?)(?=\s+(?:Feature|Status|"
        r"Compatibility|Availability info|Thanks|Previous news|"
        r"Feature availability)\s*:|$)", body, re.IGNORECASE)
    return match.group(1).strip(" .") if match else ""


def _beta_status(text: str) -> str:
    low = text.lower()
    for status, pattern in _BETA_STATUS_PATTERNS:
        if re.search(pattern, low):
            return status
    return ""


def parse_whatsapp_beta_feature(
        title: str, summary: str = "",
        content: str = "") -> WhatsAppBetaFeature:
    """Extract feature/status/platforms/versions/availability from
    one WABetaInfo-shaped item (title + excerpt + full body)."""
    title = _strip_markup(title, 300)
    body = _strip_markup(content or summary or "", 8000)

    feature = _beta_field(body, "Feature")
    status_text = _beta_field(body, "Status")
    compatibility = _beta_field(body, "Compatibility")
    availability = _beta_field(body, "Availability info")

    # Status: the table wins; else the title's verb phrase.  Body
    # prose mentions every stage ("was testing, now rolling out"),
    # so it is deliberately NOT status evidence.
    status = _beta_status(status_text) or _beta_status(title)

    if not feature:
        match = re.match(
            r"whatsapp\s+(?:is\s+)?(?:rolling out|testing|working on|"
            r"introduces|announces|is introducing|is developing)\s+"
            r"(?:a\s+|an\s+|the\s+)?(.+?)(?:\s+on\s+|\s+for\s+|$)",
            title, re.IGNORECASE)
        feature = (match.group(1).strip(" .") if match else title)
        feature = re.sub(r"^(?:feature|tool)\s+to\s+", "",
                         feature, flags=re.IGNORECASE)

    # Platforms/versions only from title + compatibility line --
    # the two places the item scopes itself; body prose name-drops
    # other platforms' history.
    scope = f"{title} {compatibility}"
    platforms = tuple(p for p in _BETA_PLATFORMS
                      if re.search(rf"\b{re.escape(p)}\b", scope,
                                   re.IGNORECASE if p != "iOS"
                                   else 0))
    versions: list[str] = []
    for match in re.finditer(
            r"beta for (?:Android|iOS|Web|Desktop|Windows|macOS)\s+"
            r"(\d+(?:\.\d+){2,3})", scope, re.IGNORECASE):
        if match.group(1) not in versions:
            versions.append(match.group(1))
    if not availability:
        match = re.search(
            r"(available to (?:some|a limited number of|all) "
            r"(?:beta testers|users)[^.]*|not available to beta "
            r"testers[^.]*)", body, re.IGNORECASE)
        availability = match.group(1).strip() if match else ""
    return WhatsAppBetaFeature(
        feature=feature, status=status, platforms=platforms,
        versions=tuple(versions), availability=availability[:300])


class FeedFetcher(_BaseFetcher):
    def __init__(self, client: HttpClient, watch: FeedWatch,
                 **kw: Any) -> None:
        super().__init__(client, **kw)
        self.watch = watch
        self.name = f"feed:{watch.name}"

    def __call__(self) -> list[Signal]:
        now = self._clock()
        self.errors = []
        if not self.watch.enabled or not self.watch.url:
            self.last_scan = {"feed": self.watch.name, "skipped":
                              "disabled or no url configured"}
            return []
        response = self._client.get(
            self.watch.url,
            accept="application/rss+xml, application/atom+xml, "
                   "text/html, text/markdown")
        items = parse_feed(response.text(), self.watch.url)
        signals: list[Signal] = []
        skipped_old = 0
        for item in items:
            if self._too_old(item["published_at"], now):
                skipped_old += 1
                continue
            # Summary in the digest: month-heading changelogs
            # (OpenAI) and edited entries must re-emit when their
            # content changes, not dedupe away under a stable
            # guid/title.  An identical cycle still dedupes.
            beta = (parse_whatsapp_beta_feature(
                        item["title"], item["summary"],
                        item.get("content", ""))
                    if self.watch.parser == "whatsapp_beta" else None)
            # Status in the digest: a beta feature moving
            # testing -> rolling out re-emits even under a stable
            # guid; an identical cycle still dedupes.
            digest = hashlib.sha256(
                f"{item['guid']}|{item['title']}|"
                f"{item['summary']}|"
                f"{beta.status if beta else ''}".encode()
            ).hexdigest()[:16]
            summary = item["summary"] or item["title"]
            capabilities = self.watch.capabilities
            maturity = Maturity.STABLE
            version = ""
            extra_raw: tuple[tuple[str, str], ...] = ()
            if beta is not None:
                summary = f"{beta.describe()}. {summary}"
                capabilities = tuple(dict.fromkeys(
                    (*capabilities, *beta.capabilities())))
                maturity = beta.maturity
                version = beta.versions[0] if beta.versions else ""
                extra_raw = (
                    ("beta_feature", beta.feature),
                    ("beta_status", beta.status),
                    ("beta_platforms", ",".join(beta.platforms)),
                    ("beta_versions", ",".join(beta.versions)),
                    ("beta_availability", beta.availability))
            signals.append(_live_signal(
                fetcher=self.name, fetch_url=self.watch.url, now=now,
                extra_raw=extra_raw,
                name=f"{self.watch.name}: {item['title']}",
                kind=SignalKind(str(self.watch.kind).lower()),
                external_id=f"feed:{self.watch.name}:{digest}",
                version=version,
                url=item["link"] or self.watch.url,
                summary=summary,
                capabilities=capabilities,
                departments=self.watch.departments,
                maturity=maturity, trust=self.watch.trust,
                cost=0.3, published_at=item["published_at"]))
            if len(signals) >= self.max_items:
                break
        self.last_scan = {"feed": self.watch.name,
                          "items_seen": len(items),
                          "emitted": len(signals),
                          "skipped_old": skipped_old}
        return signals


# ------------------------------------------------------------ provider

class ProviderModelsFetcher(_BaseFetcher):
    """OpenAI-compatible ``GET {base}/models``.  Key from the named
    env var only; missing key = skipped with no request (honest in
    ``last_scan``), never a keyless probe or a logged secret."""

    def __init__(self, client: HttpClient, watch: ProviderWatch, *,
                 env: Optional[Mapping[str, str]] = None,
                 **kw: Any) -> None:
        super().__init__(client, **kw)
        self.watch = watch
        self._env = os.environ if env is None else env
        self.name = f"provider:{watch.name}"

    def __call__(self) -> list[Signal]:
        now = self._clock()
        self.errors = []
        watch = self.watch
        if not watch.enabled:
            self.last_scan = {"provider": watch.name,
                              "skipped": "disabled"}
            return []
        headers: dict[str, str] = {}
        if watch.api_key_env:
            key = (self._env.get(watch.api_key_env) or "").strip()
            if not key:
                self.last_scan = {
                    "provider": watch.name,
                    "skipped": f"no key in env {watch.api_key_env}; "
                               "no request made"}
                return []
            headers["Authorization"] = f"Bearer {key}"
        url = watch.models_url
        payload = self._client.get(
            url, headers=headers,
            accept="application/json").json(url)
        entries = payload.get("data") if isinstance(payload, Mapping) \
            else None
        if not isinstance(entries, list):
            raise FetchError("parse", url,
                             "models payload missing data list "
                             "(OpenAI-compatible shape expected)")
        models = []
        for entry in entries:
            if not isinstance(entry, Mapping) or not entry.get("id"):
                continue
            models.append({
                "id": str(entry["id"]),
                "created": parse_datetime(entry.get("created")),
                "owned_by": str(entry.get("owned_by") or ""),
            })
        models.sort(key=lambda m: m["created"], reverse=True)
        known = set(watch.known_models)
        signals: list[Signal] = []
        for model in models:
            if model["id"] in known:
                continue
            signals.append(_live_signal(
                fetcher=self.name, fetch_url=url, now=now,
                name=f"model: {watch.name} {model['id']}",
                kind=SignalKind.MODEL,
                external_id=f"model:{watch.name}:{model['id']}",
                version=model["id"], url=url,
                summary=(f"{watch.name} lists model {model['id']}"
                         + (f" (owned_by {model['owned_by']})"
                            if model["owned_by"] else "")
                         + "; evaluate against the llm department "
                           "before adopting"),
                capabilities=("model", "inference"),
                departments=watch.departments,
                maturity=Maturity.STABLE, trust=watch.trust,
                cost=0.4, published_at=model["created"]))
            if len(signals) >= self.max_items:
                break
        self.last_scan = {"provider": watch.name,
                          "models_seen": len(models),
                          "emitted": len(signals),
                          "known_skipped": sum(
                              1 for m in models
                              if m["id"] in known)}
        return signals


# ------------------------------------------------------------ registry

def _client_for(config: WatchlistConfig,
                transport: Optional[Transport],
                sleeper: Callable[[float], None],
                clock: Callable[[], float]) -> HttpClient:
    return HttpClient(
        transport, timeout_s=config.timeout_s,
        max_bytes=config.max_bytes, max_retries=config.max_retries,
        backoff_base_s=config.backoff_base_s,
        backoff_cap_s=config.backoff_cap_s,
        user_agent=config.user_agent, sleeper=sleeper, clock=clock)


def build_live_producers(
        config: Optional[WatchlistConfig] = None, *,
        transport: Optional[Transport] = None,
        repo_root: Optional[str | Path] = None,
        env: Optional[Mapping[str, str]] = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        ) -> list[LiveFetcherProducer]:
    """Concrete fetchers as :class:`LiveFetcherProducer`s.

    Disabled config -> ``[]`` and zero requests: network is opt-in,
    never auto-registered.  Each source is its own producer so one
    failing feed cannot silence the others (``run_producers``
    surfaces per-producer errors)."""
    config = config if config is not None else default_watchlist()
    if not config.enabled:
        return []
    client = _client_for(config, transport, sleeper, clock)
    common = {"clock": clock,
              "max_items": config.max_items_per_source,
              "max_age_days": config.max_age_days}
    producers: list[LiveFetcherProducer] = []
    packages = config.pypi_packages
    if packages is None:
        root = Path(repo_root) if repo_root else \
            Path(__file__).resolve().parents[2]
        packages = declared_packages(root)
    if packages:
        fetcher = PyPIFetcher(client, packages, **common)
        producers.append(LiveFetcherProducer("pypi", fetcher,
                                             trust=0.95))
    for watch in config.github_repos:
        if not watch.enabled:
            continue
        fetcher = GitHubReleasesFetcher(
            client, watch, fmt=config.github_format, **common)
        producers.append(LiveFetcherProducer(
            f"github:{watch.repo}", fetcher, trust=watch.trust))
    for watch in config.feeds:
        if not watch.enabled or not watch.url:
            continue
        fetcher = FeedFetcher(client, watch, **common)
        producers.append(LiveFetcherProducer(
            f"feed:{watch.name}", fetcher, trust=watch.trust))
    for watch in config.providers:
        if not watch.enabled:
            continue
        fetcher = ProviderModelsFetcher(client, watch, env=env,
                                        **common)
        producers.append(LiveFetcherProducer(
            f"provider:{watch.name}", fetcher, trust=watch.trust))
    return producers


def run_live_fetchers(radar: Any,
                      config: Optional[WatchlistConfig] = None, *,
                      transport: Optional[Transport] = None,
                      repo_root: Optional[str | Path] = None,
                      env: Optional[Mapping[str, str]] = None,
                      sleeper: Callable[[float], None] = time.sleep,
                      clock: Callable[[], float] = time.time,
                      budget: Optional[int] = 200,
                      owner_override: bool = False,
                      ) -> dict[str, Any]:
    """One opt-in live cycle: fetch -> ledger dedupe -> evaluate ->
    adoption-lag inputs.  Disabled = a labelled no-op report with
    zero requests, never a silent success."""
    config = config if config is not None else config_from_env(env)
    if not config.enabled:
        return {"enabled": False, "network": False, "producers": 0,
                "new": 0, "duplicates": 0, "emitted": 0, "errors": [],
                "note": f"live fetchers disabled; set enabled=true "
                        f"or {ENABLE_ENV}=1 to opt in"}
    producers = build_live_producers(
        config, transport=transport, repo_root=repo_root, env=env,
        sleeper=sleeper, clock=clock)
    ctx = ProducerContext(
        repo_root=Path(repo_root) if repo_root
        else Path(__file__).resolve().parents[2],
        clock=clock, radar=radar, budget=budget,
        owner_override=owner_override)
    report = run_producers(radar, producers, ctx=ctx)
    report.update({"enabled": True, "network": True,
                   "producers": len(producers),
                   "ladder_inputs": ladder_inputs(radar, now=clock())})
    return report
