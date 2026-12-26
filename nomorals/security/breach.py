"""Breach exposure: HaveIBeenPwned checks + watcher (52-websites #23).

Two halves, both honest about what they can know:

* **Password check** — Pwned Passwords k-anonymity: the SHA-1 is
  computed locally, only the first 5 hash characters are sent to the
  range service, suffixes are matched client-side. The password
  itself — and the full hash — never leave the box, are never stored
  and never logged. Free, no key.
* **Account check** — the official HIBP v3 API (breachedaccount /
  breacheddomain), key-gated (``NM_OSINT_HIBP_KEY``). Full breach
  objects, so every hit names the breach, its date and the data
  classes exposed. Without a key this refuses in words — never a
  guessed answer.
* **Watcher** — the owner's own addresses (his call which), checked
  daily; a *new* breach naming a watched address pages him once
  through the Notifier. Clean days are silent.

The 14B-account corpus is HIBP's asset; Devon's answers ride that
public service or nothing — she cannot independently know a breach
happened. Her own-side value is the k-anonymity password check and
the watcher, both honest scopes.

Layering: this module is L3 (``security/``) — stdlib + ``core`` only.
The brain tools (``tools/breach.py``) and the OSINT email check
(``tools/osint_people.breach_check``) are thin surfaces over it.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..scheduler.ensure import ensure_job

__all__ = [
    "BREACH_WATCH_JOB",
    "BREACH_WATCH_SPEC",
    "BREACH_WATCH_TOOL",
    "BreachRecord",
    "BreachWatchStore",
    "check_account",
    "check_password",
    "ensure_breach_watch_job",
    "format_breach_reply",
    "run_breach_watch_tick_once",
    "valid_breach_address",
    "valid_breach_target",
]

_PWNED_RANGE_URL = "https://api.pwnedpasswords.com/range/{prefix}"
_HIBP_ACCOUNT_URL = "https://haveibeenpwned.com/api/v3/breachedaccount/{target}"
_HIBP_DOMAIN_URL = "https://haveibeenpwned.com/api/v3/breacheddomain/{target}"
_UA = "Mozilla/5.0 (compatible; NoMoralsBreach/1.0; +personal research)"

BREACH_WATCH_JOB = "breach watch"
BREACH_WATCH_TOOL = "__breach_watch_tick__"
#: Daily 05:00 local — the 02:00 slot is the backup drill's, 03:00 the
#: AV sweep's, 04:00 the airport refresh's (1st only). One watched
#: address is one HIBP call; a handful of addresses is far inside the
#: free 5k/month tier.
BREACH_WATCH_SPEC = "cron 0 5 * * *"
_STATE_NAME = "breach_watch.json"

#: A fetcher takes (url, headers) and returns (status, body text).
Fetcher = Callable[[str, dict[str, str] | None], tuple[int, str]]


# ── target shape ───────────────────────────────────────────────────────────
# One strict shape gate for every surface (organ, brain tools, query,
# endpoint, watcher store): an address is an email with exactly one
# ``@`` and a dotted domain; a target is that or a bare dotted domain.
# No spaces, no scheme, no path — those are caller mistakes, refused
# by name before any key check or network touch, never coerced.

_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_LOCAL = re.compile(r"^[a-z0-9.!#$%&'*+\-/=?^_`{|}~]+$")


def _valid_domain(domain: str) -> bool:
    if not domain or len(domain) > 253 or "." not in domain:
        return False
    labels = domain.split(".")
    if len(labels) < 2:
        return False
    for label in labels:
        if not 1 <= len(label) <= 63 or not _LABEL.match(label):
            return False
    tld = labels[-1]
    return len(tld) >= 2 and tld.isalpha()


def valid_breach_address(target: Any) -> bool:
    """True only for a strict email address (one ``@``, dotted domain)."""
    if not isinstance(target, str):
        return False
    address = target.strip().lower()
    if not address or len(address) > 254:
        return False
    if any(ch.isspace() for ch in address) or "://" in address:
        return False
    if address.count("@") != 1:
        return False
    local, _, domain = address.partition("@")
    if not 1 <= len(local) <= 64 or not _LOCAL.match(local):
        return False
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return False
    return _valid_domain(domain)


def valid_breach_target(target: Any) -> bool:
    """True for a strict email address or a bare dotted domain."""
    if not isinstance(target, str):
        return False
    value = target.strip().lower()
    if not value or any(ch.isspace() for ch in value) \
            or "://" in value:
        return False
    if "@" in value:
        return valid_breach_address(value)
    return _valid_domain(value)


def _clean_classes(value: Any) -> tuple[str, ...]:
    """Data classes: a bare string is ONE class (never its
    characters); a list keeps its string entries; anything else
    is no classes — garbage is skipped, never stringified."""
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if not isinstance(value, list):
        return ()
    return tuple(c for c in value if isinstance(c, str) and c.strip())


def _str_field(value: Any) -> str:
    return value if isinstance(value, str) else ""


# ── records ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BreachRecord:
    """One breach naming one target: name, date, what was exposed."""

    name: str
    date: str = ""
    data_classes: tuple[str, ...] = ()
    source: str = "haveibeenpwned"

    def to_dict(self) -> dict[str, Any]:
        classes = self.data_classes
        if isinstance(classes, str):
            clean: tuple[str, ...] = (classes,) if classes.strip() else ()
        elif isinstance(classes, (list, tuple)):
            clean = tuple(c for c in classes
                          if isinstance(c, str) and c.strip())
        else:
            clean = ()
        return {
            "name": _str_field(self.name),
            "date": _str_field(self.date),
            "data_classes": list(clean),
            "source": _str_field(self.source) or "haveibeenpwned",
        }

    @classmethod
    def from_dict(cls, row: Any) -> BreachRecord:
        if not isinstance(row, dict):
            return cls(name="")
        return cls(
            name=_str_field(row.get("name")),
            date=_str_field(row.get("date")),
            data_classes=_clean_classes(row.get("data_classes")),
            source=_str_field(row.get("source")) or "haveibeenpwned",
        )

    @classmethod
    def from_hibp(cls, row: Any) -> BreachRecord:
        if not isinstance(row, dict):
            return cls(name="")
        name = _str_field(row.get("Name")) or _str_field(row.get("Title"))
        date = (_str_field(row.get("BreachDate"))
                or _str_field(row.get("PublishedDate")))[:10]
        return cls(
            name=name,
            date=date,
            data_classes=_clean_classes(row.get("DataClasses")),
        )


# ── transport ──────────────────────────────────────────────────────────────


def _default_fetcher(url: str,
                     headers: dict[str, str] | None = None) -> tuple[int, str]:
    """The live fetcher: Devon's HTTP client, one GET."""
    from ..core.http import HttpClient

    resp = HttpClient().get(url, headers=headers or {})
    return (resp.status, resp.text)


