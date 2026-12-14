"""Instagram adapter — the native Graph API (v18), beside Postiz.

Wires the existing :mod:`nomorals.connectors.instagram` surface into
:class:`SocialManager` as a real :class:`PlatformAdapter`: the connector
knew how to publish, but the social spine could not reach it, so
Instagram was unwritable from Devon. Same endpoints, same two-step
container flow — now reachable from drafts, scheduling and the
engagement poll.

Hard boundaries, stated honestly (the Graph API's own):

* only business/creator accounts linked to a Facebook Page can publish
  — personal accounts cannot use the API at all;
* there are no text-only posts: every publish needs a photo or video,
  and Meta fetches the media itself from a PUBLIC https URL — a local
  file path cannot be published through this adapter (the failure names
  the manual step instead of pretending);
* comments read back per media (``GET /{media-id}/comments``) and a
  reply threads onto the COMMENT (``POST /{comment-id}/replies``), so
  ``reply_target`` is ``"comment"`` — the draft loop hands the adapter
  the comment's id, not the post's;
* DMs read through the Instagram Messaging API (``/{ig-user-id}/
  conversations``) and send through ``/{ig-user-id}/messages`` —
  both need the ``instagram_manage_messages`` scope on top of the
  publish scopes, so a token without it reads comments fine and
  reports DMs unavailable by name.
"""

from __future__ import annotations

import time
from typing import Any

from ...core.http import HttpClient
from ..base import (
    ERROR_AUTH,
    ERROR_MEDIA,
    ERROR_VALIDATION,
    Account,
    PlatformAdapter,
    PostResult,
    SocialError,
    classify_http_error,
)
from ._meta import GraphClient, parse_ts

__all__ = ["InstagramAdapter"]

_API = "https://graph.facebook.com/v18.0"

_MANUAL_STEP = (
    "create a Meta app at developers.facebook.com, add the Instagram "
    "Graph API product, authorize a business/creator account linked to "
    "a Facebook Page with scopes instagram_basic, "
    "instagram_content_publish, pages_read_engagement (plus "
    "instagram_manage_messages for DMs), then connect the instagram "
    "account with the user access token (env INSTAGRAM_ACCESS_TOKEN) "
    "and the IG user id in the account metadata (ig_user_id)")

#: How long a video container may take to finish processing before
#: the publish gives up — configurable per account through the
#: ``container_poll_seconds`` limit (unlimited is not meaningful
#: here: Meta expires unpublished containers, so the wait is a
#: wall-clock budget, not a cap on the work).
DEFAULT_CONTAINER_POLL_S = 120.0
_POLL_STEP_S = 5.0


