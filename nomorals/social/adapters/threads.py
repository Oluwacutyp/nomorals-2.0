"""Threads adapter — the native Threads API (v1.0), beside Postiz.

Text posts, photo/video posts and carousels through the two-step
container flow (``POST /{user-id}/threads`` then ``/{user-id}/
threads_publish``), replies read back per thread (``GET /{id}/replies``),
and real insights per post (``/{id}/insights``) for the measurement
spine. A reply threads onto the post it answers (``reply_to_id`` is a
post id), so ``reply_target`` stays the default ``"post"``.

Hard boundaries, stated honestly:

* media publishes from a PUBLIC https URL (Meta fetches it itself) —
  a local file path fails naming the manual step, exactly like
  Instagram and Facebook;
* there is NO public Threads API for direct messages — so DMs go
  through the **browser rung** instead
  (:mod:`nomorals.browser.fallback`, capability ``threads_dm``): the
  driver opens threads.com's inbox in a real Chromium tab and reads /
  sends there. That needs a logged-in session (Playwright
  ``storage_state``) on the owner's box; without one the DM methods
  fail honestly with a login-wall error instead of pretending. See
  ``docs/BROWSER_FALLBACK_RECIPES.md`` for the mapped steps (the
  logged-in steps are DOCUMENTED-ONLY — mapped from the public
  surface, not proven live here).
"""

from __future__ import annotations

import time
from typing import Any

from ...browser.fallback import threads_dm_via_browser
from ...core.http import HttpClient
from ..base import (
    ERROR_AUTH,
    ERROR_BROWSER,
    ERROR_MEDIA,
    Account,
    PlatformAdapter,
    PostResult,
    SocialError,
    classify_http_error,
)
from ._meta import parse_ts

__all__ = ["ThreadsAdapter"]

_API = "https://graph.threads.net/v1.0"

_MANUAL_STEP = (
    "create a Meta app at developers.facebook.com, add the Threads API "
    "product, authorize with scopes threads_basic, threads_content_publish "
    "(threads_manage_replies for replying), then connect the threads "
    "account with the user access token (env THREADS_ACCESS_TOKEN) and "
    "the Threads user id in the account metadata (threads_user_id)")

#: How long a video/carousel container may take to finish processing
#: before the publish gives up — configurable per account through the
#: ``container_poll_seconds`` limit.
DEFAULT_CONTAINER_POLL_S = 120.0
_POLL_STEP_S = 5.0


