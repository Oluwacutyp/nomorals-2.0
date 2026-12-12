"""Skill-to-pipeline compiler: a bench-passing skill becomes a
deterministic typed pipeline.

The markdown skill stays the model rung.  This module is the code rung:
it freezes a skill manifest's interpreted tool chain into a typed
Python module whose wiring is pre-parsed, whose inputs/outputs are
real dataclasses, and whose run is deterministic — the same inputs
give the same outputs, with no LLM anywhere in the compiled path.

The shape rhymes with :mod:`nomorals.llm.prompt_compiler` (compile ->
outcome with statuses + report -> versioned store with atomic writes)
but the input is different: a prompt is text to render, a skill is a
tool chain to freeze.  Nothing here duplicates the prompt compiler.

The gate is the bench: :meth:`SkillBench.canary_gate` (default 20
runs, 95% success).  A skill that has not passed it refuses honestly
instead of compiling.  The emission is verified before it is saved:
the generated module is imported and its ``plan()`` must match the
interpreted :class:`SkillRunner` dry-run step for step (same tools,
same resolved params) on a sample input synthesized from the input
schema.  A mismatch holds the compile — a frozen chain that disagrees
with the interpreted chain is never saved.

Two deliberate divergences from the interpreter, both in the compiled
pipeline's favour and both recorded here:

* Step-id wiring refs (``$<step_id>.x``) resolve in the compiled
  pipeline: the freeze maps each step id to its concrete step index.
  The interpreter never resolves them — ``SkillRunner`` keys its
  outputs by step index only, so a step-id ref reads as
  ``<unresolvable: ...>`` there.  The plan check still matches (both
  sides defer step-output refs in a dry plan), so a skill using step
  ids compiles; its compiled run is simply correct where the
  interpreted run is not.
* A tool returning ``Ok(None)`` is treated as a failure, exactly as
  the runner treats it (``SkillRunner._run_step`` checks
  ``outcome is not None``).  The quirk is mirrored on purpose: the
  compiler's contract is equivalence with the interpreter.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .bench import SkillBench
from .manifest import (
    ManifestError,
    SkillManifest,
    WiringError,
    parse_wiring_root,
    resolve_expression,
)
from .registry import SkillRegistry
from .runner import _PERMANENT_MARKERS, SkillRunner

__all__ = [
    "CompiledSkill",
    "CompiledSkillStore",
    "CompileOutcome",
    "SkillCompileReport",
    "compile_skill",
    "list_compiled",
    "load_compiled_module",
    "lookup_frozen",
    "register_compiled",
    "run_compiled",
    "run_frozen_step",
]

_log = logging.getLogger(__name__)

# The sample input synthesized for the plan-equivalence check, one zero
# value per schema type.  The plan never calls a tool, so zero values
# are safe; they only need the right type.
_ZERO_VALUES: dict[str, Any] = {
    "str": "",
    "int": 0,
    "float": 0.0,
    "bool": False,
    "list": [],
    "dict": {},
    "any": None,
}

_REF_PART_RE = re.compile(r"\.([A-Za-z0-9_]+)|\[(\d+)\]")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_TYPE_MAP: dict[str, str] = {
    "str": "str",
    "int": "int",
    "float": "float",
    "bool": "bool",
    "list": "list",
    "dict": "dict",
    "any": "Any",
}


# ── reports and records ──────────────────────────────────────────────────

@dataclass
class SkillCompileReport:
    """What the compiler checked, in the same shape as the prompt
    compiler's CompileReport: bench proof, frozen steps, verification."""

    bench_runs: int = 0
    bench_success_rate: float = 0.0
    bench_p95_ms: float | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    verified: bool = False
    status: str = ""
    reason: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bench_runs": self.bench_runs,
            "bench_success_rate": self.bench_success_rate,
            "bench_p95_ms": self.bench_p95_ms,
            "steps": self.steps,
            "verified": self.verified,
            "status": self.status,
            "reason": self.reason,
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> SkillCompileReport:
        return cls(
            bench_runs=int(row.get("bench_runs", 0)),
            bench_success_rate=float(row.get("bench_success_rate", 0.0)),
            bench_p95_ms=row.get("bench_p95_ms"),
            steps=list(row.get("steps") or []),
            verified=bool(row.get("verified", False)),
            status=str(row.get("status", "")),
            reason=str(row.get("reason", "")),
            detail=str(row.get("detail", "")),
        )


@dataclass
class CompiledSkill:
    """One compiled skill version in the store."""

    name: str
    version: str
    skill_name: str
    skill_version: str
    manifest_hash: str
    module_path: Path
    report: SkillCompileReport
    compiled_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "skill_name": self.skill_name,
            "skill_version": self.skill_version,
            "manifest_hash": self.manifest_hash,
            "module_path": str(self.module_path),
            "report": self.report.to_dict(),
            "compiled_at": self.compiled_at,
        }

    @classmethod
    def from_dict(cls, row: dict[str, Any]) -> CompiledSkill:
        return cls(
            name=str(row["name"]),
            version=str(row["version"]),
            skill_name=str(row.get("skill_name", row["name"])),
            skill_version=str(row.get("skill_version", "")),
            manifest_hash=str(row.get("manifest_hash", "")),
            module_path=Path(str(row["module_path"])),
            report=SkillCompileReport.from_dict(
                row.get("report") or {}),
            compiled_at=str(row.get("compiled_at", "")),
        )


