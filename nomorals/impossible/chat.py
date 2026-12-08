"""Chat control for /impossible — same control the CLI uses, so CLI and chat stay in sync."""

from __future__ import annotations

from .core import ImpossibleMadePossible
from .first_principles import worked_example_car, worked_example_software
from .charter import charter as _charter
from .lattice import lattice as _lattice

_HELP = ("Usage: /impossible solve <problem> [--software] [--fetch-art] | status <id> | "
         "attempt <id> | dossier <id> | diagram <id> | queue | charter | lattice | examples | sources [domain] | digest | physics <question> | cross <problem>")


def control_impossible(text: str, context=None, chat_key: str = "chat", graph=None, **_kwargs) -> str:
    words = (text or "").strip()
    if words.startswith("/impossible"):
        words = words[len("/impossible"):].strip()
    if not words or words in ("help", "--help"):
        return _HELP
    parts = words.split(None, 1)
    cmd, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
    imp = ImpossibleMadePossible()
    if cmd == "solve" and rest:
        domain = "software" if "--software" in rest else "hardware"
        fetch = "--fetch-art" in rest
        problem = rest.replace("--software", "").replace("--fetch-art", "").strip()
        dossier = imp.submit(problem, domain=domain, fetch_prior_art=fetch)
        if dossier.get("status") == "needs_clarification":
            return ("Underspecified — not guessing. Answer these and resubmit:\n"
                    + "\n".join(f"- {c}" for c in dossier["clarifications"]))
        return dossier["report"]
    if cmd == "status" and rest:
        return str(imp.status(rest.strip()))
    if cmd == "attempt" and rest:
        return str(imp.attempt(rest.strip()))
    if cmd == "dossier" and rest:
        d = imp.dossier(rest.strip())
        return str(d) if d else f"No claim with id '{rest.strip()}'."
    if cmd == "queue":
        items = imp.queue_list()
        if not items:
            return "Queue is empty."
        return "\n".join(f"- {i['claim_id']} [{i['status']}] {i['problem']}" for i in items)
    if cmd == "charter":
        return str(_charter())
    if cmd == "lattice":
        lat = _lattice()
        return "Zones: " + ", ".join(lat["zones"].keys()) + ". Layers: " + ", ".join(lat["layers"])
    if cmd == "examples":
        car = worked_example_car()
        sw = worked_example_software()
        return ("CAR:\n" + car["first_principles_answer"] + "\n\nSOFTWARE:\n" + sw["first_principles_answer"])
    if cmd == "cross" and rest:
        from .bridges import cross_query as _cross
        out = _cross(rest.strip())
        lines = [f"Cross-knowledge for: {rest.strip()}",
                 f"Impossible: {out['impossible'].get('status')} "
                 f"{out['impossible'].get('gate_verdict', '')}"]
        if "wisdomkeeper" in out:
            w = out["wisdomkeeper"]
            lines.append(f"WisdomKeeper: {w.get('status')} — {w.get('reason', w.get('synthesis', ''))}")
        if "bookforge" in out:
            b = out["bookforge"]
            lines.append(f"BookForge: {b.get('status')} — {b.get('reason', '')}")
        return "\n".join(lines)
    if cmd == "digest":
        # One tick on demand. With a graph injected (the runtime call site
        # passes one), what the tick reads is shelved into the Library;
        # without one it still reads + records in the ledger, honestly.
        shelve_fn = None
        if graph is not None:
            from .library import shelve_digestion

            def _shelve_fn(*, claim_id, problem, digest_result):
                return shelve_digestion(graph, claim_id=claim_id,
                                        problem=problem,
                                        digest_result=digest_result)
            shelve_fn = _shelve_fn
        tick = imp.digest(shelve_fn=shelve_fn)
        moved = tick.get("problems_moved") or []
        sources = tick.get("digestion_sources_read") or []
        standing = tick.get("standing") or []
        lines = [f"Digest tick ({tick.get('tick_seconds', 0)}s): "
                 f"problems_checked={tick.get('problems_checked', 0)}, "
                 f"moved={len(moved)}, "
                 f"shelved={tick.get('digestion_shelved', 0)}, "
                 f"sources read: {', '.join(sources) or 'none'}."]
        for s in standing:
            srcs = ", ".join(s.get("sources") or []) or "none"
            line = (f"- standing [{s.get('domain')}]: {s.get('topic')} — "
                    f"{s.get('hits', 0)} hits from {srcs}")
            if s.get("shelved"):
                line += f" (shelved {s['shelved']})"
            if s.get("skipped"):
                line += f" (skipped: {s['skipped']})"
            lines.append(line)
        return "\n".join(lines)
    if cmd == "physics" and rest:
        # The Physics seat: answer FROM the shelved digests in the Library,
        # plus the feasibility gate. No graph → honest unavailable, gate
        # still runs; no digests yet → say so, never invent an answer.
        from .physics import ask_physics
        out = ask_physics(rest.strip(), graph=graph)
        lines = [f"Physics — {out['question']}"]
        if out["retrieval"] == "unavailable":
            lines.append("Library unavailable — no graph to read from; "
                         "the gate still runs on the question alone.")
        elif not out["retrieved"]:
            lines.append("Nothing shelved yet on this — run /impossible "
                         "digest first, then ask again.")
        else:
            lines.append(f"Retrieved from the Library ({len(out['retrieved'])}):")
            for row in out["retrieved"]:
                lines.append(f"- {row['title']} [{row['source']}] {row['url']}")
        gate = out["gate"]
        lines.append(f"Gate: {gate['gate_verdict']} — {gate['why']}")
        return "\n".join(lines)
    if cmd == "sources":
        from .sources import sources as _sources, sources_by_domain as _by_domain, domains as _domains
        if rest:
            rows = _by_domain(rest.strip())
            header = f"Digestion sources for domain '{rest.strip()}':"
        else:
            rows = _sources()
            header = f"Digestion sources ({len(rows)} total, domains: {', '.join(_domains())}):"
        if not rows:
            return header + "\n(none — unknown domain)"
        lines = [header]
        for s in rows:
            lines.append(f"- {s['name']} [{s['access']}] domains={','.join(s['domains'])} "
                         f"yields={s['yields']} url={s['url']}")
        return "\n".join(lines)
    return _HELP
