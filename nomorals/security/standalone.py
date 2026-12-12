"""Honest standalone status for security (census #16).

``security_status()`` answers, without reading any secret value:
every module in the package classified wired / library-only / dead
with the evidence for the call, which backends are present or
missing (with the named fix), the effective ``NM_SECURITY_*`` caps,
and — honestly labelled — which organs are heuristic pattern
matching and which are verified measurement.

Reachability census (origin/main 4f0beb8, before this round):
77 files. Most organs already register brain tools through
``tools/security.py`` (each organ's own ``register()``), chat
(``/sec /audit /scan /combo /enum /recon /subbrute /chain
/disclose /seed /bin /tor /onion /breach``) and CLI (``nm sec /
breach / av / engage / crack / decode / osint / cipher / monitor /
watch``), plus the av-sweep and breach-watch jobs. The gaps were:
no single status surface, 126 hard-coded cap/truncation sites, a
stale ``plugins/_init_.py`` duplicate (zero refs; removed this
round, along with the equally unreferenced stale duplicates
``plugins/payloads.py`` and ``plugins/session_forge.py`` — the
live copies are ``security/payloads.py`` /
``security/session_forge.py``), combo/forge service plugins and
HackerOne reachable only through sub-registers, and the long tail
(audit_*, payload_inspection, egress_audit, checkers, diff) with
no plain-language dispatch. ``dispatch()`` below is that one
action-dispatched door; it delegates, it does not reimplement.

Confidence labels: ``verified`` = measured/proven (hash chain,
scope gate, EXIF strip, DNS/STUN probe, HIBP k-anonymity);
``heuristic`` = pattern/marker matching that can miss or
false-positive (secret regexes, combo/social markers, injection
differential, payload scoring, planner/triage ranking);
``mixed`` = both, with the heuristic part named in the module.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from .limits import knob_status

__all__ = ["MODULES", "security_status", "dispatch", "format_status",
           "format_caps", "format_modules", "buttons_for", "ACTIONS"]

#: (module, classification, surface/evidence, confidence)
#: classification: wired = a user/brain/job surface reaches it;
#: library-only = reached only through another organ (still live);
#: dead = no refs anywhere (none remain after this round).
MODULES: tuple[tuple[str, str, str, str], ...] = (
    ('__init__', 'library-only', 'package re-exports (audit/verdict/onion organs)', 'verified'),
    ('attack_chain', 'wired', 'brain tool via tools/security.py register + /sec chain', 'mixed'),
    ('audit_evidence', 'library-only', 'evidence packs for audit_web/audit_repo (masked samples)', 'verified'),
    ('audit_patterns', 'library-only', 'secret/entropy scan; also tools/secret_scan + repair_pipeline', 'heuristic'),
    ('audit_repo', 'wired', 'chat /audit (runtime_group) + AuditService', 'mixed'),
    ('audit_report', 'wired', 'chat /audit report card + disclosure draft', 'mixed'),
    ('audit_service', 'wired', 'chat /audit background jobs (runtime_group)', 'mixed'),
    ('audit_web', 'wired', 'chat /scan URL exposure scan; CLI engage', 'mixed'),
    ('av_sweep', 'wired', 'autonomy __av_sweep_tick__ job + CLI nm av', 'verified'),
    ('bans', 'wired', 'brain tools + /sec ban', 'mixed'),
    ('breach', 'wired', 'tools/breach breach_password/breach_watch + /breach + nm breach + watch job', 'verified'),
    ('cards', 'wired', 'brain tools bin/card + chat /bin', 'mixed'),
    ('case', 'library-only', 'case home/scope/Governor seam for probes; /sec case', 'verified'),
    ('checkers', 'library-only', 'combo service adapters (ebay/netflix/google/amazon/oracle/elevenlabs) via combo_checker', 'heuristic'),
    ('combo_checker', 'wired', 'brain tool combo_check + chat /combo', 'heuristic'),
    ('cors_csrf', 'wired', 'brain tools + /sec cors|csrf', 'mixed'),
    ('diff', 'library-only', 'response fingerprint/differential for probes + tools/attacker', 'heuristic'),
    ('disclose', 'wired', 'brain tools + chat /disclose', 'mixed'),
    ('dnsleak', 'wired', 'brain tool dns_leak_check', 'verified'),
    ('dossier', 'wired', 'brain tool + /sec dossier', 'mixed'),
    ('egress_audit', 'library-only', 'sandbox L2 egress auditor (tools/sandbox_l2)', 'verified'),
    ('evidence', 'wired', 'brain tools evidence_* + chat /chain', 'verified'),
    ('exif', 'wired', 'brain tools strip_exif/exif_report', 'verified'),
    ('graphql', 'wired', 'brain tools + /sec graphql', 'mixed'),
    ('inject', 'wired', 'brain tool + /sec inject (scope-gated)', 'heuristic'),
    ('jwt', 'wired', 'brain tool + /sec jwt', 'mixed'),
    ('leaks', 'wired', 'brain tool + /sec leaks (keyless + keyed sources)', 'mixed'),
    ('limits', 'wired', 'NM_SECURITY_* knobs; /security caps + security_status caps', 'verified'),
    ('netleak', 'wired', 'brain tool net_leak_check', 'verified'),
    ('onion', 'wired', 'brain tools tor/onion + chat /tor /onion', 'verified'),
    ('params', 'wired', 'brain tools + /sec params (scope-gated)', 'mixed'),
    ('payload_inspection', 'library-only', 'chat anticrash: group_defense/group_scamlink/group_surface', 'heuristic'),
    ('payloads', 'wired', 'brain tools (payload generators)', 'verified'),
    ('planner', 'wired', 'brain tools plan_* + /sec plan', 'heuristic'),
    ('race', 'wired', 'brain tool + /sec race (scope-gated)', 'mixed'),
    ('recon', 'wired', 'brain tool recon_domain + chat /recon', 'mixed'),
    ('replay', 'wired', 'brain tools + /sec replay (scope-gated)', 'mixed'),
    ('report', 'wired', 'brain tool report_build + chat /chain report', 'verified'),
    ('report_amp', 'wired', 'brain tools report_capture/amplify + /sec capture', 'mixed'),
    ('scope', 'wired', 'brain tools scope_* + Governor; every probe gates on it', 'verified'),
    ('seed_sources', 'wired', 'brain tools seed_*/ip_intel + chat /seed', 'mixed'),
    ('session_forge', 'wired', 'brain tools over plugins/ registry', 'mixed'),
    ('social_enum', 'wired', 'brain tool social_enum + chat /enum', 'heuristic'),
    ('standalone', 'wired', 'this status surface: /security + nm security + security_status', 'verified'),
    ('subbrute', 'wired', 'brain tool subbrute + chat /subbrute', 'mixed'),
    ('verdict', 'wired', 'brain tool file_verdict (5 local engines)', 'mixed'),
    ('bughunter/__init__', 'library-only', 'subpackage marker', 'verified'),
    ('bughunter/agent', 'library-only', 'engine LLM dispatch via injected suggest (no model = unavailable, named)', 'heuristic'),
    ('bughunter/attribution', 'library-only', 'provenance hashes for the port', 'verified'),
    ('bughunter/classify', 'wired', 'brain tool bughunter_classify via surface', 'heuristic'),
    ('bughunter/closure', 'library-only', 'coverage-closure ledger for engine/surface', 'verified'),
    ('bughunter/engine', 'wired', 'brain tool bughunter_engage via surface', 'mixed'),
    ('bughunter/hackerone', 'wired', 'brain tool bughunter_hackerone via surface (public keyless; logged-in per-call creds)', 'verified'),
    ('bughunter/memory', 'library-only', 'JSONL ledgers for engine/surface', 'verified'),
    ('bughunter/parity', 'library-only', 'machine-checked parity TOML runner (tests)', 'verified'),
    ('bughunter/recon_map', 'wired', 'brain tool bughunter_recon via surface (gau/katana optional)', 'mixed'),
    ('bughunter/report', 'wired', 'brain tool bughunter_report via surface', 'mixed'),
    ('bughunter/scope', 'wired', 'brain tool bughunter_scope_check via surface', 'verified'),
    ('bughunter/skillmap', 'library-only', 'skill routing for classify/engine', 'heuristic'),
    ('bughunter/state', 'library-only', 'engagement state for engine/surface', 'verified'),
    ('bughunter/surface', 'wired', 'registers the 8 bughunter_* brain tools', 'mixed'),
    ('bughunter/triage', 'wired', 'brain tool bughunter_triage via surface', 'heuristic'),
    ('plugins/__init__', 'library-only', 'PLUGINS registry (12 auth plugins) for session_forge', 'mixed'),
    ('plugins/interface', 'library-only', 'WebPlugin contract for all plugins', 'verified'),
    ('plugins/amazon', 'library-only', "auth plugin via session_forge PLUGINS['amazon']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/ebay', 'library-only', "auth plugin via session_forge PLUGINS['ebay']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/gmail', 'library-only', "auth plugin via session_forge PLUGINS['gmail']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/instagram', 'library-only', "auth plugin via session_forge PLUGINS['instagram']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/linkedin', 'library-only', "auth plugin via session_forge PLUGINS['linkedin']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/netflix', 'library-only', "auth plugin via session_forge PLUGINS['netflix']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/proton', 'library-only', "auth plugin via session_forge PLUGINS['proton']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/reddit', 'library-only', "auth plugin via session_forge PLUGINS['reddit']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/spotify', 'library-only', "auth plugin via session_forge PLUGINS['spotify']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/tiktok', 'library-only', "auth plugin via session_forge PLUGINS['tiktok']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/twitter', 'library-only', "auth plugin via session_forge PLUGINS['twitter']; security_status action=plugins lists it", 'heuristic'),
    ('plugins/yahoo', 'library-only', "auth plugin via session_forge PLUGINS['yahoo']; security_status action=plugins lists it", 'heuristic'),
)
ACTIONS = ("status", "caps", "modules", "backends", "plugins",
           "hackerone", "audit", "patterns", "payload", "egress")


def _env_present(name: str) -> bool:
    return bool((os.environ.get(name) or "").strip())


def _backends() -> list[dict[str, Any]]:
    """Present/missing backends with the named fix. Env NAMES only,
    never values; no network except Tor's local port probe."""
    out: list[dict[str, Any]] = []

    def add(name: str, present: bool, detail: str, fix: str) -> None:
        out.append({"name": name, "present": bool(present),
                    "detail": detail,
                    "fix": "" if present else fix})

    # Tor (onion organ probes local SOCKS/control ports)
    try:
        from .onion import tor_status
        tor = tor_status()
        add("tor", bool(tor.get("installed")),
            f"socks={tor.get('socks')} control={tor.get('control')} "
            f"rotation={tor.get('rotation')}",
            "start Tor / Tor Browser, or set NM_TOR_SOCKS "
            "(+ NM_TOR_CONTROL_PASSWORD / NM_TOR_COOKIE for rotation)")
    except Exception as exc:  # noqa: BLE001 - status never raises
        add("tor", False, f"probe failed: {exc}",
            "start Tor / Tor Browser, or set NM_TOR_SOCKS")
    # Antivirus engines (core organ the verdict/av tools share)
    try:
        from ..core.antivirus import detect_antivirus
        info = detect_antivirus()
        engines = list(info.engines)
        real = [e for e in engines if e != "builtin"]
        add("antivirus", bool(real),
            f"engines={','.join(engines) or 'none'} "
            f"({info.detail})",
            "install ClamAV (clamscan) or Windows Defender "
            "(MpCmdRun.exe); builtin engine only knows EICAR")
    except Exception as exc:  # noqa: BLE001
        add("antivirus", False, f"probe failed: {exc}",
            "install ClamAV (clamscan) or Windows Defender")
    add("git", bool(shutil.which("git")),
        shutil.which("git") or "not on PATH",
        "install git — repo audit history walk + URL clone need it")
    add("playwright", _spec_present("playwright"),
        "browser capture/signing seams (report_amp/replay)",
        "provision via the browser rung (ensure_playwright) — "
        "capture/replay-signing refuse honestly without it")
    add("pysocks", _spec_present("socks"),
        "Tor SOCKS5h fetch transport",
        "pip install PySocks — onion_fetch refuses without it")
    for tool in ("gau", "katana"):
        add(tool, bool(shutil.which(tool)),
            shutil.which(tool) or "not on PATH",
            f"install {tool} for bughunter recon depth "
            "(recon still runs its other rungs without it)")
    # Keyed leak/intel sources (keyless rungs always run)
    for env, what in (
            ("NM_HIBP_KEY", "HIBP account breach search"),
            ("NM_DEHASHED_KEY", "DeHashed credential dumps"),
            ("NM_LEAKCHECK_KEY", "LeakCheck combo/leak search"),
            ("NM_INTELX_KEY", "IntelX dark-web index"),
            ("NM_SNUSBASE_KEY", "Snusbase leak search"),
            ("NM_SHODAN_KEY", "Shodan full host intel"),
            ("NM_CENSYS_ID", "Censys certs/services (+NM_CENSYS_SECRET)"),
            ("NM_SECURITYTRAILS_KEY", "SecurityTrails historical DNS")):
        add(env, _env_present(env), what,
            f"set {env} (/keys set) — keyless sources still run, "
            "this source is named missing, never faked")
    add("hackerone-public", True,
        "disclosed reports/program/scope, keyless",
        "")
    add("hackerone-logged-in", False,
        "my_programs/my_program/my_reports need per-call "
        "username+token (never stored)",
        "pass username=/token= per bughunter_hackerone call")
    return out


