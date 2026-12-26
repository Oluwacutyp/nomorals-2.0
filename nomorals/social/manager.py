"""Post scheduling and cross-platform fan-out.

The point of this layer is that one call publishes to every connected platform
*at the same time*, on the L5 parallel runtime. Posting to five platforms
sequentially takes five round trips; fanned out it takes as long as the slowest
one. Each platform is an IO task, so they go to the thread pool.

Per-platform failures are isolated by design. A 429 from one service must not
stop the others, and must not lose the post: the row stays in the database with
its error and its attempt count, so a retry picks it up.

Rate limits are enforced here rather than trusted to the platform, because
hitting a platform's limit is how accounts get suspended. The check is
conservative and local: it cannot see other clients using the same account.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..core.errors import NotFound, ValidationError
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..core.tasks import TaskGraph, TaskKind
from ..storage.repository import Repository
from .base import (
    RETRYABLE_ERRORS,
    Account,
    PlatformAdapter,
    PostResult,
    PostStatus,
    SocialError,
    classify_http_error,
)
from .learning import record_outcome as _record_outcome

__all__ = ["SocialManager", "PublishOutcome"]

_log = get_logger(__name__)


@dataclass
class PublishOutcome:
    """Aggregate result of one cross-platform publish."""

    content: str
    results: list[PostResult] = field(default_factory=list)
    seconds: float = 0.0
    #: Task-scoped identity that posted this (audit R3-46). Empty
    #: when Devon posted as herself.
    identity_id: str = ""
    identity_label: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.results) and all(r.ok for r in self.results)

    @property
    def posted(self) -> list[PostResult]:
        return [r for r in self.results if r.ok]

    @property
    def failed(self) -> list[PostResult]:
        return [r for r in self.results if not r.ok]

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "posted": [r.to_dict() for r in self.posted],
            "failed": [r.to_dict() for r in self.failed],
            "seconds": round(self.seconds, 3),
            "content": self.content[:200],
            "identity_id": self.identity_id,
            "identity_label": self.identity_label,
        }


class SocialManager:
    """Accounts, post queue, and parallel publishing."""

    def __init__(
        self,
        context: Any,
        *,
        adapters: dict[str, PlatformAdapter] | None = None,
        enforce_policy: bool = True,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.context = context
        self.db = context.db
        self.accounts = Repository(
            self.db, "social_accounts", json_columns=("limits", "metadata"),
            timestamp_columns=("created_at",),
        )
        self.posts = Repository(
            self.db, "social_posts", json_columns=("media_paths", "metrics", "metadata"),
            timestamp_columns=("created_at",),
        )
        self.adapters: dict[str, PlatformAdapter] = dict(adapters or {})
        self.enforce_policy = enforce_policy
        self._clock = clock
        self.stats = {"published": 0, "failed": 0, "rate_limited": 0, "skipped": 0}

    # ── adapters ─────────────────────────────────────────────────────────────

    def register_adapter(self, adapter: PlatformAdapter) -> None:
        self.adapters[adapter.name] = adapter

    def register_builtins(self) -> "SocialManager":
        """Wire up the shipped adapters. Returns self so it can be chained."""
        from .adapters import bluesky, mastodon
        from .adapters.facebook import FacebookAdapter
        from .adapters.instagram import InstagramAdapter
        from .adapters.linkedin import LinkedInAdapter
        from .adapters.personal import (
            TelegramChannelAdapter,
            WhatsAppStatusAdapter,
        )
        from .adapters.threads import ThreadsAdapter
        from .adapters.x import XAdapter

        for module in (mastodon, bluesky):
            self.register_adapter(module.Adapter())
        # WS3 P3 — his real surfaces as draft platforms: LinkedIn over
        # the native connector (builder wired by the composition
        # root), X native beside the Postiz route, and the paired
        # personal surfaces (WhatsApp status, Telegram channel).
        self.register_adapter(LinkedInAdapter())
        self.register_adapter(XAdapter())
        # Business-devon social slice: the shop's core surfaces,
        # native over the Meta Graph / Threads APIs — Instagram
        # wires the existing Graph connector's endpoints into the
        # spine; Facebook and Threads are native adapters.
        self.register_adapter(InstagramAdapter())
        self.register_adapter(FacebookAdapter())
        self.register_adapter(ThreadsAdapter())
        self.register_adapter(WhatsAppStatusAdapter(context=self.context))
        self.register_adapter(TelegramChannelAdapter(context=self.context))
        self.register_postiz()
        return self

    def register_postiz(self) -> "SocialManager":
        """Register the Postiz adapter when a Postiz instance is configured.

        One adapter → 30+ networks via the operator's own Postiz (self-hosted
        or cloud). Only registers when ``POSTIZ_URL`` is set, so installs
        without Postiz behave exactly as before.
        """
        import os

        if not os.environ.get("POSTIZ_URL", "").strip():
            return self
        from .adapters import postiz

        self.register_adapter(postiz.Adapter())
        _log.info("registered Postiz publishing backend")
        return self

    def adapter_for(self, platform: str) -> PlatformAdapter:
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise SocialError(
                f"no adapter for platform {platform!r}; available: {sorted(self.adapters)}"
            )
        return adapter

    # ── accounts ─────────────────────────────────────────────────────────────

    def connect(
        self,
        platform: str,
        handle: str,
        *,
        credentials: str = "",
        limits: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Account:
        """Register an account. ``credentials`` should be ``env:NAME``."""
        adapter = self.adapters.get(platform)
        merged = dict(limits or {})
        if adapter is not None:
            # The adapter knows the platform's real ceiling; trust it over a guess.
            merged.setdefault("max_chars", adapter.max_chars)
        account = Account(
            id=new_id(), platform=platform, handle=handle, credentials=credentials,
            limits=merged, metadata=metadata or {}, created_at=self._clock(),
        )
        try:
            self.accounts.create(account.to_row())
        except Exception as exc:  # noqa: BLE001 - UNIQUE(platform, handle)
            _record_outcome(
                "connect", False,
                detail=f"platform={platform} "
                       f"{type(exc).__name__}: {exc}"[:200],
                status="errored")
            raise SocialError(f"account {handle} on {platform} already connected: {exc}") from exc
        _log.info("connected %s account %s", platform, handle)
        _record_outcome("connect", True,
                        detail=f"platform={platform} connected")
        return account

    def disconnect(self, platform: str, handle: str) -> int:
        row = self.accounts.find_one(platform=platform, handle=handle)
        if row is None:
            raise NotFound(f"no account {handle!r} on {platform}")
        return self.accounts.delete(row["id"])

    def list_accounts(self, *, platform: str = "", active_only: bool = True) -> list[Account]:
        filters: dict[str, Any] = {}
        if platform:
            filters["platform"] = platform
        if active_only:
            filters["active"] = 1
        return [Account.from_row(r) for r in self.accounts.find(**filters)]

    def get_account(self, platform: str, handle: str) -> Account:
        row = self.accounts.find_one(platform=platform, handle=handle)
        if row is None:
            raise NotFound(f"no account {handle!r} on {platform}")
        return Account.from_row(row)

    # ── publishing ───────────────────────────────────────────────────────────

    def publish(
        self,
        content: str,
        *,
        platforms: Sequence[str] | None = None,
        account_handles: dict[str, str] | None = None,
        media_paths: Sequence[str] = (),
        reply_to: str = "",
        actor: str = "user",
        parallel: bool = True,
        confirmation: str = "",
        identity: Any = None,
    ) -> PublishOutcome:
        """Publish to every targeted platform, fanned out in parallel.

        ``platforms`` names the targets; ``account_handles`` picks a specific
        account per platform when more than one is connected. ``identity``
        is the task-scoped identity posting on the owner's behalf (an
        ``AgentIdentity`` — its ``id`` and ``label()`` ride the outcome
        and the ledger row); ``None`` means Devon posted as herself.
        """
        if not content or not content.strip():
            _record_outcome("publish", False,
                            detail="empty post content")
            raise ValidationError("post content is empty", field="content")

        targets = self._resolve_targets(platforms, account_handles)
        if not targets:
            _record_outcome("publish", False,
                            detail="no connected accounts")
            raise SocialError("no connected accounts to publish to")

        if self.enforce_policy:
            self._check_capability(
                Capability.SOCIAL_BULK if len(targets) > 1 else Capability.SOCIAL_POST,
                actor,
                confirmation=confirmation,
            )

        outcome = PublishOutcome(content=content)
        identity_id = str(getattr(identity, "id", "") or "")
        identity_label = identity.label() if callable(
            getattr(identity, "label", None)) else ""
        if identity_id:
            outcome.identity_id = identity_id
            outcome.identity_label = identity_label
        started = time.perf_counter()

        if parallel and len(targets) > 1:
            outcome.results = self._publish_parallel(targets, content, media_paths, reply_to)
        else:
            for account in targets:
                outcome.results.append(self._publish_one(account, content, media_paths, reply_to))

        outcome.seconds = time.perf_counter() - started
        self.stats["published"] += len(outcome.posted)
        self.stats["failed"] += len(outcome.failed)
        _log.info(
            "published to %d/%d platforms in %.2fs",
            len(outcome.posted), len(targets), outcome.seconds,
        )
        try:
            from ..cognition.representation import log_representation_action
            posted = [getattr(r, "platform", "?") for r in outcome.posted]
            metadata: dict[str, Any] = {"platforms": posted,
                                         "failed": len(outcome.failed)}
            if identity_id:
                metadata["identity_id"] = identity_id
                metadata["identity_label"] = identity_label
            log_representation_action(
                "post", f"published to {', '.join(posted) or 'no platforms'}: "
                        f"{content[:80]}",
                outcome=("success" if outcome.posted and not outcome.failed
                         else "partial" if outcome.posted else "failed"),
                metadata=metadata,
                # A minted single-use confirmation token means the owner
                # approved this exact post; actor "user" without one is
                # the owner's direct instruction (execute_post's
                # "the user's word is the authorization").  Any other
                # actor names no grant here — left unrecorded.
                authority=("owner-confirmed" if confirmation
                           else "owner-direct" if actor == "user" else None))
        except Exception:  # noqa: BLE001 — ledger never breaks the action
            pass
        return outcome

    def _resolve_targets(
        self, platforms: Sequence[str] | None, account_handles: dict[str, str] | None
    ) -> list[Account]:
        account_handles = account_handles or {}
        names = list(platforms) if platforms else sorted(
            {a.platform for a in self.list_accounts(active_only=False)}
        )
        targets: list[Account] = []
        for platform in names:
            handle = account_handles.get(platform)
            if handle:
                targets.append(self.get_account(platform, handle))
                continue
            # Include inactive accounts so the caller is told "inactive" rather
            # than the misleading "no connected accounts to publish to".
            connected = self.list_accounts(platform=platform, active_only=False)
            if not connected:
                _log.warning("no connected account for %s, skipping", platform)
                self.stats["skipped"] += 1
                continue
            targets.append(connected[0])
        return targets

    def _publish_parallel(
        self,
        targets: Sequence[Account],
        content: str,
        media_paths: Sequence[str],
        reply_to: str,
    ) -> list[PostResult]:
        """Fan out across the thread pool, preserving target order in the output."""
        executor = getattr(self.context, "executor", None)
        if executor is None:
            return [self._publish_one(a, content, media_paths, reply_to) for a in targets]

        graph = TaskGraph()
        ordered = list(targets)
        for index, account in enumerate(ordered):
            graph.add_task(
                f"post-{index}-{account.platform}",
                self._publish_one,
                account, content, media_paths, reply_to,
                kind=TaskKind.IO,
            )
        executor.run(graph)

        results: list[PostResult] = []
        for index, account in enumerate(ordered):
            task = graph.get(f"post-{index}-{account.platform}")
            if task is None or not task.ok:
                results.append(
                    PostResult(
                        platform=account.platform, ok=False,
                        error=(task.error if task else "task missing") or "publish failed",
                    )
                )
            else:
                results.append(task.result)
        return results

    def _publish_one(
        self,
        account: Account,
        content: str,
        media_paths: Sequence[str],
        reply_to: str,
        *,
        post_row_id: str | None = None,
    ) -> PostResult:
        """Post to one account, recording the attempt either way.

        ``post_row_id`` reuses an existing queue row (retries, scheduled
        posts) instead of recording a duplicate row per attempt.
        """
        from .base import ERROR_QUOTA, ERROR_UNKNOWN, ERROR_VALIDATION

        adapter = self.adapters.get(account.platform)
        if adapter is None:
            _record_outcome(
                "publish_one", False,
                detail=f"platform={account.platform} no adapter")
            return PostResult(
                platform=account.platform, ok=False,
                error=f"no adapter registered for {account.platform}",
            )
        if not account.active:
            _record_outcome(
                "publish_one", False,
                detail=f"platform={account.platform} inactive",
                status="denied")
            return PostResult(platform=account.platform, ok=False, error="account is inactive")

        wait = self._rate_limit_wait(account)
        if wait is not None:
            self.stats["rate_limited"] += 1
            # Quota/rate-limit is an access-path slice (denied),
            # never counted as publishing incompetence.
            _record_outcome(
                "publish_one", False,
                detail=f"platform={account.platform} rate limited "
                       f"{wait:.0f}s",
                status="denied")
            return PostResult(
                platform=account.platform, ok=False,
                error=f"rate limited: {wait:.0f}s until the next post is allowed",
                error_code=ERROR_QUOTA,
            )

        row_id = post_row_id
        if row_id is None:
            row_id = self._record_post(account, content, media_paths, reply_to)["id"]
        try:
            adapter.validate(content)
        except ValidationError as exc:
            self._update_post(row_id, PostStatus.FAILED, error=exc.message,
                              error_code=ERROR_VALIDATION)
            _record_outcome(
                "publish_one", False,
                detail=f"platform={account.platform} validation: "
                       f"{exc.message}"[:200])
            return PostResult(platform=account.platform, ok=False,
                              error=exc.message, error_code=ERROR_VALIDATION)

        started = time.perf_counter()
        try:
            result = adapter.post(
                account, content, media_paths=list(media_paths), reply_to=reply_to
            )
        except Exception as exc:  # noqa: BLE001 - a platform error is a result
            result = PostResult(
                platform=account.platform, ok=False,
                error=f"{type(exc).__name__}: {exc}",
                error_code=classify_http_error(
                    getattr(exc, "status_code", 0) or 0, str(exc)),
            )
        result.seconds = time.perf_counter() - started
        # Adapters written before error codes existed return the default;
        # classify from the HTTP status so retry logic has something real.
        if not result.ok and result.status_code and result.error_code == ERROR_UNKNOWN:
            result.error_code = classify_http_error(result.status_code, result.error)

        if not result.ok:
            # Browser fallback hook: when a platform has a browser *post*
            # rung wired (``browser/fallback.py``
            # ``BROWSER_POST_CAPABILITIES``), a failed API post retries
            # once through the browser before the row is marked FAILED —
            # so the retry does not double-record. No post rung is wired
            # in this slice (the browser rung covers DMs and marketplace
            # publishes, not feed posts), so today this consults the
            # registry, finds nothing, and the failed result stands
            # unchanged. The hook is the seam the post slice will use.
            browser_result = self._try_browser_post(
                adapter, account, content, media_paths, reply_to, result)
            if browser_result is not None:
                result = browser_result

        if media_paths:
            self._annotate_media(result, media_paths)

        self._update_post(
            row_id,
            PostStatus.POSTED if result.ok else PostStatus.FAILED,
            external_id=result.external_id,
            error=result.error,
            error_code=result.error_code if not result.ok else "",
            metrics=result.metrics,
            posted_at=self._clock() if result.ok else None,
        )
        # True labels: posted = success; auth/policy/quota blocks
        # are denied (access path); everything else errored.
        _record_outcome(
            "publish_one", bool(result.ok),
            detail=(f"platform={account.platform} posted"
                    if result.ok else
                    f"platform={account.platform} "
                    f"code={result.error_code} "
                    f"error={result.error}"[:200]),
            latency_ms=result.seconds * 1000,
            status=(None if result.ok else
                    "denied" if result.error_code in (
                        "auth", "policy", "quota") else "errored"))
        return result

    def _try_browser_post(
        self,
        adapter: Any,
        account: Account,
        content: str,
        media_paths: Sequence[str],
        reply_to: str,
        failed: PostResult,
    ) -> PostResult | None:
        """One browser-rung retry of a failed API post, or None.

        Returns None when the platform has no browser post rung wired
        (the case for every platform in this slice — the registry is
        consulted and the failed result stands), or when the browser
        attempt itself fails (the ORIGINAL failed result is returned
        by the caller, never replaced by the browser failure — the
        browser error is appended to it so the row names both).
        A browser success replaces the failed result, with
        ``metrics["path"] == "browser"`` and the live post URL.
        """
        from ..browser.fallback import browser_post_capability

        capability = browser_post_capability(account.platform)
        if not capability:
            return None
        try:
            from ..browser.fallback import run_browser_capability
            from ..core import endpoint_backends as eb

            def _browser_fn(*args: Any, **kwargs: Any) -> Any:
                return run_browser_capability(capability, *args, **kwargs)

            result, receipt = eb.call(
                capability, "post", account, content,
                media_paths=list(media_paths), reply_to=reply_to,
                browser_fn=_browser_fn)
        except Exception as exc:  # noqa: BLE001 - a browser failure keeps the original
            failed.error = (f"{failed.error} (browser retry also failed: {exc})"
                            if failed.error else f"browser retry failed: {exc}")
            return None
        if not isinstance(result, dict) or not result.get("ok"):
            return None
        return PostResult(
            platform=account.platform, ok=True,
            external_id=str(result.get("external_id") or ""),
            url=str(result.get("url") or ""),
            metrics={
                "path": "browser",
                "provider": str(receipt.provider or ""),
                "receipt": receipt.to_dict(),
            })

    @staticmethod
    def _annotate_media(result: PostResult, media_paths: Sequence[str]) -> None:
        """Record how much of the offered media the adapter attached.

        Lands on the result's metrics, and so on the post row — the
        execution record states offered vs carried per platform.
        Adapters report attachments as ``metrics["media_attached"]``
        (see PlatformAdapter); an adapter that reports nothing is
        recorded as carrying nothing — never assumed to have carried.
        """
        metrics = getattr(result, "metrics", None)
        if not isinstance(metrics, dict):
            return
        from pathlib import Path as _Path

        offered = len(media_paths)
        try:
            carried = int(metrics.get("media_attached", 0) or 0)
        except (TypeError, ValueError):
            carried = 0
        metrics["media_offered"] = offered
        metrics["media_carried"] = max(0, min(carried, offered))
        metrics["media_names"] = [_Path(str(p)).name for p in media_paths]

    # ── rate limiting ────────────────────────────────────────────────────────

    def _rate_limit_wait(self, account: Account) -> float | None:
        """Seconds to wait before this account may post again, or None if clear.

        Enforced locally so a retry loop cannot hammer a platform into suspending
        the account. Only counts posts this system made.
        """
        row = self.db.query_one(
            "SELECT posted_at FROM social_posts WHERE account_id = ? AND status = 'posted' "
            "ORDER BY posted_at DESC LIMIT 1",
            (account.id,),
        )
        if row is None or not row.get("posted_at"):
            return None
        elapsed = self._clock() - float(row["posted_at"])
        if elapsed < account.min_interval:
            return account.min_interval - elapsed
        return None

    def posts_today(self, account: Account) -> int:
        """Posts published to this account since midnight, for the daily ceiling."""
        import datetime

        midnight = datetime.datetime.combine(
            datetime.date.today(), datetime.time.min
        ).timestamp()
        return int(
            self.db.scalar(
                "SELECT COUNT(*) FROM social_posts WHERE account_id = ? AND status = 'posted' "
                "AND posted_at >= ?",
                (account.id, midnight),
                default=0,
            )
            or 0
        )

    # ── queue ────────────────────────────────────────────────────────────────

    def schedule(
        self,
        content: str,
        platform: str,
        handle: str,
        *,
        at: float,
        media_paths: Sequence[str] = (),
        reply_to: str = "",
    ) -> str:
        """Queue a post for later. The runner picks it up when due."""
        account = self.get_account(platform, handle)
        row = self.posts.create(
            {
                "id": new_id(), "platform": platform, "account_id": account.id,
                "content": content, "media_paths": list(media_paths),
                "status": PostStatus.SCHEDULED, "scheduled_at": at, "reply_to": reply_to,
                "created_at": self._clock(),
            }
        )
        # Queued is pending, never success: no post exists yet.
        _record_outcome("schedule", False,
                        detail=f"platform={platform} queued",
                        status="pending")
        return row["id"]

    def due(self, *, now: float | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Scheduled posts whose time has come."""
        moment = now if now is not None else self._clock()
        rows = self.db.query(
            "SELECT * FROM social_posts WHERE status = 'scheduled' AND scheduled_at <= ? "
            "ORDER BY scheduled_at LIMIT ?",
            (moment, limit),
        )
        return [dict(r) for r in rows]

    def run_due(self, *, limit: int = 50) -> list[PostResult]:
        """Publish everything that is due. Idempotent per post row."""
        results: list[PostResult] = []
        for row in self.due(limit=limit):
            account_row = self.accounts.get(row["account_id"])
            if account_row is None:
                self._update_post(row["id"], PostStatus.FAILED, error="account no longer connected")
                continue
            account = Account.from_row(account_row)
            self._update_post(row["id"], PostStatus.POSTING)
            result = self._publish_one(
                account, row["content"], json.loads(row.get("media_paths") or "[]"),
                row.get("reply_to") or "",
                post_row_id=row["id"],
            )
            results.append(result)
        return results

    def retry_failed(
        self, *, limit: int = 25, max_attempts: int = 3
    ) -> list[PostResult]:
        """Retry failed posts that are actually worth retrying.

        Permanent failures (auth, policy, validation) are skipped — retrying
        those blindly is how accounts get flagged. Transient, quota, and
        media failures retry with the row's own attempt counter as the
        backoff discipline (``max_attempts`` caps total tries).
        """
        results: list[PostResult] = []
        rows = self.db.query(
            "SELECT * FROM social_posts WHERE status = 'failed' "
            "ORDER BY created_at DESC LIMIT ?",
            (limit,),
        )
        for row in rows:
            row = dict(row)
            attempts = int(row.get("attempts") or 0)
            if attempts >= max_attempts:
                continue
            code = self._row_error_code(row)
            if code and code not in RETRYABLE_ERRORS:
                _log.info("not retrying %s: permanent failure (%s)",
                          row["id"], code)
                continue
            account_row = self.accounts.get(row["account_id"])
            if account_row is None:
                self._update_post(row["id"], PostStatus.FAILED,
                                  error="account no longer connected")
                continue
            account = Account.from_row(account_row)
            self.posts.update(row["id"], {"attempts": attempts + 1})
            self._update_post(row["id"], PostStatus.POSTING)
            results.append(self._publish_one(
                account, row["content"],
                json.loads(row.get("media_paths") or "[]"),
                row.get("reply_to") or "",
                post_row_id=row["id"],
            ))
        return results

    def _row_error_code(self, row: dict[str, Any]) -> str:
        """Read the structured error code stored in the row's metadata."""
        try:
            meta = row.get("metadata") or {}
            if isinstance(meta, str):
                meta = json.loads(meta or "{}")
            return str(meta.get("error_code") or "")
        except Exception:  # noqa: BLE001
            return ""

    def preview(
        self,
        content: str,
        *,
        platforms: Sequence[str] | None = None,
        account_handles: dict[str, str] | None = None,
        llm_fn: Any = None,
    ) -> dict[str, Any]:
        """Dry-run: what each platform would receive, with zero network.

        Returns per-platform adapted text, character counts against real
        budgets, and active/credential flags. The answer to "what will this
        look like out there?" before anything is posted.
        """
        from .tone import _profile, adapt_tone

        targets = self._resolve_targets(platforms, account_handles)
        items = []
        for account in targets:
            profile = _profile(account.platform)
            adapted = adapt_tone(content, account.platform, llm_fn=llm_fn)
            items.append({
                "platform": account.platform,
                "handle": account.handle,
                "active": account.active,
                "has_credentials": bool(account.resolve_token()),
                "adapted": adapted,
                "chars": len(adapted),
                "max_chars": profile.max_chars,
                "over_budget": len(adapted) > profile.max_chars,
            })
        return {"content": content, "platforms": items}

    def account_health(self) -> list[dict[str, Any]]:
        """Credential/token health sweep across every connected account.

        Connections fail quietly (password changed, grant revoked) and the
        first sign is usually a dead scheduled campaign. This runs each
        adapter's cheap ``health()`` check so the operator sees the rot
        before it costs a post.
        """
        report: list[dict[str, Any]] = []
        for account in self.list_accounts(active_only=False):
            entry: dict[str, Any] = {
                "platform": account.platform,
                "handle": account.handle,
                "active": account.active,
                "healthy": False,
                "error": "",
                "posts_today": self.posts_today(account),
                "daily_ceiling": account.posts_per_day,
            }
            adapter = self.adapters.get(account.platform)
            if adapter is None:
                entry["error"] = "no adapter registered"
            elif not account.active:
                entry["error"] = "account inactive"
            else:
                try:
                    entry["healthy"] = bool(adapter.health(account))
                    if not entry["healthy"]:
                        entry["error"] = "health check failed (token may be dead)"
                except Exception as exc:  # noqa: BLE001 - health is a result
                    entry["error"] = f"{type(exc).__name__}: {exc}"
            report.append(entry)
        return report

    def history(self, *, platform: str = "", status: str = "", limit: int = 50) -> list[dict[str, Any]]:
        # Repository.find() turns every kwarg into a WHERE clause, so passing
        # limit= there silently produced `WHERE "limit" = 50` and matched nothing.
        query = self.posts.query()
        if platform:
            query.where("platform = ?", platform)
        if status:
            query.where("status = ?", status)
        rows = self.db.query(*query.order_by("created_at DESC").limit(limit).build())
        return [dict(r) for r in rows]

    def stats_snapshot(self) -> dict[str, Any]:
        rows = self.db.query("SELECT status, COUNT(*) AS n FROM social_posts GROUP BY status")
        return {
            **self.stats,
            "accounts": len(self.list_accounts()),
            "by_status": {r["status"]: int(r["n"]) for r in rows},
            "adapters": sorted(self.adapters),
        }

    # ── internals ────────────────────────────────────────────────────────────

    def _record_post(
        self, account: Account, content: str, media_paths: Sequence[str], reply_to: str
    ) -> dict[str, Any]:
        return self.posts.create(
            {
                "id": new_id(), "platform": account.platform, "account_id": account.id,
                "content": content, "media_paths": list(media_paths),
                "status": PostStatus.POSTING, "reply_to": reply_to,
                "attempts": 1, "created_at": self._clock(),
            }
        )

    def _update_post(self, post_id: str, status: str, **fields: Any) -> None:
        changes = {"status": status, **fields}
        if fields.get("posted_at") is None:
            changes.pop("posted_at", None)
        # Structured error codes ride in the JSON metadata column — no
        # migration needed, and retry logic can read them from history.
        # There is no error_code SQL column, so pop it after merging.
        error_code = changes.pop("error_code", "")
        if error_code:
            try:
                row = self.posts.get(post_id) or {}
                meta = row.get("metadata") or {}
                if isinstance(meta, str):
                    import json as _json

                    meta = _json.loads(meta or "{}")
                meta = dict(meta)
                meta["error_code"] = error_code
                changes["metadata"] = meta
            except Exception:  # noqa: BLE001 - metadata is best-effort
                pass
        self.posts.update(post_id, changes)

    def update_post_metrics(
        self,
        post_id: str,
        *,
        metrics: dict[str, Any] | None = None,
        fetched_at: float | None = None,
        outcome: str = "",
    ) -> None:
        """Write measured engagement back onto a posted row (WS3 P1).

        ``metrics`` replaces the row's metrics JSON with the adapter's
        own measured dict, verbatim — the spine never invents numbers,
        and ``None`` leaves the stored metrics untouched (an empty or
        failed fetch must never zero out real data). The fetch time and
        the one-shot outcome-feed verdict ride in the row's metadata
        JSON, merged over whatever is already there — the same place
        structured error codes live, so no schema change is needed.
        """
        changes: dict[str, Any] = {}
        if metrics is not None:
            changes["metrics"] = dict(metrics)
        if fetched_at is not None or outcome:
            meta: dict[str, Any] = {}
            try:
                row = self.posts.get(post_id) or {}
                raw = row.get("metadata") or {}
                if isinstance(raw, str):
                    raw = json.loads(raw or "{}")
                if isinstance(raw, dict):
                    meta = dict(raw)
            except Exception:  # noqa: BLE001 - metadata is best-effort
                meta = {}
            if fetched_at is not None:
                meta["metrics_fetched_at"] = fetched_at
            if outcome:
                meta["metrics_outcome"] = outcome
                meta["metrics_outcome_at"] = self._clock()
            changes["metadata"] = meta
        if changes:
            self.posts.update(post_id, changes)

    def _check_capability(self, capability: str, actor: str, *, confirmation: str = "") -> None:
        """Ask the policy layer.

        Bulk posting is a confirmable capability, so publishing to more than one
        platform needs a single-use token minted by the operator. That is the
        point: a prompt-injected agent should not be able to blast every connected
        account on its own authority.
        """
        policy = getattr(self.context, "policy", None)
        if policy is None:
            return
        from ..core.policy import CapabilitySet

        grant = CapabilitySet.all()
        decision = policy.check(
            capability, actor=actor, grant=grant,
            confirmation=confirmation or None, context={"social": True},
        )
        if not decision.allowed:
            raise SocialError(decision.reason)
