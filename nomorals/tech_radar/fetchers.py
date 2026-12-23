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
    "ProviderWatch", "WatchlistConfig", "default_watchlist",
    "declared_packages", "load_watchlist", "config_from_env",
    "PyPIFetcher", "GitHubReleasesFetcher", "FeedFetcher",
    "ProviderModelsFetcher", "parse_feed", "build_live_producers",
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
    for fmt in ("%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(
                tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    match = re.search(
        r"(\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2}, \d{4}|"
        r"\d{1,2} [A-Z][a-z]+ \d{4})", text)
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

    def __post_init__(self) -> None:
        if self.url:
            _validate_url(self.url, f"feed {self.name!r}")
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
    github_repos: tuple[str, ...] = ()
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
        for repo in self.github_repos:
            if not _REPO_RE.match(repo):
                raise ValueError(
                    f"github repo must be 'owner/repo', got {repo!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "pypi_packages": (
                None if self.pypi_packages is None else
                [{"name": p.name, "declared_spec": p.declared_spec,
                  "installed_version": p.installed_version,
                  "groups": list(p.groups)}
                 for p in self.pypi_packages]),
            "github_repos": list(self.github_repos),
            "github_format": self.github_format,
            "feeds": [{"name": f.name, "url": f.url, "kind": f.kind,
                       "departments": list(f.departments),
                       "capabilities": list(f.capabilities),
                       "trust": f.trust, "enabled": f.enabled,
                       "note": f.note} for f in self.feeds],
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
            github_repos=tuple(str(r) for r in
                               data.get("github_repos", ())),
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
                    note=str(f.get("note", "")))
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
    """Sensible defaults, network OFF.  PyPI watches the declared
    deps; the Telegram Bot API changelog is a feed entry; the
    WhatsApp platform-changes entry ships disabled with no URL --
    its official feed/changelog URL was not verified in this wave,
    so the owner sets it instead of Devon guessing one.  GitHub
    repos are owner-added (no guessed owners).  Providers are the
    OpenAI-compatible shapes keyed by env var name; a provider with
    no key in env is skipped without a request."""
    return WatchlistConfig(
        enabled=False,
        pypi_packages=None,
        github_repos=(),
        feeds=(
            FeedWatch(
                name="telegram-bot-api-changelog",
                url="https://core.telegram.org/bots/api-changelog",
                kind="platform", departments=("community",),
                capabilities=("telegram bot api", "mtproto"),
                trust=0.95,
                note="official Bot API changelog (HTML headings)"),
            FeedWatch(
                name="whatsapp-platform-changes",
                url="", kind="platform", departments=("community",),
                capabilities=("whatsapp platform",),
                trust=0.9, enabled=False,
                note="owner: set the official WhatsApp platform "
                     "changelog/feed URL, then enabled=true"),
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
                 **kw: Any) -> Signal:
    raw = (("producer", f"live:{fetcher}"),
           ("provenance", PROVENANCE_LIVE),
           ("fetcher", fetcher),
           ("url", _sanitize_url(fetch_url)))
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

    def __init__(self, client: HttpClient, repo: str, *,
                 fmt: str = "json", **kw: Any) -> None:
        super().__init__(client, **kw)
        if not _REPO_RE.match(repo):
            raise ValueError(f"github repo must be 'owner/repo': {repo!r}")
        self.repo = repo
        self.fmt = fmt
        self.name = f"github:{repo}"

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
                kind=SignalKind.TOOL,
                external_id=f"github:{self.repo}:{tag}",
                version=tag.lstrip("v"),
                url=release["url"],
                summary=release["summary"]
                        or f"{self.repo} released {tag}",
                capabilities=(f"upgrade {self.repo.split('/')[-1]}",),
                departments=("core",),
                maturity=(Maturity.BETA if release["prerelease"]
                          else Maturity.STABLE),
                trust=0.9, cost=0.3,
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
                          "summary", "content", "pubdate", "published",
                          "updated", "date"):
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
                                     or fields.get("content") or ""),
            "published_at": parse_datetime(
                fields.get("pubdate") or fields.get("published")
                or fields.get("updated") or fields.get("date")),
        })
    if not items:
        raise FetchError("parse", url, "feed XML has no items/entries")
    return items


_HEADING_RE = re.compile(
    r"<h([2-4])\b([^>]*)>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)


def _parse_html_changelog(body: str,
                          url: str) -> list[dict[str, Any]]:
    matches = list(_HEADING_RE.finditer(body))
    items = []
    for index, match in enumerate(matches):
        title = _strip_markup(match.group(3), 300)
        if not title:
            continue
        end = (matches[index + 1].start()
               if index + 1 < len(matches) else len(body))
        section = body[match.end():end]
        anchor = re.search(r'id=["\']([^"\']+)["\']', match.group(2))
        link = url + (f"#{anchor.group(1)}" if anchor and url else "")
        items.append({
            "title": title, "link": link,
            "guid": link or title,
            "summary": _strip_markup(section),
            "published_at": parse_datetime(title),
        })
    # A changelog page's dated entries are the signal; undated
    # navigation headings ("Recent changes") are not.  Keep dated
    # ones when any exist.
    dated = [item for item in items if item["published_at"]]
    return dated or items


def _parse_markdown_changelog(body: str,
                              url: str) -> list[dict[str, Any]]:
    parts = re.split(r"^(#{2,4})\s+(.+)$", body, flags=re.MULTILINE)
    items = []
    # parts: [prelude, hashes, title, section, hashes, title, ...]
    for index in range(1, len(parts) - 2, 3):
        title = _strip_markup(parts[index + 1], 300)
        if not title:
            continue
        items.append({
            "title": title, "link": url, "guid": title,
            "summary": _strip_markup(parts[index + 2]),
            "published_at": parse_datetime(title),
        })
    dated = [item for item in items if item["published_at"]]
    return dated or items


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
            digest = hashlib.sha256(
                f"{item['guid']}|{item['title']}".encode()
            ).hexdigest()[:16]
            signals.append(_live_signal(
                fetcher=self.name, fetch_url=self.watch.url, now=now,
                name=f"{self.watch.name}: {item['title']}",
                kind=SignalKind(str(self.watch.kind).lower()),
                external_id=f"feed:{self.watch.name}:{digest}",
                url=item["link"] or self.watch.url,
                summary=item["summary"] or item["title"],
                capabilities=self.watch.capabilities,
                departments=self.watch.departments,
                maturity=Maturity.STABLE, trust=self.watch.trust,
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
    for repo in config.github_repos:
        fetcher = GitHubReleasesFetcher(
            client, repo, fmt=config.github_format, **common)
        producers.append(LiveFetcherProducer(
            f"github:{repo}", fetcher, trust=0.9))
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
