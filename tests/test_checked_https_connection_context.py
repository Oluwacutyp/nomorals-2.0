"""Pins for the _CheckedHTTPSConnection SSL-context attribute.

``http.client.HTTPSConnection`` stores the SSL context as
``self._context``, not ``self.context``. Both
``nomorals/core/egress.py`` and ``nomorals/core/http.py`` defined
``_CheckedHTTPSConnection.connect()`` calling
``self.context.wrap_socket(...)``, so every ``connect()`` raised
``AttributeError`` before any network I/O — which killed the
groq/openrouter LLM probes and the Telegram poller on the box
(2026-12-10: ``'_CheckedHTTPSConnection' object has no attribute
'context'``).

These tests construct each class with a real ``SSLContext``, patch
socket creation, and prove ``connect()`` calls ``wrap_socket`` on the
STORED context (the one passed to ``__init__``) and installs the
wrapped socket. The http TLS-pin behaviour is pinned alongside:
a pin with no peer certificate still refuses, and a matching hex
pin still passes.
"""

from __future__ import annotations

import hashlib
import socket
import ssl
from unittest import mock

import pytest

from nomorals.core import egress as egress_mod
from nomorals.core import http as http_mod
from nomorals.core.http import RequestError

HOST = "example.com"
IP = "93.184.216.34"
PORT = 443
TIMEOUT = 5.0


def _connect_egress(ctx: ssl.SSLContext) -> mock.MagicMock:
    """Run egress _CheckedHTTPSConnection.connect() with a mocked socket.

    Returns the wrapped-socket mock. The context's wrap_socket is
    patched so no real TLS happens; the assertion is that connect()
    calls wrap_socket on the STORED context.
    """
    dummy = mock.MagicMock(name="raw-socket")
    wrapped = mock.MagicMock(name="wrapped-socket")
    conn = egress_mod._CheckedHTTPSConnection(HOST, IP, PORT, TIMEOUT, ctx)
    with mock.patch.object(ctx, "wrap_socket", return_value=wrapped) as wrap, \
            mock.patch.object(socket, "create_connection",
                              return_value=dummy) as create:
        conn.connect()
        create.assert_called_once_with((IP, PORT), timeout=TIMEOUT)
        wrap.assert_called_once_with(dummy, server_hostname=HOST)
    assert conn.sock is wrapped
    return wrapped


def _connect_http(ctx: ssl.SSLContext, tls_pin: str = "") -> mock.MagicMock:
    """Run http _CheckedHTTPSConnection.connect() with a mocked socket."""
    dummy = mock.MagicMock(name="raw-socket")
    wrapped = mock.MagicMock(name="wrapped-socket")
    conn = http_mod._CheckedHTTPSConnection(
        HOST, PORT, timeout=TIMEOUT, context=ctx,
        checked_ip=IP, tls_pin=tls_pin)
    with mock.patch.object(ctx, "wrap_socket", return_value=wrapped) as wrap, \
            mock.patch.object(socket, "create_connection",
                              return_value=dummy) as create:
        conn.connect()
        create.assert_called_once_with((IP, PORT), timeout=TIMEOUT)
        wrap.assert_called_once_with(dummy, server_hostname=HOST)
    assert conn.sock is wrapped
    return wrapped


def test_egress_checked_connection_uses_stored_context() -> None:
    ctx = ssl.create_default_context()
    _connect_egress(ctx)


def test_http_checked_connection_uses_stored_context() -> None:
    ctx = ssl.create_default_context()
    _connect_http(ctx)


def test_http_checked_connection_tls_pin_refuses_without_peer_cert() -> None:
    ctx = ssl.create_default_context()
    dummy = mock.MagicMock(name="raw-socket")
    wrapped = mock.MagicMock(name="wrapped-socket")
    wrapped.getpeercert.return_value = None
    conn = http_mod._CheckedHTTPSConnection(
        HOST, PORT, timeout=TIMEOUT, context=ctx,
        checked_ip=IP, tls_pin="aa" * 32)
    with mock.patch.object(ctx, "wrap_socket", return_value=wrapped), \
            mock.patch.object(socket, "create_connection", return_value=dummy), \
            pytest.raises(RequestError, match="no peer certificate"):
        conn.connect()


def test_http_checked_connection_tls_pin_passes_on_match() -> None:
    ctx = ssl.create_default_context()
    der = b"fake-cert-der-bytes"
    pin = hashlib.sha256(der).hexdigest()
    dummy = mock.MagicMock(name="raw-socket")
    wrapped = mock.MagicMock(name="wrapped-socket")
    wrapped.getpeercert.return_value = der
    conn = http_mod._CheckedHTTPSConnection(
        HOST, PORT, timeout=TIMEOUT, context=ctx,
        checked_ip=IP, tls_pin=pin)
    with mock.patch.object(ctx, "wrap_socket", return_value=wrapped), \
            mock.patch.object(socket, "create_connection", return_value=dummy):
        conn.connect()
    assert conn.sock is wrapped


def test_checked_https_handler_does_not_pass_check_hostname() -> None:
    """https_open must not read self._check_hostname or pass it on.

    Python 3.12's ``urllib.request.HTTPSHandler.__init__`` does not
    store ``self._check_hostname`` (it applies check_hostname to the
    context instead), and 3.12's ``HTTPSConnection.__init__`` rejects
    a ``check_hostname`` kwarg outright. Devon's handler copied the
    older pattern, so on 3.12 every ``HttpClient`` request died with
    ``AttributeError: '_CheckedHTTPSHandler' object has no attribute
    '_check_hostname'`` before ``connect()`` was even reached. The
    context governs hostname checking (as in the stdlib's own
    ``https_open``), so the kwarg is dropped, not renamed.
    """
    import urllib.request

    ctx = ssl.create_default_context()
    handler = http_mod._CheckedHTTPSHandler(
        context=ctx, checked_ip=IP, tls_pin="aa" * 32)
    req = urllib.request.Request(f"https://{HOST}/")
    with mock.patch.object(
            handler, "do_open",
            return_value=mock.MagicMock()) as do_open:
        handler.https_open(req)
    do_open.assert_called_once()
    args, kwargs = do_open.call_args
    assert args[0] is http_mod._CheckedHTTPSConnection
    assert "check_hostname" not in kwargs
    assert kwargs["context"] is ctx
    assert kwargs["checked_ip"] == IP
    assert kwargs["tls_pin"] == "aa" * 32
