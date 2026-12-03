"""Gameplay analysis chart — the FPS end screen for ``/game analysis``.

The text analysis (``build_analysis``) is the record; this module
plots it. A single PNG rendered from a self-contained HTML page
whose chart is drawn with vanilla JS canvas (no external libraries,
no network — the page draws synchronously on parse) and captured
through the repo's headless-Chromium path (``HtmlFrameSession``) —
never matplotlib, per the owner's standing rule that charts move to
JS canvas, not Python PNGs.

Every plotted element traces to a record the analysis already
reads: the profile ledger, ``game_stats``, the finished arena room
rows (last 30 days), and the skill/combo usage those rows carry.
Nothing is invented: a panel with no record behind it renders its
honest absence, and a player with fewer than 3 decisive fights has
no named play style yet — the panel says so instead of guessing.

Pure data + render — never raises: any failure returns
``{\"ok\": False, \"reason\": ...}`` and the caller falls back to the
text-only analysis, byte-identical.
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

from .engine_failures import record_failure

__all__ = [
    "CHART_HEIGHT",
    "CHART_WIDTH",
    "MEDIA_PLATFORMS",
    "chart_headline",
    "collect_chart_data",
    "derive_play_style",
    "render_analysis_chart",
    "render_chart_html",
]

#: the chart's native size — an FPS post-match end screen, not a
#: thumbnail. The capture renders natively at this size.
CHART_WIDTH = 1200
CHART_HEIGHT = 900

#: platforms whose adapters carry a photo + caption + buttons
#: (the menu banner's set — the chart rides the same media head).
MEDIA_PLATFORMS = frozenset(
    {"telegram-bot", "telegram-personal", "whatsapp"})

#: decisive fights needed before a play style earns a name — fewer
#: than this and the style panel says so honestly.
_STYLE_MIN_FIGHTS = 3


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def collect_chart_data(db: Any, player_key: str,
                       display_name: str = "") -> dict[str, Any] | None:
    """The analysis's numbers, structured for the chart.

    The same three reads ``build_analysis`` makes (profile ledger,
    ``game_stats``, finished arena rooms + usage) — so the chart can
    never disagree with the text. None when there is no career to
    plot: a player with no finished games gets no chart, only the
    text's honest "no finished games on record yet".
    """
    try:
        from .achievements import get_game_stats
        from .analysis import _arena_fights, collect_usage
        from .players import PlayerStore
        from .progression import level_for_xp
    except Exception:  # noqa: BLE001 - no records, no chart
        return None
    try:
        prof = PlayerStore(db).get(player_key) if db is not None else None
    except Exception:  # noqa: BLE001
        prof = None
    if prof is None or int(getattr(prof, "games_played", 0) or 0) <= 0:
        return None
    try:
        per_game = get_game_stats(db, player_key) if db is not None else []
    except Exception:  # noqa: BLE001
        per_game = []
    try:
        fights = _arena_fights(db, player_key)
    except Exception:  # noqa: BLE001
        fights = []
    try:
        skill_tot, combo_tot, n_tracked = collect_usage(
            db, player_key, fights=fights)
    except Exception:  # noqa: BLE001
        skill_tot, combo_tot, n_tracked = {}, {}, 0

    games = int(prof.games_played or 0)
    wins = int(prof.wins or 0)
    losses = int(prof.losses or 0)
    draws = int(prof.draws or 0)
    decisive = [f for f in fights if f["won"] is not None]
    n = len(decisive) or 1
    fw = sum(1 for f in decisive if f["won"] is True)
    fl = len(decisive) - fw
    total_skill_uses = sum(_safe_int(c) for c in skill_tot.values())
    total_combo_uses = sum(_safe_int(c) for c in combo_tot.values())

    try:
        from .skills import SKILL_CATALOG
        top_skills = []
        for slug, c in sorted(
                skill_tot.items(), key=lambda kv: -kv[1])[:3]:
            sdef = SKILL_CATALOG.get(slug)
            top_skills.append({
                "name": sdef.name if sdef else slug,
                "uses": _safe_int(c),
            })
    except Exception:  # noqa: BLE001
        top_skills = [{"name": str(s), "uses": _safe_int(c)}
                      for s, c in sorted(
                          skill_tot.items(), key=lambda kv: -kv[1])[:3]]
    top_combos = [{"name": str(name), "uses": _safe_int(c)}
                  for name, c in sorted(
                      combo_tot.items(), key=lambda kv: -kv[1])[:3]]

    # recent form, chronological (oldest first) so the line reads
    # left-to-right like a match history, not newest-first like
    # the text's list.
    form = [{
        "won": bool(f["won"]),
        "dealt": _safe_int(f["dmg_dealt"]),
        "taken": _safe_int(f["dmg_taken"]),
        "turns": _safe_int(f["turns"]),
        "house": str(f["house_name"] or "the house"),
    } for f in decisive[:8]][::-1]

    return {
        "name": (display_name or "").strip() or player_key,
        "level": level_for_xp(int(getattr(prof, "xp", 0) or 0)),
        "xp": int(getattr(prof, "xp", 0) or 0),
        "career": {
            "games": games,
            "wins": wins,
            "losses": losses,
            "draws": draws,
            "win_pct": round(100 * wins / games) if games else 0,
            "streak": int(prof.streak or 0),
            "best_streak": int(prof.best_streak or 0),
        },
        "per_game": [{
            "game": str(g.get("game") or "?"),
            "played": _safe_int(g.get("played")),
            "won": _safe_int(g.get("won")),
            "win_rate": round(100 * _safe_int(g.get("won"))
                              / max(1, _safe_int(g.get("played")))),
            "best_score": _safe_int(g.get("best_score")),
        } for g in (per_game or [])],
        "arena": {
            "decisive": len(decisive),
            "abandoned": len(fights) - len(decisive),
            "wins": fw,
            "losses": fl,
            "avg_dealt": sum(f["dmg_dealt"] for f in decisive) // n,
            "avg_taken": sum(f["dmg_taken"] for f in decisive) // n,
            "avg_turns": sum(f["turns"] for f in decisive) // n,
            "dual_casts": sum(f["dual_casts"] for f in decisive),
            "dodges_you": sum(f["dodges_you"] for f in decisive),
            "dodges_house": sum(f["dodges_house"] for f in decisive),
            "potions": sum(f["potions_used"] for f in decisive),
            "flawless": sum(1 for f in decisive
                            if f["won"] is True and f["dmg_taken"] == 0),
            "brutal": sum(1 for f in decisive if f["brutal"]),
            "comeback": sum(
                1 for f in decisive
                if f["won"] is True and f["lowest_hp"] is not None
                and _safe_int(f["lowest_hp"])
                <= max(1, f["max_hp"] // 5)),
        },
        "usage": {
            "tracked": n_tracked,
            "total_skill_uses": total_skill_uses,
            "total_combo_uses": total_combo_uses,
            "top_skills": top_skills,
            "top_combos": top_combos,
        },
        "form": form,
    }


def derive_play_style(data: dict[str, Any]) -> dict[str, Any]:
    """Name the player's play style from the measured pattern.

    Five axes, each 0..1 with the rule stated beside it — the name
    comes from whichever axis dominates, and the evidence line
    carries the real numbers behind it. Fewer than 3 decisive
    fights earns no name: the style is still forming, and the
    panel says so instead of guessing one.
    """
    arena = data.get("arena") or {}
    n = int(arena.get("decisive") or 0)
    if n < _STYLE_MIN_FIGHTS:
        return {
            "name": "",
            "evidence": (f"still forming — {n} decisive "
                         f"{'fight' if n == 1 else 'fights'}; "
                         "a style needs 3+"),
            "axes": {},
        }
    avg_dealt = int(arena.get("avg_dealt") or 0)
    avg_taken = int(arena.get("avg_taken") or 0)
    avg_turns = int(arena.get("avg_turns") or 0)
    duals = int(arena.get("dual_casts") or 0)
    dodges = int(arena.get("dodges_you") or 0)
    usage = data.get("usage") or {}
    tracked = int(usage.get("tracked") or 0)
    skill_uses = int(usage.get("total_skill_uses") or 0)
    clutch_n = (int(arena.get("flawless") or 0)
                + int(arena.get("brutal") or 0)
                + int(arena.get("comeback") or 0))

    # aggression: damage out vs damage in (1.0 at 2:1), lifted by
    # dual-cast rate — a dual-cast finisher fights aggressively
    # even when the raw ratio is even.
    ratio = avg_dealt / max(1, avg_taken)
    aggression = _clamp01(0.7 * ((ratio - 0.5) / 1.5)
                          + 0.3 * min(1.0, (duals / n) / 2.0))
    # patience: long fights (6 turns is quick, 15+ is a grind).
    patience = _clamp01((avg_turns - 6) / 9.0)
    # skill reliance: skill uses per tracked fight (3+ is a
    # skill-first fighter); untracked fights count as no evidence.
    skill = _clamp01((skill_uses / max(1, tracked)) / 3.0) \
        if tracked else 0.0
    # defense: dodges per fight (1+ is a dodger).
    defense = _clamp01(dodges / n)
    # clutch: share of decisive fights won flawless, brutal, or
    # from under a fifth of max HP (30% is a clutch fighter).
    clutch = _clamp01((clutch_n / n) / 0.3)

    axes = {
        "aggression": round(aggression, 2),
        "patience": round(patience, 2),
        "skill": round(skill, 2),
        "defense": round(defense, 2),
        "clutch": round(clutch, 2),
    }
    evidence = (f"{avg_dealt} dmg dealt vs {avg_taken} taken / fight · "
                f"{avg_turns} turns / fight · "
                f"{duals / n:.1f} dual-casts / fight")
    if skill >= 0.7 and aggression >= 0.7:
        name = "Blitz Caster"
    elif aggression >= 0.7 and skill < 0.4:
        name = "Brawler"
    elif patience >= 0.7 and defense >= 0.6:
        name = "Patient Duelist"
    elif patience >= 0.7:
        name = "Grinder"
    elif clutch >= 0.6:
        name = "Clutch Finisher"
    elif aggression <= 0.3 and defense >= 0.6:
        name = "Guardian"
    else:
        name = "All-Rounder"
    return {"name": name, "evidence": evidence, "axes": axes}


def chart_headline(data: dict[str, Any],
                   style: dict[str, Any] | None = None) -> str:
    """The chart's one-line caption: name, record, style.

    Short by design — it rides as the photo caption when the full
    analysis text cannot (Telegram caps photo captions at 1024).
    """
    career = data.get("career") or {}
    style = style if style is not None else derive_play_style(data)
    name = str(data.get("name") or "")
    record = (f"{career.get('wins', 0)}W {career.get('losses', 0)}L "
              f"· {career.get('win_pct', 0)}%")
    if style.get("name"):
        return f"📊 GAME ANALYSIS — {name} · {record} · {style['name']}"
    return f"📊 GAME ANALYSIS — {name} · {record}"


def render_chart_html(data: dict[str, Any],
                      style: dict[str, Any] | None = None) -> str:
    """The end-screen page: one self-contained HTML document.

    Vanilla JS canvas only — no external libraries, no network, no
    webfonts (the container's system font stack, so the render is
    identical on any box). The script draws synchronously at parse
    time, so the capture needs no wait and no seek hook.
    """
    style = style if style is not None else derive_play_style(data)
    payload = {"data": data, "style": style}
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;background:#0e1420;width:{CHART_WIDTH}px;height:{CHART_HEIGHT}px}}
canvas{{display:block}}
</style></head><body><canvas id="c" width="{CHART_WIDTH}" height="{CHART_HEIGHT}"></canvas>
<script>
const P = {blob};
const cv = document.getElementById('c');
const x = cv.getContext('2d');
const W = {CHART_WIDTH}, H = {CHART_HEIGHT};
const FONT = "'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
function panel(px, py, pw, ph, title) {{
  x.fillStyle = '#16202e'; x.fillRect(px, py, pw, ph);
  x.strokeStyle = '#26344a'; x.lineWidth = 2; x.strokeRect(px, py, pw, ph);
  x.fillStyle = '#8fa3bd'; x.font = 'bold 20px ' + FONT;
  x.fillText(title, px + 24, py + 34);
}}
function bar(px, py, pw, frac, color, label, value) {{
  x.fillStyle = '#8fa3bd'; x.font = '20px ' + FONT;
  x.fillText(label, px, py + 22);
  x.fillStyle = '#ffffff'; x.font = 'bold 20px ' + FONT;
  x.textAlign = 'right'; x.fillText(value, px + pw, py + 22); x.textAlign = 'left';
  x.fillStyle = '#0b111c'; x.fillRect(px, py + 32, pw, 16);
  x.fillStyle = color; x.fillRect(px, py + 32, Math.max(4, pw * Math.min(1, frac)), 16);
}}
const d = P.data, s = P.style, c = d.career, a = d.arena, u = d.usage;
// header band
x.fillStyle = '#0b111c'; x.fillRect(0, 0, W, 132);
x.fillStyle = '#e8c15a'; x.font = 'bold 26px ' + FONT;
x.fillText('GAME ANALYSIS', 40, 48);
x.fillStyle = '#ffffff'; x.font = 'bold 40px ' + FONT;
x.fillText(d.name, 40, 96);
x.fillStyle = '#8fa3bd'; x.font = '22px ' + FONT;
x.textAlign = 'right';
x.fillText('Lvl ' + d.level + '  ·  ' + c.wins + 'W ' + c.losses + 'L ' + c.draws + 'D  ·  ' + c.win_pct + '%', W - 40, 52);
x.fillStyle = '#e8c15a'; x.font = 'bold 30px ' + FONT;
x.fillText(s.name ? ('PLAY STYLE: ' + s.name) : 'PLAY STYLE: STILL FORMING', W - 40, 96);
x.textAlign = 'left';
x.fillStyle = '#8fa3bd'; x.font = '18px ' + FONT;
x.fillText(s.evidence, 40, 122);
// fight style panel
panel(40, 156, 540, 300, 'FIGHT STYLE');
if (Object.keys(s.axes).length) {{
  const rows = [['Aggression', s.axes.aggression, '#ff5a5a'],
    ['Patience', s.axes.patience, '#3fa7ff'],
    ['Skill reliance', s.axes.skill, '#e8c15a'],
    ['Defense', s.axes.defense, '#58d68d'],
    ['Clutch', s.axes.clutch, '#c77dff']];
  rows.forEach((r, i) => bar(64, 206 + i * 48, 492, r[1], r[2], r[0], Math.round(r[1] * 100) + '%'));
}} else {{
  x.fillStyle = '#ffffff'; x.font = '22px ' + FONT;
  x.fillText('No style yet — fight 3+ decisive arena', 64, 230);
  x.fillText('fights and the pattern names itself.', 64, 262);
}}
// per-game panel
panel(620, 156, 540, 300, 'PER GAME');
if (d.per_game.length) {{
  const top = Math.max.apply(null, d.per_game.map(g => g.played));
  d.per_game.slice(0, 5).forEach((g, i) =>
    bar(644, 206 + i * 48, 492, g.played / Math.max(1, top), '#3fa7ff',
      g.game, g.won + 'W / ' + g.played + ' · ' + g.win_rate + '%'));
}} else {{
  x.fillStyle = '#ffffff'; x.font = '22px ' + FONT;
  x.fillText('No per-game record yet.', 644, 230);
}}
// recent form panel
panel(40, 480, 540, 268, 'RECENT FORM — DAMAGE DEALT');
if (d.form.length) {{
  const pts = d.form, maxD = Math.max.apply(null, pts.map(p => p.dealt).concat([1]));
  const ox = 64, oy = 700, ow = 492, oh = 120;
  x.strokeStyle = '#26344a'; x.lineWidth = 1;
  [0, 1, 2].forEach(i => {{ const gy = oy - (oh * i / 2); x.beginPath(); x.moveTo(ox, gy); x.lineTo(ox + ow, gy); x.stroke(); }});
  x.strokeStyle = '#e8c15a'; x.lineWidth = 3; x.beginPath();
  pts.forEach((p, i) => {{ const px = ox + (ow * i / Math.max(1, pts.length - 1)); const py = oy - (oh * p.dealt / maxD); i ? x.lineTo(px, py) : x.moveTo(px, py); }});
  x.stroke();
  pts.forEach((p, i) => {{ const px = ox + (ow * i / Math.max(1, pts.length - 1)); const py = oy - (oh * p.dealt / maxD);
    x.fillStyle = p.won ? '#58d68d' : '#ff5a5a'; x.beginPath(); x.arc(px, py, 8, 0, 7); x.fill();
    x.fillStyle = '#ffffff'; x.font = 'bold 14px ' + FONT; x.textAlign = 'center';
    x.fillText(p.won ? 'W' : 'L', px, py + 5); x.textAlign = 'left'; }});
  x.fillStyle = '#8fa3bd'; x.font = '18px ' + FONT;
  x.fillText('oldest → newest · ' + pts.length + ' fights', 64, 732);
}} else {{
  x.fillStyle = '#ffffff'; x.font = '22px ' + FONT;
  x.fillText('No finished arena fights in the last 30 days.', 64, 560);
}}
// most used panel
panel(620, 480, 540, 268, 'MOST USED');
{{
  let y = 530;
  if (u.top_skills.length) {{
    u.top_skills.forEach(sk => {{ bar(644, y, 492, sk.uses / Math.max(1, u.top_skills[0].uses), '#e8c15a', '🥋 ' + sk.name, sk.uses + '×'); y += 48; }});
  }}
  if (u.top_combos.length) {{
    u.top_combos.forEach(cb => {{ bar(644, y, 492, cb.uses / Math.max(1, u.top_combos[0].uses), '#c77dff', '⚡ ' + cb.name, cb.uses + '×'); y += 48; }});
  }}
  if (!u.top_skills.length && !u.top_combos.length) {{
    x.fillStyle = '#ffffff'; x.font = '22px ' + FONT;
    x.fillText('Skill + combo usage is tracked from this', 644, 560);
    x.fillText('build on — fight more and it fills in.', 644, 592);
  }}
}}
// stat strip
const stats = [['Fights', a.decisive], ['Arena W/L', a.wins + '-' + a.losses],
  ['Avg dealt', a.avg_dealt], ['Avg taken', a.avg_taken], ['Avg turns', a.avg_turns],
  ['Dual-casts', a.dual_casts], ['Dodges', a.dodges_you], ['Potions', a.potions],
  ['Flawless', a.flawless], ['Brutal', a.brutal], ['Comebacks', a.comeback]];
x.fillStyle = '#0b111c'; x.fillRect(40, 772, 1120, 84);
stats.forEach((st, i) => {{ const cx = 40 + i * (1120 / 11);
  x.fillStyle = '#8fa3bd'; x.font = '15px ' + FONT; x.textAlign = 'center';
  x.fillText(st[0], cx + (1120 / 22), 800);
  x.fillStyle = '#ffffff'; x.font = 'bold 24px ' + FONT;
  x.fillText(String(st[1]), cx + (1120 / 22), 832); x.textAlign = 'left'; }});
x.fillStyle = '#5c6b80'; x.font = '16px ' + FONT;
x.fillText('Arena pattern: last 30 days · ' + a.decisive + ' decisive fights' + (a.abandoned ? ' · ' + a.abandoned + ' abandoned' : '') + ' · career totals are permanent', 40, 884);
</script></body></html>"""


