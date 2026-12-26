"""``nm mesh`` — device mesh: nodes, presence, task dispatch."""
from __future__ import annotations

__all__ = [
    "_cmd_mesh",
    "_cmd_mesh_department",
    "_cmd_mesh_shard_composition",
    "_cmd_mesh_serve",
]

import json
import sys
from typing import Any


def _transport(context: Any, words: list[str]):
    """Local transport by default; ``--hub`` (or NM_HUB_URL) switches to
    the remote hub over HTTP."""
    settings = getattr(context, "settings", None)
    hub_cfg = getattr(settings, "hub", None)
    hub_url = (getattr(hub_cfg, "url", "") or "").strip()
    use_hub = "--hub" in words or bool(hub_url)
    if use_hub:
        from ...mesh import HttpTransport
        url = hub_url or (_flag(words, "--hub-url") or "").strip()
        if not url:
            raise ValueError(
                "mesh: --hub needs a hub URL — set NM_HUB_URL or pass "
                "--hub-url <url>")
        token = (getattr(hub_cfg, "token", "") or "")
        timeout = float(getattr(hub_cfg, "request_timeout", 15.0) or 15.0)
        return HttpTransport(url, token=token, timeout=timeout)
    from ...mesh import LocalTransport
    from ...storage.db import Database
    db = getattr(context, "db", None)
    if db is None:
        db = Database(str(_home(context) / "nomorals.db"))
    return LocalTransport(db)


def _home(context: Any):
    """NM_HOME / settings.home — never silently the real ~/.nomorals
    (isolated runs and owner-pinned homes must be honoured)."""
    import os
    from pathlib import Path
    settings = getattr(context, "settings", None)
    raw = (getattr(settings, "home", "") or ""
           or os.environ.get("NM_HOME") or "~/.nomorals")
    home = Path(str(raw)).expanduser()
    home.mkdir(parents=True, exist_ok=True)
    return home


def _csv_flag(words: list[str], name: str) -> list[str]:
    raw = _flag(words, name)
    return [x.strip() for x in (raw or "").split(",") if x.strip()]


def _labels_flag(words: list[str], name: str = "--labels") -> dict[str, str]:
    labels: dict[str, str] = {}
    for pair in _csv_flag(words, name):
        if "=" in pair:
            key, _, value = pair.partition("=")
            labels[key.strip()] = value.strip()
    return labels


def _flag(words: list[str], name: str) -> str | None:
    """Value of ``--name value`` in a word list, or None."""
    if name in words:
        i = words.index(name)
        if i + 1 < len(words):
            return words[i + 1]
    return None


