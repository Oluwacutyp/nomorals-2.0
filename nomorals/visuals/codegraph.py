"""Coding agents render the survey as a diagram.

Devon already surveys call chains before building — the survey
becomes a diagram instead of a text wall. The graph comes from the
real repo through the durable code graph (no LLM call anywhere in
construction or query): nodes are the symbol asked about, its
callers, and its callees; edges are the resolved call edges.

Depth is a real BFS now (it used to hard-refuse anything but 1):
``depth=1`` is callers+callees of the symbol, ``depth=2`` adds
their callers/callees, and ``depth=0`` walks until the reachable
graph is exhausted. ``limit`` caps callers/callees per symbol per
level only when set (``NM_VISUALS_CODEGRAPH_LIMIT``; 0/unset =
unlimited — it used to hard-default to 20).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from ..tools.code_graph import CodeGraph
from .limits import env_int
from .spec import SceneSpecError, diagram_from_parts

__all__ = ["callgraph_scene"]


def callgraph_scene(root: str | Path, symbol: str, *,
                    depth: int | None = None,
                    limit: int | None = None,
                    db_path: str | Path | None = None
                    ) -> dict[str, Any]:
    """A symbol in a real repo → a validated call-graph diagram spec.

    ``root`` is the repo root, ``symbol`` a qualified name
    (``module.func`` or ``Class.method``). Callers sit on the left,
    callees on the right, the symbol in the middle (auto-layout
    layers deeper levels further out). Raises
    :class:`SceneSpecError` when the symbol is not defined anywhere
    in the repo — an unknown symbol draws nothing, never a guess.
    """
    if depth is None:
        depth = env_int("NM_VISUALS_CODEGRAPH_DEPTH", 1)
    if limit is None:
        limit = env_int("NM_VISUALS_CODEGRAPH_LIMIT", 0)
    # CodeGraph slices with [:limit]; unlimited = slice to the end.
    fetch = int(limit) if limit and int(limit) > 0 else sys.maxsize
    graph = CodeGraph(root, db_path=db_path)
    nodes: list[dict[str, Any]] = [
        {"id": symbol, "label": symbol, "shape": "circle"},
    ]
    edges: list[dict[str, Any]] = []
    seen_nodes: set[str] = {symbol}
    seen_edges: set[tuple[str, str]] = set()
    try:
        graph.build(provision=False)
        defined = graph.where_defined(symbol, limit=1)
        frontier = [symbol]
        level = 0
        while frontier and (depth <= 0 or level < depth):
            next_frontier: list[str] = []
            for current in frontier:
                for row in graph.who_calls(current, limit=fetch):
                    caller = str(row.get("caller") or "")
                    if not caller:
                        continue
                    if caller not in seen_nodes:
                        seen_nodes.add(caller)
                        nodes.append({"id": caller, "label": caller})
                        next_frontier.append(caller)
                    key = (caller, current)
                    if key not in seen_edges:
                        seen_edges.add(key)
                        edges.append({
                            "from": caller, "to": current,
                            "label": str(row.get("file") or "")})
                for row in graph.calls(current, limit=fetch):
                    callee = str(row.get("callee") or "")
                    if not callee:
                        continue
                    if callee not in seen_nodes:
                        seen_nodes.add(callee)
                        nodes.append({"id": callee, "label": callee})
                        next_frontier.append(callee)
                    key = (current, callee)
                    if key not in seen_edges:
                        seen_edges.add(key)
                        edges.append({
                            "from": current, "to": callee,
                            "label": str(row.get("file") or "")})
            frontier = next_frontier
            level += 1
    finally:
        graph.close()
    if not defined and len(nodes) == 1 and not edges:
        raise SceneSpecError(
            f"scene spec: symbol {symbol!r} is not defined in this repo")
    return diagram_from_parts(f"call graph: {symbol}", nodes, edges)
