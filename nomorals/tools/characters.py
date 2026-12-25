"""The ``characters`` tool: agent-callable character casting and direction.

This is how the brain reaches the character bank through the tool loop —
she casts podcast hosts, room guests, game players, and conversation
partners herself, in plain language, not via commands.

Actions: list | cast | talk | direct | scene | podcast | arc | create | failures | learned | department.
"""
from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)


def _store() -> Any:
    from ..characters.store import CharacterStore
    return CharacterStore()


def _graph(store: Any) -> Any:
    import json

    from ..characters.relationships import RelationshipGraph
    g = RelationshipGraph()
    p = store.dir / "_relationships.json"
    if p.exists():
        try:
            g = RelationshipGraph.from_dict(json.loads(p.read_text("utf-8")))
        except Exception as exc:
            _log.debug("characters._graph failed", exc_info=True)
    return g


def _save_graph(store: Any, graph: Any) -> None:
    import json
    try:
        (store.dir / "_relationships.json").write_text(
            json.dumps(graph.to_dict(), indent=1), encoding="utf-8")
    except Exception as exc:
        _log.debug("characters._save_graph failed", exc_info=True)


def _suggest(registry: Any) -> Any:
    context = getattr(registry, "context", None)
    return getattr(context, "suggest", None) if context else None