def _fetch(fetcher: Fetcher | None) -> Fetcher:
    return fetcher if fetcher is not None else _default_fetcher


def _hibp_key_from_context(context: Any) -> str:
    try:
        settings = getattr(context, "settings", None) if context else None
        if settings is None:
            return ""
        osint = getattr(settings, "osint", None)
        if osint is None:
            return ""
        key = getattr(osint, "hibp_key", "")
    except Exception:  # noqa: BLE001 - a broken context is no key
        return ""
    return key.strip() if isinstance(key, str) else ""


def _fetch_checked(fetcher: Fetcher | None, url: str,
                   headers: dict[str, str],
                   service: str) -> tuple[int, str] | str:
    """One fetch, shape-checked: a fetcher that returns anything
    but ``(int status, str body)`` is upstream garbage, named —
    never unpacked blind, never coerced."""
    try:
        result = _fetch(fetcher)(url, headers)
    except Exception as exc:  # noqa: BLE001 - dead network is a fact
        return f"{service} lookup failed: {exc}"
    if not isinstance(result, tuple) or len(result) != 2:
        return (f"{service} upstream returned garbage "
                "(expected a (status, body) pair)")
    status, body = result
    if isinstance(status, bool) or not isinstance(status, int):
        return f"{service} upstream returned a garbage status"
    if not isinstance(body, str):
        return f"{service} upstream returned a garbage body"
    return status, body