@dataclass
class CompileOutcome:
    """The result of one compile attempt.

    Statuses mirror the prompt compiler: ``compiled`` (saved and
    verified), ``held`` (emission disagrees with the interpreted
    chain — never saved), ``insufficient`` (bench gate not passed),
    ``refused`` (the skill or its wiring is not compilable).
    """

    status: str
    compiled: CompiledSkill | None
    reason: str
    report: SkillCompileReport | None


# ── the store ────────────────────────────────────────────────────────────

class CompiledSkillStore:
    """Versioned on-disk store for compiled skills.

    Mirrors :class:`nomorals.llm.prompt_compiler.PromptStore`:
    ``<base>/<name>/<version>/<name>.py`` plus a ``<name>.json``
    record per version and a ``manifest.json`` index per skill.
    Writes are atomic (tmp file + ``os.replace``).
    """

    def __init__(self, base: Path | str | None = None) -> None:
        if base is None:
            env = os.environ.get("NM_SKILLS_COMPILED_DIR", "")
            base = Path(env) if env else (
                Path.home() / ".nomorals" / "skills" / "compiled")
        self.base = Path(base)

    def _skill_dir(self, name: str) -> Path:
        return self.base / name

    def _version_dir(self, name: str, version: str) -> Path:
        return self._skill_dir(name) / str(version)

    def next_version(self, name: str) -> str:
        versions = self.versions(name)
        if not versions:
            return "1"
        return str(max(int(v) for v in versions if v.isdigit()) + 1)

    def versions(self, name: str) -> list[str]:
        skill_dir = self._skill_dir(name)
        if not skill_dir.is_dir():
            return []
        return sorted(
            (p.name for p in skill_dir.iterdir()
             if p.is_dir() and p.name.isdigit()),
            key=int)

    def latest_version(self, name: str) -> str | None:
        versions = self.versions(name)
        return versions[-1] if versions else None

    def _atomic_write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def save(self, compiled: CompiledSkill, source: str) -> CompiledSkill:
        """Write the module + record for ``compiled.version`` and
        refresh the skill's index.  Returns the saved record."""
        version_dir = self._version_dir(compiled.name, compiled.version)
        version_dir.mkdir(parents=True, exist_ok=True)
        module_path = version_dir / f"{compiled.name}.py"
        self._atomic_write(module_path, source)
        record = dict(compiled.to_dict())
        record["module_path"] = str(module_path)
        self._atomic_write(
            version_dir / f"{compiled.name}.json",
            json.dumps(record, indent=2, sort_keys=True))
        index_path = self._skill_dir(compiled.name) / "manifest.json"
        index = {"name": compiled.name, "versions": {}}
        if index_path.is_file():
            try:
                index = json.loads(index_path.read_text())
            except (ValueError, OSError):
                index = {"name": compiled.name, "versions": {}}
        index.setdefault("versions", {})[compiled.version] = record
        self._atomic_write(
            index_path, json.dumps(index, indent=2, sort_keys=True))
        compiled.module_path = module_path
        return compiled

    def load(self, name: str,
             version: str | None = None) -> CompiledSkill | None:
        """Load a compiled skill version; the latest when ``version``
        is None.  None when the skill (or that version) was never
        compiled."""
        if version is None:
            version = self.latest_version(name)
        if version is None:
            return None
        record_path = (self._version_dir(name, version)
                       / f"{name}.json")
        if not record_path.is_file():
            return None
        try:
            return CompiledSkill.from_dict(
                json.loads(record_path.read_text()))
        except (ValueError, KeyError, OSError):
            return None

    def retire(self, name: str) -> dict[str, Any]:
        """Remove a compiled skill from the store entirely.

        Before this, ``compiled.<name>`` loaded forever — there was no
        way to retire a compiled pipeline short of deleting files by
        hand.  Removes every compiled version directory for ``name``
        (the interpreted package is untouched and can recompile).
        Returns ``{"name", "retired", "removed_versions"}``; never
        raises for a missing skill.  Refuses path-shaped names.
        """
        import shutil as _shutil

        if not name or "/" in name or "\\" in name or name in (".", ".."):
            return {"name": name, "retired": False,
                    "removed_versions": [],
                    "reason": f"invalid compiled skill name {name!r}"}
        versions = self.versions(name)
        skill_dir = self._skill_dir(name)
        if not skill_dir.is_dir():
            return {"name": name, "retired": False,
                    "removed_versions": [],
                    "reason": f"no compiled skill {name!r} in store"}
        _shutil.rmtree(skill_dir, ignore_errors=True)
        gone = not skill_dir.exists()
        return {"name": name, "retired": gone,
                "removed_versions": versions,
                "reason": "" if gone else "store directory still present"}

    def list_skills(self) -> list[dict[str, Any]]:
        """One entry per compiled skill name (latest version)."""
        out = []
        if not self.base.is_dir():
            return out
        for skill_dir in sorted(self.base.iterdir()):
            if not skill_dir.is_dir():
                continue
            latest = self.latest_version(skill_dir.name)
            if latest is None:
                continue
            loaded = self.load(skill_dir.name, latest)
            if loaded is None:
                continue
            out.append(loaded.to_dict())
        return out


