"""RuntimeStorageMixin: the ``/storage`` chat command (owner-only).

Dashboard / check / vacuum / optimize / migrations / backups / prune
over the unified core in :mod:`nomorals.storage.health` — the same
dict ``nm storage`` and the ``storage_status`` brain tool render, so
the surfaces cannot drift. Designed system message: framed, every
command individually copyable; buttons come from the per-kind strip
in ``tgbot_buttons.PERSONAL_KIND_BUTTONS`` (this command's own next
actions + Home). Vacuum and prune-run are confirm-gated with an
explicit ``yes`` word (the button re-sends it).
"""

from __future__ import annotations

from typing import Any


class RuntimeStorageMixin:
    """RuntimeStorageMixin for :class:`PartnerRuntime`."""

    def _control_storage(self, tail: str) -> str:
        from ...storage.health import (
            format_storage_reply,
            run_housekeeping,
            storage_health,
        )

        db = getattr(self.context, "db", None)
        settings = getattr(self.context, "settings", None)
        if db is None:
            return "storage unavailable: no database on this context."
        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "status"
        rest = [p.lower() for p in parts[1:]]
        try:
            if verb in ("status", "dashboard"):
                return format_storage_reply(storage_health(db, settings))
            if verb == "check":
                full = "full" in rest
                data = storage_health(db, settings, full=full)
                return format_storage_reply(
                    data, title=f"storage check ({data['mode']})",
                    commands=["/storage check full", "/storage",
                              "/storage vacuum", "nm storage check"])
            if verb == "migrations":
                data = storage_health(db, settings)
                mig = data["migrations"]
                extra = {}
                if mig.get("history_tail"):
                    extra["recent"] = ", ".join(
                        f"v{r['version']} {r['name']}"
                        for r in mig["history_tail"])
                if mig.get("repeatable_pending"):
                    extra["repeatable pending"] = ", ".join(
                        mig["repeatable_pending"][:5])
                return format_storage_reply(
                    {**data, "extra": extra},
                    title="storage migrations",
                    commands=["/storage migrations", "/storage check full",
                              "nm storage migrations",
                              "nm db migrate-status"])
            if verb == "backups":
                data = storage_health(db, settings)
                return format_storage_reply(
                    data, title="storage backups (both systems)",
                    commands=["/backup status", "/backup list",
                              "/backup run", "/backup run local",
                              "/storage backups"])
            if verb == "optimize":
                db.optimize()
                return format_storage_reply(
                    storage_health(db, settings),
                    title="storage optimize done",
                    commands=["/storage", "/storage check full"])
            if verb == "vacuum":
                if "yes" not in rest:
                    data = storage_health(db, settings)
                    return format_storage_reply(
                        {**data, "extra": {
                            "confirm": "VACUUM rewrites the DB file to "
                            "reclaim freelist pages; it briefly locks "
                            "writes. Confirm to run it."}},
                        title="storage vacuum — confirm?",
                        commands=["/storage vacuum yes", "/storage"])
                before = storage_health(db, settings)["database"]
                db.vacuum()
                db.optimize()
                after = storage_health(db, settings)
                reclaimed = int(before.get("size_bytes") or 0) - int(
                    after["database"].get("size_bytes") or 0)
                return format_storage_reply(
                    {**after, "extra": {
                        "vacuum": f"reclaimed {reclaimed:,} bytes"}},
                    title="storage vacuum done",
                    commands=["/storage", "/storage check full"])
            if verb == "prune":
                run = "run" in rest
                if run and "yes" not in rest:
                    report = run_housekeeping(db, settings, dry_run=True)
                    return format_storage_reply(
                        {"extra": {"dry-run": _legs_summary(report),
                                   "confirm": "prune deletes per "
                                   "storage.housekeeping_* config "
                                   "(trash/orphans/exports never by "
                                   "default). Confirm to run."}},
                        title="storage prune — confirm?",
                        commands=["/storage prune run yes",
                                  "/storage prune dry-run", "/storage"])
                report = run_housekeeping(db, settings, dry_run=not run)
                return format_storage_reply(
                    {"extra": {"legs": _legs_summary(report)}},
                    title=("storage prune done" if run
                           else "storage prune (dry-run)"),
                    commands=["/storage prune dry-run",
                              "/storage prune run yes", "/storage"])
            return ("usage: `/storage` · `/storage check [full]` · "
                    "`/storage vacuum [yes]` · `/storage optimize` · "
                    "`/storage migrations` · `/storage backups` · "
                    "`/storage prune [dry-run|run yes]`")
        except Exception as exc:  # noqa: BLE001 - never crash the chat
            return f"storage command failed: {exc}"


def _legs_summary(report: dict[str, Any]) -> str:
    parts = []
    for name, leg in (report.get("legs") or {}).items():
        if isinstance(leg, dict):
            detail = leg.get("purged", leg.get("would_purge",
                                               leg.get("skipped",
                                                       leg.get("error", ""))))
            parts.append(f"{name}={detail}")
        else:
            parts.append(f"{name}={leg}")
    return "; ".join(parts) or "nothing configured"