def _spec_present(module: str) -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec(module) is not None
    except Exception:  # noqa: BLE001
        return False


def _plugins() -> dict[str, Any]:
    """Combo adapters + forge auth plugins, named — the service
    plugins that used to be visible only inside sub-registers."""
    out: dict[str, Any] = {"combo_adapters": [], "forge_plugins": [],
                           "confidence": "heuristic",
                           "note": "verdicts from cookies/redirects/"
                                   "markers, never body text alone; "
                                   "UNKNOWN means no determination"}
    try:
        from .checkers import ADAPTERS
        out["combo_adapters"] = sorted(ADAPTERS)
    except Exception as exc:  # noqa: BLE001
        out["combo_error"] = str(exc)
    try:
        from .plugins import PLUGINS
        out["forge_plugins"] = sorted(PLUGINS)
    except Exception as exc:  # noqa: BLE001
        out["forge_error"] = str(exc)
    return out


def security_status() -> dict[str, Any]:
    """Full honest status dict. Never raises, never reads a
    secret value, no network beyond Tor's local port probe."""
    counts: dict[str, int] = {}
    for _name, cls, _ev, _conf in MODULES:
        counts[cls] = counts.get(cls, 0) + 1
    backends = _backends()
    return {
        "ok": True,
        "package": "security",
        "modules_total": len(MODULES),
        "classification_counts": counts,
        "modules": [
            {"module": n, "classification": c, "evidence": e,
             "confidence": conf}
            for n, c, e, conf in MODULES],
        "backends": backends,
        "backends_missing": [b["name"] for b in backends
                             if not b["present"]],
        "caps": knob_status(),
        "plugins": _plugins(),
        "actions": list(ACTIONS),
        "surfaces": {
            "chat": "/security status|caps|modules|backends|plugins "
                    "(+ /sec /audit /scan /combo /enum /recon "
                    "/subbrute /chain /disclose /seed /bin /tor "
                    "/onion /breach)",
            "cli": "nm security status|caps|modules|backends|plugins "
                   "(+ nm sec/breach/av/engage)",
            "brain_tool": "security_status action=status|caps|"
                          "modules|backends|plugins|hackerone|"
                          "audit|patterns|payload|egress",
        },
        "honesty": "heuristic organs are labelled heuristic in "
                   "modules[].confidence; unknown/inconclusive "
                   "never means clean",
    }


