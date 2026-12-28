"""Typed service effects for born tools: needs, fails, provides.

A born tool declares the services it touches in its spec, the way a
signature declares its inputs: ``needs`` lists every service the tool
may call (``fs.read``, ``clock``, ``http.get``), ``fails`` lists the
error kinds it may raise by name, and ``provides`` lists services it
offers back to the capability graph. Pure tools declare empty lists
(or omit the fields) and are labelled pure -- never assumed.

Composition refuses by name when a need is unprovided: a plan that
routes through a tool whose services nobody provides is not a plan.
For held-out eval, ``fake_provide`` swaps real services for
deterministic in-memory fakes (memory filesystem, fixed clock,
fixture HTTP, seeded random, captured log) so eval proves behaviour
without touching the real world -- and a fake never earns live
proof. Unknown services are refused by name unless the owner
supplies a fixture; nothing is silently stubbed.

No category whitelist and no content judgement: any service may be
declared. Controls are owner sovereignty, anti-hijack and
reliability only.
"""
from __future__ import annotations

import copy
import hashlib
import json
import random
import re
from typing import Any, Callable

EFFECT_FIELDS = ("needs", "fails", "provides")
FAKE_SERVICES = ("clock", "env", "fs", "http", "kv", "log", "random")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_UNKNOWN_WORDS = {"unknown", "tbd", "todo", "none", "null", "?"}


def _entry_name(label: str, entry: Any) -> str:
    if isinstance(entry, dict):
        unknown = sorted(set(entry) - {"service", "mode"})
        if unknown:
            raise ValueError(
                f"{label} entry unknown field(s): {', '.join(unknown)}")
        service = entry.get("service")
        mode = entry.get("mode")
        if mode is not None:
            if not isinstance(mode, str) or not _NAME_RE.fullmatch(
                    mode.strip()):
                raise ValueError(f"{label} entry mode is not valid")
            entry = f"{service}.{mode.strip()}" \
                if isinstance(service, str) else service
        else:
            entry = service
    if not isinstance(entry, str) or not entry.strip() \
            or entry.strip().lower() in _UNKNOWN_WORDS \
            or not _NAME_RE.fullmatch(entry.strip()):
        raise ValueError(
            f"{label} entries must be dotted service names "
            "like 'fs.read'")
    return entry.strip()


def normalize_effects(label: str, value: Any) -> list[str]:
    """Canonical deduped effect list; garbage refused by name."""
    if value is None:
        return []
    if isinstance(value, (str, bytes)) or not isinstance(
            value, (list, tuple)):
        raise ValueError(f"{label} must be a list of service names")
    out: list[str] = []
    for entry in value:
        name = _entry_name(label, entry)
        if name not in out:
            out.append(name)
    return out


def validate_effects(spec: Any) -> list[str]:
    """Named refusal reasons for needs/fails/provides; [] passes."""
    if not isinstance(spec, dict):
        return ["spec must be an object"]
    errors: list[str] = []
    for field in EFFECT_FIELDS:
        if field in spec:
            try:
                normalize_effects(field, spec[field])
            except ValueError as exc:
                errors.append(str(exc))
    if not errors:
        overlap = sorted(set(normalize_effects(
            "needs", spec.get("needs"))) & set(normalize_effects(
                "provides", spec.get("provides"))))
        if overlap:
            errors.append(
                "a tool cannot need a service it provides itself: "
                + ", ".join(overlap))
    return errors


