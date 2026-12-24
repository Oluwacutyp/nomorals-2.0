"""MCP OAuth authorization (spec: authorization, 2025-03-26+).

The flow a hosted MCP server (Graphify and friends) expects:
401 + ``WWW-Authenticate: Bearer resource_metadata="..."`` →
protected-resource metadata → authorization server metadata →
dynamic client registration (when offered) → authorization code
with PKCE (S256) via the operator's browser + a localhost callback
→ token exchange → Bearer on every request, refresh on expiry.

Tokens persist in ``$NM_HOME/mcp_oauth.json`` (0600), keyed by
server URL. Nothing here runs unless the server's ``oauth`` mode is
"auto" — the operator opts in per server or globally (mcp.oauth).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from ..core.http import http_urlopen
from ..core.logging_setup import get_logger

_log = get_logger(__name__)


class MCPOAuthError(Exception):
    pass


def _get_json(url: str, timeout: float = 30.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url, headers={"Accept": "application/json"}, method="GET")
    with http_urlopen(req, timeout=timeout, allow_private_ips=True) as resp:
        body = resp.read()
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise MCPOAuthError(f"{url} did not return a JSON object")
    return data


def _post_form(url: str, form: dict[str, str],
               timeout: float = 30.0) -> dict[str, Any]:
    raw = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url, data=raw, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "Accept": "application/json"})
    with http_urlopen(req, timeout=timeout, allow_private_ips=True) as resp:
        body = resp.read()
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise MCPOAuthError(f"{url} did not return a JSON object")
    return data


def _post_json(url: str, payload: dict[str, Any],
               timeout: float = 30.0) -> dict[str, Any]:
    raw = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=raw, method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"})
    with http_urlopen(req, timeout=timeout, allow_private_ips=True) as resp:
        body = resp.read()
    data = json.loads(body.decode("utf-8")) if body.strip() else {}
    if not isinstance(data, dict):
        raise MCPOAuthError(f"{url} did not return a JSON object")
    return data


class TokenStore:
    """Persisted OAuth tokens, keyed by MCP server URL."""

    def __init__(self, home: str | Path | None = None) -> None:
        base = Path(home) if home else Path(
            os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals"))
        self.path = base / "mcp_oauth.json"
        self._lock = threading.Lock()

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def get(self, url: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._load().get(url)
            return dict(entry) if isinstance(entry, dict) else None

    def put(self, url: str, entry: dict[str, Any]) -> None:
        with self._lock:
            data = self._load()
            data[url] = entry
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            with _suppress():
                os.chmod(tmp, 0o600)
            tmp.replace(self.path)
            with _suppress():
                os.chmod(self.path, 0o600)

    def delete(self, url: str) -> None:
        with self._lock:
            data = self._load()
            if data.pop(url, None) is not None:
                self.path.write_text(json.dumps(data, indent=2),
                                     encoding="utf-8")


class _suppress:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: Any) -> bool:
        return True


def discover(resource_metadata_url: str | None,
             server_url: str) -> tuple[str, dict[str, Any]]:
    """(authorization_server_issuer, AS metadata) for an MCP server."""
    prm: dict[str, Any] = {}
    candidates = []
    if resource_metadata_url:
        candidates.append(resource_metadata_url)
    parsed = urllib.parse.urlparse(server_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    candidates.append(
        f"{origin}/.well-known/oauth-protected-resource{parsed.path}")
    candidates.append(f"{origin}/.well-known/oauth-protected-resource")
    for url in candidates:
        try:
            prm = _get_json(url)
            break
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp oauth: PRM %s failed: %s", url, exc)
    issuers = prm.get("authorization_servers") or [origin]
    issuer = str(issuers[0]).rstrip("/")
    metadata = None
    for url in (f"{issuer}/.well-known/oauth-authorization-server",
                f"{issuer}/.well-known/openid-configuration"):
        try:
            metadata = _get_json(url)
            break
        except Exception as exc:  # noqa: BLE001
            _log.debug("mcp oauth: AS metadata %s failed: %s", url, exc)
    if metadata is None:
        raise MCPOAuthError(
            f"no authorization server metadata at {issuer}")
    return issuer, metadata


def _pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(
        secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class _CallbackHandler(BaseHTTPRequestHandler):
    result: dict[str, str] = {}

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        query = {k: v[0] for k, v in
                 urllib.parse.parse_qs(parsed.query).items()}
        _CallbackHandler.result = query
        body = (b"<html><body><h2>Devon MCP sign-in complete.</h2>"
                b"You can close this tab.</body></html>")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


def authorize(server_url: str, *, resource_metadata_url: str | None = None,
              store: TokenStore | None = None,
              timeout_s: float = 300.0,
              open_browser: bool = True) -> dict[str, Any]:
    """Run the full authorization-code + PKCE flow. Returns the
    stored token entry. Blocks until the browser callback lands."""
    store = store or TokenStore()
    issuer, metadata = discover(resource_metadata_url, server_url)
    auth_endpoint = metadata.get("authorization_endpoint")
    token_endpoint = metadata.get("token_endpoint")
    if not auth_endpoint or not token_endpoint:
        raise MCPOAuthError(
            f"authorization server {issuer} lacks endpoints")
    # Callback listener first so the redirect URI is exact.
    _CallbackHandler.result = {}
    httpd = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = httpd.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        client_id = ""
        registration = metadata.get("registration_endpoint")
        existing = store.get(server_url) or {}
        if existing.get("client_id"):
            client_id = str(existing["client_id"])
        elif registration:
            registered = _post_json(str(registration), {
                "client_name": "Devon (NoMorals 2.0)",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            })
            client_id = str(registered.get("client_id") or "")
        if not client_id:
            raise MCPOAuthError(
                f"{issuer} offers no dynamic registration and no "
                f"client_id is stored; register Devon there first")
        verifier, challenge = _pkce()
        state = secrets.token_urlsafe(16)
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "resource": server_url,
        }
        scopes = metadata.get("scopes_supported") or []
        if scopes:
            params["scope"] = " ".join(str(s) for s in scopes)
        auth_url = str(auth_endpoint) + "?" + urllib.parse.urlencode(params)
        _log.info("mcp oauth: sign in for %s at %s", server_url, auth_url)
        print(f"MCP sign-in for {server_url}:\n{auth_url}")
        if open_browser:
            with _suppress():
                webbrowser.open(auth_url)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if _CallbackHandler.result:
                break
            time.sleep(0.2)
        result = _CallbackHandler.result
        if not result:
            raise MCPOAuthError(
                f"no sign-in callback within {timeout_s:g}s")
        if result.get("state") != state:
            raise MCPOAuthError("sign-in state mismatch (possible CSRF)")
        if result.get("error"):
            raise MCPOAuthError(
                f"sign-in refused: {result.get('error')} "
                f"{result.get('error_description', '')}")
        code = result.get("code")
        if not code:
            raise MCPOAuthError("sign-in callback carried no code")
        token = _post_form(str(token_endpoint), {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": server_url,
        })
    finally:
        httpd.shutdown()
        httpd.server_close()
    entry = _token_entry(token, issuer=issuer, client_id=client_id,
                         token_endpoint=str(token_endpoint))
    store.put(server_url, entry)
    return entry


def _token_entry(token: dict[str, Any], *, issuer: str, client_id: str,
                 token_endpoint: str) -> dict[str, Any]:
    if not token.get("access_token"):
        raise MCPOAuthError(f"token endpoint returned no access_token: "
                            f"{str(token)[:200]}")
    expires_in = float(token.get("expires_in") or 3600)
    return {
        "access_token": str(token["access_token"]),
        "refresh_token": str(token.get("refresh_token") or ""),
        "expires_at": time.time() + expires_in,
        "issuer": issuer,
        "client_id": client_id,
        "token_endpoint": token_endpoint,
    }


def refresh(server_url: str, entry: dict[str, Any],
            store: TokenStore) -> dict[str, Any] | None:
    if not entry.get("refresh_token") or not entry.get("token_endpoint"):
        return None
    try:
        token = _post_form(str(entry["token_endpoint"]), {
            "grant_type": "refresh_token",
            "refresh_token": str(entry["refresh_token"]),
            "client_id": str(entry.get("client_id") or ""),
            "resource": server_url,
        })
    except Exception as exc:  # noqa: BLE001
        _log.warning("mcp oauth: refresh for %s failed: %s",
                     server_url, exc)
        return None
    if not token.get("refresh_token"):
        token["refresh_token"] = entry["refresh_token"]
    new_entry = _token_entry(
        token, issuer=str(entry.get("issuer") or ""),
        client_id=str(entry.get("client_id") or ""),
        token_endpoint=str(entry["token_endpoint"]))
    store.put(server_url, new_entry)
    return new_entry


def bearer_token(server_url: str, *, store: TokenStore | None = None,
                 resource_metadata_url: str | None = None,
                 timeout_s: float = 300.0,
                 allow_flow: bool = True) -> str | None:
    """A usable access token: stored → refreshed → full flow."""
    store = store or TokenStore()
    entry = store.get(server_url)
    if entry and float(entry.get("expires_at") or 0) > time.time() + 30:
        return str(entry["access_token"])
    if entry:
        refreshed = refresh(server_url, entry, store)
        if refreshed:
            return str(refreshed["access_token"])
    if not allow_flow:
        return None
    entry = authorize(server_url,
                      resource_metadata_url=resource_metadata_url,
                      store=store, timeout_s=timeout_s)
    return str(entry["access_token"])
