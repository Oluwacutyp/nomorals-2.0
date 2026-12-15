"""Mastodon adapter — the official REST API.

Mastodon is the reference adapter here: it is federated, self-hostable, and its
API is stable and well documented. Most other ActivityPub servers accept the same
endpoints, so this doubles as the template for them.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ...core.http import HttpClient
from ...core.limits import register_cap, take
from ...core.logging_setup import get_logger
from ..base import ERROR_MEDIA, Account, PlatformAdapter, PostResult

__all__ = ["Adapter"]

_log = get_logger(__name__)

#: Attachments per status — the platform's own ceiling. Media
#: offered beyond it is not attached; the publish layer records
#: the shortfall from this adapter's ``media_attached`` report.
#: Registered cap (slice 25); 0 = attach everything offered
#: (the server rejects the status past its own ceiling).
MAX_ATTACHMENTS = register_cap(
    "NM_SOCIAL_MASTODON_MAX_ATTACHMENTS", 4, area="social",
    what="most media attachments on one Mastodon status (0 = unlimited)",
    protective=True,
)


class Adapter(PlatformAdapter):
    name = "mastodon"
    max_chars = 500
    supports_media = True
    supports_thread = True
    supports_reply = True  # post() threads in_reply_to_id (see below)

    def __init__(self, *, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def _client(self, account: Account) -> HttpClient:
        token = account.resolve_token()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return HttpClient(timeout=self.timeout, headers=headers)

    def _base(self, account: Account) -> str:
        """Instance URL, from limits or derived from the handle's domain."""
        base = account.limits.get("base_url") or ""
        if base:
            return str(base).rstrip("/")
        domain = account.handle.split("@")[-1] if "@" in account.handle else ""
        if not domain:
            raise ValueError(f"cannot derive a Mastodon instance for {account.handle!r}")
        return f"https://{domain}"

    def _upload_media(
        self, account: Account, paths: Sequence[str]
    ) -> tuple[list[str], str]:
        """Upload files to the instance → (media_ids, problem).

        The status endpoint takes ids, not files: each path goes
        through ``POST /api/v1/media`` first. A failed upload is a
        problem string, never a partial silent drop — the caller
        fails the post rather than sending it text-only.
        """
        base = self._base(account)
        client = self._client(account)
        ids: list[str] = []
        for path in paths:
            name = Path(str(path)).name
            try:
                response = client.post_multipart(
                    f"{base}/api/v1/media", files=[("file", str(path), "")])
            except Exception as exc:  # noqa: BLE001 - transport → words
                return [], f"mastodon media upload failed for {name}: {exc}"
            if not response.ok:
                return [], (
                    f"mastodon media upload failed for {name} "
                    f"({response.status}): {response.text[:200]}")
            try:
                data = json.loads(response.text or "{}")
            except json.JSONDecodeError:
                data = {}
            media_id = str(data.get("id") or "")
            if not media_id:
                return [], (f"mastodon media upload for {name} "
                            "returned no media id")
            ids.append(media_id)
        return ids, ""

    def post(self, account: Account, content: str, **kwargs: Any) -> PostResult:
        started = time.perf_counter()
        base = self._base(account)
        client = self._client(account)
        payload: dict[str, Any] = {"status": content, "visibility": account.limits.get("visibility", "public")}
        reply_to = kwargs.get("reply_to") or ""
        if reply_to:
            payload["in_reply_to_id"] = reply_to
        media_ids = list(kwargs.get("media_ids") or [])
        media_paths = [str(p) for p in (kwargs.get("media_paths") or []) if p]
        if media_paths and not media_ids:
            uploaded, problem = self._upload_media(
                account, take(media_paths, MAX_ATTACHMENTS))
            if problem:
                return PostResult(
                    platform=self.name, ok=False, error=problem,
                    error_code=ERROR_MEDIA,
                    seconds=time.perf_counter() - started)
            media_ids = uploaded
        if media_ids:
            payload["media_ids[]"] = media_ids
        media_metrics = (
            {"media_attached": len(media_ids)}
            if media_ids or media_paths else {})

        try:
            response = client.post_json(f"{base}/api/v1/statuses", payload)
        except Exception as exc:  # noqa: BLE001 - network errors are results
            return PostResult(platform=self.name, ok=False, error=str(exc),
                              seconds=time.perf_counter() - started)

        if not response.ok:
            return PostResult(
                platform=self.name, ok=False, error=response.text[:300],
                status_code=response.status, seconds=time.perf_counter() - started,
                rate_limit_remaining=_int_header(response.headers, "x-ratelimit-remaining"),
                rate_limit_reset=_parse_reset(response.headers.get("x-ratelimit-reset", "")),
            )
        try:
            data = json.loads(response.text or "{}")
        except json.JSONDecodeError:
            data = {}
        return PostResult(
            platform=self.name, ok=True, external_id=str(data.get("id", "")),
            url=str(data.get("url", "")), status_code=response.status,
            seconds=time.perf_counter() - started,
            rate_limit_remaining=_int_header(response.headers, "x-ratelimit-remaining"),
            metrics=media_metrics,
        )

    def delete(self, account: Account, external_id: str) -> PostResult:
        started = time.perf_counter()
        try:
            response = self._client(account).request(
                "DELETE", f"{self._base(account)}/api/v1/statuses/{external_id}"
            )
        except Exception as exc:  # noqa: BLE001
            return PostResult(platform=self.name, ok=False, error=str(exc))
        return PostResult(
            platform=self.name, ok=response.ok, external_id=external_id,
            status_code=response.status, error="" if response.ok else response.text[:300],
            seconds=time.perf_counter() - started,
        )

    def read_engagement(
        self, account: Account, external_id: str
    ) -> list[dict[str, Any]]:
        """Replies to one post, via the status context endpoint.

        ``GET /api/v1/statuses/{id}/context`` returns the post's
        descendants — every reply in its thread, each carrying its
        author and its own id. The owner's own follow-ups in the
        thread are his, not engagement, and are skipped. Unlike
        :meth:`metrics` (best-effort counts), a failed read RAISES:
        the engagement poll must record the failure, never read it
        as an empty thread.
        """
        from ..base import SocialError

        base = self._base(account)
        response = self._client(account).get(
            f"{base}/api/v1/statuses/{external_id}/context")
        if not response.ok:
            raise SocialError(
                f"mastodon engagement read failed for post "
                f"{external_id}: HTTP {response.status} "
                f"{(response.text or '')[:200]}")
        try:
            data = json.loads(response.text or "{}")
        except json.JSONDecodeError as exc:
            raise SocialError(
                f"mastodon engagement read for post {external_id} "
                f"returned unparseable JSON") from exc
        own = (account.handle or "").split("@")[0].strip().lower()
        items: list[dict[str, Any]] = []
        for status in data.get("descendants") or []:
            if not isinstance(status, dict):
                continue
            acct = status.get("account") or {}
            author_acct = str(acct.get("acct") or "")
            if own and author_acct.split("@")[0].lower() == own:
                continue  # his own thread follow-ups are not engagement
            items.append({
                "item_id": str(status.get("id") or ""),
                "author": str(acct.get("display_name") or author_acct),
                "text": _plain_text(str(status.get("content") or "")),
                "kind": "reply",
                "created_at": _parse_reset(
                    str(status.get("created_at") or "")) or 0.0,
            })
        return [i for i in items if i["item_id"]]

    def metrics(self, account: Account, external_id: str) -> dict[str, Any]:
        try:
            response = self._client(account).get(
                f"{self._base(account)}/api/v1/statuses/{external_id}"
            )
            data = json.loads(response.text or "{}") if response.ok else {}
        except Exception:  # noqa: BLE001 - metrics are best-effort
            return {}
        return {
            "reblogs": int(data.get("reblogs_count") or 0),
            "favourites": int(data.get("favourites_count") or 0),
            "replies": int(data.get("replies_count") or 0),
        }

    def health(self, account: Account) -> bool:
        if not account.resolve_token():
            return False
        try:
            response = self._client(account).get(f"{self._base(account)}/api/v1/accounts/verify_credentials")
            return response.ok
        except Exception:  # noqa: BLE001 - unreachable is not healthy
            return False


def _plain_text(html_text: str) -> str:
    """Mastodon status content is HTML; engagement items are text."""
    import html as _html
    import re as _re

    text = _re.sub(r"<br\s*/?>", "\n", html_text or "")
    text = _re.sub(r"</p>\s*<p>", "\n\n", text)
    text = _re.sub(r"<[^>]+>", "", text)
    return " ".join(_html.unescape(text).split())


def _int_header(headers: dict[str, str], name: str) -> int | None:
    raw = headers.get(name) or headers.get(name.upper())
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_reset(raw: str) -> float | None:
    """Mastodon sends an ISO-8601 reset time; turn it into an epoch float."""
    if not raw:
        return None
    try:
        import datetime

        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
