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
            if verb == "disk":
                return self._control_storage_disk(rest)
            return ("usage: `/storage` · `/storage check [full]` · "
                    "`/storage vacuum [yes]` · `/storage optimize` · "
                    "`/storage migrations` · `/storage backups` · "
                    "`/storage prune [dry-run|run yes]` · "
                    "`/storage disk [cleanup [run yes]|recover|sparse]`")
        except Exception as exc:  # noqa: BLE001 - never crash the chat
            return f"storage command failed: {exc}"


    def _control_storage_disk(self, rest: list[str]) -> str:
        """``/storage disk`` — the wave-62 disk-resilience surface
        (same runtime both chat surfaces ride, so Telegram and
        WhatsApp answer identically): free vs whole-update need
        (snapshot + pack + checkout + headroom), largest own
        consumers, quota profile; ``cleanup`` is the dry-run list,
        ``cleanup run yes`` executes it exactly once; ``recover``
        diagnoses a partial pull and shows the safe resume route;
        ``sparse`` shows the small-host clone/update commands.
        Protected state/credentials/owner files are never listed
        as cleanup entries."""
        from ...core import disk_resilience, diskspace
        from ...storage.health import format_storage_reply

        settings = getattr(self.context, "settings", None)
        home = getattr(settings, "home_path", None)
        if home is None:
            return "storage disk unavailable: no home on this context."
        repo = disk_resilience.resolve_repo_dir()
        sub = rest[0] if rest else "status"
        if sub == "sparse":
            plan = disk_resilience.sparse_clone_plan(
                "<remote-url>",
                str((repo.parent / (repo.name + "-sparse"))
                    if repo else "devon-sparse"))
            cmds = [" ".join(c) for c in plan["commands"]]
            return format_storage_reply(
                {"extra": {
                    "route": "depth-1 sparse clone, runtime "
                             "identical; docs/tests/videos "
                             "unfetched until asked",
                    "commands": " && ".join(cmds),
                    "update": " ".join(plan["update_command"]),
                    "dev material": "git sparse-checkout add "
                                    "docs tests · git fetch "
                                    "--unshallow"}},
                title="storage disk — sparse (small-host) route",
                commands=["/storage disk", "/storage disk cleanup",
                          "/storage disk recover"])
        if sub == "recover":
            if repo is None:
                return ("storage disk recover: no git checkout "
                        "found on this host (package install) — "
                        "nothing partial to diagnose.")
            diag = disk_resilience.diagnose_partial_update(repo)
            plan = disk_resilience.recovery_plan(diag, home=home)
            steps = "; ".join(
                f"{st['action']}: {st.get('why', '')}"
                for st in plan["steps"])
            return format_storage_reply(
                {"extra": {
                    "damage": diag["damage"],
                    "dirty tracked": diag["dirty_tracked"],
                    "tmp_pack leftovers": len(diag["tmp_pack"]),
                    "fsck": "ok" if diag["fsck_ok"] else
                            (diag["fsck_detail"][:120] or "failed"),
                    "route": plan["route"], "steps": steps,
                    "never delete": ", ".join(
                        plan["never_delete"])}},
                title="storage disk — partial-update recovery",
                commands=["/storage disk", "/storage disk cleanup",
                          "/storage disk sparse"])
        quota = disk_resilience.quota_for(
            str(getattr(settings, "profile", "") or ""),
            total_bytes=disk_resilience._volume_total(home))
        if sub == "cleanup":
            run = "run" in rest
            if run and "yes" not in rest:
                run = False
            result = disk_resilience.rotate_own(
                home, repo, quota=quota, dry_run=not run)
            plan, outcome = result["plan"], result["outcome"]
            listing = "; ".join(
                f"{e['kind']} {e['path']} "
                f"({diskspace.human_bytes(int(e['bytes']))})"
                for e in plan["entries"][:8]) or "nothing over quota"
            extra = {
                "quota profile": quota.profile,
                "plan": plan["plan_id"],
                "entries": listing,
                "would free": diskspace.human_bytes(
                    int(plan["bytes_total"])),
                "protected": "data/state/credentials/sessions/"
                             "config/owner files never listed"}
            if run:
                extra["result"] = (
                    f"deleted {outcome['files_deleted']} file(s), "
                    f"freed {diskspace.human_bytes(int(outcome['bytes_freed']))}"
                    + (" (already done — exactly-once ledger)"
                       if outcome["already_done"] else "")
                    + (f", {outcome['errors']} error(s)"
                       if outcome["errors"] else ""))
            return format_storage_reply(
                {"extra": extra},
                title=("storage disk cleanup done" if run
                       else "storage disk cleanup (dry-run)"),
                commands=["/storage disk cleanup",
                          "/storage disk cleanup run yes",
                          "/storage disk"])
        # status
        rep = diskspace.disk_report(
            home, settings.db_path,
            getattr(settings, "blob_dir", None))
        est = disk_resilience.update_need_estimate(
            snapshot_bytes=int(rep["snapshot_bytes"]), repo_dir=repo)
        consumers = disk_resilience.own_consumers(home, repo)
        kinds = "; ".join(
            f"{k} {diskspace.human_bytes(int(v['bytes']))}"
            for k, v in list(consumers["kinds"].items())[:6])
        largest = "; ".join(
            f"{c['kind']} {c['path']} "
            f"({diskspace.human_bytes(int(c['bytes']))})"
            for c in consumers["largest"][:3])
        free = int(rep["free_bytes"])
        need = int(est["need_bytes"])
        return format_storage_reply(
            {"extra": {
                "free": diskspace.human_bytes(free),
                "one update needs": (
                    f"~{diskspace.human_bytes(need)} (snapshot "
                    f"{diskspace.human_bytes(int(est['snapshot_bytes']))}"
                    f" + pack {diskspace.human_bytes(int(est['pack_bytes']))}"
                    f" + checkout {diskspace.human_bytes(int(est['checkout_bytes']))}"
                    f" + headroom {diskspace.human_bytes(int(est['headroom_bytes']))})"),
                "verdict": ("LOW — short by "
                            f"{diskspace.human_bytes(need - free)}; "
                            "an update would refuse before writing"
                            if free < need else "ok"),
                "quota profile": f"{quota.profile} (reserve "
                                 f"{diskspace.human_bytes(quota.reserve_bytes)})",
                "own consumers": kinds or "none measured",
                "largest": largest or "none",
                "mode": disk_resilience.resilience_mode()}},
            title="storage disk — resilience",
            commands=["/storage disk cleanup",
                      "/storage disk recover",
                      "/storage disk sparse", "/storage"])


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