# ── password check (k-anonymity) ───────────────────────────────────────────


def check_password(password: Any, *,
                    fetcher: Fetcher | None = None) -> dict[str, Any]:
    """Has this password appeared in a known breach?

    SHA-1 locally; only the first 5 hex characters travel to
    ``api.pwnedpasswords.com/range/<prefix>``; suffixes match
    client-side. The password and the full hash never leave this
    function — they are not stored, not logged, not returned.
    The password is hashed exactly as given (a spaces-only
    password is a password); a non-string is refused by name,
    never coerced. Never raises: a dead network or a garbage
    upstream reply is ``ok: False`` with the error named.
    """
    if not isinstance(password, str):
        return {"ok": False, "kind": "password", "pwned": False,
                "count": 0, "prefix": "",
                "error": "password must be a string"}
    if not password:
        return {"ok": False, "kind": "password", "pwned": False,
                "count": 0, "prefix": "",
                "error": "breach check needs a password"}
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    fetched = _fetch_checked(
        fetcher, _PWNED_RANGE_URL.format(prefix=prefix),
        {"User-Agent": _UA, "Accept": "text/plain"},
        "pwned-passwords")
    if isinstance(fetched, str):
        return {"ok": False, "kind": "password", "pwned": False,
                "count": 0, "prefix": prefix, "error": fetched}
    status, body = fetched
    if status != 200:
        return {"ok": False, "kind": "password", "pwned": False,
                "count": 0, "prefix": prefix,
                "error": f"pwned-passwords returned {status}"}
    count = 0
    for line in body.splitlines():
        if ":" not in line:
            continue
        got, _, num = line.strip().partition(":")
        if got.strip().upper() == suffix:  # exact suffix match only
            try:
                parsed = int(num.strip())
            except ValueError:
                parsed = 0  # garbage count is no count
            count = parsed if parsed > 0 else 0
            break
    return {"ok": True, "kind": "password", "pwned": count > 0,
            "count": count, "prefix": prefix, "error": ""}


# ── account check (official HIBP v3) ───────────────────────────────────────


