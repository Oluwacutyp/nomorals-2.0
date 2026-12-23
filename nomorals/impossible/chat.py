"""Chat control for /impossible — same control the CLI uses, so CLI and
chat stay in sync. Verdict-first designed output: title, verdict, digested
claims with provenance, next acts. Never a raw dict dump, never raw
source lines — claims are digested (library.summarize_digestion /
ask_library) and the reader reworks from there.
"""

from __future__ import annotations

__all__ = [
    "control_impossible",
]

from .charter import charter as _charter
from .core import ImpossibleMadePossible
from .first_principles import worked_example_car, worked_example_software
from .lattice import lattice as _lattice

_TITLE = "⚛ Impossible Made Possible"
_HELP = (
    f"{_TITLE}\n"
    "The class that reads real science and digests it into its Library.\n"
    "• `/impossible ask <question>` — answer from the Library\n"
    "• `/impossible read <topic>` — digest a topic now + shelve it\n"
    "• `/impossible library [query]` — browse/search the shelf\n"
    "• `/impossible physics <question>` — the Physics seat + gate\n"
    "• `/impossible digest` — one digest tick (problems + standing)\n"
    "• `/impossible solve <problem> [--software] [--fetch-art]`\n"
    "• `/impossible queue` · `status <id>` · `attempt <id>` · "
    "`dossier <id>` · `diagram <id>`\n"
    "• `/impossible sources [domain]` · `cross <problem>` · "
    "`charter` · `lattice` · `examples`\n"
    "• `/impossible department [health|metrics|learning|qa|capabilities]`"
)


def _claims_block(claims: list[dict]) -> list[str]:
    lines = []
    for c in claims:
        head = c.get("claim") or c.get("title") or ""
        meta = " · ".join(x for x in (c.get("source") or "",
                                      str(c.get("year") or "")) if x)
        lines.append(f"• {head}" + (f" [{meta}]" if meta else ""))
        if c.get("title") and c["title"] != head:
            lines.append(f"  — {c['title']}")
        if c.get("url"):
            lines.append(f"  {c['url']}")
    return lines


def _shelve_fn(graph):
    if graph is None:
        return None
    from .library import shelve_digestion

    def _fn(*, claim_id, problem, digest_result, domain=None):
        return shelve_digestion(graph, claim_id=claim_id, problem=problem,
                                digest_result=digest_result, domain=domain)
    return _fn