def list_compiled(store: CompiledSkillStore | None = None
                  ) -> list[dict[str, Any]]:
    """List every compiled skill (latest version each)."""
    return (store or CompiledSkillStore()).list_skills()


# ── freezing: wiring expressions -> pre-parsed specs ─────────────────────

def _path_tuple(path: str) -> tuple[Any, ...]:
    """``.a.b[0].c`` -> ``("a", "b", 0, "c")``; ``""`` -> ``()`` (the
    whole value)."""
    if not path:
        return ()
    parts: list[Any] = []
    for name, index in _REF_PART_RE.findall(path):
        parts.append(int(index) if index else name)
    return tuple(parts)


def _freeze_expr(expr: Any, index: int, step_ids: list[str],
                 param: str) -> list[Any]:
    """Freeze one wiring value into a JSON-shaped spec.

    Specs: ``["lit", value, ""]`` (a literal, passed through),
    ``["input", path, expr]``, ``["step", ref, path, expr]``,
    ``["env", var, expr]``.  ``$last`` freezes to the previous step's
    index and ``$<step_id>`` to its concrete index — the freeze is
    where step ids become real, which is also where illegal refs
    (forward refs, unknown ids, ``$last`` at step 0) are refused with
    a concrete message instead of reaching a run.
    """
    if not isinstance(expr, str) or not expr.startswith("$"):
        return ["lit", expr, ""]
    root, path = parse_wiring_root(expr)
    if root is None:
        raise ValueError(
            f"bad wiring expression {expr!r} at step {index}: "
            f"{path or 'malformed expression'}")
    if root == "input":
        return ["input", list(_path_tuple(path or "")), expr]
    if root == "env":
        var = (path or "")[1:] if (path or "").startswith(".") else ""
        if not var or "." in var or "[" in var:
            raise ValueError(
                f"wiring[{index}][{param!r}]: $env takes exactly one "
                f"variable name, e.g. $env.HOME")
        return ["env", var, expr]
    if root == "last":
        if index == 0:
            raise ValueError("$last used at step 0: there is no "
                             "previous step")
        return ["step", index - 1, list(_path_tuple(path or "")), expr]
    if root.isdigit():
        ref = int(root)
        if ref >= index:
            raise ValueError(
                f"step {index} references ${ref}, which has not run "
                f"yet — wiring may only point backwards")
        return ["step", ref, list(_path_tuple(path or "")), expr]
    if root not in step_ids:
        known = ", ".join(step_ids) if step_ids else "none"
        raise ValueError(
            f"{expr!r} at step {index}: unknown step id {root!r} "
            f"(known: {known})")
    ref = step_ids.index(root)
    if ref >= index:
        raise ValueError(
            f"step {index} references step id {root!r} (step {ref}), "
            f"which has not run yet — wiring may only point backwards")
    return ["step", ref, list(_path_tuple(path or "")), expr]


def _freeze_wiring(manifest: SkillManifest) -> list[dict[str, Any]]:
    """Freeze every step's wiring.  Raises ValueError naming the first
    illegal reference."""
    step_ids = list(manifest.step_ids or [])
    frozen = []
    for index, tool in enumerate(manifest.tools):
        entry = (manifest.wiring[index]
                 if 0 <= index < len(manifest.wiring) else {})
        params = {param: _freeze_expr(expr, index, step_ids, param)
                  for param, expr in (entry or {}).items()}
        frozen.append({
            "tool": tool,
            "params": params,
            "passthrough": not bool(entry),
        })
    return frozen


# ── the frozen runtime: what generated modules import ────────────────────

def _walk(base: Any, path: list[Any], expr: str, index: int) -> Any:
    """Walk a frozen path over ``base``, raising the same
    :class:`WiringError` the interpreter raises for a missing key or
    an out-of-range index."""
    current = base
    for key in path:
        if isinstance(key, int):
            if not isinstance(current, (list, tuple)) or not (
                    0 <= key < len(current)):
                raise WiringError(
                    f"{expr!r} at step {index}: index [{key}] out of "
                    f"range")
            current = current[key]
        else:
            if not isinstance(current, dict) or key not in current:
                raise WiringError(
                    f"{expr!r} at step {index}: key {key!r} not "
                    f"present in the referenced output")
            current = current[key]
    return current


