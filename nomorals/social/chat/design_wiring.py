"""Wave-33 Design/UX command/boot wiring.

Wave 32 built ``nomorals.designux`` as a standalone department and
declared five actions (``design.identity`` … ``design.preview``)
with a ``.design``/``/design`` parser, leaving registry / census /
command-surface wiring and routing ``compose()`` into senders to
the integrator.  This module is that wiring, chat-surface owned:

* :data:`DESIGN_INTENTS` — the declared actions as ONE catalog
  (primary ``design`` + ``design_identity`` / ``design_card`` /
  ``design_audit`` / ``design_benchmark`` / ``design_preview``),
  derived from ``designux.DECLARED_ACTIONS`` so the catalog cannot
  drift from the department.  Control/parity/WA/runtime pin
  against these kinds by test.
* :class:`DesignWiring` — dispatch with tenant/member/platform/
  message-id exactly-once, a tenant+member-bound expiring menu
  session (WA buttons/list + TG keyboard + numbered text from one
  model; a number/label/tap dispatches the same leaf), and
  ``compose()`` routed into a sender.
* :class:`FakeDesignSender` — the sender seam, fake by
  construction: it records the composed envelope (platform text,
  plain + accessible twins, buttons, alt text, media hooks) and
  dedupes on ``op_id``; it sends nothing, ever.  A real sender
  binds the same ``send(envelope, op_id=)`` shape at boot; until
  live proof with Stephanie, fake is the honest default and every
  reply says so.

Tenant sovereignty: identity is per tenant (the room), never the
system owner's; a stranger group gets its own identity/card.
No silent paths: unknown verbs/seasons/platforms answer usage.
"""
from __future__ import annotations

import threading
import time
from datetime import date, datetime, timezone
from typing import Any

from ...designux import DECLARED_ACTIONS, DesignUXDepartment, RichCard, card_kinds, parse_command
from ...designux.identity import SEASONS

__all__ = [
    "DESIGN_INTENTS", "DESIGN_KINDS", "DESIGN_MENU_KINDS",
    "DESIGN_ACTIONS", "design_catalog_entries",
    "resolve_design_command", "FakeDesignSender",
    "compose_into_sender", "DesignWiring", "resolve_design",
    "handle_design_command", "handle_design_menu_text",
    "design_menu_session",
]

_VERB_BLURBS = {
    "identity": ("[season]",
                 "This room's visual identity: palette, fonts, "
                 "motif, season"),
    "card": ("[kind|season] [title...]",
             "Compose a rich card for this room (fake sender)"),
    "audit": ("[text...]",
              "Accessibility audit of text (or a sample card)"),
    "benchmark": ("[season]",
                  "Design benchmark vs Empire/LifeSim/"
                  "RichCards archetypes"),
    "preview": ("[platform] [season]",
                "Preview the composed card on a platform "
                "(fake sender)"),
    "tokens": ("[neon|royal|lagos_pop] [season]",
               "House Marks: Devon's named design tokens for "
               "this room's theme, with audit"),
    "checklist": ("",
                  "Surface audit checklist: pigment/script/"
                  "measure/reach/states/parity, proven or unknown"),
}


def _build_intents() -> tuple[dict[str, Any], ...]:
    rows = [{
        "name": "design", "verb": "design", "action": "design",
        "aliases": [], "args": "[identity|card|audit|benchmark|"
                              "preview|tokens|checklist] [season]",
        "phase": "any", "menu": "design_menu",
        "blurb": "Design/UX home: identity, cards, audit, "
                 "benchmark, preview, tokens, checklist",
        "department": "designux", "admin_only": False,
        "mutating": False, "menu_opening": True,
    }]
    for action in DECLARED_ACTIONS:
        verb = action.split(".", 1)[1]
        args, blurb = _VERB_BLURBS[verb]
        rows.append({
            "name": f"design_{verb}", "verb": verb,
            "action": action, "aliases": [verb], "args": args,
            "phase": "any", "menu": "design_menu", "blurb": blurb,
            "department": "designux", "admin_only": False,
            "mutating": False, "menu_opening": True,
        })
    return tuple(rows)


DESIGN_INTENTS: tuple[dict[str, Any], ...] = _build_intents()
DESIGN_KINDS: tuple[str, ...] = tuple(
    e["name"] for e in DESIGN_INTENTS)
DESIGN_MENU_KINDS: frozenset[str] = frozenset(
    e["name"] for e in DESIGN_INTENTS if e["menu_opening"])
