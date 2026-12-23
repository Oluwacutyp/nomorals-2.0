"""Language-agnostic tool contract: the one wire format every polyglot
helper (C/Go/Rust/TS/Python/...) speaks, so language choice is invisible
to callers.  Transport: one JSON object per line on stdin -> one JSON
object per line on stdout (subprocess), or the same dicts in-process.

Request:  {"contract":"nomorals.tool/1","id":str,"tool":str,"args":{...},
           "deadline_ms":int?, "work_kind":"cpu"|"io"|"blocking_native"?}
           work_kind declares the helper's physics (wave 19) so the
           caller routes/schedules it correctly; helpers echo it.
Response: {"contract":"nomorals.tool/1","id":str,"ok":bool,
           "result":... | "error":{"code":str,"message":str},
           "impl":{"language":str,"name":str,"version":str}}
Error codes: bad_request, unknown_tool, timeout, crashed, internal.
A helper that cannot honour the contract must say so via ok=false —
never a partial/garbled success (honest fallback depends on it)."""
from __future__ import annotations

import json
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Sequence

CONTRACT = "nomorals.tool/1"
ERROR_CODES = ("bad_request", "unknown_tool", "timeout", "crashed", "internal")

TOOL_CONTRACT_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "nomorals.tool/1 envelope",
    "type": "object",
    "required": ["contract", "id"],
    "properties": {
        "contract": {"const": CONTRACT},
        "id": {"type": "string", "minLength": 1},
        "tool": {"type": "string", "minLength": 1},
        "args": {"type": "object"},
        "deadline_ms": {"type": "integer", "minimum": 1},
        "work_kind": {"enum": ["cpu", "io", "blocking_native",
                               "unknown"]},
        "ok": {"type": "boolean"},
        "result": {},
        "error": {"type": "object", "required": ["code", "message"],
                  "properties": {"code": {"enum": list(ERROR_CODES)},
                                 "message": {"type": "string"}}},
        "impl": {"type": "object", "required": ["language", "name"],
                 "properties": {"language": {"type": "string"},
                                "name": {"type": "string"},
                                "version": {"type": "string"}}},
    },
}


class ContractError(ValueError):
    pass


#: Work kinds a helper may declare (mirrors core.lanes.WORK_KINDS;
#: duplicated as literals so the contract stays import-light for
#: helpers in any language).
WORK_KINDS = ("cpu", "io", "blocking_native", "unknown")
_WORK_KIND_ALIASES = {"blocking": "blocking_native",
                      "compute": "cpu", "network": "io",
                      "disk": "io", "ffi": "blocking_native",
                      "native": "blocking_native"}


def normalize_contract_work_kind(kind: str) -> str:
    key = str(kind or "").strip().lower()
    canonical = _WORK_KIND_ALIASES.get(key, key)
    if canonical not in WORK_KINDS:
        raise ContractError(
            f"unknown work_kind {kind!r}; expected {WORK_KINDS}")
    return canonical


def make_request(tool: str, args: dict | None = None,
                 deadline_ms: int | None = None,
                 work_kind: str = "") -> dict:
    if not tool:
        raise ContractError("tool name required")
    req = {"contract": CONTRACT, "id": uuid.uuid4().hex, "tool": tool,
           "args": args or {}}
    if deadline_ms is not None:
        if deadline_ms < 1:
            raise ContractError("deadline_ms must be >= 1")
        req["deadline_ms"] = int(deadline_ms)
    if work_kind:
        req["work_kind"] = normalize_contract_work_kind(work_kind)
    return req


def validate_request(obj: Any) -> dict:
    if not isinstance(obj, dict) or obj.get("contract") != CONTRACT:
        raise ContractError("bad contract tag")
    if not obj.get("id") or not obj.get("tool"):
        raise ContractError("id and tool required")
    if not isinstance(obj.get("args", {}), dict):
        raise ContractError("args must be an object")
    if obj.get("work_kind"):
        # Normalize in place: aliases ("blocking") become canonical.
        obj["work_kind"] = normalize_contract_work_kind(
            obj["work_kind"])
    return obj


