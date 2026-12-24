"""Arena living day, composed + claimable (wave 39).

Wave 38 generated the world (festival month, chronicle, map)
and audited its design, and named what was owed: *ledger
payout of reward specs, festival/chronicle persistence across
restarts*.  This layer composes the world into one living day
a member actually opens, makes its reward claimable exactly
once through a persistent tenant-sealed ledger, routes a
journey across the generated map with a shortest-path proof,
and renders the day as a poster spec the design department
audits before anyone sees it.

* :func:`living_day_packet` -- today in this tenant's world:
  festival beat, generated event, chronicle entry of the day,
  district spotlight, theme, design score, claim spec.
  Same (tenant, day) -> same packet on every surface.
* :class:`ClaimLedger` -- exactly-once reward claims keyed
  (tenant, member, day), capped per day and per month pool,
  atomic JSON persistence (tmp + replace, never torn),
  corrupt state refuses by name instead of resetting to
  amnesia (which would double-pay).  A claim is a payout
  *spec* for the arena economy ledger; this module moves no
  money itself and says so in every packet.  Wave 40 binds
  the spec to the canonical economy (``tick_hooks``
  ``EconomyBinding.pay_claim``): the claim record is written
  first (``payout_status="pending"``), the economy award
  rides the deterministic ``arena:claim:<key>`` op id the
  ledger dedupes on, and only then is the claim marked
  ``paid`` — a crash anywhere replays into the same op id,
  never a second mint.
* :func:`generate_journey` -- a walk across the world map:
  Dijkstra shortest route home -> spotlight -> finale
  district by travel minutes, a generated beat per stop,
  total minutes + path proof in the packet.
* :func:`poster_packet` -- the design department's poster:
  type pairing, palette with computed contrast ratios
  (WCAG arithmetic, not vibes), layout spec, plain twin,
  alt text, and the audit verdict riding along.

Laws inherited: generated not preset, tenant-sealed, absence
never shamed (a missed day is a comeback door, not a broken
streak lecture), plain twin + alt text + buttons always,
rewards capped specs.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import os
import random
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Optional

from ..designux.identity import theme_for_day
from .festival import (design_audit, generate_festival_month,
                       generate_world_map, world_chronicle)
from .fun import MAX_REWARD_COINS
from .fun_deeper import type_pairing

__all__ = [
    "LIVING_DAY_COMMAND_INTENTS", "living_day_packet",
    "ClaimLedger", "generate_journey", "poster_packet",
    "contrast_ratio", "declared_living_day_commands",
]

LIVING_DAY_COMMAND_INTENTS: tuple[dict[str, Any], ...] = (
    {"name": "arena_today", "aliases": ["today"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Today in your living world, composed"},
    {"name": "arena_claim", "aliases": ["claim"],
     "args": "", "phase": "any", "menu": "home",
     "blurb": "Claim today's capped reward, exactly once"},
    {"name": "arena_journey", "aliases": ["journey"],
     "args": "[stops]", "phase": "any", "menu": "home",
     "blurb": "A routed journey across your world map"},
    {"name": "arena_poster", "aliases": ["poster"],
     "args": "[text]", "phase": "any", "menu": "home",
     "blurb": "Today's poster, design-audited"},
)


def declared_living_day_commands() -> list[dict[str, Any]]:
    return [dict(c) for c in LIVING_DAY_COMMAND_INTENTS]


def _tenant(tenant: str) -> str:
    return str(tenant or "default").strip() or "default"


def _rng(*parts: Any) -> random.Random:
    seed = hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()
    return random.Random(int(seed[:16], 16))


def _fp(*parts: Any) -> str:
    return hashlib.sha256(
        "\x1f".join(str(p) for p in parts).encode()).hexdigest()[:20]


_BUTTONS = [
    {"label": "🌅 Today", "action": "arena_today"},
    {"label": "🎁 Claim", "action": "arena_claim"},
    {"label": "🧭 Journey", "action": "arena_journey"},
    {"label": "🖼️ Poster", "action": "arena_poster"},
    {"label": "🏠 Arena home", "action": "arena_home"},
]

# ================================================================ today


def living_day_packet(tenant: str, *, day: date | None = None,
                      member: str = "") -> dict[str, Any]:
    """Today, composed from the generated world.

    Deterministic per (tenant, day): the festival beat, event,
    chronicle entry, spotlight district, theme and design
    score a member sees on WhatsApp are the ones they see on
    Telegram.  ``member`` only personalises the greeting line;
    the world itself is the tenant's, shared by the group.
    """
    tenant = _tenant(tenant)
    day = day or date.today()
    festival = generate_festival_month(
        tenant, year=day.year, month=day.month)
    today = festival["days"][day.day - 1]
    chronicle = world_chronicle(tenant, day=day)
    entry = chronicle["entries"][
        _rng("chronicle-day", tenant, day.isoformat()).randrange(
            len(chronicle["entries"]))]
    world_map = generate_world_map(tenant, day=day)
    spotlight = world_map["districts"][
        _rng("spotlight", tenant, day.isoformat()).randrange(
            len(world_map["districts"]))]
    theme = theme_for_day(tenant, day)
    audit = design_audit(tenant, day=day)
    reward = min(MAX_REWARD_COINS, int(today["reward_coins"]))
    lines = [
        f"🌅 {festival['name']} — {today['title']}",
        today["event"]["announcement"],
        f"📜 Year {entry['era_year']}: {entry['text']}",
        f"📍 Spotlight: {spotlight['name']} "
        f"({spotlight['kind']}, "
        f"{world_map['hops_from_home'][spotlight['id']]} hops "
        "from home)",
        f"🎁 Today's claim: {reward} coins (capped, once) — "
        "/arena_claim",
    ]
    if today["comeback_door"]:
        lines.append("🚪 Comeback door open: returning members "
                     "are celebrated, never lectured.")
    plain = "\n".join(lines)
    return {
        "tenant": tenant, "day": day.isoformat(),
        "member": str(member or ""),
        "festival_name": festival["name"],
        "beat": today["beat"], "title": today["title"],
        "theme": theme.theme, "season": theme.season,
        "event": today["event"], "chronicle_entry": entry,
        "spotlight": spotlight,
        "comeback_door": bool(today["comeback_door"]),
        "design_score": audit["score"],
        "design_ok": audit["ok"],
        "claim_spec": {
            "coins": reward, "cap": MAX_REWARD_COINS,
            "paid_by": "arena-ledger",
            "exactly_once_key": _fp("claim", tenant,
                                    day.isoformat()),
            "moves_money_here": False},
        "plain": plain, "plain_twin": plain,
        "alt_text": f"Living day {day.isoformat()} in "
                    f"{festival['name']}: {today['title']}",
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("living_day", tenant,
                           day.isoformat(), festival["name"]),
    }


# ================================================================ claims


class ClaimLedger:
    """Exactly-once, tenant-sealed, persistent claim ledger.

    State is one JSON document written atomically (tmp +
    ``os.replace``); a torn or corrupt file refuses by name
    on load instead of resetting -- a reset ledger would
    double-pay every claim it forgot.  ``path=None`` keeps
    the ledger in memory (tests, ephemeral surfaces) and the
    packet says ``persistent=False`` so nobody mistakes it
    for durable state.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._claims: dict[str, dict[str, Any]] = {}
        if self.path and self.path.exists():
            try:
                raw = json.loads(
                    self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(
                    f"claim ledger at {self.path} is corrupt "
                    f"({exc}); refusing to reset it and "
                    "double-pay forgotten claims") from exc
            if not isinstance(raw, dict) or not isinstance(
                    raw.get("claims"), dict):
                raise ValueError(
                    f"claim ledger at {self.path} has an "
                    "unknown shape; refusing to reset it")
            self._claims = dict(raw["claims"])

    @property
    def persistent(self) -> bool:
        return self.path is not None

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"claims": self._claims}, fh,
                          sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def claim(self, tenant: str, member: str, *,
              day: date | None = None) -> dict[str, Any]:
        """Claim today's reward spec for one member, once.

        Redelivery replays the original claim (``replayed``
        True, coins unchanged); another tenant's claims are
        invisible; the month pool cap is enforced across the
        tenant's claims so a big group cannot drain past the
        festival pool.
        """
        tenant = _tenant(tenant)
        member = str(member or "").strip()
        if not member:
            return {"ok": False, "reason": "needs_member",
                    "detail": "a claim needs a member id"}
        day = day or date.today()
        packet = living_day_packet(tenant, day=day,
                                   member=member)
        key = _fp("claim", tenant, member, day.isoformat())
        existing = self._claims.get(key)
        if existing is not None:
            return {"ok": True, "replayed": True,
                    "claim": dict(existing),
                    "persistent": self.persistent,
                    "plain": f"🎁 Already claimed today: "
                             f"{existing['coins']} coins "
                             f"({existing['title']})."}
        festival = generate_festival_month(
            tenant, year=day.year, month=day.month)
        month_claimed = sum(
            int(c["coins"]) for c in self._claims.values()
            if c["tenant"] == tenant
            and c["day"].startswith(
                f"{day.year:04d}-{day.month:02d}-"))
        coins = int(packet["claim_spec"]["coins"])
        if month_claimed + coins > festival["pool_cap"]:
            return {"ok": False, "reason": "month_pool_exhausted",
                    "detail": "the festival month pool cap is "
                              "reached; the comeback door "
                              "reopens next month",
                    "month_claimed": month_claimed,
                    "pool_cap": festival["pool_cap"]}
        rec = {"key": key, "tenant": tenant, "member": member,
               "day": day.isoformat(), "coins": coins,
               "title": packet["title"],
               "paid_by": "arena-ledger",
               "moves_money_here": False,
               "payout_status": "pending",
               "payout_op_id": f"arena:claim:{key}",
               "claimed_at": time.time()}
        self._claims[key] = rec
        self._save()
        return {"ok": True, "replayed": False, "claim": dict(rec),
                "persistent": self.persistent,
                "month_claimed": month_claimed + coins,
                "pool_cap": festival["pool_cap"],
                "plain": f"🎁 Claimed {coins} coins — "
                         f"{packet['title']} in "
                         f"{packet['festival_name']}."}

    def mark_payout(self, key: str, *, status: str,
                    balance_after: int | None = None,
                    reason: str = "") -> dict[str, Any]:
        """Record the economy payout verdict on one claim.

        ``paid`` is written only after the economy award
        returned its receipt; ``pending`` (earn cap, pseudo
        member) keeps the claim reserved and retryable with
        the same op id. Unknown keys refuse by name.
        """
        rec = self._claims.get(str(key or ""))
        if rec is None:
            return {"ok": False, "reason": "unknown_claim",
                    "detail": f"no claim {key!r} in this ledger"}
        if status not in ("paid", "pending"):
            return {"ok": False, "reason": "bad_payout_status",
                    "detail": "status is paid or pending"}
        rec["payout_status"] = status
        rec.setdefault("payout_op_id",
                       f"arena:claim:{rec['key']}")
        if balance_after is not None:
            rec["balance_after"] = int(balance_after)
        if reason:
            rec["payout_reason"] = str(reason)[:200]
        if status == "paid":
            rec["paid_at"] = time.time()
            rec.pop("payout_reason", None)
        self._save()
        return {"ok": True, "claim": dict(rec),
                "persistent": self.persistent}

    def pending_payouts(self, tenant: str = ""
                        ) -> list[dict[str, Any]]:
        """Claims reserved but not yet paid (retry surface)."""
        rows = [dict(c) for c in self._claims.values()
                if c.get("payout_status", "pending") != "paid"
                and (not tenant or c["tenant"] == _tenant(tenant))]
        rows.sort(key=lambda c: (c["day"], c["member"]))
        return rows

    def member_history(self, tenant: str, member: str
                       ) -> dict[str, Any]:
        tenant = _tenant(tenant)
        rows = [dict(c) for c in self._claims.values()
                if c["tenant"] == tenant
                and c["member"] == str(member or "").strip()]
        rows.sort(key=lambda c: c["day"])
        return {"ok": True, "tenant": tenant, "member": member,
                "claims": rows,
                "total_coins": sum(int(c["coins"])
                                   for c in rows),
                "paid_coins": sum(
                    int(c["coins"]) for c in rows
                    if c.get("payout_status") == "paid"),
                "pending_coins": sum(
                    int(c["coins"]) for c in rows
                    if c.get("payout_status", "pending")
                    != "paid"),
                "persistent": self.persistent}


