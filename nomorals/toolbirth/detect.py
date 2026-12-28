"""Tool-birth slice 3: need detection, polyglot generation stub,
graph composition and the held-out eval gate.

Converges the slice-1/2 organ, never duplicates it: detection feeds
the existing need ledger (dedupe/ranking), generation emits a
deterministic department stub in the language fitness picks
(Python runnable in the existing sandbox runner; JavaScript/Go/Rust
stubs named not-runnable-here, never dressed as proven), composition
reads the registry's graph entries and proves a multi-step plan
routes through born tools, and the eval gate decides promotion from
sandbox + held-out proof bound to the exact source hash -- measured
regression blocks, owner override promotes labelled unverified and
recorded, never silent. No moral filtering, no category whitelist:
controls are owner sovereignty, anti-hijack and reliability only.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .effects import (effect_signature, normalize_effects,
                      provision_check)
from .need import LANES, normalize_capability
from .runner import source_hash
from .spec import validate_spec

SIGNAL_KINDS = ("owner_ask", "capability_miss", "repeated_failure",
                "benchmark_gap", "anticipation")
LANGUAGES = ("python", "javascript", "go", "rust")
_SIGNAL_FIELDS = {"kind", "capability", "evidence", "count", "lane"}
_KIND_PRIORITY = {"owner_ask": 100.0, "capability_miss": 50.0,
                  "repeated_failure": 40.0, "benchmark_gap": 30.0,
                  "anticipation": 20.0}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def detect_needs(signals: Any) -> list[dict[str, Any]]:
    """Unify failure/miss/ask signals into ranked need proposals.

    Same capability from several signals merges into one proposal
    (evidence and kinds unioned, highest priority kept, owner lane
    wins) so the ledger dedupes instead of birthing twice. Garbage
    shapes are refused by name; ``"false"``/bare-string/bool
    laundering never passes.
    """
    if isinstance(signals, (str, bytes)) or not isinstance(
            signals, (list, tuple)) or not signals:
        raise ValueError("signals must be a non-empty list of objects")
    merged: dict[str, dict[str, Any]] = {}
    for index, signal in enumerate(signals):
        if not isinstance(signal, dict):
            raise ValueError(f"signal {index} must be an object")
        unknown = sorted(set(signal) - _SIGNAL_FIELDS)
        if unknown:
            raise ValueError(
                f"signal {index} unknown field(s): {', '.join(unknown)}")
        kind = signal.get("kind")
        if kind not in SIGNAL_KINDS:
            raise ValueError(
                f"signal {index} kind must be one of "
                + ", ".join(SIGNAL_KINDS))
        capability = signal.get("capability")
        if not isinstance(capability, str) or not capability.strip() \
                or len(capability) > 512 \
                or any(ord(c) < 32 for c in capability):
            raise ValueError(f"signal {index} capability is not valid")
        count = signal.get("count", 1)
        if isinstance(count, bool) or not isinstance(count, int) \
                or count < 1:
            raise ValueError(f"signal {index} count must be an integer >= 1")
        lane = signal.get("lane")
        if lane is not None and lane not in LANES:
            raise ValueError(f"signal {index} lane is not a lane")
        evidence = signal.get("evidence") or []
        if isinstance(evidence, str):
            evidence = [evidence]
        if not isinstance(evidence, (list, tuple)) or any(
                not isinstance(e, str) or not e.strip() for e in evidence):
            raise ValueError(
                f"signal {index} evidence must be a list of strings")
        priority = _KIND_PRIORITY[kind] + min(count - 1, 20) * 2.0
        key = normalize_capability(capability)
        proposal = merged.get(key)
        if proposal is None:
            proposal = {
                "capability": capability.strip(),
                "source": kind,
                "lane": "owner" if kind == "owner_ask"
                        else (lane or "background"),
                "priority": priority,
                "evidence": [],
                "signal_kinds": [],
                "seen_count": 0,
            }
            merged[key] = proposal
        proposal["priority"] = max(proposal["priority"], priority)
        proposal["seen_count"] += count
        if kind == "owner_ask" or lane == "owner":
            proposal["lane"] = "owner"
            proposal["source"] = "owner_ask" if kind == "owner_ask" \
                else proposal["source"]
        if kind not in proposal["signal_kinds"]:
            proposal["signal_kinds"].append(kind)
        for item in evidence:
            text = item.strip()[:512]
            if text not in proposal["evidence"]:
                proposal["evidence"].append(text)
    return sorted(merged.values(),
                  key=lambda p: (-p["priority"], p["capability"]))


def _stub_source(spec: dict[str, Any], language: str) -> str:
    name = spec["name"].strip()
    inputs = [str(i).strip() for i in spec["inputs"]]
    outputs = [str(o).strip() for o in spec["outputs"]]
    if language == "python":
        return (
            f'"""{name}@{spec["version"]} -- born-tool stub.\n\n'
            f"Inputs: {', '.join(inputs)}. Outputs: "
            f"{', '.join(outputs)}.\nGenerated deterministically; "
            "unverified until sandbox + held-out eval prove it.\n"
            '"""\n\n\n'
            "def run(payload):\n"
            "    if not isinstance(payload, dict):\n"
            "        raise TypeError('payload must be an object')\n"
            f"    return {{{', '.join(repr(o) + ': payload.get(' + repr(o) + ')' for o in outputs)}}}\n"
        )
    if language == "javascript":
        outs = ", ".join(f"{o}: payload?.{o} ?? null" for o in outputs
                         if o.isidentifier())
        return (
            f"// {name}@{spec['version']} -- born-tool stub "
            "(unverified).\n"
            f"// Inputs: {', '.join(inputs)}. "
            f"Outputs: {', '.join(outputs)}.\n"
            f"export function run(payload) {{ return {{ {outs} }}; }}\n"
        )
    if language == "go":
        return (
            f"// {name}@{spec['version']} -- born-tool stub "
            "(unverified).\n"
            f"// Inputs: {', '.join(inputs)}. "
            f"Outputs: {', '.join(outputs)}.\n"
            "package main\n\n"
            "// Run is the born tool entry point.\n"
            "func Run(payload map[string]any) map[string]any {\n"
            "\tout := map[string]any{}\n"
            + "".join(f'\tout["{o}"] = payload["{o}"]\n'
                      for o in outputs)
            + "\treturn out\n}\n"
        )
    return (
        f"// {name}@{spec['version']} -- born-tool stub (unverified).\n"
        f"// Inputs: {', '.join(inputs)}. Outputs: "
        f"{', '.join(outputs)}.\n"
        "use std::collections::HashMap;\n\n"
        "pub fn run(payload: &HashMap<String, String>) "
        "-> HashMap<String, Option<String>> {\n"
        "    let mut out = HashMap::new();\n"
        + "".join(
            f'    out.insert("{o}".to_string(), '
            f'payload.get("{o}").cloned());\n' for o in outputs)
        + "    out\n}\n"
    )


