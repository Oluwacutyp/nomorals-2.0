"""Builders-proxy parity query: one validated composition.

Wave 286. Delegates to the builders_proxy organ: the route
table (longest-prefix dispatch), the circuit breaker, the
deployment record contract, the deploy story preview, traffic
balancing strategies, profile-aware sizing, and the department
corporation (specialists, metrics, learning, QA, standalone
proof on a real localhost backend + proxy). Catalog reads
(status/home/actions/help/specialists/capabilities/catalog)
create nothing and answer counts/catalogue only; route/
deployment content, filters and every write are POST-only at
the endpoint and fail closed without tenant_id + owner_id.
``python -m nomorals.builders_proxy`` (proxy launch form and
legacy department verbs preserved) and plain
``builders_proxy <verb>`` delegation land here; the brain
``builders_proxy_department`` tool delegates parity verbs here
too. Launching/stopping a proxy and probing a backend stay on
the deploy/probe surfaces — this query never launches, stops
or probes anything, and says so instead of faking it.

Honest provenance: route_resolve/breaker_check/
deployment_validate/deploy_preview are stateless over
caller-supplied rows; outcomes land in the shared
department-learning ledger under
``<home>/department_learning/`` (the deployment registry is
caller-pathed on its own surface and is never opened here).
A missing ledger reads empty and is labelled missing — reads
never create it; writes create it. A corrupt ledger file is
named by scoped ``store``, blocks writes, and is never
emptied or overwritten by this surface; a symlinked
ledger/home is refused for actions that touch it. A blank
NM_HOME never means the working directory. ``latency_ms`` 0,
``retries`` 0, ``cooldown_s`` 0 and breaker ``threshold`` 0
(owner-disabled) are real values, never dropped as falsy;
``workers`` 0 = sized to the work (owner-unlimited width); a
backend/listen port 0 is named bad input, never defaulted.
Validation runs before any store touch; no absolute path,
tenant/owner id, filter text or cert/key path is echoed, and
organ errors that quote caller input are re-named generically
here.

Controls audit (no moral/artificial limits): nothing filters
what routes, backends or deployments the owner previews;
timeouts/retries/lane width are owner-set without ceiling.
What remains is owner sovereignty / anti-hijack / reliability
only: tenant+owner scoping, symlink/corrupt-store refusal,
strict types (a bare string is never a route/deployment row,
``"false"`` is never a tls/success verdict, bool is never a
number or a port).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "catalog", "department", "health",
         "metrics", "learning", "qa", "store", "doctor",
         "sizing", "strategies", "route_resolve",
         "breaker_check", "deployment_validate",
         "deploy_preview")
WRITES = ("outcome_record", "proof", "command", "dispatch")
BUILDERS_PROXY_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help", "specialists",
             "capabilities", "catalog")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "route": "route_resolve", "resolve": "route_resolve",
            "breaker": "breaker_check",
            "validate": "deployment_validate",
            "preview": "deploy_preview", "list": "specialists"}
_FIELDS = {"text", "args", "contains", "query", "name", "detail",
           "path", "prefix", "domain", "backend", "listen",
           "routes", "deployment", "failures", "threshold",
           "cooldown_s", "tls", "success", "latency_ms",
           "workers", "home", "tenant_id", "owner_id",
           "actor_id", "limit", "offset"}
_STR = {"text", "args", "contains", "query", "name", "detail",
        "path", "prefix", "domain", "backend", "listen",
        "tenant_id", "owner_id", "actor_id"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_STORE_TOUCH = {"store", "health", "metrics", "learning", "qa",
                "doctor", "outcome_record", "proof"}
_HELP = ("Builders proxy: Devon's deployment edge — route "
         "table, circuit breaker, deployment contract, deploy "
         "preview, traffic strategies. "
         "'python -m nomorals.builders_proxy status' counts, "
         "'python -m nomorals.builders_proxy route-resolve "
         "--path /app/x --routes '[...]\"' resolves. "
         "Launching stays on the deploy surface.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "cert", "key", "checksum"}
_ROUTE_KEYS = {"prefix", "backend_host", "backend_port",
               "domain", "backend_timeout", "retries",
               "retry_backoff_s"}
_DEPLOY_KEYS = {"name", "listen", "backend", "prefix", "domain",
                "tls", "cert", "key", "retries", "timeout",
                "created_at", "updated_at", "restarts",
                "last_status"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def builders_proxy_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "builders_proxy",
            "error_kind": kind, "error": message,
            "provenance": "builders_proxy organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit, "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, home_in: Any) -> Path | dict[str, Any]:
    if home_in is not None:
        if not isinstance(home_in, (str, os.PathLike)):
            return _err("bad_input", "home must be a path string")
        if not str(home_in).strip():
            return _err("bad_input", "home must not be blank")
        return Path(str(home_in).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    for attr in ("home_path", "home"):
        hp = getattr(settings, attr, None) if settings else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _store_probe(home: Path) -> dict[str, Any]:
    """Read-only ledger census; creates/empties nothing."""
    store_dir = home / "department_learning"
    journal = store_dir / "journal.jsonl"
    snapshot = store_dir / "snapshot.json"
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "shared department-learning ledger "
                         "under the home; deployment registry "
                         "is caller-pathed and never opened here",
        "journal_rows": 0, "snapshot_present": False}
    if any(p.is_symlink()
           for p in (home, store_dir, journal, snapshot)):
        probe["state"] = "symlink"
        return probe
    if not journal.is_file() and not snapshot.is_file():
        return probe
    probe["present"] = True
    probe["snapshot_present"] = snapshot.is_file()
    try:
        if snapshot.is_file():
            json.loads(snapshot.read_text(encoding="utf-8"))
        if journal.is_file():
            rows = 0
            for line in journal.read_text(
                    encoding="utf-8").splitlines():
                if line.strip():
                    json.loads(line)
                    rows += 1
            probe["journal_rows"] = rows
    except (OSError, ValueError, UnicodeDecodeError):
        probe["state"] = "corrupt"
        probe["corrupt"] = True
        return probe
    probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def _host_port(spec: str) -> tuple[str, int] | None:
    host, sep, port = spec.rpartition(":")
    if not sep or not host.strip() or not port.strip().isdigit():
        return None
    number = int(port)
    if number < 1 or number > 65535:
        return None
    return host.strip(), number


def _route_row(row: Any) -> Any:
    """Strict route row -> Route, or an error dict."""
    from .department import Route
    if not isinstance(row, dict) or set(row) - _ROUTE_KEYS:
        return _err("bad_input",
                    "route row invalid (known fields only)")
    prefix = row.get("prefix", "")
    host = row.get("backend_host", "")
    port = row.get("backend_port")
    domain = row.get("domain", "")
    timeout = row.get("backend_timeout", 120.0)
    retries = row.get("retries", 0)
    backoff = row.get("retry_backoff_s", 0.25)
    if not isinstance(prefix, str) or not isinstance(host, str) \
            or not host.strip() or not isinstance(domain, str):
        return _err("bad_input",
                    "route prefix/backend_host/domain must be "
                    "strings, host non-empty")
    if isinstance(port, bool) or not isinstance(port, int) \
            or port < 1 or port > 65535:
        return _err("bad_input",
                    "route backend_port must be a whole number "
                    "1-65535 (0 is named, never defaulted)")
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not math.isfinite(float(timeout)) or timeout < 0:
        return _err("bad_input",
                    "route backend_timeout must be a number >= 0")
    if isinstance(retries, bool) or not isinstance(retries, int) \
            or retries < 0:
        return _err("bad_input",
                    "route retries must be a whole number >= 0")
    if isinstance(backoff, bool) \
            or not isinstance(backoff, (int, float)) \
            or not math.isfinite(float(backoff)) or backoff < 0:
        return _err("bad_input",
                    "route retry_backoff_s must be a number >= 0")
    return Route(prefix=prefix, backend_host=host.strip(),
                 backend_port=port, domain=domain,
                 backend_timeout=float(timeout), retries=retries,
                 retry_backoff_s=float(backoff))


def builders_proxy_query(action: Any = "status", *,
                         context: Any = None,
                         **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input", "action must be a non-empty string")
    act = _canon(action)
    if act not in BUILDERS_PROXY_QUERY_ACTIONS:
        return _err("bad_input", "unknown builders_proxy action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in ("success", "tls"):
        if kw.get(key) is not None \
                and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    if kw.get("deployment") is not None \
            and not isinstance(kw["deployment"], dict):
        return _err("bad_input",
                    "deployment must be an object (a bare "
                    "string is never a row)")
    if kw.get("routes") is not None:
        routes_in = kw["routes"]
        if isinstance(routes_in, (str, bytes, dict)) \
                or not isinstance(routes_in, (list, tuple)) \
                or any(not isinstance(r, dict) for r in routes_in):
            return _err("bad_input",
                        "routes must be a list of route objects "
                        "(a bare string is never char-split)")
    for key in ("limit", "offset", "workers", "failures",
                "threshold"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in ("latency_ms", "cooldown_s"):
        if kw.get(key) is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    failures = kw.pop("failures", None)
    if failures is not None and failures < 0:
        return _err("bad_input", "failures must be at least 0")
    threshold = kw.pop("threshold", None)
    if threshold is not None and threshold < 0:
        return _err("bad_input",
                    "threshold must be at least 0 (0 = breaker "
                    "disabled by the owner)")
    cooldown_s = kw.pop("cooldown_s", None)
    if cooldown_s is not None and cooldown_s < 0:
        return _err("bad_input", "cooldown_s must be at least 0")
    success = kw.pop("success", None)
    tls = kw.pop("tls", None)
    routes_in = kw.pop("routes", None)
    deployment_in = kw.pop("deployment", None)

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text = s("text") or s("args")
    contains = s("contains") or s("query")
    name, detail = s("name"), s("detail")
    path = s("path") or "/"
    prefix, domain = s("prefix"), s("domain")
    backend, listen = s("backend"), s("listen")
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix_ in ("/builders_proxy ", "builders_proxy ",
                        "/builders-proxy ", "builders-proxy "):
            if lowered.lower().startswith(prefix_):
                lowered = lowered[len(prefix_):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        simple = {n for n in BUILDERS_PROXY_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "route_resolve", "breaker_check",
                               "deployment_validate",
                               "deploy_preview",
                               "outcome_record")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities") and rest:
            act, contains = verb, rest
        elif verb == "route_resolve" and rest:
            act, path = verb, rest
        elif not text:
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input",
                        "not a builders_proxy command")
    if act == "dispatch":
        inner = _canon(text)
        if inner not in BUILDERS_PROXY_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a builders_proxy action "
                        "in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if act == "route_resolve" and not routes_in:
        return _err("bad_input", "route_resolve needs routes")
    if act == "route_resolve" and not path.startswith("/"):
        return _err("bad_input", "path must start with /")
    if act == "deployment_validate" and deployment_in is None:
        return _err("bad_input",
                    "deployment_validate needs deployment")
    if act == "deploy_preview" and not (backend and listen):
        return _err("bad_input",
                    "deploy_preview needs backend and listen")
    if act == "deploy_preview" and (
            _host_port(backend) is None
            or _host_port(listen) is None):
        return _err("bad_input",
                    "backend/listen must be host:port with a "
                    "port 1-65535 (0 is named, never defaulted)")
    if act == "outcome_record" and not (name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _store_probe(home)
    if act in _STORE_TOUCH and probe["state"] == "symlink":
        return _err("refused",
                    "builders_proxy learning ledger must not "
                    "be a symlink")
    if (act in WRITES or act in ("qa", "doctor")) \
            and probe["corrupt"]:
        return _err("unavailable",
                    "builders_proxy learning ledger is damaged; "
                    "refusing to write over corruption or "
                    "empty/overwrite it (store names the damage)")
    base = {"ok": True, "department": "builders_proxy",
            "action": act, "provenance": "builders_proxy organ"}
    from .department import CAPABILITIES, SPECIALISTS
    specialists = [{"name": key, **spec}
                   for key, spec in SPECIALISTS.items()]
    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in BUILDERS_PROXY_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.builders_proxy "
                             "status",
                             "python -m nomorals.builders_proxy "
                             "route-resolve --path /app/x"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act in ("specialists", "catalog"):
        items = specialists
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return {**base, **_page(_sanitize(items, home),
                                limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap} for cap in CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(SPECIALISTS),
                          "capabilities": len(CAPABILITIES),
                          "actions": len(
                              BUILDERS_PROXY_QUERY_ACTIONS),
                          "store_state": probe["state"],
                          "verification": "catalog counts only; "
                                          "no ledger created on "
                                          "catalog reads, no "
                                          "proxy launched or "
                                          "probed"},
                "reply": f"Builders proxy: {len(SPECIALISTS)} "
                         f"specialists, store {probe['state']}."}

    # Scoped stateless reads over caller rows.
    if act == "route_resolve":
        from .department import RouteTable
        routes = []
        for index, row in enumerate(routes_in):
            route = _route_row(row)
            if isinstance(route, dict):
                return _err("bad_input",
                            f"routes[{index}] invalid (prefix/"
                            "backend_host/backend_port/domain/"
                            "timeout/retries contract; nothing "
                            "launched)")
            routes.append(route)
        table = RouteTable(routes)
        decision = table.describe(path)
        items = [{"prefix": r.normalized_prefix(),
                  "backend": f"{r.backend_host}:{r.backend_port}",
                  "domain": r.domain, "retries": r.retries}
                 for r in table.routes()]
        return {**base, **_page(items, limit, offset),
                "route": _sanitize(decision, home),
                "reply": "Builders proxy route: "
                         + (f"{path} -> {decision['backend']}"
                            f"{decision['target_path']}"
                            if decision["matched"]
                            else f"{path} matches no route (404)")}
    if act == "breaker_check":
        from .department import CircuitBreaker
        fail_count = failures if failures is not None else 0
        thresh = threshold if threshold is not None else 5
        cooldown = float(cooldown_s) if cooldown_s is not None \
            else 30.0
        breaker = CircuitBreaker(failure_threshold=thresh,
                                 cooldown_s=cooldown)
        for _ in range(min(fail_count,
                           thresh + 1 if thresh > 0 else 0)):
            breaker.record_failure()
        status = breaker.status()
        status["failures"] = fail_count
        status["allow"] = breaker.allow()
        status["disabled"] = thresh == 0
        return {**base, "breaker": status,
                "reply": f"Builders proxy breaker: "
                         f"{status['state']} after {fail_count} "
                         f"failure(s)"
                         + (" (owner-disabled)." if thresh == 0
                            else ".")}
    if act == "deployment_validate":
        if set(deployment_in) - _DEPLOY_KEYS:
            return _err("bad_input",
                        "deployment row invalid (known fields "
                        "only; nothing registered)")
        from .department import Deployment
        try:
            dep = Deployment.from_dict(deployment_in)
        except ValueError:
            return _err("bad_input",
                        "deployment row invalid (name/listen/"
                        "backend/prefix/domain/tls/retries/"
                        "timeout contract; nothing registered)")
        summary = {"name": dep.name, "listen": dep.listen,
                   "backend": dep.backend, "prefix": dep.prefix,
                   "domain": dep.domain, "tls": dep.tls,
                   "cert_present": bool(dep.cert),
                   "key_present": bool(dep.key),
                   "retries": dep.retries, "timeout": dep.timeout,
                   "restarts": dep.restarts,
                   "last_status": dep.last_status}
        return {**base, "deployment": _sanitize(summary, home),
                "reply": f"Builders proxy deployment {dep.name} "
                         "valid (validated only; not registered "
                         "or launched)."}
    if act == "deploy_preview":
        from . import deploy_story
        story = deploy_story(backend=backend, listen=listen,
                             prefix=prefix, domain=domain,
                             tls=bool(tls))
        argv = story["command"]
        story["command"] = ["python", "-m",
                            "nomorals.builders_proxy"] + argv[3:]
        story["command_str"] = " ".join(story["command"])
        return {**base, "preview": _sanitize(story, home),
                "reply": "Builders proxy deploy preview: "
                         f"{story['public_url']} (preview only; "
                         "nothing launched)."}
    if act == "strategies":
        from .traffic import STRATEGIES
        items = [{"strategy": name} for name in STRATEGIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["strategy"].lower()]
        return {**base, **_page(items, limit, offset),
                "reply": f"Builders proxy strategies: "
                         f"{len(items)} balancing strategies."}

    prior = os.environ.get("NM_HOME")
    os.environ["NM_HOME"] = str(home)
    try:
        from . import department as dept
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Builders proxy store: "
                             f"{probe['state']}."}
        if act == "department":
            return {**base, **_page(_sanitize(specialists, home),
                                    limit, offset),
                    "catalog": {"department": "builders_proxy",
                                "capabilities": list(CAPABILITIES)},
                    "reply": "Builders proxy department: "
                             f"{len(specialists)} specialists."}
        if act == "health":
            payload = _sanitize(dept.builders_proxy_health(), home)
            return {**base, "health": payload,
                    "reply": "Builders proxy health: "
                             f"{payload.get('status', 'unknown')}"
                             f", store {probe['state']}."}
        if act == "doctor":
            qa = _sanitize(dept.qa_self_check(), home)
            payload = {"ok": bool(qa.get("ok")), "qa": qa,
                       "health": _sanitize(
                           dept.builders_proxy_health(), home)}
            return {**base, "doctor": payload,
                    "reply": "Builders proxy doctor: "
                             f"{'ok' if payload['ok'] else 'FAILED'}"
                             f", store {probe['state']}."}
        if act == "metrics":
            return {**base,
                    "metrics": _sanitize(dept.metrics(), home)}
        if act == "sizing":
            return {**base,
                    "sizing": {"workers": dept.resolve_workers(
                                   workers),
                               "owner_override_env":
                                   "NM_BUILDERS_PROXY_WORKERS",
                               "capability_invariant": True},
                    "reply": "Builders proxy sizing: scheduling "
                             "adapts, capability never does."}
        if act == "learning":
            return {**base, "learning": _sanitize(
                        dept.learning_stats(), home),
                    "reply": "Builders proxy learning: success "
                             "AND failure, true labels."}
        if act == "qa":
            payload = _sanitize(dept.qa_self_check(), home)
            checks = payload.get("checks") or []
            return {**base, **_page(checks, limit, offset),
                    "qa": payload,
                    "reply": "Builders proxy QA: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             f" ({sum(1 for c in checks if c.get('ok'))}"
                             f"/{len(checks)} checks)."}
        if act == "outcome_record":
            outcome = dept.record_outcome(
                name, success, detail=detail,
                latency_ms=latency_ms)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            payload = _sanitize(dept.self_proof(), home)
            return {**base, "proof": payload,
                    "reply": "Builders proxy standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (real localhost backend + proxy; "
                             "proof of the organ, not of a live "
                             "deployment)."}
    except OSError:
        return _err("unavailable",
                    "builders_proxy ledger is unwritable")
    except Exception as exc:  # noqa: BLE001 — named, never echoed
        return _err("upstream",
                    f"builders_proxy organ failed "
                    f"({type(exc).__name__})")
    finally:
        if prior is None:
            os.environ.pop("NM_HOME", None)
        else:
            os.environ["NM_HOME"] = prior
    return _err("bad_input", "unknown builders_proxy action")


def format_builders_proxy_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Builders proxy: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Builders proxy {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name") or item.get("action")
                         or item.get("capability")
                         or item.get("strategy")
                         or item.get("prefix") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Builders proxy: {stats['specialists']} "
                f"specialists, store {stats['store_state']}")
    return f"Builders proxy {act}: ok"


__all__ = ["BUILDERS_PROXY_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "builders_proxy_is_write",
           "builders_proxy_query", "format_builders_proxy_query"]
