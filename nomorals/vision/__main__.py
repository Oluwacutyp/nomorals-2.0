"""``python -m nomorals.vision [action]``.

Standalone department surface: the wave-279 parity query
actions plus the original legacy verbs with no query flags
(their JSON shapes preserved via
``nomorals.vision.department.main``; no argv still runs the
legacy doctor). The local CLI is the owner-sovereign surface,
so scoped actions default to the local owner scope;
--tenant/--owner override. --home names the NM_HOME root.
Examples:
  python -m nomorals.vision status
  python -m nomorals.vision analyze --synthetic
  python -m nomorals.vision specialists --limit 2
  python -m nomorals.vision doctor
"""
from __future__ import annotations

import argparse
import json
import sys

from .department import main as _legacy_main
from .query import VISION_QUERY_ACTIONS, format_vision_query
from .query import vision_query

__all__ = ["main"]

_LEGACY = ("doctor", "capabilities", "analyze", "stats",
           "self-test", "demo", "speed-proof", "status")
_QUERY_FLAGS = ("--tenant", "--owner", "--home", "--contains",
                "--name", "--json-out", "--offset",
                "--synthetic", "--seed", "--width",
                "--height", "--image-b64", "--text",
                "--ocr-text", "--profile-kind", "--backends",
                "--limit")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self-test": "proof", "stats": "store",
            "info": "department",
            "capability-matrix": "matrix",
            "native-capabilities": "native",
            "backend-scores": "backends",
            "failure-digest": "failures",
            "document-kind": "classify",
            "screen-marks": "marks", "batch": "analyze_many"}


def main(argv: list[str] | None = None) -> int:
    argv = list(argv) if argv is not None else sys.argv[1:]
    if any(not isinstance(arg, str) for arg in argv):
        raise TypeError("argv must be a sequence of strings")
    if not argv:
        return _legacy_main([])
    has_query_flags = any(arg.split("=", 1)[0] in _QUERY_FLAGS
                          for arg in argv[1:])
    if not has_query_flags and argv[0] in _LEGACY:
        return _legacy_main(argv)
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.vision")
    parser.add_argument(
        "action", nargs="?", default="status",
        choices=list(VISION_QUERY_ACTIONS) + list(_ALIASES))
    parser.add_argument("words", nargs="*",
                        help="plain words / filter")
    for flag in ("text", "contains", "query", "name", "detail",
                 "mode", "profile-kind", "backend", "kind",
                 "language", "image-b64", "image2-b64",
                 "ocr-text", "answer"):
        parser.add_argument(f"--{flag}", default="")
    parser.add_argument("--backends", default="",
                        help="JSON list of backend names")
    parser.add_argument("--images-b64", default="",
                        help="JSON list of base64 images")
    parser.add_argument("--report", default="",
                        help="JSON native report object")
    for flag in ("seed", "width", "height", "workers", "psm"):
        parser.add_argument(f"--{flag}", type=int, default=None)
    for flag in ("latency-ms", "timeout-s"):
        parser.add_argument(f"--{flag}", type=float,
                            default=None)
    parser.add_argument("--success", action="store_true",
                        default=None)
    parser.add_argument("--failure", dest="success",
                        action="store_false", default=None)
    parser.add_argument("--synthetic", action="store_true",
                        default=None)
    parser.add_argument("--owner-lane", dest="owner",
                        action="store_true", default=None)
    parser.add_argument("--parallel", action="store_true",
                        default=None)
    parser.add_argument("--no-parallel", dest="parallel",
                        action="store_false", default=None)
    parser.add_argument("--use-cache", action="store_true",
                        default=None)
    parser.add_argument("--no-cache", dest="use_cache",
                        action="store_false", default=None)
    parser.add_argument("--home", default=None,
                        help="NM_HOME root")
    parser.add_argument("--tenant", dest="tenant_id",
                        default="local-cli")
    parser.add_argument("--owner", dest="owner_id",
                        default="owner")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--json-out", action="store_true")
    args = parser.parse_args(argv)
    action = _ALIASES.get(args.action, args.action)
    fields = {}
    json_keys = ("backends", "images_b64", "report")
    for key, value in vars(args).items():
        if key in ("action", "json_out", "words") + json_keys \
                or value in ("", None):
            continue
        fields[key] = value
    for key in json_keys:
        raw = getattr(args, key)
        if raw:
            try:
                fields[key] = json.loads(raw)
            except ValueError:
                print(f"--{key.replace('_', '-')} must be "
                      "valid JSON", file=sys.stderr)
                return 2
    if args.words:
        if action in ("command", "dispatch", "classify"):
            fields.setdefault(
                "ocr_text" if action == "classify" else "text",
                " ".join(args.words))
        elif action in ("specialists", "capabilities",
                        "backends", "cache", "native"):
            fields.setdefault("contains",
                              " ".join(args.words))
        elif action == "sizing":
            fields.setdefault("profile_kind", args.words[0])
        elif action in ("outcome_record", "hash_distance"):
            fields.setdefault("name", args.words[0])
        else:
            print(f"{action} takes no positional words",
                  file=sys.stderr)
            return 2
    out = vision_query(action, **fields)
    if args.json_out:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(format_vision_query(out),
              file=sys.stdout if out.get("ok") else sys.stderr)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
