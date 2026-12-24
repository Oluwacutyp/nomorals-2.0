"""Connector framework base: the contract every service adapter implements.

A Connector is the bridge between Devon and one external service. It owns:

* the auth flow for that service (PAT, API key, OAuth, ...),
* the credential's lifecycle in the encrypted vault (never in chat, never in
  logs, never on the command line),
* a live ``status()`` / ``test_connection()`` pair,
* optional *provisioning*: creating things the service's API legitimately
  allows (repos, webhooks, deploy keys, releases, buckets, ...) on the
  owner's request or standing permission. Provisioned secrets are handed to
  the owner and saved in the vault.

What a Connector is NOT: a way to bypass human signup or verification on a
third-party service (automated account creation, CAPTCHA/phone-verification
bypass). That violates those services' terms and gets the *owner's* accounts
banned — it actively harms the owner. For services that need a human signup,
the connector prepares everything possible and reduces the human step to
the minimum.
"""

from __future__ import annotations

import contextlib
import functools
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Callable

from ..accounts.vault import Credential, CredentialVault
from ..core.errors import NoMoralsError, NotFound
from ..core.events import Event, global_bus
from ..core.http import HttpClient
from ..core.logging_setup import get_logger

__all__ = [
    "AuthMethod",
    "Connector",
    "ConnectorAccountCapError",
    "ConnectorAuthError",
    "ConnectorError",
    "ConnectorNetworkError",
    "ConnectorNotFoundError",
    "ConnectorRateLimitError",
    "ConnectorStatus",
    "ConnectorValidationError",
    "ConnectResult",
    "paginate",
    "request_with_retry",
]

_log = get_logger(__name__)


