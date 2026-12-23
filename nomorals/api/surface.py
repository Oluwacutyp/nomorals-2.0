"""API surface + docs corporation: the published face, proven true.

Wave-11 gave the api department its organ (catalog, OpenAPI,
principal audit, batch lanes). The remainder was the *surface*:
human docs generated from the live route table (never hand-drifted),
a completeness QA that names every route whose documentation is
only a handler-name fallback, a public-route audit (every
unauthenticated route listed with its reason surface), docs-drift
detection against a committed rendering, and parallel rendering /
QA across many servers (per-server FIFO, owner lane reserved) so a
fleet of surfaces never queues behind the slowest one.

Honesty contract: docs are generated from ``department.catalog``
(the live table) — a route that is not registered is not
documented, a description that is only the handler's name is
flagged ``undocumented``, never dressed up. Every outcome records
into ``core.department_learning`` under its true label (QA with
problems = failure, errored = errored, permission never success).
Truly free: nothing here filters routes or principals; the audit
reports, the owner decides.

Standalone: ``python -m nomorals.api.surface demo|doctor|health``
(fake server, no socket/network/credentials).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from typing import Any, Iterable, Optional, Sequence

__all__ = [
    "DEPARTMENT", "SCHEMA", "docs_qa", "public_route_audit",
    "render_markdown_docs", "render_many", "qa_many",
    "docs_fingerprint", "docs_drift", "surface_health",
    "qa_self_check", "self_proof", "main",
]

DEPARTMENT = "api"
SCHEMA = "nomorals.api.surface/v1"


def _learn(action: str, success: bool, *, detail: str = "",
           status: str | None = None,
           latency_ms: float | None = None) -> None:
    try:
        from ..core.department_learning import record_outcome
        record_outcome(DEPARTMENT, action, success, detail=detail,
                       status=status, latency_ms=latency_ms)
    except Exception:  # noqa: BLE001 — learning never breaks docs
        pass


def _routes(server: Any) -> list[dict[str, Any]]:
    from .department import catalog
    return list(catalog(server).get("routes") or [])


def _is_undocumented(route: dict[str, Any], server: Any) -> bool:
    """True when the description is absent or only the handler-name
    fallback ``server.route`` installs (``description or
    fn.__name__``) — i.e. nobody actually documented the route."""
    desc = str(route.get("description") or "").strip()
    if not desc:
        return True
    handlers = getattr(server, "_routes", {}) or {}
    fn = handlers.get((route.get("method"), route.get("path")))
    return fn is not None and desc == getattr(fn, "__name__", None)


def docs_qa(server: Any) -> dict[str, Any]:
    """Grade the documented surface: coverage, public audit, shape."""
    started = time.perf_counter()
    try:
        routes = _routes(server)
    except Exception as exc:  # noqa: BLE001
        _learn("surface_docs_qa", False, status="errored",
               detail=f"errored: {type(exc).__name__}")
        return {"ok": False, "schema": SCHEMA,
                "error": f"{type(exc).__name__}: {exc}"}
    undocumented = [f"{r['method']} {r['path']}" for r in routes
                    if _is_undocumented(r, server)]
    handler_only = [f"{r['method']} {r['path']}" for r in routes
                    if r.get("handler_only")]
    public = [f"{r['method']} {r['path']}" for r in routes
              if r.get("public")]
    methods: dict[str, int] = {}
    for r in routes:
        methods[r["method"]] = methods.get(r["method"], 0) + 1
    total = len(routes)
    documented = total - len(undocumented)
    problems = ([f"undocumented: {u}" for u in undocumented]
                + [f"docs-only route (no handler): {h}"
                   for h in handler_only])
    ok = not problems and total > 0
    _learn("surface_docs_qa", ok,
           detail=f"routes={total} documented={documented} "
                  f"public={len(public)} problems={len(problems)}",
           latency_ms=(time.perf_counter() - started) * 1000)
    return {"ok": ok, "schema": SCHEMA, "route_count": total,
            "documented": documented,
            "docs_coverage": (documented / total) if total else 0.0,
            "undocumented": undocumented,
            "handler_only": handler_only,
            "public_routes": public, "methods": methods,
            "problems": problems}


def public_route_audit(server: Any) -> dict[str, Any]:
    """Every unauthenticated route, named — report, never gate."""
    routes = _routes(server)
    public = [{"method": r["method"], "path": r["path"],
               "description": r.get("description", "")}
              for r in routes if r.get("public")]
    _learn("surface_public_audit", True,
           detail=f"public={len(public)}/{len(routes)}")
    return {"ok": True, "schema": SCHEMA, "public_routes": public,
            "public_count": len(public), "route_count": len(routes),
            "note": "owner decides; audit reports, never filters"}


def render_markdown_docs(server: Any, *,
                         title: str = "NoMorals API surface") -> str:
    """Human docs from the live table, grouped by first path segment.

    Deterministic for a given table (sorted), so the rendering can
    be committed and drift-checked byte for byte.
    """
    started = time.perf_counter()
    routes = sorted(_routes(server),
                    key=lambda r: (r["path"], r["method"]))
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in routes:
        seg = r["path"].strip("/").split("/", 1)[0] or "(root)"
        groups.setdefault(seg, []).append(r)
    lines = [f"# {title}", "",
             "Generated from the live route table by "
             "`nomorals.api.surface.render_markdown_docs` — "
             "do not hand-edit; regenerate. Bearer auth unless "
             "marked **public**.", "",
             f"{len(routes)} routes · "
             f"{sum(1 for r in routes if r.get('public'))} public", ""]
    for seg in sorted(groups):
        lines += [f"## /{seg}", "",
                  "| Method | Path | Description | Access |",
                  "|---|---|---|---|"]
        for r in groups[seg]:
            desc = str(r.get("description") or "").replace("|", "\\|")
            if _is_undocumented(r, server):
                desc = "_(undocumented)_"
            access = "**public**" if r.get("public") else "bearer"
            if r.get("raw_body"):
                access += ", raw body"
            if r.get("batch_body"):
                access += ", batch body"
            lines.append(f"| {r['method']} | `{r['path']}` | "
                         f"{desc} | {access} |")
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    _learn("surface_render_docs", True,
           detail=f"routes={len(routes)} bytes={len(text)}",
           latency_ms=(time.perf_counter() - started) * 1000)
    return text


def docs_fingerprint(server: Any) -> str:
    return hashlib.sha256(
        render_markdown_docs(server).encode()).hexdigest()[:16]


def docs_drift(server: Any, committed: str) -> dict[str, Any]:
    """Compare a committed rendering with the live table's truth."""
    live = render_markdown_docs(server)
    drifted = live != (committed or "")
    _learn("surface_docs_drift", not drifted,
           detail="drifted" if drifted else "in sync",
           status="failure" if drifted else None)
    return {"ok": not drifted, "schema": SCHEMA, "drifted": drifted,
            "live_fingerprint": hashlib.sha256(
                live.encode()).hexdigest()[:16],
            "committed_fingerprint": hashlib.sha256(
                (committed or "").encode()).hexdigest()[:16]}