def control_impossible(text: str, context=None, chat_key: str = "chat",
                       graph=None, **_kwargs) -> str:
    """Chat/console control surface: parse one /impossible command and reply as text."""
    words = (text or "").strip()
    if words.startswith("/impossible"):
        words = words[len("/impossible"):].strip()
    if not words or words in ("help", "--help"):
        return _HELP
    parts = words.split(None, 1)
    cmd, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
    if cmd == "department":
        from .department import run_impossible_department

        action = (rest.split()[0].lower() if rest else "health")
        try:
            out = run_impossible_department(action)
        except ValueError as exc:
            return f"{_TITLE}\n{exc}"
        return f"{_TITLE} department {action}:\n{out['reply']}"
    imp = ImpossibleMadePossible()
    if cmd == "solve" and rest:
        domain = "software" if "--software" in rest else "hardware"
        fetch = "--fetch-art" in rest
        problem = rest.replace("--software", "").replace("--fetch-art", "").strip()
        dossier = imp.submit(problem, domain=domain, fetch_prior_art=fetch)
        if dossier.get("status") == "needs_clarification":
            return (f"{_TITLE} — underspecified, not guessing.\n"
                    "Answer these and resubmit:\n"
                    + "\n".join(f"• {c}" for c in dossier["clarifications"]))
        return f"{_TITLE}\n" + dossier["report"]
    if cmd == "status" and rest:
        st = imp.status(rest.strip())
        if not st.get("ok", True) and st.get("error"):
            return f"{_TITLE}\n{st['error']}"
        lines = [f"{_TITLE} — claim {st.get('claim_id', rest.strip())}",
                 f"Status (earned): {st.get('status')} · "
                 f"attempts: {st.get('attempts', 0)}"]
        if st.get("status_unverified"):
            lines.append(f"Recorded label '{st.get('recorded_status')}' "
                         "outruns the evidence — earned status above wins.")
        if st.get("falsifier"):
            lines.append(f"Falsifier: {st['falsifier']}")
        if st.get("conflicts"):
            lines.append(f"Conflicts: {len(st['conflicts'])} on record.")
        return "\n".join(lines)
    if cmd == "attempt" and rest:
        out = imp.attempt(rest.strip())
        if isinstance(out, dict) and out.get("error"):
            return f"{_TITLE}\n{out['error']}"
        lines = [f"{_TITLE} — attempt on {rest.strip()}"]
        for key in ("status", "verdict", "outcome", "note", "next_hint"):
            if isinstance(out, dict) and out.get(key):
                lines.append(f"{key.replace('_', ' ').title()}: {out[key]}")
        if len(lines) == 1:
            lines.append("Attempt recorded in the ledger.")
        return "\n".join(lines)
    if cmd == "dossier" and rest:
        d = imp.dossier(rest.strip())
        if not d:
            return f"{_TITLE}\nNo claim with id '{rest.strip()}'."
        entry = d.get("entry") or {}
        gate = entry.get("gate") or {}
        lines = [f"{_TITLE} — dossier {d.get('claim_id', rest.strip())}",
                 f"Claim: {entry.get('claim') or '(unrecorded)'}",
                 f"Status: {entry.get('status') or 'unknown'} · "
                 f"attempts: {len(entry.get('attempts') or [])}"]
        if gate.get("verdict"):
            lines.append(f"Gate: {gate['verdict']} — {gate.get('why', '')}")
        if d.get("next_hint"):
            lines.append(f"Next: {d['next_hint']}")
        return "\n".join(lines)
    if cmd == "queue":
        items = imp.queue_list()
        if not items:
            return (f"{_TITLE}\nQueue is empty — nothing open. "
                    "The standing digest still reads every 6h; "
                    "`/impossible read <topic>` digests now.")
        lines = [f"{_TITLE} — queue ({len(items)} open)"]
        lines += [f"• {i['claim_id']} [{i['status']}] {i['problem']}"
                  for i in items]
        return "\n".join(lines)
    if cmd == "charter":
        ch = _charter()
        lines = [f"{_TITLE} — charter", ch.get("stance", ""), "Standing rules:"]
        lines += [f"• {r}" for r in ch.get("standing_rules") or []]
        kinds = ch.get("kinds") or {}
        if kinds:
            lines.append("Kinds of impossible: " + ", ".join(kinds))
        return "\n".join(x for x in lines if x)
    if cmd == "lattice":
        lat = _lattice()
        lines = [f"{_TITLE} — lattice",
                 "Zones: " + ", ".join(lat["zones"].keys()),
                 "Layers: " + ", ".join(lat["layers"])]
        for zone, courses in (lat.get("zones") or {}).items():
            if isinstance(courses, (list, tuple)) and courses:
                lines.append(f"• {zone}: {', '.join(map(str, courses))}")
        return "\n".join(lines)
    if cmd == "examples":
        car = worked_example_car()
        sw = worked_example_software()
        return (f"{_TITLE} — worked examples\nCAR:\n"
                + car["first_principles_answer"]
                + "\n\nSOFTWARE:\n" + sw["first_principles_answer"])
    if cmd == "cross" and rest:
        from .bridges import cross_query as _cross
        out = _cross(rest.strip())
        lines = [f"{_TITLE} — cross-knowledge",
                 f"Problem: {rest.strip()}",
                 f"Impossible: {out['impossible'].get('status')} "
                 f"{out['impossible'].get('gate_verdict', '')}".rstrip()]
        if graph is not None:
            from .library import ask_library
            lib = ask_library(graph, rest.strip())
            lines.append(f"Library: {lib['verdict']}")
            lines += _claims_block(lib["claims"][:3])
        if "wisdomkeeper" in out:
            w = out["wisdomkeeper"]
            lines.append(f"WisdomKeeper: {w.get('status')} — "
                         f"{w.get('reason', w.get('synthesis', ''))}")
        if "bookforge" in out:
            b = out["bookforge"]
            lines.append(f"BookForge: {b.get('status')} — {b.get('reason', '')}")
        return "\n".join(lines)
    if cmd == "ask" and rest:
        from .library import ask_library
        out = ask_library(graph, rest.strip())
        lines = [f"{_TITLE} — ask", out["verdict"]]
        lines += _claims_block(out["claims"])
        if out["retrieval"] == "empty":
            lines.append(f"Next: `/impossible read {rest.strip()[:60]}` "
                         "digests it from real sources first.")
        elif out["retrieval"] == "unavailable":
            lines.append("Ask from a chat surface with the Library wired, "
                         "or run `/impossible digest` on the box.")
        return "\n".join(lines)
    if cmd == "read" and rest:
        from .library import summarize_digestion
        from .sources import digest_sources, infer_domains
        topic = rest.strip()
        domains = infer_domains(topic)
        dig = digest_sources(topic, domains=domains or None)
        summary = summarize_digestion(dig)
        shelved = 0
        fn = _shelve_fn(graph)
        if fn is not None and summary["hits"]:
            shelved = fn(claim_id=f"read:{topic[:80]}", problem=topic,
                         digest_result=dig,
                         domain=domains[0] if domains else None
                         ).get("shelved", 0)
        lines = [f"{_TITLE} — read: {topic}", summary["verdict"],
                 f"Sources read: {', '.join(dig.get('sources_read') or []) or 'none'}"
                 + (f" · domains: {', '.join(domains)}" if domains else "")
                 + f" · shelved {shelved} into the Library."]
        lines += _claims_block(summary["claims"][:6])
        if graph is None:
            lines.append("No Library graph on this surface — read but not "
                         "shelved; ask from chat to keep it.")
        return "\n".join(lines)
    if cmd == "library":
        if graph is None:
            return (f"{_TITLE} — Library\nLibrary unavailable on this "
                    "surface (no graph wired).")
        from .library import retrieve_digested
        if rest:
            rows = retrieve_digested(graph, rest.strip(), limit=10)
            if not rows:
                return (f"{_TITLE} — Library\nNothing shelved matching "
                        f"'{rest.strip()}'. `/impossible read {rest.strip()[:60]}` "
                        "digests it first.")
            lines = [f"{_TITLE} — Library ({len(rows)} shelved)"]
            for r in rows:
                lines.append(f"• {r['title']} [{r['source']} · {r['domain']}]")
                if r.get("url"):
                    lines.append(f"  {r['url']}")
            return "\n".join(lines)
        facts = []
        digested = getattr(graph, "digested_facts", None)
        if callable(digested):
            facts = digested("impossible_digest", limit=500)
        by_domain: dict[str, int] = {}
        for row in facts:
            key = row.get("domain") or "general"
            by_domain[key] = by_domain.get(key, 0) + 1
        lines = [f"{_TITLE} — Library",
                 f"{len(facts)} digested fact(s) shelved"
                 + (": " + ", ".join(f"{k} {v}" for k, v in
                                     sorted(by_domain.items()))
                    if by_domain else ". The shelf is empty — "
                    "`/impossible digest` starts the reading.")]
        for r in facts[:8]:
            lines.append(f"• {r['title']} [{r['source']} · {r['domain']}]")
        return "\n".join(lines)
    if cmd == "digest":
        # One tick on demand. With a graph injected (the runtime call site
        # passes one), what the tick reads is shelved into the Library;
        # without one it still reads + records in the ledger, honestly.
        tick = imp.digest(shelve_fn=_shelve_fn(graph))
        moved = tick.get("problems_moved") or []
        sources = tick.get("digestion_sources_read") or []
        standing = tick.get("standing") or []
        lines = [f"{_TITLE} — digest tick",
                 f"Read + shelved {tick.get('digestion_shelved', 0)} "
                 f"digest(s) in {tick.get('tick_seconds', 0)}s · "
                 f"problems_checked={tick.get('problems_checked', 0)}, "
                 f"moved={len(moved)}.",
                 f"Sources read: {', '.join(sources) or 'none'}."]
        for s in standing:
            srcs = ", ".join(s.get("sources") or []) or "none"
            line = (f"• standing [{s.get('domain')}]: {s.get('topic')} — "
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
        from .library import ask_library
        from .physics import ask_physics
        out = ask_physics(rest.strip(), graph=graph)
        lib = ask_library(graph, rest.strip(), domain="physics")
        lines = [f"{_TITLE} — Physics", lib["verdict"]]
        if out["retrieval"] == "unavailable":
            lines.append("Library unavailable — no graph to read from; "
                         "the gate still runs on the question alone.")
        elif not lib["claims"]:
            lines.append("Run `/impossible digest` (standing physics "
                         "topics) or `/impossible read "
                         f"{rest.strip()[:60]}` first, then ask again.")
        lines += _claims_block(lib["claims"])
        gate = out["gate"]
        lines.append(f"Gate: {gate['gate_verdict']} — {gate['why']}")
        return "\n".join(lines)
    if cmd == "sources":
        from .sources import domains as _domains
        from .sources import normalize_domain
        from .sources import sources as _sources
        from .sources import sources_by_domain as _by_domain
        if rest:
            rows = _by_domain(normalize_domain(rest.strip()))
            header = f"{_TITLE} — sources for '{rest.strip()}' ({len(rows)})"
        else:
            rows = _sources()
            header = (f"{_TITLE} — digestion sources ({len(rows)} total; "
                      f"domains: {', '.join(_domains())})")
        if not rows:
            return header + "\n(none — unknown domain)"
        lines = [header]
        for s in rows:
            lines.append(f"• {s['name']} [{s['access']}] "
                         f"{','.join(s['domains'])} — {s['yields']}")
            lines.append(f"  {s['url']}")
        return "\n".join(lines)
    return _HELP
