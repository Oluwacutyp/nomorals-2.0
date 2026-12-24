"""Wave-57 Browser Fleet command wiring: hand Devon a link.

Wave 56 built ``nomorals.browser_fleet`` as a standalone department
(parallel owner-registered accounts, per-account lanes + owner lane,
instant stop, fingerprints, sticky proxies, DOM/AX perception,
owner-sovereignty guards only — no moral intent screening) and left the command seam unwired
(docs/BROWSER_FLEET.md).  This module is that wiring, chat-surface
owned, following the wave-26/design pattern: one catalog kind, one
handler taking an explicit context, control/parity pin against it.

ONE natural command, every surface (owner-only — credentials):

* ``/fleet <url> [intent] [accounts a,b|all]`` — fan the link out
  in parallel to the owner's independent registered accounts,
  owner lane by default; per-account verified results, true labels.
* ``/fleet health|status`` · ``/fleet stop [all|<account>]`` ·
  ``/fleet resume`` · ``/fleet jobs`` — owner sovereignty verbs.
* ``/fleet accounts`` · ``/fleet add <id> [kind]
  [region xx] [label=secret://…]`` ·
  ``/fleet remove <id>`` — account registry; secret *refs* only,
  plaintext refused. Registration is the owner act: no attestation,
  no terms acknowledgement, no kind whitelist (``kind`` is a
  free-form owner label; legacy ``attest``/``terms`` tokens are
  accepted and ignored).
* ``/fleet demo`` — the labelled FakeDriver self-proof.  Fake is a
  demo/test seam only; it never stands in for live browsing.

Honest setup card: with no real driver configured (the default
until the integrator wires ``configure_fleet_runtime(driver=…,
secret_resolver=…)`` at boot — e.g. ``PlaywrightCDPDriver`` over a
real page factory) or no accounts registered, a run answers the
setup card naming exactly what is missing.  Nothing is faked as
live: an injected FakeDriver labels every reply a test seam, and a
real-but-unproven driver labels itself ``unverified_live``.

Tenant isolation: accounts, sessions and the live fleet instance
are per tenant (``<NM_HOME>/browser_fleet/<tenant-hash>/``,
0600 files); one tenant's accounts/stop/jobs never touch
another's.  The handler re-checks the owner gate itself (defence
in depth behind control.command_scope's personal scope).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import wait as _futures_wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from ...browser_fleet import BrowserFleet, FakeDriver, PolicyError
from ...browser_fleet.policy import is_secret_ref, redact

__all__ = [
    "FLEET_KINDS", "FLEET_VERBS", "FleetContext", "FleetResult",
    "FleetRuntime", "configure_fleet_runtime", "fleet_runtime",
    "reset_fleet_runtime", "handle_fleet_command",
    "parse_fleet_tail", "setup_card",
]

#: The one catalog kind.  Pinned against control.FLEET_COMMANDS and
#: parity.FLEET_KINDS by tests; the runtime dispatch branch is a
#: literal ``kind == "fleet"`` (registry-coverage extractor).
FLEET_KINDS: tuple[str, ...] = ("fleet",)

FLEET_VERBS: tuple[str, ...] = (
    "help", "run", "open", "go", "health", "status", "stop",
    "resume", "jobs", "accounts", "add", "remove", "demo",
)

_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ACCOUNTS_OPT_RE = re.compile(
    r"\baccounts?\s+([A-Za-z0-9_,-]+|all)\b", re.I)
_LANE_OPT_RE = re.compile(r"\blane\s+(owner|background)\b", re.I)
_DEFAULT_WAIT_S = 90.0


@dataclass(frozen=True)
class FleetContext:
    """Who is asking, where — built by the dispatcher.  Tenant and
    authority derive from this; the handler never guesses."""

    platform: str = "whatsapp"
    chat_id: str = ""
    chat_kind: str = "dm"          # dm | group | channel
    sender_id: str = ""
    is_owner: bool = False
    tenant_id: str = ""
    home: str | Path | None = None  # NM_HOME override (tests)

    @property
    def tenant(self) -> str:
        if self.tenant_id:
            return self.tenant_id
        if self.chat_kind in ("group", "channel") and self.chat_id:
            return f"{self.platform}:{self.chat_id}"
        return f"{self.platform}:user:{self.sender_id or self.chat_id}"

    @property
    def home_path(self) -> Path:
        if self.home is not None:
            return Path(self.home).expanduser()
        return Path(os.environ.get("NM_HOME")
                    or Path.home() / ".nomorals").expanduser()


@dataclass(frozen=True)
class FleetResult:
    ok: bool
    action: str
    reply: str
    data: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------ runtime seam

@dataclass
class FleetRuntime:
    """Boot-time wiring seam.  ``driver=None`` is the honest
    default: no real browsing is configured, runs answer the setup
    card.  The integrator passes a real driver (PlaywrightCDPDriver
    over a page factory, or Devon's browser daemon adapted to the
    BrowserDriver contract) plus the vault secret resolver."""

    driver: Any = None
    secret_resolver: Any = None
    profile: str = "auto"
    rate_limit_s: float = 1.0

    @property
    def driver_label(self) -> str:
        if self.driver is None:
            return "none configured"
        name = getattr(self.driver, "name", type(self.driver).__name__)
        if isinstance(self.driver, FakeDriver) or name == "fake":
            return "fake (demo/test seam — NOT live browsing)"
        if getattr(self.driver, "unverified_live", True):
            return f"{name} (wired, live-unverified)"
        return str(name)


_RUNTIME = FleetRuntime()
_RUNTIME_LOCK = threading.Lock()


def configure_fleet_runtime(*, driver: Any = None,
                            secret_resolver: Any = None,
                            profile: str = "auto",
                            rate_limit_s: float = 1.0) -> FleetRuntime:
    """Wire the real driver/resolver at boot.  Existing per-tenant
    fleets are dropped so the next command rebuilds on the new
    driver with the persisted account registry."""
    global _RUNTIME
    with _RUNTIME_LOCK:
        _RUNTIME = FleetRuntime(driver=driver,
                                secret_resolver=secret_resolver,
                                profile=profile,
                                rate_limit_s=rate_limit_s)
        _drop_all_stores()
        return _RUNTIME


def fleet_runtime() -> FleetRuntime:
    return _RUNTIME


def reset_fleet_runtime() -> None:
    configure_fleet_runtime()


# ------------------------------------------------------------ tenant store

class _TenantStore:
    """One tenant's persisted accounts + live fleet (built lazily
    once a driver is configured)."""

    def __init__(self, home: Path, tenant: str):
        digest = hashlib.sha256(tenant.encode()).hexdigest()[:16]
        self.root = home / "browser_fleet" / digest
        self.accounts_path = self.root / "accounts.json"
        self.fleet: BrowserFleet | None = None
        self.last_jobs: dict[str, Any] = {}   # account -> Future
        self.last_label: str = ""
        self._lock = threading.Lock()

    # -- persisted account registry (refs only, 0600)
    def load_accounts(self) -> list[dict]:
        try:
            raw = json.loads(self.accounts_path.read_text("utf-8"))
        except (OSError, ValueError):
            return []
        rows = raw.get("accounts") if isinstance(raw, dict) else None
        return [r for r in (rows or []) if isinstance(r, dict)
                and _ACCOUNT_ID_RE.match(str(r.get("account_id", "")))]

    def save_accounts(self, rows: list[dict]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        tmp = self.accounts_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"accounts": rows}, indent=1),
                       encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.accounts_path)

    def ensure_fleet(self, runtime: FleetRuntime) -> BrowserFleet | None:
        """The live fleet, or None when no driver is configured
        (setup-card territory — never a silent fake)."""
        if runtime.driver is None:
            return None
        with self._lock:
            if self.fleet is None:
                fleet = BrowserFleet(
                    driver=runtime.driver, profile=runtime.profile,
                    state_dir=self.root / "sessions",
                    secret_resolver=runtime.secret_resolver,
                    rate_limit_s=runtime.rate_limit_s)
                for row in self.load_accounts():
                    # Legacy rows may carry owner_attested /
                    # site_terms_acknowledged; ignored — no gate.
                    fleet.add_account(
                        row["account_id"], kind=row.get("kind", "own"),
                        credential_refs=dict(
                            row.get("credential_refs") or {}),
                        region=row.get("region") or None)
                self.fleet = fleet
            return self.fleet

    def drop(self) -> None:
        with self._lock:
            fleet, self.fleet = self.fleet, None
            self.last_jobs = {}
        if fleet is not None:
            try:
                fleet.shutdown()
            except Exception:  # noqa: BLE001 - teardown best effort
                pass


_STORES: dict[tuple[str, str], _TenantStore] = {}
_STORES_LOCK = threading.Lock()


def _store_for(ctx: FleetContext) -> _TenantStore:
    key = (str(ctx.home_path), ctx.tenant)
    with _STORES_LOCK:
        store = _STORES.get(key)
        if store is None:
            store = _STORES[key] = _TenantStore(ctx.home_path, ctx.tenant)
        return store


def _drop_all_stores() -> None:
    with _STORES_LOCK:
        stores = list(_STORES.values())
        _STORES.clear()
    for store in stores:
        store.drop()


# ------------------------------------------------------------ parsing

def _normalise_url(raw: str) -> str | None:
    """A handed link: full URL, or a bare domain (https assumed).
    Credentials in the URL are refused (they would leak into logs
    and replies); non-http(s) schemes are refused."""
    raw = (raw or "").strip().strip("<>")
    if not raw or any(c.isspace() for c in raw):
        return None
    if "://" not in raw:
        if "." not in raw.split("/")[0]:
            return None
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return raw


def parse_fleet_tail(tail: str) -> dict[str, Any]:
    """Parse the tail into {verb, url, intent, accounts, lane, rest}.
    A leading URL (or bare domain) is the natural hand-a-link form."""
    text = (tail or "").strip()
    out: dict[str, Any] = {"verb": "help", "url": "", "intent": "",
                           "accounts": None, "lane": "owner",
                           "rest": ""}
    if not text:
        return out
    head, _, rest = text.partition(" ")
    verb = head.lower()
    if verb in FLEET_VERBS:
        out["verb"] = verb
        out["rest"] = rest.strip()
        if verb in ("run", "open", "go"):
            url_raw, _, intent = out["rest"].partition(" ")
            out["url"] = _normalise_url(url_raw) or ""
            out["intent"] = intent.strip()
            out["verb"] = "run"
        return _extract_options(out)
    url = _normalise_url(head)
    if url:
        out.update(verb="run", url=url, intent=rest.strip(),
                   rest=text)
        return _extract_options(out)
    out.update(verb="unknown", rest=text)
    return out


def _extract_options(out: dict[str, Any]) -> dict[str, Any]:
    intent = out.get("intent", "")
    m = _ACCOUNTS_OPT_RE.search(intent)
    if m:
        picked = m.group(1).lower()
        out["accounts"] = (None if picked == "all" else
                           [a for a in picked.split(",") if a])
        intent = (intent[:m.start()] + intent[m.end():]).strip()
    m = _LANE_OPT_RE.search(intent)
    if m:
        out["lane"] = m.group(1).lower()
        intent = (intent[:m.start()] + intent[m.end():]).strip()
    out["intent"] = re.sub(r"\s+", " ", intent).strip(" ;")
    return out


# ------------------------------------------------------------ cards

_USAGE = (
    "Hand me a link: /fleet <url> [intent] [accounts a,b|all]\n"
    "  intent grammar: click \"Sign in\"; fill \"Email\" with "
    "me@example.com; fill \"Password\" with secret://fleet/main-pw; "
    "check that \"Welcome\" appears; read \"Balance\"\n"
    "  /fleet health · /fleet stop [all|<account>] · /fleet resume"
    " · /fleet jobs\n"
    "  /fleet accounts · /fleet add <id> own|disposable_test "
    "[region en-NG] [password=secret://…] · "
    "/fleet remove <id>\n"
    "  /fleet demo — labelled fake-driver self-proof (not live)")


def setup_card(store: _TenantStore, runtime: FleetRuntime, *,
               url: str = "") -> str:
    """The honest not-configured card: what is missing, how to fix
    it, and the explicit not-live label.  Never a fake run."""
    accounts = store.load_accounts()
    missing = []
    if runtime.driver is None:
        missing.append(
            "• no real browser driver is wired yet — the integrator "
            "must call configure_fleet_runtime(driver=PlaywrightCDP"
            "Driver(page_factory=…), secret_resolver=<vault>) at "
            "boot (docs/BROWSER_FLEET.md seam 1–2). Until then I "
            "will not pretend to browse.")
    if not accounts:
        missing.append(
            "• no fleet accounts registered for this tenant — add "
            "an account: /fleet add main own password=secret://fleet/main-pw "
            "(secret refs only, never plaintext).")
    if runtime.driver is not None and runtime.secret_resolver is None:
        missing.append(
            "• no secret resolver wired — accounts can browse "
            "public pages, but any secret:// fill will refuse "
            "honestly (secret_resolver_missing).")
    head = (f"🚢 Browser fleet — setup needed"
            + (f" before I can run {url}" if url else ""))
    return "\n".join([
        head,
        f"driver: {runtime.driver_label} · accounts: "
        f"{len(accounts)} · live browsing: NOT proven/configured"
        if runtime.driver is None else
        f"driver: {runtime.driver_label} · accounts: {len(accounts)}",
        *missing,
        "Try /fleet demo for the labelled fake-driver proof, or "
        "/fleet health once wired.",
        _USAGE])


def _driver_banner(runtime: FleetRuntime) -> str:
    if isinstance(runtime.driver, FakeDriver) or \
            getattr(runtime.driver, "name", "") == "fake":
        return "⚠️ FAKE driver (demo/test seam) — not live browsing.\n"
    if getattr(runtime.driver, "unverified_live", True):
        return ("⚠️ real driver wired but live-unverified — "
                "results are what the driver observed.\n")
    return ""


# ------------------------------------------------------------ verbs

def _verb_add(store: _TenantStore, runtime: FleetRuntime,
              rest: str) -> FleetResult:
    parts = rest.split()
    if not parts or not _ACCOUNT_ID_RE.match(parts[0]):
        return FleetResult(False, "add",
                           "usage: /fleet add <id> [kind] "
                           "[region en-NG] "
                           "[label=secret://…]\n" + _USAGE)
    account_id = parts[0]
    rest_parts = parts[1:]
    # Optional free-form kind label: a bare word that is not an option.
    kind = "own"
    if rest_parts and "=" not in rest_parts[0] and \
            rest_parts[0] not in ("region", "attest", "terms"):
        kind = rest_parts[0].lower()
        rest_parts = rest_parts[1:]
    region, refs = None, {}
    tokens = iter(rest_parts)
    for tok in tokens:
        if tok in ("attest", "terms"):
            continue
        if tok == "region":
            region = next(tokens, None)
            continue
        if "=" in tok:
            label, _, value = tok.partition("=")
            if not is_secret_ref(value):
                return FleetResult(
                    False, "add",
                    f"⛔ credential {label!r} refused "
                    "(plaintext_secret_refused): secret references "
                    "only (secret://… or vault:…), never plaintext "
                    "in chat.")
            refs[label] = value
            continue
        return FleetResult(False, "add",
                           f"⛔ don't understand {tok!r}.\n" + _USAGE)
    rows = store.load_accounts()
    if any(r["account_id"] == account_id for r in rows):
        return FleetResult(False, "add",
                           f"⛔ account {account_id!r} already "
                           "registered for this tenant.")
    row = {"account_id": account_id, "kind": kind,
           "credential_refs": refs, "region": region}
    # Build the live fleet from the OLD registry first, then
    # persist + register — ensure_fleet loads persisted rows, so
    # saving first would double-register the new account.
    fleet = store.ensure_fleet(runtime)
    rows.append(row)
    store.save_accounts(rows)
    if fleet is not None:
        fleet.add_account(account_id, kind=kind,
                          credential_refs=refs, region=region)
    return FleetResult(
        True, "add",
        f"✅ fleet account {account_id!r} registered ({kind}"
        + (f", region {region}" if region else "")
        + f", credential refs: {sorted(refs) or 'none'}). "
        + ("Driver is not wired yet — /fleet <url> will show the "
           "setup card until it is."
           if runtime.driver is None else
           "Hand me a link: /fleet <url>"),
        {"account_id": account_id, "kind": kind})


def _verb_remove(store: _TenantStore, rest: str) -> FleetResult:
    account_id = rest.split()[0] if rest.split() else ""
    rows = store.load_accounts()
    kept = [r for r in rows if r["account_id"] != account_id]
    if len(kept) == len(rows):
        return FleetResult(False, "remove",
                           f"no fleet account {account_id!r} in "
                           "this tenant.")
    store.save_accounts(kept)
    if store.fleet is not None:
        store.fleet.stop_account(account_id)
        try:
            acct = store.fleet.registry.get(account_id)
            acct.enabled = False   # registry has no delete; disable
        except PolicyError:
            pass
    return FleetResult(True, "remove",
                       f"✅ fleet account {account_id!r} removed "
                       "(stopped + disabled live; gone on rebuild).")


def _verb_accounts(store: _TenantStore,
                   runtime: FleetRuntime) -> FleetResult:
    rows = store.load_accounts()
    if not rows:
        return FleetResult(True, "accounts",
                           setup_card(store, runtime),
                           {"accounts": []})
    lines = [f"🚢 fleet accounts (this tenant): {len(rows)} · "
             f"driver: {runtime.driver_label}"]
    for r in rows:
        lines.append(
            f"• {r['account_id']} ({r.get('kind', 'own')}"
            + (f", {r['region']}" if r.get("region") else "")
            + f") refs: {sorted(r.get('credential_refs') or {})}")
    return FleetResult(True, "accounts", "\n".join(lines),
                       {"accounts": [r["account_id"] for r in rows]})


def _verb_health(store: _TenantStore,
                 runtime: FleetRuntime) -> FleetResult:
    fleet = store.ensure_fleet(runtime)
    if fleet is None:
        return FleetResult(True, "health",
                           setup_card(store, runtime),
                           {"configured": False})
    h = fleet.health()
    sched = h["scheduler"]
    lines = [
        _driver_banner(runtime).rstrip(),
        f"🚢 fleet health · driver {h['driver']}"
        + (" (live-unverified)" if h["driver_unverified_live"]
           else "")
        + f" · profile {h['sizing']['profile']} "
          f"(parallel {h['sizing']['max_parallel']})",
        f"accounts {h['accounts']} · open sessions "
        f"{h['open_sessions']} · running "
        f"{sorted(sched['running']) or 'none'} · queued "
        f"{sched['queued'] or 'none'} · stopped {sched['stopped']}",
        f"jobs ok {h['metrics'].get('jobs_succeeded', 0)} / "
        f"failed {h['metrics'].get('jobs_failed', 0)} · proxies "
        f"{h['proxies']} · vision "
        f"{'wired' if h['vision_available'] else 'not wired'}",
        "stop: /fleet stop · run: /fleet <url> [intent]",
    ]
    return FleetResult(True, "health",
                       "\n".join(x for x in lines if x),
                       {"configured": True, "health": h})


def _verb_stop(store: _TenantStore, runtime: FleetRuntime,
               rest: str) -> FleetResult:
    target = (rest.split()[0] if rest.split() else "all").lower()
    fleet = store.fleet
    if fleet is None:
        return FleetResult(
            True, "stop",
            "🚢 fleet: nothing is running (no live fleet in this "
            "tenant yet) — nothing to stop.")
    if target in ("all", "fleet", "*"):
        n = fleet.stop_all()
        return FleetResult(
            True, "stop",
            f"🛑 fleet stopped instantly ({n} job(s) cancelled/"
            "signalled). New runs refuse until /fleet resume.",
            {"stopped": n})
    known = {r["account_id"] for r in store.load_accounts()}
    if target not in known:
        return FleetResult(False, "stop",
                           f"no fleet account {target!r} in this "
                           f"tenant (have: {sorted(known) or 'none'}).")
    n = fleet.stop_account(target)
    return FleetResult(True, "stop",
                       f"🛑 account {target!r} stopped ({n} job(s) "
                       "cancelled/signalled); other accounts keep "
                       "running.", {"stopped": n, "account": target})


def _verb_jobs(store: _TenantStore) -> FleetResult:
    if not store.last_jobs:
        return FleetResult(True, "jobs",
                           "🚢 fleet: no fan-out yet this session — "
                           "/fleet <url> starts one.")
    lines = [f"🚢 last fan-out: {store.last_label}"]
    for account_id, fut in sorted(store.last_jobs.items()):
        if not fut.done():
            lines.append(f"• {account_id}: running… (/fleet stop "
                         f"{account_id} to halt)")
        else:
            try:
                res = fut.result()
                lines.append(f"• {account_id}: {res.summary()}")
            except Exception as exc:  # noqa: BLE001 - true label
                lines.append(f"• {account_id}: error {exc}")
    return FleetResult(True, "jobs", "\n".join(lines))


def _verb_demo() -> FleetResult:
    from ...browser_fleet import run_self_proof
    proof = run_self_proof()
    checks = proof["checks"]
    lines = ["🧪 fleet demo — FAKE driver self-proof (in-memory "
             "web, no network, NOT live browsing):"]
    lines += [f"{'✅' if ok else '❌'} {name}"
              for name, ok in checks.items()]
    lines.append(f"live_browsing_proven: "
                 f"{proof['live_browsing_proven']} — real browsing "
                 "needs the wired driver + live proof on your host.")
    return FleetResult(bool(proof["ok"]), "demo", "\n".join(lines),
                       {"proof": proof})


def _verb_run(store: _TenantStore, runtime: FleetRuntime,
              parsed: Mapping[str, Any],
              wait_timeout_s: float) -> FleetResult:
    url, intent = parsed["url"], parsed["intent"]
    if not url:
        return FleetResult(False, "run",
                           "⛔ that link doesn't parse as an "
                           "http(s) URL (credentials in URLs are "
                           "refused).\n" + _USAGE)
    rows = store.load_accounts()
    fleet = store.ensure_fleet(runtime)
    if fleet is None or not rows:
        return FleetResult(False, "run",
                           setup_card(store, runtime, url=url),
                           {"configured": False, "url": url})
    picked = parsed["accounts"]
    known = [r["account_id"] for r in rows]
    if picked is not None:
        unknown = [a for a in picked if a not in known]
        if unknown:
            return FleetResult(
                False, "run",
                f"⛔ unknown account(s) {unknown} in this tenant "
                f"(have: {known}). Nothing ran.")
        targets = [a for a in known if a in picked]
    else:
        targets = known
    full_intent = f"go to {url}" + (f"; {intent}" if intent else "")
    lane = parsed["lane"]
    futures: dict[str, Any] = {}
    try:
        for account_id in targets:
            futures[account_id] = fleet.run_intent(
                account_id, full_intent, lane=lane)
    except PolicyError as exc:
        # compile/labelled refusal before any browser starts;
        # already-submitted accounts keep their honest futures.
        store.last_jobs, store.last_label = futures, url
        return FleetResult(
            False, "run",
            f"⛔ refused ({exc.label}): {exc}"
            + (f"\n({len(futures)} account(s) already submitted; "
               "/fleet jobs tracks them.)" if futures else
               "\nNothing ran."),
            {"label": exc.label, "submitted": sorted(futures)})
    store.last_jobs, store.last_label = futures, url
    _futures_wait(list(futures.values()), timeout=wait_timeout_s)
    lines = [_driver_banner(runtime).rstrip(),
             f"🚢 fleet → {url} · {len(targets)} account(s) in "
             f"parallel · lane {lane}"]
    all_ok = True
    data: dict[str, Any] = {"url": url, "accounts": {}}
    for account_id in targets:
        fut = futures[account_id]
        if not fut.done():
            all_ok = False
            lines.append(f"• {account_id}: still running… "
                         "(/fleet jobs · /fleet stop "
                         f"{account_id})")
            data["accounts"][account_id] = {"status": "running"}
            continue
        try:
            res = fut.result()
        except Exception as exc:  # noqa: BLE001 - true label
            all_ok = False
            lines.append(f"• {account_id}: ❌ error {redact(str(exc))}")
            data["accounts"][account_id] = {"status": "error"}
            continue
        all_ok = all_ok and res.ok
        mark = "✅" if res.ok else "❌"
        detail = ""
        if not res.ok and res.steps:
            last = res.steps[-1]
            if last.detail:
                detail = f" — {redact(last.detail)[:160]}"
        lines.append(f"• {account_id}: {mark} {res.summary()}{detail}")
        for name, value in (res.extracted or {}).items():
            lines.append(f"    {name}: {redact(str(value))[:200]}")
        data["accounts"][account_id] = {
            "status": "ok" if res.ok else "failed",
            "label": res.label, "final_url": res.final_url,
            "extracted": {k: redact(str(v))
                          for k, v in (res.extracted or {}).items()}}
    return FleetResult(all_ok, "run",
                       "\n".join(x for x in lines if x), data)


# ------------------------------------------------------------ entry

def handle_fleet_command(kind: str, tail: str, ctx: FleetContext, *,
                         runtime: FleetRuntime | None = None,
                         wait_timeout_s: float = _DEFAULT_WAIT_S
                         ) -> FleetResult | None:
    """Dispatch one /fleet invocation.  None for kinds we don't own;
    every fleet invocation answers non-empty (parity no-silence)."""
    if str(kind or "").strip().lower() not in FLEET_KINDS:
        return None
    if not ctx.is_owner:
        return FleetResult(
            False, "denied",
            "that one's just for the owner. (The fleet runs the "
            "owner's own accounts and credentials.)")
    runtime = runtime if runtime is not None else _RUNTIME
    store = _store_for(ctx)
    parsed = parse_fleet_tail(tail)
    verb = parsed["verb"]
    try:
        if verb == "help":
            fleet = store.ensure_fleet(runtime)
            if fleet is None or not store.load_accounts():
                return FleetResult(True, "help",
                                   setup_card(store, runtime))
            return _verb_health(store, runtime)
        if verb == "run":
            return _verb_run(store, runtime, parsed, wait_timeout_s)
        if verb in ("health", "status"):
            return _verb_health(store, runtime)
        if verb == "stop":
            return _verb_stop(store, runtime, parsed["rest"])
        if verb == "resume":
            if store.fleet is not None:
                store.fleet.resume()
            return FleetResult(True, "resume",
                               "🚢 fleet resumed — hand me a link: "
                               "/fleet <url>")
        if verb == "jobs":
            return _verb_jobs(store)
        if verb == "accounts":
            return _verb_accounts(store, runtime)
        if verb == "add":
            return _verb_add(store, runtime, parsed["rest"])
        if verb == "remove":
            return _verb_remove(store, parsed["rest"])
        if verb == "demo":
            return _verb_demo()
        return FleetResult(False, "unknown",
                           f"⛔ /fleet doesn't know "
                           f"{parsed['rest'].split()[0]!r}.\n" + _USAGE)
    except PolicyError as exc:
        return FleetResult(False, verb,
                           f"⛔ refused ({exc.label}): {exc}",
                           {"label": exc.label})
    except Exception as exc:  # noqa: BLE001 - never silent
        return FleetResult(False, verb,
                           f"⛔ fleet error ({type(exc).__name__}): "
                           f"{redact(str(exc))[:200]}")
