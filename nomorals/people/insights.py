"""People insights — the measurement/graph department of the spine.

The store remembers; this organ measures and connects:

* ``closeness_distribution`` — how the circle is shaped (bands,
  median, warmth), derived from the spine's own counters.
* ``reconnect_plan`` — close contacts gone quiet, ranked by
  closeness × quiet-days with a stated reason per person (never a
  bare list the owner must re-derive).
* ``relationship_graph`` / ``neighbours`` / ``path_between`` — the
  links table as a graph: degree, connected components, shortest
  introduction path between two people.
* ``duplicate_candidates`` — same display name / near-identical
  slugs that may be one person twice, named for the owner's merge
  decision (``PersonStore.merge_people``), never auto-merged.
* ``fresh_closeness`` — closeness recomputed at ``now``: the stored
  score decays with silence, and a ranking that ignores decay
  lies about who is close TODAY.

Pure functions over person rows (dicts from the store/service) plus
store conveniences, so the same insights run over exports.
Stdlib only.
"""

from __future__ import annotations

import math
import statistics
import time
from collections import deque
from typing import Any, Iterable

__all__ = [
    "closeness_distribution", "duplicate_candidates",
    "fresh_closeness", "neighbours", "path_between",
    "reconnect_plan", "relationship_graph",
]

_DAY = 86400.0


def fresh_closeness(person: dict[str, Any], *,
                    now: float | None = None) -> float:
    """Closeness recomputed at ``now`` (recency decay applied).

    Same formula shape as the store's derived score — frequency +
    recency + owner initiation — evaluated today instead of at
    last-interaction time.
    """
    now_f = time.time() if now is None else float(now)
    inbound = int(person.get("inbound_count") or 0)
    outbound = int(person.get("outbound_count") or 0)
    initiated = int(person.get("owner_initiated_count") or 0)
    total = inbound + outbound
    freq = min(1.0, math.log10(1 + total) / 2.0)
    last = max(float(person.get("last_inbound") or 0),
               float(person.get("last_outbound") or 0),
               float(person.get("first_seen") or 0))
    days_quiet = max(0.0, (now_f - last) / _DAY) if last else 90.0
    recency = max(0.0, 1.0 - days_quiet / 90.0)
    owner = min(1.0, initiated / 5.0)
    return round(min(1.0, 0.30 * freq + 0.20 * recency + 0.50 * owner), 3)


def closeness_distribution(people: Iterable[dict[str, Any]], *,
                           now: float | None = None) -> dict[str, Any]:
    """Circle shape: fresh-closeness bands, median, warmth mean."""
    rows = list(people or [])
    scores = [fresh_closeness(p, now=now) for p in rows]
    bands = {"close": 0, "warm": 0, "known": 0, "distant": 0}
    for score in scores:
        if score >= 0.7:
            bands["close"] += 1
        elif score >= 0.4:
            bands["warm"] += 1
        elif score >= 0.15:
            bands["known"] += 1
        else:
            bands["distant"] += 1
    return {
        "total": len(rows), "bands": bands,
        "median_closeness": (round(statistics.median(scores), 3)
                             if scores else None),
        "mean_warmth": (round(statistics.fmean(
            [float(p.get("warmth") or 0.5) for p in rows]), 3)
            if rows else None),
        "with_notes": sum(1 for p in rows if p.get("notes")),
        "owner_initiated_total": sum(
            int(p.get("owner_initiated_count") or 0) for p in rows),
    }


def reconnect_plan(people: Iterable[dict[str, Any]], *,
                   now: float | None = None,
                   min_closeness: float = 0.4,
                   quiet_days: float = 30.0,
                   limit: int | None = None) -> list[dict[str, Any]]:
    """Close contacts gone quiet, most worth reconnecting first.

    Ranked by stored closeness weighted by quiet time; each row
    states its reason.  Thresholds are the owner's to tune.
    """
    now_f = time.time() if now is None else float(now)
    plan: list[dict[str, Any]] = []
    for person in people or []:
        closeness = float(person.get("closeness") or 0)
        last = max(float(person.get("last_inbound") or 0),
                   float(person.get("last_outbound") or 0))
        if closeness < min_closeness or not last:
            continue
        quiet = (now_f - last) / _DAY
        if quiet < quiet_days:
            continue
        plan.append({
            "person_id": person.get("person_id"),
            "display_name": person.get("display_name")
            or person.get("person_id"),
            "closeness": closeness,
            "fresh_closeness": fresh_closeness(person, now=now_f),
            "days_quiet": round(quiet, 1),
            "last_topic": person.get("last_topic", ""),
            "score": round(closeness * min(quiet, 180.0), 3),
            "reason": f"closeness {closeness:.2f}, quiet "
                      f"{quiet:.0f}d"
                      + (f", last topic: {person['last_topic']}"
                         if person.get("last_topic") else ""),
        })
    plan.sort(key=lambda r: (-r["score"], str(r["person_id"])))
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            raise ValueError(
                "limit must be a non-negative integer "
                "(0 = unlimited)")
        if limit > 0:
            plan = plan[:limit]
    return plan