def check_account(target: Any, *, key: Any = "",
                  fetcher: Fetcher | None = None) -> dict[str, Any]:
    """Has this email/domain appeared in a known breach?

    Full breach objects (no truncate): every hit names the breach,
    its date and the data classes exposed. 404 means clean. The
    target shape is validated first — before the key check and
    before any network touch — and non-string target/key are
    refused by name, never coerced. Without a key this refuses
    in words and names ``NM_OSINT_HIBP_KEY``. Never raises.
    """
    if not isinstance(target, str):
        return {"ok": False, "kind": "account", "target": "",
                "pwned": False, "count": 0, "breaches": [],
                "error": "target must be a string (an email or domain)"}
    target = target.strip().lower()
    if not target:
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": "breach check needs an email or domain"}
    if not valid_breach_target(target):
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": ("not a valid email or domain — give one "
                          "email (ada@example.com) or one dotted "
                          "domain (example.com), no spaces or scheme")}
    if not isinstance(key, str):
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": "HIBP API key must be a string"}
    key = key.strip()
    if not key:
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": ("no HIBP API key set — add NM_OSINT_HIBP_KEY to "
                          "~/.nomorals/.env (free, 5k calls/month, "
                          "non-commercial)")}
    is_domain = "@" not in target
    template = _HIBP_DOMAIN_URL if is_domain else _HIBP_ACCOUNT_URL
    url = template.format(target=urllib.parse.quote(target))
    fetched = _fetch_checked(fetcher, url, {
        "User-Agent": _UA, "hibp-api-key": key,
        "Accept": "application/json",
    }, "HIBP")
    if isinstance(fetched, str):
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": fetched}
    status, body = fetched
    if status == 404:
        return {"ok": True, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "note": "not found in HIBP data", "error": ""}
    if status != 200:
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": f"HIBP returned {status}"}
    try:
        data = json.loads(body)
    except ValueError as exc:
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": f"HIBP returned unparseable data: {exc}"}
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict) and isinstance(data.get("Breaches"), list):
        rows = data["Breaches"]
    else:
        return {"ok": False, "kind": "account", "target": target,
                "pwned": False, "count": 0, "breaches": [],
                "error": ("HIBP returned unparseable data: expected a "
                          "list of breaches")}
    records = []
    for row in rows:  # garbage rows are skipped, never fatal
        if not isinstance(row, dict):
            continue
        record = BreachRecord.from_hibp(row)
        if record.name.strip():
            records.append(record)
    return {"ok": True, "kind": "account", "target": target,
            "pwned": bool(records), "count": len(records),
            "breaches": [r.to_dict() for r in records],
            "note": "breach names, dates and data classes — the official "
                    "API never exposes credential content",
            "error": ""}


# ── watch store ────────────────────────────────────────────────────────────


def _default_state_path(context: Any) -> Path | None:
    try:
        settings = getattr(context, "settings", None) if context else None
        if settings is None:
            return None
        home = getattr(settings, "home_path", None) \
            or getattr(settings, "home", None)
    except Exception:  # noqa: BLE001 - a broken context is no home
        return None
    if not isinstance(home, (str, Path)) or not str(home).strip():
        return None
    return Path(home) / "data" / _STATE_NAME