def generate_stub(spec: Any, language: Any = "python") -> dict[str, Any]:
    """Deterministic polyglot department stub for a gated spec.

    The spec gate runs first (six dimensions, zero unknowns,
    tap-walk); a stub is generation, not proof -- verification stays
    ``unverified`` until sandbox + held-out eval bind its hash.
    """
    if not isinstance(language, str) \
            or language.strip().lower() not in LANGUAGES:
        raise ValueError(
            "language must be one of " + ", ".join(LANGUAGES))
    language = language.strip().lower()
    errors = validate_spec(spec)
    if errors:
        raise ValueError("spec gate refused: " + "; ".join(errors))
    source = _stub_source(spec, language)
    return {
        "name": spec["name"].strip(),
        "version": spec["version"].strip(),
        "language": language,
        "entrypoint": "run",
        "source": source,
        "source_hash": source_hash(source),
        "inputs": [str(i).strip() for i in spec["inputs"]],
        "outputs": [str(o).strip() for o in spec["outputs"]],
        "effects": effect_signature(spec),
        "runnable_in_sandbox": language == "python",
        "verification": "unverified",
        "note": ("generated stub; sandbox + held-out eval must prove "
                 "it before registration" if language == "python"
                 else "generated stub; this host's sandbox runner "
                      "proves Python only, so this stays unverified "
                      "until its own toolchain proves it"),
    }


def _str_list(label: str, value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)) \
            or any(not isinstance(v, str) or not v.strip()
                   for v in value):
        raise ValueError(f"{label} must be a list of non-empty strings")
    return [v.strip() for v in value]


