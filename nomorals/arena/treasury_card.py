"""Treasury Card: Devon's living wallet card (waves 281-282).

Benchmark credit (docs only): Stephanie's screenshot of a
living-world arena bot showed a wallet as text + image card
with quick actions (deposit-all / crypto desk / stocks /
board), a season wallet, and one net-worth view spanning bank
vault, real-estate plots, business/stock trades, luxury
garage upkeep, enforcement heat and tax due, with plain-word
hints (work / crypto / fx / board / rent / heist / land /
rich list / quest).  Devon surpasses it on Devon's terms:

* **One honest net worth** — every section is a real ledger
  read (core wallet/bank, market holdings at live prices,
  rent property, land plots, offshore/held legacy claim,
  empire
  pending/garage), liabilities (tax due, upkeep due) subtract,
  and a section that cannot be read is *named unavailable*,
  never silently zeroed; a present-but-corrupt section raises
  a named error and is never emptied to make the card render.
* **Living, not preset** — the card wears the tenant's
  rotating Neon Empire / Royal Ledger / Lagos Pop identity
  for the tenant-local day, and its headline, vault pulse and
  next-move doors are generated from the member's actual
  state (dirty money, heat, tax, rent, holdings, season)
  seeded by tenant + day + season: same day, same card on
  every surface; tomorrow, a genuinely different card.
* **Text + image, both surfaces** — one packet carries the
  plain-text card, an SVG image card (PNG when Pillow is
  present, named absence when not), alt text, and WhatsApp /
  Telegram / numbered quick-action legs from one action model.
  Quick actions carry their arguments (deposit-all really
  deposits all, exactly once per message id through the
  engine receipts), so no button dead-ends on a usage error.
* **No phone numbers anywhere** — display names are scrubbed,
  member keys never enter the packet (only a short hash
  fingerprint), and every rendered string passes a final
  phone/JID/email scrub.
* **Tenant fail-closed** — a malformed tenant or a reader
  answering for another tenant/member raises; aggregation
  never crosses tenants and never invents a balance.

No moral or artificial limits: the card shows and routes;
owner-sovereignty/reliability controls only (tenant binding,
exactly-once receipts, corrupt-state naming).
"""
from __future__ import annotations

import base64
import hashlib
import html
import re
from datetime import date
from typing import Any, Callable, Iterable, Mapping, Sequence

__all__ = [
    "TreasuryCardError", "QUICK_ACTIONS", "DEEP_DOORS",
    "PLAIN_HINTS", "scrub_display", "member_fingerprint",
    "core_snapshot", "aggregate_snapshot",
    "living_wallet_state", "render_card_text",
    "render_card_svg", "build_treasury_packet",
    "treasury_integrator_bundle",
]

_PHONE_RE = re.compile(
    r"(?:\+?\d[\d\s().-]{6,}\d)(?:@[a-z.]+)?"
    r"|\b\d{7,}@[a-z.]+\b|[\w.+-]+@[\w-]+(\.[\w.]+)+")
_JID_SUFFIXES = ("@s.whatsapp.net", "@c.us", "@lid", "@g.us",
                 "@broadcast")
_TENANT_RE = re.compile(r"^[a-z][a-z0-9_-]*:.+")


class TreasuryCardError(ValueError):
    """Named treasury-card failure (corrupt section, bad
    tenant, cross-tenant read).  Never a silent empty card."""


#: Wave-281 quick actions: the benchmark's four doors, in
#: Devon's domain names, each carrying the arguments its leaf
#: needs so a tap completes instead of asking for an amount.
#: Economy-gaps: FX joins them — it was only a deep-door label
#: with no wallet button/packet leg, while crypto/stocks (its
#: sibling desks) were tappable.  Same id/args/plain word the
#: deep door declared, so delivered ``arena:fx_desk`` payloads
#: and the plain word ``fx`` keep resolving to the same leaf.
QUICK_ACTIONS: tuple[dict[str, Any], ...] = (
    {"id": "deposit_all", "label": "🏦 Deposit all",
     "command": "arena_deposit", "args": ("all",),
     "hint": "Clean wallet money into the bank vault",
     "plain": "deposit all"},
    {"id": "crypto_desk", "label": "🪙 Crypto desk",
     "command": "arena_markets", "args": ("crypto",),
     "hint": "Crypto prices, 24/7", "plain": "crypto"},
    {"id": "stocks_desk", "label": "📈 Stocks",
     "command": "arena_markets", "args": ("stocks",),
     "hint": "Stock prices, 24/7", "plain": "stocks"},
    {"id": "fx_desk", "label": "💱 FX desk",
     "command": "arena_markets", "args": ("forex",),
     "hint": "Forex prices, 24/7", "plain": "fx"},
    {"id": "board_door", "label": "🎲 Board",
     "command": "arena_board", "args": (),
     "hint": "Devon Board game, 24/7", "plain": "board"},
)