def relationship_graph(store: Any) -> dict[str, Any]:
    """The links table as a graph: nodes, edges, degree, components."""
    people = store.all_people()
    ids = [p["person_id"] for p in people]
    adjacency: dict[str, set[str]] = {pid: set() for pid in ids}
    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for person in people:
        for link in store.links_for(person["person_id"]):
            frm, to = link["from_person"], link["to_person"]
            key = (frm, to, link.get("kind") or "")
            if key in seen_edges:
                continue
            seen_edges.add(key)
            edges.append({"from": frm, "to": to,
                          "kind": link.get("kind") or ""})
            adjacency.setdefault(frm, set()).add(to)
            adjacency.setdefault(to, set()).add(frm)
    visited: set[str] = set()
    components: list[list[str]] = []
    for pid in sorted(adjacency):
        if pid in visited:
            continue
        component: list[str] = []
        queue = deque([pid])
        visited.add(pid)
        while queue:
            node = queue.popleft()
            component.append(node)
            for nxt in sorted(adjacency.get(node, ())):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        components.append(sorted(component))
    components.sort(key=lambda c: (-len(c), c))
    return {
        "nodes": len(adjacency), "edges": edges,
        "degree": {pid: len(adjacency[pid])
                   for pid in sorted(adjacency)},
        "components": components,
        "isolated": [c[0] for c in components if len(c) == 1],
    }


def neighbours(store: Any, person_id: str, *,
               depth: int = 1) -> dict[str, Any]:
    """People within ``depth`` link-hops of ``person_id`` (BFS)."""
    graph = relationship_graph(store)
    adjacency: dict[str, set[str]] = {}
    for edge in graph["edges"]:
        adjacency.setdefault(edge["from"], set()).add(edge["to"])
        adjacency.setdefault(edge["to"], set()).add(edge["from"])
    if person_id not in adjacency and store.get(person_id) is None:
        raise KeyError("no single person matches")
    if isinstance(depth, bool) or not isinstance(depth, int) \
            or depth < 0:
        raise ValueError("depth must be a non-negative integer")
    distance = {person_id: 0}
    queue = deque([person_id])
    while queue:
        node = queue.popleft()
        if distance[node] >= depth:
            continue
        for nxt in sorted(adjacency.get(node, ())):
            if nxt not in distance:
                distance[nxt] = distance[node] + 1
                queue.append(nxt)
    return {"person_id": person_id, "depth": depth,
            "neighbours": [{"person_id": pid, "distance": d}
                           for pid, d in sorted(
                               distance.items(),
                               key=lambda kv: (kv[1], kv[0]))
                           if pid != person_id]}


def path_between(store: Any, start: str, goal: str) -> dict[str, Any]:
    """Shortest introduction path between two people, or honest none."""
    graph = relationship_graph(store)
    adjacency: dict[str, set[str]] = {}
    for edge in graph["edges"]:
        adjacency.setdefault(edge["from"], set()).add(edge["to"])
        adjacency.setdefault(edge["to"], set()).add(edge["from"])
    if start not in adjacency or goal not in adjacency:
        return {"ok": False, "path": [],
                "error": "unknown person in path request"}
    parent: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            break
        for nxt in sorted(adjacency.get(node, ())):
            if nxt not in parent:
                parent[nxt] = node
                queue.append(nxt)
    if goal not in parent:
        return {"ok": False, "path": [],
                "error": "no link path connects them"}
    path: list[str] = []
    node: str | None = goal
    while node is not None:
        path.append(node)
        node = parent[node]
    path.reverse()
    return {"ok": True, "path": path, "hops": len(path) - 1}


def duplicate_candidates(
        people: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Likely-duplicate persons, named for the owner's merge call.

    Same display name (case-insensitive) or same slug stem with a
    numeric suffix (``ada`` / ``ada-2``) — candidates only; merging
    is ``PersonStore.merge_people``, an explicit owner decision.
    """
    rows = list(people or [])
    groups: dict[str, list[dict[str, Any]]] = {}
    for person in rows:
        name = str(person.get("display_name") or "").strip().casefold()
        if name:
            groups.setdefault(f"name:{name}", []).append(person)
        pid = str(person.get("person_id") or "")
        stem = pid.rsplit("-", 1)[0] if pid.rsplit("-", 1)[-1].isdigit() \
            else pid
        groups.setdefault(f"slug:{stem}", []).append(person)
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    for key, members in sorted(groups.items()):
        ids = tuple(sorted({str(m["person_id"]) for m in members}))
        if len(ids) < 2 or ids in seen:
            continue
        seen.add(ids)
        out.append({
            "reason": key.split(":", 1)[0],
            "key": key.split(":", 1)[1],
            "person_ids": list(ids),
            "display_names": sorted({
                str(m.get("display_name") or m["person_id"])
                for m in members}),
        })
    return out