def effect_signature(spec: Any) -> dict[str, Any]:
    """The declared effect signature; pure only when needs is empty."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    errors = validate_effects(spec)
    if errors:
        raise ValueError("effect gate refused: " + "; ".join(errors))
    needs = normalize_effects("needs", spec.get("needs"))
    return {
        "needs": needs,
        "fails": normalize_effects("fails", spec.get("fails")),
        "provides": normalize_effects(
            "provides", spec.get("provides")),
        "pure": not needs,
    }


def provision_check(needs: Any, provided: Any = None) -> dict[str, Any]:
    """Graph refusal: every need must be provided, by name."""
    wanted = normalize_effects("needs", needs)
    offered = normalize_effects("provided", provided)
    # Providing a service root covers its dotted children:
    # provided "fs" satisfies need "fs.read", never the reverse.
    def covered(need: str) -> bool:
        return any(need == offer or need.startswith(offer + ".")
                   for offer in offered)
    unprovided = [n for n in wanted if not covered(n)]
    return {
        "ok": not unprovided,
        "needs": wanted,
        "provided": offered,
        "unprovided": unprovided,
        "refusal": (None if not unprovided else
                    "unprovided service(s): "
                    + ", ".join(unprovided)),
    }


class FakeHarness:
    """Deterministic in-memory services for held-out eval.

    Real services are swapped for fakes at the declared boundary:
    the tool under eval calls ``services['fs']('read', path=...)``
    and never reaches disk, network, wall clock or entropy. Every
    call is logged for the receipt; the log proves what the eval
    touched, and a fake pass is never live proof.
    """

    def __init__(self, needs: list[str],
                 fixtures: dict[str, Any] | None = None) -> None:
        self.needs = list(needs)
        self.fixtures = copy.deepcopy(fixtures or {})
        self.calls: list[dict[str, Any]] = []
        self._files: dict[str, Any] = dict(
            self.fixtures.get("fs") or {})
        self._kv: dict[str, Any] = dict(self.fixtures.get("kv") or {})
        self._rng = random.Random(self.fixtures.get("seed", 0))
        self.services: dict[str, Callable[..., Any]] = {}
        for need in self.needs:
            root = need.split(".")[0]
            if root not in self.services:
                self.services[root] = self._service(root)

    def _service(self, root: str) -> Callable[..., Any]:
        def call(op: str = "", **args: Any) -> Any:
            self.calls.append({"service": root, "op": op,
                               "args": sorted(args)})
            fixture = self.fixtures.get(root)
            if callable(fixture):
                return fixture(op, **args)
            if root == "clock":
                return self.fixtures.get("clock", 0)
            if root == "env":
                return (fixture or {}).get(args.get("name", ""))
            if root == "fs":
                if op in ("read", "get"):
                    return copy.deepcopy(
                        self._files.get(args.get("path", "")))
                if op in ("write", "put"):
                    self._files[args.get("path", "")] = copy.deepcopy(
                        args.get("body"))
                    return True
                if op == "list":
                    return sorted(self._files)
            if root == "http":
                table = fixture or {}
                key = args.get("url", "")
                if key not in table:
                    raise LookupError(
                        f"fake http has no fixture for {key!r}")
                return copy.deepcopy(table[key])
            if root == "kv":
                if op in ("get", "read"):
                    return copy.deepcopy(
                        self._kv.get(args.get("key", "")))
                if op in ("set", "put", "write"):
                    self._kv[args.get("key", "")] = copy.deepcopy(
                        args.get("value"))
                    return True
            if root == "log":
                return True
            if root == "random":
                return self._rng.random()
            raise LookupError(
                f"fake {root} does not implement op {op!r}")
        return call

    def receipt(self) -> dict[str, Any]:
        body = json.dumps(
            {"needs": self.needs, "calls": self.calls},
            sort_keys=True, separators=(",", ":"), default=str)
        return {
            "fake": True,
            "needs": list(self.needs),
            "services": sorted(self.services),
            "calls": len(self.calls),
            "call_log": copy.deepcopy(self.calls),
            "harness_hash": hashlib.sha256(body.encode()).hexdigest(),
            "note": ("fake-provide harness for eval only; a fake "
                     "pass is never live proof"),
        }


def fake_provide(needs: Any,
                 fixtures: Any = None) -> FakeHarness:
    """Build the fake-provide harness for a declared need list.

    Every need root must have a built-in fake or an owner fixture;
    an unknown service is refused by name, never silently stubbed.
    """
    wanted = normalize_effects("needs", needs)
    if fixtures is not None and not isinstance(fixtures, dict):
        raise ValueError("fixtures must be an object")
    fixtures = fixtures or {}
    unknown = sorted({n.split(".")[0] for n in wanted}
                     - set(FAKE_SERVICES) - set(fixtures))
    if unknown:
        raise ValueError(
            "no fake for service(s): " + ", ".join(unknown)
            + "; supply a fixture or provide the real service")
    return FakeHarness(wanted, fixtures)


__all__ = ["EFFECT_FIELDS", "FAKE_SERVICES", "FakeHarness",
           "effect_signature", "fake_provide", "normalize_effects",
           "provision_check", "validate_effects"]
