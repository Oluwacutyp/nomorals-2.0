"""GoldenSwing external observation feed (Focus 4).

The Wave 15 supervisor was a pipe with nothing flowing through
it: nothing ever called ``ingest_banner``.  This module is the
feed.  The finding, verified by reading the bundle code before
designing anything:

* No bundle carries a failure/health state field.  The desk bundle
  (``gs-desk-card``) carries a day, a caption, and a PNG — nothing
  about GoldenSwing's health.  The state bundle (``journal-state``)
  carries a trade journal (``trade_journal.jsonl``) and a
  deterministic journal (``deterministic.gsj``, payloads never
  decoded) — trade evidence, not a health log.
* What the bundles DO carry, honestly, is failure-shaped evidence
  about the external GoldenSwing's output: a bundle that fails
  verification, a journal with unreadable lines, a bundle with no
  journal member at all, and — over time — the absence of any new
  bundle.  Those are the feed's signals, and this watcher is the
  reader that turns them into coalesced owner banners through the
  supervisor's ``ingest_banner``.

Two entry points, both built:

1. :class:`GoldenSwingBundleWatcher.check` — a scheduled scan
   (the ``goldenswing watch`` scheduler job, every 15m by default)
   that locates the newest state bundle through the existing
   ``goals.providers`` reader, processes a NEW bundle exactly once,
   and evaluates freshness on every run.  A fresh bundle is also a
   heartbeat: it notes a beat on the supervisor, so the external
   hang watchdog has something to watch.
2. :func:`report_desk_bundle_failure` — the arrival hook: when a
   desk bundle lands through the inbound-artifact hook and fails
   verification, the hook reports it here instead of only logging
   a warning.

Observation only, throughout: the watcher never spawns, restarts,
or kills anything, and an external GoldenSwing has no registry row
for any kill path to find.  A banner is delivered at most once per
new bundle (the coalescer dedupes repeats of the same failure,
and the watcher remembers which bundles it already processed).
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

_log = logging.getLogger(__name__)

__all__ = [
    "GoldenSwingBundleWatcher",
    "ensure_goldenswing_watch_job",
    "report_desk_bundle_failure",
]

#: Scheduler job name for the bundle watch scan.
GS_WATCH_JOB = "goldenswing watch"

#: Default cadence for the watch scan (env ``NM_GS_WATCH_SPEC``
#: overrides — same "every 15m" shape as the trading pipeline tick).
DEFAULT_WATCH_SPEC = "every 15m"


def report_desk_bundle_failure(supervisor: Any,
                               result: dict[str, Any]) -> dict[str, Any]:
    """A desk bundle that failed verification, reported as a banner.

    Called from the inbound-artifact hook when ``land_desk_draft``
    returns an ``error``: the bundle CLAIMED the desk kind but
    failed verification or was missing a member, so GoldenSwing
    exported something broken.  A non-desk bundle (``desk`` False)
    or a successful landing is not a failure and reports nothing.
    Best-effort: a supervisor that cannot take the banner (or no
    supervisor at all) yields ``reported: False`` with the reason,
    never a raise — the landing path must not break on reporting.
    """
    if supervisor is None:
        return {"reported": False, "reason": "no supervisor attached"}
    if not isinstance(result, dict) or not result.get("desk"):
        return {"reported": False, "reason": "not a desk bundle"}
    if not result.get("error"):
        return {"reported": False, "reason": "landing was not an error"}
    try:
        out = supervisor.ingest_banner(
            "GoldenSwing desk bundle failed verification",
            f"GoldenSwing exported a desk bundle that failed "
            f"verification: {result.get('error')}. No draft was "
            f"landed for it.",
            kind="goldenswing_failure",
            source="goldenswing-external")
        return {"reported": True, "banner": out}
    except Exception as exc:  # noqa: BLE001 - reporting never breaks landing
        _log.warning("goldenswing desk-bundle failure not reported: %s",
                     exc)
        return {"reported": False, "reason": f"{type(exc).__name__}: {exc}"}


class GoldenSwingBundleWatcher:
    """Scheduled reader of GoldenSwing state bundles.

    ``check(db)`` locates the newest ``journal-state`` bundle in
    the artifact store (the ``goals.providers`` reader — manifest
    kind checked first, ``verify_bundle`` before any member is
    read, a failed newest bundle is a fact, never a skip to an
    older one) and, for a bundle it has not seen before:

    * verification failed → banner "state bundle failed
      verification" (problems named);
    * verified but no trade-journal member → banner "state bundle
      has no trade journal";
    * journal unreadable lines / bad timestamps / bad P&L above
      ``bad_lines_max`` (default 0: any corrupt line banners) →
      banner "trade journal has unreadable records" (counts named);
    * otherwise → no banner, and the bundle's newest journal
      timestamp (or its creation time) is noted as an external
      heartbeat beat on the supervisor.

    Freshness, every run: when a bundle was seen before and no new
    one has arrived for longer than ``stale_after_s`` (default 48h
    — the desk card is a per-day export, so two silent days is the
    honest "may be wedged" line; 0 = off), one hang banner fires
    ("output stale — no new state bundle") until a fresh bundle
    arrives and recovers it.  The banner says "may be" — a missing
    export is weak evidence, and the text says so; it never claims
    a process is dead that might only be quiet.
    """

    def __init__(self, supervisor: Any = None, *,
                 clock: Any = None,
                 bad_lines_max: int = 0,
                 stale_after_s: float = 172800.0) -> None:
        self.supervisor = supervisor
        self._clock = clock or time.time
        self.bad_lines_max = int(bad_lines_max)
        self.stale_after_s = float(stale_after_s or 0.0)
        self._seen: dict[str, dict[str, Any]] = {}
        self._last_bundle: dict[str, Any] | None = None
        self._stale_fingerprint: str | None = None
        self._last_check: float | None = None
        self._last_result: dict[str, Any] | None = None

    # -- helpers --------------------------------------------------------

    def _now(self) -> float:
        return float(self._clock())

    def _ingest(self, supervisor: Any, title: str, body: str, *,
                kind: str = "goldenswing_failure") -> dict[str, Any]:
        if supervisor is None:
            return {"reported": False, "reason": "no supervisor attached"}
        try:
            out = supervisor.ingest_banner(
                title, body, kind=kind, source="goldenswing-external")
            return {"reported": True, "banner": out}
        except Exception as exc:  # noqa: BLE001 - a banner never breaks the watch
            _log.warning("goldenswing watch banner not delivered: %s", exc)
            return {"reported": False,
                    "reason": f"{type(exc).__name__}: {exc}"}

    def _note_beat(self, supervisor: Any, ts: float | None) -> None:
        if supervisor is None or ts is None:
            return
        note = getattr(supervisor, "note_external_beat", None)
        if callable(note):
            try:
                note(float(ts), source="state-bundle")
            except Exception:  # noqa: BLE001 - a beat never breaks the watch
                _log.warning("goldenswing watch beat not noted",
                             exc_info=True)

    def _recover_stale(self, supervisor: Any) -> None:
        if supervisor is None or not self._stale_fingerprint:
            return
        try:
            supervisor.report_recovery(
                fingerprint=self._stale_fingerprint,
                note="GoldenSwing exported a fresh state bundle.")
        except Exception:  # noqa: BLE001 - recovery never breaks the watch
            _log.warning("goldenswing stale-bundle recovery not sent",
                         exc_info=True)
        self._stale_fingerprint = None

    # -- the scan -------------------------------------------------------

    def check(self, db: Any, *, supervisor: Any = None,
              now: float | None = None) -> dict[str, Any]:
        """One watch scan: process a new bundle, evaluate freshness.

        Returns what happened: whether a bundle was found, whether
        it was new, every finding (each with its banner outcome),
        and the freshness verdict.  Never raises for a missing db,
        a missing bundle, or a banner that would not deliver — those
        are findings, not errors."""
        at = float(now if now is not None else self._now())
        self._last_check = at
        sup = supervisor if supervisor is not None else self.supervisor
        findings: list[dict[str, Any]] = []
        if db is None:
            result = {"ok": True, "found": False, "new": False,
                      "findings": findings,
                      "reason": "no database — no artifact store to scan",
                      "stale": False, "checked_at": at}
            self._last_result = result
            return result
        try:
            from ..goals.providers import (
                GS_JOURNAL_BASENAME,
                _gs_journal_stats,
                _locate_gs_state_bundle,
            )
        except Exception as exc:  # noqa: BLE001 - the reader is optional
            result = {"ok": False, "found": False, "new": False,
                      "findings": findings,
                      "reason": f"bundle reader unavailable: {exc}",
                      "stale": False, "checked_at": at}
            self._last_result = result
            return result
        try:
            located = _locate_gs_state_bundle(db)
        except Exception as exc:  # noqa: BLE001 - a failed scan is a finding
            result = {"ok": False, "found": False, "new": False,
                      "findings": findings,
                      "reason": f"bundle scan failed: "
                                f"{type(exc).__name__}: {exc}",
                      "stale": False, "checked_at": at}
            self._last_result = result
            return result
        if located is None:
            result = self._freshness(at, sup, findings)
            result.update({"ok": True, "found": False, "new": False})
            self._last_result = result
            return result
        art = located["artifact"]
        artifact_id = str(getattr(art, "id", "") or "")
        manifest = located.get("manifest") or {}
        created_at = manifest.get("created_at")
        try:
            created_ts = float(created_at) if created_at is not None \
                else None
        except (TypeError, ValueError):
            created_ts = None
        is_new = artifact_id not in self._seen
        bundle: dict[str, Any] = {
            "artifact_id": artifact_id, "created_at": created_ts,
            "verified": bool(located.get("verified")),
            "problems": list(located.get("problems") or []),
            "journal_last_ts": None, "journal_records": None,
            "unreadable_lines": None,
        }
        if is_new:
            self._seen[artifact_id] = bundle
            self._last_bundle = bundle
            self._recover_stale(sup)
            if not bundle["verified"]:
                problems = "; ".join(bundle["problems"]) or \
                    "verification failed"
                findings.append({
                    "kind": "bundle_unverified",
                    "banner": self._ingest(
                        sup, "GoldenSwing state bundle failed "
                             "verification",
                        f"The newest GoldenSwing state bundle "
                        f"({artifact_id}) failed verification: "
                        f"{problems}. No reading was taken from it — "
                        f"a tampered newest export is a fact about "
                        f"the evidence, and no older bundle was "
                        f"substituted.")})
            else:
                members = located.get("members") or {}
                found = None
                for name, data in members.items():
                    if name == GS_JOURNAL_BASENAME or \
                            name.rsplit("/", 1)[-1] == GS_JOURNAL_BASENAME:
                        found = (name, data)
                        break
                if found is None:
                    findings.append({
                        "kind": "bundle_no_journal",
                        "banner": self._ingest(
                            sup, "GoldenSwing state bundle has no "
                                 "trade journal",
                            f"The newest verified GoldenSwing state "
                            f"bundle ({artifact_id}) carries no "
                            f"{GS_JOURNAL_BASENAME} member — "
                            f"GoldenSwing exported an incomplete "
                            f"state bundle.")})
                else:
                    stats = _gs_journal_stats(found[1], since=0.0)
                    bundle["journal_last_ts"] = stats.get("last_ts")
                    bundle["journal_records"] = stats.get(
                        "journal_records")
                    bad = int(stats.get("unreadable_lines") or 0) \
                        + int(stats.get("unreadable_ts") or 0) \
                        + int(stats.get("bad_pnl") or 0)
                    bundle["unreadable_lines"] = bad
                    beat_ts = stats.get("last_ts") or created_ts
                    self._note_beat(sup, beat_ts)
                    if bad > self.bad_lines_max:
                        findings.append({
                            "kind": "journal_unreadable",
                            "unreadable": bad,
                            "banner": self._ingest(
                                sup, "GoldenSwing trade journal has "
                                     "unreadable records",
                                f"The newest GoldenSwing state bundle "
                                f"({artifact_id}) carries a trade "
                                f"journal with {bad} unreadable "
                                f"record(s) "
                                f"({stats.get('unreadable_lines')} "
                                f"unreadable lines, "
                                f"{stats.get('unreadable_ts')} "
                                f"unusable timestamps, "
                                f"{stats.get('bad_pnl')} bad P&L "
                                f"values) out of "
                                f"{stats.get('journal_records')} "
                                f"records — GoldenSwing's own export "
                                f"is corrupt.")})
        else:
            bundle = self._seen[artifact_id]
            self._last_bundle = bundle
        result = self._freshness(at, sup, findings)
        result.update({"ok": True, "found": True, "new": is_new,
                       "bundle": {k: v for k, v in bundle.items()},
                       "seen_bundles": len(self._seen)})
        self._last_result = result
        return result

    def _freshness(self, at: float, sup: Any,
                   findings: list[dict[str, Any]]) -> dict[str, Any]:
        """Staleness verdict: no new bundle for longer than
        ``stale_after_s``.  One hang banner, latched until a fresh
        bundle recovers it; silence with no bundle ever seen is
        "nothing to watch yet", not a hang."""
        stale = False
        last_activity: float | None = None
        if self._last_bundle is not None:
            last_activity = self._last_bundle.get("journal_last_ts") \
                or self._last_bundle.get("created_at")
        if (self.stale_after_s > 0 and last_activity is not None
                and at - float(last_activity) > self.stale_after_s):
            stale = True
            if self._stale_fingerprint is None:
                age_h = (at - float(last_activity)) / 3600.0
                findings.append({
                    "kind": "bundle_stale",
                    "banner": self._ingest(
                        sup, "GoldenSwing output stale — no new "
                             "state bundle",
                        f"No new GoldenSwing state bundle in "
                        f"{age_h:.1f}h (last activity "
                        f"{float(last_activity):.0f}). The external "
                        f"GoldenSwing may be wedged — or it may "
                        f"simply not be exporting. Observed only: "
                        f"nothing was killed or restarted.",
                        kind="goldenswing_hang")})
                banner = findings[-1]["banner"]
                inner = banner.get("banner") or {}
                if isinstance(inner, dict):
                    self._stale_fingerprint = inner.get("fingerprint")
        return {"findings": findings, "stale": stale,
                "last_activity": last_activity,
                "checked_at": at}

    # -- health ---------------------------------------------------------

    def status(self) -> dict[str, Any]:
        return {"watcher": True,
                "bad_lines_max": self.bad_lines_max,
                "stale_after_s": float(self.stale_after_s),
                "seen_bundles": len(self._seen),
                "last_bundle": (dict(self._last_bundle)
                                if self._last_bundle else None),
                "stale_banner_active": self._stale_fingerprint is not None,
                "last_check": self._last_check,
                "last_result": self._last_result}


def ensure_goldenswing_watch_job(scheduler: Any, *,
                                 spec: str | None = None) -> Any:
    """Register the durable bundle-watch job.  Idempotent by name —
    the ``ensure_job`` pattern every other trading job uses.  The
    job calls the ``trading`` tool (``goldenswing_watch`` action),
    which resolves the watcher + supervisor from the runtime
    context at fire time.  Cadence: ``NM_GS_WATCH_SPEC`` or
    ``every 15m``.  Best-effort: never raises."""
    if scheduler is None:
        return None
    try:
        from ..scheduler.ensure import ensure_job

        wanted = str(spec or os.environ.get(
            "NM_GS_WATCH_SPEC", "") or "").strip() or DEFAULT_WATCH_SPEC
        return ensure_job(scheduler, GS_WATCH_JOB, wanted, "tool",
                          {"tool": "trading",
                           "args": {"action": "goldenswing_watch"}},
                          routine=True, overlap_policy="skip")
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
