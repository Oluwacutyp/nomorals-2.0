#!/usr/bin/env python3
"""Live-proof probe runner: dry-run by default, live only on --live.

Wave 20 campaign preparation.  ``nomorals/capability_ladder/live_proof.py``
validates probe *records* and caps capability claims; this script is the
other half -- the probes that produce those records -- built so that
preparing, reviewing, and testing it can never generate traffic:

* **Default is a dry-run plan.**  With no ``--live`` flag every
  subcommand prints exactly what it *would* check, where it runs, which
  environment variables it *would* read (names only -- values are not
  read, presence is not checked), and what claim tier a success would
  unlock.  It opens no socket and sends nothing.
* **``--live`` is the only gate to traffic.**  Credentials are read from
  the environment / deployment config only at that moment, used only in
  request headers, and never printed, logged, or stored.  Every string
  that reaches stdout/stderr passes through :func:`redact`.
* **Output is a secret-free probe record** built with
  ``make_probe_record``: evidence is SHA-256 hashed, never stored raw.
  A failed or partial check mints **no** record -- a probe that could
  not verify everything it claims says so and exits non-zero.
* **Counts, not people.**  The Telegram roster probe verifies bot-admin
  standing and MTProto ``channels.getParticipants`` *coverage count*
  only; member identities are counted and discarded, never printed or
  stored.

Probes: ``provider``, ``deployment``, ``surface`` (the three ladder
kinds), ``telegram-roster`` and ``whatsapp-selfchat`` (stronger surface
round-trips, recorded as ``surface`` records), and
``goldenswing-doctor`` (checklist only -- GoldenSwing is a separate
repo and its doctor runs on the RDP next to MT5; this script refuses to
fake it).

See ``docs/LIVE_PROOF_CAMPAIGN.md`` for the ordered campaign: where each
step runs (Stephanie's phone, the Devon deployment, the RDP), the exact
command, expected output, claim tier unlocked, and failure remedy.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

# Allow `python scripts/probe_live_proof.py ...` from a bare checkout.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from nomorals.capability_ladder.live_proof import (  # noqa: E402
    FRESH_SECONDS,
    make_probe_record,
    validate_probe_record,
)

EXIT_OK = 0
EXIT_LIVE_FAILED = 2

# ---------------------------------------------------------------------------
# Redaction: nothing secret-shaped ever reaches output.
# ---------------------------------------------------------------------------

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"ghp_[A-Za-z0-9]{10,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[A-Z0-9]{16}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{8,}=*"),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}\b"),  # telegram bot token
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END "
               r"[A-Z ]*PRIVATE KEY-----", re.DOTALL),
)


def redact(text: Any, secret_values: Any = ()) -> str:
    """Scrub known secret values and secret-shaped patterns from text."""
    out = str(text)
    for value in secret_values or ():
        if value and len(str(value)) >= 4:
            out = out.replace(str(value), "<redacted>")
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("<redacted>", out)
    return out


class ProbeFailure(Exception):
    """A live check that did not verify.  Carries no secret material;
    messages are still passed through redact() before printing."""


# ---------------------------------------------------------------------------
# Probe catalogue: the plan is data, so dry-run, docs, and tests agree.
# ---------------------------------------------------------------------------

PROBES: dict[str, dict[str, Any]] = {
    "provider": {
        "kind": "provider",
        "where": "Devon deployment host (where the provider keys live) "
                 "-- not Stephanie's phone, not the RDP",
        "summary": "One minimal real model call to the configured "
                   "provider; verifies the provider answers this build's "
                   "credentials and model.",
        "steps": [
            "Read provider name/model/base-URL/key from env (live only).",
            "POST one tiny chat completion (max_tokens=1, content "
            "'ping') to {base_url}/chat/completions.",
            "Require HTTP 200 and a non-empty completion choice.",
            "Hash the response body as evidence; never print or store it.",
        ],
        "sends": "exactly one minimal completion request to the "
                 "configured provider endpoint",
        "env_required": ["LIVE_PROOF_PROVIDER_API_KEY"],
        "env_optional": ["LIVE_PROOF_PROVIDER_NAME (default: openai)",
                         "LIVE_PROOF_PROVIDER_MODEL (default: "
                         "OPENAI_MODEL or gpt-4o-mini)",
                         "LIVE_PROOF_PROVIDER_BASE_URL (default: "
                         "OPENAI_BASE_URL or https://api.openai.com/v1)"],
        "unlocks": "provider_verified (fresh 1h)",
        "remedy": "401/403: key wrong/expired in deployment env -- fix "
                  "there, never paste it into chat. 404: model/base-URL "
                  "mismatch. Timeout/5xx: provider-side; retry later, "
                  "do not widen the claim.",
    },
    "deployment": {
        "kind": "deployment",
        "where": "anywhere that can reach the deployment's version "
                 "endpoint; normally run on the deployment host itself",
        "summary": "GET the deployment's version/health endpoint and "
                   "require it to report the expected build version.",
        "steps": [
            "Read endpoint URL + environment label + expected version "
            "from env (live only).",
            "GET the version endpoint (bearer header only if configured).",
            "Require HTTP 200 and a JSON version/build/sha field; if an "
            "expected version is set it must match exactly.",
            "Hash the response body as evidence; never print or store it.",
        ],
        "sends": "one GET to the configured deployment version endpoint",
        "env_required": ["LIVE_PROOF_DEPLOYMENT_URL"],
        "env_optional": ["LIVE_PROOF_DEPLOYMENT_ENV (default: production)",
                         "LIVE_PROOF_EXPECTED_VERSION (exact match "
                         "required when set)",
                         "LIVE_PROOF_DEPLOYMENT_BEARER (only if the "
                         "endpoint needs auth)"],
        "unlocks": "with provider: deployment_verified (fresh 24h)",
        "remedy": "No version field: the endpoint is not a version "
                  "endpoint -- point at /version or add one; this probe "
                  "will not invent a version. Mismatch: deployment is "
                  "not running the expected build -- deploy, then re-run.",
    },
    "surface": {
        "kind": "surface",
        "where": "Devon deployment host (queries Devon's own "
                 "surface-status endpoint)",
        "summary": "Generic surface check: the deployment reports a named "
                   "surface (telegram/whatsapp/...) connected. Weaker "
                   "than the round-trip probes below; use those when "
                   "available.",
        "steps": [
            "Read surface name, account label, status URL from env "
            "(live only).",
            "GET the surface-status endpoint.",
            "Require HTTP 200 and JSON reporting that surface connected "
            "(connected/ok true).",
            "Hash the response body as evidence; never print or store it.",
        ],
        "sends": "one GET to the configured surface-status endpoint",
        "env_required": ["LIVE_PROOF_SURFACE_URL",
                         "LIVE_PROOF_SURFACE_NAME",
                         "LIVE_PROOF_SURFACE_ACCOUNT_LABEL"],
        "env_optional": ["LIVE_PROOF_SURFACE_BEARER (only if the "
                         "endpoint needs auth)"],
        "unlocks": "with provider+deployment: live_capability (fresh 6h)",
        "remedy": "connected=false: surface session is down in the "
                  "deployment -- re-authenticate that surface there. "
                  "Prefer telegram-roster / whatsapp-selfchat proof "
                  "over this status echo when you can get it.",
    },
    "telegram-roster": {
        "kind": "surface",
        "where": "Devon deployment host (bot token + MTProto session "
                 "live there); Stephanie only needs to know which "
                 "group is the test group",
        "summary": "Bot-admin standing + MTProto channels.getParticipants "
                   "coverage COUNT for one group. No member identities "
                   "are printed, stored, or returned -- count only.",
        "steps": [
            "Bot API getMe: confirm the bot token answers and note the "
            "bot's own id/username (public identity, not a secret).",
            "Bot API getChatMember(chat, bot_id): require status "
            "administrator or creator.",
            "Bot API getChatMemberCount(chat): the group's member total.",
            "MTProto channels.getParticipants (Telethon, deployment "
            "session): count participants page by page, discarding each "
            "identity immediately; coverage = counted / member total.",
            "Mint a surface record only if admin standing AND roster "
            "count both verified; partial proof mints nothing.",
        ],
        "sends": "three Bot API GETs + MTProto getParticipants pages for "
                 "the one configured group; sends no messages",
        "env_required": ["TELEGRAM_BOT_TOKEN",
                         "LIVE_PROOF_TELEGRAM_CHAT_ID",
                         "TELEGRAM_API_ID", "TELEGRAM_API_HASH",
                         "LIVE_PROOF_TELEGRAM_SESSION"],
        "env_optional": ["LIVE_PROOF_TELEGRAM_ACCOUNT_LABEL (default: "
                         "devon-public-bot)"],
        "unlocks": "surface proof for telegram (fresh 6h); with "
                   "provider+deployment: live_capability",
        "remedy": "Not admin: promote the bot in that group (Stephanie, "
                  "from her phone, one tap) or pick a group where Devon "
                  "already is admin. Telethon/session missing on the "
                  "deployment: install/configure there -- the probe "
                  "reports partial and mints no record rather than "
                  "claiming roster coverage it did not see. Coverage "
                  "<100% can be legitimate (hidden members); the count "
                  "is recorded as-is, never padded.",
    },
    "whatsapp-selfchat": {
        "kind": "surface",
        "where": "triggered from the Devon deployment; Stephanie watches "
                 "the round-trip land in WhatsApp self-chat on her phone",
        "summary": "/help round-trip in WhatsApp self-chat: Devon sends "
                   "/help to her own number and her reply must come back. "
                   "This is the exact surface that silently failed "
                   "before (wave 18), so it is proven by round-trip, "
                   "not by a status flag.",
        "steps": [
            "POST {command: '/help', target: 'self'} to the deployment's "
            "WhatsApp probe endpoint (bearer from env, live only).",
            "Deployment sends /help into self-chat via its WhatsApp "
            "route and waits for Devon's own /help reply.",
            "Require JSON ack: sent=true, replied=true, reply latency; "
            "reply body is hashed by the deployment, never returned raw.",
            "Stephanie corroborates on her phone: /help + reply visible "
            "in self-chat. Her observation is the human check; the "
            "record is minted from the deployment ack, not from a "
            "screenshot or attestation.",
        ],
        "sends": "one POST to the deployment probe endpoint, which sends "
                 "exactly one /help message into WhatsApp self-chat",
        "env_required": ["LIVE_PROOF_WHATSAPP_PROBE_URL"],
        "env_optional": ["LIVE_PROOF_WHATSAPP_BEARER (only if the "
                         "endpoint needs auth)",
                         "LIVE_PROOF_WHATSAPP_ACCOUNT_LABEL (default: "
                         "devon-whatsapp-self)"],
        "unlocks": "surface proof for whatsapp (fresh 6h); with "
                   "provider+deployment: live_capability",
        "remedy": "sent but no reply: the wave-18 failure class -- check "
                  "self-chat routing/parity dispatch in the deployment, "
                  "fix root cause, re-run. Endpoint 404: probe endpoint "
                  "not deployed yet -- that deployment work is the "
                  "remedy, not a manual workaround. Nothing arrives on "
                  "the phone: WhatsApp route/session down in deployment.",
    },
    "goldenswing-doctor": {
        "kind": None,
        "where": "the RDP, inside the GoldenSwing repo next to MT5 -- "
                 "NOT this repo, NOT Stephanie's phone",
        "summary": "Checklist only. GoldenSwing is a separate repo "
                   "(Oluwacutyp/goldenswing); its doctor "
                   "(run_mt5.py --doctor) proves MT5 attach/chart "
                   "health there. This script will not run, emulate, or "
                   "record it -- a nomorals probe record for GoldenSwing "
                   "would be a false claim.",
        "steps": [
            "On the RDP, in the goldenswing checkout: pull main.",
            "Run: python run_mt5.py --doctor",
            "Expected: doctor verdict green (terminal reachable, "
            "attach-first connect, symbol resolves, chart/journal ok) "
            "-- exact lines per that repo's docs.",
            "Report the doctor verdict + commit SHA back; that is "
            "GoldenSwing's own proof, kept in its own repo/history.",
        ],
        "sends": "nothing, ever, from this script -- even with --live",
        "env_required": [],
        "env_optional": [],
        "unlocks": "no ladder tier (separate system); unlocks the "
                   "GoldenSwing live-MT5 gate in its own repo",
        "remedy": "Doctor red: fix in goldenswing (root cause, push "
                  "main), pull on RDP, re-run. MT5 wedged: restart "
                  "terminal on RDP, then doctor again.",
    },
}


def plan_text(name: str) -> str:
    """The dry-run plan: exactly what --live would do.  Reads no env."""
    probe = PROBES[name]
    lines = [
        f"DRY-RUN plan: {name} (nothing sent, no credentials read)",
        f"  where it runs : {probe['where']}",
        f"  what it proves: {probe['summary']}",
        "  steps --live would take:",
    ]
    lines += [f"    {i}. {step}" for i, step in enumerate(probe["steps"], 1)]
    lines.append(f"  traffic       : {probe['sends']}")
    required = ", ".join(probe["env_required"]) or "(none)"
    lines.append(f"  env required  : {required}  [names only; values "
                 "are read only under --live]")
    for optional in probe["env_optional"]:
        lines.append(f"  env optional  : {optional}")
    lines.append(f"  unlocks       : {probe['unlocks']}")
    lines.append(f"  if it fails   : {probe['remedy']}")
    if name == "goldenswing-doctor":
        lines.append("  note          : checklist only; --live is "
                     "refused for this probe by design.")
    else:
        lines.append(f"  to run live   : python scripts/"
                     f"probe_live_proof.py {name} --live "
                     "[--out records.json]")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Live transport (stdlib only).  Injectable for tests; the default is the
# only code path that can touch a network, and it is reached only under
# --live.
# ---------------------------------------------------------------------------

Transport = Callable[[str, str, Mapping[str, str], Optional[bytes]],
                     tuple[int, bytes]]


def _urllib_transport(method: str, url: str, headers: Mapping[str, str],
                      body: Optional[bytes]) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method,
                                     headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:  # status is data, not a crash
        return exc.code, exc.read()


def _require_env(env: Mapping[str, str], names: list[str]) -> dict[str, str]:
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise ProbeFailure(
            "missing required env (names only): " + ", ".join(missing)
            + " -- set them in the deployment environment, never in chat")
    return {n: env[n] for n in names}


def _json_body(raw: bytes, what: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        raise ProbeFailure(f"{what}: response was not JSON")
    if not isinstance(parsed, dict):
        raise ProbeFailure(f"{what}: response JSON was not an object")
    return parsed


def _timed(transport: Transport, method: str, url: str,
           headers: Mapping[str, str],
           body: Optional[bytes]) -> tuple[int, bytes, float]:
    started = time.monotonic()
    status, raw = transport(method, url, headers, body)
    return status, raw, round((time.monotonic() - started) * 1000, 1)


# ---------------------------------------------------------------------------
# Live probes.  Each returns (record, verdict_line).  Each raises
# ProbeFailure -- minting nothing -- unless everything it claims verified.
# ---------------------------------------------------------------------------

def _live_provider(env: Mapping[str, str],
                   transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_PROVIDER_API_KEY"])
    provider = env.get("LIVE_PROOF_PROVIDER_NAME") or "openai"
    model = (env.get("LIVE_PROOF_PROVIDER_MODEL")
             or env.get("OPENAI_MODEL") or "gpt-4o-mini")
    base = (env.get("LIVE_PROOF_PROVIDER_BASE_URL")
            or env.get("OPENAI_BASE_URL")
            or "https://api.openai.com/v1").rstrip("/")
    payload = json.dumps({
        "model": model, "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }).encode()
    status, raw, latency = _timed(
        transport, "POST", f"{base}/chat/completions",
        {"Authorization": f"Bearer {env['LIVE_PROOF_PROVIDER_API_KEY']}",
         "Content-Type": "application/json"}, payload)
    if status != 200:
        raise ProbeFailure(f"provider answered HTTP {status} "
                           f"(body withheld); see remedy in plan")
    body = _json_body(raw, "provider")
    choices = body.get("choices") or []
    if not choices:
        raise ProbeFailure("provider HTTP 200 but no completion choice "
                           "-- not proof the model answered")
    record = make_probe_record("provider", evidence=raw,
                               latency_ms=latency,
                               provider=provider, model=model)
    return record, (f"provider {provider}/{model} answered in "
                    f"{latency}ms")


def _live_deployment(env: Mapping[str, str],
                     transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_DEPLOYMENT_URL"])
    headers = {"Accept": "application/json"}
    if env.get("LIVE_PROOF_DEPLOYMENT_BEARER"):
        headers["Authorization"] = (
            f"Bearer {env['LIVE_PROOF_DEPLOYMENT_BEARER']}")
    status, raw, latency = _timed(
        transport, "GET", env["LIVE_PROOF_DEPLOYMENT_URL"], headers, None)
    if status != 200:
        raise ProbeFailure(f"deployment version endpoint answered "
                           f"HTTP {status} (body withheld)")
    body = _json_body(raw, "deployment")
    version = next((str(body[k]) for k in
                    ("version", "build", "sha", "commit") if body.get(k)),
                   None)
    if not version:
        raise ProbeFailure("deployment endpoint reported no "
                           "version/build/sha field -- refusing to "
                           "invent one")
    expected = env.get("LIVE_PROOF_EXPECTED_VERSION")
    if expected and version != expected:
        raise ProbeFailure(f"deployment runs version {version}, "
                           f"expected {expected} -- deploy first, "
                           "then re-run")
    environment = env.get("LIVE_PROOF_DEPLOYMENT_ENV") or "production"
    record = make_probe_record("deployment", evidence=raw,
                               latency_ms=latency,
                               environment=environment, version=version)
    return record, (f"deployment {environment} reports version "
                    f"{version} ({latency}ms)")


def _live_surface(env: Mapping[str, str],
                  transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_SURFACE_URL", "LIVE_PROOF_SURFACE_NAME",
                       "LIVE_PROOF_SURFACE_ACCOUNT_LABEL"])
    headers = {"Accept": "application/json"}
    if env.get("LIVE_PROOF_SURFACE_BEARER"):
        headers["Authorization"] = f"Bearer {env['LIVE_PROOF_SURFACE_BEARER']}"
    status, raw, latency = _timed(
        transport, "GET", env["LIVE_PROOF_SURFACE_URL"], headers, None)
    if status != 200:
        raise ProbeFailure(f"surface-status endpoint answered "
                           f"HTTP {status} (body withheld)")
    body = _json_body(raw, "surface")
    surface = env["LIVE_PROOF_SURFACE_NAME"]
    reported = str(body.get("surface") or surface)
    connected = body.get("connected", body.get("ok"))
    if reported != surface or connected is not True:
        raise ProbeFailure(f"surface {surface} not reported connected "
                           f"(reported={reported}, connected={connected})")
    record = make_probe_record(
        "surface", evidence=raw, latency_ms=latency, surface=surface,
        account_label=env["LIVE_PROOF_SURFACE_ACCOUNT_LABEL"])
    return record, f"surface {surface} reported connected ({latency}ms)"


def _mtproto_roster_count(env: Mapping[str, str], chat_id: str) -> int:
    """Count channels.getParticipants via Telethon if the deployment has
    it.  Identities are counted and discarded.  Raises ProbeFailure --
    partial proof -- when the MTProto route is unavailable here."""
    try:
        from telethon.sync import TelegramClient  # type: ignore
    except ImportError:
        raise ProbeFailure(
            "MTProto route unavailable: telethon not installed in this "
            "environment -- roster coverage NOT verified, no record "
            "minted (bot-admin alone is not roster proof)")
    client = TelegramClient(env["LIVE_PROOF_TELEGRAM_SESSION"],
                            int(env["TELEGRAM_API_ID"]),
                            env["TELEGRAM_API_HASH"])
    count = 0
    with client:
        for _participant in client.iter_participants(int(chat_id)):
            count += 1  # identity deliberately discarded, count only
    return count


def _live_telegram_roster(
        env: Mapping[str, str], transport: Transport,
        roster_counter: Optional[Callable[[Mapping[str, str], str], int]]
        = None) -> tuple[dict, str]:
    _require_env(env, PROBES["telegram-roster"]["env_required"])
    token = env["TELEGRAM_BOT_TOKEN"]
    chat_id = env["LIVE_PROOF_TELEGRAM_CHAT_ID"]
    api = f"https://api.telegram.org/bot{token}"

    def bot_call(method: str, query: str = "") -> dict[str, Any]:
        status, raw, _ = _timed(transport, "GET",
                                f"{api}/{method}{query}", {}, None)
        body = _json_body(raw, f"telegram {method}")
        if status != 200 or body.get("ok") is not True:
            raise ProbeFailure(f"telegram {method} failed "
                               f"(HTTP {status}, body withheld)")
        return body["result"]

    me = bot_call("getMe")
    bot_id = me.get("id")
    member = bot_call("getChatMember",
                      f"?chat_id={chat_id}&user_id={bot_id}")
    standing = member.get("status")
    if standing not in ("administrator", "creator"):
        raise ProbeFailure(f"bot standing in group is {standing!r}, "
                           "not administrator/creator -- roster route "
                           "needs admin; promote the bot or choose "
                           "another group")
    total = bot_call("getChatMemberCount", f"?chat_id={chat_id}")
    if not isinstance(total, int) or total <= 0:
        raise ProbeFailure("getChatMemberCount returned no usable total")
    counter = roster_counter or _mtproto_roster_count
    counted = counter(env, chat_id)
    if counted <= 0:
        raise ProbeFailure("getParticipants counted 0 -- coverage not "
                           "verified, no record minted")
    coverage = round(counted / total, 4)
    # Evidence is the count summary, never member data.
    evidence = json.dumps(
        {"chat_member_total": total, "roster_counted": counted,
         "coverage": coverage, "bot_standing": standing},
        sort_keys=True)
    record = make_probe_record(
        "surface", evidence=evidence, surface="telegram",
        account_label=(env.get("LIVE_PROOF_TELEGRAM_ACCOUNT_LABEL")
                       or "devon-public-bot"),
        bot_standing=standing, roster_counted=counted,
        chat_member_total=total, roster_coverage=coverage)
    return record, (f"telegram bot is {standing}; getParticipants "
                    f"coverage {counted}/{total} ({coverage:.1%}), "
                    "count only, no member data stored")


def _live_whatsapp_selfchat(env: Mapping[str, str],
                            transport: Transport) -> tuple[dict, str]:
    _require_env(env, ["LIVE_PROOF_WHATSAPP_PROBE_URL"])
    headers = {"Content-Type": "application/json"}
    if env.get("LIVE_PROOF_WHATSAPP_BEARER"):
        headers["Authorization"] = (
            f"Bearer {env['LIVE_PROOF_WHATSAPP_BEARER']}")
    payload = json.dumps({"command": "/help", "target": "self"}).encode()
    status, raw, latency = _timed(
        transport, "POST", env["LIVE_PROOF_WHATSAPP_PROBE_URL"],
        headers, payload)
    if status != 200:
        raise ProbeFailure(f"whatsapp probe endpoint answered "
                           f"HTTP {status} (body withheld)")
    body = _json_body(raw, "whatsapp-selfchat")
    if body.get("sent") is not True:
        raise ProbeFailure("deployment did not confirm /help sent to "
                           "self-chat -- no round-trip, no record")
    if body.get("replied") is not True:
        raise ProbeFailure("/help sent but no reply came back -- the "
                           "wave-18 failure class; fix self-chat "
                           "routing root cause, then re-run")
    record = make_probe_record(
        "surface", evidence=raw, latency_ms=latency, surface="whatsapp",
        account_label=(env.get("LIVE_PROOF_WHATSAPP_ACCOUNT_LABEL")
                       or "devon-whatsapp-self"),
        round_trip_command="/help", round_trip_target="self-chat")
    return record, (f"whatsapp self-chat /help round-trip replied "
                    f"({latency}ms); corroborate in self-chat on the "
                    "phone")


_LIVE_RUNNERS: dict[str, Callable[..., tuple[dict, str]]] = {
    "provider": _live_provider,
    "deployment": _live_deployment,
    "surface": _live_surface,
    "telegram-roster": _live_telegram_roster,
    "whatsapp-selfchat": _live_whatsapp_selfchat,
}


def run_live(name: str, env: Mapping[str, str],
             transport: Optional[Transport] = None,
             roster_counter: Optional[Callable] = None
             ) -> tuple[dict, str]:
    """Run one probe live.  Callers must have passed the --live gate;
    this function itself is the traffic path."""
    if name == "goldenswing-doctor":
        raise ProbeFailure(
            "goldenswing-doctor is checklist-only here: run "
            "`python run_mt5.py --doctor` in the goldenswing repo on "
            "the RDP. This script mints no record for another system.")
    runner = _LIVE_RUNNERS[name]
    if name == "telegram-roster":
        return runner(env, transport or _urllib_transport,
                      roster_counter=roster_counter)
    return runner(env, transport or _urllib_transport)


def merge_record(path: Path, record: dict) -> None:
    """Merge a record into a records.json for the ladder CLI.  Surface
    records accumulate as a list (telegram + whatsapp both count)."""
    data: dict[str, Any] = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    kind = record["kind"]
    if kind == "surface":
        existing = data.get("surface")
        records = existing if isinstance(existing, list) else (
            [existing] if existing else [])
        records = [r for r in records
                   if r.get("surface") != record.get("surface")]
        records.append(record)
        data["surface"] = records
    else:
        data[kind] = record
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main(argv: Optional[list[str]] = None,
         env: Optional[Mapping[str, str]] = None,
         transport: Optional[Transport] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Live-proof probes. Dry-run plan by default; "
                    "--live is required for any network traffic.")
    parser.add_argument("probe", choices=sorted(PROBES))
    parser.add_argument("--live", action="store_true",
                        help="actually run the probe (reads credentials "
                             "from env, sends the traffic in the plan)")
    parser.add_argument("--out", type=Path, default=None,
                        help="merge the minted record into this "
                             "records.json (live success only)")
    args = parser.parse_args(argv)

    if not args.live:
        print(plan_text(args.probe))
        return EXIT_OK

    live_env = os.environ if env is None else env
    secret_values = [v for k, v in live_env.items()
                     if any(s in k for s in
                            ("KEY", "TOKEN", "SECRET", "HASH",
                             "BEARER", "PASSWORD"))]
    try:
        record, verdict = run_live(args.probe, live_env, transport)
    except ProbeFailure as exc:
        print(f"LIVE {args.probe}: NOT VERIFIED -- "
              f"{redact(exc, secret_values)}", file=sys.stderr)
        print("No record minted; claim ceiling unchanged.",
              file=sys.stderr)
        return EXIT_LIVE_FAILED
    except Exception as exc:  # transport errors etc.: name, don't leak
        print(f"LIVE {args.probe}: ERROR {type(exc).__name__}: "
              f"{redact(exc, secret_values)}", file=sys.stderr)
        print("No record minted; claim ceiling unchanged.",
              file=sys.stderr)
        return EXIT_LIVE_FAILED

    check = validate_probe_record(record["kind"], record)
    if not check["valid"]:  # should be impossible; refuse anyway
        print(f"LIVE {args.probe}: minted record failed validation "
              f"{check['reasons']} -- refusing to emit it",
              file=sys.stderr)
        return EXIT_LIVE_FAILED
    print(f"LIVE {args.probe}: VERIFIED -- {redact(verdict, secret_values)}")
    print(f"Fresh for {FRESH_SECONDS[record['kind']]}s; unlocks: "
          f"{PROBES[args.probe]['unlocks']}")
    print(json.dumps(record, indent=2, sort_keys=True))
    if args.out:
        merge_record(args.out, record)
        print(f"Merged into {args.out} -- feed it to: python -m "
              f"nomorals.capability_ladder live-proof --json-file "
              f"{args.out}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
