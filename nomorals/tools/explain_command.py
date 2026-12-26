"""Brain tool: the shell-command explainer (ExplainShell core,
52-websites #43).

"what does this command do" / "explain `tar -czf …`" — paste a
shell command and get each fragment annotated with the exact help
text for that fragment, grounded in the man pages of the binaries
actually installed on this host, in ``--help`` output harvested
in the sandbox, or in tldr community pages. A fragment with no
grounded doc is marked unknown, never filled in silently.

The tool is a thin shell over ``nomorals.codews.explain``: the
organ owns the parser, the corpus and the matching, and never
executes anything. Two rungs are wired here, both injected into
the organ as fetchers: ``--help`` harvesting through the
sanctioned ``shell_run`` tool (tool-to-tool composition, the same
shape as ``dev_answer``'s ``run_code`` wiring) and tldr pages
through the organ's own urllib fetcher. ``explain_and_run`` is
the explain-before-run workflow: the explanation is produced
first, and only then is the command run in the sandbox through
``shell_run`` — the run result rides beside the explanation.
"""

from __future__ import annotations

from typing import Any

from ..codews.man_corpus import fetch_tldr_page
from ..core.policy import Capability
from .paper_reader import _home_from_context, _llm_from_context


def _shell_run_fn_from_registry(registry: Any):
    """A sandboxed-run callable over the ``shell_run`` tool, or None.

    ``registry.call`` returns an Outcome: ``.ok`` False means the
    runner is unavailable; ``.ok`` True carries the ``run_sandboxed``
    dict as ``.value``.
    """
    if registry is None:
        return None

    def _run(command: str, timeout: float = 30.0):
        try:
            outcome = registry.call(
                "shell_run", command=command, timeout=timeout)
        except Exception:  # noqa: BLE001 — a dead runner is a miss
            return None
        if not getattr(outcome, "ok", False):
            return None
        value = getattr(outcome, "value", None)
        return value if isinstance(value, dict) else None

    return _run


def _help_fetcher_from_registry(registry: Any):
    """A ``<cmd> --help`` harvester over ``shell_run``, or None.

    Runs ONLY ``<cmd> --help`` in the sandbox — never the command
    being explained — and returns its stdout when the run exits 0.
    """
    run = _shell_run_fn_from_registry(registry)
    if run is None:
        return None

    def _fetch(command: str):
        name = (command or "").strip().split("/")[-1]
        if not name:
            return None
        result = run(f"{name} --help", timeout=15.0)
        if not result or result.get("exit_code") != 0:
            return None
        text = (result.get("stdout") or "").strip()
        return text or None

    return _fetch


def register(registry: Any) -> None:
    """Attach the ``explain_command`` tool to a registry."""
    context = registry.context

    @registry.register(
        "explain_command",
        description=(
            "Shell-command explainer (ExplainShell core) — paste a "
            "shell command and get each fragment annotated with the "
            "exact help text for that fragment: the command, every "
            "option, arguments, pipes and redirects, grounded in the "
            "man pages of the binaries actually installed on this "
            "host, in --help output, or in tldr pages. A fragment "
            "with no grounded doc is marked unknown, never filled "
            "in silently. Ask 'what does this command do' or "
            "'explain `tar -czf …`'. action=<status|home|actions|"
            "list|show|explain|ingest|explain_and_run>; explain "
            "takes command=<the "
            "shell command>; ingest rebuilds the man corpus "
            "(man_roots=<comma-separated man roots>, force=<true>); "
            "explain_and_run explains first and then runs the "
            "command in the sandbox, returning the explanation "
            "beside the run result. The explainer itself never "
            "executes anything. Returns ok, explanation_id, "
            "command, fragments (each with doc/unknown/suggestion), "
            "summary, reply, or error."
        ),
        capability=Capability.NET_OUT,
    )
    def explain_command_tool(
        command: str = "",
        action: str = "explain",
        man_roots: str = "",
        force: bool = False,
        timeout: float = 120.0,
        explanation_id: str = "",
        query: str = "",
        limit: int = 100000,
        offset: int = 0,
    ) -> dict[str, Any]:
        # One composition (wave 184): the tool delegates to
        # explain_query exactly — an unknown action is refused
        # there instead of falling through to explain, and every
        # field is validated before any store/corpus touch. The
        # brain surface keeps its full-fragment/full-list shapes
        # via a large default page.
        home = _home_from_context(context)
        return explain_query(
            action, command=command,
            explanation_id=explanation_id, query=query,
            man_roots=man_roots, force=force, timeout=timeout,
            limit=limit, offset=offset, home=home,
            context=context,
            help_fetcher=_help_fetcher_from_registry(registry),
            tldr_fetcher=fetch_tldr_page,
            llm_fn=_llm_from_context(context),
            runner=_shell_run_fn_from_registry(registry))