#: Wave-282 deep doors: every economy department one tap from
#: the wallet, plain words first.
DEEP_DOORS: tuple[dict[str, Any], ...] = (
    {"id": "work_door", "label": "💼 Work",
     "command": "arena_work", "args": (),
     "hint": "Work a day shift", "plain": "work"},
    {"id": "rent_door", "label": "🏠 Collect rent",
     "command": "arena_rent", "args": (),
     "hint": "Claim property rent", "plain": "rent"},
    {"id": "land_door", "label": "🏗️ Land office",
     "command": "arena_land", "args": (),
     "hint": "Plots, districts, buildings", "plain": "land"},
    {"id": "rich_door", "label": "💰 Rich List",
     "command": "arena_rich_list", "args": (),
     "hint": "Who is winning the season", "plain": "rich list"},
    {"id": "quest_door", "label": "🎯 Quests",
     "command": "arena_quest", "args": (),
     "hint": "Quests and career", "plain": "quest"},
    {"id": "heist_door", "label": "🦹 Heist crew",
     "command": "arena_heist", "args": (),
     "hint": "Night crew, shared loot", "plain": "heist"},
    {"id": "vault_door", "label": "🏦 Personal Vault",
     "command": "arena_safe", "args": (),
     "hint": "Personal Vault bank and offshore", "plain": "safe"},
    {"id": "empire_door", "label": "🌍 Empire",
     "command": "arena_empire", "args": (),
     "hint": "Business, garage, tax desk", "plain": "empire"},
    {"id": "portfolio_door", "label": "🧾 Portfolio",
     "command": "arena_portfolio", "args": (),
     "hint": "Holdings and profit/loss", "plain": "portfolio"},
)

#: Plain-word hints printed on the card.  Every word resolves
#: for real (core parse or department verb) — pinned by tests.
PLAIN_HINTS: tuple[str, ...] = (
    "work", "crypto", "fx", "board", "rent", "heist", "land",
    "rich list", "quest", "deposit all", "wallet",
)


def scrub_display(text: Any, fallback: str = "Citizen") -> str:
    """A display string safe for any surface: phone/JID/email
    shapes redacted; an identity-only value becomes fallback."""
    raw = str(text or "").strip()
    low = raw.lower()
    if not raw or low.endswith(_JID_SUFFIXES) or "@" in low:
        return fallback
    digits = sum(c.isdigit() for c in raw)
    if digits >= 7 and digits >= len(raw.replace(" ", "")) - 2:
        return fallback
    out = re.sub(r"\s{2,}", " ", _PHONE_RE.sub("[redacted]", raw))
    out = out.strip(" ·,-")
    return out or fallback


def _scrub(text: Any) -> str:
    return re.sub(r"\s{2,}", " ",
                  _PHONE_RE.sub("[redacted]", str(text or ""))).strip()


def member_fingerprint(tenant: str, member: str) -> str:
    """Short non-reversible member mark for the card; the raw
    member key (which may be a phone-shaped id) never renders."""
    return hashlib.sha256(
        f"{tenant}\x00{member}".encode()).hexdigest()[:8]


def _require_tenant(tenant: Any) -> str:
    value = str(tenant or "").strip()
    if not _TENANT_RE.match(value):
        raise TreasuryCardError(
            f"treasury card refused: bad tenant {value!r} "
            "(fail-closed, no card for an unnamed tenant)")
    return value


