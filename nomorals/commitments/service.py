"""Commitments service + chat surface — the obligation layer, reachable.

Census #20 (base 4f0beb8): ``nomorals/commitments`` had a chat
surface (``/commitments``) and a weekly-review tick, but no CLI twin
and no brain tool, and its ``library.json`` still claimed "no command
wiring". This module is the organ-side half of that wiring: a service
delegating the existing :class:`CommitmentLedger` (never duplicating
it), a designed ``/commitments`` chat handler, and button data. The
CLI twin (``nm commitments``) and the brain tool (``commitments``)
delegate here too, so chat / CLI / brain run one implementation over
one ledger at ``<home>/data/commitments.json``.

Household composition (census #20, queue #15): the shared household
commitments live in ``nomorals/household`` (wired on
``feat/health-life-people``, awaiting the user's merge — NOT on main
yet). This service does not duplicate that store: when the household
service import resolves it lists the shared commitments alongside
the personal ledger, each row tagged ``source`` (``personal`` /
``household``); when it does not resolve (main today) the unified
view honestly reports ``household_available: false`` and the
household verbs refuse in words, pointing at the pending merge.
Household rows are read-only here — household transitions stay on
``/household`` / the ``household`` tool, so the two surfaces never
split one commitment's state.

Caps: none by default. ``NM_COMMITMENTS_MAX_LIST`` bounds list
rendering only when set to a positive integer; ``0``/unset =
unlimited. Truncation is always reported, never silent.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .ledger import (
    CommitmentLedger,
    extract_commitments,
    format_deadline,
    nudge_text,
    parse_deadline,
)

__all__ = [
    "CommitmentService",
    "handle_commitments_command",
    "buttons_for_commitments",
    "render_frame",
    "copyable",
    "COMMITMENT_VERBS",
]

COMMITMENT_VERBS = ("list", "add", "kept", "broken", "cancel", "overdue",
                    "due", "reliability", "verify", "household",
                    "extract", "audit", "remind", "help")


# Registration only (slice 33): _env_cap() already reads this knob
# at call time; 0 (the default) = list every commitment.
register_cap("NM_COMMITMENTS_MAX_LIST", 0, area="commitments",
             what="most commitments shown by the commitments list action (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default)."""
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def _capped(rows: list, cap: int) -> tuple[list, bool]:
    if cap and len(rows) > cap:
        return rows[:cap], True
    return rows, False


def copyable(command: str) -> str:
    """One command in its own copyable span (house code span)."""
    cmd = command.strip()
    if not cmd.startswith("/"):
        cmd = "/" + cmd
    return f"`{cmd}`"


def render_frame(title: str, lines: list[str], *,
                 commands: list[str] | None = None) -> str:
    """Designed frame: bold header, divider, copyable commands."""
    out = [f"🤝 𝗖𝗢𝗠𝗠𝗜𝗧𝗠𝗘𝗡𝗧𝗦 — {title}", "━" * 24]
    out.extend(lines)
    if commands:
        out.append("─" * 24)
        out.extend(copyable(c) for c in commands)
    return "\n".join(out)


def buttons_for_commitments(view: str = "list",
                            rows: list[dict] | None = None,
                            ) -> list[list[tuple[str, str]]]:
    """Inline-button data: (label, callback) rows.

    Callback data is the command without the slash (tgbot_buttons
    convention, ≤47 bytes). Every button lands on the thing shown or
    its family — open rows get their own Kept / Broken buttons.
    Callbacks carry the id's unique 8-hex prefix (the resolver
    accepts prefixes); the copyable commands in the frame carry the
    full id.
    """
    rows_out: list[list[tuple[str, str]]] = []
    if view in ("list", "overdue", "due", "household") and rows:
        for r in rows:
            if r.get("status") == "open":
                cid = str(r.get("id", ""))
                short = cid[:11] if cid.startswith("cm-") else cid[:12]
                src = str(r.get("source") or "personal")
                if src == "personal":
                    rows_out.append([
                        (f"✅ Kept: {str(r.get('what', ''))[:20]}",
                         f"commitments kept {short}"),
                        (f"❌ Broken: {str(r.get('what', ''))[:18]}",
                         f"commitments broken {short}"),
                    ])
    nav = [("📋 Open", "commitments list"),
           ("⏰ Overdue", "commitments overdue"),
           ("📊 Reliability", "commitments reliability")]
    rows_out.append(nav)
    rows_out.append([("🏠 Household", "commitments household"),
                     ("✔️ Verify", "commitments verify")])
    return rows_out