def _parse_json_arg(raw: str, what: str) -> Any:
    """Parse a JSON CLI arg; raises ValueError with a clean message."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON for {what}: {exc}") from exc


def _mesh_query(context: Any, words: list[str], action: str,
                **kwargs: Any) -> dict[str, Any]:
    """Delegate to the composed mesh_query (wave 216): the CLI,
    brain tool, chat verb and endpoint share one organ surface.
    ``--hub``/``--hub-url`` select the remote hub; a configured
    hub URL in settings does too (legacy CLI behaviour)."""
    import os
    from ...tools.mesh import mesh_query
    hub_url = (_flag(words, "--hub-url") or "").strip()
    if "--hub" in words and not hub_url:
        settings = getattr(context, "settings", None)
        hub_cfg = getattr(settings, "hub", None)
        configured = (getattr(hub_cfg, "url", "") or "").strip()
        if not configured and not (
                os.environ.get("NM_HUB_URL") or "").strip():
            return {"ok": False, "error_kind": "bad_input",
                    "error": "mesh: --hub needs a hub URL — set "
                             "NM_HUB_URL or pass --hub-url <url>"}
    return mesh_query(action, context=context, hub_url=hub_url,
                      limit=1000, **kwargs)


def _mesh_fail(out: dict[str, Any], prefix: str = "mesh") -> int:
    print(f"{prefix}: {out.get('error') or 'failed'}",
          file=sys.stderr)
    return 2 if out.get("error_kind") == "bad_input" else 1


def _cmd_mesh(args: Any, context: Any) -> int:
    """Route ``nm mesh <verb>`` through mesh_query."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        print("usage: nm mesh status|home|actions|errors [--json]\n"
              "       nm mesh nodes [--all|--suspect] [--json] [--hub]\n"
              "       nm mesh serve [--host H] [--port P]  (start the device hub)\n"
              "       nm mesh register <name> [--platform P] "
              "[--capabilities a,b] [--labels k=v,..] [--hub]\n"
              "       nm mesh heartbeat <node-id> [--hub] | "
              "deregister <node-id> | node <node-id>\n"
              "       nm mesh labels <node-id> --labels k=v,..\n"
              "       nm mesh dispatch <task-type> [--target NODE] "
              "[--capabilities a,b] [--labels k=v] [--priority N] "
              "[--delay S] [--dedupe KEY] [--expire S] "
              "[--json-args '{}'] [--hub]\n"
              "       nm mesh poll <node-id> [--batch N] [--json] [--hub]\n"
              "       nm mesh complete <job-id> [--result JSON] [--hub]\n"
              "       nm mesh fail <job-id> [--error MSG] [--no-retry] [--hub]\n"
              "       nm mesh cancel <job-id> | result <job-id> | "
              "wait <job-id> [--timeout S] | progress <job-id>\n"
              "       nm mesh task-heartbeat <job-id> <node-id>\n"
              "       nm mesh stats [--json] | dead [--json] | "
              "retry-dead <job-id> | live|orphans [--json]\n"
              "       nm mesh pending [--node ID] [--json]\n"
              "       nm mesh prune [--stale-after SEC] [--retarget] | "
              "retarget [--to NODE] | reclaim | reap\n"
              "       nm mesh peers [--probe] [--json]\n"
              "       nm mesh shard [health|qa|speed|demo|learning] [--json]\n"
              "       nm mesh shard peers|status|attach|submit|get|"
              "ownership|membership|rebalance|retry-outbox "
              "[--peers node=url,..] [--json]\n"
              "       nm mesh department [health|qa|speed|learning] [--json]\n"
              "  --hub uses the remote hub (NM_HUB_URL) instead of "
              "the local database.",
              file=sys.stderr)
        return 2
    verb = words[0].lower()
    as_json = bool(getattr(args, "json", False))
    if verb in ("shard", "department"):
        return _cmd_mesh_department(words, as_json, context)
    if verb == "serve":
        return _cmd_mesh_serve(context, words)

    def emit(out: dict[str, Any]) -> None:
        print(json.dumps(out, indent=2, default=str))

    def num(flag: str, cast: Any, default: Any = None) -> Any:
        raw = _flag(words, flag)
        if raw is None:
            return default
        try:
            return cast(raw)
        except ValueError:
            raise ValueError(f"{flag} must be a number") from None

    try:
        if verb in ("status", "home", "actions", "errors",
                    "department-status"):
            action = ("department" if verb == "department-status"
                      else verb)
            out = _mesh_query(
                context, words, action,
                query=words[1] if len(words) > 1
                and not words[1].startswith("--") else "")
            if not out.get("ok"):
                return _mesh_fail(out)
            emit(out) if as_json else print(out["reply"])
            return 0
        if verb == "nodes":
            action = ("all_nodes" if "--all" in words else
                      "suspect" if "--suspect" in words else "nodes")
            out = _mesh_query(context, words, action)
            if not out.get("ok"):
                return _mesh_fail(out)
            nodes = out["nodes"]
            if as_json:
                print(json.dumps(nodes, indent=2, default=str))
            else:
                if not nodes:
                    print("no active nodes")
                for n in nodes:
                    print(f"{n['node_id'][:8]}  {n['name']}  "
                          f"({n['platform']})  seen "
                          f"{n.get('age_seconds', 0):.0f}s ago")
            return 0
        if verb == "register":
            if len(words) < 2:
                print("usage: nm mesh register <name> "
                      "[--platform P]", file=sys.stderr)
                return 2
            out = _mesh_query(
                context, words, "register", name=words[1],
                platform=_flag(words, "--platform") or "",
                capabilities=_csv_flag(words, "--capabilities")
                or None,
                labels=_labels_flag(words) or None)
            if not out.get("ok"):
                return _mesh_fail(out, "mesh register")
            print(out["node"]["node_id"])
            return 0
        if verb in ("heartbeat", "deregister", "node"):
            if len(words) < 2:
                print(f"usage: nm mesh {verb} <node-id>",
                      file=sys.stderr)
                return 2
            out = _mesh_query(context, words, verb, node=words[1])
            if not out.get("ok"):
                return _mesh_fail(out)
            emit(out) if as_json and verb == "node" else print(
                out["reply"] if verb == "node" else "ok")
            return 0
        if verb == "labels":
            if len(words) < 2:
                print("usage: nm mesh labels <node-id> "
                      "--labels k=v,..", file=sys.stderr)
                return 2
            out = _mesh_query(context, words, "labels",
                              node=words[1],
                              labels=_labels_flag(words))
            if not out.get("ok"):
                return _mesh_fail(out)
            print(out["reply"])
            return 0
        if verb == "dispatch":
            if len(words) < 2:
                print("usage: nm mesh dispatch <task-type> "
                      "[--target NODE]", file=sys.stderr)
                return 2
            rest = words[2:]
            payload: dict[str, Any] = {}
            raw_args = _flag(rest, "--json-args")
            if raw_args is not None:
                payload = _parse_json_arg(raw_args, "--json-args")
                if not isinstance(payload, dict):
                    print("--json-args must be a JSON object",
                          file=sys.stderr)
                    return 2
            import socket
            origin = getattr(context, "device_id", None) \
                or socket.gethostname()
            out = _mesh_query(
                context, words, "dispatch", task_type=words[1],
                payload=payload, origin_node=origin,
                target_node=_flag(rest, "--target") or "",
                priority=num("--priority", int, 0),
                delay=num("--delay", float, 0.0),
                max_attempts=num("--max-attempts", int, 5),
                dedupe_key=_flag(rest, "--dedupe") or "",
                expire_after=num("--expire", float),
                target_capabilities=_csv_flag(
                    rest, "--capabilities") or None,
                target_labels=_labels_flag(rest) or None)
            if not out.get("ok"):
                return _mesh_fail(out, "mesh dispatch")
            print(out["job_id"])
            return 0
        if verb == "poll":
            if len(words) < 2:
                print("usage: nm mesh poll <node-id> [--batch N]",
                      file=sys.stderr)
                return 2
            batch = num("--batch", int, 5)
            if batch < 1:
                print("--batch must be >= 1", file=sys.stderr)
                return 2
            out = _mesh_query(context, words, "poll",
                              node=words[1], batch=batch)
            if not out.get("ok"):
                return _mesh_fail(out)
            tasks = out["tasks"]
            if as_json:
                print(json.dumps(tasks, indent=2, default=str))
            else:
                if not tasks:
                    print("no tasks")
                for x in tasks:
                    where = x["target_node"] or "broadcast"
                    print(f"{x['job_id']}  {x['task_type']}  -> "
                          f"{where}  (from {x['origin_node']}, "
                          f"attempt {x['attempts']})")
            return 0
        if verb == "complete":
            if len(words) < 2:
                print("usage: nm mesh complete <job-id> "
                      "[--result JSON]", file=sys.stderr)
                return 2
            result = None
            raw = _flag(words, "--result")
            if raw is not None:
                result = _parse_json_arg(raw, "--result")
            out = _mesh_query(context, words, "complete",
                              job_id=words[1], result=result)
            if not out.get("ok"):
                return _mesh_fail(out)
            print("ok")
            return 0
        if verb == "fail":
            if len(words) < 2:
                print("usage: nm mesh fail <job-id> "
                      "[--error MSG] [--no-retry]", file=sys.stderr)
                return 2
            out = _mesh_query(
                context, words, "fail", job_id=words[1],
                error=_flag(words, "--error") or "",
                retry="--no-retry" not in words)
            if not out.get("ok"):
                return _mesh_fail(out)
            print("ok")
            return 0
        if verb == "task-heartbeat":
            if len(words) < 3:
                print("usage: nm mesh task-heartbeat <job-id> "
                      "<node-id>", file=sys.stderr)
                return 2
            out = _mesh_query(context, words, "task_heartbeat",
                              job_id=words[1], node=words[2])
            if not out.get("ok"):
                return _mesh_fail(out)
            print("ok")
            return 0
        if verb in ("cancel", "retry-dead"):
            if len(words) < 2:
                print(f"usage: nm mesh {verb} <job-id>",
                      file=sys.stderr)
                return 2
            action = "cancel" if verb == "cancel" else "retry_dead"
            out = _mesh_query(context, words, action,
                              job_id=words[1])
            if not out.get("ok"):
                word = ("cancelled" if verb == "cancel"
                        else "replayed")
                print(f"not {word} ({out.get('error')})")
                return 1
            print("cancelled" if verb == "cancel" else "replayed")
            return 0
        if verb in ("result", "wait", "progress"):
            if len(words) < 2:
                print(f"usage: nm mesh {verb} <job-id>",
                      file=sys.stderr)
                return 2
            kwargs: dict[str, Any] = {"job_id": words[1]}
            if verb == "wait":
                kwargs["timeout"] = num("--timeout", float, 30.0)
            out = _mesh_query(context, words, verb, **kwargs)
            if not out.get("ok"):
                if out.get("mesh_code") == "timeout":
                    print("timed out waiting for task",
                          file=sys.stderr)
                    return 1
                return _mesh_fail(out)
            value = (out.get("progress") if verb == "progress"
                     else out.get("result"))
            print(json.dumps(value, indent=2, default=str)
                  if as_json or not isinstance(value, str)
                  else value)
            return 0
        if verb in ("stats", "dead", "live", "orphans"):
            out = _mesh_query(context, words, verb)
            if not out.get("ok"):
                return _mesh_fail(out)
            if verb == "stats":
                print(json.dumps(out["stats"], indent=2,
                                 default=str))
            elif as_json:
                print(json.dumps(out["tasks"], indent=2,
                                 default=str))
            elif not out["tasks"]:
                print(f"no {verb} tasks" if verb != "dead"
                      else "no dead-letter tasks")
            else:
                for x in out["tasks"]:
                    print(f"{x['job_id']}  {x['task_type']}  "
                          f"{x.get('status', '')}")
            return 0
        if verb == "pending":
            node = _flag(words, "--node")
            out = _mesh_query(context, words, "pending",
                              node=node or "")
            if not out.get("ok"):
                return _mesh_fail(out)
            count = out["pending_count"]
            if as_json:
                print(json.dumps({"node": node, "pending": count}))
            else:
                scope = f"node {node}" if node else "all mesh topics"
                print(f"{count} pending task(s) for {scope}")
            return 0
        if verb == "prune":
            stale = num("--stale-after", float, 1200.0)
            out = _mesh_query(
                context, words, "prune", stale_after=stale,
                retarget=True if "--retarget" in words else None)
            if not out.get("ok"):
                return _mesh_fail(out)
            print(f"pruned {out['pruned']} node(s)")
            if out.get("retargeted") is not None:
                print(f"retargeted {out['retargeted']} orphaned "
                      "task(s) to broadcast")
            return 0
        if verb in ("retarget", "reclaim", "reap"):
            kwargs = ({"to_node": _flag(words, "--to") or ""}
                      if verb == "retarget" else {})
            out = _mesh_query(context, words, verb, **kwargs)
            if not out.get("ok"):
                return _mesh_fail(out)
            emit(out) if as_json else print(out["reply"])
            return 0
        if verb == "peers":
            out = _mesh_query(
                context, words, "peers",
                probe=True if "--probe" in words else None)
            if not out.get("ok"):
                return _mesh_fail(out)
            emit(out) if as_json else print(out["reply"])
            return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"unknown mesh verb: {verb}", file=sys.stderr)
    return 2


