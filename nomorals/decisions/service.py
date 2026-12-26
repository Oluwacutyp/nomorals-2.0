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
from .rfc import RfcStore

__all__ = [
    "DecisionService",
    "handle_decisions_command",
    "buttons_for_decisions",
    "render_frame",
    "copyable",
    "DECISION_VERBS",
]

DECISION_VERBS = ("status", "home", "actions", "list", "search",
                  "add", "resolve", "show", "tags", "review",
                  "calibration", "whatif", "rfc", "help")


# Registration only (slice 33): _env_cap() already reads this knob
# at call time; 0 (the default) = list every decision.
register_cap("NM_DECISIONS_MAX_LIST", 0, area="decisions",
             what="most decisions shown by the decisions list action (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default).

    A garbage/negative value raises by name — ``"false"`` never
    launders into unlimited."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return 0
    if not raw.lstrip("+").isdigit():
        raise ValueError(f"{name} must be a whole number >= 0")
    return int(raw)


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
            if isinstance(r, dict) and r.get("status") == "open" \
                    and r.get("options") and r.get("id"):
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
    conf_txt = (f" · {conf:.0%} sure"
                if isinstance(conf, (int, float))
                and not isinstance(conf, bool) else "")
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
        if home is not None and (not isinstance(
                home, (str, os.PathLike)) or not str(home).strip()):
            raise ValueError("home must be a non-blank path")
        for name, value in (("path", path), ("rfc_path", rfc_path)):
            if value is not None and (not isinstance(
                    value, (str, os.PathLike))
                    or not str(value).strip()):
                raise ValueError(f"{name} must be a non-blank path")
        self.home = Path(os.path.expanduser(
            os.fspath(home).strip())) if home is not None else None
        if journal is not None:
            self._journal = journal
        elif path is not None:
            self._journal = DecisionJournal(os.fspath(path))
        elif self.home is not None:
            self._journal = DecisionJournal(
                str(self.home / "data" / "decisions.json"))
        else:
            self._journal = DecisionJournal()
        if rfc_store is not None:
            self._rfc = rfc_store
        elif rfc_path is not None:
            self._rfc = RfcStore(os.fspath(rfc_path),
                                 journal=self._journal)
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
            db = Path(home) / "planning" / "world_graph.db"
            # A what-if read creates nothing: no graph file yet
            # means an empty in-memory graph, honestly unmatched.
            return WorldGraph(str(db)) if db.is_file() \
                else WorldGraph(":memory:")
        return WorldGraph()

    @property
    def journal(self) -> DecisionJournal:
        return self._journal

    @property
    def rfc_store(self) -> RfcStore:
        return self._rfc

    # ── journal operations ───────────────────────────────────────
    def resolve_ref(self, ref: str) -> Any | None:
        """Exact id, else unique id-prefix, else None.

        A blank/garbage ref matches nothing (never every decision
        by empty prefix); an ambiguous prefix is None here and a
        named refusal in :meth:`resolve_ref_strict`."""
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        if ref in self._journal.decisions:
            return self._journal.decisions[ref]
        matches = [d for did, d in self._journal.decisions.items()
                   if did.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def resolve_ref_strict(self, ref: str) -> Any:
        """Exact/unique-prefix decision, else LookupError (none)
        or ValueError (ambiguous — refused, never guessed)."""
        if not isinstance(ref, str) or not ref.strip():
            raise LookupError("no such decision")
        ref = ref.strip()
        if ref in self._journal.decisions:
            return self._journal.decisions[ref]
        matches = [d for did, d in self._journal.decisions.items()
                   if did.startswith(ref)]
        if not matches:
            raise LookupError("no such decision")
        if len(matches) > 1:
            raise ValueError(
                "ambiguous decision prefix — use the full id "
                "from /decisions list")
        return matches[0]

    def record(self, decision: str, *, chosen: str = "",
               prediction: str = "", confidence: float | None = None,
               options: list[str] | None = None,
               context: str = "", stakes: str = "",
               tags: list[str] | None = None,
               predicted_outcome: str = "") -> Any:
        return self._journal.record(
            decision=decision, chosen=chosen, prediction=prediction,
            confidence=confidence, options=options, context=context,
            stakes=stakes, tags=tags,
            predicted_outcome=predicted_outcome)

    def resolve(self, ref: str, *, outcome: str,
                success: bool | None = None, note: str = "") -> Any:
        d = self.resolve_ref_strict(ref)
        return self._journal.resolve(d.id, outcome=outcome,
                                     success=success, note=note)

    def show(self, ref: str) -> dict[str, Any]:
        """One decision, full detail — prediction, options, history."""
        return self.resolve_ref_strict(ref).to_dict()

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
        except Exception:  # noqa: BLE001 — simulation never fails a command
            return ("what-if unavailable — the world graph could "
                    "not simulate those options")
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
        """Counts + calibration sentence + named store state."""
        corrupt = self._journal.store_corrupt
        return {
            "open": None if corrupt else len(
                self._journal.open_decisions()),
            "resolved": None if corrupt else len(
                self._journal.resolved()),
            "total": None if corrupt else len(
                self._journal.decisions),
            "calibration": None if corrupt else
            self._journal.calibration_sentence(),
            "store_corrupt": corrupt,
            "store_symlink": self._journal.store_symlink,
            "dropped_rows": self._journal.dropped_rows,
            "quarantined": self._journal.quarantined_name,
            "rfc_store_corrupt": self._rfc.store_corrupt,
            "rfc_store_symlink": self._rfc.store_symlink,
            "rfc_dropped_rows": self._rfc.dropped_rows,
            "rfc_quarantined": self._rfc.quarantined_name,
        }


def _parse_confidence(raw: str) -> float | None:
    """``70``/``70%``/``0.7``/``0`` — 0 is real; garbage, NaN/inf
    and >100 refuse (ValueError, no echo of the raw text)."""
    if not isinstance(raw, str):
        raise ValueError("confidence is not a number")
    text = raw.strip().rstrip("%").strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        raise ValueError("confidence is not a number") from None
    if value != value or value in (float("inf"), float("-inf")) \
            or value < 0 or value > 100:
        raise ValueError(
            "confidence must be 0..1 or a percent up to 100")
    if value > 1.0:
        value = value / 100.0
    return value


def handle_decisions_command(tail: str, svc: DecisionService) -> str:
    """Designed ``/decisions`` handler. Never raises (usage on error).

    Wave 224: parses the legacy plain-words tail and delegates to
    the one composed ``decisions_query`` over the same service, so
    chat / CLI / brain / endpoint compose one organ.  Same verbs
    chat always had — list/add/resolve/review/calibration/whatif/
    rfc/status/show — plus search/tags/home/actions.  Extra words
    after a verb that takes none refuse instead of being silently
    ignored; caller text is never echoed in an error.
    """
    from .query import decisions_query

    if tail is not None and not isinstance(tail, str):
        return "usage: /decisions list · add <decision> · show <id>"
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""
    usage = render_frame("Usage", [
        "/decisions status · list · search <text> · tags · add "
        "<decision> [| chosen | prediction | conf% | opt1; opt2]",
        "resolve <id> [good|bad] <outcome> · show <id>",
        "review [weekly|monthly] · calibration · whatif <id>",
        "rfc list · show <n> · open <title> | <kind> | <modules>",
    ], commands=["/decisions list"])

    def run(action: str, **kwargs: Any) -> str:
        out = decisions_query(action, service=svc, **kwargs)
        return str(out.get("reply") or "decisions failed")

    if verb in ("status", "home", "calibration"):
        if rest.strip():
            return usage
        return run(verb)
    if verb in ("actions", "help", "catalogue", "catalog"):
        return run("actions", query=rest.strip(), limit=100)
    if verb in ("list", "open", ""):
        tag = rest.strip() or None
        try:
            cap = _env_cap("NM_DECISIONS_MAX_LIST")
        except ValueError:
            return ("NM_DECISIONS_MAX_LIST must be a whole number "
                    ">= 0 (0 = unlimited)")
        return run("list", tag=tag,
                   limit=cap if cap > 0 else 1_000_000)
    if verb == "search":
        if not rest.strip():
            return usage
        return run("search", query=rest.strip(), limit=1_000_000)
    if verb == "tags":
        return run("tags", query=rest.strip(), limit=1_000_000)
    if verb == "add":
        fields = [f.strip() for f in rest.split("|")]
        if len(fields) > 5 or not fields or not fields[0]:
            return render_frame(
                "Usage",
                ["record a decision with its prediction, before "
                 "the outcome."],
                commands=["/decisions add <decision> | chosen | "
                          "prediction | conf% | opt1; opt2"])
        options = ([o.strip() for o in fields[4].split(";")
                    if o.strip()]
                   if len(fields) > 4 and fields[4] else [])
        try:
            confidence = _parse_confidence(fields[3]) \
                if len(fields) > 3 else None
        except ValueError:
            return ("confidence is not a number — use a percent "
                    "like 70 or a fraction like 0.7")
        return run(
            "add", decision=fields[0],
            chosen=fields[1] if len(fields) > 1 else "",
            prediction=fields[2] if len(fields) > 2 else "",
            confidence=confidence, options=options)
    if verb == "resolve":
        bits = rest.strip().split(None, 1)
        if not bits:
            return render_frame(
                "Usage",
                ["resolve a decision with what actually "
                 "happened."],
                commands=["/decisions resolve <id> [good|bad] "
                          "<outcome>", "/decisions list"])
        tail_text = bits[1].strip() if len(bits) > 1 else ""
        success: bool | None = None
        outcome = tail_text
        lowered = tail_text.lower()
        for word, verdict in (("good", True), ("bad", False)):
            if lowered == word or lowered.startswith(word + " "):
                success = verdict
                outcome = tail_text[len(word):].strip()
                break
        return run("resolve", decision_id=bits[0],
                   outcome=outcome, success=success)
    if verb == "show":
        bits = rest.strip().split()
        if len(bits) != 1:
            return render_frame(
                "Usage", ["show one decision, full detail."],
                commands=["/decisions show <id>",
                          "/decisions list"])
        return run("show", decision_id=bits[0])
    if verb == "whatif":
        bits = rest.strip().split()
        if len(bits) != 1:
            return render_frame(
                "Usage",
                ["compare a decision's options against the "
                 "world graph."],
                commands=["/decisions whatif <id>",
                          "/decisions list"])
        return run("whatif", decision_id=bits[0], limit=1_000_000)
    if verb == "review":
        period = rest.strip().lower() or "weekly"
        if period not in ("weekly", "monthly"):
            return "usage: /decisions review [weekly|monthly]"
        return run("review", period=period, limit=1_000_000)
    if verb == "rfc":
        return run("rfc", text=rest.strip())
    return usage
