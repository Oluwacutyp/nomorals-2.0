"""Command-truth audit: distinct commands must not answer identically.

Stephanie's screenshot had Pulse Status and Pulse Config returning
the same output — two commands, one renderer, a different header
word.  That is a *class* of bug ("commands don't do what they
should"), so the check is general, not a pulse one-off:

:func:`audit_surfaces` takes ``{command_name: callable -> str}``
(or pre-rendered strings), normalizes each output (case, whitespace,
a leading header line), and flags every pair of DISTINCT commands
whose answers are identical or near-identical.  Pairs that are
legitimately aliases are declared in ``aliases`` and never flagged;
everything else that collides is a finding with both names and the
similarity, for the owning department to fix.

Normalization deliberately strips the first line when it looks like
a header (``briefing schedule:`` vs ``briefing config:``) — a
different header over an identical body is exactly the failure this
audit exists to catch, so it must not count as a difference.

Used by: the pulses QA gate (status vs config), the wave-14 tests
(pulse + news surfaces), and available to any department's QA.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Callable

__all__ = ["audit_surfaces", "normalize_output", "outputs_collide",
           "audit_command_scopes"]


def normalize_output(text: Any) -> str:
    """Body-normalized output: header line dropped, case/space folded."""
    raw = str(text or "").strip()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    # Drop a leading header-ish line (short, ends with ':' or carries
    # no data separators) — headers are labels, not answers.
    if len(lines) > 1 and (lines[0].endswith(":")
                           or len(lines[0]) < 60
                           and not any(c in lines[0] for c in "•·|=")):
        lines = lines[1:]
    body = " ".join(lines).lower()
    body = re.sub(r"\s+", " ", body)
    # Volatile bits (times, dates, counts) must not mask identity:
    # two renders of the same body at different moments still collide.
    body = re.sub(r"\d{4}-\d{2}-\d{2}([ t]\d{2}:\d{2}(:\d{2})?)?",
                  "<ts>", body)
    body = re.sub(r"\b\d{1,2}:\d{2}\b", "<time>", body)
    return body.strip()


def outputs_collide(a: Any, b: Any, *, threshold: float = 0.92) -> float:
    """Similarity of two outputs' normalized bodies (0..1)."""
    na, nb = normalize_output(a), normalize_output(b)
    if not na or not nb:
        return 1.0 if na == nb else 0.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def audit_surfaces(
        surfaces: dict[str, Any],
        *, aliases: set[frozenset[str]] | None = None,
        threshold: float = 0.92) -> dict[str, Any]:
    """Flag distinct commands answering (near-)identically.

    ``surfaces`` maps command name -> output string or a zero-arg
    callable returning one (a callable that raises is itself a
    finding: a command that crashes is not telling the truth
    either).  ``aliases`` declares legitimate same-answer pairs.
    Returns ``{ok, checked, findings: [{commands, similarity,
    kind}]}`` — ``ok`` is False when any finding exists.
    """
    aliases = aliases or set()
    rendered: dict[str, str] = {}
    findings: list[dict[str, Any]] = []
    for name, surface in surfaces.items():
        try:
            rendered[name] = str(surface() if callable(surface)
                                 else surface)
        except Exception as exc:  # noqa: BLE001 — a crash is a finding
            findings.append({"commands": [name], "kind": "errored",
                             "similarity": None,
                             "detail": f"{type(exc).__name__}: {exc}"})
            rendered[name] = ""
    names = sorted(rendered)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if frozenset((a, b)) in aliases:
                continue
            sim = outputs_collide(rendered[a], rendered[b],
                                  threshold=threshold)
            if sim >= threshold:
                findings.append({
                    "commands": [a, b],
                    "kind": "identical" if sim == 1.0 else "near-identical",
                    "similarity": round(sim, 4),
                    "detail": (f"{a!r} and {b!r} answer with the "
                               "same body — distinct commands must "
                               "do distinct things"),
                })
    return {"ok": not findings, "checked": len(names),
            "findings": findings}


