"""Facebook adapter — the native Graph API (v18), beside Postiz.

A clothes shop's Facebook Page, driven directly: text posts, photo
posts (single or multi-photo), comment reads, comment replies, post
counts, and Page conversations (DMs). Same transport as the Instagram
adapter (:mod:`_meta` — one Graph client, one error shape).

Hard boundaries, stated honestly:

* this posts as a PAGE, with a Page access token — a personal profile
  cannot post through the Graph API this way;
* photos publish from PUBLIC https URLs (Meta fetches the media
  itself) — a local file path fails naming the manual step, exactly
  like Instagram;
* a reply threads onto the COMMENT (``POST /{comment-id}/comments``),
  so ``reply_target`` is ``"comment"`` — the draft loop hands the
  adapter the comment's id, not the post's;
* DMs are Page conversations (``/{page-id}/conversations``) and send
  through ``/{page-id}/messages`` — both need the ``pages_messaging``
  scope on top of the publish scopes.
"""

from __future__ import annotations

import time
from typing import Any

from ...core.http import HttpClient
from ..base import (
    ERROR_AUTH,
    ERROR_MEDIA,
    Account,
    PlatformAdapter,
    PostResult,
    SocialError,
    classify_http_error,
)
from ._meta import GraphClient, parse_ts

__all__ = ["FacebookAdapter"]

_API = "https://graph.facebook.com/v18.0"

_MANUAL_STEP = (
    "create a Meta app at developers.facebook.com, add a Facebook Page "
    "with scopes pages_manage_posts, pages_read_engagement (plus "
    "pages_messaging for DMs), take the Page access token, then connect "
    "the facebook account with that token (env FACEBOOK_PAGE_TOKEN) "
    "and the Page id in the account metadata (page_id)")