def validate_response(obj: Any, expect_id: str | None = None) -> dict:
    if not isinstance(obj, dict) or obj.get("contract") != CONTRACT:
        raise ContractError("bad contract tag in response")
    if expect_id is not None and obj.get("id") != expect_id:
        raise ContractError("response id mismatch")
    if not isinstance(obj.get("ok"), bool):
        raise ContractError("ok must be boolean")
    if obj["ok"] and "result" not in obj:
        raise ContractError("ok response without result")
    if not obj["ok"]:
        err = obj.get("error") or {}
        if err.get("code") not in ERROR_CODES:
            raise ContractError(f"unknown error code {err.get('code')!r}")
    impl = obj.get("impl") or {}
    if not impl.get("language") or not impl.get("name"):
        raise ContractError("impl.language and impl.name required (no anonymous helpers)")
    if obj.get("work_kind"):
        obj["work_kind"] = normalize_contract_work_kind(
            obj["work_kind"])
    return obj


def error_response(req_id: str, code: str, message: str,
                   language: str, name: str) -> dict:
    if code not in ERROR_CODES:
        code = "internal"
    return {"contract": CONTRACT, "id": req_id, "ok": False,
            "error": {"code": code, "message": message},
            "impl": {"language": language, "name": name}}


@dataclass
class ToolResult:
    ok: bool
    result: Any = None
    error_code: str | None = None
    error_message: str = ""
    impl: dict = field(default_factory=dict)
    elapsed_ms: float = 0.0
    # Declared physics + actual route: a subprocess helper is a
    # sacrificial child by construction (timeout kill), so the
    # default declaration is blocking_native.
    work_kind: str = "blocking_native"
    route: str = "subprocess-contract"


def run_subprocess_tool(argv: Sequence[str], tool: str, args: dict | None = None,
                        timeout_s: float = 10.0,
                        work_kind: str = "blocking_native") -> ToolResult:
    """One-shot contract call to any helper executable. Timeout/crash/
    garbage all become honest ok=False results, never exceptions leaking
    into callers that expected a value (they fall back instead).

    Physics: the parent waits on IO while a sacrificial child does
    the work and can be killed at ``timeout_s`` — declared
    ``blocking_native`` by default; pass ``work_kind="cpu"``/``"io"``
    when the helper's own physics is known to differ."""
    if float(timeout_s) <= 0:
        raise ContractError("timeout_s must be > 0")
    canonical = normalize_contract_work_kind(work_kind)
    req = make_request(tool, args, deadline_ms=int(timeout_s * 1000),
                       work_kind=canonical)
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(list(argv), input=json.dumps(req) + "\n",
                              capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return ToolResult(False, error_code="timeout",
                          error_message=f"{argv[0]} exceeded {timeout_s}s",
                          elapsed_ms=(time.perf_counter() - t0) * 1000,
                          work_kind=canonical)
    except OSError as exc:
        return ToolResult(False, error_code="crashed", error_message=str(exc),
                          elapsed_ms=(time.perf_counter() - t0) * 1000,
                          work_kind=canonical)
    elapsed = (time.perf_counter() - t0) * 1000
    line = next((ln for ln in proc.stdout.splitlines() if ln.strip()), "")
    try:
        resp = validate_response(json.loads(line), expect_id=req["id"])
    except (ValueError, ContractError) as exc:
        return ToolResult(False, error_code="crashed",
                          error_message=f"unparseable helper output: {exc}; "
                                        f"rc={proc.returncode} stderr={proc.stderr[:200]!r}",
                          elapsed_ms=elapsed, work_kind=canonical)
    if resp["ok"]:
        return ToolResult(True, result=resp["result"], impl=resp["impl"],
                          elapsed_ms=elapsed, work_kind=canonical)
    return ToolResult(False, error_code=resp["error"]["code"],
                      error_message=resp["error"]["message"],
                      impl=resp["impl"], elapsed_ms=elapsed,
                      work_kind=resp.get("work_kind", canonical))


# Declared physics for executor routing (core.lanes reads this).
run_subprocess_tool.__nm_work_kind__ = "blocking_native"  # type: ignore[attr-defined]
