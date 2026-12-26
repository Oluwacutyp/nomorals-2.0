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

COMMITMENT_VERBS = ("status", "home", "actions", "list", "search",
                    "show", "add", "kept", "broken", "cancel",
                    "overdue", "due", "reliability", "verify",
                    "household", "extract", "audit", "remind",
                    "supersede", "correct", "note", "help")


# Registration only (slice 33): _env_cap() already reads this knob
# at call time; 0 (the default) = list every commitment.
register_cap("NM_COMMITMENTS_MAX_LIST", 0, area="commitments",
             what="most commitments shown by the commitments list action (0 = unlimited)")


def _env_cap(name: str) -> int:
    """Positive env cap, else 0 = unlimited (the default).

    Garbage/negative raises by name — ``"false"`` never launders
    into unlimited (wave 225, decisions pattern)."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return 0
    if not raw.lstrip("+").isdigit():
        raise ValueError(f"{name} must be a whole number >= 0")
    return int(raw)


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
        if home is None:
            # No home anchor: never instantiate the default-root
            # household on a read (it would create state).
            return None
        root = Path(home) / "family"
        if not root.is_dir():
            # Reads create nothing: no household yet reads as
            # absent instead of materialising family/ (wave 225).
            return None
        return HouseholdService.at_root(root)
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
        if home is not None and (not isinstance(
                home, (str, os.PathLike)) or not str(home).strip()):
            # Blank home is no home — never the cwd (Path("") == ".").
            raise ValueError("home must be a non-blank path")
        if path is not None and (not isinstance(
                path, (str, os.PathLike)) or not str(path).strip()):
            raise ValueError("path must be a non-blank path")
        self.home = (Path(os.path.expanduser(str(home).strip()))
                     if home is not None else None)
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
        """True when a household service resolves for this home."""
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
                "no household yet — shared commitments live on "
                "/household once a household exists; personal "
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
        if not isinstance(ref, str) or not ref.strip():
            return None
        ref = ref.strip()
        if ref in self._ledger.commitments:
            return self._ledger.commitments[ref]
        matches = [c for cid, c in self._ledger.commitments.items()
                   if cid.startswith(ref)]
        return matches[0] if len(matches) == 1 else None

    def resolve_strict(self, ref: str) -> Any:
        """Exact/unique-prefix, else LookupError; an ambiguous
        prefix is refused by name, never guessed (no ref echo)."""
        if not isinstance(ref, str) or not ref.strip():
            raise LookupError(
                "no commitment matching that id — "
                "/commitments list shows ids.")
        ref = ref.strip()
        if ref in self._ledger.commitments:
            return self._ledger.commitments[ref]
        matches = [c for cid, c in self._ledger.commitments.items()
                   if cid.startswith(ref)]
        if len(matches) > 1:
            raise ValueError(
                "ambiguous commitment id prefix — "
                "/commitments list shows full ids.")
        if not matches:
            raise LookupError(
                "no commitment matching that id — "
                "/commitments list shows ids.")
        return matches[0]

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
        if verb not in ("kept", "broken", "cancel"):
            raise ValueError("mark verb must be kept, broken or cancel")
        if not isinstance(evidence, str):
            raise ValueError("evidence must be a string")
        c = self.resolve_strict(ref)
        if verb == "kept":
            self._ledger.mark_kept(c.id, evidence)
        elif verb == "broken":
            self._ledger.mark_broken(c.id, evidence)
        elif verb == "cancel":
            self._ledger.cancel(c.id, evidence)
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
        import math

        if not isinstance(text, str) or not text.strip():
            raise ValueError("extract needs text")
        if not isinstance(sender, str) or not sender.strip():
            raise ValueError("sender must be a non-blank string")
        if promisee is not None and not isinstance(promisee, str):
            raise ValueError("promisee must be a string")
        if ts is not None and (isinstance(ts, bool)
                               or not isinstance(ts, (int, float))
                               or not math.isfinite(float(ts))):
            raise ValueError("ts must be a finite number")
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
        import math
        import time as _time

        if isinstance(within_seconds, bool) or not isinstance(
                within_seconds, (int, float)) or not math.isfinite(
                float(within_seconds)) or within_seconds < 0:
            raise ValueError("within_seconds must be a number >= 0")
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
        """Counts + reliability + household availability, one dict.

        A damaged store reports counts as None (unknown), never a
        fabricated zero; the damage is named (wave 225)."""
        corrupt = self._ledger.store_corrupt
        rel = self._ledger.reliability()
        _rows, household_ok = self.unified_open()
        return {
            "open": None if corrupt else len(
                self._ledger.open_commitments()),
            "kept": None if corrupt else rel.get("kept", 0),
            "broken": None if corrupt else rel.get("broken", 0),
            "total": None if corrupt else len(
                self._ledger.commitments),
            "reliability_rate": None if corrupt else rel.get("rate"),
            "reliability": None if corrupt else
            self._ledger.reliability_sentence(),
            "overdue": None if corrupt else len(
                self._ledger.overdue()),
            "due_24h": None if corrupt else len(
                self._ledger.due_soon()),
            "household_available": household_ok,
            "household_open": sum(
                1 for r in _rows if r.get("source") == "household"),
            "store_corrupt": corrupt,
            "store_symlink": self._ledger.store_symlink,
            "dropped_rows": self._ledger.dropped_rows,
            "quarantined": self._ledger.quarantined_name,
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

    Wave 225: parses the legacy plain-words tail and delegates to
    the one composed ``commitments_query`` over the same service,
    so chat / CLI / brain / endpoint compose one organ.  Same
    verbs chat always had — list/add/kept/broken/cancel/overdue/
    due/reliability/verify/household/extract/audit/remind/status
    — plus search/show/home/actions/supersede/note.  Garbage
    remind hours / audit counts refuse by name instead of
    silently widening; caller text is never echoed in an error.
    """
    from .query import commitments_query

    if tail is not None and not isinstance(tail, str):
        return "usage: /commitments list · add <what> · kept <id>"
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else "list"
    rest = parts[1] if len(parts) > 1 else ""
    usage = render_frame("Usage", [
        "/commitments status · list · search <text> · add <what> "
        "[by <deadline>]",
        "kept|broken|cancel <id> [evidence] · show <id> · "
        "overdue · due",
        "remind [hours] · reliability [promisee] · verify · "
        "household",
        "extract <text> · audit [n] · supersede <id> <what> · "
        "note <id> <text>",
    ], commands=["/commitments list"])

    def run(action: str, **kwargs: Any) -> str:
        out = commitments_query(action, service=svc, **kwargs)
        return str(out.get("reply") or "commitments failed")

    def cap_limit() -> int | None:
        try:
            cap = _env_cap("NM_COMMITMENTS_MAX_LIST")
        except ValueError:
            return None
        return cap if cap > 0 else 1_000_000

    if verb in ("status", "home", "verify", "household",
                "overdue", "due"):
        if rest.strip():
            return usage
        return run(verb, limit=cap_limit() or 20) \
            if verb in ("household", "overdue", "due") else run(verb)
    if verb in ("actions", "help", "catalogue", "catalog"):
        return run("actions", query=rest.strip(), limit=100)
    if verb in ("list", "open", ""):
        if rest.strip():
            return usage
        limit = cap_limit()
        if limit is None:
            return ("NM_COMMITMENTS_MAX_LIST must be a whole "
                    "number >= 0 (0 = unlimited)")
        return run("list", limit=limit)
    if verb == "search":
        if not rest.strip():
            return usage
        return run("search", query=rest.strip(), limit=1_000_000)
    if verb == "show":
        bits = rest.strip().split()
        if len(bits) != 1:
            return usage
        return run("show", commitment_id=bits[0])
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
                deadline_note = (" (deadline not understood — "
                                 "recorded without one)")
        if not what:
            return "usage: /commitments add <what> [by <deadline>]"
        text = run("add", what=what, deadline=deadline)
        return text + deadline_note if deadline_note else text
    if verb in ("kept", "broken", "cancel"):
        bits = rest.strip().split(None, 1)
        if not bits:
            return render_frame(
                "Usage",
                [f"mark a promise {verb}: give its id."],
                commands=[f"/commitments {verb} <id> [evidence]",
                          "/commitments list"])
        return run(verb, commitment_id=bits[0],
                   evidence=bits[1] if len(bits) > 1 else "")
    if verb == "remind":
        hours = 24.0
        if rest.strip():
            try:
                hours = float(rest.strip().split()[0])
            except ValueError:
                return ("remind hours must be a number >= 0 "
                        "(0 = every open item)")
            if len(rest.strip().split()) > 1:
                return usage
        limit = cap_limit()
        if limit is None:
            return ("NM_COMMITMENTS_MAX_LIST must be a whole "
                    "number >= 0 (0 = unlimited)")
        return run("remind", hours=hours, limit=limit)
    if verb == "reliability":
        return run("reliability",
                   promisee=rest.strip() or None, limit=1_000_000)
    if verb == "extract":
        if not rest.strip():
            return render_frame(
                "Usage",
                ["extract explicit promises from text and record "
                 "them. Hedges and questions record nothing."],
                commands=["/commitments extract I will send the "
                          "deck by Tuesday"])
        return run("extract", text=rest.strip())
    if verb == "audit":
        n = 20
        if rest.strip():
            bits = rest.strip().split()
            if len(bits) != 1 or not bits[0].lstrip("+").isdigit():
                return "audit count must be a whole number >= 1"
            n = int(bits[0])
            if n < 1:
                return "audit count must be a whole number >= 1"
        limit = cap_limit()
        if limit is None:
            return ("NM_COMMITMENTS_MAX_LIST must be a whole "
                    "number >= 0 (0 = unlimited)")
        return run("audit", limit=min(n, limit))
    if verb == "supersede":
        bits = rest.strip().split(None, 1)
        if len(bits) != 2 or not bits[1].strip():
            return usage
        return run("supersede", commitment_id=bits[0],
                   what=bits[1].strip())
    if verb == "note":
        bits = rest.strip().split(None, 1)
        if len(bits) != 2 or not bits[1].strip():
            return usage
        return run("note", commitment_id=bits[0],
                   text=bits[1].strip())
    return usage