_SHARD_COMPOSITION_VERBS = {
    "peers", "status", "attach", "submit", "get", "ownership",
    "membership", "rebalance", "retry-outbox",
}


def _cmd_mesh_department(words: list[str], as_json: bool,
                         context: Any = None) -> int:
    """``nm mesh shard|department [health|qa|speed|demo|learning]``
    — standalone multi-box shard proof, no DB/context boot.
    Composition verbs (peers/status/attach/submit/get/ownership/
    membership/rebalance/retry-outbox) ride the production
    composition root against the configured peer hubs."""
    verb = words[0]
    action = words[1].lower() if len(words) > 1 else "health"
    if verb == "shard" and action in _SHARD_COMPOSITION_VERBS:
        return _cmd_mesh_shard_composition(words, as_json, context)
    if verb == "shard":
        from ...mesh import shard as shard_mod
        actions = {"health": shard_mod.health, "qa": shard_mod.qa_self_check,
                   "speed": shard_mod.speed_proof,
                   "demo": shard_mod.demo,
                   "learning": shard_mod.learning_stats}
    else:
        from ...mesh import department as dept_mod
        actions = {"health": dept_mod.health,
                   "qa": dept_mod.qa_self_check,
                   "speed": dept_mod.speed_proof,
                   "demo": dept_mod.demo,
                   "learning": dept_mod.learning_stats,
                   "status": dept_mod.department_status}
    fn = actions.get(action)
    if fn is None:
        print(f"usage: nm mesh {verb} "
              f"[{'|'.join(sorted(actions))}] [--json]",
              file=sys.stderr)
        return 2
    data = fn()
    if as_json:
        print(json.dumps(data, indent=2, default=str))
    else:
        ok = data.get("ok", True)
        print(f"mesh {verb} {action}: {'ok' if ok else 'FAILED'}")
        for check in data.get("checks") or []:
            mark = "ok  " if check.get("ok") else "FAIL"
            print(f"  {mark} {check.get('name')}")
        if action in ("speed", "demo", "learning"):
            print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


