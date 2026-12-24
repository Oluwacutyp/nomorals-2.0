#!/usr/bin/env python3
"""Themes/design live-proof probe: dry-run by default.

Wave 34 preparation for the wave-33 debt: Neon Empire / Royal
Ledger / Lagos Pop (rotating — Stephanie's pick) proven live —
fonts, cards, buttons render/tap on WhatsApp + Telegram, and a
rotation changeover.  Three modes, in rising order of claim:

* **Default: dry-run plan.**  Prints exactly what ``--live`` would
  send, where, which env names it would read (names only), what
  Stephanie taps, and what a pass unlocks.  Opens no socket, reads
  no credential.
* **``--fake``: local shape proof.**  Renders every theme x
  platform cell and drives sends/taps through the fake transport
  (``nomorals/designux/live_proof.py``).  Proves fonts/cards/
  buttons/WCAG/rotation *shape* and exactly-once tap binding.
  Sends nothing, mints nothing, and says so: ``fake=True,
  live=False``.  This is preparation, never live proof.
* **``--live``: the real run.**  One POST to the deployment's
  ``/probe/themes-design`` endpoint (``LIVE_PROOF_THEMES_PROBE_URL``
  + dedicated ``LIVE_PROOF_THEMES_BEARER``, read only here, sent
  only as the auth header, never printed).  The deployment sends
  one themed card per cell to its env-configured WhatsApp/Telegram
  destinations and waits for Stephanie's tap on each; this script
  re-checks every ack field itself — a fake ack, a numbered-text
  fallback render, a missing tap, a duplicate dispatch, or a
  rotation that does not cover all three families mints **no**
  record and exits non-zero.  An unconfigured deployment answers
  503 naming the missing env; that is the honest verdict, not a
  failure to work around.  On a full pass, one ``surface`` probe
  record per platform is minted (evidence hashed, never raw) and
  optionally merged into ``--out records.json`` for the ladder.

Checklist with expected renders per family and failure remedies:
``docs/WAVE34_THEMES_LIVE_PROOF.md``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from nomorals.capability_ladder.live_proof import (  # noqa: E402
    make_probe_record,
)
from nomorals.designux.identity import THEME_NAMES  # noqa: E402
from nomorals.designux.live_proof import (  # noqa: E402
    THEME_PROBE_PLATFORMS,
    build_theme_probe_packet,
    run_fake_theme_probe,
)

EXIT_OK = 0
EXIT_NOT_VERIFIED = 2

PLAN = """\
DRY-RUN plan: themes-design (nothing sent, no credentials read)
  where it runs : triggered from the Devon deployment; Stephanie
                  watches WhatsApp + Telegram and taps each card
                  on her phone
  what it proves: Neon Empire / Royal Ledger / Lagos Pop rotating
                  themes render live -- fonts, cards (text/SVG/alt),
                  native buttons -- and each tap dispatches
                  exactly once, on both platforms
  steps --live would take:
    1. POST {probe: themes-design, themes: [neon, royal,
       lagos_pop], platforms: [whatsapp, telegram]} to the
       deployment probe endpoint (bearer from env, live only).
    2. Deployment sends one themed card per theme x platform cell
       (6 cards) to its env-configured destinations -- the body
       can never name a chat or member.
    3. Stephanie checks each card against the checklist (motif,
       fonts, palette, divider) and taps "Keep theme" on each.
    4. Require ack: live=true, fake=false, cells 6/6, fonts/
       cards/buttons/WCAG/rotation ok, sent=6, render=native on
       both platforms with named routes, taps=6,
       duplicate_dispatches=0, rotation covering all three
       families, block_repeats=0, next changeover named.
    5. A fake ack or a numbered-text fallback mints nothing:
       shape proof and fallback proof are not live proof.
  traffic       : one POST to the deployment probe endpoint, which
                  sends exactly six themed cards (3 themes x
                  WhatsApp/Telegram) and waits for six taps
  env required  : LIVE_PROOF_THEMES_PROBE_URL,
                  LIVE_PROOF_THEMES_BEARER  [names only; values
                  are read only under --live]
  env optional  : LIVE_PROOF_THEMES_ACCOUNT_LABEL (default:
                  devon-themes-design)
  deployment env: NM_PROBE_THEMES_TENANT,
                  NM_PROBE_THEMES_WHATSAPP_CHAT,
                  NM_PROBE_THEMES_TELEGRAM_CHAT,
                  NM_PROBE_THEMES_MEMBER (+ live sender/tap seams);
                  missing any -> endpoint answers honest 503
                  naming it, nothing sent
  unlocks       : surface proof for whatsapp + telegram (fresh
                  6h); the rotating-themes live claim itself
  if it fails   : 503: deployment unconfigured -- set the env /
                  bind the seams there, never paste secrets in
                  chat. render=numbered: that WA route degraded;
                  fix the route, do not claim buttons. Card fonts
                  look plain: styled alphabets stripped by the
                  client/route -- plain twin must still read
                  correctly; note the cell and fix root cause.
                  Tap missing/twice: binding/dedupe regression --
                  stop before menus rely on it.
  to run fake   : python scripts/probe_themes_design.py --fake
                  (local shape proof; sends and mints nothing)
  to run live   : python scripts/probe_themes_design.py --live
                  [--out records.json]