def dispatch(action: str = "status", *, target: str = "",
             text: str = "", query: str = "", program: str = "",
             host: str = "", port: int = 443,
             limit: int = 10) -> dict[str, Any]:
    """One plain-language door over the long tail. Delegates to
    the organs; heavy/network actions say so in their result."""
    act = (action or "status").strip().lower()
    try:
        if act in ("status", ""):
            return security_status()
        if act == "caps":
            return {"ok": True, "caps": knob_status(),
                    "note": "0 = unlimited; protective defaults "
                            "are named per knob"}
        if act == "modules":
            st = security_status()
            return {"ok": True, "modules": st["modules"],
                    "classification_counts":
                        st["classification_counts"]}
        if act == "backends":
            return {"ok": True, "backends": _backends()}
        if act == "plugins":
            return {"ok": True, **_plugins()}
        if act == "hackerone":
            from .bughunter import hackerone as _h1
            if program and not query:
                return {"ok": True, "confidence": "verified",
                        **_h1.get_program_scope(
                            {"handle": program})}
            return {"ok": True, "confidence": "verified",
                    **_h1.search_disclosed_reports(
                        {"query": query or target,
                         "program": program, "limit": limit})}
        if act == "audit":
            if not target:
                return {"ok": False,
                        "error": "audit needs target= (repo path, "
                                 "git URL, or web URL)"}
            if Path(target).expanduser().is_dir() or \
                    target.startswith(("git@", "ssh://")) or \
                    target.endswith(".git"):
                from .audit_repo import audit_repo
                result = audit_repo(target)
            else:
                from .audit_web import scan_url
                result = scan_url(target)
            return {"ok": True, "confidence": "mixed",
                    "target": result.get("target"),
                    "checks_run": result.get("checks_run"),
                    "findings": result.get("findings") or [],
                    "notes": result.get("notes") or [],
                    "requests_made": result.get("requests_made")}
        if act == "patterns":
            from .audit_patterns import entropy_hits, scan_text_for_secrets
            hits = scan_text_for_secrets(text or target)
            return {"ok": True, "confidence": "heuristic",
                    "hits": [{"pattern": h.pattern,
                              "redacted": h.redacted}
                             for h in hits],
                    "entropy_hits": [
                        {"pattern": h.pattern,
                         "redacted": h.redacted}
                        for h in entropy_hits(text or target)],
                    "note": "regex/entropy shapes only — a hit "
                            "is a lead, not proof of a live secret"}
        if act == "payload":
            from .payload_inspection import inspect_payload, normalize_envelope
            verdict = inspect_payload(normalize_envelope(
                None, text=text or target))
            return {"ok": True, "confidence": "heuristic",
                    **verdict.to_dict()}
        if act == "egress":
            from .egress_audit import EgressAuditor
            decision = EgressAuditor().decide(
                host or target, int(port or 443))
            return {"ok": True, "confidence": "verified",
                    **decision.to_dict()}
        return {"ok": False,
                "error": f"unknown action {act!r}: "
                         + "|".join(ACTIONS)}
    except Exception as exc:  # noqa: BLE001 - refusal is data
        return {"ok": False, "action": act,
                "error": f"{type(exc).__name__}: {exc}"}