# ── explain_query: parity composition (Wave 184) ─────────────────
# Composes the shell-command explainer organ (nomorals.codews.explain
# over the man corpus) into one validated query surface for endpoint /
# brain / plain-words parity. No second parser, corpus or store:
# explain delegates to the organ exactly (grounded fragments, unknowns
# marked never guessed), list/show read its durable store, ingest
# rebuilds its corpus. Reads are paged and create nothing on a fresh
# home; explain/ingest/explain_and_run are POST-only so command text
# (which may carry secrets) never rides a query string. The explainer
# never executes; only explain_and_run runs, through an injected
# sandboxed runner, after the explanation — no runner means the run
# is named unavailable, never faked.

import math as _math
from pathlib import Path as _Path

__all__ = ["register", "EXPLAIN_QUERY_ACTIONS", "explain_is_write",
           "explain_query", "format_explain_query"]

EXPLAIN_QUERY_ACTIONS = (
    "status", "home", "actions", "list", "show", "explain",
    "ingest", "explain_and_run")
_EXPLAIN_ALIASES = {"catalogue": "actions", "catalog": "actions",
                    "explanations": "list", "history": "list",
                    "get": "show", "rebuild": "ingest",
                    "run": "explain_and_run"}
_EXPLAIN_WRITE_ACTIONS = frozenset(
    ("explain", "ingest", "explain_and_run"))
_EXPLAIN_SOURCE = (
    "Devon shell-command explainer organ (host man pages first, "
    "then sibling man page, --help harvest, tldr; ungrounded "
    "fragments marked unknown, never guessed; the explainer "
    "itself never executes anything)")


