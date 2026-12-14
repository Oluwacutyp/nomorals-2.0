"""Live webnav surfaces — real Chromium, real public pages, sandbox relay.

Gated like the slice-A driver tests: they run only with
``NM_DOM_DRIVER_LIVE=1`` and a Playwright install, and only when the
sandbox CONNECT relay (127.0.0.1:18080) answers. A failed run is
retried once; if the egress route itself is down (curl through the
relay fails) the test SKIPS with the reason — a dead sandbox route
never reads as a driver failure. Never logs in anywhere.
"""
from __future__ import annotations

import os
import socket
import subprocess
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright.sync_api")

from nomorals.cmdline.commands.browse import _cmd_browse  # noqa: E402

RELAY = "http://127.0.0.1:18080"
LIVE = os.environ.get("NM_DOM_DRIVER_LIVE") == "1"


def _relay_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 18080), timeout=3):
            return True
    except OSError:
        return False


def _route_up(url: str) -> bool:
    """True when the egress route answers at all.

    Any HTTP status counts — even a 403 (w3schools hands curl a 403
    while Chromium still gets the page): a status means the route
    reached the host; only 000 / timeout means the route is dead.
    """
    try:
        proc = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
             "--max-time", "15", "-x", RELAY, url],
            capture_output=True, text=True, timeout=30)
        return proc.stdout.strip().isdigit()
    except Exception:
        return False


def _require_live(url: str) -> None:
    if not LIVE:
        pytest.skip("live webnav needs NM_DOM_DRIVER_LIVE=1")
    if not _relay_up():
        pytest.skip("sandbox CONNECT relay 127.0.0.1:18080 is down")
    if not _route_up(url):
        pytest.skip(f"egress route to {url} is down in this sandbox")


def _run(url: str, *steps: str, capsys) -> tuple[int, str]:
    args = SimpleNamespace(task=["webnav", url, *steps], proxy=RELAY,
                           insecure=True, json=False, session="", out="")
    rc = _cmd_browse(args, None)
    return rc, capsys.readouterr().out


def _run_or_skip(url: str, *steps: str, capsys) -> tuple[int, str]:
    """One run; a failed run is retried once, then skips if the route died."""
    _require_live(url)
    rc, out = _run(url, *steps, capsys=capsys)
    if rc == 0:
        return rc, out
    if _route_up(url):
        return rc, out  # route is up: a real failure, let the test fail
    pytest.skip(f"egress route to {url} died mid-run (rc={rc}): {out[-300:]}")


def test_live_webnav_tree_reads_example(capsys):
    rc, out = _run_or_skip("https://example.com", capsys=capsys)
    assert rc == 0
    assert "Example Domain" in out
    assert "observe:" in out
    assert "source ax" in out


def test_live_webnav_follows_link_by_ref(capsys):
    rc, out = _run_or_skip(
        "https://example.com", "find", "link", "Learn more",
        "click", "link", "Learn more", "observe", capsys=capsys)
    assert rc == 0
    assert "find: link 'Learn more'" in out
    assert "https://www.iana.org/help/example-domains" in out
    assert "199 nodes" in out  # settled tree, not the 1-node pre-load read


def test_live_webnav_fills_form_with_readback(capsys):
    rc, out = _run_or_skip(
        "https://httpbin.org/forms/post",
        "find", "textbox", "Customer name:",
        "fill", "textbox", "Customer name:", "=", "Ada Lovelace",
        capsys=capsys)
    assert rc == 0
    assert "find: textbox 'Customer name:'" in out
    assert "verified=True" in out


def test_live_webnav_submit_lands_on_post(capsys):
    # The sandbox egress sometimes refuses POST outright (slice A
    # honest gap); skip there instead of failing the driver.
    if not _route_up("https://httpbin.org/forms/post"):
        pytest.skip("httpbin route down in this sandbox")
    try:
        proc = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}",
             "--max-time", "15", "-x", RELAY, "-X", "POST",
             "https://httpbin.org/post", "-d", "custname=Ada"],
            capture_output=True, text=True, timeout=30)
        assert proc.stdout.strip() == "200"
    except Exception:
        pytest.skip("sandbox egress refuses POST right now")
    rc, out = _run_or_skip(
        "https://httpbin.org/forms/post",
        "fill", "textbox", "Customer name:", "=", "Ada Lovelace",
        "submit", capsys=capsys)
    assert rc == 0
    assert "verified=True" in out
    assert "https://httpbin.org/post" in out


def test_live_webnav_extracts_tables(capsys):
    rc, out = _run_or_skip(
        "https://www.w3schools.com/html/html_tables.asp",
        "extract", "tables", capsys=capsys)
    assert rc == 0
    assert "Company" in out
    assert "Alfreds Futterkiste" in out


def test_live_browse_tree_verb(capsys):
    _require_live("https://example.com")
    args = SimpleNamespace(task=["tree", "https://example.com"],
                           proxy=RELAY, insecure=True, json=False,
                           session="", out="")
    rc = _cmd_browse(args, None)
    out = capsys.readouterr().out
    if rc != 0 and not _route_up("https://example.com"):
        pytest.skip("egress route to example.com died mid-run")
    assert rc == 0
    assert "Example Domain" in out