def run_characters(context: Any, action: str = "list", target: str = "",
                   text: str = "", n: int = 1,
                   suggest: Any = None) -> str:
    """Run one characters action.

    The tool, the CLI (``nm characters``) and chat (``/characters``)
    all call this one function — the store, the graph and the
    suggest hook are the same in every surface. ``suggest`` is the
    brain's model hook (None = model-free replies, exactly as the
    tool already behaved when the registry had no suggest). The
    character store dir comes from ``NOMORALS_DATA_DIR`` (see
    ``characters.store.default_character_dir``); ``context`` is
    accepted for surface symmetry and future use.
    """
    _ = context
    from ..characters import Character
    from ..characters.arcs import arc_summary
    from ..characters.casting import ROLE_PRESETS, cast_for, cast_preset
    from ..characters.dialogue import converse
    from ..characters.ensemble import podcast_episode, run_scene

    action = (action or "list").lower().strip()
    if action == "department":
        # Department corporation surface (wave 10): target is the
        # department action, e.g. target="qa" / "speed-proof".
        import json as _json
        from ..characters.department import run_characters_department
        return _json.dumps(
            run_characters_department(target or "health"),
            indent=1, sort_keys=True, default=str)
    store = _store()
    graph = _graph(store)

    if action == "list":
        chars = store.all()
        if not chars:
            return "the character bank is empty."
        lines = []
        for c in chars:
            roles = f" [{', '.join(c.roles[:3])}]" if c.roles else ""
            lines.append(f"🎭 {c.name}{roles} — "
                         f"{', '.join(sorted(c.persona)[:3])}")
        return "\n".join(lines)

    if action == "cast":
        chars = store.all()
        if not chars:
            return "the character bank is empty — create someone first."
        purpose = (target or "conversation").lower()
        preset = ROLE_PRESETS.get(purpose, {})
        picks = cast_for(
            chars, role=preset.get("role", ""),
            traits=preset.get("traits"), skills=preset.get("skills"),
            topic=text, n=max(1, min(4, n)), graph=graph)
        if not picks:
            return "no one fits — the bank is empty."
        out = [f"🎬 casting for '{purpose}':"]
        for c, score, reason in picks:
            out.append(f"  • {c.name} ({score:.2f}) — {reason}")
        return "\n".join(out)

    if action == "talk":
        c = store.get_by_name(target)
        if c is None:
            return f"no character named '{target}'."
        dlg = converse("You are Devon, a warm AI companion.",
                       c, text or "hey", suggest, rounds=2, graph=graph)
        store.save(c)
        _save_graph(store, graph)
        # the reply shown is the CHARACTER's latest line — with an
        # even number of turns the dialogue's last turn is Devon's.
        own = [t for t in dlg.turns if t.speaker == c.name]
        last = own[-1] if own else (dlg.turns[-1] if dlg.turns else None)
        return f"🎭 {c.name}: {last.text}" if last else "…"

    if action == "direct":
        c = store.get_by_name(target)
        if c is None:
            return f"no character named '{target}'."
        # text = role + brief, e.g. "podcast_host interview about Afrobeats"
        bits = (text or "").split(None, 1)
        role = bits[0] if bits else "guest"
        brief = bits[1] if len(bits) > 1 else ""
        if role not in c.roles:
            c.roles.append(role)
        c.remember(f"Devon directed me as {role}: {brief[:200]}", 0.6)
        store.save(c)
        line = c.speak(
            f"Devon just cast you as {role} for: {brief}. "
            f"React in character — accept, riff on it, make it yours.",
            suggest)
        return f"🎬 {c.name} ({role}): {line}"

    if action == "scene":
        names = [w for w in target.split(",") if w.strip()]
        chars = [store.get_by_name(nm) for nm in names]
        chars = [c for c in chars if c is not None]
        if len(chars) < 2:
            return "a scene needs at least 2 characters from the bank."
        sc = run_scene(chars, title=text or "Scene",
                       topic=text or "anything", suggest=suggest,
                       rounds=4, graph=graph)
        for c in chars:
            store.save(c)
        _save_graph(store, graph)
        return (f"🎬 {sc.title} — "
                + ", ".join(sc.participants) + "\n"
                + sc.transcript(12))

    if action == "podcast":
        chars = store.all()
        if not chars:
            return "the character bank is empty."
        topic = target or text or "anything"
        # cast host + guests
        host_pick = cast_preset(chars, "podcast_host", n=1,
                                topic=topic, graph=graph)
        if not host_pick:
            return "no one can host."
        host = host_pick[0][0]
        guest_names = [w.strip() for w in text.split(",") if w.strip()]
        guests: list[Any] = []
        for gn in guest_names:
            g = store.get_by_name(gn)
            if g is not None and g.id != host.id:
                guests.append(g)
        if not guests:
            gpicks = cast_preset(
                chars, "podcast_guest", n=2, topic=topic, graph=graph,
                exclude={host.id})
            guests = [c for c, _, _ in gpicks if c.id != host.id][:2]
        if not guests:
            return f"{host.name} is ready to host, but there's no one to interview."
        ep = podcast_episode(host, guests, topic, suggest,
                             graph=graph, rounds=6)
        for c in [host] + guests:
            store.save(c)
        _save_graph(store, graph)
        return (f"🎙️ {ep.title}\nHost: {host.name} · Guests: "
                + ", ".join(g.name for g in guests) + "\n\n"
                + ep.transcript(16))

    if action == "arc":
        c = store.get_by_name(target)
        if c is None:
            return f"no character named '{target}'."
        return arc_summary(c)

    if action == "create":
        from ..characters import Character as _C
        name = (target or "").strip()
        if not name:
            return "give the character a name."
        if store.get_by_name(name):
            return f"🎭 {name} already exists."
        # Brain-grade creation: the model fleshes out the description
        desc = text or "an interesting person"
        c = _C(name=name)
        if suggest is not None:
            try:
                prompt = (
                    f"Create a deep, original character named {name}. "
                    f"Description: {desc}.\n"
                    f"Reply as JSON with keys: persona (object of "
                    f"trait: 0.0-1.0, 4-7 traits), backstory (2-3 "
                    f"sentences), core_motive (one line), knowledge "
                    f"(list of 4-6 things they know), goals (list of "
                    f"2-3), skills (object of skill: 0.0-1.0, 3-5), "
                    f"roles (list of 2-4 from: podcast_host, dj, gamer, "
                    f"sage, hype, interviewer, storyteller), beliefs "
                    f"(list of 2-3 strong opinions), secrets (list of "
                    f"1-2 hidden things), spine (0.0-1.0), expression "
                    f"(object with speech_patterns list and catchphrases "
                    f"list). JSON only.")
                import json as _json
                raw = (suggest(prompt) or "").strip()
                # tolerate fences
                if "```" in raw:
                    raw = raw.split("```")[1]
                    if raw.startswith("json"):
                        raw = raw[4:]
                data = _json.loads(raw)
                c.persona = {k: float(v) for k, v in
                             data.get("persona", {}).items()}
                c.backstory = str(data.get("backstory", ""))
                c.core_motive = str(data.get("core_motive", ""))
                c.knowledge = [str(x) for x in data.get("knowledge", [])]
                c.goals = [str(x) for x in data.get("goals", [])]
                c.skills = {k: float(v) for k, v in
                            data.get("skills", {}).items()}
                c.roles = [str(x) for x in data.get("roles", [])]
                for btxt in data.get("beliefs", []):
                    from ..characters.arcs import add_belief
                    add_belief(c, str(btxt), 0.7)
                c.secrets = [str(x) for x in data.get("secrets", [])]
                c.spine = float(data.get("spine", 0.6))
                c.expression = dict(data.get("expression", {}))
            except Exception as exc:
                _log.debug("characters.characters failed", exc_info=True)
        if not c.persona:
            c.persona = {"curious": 0.7, "warm": 0.6}
        store.save(c)
        return (f"🎭 {name} is alive.\n"
                f"{c.backstory[:200]}\n"
                f"Motive: {c.core_motive or '—'}\n"
                f"Roles: {', '.join(c.roles) or '—'}")

    if action == "failures":
        from ..characters.failures import format_failures
        return format_failures()

    if action == "learned":
        c = store.get_by_name(target)
        if c is None:
            return f"no character named '{target}'."
        from ..characters.learn import get_handle
        h = get_handle(c)
        if h is None:
            return f"🎭 {c.name} has no learn journal yet."
        return h.report()

    return (f"unknown action '{action}'. "
            "list | cast | talk | direct | scene | podcast | arc | create | failures | learned | department")