# ── designed rendering (system message: framed, copyable, buttons) ──

_DIVIDER = "✦•┈๑⋅⋯ ⋯⋅๑┈•✦"


def buttons_for(view: str = "status") -> list[tuple[str, str]]:
    """Inline buttons, each landing on the exact view it names."""
    views = [("🛡 Status", "/security status"),
             ("🎛 Caps", "/security caps"),
             ("🧩 Modules", "/security modules"),
             ("🔌 Backends", "/security backends"),
             ("🧪 Plugins", "/security plugins")]
    return [(label, cmd) for label, cmd in views
            if not cmd.endswith(" " + view)]


def _frame(title: str, lines: list[str]) -> str:
    body = [f"╔══ 🛡 𝕊𝔼ℂ𝕌ℝ𝕀𝕋𝕐 — {title} ══╗", _DIVIDER, *lines,
            _DIVIDER,
            "Copy one command:",
            "`/security status`",
            "`/security caps`",
            "`/security modules`",
            "`/security backends`",
            "`/security plugins`",
            "╚══ heuristic ≠ verified — labels ride every organ ══╝"]
    return "\n".join(body)


def format_status(st: dict[str, Any] | None = None) -> str:
    st = st or security_status()
    counts = st["classification_counts"]
    lines = [
        f"🧩 modules: {st['modules_total']} "
        f"(wired {counts.get('wired', 0)} · library-only "
        f"{counts.get('library-only', 0)} · dead "
        f"{counts.get('dead', 0)})",
        f"🔌 backends missing: "
        f"{', '.join(st['backends_missing']) or 'none'}",
        f"🧪 combo adapters: "
        f"{', '.join(st['plugins']['combo_adapters'])}",
        f"🔐 forge plugins: "
        f"{', '.join(st['plugins']['forge_plugins'])}",
        "🎛 caps: NM_SECURITY_* — `/security caps` for effective "
        "values (0 = unlimited, protective defaults named)",
    ]
    for b in st["backends"]:
        mark = "✅" if b["present"] else "⚠️"
        lines.append(f"{mark} {b['name']}: {b['detail']}"
                     + (f" → {b['fix']}" if b["fix"] else ""))
    return _frame("STATUS", lines)