"""

Transport = Callable[[str, str, Mapping[str, str], bytes | None],
                     tuple[int, bytes]]


def _urllib_transport(method: str, url: str,
                      headers: Mapping[str, str],
                      body: bytes | None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method,
                                     headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=330) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class ProbeFailure(Exception):
    """A live check that did not verify; carries no secret material."""


def validate_live_ack(body: Any, themes: tuple[str, ...],
                      platforms: tuple[str, ...]) -> dict[str, Any]:
    """Re-check the deployment ack field by field.  The endpoint
    already recomputes ``ok``; trusting it alone would make this
    script a rubber stamp, so every claim is verified again here
    and any shortfall raises (no record minted)."""
    if not isinstance(body, Mapping):
        raise ProbeFailure("ack was not a JSON object")
    cells = len(themes) * len(platforms)
    checks = [
        (body.get("probe") == "themes-design", "probe name mismatch"),
        (body.get("live") is True and body.get("fake") is False,
         "ack is not live (fake-transport shape proof mints no "
         "live record)"),
        (body.get("ok") is True, "deployment ack ok=false "
         f"(error_code={body.get('error_code')!r})"),
        (sorted(body.get("themes_rendered") or []) == sorted(themes),
         "themes_rendered does not cover the requested families"),
        (sorted(body.get("platforms_rendered") or [])
         == sorted(platforms),
         "platforms_rendered does not cover the requested platforms"),
        (body.get("cells_total") == cells
         and body.get("cells_ok") == cells,
         "not every theme x platform cell checked ok"),
        (all(body.get(k) is True for k in
             ("fonts_ok", "cards_ok", "buttons_ok", "wcag_ok",
              "rotation_ok")),
         "fonts/cards/buttons/WCAG/rotation check failed"),
        (body.get("sent") == cells, "not every card was sent"),
        (body.get("taps_dispatched") == cells,
         "not every tap came back and dispatched"),
        (body.get("duplicate_dispatches") == 0,
         "a tap dispatched more than once"),
        (set(body.get("families_covered") or []) >= set(THEME_NAMES),
         "rotation does not cover all three families"),
        (body.get("block_repeats") == 0,
         "a family repeats across a rotation block boundary"),
        (body.get("today_theme") in THEME_NAMES,
         "today_theme is not a known family"),
        (isinstance(body.get("next_change"), str)
         and len(body["next_change"]) == 10,
         "next rotation changeover not named"),
    ]
    renders = body.get("renders") or {}
    routes = body.get("routes") or {}
    for platform in platforms:
        checks.append((
            renders.get(platform) == "native",
            f"{platform} render is {renders.get(platform)!r}, not "
            "native buttons -- a fallback working is not buttons "
            "working"))
        checks.append((
            bool(routes.get(platform)),
            f"{platform} route unnamed -- an unnamed route "
            "promotes no cell"))
    for passed, reason in checks:
        if not passed:
            raise ProbeFailure(reason + "; no record minted")
    return dict(body)


def run_live(env: Mapping[str, str],
             transport: Transport | None = None,
             themes: tuple[str, ...] = THEME_NAMES,
             platforms: tuple[str, ...] = THEME_PROBE_PLATFORMS,
             dark: bool | None = None) -> tuple[list[dict], str]:
    """The live run.  Returns (records, verdict); raises
    ProbeFailure minting nothing on any shortfall."""
    missing = [name for name in ("LIVE_PROOF_THEMES_PROBE_URL",
                                 "LIVE_PROOF_THEMES_BEARER")
               if not env.get(name)]
    if missing:
        raise ProbeFailure(
            "missing required env (names only): "
            + ", ".join(missing)
            + " -- set them in the deployment environment, never "
              "in chat")
    payload = json.dumps({
        "probe": "themes-design",
        "themes": list(themes),
        "platforms": list(platforms),
        "dark": dark,
        "idempotency_key": f"themes-{uuid.uuid4().hex}",
        "timeout_s": 300,
    }).encode()
    started = time.monotonic()
    status, raw = (transport or _urllib_transport)(
        "POST", env["LIVE_PROOF_THEMES_PROBE_URL"],
        {"Content-Type": "application/json",
         "Authorization": f"Bearer {env['LIVE_PROOF_THEMES_BEARER']}"},
        payload)
    latency = round((time.monotonic() - started) * 1000, 1)
    try:
        body = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        body = {}
    if status == 503:
        missing_names = body.get("missing") or []
        raise ProbeFailure(
            "deployment answered 503 (unconfigured): "
            + (", ".join(str(m) for m in missing_names)
               or str(body.get("error_code") or "runner_not_wired"))
            + " -- set/bind those in the deployment, then re-run; "
              "nothing was sent")
    if status != 200:
        raise ProbeFailure(
            f"probe endpoint answered HTTP {status} "
            f"(error_code={body.get('error_code')!r}, body withheld)")
    ack = validate_live_ack(body, themes, platforms)
    label = env.get("LIVE_PROOF_THEMES_ACCOUNT_LABEL") \
        or "devon-themes-design"
    records = [
        make_probe_record(
            "surface", evidence=raw, latency_ms=latency,
            surface=platform, account_label=label,
            probe="themes-design",
            round_trip_command="themed cards + keep taps",
            round_trip_target=ack["routes"][platform])
        for platform in platforms]
    verdict = (
        f"themes live: {ack['cells_ok']}/{ack['cells_total']} cells "
        f"({', '.join(ack['themes_rendered'])}) native on "
        f"{', '.join(ack['platforms_rendered'])}, "
        f"{ack['taps_dispatched']} taps exactly once, today "
        f"{ack['today_theme']}, next change {ack['next_change']} "
        f"({latency}ms); corroborate the six cards on the phone")
    return records, verdict


def merge_records(path: Path, records: list[dict]) -> None:
    """Merge surface records into records.json, keyed by
    (surface, probe) so themes proof never clobbers buttons or
    self-chat proof on the same surface."""
    data: dict[str, Any] = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    existing = data.get("surface")
    kept = existing if isinstance(existing, list) else (
        [existing] if existing else [])
    for record in records:
        kept = [r for r in kept
                if (r.get("surface"), r.get("probe"))
                != (record.get("surface"), record.get("probe"))]
        kept.append(record)
    data["surface"] = kept
    path.write_text(json.dumps(data, indent=2) + "\n",
                    encoding="utf-8")


def fake_report(tenant: str, themes: tuple[str, ...],
                platforms: tuple[str, ...],
                dark: bool | None) -> tuple[dict, list[str]]:
    """Local shape proof + the human checklist lines for it."""
    packet = build_theme_probe_packet(
        tenant, themes=themes, platforms=platforms, dark=dark)
    ack = run_fake_theme_probe(
        tenant, themes=themes, platforms=platforms, dark=dark)
    lines = [
        "FAKE shape proof (recorded-not-sent; mints nothing, "
        "claims nothing live):",
    ]
    for cell in packet["cells"]:
        fonts = cell["fonts"]
        lines.append(
            f"  [{'ok' if cell['ok'] else 'FAIL'}] "
            f"{cell['display']} on {cell['platform']} "
            f"({'dark' if cell['dark'] else 'light'}, "
            f"{cell['season']}) motif {cell['motif']} divider "
            f"{cell['divider']} pattern {cell['pattern']}")
        lines.append(
            f"       fonts {fonts['header']['font']} / "
            f"{fonts['body']['font']} / {fonts['accent']['font']}: "
            f"{fonts['header']['sample']} (plain twin: Arena "
            f"Champion) · WCAG {cell['audit']['wcag']} ink "
            f"{cell['audit']['pairs']['ink_on_bg']}:1")
        lines.append(
            f"       buttons {cell['button_payload']['kind']}, "
            f"card SVG {cell['card']['svg_chars']} chars "
            f"sha256:{cell['card']['svg_sha256'][:12]}…, "
            f"alt: {cell['preview']['alt_text'][:90]}…")
    rotation = packet["rotation"]
    lines.append(
        f"  rotation: today {rotation['today_display']} "
        f"({rotation['source']}), next change "
        f"{rotation['next_change']}, 21-day blocks "
        f"{' -> '.join(rotation['blocks'])}, repeats "
        f"{rotation['block_repeats']}")
    lines.append(
        f"  taps: {ack['taps_dispatched']} dispatched exactly "
        f"once, {ack['duplicate_taps_refused']} replays refused, "
        f"{ack['wrong_member_refused']} stranger pokes refused, "
        f"{ack['resent_deduped']} re-sends deduped")
    lines.append(
        f"  verdict: {'SHAPE OK' if ack['ok'] else 'SHAPE FAILED'} "
        f"({ack['cells_ok']}/{ack['cells_total']} cells) -- live "
        "proof still owed with Stephanie (docs/"
        "WAVE34_THEMES_LIVE_PROOF.md)")
    return ack, lines


def main(argv: list[str] | None = None,
         env: Mapping[str, str] | None = None,
         transport: Transport | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Themes/design live-proof probe. Dry-run plan "
                    "by default; --fake is local shape proof; "
                    "--live is required for any network traffic.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fake", action="store_true",
                      help="local fake-transport shape proof "
                           "(sends and mints nothing)")
    mode.add_argument("--live", action="store_true",
                      help="run against the configured deployment "
                           "(reads credentials from env)")
    parser.add_argument("--tenant", default="theme-probe",
                        help="tenant label for --fake identity")
    parser.add_argument("--themes", default=",".join(THEME_NAMES),
                        help="comma list drawn from "
                             + ",".join(THEME_NAMES))
    parser.add_argument("--platforms",
                        default=",".join(THEME_PROBE_PLATFORMS),
                        help="comma list drawn from "
                             + ",".join(THEME_PROBE_PLATFORMS))
    parser.add_argument("--dark", choices=("dark", "light"),
                        default=None,
                        help="force variant (default: each "
                             "family's own)")
    parser.add_argument("--json", action="store_true",
                        help="machine-readable ack (--fake/--live)")
    parser.add_argument("--out", type=Path, default=None,
                        help="merge minted records into this "
                             "records.json (live success only)")
    args = parser.parse_args(argv)
    themes = tuple(t.strip() for t in args.themes.split(",")
                   if t.strip())
    platforms = tuple(p.strip() for p in args.platforms.split(",")
                      if p.strip())
    dark = None if args.dark is None else args.dark == "dark"
    if any(t not in THEME_NAMES for t in themes) or not themes \
            or any(p not in THEME_PROBE_PLATFORMS for p in platforms) \
            or not platforms:
        print("themes/platforms must be drawn from "
              f"{list(THEME_NAMES)} / {list(THEME_PROBE_PLATFORMS)}",
              file=sys.stderr)
        return EXIT_NOT_VERIFIED

    if args.fake:
        ack, lines = fake_report(args.tenant, themes, platforms, dark)
        print(json.dumps(ack, indent=2) if args.json
              else "\n".join(lines))
        return EXIT_OK if ack["ok"] else EXIT_NOT_VERIFIED
    if not args.live:
        print(PLAN)
        return EXIT_OK
    live_env = os.environ if env is None else env
    try:
        records, verdict = run_live(
            live_env, transport, themes=themes,
            platforms=platforms, dark=dark)
    except ProbeFailure as exc:
        print(f"LIVE themes-design: NOT VERIFIED -- {exc}",
              file=sys.stderr)
        print("No record minted; claim ceiling unchanged.",
              file=sys.stderr)
        return EXIT_NOT_VERIFIED
    if args.out:
        merge_records(args.out, records)
    if args.json:
        print(json.dumps({"ok": True, "verdict": verdict,
                          "records": records}, indent=2))
    else:
        print(f"LIVE themes-design: VERIFIED -- {verdict}")
        if args.out:
            print(f"records merged into {args.out}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