def _amount(section: str, value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise TreasuryCardError(
            f"treasury section {section!r} corrupt: "
            f"amount {value!r} is not a number; section kept, "
            "card refused rather than emptied")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TreasuryCardError(
            f"treasury section {section!r} corrupt: "
            f"amount {value!r} is not a number; section kept, "
            "card refused rather than emptied") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise TreasuryCardError(
            f"treasury section {section!r} corrupt: "
            f"amount {value!r} is not finite")
    return int(round(number))


def _section(sid: str, label: str, amount: Any, *,
             count: int | None = None, detail: str = "",
             liability: bool = False) -> dict[str, Any]:
    value = _amount(sid, amount)
    if value < 0 and not liability:
        raise TreasuryCardError(
            f"treasury section {sid!r} corrupt: negative "
            f"asset {value}; section kept, card refused")
    return {"id": sid, "label": label, "amount": abs(value),
            "count": count, "detail": _scrub(detail),
            "liability": liability}


def _finish_snapshot(tenant: str, member: str, *,
                     display_name: str, sections: list,
                     unavailable: list, facts: Mapping[str, Any],
                     season: Mapping[str, Any] | None,
                     currency: Mapping[str, Any] | None,
                     disclaimer: str) -> dict[str, Any]:
    assets = sum(s["amount"] for s in sections
                 if not s["liability"])
    liabilities = sum(s["amount"] for s in sections
                      if s["liability"])
    return {
        "ok": True, "tenant": tenant,
        "member_fingerprint": member_fingerprint(tenant, member),
        "display_name": scrub_display(display_name),
        "sections": sections, "unavailable": unavailable,
        "assets": assets, "liabilities": liabilities,
        "net_worth": assets - liabilities,
        "facts": dict(facts),
        "season": dict(season or {}),
        "currency": dict(currency or {"code": "SPK",
                                      "symbol": "✦"}),
        "disclaimer": _scrub(disclaimer),
        "complete": not unavailable,
    }


def core_snapshot(tenant: str, member: str, wallet: Mapping,
                  *, portfolio: Mapping | None = None,
                  properties_value: Any = 0,
                  properties_count: int = 0,
                  rent_per_day: Any = 0, upkeep_per_day: Any = 0,
                  season: Mapping | None = None,
                  display_name: str = "",
                  tax_rate_pct: Any = None) -> dict[str, Any]:
    """Wave-281 snapshot from the core arena reads: wallet
    (clean/dirty), bank vault, market holdings at live price,
    rent property.  Present-but-corrupt values raise named."""
    tenant = _require_tenant(tenant)
    if not isinstance(wallet, Mapping) or not wallet.get("ok", True):
        raise TreasuryCardError(
            "treasury section 'wallet' corrupt: core wallet "
            "read did not answer ok; card refused, not emptied")
    sections = [
        _section("wallet_clean", "Wallet (clean)",
                 wallet.get("clean")),
        _section("wallet_dirty", "Wallet (dirty)",
                 wallet.get("dirty")),
        _section("bank_vault", "Bank vault", wallet.get("bank")),
    ]
    holdings = []
    if portfolio is not None:
        if not isinstance(portfolio, Mapping):
            raise TreasuryCardError(
                "treasury section 'markets' corrupt: portfolio "
                "is not a mapping; section kept, card refused")
        holdings = list(portfolio.get("holdings") or [])
        sections.append(_section(
            "markets", "Crypto / FX / stocks",
            portfolio.get("value"), count=len(holdings),
            detail=(f"profit/loss {int(round(float(portfolio.get('pnl') or 0))):+,}"
                    if holdings else "no holdings yet")))
    if properties_count or _amount("property", properties_value):
        sections.append(_section(
            "property", "Real estate (rent property)",
            properties_value, count=int(properties_count),
            detail=f"rent {_amount('rent', rent_per_day):,}/day · "
                   f"upkeep {_amount('upkeep', upkeep_per_day):,}/day"))
    facts = {
        "wallet": _amount("wallet", wallet.get("wallet")),
        "clean": _amount("clean", wallet.get("clean")),
        "dirty": _amount("dirty", wallet.get("dirty")),
        "bank": _amount("bank", wallet.get("bank")),
        "heat": float(wallet.get("heat") or 0),
        "heat_name": _scrub(wallet.get("heat_name") or "heat"),
        "raid_odds_pct": float(wallet.get("raid_odds_pct") or 0),
        "holdings": len(holdings),
        "properties": int(properties_count),
        "rent_per_day": _amount("rent", rent_per_day),
        "upkeep_per_day": _amount("upkeep", upkeep_per_day),
        "tax_rate_pct": (None if tax_rate_pct is None
                         else float(tax_rate_pct)),
    }
    return _finish_snapshot(
        tenant, member, display_name=display_name,
        sections=sections, unavailable=[], facts=facts,
        season=season, currency=wallet.get("currency"),
        disclaimer=str(wallet.get("disclaimer") or ""))


#: Readers the wave-282 aggregator composes.  Each returns a
#: mapping (or raises); absent reader = named unavailable.
Reader = Callable[[str, str], Mapping[str, Any]]


def aggregate_snapshot(tenant: str, member: str, *,
                       core: Mapping[str, Any],
                       readers: Mapping[str, Reader | None] | None = None,
                       display_name: str = "",
                       ) -> dict[str, Any]:
    """Wave-282 living-economy aggregation over the core
    snapshot: land plots, offshore/held legacy claim
    (Personal Vault bank counted once in core), empire
    pending/safe/garage/tax-due.  A reader that raises or
    answers for another member is named in ``unavailable``
    with its reason — its balance is never guessed or zeroed
    into net worth, and ``complete`` says so plainly."""
    tenant = _require_tenant(tenant)
    if not isinstance(core, Mapping) or core.get("tenant") != tenant:
        raise TreasuryCardError(
            "treasury aggregation refused: core snapshot is "
            "for another tenant (fail-closed)")
    sections = [dict(s) for s in core.get("sections") or []]
    facts = dict(core.get("facts") or {})
    unavailable: list[dict[str, Any]] = []
    readers = dict(readers or {})

    def read(name: str) -> Mapping[str, Any] | None:
        reader = readers.get(name)
        if reader is None:
            unavailable.append({
                "section": name, "reason": "reader_not_bound",
                "detail": f"{name} is not bound on this surface; "
                          "its balance is not counted"})
            return None
        try:
            out = reader(tenant, member)
        except Exception as exc:  # noqa: BLE001 - named, not hidden
            unavailable.append({
                "section": name,
                "reason": f"{type(exc).__name__}",
                "detail": _scrub(f"{name} read failed: {exc}")[:200]})
            return None
        if not isinstance(out, Mapping):
            unavailable.append({
                "section": name, "reason": "corrupt_read",
                "detail": f"{name} answered {type(out).__name__}, "
                          "not a mapping; not counted"})
            return None
        answered = out.get("member")
        if answered is not None and str(answered) != str(member):
            # canonical spellings of one person are the caller's
            # to fold; a different member's money never counts
            unavailable.append({
                "section": name, "reason": "member_mismatch",
                "detail": f"{name} answered for another member; "
                          "not counted (fail-closed)"})
            return None
        return out

    land = read("land")
    if land is not None:
        sections.append(_section(
            "land_plots", "Real estate (land plots)",
            land.get("total_valuation"),
            count=int(land.get("count") or 0),
            detail=f"rent due {int(land.get('rent_due_gross') or 0):,} · "
                   f"rent/day est {int(land.get('rent_per_day_est') or 0):,}"))
        facts["land_plots"] = int(land.get("count") or 0)
        facts["land_rent_due"] = int(land.get("rent_due_gross") or 0)

    vaults = read("vaults")
    if vaults is not None:
        # Personal Vault money is the core bank_vault section
        # already — counted once, never again as a vault safe.
        # Only an unmigrated legacy claim (held: shortfall /
        # frozen / blacklist) is a separate asset, named.
        held_claim = vaults.get("legacy_safe_claim")
        if held_claim:
            migration = vaults.get("migration") or {}
            sections.append(_section(
                "legacy_safe_claim",
                "Legacy safe claim (held)",
                held_claim,
                detail="held: "
                       f"{migration.get('reason') or 'pending'}"
                       "; lands in Personal Vault bank, "
                       "no fee"))
            facts["legacy_safe_claim"] = _amount(
                "legacy_safe_claim", held_claim)
        sections.append(_section(
            "vault_offshore", "Offshore vaults",
            vaults.get("offshore_total"),
            count=len(vaults.get("offshore") or {}),
            detail=f"yield owed {int(vaults.get('yield_owed') or 0):,}"))
        facts["vault_yield_owed"] = int(vaults.get("yield_owed") or 0)

    empire = read("empire")
    if empire is not None:
        sections.append(_section(
            "empire_pending", "Business till (pending)",
            empire.get("pending")))
        if empire.get("canonical"):
            # Bound empire: pocket + Personal Vault ARE the
            # core wallet/bank sections above — counted once,
            # never again as an empire vault beside them.
            facts["empire_canonical"] = True
            facts["empire_wallet"] = _amount(
                "empire_wallet", empire.get("wallet") or 0)
            facts["empire_bank"] = _amount(
                "empire_bank", empire.get("bank") or 0)
            held = empire.get("vault_held")
            if held:
                sections.append(_section(
                    "empire_vault_held",
                    "Personal Vault claim (held)", held,
                    detail="held by deposit blacklist; lands "
                           "in the Personal Vault when it "
                           "lifts, no fee"))
                facts["empire_vault_held"] = _amount(
                    "empire_vault_held", held)
        else:
            # Standalone empire reader: its vault is a
            # separate balance, counted once here (legacy
            # safe folded in), never bank+safe.
            vault_amount = empire.get("vault")
            if vault_amount is None:
                vault_amount = empire.get("bank")
            if vault_amount is None:
                vault_amount = empire.get("safe")
            sections.append(_section(
                "empire_vault", "Empire Personal Vault",
                vault_amount))
        garage_value = empire.get("garage_value")
        if garage_value is not None:
            sections.append(_section(
                "garage", "Luxury garage", garage_value,
                detail=_scrub(empire.get("garage_detail") or "")))
        tax_due = _amount("tax_due", empire.get("tax_due"))
        if tax_due:
            sections.append(_section(
                "tax_due", "Tax due", tax_due, liability=True))
        facts["garage_upkeep_per_day"] = int(
            empire.get("garage_upkeep_per_day") or 0)
        facts["tax_due"] = tax_due
        facts["empire_pending"] = int(empire.get("pending") or 0)
        facts["diamonds"] = int(empire.get("diamonds") or 0)

    return _finish_snapshot(
        tenant, member,
        display_name=display_name or str(core.get("display_name") or ""),
        sections=sections, unavailable=unavailable, facts=facts,
        season=core.get("season"), currency=core.get("currency"),
        disclaimer=str(core.get("disclaimer") or ""))


# ── living generated state ────────────────────────────────────

_HEADLINES = {
    "neon": ("the vault hums under neon", "midnight ledger, "
             "bright money", "the circuit counts your sparks"),
    "royal": ("the ledger is sealed in wax and gold",
              "a quiet vault, a long memory",
              "the crown conservatory audits kindly"),
    "lagos_pop": ("the yard is loud, the vault is louder",
                  "sunshine on the strongroom door",
                  "celebration outside, accounting inside"),
    "": ("the vault keeps its own counsel",
         "another day, another ledger page"),
}
_MOODS = ("rising", "steady", "watchful", "festive", "hungry",
          "patient", "electric", "golden")


def _seed(*parts: Any) -> int:
    digest = hashlib.sha256(
        "\x00".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big")


def living_wallet_state(snapshot: Mapping[str, Any], *,
                        day: date, theme: str = "",
                        season_name: str = "") -> dict[str, Any]:
    """Generated daily/seasonal wallet state from real state:
    headline/mood seeded by tenant+day+season+theme, vault
    pulse computed from balances, next moves chosen by what
    the member actually holds/owes.  Not a preset rotation of
    canned cards — change the money and the card changes."""
    facts = dict(snapshot.get("facts") or {})
    tenant = str(snapshot.get("tenant") or "")
    net = int(snapshot.get("net_worth") or 0)
    bucket = 0 if net <= 0 else min(9, len(str(abs(net))) - 1)
    seed = _seed(tenant, day.isoformat(), theme, season_name,
                 bucket, snapshot.get("member_fingerprint"))
    bank = int(facts.get("bank") or 0)
    clean = int(facts.get("clean") or 0)
    dirty = int(facts.get("dirty") or 0)
    heat = float(facts.get("heat") or 0)
    pulse = max(0, min(100, int(
        50 + (bank - dirty) / max(1, bank + clean + dirty) * 40
        - heat * 0.4 + (seed % 11) - 5)))
    moves: list[dict[str, Any]] = []
    if dirty > 0:
        moves.append({"plain": "launder all",
                      "why": f"{dirty:,} dirty sparks cannot "
                             "enter the bank yet"})
    if int(facts.get("tax_due") or 0) > 0:
        moves.append({"plain": "empire",
                      "why": f"tax due {int(facts['tax_due']):,} "
                             "is waiting at the tax desk"})
    if clean > 0:
        moves.append({"plain": "deposit all",
                      "why": f"{clean:,} clean sparks are "
                             "robbery-exposed in the wallet"})
    if int(facts.get("land_rent_due") or 0) > 0:
        moves.append({"plain": "land",
                      "why": f"land rent due "
                             f"{int(facts['land_rent_due']):,}"})
    if int(facts.get("rent_per_day") or 0) > 0:
        moves.append({"plain": "rent",
                      "why": f"property rent "
                             f"{int(facts['rent_per_day']):,}/day "
                             "is claimable"})
    if not moves:
        moves.append({"plain": "work",
                      "why": "a day shift starts the ledger "
                             "moving"})
        moves.append({"plain": "quest",
                      "why": "quests pay for exploring"})
    headlines = _HEADLINES.get(theme) or _HEADLINES[""]
    return {
        "day": day.isoformat(), "theme": theme,
        "season_name": _scrub(season_name),
        "headline": headlines[seed % len(headlines)],
        "mood": _MOODS[(seed // 7) % len(_MOODS)],
        "vault_pulse": pulse,
        "next_moves": moves[:3],
        "generated_from": "tenant+day+season+theme+real balances",
    }


def _money(snapshot: Mapping[str, Any], amount: int) -> str:
    symbol = str((snapshot.get("currency") or {}).get("symbol")
                 or "✦")
    return f"{symbol}{amount:,}"


def render_card_text(snapshot: Mapping[str, Any],
                     living: Mapping[str, Any], *,
                     theme_display: str = "",
                     world_name: str = "") -> str:
    """The text twin of the image card: same numbers, plain
    words, hints, no phone-shaped identity anywhere."""
    season = dict(snapshot.get("season") or {})
    season_label = ""
    if season.get("number") is not None:
        season_label = f"Season {season['number']}"
        if season.get("name"):
            season_label += f" · {_scrub(season['name'])}"
    title = "👛 Treasury Card"
    if world_name:
        title += f" — {_scrub(world_name)}"
    lines = [title]
    who = scrub_display(snapshot.get("display_name"))
    lines.append(f"{who} · {season_label or 'open season'}"
                 + (f" · {_scrub(theme_display)}"
                    if theme_display else ""))
    lines.append(f"✨ {_scrub(living.get('headline'))} "
                 f"({living.get('mood')}, vault pulse "
                 f"{living.get('vault_pulse')}/100)")
    lines.append(f"💎 Net worth: "
                 f"{_money(snapshot, int(snapshot['net_worth']))}"
                 + ("" if snapshot.get("complete")
                    else " (partial — see unavailable below)"))
    for section in snapshot.get("sections") or []:
        sign = "−" if section["liability"] else "·"
        count = (f" ×{section['count']}"
                 if section.get("count") else "")
        detail = f" ({section['detail']})" if section.get("detail") else ""
        lines.append(f"{sign} {section['label']}{count}: "
                     f"{_money(snapshot, int(section['amount']))}"
                     f"{detail}")
    facts = dict(snapshot.get("facts") or {})
    heat_name = facts.get("heat_name") or "heat"
    lines.append(f"🚨 {heat_name}: {float(facts.get('heat') or 0):.0f}%"
                 f" · raid odds {float(facts.get('raid_odds_pct') or 0):.0f}%")
    if facts.get("tax_rate_pct") is not None:
        lines.append(f"🧾 Tax rate: {facts['tax_rate_pct']:g}%"
                     + (f" · tax due {_money(snapshot, int(facts['tax_due']))}"
                        if facts.get("tax_due") else ""))
    upkeep_total = int(facts.get("upkeep_per_day") or 0) + int(
        facts.get("garage_upkeep_per_day") or 0)
    if upkeep_total:
        lines.append(f"🛠 Upkeep: "
                     f"{_money(snapshot, upkeep_total)}/day"
                     + (f" (garage est "
                        f"{_money(snapshot, int(facts['garage_upkeep_per_day']))})"
                        if facts.get("garage_upkeep_per_day")
                        else ""))
    for item in snapshot.get("unavailable") or []:
        lines.append(f"⚠️ {item['section']} unavailable: "
                     f"{item['detail']}")
    moves = living.get("next_moves") or []
    if moves:
        lines.append("➡️ Next: " + " · ".join(
            f"say “{m['plain']}” ({m['why']})" for m in moves))
    lines.append("💬 Say: " + " · ".join(PLAIN_HINTS))
    if snapshot.get("disclaimer"):
        lines.append(str(snapshot["disclaimer"]))
    return _scrub("\n".join(lines))


def render_card_svg(snapshot: Mapping[str, Any],
                    living: Mapping[str, Any], *,
                    theme: str = "neon",
                    theme_display: str = "",
                    world_name: str = "") -> str:
    """Portrait image card (SVG) in the tenant's rotating
    theme palette; every string escaped + scrubbed."""
    try:
        from ..designux.identity import themed_identity
        ident = themed_identity(
            str(snapshot.get("tenant") or "default"),
            theme or "neon")
        pal = ident.palette
        bg, surface = pal.bg, pal.surface
        ink, accent = pal.text, pal.accent
    except Exception:  # noqa: BLE001 - card still renders
        bg, surface, ink, accent = "#10131f", "#1b2033", \
            "#f4f1e8", "#ffd166"
    rows = list(snapshot.get("sections") or [])[:9]
    height = 520 + 64 * max(1, len(rows)) + 150
    season = dict(snapshot.get("season") or {})
    season_label = (f"Season {season['number']}"
                    if season.get("number") is not None
                    else "Open season")
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" '
        f'height="{height}" viewBox="0 0 1080 {height}">',
        f'<rect width="1080" height="{height}" fill="{bg}"/>',
        f'<rect x="48" y="48" width="984" height="{height - 96}" '
        f'rx="36" fill="{surface}"/>',
        f'<text x="96" y="150" font-size="54" font-weight="700" '
        f'fill="{ink}">Treasury Card</text>',
        f'<text x="96" y="212" font-size="34" fill="{accent}">'
        f'{html.escape(_scrub(world_name or season_label))} · '
        f'{html.escape(season_label)}'
        + (f' · {html.escape(_scrub(theme_display))}'
           if theme_display else "") + "</text>",
        f'<text x="96" y="272" font-size="32" fill="{ink}">'
        f'{html.escape(scrub_display(snapshot.get("display_name")))}'
        f' · {html.escape(_scrub(living.get("headline")))}</text>',
        f'<text x="96" y="368" font-size="40" fill="{ink}">'
        f'Net worth</text>',
        f'<text x="96" y="448" font-size="84" font-weight="800" '
        f'fill="{accent}">'
        f'{html.escape(_money(snapshot, int(snapshot["net_worth"])))}'
        f'</text>',
    ]
    y = 540
    for section in rows:
        sign = "−" if section["liability"] else ""
        parts.append(
            f'<text x="96" y="{y}" font-size="34" fill="{ink}">'
            f'{html.escape(str(section["label"]))}</text>')
        parts.append(
            f'<text x="984" y="{y}" font-size="34" '
            f'text-anchor="end" fill="{ink}">{sign}'
            f'{html.escape(_money(snapshot, int(section["amount"])))}'
            f'</text>')
        y += 64
    facts = dict(snapshot.get("facts") or {})
    parts.append(
        f'<text x="96" y="{y + 30}" font-size="30" fill="{ink}">'
        f'{html.escape(str(facts.get("heat_name") or "heat"))}: '
        f'{float(facts.get("heat") or 0):.0f}% · vault pulse '
        f'{living.get("vault_pulse")}/100 · '
        f'{html.escape(str(living.get("day") or ""))}</text>')
    parts.append(
        f'<text x="96" y="{y + 84}" font-size="28" fill="{accent}">'
        f'Deposit all · Crypto desk · Stocks · Board</text>')
    parts.append("</svg>")
    return _scrub("".join(parts))


def _render_png(snapshot: Mapping[str, Any],
                living: Mapping[str, Any], *,
                theme_display: str = "") -> bytes | None:
    """Real PNG via Pillow when present; None (named by the
    caller) when not — never a pretend photo."""
    try:
        from PIL import Image, ImageDraw
    except Exception:  # noqa: BLE001
        return None
    rows = list(snapshot.get("sections") or [])[:9]
    height = 520 + 64 * max(1, len(rows)) + 150
    img = Image.new("RGB", (1080, height), (16, 19, 31))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([48, 48, 1032, height - 48],
                           radius=36, fill=(27, 32, 51))
    draw.text((96, 110), "Treasury Card", fill=(244, 241, 232))
    draw.text((96, 180), _scrub(theme_display),
              fill=(255, 209, 102))
    draw.text((96, 300),
              f"Net worth {_money(snapshot, int(snapshot['net_worth']))}",
              fill=(255, 209, 102))
    y = 420
    for section in rows:
        draw.text((96, y),
                  f"{section['label']}: "
                  f"{_money(snapshot, int(section['amount']))}",
                  fill=(244, 241, 232))
        y += 64
    draw.text((96, y + 30),
              "Deposit all - Crypto desk - Stocks - FX desk - Board",
              fill=(255, 209, 102))
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_treasury_packet(snapshot: Mapping[str, Any], *,
                          day: date, theme: str = "",
                          theme_display: str = "",
                          world_name: str = "",
                          actions: Sequence[Mapping[str, Any]]
                          = QUICK_ACTIONS) -> dict[str, Any]:
    """Text + image card packet with WA/TG/numbered legs.
    Buttons carry the menu action ids, so taps resolve in the
    member's live wallet menu session exactly once."""
    season = dict(snapshot.get("season") or {})
    living = living_wallet_state(
        snapshot, day=day, theme=theme,
        season_name=str(season.get("name") or ""))
    text = render_card_text(snapshot, living,
                            theme_display=theme_display,
                            world_name=world_name)
    svg = render_card_svg(snapshot, living, theme=theme,
                          theme_display=theme_display,
                          world_name=world_name)
    png = _render_png(snapshot, living,
                      theme_display=theme_display)
    image_bytes = png if png else svg.encode()
    image = {"format": "png" if png else "svg",
             "sha256": hashlib.sha256(image_bytes).hexdigest(),
             "bytes": len(image_bytes),
             "b64": base64.b64encode(image_bytes).decode(),
             "alt_text": _scrub(
                 f"Treasury Card, net worth "
                 f"{_money(snapshot, int(snapshot['net_worth']))}, "
                 f"{theme_display or theme}")[:200]}
    numbered = text + "\n" + "\n".join(
        f"{i}. {a['label']}" for i, a in enumerate(actions, 1)) \
        + "\nReply with a number, or tap a button."
    legs = {
        "whatsapp": {
            "channel": "whatsapp",
            "kind": "image_list" if len(actions) > 3 else "image",
            "image": image, "caption": text,
            "rows": [{"id": f"arena:{a['id']}",
                      "title": str(a["label"])[:24],
                      "description": str(a.get("hint") or "")[:72]}
                     for a in actions[:10]],
            "fallback_text": numbered},
        "telegram": {
            "channel": "telegram", "kind": "photo",
            "photo": image, "caption": text,
            "reply_markup": {"inline_keyboard": [
                [{"text": str(a["label"]),
                  "callback_data": f"arena:{a['id']}"}
                 for a in actions[i:i + 2]]
                for i in range(0, len(actions), 2)]},
            "fallback_text": numbered},
        "numbered": {"channel": "numbered", "kind": "text",
                     "text": numbered},
    }
    return {
        "kind": "treasury_card", "snapshot": dict(snapshot),
        "living": living, "text": text, "caption": text,
        "alt_text": image["alt_text"], "svg": svg,
        "image": image,
        "raster_status": ("png_ready" if png else
                          "raster_unavailable: Pillow missing, "
                          "SVG + text only"),
        "actions": [dict(a) for a in actions],
        "legs": legs,
        "fingerprint": hashlib.sha256(
            f"{snapshot.get('tenant')}|"
            f"{snapshot.get('member_fingerprint')}|"
            f"{day.isoformat()}|{snapshot.get('net_worth')}|"
            f"{image['sha256']}".encode()).hexdigest()[:16],
        "live_proof": "owed: wallet card photo + quick-action "
                      "taps on WA/TG with Stephanie",
    }


def treasury_integrator_bundle() -> dict[str, Any]:
    return {
        "quick_actions": [dict(a) for a in QUICK_ACTIONS],
        "deep_doors": [dict(a) for a in DEEP_DOORS],
        "plain_hints": list(PLAIN_HINTS),
        "themes": ["neon", "royal", "lagos_pop"],
        "fake_legs": True,
        "live_proof": "owed: wallet card photo + quick-action "
                      "taps on WA/TG with Stephanie",
    }