def _clean_last_check(value: Any) -> float | None:
    """A stored timestamp: only a finite, non-negative number is
    one; bool/garbage/negative/non-finite is 'never checked'."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value)


def _clean_records(records: Any) -> list[BreachRecord]:
    if not isinstance(records, (list, tuple)):
        return []
    out = []
    for row in records:
        if isinstance(row, BreachRecord):
            record = row
        elif isinstance(row, dict):
            record = BreachRecord.from_dict(row)
        else:
            continue
        if isinstance(record.name, str) and record.name.strip():
            out.append(record)
    return out


class BreachWatchStore:
    """Durable watched-address list + seen-breach journal (atomic JSON).

    The journal stores breach NAMES only — never a password, never a
    hash, never credential content of any kind. Reads never create
    the file or its directory; a corrupt state file is sanitized
    field by field on load (garbage shapes are dropped, valid
    entries survive), never crashed on and never coerced.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)

    # -- persistence ------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        empty: dict[str, Any] = {"watched": [], "seen": {},
                                 "last_check": None}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - no state is a fact, not an error
            return empty
        if not isinstance(raw, dict):
            return empty
        watched_raw = raw.get("watched")
        watched = []
        if isinstance(watched_raw, list):
            for entry in watched_raw:
                if not isinstance(entry, str):
                    continue
                address = entry.strip().lower()
                if valid_breach_address(address):
                    watched.append(address)
        seen: dict[str, list[str]] = {}
        seen_raw = raw.get("seen")
        if isinstance(seen_raw, dict):
            for addr, names in seen_raw.items():
                if not isinstance(addr, str):
                    continue
                address = addr.strip().lower()
                if not valid_breach_address(address):
                    continue
                if isinstance(names, str):
                    clean = [names] if names.strip() else []
                elif isinstance(names, list):
                    clean = [n for n in names
                             if isinstance(n, str) and n.strip()]
                else:
                    continue
                seen[address] = sorted(set(clean))
        return {"watched": sorted(set(watched)), "seen": seen,
                "last_check": _clean_last_check(raw.get("last_check"))}

    def _save(self, state: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # -- watched list -----------------------------------------------------
    def list_watched(self) -> list[str]:
        return list(self._load()["watched"])

    def add(self, address: Any) -> bool:
        if not isinstance(address, str):
            return False
        address = address.strip().lower()
        if not valid_breach_address(address):
            return False
        state = self._load()
        if address in state["watched"]:
            return False
        state["watched"] = sorted(set(state["watched"]) | {address})
        self._save(state)
        return True

    def remove(self, address: Any) -> bool:
        if not isinstance(address, str):
            return False
        address = address.strip().lower()
        if not valid_breach_address(address):
            return False
        state = self._load()
        if address not in state["watched"]:
            return False
        state["watched"] = [w for w in state["watched"] if w != address]
        state["seen"].pop(address, None)
        self._save(state)
        return True

    # -- seen journal ------------------------------------------------------
    def seen_names(self, address: Any) -> list[str]:
        if not isinstance(address, str):
            return []
        return list(self._load()["seen"].get(
            address.strip().lower(), []))

    def new_breaches(self, address: Any,
                     records: Any) -> list[BreachRecord]:
        seen = set(self.seen_names(address))
        return [r for r in _clean_records(records)
                if r.name not in seen]

    def record(self, address: Any, records: Any) -> None:
        if not isinstance(address, str):
            return
        address = address.strip().lower()
        if not valid_breach_address(address):
            return
        state = self._load()
        names = sorted(set(state["seen"].get(address, []))
                       | {r.name for r in _clean_records(records)})
        state["seen"][address] = names
        self._save(state)

    def mark_checked(self, now: Any = None) -> None:
        if now is None:
            stamp: float | None = time.time()
        else:
            stamp = _clean_last_check(now)
            if stamp is None:
                return  # garbage stamp marks nothing
        state = self._load()
        state["last_check"] = stamp
        self._save(state)

    def last_check(self) -> float | None:
        return self._load()["last_check"]


# ── watcher tick ───────────────────────────────────────────────────────────


def run_breach_watch_tick_once(
    *,
    context: Any = None,
    notifier: Any = None,
    fetcher: Fetcher | None = None,
    state_path: str | Path | None = None,
    now: Any = None,
) -> dict[str, Any]:
    """One breach-watch tick. Never raises.

    Checks every watched address; a NEW breach naming one pages the
    owner once through the Notifier; a clean day — or a day with
    nothing new — is silent. Without an HIBP key the tick reports
    ``ok: False`` and publishes nothing. ``last_check`` is marked
    only when at least one address was actually checked: a tick
    where every lookup failed does not pretend it checked, and a
    garbage ``now`` is refused by name before anything is touched.
    """
    summary: dict[str, Any] = {"ok": True, "checked": [], "new": [],
                               "failed": [], "skipped": "", "error": ""}
    if now is None:
        now_f = time.time()
    else:
        cleaned = _clean_last_check(now)
        if cleaned is None:
            return {**summary, "ok": False,
                    "error": ("now must be a finite, non-negative "
                              "timestamp")}
        now_f = cleaned
    try:
        if state_path is not None and (
                not isinstance(state_path, (str, Path))
                or not str(state_path).strip()):
            return {**summary, "ok": False,
                    "error": "state_path must be a non-empty path"}
        path = (Path(state_path) if state_path is not None
                else _default_state_path(context))
        if path is None:
            return {**summary, "ok": False,
                    "error": "no home to read the watch list from"}
        store = BreachWatchStore(path)
        watched = store.list_watched()
        if not watched:
            summary["skipped"] = "no watched addresses yet"
            return summary
        key = _hibp_key_from_context(context)
        if not key:
            return {**summary, "ok": False,
                    "error": ("no HIBP API key set — add NM_OSINT_HIBP_KEY "
                              "to ~/.nomorals/.env")}
        new: list[dict[str, str]] = []
        for address in watched:
            result = check_account(address, key=key, fetcher=fetcher)
            if not result.get("ok"):
                summary["failed"].append(address)
                summary["error"] = str(result.get("error") or "")
                continue
            summary["checked"].append(address)
            records = _clean_records(result.get("breaches"))
            fresh = store.new_breaches(address, records)
            if fresh:
                store.record(address, records)
                for rec in fresh:
                    new.append({"address": address, "breach": rec.name,
                                "date": _str_field(rec.date)})
        summary["new"] = sorted({row["breach"] for row in new})
        if not summary["checked"]:
            # Every lookup failed: not a check, no last_check mark.
            return {**summary, "ok": False,
                    "error": summary["error"]
                    or "every breach lookup failed"}
        store.mark_checked(now_f)
        if summary["failed"]:
            summary["warning"] = summary.pop("error")
            summary["error"] = ""
        if new and notifier is not None:
            lines = ["new breach(es) on a watched address:"]
            for row in new:
                when = f" ({row['date']})" if row["date"] else ""
                lines.append(f"  {row['address']}: {row['breach']}{when}")
            try:
                notifier.publish(
                    "breach_watch",
                    title="new breach on a watched address",
                    body="\n".join(lines))
            except Exception as exc:  # noqa: BLE001 - named, not hidden
                return {**summary, "ok": False,
                        "error": f"notifier failed: {exc}"}
        return summary
    except Exception as exc:  # noqa: BLE001 - tick must never raise
        return {**summary, "ok": False, "error": f"{type(exc).__name__}: {exc}"}


def ensure_breach_watch_job(scheduler: Any, *,
                            spec: str = BREACH_WATCH_SPEC) -> Any | None:
    """Register the daily breach-watch job; idempotent by name.

    A job with the same name but a stale spec is replaced; a job that
    already matches is returned untouched. Best-effort — a scheduler
    that cannot store the job returns None rather than raising.
    """
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler,
            BREACH_WATCH_JOB, spec, "tool",
            {"tool": BREACH_WATCH_TOOL, "args": {}}, routine=True)
    except Exception:
        return None