# ================================================================ journey

_JOURNEY_BEATS = (
    "a street performer trades a riddle for directions",
    "the market bell rings and every stall offers a taste",
    "a mural here changes with the season; today it glows",
    "an old route-marker points somewhere that is not on "
    "any map",
    "buskers are rehearsing tomorrow's festival opener",
    "a noticeboard carries one kind note with no signature",
    "the garden gate is open and somebody left lemonade",
    "a storyteller is mid-tale; the crowd makes room",
)


def _shortest(world_map: dict[str, Any], start: str,
              goal: str) -> tuple[list[str], int]:
    adjacency: dict[str, list[tuple[str, int]]] = {}
    for edge in world_map["routes"]:
        adjacency.setdefault(edge["from"], []).append(
            (edge["to"], int(edge["minutes"])))
        adjacency.setdefault(edge["to"], []).append(
            (edge["from"], int(edge["minutes"])))
    dist = {start: 0}
    prev: dict[str, str] = {}
    heap: list[tuple[int, str]] = [(0, start)]
    while heap:
        cost, node = heapq.heappop(heap)
        if cost > dist.get(node, 1 << 60):
            continue
        if node == goal:
            break
        for nxt, minutes in adjacency.get(node, []):
            new = cost + minutes
            if new < dist.get(nxt, 1 << 60):
                dist[nxt] = new
                prev[nxt] = node
                heapq.heappush(heap, (new, nxt))
    if goal not in dist:
        return [], -1
    path = [goal]
    while path[-1] != start:
        path.append(prev[path[-1]])
    path.reverse()
    return path, dist[goal]


