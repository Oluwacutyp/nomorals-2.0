"""Design/UX department facade (Wave 32): the corporation that
composes typography, identity, cards, formatting, motion, delight,
accessibility and experiments into one pipeline every surface can
call.  Tenant-isolated, deterministic, fake transport only."""
from __future__ import annotations

from datetime import date

from .accessibility import accessible_text, audit_card, audit_text
from .benchmark import benchmark_report
from .cards import FakeMediaTransport, RichCard, sticker_pack_spec
from .delight import DelightEngine, daily_surprise, seasonal_event
from .experiment import Experiment, Variant, evaluate_fun
from .formatting import PLATFORMS, Message, render
from .identity import VisualIdentity, identity_for, season_for
from .motion import preset, ticker_frames

__all__ = ["DesignUXDepartment", "DECLARED_ACTIONS", "parse_command"]


def _house_mark_count() -> int:
    from .atelier_tokens import house_marks
    return len(house_marks())

DECLARED_ACTIONS = ("design.identity", "design.card", "design.audit",
                    "design.benchmark", "design.preview",
                    "design.tokens", "design.checklist")


def parse_command(text: str) -> dict | None:
    """`.design …` -> declared intent; parsing never executes."""
    parts = str(text or "").strip().split()
    if not parts or parts[0].lower() not in (".design", "/design"):
        return None
    verb = parts[1].lower() if len(parts) > 1 else "identity"
    if verb not in ("identity", "card", "audit", "benchmark", "preview",
                    "tokens", "checklist"):
        return {"action": "design.help",
                "reply": ".design identity|card|audit|benchmark|preview|tokens|checklist [season]"}
    return {"action": f"design.{verb}", "args": parts[2:]}


class DesignUXDepartment:
    def __init__(self, transport: FakeMediaTransport | None = None):
        self.transport = transport or FakeMediaTransport()
        self.delight = DelightEngine()
        self._identities: dict[tuple[str, str, int, bool], VisualIdentity] = {}
        self.experiments: dict[str, Experiment] = {}

    # -- identity ----------------------------------------------------
    def identity(self, tenant: str, *, season: str | None = None,
                 day: date | None = None, hemisphere: str = "north",
                 climate: str = "temperate", version: int = 1,
                 dark: bool = False,
                 overrides: dict | None = None) -> VisualIdentity:
        season = season or season_for(day or date.today(), hemisphere, climate)
        if overrides:
            return identity_for(tenant, season, version=version,
                                dark=dark, overrides=overrides)
        key = (tenant, season, version, dark)
        if key not in self._identities:
            self._identities[key] = identity_for(
                tenant, season, version=version, dark=dark)
        return self._identities[key]

    # -- the pipeline --------------------------------------------------
    def compose(self, tenant: str, card: RichCard, *,
                platform: str = "telegram", season: str | None = None,
                day: date | None = None, user: str = "",
                reduced_motion: bool = False,
                accessible: bool = False) -> dict:
        """Identity -> card -> platform render + plain/accessible twins
        + media hooks (fake) + a11y audit + motion + delight context.
        One call, every surface, same meaning."""
        day = day or date.today()
        ident = self.identity(tenant, season=season, day=day)
        msg = Message(card.title,
                      blocks=_card_blocks(card),
                      buttons=card.buttons)
        rendered = render(msg, ident, platform, accessible=accessible)
        audit = audit_card(card, ident)
        hooks = card.hooks(ident)
        spec = preset(card.animation, reduced_motion=reduced_motion)
        return {
            "tenant": tenant, "platform": platform,
            "identity": ident.to_dict(),
            "card_text": card.render_text(ident),
            "card_html": card.render_html(ident),
            "card_svg": card.render_svg(ident),
            "alt_text": card.alt_text(),
            "message": rendered,
            "accessible": accessible_text(rendered["plain"]),
            "audit": audit.to_dict(),
            "animation": spec.to_dict(),
            "ticker": (ticker_frames(card.title, spec)
                       if PLATFORMS.get(platform, PLATFORMS["plain"]).live_edit
                       else [card.title]),
            "hooks": [self.transport.fulfil(h) for h in hooks],
            "sticker_pack": sticker_pack_spec(ident),
            "seasonal_event": seasonal_event(ident.season, tenant, day),
            "daily_surprise": daily_surprise(tenant, day),
            "benchmark": benchmark_report(ident, card),
        }

    def delight_check(self, tenant: str, user: str, text: str, **kw):
        return self.delight.check(tenant, user, text, **kw)

    def fun_touch(self, tenant: str, user: str, day: date | None = None):
        return self.delight.fun_state(tenant, user).touch(day or date.today())

    # -- experiments ---------------------------------------------------
    def start_experiment(self, name: str, variants: list[Variant],
                         **kw) -> Experiment:
        exp = Experiment(name, tuple(variants), **kw)
        self.experiments[name] = exp
        return exp

    def evaluate_fun(self, **kw) -> dict:
        return evaluate_fun(**kw)

    # -- health ---------------------------------------------------------
    def health(self) -> dict:
        from .icons import ICONS
        from .motion import PRESETS
        from .typography import FONTS
        return {"department": "designux", "ok": True,
                "fonts": len(FONTS), "icons": len(ICONS),
                "animations": len(PRESETS),
                "platforms": sorted(PLATFORMS),
                "identities_cached": len(self._identities),
                "experiments": sorted(self.experiments),
                "house_marks": _house_mark_count(),
                "transport": "fake-only",
                "declared_actions": list(DECLARED_ACTIONS)}

    def audit(self, text: str) -> dict:
        return audit_text(text).to_dict()

    # -- house marks + checklist ------------------------------------
    def tokens(self, theme: str = "neon", *, season: str = "neutral",
               dark: bool | None = None, tenant: str = "house") -> dict:
        from .atelier_tokens import audit_mark_set, marks_card, marks_for_theme
        mark_set = marks_for_theme(theme, season, dark, tenant)
        return {"card": marks_card(mark_set),
                "css": mark_set.to_css(),
                "marks": mark_set.to_dict(),
                "audit": audit_mark_set(mark_set)}

    def checklist(self, spec: dict | None = None) -> dict:
        from .atelier_tokens import audit_surface, checklist_markdown
        return {"markdown": checklist_markdown(),
                "audit": audit_surface(spec or {})}


def _card_blocks(card: RichCard):
    from .formatting import Block
    blocks = []
    if card.subtitle:
        blocks.append(Block("section", card.subtitle))
    if card.rows:
        blocks.append(Block("kv", rows=card.rows))
    if card.body:
        blocks.append(Block("body", card.body))
    return tuple(blocks)