def lookup_frozen(spec: list[Any], *, input_data: dict[str, Any],
                  step_outputs: list[Any] | None, index: int,
                  allow_env: bool = False) -> Any:
    """Resolve one frozen wiring spec at run time.

    ``step_outputs=None`` is plan mode: step-output refs resolve to
    the ``<deferred: ...>`` marker the runner's dry plan emits, and
    ``$env`` refs to ``<unresolvable: ...>`` / ``<env:VAR>``.  With a
    real ``step_outputs`` list this mirrors
    :func:`nomorals.skills.manifest.resolve_expression` exactly,
    including its :class:`WiringError` messages — minus the string
    parsing, which the freeze already did.
    """
    kind = spec[0]
    if kind == "lit":
        return spec[1]
    if kind == "input":
        _, path, expr = spec
        return _walk(input_data, path, expr, index)
    if kind == "env":
        _, var, expr = spec
        if not allow_env:
            raise WiringError(
                f"{expr!r} at step {index}: $env references are "
                f"disabled for this run (runner allow_env=False)")
        if var not in os.environ:
            raise WiringError(
                f"{expr!r} at step {index}: environment variable "
                f"{var!r} is not set")
        return os.environ[var]
    if kind == "step":
        _, ref, path, expr = spec
        if step_outputs is None:
            return f"<deferred: {expr}>"
        return _walk(step_outputs[ref], path, expr, index)
    raise WiringError(f"unknown frozen wiring kind {kind!r}")


def plan_frozen_value(spec: list[Any], *, input_data: dict[str, Any],
                      index: int, allow_env: bool = False) -> Any:
    """One frozen param resolved for ``plan()``: ``$input`` refs
    resolve for real, ``$env`` refs show as ``<env:VAR>`` /
    ``<unresolvable: ...>``, step-output refs defer.  Mirrors
    :meth:`SkillRunner._dry_resolve_param`."""
    kind = spec[0]
    if kind == "lit":
        return spec[1]
    if kind == "input":
        _, path, expr = spec
        try:
            return _walk(input_data, path, expr, index)
        except WiringError:
            return f"<unresolvable: {expr}>"
    if kind == "env":
        _, var, expr = spec
        if not allow_env:
            return f"<unresolvable: {expr}>"
        if var in os.environ:
            return f"<env:{var}>"
        return f"<unresolvable: {expr}>"
    if kind == "step":
        _, ref, _path, expr = spec
        if ref >= index:
            return f"<bad: {expr}>"
        return f"<deferred: {expr}>"
    return f"<bad: {spec!r}>"


def _interpret_outcome(tool_name: str,
                       outcome: Any) -> tuple[Any | None, str]:
    """Mirror :meth:`SkillRunner._interpret_outcome` exactly,
    including the ``Ok(None)`` quirk (a tool returning ``Ok(None)``
    reads as a failure with an empty message — see the module
    docstring)."""
    return SkillRunner._interpret_outcome(tool_name, outcome)


def _should_retry(error: str, policy: dict[str, Any] | None) -> bool:
    """Mirror :meth:`SkillRunner._should_retry`: retry unless the
    error names a non-retryable marker, a retryable marker says
    otherwise, or a permanent marker matches."""
    if policy is None:
        return False
    low = (error or "").lower()
    for marker in policy.get("non_retryable_errors", []):
        if marker and marker in low:
            return False
    for marker in policy.get("retryable_errors", []):
        if marker and marker in low:
            return True
    return all(marker not in low for marker in _PERMANENT_MARKERS)


def _dispatch_once(tools: Any, tool_name: str, kwargs: dict[str, Any],
                   timeout_s: float, *, capabilities: Any = None,
                   actor: str = "compiled") -> tuple[Any | None, str]:
    """One tool call.  Returns ``(value, "")`` on success or
    ``(None, message)`` on failure.  Never raises.  Mirrors
    :meth:`SkillRunner._dispatch_once`."""
    if timeout_s > 0:
        return _dispatch_with_timeout(tools, tool_name, kwargs,
                                      timeout_s,
                                      capabilities=capabilities,
                                      actor=actor)
    try:
        outcome = tools.call(tool_name, actor=actor,
                             capabilities=capabilities, **kwargs)
    except Exception as exc:  # noqa: BLE001 — dispatch must not raise
        return None, f"tool dispatch raised: {exc}"
    return _interpret_outcome(tool_name, outcome)


def _dispatch_with_timeout(tools: Any, tool_name: str,
                           kwargs: dict[str, Any], timeout_s: float,
                           *, capabilities: Any = None,
                           actor: str = "compiled"
                           ) -> tuple[Any | None, str]:
    """Run the tool call in a daemon thread; fail on timeout.
    Mirrors :meth:`SkillRunner._dispatch_with_timeout`."""
    box: dict[str, Any] = {}

    def _target() -> None:
        try:
            box["outcome"] = tools.call(
                tool_name, actor=actor, capabilities=capabilities,
                **kwargs)
        except Exception as exc:  # noqa: BLE001
            box["raised"] = exc

    thread = threading.Thread(target=_target, daemon=True,
                              name=f"skill-step-{tool_name}")
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        return None, (f"step timed out after {timeout_s:g}s waiting "
                      f"for tool {tool_name!r}")
    if "raised" in box:
        return None, f"tool dispatch raised: {box['raised']}"
    return _interpret_outcome(tool_name, box.get("outcome"))