def compose_graph(nodes: Any, *, want: Any = None,
                  have: Any = None,
                  provided: Any = None) -> dict[str, Any]:
    """Graph composition over registry graph entries.

    Edges route one born tool's declared outputs into another's
    declared inputs. With ``want``/``have`` a greedy plan proves a
    multi-step chain reaches the wanted outputs from what is already
    available, or names exactly what is missing -- never a guessed
    composition. Unknowns stay zero: dimensions were declared at
    the spec gate.
    """
    if isinstance(nodes, (str, bytes)) or not isinstance(
            nodes, (list, tuple)):
        raise ValueError("nodes must be a list of graph entries")
    wanted = _str_list("want", want)
    available = set(_str_list("have", have))
    offered = normalize_effects("provided", provided)
    clean: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("graph node must be an object")
        dims = node.get("dimensions") or {}
        fx = node.get("effects") or {}
        clean.append({
            "node": str(node.get("node") or node.get("name") or ""),
            "name": node.get("name"),
            "version": node.get("version"),
            "inputs": _str_list("inputs", dims.get("inputs")),
            "outputs": _str_list("outputs", dims.get("outputs")),
            "needs": normalize_effects(
                "needs", fx.get("needs", node.get("needs"))),
            "fails": normalize_effects(
                "fails", fx.get("fails", node.get("fails"))),
            "provides": normalize_effects(
                "provides", fx.get("provides",
                                     node.get("provides"))),
            "active": bool(node.get("active")),
            "verification": node.get("verification"),
        })
    edges = []
    for src in clean:
        for dst in clean:
            if src["node"] == dst["node"]:
                continue
            shared = sorted(set(src["outputs"]) & set(dst["inputs"]))
            if shared:
                edges.append({"from": src["node"], "to": dst["node"],
                              "via": shared})
    plan: list[str] = []
    if wanted:
        remaining = list(clean)
        progressed = True
        while progressed and not set(wanted) <= available:
            progressed = False
            for node in list(remaining):
                if set(node["inputs"]) <= available and \
                        provision_check(node["needs"],
                                        offered)["ok"]:
                    plan.append(node["node"])
                    available |= set(node["outputs"])
                    offered = normalize_effects(
                        "provided", offered + node["provides"])
                    remaining.remove(node)
                    progressed = True
    missing = sorted(set(wanted) - available) if wanted else []
    refusals = []
    for node in clean:
        check = provision_check(node["needs"], offered)
        if not check["ok"] and node["node"] not in plan:
            refusals.append({"node": node["node"],
                             "unprovided": check["unprovided"],
                             "refusal": check["refusal"]})
    unprovided = sorted({u for r in refusals
                         for u in r["unprovided"]})
    return {
        "nodes": clean,
        "edges": edges,
        "plan": plan,
        "want": wanted,
        "satisfied": (not missing and not refusals)
        if wanted else None,
        "missing": missing,
        "provided": offered,
        "unprovided": unprovided,
        "refusals": refusals,
        "unknowns": 0,
        "note": ("composition over declared dimensions only; a plan "
                 "is proof of routing, not live proof"),
    }


def eval_gate(*, sandbox: Any = None, eval_proof: Any = None,
              code: Any = None, owner_override: Any = None,
              min_pass_rate: Any = 1.0) -> dict[str, Any]:
    """Promotion gate over sandbox + held-out proof.

    Promote only when both proofs passed, bind the exact code hash,
    carry the sealed commitment, and show no measured regression.
    Anything else blocks by name. Owner override always wins
    (sovereignty) but promotes labelled ``unverified`` with the
    blocking reasons still recorded -- never silent.
    """
    if isinstance(min_pass_rate, bool) or not isinstance(
            min_pass_rate, (int, float)) \
            or not math.isfinite(min_pass_rate) \
            or not 0.0 <= min_pass_rate <= 1.0:
        raise ValueError("min_pass_rate must be a finite number in [0, 1]")
    reasons: list[str] = []
    digest = None
    if code is not None:
        if not isinstance(code, str) or not code.strip():
            reasons.append("code_missing")
        else:
            digest = source_hash(code)
    if not isinstance(sandbox, dict):
        reasons.append("sandbox_proof_missing")
    else:
        if sandbox.get("ok") is not True:
            reasons.append("sandbox_not_passed")
        if digest and sandbox.get("source_hash") != digest:
            reasons.append("sandbox_hash_mismatch")
    if not isinstance(eval_proof, dict):
        reasons.append("held_out_eval_missing")
    else:
        if eval_proof.get("regression") is True:
            reasons.append("held_out_regression")
        rate = eval_proof.get("pass_rate")
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) \
                or not math.isfinite(rate):
            reasons.append("held_out_pass_rate_unknown")
        elif rate < min_pass_rate:
            reasons.append("held_out_below_gate")
        if eval_proof.get("all_passed") is not True \
                and min_pass_rate >= 1.0:
            if "held_out_below_gate" not in reasons:
                reasons.append("held_out_not_all_passed")
        commitment = eval_proof.get("commitment")
        if not isinstance(commitment, str) \
                or not _HEX64.fullmatch(commitment.lower()):
            reasons.append("held_out_commitment_missing")
        if digest and eval_proof.get("source_hash") != digest:
            reasons.append("eval_hash_mismatch")
    override = bool(owner_override) and owner_override is not False
    if not reasons:
        decision, verification = "promote", "verified"
    elif override:
        decision, verification = "promote_unverified", "unverified"
    else:
        decision, verification = "blocked", "unverified"
    return {
        "decision": decision,
        "verification": verification,
        "reasons": reasons,
        "owner_override": override,
        "min_pass_rate": float(min_pass_rate),
        "source_hash": digest,
        "note": ("gate over sandbox + held-out receipts; promotion "
                 "is not live proof"),
    }


__all__ = ["LANGUAGES", "SIGNAL_KINDS", "compose_graph",
           "detect_needs", "eval_gate", "generate_stub"]