assert len(DESIGN_KINDS) == len(set(DESIGN_KINDS))

# (action_id, label, command, preset_args) — action ids are the
# design kinds themselves, so an arena:<id> bound tap and a
# design:<id> payload both name the leaf without guessing.
_MENU_ACTIONS = (
    ("design_identity", "🎨 Identity", "design_identity", ""),
    ("design_card", "🃏 Card", "design_card", ""),
    ("design_preview", "👀 Preview", "design_preview", ""),
    ("design_audit", "♿ Audit", "design_audit", ""),
    ("design_benchmark", "🏆 Benchmark", "design_benchmark", ""),
    ("design_tokens", "🎨 House Marks", "design_tokens", ""),
    ("design_checklist", "✅ Checklist", "design_checklist", ""),
    ("design", "⬅ Design home", "design", ""),
)
DESIGN_ACTIONS: dict[str, tuple[str, str]] = {
    aid: (cmd, preset) for aid, _label, cmd, preset in _MENU_ACTIONS}
_MENU_TTL_S = 1800.0
_PLATFORMS = ("telegram", "whatsapp", "discord", "web", "plain",
              "sms")


def design_catalog_entries() -> list[dict[str, Any]]:
    """Design intents as integrator catalog data, same shape as
    ``arena.departments.department_catalog_entries``."""
    entries = []
    for e in DESIGN_INTENTS:
        entries.append({
            **e, "aliases": list(e["aliases"]),
            "usage": f"/{e['name']} {e['args']}".strip(),
            "verb_usage": (f"/design {e['verb']} {e['args']}"
                           .strip() if e["name"] != "design"
                           else "/design [verb] [season]"),
            "example": f"/{e['name']}",
            "handler": "nomorals.social.chat.design_wiring."
                       "DesignWiring.dispatch",
            "scope": "group",
        })
    return entries


_BY_TOKEN: dict[str, str] = {}
for _e in DESIGN_INTENTS:
    _BY_TOKEN[_e["name"]] = _e["name"]
    _BY_TOKEN[_e["action"]] = _e["name"]
_BY_NAME = {e["name"]: e for e in DESIGN_INTENTS}


def resolve_design_command(token: Any) -> dict[str, Any] | None:
    raw = str(token or "").strip().lower().lstrip("/")
    raw = raw.split("@")[0]
    name = _BY_TOKEN.get(raw)
    return dict(_BY_NAME[name]) if name else None