def _resolve_fallback_value(fallback: Any, *, input_data: dict[str, Any],
                            step_outputs: list[Any], index: int,
                            allow_env: bool = False,
                            step_ids: list[str] | None = None) -> Any:
    """Deep-resolve ``$`` refs inside an on_error fallback, using the
    same :func:`resolve_expression` the runner uses — fallbacks are
    run-time data, not frozen wiring."""
    if isinstance(fallback, str) and fallback.startswith("$"):
        return resolve_expression(
            fallback, skill_input=input_data,
            step_outputs=step_outputs, step_index=index,
            step_ids=step_ids, allow_env=allow_env)
    if isinstance(fallback, dict):
        return {key: _resolve_fallback_value(
            value, input_data=input_data, step_outputs=step_outputs,
            index=index, allow_env=allow_env, step_ids=step_ids)
            for key, value in fallback.items()}
    if isinstance(fallback, list):
        return [_resolve_fallback_value(
            value, input_data=input_data, step_outputs=step_outputs,
            index=index, allow_env=allow_env, step_ids=step_ids)
            for value in fallback]
    return fallback


def run_frozen_step(tools: Any, tool_name: str, kwargs: dict[str, Any],
                    *, index: int, skill_name: str,
                    input_data: dict[str, Any],
                    step_outputs: list[Any],
                    retry_policy: dict[str, Any] | None,
                    timeout_s: float, on_error: dict[str, Any],
                    step_ids: list[str] | None = None,
                    capabilities: Any = None, actor: str | None = None,
                    allow_env: bool = False
                    ) -> tuple[bool, Any, str]:
    """Run one frozen step: retry + timeout + continue-on-error.

    Mirrors :meth:`SkillRunner._run_step` (same retry classification,
    same backoff, same fallback shape).  Returns ``(ok, output,
    error)``: ``ok`` False means the run fails at this step;
    ``on_error.continue`` carries the chain with the fallback as this
    step's effective output.
    """
    max_attempts = retry_policy["max_attempts"] if retry_policy else 1
    attempts = 0
    last_error = ""
    call_actor = actor or f"compiled:{skill_name}"
    while attempts < max_attempts:
        attempts += 1
        value, error = _dispatch_once(
            tools, tool_name, kwargs, timeout_s,
            capabilities=capabilities, actor=call_actor)
        if value is not None:
            return True, value, ""
        last_error = error
        if attempts < max_attempts and retry_policy is not None and \
                _should_retry(error, retry_policy):
            delay = min(retry_policy["initial_backoff_s"]
                        * (retry_policy["backoff_multiplier"]
                           ** (attempts - 1)),
                        retry_policy["max_backoff_s"])
            time.sleep(max(0.0, delay))
            continue
        break
    if on_error.get("continue"):
        fallback = _resolve_fallback_value(
            on_error.get("fallback"), input_data=input_data,
            step_outputs=step_outputs, index=index,
            allow_env=allow_env, step_ids=step_ids)
        return True, fallback, last_error
    return False, {}, last_error


# ── emission ─────────────────────────────────────────────────────────────

def _dataclass_fields(schema: dict[str, Any]
                      ) -> list[tuple[str, str, bool]] | None:
    """``(name, type, optional)`` per schema key, required first
    (dataclass rule: fields without defaults first).  None when a key
    is not a valid Python identifier — the module then falls back to
    a plain dict for that boundary instead of emitting broken code."""
    fields: list[tuple[str, str, bool]] = []
    for key, spec in schema.items():
        if not isinstance(key, str) or not _IDENTIFIER_RE.match(key):
            return None
        text = str(spec)
        optional = text.endswith("?")
        base = text[:-1] if optional else text
        fields.append((key, _TYPE_MAP.get(base, "Any"), optional))
    fields.sort(key=lambda item: item[2])
    return fields


def _render_dataclass(class_name: str,
                      fields: list[tuple[str, str, bool]] | None
                      ) -> str:
    if fields is None:
        return (f"# {class_name} falls back to a plain dict: a schema "
                f"key is not a valid Python identifier.\n"
                f"{class_name} = dict")
    lines = ["@dataclass", f"class {class_name}:"]
    if not fields:
        lines.append("    pass")
        return "\n".join(lines)
    for name, type_name, optional in fields:
        if optional:
            lines.append(f"    {name}: {type_name} | None = None")
        else:
            lines.append(f"    {name}: {type_name}")
    return "\n".join(lines)