def _fmt_row(c: Any) -> str:
    """One commitment row, ledger object or unified dict alike."""
    if isinstance(c, dict):
        what = str(c.get("what", ""))
        who = c.get("promisee") or c.get("owner_person")
        deadline = c.get("deadline") if c.get("deadline") is not None \
            else c.get("due")
        status = str(c.get("status", "open"))
        cid = str(c.get("id", ""))
        src = str(c.get("source") or "personal")
        overdue = bool(deadline) and status == "open" and \
            float(deadline) < time.time()
    else:
        what = c.what
        who = c.promisee
        deadline = c.deadline
        status = c.status
        cid = c.id
        src = "personal"
        overdue = bool(deadline) and c.is_overdue()
    due = format_deadline(deadline) if deadline else "no deadline"
    if overdue:
        due += " (OVERDUE)"
    who_txt = f" → {who}" if who else ""
    src_txt = " 🏠" if src == "household" else ""
    return f"  {cid}: {what}{who_txt} — {due} [{status}]{src_txt}"


def _household_service(home: Any) -> Any | None:
    """The #15 household service, or None when it is not merged yet."""
    try:
        from ..household.service import HouseholdService
    except Exception:  # noqa: BLE001 — unmerged branch, not an error
        return None
    try:
        if home is not None:
            return HouseholdService.at_root(Path(home) / "family")
        return HouseholdService()
    except Exception:  # noqa: BLE001 — no household yet reads as absent
        return None