def _parallel(fn: Any, servers: Sequence[Any], *,
              workers: int | None, owner: bool) -> list[Any]:
    seq = list(servers)
    if len(seq) <= 1 or workers == 1:
        return [fn(s) for s in seq]
    from ..core.lanes import INTERACTIVE, STANDARD, PriorityLaneExecutor
    width = workers if workers and workers > 0 else min(len(seq), 32)
    lanes = PriorityLaneExecutor(workers=width,
                                 thread_name_prefix="api-surface", work_kind="unknown")
    try:
        futures = [lanes.submit(
            fn, s, priority=INTERACTIVE if owner else STANDARD,
            key=f"server:{i}") for i, s in enumerate(seq)]
        return [f.result() for f in futures]
    finally:
        lanes.shutdown(wait=True)


def render_many(servers: Iterable[Any], *,
                workers: int | None = None,
                owner: bool = False) -> list[str]:
    """Render many surfaces in parallel; order preserved."""
    return _parallel(render_markdown_docs, list(servers),
                     workers=workers, owner=owner)


def qa_many(servers: Iterable[Any], *,
            workers: int | None = None,
            owner: bool = False) -> list[dict[str, Any]]:
    return _parallel(docs_qa, list(servers),
                     workers=workers, owner=owner)


def surface_health(server: Any = None) -> dict[str, Any]:
    if server is None:
        return {"ok": True, "schema": SCHEMA, "department": DEPARTMENT,
                "surface": "docs generated from live table; "
                           "no server bound"}
    qa = docs_qa(server)
    return {"ok": qa["ok"], "schema": SCHEMA,
            "department": DEPARTMENT, "qa": qa}


