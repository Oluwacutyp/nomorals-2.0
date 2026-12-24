"""Decision-journal service + chat surface — calibrate the owner.

Census #20 (base 4f0beb8): ``nomorals/decisions`` had chat
(``/decisions``) and CLI (``nm decisions``) twins over the same
journal, but no brain tool — Devon could render the journal, never
log or resolve a decision from her own tool loop. This module is the
organ-side half of that wiring: a service delegating the existing
:class:`DecisionJournal` / :class:`RfcStore` (never duplicating
them), a designed ``/decisions`` chat handler, and button data. The
CLI twin and the brain tool (``decisions``) delegate here too, so
chat / CLI / brain run one implementation over one journal at
``<home>/data/decisions.json`` (RFCs at ``<home>/data/rfcs.json``).

The what-if comparison runs through
``planning.counterfactual`` against the live world graph — the same
rendering chat, CLI and the brain tool share, never a second copy.
The simulation never writes: the journal is untouched and no graph
node is marked disrupted.

Caps: none by default. ``NM_DECISIONS_MAX_LIST`` bounds list
rendering only when set to a positive integer; ``0``/unset =
unlimited. Truncation is always reported, never silent.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from .journal import DecisionJournal
from .rfc import RfcError, RfcStore, handle_rfc

__all__ = [
    "DecisionService",
    "handle_decisions_command",
    "buttons_for_decisions",
    "render_frame",
    "copyable",
    "DECISION_VERBS",
]

DECISION_VERBS = ("list", "add", "resolve", "show", "review",
                  "calibration", "whatif", "rfc", "help")


# Registration only (slice 33): _env_cap() already reads this knob
# at call time; 0 (the default) = list every decision.
register_cap("NM_DECISIONS_MAX_LIST", 0, area="decisions",
             what="most decisions shown by the decisions list action (0 = unlimited)")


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
    out = [f"🧭 𝗗𝗘𝗖𝗜𝗦𝗜𝗢𝗡𝗦 — {title}", "━" * 24]
    out.extend(lines)
    if commands:
        out.append("─" * 24)
        out.extend(copyable(c) for c in commands)
    return "\n".join(out)


def buttons_for_decisions(view: str = "list",
                          rows: list[dict] | None = None,
                          ) -> list[list[tuple[str, str]]]:
    """Inline-button data: (label, callback) rows.

    Callback data is the command without the slash (tgbot_buttons
    convention, ≤47 bytes). Every button lands on the thing shown or
    its family — open rows get their own What-if button.
    """
    rows_out: list[list[tuple[str, str]]] = []
    if view in ("list", "show") and rows:
        for r in rows:
            if r.get("status") == "open" and r.get("options"):
                rows_out.append([
                    (f"🔮 What-if: {str(r.get('decision', ''))[:24]}",
                     f"decisions whatif {r['id']}"),
                ])
    rows_out.append([("📋 Open", "decisions list"),
                     ("🧭 Calibration", "decisions calibration"),
                     ("📝 Review", "decisions review")])
    return rows_out


def _fmt_row(d: Any) -> str:
    if isinstance(d, dict):
        conf = d.get("confidence")
        chosen = d.get("chosen") or ""
        did = str(d.get("id", ""))
        text = str(d.get("decision", ""))
        status = str(d.get("status", "open"))
    else:
        conf = d.confidence
        chosen = d.chosen or ""
        did = d.id
        text = d.decision
        status = d.status
    conf_txt = f" · {conf:.0%} sure" if conf is not None else ""
    chosen_txt = f" → {chosen}" if chosen else ""
    return f"  {did}: {text}{chosen_txt}{conf_txt} [{status}]"


class DecisionService:
    """The decision journal over one store (+ its RFC store).

    ``home`` is the owner's home dir; ``path`` / ``rfc_path`` override
    the files outright (tests); ``journal`` / ``rfc_store`` inject
    ready stores.
    """

    def __init__(self, home: Any = None, path: str | None = None,
                 rfc_path: str | None = None,
                 journal: DecisionJournal | None = None,
                 rfc_store: RfcStore | None = None) -> None:
        self.home = Path(home) if home is not None else None
        if journal is not None:
            self._journal = journal
        elif path is not None:
            self._journal = DecisionJournal(str(path))
        elif self.home is not None:
            self._journal = DecisionJournal(
                str(self.home / "data" / "decisions.json"))
        else:
            self._journal = DecisionJournal()
        if rfc_store is not None:
            self._rfc = rfc_store
        elif rfc_path is not None:
            self._rfc = RfcStore(str(rfc_path), journal=self._journal)
        elif self.home is not None:
            self._rfc = RfcStore(
                str(self.home / "data" / "rfcs.json"),
                journal=self._journal)
        else:
            self._rfc = RfcStore(journal=self._journal)

    def _graph(self) -> Any:
        """The world graph for THIS home — never the process-global
        NM_HOME graph when the service knows its home (tenant/test
        isolation; duplicate labels leaked across homes)."""
        from ..planning.graph import WorldGraph

        home = self.home
        if home is None and getattr(self._journal, "path", None):
            # <home>/data/decisions.json -> <home>
            home = Path(self._journal.path).resolve().parents[1]
        if home is not None:
            return WorldGraph(
                str(Path(home) / "planning" / "world_graph.db"))
        return WorldGraph()

    @property
    def journal(self) -> DecisionJournal:
        return self._journal

    @property
    def rfc_store(self) -> RfcStore:
        return self._rfc

    # ── journal operations ───────────────────────────────────────
    def resolve_ref(self, ref: str) -> Any | None:
        """Exact id, else unique id-prefix, else None."""
        ref = (ref or "").strip()
        if ref in self._journal.decisions:
            return self._journal.decisions[ref]
        matches = [d for did, d in self._journal.decisions.items()
                   if did.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def record(self, decision: str, *, chosen: str = "",
               prediction: str = "", confidence: float | None = None,
               options: list[str] | None = None,
               context: str = "", stakes: str = "",
               tags: list[str] | None = None) -> Any:
        return self._journal.record(
            decision=decision, chosen=chosen, prediction=prediction,
            confidence=confidence, options=options or [], context=context,
            stakes=stakes, tags=tags or [])

    def resolve(self, ref: str, *, outcome: str,
                success: bool | None = None, note: str = "") -> Any:
        d = self.resolve_ref(ref)
        if d is None:
            raise LookupError(
                f"no decision matching {ref!r} — "
                "/decisions list shows ids.")
        return self._journal.resolve(d.id, outcome=outcome,
                                     success=success, note=note)

    def show(self, ref: str) -> dict[str, Any]:
        """One decision, full detail — prediction, options, history."""
        d = self.resolve_ref(ref)
        if d is None:
            raise LookupError(
                f"no decision matching {ref!r} — "
                "/decisions list shows ids.")
        return d.to_dict()

    def whatif_block(self, decision: str,
                     options: list[str]) -> str:
        """What-if comparison for free-text options (read-only).

        Matches each option to a world-graph node, simulates the
        change against the live graph, and names the least-disruptive
        option. The simulation never writes. A failure to simulate is
        reported, never raised into the command.
        """
        from ..planning.counterfactual import (
            render_whatif_block,
            whatif_for_options,
        )
        try:
            graph = self._graph()
            result = whatif_for_options(graph, options)
        except Exception as exc:  # noqa: BLE001 — simulation never fails a command
            return f"what-if unavailable: {exc}"
        return render_whatif_block(decision, graph, result)

    def whatif(self, decision: str, options: list[str]) -> dict[str, Any]:
        """Structured what-if: per-option blast radius + recommendation."""
        from ..planning.counterfactual import (
            render_whatif_block,
            whatif_for_options,
        )
        graph = self._graph()
        result = whatif_for_options(graph, options)
        return {
            "decision": decision,
            "options": result.get("options", []),
            "unmatched": result.get("unmatched", []),
            "recommendation": result.get("recommendation"),
            "recommendation_blast": result.get("recommendation_blast"),
            "text": render_whatif_block(decision, graph, result),
        }

    def calibration(self) -> dict[str, Any]:
        """Predicted-vs-actual, honestly (None, never 0%, when empty)."""
        data = self._journal.calibration()
        data["sentence"] = self._journal.calibration_sentence()
        return data

    def status(self) -> dict[str, Any]:
        """Counts + calibration sentence, one dict."""
        return {
            "open": len(self._journal.open_decisions()),
            "resolved": len(self._journal.resolved()),
            "calibration": self._journal.calibration_sentence(),
        }


def _parse_confidence(raw: str) -> float | None:
    raw = (raw or "").strip().rstrip("%").strip()
    if not raw:
        return None
    value = float(raw)
    if value > 1.0:
        value = value / 100.0
    return value


def handle_decisions_command(tail: str, svc: DecisionService) -> str:
    """Designed ``/decisions`` handler. Never raises (usage on error).

    Same verbs chat always had — list/add/resolve/review/calibration/
    whatif/rfc — plus ``status`` (counts + calibration, the brain
    tool's default action) and ``show <id>`` (one decision, full
    detail). The what-if comparison runs at record time too, before
    the decision is settled: the owner sees what each option would
    disturb while their pick is still just a pick.
    """
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""
    journal = svc.journal
    usage = [
        "/decisions status · list · add <decision> [| chosen | prediction | conf% | opt1; opt2; ...]",
        "resolve <id> [good|bad] <outcome> · show <id>",
        "review [weekly|monthly] · calibration · whatif <id>",
        "rfc list · show <n> · open <title> | <kind> | <mod1; mod2> · period <n> · approve <n> · object <n> | <reason> | <resolves> · accept <n> · close <n> | <reason> · supersede <n> <title> | <kind> | <modules>",
    ]
    if verb == "status":
        st = svc.status()
        lines = [f"open: {st['open']} · resolved: {st['resolved']}"]
        if st.get("calibration"):
            lines.append(f"🧭 {st['calibration']}")
        return render_frame(
            "Status", lines,
            commands=["/decisions list", "/decisions calibration",
                      "/decisions review"])
    if verb == "rfc":
        try:
            return handle_rfc(svc.rfc_store,
                              rest.split() if rest else [],
                              actor="owner")
        except RfcError as exc:
            return str(exc)
    if verb in ("list", "open", ""):
        tag = rest.strip() or None
        rows = journal.open_decisions(tag=tag)
        cap = _env_cap("NM_DECISIONS_MAX_LIST")
        shown, truncated = _capped(rows, cap)
        lines: list[str] = []
        sentence = journal.calibration_sentence()
        if sentence:
            lines.append(f"🧭 {sentence}")
        if not rows:
            lines.append(
                "no open decisions — record one with its prediction, "
                "before the outcome.")
            return render_frame(
                "Open decisions", lines,
                commands=["/decisions add Ship the trading bot | Paper-trade a month | Paper trading will reveal one real bug | 70%"])
        lines.append(f"open decisions ({len(rows)}):")
        lines.extend(_fmt_row(d) for d in shown)
        if truncated:
            lines.append(f"… {len(rows) - len(shown)} more — "
                         "NM_DECISIONS_MAX_LIST is set; unset it (0) "
                         "for the full list.")
        return render_frame("Open decisions", lines,
                            commands=["/decisions calibration",
                                      "/decisions review"])
    if verb == "add":
        fields = [f.strip() for f in rest.split("|")]
        decision = fields[0] if fields else ""
        if not decision:
            return render_frame(
                "Usage",
                ["record a decision with its prediction, before the outcome."],
                commands=["/decisions add <decision> | chosen | prediction | conf% | opt1; opt2"])
        chosen = fields[1] if len(fields) > 1 else ""
        prediction = fields[2] if len(fields) > 2 else ""
        options = ([o.strip() for o in fields[4].split(";") if o.strip()]
                   if len(fields) > 4 and fields[4] else [])
        try:
            confidence = _parse_confidence(fields[3]) \
                if len(fields) > 3 else None
        except ValueError:
            return (f"confidence {fields[3]!r} is not a number — "
                    "use a percent like 70 or a fraction like 0.7")
        try:
            d = svc.record(decision=decision, chosen=chosen,
                           prediction=prediction, confidence=confidence,
                           options=options)
        except ValueError as exc:
            return str(exc)
        lines = [f"recorded: {d.id}: {d.decision}"
                 + (f" → {d.chosen}" if d.chosen else "")
                 + " — resolve it when the outcome lands."]
        if options:
            lines.append(svc.whatif_block(d.decision, options))
        return render_frame(
            "Recorded", lines,
            commands=[f"/decisions resolve {d.id} [good|bad] <outcome>",
                      f"/decisions whatif {d.id}",
                      "/decisions list"])
    if verb == "resolve":
        bits = rest.strip().split(None, 1)
        if not bits:
            return render_frame(
                "Usage", ["resolve a decision with what actually happened."],
                commands=["/decisions resolve <id> [good|bad] <outcome>",
                          "/decisions list"])
        tail_text = bits[1].strip() if len(bits) > 1 else ""
        success: bool | None = None
        outcome = tail_text
        lowered = tail_text.lower()
        for word, verdict in (("good", True), ("bad", False)):
            if lowered == word or lowered.startswith(word + " "):
                success = verdict
                outcome = tail_text[len(word):].strip()
                break
        try:
            d = svc.resolve(bits[0], outcome=outcome, success=success)
        except (LookupError, KeyError) as exc:
            return str(exc)
        lines = [f"resolved: {d.decision} → {d.outcome or 'no outcome noted'}"]
        sentence = journal.calibration_sentence()
        if sentence:
            lines.append(f"🧭 {sentence}")
        return render_frame("Resolved", lines,
                            commands=["/decisions calibration",
                                      "/decisions list"])
    if verb == "show":
        if not rest.strip():
            return render_frame(
                "Usage", ["show one decision, full detail."],
                commands=["/decisions show <id>", "/decisions list"])
        try:
            row = svc.show(rest.strip().split(None, 1)[0])
        except LookupError as exc:
            return str(exc)
        lines = [f"{row['decision']} [{row['status']}]"]
        if row.get("chosen"):
            lines.append(f"chosen: {row['chosen']}")
        if row.get("prediction"):
            lines.append(f"predicted: {row['prediction']}")
        if row.get("confidence") is not None:
            lines.append(f"confidence: {row['confidence']:.0%}")
        if row.get("options"):
            lines.append("options: " + "; ".join(row["options"]))
        if row.get("outcome"):
            lines.append(f"outcome: {row['outcome']}")
        for h in row.get("history", []):
            lines.append(f"  · {h.get('outcome', '')}"
                         + (f" ({'good' if h.get('success') else 'bad'})"
                            if h.get("success") is not None else ""))
        return render_frame("Decision", lines,
                            commands=[f"/decisions whatif {row['id']}",
                                      "/decisions list"])
    if verb == "whatif":
        if not rest.strip():
            return render_frame(
                "Usage", ["compare a decision's options against the world graph."],
                commands=["/decisions whatif <id>", "/decisions list"])
        d = svc.resolve_ref(rest.strip().split(None, 1)[0])
        if d is None:
            return (f"no decision matching {rest.strip()!r} — "
                    "/decisions list shows ids.")
        if not d.options:
            return (f"no options recorded for {d.id} — record them with "
                    "/decisions add <decision> | chosen | prediction "
                    "| conf% | opt1; opt2")
        return svc.whatif_block(d.decision, list(d.options))
    if verb == "review":
        period = rest.strip().lower() or "weekly"
        if period not in ("weekly", "monthly"):
            return "usage: /decisions review [weekly|monthly]"
        return journal.render_review(period)
    if verb == "calibration":
        sentence = journal.calibration_sentence()
        if sentence is None:
            return render_frame(
                "Calibration",
                ["no resolved decisions yet — nothing to calibrate. "
                 "Record one, then resolve it when the outcome lands."],
                commands=["/decisions add <decision> | chosen | prediction | conf%"])
        data = journal.calibration()
        lines = [f"🧭 {sentence}"]
        for b in (data.get("buckets") or []):
            if b.get("n"):
                hit = b.get("hit_rate")
                lines.append(f"  {b['bucket']}: {b['n']} call(s)"
                             + (f", {hit:.0%} hit" if hit is not None else ""))
        return render_frame("Calibration", lines,
                            commands=["/decisions review",
                                      "/decisions list"])
    if verb == "help":
        return render_frame("Help", usage, commands=usage)
    return render_frame("Usage", usage, commands=usage)