# ── reply rendering ────────────────────────────────────────────────────────


def format_breach_reply(result: Any) -> str:
    """One chat/CLI rendering for any breach-check result.
    Garbage rows/counts render as what they are — nothing —
    never a crash and never invented numbers."""
    if not isinstance(result, dict) or not result.get("ok"):
        error = result.get("error") if isinstance(result, dict) else None
        return ("breach check failed: "
                + (error if isinstance(error, str) and error
                   else "breach check failed"))
    kind = result.get("kind")
    if kind == "password":
        raw_count = result.get("count")
        count = raw_count if (isinstance(raw_count, int)
                              and not isinstance(raw_count, bool)
                              and raw_count > 0) else 0
        if result.get("pwned") is True:
            seen = (f"in {count:,} known breach(es)" if count
                    else "in known breach(es)")
            return (f"🔓 this password has appeared {seen} — "
                    f"do not use it.")
        return ("✅ this password has not appeared in any known breach "
                "(Pwned Passwords, k-anonymity — only 5 hash characters "
                "ever left this box).")
    target = _str_field(result.get("target")) or "that target"
    records = _clean_records(result.get("breaches"))
    if result.get("pwned") is not True and not records:
        return (f"✅ {target} — clean, not found in HaveIBeenPwned data.")
    if not records:
        return (f"🔓 {target} appears in breach(es) "
                f"(details unavailable).")
    lines = [f"🔓 {target} appears in {len(records)} breach(es):"]
    for rec in records:
        when = f" — {rec.date}" if _str_field(rec.date) else ""
        classes = rec.to_dict()["data_classes"]
        exposed = ", ".join(classes) if classes \
            else "data classes not listed"
        lines.append(f"  • {rec.name}{when} — exposed: {exposed}")
    return "\n".join(lines)