class _FakeServer:
    """Standalone proof server: route table shape, no socket."""

    def __init__(self) -> None:
        self._routes: dict[tuple[str, str], Any] = {}
        self._route_docs: dict[tuple[str, str], str] = {}
        self._public_routes: set[tuple[str, str]] = set()
        self._batch_routes: set[tuple[str, str]] = set()
        self._routes_raw_body: dict[tuple[str, str], bool] = {}
        self._routes_headers: dict[tuple[str, str], bool] = {}

    def route(self, method: str, path: str, *,
              description: str = "", public: bool = False) -> Any:
        def deco(fn: Any) -> Any:
            key = (method.upper(), path)
            self._routes[key] = fn
            self._route_docs[key] = description or fn.__name__
            if public:
                self._public_routes.add(key)
            return fn
        return deco


def _proof_server() -> _FakeServer:
    srv = _FakeServer()

    @srv.route("GET", "/health", description="Health check",
               public=True)
    def health() -> dict[str, Any]:
        return {"ok": True}

    @srv.route("POST", "/chat", description="Chat with the router")
    def chat() -> dict[str, Any]:
        return {"ok": True}

    @srv.route("GET", "/mystery")
    def mystery_handler() -> dict[str, Any]:
        return {"ok": True}

    return srv


def qa_self_check() -> dict[str, Any]:
    srv = _proof_server()
    qa = docs_qa(srv)
    checks = {
        "undocumented_named": qa["undocumented"] == ["GET /mystery"],
        "public_audited": qa["public_routes"] == ["GET /health"],
        "coverage_honest": abs(qa["docs_coverage"] - 2 / 3) < 1e-9,
        "qa_not_ok_with_problems": qa["ok"] is False,
    }
    docs = render_markdown_docs(srv)
    checks["docs_mark_undocumented"] = "_(undocumented)_" in docs
    checks["docs_deterministic"] = docs == render_markdown_docs(srv)
    checks["drift_detected"] = docs_drift(srv, docs + "x")["drifted"]
    checks["drift_clean"] = not docs_drift(srv, docs)["drifted"]
    many = render_many([srv, srv, srv])
    checks["render_many_ordered"] = many == [docs, docs, docs]
    ok = all(checks.values())
    _learn("surface_qa_self_check", ok,
           detail=f"{sum(checks.values())}/{len(checks)}")
    return {"ok": ok, "schema": SCHEMA, "checks": checks}


def self_proof() -> dict[str, Any]:
    qa = qa_self_check()
    srv = _proof_server()
    return {"ok": qa["ok"], "schema": SCHEMA, "qa": qa,
            "docs_qa": docs_qa(srv),
            "public_audit": public_route_audit(srv),
            "markdown_bytes": len(render_markdown_docs(srv))}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.api.surface",
        description="The api surface/docs department, standalone.")
    parser.add_argument("command", nargs="?", default="demo",
                        choices=("demo", "doctor", "health", "json"))
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command in ("demo", "json"):
            proof = self_proof()
            print(json.dumps(proof, indent=2, default=str))
            return 0 if proof.get("ok") else 1
        if args.command == "doctor":
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": surface_health()},
                             indent=2, default=str))
            return 0 if qa.get("ok") else 1
        print(json.dumps(surface_health(), indent=2, default=str))
        return 0
    except Exception as exc:  # noqa: BLE001 — honest failure surface
        _learn("surface_standalone", False, status="errored",
               detail=f"errored: {type(exc).__name__}")
        print(json.dumps({"ok": False,
                          "error": f"{type(exc).__name__}: {exc}"},
                         indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