class CommitmentService:
    """The obligation layer over one ledger (+ the household, when merged).

    ``home`` is the owner's home dir (``<home>/data/commitments.json``);
    ``path`` overrides the ledger file outright (tests); ``ledger``
    injects a ready ledger. The ledger is the truth; the planning
    world graph is a projection of it (see :meth:`sync_graph`).
    """

    def __init__(self, home: Any = None, path: str | None = None,
                 ledger: CommitmentLedger | None = None) -> None:
        self.home = Path(home) if home is not None else None
        if ledger is not None:
            self._ledger = ledger
        elif path is not None:
            self._ledger = CommitmentLedger(str(path))
        elif self.home is not None:
            self._ledger = CommitmentLedger(
                str(self.home / "data" / "commitments.json"))
        else:
            self._ledger = CommitmentLedger()

    @property
    def ledger(self) -> CommitmentLedger:
        return self._ledger

    # ── graph projection ─────────────────────────────────────────
    def sync_graph(self) -> int:
        """Project the ledger into the planning world graph (AA-12).

        Best-effort: the ledger is the truth and the graph a
        projection — a sync failure is logged, never raised. Returns
        the number of commitments projected.
        """
        try:
            from ..planning.commitment_sync import sync_ledger_to_graph
            from ..planning.graph import WorldGraph

            # Anchor at THIS service's home (the DecisionService
            # pattern): a bare WorldGraph() resolves through the
            # process-global NM_HOME, so commitments recorded
            # under one home projected into another home's graph
            # and the runtime's per-home _world_graph() read 0
            # nodes (wave67). Ledger path derives the home when
            # the service was built from a path/ledger alone:
            # <home>/data/commitments.json -> <home>.
            home = self.home
            if home is None and getattr(self._ledger, "path", None):
                home = Path(self._ledger.path).resolve().parents[1]
            graph = (WorldGraph(
                str(Path(home) / "planning" / "world_graph.db"))
                if home is not None else WorldGraph())
            return sync_ledger_to_graph(self._ledger, graph)
        except Exception as exc:  # noqa: BLE001 — projection, never fatal
            import logging

            logging.getLogger(__name__).warning(
                "commitment graph sync failed: %s", exc)
            return 0

    # ── household composition (#15, lazy) ────────────────────────
    def household_available(self) -> bool:
        """True once the household layer (feat/health-life-people) merges."""
        svc = _household_service(self.home)
        if svc is None:
            return False
        try:
            svc.close()
        except Exception:  # noqa: BLE001 — close is best-effort
            pass
        return True

    def household_commitments(self) -> list[dict[str, Any]]:
        """Shared household commitments, normalised to unified rows.

        Raises LookupError when the household layer is not merged yet
        or no household exists — the caller renders that honestly.
        """
        svc = _household_service(self.home)
        if svc is None:
            raise LookupError(
                "household layer not merged yet — shared commitments "
                "land with feat/health-life-people; personal "
                "commitments are unaffected")
        try:
            result = svc.list_kind("commitments")
            rows = result.get("rows", []) if isinstance(result, dict) \
                else list(result or [])
        finally:
            try:
                svc.close()
            except Exception:  # noqa: BLE001 — close is best-effort
                pass
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append({
                "id": str(r.get("id", "")),
                "what": str(r.get("what", "")),
                "promisee": r.get("owner_person"),
                "deadline": r.get("due"),
                "status": str(r.get("status", "open")),
                "source": "household",
            })
        return out

    def unified_open(self) -> tuple[list[dict[str, Any]], bool]:
        """Personal + household open commitments; (rows, household_ok)."""
        rows = [{
            "id": c.id, "what": c.what, "promisee": c.promisee,
            "deadline": c.deadline, "status": c.status,
            "source": "personal",
        } for c in self._ledger.open_commitments()]
        try:
            rows.extend(c for c in self.household_commitments()
                        if c.get("status") == "open")
            return rows, True
        except LookupError:
            return rows, False

    # ── ledger operations ────────────────────────────────────────
    def resolve(self, ref: str) -> Any | None:
        """Exact id, else unique id-prefix, else None."""
        ref = (ref or "").strip()
        if ref in self._ledger.commitments:
            return self._ledger.commitments[ref]
        matches = [c for cid, c in self._ledger.commitments.items()
                   if cid.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def add(self, what: str, *, deadline: float | None = None,
            promisee: str | None = None,
            source_text: str = "") -> Any:
        """Record a commitment; syncs the graph projection."""
        c = self._ledger.add(what=what, deadline=deadline,
                             promisee=promisee, source_text=source_text)
        self.sync_graph()
        return c

    def mark(self, verb: str, ref: str, evidence: str = "") -> Any:
        """Mark kept / broken / cancelled by id or unique prefix."""
        c = self.resolve(ref)
        if c is None:
            raise LookupError(
                f"no commitment matching {ref!r} — "
                "/commitments list shows ids.")
        if verb == "kept":
            self._ledger.mark_kept(c.id, evidence)
        elif verb == "broken":
            self._ledger.mark_broken(c.id, evidence)
        elif verb == "cancel":
            self._ledger.cancel(c.id, evidence)
        else:
            raise ValueError(f"unknown mark verb {verb!r}")
        self.sync_graph()
        return self._ledger.commitments[c.id]

    def extract(self, text: str, *, sender: str = "owner",
                promisee: str | None = None,
                ts: float | None = None) -> list[Any]:
        """Extract explicit promises from text and record them.

        Only explicit promise language records anything (hedges,
        questions, third-person and past tense produce nothing) —
        the ledger's never-hallucinate rule, unchanged. The source
        id is a hash of the text, so re-feeding the same promise
        re-derives the same commitment id and never duplicates it.
        """
        import hashlib

        source_id = "extract-" + hashlib.sha1(
            text.encode("utf-8")).hexdigest()[:12]
        added = self._ledger.extract_and_record([{
            "text": text, "sender": sender, "recipient": promisee,
            "timestamp": float(ts if ts is not None else time.time()),
            "id": source_id,
        }])
        if added:
            self.sync_graph()
        return added

    def reminders(self, within_seconds: float = 86400) -> list[dict[str, Any]]:
        """Due-soon + overdue items with their nudge text, read-only.

        Slice 5: the reminder surface Devon herself can call. Unlike
        :meth:`CommitmentLedger.nudges` this does NOT append a
        ``reminded`` audit entry — listing what is due is not a
        reminder being sent. The sending paths (the hourly boot
        producer, the brain tool's armed one-shot jobs) log their own
        delivery, so the ledger never records a nag that never went
        out. ``within_seconds=0`` means every open commitment,
        including ones with no deadline.
        """
        import time as _time

        now = _time.time()
        if within_seconds == 0:
            due = self._ledger.open_commitments()
        else:
            due = self._ledger.due_soon(within_seconds, now)
        out: list[dict[str, Any]] = []
        for c in due:
            out.append({
                "id": c.id, "what": c.what, "promisee": c.promisee,
                "deadline": c.deadline, "status": c.status,
                "source": "personal",
                "overdue": c.is_overdue(now),
                "nudge": nudge_text(c, now),
            })
        return out

    def status(self) -> dict[str, Any]:
        """Counts + reliability + household availability, one dict."""
        rel = self._ledger.reliability()
        _rows, household_ok = self.unified_open()
        return {
            "open": len(self._ledger.open_commitments()),
            "kept": rel.get("kept", 0),
            "broken": rel.get("broken", 0),
            "reliability_rate": rel.get("rate"),
            "reliability": self._ledger.reliability_sentence(),
            "overdue": len(self._ledger.overdue()),
            "due_24h": len(self._ledger.due_soon()),
            "household_available": household_ok,
            "household_open": sum(
                1 for r in _rows if r.get("source") == "household"),
        }


def _list_lines(svc: CommitmentService, rows: list[dict[str, Any]],
                title: str) -> list[str]:
    cap = _env_cap("NM_COMMITMENTS_MAX_LIST")
    shown, truncated = _capped(rows, cap)
    lines = [f"{title} ({len(rows)}):"]
    lines.extend(_fmt_row(r) for r in shown)
    if truncated:
        lines.append(f"… {len(rows) - len(shown)} more — "
                     "NM_COMMITMENTS_MAX_LIST is set; unset it (0) "
                     "for the full list.")
    return lines


def handle_commitments_command(tail: str, svc: CommitmentService) -> str:
    """Designed ``/commitments`` handler. Never raises (usage on error).

    The same verbs chat always had — list/add/kept/broken/cancel/
    overdue/due/reliability/verify — plus ``status`` (counts +
    reliability + household availability, the brain tool's default
    action), ``household`` (the unified personal + shared view),
    ``remind`` (due-soon + overdue with nudge text, read-only) and
    ``extract`` (record promises found in supplied text). Every reply
    is a framed block with each command in its own copyable span; the
    runtime wraps the reply with :func:`buttons_for_commitments` for
    tappable rows.
    """
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""
    ledger = svc.ledger
    usage = [
        "/commitments status · list · add <what> [by <deadline>]",
        "kept|broken|cancel <id> [evidence] · overdue · due",
        "remind [hours] · reliability [promisee] · verify · household",
        "extract <text> · audit [n]",
    ]
    if verb == "status":
        st = svc.status()
        lines = [
            f"open: {st['open']} · kept: {st['kept']} · "
            f"broken: {st['broken']}",
            f"reliability: {st['reliability']}",
            f"overdue: {st['overdue']} · due in 24h: {st['due_24h']}",
        ]
        if st["household_available"]:
            lines.append(
                f"🏠 household shared open: {st['household_open']}")
        else:
            lines.append("🏠 household shared commitments: not merged "
                         "yet (feat/health-life-people) — personal "
                         "only here.")
        return render_frame(
            "Status", lines,
            commands=["/commitments list", "/commitments overdue",
                      "/commitments reliability"])
    if verb in ("list", "open", ""):
        rows, household_ok = svc.unified_open()
        if not rows:
            return render_frame(
                "Nothing open",
                ["nothing open — record a promise and it is tracked "
                 "until it is kept or broken."],
                commands=["/commitments add call Ada back by Friday",
                          "/commitments extract I will send the deck by Tuesday"])
        lines = _list_lines(svc, rows, "Open commitments")
        if not household_ok:
            lines.append("🏠 household shared commitments: not merged yet "
                         "(feat/health-life-people) — personal only here.")
        return render_frame(
            "Open", lines,
            commands=["/commitments overdue", "/commitments reliability",
                      "/commitments household"])
    if verb == "add":
        what = rest.strip()
        if not what:
            return render_frame(
                "Usage",
                ["add a promise: what is owed, and by when."],
                commands=["/commitments add call Ada back by Friday"])
        deadline = None
        deadline_note = ""
        if " by " in f" {what.lower()} ":
            idx = what.lower().rfind(" by ")
            candidate = what[idx + 4:].strip()
            parsed = parse_deadline(candidate)
            if parsed is not None:
                deadline = parsed
                what = what[:idx].strip()
            else:
                deadline_note = " (deadline not understood — recorded without one)"
        if not what:
            return "usage: /commitments add <what> [by <deadline>]"
        c = svc.add(what=what, deadline=deadline,
                    source_text=f"/commitments add {rest}")
        return render_frame(
            "Recorded",
            [f"{_fmt_row(c).strip()}{deadline_note}",
             "tracked until it is kept or broken."],
            commands=[f"/commitments kept {c.id}",
                      f"/commitments broken {c.id}",
                      "/commitments list"])
    if verb in ("kept", "broken", "cancel"):
        bits = rest.strip().split(None, 1)
        if not bits:
            return render_frame(
                "Usage",
                [f"mark a promise {verb}: give its id."],
                commands=[f"/commitments {verb} <id> [evidence]",
                          "/commitments list"])
        try:
            c = svc.mark(verb, bits[0], bits[1] if len(bits) > 1 else "")
        except LookupError as exc:
            return str(exc)
        rel = ledger.reliability_sentence()
        lines = [f"marked {verb}: {c.what} [{c.id}]"]
        if rel:
            lines.append(f"📊 {rel}")
        return render_frame(
            f"Marked {verb}", lines,
            commands=["/commitments list", "/commitments reliability"])
    if verb == "overdue":
        rows = [{"id": c.id, "what": c.what, "promisee": c.promisee,
                 "deadline": c.deadline, "status": c.status,
                 "source": "personal"} for c in ledger.overdue()]
        if not rows:
            return render_frame("Overdue", ["nothing overdue."],
                                commands=["/commitments list"])
        return render_frame("Overdue", _list_lines(svc, rows, "Overdue"),
                            commands=["/commitments list"])
    if verb == "due":
        rows = [{"id": c.id, "what": c.what, "promisee": c.promisee,
                 "deadline": c.deadline, "status": c.status,
                 "source": "personal"}
                for c in ledger.due_soon()]
        if not rows:
            return render_frame("Due soon", ["nothing due in the next 24h."],
                                commands=["/commitments list"])
        return render_frame("Due soon", _list_lines(svc, rows, "Due soon"),
                            commands=["/commitments list"])
    if verb == "remind":
        # Read-only: due-soon + overdue with their nudge text.
        # `remind [hours]` widens the window (0 = every open item);
        # nothing is armed and nothing is logged here — the hourly
        # boot producer sends the nudges, the brain tool arms
        # one-shot reminder jobs on request (remind arm=true).
        hours = 24.0
        if rest.strip():
            try:
                hours = float(rest.strip().split()[0])
            except ValueError:
                hours = 24.0
        window = 0.0 if hours == 0 else max(0.0, hours) * 3600.0
        rows = svc.reminders(window)
        if not rows:
            return render_frame(
                "Reminders",
                ["nothing due — no reminders to send.",
                 "the hourly nudge producer reminds the owner when "
                 "something comes due."],
                commands=["/commitments list"])
        cap = _env_cap("NM_COMMITMENTS_MAX_LIST")
        shown, truncated = _capped(rows, cap)
        lines = [f"{r['nudge']} [{r['id']}]" for r in shown]
        if truncated:
            lines.append(f"… {len(rows) - len(shown)} more — "
                         "NM_COMMITMENTS_MAX_LIST is set; unset it (0) "
                         "for the full list.")
        lines.append("the hourly nudge producer sends these to the "
                     "owner; the brain tool can also arm one-shot "
                     "reminders (commitments remind arm=true).")
        return render_frame(
            "Reminders", lines,
            commands=["/commitments list", "/commitments overdue"])
    if verb == "reliability":
        rel = ledger.reliability(rest.strip() or None)
        rate = rel.get("rate")
        rate_txt = f"{rate:.0%}" if rate is not None \
            else "no resolved promises yet"
        sentence = ledger.reliability_sentence(rest.strip() or None)
        lines = [f"{rel.get('kept', 0)} kept / {rel.get('broken', 0)} "
                 f"broken / {rel.get('open', 0)} open "
                 f"(kept rate {rate_txt})"]
        if sentence:
            lines.append(f"📊 {sentence}")
        by_person = ledger.reliability_by_person()
        if by_person:
            lines.append("by person:")
            for person, r in sorted(by_person.items()):
                r_rate = r.get("rate")
                lines.append(f"  {person}: {r.get('kept', 0)} kept / "
                             f"{r.get('broken', 0)} broken"
                             + (f" ({r_rate:.0%})"
                                if r_rate is not None else ""))
        return render_frame("Reliability", lines,
                            commands=["/commitments list"])
    if verb == "verify":
        v = ledger.verify()
        ok = bool(v.get("seq_contiguous")) and \
            bool(v.get("snapshot_matches_replay"))
        return render_frame(
            "Ledger verified" if ok else "Ledger mismatch",
            [f"{v.get('entries')} entries, {v.get('commitments')} "
             "commitments",
             f"sequence contiguous: {v.get('seq_contiguous')}",
             f"snapshot matches replay: "
             f"{v.get('snapshot_matches_replay')}"],
            commands=["/commitments list", "/commitments audit"])
    if verb == "household":
        try:
            rows = svc.household_commitments()
        except LookupError as exc:
            return render_frame("Household", [str(exc)],
                                commands=["/commitments list"])
        if not rows:
            return render_frame(
                "Household", ["no shared household commitments yet."],
                commands=["/household add commitment <what>",
                          "/commitments list"])
        return render_frame(
            "Household shared", _list_lines(svc, rows, "Shared"),
            commands=["/household commitments", "/commitments list"])
    if verb == "extract":
        if not rest.strip():
            return render_frame(
                "Usage",
                ["extract explicit promises from text and record them. "
                 "Hedges and questions record nothing."],
                commands=["/commitments extract I will send the deck by Tuesday"])
        added = svc.extract(rest.strip())
        if not added:
            return render_frame(
                "Nothing extracted",
                ["no explicit promise found in that text — hedges "
                 "(\"I'll try\"), questions and past tense record nothing."],
                commands=["/commitments list"])
        lines = [f"recorded {len(added)} promise(s):"]
        lines.extend(_fmt_row(c) for c in added)
        return render_frame("Extracted", lines,
                            commands=["/commitments list"])
    if verb == "audit":
        try:
            n = int((rest.strip().split() or ["20"])[0])
        except ValueError:
            n = 20
        entries = ledger.audit_log()
        cap = _env_cap("NM_COMMITMENTS_MAX_LIST")
        shown, truncated = _capped(entries[::-1][:max(0, n)], cap)
        if not shown:
            return render_frame("Audit", ["no ledger entries yet."],
                                commands=["/commitments list"])
        lines = [f"audit (latest {len(shown)} of {len(entries)}):"]
        for e in shown:
            lines.append(f"  #{e.seq} {e.kind} {e.commitment_id}"
                         + (f" — {e.detail}" if e.detail else ""))
        if truncated:
            lines.append("… truncated by NM_COMMITMENTS_MAX_LIST (0 = all).")
        return render_frame("Audit", lines,
                            commands=["/commitments verify"])
    if verb == "help":
        return render_frame("Help", usage, commands=usage)
    return render_frame("Usage", usage, commands=usage)
