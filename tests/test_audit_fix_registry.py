"""Audit-fix tests (CR-3/4/5/7/8/10/11, H-4/5/6/21/22/23/29, M-14/16).

Fail-closed defaults with all options built in as config flags
(default safe). See the module docstrings of the fixed modules for
the option lists.
"""

from __future__ import annotations

import gzip
import http.server
import json
import os
import socket
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.core.config import APISettings, Settings, _validate
from nomorals.core.errors import ConfigError, ToolError, ValidationError
from nomorals.core.http import HttpClient, RequestError, http_urlopen
from nomorals.core.policy import Capability, CapabilitySet, Policy
from nomorals.tools.registry import OpResult, ToolRegistry


# ── helpers ──────────────────────────────────────────────────────────────

def _ctx(tmp_path: Path, *, policy: bool = False) -> SimpleNamespace:
    settings = SimpleNamespace(
        workspace_dir=str(tmp_path),
        tools=SimpleNamespace(
            sandbox_backend="auto", sandbox_allow_degraded=False,
            shell_max_output=1_000_000,
            registry_default_grant="none",
            registry_capability_mode="strict",
            registry_confirm_mode="enforce",
            registry_health_mode="refuse",
            registry_lease_mode="fail_closed",
            registry_lease_require_mode="warn",
        ),
        api=SimpleNamespace(host="127.0.0.1", token="", cors_origins="",
                            bind_mode="loopback"),
    )
    ctx = SimpleNamespace(settings=settings, db=None,
                          policy=Policy() if policy else None)
    return ctx


def _registry(tmp_path: Path, **kw: object) -> ToolRegistry:
    return ToolRegistry(_ctx(tmp_path), **kw)


# ── CR-3: API defaults ───────────────────────────────────────────────────

def test_api_defaults_loopback_and_no_cors():
    assert APISettings().host == "127.0.0.1"
    assert APISettings().cors_origins == ""
    assert APISettings().bind_mode == "loopback"


def test_validate_rejects_non_loopback_without_token(tmp_path: Path):
    settings = Settings()
    settings.api.host = "0.0.0.0"
    settings.api.token = ""
    settings.api.bind_mode = "loopback"
    with pytest.raises(ConfigError):
        _validate(settings)


def test_validate_allows_non_loopback_with_token_and_mode(tmp_path: Path):
    settings = Settings()
    settings.llm.provider = "mock"  # explicit mock opt-in (default is empty)
    settings.api.host = "0.0.0.0"
    settings.api.token = "secret"
    settings.api.bind_mode = "token"
    _validate(settings)  # must not raise


def test_validate_open_mode_needs_env_opt_in(tmp_path: Path, monkeypatch):
    settings = Settings()
    settings.llm.provider = "mock"  # explicit mock opt-in (default is empty)
    settings.api.host = "0.0.0.0"
    settings.api.bind_mode = "open"
    monkeypatch.delenv("NM_API_ALLOW_OPEN", raising=False)
    with pytest.raises(ConfigError):
        _validate(settings)
    monkeypatch.setenv("NM_API_ALLOW_OPEN", "1")
    _validate(settings)


# ── CR-7: registry capability gating ─────────────────────────────────────

def test_register_rejects_empty_capability(tmp_path: Path):
    reg = _registry(tmp_path)
    with pytest.raises(ValidationError):
        @reg.register("no_cap", description="x")
        def _fn() -> dict:
            return {}


def test_register_rejects_owner_capability(tmp_path: Path):
    reg = _registry(tmp_path)
    with pytest.raises(ValidationError):
        @reg.register("owner_tool", description="x", capability="owner")
        def _fn() -> dict:
            return {}


def test_register_allows_none_read_only(tmp_path: Path):
    # CR-7 registration rule is unchanged: a genuinely public
    # read-only tool may still DECLARE capability="none".
    reg = _registry(tmp_path)

    @reg.register("public_tool", description="x", capability="none",
                  annotations={"read_only": True})
    def _fn() -> dict:
        return {"ok": True}

    # …but calling it is deny-closed (profile-runtime Track B,
    # item 8): only the allowlisted known-safe capability-less
    # tools (help, tools_list) run; any other "none" tool is
    # denied at call time instead of running on the caller's grant.
    outcome = reg.call("public_tool")
    assert not outcome.ok
    assert "allowlist" in str(outcome.error)