def record_outcome(action: str, success: bool, *, detail: str = "",
                   latency_ms: float | None = None,
                   status: str | None = None) -> None:
    """Record one connectors outcome into department learning.

    Success AND failure both teach under their true label via the
    shared contract (``core.department_learning``); lazy import,
    fail-open, never blocks or breaks a connector call.  Detail
    carries op/attempts/status only — never credentials or bodies.
    """
    try:
        from ..core.department_learning import record_outcome as _shared

        _shared("connectors", action, success, detail=detail,
                latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 — learning never breaks work
        pass

#: HTTP statuses worth one more try (plus 429 handled separately).
_RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish a telemetry event. Best-effort: a broken bus or subscriber
    must never break a connector flow (fail-open telemetry, fail-closed
    function)."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)


def _emitting_lifecycle(
    fn: Callable[..., Any], topic: str
) -> Callable[..., Any]:
    """Wrap a subclass ``connect``/``disconnect`` so it emits a bus event.

    Emission is fail-open: it runs after the wrapped method returns
    successfully and can never raise into the caller. A failed
    ``connect()`` (raised exception, or ``ConnectResult.ok`` False)
    emits ``connector.connect_failed`` instead of ``connector.connected``.
    """

    @functools.wraps(fn)
    def wrapper(self: "Connector", *args: Any, **kwargs: Any) -> Any:
        if topic == "connector.connected":
            try:
                result = fn(self, *args, **kwargs)
            except Exception:
                _emit("connector.connect_failed", {
                    "connector_id": self.id, "name": self.name})
                raise
            ok = bool(getattr(result, "ok", False))
            _emit(topic if ok else "connector.connect_failed", {
                "connector_id": self.id,
                "name": self.name,
                "ok": ok,
                "account": getattr(result, "account", "") or "",
            })
            return result
        fn(self, *args, **kwargs)
        _emit(topic, {"connector_id": self.id, "name": self.name})

    return wrapper


class ConnectorError(NoMoralsError):
    """Anything wrong in the connector layer: auth, API, provisioning."""


class ConnectorAuthError(ConnectorError):
    """The credential is missing, invalid, expired, or revoked.

    Callers treat this as "re-authenticate", never "retry the request":
    it drives the reauth flow the way Home Assistant's
    ``ConfigEntryAuthFailed`` does. Never carries secret material.
    """


class ConnectorRateLimitError(ConnectorError):
    """The service throttled us. Back off for :attr:`retry_after` seconds.

    Mirrors ccxt's ``RateLimitExceeded`` / HA's
    ``UpdateFailed(retry_after=...)``: the error itself carries the wait,
    so callers don't have to parse headers.
    """

    def __init__(self, message: str, *, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.retry_after = max(0.0, float(retry_after))


class ConnectorNetworkError(ConnectorError):
    """Transport-level failure: DNS, TLS, connect timeout, reset.

    Safe to retry with backoff; distinct from auth (don't re-auth) and
    rate limits (don't wait on Retry-After).
    """


class ConnectorNotFoundError(ConnectorError, NotFound):
    """The remote object (repo, chat, order, file) does not exist.

    Subclasses both so ``except NotFound`` and ``except ConnectorError``
    handlers keep working.
    """


class ConnectorValidationError(ConnectorError):
    """The request was rejected: bad arguments, bad state, 4xx semantics.

    Retrying the identical request will fail identically — fix the call.
    """


class ConnectorAccountCapError(ConnectorError):
    """The owner's own connected-account cap for a connector is reached.

    Wave 59 strip: there is no built-in one-account-per-service limit —
    multiple connected accounts per connector are the default. The only
    cap is owner-configured (``NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE``;
    unset/0 = unlimited, ``1`` restores one-per-service as the owner's
    own choice), and a refusal under it is labelled as such. Carries
    ``connector_id`` / ``cap`` / ``existing`` (usernames, never secrets).
    """

    def __init__(self, connector_id: str, cap: int,
                 existing: list[str]) -> None:
        self.connector_id = connector_id
        self.cap = cap
        self.existing = list(existing)
        super().__init__(
            f"owner-configured cap reached for {connector_id}: "
            f"{len(existing)} connected account(s) "
            f"({', '.join(existing) or 'none'}) at "
            f"NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE={cap} — disconnect "
            "an account or raise/clear the cap to connect another"
        )


def request_with_retry(
    do_request: Callable[[], Any],
    *,
    op: str = "request",
    max_attempts: int = 4,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retry_after: Callable[[Any], float] | None = None,
) -> Any:
    """Run ``do_request`` with exponential backoff + jitter.

    Retries :class:`ConnectorRateLimitError` (honoring its ``retry_after``),
    :class:`ConnectorNetworkError`, and provider ``RequestError``-shaped
    failures carrying a retryable ``status`` attribute (429/5xx). Anything
    else — auth errors, validation errors, 4xx — fails fast and loud, the
    way ccxt refuses silent fallbacks.

    ``retry_after`` optionally extracts a server-advised wait from the raw
    response/exception when the raised error doesn't carry one.
    """
    import random
    import time as _time

    started = _time.monotonic()
    attempt = 0
    while True:
        attempt += 1
        try:
            result = do_request()
            record_outcome(
                "request_with_retry", True,
                detail=f"op={op} attempts={attempt}",
                latency_ms=(_time.monotonic() - started) * 1000.0)
            return result
        except ConnectorAuthError as exc:
            record_outcome(
                "request_with_retry", False, status="denied",
                detail=f"op={op} attempts={attempt} auth: {exc}",
                latency_ms=(_time.monotonic() - started) * 1000.0)
            raise
        except ConnectorValidationError as exc:
            record_outcome(
                "request_with_retry", False, status="failure",
                detail=f"op={op} attempts={attempt} validation: {exc}",
                latency_ms=(_time.monotonic() - started) * 1000.0)
            raise
        except ConnectorNotFoundError as exc:
            record_outcome(
                "request_with_retry", False, status="failure",
                detail=f"op={op} attempts={attempt} not-found: {exc}",
                latency_ms=(_time.monotonic() - started) * 1000.0)
            raise
        except (ConnectorRateLimitError, ConnectorNetworkError) as exc:
            wait = getattr(exc, "retry_after", 0.0) or 0.0
            if retry_after is not None:
                try:
                    advised = float(retry_after(exc) or 0.0)
                    wait = max(wait, advised)
                except Exception:  # noqa: BLE001 - advisory only
                    pass
            if attempt >= max_attempts:
                record_outcome(
                    "request_with_retry", False,
                    status="denied" if isinstance(
                        exc, ConnectorRateLimitError) else "errored",
                    detail=f"op={op} attempts={attempt} "
                           f"{type(exc).__name__}: {exc}",
                    latency_ms=(_time.monotonic() - started) * 1000.0)
                raise ConnectorError(
                    f"{op} failed after {attempt} attempts (rate "
                    f"limited/unreachable): {exc}"
                ) from exc
            sleep_for = min(max(wait, base_delay * (2 ** (attempt - 1))), max_delay)
            sleep_for *= 0.8 + random.random() * 0.4  # ±20% jitter
            _log.debug("%s: attempt %d failed (%s); retry in %.1fs",
                       op, attempt, exc, sleep_for)
            _time.sleep(sleep_for)
        except Exception as exc:  # noqa: BLE001 - provider errors are opaque
            status = getattr(exc, "status", getattr(exc, "status_code", 0))
            try:
                status = int(status or 0)
            except (TypeError, ValueError):
                status = 0
            if status in _RETRYABLE_STATUSES and attempt < max_attempts:
                sleep_for = min(base_delay * (2 ** (attempt - 1)), max_delay)
                sleep_for *= 0.8 + random.random() * 0.4
                _log.debug("%s: HTTP %s, retry %d in %.1fs",
                           op, status, attempt, sleep_for)
                _time.sleep(sleep_for)
                continue
            record_outcome(
                "request_with_retry", False,
                status="denied" if status in (401, 403, 429)
                else "errored",
                detail=f"op={op} attempts={attempt} http={status} "
                       f"{type(exc).__name__}: {exc}",
                latency_ms=(_time.monotonic() - started) * 1000.0)
            raise


def _parse_link_next(headers: Any) -> str:
    """Extract the ``rel="next"`` URL from a Link header, or ""."""
    get = getattr(headers, "get", None)
    link = get("link", "") if callable(get) else ""
    if not link and isinstance(headers, dict):
        link = headers.get("Link", "") or headers.get("link", "")
    for part in str(link).split(","):
        segments = [s.strip() for s in part.split(";")]
        if len(segments) >= 2 and 'rel="next"' in segments[1]:
            url = segments[0].strip()
            if url.startswith("<") and url.endswith(">"):
                return url[1:-1]
    return ""


def paginate(
    fetch_page: Callable[..., Any],
    *,
    style: str = "link",
    page_param: str = "page",
    per_page: int = 100,
    max_pages: int | None = None,
    items_key: Callable[[Any], list[Any]] | str = "",
) -> Any:
    """Yield items across a paginated REST list endpoint.

    Two styles (Octokit/PyGithub teach both):

    * ``style="link"`` — ``fetch_page(url=...)`` returns ``(items, headers)``
      and pagination follows the ``Link: <...>; rel="next"`` header.
    * ``style="page"`` — ``fetch_page(page=n, per_page=m)`` returns a list
      (or a dict; then ``items_key`` names the list field); stops on a
      short/empty page.

    ``items_key`` may also be a callable mapping the raw page to a list.

    ``max_pages`` bounds a misbehaving API: ``None`` resolves to
    ``NM_CONNECTOR_MAX_PAGES`` (see :mod:`nomorals.connectors.limits`),
    and 0 means unlimited — the default. Both styles still stop on
    their natural end (no next link / short page), so unlimited only
    ever means "fetch everything the service has".
    """
    from .limits import max_pages as _default_max_pages

    limit = _default_max_pages() if max_pages is None else max_pages
    if style == "link":
        pages = 0
        next_url: str | None = None
        first = True
        while limit == 0 or pages < limit:
            if first:
                raw = fetch_page()
                first = False
            else:
                if not next_url:
                    return
                raw = fetch_page(url=next_url)
            pages += 1
            if isinstance(raw, tuple):
                items, headers = raw[0], (raw[1] if len(raw) > 1 else {})
            else:
                items, headers = raw, {}
            if callable(items_key):
                items = items_key(items)
            elif isinstance(items_key, str) and items_key and isinstance(items, dict):
                items = items.get(items_key, [])
            yield from items if isinstance(items, list) else []
            next_url = _parse_link_next(headers)
            if not next_url:
                return
        return
    # style == "page"
    page = 1
    pages = 0
    while limit == 0 or pages < limit:
        raw = fetch_page(page=page, per_page=per_page)
        pages += 1
        if callable(items_key):
            items = items_key(raw)
        elif isinstance(items_key, str) and items_key and isinstance(raw, dict):
            items = raw.get(items_key, [])
        else:
            items = raw
        batch = items if isinstance(items, list) else []
        if not batch:
            return
        yield from batch
        if len(batch) < per_page:
            return
        page += 1


class AuthMethod(StrEnum):
    """How a connector authenticates to its service."""

    PAT = "pat"  # personal access token (GitHub, ...)
    API_KEY = "api_key"  # static key / key+secret pair
    OAUTH2 = "oauth2"  # OAuth 2.0 (authorization-code or device flow)
    BASIC = "basic"  # username + password (rare; prefer PAT)
    NONE = "none"  # no auth (local/keyless services)


@dataclass
class ConnectorStatus:
    """Live connection state, safe to show the owner (no secrets)."""

    connected: bool
    account: str | None = None
    scopes: list[str] = field(default_factory=list)
    last_checked: float = 0.0
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "account": self.account,
            "scopes": list(self.scopes),
            "last_checked": self.last_checked,
            "detail": self.detail,
        }


@dataclass
class ConnectResult:
    """Outcome of a connect() flow (no secrets inside)."""

    ok: bool
    account: str = ""
    scopes: list[str] = field(default_factory=list)
    message: str = ""
    credential_id: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "account": self.account,
            "scopes": list(self.scopes),
            "message": self.message,
            "credential_id": self.credential_id,
        }


