"""Dashboard web surface for the Devon living floor (wave9).

Septorch has septorch.tech/dashboard; Devon had only the chat
card.  This is the web twin over the same real floor state:
citizen money/land/tier/benefits/owed/heat, district land map,
leaderboard, council pool, bridge queue, bot entitlement.
Design-first single page, no CDN, no external assets, every
value escaped.  Served three ways from one data model:
``render_dashboard_html`` (file/share), ``dashboard_wsgi``
(token-gated HTTP surface), and the .webdashboard command.
"""
from __future__ import annotations

import html
import time
from typing import Any
from urllib.parse import parse_qs

__all__ = ["dashboard_data", "render_dashboard_html",
           "dashboard_wsgi"]


def dashboard_data(floor: Any, tenant: str, member: str, *,
                   now: float | None = None,
                   state: dict[str, Any] | None = None
                   ) -> dict[str, Any]:
    now = time.time() if now is None else float(now)
    with floor._lock:  # same lock domain as dispatch
        if state is None:
            state = floor._load(tenant)
        player = floor._player(state, member)
        floor._ensure_plots(state, player, now)
        daily, monopoly = floor._plot_daily(player)
        benefits = floor._benefits(player)
        board = sorted(
            ({"member": name,
              "networth": floor._networth(p),
              "plots": len(p.get("plots") or [])}
             for name, p in state["players"].items()),
            key=lambda r: -r["networth"])[:10]
        districts: dict[str, dict[str, Any]] = {}
        for pl in player["plots"]:
            row = districts.setdefault(
                pl["district"],
                {"district": pl["district"],
                 "country": pl["country"], "plots": 0,
                 "structures": {}})
            row["plots"] += 1
            if pl.get("structure"):
                row["structures"][pl["structure"]] = \
                    row["structures"].get(pl["structure"],
                                          0) + 1
        entitlement = state.get("bot_entitlement") or {}
        return {
            "tenant": str(tenant), "member": str(member),
            "season": state.get("season", 3),
            "wallet": player["wallet"], "bank": player["bank"],
            "safe": player["safe"],
            "networth": floor._networth(player),
            "tier": benefits["tier"], "vip": benefits["vip"],
            "benefits": benefits,
            "plots": len(player["plots"]),
            "districts": sorted(districts.values(),
                                key=lambda r: -r["plots"]),
            "daily_rent_gross": int(daily),
            "monopoly_sets": monopoly,
            "property_tax_due": player["property_tax_due"],
            "fbi_fines": int(player.get("fbi_fines") or 0),
            "heat": int(player.get("heat") or 0),
            "job": player.get("job"),
            "location_state": player.get("location_state"),
            "home_state": player.get("home_state"),
            "council_pool": int(state.get("council_pool") or 0),
            "bridge_pending": len([
                r for r in state.get("bridge_queue", [])
                if r["status"] == "queued"]),
            "leaderboard": board,
            "bot_plan": entitlement.get("plan")
            if float(entitlement.get("expires_at") or 0) > now
            else None,
            "generated_at": now,
        }


def _n(value: Any) -> str:
    return f"₦{int(value or 0):,}"


def render_dashboard_html(data: dict[str, Any]) -> str:
    esc = html.escape
    benefits = data["benefits"]
    cards = [
        ("Wallet", _n(data["wallet"])),
        ("Bank vault", _n(data["bank"])),
        ("Safe", _n(data["safe"])),
        ("Net worth", _n(data["networth"])),
        ("Daily rent", _n(data["daily_rent_gross"]) + "/day"),
        ("Council pool", _n(data["council_pool"])),
    ]
    card_html = "".join(
        f'<section class="card"><span>{esc(label)}</span>'
        f"<strong>{esc(value)}</strong></section>"
        for label, value in cards)
    district_rows = "".join(
        f"<tr><td>{esc(d['district'])}</td>"
        f"<td>{esc(str(d['country']).title())}</td>"
        f"<td>{d['plots']}</td><td>"
        + esc(", ".join(f"{k}x{v}" for k, v in
                        sorted(d["structures"].items()))
              or "empty")
        + "</td></tr>"
        for d in data["districts"]) or \
        '<tr><td colspan="4">No land yet — .buyland ' \
        "nigeria 3 starts a Monopoly district</td></tr>"
    board_rows = "".join(
        f"<tr><td>{i + 1}</td><td>@{esc(r['member'])}</td>"
        f"<td>{_n(r['networth'])}</td><td>{r['plots']}</td></tr>"
        for i, r in enumerate(data["leaderboard"]))
    owed = data["property_tax_due"] + data["fbi_fines"]
    vip = " · 👑 VIP" if data["vip"] else ""
    plan = (f" · 🤖 Bot plan {esc(str(data['bot_plan']))}"
            if data.get("bot_plan") else "")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Devon Arena — @{esc(data['member'])}</title>