def test_allowlisted_capabilityless_tools_run(tmp_path: Path):
    reg = _registry(tmp_path)

    @reg.register("help", description="x", capability="none",
                  annotations={"read_only": True})
    def _help() -> dict:
        return {"ok": True}

    assert reg.call("help").ok


def test_default_grant_is_none_deny_closed(tmp_path: Path):
    reg = _registry(tmp_path)

    @reg.register("read_it", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {"ok": True}

    outcome = reg.call("read_it")
    assert not outcome.ok  # capabilities=None -> none() by default


def test_default_grant_mode_all_is_an_explicit_option(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all")

    @reg.register("read_it", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {"ok": True}

    assert reg.call("read_it").ok


def test_validate_capabilities_self_test(tmp_path: Path):
    reg = _registry(tmp_path)

    @reg.register("good", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {}

    report = reg.validate_capabilities()
    assert report["ok"] is True
    reg.register_capability_extension("finance.trade")
    assert "finance.trade" in reg.validate_capabilities()["extensions"]


# ── CR-10: result translation ────────────────────────────────────────────

def test_partial_opresult_is_err_not_ok(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all")

    @reg.register("part", description="x", capability=Capability.FS_READ)
    def _fn() -> OpResult:
        return OpResult.partial({"done": 1}, error="half done")

    outcome = reg.call("part")
    assert not outcome.ok


def test_dict_ok_false_is_err_by_default(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all")

    @reg.register("d", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {"ok": False, "error": "boom"}

    outcome = reg.call("d")
    assert not outcome.ok
    assert "boom" in str(outcome.error)


def test_dict_ok_true_is_ok(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all")

    @reg.register("d", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {"ok": True, "value": 3}

    assert reg.call("d").ok


# ── CR-11: confirm enforcement ───────────────────────────────────────────

def test_confirm_requires_valid_token(tmp_path: Path):
    ctx = _ctx(tmp_path, policy=True)
    reg = ToolRegistry(ctx, default_grant_mode="all")

    @reg.register("write_it", description="x", capability=Capability.FS_WRITE,
                  confirm=True)
    def _fn() -> dict:
        return {"ok": True}

    assert not reg.call("write_it").ok  # no token
    token = ctx.policy.issue_confirmation(Capability.FS_WRITE)
    assert reg.call("write_it", confirmation=token).ok


# ── M-14: health + leases fail closed ────────────────────────────────────

def test_health_down_refuses_by_default(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all")

    @reg.register("h", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {"ok": True}

    reg.register_health("h", lambda: False)
    for _ in range(3):
        reg.check_health("h")
    assert reg._health["h"].status == "down"
    assert not reg.call("h").ok


def test_health_warn_mode_proceeds(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all", health_mode="warn")

    @reg.register("h", description="x", capability=Capability.FS_READ)
    def _fn() -> dict:
        return {"ok": True}

    reg.register_health("h", lambda: False)
    for _ in range(3):
        reg.check_health("h")
    assert reg.call("h").ok


def test_lease_needs_with_no_store_fails_closed(tmp_path: Path):
    reg = _registry(tmp_path, default_grant_mode="all")

    @reg.register("leased", description="x", capability=Capability.FS_WRITE,
                  lease_needs=["workspace"])
    def _fn() -> dict:
        return {"ok": True}

    assert not reg.call("leased").ok


# ── CR-4 / CR-5: execbox ─────────────────────────────────────────────────

def test_fix_project_containment_with_fake_router(tmp_path: Path):
    from nomorals.execbox import CodeRunner

    class _Resp:
        ok = True
        text = ("# FILE: ../../evil.txt\n```text\nhello\n```\n"
                "# FILE: ok.py\n```python\nprint(1)\n```\n")
        error = ""

    class _Brain:
        def chat(self, *a, **k):
            return _Resp()

    ctx = _ctx(tmp_path)
    ctx.router = object()
    box = CodeRunner(ctx)
    import nomorals.execbox as _eb
    orig = _eb.brain_for
    _eb.brain_for = lambda c: _Brain()
    try:
        root = tmp_path / "proj"
        root.mkdir()
        out, _note = box._fix_project(root, "", {"exit_code": 1, "stderr": "", "stdout": ""})
    finally:
        _eb.brain_for = orig
    paths = [str(p) for p, _ in out]
    assert paths and all(str(tmp_path / "proj") in p for p in paths)
    assert not any("evil" in p for p in paths)


def test_coderunner_stdin_never_heredoc(tmp_path: Path):
    from nomorals.execbox import CodeRunner

    ctx = _ctx(tmp_path)
    box = CodeRunner(ctx)
    code = "import sys; sys.stdout.write(sys.stdin.read())"
    result = box.run(code, lang="python", stdin="NM_STDIN\nprint('pwned')\n",
                     timeout=30.0)
    # The NM_STDIN line must arrive as stdin data, never as shell code:
    # stdout is the echoed stdin, and no extra 'pwned' execution happens
    # (the payload is data, so 'pwned' appears only inside the echo).
    assert result["exit_code"] == 0
    assert "NM_STDIN" in result["stdout"]
    assert result["stdout"].count("pwned") == 1


# ── H-5 / H-6: sandbox ───────────────────────────────────────────────────

def test_sandbox_env_cannot_override_scrubbed_keys(tmp_path: Path):
    from nomorals.tools.shell import run_sandboxed

    result = run_sandboxed(
        "echo \"LD=$LD_PRELOAD PY=$PYTHONPATH HOME=$HOME\"",
        cwd=tmp_path, timeout=30.0,
        env={"LD_PRELOAD": "/evil.so", "PYTHONPATH": "/evil",
             "PATH": "/evil", "HOME": "/evil"})
    assert "/evil" not in result["stdout"]
    assert str(tmp_path) in result["stdout"]


def test_sandbox_refuses_rlimit_by_default(monkeypatch, tmp_path: Path):
    from nomorals.tools import shell as _shell
    from nomorals.core.errors import SandboxError

    monkeypatch.setattr(_shell, "detect_backend", lambda backend="auto": "rlimit")
    with pytest.raises(SandboxError):
        _shell.run_sandboxed("echo hi", cwd=tmp_path, timeout=10.0)
    # warn mode is an explicit option: runs, with a warning.
    result = _shell.run_sandboxed("echo hi", cwd=tmp_path, timeout=10.0,
                                  degraded_mode="warn")
    assert result["exit_code"] == 0


# ── H-23 / H-22: filesystem ──────────────────────────────────────────────

def test_safe_path_rejects_traversal_and_symlink(tmp_path: Path):
    from nomorals.tools.filesystem import safe_path

    ctx = _ctx(tmp_path)
    with pytest.raises(ValidationError):
        safe_path(ctx, "../outside.txt")
    outside = tmp_path.parent / "outside-target.txt"
    outside.write_text("secret")
    link = tmp_path / "link.txt"
    link.symlink_to(outside)
    with pytest.raises(ValidationError):
        safe_path(ctx, "link.txt")


def test_safe_media_path_narrowed_to_media(tmp_path: Path):
    from nomorals.tools.filesystem import safe_media_path

    ctx = _ctx(tmp_path)
    home = Path.home() / ".nomorals" / "data"
    with pytest.raises(ValidationError):
        safe_media_path(ctx, str(home / "config.json"))


def test_fs_write_no_cap_by_default(tmp_path: Path):
    # No hard MB write cap by default: a >8 MiB write must succeed.
    # An explicit per-call cap is still enforced when a caller opts in.
    reg = _registry(tmp_path)
    from nomorals.tools.filesystem import register as _fs_register
    _fs_register(reg)
    outcome = reg.call("fs_write", path="big.txt", content="x" * (8 * 1024 * 1024 + 1),
                       capabilities=CapabilitySet.of(Capability.FS_WRITE))
    assert outcome.ok
    assert (tmp_path / "big.txt").stat().st_size == 8 * 1024 * 1024 + 1
    outcome = reg.call("fs_copy", source="big.txt", destination="big-copy.txt",
                       capabilities=CapabilitySet.of(Capability.FS_WRITE))
    assert outcome.ok
    outcome = reg.call("fs_write", path="small.txt", content="x" * 11,
                       max_write_bytes=10,
                       capabilities=CapabilitySet.of(Capability.FS_WRITE))
    assert not outcome.ok


# ── H-21 / H-4 / H-22: HttpClient ────────────────────────────────────────

def test_verify_tls_false_is_removed():
    with pytest.raises(ValueError):
        HttpClient(verify_tls=False)


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):  # noqa: D102
        pass

    def do_GET(self):  # noqa: D102
        if self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/target")
            self.end_headers()
        elif self.path == "/loop":
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()
        elif self.path == "/big":
            body = b"x" * 100
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/gzip-bomb":
            body = gzip.compress(b"\x00" * 100_000)
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            body = b"target-ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


@pytest.fixture(scope="module")
def _server():
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_http_follows_redirect_manually(_server):
    client = HttpClient(timeout=10.0, allow_private_ips=True)
    assert client.get(_server + "/redir").text == "target-ok"


def test_http_redirect_loop_enforces_max(_server):
    client = HttpClient(timeout=10.0, allow_private_ips=True, max_redirects=2)
    with pytest.raises(RequestError):
        client.get(_server + "/loop")


def test_http_ssrf_blocks_loopback_by_default(_server):
    client = HttpClient(timeout=10.0)
    with pytest.raises(Exception):
        client.get(_server + "/target")


def test_http_body_cap(_server):
    client = HttpClient(timeout=10.0, allow_private_ips=True, max_body_bytes=10)
    with pytest.raises(RequestError):
        client.get(_server + "/big")


def test_http_decompress_cap(_server):
    client = HttpClient(timeout=10.0, allow_private_ips=True,
                        max_decompressed_bytes=1000)
    with pytest.raises(RequestError):
        client.get(_server + "/gzip-bomb")


# ── H-29: no bare urlopen in tools ───────────────────────────────────────

def test_no_bare_urlopen_in_tools():
    root = Path(__file__).resolve().parent.parent / "nomorals" / "tools"
    offenders = []
    for path in sorted(root.glob("*.py")):
        text = path.read_text(errors="ignore")
        if "urllib.request.urlopen" in text:
            offenders.append(path.name)
    assert offenders == []


# ── M-16: ACP tracing is a wrapper, not a monkey-patch ───────────────────

def test_acp_traced_view_does_not_mutate_registry():
    from nomorals.api.acp import _TracedRegistryView

    calls = []

    class _FakeRegistry:
        def call(self, name, /, *args, actor="system", capabilities=None,
                 confirmation=None, idempotency_key=None, **kwargs):
            calls.append(name)
            from nomorals.core.result import Ok
            return Ok({"ok": True})

        def schemas(self, *, capabilities=None):
            return []

        def get(self, name):
            return None

    registry = _FakeRegistry()
    orig_call = registry.call
    session = SimpleNamespace(
        id="s1", cancel_event=threading.Event())
    emitted = []
    view = _TracedRegistryView(
        registry, session, emitted.append,
        lambda sid, update: {"sessionId": sid, "update": update})
    outcome = view.call("fs_read", actor="acp:s1", path="x")
    assert outcome.ok
    assert registry.call.__func__ is orig_call.__func__  # shared registry untouched
    assert len(emitted) == 2  # tool_call + tool_call_update


# ── CR-8: Devon routes through the registry ──────────────────────────────

def test_devon_executes_via_registry(tmp_path: Path):
    from nomorals.agents.devon import DevonAgent

    ctx = _ctx(tmp_path)
    reg = ToolRegistry(ctx, default_grant_mode="all")
    ctx.tools = reg

    @reg.register("git_status", description="x", capability=Capability.FS_READ)
    def _git_status() -> dict:
        return {"ok": True, "branch": "main"}

    agent = DevonAgent(ctx)
    # _tools entries are registry-derived wrappers, not direct methods.
    assert "git_status" in agent._tools
    assert agent._tools["git_status"]({}) != ""
    assert any(entry["tool"] == "git_status" for entry in reg.calls)


# ── CR-3/M-16: serve() loopback enforcement ──────────────────────────────

def test_serve_refuses_non_loopback_in_loopback_mode(tmp_path: Path):
    from nomorals.api.server import serve
    from nomorals.core.errors import NoMoralsError

    ctx = _ctx(tmp_path)
    with pytest.raises(NoMoralsError):
        serve(ctx, host="0.0.0.0", port=0, background=True)


def test_serve_loopback_background_ok(tmp_path: Path):
    from nomorals.api.server import serve

    ctx = _ctx(tmp_path)
    assert serve(ctx, host="127.0.0.1", port=0, background=True) == 0