def register(registry: Any) -> None:
    context = registry.context
    @registry.register(
        "characters",
        description=(
            "Character bank: persistent agent personas Devon can cast, talk "
            "to, and direct. Actions: list (who's in the bank), cast "
            "<purpose> (pick the right character(s) for a moment — podcast "
            "host, room guest, game player, deep talk — with reasons), talk "
            "<name> <message> (converse with a character), direct <name> "
            "<role> <brief> (give a character a role for a scene), scene "
            "<title> <topic> <names...> (run a multi-character scene), "
            "podcast <topic> [guest names...] (cast + run a podcast episode), "
            "arc <name> (character's growth story), create <name> "
            "<description> (bring a new character to life from a plain-"
            "words description), failures (recent recorded character "
            "failures — best-effort fallbacks that fired instead of raising), "
            "learned <name> (what a character has learned from its graded "
            "lines — journal size, grades, scorer weights, learned taste), "
            "department <health|qa|metrics|learning|doctor|speed-proof|"
            "fairness|demo|specialists|capabilities|status|self-test> "
            "(the characters department corporation surface)."
        ),
        capability="characters.manage",
        parameters={
            "action": "str — list|cast|talk|direct|scene|podcast|arc|create|failures|learned|department",
            "target": "str — character name(s), purpose, or topic",
            "text": "str — message, brief, or description",
            "n": "int — how many to cast (default 1)",
        },
    )
    def characters(action: str = "list", target: str = "",
                   text: str = "", n: int = 1) -> str:
        return run_characters(context, action=action, target=target,
                              text=text, n=n,
                              suggest=_suggest(registry))
    return characters


# --- Wave 146: composed parity query ---
CHARACTERS_QUERY_ACTIONS = ("status", "home", "actions", "list",
                            "presets", "cast", "talk", "direct",
                            "scene", "podcast", "arc", "create",
                            "failures", "learned", "department")
_CQ_WRITES = ("talk", "direct", "scene", "podcast", "create")
_CQ_SOURCE = ("characters organ exactly (nomorals.tools.characters "
              "run_characters over characters store/graph/casting/"
              "dialogue/ensemble); same bank every surface, model "
              "hook absent named model-free, never a faked character")
_CQ_CATALOGUE = (
    {"name": "list", "action": "list",
     "does": "character bank paged with roles/persona"},
    {"name": "presets", "action": "presets",
     "does": "casting role presets paged"},
    {"name": "cast", "action": "cast",
     "does": "pick character(s) for a purpose, reasons named"},
    {"name": "talk", "action": "talk",
     "does": "converse with a character (POST)"},
    {"name": "direct", "action": "direct",
     "does": "give a character a role + brief (POST)"},
    {"name": "scene", "action": "scene",
     "does": "multi-character scene transcript (POST)"},
    {"name": "podcast", "action": "podcast",
     "does": "cast host+guests, episode transcript (POST)"},
    {"name": "arc", "action": "arc",
     "does": "one character's growth story"},
    {"name": "create", "action": "create",
     "does": "bring a new character to life (POST)"},
    {"name": "learned", "action": "learned",
     "does": "what a character learned from graded lines"},
    {"name": "failures", "action": "failures",
     "does": "recorded character fallbacks"},
    {"name": "department", "action": "department",
     "does": "characters department health/qa/metrics surface"},
)


def _cq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _CQ_SOURCE, **extra}