<style>
:root{{color-scheme:dark;--bg:#0b0f14;--panel:#131a22;
--line:#22303d;--text:#e8f0f2;--muted:#8fa6b3;--accent:#ffb020;
--accent2:#2dd4bf}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);
color:var(--text);font:16px/1.5 system-ui,sans-serif}}
main{{max-width:1080px;margin:0 auto;padding:28px 18px 48px}}
header{{display:flex;flex-wrap:wrap;gap:12px;align-items:end;
justify-content:space-between;border-bottom:1px solid var(--line);
padding-bottom:18px}}h1{{margin:0;font-size:34px;letter-spacing:-.02em}}
h1 b{{color:var(--accent)}}.sub{{color:var(--muted)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,
minmax(160px,1fr));gap:12px;margin:20px 0}}
.card{{background:var(--panel);border:1px solid var(--line);
border-radius:14px;padding:16px}}.card span{{color:var(--muted);
font-size:13px;text-transform:uppercase;letter-spacing:.08em}}
.card strong{{display:block;font-size:24px;margin-top:6px}}
.panel{{background:var(--panel);border:1px solid var(--line);
border-radius:14px;padding:18px;margin:14px 0}}
table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;
padding:8px 6px;border-bottom:1px solid var(--line)}}
th{{color:var(--muted);font-size:13px;text-transform:uppercase}}
.pill{{display:inline-block;border:1px solid var(--accent2);
color:var(--accent2);border-radius:999px;padding:2px 10px}}
footer{{color:var(--muted);font-size:13px;margin-top:24px}}
</style></head><body><main>
<header><div><h1>Devon <b>Arena</b></h1>
<div class="sub">Season {data['season']} · citizen dashboard</div></div>
<div><span class="pill">@{esc(data['member'])}</span>
<span class="pill">{esc(str(data['tier']))}{vip}</span></div></header>
<div class="grid">{card_html}</div>
<section class="panel"><h2>Benefits</h2>
<p>Daily +{benefits['daily_bonus_pct']}% · work
+{benefits['work_bonus_pct']}% · shop
-{benefits['shop_discount_pct']}% · rent
+{benefits['rent_bonus_pct']}%{plan}</p>
<p class="sub">{data['plots']} plot(s) · {data['monopoly_sets']}
Monopoly set(s) · heat {data['heat']}% · owed {_n(owed)}
· bridge queue {data['bridge_pending']} pending</p></section>
<section class="panel"><h2>Land map</h2><table>
<tr><th>District</th><th>Country</th><th>Plots</th>
<th>Structures</th></tr>{district_rows}</table></section>
<section class="panel"><h2>Leaderboard</h2><table>
<tr><th>#</th><th>Citizen</th><th>Net worth</th><th>Plots</th></tr>
{board_rows}</table></section>
<footer>Real floor state · generated
{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(data['generated_at']))}
· Powered by peacethefirst</footer>
</main></body></html>"""


def dashboard_wsgi(floor: Any, *, token: str = ""):
    """Token-gated WSGI app: GET /dashboard?tenant&member&token."""

    def app(environ, start_response):
        def reply(status: str, body: str):
            raw = body.encode()
            start_response(status, [
                ("Content-Type", "text/html; charset=utf-8"),
                ("Content-Length", str(len(raw)))])
            return [raw]

        if environ.get("PATH_INFO") != "/dashboard":
            return reply("404 Not Found",
                         "<h1>404</h1><p>/dashboard only</p>")
        query = parse_qs(environ.get("QUERY_STRING") or "")
        given = (query.get("token") or [""])[0]
        if token and given != token:
            return reply(
                "401 Unauthorized",
                "<h1>401</h1><p>dashboard token required — "
                "named refusal, no data leaked</p>")
        tenant = (query.get("tenant") or [""])[0]
        member = (query.get("member") or [""])[0]
        if not tenant or not member:
            return reply("400 Bad Request",
                         "<h1>400</h1><p>tenant + member "
                         "required</p>")
        data = dashboard_data(floor, tenant, member)
        return reply("200 OK", render_dashboard_html(data))

    return app
