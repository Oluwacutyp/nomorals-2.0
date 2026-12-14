#!/usr/bin/env python3
"""Proof harness: Devon's MCP server, stateless protocol 2026-07-28.

One run, plain PASS/FAIL per check, exit code 0 only when every check
passes. Run from the repo root:

    python scripts/mcp_proof.py

What it does (all against THIS machine, in an isolated NM_HOME that
never touches the real Devon data):

  * stdio: spawns the real server (``python -m nomorals.api.mcp_server
    --stdio --mode standard --principal owner``) and speaks JSON-RPC
    to it — modern server/discover and tools/list with NO initialize
    handshake and NO session id, legacy initialize/ping still working,
    removed methods refused, bad _meta rejected, MRTR elicitation
    round-trip on a real confirm-required tool (git_commit in a
    scratch repo), and subscriptions/listen delivering only the
    subscribed notification types.
  * HTTP: starts a real Streamable-HTTP server on 127.0.0.1 (ephemeral
    port) using the same serve_mcp_http the API server uses, and
    checks header validation (-32020), GET/DELETE 405, legacy
    session flow (initialize -> GET stream -> DELETE 204), modern
    requests ignoring a bogus Mcp-Session-Id, unknown protocol
    version (-32022), and subscriptions/listen over SSE.

What it does NOT prove (say so plainly): that an OUTSIDE host —
Claude Desktop, Cursor, Cline — actually connects on the user's
Windows box. That needs the try-it steps printed at the end
(paste the client config, watch Devon answer). This harness proves
the server speaks the protocol correctly here; the outside-host
step is still the user's to run.

Options:
  --repo PATH      repo root (default: parent of scripts/)
  --nm-home PATH   isolated NM_HOME (default: a fresh temp dir)
  --url URL        check an already-running /mcp instead of starting
                   the in-process HTTP server (stdio checks still run)
  --skip-stdio     skip the stdio checks
  --skip-http      skip the HTTP checks
  --timeout SEC    per-check timeout (default 180; first tools/list
                   boots Devon's full context and is slow)
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

MODERN = "2026-07-28"
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPS = "io.modelcontextprotocol/clientCapabilities"


def modern_meta(**extra: object) -> dict[str, object]:
    meta: dict[str, object] = {
        META_VERSION: MODERN,
        META_CAPS: {"elicitation": {"form": {}}},
    }
    meta.update(extra)
    return meta


class Results:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, bool, str]] = []

    def check(self, cid: str, name: str, ok: bool, detail: str = "") -> None:
        self.rows.append((cid, name, ok, detail))
        mark = "PASS" if ok else "FAIL"
        line = f"[{mark}] {cid} {name}"
        if detail:
            line += f" — {detail}"
        print(line, flush=True)

    def summary(self) -> bool:
        passed = sum(1 for _, _, ok, _ in self.rows if ok)
        total = len(self.rows)
        print(f"\n{passed}/{total} checks passed", flush=True)
        if passed != total:
            print("Failing checks:", flush=True)
            for cid, name, ok, detail in self.rows:
                if not ok:
                    print(f"  {cid} {name} — {detail}", flush=True)
        return passed == total


# ── stdio client ─────────────────────────────────────────────────────

class StdioClient:
    """One spawned MCP server over stdio, with a reader thread."""

    def __init__(self, repo: Path, nm_home: Path, timeout: float) -> None:
        self.timeout = timeout
        env = dict(os.environ)
        env["NM_HOME"] = str(nm_home)
        env.pop("NM_MCP_TOKEN", None)
        self._stderr_path = nm_home / "mcp-stdio-stderr.log"
        self._stderr = open(self._stderr_path, "wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "nomorals.api.mcp_server",
             "--stdio", "--mode", "standard", "--principal", "owner"],
            cwd=str(repo), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self._stderr, text=True, bufsize=1, env=env)
        self._next_id = 0
        self._waiting: dict[object, queue.Queue] = {}
        self._notifications: list[dict] = []
        self._lock = threading.Lock()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            if "method" in msg:
                with self._lock:
                    self._notifications.append(msg)
                continue
            msg_id = msg.get("id")
            with self._lock:
                slot = self._waiting.get(msg_id)
            if slot is not None:
                slot.put(msg)

    def send(self, method: str, params: dict | None = None,
             *, msg_id: object | None = None) -> object:
        if msg_id is None:
            self._next_id += 1
            msg_id = self._next_id
        slot: queue.Queue = queue.Queue()
        with self._lock:
            self._waiting[msg_id] = slot
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(
            {"jsonrpc": "2.0", "id": msg_id, "method": method,
             "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return msg_id

    def wait(self, msg_id: object, timeout: float | None = None) -> dict:
        with self._lock:
            slot = self._waiting.get(msg_id)
        if slot is None:
            raise TimeoutError(f"no waiter for id {msg_id!r}")
        try:
            return slot.get(timeout=timeout or self.timeout)
        except queue.Empty as exc:
            raise TimeoutError(
                f"no reply to id {msg_id!r} within "
                f"{timeout or self.timeout:g}s") from exc

    def call(self, method: str, params: dict | None = None,
             timeout: float | None = None) -> dict:
        msg_id = self.send(method, params)
        return self.wait(msg_id, timeout)

    def notifications(self) -> list[dict]:
        with self._lock:
            return list(self._notifications)

    def close(self) -> None:
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self._stderr.close()

    def stderr_tail(self, lines: int = 25) -> str:
        try:
            text = self._stderr_path.read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            return "(no stderr log)"
        return "\n".join(text.splitlines()[-lines:])


def _err_code(reply: dict) -> int | None:
    err = reply.get("error")
    return int(err.get("code")) if isinstance(err, dict) else None


def _result(reply: dict) -> dict:
    result = reply.get("result")
    return result if isinstance(result, dict) else {}


def run_stdio_checks(results: Results, repo: Path, nm_home: Path,
                     timeout: float) -> None:
    print("\n== stdio checks ==", flush=True)
    client = StdioClient(repo, nm_home, timeout)
    try:
        # S1: modern server/discover, no initialize, no session.
        try:
            reply = client.call("server/discover",
                                {"_meta": modern_meta()})
            r = _result(reply)
            ok = (r.get("resultType") == "complete"
                  and MODERN in (r.get("supportedVersions") or [])
                  and isinstance(r.get("capabilities"), dict)
                  and r.get("cacheScope") == "public"
                  and isinstance(r.get("ttlMs"), int)
                  and isinstance((r.get("_meta") or {}).get(
                      "io.modelcontextprotocol/serverInfo"), dict))
            results.check("S1", "modern server/discover without "
                          "initialize", ok,
                          json.dumps(r)[:400] if not ok else "")
        except Exception as exc:  # noqa: BLE001
            results.check("S1", "modern server/discover without "
                          "initialize", False, f"{type(exc).__name__}: {exc}")

        # S2: modern tools/list, no initialize; deterministic order.
        # This is the first call that boots Devon's full context
        # (1,060 registry tools) — it gets a long budget on purpose.
        try:
            print("  (first tools/list boots Devon's full context; "
                  "this is the slow one — up to 10 minutes on a "
                  "loaded box)", flush=True)
            reply = client.call("tools/list", {"_meta": modern_meta()},
                                timeout=max(timeout, 600.0))
            r = _result(reply)
            names = [t.get("name") for t in r.get("tools", [])]
            ok = (r.get("resultType") == "complete"
                  and r.get("cacheScope") == "private"
                  and isinstance(r.get("ttlMs"), int)
                  and "memory_query" in names
                  and "git_commit" in names)
            reply2 = client.call("tools/list", {"_meta": modern_meta()})
            names2 = [t.get("name") for t in
                      _result(reply2).get("tools", [])]
            ok = ok and names == names2
            results.check("S2", "modern tools/list without initialize "
                          "(deterministic order)", ok,
                          f"{len(names)} tools" if ok else
                          json.dumps(r)[:400])
        except Exception as exc:  # noqa: BLE001
            results.check("S2", "modern tools/list without initialize",
                          False, f"{type(exc).__name__}: {exc}")

        # S3: legacy initialize + ping still work.
        try:
            reply = client.call("initialize", {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "mcp-proof", "version": "1"}})
            r = _result(reply)
            ok = r.get("protocolVersion") == "2025-11-25"
            reply = client.call("notifications/initialized", {})
            reply = client.call("ping", {})
            ok = ok and _result(reply) == {}
            results.check("S3", "legacy initialize (2025-11-25) + ping",
                          ok, json.dumps(r)[:300] if not ok else "")
        except Exception as exc:  # noqa: BLE001
            results.check("S3", "legacy initialize (2025-11-25) + ping",
                          False, f"{type(exc).__name__}: {exc}")

        # S4: modern initialize is refused.
        try:
            reply = client.call("initialize", {
                "protocolVersion": MODERN,
                "_meta": modern_meta()})
            results.check("S4", "modern initialize refused (-32601)",
                          _err_code(reply) == -32601,
                          json.dumps(reply)[:300])
        except Exception as exc:  # noqa: BLE001
            results.check("S4", "modern initialize refused (-32601)",
                          False, f"{type(exc).__name__}: {exc}")

        # S5: modern ping is refused.
        try:
            reply = client.call("ping", {"_meta": modern_meta()})
            results.check("S5", "modern ping refused (-32601)",
                          _err_code(reply) == -32601,
                          json.dumps(reply)[:300])
        except Exception as exc:  # noqa: BLE001
            results.check("S5", "modern ping refused (-32601)",
                          False, f"{type(exc).__name__}: {exc}")

        # S6: a modern request whose _meta lacks the required
        # clientCapabilities is rejected. (A request with NO _meta at
        # all is a legacy request by definition and is served legacy.)
        try:
            reply = client.call("tools/list", {"_meta": {
                META_VERSION: MODERN}})
            results.check("S6", "modern request with incomplete _meta "
                          "rejected (-32602)", _err_code(reply) == -32602,
                          json.dumps(reply)[:300])
        except Exception as exc:  # noqa: BLE001
            results.check("S6", "modern request with incomplete _meta "
                          "rejected", False,
                          f"{type(exc).__name__}: {exc}")

        # S7: unknown protocol version is rejected with the list.
        try:
            bad_meta = {"io.modelcontextprotocol/protocolVersion":
                        "1999-01-01",
                        META_CAPS: {}}
            reply = client.call("tools/list", {"_meta": bad_meta})
            err = reply.get("error") or {}
            ok = (_err_code(reply) == -32022
                  and MODERN in (err.get("data") or {}).get(
                      "supported", []))
            results.check("S7", "unknown version rejected (-32022, "
                          "supported list)", ok, json.dumps(reply)[:300])
        except Exception as exc:  # noqa: BLE001
            results.check("S7", "unknown version rejected (-32022)",
                          False, f"{type(exc).__name__}: {exc}")

        # S8/S9: resource-not-found code differs by era.
        try:
            reply = client.call("resources/read", {
                "uri": "devon://nope", "_meta": modern_meta()})
            ok_modern = _err_code(reply) == -32602
            reply = client.call("resources/read",
                                {"uri": "devon://nope"})
            ok_legacy = _err_code(reply) == -32002
            results.check("S8", "modern unknown resource is -32602",
                          ok_modern, json.dumps(reply)[:200])
            results.check("S9", "legacy unknown resource is -32002",
                          ok_legacy, json.dumps(reply)[:200])
        except Exception as exc:  # noqa: BLE001
            results.check("S8", "modern unknown resource is -32602",
                          False, f"{type(exc).__name__}: {exc}")
            results.check("S9", "legacy unknown resource is -32002",
                          False, f"{type(exc).__name__}: {exc}")

        # S10: modern tools/call works (memory_query, no side effect).
        try:
            reply = client.call("tools/call", {
                "name": "memory_query",
                "arguments": {"query": "mcp proof harness"},
                "_meta": modern_meta()})
            r = _result(reply)
            ok = (r.get("resultType") == "complete"
                  and r.get("isError") is False)
            results.check("S10", "modern tools/call memory_query", ok,
                          json.dumps(r)[:300] if not ok else "")
        except Exception as exc:  # noqa: BLE001
            results.check("S10", "modern tools/call memory_query",
                          False, f"{type(exc).__name__}: {exc}")

        # S11: MRTR round-trip on git_commit in the scratch repo.
        run_stdio_mrtr(results, client, nm_home, timeout)

        # S12: subscriptions/listen delivers only subscribed types.
        run_stdio_listen(results, client, timeout)
    finally:
        client.close()


def _workspace_dir(nm_home: Path) -> Path:
    return nm_home / "workspace"


def run_stdio_mrtr(results: Results, client: StdioClient, nm_home: Path,
                   timeout: float) -> None:
    """git_commit needs confirmation: first attempt must answer
    input_required with an ElicitRequest + signed requestState; the
    retry with inputResponses + requestState must run the commit."""
    ws = _workspace_dir(nm_home)
    try:
        subprocess.run(["git", "init", "-q", str(ws)], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(ws), "config", "user.name",
                        "mcp-proof"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(ws), "config", "user.email",
                        "proof@localhost"], check=True, capture_output=True)
        (ws / "proof.txt").write_text("mcp proof\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(ws), "add", "proof.txt"],
                       check=True, capture_output=True)
    except Exception as exc:  # noqa: BLE001
        results.check("S11", "MRTR git_commit round-trip", False,
                      f"scratch repo setup failed: {exc}")
        return
    try:
        args = {"message": "mcp proof commit"}
        reply = client.call("tools/call", {
            "name": "git_commit", "arguments": args,
            "_meta": modern_meta()})
        r = _result(reply)
        reqs = r.get("inputRequests") or {}
        elicit = reqs.get("elicit-1") or {}
        state = r.get("requestState")
        ok_first = (r.get("resultType") == "input_required"
                    and elicit.get("method") == "elicitation/create"
                    and isinstance(elicit.get("params"), dict)
                    and isinstance(state, str) and state)
        if not ok_first:
            results.check("S11", "MRTR git_commit round-trip", False,
                          "first attempt was not input_required: "
                          + json.dumps(r)[:400])
            return
        retry = client.call("tools/call", {
            "name": "git_commit", "arguments": args,
            "inputResponses": {
                "elicit-1": {"action": "accept",
                             "content": {"confirm": True}}},
            "requestState": state,
            "_meta": modern_meta()})
        r2 = _result(retry)
        log = subprocess.run(
            ["git", "-C", str(ws), "log", "--oneline", "-1"],
            capture_output=True, text=True)
        committed = "mcp proof commit" in log.stdout
        ok = (r2.get("resultType") == "complete"
              and r2.get("isError") is False and committed)
        results.check("S11", "MRTR git_commit round-trip "
                      "(input_required -> accept -> committed)", ok,
                      json.dumps(r2)[:300] if not ok else
                      f"commit: {log.stdout.strip()}")
    except Exception as exc:  # noqa: BLE001
        results.check("S11", "MRTR git_commit round-trip", False,
                      f"{type(exc).__name__}: {exc}")


def run_stdio_listen(results: Results, client: StdioClient,
                     timeout: float) -> None:
    """Subscribe to resourcesListChanged only, then write a memory
    fact: the list_changed notification must arrive tagged with the
    subscription id, and the resources/updated notification (not
    subscribed) must NOT arrive."""
    try:
        msg_id = client.send("subscriptions/listen", {
            "notifications": {"resourcesListChanged": True},
            "_meta": modern_meta()})
        # The listen call never returns until teardown; give the ack
        # a moment, then trigger the change from this same connection.
        deadline = time.monotonic() + 10
        ack = None
        while time.monotonic() < deadline:
            for note in client.notifications():
                if note.get("method") == \
                        "notifications/subscriptions/acknowledged":
                    ack = note
                    break
            if ack is not None:
                break
            time.sleep(0.2)
        if ack is None:
            results.check("S12", "subscriptions/listen (stdio)", False,
                          "no acknowledged notification within 10s")
            return
        sub_id = (ack.get("params") or {}).get("_meta") or {}
        ok_ack = sub_id.get(
            "io.modelcontextprotocol/subscriptionId") == str(msg_id)
        client.call("tools/call", {
            "name": "memory_write",
            "arguments": {"text": "mcp proof fact: the harness ran"},
            "_meta": modern_meta()})
        deadline = time.monotonic() + 10
        got_list_changed = False
        got_updated = False
        while time.monotonic() < deadline and not got_list_changed:
            for note in client.notifications():
                if note.get("method") == \
                        "notifications/resources/list_changed":
                    meta = (note.get("params") or {}).get("_meta") or {}
                    if meta.get("io.modelcontextprotocol/subscriptionId") \
                            == str(msg_id):
                        got_list_changed = True
                if note.get("method") == \
                        "notifications/resources/updated":
                    got_updated = True
            time.sleep(0.2)
        ok = ok_ack and got_list_changed and not got_updated
        results.check("S12", "subscriptions/listen delivers only "
                      "subscribed types (stdio)", ok,
                      f"ack_ok={ok_ack} list_changed={got_list_changed} "
                      f"unrequested_updated={got_updated}")
    except Exception as exc:  # noqa: BLE001
        results.check("S12", "subscriptions/listen (stdio)", False,
                      f"{type(exc).__name__}: {exc}")


# ── HTTP checks ──────────────────────────────────────────────────────

class HttpServer:
    """A real Streamable-HTTP server on 127.0.0.1, using the same
    serve_mcp_http the API server uses."""

    def __init__(self, repo: Path, nm_home: Path) -> None:
        sys.path.insert(0, str(repo))
        os.environ["NM_HOME"] = str(nm_home)
        # Memory-only on purpose: the HTTP half proves the transport
        # and the protocol, not the registry — the stdio half already
        # boots the full context. A second full boot would double
        # the run for nothing.
        from nomorals.api.mcp_server import MCPServer, serve_mcp_http
        from nomorals.api.server import OWNER_PRINCIPAL
        from nomorals.core.config import get_settings
        from nomorals.memory.tiers import TwoTierMemory
        settings = get_settings()
        mem = TwoTierMemory(db=str(nm_home / "mcp-proof.db"))
        self.mcp = MCPServer(memory=mem, settings=settings,
                             principal=OWNER_PRINCIPAL)
        self._serve = serve_mcp_http
        self._principal = OWNER_PRINCIPAL
        import http.server
        mcp, serve, principal = self.mcp, serve_mcp_http, OWNER_PRINCIPAL

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def _handle(self, method: str) -> None:
                data = b""
                if method == "POST":
                    length = int(self.headers.get("Content-Length") or 0)
                    data = self.rfile.read(length) if length else b""
                serve(self, None, mcp, method, data, principal=principal)

            def do_POST(self) -> None:
                self._handle("POST")

            def do_GET(self) -> None:
                self._handle("GET")

            def do_DELETE(self) -> None:
                self._handle("DELETE")

        self._httpd = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        daemon=True)
        self._thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def http_post(url: str, payload: dict, headers: dict | None = None,
              timeout: float = 30) -> tuple[int, dict, dict]:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json", **(headers or {})},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), json.loads(
                resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, dict(exc.headers), json.loads(body)
        except json.JSONDecodeError:
            return exc.code, dict(exc.headers), {"raw": body}


def http_raw(url: str, method: str, headers: dict | None = None,
             timeout: float = 10) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


def modern_headers(method: str, name: str | None = None,
                   version: str = MODERN) -> dict[str, str]:
    headers = {"MCP-Protocol-Version": version, "Mcp-Method": method}
    if name is not None:
        headers["Mcp-Name"] = name
    return headers


def run_http_checks(results: Results, url: str, timeout: float) -> None:
    print("\n== HTTP checks ==", flush=True)
    # H1: modern discover over POST, no session.
    try:
        status, resp_headers, body = http_post(url, {
            "jsonrpc": "2.0", "id": 1, "method": "server/discover",
            "params": {"_meta": modern_meta()}},
            modern_headers("server/discover"), timeout)
        r = _result(body)
        ok = (status == 200 and r.get("resultType") == "complete"
              and MODERN in (r.get("supportedVersions") or [])
              and "mcp-session-id" not in
              {k.lower() for k in resp_headers})
        results.check("H1", "HTTP modern server/discover (no session)",
                      ok, f"status={status} body={json.dumps(body)[:300]}")
    except Exception as exc:  # noqa: BLE001
        results.check("H1", "HTTP modern server/discover (no session)",
                      False, f"{type(exc).__name__}: {exc}")

    # H2: wrong Mcp-Method header -> 400 -32020.
    try:
        status, _, body = http_post(url, {
            "jsonrpc": "2.0", "id": 2, "method": "server/discover",
            "params": {"_meta": modern_meta()}},
            modern_headers("tools/list"), timeout)
        ok = status == 400 and _err_code(body) == -32020
        results.check("H2", "HTTP header mismatch (Mcp-Method) -> "
                      "400 -32020", ok,
                      f"status={status} body={json.dumps(body)[:300]}")
    except Exception as exc:  # noqa: BLE001
        results.check("H2", "HTTP header mismatch (Mcp-Method)",
                      False, f"{type(exc).__name__}: {exc}")

    # H3: header version != _meta version -> 400 -32020.
    try:
        status, _, body = http_post(url, {
            "jsonrpc": "2.0", "id": 3, "method": "server/discover",
            "params": {"_meta": modern_meta()}},
            modern_headers("server/discover", version="2025-11-25"),
            timeout)
        ok = status == 400 and _err_code(body) == -32020
        results.check("H3", "HTTP header mismatch (version) -> "
                      "400 -32020", ok,
                      f"status={status} body={json.dumps(body)[:300]}")
    except Exception as exc:  # noqa: BLE001
        results.check("H3", "HTTP header mismatch (version)",
                      False, f"{type(exc).__name__}: {exc}")

    # H4/H5: GET and DELETE without a session -> 405.
    try:
        status, resp_headers, _ = http_raw(url, "GET", timeout=timeout)
        ok_get = status == 405 and resp_headers.get("Allow") == "POST"
        status, resp_headers, _ = http_raw(url, "DELETE", timeout=timeout)
        ok_del = status == 405 and resp_headers.get("Allow") == "POST"
        results.check("H4", "HTTP GET without session -> 405",
                      ok_get, f"status={status}")
        results.check("H5", "HTTP DELETE without session -> 405",
                      ok_del, f"status={status}")
    except Exception as exc:  # noqa: BLE001
        results.check("H4", "HTTP GET without session -> 405",
                      False, f"{type(exc).__name__}: {exc}")
        results.check("H5", "HTTP DELETE without session -> 405",
                      False, f"{type(exc).__name__}: {exc}")

    # H6: legacy flow — initialize -> session header -> GET stream ->
    # DELETE 204.
    session_id = ""
    try:
        status, resp_headers, body = http_post(url, {
            "jsonrpc": "2.0", "id": 6, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25",
                       "capabilities": {},
                       "clientInfo": {"name": "mcp-proof",
                                      "version": "1"}}},
            {"MCP-Protocol-Version": "2025-11-25"}, timeout)
        session_id = resp_headers.get("Mcp-Session-Id", "")
        ok_init = status == 200 and bool(session_id) and \
            _result(body).get("protocolVersion") == "2025-11-25"
        results.check("H6a", "HTTP legacy initialize issues "
                      "Mcp-Session-Id", ok_init,
                      f"status={status} session={session_id[:8]}")
        # GET stream: headers + content-type are the check; the
        # stream itself only sends keepalives until something happens.
        conn = http.client.HTTPConnection("127.0.0.1",
                                         int(url.rsplit(":", 1)[1]
                                             .split("/")[0]),
                                         timeout=10)
        conn.request("GET", "/mcp",
                     headers={"Mcp-Session-Id": session_id})
        resp = conn.getresponse()
        ok_get = (resp.status == 200 and "text/event-stream" in
                  (resp.getheader("Content-Type") or ""))
        resp.read(0)  # noqa: F841 - close without draining the stream
        conn.close()
        results.check("H6b", "HTTP legacy GET stream (session) -> 200 "
                      "text/event-stream", ok_get,
                      f"status={resp.status}")
        status, _, _ = http_raw(url, "DELETE",
                                {"Mcp-Session-Id": session_id},
                                timeout=timeout)
        results.check("H6c", "HTTP legacy DELETE (session) -> 204",
                      status == 204, f"status={status}")
    except Exception as exc:  # noqa: BLE001
        results.check("H6a", "HTTP legacy initialize issues "
                      "Mcp-Session-Id", False,
                      f"{type(exc).__name__}: {exc}")
        results.check("H6b", "HTTP legacy GET stream (session)", False,
                      "H6a failed")
        results.check("H6c", "HTTP legacy DELETE (session) -> 204", False,
                      "H6a failed")

    # H7: modern tools/call with correct headers; bogus session id
    # must be ignored (H9).
    try:
        status, _, body = http_post(url, {
            "jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "memory_query",
                       "arguments": {"query": "mcp proof harness"},
                       "_meta": modern_meta()}},
            {**modern_headers("tools/call", "memory_query"),
             "Mcp-Session-Id": "bogus-session-id"}, timeout)
        r = _result(body)
        ok = (status == 200 and r.get("resultType") == "complete"
              and r.get("isError") is False)
        results.check("H7/H9", "HTTP modern tools/call (bogus "
                      "Mcp-Session-Id ignored)", ok,
                      f"status={status} body={json.dumps(body)[:300]}")
    except Exception as exc:  # noqa: BLE001
        results.check("H7/H9", "HTTP modern tools/call", False,
                      f"{type(exc).__name__}: {exc}")

    # H10: unknown protocol version header -> 400 -32022.
    try:
        status, _, body = http_post(url, {
            "jsonrpc": "2.0", "id": 10, "method": "server/discover",
            "params": {"_meta": modern_meta()}},
            {"MCP-Protocol-Version": "1999-01-01",
             "Mcp-Method": "server/discover"}, timeout)
        err = body.get("error") or {}
        ok = (status == 400 and _err_code(body) == -32022
              and MODERN in (err.get("data") or {}).get("supported", []))
        results.check("H10", "HTTP unknown protocol version -> "
                      "400 -32022", ok,
                      f"status={status} body={json.dumps(body)[:300]}")
    except Exception as exc:  # noqa: BLE001
        results.check("H10", "HTTP unknown protocol version",
                      False, f"{type(exc).__name__}: {exc}")

    # H11: modern tools/list twice, same order (deterministic).
    try:
        _, _, b1 = http_post(url, {
            "jsonrpc": "2.0", "id": 11, "method": "tools/list",
            "params": {"_meta": modern_meta()}},
            modern_headers("tools/list"), timeout)
        _, _, b2 = http_post(url, {
            "jsonrpc": "2.0", "id": 12, "method": "tools/list",
            "params": {"_meta": modern_meta()}},
            modern_headers("tools/list"), timeout)
        n1 = [t.get("name") for t in _result(b1).get("tools", [])]
        n2 = [t.get("name") for t in _result(b2).get("tools", [])]
        ok = bool(n1) and n1 == n2
        results.check("H11", "HTTP modern tools/list deterministic",
                      ok, f"{len(n1)} tools")
    except Exception as exc:  # noqa: BLE001
        results.check("H11", "HTTP modern tools/list deterministic",
                      False, f"{type(exc).__name__}: {exc}")

    # H12: subscriptions/listen over SSE.
    run_http_listen(results, url, timeout)


def run_http_listen(results: Results, url: str, timeout: float) -> None:
    """Open a listen SSE stream (resourcesListChanged only), write a
    memory fact from a second connection, and check the stream
    delivers the tagged list_changed — and not the unsubscribed
    resources/updated."""
    hostport = url.split("://", 1)[1].split("/", 1)[0]
    host, port = hostport.rsplit(":", 1)
    try:
        conn = http.client.HTTPConnection(host, int(port), timeout=15)
        payload = json.dumps({
            "jsonrpc": "2.0", "id": 20, "method": "subscriptions/listen",
            "params": {"notifications": {"resourcesListChanged": True},
                       "_meta": modern_meta()}}).encode("utf-8")
        conn.putrequest("POST", "/mcp")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Accept", "text/event-stream")
        conn.putheader("Content-Length", str(len(payload)))
        conn.putheader("MCP-Protocol-Version", MODERN)
        conn.putheader("Mcp-Method", "subscriptions/listen")
        conn.endheaders()
        conn.send(payload)
        resp = conn.getresponse()
        if resp.status != 200:
            results.check("H12", "HTTP subscriptions/listen over SSE",
                          False, f"stream status={resp.status}")
            conn.close()
            return
        frames: list[dict] = []
        stop = threading.Event()

        def _read() -> None:
            buf = b""
            try:
                while not stop.is_set():
                    chunk = resp.read(1)
                    if not chunk:
                        break
                    buf += chunk
                    if buf.endswith(b"\n\n"):
                        for line in buf.decode(
                                "utf-8", "replace").splitlines():
                            if line.startswith("data: "):
                                try:
                                    frames.append(json.loads(line[6:]))
                                except json.JSONDecodeError:
                                    pass
                        buf = b""
            except (http.client.HTTPException, OSError):
                pass

        reader = threading.Thread(target=_read, daemon=True)
        reader.start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if any(f.get("method") ==
                   "notifications/subscriptions/acknowledged"
                   for f in frames):
                break
            time.sleep(0.2)
        acked = any(f.get("method") ==
                    "notifications/subscriptions/acknowledged"
                    for f in frames)
        if not acked:
            stop.set()
            conn.close()
            results.check("H12", "HTTP subscriptions/listen over SSE",
                          False, "no acknowledged frame within 10s")
            return
        http_post(url, {
            "jsonrpc": "2.0", "id": 21, "method": "tools/call",
            "params": {"name": "memory_write",
                       "arguments": {"text": "mcp proof fact (http)"},
                       "_meta": modern_meta()}},
            modern_headers("tools/call", "memory_write"), timeout)
        deadline = time.monotonic() + 10
        got_list_changed = False
        got_updated = False
        while time.monotonic() < deadline:
            for f in frames:
                if f.get("method") == "notifications/resources/list_changed":
                    meta = (f.get("params") or {}).get("_meta") or {}
                    if meta.get("io.modelcontextprotocol/subscriptionId") \
                            == "20":
                        got_list_changed = True
                if f.get("method") == "notifications/resources/updated":
                    got_updated = True
            if got_list_changed:
                break
            time.sleep(0.2)
        stop.set()
        conn.close()
        ok = acked and got_list_changed and not got_updated
        results.check("H12", "HTTP subscriptions/listen delivers only "
                      "subscribed types (SSE)", ok,
                      f"ack={acked} list_changed={got_list_changed} "
                      f"unrequested_updated={got_updated}")
    except Exception as exc:  # noqa: BLE001
        results.check("H12", "HTTP subscriptions/listen over SSE", False,
                      f"{type(exc).__name__}: {exc}")


# ── main ─────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Proof harness for Devon's stateless MCP server")
    parser.add_argument("--repo", default="",
                        help="repo root (default: parent of scripts/)")
    parser.add_argument("--nm-home", default="",
                        help="isolated NM_HOME (default: fresh temp dir)")
    parser.add_argument("--url", default="",
                        help="check a running /mcp instead of starting "
                             "the in-process HTTP server")
    parser.add_argument("--skip-stdio", action="store_true")
    parser.add_argument("--skip-http", action="store_true")
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve() if args.repo else \
        Path(__file__).resolve().parent.parent
    if args.nm_home:
        nm_home = Path(args.nm_home).resolve()
        nm_home.mkdir(parents=True, exist_ok=True)
        temp_home = None
    else:
        temp_home = tempfile.TemporaryDirectory(prefix="mcp-proof-")
        nm_home = Path(temp_home.name)
    print("Devon MCP proof harness")
    print(f"  repo:    {repo}")
    print(f"  NM_HOME: {nm_home} (isolated; real Devon data untouched)")
    print("  This proves the server speaks protocol 2026-07-28 here. "
          "It does NOT prove an outside host connects — see the "
          "try-it steps at the end.", flush=True)

    results = Results()
    if not args.skip_stdio:
        run_stdio_checks(results, repo, nm_home, args.timeout)
    server: HttpServer | None = None
    url = args.url
    if not args.skip_http:
        try:
            if not url:
                print("\nStarting the in-process HTTP server "
                      "(memory-only; the stdio half already proved the "
                      "full registry)...", flush=True)
                server = HttpServer(repo, nm_home)
                url = server.url
                print(f"  listening on {url}", flush=True)
            run_http_checks(results, url, args.timeout)
        finally:
            if server is not None:
                server.close()
    ok = results.summary()

    print("\n== what this does NOT prove ==", flush=True)
    print("An outside host (Claude Desktop, Cursor, Cline) connecting "
          "to Devon on the user's Windows box. To try that:", flush=True)
    print("  1. On the Windows box, in C:\\devon\\nomorals-2.0, run:")
    print("       python scripts\\mcp_proof.py")
    print("     and confirm it prints all PASS above.")
    print("  2. Paste this into the host's MCP config "
          "(Claude Desktop: %APPDATA%\\Claude\\claude_desktop_config.json;"
          " Cursor: .cursor/mcp.json):", flush=True)
    python_exe = sys.executable
    config = {"mcpServers": {"devon": {
        "command": python_exe,
        "args": ["-m", "nomorals.api.mcp_server", "--stdio"],
        "cwd": str(repo)}}}
    print("     " + json.dumps(config, indent=2).replace("\n", "\n     "),
          flush=True)
    print("  3. Restart the host, ask it to list Devon's tools and to "
          "recall something Devon knows. If it answers from Devon's "
          "memory, the outside-host connection is proven.", flush=True)
    if temp_home is not None:
        temp_home.cleanup()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
