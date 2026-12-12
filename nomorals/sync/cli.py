"""``nm sync`` implementation, package-local.

``main(argv, context_factory)`` is the whole command; the cmdline
dispatch only has to register the ``sync`` verb and hand argv
through (``argv`` excludes the ``sync`` word itself). Push only
pushes and pull only pulls — the old inline CLI ran a full
two-way sync for both verbs.

Exit codes: 0 ok, 1 not-found / failed run, 2 usage, 3 no peer
configured. ``--json`` anywhere prints the operation dict.
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable

from . import producers, surface

__all__ = ["main", "USAGE"]

USAGE = """usage: nm sync status [--json]
       nm sync keys [--json]
       nm sync get <key> [--json]
       nm sync put <key> <json-object>
       nm sync delete <key>
       nm sync push|pull|both [--peer-db PATH | --hub [--hub-url URL]] [--json]
       nm sync preview [push|pull|both] [--peer-db PATH | --hub] [--json]
       nm sync history [n] [--json]
       nm sync gc [apply] [--json]
       nm sync digest [--peer-db PATH | --hub] [--json]
       nm sync peer [--peer-db PATH | --hub] [--json]
       nm sync publish|apply [--json]
       nm sync auto [status|on|off] [--json]
       nm sync ns list|create <name> [--type map|list|counter]|get <name>
       nm sync ns put <name> <key> <json-value>
       nm sync ns append <name> <json-value> [--id ID]
       nm sync ns incr <name> [amount]
       nm sync ns merge [--peer-db PATH | --hub [--hub-url URL]] [--json]
       nm sync ns conflicts [name] [--json]
       nm sync ns resolve <name> <key> <json-value>
       nm sync ns delete <name>"""


def _emit(out: dict[str, Any], as_json: bool, text: str = "") -> int:
    if as_json:
        print(json.dumps(out, indent=2, default=str))
    elif text:
        print(text)
    elif out.get("ok"):
        print(json.dumps(out, indent=2, default=str))
    if out.get("ok"):
        return 0
    if not as_json:
        print(out.get("error", "sync failed"), file=sys.stderr)
    return 3 if "no sync peer" in str(out.get("error", "")) \
        or "no hub URL" in str(out.get("error", "")) else 1


def main(argv: list[str],
         context_factory: Callable[[], Any] | Any) -> int:
    """Run ``nm sync <argv>``. ``context_factory`` is a callable
    returning the context, or the context itself."""
    context = context_factory() if callable(context_factory) \
        else context_factory
    words = list(argv or [])
    as_json = "--json" in words
    words = [w for w in words if w != "--json"]
    if not words:
        print(USAGE, file=sys.stderr)
        return 2
    session = surface.build_session(context)
    rest, opts = surface._extract_flags(words[1:])
    verb = words[0].lower()

    if verb == "status":
        out = surface.status_op(session)
        return _emit(out, as_json, out["format"])
    if verb == "keys":
        keys = session.store.keys()
        return _emit({"ok": True, "keys": keys}, as_json,
                     "\n".join(keys))
    if verb == "get":
        if not rest:
            print("usage: nm sync get <key>", file=sys.stderr)
            return 2
        rec = session.store.get(rest[0])
        if rec is None:
            print(f"no such key: {rest[0]}", file=sys.stderr)
            return 1
        return _emit({"ok": True, "key": rec.key, "value": rec.value,
                      "device_id": rec.device_id, "seq": rec.seq},
                     as_json,
                     json.dumps(rec.value, indent=2, default=str))
    if verb == "put":
        if len(rest) < 2:
            print("usage: nm sync put <key> <json-object>",
                  file=sys.stderr)
            return 2
        try:
            value = json.loads(rest[1])
        except ValueError as exc:
            print(f"invalid JSON value: {exc}", file=sys.stderr)
            return 2
        if not isinstance(value, dict):
            print("value must be a JSON object", file=sys.stderr)
            return 2
        try:
            rec = session.store.put(rest[0], value)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return _emit({"ok": True, "key": rec.key, "seq": rec.seq},
                     as_json, f"ok seq={rec.seq}")
    if verb == "delete":
        if not rest:
            print("usage: nm sync delete <key>", file=sys.stderr)
            return 2
        rec = session.store.delete(rest[0])
        return _emit({"ok": True, "key": rest[0], "seq": rec.seq},
                     as_json,
                     f"ok seq={rec.seq} (tombstone, replicates on "
                     "next push)")
    if verb in ("push", "pull", "both"):
        out = surface.run_sync(session, verb, **opts)
        result = out.get("result") or {}
        text = (f"pushed {result.get('pushed', 0)}, "
                f"pulled {result.get('pulled', 0)}, "
                f"conflicts {result.get('conflicts_resolved', 0)}"
                if out.get("ok") else "")
        return _emit(out, as_json, text)
    if verb == "preview":
        direction = rest[0].lower() if rest else "both"
        out = surface.preview_op(session, direction, **opts)
        return _emit(out, as_json, out.get("format", ""))
    if verb == "history":
        limit = None
        if rest:
            try:
                limit = int(rest[0])
            except ValueError:
                print(f"history limit must be an integer, got {rest[0]!r}",
                      file=sys.stderr)
                return 2
        out = surface.history_op(session, limit=limit)
        text = "\n".join(
            f"{'ok' if r['ok'] else 'FAIL'} {r['direction']} "
            f"{r['peer_id']} pushed={r['pushed']} pulled={r['pulled']} "
            f"conflicts={r['conflicts']} {r['duration_s']:.2f}s"
            + (f" {r['error']}" if r["error"] else "")
            for r in out["history"]) or "no sync runs recorded yet"
        return _emit(out, as_json, text)
    if verb == "gc":
        out = surface.gc_op(session, apply=bool(
            rest and rest[0].lower() == "apply"))
        return _emit(out, as_json,
                     f"tombstones={out['tombstones_total']} "
                     f"eligible={out['eligible']} "
                     f"deleted={out['deleted']} "
                     f"dry_run={out['dry_run']}")
    if verb == "digest":
        out = surface.digest_op(session, **opts)
        text = out["digest"]
        if "peer_digest" in out:
            text += (f"\npeer {out['peer_digest']}\n"
                     f"converged={out['converged']}")
        return _emit(out, as_json, text)
    if verb == "peer":
        out = surface.peer_info_op(session, **opts)
        return _emit(out, as_json)
    if verb == "publish":
        return _emit(producers.publish_from_context(
            context, session.store, session.device_id), as_json)
    if verb == "apply":
        return _emit(producers.apply_to_context(
            context, session.store, session.device_id), as_json)
    if verb == "auto":
        from . import jobs

        sub = rest[0].lower() if rest else "status"
        if sub == "on":
            out = jobs.start_autosync(context, session.cfg)
        elif sub == "off":
            out = jobs.stop_autosync(context)
        else:
            out = jobs.autosync_stats(context)
        return _emit(out, as_json)
    if verb == "ns":
        return _main_ns(session, rest, opts, as_json)
    print(f"unknown sync verb: {verb}\n{USAGE}", file=sys.stderr)
    return 2


def _main_ns(session: Any, words: list[str], opts: dict[str, Any],
             as_json: bool) -> int:
    if not words:
        print(USAGE, file=sys.stderr)
        return 2
    sub = words[0].lower()
    rest = words[1:]
    name = rest[0] if rest else ""

    def flag(flag_name: str, default: str = "") -> str:
        for i, word in enumerate(rest):
            if word == flag_name and i + 1 < len(rest):
                return rest[i + 1]
        return default

    if sub == "list":
        out = surface.ns_op(session, "list")
        text = "\n".join(
            f"{e['name']} ({e['kind']}): "
            f"{json.dumps(e['value'], default=str)}"
            for e in out["namespaces"])
        return _emit(out, as_json, text)
    if sub == "create":
        if not name:
            print("usage: nm sync ns create <name> "
                  "[--type map|list|counter]", file=sys.stderr)
            return 2
        kind = flag("--type", rest[1] if len(rest) > 1
                    and not rest[1].startswith("--") else "map")
        out = surface.ns_op(session, "create", name=name, kind=kind)
        if not out.get("ok") and "already exists as" in str(
                out.get("error", "")):
            print(out["error"], file=sys.stderr)
            return 2
        return _emit(out, as_json,
                     f"namespace {name!r} ({kind}) "
                     + ("already exists" if out.get("already")
                        else "created") if out.get("ok") else "")
    if sub == "get":
        if not name:
            print("usage: nm sync ns get <name>", file=sys.stderr)
            return 2
        out = surface.ns_op(session, "get", name=name)
        return _emit(out, as_json,
                     json.dumps(out.get("value"), indent=2,
                                default=str) if out.get("ok") else "")
    if sub in ("put", "append", "resolve"):
        need = 3 if sub in ("put", "resolve") else 2
        if len(rest) < need:
            print(f"usage: nm sync ns {sub} <name> "
                  + ("<key> " if need == 3 else "") + "<json-value>",
                  file=sys.stderr)
            return 2
        raw = rest[2] if need == 3 else rest[1]
        try:
            value = json.loads(raw)
        except ValueError as exc:
            print(f"invalid JSON value: {exc}", file=sys.stderr)
            return 2
        out = surface.ns_op(
            session, sub, name=name,
            key=rest[1] if need == 3 else "", value=value,
            item_id=flag("--id", ""))
        detail = ""
        if out.get("ok"):
            bits = [f"ok {name}"]
            if sub == "append":
                bits.append(f"id={flag('--id', '') or out.get('item_id', '')}")
            if need == 3:
                bits.append(f"{rest[1]}={json.dumps(value, default=str)}")
            else:
                bits.append(json.dumps(value, default=str))
            detail = " ".join(b for b in bits if b)
        return _emit(out, as_json, detail)
    if sub == "incr":
        if not name:
            print("usage: nm sync ns incr <name> [amount]",
                  file=sys.stderr)
            return 2
        try:
            amount = int(rest[1]) if len(rest) > 1 else 1
        except ValueError:
            print(f"incr amount must be an integer, got {rest[1]!r}",
                  file=sys.stderr)
            return 2
        out = surface.ns_op(session, "incr", name=name, amount=amount)
        return _emit(out, as_json,
                     f"ok {name} = {out.get('total')}"
                     if out.get("ok") else "")
    if sub == "merge":
        out = surface.ns_op(session, "merge", **opts)
        text = ""
        if out.get("ok"):
            names = ", ".join(out["merged"]) or "—"
            text = f"merged {len(out['merged'])} namespace(s): {names}"
            if out["new_conflicts"]:
                text += f", {len(out['new_conflicts'])} new conflict(s)"
        return _emit(out, as_json, text)
    if sub == "conflicts":
        out = surface.ns_op(session, "conflicts", name=name)
        text = "\n".join(
            f"conflict {c['namespace']} {c['kind']} {c['key']}: "
            f"{json.dumps(c['values'], default=str)} "
            f"(kept {json.dumps(c['resolved_to'], default=str)})"
            for c in out.get("conflicts", [])) or "no open conflicts"
        return _emit(out, as_json, text)
    if sub == "delete":
        if not name:
            print("usage: nm sync ns delete <name>", file=sys.stderr)
            return 2
        out = surface.ns_op(session, "delete", name=name)
        return _emit(out, as_json,
                     f"deleted namespace {name!r} (tombstone)"
                     if out.get("ok") else "")
    print(f"unknown sync ns verb: {sub}\n{USAGE}", file=sys.stderr)
    return 2
