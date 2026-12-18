"""One general command that installs every missing model.

``/models`` bare/install installs everything missing in the unified
registry; verbs status/plan/verify/repair/force/uninstall/purge/
update/learners/help; named subsets; unknown names honest error.
Commands individually copyable. Never raises.
"""
from __future__ import annotations


def _usage(mp):
    return ("📦 models — unified provisioning registry\n"
            "status: `/models status`\n"
            "plan (dry-run): `/models plan`\n"
            "install everything missing: `/models install`\n"
            "install one: `/models install <name>`\n"
            "force: `/models force <name>`\n"
            "repair: `/models repair <name>`\n"
            "verify: `/models verify`\n"
            "purge bytes: `/models purge <name>`\n"
            "drift: `/models update`\n"
            "learners: `/models learners`\n"
            "names: " + ", ".join(mp.ALL_IDS))


def control_models(tail: str = "", *, context=None) -> str:
    try:
        from ..tools import models_provision as mp
        args = (tail or "").strip().lower().split() or ["install"]
        verb, rest = args[0], args[1:]
        force = "--force" in rest or verb == "force"
        rest = [a for a in rest if a != "--force"]
        if verb == "help":
            return _usage(mp)
        if verb == "status":
            return mp.full_status_text(rest or None)
        if verb in ("plan", "dry-run"):
            return mp.plan_text(mp.plan_models(rest or None, force_profile=force))
        if verb == "learners":
            lines = ["📦 models — learners (status only):"]
            lines += [f"• {r['job']}: {r['status']} — {r['detail']}"
                      for r in mp.learner_status()]
            return "\n".join(lines)
        if verb == "verify":
            # Depth is a real argument, not decoration: `--depth full`
            # (or a bare `full`/`smoke`/`quick` token) reaches
            # verify_models instead of silently defaulting to smoke.
            depth = ""
            rest2 = []
            for tok in rest:
                if tok.startswith("--depth="):
                    depth = tok.split("=", 1)[1]
                elif tok == "--depth":
                    depth = "next"
                elif depth == "next":
                    depth = tok
                elif tok in ("quick", "smoke", "full"):
                    depth = tok
                else:
                    rest2.append(tok)
            if depth in ("next", ""):
                depth = ""
            result = mp.verify_models(rest2 or None,
                                      depth=depth or None)
            lines = ["📦 models — verify"
                     + (f" (depth {depth})" if depth else "")]
            lines += [f"• {n}: {r['status']} — {r['detail']}"
                      for n, r in result["backends"].items()]
            lines.append(result["verdict"])
            return "\n".join(lines)
        if verb in ("uninstall", "purge"):
            if not rest:
                return "purge what? `/models purge <name>` (explicit names only)"
            result = mp.purge_models(rest)
            lines = ["📦 models — purge"]
            lines += [f"• {n}: {r['status']} — {r['detail']}"
                      for n, r in result["backends"].items()]
            if result.get("unknown"):
                lines.append("unknown: " + ", ".join(result["unknown"]))
            return "\n".join(lines)
        if verb in ("update", "drift"):
            report = mp.update_report(rest or None)
            lines = ["📦 models — drift / update report",
                     f"NM_HOME {report['nm_home']}; {report['disk_free_gb']} GB free"]
            lines += [f"• {r['id']}: {r['drift']}" for r in report["rows"] if r["drift"]]
            for svc in [k["service"] for k in report["keys"] if not k["present"]]:
                lines.append(f"add key: `/keys set {svc}`")
            return "\n".join(lines)
        if verb in ("install", "force", "repair") or verb in mp.ALL_IDS or verb == "all":
            names = rest if verb in ("install", "force", "repair") else args
            # Inside a background chat job (slice 36) the install
            # reports each backend and honours the job's cancel flag
            # — provision_models already takes both; the chat path
            # never wired them, so an install was opaque and
            # unstoppable. Outside a job both stay None: the CLI and
            # the synchronous paths behave exactly as before.
            progress = cancel = None
            try:
                from ..core.jobs import current_job, report_progress

                _job = current_job()
                if _job is not None:
                    def _progress(name, rep):
                        report_progress(
                            f"models: {name} — "
                            f"{(rep or {}).get('status', '')}")

                    progress = _progress
                    cancel = lambda: bool(_job.cancel_requested)
            except Exception:  # noqa: BLE001 - progress never breaks install
                progress = cancel = None
            result = mp.provision_models(names or None, force=force,
                                         repair=verb == "repair", context=context,
                                         progress=progress, cancel=cancel)
            return mp.models_report_text(result)
        return _usage(mp) + f"\nunknown: {verb}"
    except Exception as exc:  # noqa: BLE001
        return f"📦 /models failed: {exc}"