class _ThreadsClient:
    """Bearer-auth Threads API calls; raises SocialError on failure."""

    def __init__(self, http: HttpClient, token: str) -> None:
        self._http = http
        self._token = token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def get(
        self, path: str, params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resp = self._http.get(
            f"{_API}{path}", params=params or {},
            headers=self._headers())
        return self._parse(resp, "GET", path)

    def post(
        self, path: str, payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resp = self._http.post_json(
            f"{_API}{path}", payload or {}, headers=self._headers())
        return self._parse(resp, "POST", path)

    def _parse(self, resp: Any, method: str, path: str) -> dict[str, Any]:
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001 - invalid JSON is an error
            body = {}
        if not isinstance(body, dict):
            body = {}
        if not resp.ok or body.get("error"):
            detail = ""
            err = body.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or "")[:300]
            if not detail:
                try:
                    detail = (resp.text or "")[:300]
                except Exception:  # noqa: BLE001
                    detail = ""
            raise SocialError(
                f"threads {method} {path} failed "
                f"({resp.status}): {detail or 'HTTP ' + str(resp.status)}")
        return body


class ThreadsAdapter(PlatformAdapter):
    """Native Threads publishing + replies + insights over the Threads API.

    DMs go through the browser rung (no public Threads API exists for
    them) — see :func:`read_direct_messages` /
    :func:`send_direct_message`.
    """

    name = "threads"
    max_chars = 500
    supports_media = True
    supports_thread = True
    supports_reply = True  # post() threads reply_to_id onto a post

    def __init__(self, http: HttpClient | None = None, *,
                 driver: Any = None,
                 driver_factory: Any = None) -> None:
        self._http = http
        #: Test / wiring seam for the browser DM rung: an already-built
        #: driver (the caller keeps owning it) or a ``factory(site) ->
        #: driver``. Both default to None — the rung then builds its own
        #: driver from the site's stored session.
        self._browser_driver = driver
        self._browser_driver_factory = driver_factory

    def _client(self, account: Account) -> _ThreadsClient:
        return _ThreadsClient(
            self._http or HttpClient(timeout=30.0),
            account.resolve_token())

    @staticmethod
    def _user_id(account: Account, client: _ThreadsClient) -> str:
        """The Threads user id: metadata first, API fallback."""
        for source in (account.metadata, account.limits):
            raw = str((source or {}).get("threads_user_id") or "").strip()
            if raw:
                return raw
        me = client.get("/me", params={"fields": "id"})
        user_id = str(me.get("id") or "")
        if not user_id:
            raise SocialError(
                "threads: this token resolves to no Threads user. "
                f"Manual step: {_MANUAL_STEP}")
        return user_id

    # ── publish ──────────────────────────────────────────────────

    def post(self, account: Account, content: str, **kwargs: Any) -> PostResult:
        started = time.perf_counter()
        token = account.resolve_token()
        if not token:
            return PostResult(
                platform=self.name, ok=False,
                error=("threads: no access token — the account isn't "
                       f"connected\nManual step: {_MANUAL_STEP}"),
                error_code=ERROR_AUTH,
                seconds=time.perf_counter() - started)
        client = self._client(account)
        reply_to = str(kwargs.get("reply_to") or "")
        try:
            user_id = self._user_id(account, client)
            media_paths = [str(p) for p in
                           (kwargs.get("media_paths") or []) if p]
            urls = [p for p in media_paths
                    if p.lower().startswith("https://")]
            if media_paths and not urls:
                return PostResult(
                    platform=self.name, ok=False,
                    error=("threads publishes media from a public URL "
                           "— Meta fetches it itself, so a local file "
                           f"({media_paths[0]}) cannot be published "
                           "through the Threads API. Upload it somewhere "
                           "public (or publish via Postiz / the Threads "
                           "app) and pass the https URL as the media"),
                    error_code=ERROR_MEDIA,
                    seconds=time.perf_counter() - started)
            base: dict[str, Any] = {"text": content}
            if reply_to:
                base["reply_to_id"] = reply_to
            if not urls:
                container = client.post(
                    f"/{user_id}/threads",
                    {**base, "media_type": "TEXT"})
                creation_id = str(container.get("id") or "")
                media_attached = 0
                needs_wait = False
            elif len(urls) == 1:
                is_video = urls[0].lower().split("?")[0].endswith(
                    (".mp4", ".mov"))
                payload: dict[str, Any] = {**base}
                if is_video:
                    payload["media_type"] = "VIDEO"
                    payload["video_url"] = urls[0]
                else:
                    payload["media_type"] = "IMAGE"
                    payload["image_url"] = urls[0]
                container = client.post(f"/{user_id}/threads", payload)
                creation_id = str(container.get("id") or "")
                media_attached = 1
                needs_wait = is_video
            else:
                # Carousel: child containers first, then the parent.
                children: list[str] = []
                for url in urls:
                    is_video = url.lower().split("?")[0].endswith(
                        (".mp4", ".mov"))
                    child_payload: dict[str, Any] = {
                        "is_carousel_item": True}
                    if is_video:
                        child_payload["media_type"] = "VIDEO"
                        child_payload["video_url"] = url
                    else:
                        child_payload["media_type"] = "IMAGE"
                        child_payload["image_url"] = url
                    child = client.post(
                        f"/{user_id}/threads", child_payload)
                    child_id = str(child.get("id") or "")
                    if not child_id:
                        return PostResult(
                            platform=self.name, ok=False,
                            error=("threads carousel item for "
                                   f"{url} returned no container id — "
                                   "nothing was posted"),
                            error_code=ERROR_MEDIA,
                            seconds=time.perf_counter() - started)
                    children.append(child_id)
                container = client.post(
                    f"/{user_id}/threads",
                    {**base, "media_type": "CAROUSEL",
                     "children": children})
                creation_id = str(container.get("id") or "")
                media_attached = len(children)
                needs_wait = any(
                    u.lower().split("?")[0].endswith((".mp4", ".mov"))
                    for u in urls)
            if not creation_id:
                return PostResult(
                    platform=self.name, ok=False,
                    error="threads returned no container id",
                    error_code=ERROR_MEDIA,
                    seconds=time.perf_counter() - started)
            if needs_wait:
                problem = self._wait_finished(client, creation_id, account)
                if problem:
                    return PostResult(
                        platform=self.name, ok=False, error=problem,
                        error_code=ERROR_MEDIA,
                        seconds=time.perf_counter() - started)
            published = client.post(
                f"/{user_id}/threads_publish",
                {"creation_id": creation_id})
            thread_id = str(published.get("id") or "")
            permalink = ""
            if thread_id:
                try:
                    info = client.get(
                        f"/{thread_id}", params={"fields": "permalink"})
                    permalink = str(info.get("permalink") or "")
                except SocialError:
                    pass  # the post is live; the link is best-effort
            return PostResult(
                platform=self.name, ok=True, external_id=thread_id,
                url=permalink,
                metrics={"media_attached": media_attached}
                if media_attached or media_paths else {},
                seconds=time.perf_counter() - started)
        except SocialError as exc:
            return PostResult(
                platform=self.name, ok=False, error=str(exc),
                error_code=classify_http_error(
                    getattr(exc, "status_code", 0) or 0, str(exc)),
                seconds=time.perf_counter() - started)
        except Exception as exc:  # noqa: BLE001 - transport → words
            return PostResult(
                platform=self.name, ok=False, error=str(exc),
                error_code=classify_http_error(0, str(exc)),
                seconds=time.perf_counter() - started)

    def _wait_finished(
        self, client: _ThreadsClient, creation_id: str, account: Account,
    ) -> str:
        """Poll a container until FINISHED, or name the give-up."""
        budget = float(account.limits.get(
            "container_poll_seconds", DEFAULT_CONTAINER_POLL_S) or 0)
        deadline = time.monotonic() + max(budget, 0.0)
        while True:
            try:
                data = client.get(
                    f"/{creation_id}", params={"fields": "status"})
            except SocialError as exc:
                return f"threads container status read failed: {exc}"
            status = str(data.get("status") or "")
            if status == "FINISHED":
                return ""
            if status in ("ERROR", "EXPIRED"):
                return (f"threads container {status.lower()} while "
                        "processing — the post was not published")
            if time.monotonic() >= deadline:
                return ("threads container still processing after "
                        f"{budget:.0f}s — the container is left "
                        "unpublished; retry the publish once Meta "
                        "finishes it")
            time.sleep(_POLL_STEP_S)

    # ── engagement read ──────────────────────────────────────────

    def read_engagement(
        self, account: Account, external_id: str,
    ) -> list[dict[str, Any]]:
        """Replies on one thread, first page.

        Raises on a failed read (the poll's contract): ``[]`` means
        the read succeeded and there is genuinely nothing.
        """
        token = account.resolve_token()
        if not token:
            raise SocialError(
                "threads: no access token — the account isn't "
                f"connected\nManual step: {_MANUAL_STEP}")
        client = self._client(account)
        data = client.get(
            f"/{external_id}/replies",
            params={"fields": "id,text,username,timestamp",
                    "limit": "100"})
        own = (account.handle or "").lstrip("@").strip().lower()
        items: list[dict[str, Any]] = []
        for reply in data.get("data") or []:
            if not isinstance(reply, dict):
                continue
            reply_id = str(reply.get("id") or "")
            if not reply_id:
                continue
            username = str(reply.get("username") or "")
            if own and username.lower() == own:
                continue  # his own thread follow-ups are not engagement
            items.append({
                "item_id": reply_id,
                "author": username,
                "text": str(reply.get("text") or ""),
                "kind": "reply",
                "created_at": parse_ts(reply.get("timestamp")),
            })
        return items

    # ── direct messages (browser rung — no public API exists) ──────

    def dm_engagement_gate(self) -> str:
        """DM-pass gate: no browser rung here = gated, not failed.

        With an injected driver/factory the rung is the caller's
        responsibility and the gate stays open.  Otherwise the
        rung builds its own driver, which needs Playwright; a
        host without it records the platform gated once per poll
        instead of a dm_failed every poll forever.
        """
        if self._browser_driver is not None \
                or self._browser_driver_factory is not None:
            return ""
        import importlib.util
        if importlib.util.find_spec("playwright") is None:
            return ("threads DM browser rung unavailable: "
                    "Playwright is not installed on this host")
        return ""

    def read_direct_messages(
        self, account: Account,
    ) -> list[dict[str, Any]]:
        """Inbound DMs, read through the browser rung.

        There is no public Threads API for DMs, so the driver opens
        threads.com's inbox in a real Chromium tab (logged-in session
        from the browser-fallback storage state). Items are in the
        engagement shape (``item_id, author, text, kind="dm",
        created_at, dm_conversation_id``) — one item per conversation
        (see ``browser/fallback.py`` for the parsing contract). Raises
        on a failed read, same as the other adapters: ``[]`` means the
        inbox is genuinely empty.
        """
        started = time.perf_counter()
        try:
            items, _receipt = threads_dm_via_browser(
                "read", account,
                driver=self._browser_driver,
                driver_factory=self._browser_driver_factory)
        except Exception as exc:  # noqa: BLE001 - a failed read raises
            raise SocialError(
                f"threads DM read via browser failed "
                f"({time.perf_counter() - started:.1f}s): {exc}") from exc
        return items

    def send_direct_message(
        self, account: Account, conversation_id: str, text: str,
    ) -> PostResult:
        """Send one DM into a conversation, through the browser rung.

        Only called for a draft the owner approved through the draft
        queue — never by the poll, never unprompted. A failed send is
        a failed ``PostResult`` with ``error_code="browser"`` (never
        retried automatically: re-sending a DM that may already have
        gone out is not safe). Success carries the live conversation
        URL and ``metrics["path"] == "browser"``.
        """
        started = time.perf_counter()
        try:
            result, receipt = threads_dm_via_browser(
                "send", account, conversation_id, text,
                driver=self._browser_driver,
                driver_factory=self._browser_driver_factory)
        except Exception as exc:  # noqa: BLE001 - a send failure is a result
            return PostResult(
                platform=self.name, ok=False,
                error=f"threads DM send via browser failed: {exc}",
                error_code=ERROR_BROWSER,
                seconds=time.perf_counter() - started)
        return PostResult(
            platform=self.name, ok=True,
            external_id=str(conversation_id),
            url=str((result or {}).get("url") or ""),
            metrics={
                "path": "browser",
                "provider": str(receipt.get("provider") or "browser/threads.com"),
                "verified": bool((result or {}).get("verified", False)),
                "receipt": receipt,
            },
            seconds=time.perf_counter() - started)

    # ── metrics ──────────────────────────────────────────────────

    def metrics(self, account: Account, external_id: str) -> dict[str, Any]:
        """Real insights, best-effort like X's: any failure returns
        ``{}`` so the measurement spine counts the row ``empty``
        and never overwrites stored data."""
        token = account.resolve_token()
        if not token or not external_id:
            return {}
        try:
            data = self._client(account).get(
                f"/{external_id}/insights",
                params={"metric": "views,likes,replies,reposts,quotes"})
        except Exception:  # noqa: BLE001 - metrics are best-effort
            return {}
        out: dict[str, Any] = {}
        for row in data.get("data") or []:
            if not isinstance(row, dict):
                continue
            values = row.get("values") or []
            val = values[0].get("value") if values else None
            if isinstance(val, (int, float)):
                out[str(row.get("name") or "")] = val
        return out

    def health(self, account: Account) -> bool:
        if not account.resolve_token():
            return False
        try:
            self._client(account).get("/me", params={"fields": "id"})
            return True
        except Exception:  # noqa: BLE001 - unreachable is not healthy
            return False