def _platform_of(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    if text.startswith("telegram"):
        return "telegram"
    if text.startswith("whatsapp") or text in ("wa", "baileys",
                                               "whatsmeow"):
        return "whatsapp"
    return text if text in _PLATFORMS else "plain"


class FakeDesignSender:
    """The design sender seam, fake by construction.

    ``send(envelope, op_id=)`` records the composed envelope and
    dedupes on ``op_id`` (a redelivered command re-sends nothing);
    nothing leaves the process.  A live sender binds this shape
    only after live proof — replies name the fake honestly."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self._seen: dict[str, str] = {}
        self._lock = threading.Lock()

    def send(self, envelope: dict[str, Any], *,
             op_id: str = "") -> dict[str, Any]:
        with self._lock:
            if op_id and op_id in self._seen:
                return {"ok": True, "fake": True,
                        "duplicate": True,
                        "message_id": self._seen[op_id],
                        "status": "recorded-not-sent"}
            message_id = f"fake-design-{len(self.sent) + 1}"
            record = {**envelope, "message_id": message_id,
                      "fake": True,
                      "status": "recorded-not-sent"}
            self.sent.append(record)
            if op_id:
                self._seen[op_id] = message_id
            return {"ok": True, "fake": True, "duplicate": False,
                    "message_id": message_id,
                    "status": "recorded-not-sent"}


def compose_into_sender(department: DesignUXDepartment,
                        sender: Any, tenant: str, card: RichCard,
                        *, platform: str = "telegram",
                        season: str | None = None,
                        day: date | None = None, user: str = "",
                        op_id: str = "",
                        accessible: bool = False) -> dict[str, Any]:
    """``compose()`` -> sender envelope -> sender, one seam.

    The envelope carries every fidelity the compose produced
    (platform text + chunks, plain/accessible twins, buttons with
    tones, card text/HTML/SVG, alt text, fake media hooks, audit,
    gaps) so a real sender never has to re-derive meaning — and
    the fake sender proves the whole shape without sending."""
    composed = department.compose(
        tenant, card, platform=_platform_of(platform),
        season=season, day=day, user=user, accessible=accessible)
    message = composed["message"]
    envelope = {
        "tenant": tenant, "platform": composed["platform"],
        "text": message["text"], "chunks": message["chunks"],
        "plain": message["plain"],
        "accessible": composed["accessible"],
        "buttons": message["buttons"], "gaps": message["gaps"],
        "card_text": composed["card_text"],
        "card_html": composed["card_html"],
        "card_svg": composed["card_svg"],
        "alt_text": composed["alt_text"],
        "hooks": composed["hooks"],
        "audit": composed["audit"],
        "identity": composed["identity"],
        "benchmark": composed["benchmark"],
        "seasonal_event": composed["seasonal_event"],
        "daily_surprise": composed["daily_surprise"],
    }
    receipt = sender.send(envelope, op_id=op_id)
    return {"composed": composed, "envelope": envelope,
            "sender": receipt}


class DesignWiring:
    """Design dispatch + menu sessions over one department."""

    def __init__(self, department: DesignUXDepartment | None = None,
                 sender: Any = None) -> None:
        self.department = department or DesignUXDepartment()
        self.sender = sender or FakeDesignSender()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._receipts: dict[str, str] = {}
        self._lock = threading.RLock()

    # ── menu session ────────────────────────────────────────────
    def _open_menu(self, tenant, member, body, now):
        actions = [{"id": aid, "label": label, "command": cmd,
                    "args": preset, "handler": "command"}
                   for aid, label, cmd, preset in _MENU_ACTIONS]
        numbered = "\n".join(
            ["🎨 Design/UX", body]
            + [f"{i}. {a['label']}"
               for i, a in enumerate(actions, 1)]
            + ["Reply with a number, or tap a button."])
        whatsapp = {
            "kind": "list", "text": numbered,
            "button_text": "Open menu",
            "rows": [{"id": f"arena:{a['id']}",
                      "title": a["label"][:24]}
                     for a in actions],
            "buttons": [{"id": f"arena:{a['id']}",
                         "title": a["label"][:20]}
                        for a in actions[:3]],
        }
        telegram = {
            "kind": "keyboard", "text": numbered,
            "keyboard": [[{"text": a["label"],
                           "callback_data": f"arena:{a['id']}"}]
                         for a in actions],
        }
        self._sessions[f"{tenant}|{member}"] = {
            "menu_id": "design_menu", "title": "🎨 Design/UX",
            "actions": actions, "opened_at": float(now),
            "expires_at": float(now) + _MENU_TTL_S}
        return {"menu": "design_menu", "menu_actions": actions,
                "numbered": numbered, "whatsapp": whatsapp,
                "telegram": telegram}

    def menu_session(self, tenant, member, *, now=None):
        session = self._sessions.get(f"{tenant}|{member}")
        if not session:
            return None
        if float(session.get("expires_at") or 0) <= float(
                now if now is not None else time.time()):
            return None
        return session

    # ── dispatch ────────────────────────────────────────────────
    def dispatch(self, command, tenant, member, args=None, *,
                 platform="whatsapp", op_id="", now=None):
        entry = resolve_design_command(command)
        if entry is None:
            return {"ok": False, "command": None,
                    "result": {"ok": False,
                               "reason": "unknown_command"},
                    "reply": "Unknown design command. "
                             "Try /design.",
                    "notify": []}
        name = entry["name"]
        argv = args.split() if isinstance(args, str) else \
            [str(a) for a in (args or [])]
        moment = float(now if now is not None else time.time())
        with self._lock:
            receipt_key = f"cmd:{op_id}" if op_id else ""
            if receipt_key and receipt_key in self._receipts:
                return {"ok": True, "command": name,
                        "duplicate": True,
                        "result": {"ok": True, "duplicate": True},
                        "reply": "", "notify": []}
            try:
                out = self._dispatch_inner(
                    name, tenant, member, argv,
                    platform=_platform_of(platform),
                    op_id=op_id, now=moment)
            except Exception as exc:  # noqa: BLE001 - named
                out = {"ok": False,
                       "result": {"ok": False,
                                  "reason": "design_error",
                                  "detail": f"{type(exc).__name__}:"
                                            f" {exc}"[:300]},
                       "reply": f"⚠️ {name} hit a design error "
                                f"({type(exc).__name__}: {exc}). "
                                "Nothing was silently dropped — "
                                "try /design.",
                       "notify": []}
            if receipt_key:
                self._receipts[receipt_key] = name
                if len(self._receipts) > 4000:
                    self._receipts.pop(next(iter(self._receipts)))
            return out

    def _usage(self, name, detail=""):
        entry = _BY_NAME[name]
        usage = f"/{name} {entry['args']}".strip()
        return {"ok": False, "command": name,
                "result": {"ok": False, "reason": "usage",
                           "usage": usage},
                "reply": (f"Usage: {usage}\n{entry['blurb']}"
                          + (f"\n{detail}" if detail else "")),
                "notify": []}

    def _wrap(self, name, tenant, member, body, result, now):
        menu = self._open_menu(tenant, member, body, now)
        result = {**result, **menu}
        return {"ok": bool(result.get("ok", True)),
                "command": name, "result": result,
                "reply": menu["numbered"], "notify": []}

    def _season_arg(self, argv):
        """(season|None, rest, error|None): a leading season word
        is consumed; anything else stays as content."""
        if argv and argv[0].lower() in SEASONS:
            return argv[0].lower(), argv[1:], None
        return None, argv, None

    def _sample_card(self, tenant, title="Devon", kind="welcome"):
        return RichCard(
            kind=kind, title=title[:60] or "Devon",
            subtitle="Design/UX department",
            rows=(("room", str(tenant)[:40]),
                  ("sender", "fake (recorded, not sent)")),
            body="One identity, every surface, plain twin always.",
            badge="sparkle")

    def _dispatch_inner(self, name, tenant, member, argv, *,
                        platform, op_id, now):
        day = datetime.fromtimestamp(now, tz=timezone.utc).date()
        if name == "design":
            # /design [verb] … routes through the department's
            # own parser, so .design and /design never drift.
            parsed = parse_command(
                "/design " + " ".join(argv)) if argv else None
            if parsed is None:
                season, _rest, _err = self._season_arg(argv)
                return self._identity(
                    tenant, member, season, day, now,
                    home=True)
            if parsed.get("action") == "design.help":
                return self._usage("design", parsed.get("reply", ""))
            verb = parsed["action"].split(".", 1)[1]
            return self._dispatch_inner(
                f"design_{verb}", tenant, member,
                list(parsed.get("args") or []),
                platform=platform, op_id=op_id, now=now)
        if name == "design_identity":
            season, rest, _err = self._season_arg(argv)
            if rest:
                return self._usage(
                    name, f"unknown season {rest[0]!r}; have "
                          f"{', '.join(SEASONS)}")
            return self._identity(tenant, member, season, day, now)
        if name == "design_card":
            kind, season, title_words = "welcome", None, list(argv)
            if title_words and title_words[0].lower() \
                    in card_kinds():
                kind = title_words.pop(0).lower()
            season, title_words, _err = self._season_arg(
                title_words)
            title = " ".join(title_words) or "Devon"
            card = self._sample_card(tenant, title, kind)
            sent = compose_into_sender(
                self.department, self.sender, tenant, card,
                platform=platform, season=season, day=day,
                user=member, op_id=op_id)
            composed = sent["composed"]
            body = (composed["card_text"]
                    + f"\n♿ audit {composed['audit']['score']:.0f}"
                      f"/100 · alt: {composed['alt_text']}"
                    + f"\n📨 sender: fake "
                      f"({sent['sender']['message_id']}, "
                      "recorded-not-sent; live send owed)")
            return self._wrap(name, tenant, member, body, {
                "ok": True, "sender": sent["sender"],
                "envelope": sent["envelope"],
                "audit": composed["audit"],
                "alt_text": composed["alt_text"],
                "identity": composed["identity"]}, now)
        if name == "design_preview":
            target, rest = platform, list(argv)
            if rest and _platform_of(rest[0]) in _PLATFORMS \
                    and rest[0].lower() in _PLATFORMS + ("wa",):
                target = _platform_of(rest.pop(0))
            season, rest, _err = self._season_arg(rest)
            if rest:
                return self._usage(
                    name, f"unknown platform/season {rest[0]!r}; "
                          f"platforms {', '.join(_PLATFORMS)}, "
                          f"seasons {', '.join(SEASONS)}")
            card = self._sample_card(tenant)
            sent = compose_into_sender(
                self.department, self.sender, tenant, card,
                platform=target, season=season, day=day,
                user=member, op_id=op_id)
            env = sent["envelope"]
            gaps = "; ".join(env["gaps"]) or "none"
            body = (f"👀 Preview on {target} "
                    f"(fake sender {sent['sender']['message_id']}, "
                    "recorded-not-sent)\n"
                    + env["text"]
                    + f"\n— plain twin —\n{env['plain']}"
                    + f"\n— gaps: {gaps}")
            return self._wrap(name, tenant, member, body, {
                "ok": True, "sender": sent["sender"],
                "envelope": env}, now)
        if name == "design_audit":
            text = " ".join(argv)
            if text:
                audit = self.department.audit(text)
                subject = "your text"
            else:
                ident = self.department.identity(
                    tenant, day=day)
                card = self._sample_card(tenant)
                from ...designux import audit_card
                audit = audit_card(card, ident).to_dict()
                subject = "this room's sample card"
            lines = [f"♿ Accessibility audit — {subject}: "
                     f"{audit['score']:.0f}/100 "
                     f"({'ok' if audit['ok'] else 'errors'})"]
            for finding in audit["findings"]:
                lines.append(
                    f"• [{finding['severity']}] "
                    f"{finding['rule']}: {finding['detail']} "
                    f"→ {finding['fix']}")
            if not audit["findings"]:
                lines.append("• no findings")
            return self._wrap(name, tenant, member,
                              "\n".join(lines),
                              {"ok": True, "audit": audit}, now)
        if name == "design_benchmark":
            season, rest, _err = self._season_arg(argv)
            if rest:
                return self._usage(
                    name, f"unknown season {rest[0]!r}; have "
                          f"{', '.join(SEASONS)}")
            ident = self.department.identity(
                tenant, season=season, day=day)
            from ...designux import benchmark_report
            report = benchmark_report(
                ident, self._sample_card(tenant))
            lines = [f"🏆 Design benchmark — ours "
                     f"{report['ours_total']:.1f}/80 "
                     f"({ident.season})"]
            for arch, row in report["archetypes"].items():
                lines.append(
                    f"• {arch}: {row['archetype_total']:.1f}/80 "
                    f"— {'surpasses' if row['surpasses'] else 'not yet'}"
                    f" (wins {len(row['wins'])}/8)")
            lines.append(f"Basis: {report['basis']}.")
            return self._wrap(name, tenant, member,
                              "\n".join(lines),
                              {"ok": True, "benchmark": report},
                              now)
        if name == "design_tokens":
            theme, rest = "neon", list(argv)
            if rest and rest[0].lower() in ("neon", "royal",
                                            "lagos_pop", "lagos"):
                theme = rest.pop(0).lower()
                theme = "lagos_pop" if theme == "lagos" else theme
            season, rest, _err = self._season_arg(rest)
            if rest:
                return self._usage(
                    name, f"unknown theme/season {rest[0]!r}; "
                          "themes neon|royal|lagos_pop, "
                          f"seasons {', '.join(SEASONS)}")
            out = self.department.tokens(
                theme, season=season or "neutral", tenant=tenant)
            body = out["card"] + "\n— CSS marks —\n" + out["css"]
            return self._wrap(name, tenant, member, body,
                              {"ok": out["audit"]["ok"],
                               "tokens": out}, now)
        if name == "design_checklist":
            if argv:
                return self._usage(name, "checklist takes no args")
            out = self.department.checklist()
            audit = out["audit"]
            lines = ["✅ Surface audit checklist — "
                     f"{audit['checks']} checks, evidence "
                     "unknown is never a pass",
                     out["markdown"].rstrip(),
                     f"Sample surface: {audit['passed']} passed · "
                     f"{audit['failed']} failed · "
                     f"{audit['unknown']} unknown"]
            return self._wrap(name, tenant, member,
                              "\n".join(lines),
                              {"ok": True, "checklist": out}, now)
        return self._usage(name)

    def _identity(self, tenant, member, season, day, now,
                  home=False):
        ident = self.department.identity(
            tenant, season=season, day=day)
        data = ident.to_dict()
        palette = data.get("palette") or {}
        body = (
            f"{'🎨 Design/UX home' if home else '🎨 Identity'} — "
            f"{tenant}\n"
            f"• season {ident.season} · motif {ident.motif} · "
            f"mood {ident.mood}\n"
            f"• palette bg {palette.get('background')} ink "
            f"{palette.get('ink')} accent {palette.get('accent')}\n"
            f"• fonts header {ident.header_font} · body "
            f"{ident.body_font} · accent {ident.accent_font}\n"
            f"• divider {ident.divider}")
        return self._wrap("design" if home else "design_identity",
                          tenant, member, body,
                          {"ok": True, "identity": data}, now)

    # ── menu replies ────────────────────────────────────────────
    def handle_menu_text(self, text, tenant, member, *,
                         platform="whatsapp", op_id="", now=None):
        """Button payload / number / label reply.  ``None`` = not
        ours (ordinary chat is never eaten)."""
        raw = str(text or "").strip().lstrip("/")
        if not raw or not member:
            return None
        moment = float(now if now is not None else time.time())
        with self._lock:
            receipt_key = f"menu:{op_id}" if op_id else ""
            if receipt_key and receipt_key in self._receipts:
                return {"ok": True, "command": None,
                        "duplicate": True,
                        "result": {"ok": True, "duplicate": True},
                        "reply": "", "notify": []}
            out = self._handle_menu_inner(
                raw, tenant, member, platform=platform,
                op_id=op_id, now=moment)
            if out is not None and receipt_key:
                self._receipts[receipt_key] = "menu"
            return out

    def _handle_menu_inner(self, raw, tenant, member, *,
                           platform, op_id, now):
        action_id = ""
        if raw.startswith("design:"):
            action_id = raw.split(":", 1)[1].strip()
        elif raw.startswith("arena:"):
            action_id = raw.split(":", 1)[1].strip()
        elif raw.startswith("ix:"):
            from .interactive import resolve_wire_action_id
            action_id = resolve_wire_action_id(raw)
        session = self.menu_session(tenant, member, now=now)
        if action_id:
            if session:
                for action in session.get("actions") or []:
                    if action["id"] == action_id:
                        return self.dispatch(
                            action["command"], tenant, member,
                            str(action.get("args") or "").split(),
                            platform=platform, op_id=op_id,
                            now=now)
            cmd = DESIGN_ACTIONS.get(action_id)
            if cmd is not None:
                # known design action, no live session (button
                # minted by a menu this process rendered)
                return self.dispatch(
                    cmd[0], tenant, member,
                    cmd[1].split() if cmd[1] else [],
                    platform=platform, op_id=op_id, now=now)
            return None
        if session:
            actions = session.get("actions") or []
            picked = None
            if raw.isdigit():
                idx = int(raw) - 1
                if 0 <= idx < len(actions):
                    picked = actions[idx]
            else:
                low = raw.lower()
                for action in actions:
                    if low in (action["id"].lower(),
                               str(action.get("command")
                                   or "").lower(),
                               str(action.get("label")
                                   or "").lower()):
                        picked = action
                        break
            if picked is not None:
                return self.dispatch(
                    picked["command"], tenant, member,
                    str(picked.get("args") or "").split(),
                    platform=platform, op_id=op_id, now=now)
        return None


_WIRING: DesignWiring | None = None
_WIRING_LOCK = threading.Lock()


def resolve_design(context: Any = None, *,
                   wiring: DesignWiring | None = None
                   ) -> DesignWiring:
    """The DesignWiring for this process/context.  Explicit
    ``wiring=`` (tests) > ``context.extras["design_wiring"]`` >
    process singleton (one department + fake sender + session
    store, so menus/receipts never fork between surfaces)."""
    global _WIRING
    if wiring is not None:
        return wiring
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) \
            and extras.get("design_wiring") is not None:
        return extras["design_wiring"]
    with _WIRING_LOCK:
        if _WIRING is None:
            _WIRING = DesignWiring()
        return _WIRING


def handle_design_command(kind, tail, tenant, member, *,
                          platform="whatsapp", op_id="",
                          now=None, context=None, wiring=None):
    """Dispatch one design kind; ``None`` = not a design kind."""
    if resolve_design_command(kind) is None:
        return None
    return resolve_design(context, wiring=wiring).dispatch(
        kind, tenant, member, tail, platform=platform,
        op_id=op_id, now=now)


def handle_design_menu_text(text, tenant, member, *,
                            platform="whatsapp", op_id="",
                            now=None, context=None, wiring=None):
    return resolve_design(context, wiring=wiring) \
        .handle_menu_text(text, tenant, member,
                          platform=platform, op_id=op_id, now=now)


def design_menu_session(tenant, member, *, now=None,
                        context=None, wiring=None):
    return resolve_design(context, wiring=wiring) \
        .menu_session(tenant, member, now=now)