def generate_journey(tenant: str, *, day: date | None = None,
                     stops: int = 3) -> dict[str, Any]:
    """A routed walk: home -> generated stops -> finale.

    Every leg is the Dijkstra-shortest route on the generated
    map (proof in the packet: leg paths + minutes), stops are
    seeded by (tenant, day) so the group walks the same
    journey, and each stop carries a generated beat.
    """
    tenant = _tenant(tenant)
    day = day or date.today()
    stops = max(1, min(int(stops), 6))
    world_map = generate_world_map(tenant, day=day)
    districts = {d["id"]: d for d in world_map["districts"]}
    rng = _rng("journey", tenant, day.isoformat())
    candidates = [d["id"] for d in world_map["districts"]
                  if not d["home"]]
    rng.shuffle(candidates)
    chosen = candidates[:stops]
    waypoints = ["d0", *chosen, "d0"]
    legs: list[dict[str, Any]] = []
    total = 0
    for a, b in zip(waypoints, waypoints[1:]):
        path, minutes = _shortest(world_map, a, b)
        legs.append({"from": a, "to": b, "path": path,
                     "minutes": minutes,
                     "shortest_proven": minutes >= 0})
        total += max(0, minutes)
    stop_rows = [{
        "district": districts[d_id],
        "beat": _JOURNEY_BEATS[rng.randrange(len(_JOURNEY_BEATS))],
    } for d_id in chosen]
    lines = [f"🧭 Journey — {total} minutes, {stops} stops"]
    lines += [f"• {row['district']['name']}: {row['beat']}"
              for row in stop_rows]
    lines.append("Home again before the finale bell.")
    plain = "\n".join(lines)
    return {
        "tenant": tenant, "day": day.isoformat(),
        "stops": stop_rows, "legs": legs,
        "total_minutes": total,
        "all_legs_shortest": all(
            leg["shortest_proven"] for leg in legs),
        "plain": plain, "plain_twin": plain,
        "alt_text": f"Journey of {stops} stops, "
                    f"{total} minutes",
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("journey", tenant, day.isoformat(),
                           stops),
    }