class InstagramAdapter(PlatformAdapter):
    """Native Instagram publishing + comments + DMs over Graph API v18."""

    name = "instagram"
    max_chars = 2200
    supports_media = True
    supports_thread = False
    supports_reply = True  # post() replies onto a comment id
    reply_target = "comment"

    def __init__(self, http: HttpClient | None = None) -> None:
        self._http = http

    def _client(self, account: Account) -> GraphClient:
        return GraphClient(
            self._http or HttpClient(timeout=30.0), base=_API,
            token=account.resolve_token(), label=self.name)

    @staticmethod
    def _ig_user_id(account: Account, client: GraphClient) -> str:
        """The IG business account id: metadata first, API fallback."""
        for source in (account.metadata, account.limits):
            raw = str((source or {}).get("ig_user_id") or "").strip()
            if raw:
                return raw
        pages = client.get(
            "/me/accounts",
            params={"fields": "instagram_business_account{id,username}"})
        for page in pages.get("data") or []:
            ig = page.get("instagram_business_account") or {}
            if isinstance(ig, dict) and ig.get("id"):
                return str(ig["id"])
        raise SocialError(
            "instagram: no business/creator account linked to this "
            "token — personal accounts cannot use the API. "
            f"Manual step: {_MANUAL_STEP}")

    # ── publish ──────────────────────────────────────────────────

    def post(self, account: Account, content: str, **kwargs: Any) -> PostResult:
        started = time.perf_counter()
        token = account.resolve_token()
        if not token:
            return PostResult(
                platform=self.name, ok=False,
                error=("instagram: no access token — the account isn't "
                       f"connected\nManual step: {_MANUAL_STEP}"),
                error_code=ERROR_AUTH,
                seconds=time.perf_counter() - started)
        client = self._client(account)
        reply_to = str(kwargs.get("reply_to") or "")
        try:
            if reply_to:
                # A reply threads onto the comment itself.
                data = client.post(
                    f"/{reply_to}/replies", {"message": content})
                return PostResult(
                    platform=self.name, ok=True,
                    external_id=str(data.get("id") or ""),
                    seconds=time.perf_counter() - started)
            ig_id = self._ig_user_id(account, client)
            media_paths = [str(p) for p in
                           (kwargs.get("media_paths") or []) if p]
            url = next((p for p in media_paths
                        if p.lower().startswith("https://")), "")
            if not media_paths:
                return PostResult(
                    platform=self.name, ok=False,
                    error=("instagram has no text-only posts — the "
                           "Graph API publishes photos and video only; "
                           "attach a photo to publish here"),
                    error_code=ERROR_VALIDATION,
                    seconds=time.perf_counter() - started)
            if not url:
                return PostResult(
                    platform=self.name, ok=False,
                    error=("instagram publishes from a public URL — "
                           "Meta fetches the photo itself, so a local "
                           f"file ({media_paths[0]}) cannot be published "
                           "through the Graph API. Upload it somewhere "
                           "public (or publish via Postiz / the Instagram "
                           "app) and pass the https URL as the media"),
                    error_code=ERROR_MEDIA,
                    seconds=time.perf_counter() - started)
            is_video = url.lower().split("?")[0].endswith(
                (".mp4", ".mov"))
            payload: dict[str, Any] = {"caption": content}
            if is_video:
                payload["media_type"] = "VIDEO"
                payload["video_url"] = url
            else:
                payload["image_url"] = url
            data = client.post(f"/{ig_id}/media", payload)
            creation_id = str(data.get("id") or "")
            if not creation_id:
                return PostResult(
                    platform=self.name, ok=False,
                    error="instagram returned no media container id",
                    error_code=ERROR_MEDIA,
                    seconds=time.perf_counter() - started)
            if is_video:
                problem = self._wait_finished(client, creation_id, account)
                if problem:
                    return PostResult(
                        platform=self.name, ok=False, error=problem,
                        error_code=ERROR_MEDIA,
                        seconds=time.perf_counter() - started)
            published = client.post(
                f"/{ig_id}/media_publish", {"creation_id": creation_id})
            media_id = str(published.get("id") or "")
            permalink = ""
            if media_id:
                try:
                    info = client.get(
                        f"/{media_id}", params={"fields": "permalink"})
                    permalink = str(info.get("permalink") or "")
                except SocialError:
                    pass  # the post is live; the link is best-effort
            return PostResult(
                platform=self.name, ok=True, external_id=media_id,
                url=permalink, metrics={"media_attached": 1},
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
        self, client: GraphClient, creation_id: str, account: Account,
    ) -> str:
        """Poll a video container until FINISHED, or name the give-up."""
        budget = float(account.limits.get(
            "container_poll_seconds", DEFAULT_CONTAINER_POLL_S) or 0)
        deadline = time.monotonic() + max(budget, 0.0)
        while True:
            try:
                data = client.get(
                    f"/{creation_id}", params={"fields": "status_code"})
            except SocialError as exc:
                return f"instagram container status read failed: {exc}"
            status = str(data.get("status_code") or "")
            if status == "FINISHED":
                return ""
            if status in ("ERROR", "EXPIRED"):
                return (f"instagram video container {status.lower()} "
                        "while processing — the video was not published")
            if time.monotonic() >= deadline:
                return ("instagram video container still processing "
                        f"after {budget:.0f}s — the container is left "
                        "unpublished; retry the publish once Meta "
                        "finishes it")
            time.sleep(_POLL_STEP_S)

    # ── engagement read ──────────────────────────────────────────

    def read_engagement(
        self, account: Account, external_id: str,
    ) -> list[dict[str, Any]]:
        """Comments on one media item, newest first page.

        Raises on a failed read (the poll's contract): ``[]`` means
        the read succeeded and there is genuinely nothing.
        """
        token = account.resolve_token()
        if not token:
            raise SocialError(
                "instagram: no access token — the account isn't "
                f"connected\nManual step: {_MANUAL_STEP}")
        client = self._client(account)
        data = client.get(
            f"/{external_id}/comments",
            params={"fields": "id,text,username,timestamp",
                    "limit": "100"})
        own = (account.handle or "").lstrip("@").strip().lower()
        items: list[dict[str, Any]] = []
        for comment in data.get("data") or []:
            if not isinstance(comment, dict):
                continue
            comment_id = str(comment.get("id") or "")
            if not comment_id:
                continue
            username = str(comment.get("username") or "")
            if own and username.lower() == own:
                continue  # his own replies are not engagement
            items.append({
                "item_id": comment_id,
                "author": username,
                "text": str(comment.get("text") or ""),
                "kind": "comment",
                "created_at": parse_ts(comment.get("timestamp")),
            })
        return items

    # ── metrics ──────────────────────────────────────────────────

    def metrics(self, account: Account, external_id: str) -> dict[str, Any]:
        """Real counts + insights, best-effort like X's: any failure
        returns ``{}`` so the measurement spine counts the row
        ``empty`` and never overwrites stored data."""
        token = account.resolve_token()
        if not token or not external_id:
            return {}
        client = self._client(account)
        out: dict[str, Any] = {}
        try:
            info = client.get(
                f"/{external_id}",
                params={"fields": "like_count,comments_count"})
            for src, dst in (("like_count", "likes"),
                             ("comments_count", "comments")):
                val = info.get(src)
                if isinstance(val, (int, float)):
                    out[dst] = val
        except Exception:  # noqa: BLE001 - metrics are best-effort
            return {}
        try:
            insights = client.get(
                f"/{external_id}/insights",
                params={"metric": "reach,shares,saved"})
            for row in insights.get("data") or []:
                if not isinstance(row, dict):
                    continue
                values = row.get("values") or []
                val = values[0].get("value") if values else None
                if isinstance(val, (int, float)):
                    out[str(row.get("name") or "")] = val
        except Exception:  # noqa: BLE001 - insights are a bonus
            pass
        return out

    # ── direct messages ──────────────────────────────────────────

    def read_direct_messages(
        self, account: Account,
    ) -> list[dict[str, Any]]:
        """Latest messages across the account's conversations.

        Each item carries ``dm_conversation_id`` (the conversation
        the message belongs to) — the poll stores it as the item's
        ``post_external_id`` so a reply draft knows where to send.
        Raises when the read fails (missing
        ``instagram_manage_messages`` scope reads as a failure by
        name, never as an empty inbox).
        """
        token = account.resolve_token()
        if not token:
            raise SocialError(
                "instagram: no access token — the account isn't "
                f"connected\nManual step: {_MANUAL_STEP}")
        client = self._client(account)
        ig_id = self._ig_user_id(account, client)
        limit = int(account.limits.get("dm_conversations", 25) or 25)
        data = client.get(
            f"/{ig_id}/conversations",
            params={"fields": "participants,messages.limit(10)"
                              "{message,from,created_time}",
                    "limit": str(max(1, limit))})
        items: list[dict[str, Any]] = []
        for conv in data.get("data") or []:
            if not isinstance(conv, dict):
                continue
            conv_id = str(conv.get("id") or "")
            messages = (conv.get("messages") or {}).get("data") or []
            for message in messages:
                if not isinstance(message, dict):
                    continue
                message_id = str(message.get("id") or "")
                text = str(message.get("message") or "")
                if not message_id or not text:
                    continue
                sender = message.get("from") or {}
                if str(sender.get("id") or "") == ig_id:
                    continue  # his own sent messages are not inbound
                items.append({
                    "item_id": message_id,
                    "author": str(sender.get("username") or ""),
                    "text": text,
                    "kind": "dm",
                    "created_at": parse_ts(message.get("created_time")),
                    "dm_conversation_id": conv_id,
                })
        return items

    def send_direct_message(
        self, account: Account, conversation_id: str, text: str,
    ) -> PostResult:
        """Send a DM into a conversation (owner-approved reply only).

        The recipient is re-derived from the conversation's
        participants at send time — the other side, never the
        business account itself.
        """
        started = time.perf_counter()
        token = account.resolve_token()
        if not token:
            return PostResult(
                platform=self.name, ok=False,
                error=("instagram: no access token — the account isn't "
                       f"connected\nManual step: {_MANUAL_STEP}"),
                error_code=ERROR_AUTH,
                seconds=time.perf_counter() - started)
        client = self._client(account)
        try:
            ig_id = self._ig_user_id(account, client)
            conv = client.get(
                f"/{conversation_id}", params={"fields": "participants"})
            recipient = ""
            for person in (conv.get("participants") or {}).get("data") or []:
                pid = str(person.get("id") or "")
                if pid and pid != ig_id:
                    recipient = pid
                    break
            if not recipient:
                return PostResult(
                    platform=self.name, ok=False,
                    error=("instagram DM send failed: the conversation "
                           "has no other participant to reply to"),
                    seconds=time.perf_counter() - started)
            data = client.post(
                f"/{ig_id}/messages",
                {"recipient": {"id": recipient},
                 "message": {"text": text}})
            return PostResult(
                platform=self.name, ok=True,
                external_id=str(data.get("message_id") or ""),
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

    def health(self, account: Account) -> bool:
        if not account.resolve_token():
            return False
        try:
            self._client(account).get("/me", params={"fields": "id"})
            return True
        except Exception:  # noqa: BLE001 - unreachable is not healthy
            return False