def _shard_token(context: Any) -> str:
    settings = getattr(context, "settings", None)
    hub_cfg = getattr(settings, "hub", None)
    return (getattr(hub_cfg, "token", "") or "")


def _cmd_mesh_shard_composition(words: list[str], as_json: bool,
                                context: Any) -> int:
    """Production shard composition verbs (peer discovery / boot
    attach / owner submit-get-ownership-rebalance over the wire)."""
    from ...mesh import composition as comp

    action = words[1].lower()
    rest = words[2:]
    home = _home(context)
    peers = _flag(rest, "--peers")
    token = _shard_token(context)

    def emit(data: Any) -> None:
        print(json.dumps(data, indent=2, default=str))

    try:
        if action == "peers":
            add = _flag(rest, "--add")
            remove = _flag(rest, "--remove")
            if add:
                parsed = comp.parse_peers(add)
                for node, url in parsed.items():
                    comp.register_peer(node, url, home=home)
            if remove:
                comp.unregister_peer(remove, home=home)
            data = comp.shard_status(
                peers=peers, home=home, token=token,
                probe="--no-probe" not in rest)
            emit(data)
            return 0
        if action == "status":
            data = comp.shard_status(peers=peers, home=home,
                                     token=token)
            emit(data)
            return 0
        # Every remaining verb attaches this machine (ephemeral in
        # the CLI process; `nm mesh serve` boots attached for the
        # hub's lifetime).
        composition = comp.attach_shard(
            _flag(rest, "--node"), peers=peers, home=home,
            token=token, db_path=_flag(rest, "--db"))
        try:
            if action == "attach":
                data = composition.status()
                data["note"] = ("ephemeral CLI attach (probe + "
                                "gossip + outbox heal done); "
                                "nm mesh serve boots attached "
                                "persistently")
                emit(data)
                return 0
            if action == "submit":
                positional = [w for w in rest
                              if not w.startswith("--")]
                if not positional:
                    print("usage: nm mesh shard submit <key> "
                          "[--json-payload '{}'] [--owner]",
                          file=sys.stderr)
                    return 2
                payload: dict[str, Any] = {}
                raw = _flag(rest, "--json-payload")
                if raw is not None:
                    payload = _parse_json_arg(raw, "--json-payload")
                    if not isinstance(payload, dict):
                        print("--json-payload must be a JSON object",
                              file=sys.stderr)
                        return 2
                receipt = composition.submit(
                    positional[0], payload,
                    owner_priority="--owner" in rest,
                    force_owner=_flag(rest, "--force-owner") or "")
                emit(receipt.to_dict())
                return 0 if receipt.state in ("applied",
                                               "duplicate") else 1
            if action == "get":
                positional = [w for w in rest
                              if not w.startswith("--")]
                if not positional:
                    print("usage: nm mesh shard get <key>",
                          file=sys.stderr)
                    return 2
                value = composition.get(positional[0])
                emit({"key": positional[0], "value": value})
                return 0 if value is not None else 1
            if action == "ownership":
                emit({"node_id": composition.node_id,
                      "ownership": composition.ownership()})
                return 0
            if action == "membership":
                emit({"node_id": composition.node_id,
                      "membership": composition.membership()})
                return 0
            if action == "rebalance":
                force: dict[int, str] = {}
                for pair in _csv_flag(rest, "--force"):
                    shard, sep, node = pair.partition("=")
                    if not sep:
                        print(f"invalid --force {pair!r} "
                              "(expected shard=node)",
                              file=sys.stderr)
                        return 2
                    force[int(shard)] = node
                emit(composition.rebalance(force=force or None))
                return 0
            if action == "retry-outbox":
                receipts = composition.retry_outbox()
                emit({"retried": len(receipts),
                      "receipts": [r.to_dict() for r in receipts],
                      "pending_outbox":
                          composition.box.pending_outbox()})
                return 0
        finally:
            composition.close(leave=False)
    except ValueError as exc:
        print(f"mesh shard {action}: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - console sentence
        print(f"mesh shard {action}: {exc}", file=sys.stderr)
        return 1
    print(f"unknown mesh shard verb: {action}", file=sys.stderr)
    return 2


def _cmd_mesh_serve(context: Any, words: list[str]) -> int:
    """``nm mesh serve`` — run the device hub (mesh + sync endpoints).

    Foreground, blocking: Ctrl-C stops it. Point remote devices at the
    printed URL with NM_HUB_URL and the same NM_HUB_TOKEN.
    """
    from ...hub import serve
    from ...storage.db import Database

    settings = getattr(context, "settings", None)
    hub_cfg = getattr(settings, "hub", None)
    host = _flag(words, "--host") or (getattr(hub_cfg, "bind_host", "") or "127.0.0.1")
    try:
        port = int(_flag(words, "--port") or (getattr(hub_cfg, "port", 0) or 8861))
    except ValueError:
        print("--port must be an integer", file=sys.stderr)
        return 2
    token = (getattr(hub_cfg, "token", "") or "")
    db = getattr(context, "db", None)
    own_db = False
    if db is None:
        db = Database(str(_home(context) / "nomorals.db"))
        own_db = True
    try:
        serve(db, host=host, port=port, token=token, background=False,
              shard_peers=_flag(words, "--shard-peers"),
              shard_home=_home(context))
    except ValueError as exc:
        print(f"mesh serve: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # noqa: E106 — deliberate top-level hook
        # This IS the serve entrypoint: Ctrl-C is the operator's stop
        # verb, answered with a clean sentence and exit 0.
        print("\nstopped")
        return 0
    finally:
        if own_db:
            db.close()
    return 0