# ================================================================ poster


def _luminance(hex_color: str) -> float:
    raw = str(hex_color or "").lstrip("#")
    if len(raw) != 6:
        raise ValueError(f"expected #rrggbb, got {hex_color!r}")
    channels = [int(raw[i:i + 2], 16) / 255.0
                for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928
              else ((c + 0.055) / 1.055) ** 2.4
              for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] \
        + 0.0722 * linear[2]


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG contrast ratio, arithmetic not vibes."""
    a, b = _luminance(foreground), _luminance(background)
    hi, lo = max(a, b), min(a, b)
    return round((hi + 0.05) / (lo + 0.05), 2)


def poster_packet(tenant: str, *, text: str = "The Arena",
                  day: date | None = None) -> dict[str, Any]:
    """Today's poster as a design spec, audited.

    Palette comes from the tenant's theme identity; every
    text/background pair carries its computed contrast ratio
    and a pass/fail against WCAG AA (4.5 body, 3.0 display).
    A poster that fails contrast says so in the packet --
    the design department does not ship unreadable beauty.
    """
    tenant = _tenant(tenant)
    day = day or date.today()
    headline = str(text or "The Arena").strip()[:80] \
        or "The Arena"
    theme = theme_for_day(tenant, day)
    palette = theme.identity.palette
    pairing = type_pairing(tenant, headline, day=day)
    packet = living_day_packet(tenant, day=day)
    pairs = [
        {"role": "body", "fg": palette.ink,
         "bg": palette.background,
         "ratio": contrast_ratio(palette.ink,
                                 palette.background),
         "aa_min": 4.5},
        {"role": "muted", "fg": palette.muted,
         "bg": palette.background,
         "ratio": contrast_ratio(palette.muted,
                                 palette.background),
         "aa_min": 4.5},
        {"role": "accent", "fg": palette.accent_ink,
         "bg": palette.accent,
         "ratio": contrast_ratio(palette.accent_ink,
                                 palette.accent),
         "aa_min": 3.0},
        {"role": "surface", "fg": palette.ink,
         "bg": palette.surface,
         "ratio": contrast_ratio(palette.ink, palette.surface),
         "aa_min": 4.5},
    ]
    for pair in pairs:
        pair["aa_pass"] = pair["ratio"] >= pair["aa_min"]
    audit = design_audit(tenant, text=headline, day=day)
    plain = (f"🖼️ {headline} — {packet['festival_name']}, "
             f"{packet['title']} ({theme.theme}/{theme.season})")
    return {
        "tenant": tenant, "day": day.isoformat(),
        "headline": headline,
        "heading_styled": pairing["heading"]["styled"],
        "theme": theme.theme, "season": theme.season,
        "motif": theme.identity.motif,
        "divider": theme.identity.divider,
        "palette": {
            "background": palette.background,
            "surface": palette.surface, "ink": palette.ink,
            "accent": palette.accent,
            "accent_ink": palette.accent_ink,
            "muted": palette.muted},
        "contrast": pairs,
        "contrast_ok": all(p["aa_pass"] for p in pairs),
        "layout": {
            "canvas": "1080x1350", "margin_px": 72,
            "heading_role": pairing["heading"]["role"],
            "body_role": pairing["body"]["role"],
            "accent_role": pairing["accent"]["role"],
            "numeric_role": pairing["numeric"]["role"],
            "safe_area": "text inside margin; motif in "
                         "divider band only"},
        "pairing_verdict": pairing["verdict"],
        "design_score": audit["score"],
        "design_ok": audit["ok"],
        "plain": plain, "plain_twin": headline,
        "alt_text": f"Poster: {headline}, "
                    f"{packet['festival_name']}",
        "buttons": [dict(b) for b in _BUTTONS],
        "fingerprint": _fp("poster", tenant, day.isoformat(),
                           headline),
    }