def _emit_module_source(manifest: SkillManifest,
                        frozen: list[dict[str, Any]]) -> str:
    """Render the generated pipeline module.  Deterministic: the only
    line that changes between compiles of the same skill version is
    ``COMPILED_AT``."""
    skill_name = manifest.name
    input_fields = _dataclass_fields(manifest.input_schema or {})
    output_fields = _dataclass_fields(manifest.output_schema or {})
    retry_policy = manifest.retry_policy()
    on_error = [manifest.on_error_for(i)
                for i in range(len(manifest.tools))]
    header = (
        f'"""Compiled pipeline for skill {skill_name!r} '
        f'v{manifest.version}.\n\n'
        f'GENERATED by nomorals.skills.compiler — do not edit by hand. '
        f'Recompile with `nm skill compile {skill_name}` (or the '
        f'skill_compile tool) after the skill changes; MANIFEST_HASH '
        f'pins the exact source skill this pipeline was frozen from.\n\n'
        f'The markdown skill stays the model rung.  This module is the '
        f'code rung: frozen wiring, typed Input/Output, deterministic '
        f'run, no LLM anywhere in the path.  Tool calls go through the '
        f'passed-in ToolRegistry.call, so the same capability gating '
        f'and audit apply as the interpreted runner.\n'
        '"""\n'
    )
    body = f'''
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from nomorals.skills.compiler import lookup_frozen, plan_frozen_value, run_frozen_step
from nomorals.skills.manifest import WiringError, validate_schema

SKILL_NAME = {skill_name!r}
SKILL_VERSION = {manifest.version!r}
MANIFEST_HASH = {manifest.manifest_hash()!r}
COMPILED_AT = {datetime.now(UTC).isoformat()!r}
INPUT_SCHEMA = {manifest.input_schema!r}
OUTPUT_SCHEMA = {manifest.output_schema!r}
STEPS = {frozen!r}
STEP_IDS = {list(manifest.step_ids or [])!r}
RETRY_POLICY = {retry_policy!r}
TIMEOUT_S = {float(manifest.timeout_s or 0.0)!r}
ON_ERROR = {on_error!r}

_INPUT_FIELDS = {[name for name, _t, _o in (input_fields or [])]!r}
_INPUT_TYPED = {input_fields is not None!r}


{_render_dataclass("Input", input_fields)}


{_render_dataclass("Output", output_fields)}


def _build_input(raw):
    """Validate the raw input against the schema and normalize it to
    the typed record.  An ``Input`` instance is accepted too; an
    unset optional field reads as absent, exactly like the
    interpreter's raw input."""
    if _INPUT_TYPED and isinstance(raw, Input):
        raw = {{key: getattr(raw, key) for key in _INPUT_FIELDS
                if getattr(raw, key) is not None}}
    if not isinstance(raw, dict):
        raise ValueError("input must be a mapping of the skill's "
                         "input fields")
    problems = validate_schema(INPUT_SCHEMA, raw, label="input")
    if problems:
        raise ValueError("input does not match the skill schema: "
                         + "; ".join(problems))
    if _INPUT_TYPED:
        obj = Input(**{{key: raw[key] for key in _INPUT_FIELDS
                       if key in raw}})
        data = {{key: value for key, value in asdict(obj).items()
                 if key in raw or value is not None}}
        data.update({{key: value for key, value in raw.items()
                      if key not in _INPUT_FIELDS}})
        return data
    return dict(raw)


def plan(raw_input, *, allow_env=False):
    """The planned chain for ``raw_input`` without calling any tool:
    one ``{{"tool", "params"}}`` row per step.  ``$input`` refs
    resolve for real; step-output refs defer; ``$env`` refs show as
    ``<env:VAR>`` / ``<unresolvable: ...>``.  Must match the
    interpreted runner's dry-run on the same input — the compiler
    verifies that before saving."""
    input_data = _build_input(raw_input)
    planned = []
    for index, step in enumerate(STEPS):
        if step.get("passthrough"):
            params = dict(input_data)
        else:
            params = {{
                param: plan_frozen_value(spec, input_data=input_data,
                                        index=index,
                                        allow_env=allow_env)
                for param, spec in step["params"].items()}}
        planned.append({{"tool": step["tool"], "params": params}})
    return planned


def run(tools, raw_input, *, capabilities=None, actor=None,
        allow_env=False):
    """Run the frozen chain.  Returns the final step's output dict
    (validated against the output schema).  Raises
    :class:`RuntimeError` naming the failing step, or
    :class:`ValueError` on an input/output schema violation — loud,
    never a silent partial result."""
    input_data = _build_input(raw_input)
    step_outputs = []
    for index, step in enumerate(STEPS):
        if step.get("passthrough"):
            kwargs = dict(input_data)
        else:
            try:
                kwargs = {{
                    param: lookup_frozen(
                        spec, input_data=input_data,
                        step_outputs=step_outputs, index=index,
                        allow_env=allow_env)
                    for param, spec in step["params"].items()}}
            except WiringError as exc:
                raise RuntimeError(
                    f"compiled skill {{SKILL_NAME!r}} failed at step "
                    f"{{index}} ({{step['tool']}}): could not resolve "
                    f"wiring: {{exc}}") from exc
        ok, value, error = run_frozen_step(
            tools, step["tool"], kwargs, index=index,
            skill_name=SKILL_NAME, input_data=input_data,
            step_outputs=step_outputs, retry_policy=RETRY_POLICY,
            timeout_s=TIMEOUT_S,
            on_error=ON_ERROR[index] if index < len(ON_ERROR) else {{}},
            step_ids=STEP_IDS, capabilities=capabilities,
            actor=actor, allow_env=allow_env)
        if not ok:
            raise RuntimeError(
                f"compiled skill {{SKILL_NAME!r}} failed at step "
                f"{{index}} ({{step['tool']}}): {{error}}")
        step_outputs.append(value)
    final = step_outputs[-1] if step_outputs else None
    problems = validate_schema(OUTPUT_SCHEMA, final, label="output")
    if problems:
        raise ValueError(
            "compiled skill output does not match the skill schema: "
            + "; ".join(problems))
    return final
'''
    return header + body


