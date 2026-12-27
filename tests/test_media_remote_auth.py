"""Media remote-render token auth — NM_MEDIA_REMOTE_TOKEN.

Shared secret for POST /gpu/imggen: unset is closed by default
(tokenless loopback trust only via explicit
NM_MEDIA_REMOTE_TRUSTED_LOOPBACK=1); set (16+ chars, same value
both boxes) requires a
matching bearer token, verified constant-time before validation or
render; configured-but-weak fails closed. Token never echoed.
"""

from __future__ import annotations

import base64
import os
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from nomorals.media.imggen import ImgGenError
from nomorals.media.imggen import remote as remote_mod
from nomorals.media.imggen.remote import (
    REMOTE_TOKEN_ENV,
    REMOTE_TRUSTED_ENV,
    remote_auth_headers,
    remote_generate,
    verify_remote_authorization,
)

TOKEN = "test-remote-token-0123456789"
PNG = b"\x89PNG\r\n\x1a\n" + b"fake"


def _env(value: str | None,
         trusted: str | None = None) -> Any:
    env = dict(os.environ)
    if value is None:
        env.pop(REMOTE_TOKEN_ENV, None)
    else:
        env[REMOTE_TOKEN_ENV] = value
    if trusted is None:
        env.pop(REMOTE_TRUSTED_ENV, None)
    else:
        env[REMOTE_TRUSTED_ENV] = trusted
    return patch.dict(os.environ, env, clear=True)


class VerifyTests(unittest.TestCase):
    def test_unset_default_closed(self) -> None:
        with _env(None):
            self.assertEqual(
                verify_remote_authorization(""), "unconfigured")
            self.assertEqual(
                verify_remote_authorization(None), "unconfigured")
            with self.assertRaises(ImgGenError):
                remote_auth_headers()

    def test_explicit_trusted_opt_in_ok(self) -> None:
        for trusted in ("1", "true", "TRUE", "yes", "on"):
            with _env(None, trusted=trusted):
                self.assertEqual(
                    verify_remote_authorization(""), "ok", trusted)
                self.assertEqual(remote_auth_headers(), {})

    def test_trusted_garbage_is_not_opt_in(self) -> None:
        for trusted in ("", "0", "false", "no", "off", "maybe"):
            with _env(None, trusted=trusted):
                self.assertEqual(
                    verify_remote_authorization(""),
                    "unconfigured", trusted)

    def test_trusted_never_bypasses_configured_token(self) -> None:
        with _env(TOKEN, trusted="1"):
            self.assertEqual(
                verify_remote_authorization(""), "unauthorized")
            self.assertEqual(
                verify_remote_authorization(f"Bearer {TOKEN}"), "ok")
        with _env("short", trusted="1"):
            self.assertEqual(
                verify_remote_authorization("Bearer short"),
                "misconfigured")

    def test_matching_bearer_ok_case_insensitive_scheme(self) -> None:
        with _env(TOKEN):
            self.assertEqual(
                verify_remote_authorization(f"Bearer {TOKEN}"), "ok")
            self.assertEqual(
                verify_remote_authorization(f"bearer {TOKEN}"), "ok")

    def test_missing_or_wrong_unauthorized(self) -> None:
        with _env(TOKEN):
            for value in ("", None, "Bearer", "Bearer wrong-token-value",
                          TOKEN, f"Basic {TOKEN}"):
                self.assertEqual(
                    verify_remote_authorization(value), "unauthorized",
                    value)

    def test_weak_configured_token_misconfigured(self) -> None:
        with _env("short"):
            self.assertEqual(
                verify_remote_authorization("Bearer short"),
                "misconfigured")
            with self.assertRaises(ImgGenError):
                remote_auth_headers()

    def test_client_headers_carry_token(self) -> None:
        with _env(TOKEN):
            self.assertEqual(remote_auth_headers(),
                             {"Authorization": f"Bearer {TOKEN}"})


