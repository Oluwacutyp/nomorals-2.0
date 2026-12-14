"""Shared Meta Graph API transport for the Facebook/Instagram adapters.

Instagram and Facebook both speak the same Graph API (``graph.facebook.com``)
with the same auth shape (a user/Page access token as the ``access_token``
query parameter) and the same error envelope (``{"error": {"message",
"code"}}``). One client here, so the two adapters never drift apart —
and so the access token never reaches a log line: it rides the query
params, and error strings carry the path and the platform's own message
only.

Threads is a different API (``graph.threads.net``, Bearer auth) and has
its own transport in :mod:`threads`.
"""

from __future__ import annotations

import datetime
from typing import Any

from ...core.http import HttpClient
from ..base import SocialError

__all__ = ["GraphClient", "parse_ts"]


def parse_ts(raw: Any) -> float:
    """ISO-8601 → epoch float; 0.0 when the platform gave nothing."""
    if not raw:
        return 0.0
    try:
        return datetime.datetime.fromisoformat(
            str(raw).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return 0.0


class GraphClient:
    """One Graph API call site for a Meta access token.

    ``label`` names the platform in errors (``"instagram"``,
    ``"facebook"``). Raises :class:`SocialError` on any failed call —
    the engagement poll records failures by name, and a dead read must
    never read as an empty thread.
    """

    def __init__(
        self, http: HttpClient, *, base: str, token: str, label: str,
    ) -> None:
        self._http = http
        self._base = base.rstrip("/")
        self._token = token
        self.label = label

    def _params(self, extra: dict[str, Any] | None) -> dict[str, Any]:
        merged = dict(extra or {})
        merged["access_token"] = self._token
        return merged

    def get(
        self, path: str, params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resp = self._http.get(
            f"{self._base}{path}", params=self._params(params))
        return self._parse(resp, "GET", path)

    def post(
        self, path: str, payload: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resp = self._http.post_json(
            f"{self._base}{path}", payload or {},
            params=self._params(params))
        return self._parse(resp, "POST", path)

    def _parse(self, resp: Any, method: str, path: str) -> dict[str, Any]:
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001 - invalid JSON is an error
            body = {}
        if not isinstance(body, dict):
            body = {}
        if not resp.ok or body.get("error"):
            detail = _error_detail(body, resp)
            raise SocialError(
                f"{self.label} {method} {path} failed "
                f"({resp.status}): {detail}")
        return body


def _error_detail(body: dict[str, Any], resp: Any) -> str:
    """The platform's own message, or the raw body head."""
    err = body.get("error")
    if isinstance(err, dict):
        message = str(err.get("message") or "")[:300]
        if message:
            return message
    try:
        text = resp.text or ""
    except Exception:  # noqa: BLE001
        text = ""
    return text[:300] or f"HTTP {resp.status}"