def explain_is_write(action: Any) -> bool:
    """True when the action writes/runs (POST-only)."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _EXPLAIN_ALIASES.get(act, act) in _EXPLAIN_WRITE_ACTIONS


def _eq_err(message: str, kind: str = "bad_input",
            action: str = "") -> dict[str, Any]:
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "source": _EXPLAIN_SOURCE}


def _eq_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _eq_home(home: Any, context: Any) -> _Path:
    if home:
        return _Path(str(home)).expanduser()
    found = _home_from_context(context) if context is not None \
        else None
    if found:
        return _Path(str(found)).expanduser()
    from ..core.paths import nm_home

    return nm_home()


def explain_query(action: str = "status", *, command: str = "",
                  explanation_id: str = "", query: str = "",
                  man_roots: Any = "", force: Any = False,
                  auto_ingest: Any = True, timeout: Any = 120.0,
                  limit: Any = 20, offset: Any = 0,
                  home: Any = None, context: Any = None,
                  help_fetcher: Any = None,
                  tldr_fetcher: Any = None, llm_fn: Any = None,
                  runner: Any = None) -> dict[str, Any]:
    """Compose the explainer organ exactly. All validation
    (unknown action, bool paging, non-string fields, non-bool
    force/auto_ingest, bool/NaN/negative timeout, empty or
    over-cap command, missing show id, explicit man roots that
    do not exist) runs before any store/corpus/network touch;
    a missing explanation is not_found, an ambiguous id prefix
    is refused naming the matches, a missing runner leaves the
    explanation standing with the run named unavailable."""
    if action is not None and not isinstance(action, str):
        return _eq_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _EXPLAIN_ALIASES.get(raw, raw)
    if action not in EXPLAIN_QUERY_ACTIONS:
        return _eq_err(f"unknown action {action!r} — one of "
                       f"{', '.join(EXPLAIN_QUERY_ACTIONS)}",
                       action=action)
    for label, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _eq_err(f"{label} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _eq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for label, value in (("command", command),
                         ("explanation_id", explanation_id),
                         ("query", query)):
        if value is not None and not isinstance(value, str):
            return _eq_err(f"{label} must be a string",
                           action=action)
    for label, value in (("force", force),
                         ("auto_ingest", auto_ingest)):
        if not isinstance(value, bool):
            return _eq_err(f"{label} must be true or false",
                           action=action)
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not _math.isfinite(float(timeout)) \
            or float(timeout) <= 0:
        return _eq_err("timeout must be a positive number of "
                       "seconds", action=action)
    if home is not None and not isinstance(home, (str, _Path)):
        return _eq_err("home must be a string", action=action)
    for label, value in (("help_fetcher", help_fetcher),
                         ("tldr_fetcher", tldr_fetcher),
                         ("llm_fn", llm_fn), ("runner", runner)):
        if value is not None and not callable(value):
            return _eq_err(f"{label} must be callable",
                           action=action)
    # man_roots: comma string (tool shape) or list of paths.
    roots: list[str] = []
    if man_roots is None or man_roots == "":
        roots = []
    elif isinstance(man_roots, str):
        roots = [r.strip() for r in man_roots.split(",")
                 if r.strip()]
    elif isinstance(man_roots, (list, tuple)):
        for entry in man_roots:
            if not isinstance(entry, (str, _Path)) \
                    or not str(entry).strip():
                return _eq_err("man_roots entries must be "
                               "non-empty paths", action=action)
            roots.append(str(entry).strip())
    elif isinstance(man_roots, _Path):
        roots = [str(man_roots)]
    else:
        return _eq_err("man_roots must be a comma-separated "
                       "string or a list of paths", action=action)
    roots = list(dict.fromkeys(roots))
    command = (command or "").strip()
    explanation_id = (explanation_id or "").strip()
    query = (query or "").strip().lower()

    from ..codews.explain import (explain_command as _explain,
                                  format_explanation_reply,
                                  max_command_chars,
                                  open_explanation_store)
    from ..codews.man_corpus import open_man_corpus

    if action in ("explain", "explain_and_run"):
        if not command:
            return _eq_err("explain needs a command",
                           action=action)
        cap = max_command_chars()
        if cap and len(command) > cap:
            return _eq_err(
                f"command too long ({len(command)} chars, "
                f"max {cap})", action=action)
    if action == "show" and not explanation_id:
        # The brain tool historically carried the id in command=.
        explanation_id = command
        if not explanation_id:
            return _eq_err("show needs explanation_id=<id from "
                           "list>", action=action)
    missing_roots: list[str] = []
    if action == "ingest" and roots:
        missing_roots = [r for r in roots
                         if not _Path(r).expanduser().is_dir()]
        if len(missing_roots) == len(roots):
            return _eq_err(
                "no such man root: " + ", ".join(missing_roots),
                kind="not_found", action=action)

    home_path = _eq_home(home, context)
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(EXPLAIN_QUERY_ACTIONS),
        "post_only": [a for a in EXPLAIN_QUERY_ACTIONS
                      if explain_is_write(a)],
        "source": _EXPLAIN_SOURCE}
    corpus_path = home_path / "data" / "man_corpus.sqlite"

    if action in ("status", "home", "actions"):
        rows = [{"name": a, "write": explain_is_write(a)}
                for a in EXPLAIN_QUERY_ACTIONS]
        if query:
            rows = [r for r in rows if query in r["name"]]
        page, meta = _eq_page(rows, limit, offset)
        # Reads create nothing: an absent corpus is reported, not
        # opened into existence.
        if corpus_path.is_file():
            corpus = open_man_corpus(home_path)
            try:
                status = corpus.status()
            finally:
                corpus.close()
            present = True
        else:
            status = {"pages": 0, "options": 0, "roots": [],
                      "path": str(corpus_path),
                      "last_ingest": None}
            present = False
        store = open_explanation_store(home_path)
        return {**base, "catalogue": page, **meta, **status,
                "corpus_present": present,
                "explanations": len(store.list()),
                "recovered_from_corruption":
                    store.recovered_from_corruption,
                "corrupt_backup": store.corrupt_backup,
                "max_command_chars": max_command_chars(),
                "default_man_roots": ["/usr/share/man",
                                      "/usr/local/share/man"],
                "rungs": ["man", "man (sibling page)", "help",
                          "tldr", "bash builtins"],
                "note": ("explain takes command text "
                         "(POST-only) and grounds each fragment "
                         "or marks it unknown; ingest rebuilds "
                         "the man corpus"
                         + ("" if present else
                            "; no corpus yet — explain "
                            "auto-ingests the host man pages, "
                            "or ingest first"))}
    if action == "list":
        store = open_explanation_store(home_path)
        rows = store.list()
        if query:
            rows = [r for r in rows
                    if query in str(r.get("command", "")).lower()
                    or query in str(
                        r.get("explanation_id", "")).lower()]
        page, meta = _eq_page(rows, limit, offset)
        return {**base, "explanations": page, **meta,
                "recovered_from_corruption":
                    store.recovered_from_corruption}
    if action == "show":
        store = open_explanation_store(home_path)
        ids = [str(r.get("explanation_id", ""))
               for r in store.list()]
        exact = [i for i in ids if i == explanation_id]
        matches = exact or [i for i in ids
                            if i.startswith(explanation_id)]
        if not matches:
            return _eq_err(f"no stored explanation "
                           f"'{explanation_id}'",
                           kind="not_found", action=action)
        if len(matches) > 1:
            return {**_eq_err(
                f"explanation id prefix '{explanation_id}' is "
                f"ambiguous — {len(matches)} matches, give more "
                f"of the id", kind="refused", action=action),
                "matches": matches}
        row = store.get(matches[0])
        if row is None:  # raced deletion: honest, not invented
            return _eq_err(f"no stored explanation "
                           f"'{explanation_id}'",
                           kind="not_found", action=action)
        fragments = list(row.get("fragments") or [])
        page, meta = _eq_page(fragments, limit, offset)
        return {**base, **row, "ok": True, "fragments": page,
                **meta,
                "reply": format_explanation_reply(
                    {**row, "ok": True})}
    if action == "ingest":
        corpus = open_man_corpus(home_path)
        try:
            stats = corpus.ingest(roots or None, force=force)
            status = corpus.status()
        finally:
            corpus.close()
        note = ""
        if stats.get("pages", 0) == 0 \
                and stats.get("skipped", 0) == 0:
            note = ("no man pages found under "
                    + ", ".join(stats.get("roots") or [])
                    + " — explanations will mark fragments "
                      "unknown until a corpus exists")
        return {**base, **stats, "corpus": status,
                "missing_roots": missing_roots, "note": note}
    # explain / explain_and_run
    store = open_explanation_store(home_path)
    explanation = _explain(
        home_path, command, store=store, llm_fn=llm_fn,
        help_fetcher=help_fetcher, tldr_fetcher=tldr_fetcher,
        auto_ingest=auto_ingest)
    if not explanation.get("ok"):
        message = str(explanation.get("error")
                      or "explain failed")
        kind = "bad_input" if ("needs" in message
                               or "too long" in message) \
            else "upstream"
        return _eq_err(message, kind=kind, action=action)
    fragments = list(explanation.get("fragments") or [])
    page, meta = _eq_page(fragments, limit, offset)
    sources = sorted({str((f.get("doc") or {}).get("source"))
                      for f in fragments
                      if (f.get("doc") or {}).get("source")})
    out = {**base, **explanation, "ok": True,
           "fragments": page, **meta, "sources": sources,
           "rungs_available": {
               "man": True, "help": help_fetcher is not None,
               "tldr": tldr_fetcher is not None,
               "llm_summary": llm_fn is not None}}
    if action == "explain":
        return out
    if runner is None:
        return {**out, "run": None, "run_status": "unavailable",
                "run_error": "no sandboxed runner on this "
                             "surface — the explanation stands, "
                             "nothing was run"}
    try:
        result = runner(command, timeout=float(timeout))
    except Exception as exc:  # noqa: BLE001 - named, stands
        return {**out, "run": None, "run_status": "upstream",
                "run_error": f"sandboxed runner failed: {exc} — "
                             "the explanation stands"}
    if not isinstance(result, dict):
        return {**out, "run": None, "run_status": "refused",
                "run_error": "sandboxed runner refused the "
                             "command — the explanation stands, "
                             "nothing was run"}
    return {**out, "run": result, "run_status": "ran"}


def format_explain_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Explain: {out.get('error') or 'failed'}"
    action = out.get("action")
    lines: list[str] = []
    if action in ("status", "home", "actions"):
        lines.append("Explain actions:")
        lines += [f"• {r['name']}"
                  + (" (POST-only)" if r.get("write") else "")
                  for r in out.get("catalogue") or []]
        lines.append(
            f"Man corpus: {out.get('pages')} page(s), "
            f"{out.get('options')} documented option(s); "
            f"{out.get('explanations')} stored explanation(s).")
        if out.get("note"):
            lines.append(str(out["note"]))
    elif action == "list":
        lines.append(f"Stored explanations ({out.get('total')}):")
        lines += [f"• {r.get('explanation_id')} — "
                  f"{r.get('command')}"
                  for r in out.get("explanations") or []]
    elif action == "ingest":
        lines.append(
            f"Man corpus ingested: {out.get('pages')} page(s), "
            f"{out.get('options')} option(s), "
            f"{out.get('skipped')} unchanged skipped.")
        if out.get("missing_roots"):
            lines.append("Missing roots: "
                         + ", ".join(out["missing_roots"]))
        if out.get("note"):
            lines.append(str(out["note"]))
    else:  # show / explain / explain_and_run
        lines.append(f"$ {out.get('command', '')}")
        if out.get("plain_summary"):
            lines.append(str(out["plain_summary"]))
        for frag in out.get("fragments") or []:
            doc = frag.get("doc") or {}
            if frag.get("unknown"):
                note = "no documentation on this host"
                if frag.get("suggestion"):
                    note += f" — did you mean {frag['suggestion']}?"
                lines.append(f"?: {frag.get('token')} — {note}")
            elif doc.get("excerpt"):
                lines.append(
                    f"• {frag.get('token')} — {doc['excerpt']} "
                    f"({doc.get('source', '')}"
                    + (f" {doc['page']}" if doc.get("page")
                       else "") + ")")
            else:
                lines.append(
                    f"• {frag.get('token')} — "
                    f"{frag.get('detail') or frag.get('role')}")
        if out.get("summary"):
            lines.append(str(out["summary"]))
        if action == "explain_and_run":
            run = out.get("run")
            if isinstance(run, dict):
                lines.append(
                    f"Ran in sandbox: exit "
                    f"{run.get('exit_code')}")
                stdout = str(run.get("stdout") or "").strip()
                if stdout:
                    lines.append(stdout[:500])
            elif out.get("run_error"):
                lines.append(str(out["run_error"]))
    if out.get("has_more"):
        lines.append("…more — ask for the next page.")
    lines.append(f"Provenance: {out.get('source')}")
    return "\n".join(lines)