# ── verification ─────────────────────────────────────────────────────────

def _sample_input(manifest: SkillManifest) -> dict[str, Any]:
    """One zero value per input-schema type, for the plan check."""
    sample: dict[str, Any] = {}
    for key, spec in (manifest.input_schema or {}).items():
        base = str(spec)[:-1] if str(spec).endswith("?") else str(spec)
        sample[key] = _ZERO_VALUES.get(base)
    return sample


def _import_module_file(path: Path, module_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import compiled module at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def load_compiled_module(compiled: CompiledSkill) -> Any:
    """Import a stored compiled module by its versioned path."""
    safe = re.sub(r"[^A-Za-z0-9_]", "_", compiled.name)
    module_name = f"_compiled_skill_{safe}_v{compiled.version}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    return _import_module_file(compiled.module_path, module_name)


def _verify_emission(source: str, manifest: SkillManifest,
                     registry: SkillRegistry, tools: Any) -> str:
    """Verify the emission before it is saved: import it, and check
    its ``plan()`` matches the interpreted runner's dry-run on a
    sample input.  Returns an error string, or ``""`` when verified."""
    sample = _sample_input(manifest)
    with tempfile.TemporaryDirectory(prefix="skill-compile-verify-") as tmp:
        path = Path(tmp) / f"{manifest.name}.py"
        path.write_text(source, encoding="utf-8")
        try:
            module = _import_module_file(
                path, f"_skill_compile_verify_{manifest.name}")
        except Exception as exc:  # noqa: BLE001 — verification must report
            return f"emitted module does not import: {exc}"
        try:
            planned = module.plan(sample)
        except Exception as exc:  # noqa: BLE001
            return f"emitted plan() failed on the sample input: {exc}"
    installed = registry.get(manifest.name, manifest.version)
    if installed is None:
        return ("cannot verify: the skill is not installed in the "
                "registry, so there is no interpreted chain to match")
    runner = SkillRunner(registry, tools, allow_env=False)
    dry = runner.run(manifest.name, sample, dry_run=True)
    if not dry.ok:
        return f"interpreted dry-run failed: {dry.error}"
    want = [{"tool": step.tool, "params": step.input}
            for step in dry.steps]
    if planned != want:
        return ("emitted plan does not match the interpreted chain: "
                f"{planned!r} != {want!r}")
    return ""


# ── the compile ──────────────────────────────────────────────────────────

def compile_skill(registry: SkillRegistry, bench: SkillBench,
                  name: str, *, version: str | None = None,
                  min_runs: int = 20, min_success_rate: float = 0.95,
                  store: CompiledSkillStore | None = None,
                  tools: Any = None,
                  manifest_dict: dict[str, Any] | None = None) -> CompileOutcome:
    """Compile a bench-passing skill into a deterministic typed
    pipeline.

    ``manifest_dict`` compiles a raw manifest instead of an installed
    skill (the bench gate still runs on its name/version, so an
    unproven skill refuses either way).  ``tools`` is the
    :class:`ToolRegistry` the verification dry-run plans against;
    when omitted a bare registry is built (planning never invokes a
    tool).  Never raises for a domain problem — the outcome names
    the refusal instead.
    """
    store = store or CompiledSkillStore()
    if manifest_dict is not None:
        try:
            manifest = SkillManifest(manifest_dict)
            manifest.validate_or_raise()
        except (ValueError, ManifestError) as exc:
            return CompileOutcome(
                status="refused", compiled=None,
                reason=f"manifest for {name!r} is not valid: {exc}",
                report=None)
    else:
        installed = registry.get(name, version)
        if installed is None:
            return CompileOutcome(
                status="refused", compiled=None,
                reason=(f"no skill called {name!r} is installed"
                        + (f" at version {version!r}" if version
                           else "")),
                report=None)
        manifest = installed.manifest
    try:
        frozen = _freeze_wiring(manifest)
    except ValueError as exc:
        return CompileOutcome(status="refused", compiled=None,
                              reason=str(exc), report=None)
    gate = bench.canary_gate(manifest.name, manifest.version,
                             min_runs=min_runs,
                             min_success_rate=min_success_rate)
    score = gate.get("score") or {}
    report = SkillCompileReport(
        bench_runs=int(score.get("runs", 0)),
        bench_success_rate=float(score.get("success_rate", 0.0)),
        bench_p95_ms=score.get("p95_latency_ms"),
        steps=[{"tool": step["tool"],
                "params": list(step["params"])}
               for step in frozen],
        verified=False)
    if not gate.get("pass"):
        reasons = gate.get("reasons") or ["bench gate failed"]
        reason = "; ".join(str(r) for r in reasons)
        report.status = "insufficient"
        report.reason = reason
        return CompileOutcome(status="insufficient", compiled=None,
                              reason=reason, report=report)
    source = _emit_module_source(manifest, frozen)
    verify_tools = tools
    if verify_tools is None:
        from nomorals.tools.registry import ToolRegistry
        verify_tools = ToolRegistry(enforce=False)
    problem = _verify_emission(source, manifest, registry, verify_tools)
    if problem:
        report.status = "held"
        report.reason = problem
        return CompileOutcome(status="held", compiled=None,
                              reason=problem, report=report)
    report.verified = True
    report.status = "compiled"
    compile_version = store.next_version(manifest.name)
    compiled = CompiledSkill(
        name=manifest.name,
        version=compile_version,
        skill_name=manifest.name,
        skill_version=manifest.version,
        manifest_hash=manifest.manifest_hash(),
        module_path=store._version_dir(manifest.name, compile_version)
        / f"{manifest.name}.py",
        report=report,
        compiled_at=datetime.now(UTC).isoformat())
    saved = store.save(compiled, source)
    reason = (f"compiled {manifest.name} v{manifest.version} -> "
              f"compiled v{saved.version} (bench {report.bench_runs} "
              f"runs, {report.bench_success_rate:.0%} success, "
              f"plan verified against the interpreted chain)")
    report.reason = reason
    return CompileOutcome(status="compiled", compiled=saved,
                          reason=reason, report=report)


def run_compiled(compiled: CompiledSkill, tools: Any,
                 input_data: dict[str, Any], *, capabilities: Any = None,
                 actor: str | None = None,
                 allow_env: bool = False) -> dict[str, Any]:
    """Run a compiled skill through its generated module."""
    module = load_compiled_module(compiled)
    return module.run(tools, input_data, capabilities=capabilities,
                      actor=actor or f"compiled:{compiled.skill_name}",
                      allow_env=allow_env)


def register_compiled(tools: Any, store: CompiledSkillStore, name: str,
                      *, version: str | None = None,
                      capabilities: Any = None) -> str:
    """Register a compiled skill as the ``compiled.<name>`` tool on
    ``tools`` and return the tool name.

    The tool adds no privilege of its own (capability ``"none"``,
    read-only wrapper): every step re-dispatches through
    ``ToolRegistry.call`` with the caller's capabilities, so the same
    gating and audit apply as the interpreted runner.  (It previously
    registered with an empty capability, which strict registries
    reject — compiled tools could not register at all.)  Raises
    ValueError when the skill was never compiled.
    """
    compiled = store.load(name, version)
    if compiled is None:
        raise ValueError(
            f"no compiled skill called {name!r}"
            + (f" at version {version!r}" if version else "")
            + " — compile it first with `nm skill compile`")
    module = load_compiled_module(compiled)
    tool_name = f"compiled.{name}"
    fields = ", ".join(sorted(module.INPUT_SCHEMA.keys()))
    description = (
        f"Compiled pipeline for skill {name!r} "
        f"(source v{compiled.skill_version}, compiled "
        f"v{compiled.version}, bench {compiled.report.bench_runs} "
        f"runs at {compiled.report.bench_success_rate:.0%} success, "
        f"plan verified). Deterministic, no LLM. "
        f"Inputs: {fields or 'none'}.")
    registry_tools = tools

    def _compiled_tool(**kwargs: Any) -> dict[str, Any]:
        return module.run(registry_tools, kwargs,
                          capabilities=capabilities,
                          actor=f"compiled:{name}")

    tools.register(tool_name, _compiled_tool, description=description,
                   capability="none",
                   annotations={"read_only": True})
    return tool_name


def unregister_compiled(tools: Any, name: str) -> bool:
    """Remove the ``compiled.<name>`` tool from ``tools`` if present.

    The other half of retiring: the store directory goes (see
    :meth:`CompiledSkillStore.retire`) and the live tool registration
    goes with it, so a retired pipeline stops being callable in this
    process too.  Returns True when a tool was actually removed.
    """
    tool_name = f"compiled.{name}"
    unregister = getattr(tools, "unregister", None)
    if callable(unregister):
        try:
            return bool(unregister(tool_name))
        except Exception:  # noqa: BLE001 — retire must not raise
            return False
    return False