def format_caps(st: dict[str, Any] | None = None) -> str:
    caps = (st or security_status())["caps"]
    lines = []
    for name, row in caps.items():
        eff = row["effective"] or "unlimited"
        tag = " 🛡protective" if row["protective"] else ""
        lines.append(f"🎛 `{name}` = {eff} "
                     f"(default {row['default']}{tag})")
    lines.append("Set one: `NM_SECURITY_EVIDENCE_ITEMS_MAX=50` "
                 "in the env; 0 always means unlimited.")
    return _frame("CAPS", lines)


def format_modules(st: dict[str, Any] | None = None) -> str:
    st = st or security_status()
    lines = []
    for m in st["modules"]:
        icon = {"wired": "🔗", "library-only": "📚",
                "dead": "💀"}.get(m["classification"], "•")
        lines.append(f"{icon} {m['module']} "
                     f"[{m['classification']}·{m['confidence']}] "
                     f"{m['evidence']}")
    return _frame("MODULES", lines)


def format_backends(st: dict[str, Any] | None = None) -> str:
    st = st or security_status()
    lines = []
    for b in st["backends"]:
        mark = "✅" if b["present"] else "⚠️"
        lines.append(f"{mark} {b['name']}: {b['detail']}"
                     + (f"\n   fix: {b['fix']}" if b["fix"] else ""))
    return _frame("BACKENDS", lines)


def format_plugins(st: dict[str, Any] | None = None) -> str:
    st = st or security_status()
    p = st["plugins"]
    lines = [
        f"🧪 combo adapters ({len(p['combo_adapters'])}): "
        + ", ".join(p["combo_adapters"]),
        f"🔐 forge plugins ({len(p['forge_plugins'])}): "
        + ", ".join(p["forge_plugins"]),
        f"⚖️ confidence: {p['confidence']} — {p['note']}",
        "Run one: `/combo <email:password> <service>`",
    ]
    return _frame("PLUGINS", lines)


FORMATTERS = {"status": format_status, "caps": format_caps,
              "modules": format_modules,
              "backends": format_backends,
              "plugins": format_plugins}