class FacebookAdapter(PlatformAdapter):
    """Native Facebook Page publishing + comments + DMs over Graph API v18."""

    name = "facebook"
    max_chars = 63206  # the platform's own post ceiling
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
    def _page_id(account: Account, client: GraphClient) -> str:
        """The Page id: metadata first, API fallback."""
        for source in (account.metadata, account.limits):
            raw = str((source or {}).get("page_id") or "").strip()
            if raw:
                return raw
        pages = client.get("/me/accounts", params={"fields": "id,name"})
        data = pages.get("data") or []
        if data and isinstance(data[0], dict) and data[0].get("id"):
            return str(data[0]["id"])
        raise SocialError(
            "facebook: no Page behind this token — it is not a Page "
            "access token, or the app has no Page. "
            f"Manual step: {_MANUAL_STEP}")

    # ── publish ──────────────────────────────────────────────────

    def post(self, account: Account, content: str, **kwargs: Any) -> PostResult:
        started = time.perf_counter()
        token = account.resolve_token()
        if not token:
            return PostResult(
                platform=self.name, ok=False,
                error=("facebook: no Page access token — the account "
                       f"isn't connected\nManual step: {_MANUAL_STEP}"),
                error_code=ERROR_AUTH,
                seconds=time.perf_counter() - started)
        client = self._client(account)
        reply_to = str(kwargs.get("reply_to") or "")
        try:
            if reply_to:
                # A reply threads onto the comment itself.
                data = client.post(
                    f"/{reply_to}/comments", {"message": content})
                return PostResult(
                    platform=self.name, ok=True,
                    external_id=str(data.get("id") or ""),
                    seconds=time.perf_counter() - started)
            page_id = self._page_id(account, client)
            media_paths = [str(p) for p in
                           (kwargs.get("media_paths") or []) if p]
            urls = [p for p in media_paths
                    if p.lower().startswith("https://")]
            if media_paths and not urls:
                return PostResult(
                    platform=self.name, ok=False,
                    error=("facebook publishes photos from a public "
                           "URL — Meta fetches the photo itself, so a "
                           f"local file ({media_paths[0]}) cannot be "
                           "published through the Graph API. Upload it "
                           "somewhere public (or publish via Postiz / "
                           "the Facebook app) and pass the https URL as "
                           "the media"),
                    error_code=ERROR_MEDIA,
                    seconds=time.perf_counter() - started)
            if not urls:
                data = client.post(
                    f"/{page_id}/feed", {"message": content})
                return PostResult(
                    platform=self.name, ok=True,
                    external_id=str(data.get("id") or ""),
                    url=_post_url(str(data.get("id") or "")),
                    seconds=time.perf_counter() - started)
            if len(urls) == 1:
                data = client.post(
                    f"/{page_id}/photos",
                    {"url": urls[0], "caption": content})
                return PostResult(
                    platform=self.name, ok=True,
                    external_id=str(data.get("id") or ""),
                    url=_post_url(str(data.get("id") or "")),
                    metrics={"media_attached": 1},
                    seconds=time.perf_counter() - started)
            # Multi-photo: unpublished uploads first, then one feed
            # post carrying them — a failed upload fails the post
            # rather than sending it text-only (the Mastodon rule).
            attached: list[dict[str, str]] = []
            for url in urls:
                up = client.post(
                    f"/{page_id}/photos",
                    {"url": url, "published": False})
                photo_id = str(up.get("id") or "")
                if not photo_id:
                    return PostResult(
                        platform=self.name, ok=False,
                        error=("facebook photo upload for "
                               f"{url} returned no photo id — nothing "
                               "was posted"),
                        error_code=ERROR_MEDIA,
                        seconds=time.perf_counter() - started)
                attached.append({"media_fbid": photo_id})
            data = client.post(
                f"/{page_id}/feed",
                {"message": content, "attached_media": attached})
            return PostResult(
                platform=self.name, ok=True,
                external_id=str(data.get("id") or ""),
                url=_post_url(str(data.get("id") or "")),
                metrics={"media_attached": len(attached)},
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

    # ── engagement read ──────────────────────────────────────────

    def read_engagement(
        self, account: Account, external_id: str,
    ) -> list[dict[str, Any]]:
        """Comments on one Page post, first page.

        Raises on a failed read (the poll's contract): ``[]`` means
        the read succeeded and there is genuinely nothing.
        """
        token = account.resolve_token()
        if not token:
            raise SocialError(
                "facebook: no Page access token — the account isn't "
                f"connected\nManual step: {_MANUAL_STEP}")
        client = self._client(account)
        data = client.get(
            f"/{external_id}/comments",
            params={"fields": "id,message,from{name},created_time",
                    "limit": "100"})
        own = (account.handle or "").strip().lower()
        items: list[dict[str, Any]] = []
        for comment in data.get("data") or []:
            if not isinstance(comment, dict):
                continue
            comment_id = str(comment.get("id") or "")
            if not comment_id:
                continue
            author = str((comment.get("from") or {}).get("name") or "")
            if own and author.lower() == own:
                continue  # his own replies are not engagement
            items.append({
                "item_id": comment_id,
                "author": author,
                "text": str(comment.get("message") or ""),
                "kind": "comment",
                "created_at": parse_ts(comment.get("created_time")),
            })
        return items

    # ── metrics ──────────────────────────────────────────────────

    def metrics(self, account: Account, external_id: str) -> dict[str, Any]:
        """Real counts, best-effort like X's: any failure returns
        ``{}`` so the measurement spine counts the row ``empty``
        and never overwrites stored data."""
        token = account.resolve_token()
        if not token or not external_id:
            return {}
        try:
            info = self._client(account).get(
                f"/{external_id}",
                params={"fields": "likes.summary(true),"
                                  "comments.summary(true),shares"})
        except Exception:  # noqa: BLE001 - metrics are best-effort
            return {}
        out: dict[str, Any] = {}
        likes = (info.get("likes") or {}).get("summary") or {}
        comments = (info.get("comments") or {}).get("summary") or {}
        shares = info.get("shares") or {}
        for val, key in ((likes.get("total_count"), "likes"),
                         (comments.get("total_count"), "comments"),
                         (shares.get("count"), "shares")):
            if isinstance(val, (int, float)):
                out[key] = val
        return out

    # ── direct messages ──────────────────────────────────────────

    def read_direct_messages(
        self, account: Account,
    ) -> list[dict[str, Any]]:
        """Latest messages across the Page's conversations.

        Each item carries ``dm_conversation_id`` — the poll stores
        it as the item's ``post_external_id`` so a reply draft
        knows where to send. Raises when the read fails (missing
        ``pages_messaging`` scope reads as a failure by name,
        never as an empty inbox).
        """
        token = account.resolve_token()
        if not token:
            raise SocialError(
                "facebook: no Page access token — the account isn't "
                f"connected\nManual step: {_MANUAL_STEP}")
        client = self._client(account)
        page_id = self._page_id(account, client)
        limit = int(account.limits.get("dm_conversations", 25) or 25)
        data = client.get(
            f"/{page_id}/conversations",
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
                if str(sender.get("id") or "") == page_id:
                    continue  # the Page's own sent messages are not inbound
                items.append({
                    "item_id": message_id,
                    "author": str(sender.get("name") or ""),
                    "text": text,
                    "kind": "dm",
                    "created_at": parse_ts(message.get("created_time")),
                    "dm_conversation_id": conv_id,
                })
        return items

    def send_direct_message(
        self, account: Account, conversation_id: str, text: str,
    ) -> PostResult:
        """Send a DM into a Page conversation (owner-approved reply
        only). The recipient is re-derived from the conversation's
        participants at send time — the other side, never the Page
        itself."""
        started = time.perf_counter()
        token = account.resolve_token()
        if not token:
            return PostResult(
                platform=self.name, ok=False,
                error=("facebook: no Page access token — the account "
                       f"isn't connected\nManual step: {_MANUAL_STEP}"),
                error_code=ERROR_AUTH,
                seconds=time.perf_counter() - started)
        client = self._client(account)
        try:
            page_id = self._page_id(account, client)
            conv = client.get(
                f"/{conversation_id}", params={"fields": "participants"})
            recipient = ""
            for person in (conv.get("participants") or {}).get("data") or []:
                pid = str(person.get("id") or "")
                if pid and pid != page_id:
                    recipient = pid
                    break
            if not recipient:
                return PostResult(
                    platform=self.name, ok=False,
                    error=("facebook DM send failed: the conversation "
                           "has no other participant to reply to"),
                    seconds=time.perf_counter() - started)
            data = client.post(
                f"/{page_id}/messages",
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


def _post_url(post_id: str) -> str:
    """A facebook.com link for a post/photo id, when there is one."""
    if not post_id:
        return ""
    # Post ids arrive as "<page_id>_<post_id>"; the plain id is the
    # part after the underscore, and either form opens on facebook.com.
    return f"https://www.facebook.com/{post_id}"