def render_analysis_chart(db: Any, player_key: str,
                          display_name: str = "",
                          *, out_path: str | Path,
                          browser_session_factory: Any = None,
                          ) -> dict[str, Any]:
    """Render the chart PNG for one player.

    ``out_path`` is the caller's file (the data home's
    ``games/analysis_charts/`` dir in production). ``browser_session_factory``
    is the injectable service seam (tests pass a fake session; production
    uses the real headless Chromium). Never raises — any failure
    returns ``{\"ok\": False, \"reason\": ...}`` so the caller falls
    back to the text-only analysis.
    """
    out = Path(out_path)
    try:
        data = collect_chart_data(db, player_key, display_name)
        if data is None:
            return {"ok": False, "reason": "no games on record"}
        style = derive_play_style(data)
        html = render_chart_html(data, style)
        from ..media.videogen.codegen import (
            DEFAULT_SEEK_JS,
            HtmlFrameSession,
        )

        if browser_session_factory is not None:
            svc = browser_session_factory()
            own_service = False
        else:
            from ..browser.service import BrowserService
            svc = BrowserService()
            own_service = True
        try:
            with HtmlFrameSession(svc, size=(CHART_WIDTH, CHART_HEIGHT),
                                  workdir=str(out.parent)) as session:
                img = session.frame(html, DEFAULT_SEEK_JS, 0.0,
                                    CHART_WIDTH, CHART_HEIGHT)
        finally:
            if own_service:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    svc.shutdown()
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out)
        return {
            "ok": True,
            "path": str(out),
            "width": int(img.size[0]),
            "height": int(img.size[1]),
            "style": style,
            "headline": chart_headline(data, style),
            "panels": ["fight style", "per game", "recent form",
                       "most used", "stat strip"],
        }
    except Exception as exc:  # noqa: BLE001 - a failed chart never kills the reply
        record_failure("games.analysis_chart.render", exc)
        return {"ok": False, "reason": str(exc)}