def _cq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def characters_query(action="status", *, limit=20, offset=0,
                     target="", text="", n=1, organ=None,
                     context=None):
    """Composed surface over the characters organ exactly;
    validation before any store touch, no second bank."""
    action = str(action or "status").strip().lower()
    if action not in CHARACTERS_QUERY_ACTIONS:
        return _cq_err(
            f"unknown characters action {action!r} — one of "
            f"{', '.join(CHARACTERS_QUERY_ACTIONS)}", action=action)
    for name, v in (("limit", limit), ("offset", offset), ("n", n)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _cq_err(f"{name} must be an integer",
                           action=action)
    if limit < 1 or offset < 0 or n < 1:
        return _cq_err("limit/n must be >= 1 and offset >= 0",
                       action=action)
    for name, v in (("target", target), ("text", text)):
        if not isinstance(v, str):
            return _cq_err(f"{name} must be a string", action=action)
    if action in ("talk", "direct", "arc", "create", "learned") \
            and not target.strip():
        return _cq_err(f"{action} needs a character name (target)",
                       action=action)
    if action == "scene" and len(
            [w for w in target.split(",") if w.strip()]) < 2:
        return _cq_err("scene needs at least 2 names in target "
                       "(comma-separated)", action=action)
    if organ is not None and not callable(organ):
        return _cq_err("organ must be callable", action=action)

    def run(act, tgt="", txt="", nn=1):
        if organ is not None:
            return organ(act, target=tgt, text=txt, n=nn)
        return run_characters(context, action=act, target=tgt,
                              text=txt, n=nn)

    base = {"ok": True, "action": action,
            "actions": list(CHARACTERS_QUERY_ACTIONS),
            "source": _CQ_SOURCE, "write": action in _CQ_WRITES}
    try:
        if action in ("home", "actions"):
            page, meta = _cq_page(
                [dict(s) for s in _CQ_CATALOGUE], limit, offset)
            return {**base, "catalogue": page, **meta,
                    "writes": list(_CQ_WRITES)}
        if action == "presets":
            from ..characters.casting import ROLE_PRESETS
            rows = [{"preset": k, **{kk: vv for kk, vv in v.items()}}
                    for k, v in sorted(ROLE_PRESETS.items())]
            page, meta = _cq_page(rows, limit, offset)
            return {**base, "presets": page, **meta}
        if action in ("status", "list"):
            if organ is None:
                chars = _store().all()
                rows = [{"name": c.name,
                         "roles": list(c.roles or []),
                         "persona": sorted((c.persona or {}).keys())}
                        for c in chars]
            else:
                out = str(run("list"))
                if "empty" in out:
                    rows = []
                else:
                    rows = [{"line": ln} for ln in out.splitlines()
                            if ln.strip()]
            page, meta = _cq_page(rows, limit, offset)
            result = {**base, "characters": page, **meta,
                      "bank_empty": not rows}
            if action == "status":
                result["catalogue"] = [dict(s)
                                       for s in _CQ_CATALOGUE]
            return result
        tgt = target.strip()
        if action == "department":
            tgt = tgt or "health"
        out = str(run(action, tgt, text, n))
        low = out.lower()
        if low.startswith("no character named"):
            return _cq_err(out, kind="not_found", action=action)
        if "bank is empty" in low or "no one fits" in low \
                or "no one can host" in low:
            return _cq_err(out, kind="unavailable", action=action)
        if low.startswith("unknown action"):
            return _cq_err(out, action=action)
        if action == "cast":
            rows = [{"line": ln.strip()} for ln in out.splitlines()
                    if ln.strip().startswith("•")]
            page, meta = _cq_page(rows, limit, offset)
            return {**base, "picks": page, **meta, "text": out,
                    "purpose": tgt or "conversation"}
        return {**base, "text": out, "target": tgt}
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _cq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_characters_query(out):
    if not out.get("ok"):
        return f"characters: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "actions"):
        return "\n".join(f"{s['name']} — {s['does']}"
                         for s in out["catalogue"])
    if a == "presets":
        return "\n".join(
            f"{r['preset']}: role={r.get('role', '')}"
            for r in out["presets"]) or "No casting presets."
    if a in ("status", "list"):
        lines = []
        for r in out["characters"]:
            if "line" in r:
                lines.append(r["line"])
            else:
                roles = (f" [{', '.join(r['roles'][:3])}]"
                         if r.get("roles") else "")
                lines.append(f"🎭 {r['name']}{roles} — "
                             f"{', '.join(r.get('persona', [])[:3])}")
        if a == "status":
            lines.insert(0, f"{out.get('total', 0)} character(s) "
                            "in the bank")
        return "\n".join(lines) or "the character bank is empty."
    return str(out.get("text") or "")