class ClientSendTests(unittest.TestCase):
    def _resp(self) -> Any:
        payload = {
            "ok": True,
            "image_b64": base64.b64encode(PNG).decode("ascii"),
            "format": "png", "bytes": len(PNG), "model": "sd1.5",
            "engine": "imggen",
        }
        return SimpleNamespace(ok=True, status=200, text="",
                               json=lambda: payload)

    def _patched(self) -> Any:
        info = SimpleNamespace(forward_url="http://127.0.0.1:9999")
        return (patch.object(remote_mod, "remote_available",
                             return_value=(True, "")),
                patch.object(remote_mod, "detect_gpu",
                             return_value=info))

    def test_token_sent_as_header_not_body(self) -> None:
        seen: dict[str, Any] = {}

        def post(url: str, body: dict[str, Any],
                 headers: dict[str, str] | None = None) -> Any:
            seen.update(url=url, body=body, headers=headers)
            return self._resp()

        avail, detect = self._patched()
        with _env(TOKEN), avail, detect:
            raw, _info = remote_generate("a red dot", http_post=post)
        self.assertEqual(raw, PNG)
        self.assertEqual(seen["headers"],
                         {"Authorization": f"Bearer {TOKEN}"})
        self.assertNotIn(TOKEN, str(seen["body"]))

    def test_trusted_no_token_keeps_legacy_seam_shape(self) -> None:
        calls: list[Any] = []

        def post(url: str, body: dict[str, Any]) -> Any:
            calls.append((url, body))
            return self._resp()

        avail, detect = self._patched()
        with _env(None, trusted="1"), avail, detect:
            raw, _info = remote_generate("a red dot", http_post=post)
        self.assertEqual(raw, PNG)
        self.assertEqual(len(calls), 1)

    def test_unset_no_trusted_refuses_before_send(self) -> None:
        def post(url: str, body: dict[str, Any]) -> Any:
            raise AssertionError("must not send unauthenticated")

        avail, detect = self._patched()
        with _env(None), avail, detect, \
                self.assertRaises(ImgGenError):
            remote_generate("a red dot", http_post=post)

    def test_token_with_headerless_seam_refuses(self) -> None:
        def post(url: str, body: dict[str, Any]) -> Any:
            raise AssertionError("must not send without the header")

        avail, detect = self._patched()
        with _env(TOKEN), avail, detect, \
                self.assertRaises(ImgGenError):
            remote_generate("a red dot", http_post=post)


class ServerGateTests(unittest.TestCase):
    """Dispatch-level: auth runs before validation/render."""

    def _server(self) -> Any:
        from nomorals.api.server import APIServer

        context = SimpleNamespace(
            settings=SimpleNamespace(
                api=SimpleNamespace(token="", max_body_mb=0,
                                    cors_origins=None)),
            db=None, tools={}, bus=None,
            memory=SimpleNamespace(), context=None)
        return APIServer(context, token="")

    def test_unauthorized_401_before_validation(self) -> None:
        server = self._server()
        with _env(TOKEN):
            status, body = server.dispatch(
                "POST", "/gpu/imggen", {"prompt": "  "}, {},
                headers={})
        self.assertEqual(status, 401)
        self.assertNotIn(TOKEN, str(body))

    def test_weak_token_503(self) -> None:
        server = self._server()
        with _env("short"):
            status, _body = server.dispatch(
                "POST", "/gpu/imggen", {"prompt": "x"}, {},
                headers={"authorization": "Bearer short"})
        self.assertEqual(status, 503)

    def test_authorized_reaches_validation(self) -> None:
        server = self._server()
        with _env(TOKEN):
            status, body = server.dispatch(
                "POST", "/gpu/imggen", {"prompt": "  "}, {},
                headers={"authorization": f"Bearer {TOKEN}"})
        self.assertEqual(status, 400)
        self.assertIn("prompt", str(body))

    def test_unset_default_closed_503(self) -> None:
        server = self._server()
        with _env(None):
            status, body = server.dispatch(
                "POST", "/gpu/imggen", {"prompt": "  "}, {},
                headers={})
        self.assertEqual(status, 503)
        self.assertIn(REMOTE_TRUSTED_ENV, str(body))

    def test_unset_trusted_reaches_validation(self) -> None:
        server = self._server()
        with _env(None, trusted="1"):
            status, _body = server.dispatch(
                "POST", "/gpu/imggen", {"prompt": "  "}, {},
                headers={})
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