def audit_command_scopes(control: Any = None) -> dict[str, Any]:
    """Command x scope truth: registry labels vs grant behavior.

    The 2026-12-22 screenshot class: a command the system itself
    offers (menu button, document Next/Contents, catalog section)
    answering with a scope refusal, and its mirror — a kind labelled
    owner-only sitting in the public grant. This audit reads the
    live registry and flags:

    * public-grant kinds whose own label says owner-only
      (``flyer``/``fedauto`` were exactly this);
    * catalog navigation and document continuations that a
      non-owner may not run (dead menu/reader buttons);
    * personal desk forms (``read`` list/open) a non-owner MAY run
      (a leak in the other direction);
    * public kinds missing from the registry/details, and
      group-admin/decision kinds leaking into the public grant.

    Returns ``{ok, checked, findings}`` like :func:`audit_surfaces`.
    """
    # pulses is L2, social/chat is L4: caller injects the control
    # module (no upward import, static or dynamic).
    if control is None:
        raise ValueError(
            "audit_command_scopes requires the injected "
            "nomorals.social.chat.control module")
    CATALOG_COMMANDS = control.CATALOG_COMMANDS
    COMMAND_DETAILS = control.COMMAND_DETAILS
    CONTROL_COMMANDS = control.CONTROL_COMMANDS
    GROUP_ADMIN_COMMANDS = control.GROUP_ADMIN_COMMANDS
    GROUP_DECISION_COMMANDS = control.GROUP_DECISION_COMMANDS
    PUBLIC_COMMANDS = control.PUBLIC_COMMANDS
    caller_may_run = control.caller_may_run
    command_scope = control.command_scope

    findings: list[dict[str, Any]] = []

    def flag(kind: str, detail: str) -> None:
        findings.append({"commands": [kind], "kind": "scope",
                         "similarity": None, "detail": detail})

    for kind in sorted(PUBLIC_COMMANDS):
        if kind not in CONTROL_COMMANDS or kind not in COMMAND_DETAILS:
            flag(kind, f"/{kind} is in the public grant but missing "
                       "from the registry/details")
            continue
        what = str(COMMAND_DETAILS[kind].get("what", "")).lower()
        # A trailing/standalone owner-only label on the KIND itself
        # (subverb labels like video watch/brief are scoped inside
        # the handler and read "... (owner-only)" mid-text).
        if what.rstrip().endswith("owner-only.") or \
                "(owner only;" in what or "(owner-only;" in what:
            flag(kind, f"/{kind} is labelled owner-only but sits in "
                       "the public grant — strangers are promised a "
                       "command that refuses them")
    for kind in sorted(CATALOG_COMMANDS):
        if not caller_may_run(kind, False, "games 1"):
            flag(kind, f"catalog navigation /{kind} is not runnable "
                       "by a non-owner — menu buttons are dead taps")
    for tail in ("go tok123 n", "go tok123 c", "get tok123 pdf"):
        if not caller_may_run("read", False, tail):
            flag("read", f"/read {tail} (document continuation) is "
                         "not runnable by a non-owner — Next/Contents "
                         "buttons refuse the room they landed in")
    for tail in ("", "list", "open 1"):
        if caller_may_run("read", False, tail):
            flag("read", f"/read {tail or '(bare)'} (personal desk) "
                         "is runnable by a non-owner")
    for kind in sorted(GROUP_ADMIN_COMMANDS | GROUP_DECISION_COMMANDS):
        if kind in PUBLIC_COMMANDS:
            flag(kind, f"/{kind} is a group-admin/decision kind "
                       "leaking into the public grant")
        if command_scope(kind) not in ("group_admin", "group_decision"):
            flag(kind, f"/{kind} scope is {command_scope(kind)!r}, "
                       "not its group scope")
    return {"ok": not findings,
            "checked": len(PUBLIC_COMMANDS) + len(CATALOG_COMMANDS) + 6,
            "findings": findings}
