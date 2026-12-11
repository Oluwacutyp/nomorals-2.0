"""Proxy switching, proven at the traffic layer (2026-12-10).

Two tiny in-process HTTP forward proxies log every request they
carry, plus a local target server. A real Chromium is launched
with proxy A, navigates (proxy A must log it, proxy B must not),
then a second Chromium is launched with proxy B (the layer the
``/browser proxy`` relaunch uses — Playwright launch proxy) and
navigates (proxy B must log it, proxy A must not log a second
hit). A third launch with no proxy must reach the target
directly (neither proxy logs it). This is the switch the chat
verb performs, minus the chat verb itself.
"""
from __future__ import annotations

import socket
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _TargetHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b"<html><head><title>target</title></head><body>hi</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _forward_proxy(log: list[str]):
    """A minimal HTTP forward proxy: absolute-form requests are
    fetched with urllib and relayed, and every request is logged
    as ``host + path``."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            log.append(self.path)
            try:
                with urllib.request.urlopen(self.path, timeout=10) as resp:
                    body = resp.read()
                    self.send_response(resp.status)
                    self.send_header("Content-Type",
                                     resp.headers.get("Content-Type",
                                                      "text/html"))
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
            except Exception as exc:  # noqa: BLE001 - proxy errors are data
                body = f"proxy error: {exc}".encode()
                self.send_response(502)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    return Handler


def _serve(handler, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_proxy_switch_moves_traffic():
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import sync_playwright

    target_port = _free_port()
    proxy_a_port = _free_port()
    proxy_b_port = _free_port()
    log_a: list[str] = []
    log_b: list[str] = []
    target = _serve(_TargetHandler, target_port)
    proxy_a = _serve(_forward_proxy(log_a), proxy_a_port)
    proxy_b = _serve(_forward_proxy(log_b), proxy_b_port)
    target_url = f"http://127.0.0.1:{target_port}/"
    try:
        with sync_playwright() as playwright:
            # Through proxy A.
            browser_a = playwright.chromium.launch(
                headless=True,
                proxy={"server": f"http://127.0.0.1:{proxy_a_port}"})
            try:
                page_a = browser_a.new_page()
                page_a.goto(target_url)
                assert page_a.title() == "target"
            finally:
                browser_a.close()
            assert len(log_a) == 1
            assert log_a[0] == target_url
            assert log_b == []
            # The switch: a fresh launch through proxy B.
            browser_b = playwright.chromium.launch(
                headless=True,
                proxy={"server": f"http://127.0.0.1:{proxy_b_port}"})
            try:
                page_b = browser_b.new_page()
                page_b.goto(target_url)
                assert page_b.title() == "target"
            finally:
                browser_b.close()
            assert len(log_a) == 1  # A carried nothing new
            assert len(log_b) == 1
            assert log_b[0] == target_url
            # Direct: neither proxy sees it.
            browser_direct = playwright.chromium.launch(headless=True)
            try:
                page_d = browser_direct.new_page()
                page_d.goto(target_url)
                assert page_d.title() == "target"
            finally:
                browser_direct.close()
            assert len(log_a) == 1 and len(log_b) == 1
    finally:
        target.shutdown()
        proxy_a.shutdown()
        proxy_b.shutdown()