class Connector(ABC):
    """Base class for every service connector.

    Subclasses declare :attr:`id`, :attr:`name`, :attr:`description` and
    :attr:`auth_methods`, then implement the four lifecycle methods.
    Credentials live in the vault under the service
    ``"connector:<id>"`` — never in memory longer than needed, never logged.

    Multiple connected accounts per connector are the default (wave 59):
    each account is its own vault row keyed by username; connectors whose
    API yields no identity store under a placeholder username and
    additional distinct credentials get ``<placeholder>#2``, ``#3``, …
    slots instead of overwriting. The default account for an unqualified
    call is the most recently connected/updated one; ``account=`` /
    :meth:`select_account` pins a specific one. The only count limit is
    the owner's own cap (``NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE``,
    unlimited by default — see :class:`ConnectorAccountCapError`).
    """

    id: str = ""
    name: str = ""
    description: str = ""
    auth_methods: tuple[AuthMethod, ...] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        # Wrap every concrete connect/disconnect with fail-open bus
        # telemetry. The wrap happens at class-creation time so all
        # subclasses emit without touching their implementations; only
        # methods defined on the subclass itself are wrapped (never the
        # base's abstract stubs, never an inherited wrapper twice).
        super().__init_subclass__(**kwargs)
        for method_name, topic in (
            ("connect", "connector.connected"),
            ("disconnect", "connector.disconnected"),
        ):
            fn = cls.__dict__.get(method_name)
            if fn is not None and not getattr(fn, "_bus_wrapped", False):
                wrapped = _emitting_lifecycle(fn, topic)
                wrapped._bus_wrapped = True  # type: ignore[attr-defined]
                setattr(cls, method_name, wrapped)

    #: kinds this connector can provision via the service API, e.g.
    #: ("repo", "webhook", "deploy_key"). Empty means no provisioning.
    PROVISIONABLE: tuple[str, ...] = ()

    #: Actions that work without any credential (public data, keyless
    #: services). The tool spine (``service_call``) and the CLI skip
    #: the connect gate for these; every other action still requires
    #: a connected credential. Empty by default — a connector opts
    #: in explicitly, naming only the actions it has verified need
    #: no auth.
    PUBLIC_ACTIONS: tuple[str, ...] = ()

    #: n8n/HA-style grouping for fleet views: "payments", "trading",
    #: "social", "messaging", "cloud", "media", "travel", "data",
    #: "network", "productivity", ... Empty = uncategorized.
    CATEGORY: str = ""

    #: Vault username prefixes for rows that are not connected accounts
    #: (Plaid bank items, virtual-card secrets): excluded from the
    #: account count/cap and from default-account selection while any
    #: real account row exists.
    _INTERNAL_USERNAME_PREFIXES: tuple[str, ...] = ("item:", "card:")

    def __init__(
        self,
        vault: CredentialVault,
        http: HttpClient | None = None,
        account: str | None = None,
    ) -> None:
        if not self.id:
            raise ConnectorError(
                f"{type(self).__name__} must declare a connector id"
            )
        self.vault = vault
        self.http = http or HttpClient()
        #: Pinned connected account (vault username); "" = default
        #: (most recently connected/updated account).
        self._account = (account or "").strip()

    # ── lifecycle ────────────────────────────────────────────────────

    @abstractmethod
    def connect(self, **kwargs: Any) -> ConnectResult:
        """Guide the owner through the auth flow and store the credential.

        Interactive when needed (prompts), non-interactive when the secret
        arrives via argument or environment. Fails fast with a clear message
        instead of hanging or silently succeeding.
        """

    @abstractmethod
    def disconnect(self) -> None:
        """Remove the stored credential. Idempotent."""

    @abstractmethod
    def status(self) -> ConnectorStatus:
        """Live status: stored credential + a real API check."""

    @abstractmethod
    def test_connection(self) -> bool:
        """True when the stored credential authenticates right now."""

    def connect_url(self) -> str | None:
        """OAuth authorize URL when the flow starts in a browser, else None."""
        return None

    def capabilities(self) -> dict[str, Any]:
        """What this connector can do, in one standard shape.

        Several connectors historically defined their own ad-hoc
        ``capabilities()`` dicts; this is the unified contract they
        converge on::

            {
                "id": ..., "name": ..., "category": ...,
                "auth_methods": [...],
                "provisionable": [...],
                "features": ["send_message", "get_updates", ...],
                "webhooks": {"inbound": bool, "outbound": bool},
            }

        ``features`` defaults to the connector's public action methods
        (lifecycle methods excluded); subclasses override to curate.
        """
        lifecycle = {
            "connect", "disconnect", "status", "test_connection",
            "connect_url", "can_provision", "provision",
            "request_human", "resume_checkpoint", "capabilities",
        }
        features = sorted(
            name for name in dir(self)
            if not name.startswith("_")
            and name not in lifecycle
            and callable(getattr(self, name, None))
        )
        return {
            "id": self.id,
            "name": self.name,
            "category": self.CATEGORY,
            "auth_methods": [m.value for m in self.auth_methods],
            "provisionable": list(self.PROVISIONABLE),
            "features": features,
            "webhooks": {"inbound": False, "outbound": False},
        }

    # ── provisioning ───────────────────────────────────────────────

    def can_provision(self, kind: str) -> bool:
        """Whether this connector can provision ``kind`` via the service API."""
        return kind in self.PROVISIONABLE

    def provision(self, kind: str, **kwargs: Any) -> dict[str, Any]:
        """Provision ``kind`` on the owner's request or standing permission.

        Anything the service API legitimately allows (repos, webhooks,
        deploy keys, releases, buckets, ...). Returned secrets are handed to
        the owner by the caller and saved in the vault here.
        """
        raise ConnectorError(
            f"{self.name} cannot provision {kind!r} "
            f"(provisionable: {', '.join(self.PROVISIONABLE) or 'nothing'})"
        )

    # ── human-in-the-loop ────────────────────────────────────────

    def request_human(
        self,
        kind: Any,
        title: str,
        instructions: str,
        *,
        db: Any,
        context: Any = None,
        resume_state: dict[str, Any] | None = None,
        ttl_seconds: float = 86400.0,
    ) -> Any:
        """Pause for a human-only step (CAPTCHA, email verify, 2FA, ...).

        Persists a checkpoint, pings the owner through the owner-only
        delivery channel, then either waits (interactive TTY) or raises
        :class:`HumanCheckpointPending` so the flow pauses cleanly.
        """
        from .checkpoints import request_human_action

        return request_human_action(
            self.id,
            kind,
            title,
            instructions,
            db=db,
            context=context,
            resume_state=resume_state,
            ttl_seconds=ttl_seconds,
        )

    def resume_checkpoint(
        self,
        checkpoint: Any,
        *,
        db: Any,
        context: Any = None,
    ) -> dict[str, Any]:
        """Continue a flow after its human checkpoint resolved."""
        raise ConnectorError(
            f"{self.name} does not support resuming checkpoints"
        )

    # ── credential helpers ─────────────────────────────────────────

    @property
    def _service(self) -> str:
        return f"connector:{self.id}"

    def _account_rows(self) -> list[Credential]:
        """Connected-account rows (secret-free listing), oldest first.

        Internal rows (``item:``/``card:``) are not accounts and are
        excluded while any real account row exists; a connector holding
        only internal rows still reports them so nothing is hidden.
        """
        rows = self.vault.list_all(service=self._service)
        accounts = [
            r for r in rows
            if not r.username.startswith(self._INTERNAL_USERNAME_PREFIXES)
        ]
        chosen = accounts or rows
        return sorted(chosen, key=lambda r: (r.updated_at or 0.0,
                                              r.username))

    def connected_accounts(self) -> list[dict[str, Any]]:
        """Every connected account, secret-free, oldest first.

        ``default`` marks the account an unqualified call uses (the
        pinned account when one is selected, else the most recently
        connected/updated)."""
        rows = self._account_rows()
        default = self._account or (rows[-1].username if rows else "")
        return [
            {
                "username": r.username,
                "credential_type": r.credential_type,
                "scopes": list((r.metadata or {}).get("scopes", [])),
                "updated_at": r.updated_at,
                "default": r.username == default,
            }
            for r in rows
        ]

    def select_account(self, username: str | None) -> "Connector":
        """Pin this instance to one connected account (``None``/"" =
        default). Returns self for chaining. Pinning a name that is not
        connected is not refused here — the next load reports it as not
        connected, exactly like an unconnected connector."""
        self._account = (username or "").strip()
        return self

    @property
    def selected_account(self) -> str:
        """The pinned account username, or "" for the default."""
        return self._account

    def _check_connect_allowed(self) -> None:
        """Refuse only under the owner's own connected-account cap.

        Unlimited by default: a second/third/… account connects beside
        the existing ones. When the owner set
        ``NM_CONNECTORS_MAX_ACCOUNTS_PER_SERVICE`` and it is reached,
        the refusal is labelled owner-configured (cap=1 restores the
        old one-per-service behaviour as the owner's choice). Called at
        the top of connect/provision flows so a capped owner is told
        before any prompt or validation round-trip; the store path
        re-checks for flows that reach it without this guard."""
        from .limits import max_connected_accounts

        cap = max_connected_accounts()
        if cap is None:
            return
        existing = [r.username for r in self._account_rows()]
        if len(existing) >= cap:
            raise ConnectorAccountCapError(self.id, cap, existing)

    def _store_credential(
        self,
        username: str,
        secret: str,
        *,
        credential_type: str,
        scopes: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        placeholder_username: bool = False,
    ) -> Credential:
        """Vault a connected account's credential.

        Identity usernames (the account's own login/id/shop/…) upsert
        in place: reconnecting or rotating the same account is
        exactly-once. ``placeholder_username=True`` marks a fixed label
        for connectors whose API yields no identity: an identical
        credential re-stores in place (idempotent reconnect), while a
        distinct credential allocates the next ``<username>#N`` slot —
        additional accounts accumulate, never silently overwrite.
        Creating a new account row under the owner's cap refuses with
        :class:`ConnectorAccountCapError`; updating an existing row
        never does."""
        meta = dict(metadata or {})
        if scopes:
            meta["scopes"] = list(scopes)
        rows = self._account_rows()
        by_name = {r.username: r for r in rows}
        target = username
        if placeholder_username and username in by_name:
            target = self._placeholder_slot(username, secret, meta, rows)
        if target not in by_name:
            from .limits import max_connected_accounts

            cap = max_connected_accounts()
            if cap is not None and len(rows) >= cap:
                raise ConnectorAccountCapError(
                    self.id, cap, [r.username for r in rows])
            if target != username:
                meta.setdefault("account_slot", target)
                meta.setdefault("base_username", username)
        cred = self.vault.store(
            service=self._service,
            username=target,
            password=secret,
            credential_type=credential_type,
            tags=["connector", self.id],
            metadata=meta,
        )
        _log.info("connector %s: credential stored for %s", self.id, target)
        return cred

    def _placeholder_slot(
        self, username: str, secret: str, meta: dict[str, Any],
        rows: list[Credential],
    ) -> str:
        """Slot for a placeholder-username store: the existing slot
        holding this exact credential (same secret + metadata —
        idempotent reconnect), else the next free ``<username>#N``."""
        base = username.rsplit("#", 1)[0] if (
            "#" in username
            and username.rsplit("#", 1)[1].isdigit()) else username
        siblings = [
            r for r in rows
            if r.username == base
            or r.username.startswith(f"{base}#")
        ]
        for row in siblings:
            try:
                full = self.vault.get(self._service, row.username,
                                      mark_used=False)
            except NotFound:
                continue
            existing_meta = {
                k: v for k, v in (full.metadata or {}).items()
                if k not in ("account_slot", "base_username")
            }
            if full.password == secret and existing_meta == meta:
                return row.username
        taken = {r.username for r in rows}
        n = 2
        while f"{base}#{n}" in taken:
            n += 1
        return f"{base}#{n}"

    def _load_credential(
        self, username: str | None = None,
    ) -> Credential | None:
        """A connected account's credential (decrypted), or None.

        ``username`` names the account; omitted, the pinned account
        (``account=``/``select_account``) wins, else the most recently
        connected/updated account is the default."""
        wanted = (username or self._account or "").strip()
        if wanted:
            try:
                return self.vault.get(self._service, wanted)
            except NotFound:
                return None
        rows = self._account_rows()
        if not rows:
            return None
        try:
            return self.vault.get(self._service, rows[-1].username)
        except NotFound:
            return None

    def _clear_credential(self, username: str | None = None) -> None:
        """Remove stored credentials.

        ``username`` removes that one account; omitted, a pinned
        account removes only itself, and an unpinned connector removes
        every row (the legacy disconnect-everything behaviour, internal
        rows included)."""
        wanted = (username or self._account or "").strip()
        if wanted:
            with contextlib.suppress(NotFound):
                self.vault.delete(self._service, wanted)
            _log.info("connector %s: credential removed for %s",
                      self.id, wanted)
            return
        for cred in self.vault.list_all(service=self._service):
            with contextlib.suppress(NotFound):
                self.vault.delete(self._service, cred.username)
        _log.info("connector %s: credential removed", self.id)
