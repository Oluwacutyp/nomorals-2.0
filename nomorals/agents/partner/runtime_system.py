"""RuntimeSystemMixin: PartnerRuntime command group (system)."""

from __future__ import annotations

import os
import time
from typing import Any

from .failures import record_failure


class _ConnectorsChatError(Exception):
    """User-facing /connectors failure (never a traceback in chat)."""


def _render_runs_stop(row: dict[str, Any], result: dict[str, Any]) -> str:
    """Render one facade stop for /runs (public-surface fix 5).

    The facade's doctrine, in the owner's words: the organ's native
    mechanism ran first; the receipt (when one could be minted)
    records its answer. A stop that landed natively but could not
    be receipted says exactly that — the receipt never pretends to
    be the cancel, and its absence never hides one.
    """
    label = row["label"]
    receipt = result.get("receipt")
    receipt_error = result.get("receipt_error") or ""
    word = result.get("native_state") or ""
    if receipt is not None:
        state = receipt.get("receipt_state") or ""
        if state == "confirmed":
            return (f"⏹ stopped — {label}: the cancel landed and "
                    "stands on the organ's own record. Receipt: "
                    "confirmed — it rides the ticket now (the "
                    "ticket's cancel field shows it).")
        if state == "requested":
            return (f"⏹ stop requested — {label}: the organ took "
                    "the request; the work's own record carries "
                    "the final word. Receipt: requested.")
        if state == "not_found":
            return (f"{label}: nothing to stop — the organ has "
                    "no live record of it (already gone or never "
                    "started). Receipt: not_found.")
        if state == "unhonored":
            return (f"{label}: a stop was requested before, but "
                    "the work ended on its own terms anyway. "
                    "Receipt: unhonored.")
        return (f"{label}: the stop was NOT honored (receipt: "
                f"{state or 'refused'}) — "
                f"{receipt.get('detail') or 'the organ declined the cancel'}")
    landed = (word == "cancelled" or word.endswith("->cancelled")
              or word in ("cancelled_queued", "cancelled_running",
                          "requested"))
    if landed:
        return (f"⏹ stopped — {label}: the cancel landed natively, "
                f"but no receipt could be minted: {receipt_error}")
    return (f"{label}: nothing was cancelled — "
            f"{receipt_error or 'the facade returned no answer'}")


def workspace_hub_buttons(st: dict) -> list:
    """Button rows for the /workspace hub (gapfix144).

    Built from the SAME live status dict the hub text renders —
    never a hardcoded vcpu name: one pause/resume button per
    vcpu in ``details`` (label follows its live status), scale-to
    buttons for the envelope points that differ from the current
    count, scale up/down only while the envelope allows the
    move, add-one buttons per kind, and the nav row (Refresh,
    Competitor). Payloads are filtered through the 47-byte
    callback budget — an overlong payload drops that button
    only. Rows come back in the house 2-per-row grid.
    """
    from ...social.chat.tgbot_buttons import (
        check_callback_data,
        grid_layout,
    )

    current = int(st.get("vcpus") or 0)
    try:
        minimum = int(st.get("min_vcpus") or 0)
        maximum = int(st.get("max_vcpus") or 0)
    except (TypeError, ValueError):
        minimum, maximum = 0, 0
    flat: list[tuple[str, str]] = []
    if not maximum or current < maximum:
        flat.append(("⬆ Scale up", "workspace up"))
    if not minimum or current > minimum:
        flat.append(("⬇ Scale down", "workspace down"))
    for n, tag in ((st.get("min_vcpus"), "min"),
                   (st.get("target_vcpus"), "target"),
                   (st.get("max_vcpus"), "max")):
        if n is None:
            continue
        try:
            n = int(n)
        except (TypeError, ValueError):
            continue
        if n == current:
            continue
        flat.append((f"🎯 Scale to {n} ({tag})",
                     f"workspace scale {n}"))
    for d in st.get("details") or []:
        name = str(d.get("id") or "")
        if not name:
            continue
        if str(d.get("status")) == "paused":
            flat.append((f"▶ Resume {name}",
                         f"workspace resume {name}"))
        else:
            flat.append((f"⏸ Pause {name}",
                         f"workspace pause {name}"))
    for kind in ("io", "cpu", "balanced"):
        flat.append((f"➕ Add {kind}", f"workspace add {kind}"))
    flat.append(("📦 Boxes", "workspace boxes"))
    flat.append(("📊 Metrics", "workspace metrics"))
    flat.append(("🔄 Refresh", "workspace"))
    flat.append(("🔍 Competitor", "competitor"))
    kept = []
    for label, data in flat:
        try:
            check_callback_data(data)
        except Exception:  # noqa: BLE001 - overlong payload drops, never raises
            continue
        kept.append((label, data))
    return grid_layout([kept])


class RuntimeSystemMixin:
    """RuntimeSystemMixin for :class:`PartnerRuntime`."""


    def _control_exec(self, tail: str) -> str:
        """/exec <code> | /exec until_green <code|file|project> [lang] | /exec languages."""
        from ...execbox import CodeRunner

        tail = (tail or "").strip()
        if not tail:
            return ("usage: /exec <code> [lang]  |  "
                    "/exec until_green <code|file|project>  |  /exec languages")
        if tail.lower() == "languages":
            box = CodeRunner(self.context)
            langs = box.languages()
            avail = ", ".join(l.name for l in langs.values() if l.available)
            return f"installed: {avail}\nmissing: " \
                   f"{', '.join(l.name for l in langs.values() if not l.available) or '(none)'}"
        if tail.split()[0].lower() == "until_green" and len(tail.split()) > 1:
            target = " ".join(tail.split()[1:])
            try:
                out = CodeRunner(self.context).run_project_until_green(target)
            except Exception as exc:  # noqa: BLE001
                return f"until_green error: {exc}"
            mark = "🟢 GREEN" if out["green"] else "🔴 RED"
            text = (f"{mark} — {out['target']}\n"
                    f"  criterion: {out['criterion']}  "
                    f"({out['rounds']}/{out['max_rounds']} rounds)")
            if out.get("files_changed"):
                text += ("\n  files rewritten by model: "
                         + ", ".join(out["files_changed"][:6]))
            fr = out.get("final_run") or {}
            if fr.get("stderr"):
                text += "\n(stderr tail)\n" + fr["stderr"][-600:]
            elif fr.get("stdout"):
                text += "\n(stdout tail)\n" + fr["stdout"][-400:]
            return text
        code = tail
        lang = ""
        words = tail.split()
        known = set(CodeRunner(self.context).languages())
        if len(words) > 1 and words[-1].lower() in known:
            lang = words[-1].lower()
            code = " ".join(words[:-1])
        try:
            out = CodeRunner(self.context).run(code, lang=lang)
        except Exception as exc:  # noqa: BLE001
            return f"exec error: {exc}"
        mark = "✅" if out["ok"] else "❌"
        text = (f"{mark} [{out['language']}] exit={out['exit_code']} "
                f"{out['seconds']}s" + ("  ⏱ timed out" if out["timed_out"] else ""))
        if out["stdout"]:
            text += "\n" + out["stdout"].rstrip()
        if out["stderr"]:
            text += "\n(stderr)\n" + out["stderr"].rstrip()
        if out["files"]:
            text += "\nwrote: " + ", ".join(f["path"] for f in out["files"][:8])
        return text

    def _control_zip(self, tail: str) -> str:
        """/zip <paths…> --dest x.zip | /zip list|info|extract <archive> | compress <file> [fmt]."""
        from ...archives import Archivist

        tail = (tail or "").strip()
        if not tail:
            return ("usage: /zip <paths…> --dest x.zip [--fmt tar.gz]  |  "
                    "/zip list|info|extract <archive>  |  /zip compress <file> [fmt]")
        tokens = tail.split()
        dest = ""
        fmt = "zip"
        if "--dest" in tokens:
            i = tokens.index("--dest")
            if i + 1 < len(tokens):
                dest = tokens[i + 1]
            tokens = tokens[:i] + tokens[i + 2:]
        if "--fmt" in tokens:
            i = tokens.index("--fmt")
            if i + 1 < len(tokens):
                fmt = tokens[i + 1]
            tokens = tokens[:i] + tokens[i + 2:]
        try:
            a = Archivist(self.context)
            if tokens and tokens[0].lower() in ("list", "info", "extract",
                                                 "digest", "compress") and len(tokens) > 1:
                action, path = tokens[0].lower(), tokens[1]
                if action == "info":
                    out = a.info(path)
                    return (f"{out['path']} → {out['format']} · "
                            f"{out.get('entries', '?')} entries · "
                            f"{out['compressed_bytes']} B"
                            + (f" · {out['note']}" if "note" in out else ""))
                if action == "list":
                    out = a.list(path)
                    return (f"{out['format']}, {out['count']} entries:\n"
                            + "\n".join(f"  {e['name']} ({e['size']} B)"
                                        for e in out["entries"][:30]))
                if action == "extract":
                    out = a.extract(path)
                    return (f"extracted {out['extracted']} file(s) → {out['dest']}"
                            + (f"\nskipped unsafe: {', '.join(out['skipped'][:5])}"
                               if out["skipped"] else ""))
                if action == "digest":
                    from ...tools.filesystem import safe_path

                    rp = safe_path(self.context, path, must_exist=True)
                    if rp.is_dir():
                        out = a.digest_directory(str(rp))
                    else:
                        out = a.digest(str(rp))
                    kg = out.get("kg", {})
                    lines = [f"📚 {out['path']} → {out['format']}: "
                             f"{out['text_files']} text file(s), {out['chars']:,} chars"]
                    lines.append(f"  knowledge graph: +{kg.get('added_nodes', 0)} "
                                 f"nodes, +{kg.get('added_links', 0)} links")
                    lines.append(f"  memory: {'episode stored' if out.get('memory_stored') else 'not stored'}")
                    if out.get("extracted_to"):
                        lines.append(f"  extracted to: {out['extracted_to']}")
                    if out.get("kg_error"):
                        lines.append(f"  kg error: {out['kg_error']}")
                    return "\n".join(lines)
                if action == "compress":
                    f2 = tokens[2] if len(tokens) > 2 else "gz"
                    out = a.compress(path, fmt=f2)
                    return f"compressed → {out['path']} ({out['compressed_bytes']} B)"
            if not dest:
                return ("usage: /zip <paths…> --dest x.zip [--fmt zip|tar.gz]  |  "
                        "/zip digest <archive>")
            out = a.create(tokens, dest, fmt=fmt)
            return (f"📦 created {out['path']} — {out['entries']} entries, "
                    f"{out['compressed_bytes']} B")
        except Exception as exc:  # noqa: BLE001
            return f"zip error: {exc}"

    # ── wave 84: the virtual CPU farm ─────────────────────────────────────────
    def _workspace_hub_render(self, ws, note: str = ""):  # type: ignore[no-untyped-def]
        """The workspace hub: farm state + quick actions, one
        message (gapfix144). The text is the status render the
        command always printed (summary, envelope, per-vcpu
        lines, last scale, the controls line — the controls line
        stays as the text fallback for buttonless surfaces); the
        buttons are :func:`workspace_hub_buttons` from the same
        live status. ``note`` (an action's outcome, or its
        failure) rides first when present.
        """
        st = ws.status()
        prof = st["profile"]
        lines = [f"🖥 {ws.summary_line()}",
                 f"profile {prof['kind']} ({prof['detail']}) — envelope "
                 f"{st['min_vcpus']}-{st['target_vcpus']}-{st['max_vcpus']}, "
                 f"autoscale {'on' if st['autoscale'] else 'off'}"]
        for d in st["details"]:
            flag = "⏸" if d["status"] == "paused" else \
                   "⛔" if d["status"] == "error" else "  "
            lines.append(f"  {flag}{d['id']:8s} [{d['status']:6s}] {d['kind']:8s} "
                         f"load {d['load']:.0%} queue {d['queue']} "
                         f"tasks {d['stats']['tasks_run']}")
        if st["last_scale"]:
            lines.append(f"last scale: {st['last_scale']}")
        # Boxes (vCPU-spawn round): registered machines, their
        # presence, and their process pools — only when a box farm
        # exists (None until first use, never created by a render).
        boxes = st.get("boxes")
        if boxes:
            reg = boxes.get("registry", {}) or {}
            lines.append(
                f"boxes: {reg.get('boxes', 0)} registered "
                f"({reg.get('ready', 0)} ready, "
                f"{reg.get('suspect', 0)} suspect, "
                f"{reg.get('gone', 0)} gone) · "
                f"{reg.get('total_vcpus', 0)} vcpus · "
                f"parked {boxes.get('parked', 0)}")
            for b in (reg.get("details") or []):
                lines.append(
                    f"  📦 {b.get('name')} [{b.get('state')}/"
                    f"{b.get('presence')}] {b.get('kind')} "
                    f"vcpus {b.get('target_vcpus')} "
                    f"host {b.get('host') or b.get('node_id') or ''}")
            for bid, pool in (boxes.get("pools") or {}).items():
                lines.append(
                    f"  ⚙ {bid}: {pool.get('workers')} worker "
                    f"process(es), queued {pool.get('queued')}, "
                    f"in-flight {pool.get('inflight')}")
        # Chat router + measured reply latency (vCPU-spawn round):
        # the router is the per-chat serialiser over this farm, and
        # turn latency is the first real reply-latency measurement.
        router = getattr(self, "_router", None)
        if router is not None:
            rs = router.status()
            lines.append(
                f"router: {rs.get('active_chats')} active chat(s), "
                f"{rs.get('queued_turns')} queued turn(s), "
                f"{rs.get('stats', {}).get('completed', 0)} turns done")
        try:
            from ...workspace.spawn import spawn_metrics_summary

            ms = spawn_metrics_summary()
            turn = ms.get("turn_seconds", {}) or {}
            wait = ms.get("turn_queue_wait_seconds", {}) or {}
            if turn.get("count"):
                lines.append(
                    f"reply latency p50 {turn.get('p50', 0):.2f}s "
                    f"p95 {turn.get('p95', 0):.2f}s "
                    f"p99 {turn.get('p99', 0):.2f}s "
                    f"(n={turn.get('count')}) · queue wait p95 "
                    f"{wait.get('p95', 0):.2f}s")
        except Exception:  # noqa: BLE001 - latency line is a bonus
            pass
        lines.append("controls: /workspace scale <n> · up · down · "
                     "pause|resume <vcpu> · add <io|cpu|balanced> · remove <vcpu> · "
                     "boxes · spawn <box> <n> · shed <box> · workers · metrics")
        if note:
            lines.insert(0, note)
        return "\n".join(lines), workspace_hub_buttons(st)

    def _control_workspace(self, tail: str, message=None,  # type: ignore[no-untyped-def]
                           chat_key=None):
        """The workspace farm as a live hub (gapfix144): every
        verb answers with the hub render on session "workspace",
        so the SAME message edits in place after any action.
        Progress is the funnel's, not this handler's: a scale /
        up / down that runs long gets its working message from
        handle_control automatically, and the hub render replaces
        it in place. A failed action renders its failure on the
        hub, never a silent swap.
        """
        from ...social.chat.tgbot_buttons import actionable
        from ...workspace import Workspace

        ws = getattr(self.context, "workspace", None)
        if ws is None:
            # Cache on the context so context.close() can shut it down;
            # spawning one per call would leak a thread fleet per message.
            ws = Workspace(self.context)
            try:
                self.context.workspace = ws
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_system._control_workspace", exc)
        parts = [t for t in (tail or "").split() if t]
        verb = (parts[0].lower() if parts else "status")
        value = parts[1] if len(parts) > 1 else ""
        note = ""
        try:
            if verb == "scale" and value.isdigit():
                n = ws.scale_to(int(value))
                note = f"farm resized to {n} vcpu(s)"
            elif verb == "up":
                before = len(ws.vcpus())
                n = ws.scale_up(1)
                note = ("vcpu added" if n > before
                        else "already at the farm maximum")
            elif verb == "down":
                before = len(ws.vcpus())
                n = ws.scale_down(1)
                note = ("vcpu retired (drained)" if n < before
                        else "already at the farm minimum")
            elif verb in {"pause", "resume"} and value:
                vcpu = ws.get(value)
                if vcpu is None:
                    note = f"no core named {value!r}"
                else:
                    (vcpu.pause() if verb == "pause"
                     else vcpu.resume())
                    note = f"{value} is now {vcpu.status}"
            elif verb == "add" and value in {"io", "cpu", "balanced"}:
                v = ws.add_vcpu(kind=value)
                note = f"attached {v.name} ({v.kind})"
            elif verb == "remove" and value:
                ok = ws.remove_vcpu(value)
                note = (f"{value} detached" if ok
                        else f"could not remove {value!r} (unknown, or below the "
                             f"farm minimum)")
            elif verb == "boxes":
                # Boxes + process pools, one line (the hub render
                # below carries the full table).
                boxes = ws.status().get("boxes")
                if not boxes:
                    note = ("no boxes attached yet — register one "
                            "first (the box farm starts empty)")
                else:
                    reg = boxes.get("registry", {}) or {}
                    note = (f"boxes: {reg.get('boxes', 0)} registered "
                            f"({reg.get('ready', 0)} ready, "
                            f"{reg.get('suspect', 0)} suspect, "
                            f"{reg.get('gone', 0)} gone) · parked "
                            f"{boxes.get('parked', 0)}")
            elif verb == "spawn" and value and len(parts) >= 3 \
                    and parts[2].isdigit():
                n = ws.box_farm().spawn_workers(value, int(parts[2]))
                note = (f"spawned {n} worker process(es) on box {value} "
                        f"(remote boxes refuse: they run their own poller)")
            elif verb == "shed" and value:
                res = ws.shed_box(value)
                note = (f"shed {value}: "
                        f"{len(res.get('requeued', []))} re-queued, "
                        f"{len(res.get('parked', []))} parked — nothing dropped")
            elif verb == "workers":
                router = getattr(self, "_router", None)
                if router is None:
                    note = ("chat router is off — pumps ride the thread "
                            "pools (NM_VCPU_ROUTER=1 routes turns via the farm)")
                else:
                    rs = router.status()
                    note = (f"router: {rs.get('active_chats')} active "
                            f"chat(s), {rs.get('queued_turns')} queued "
                            f"turn(s), {rs.get('stats', {}).get('completed', 0)} "
                            f"turns done, {rs.get('stats', {}).get('failed', 0)} failed")
            elif verb == "metrics":
                from ...workspace.spawn import spawn_metrics_summary

                ms = spawn_metrics_summary()
                turn = ms.get("turn_seconds", {}) or {}
                wait = ms.get("turn_queue_wait_seconds", {}) or {}
                note = (f"vcpu_spawn metrics: {ms.get('turns_total', 0)} turns, "
                        f"{ms.get('tasks_total', 0)} tasks · turn p50 "
                        f"{turn.get('p50', 0):.2f}s p95 {turn.get('p95', 0):.2f}s "
                        f"p99 {turn.get('p99', 0):.2f}s (n={turn.get('count', 0)}) · "
                        f"queue wait p95 {wait.get('p95', 0):.2f}s")
            elif verb == "remote":
                # Cross-machine farm: status | register | unregister.
                # Registered workers run in their own local thread pool
                # until a transport runner is injected by the
                # deployment that owns the host.
                sub = (value or "status").lower()
                if sub == "status":
                    farm = ws.remote_status()
                    workers = farm.get("workers") or []
                    if not workers:
                        note = ("remote farm: no workers attached — "
                                "/workspace remote register <name> <host> "
                                "[caps,comma] [gpu]")
                    else:
                        rows = ", ".join(
                            f"{w['name']}@{w['host']} "
                            f"({','.join(w['capabilities'])})"
                            for w in workers)
                        note = (f"remote farm: {len(workers)} worker(s) — "
                                f"{rows}")
                elif sub == "register" and len(parts) >= 4:
                    caps = [c for c in parts[4].split(",")
                            if c] if len(parts) > 4 else ["cpu"]
                    gpu = len(parts) > 5 and parts[5].lower() in {
                        "1", "true", "yes", "gpu"}
                    worker = ws.attach_remote_worker(
                        parts[2], host=parts[3], capabilities=caps, gpu=gpu)
                    note = (f"registered remote worker {worker['name']} "
                            f"on {worker['host']} "
                            f"({','.join(worker['capabilities'])})")
                elif sub == "unregister" and len(parts) >= 3:
                    ok = ws.detach_remote_worker(parts[2])
                    note = (f"{parts[2]} removed from the remote farm"
                            if ok else f"no remote worker {parts[2]!r}")
                else:
                    note = ("usage: /workspace remote [status | register "
                            "<name> <host> [caps,comma] [gpu] | unregister "
                            "<name>]")
        except Exception as exc:  # noqa: BLE001 - the failure renders on the hub
            note = f"⚠️ workspace {verb} failed: {exc}"
        text, buttons = self._workspace_hub_render(ws, note=note)
        return actionable(text, buttons,
                          session="workspace", session_edit=True)

    def _proxy_home(self) -> str:
        """The Devon home, resolved exactly as the ProxyLab
        resolves it — so the surface reads the lab's own stores."""
        settings = getattr(self.context, "settings", None)
        if settings is not None:
            return str(getattr(settings, "home", "~/.nomorals"))
        return "~/.nomorals"

    def _proxy_activation_lines(self) -> list[str]:
        """Doc 17 P4 — the activation truth block for /proxy
        status, read from P1's durable record (never from logs):
        epoch, last merge, registry size, corrupt-recovery note.
        The states stay distinguishable: never-activated differs
        from a failed attempt (the lab's failure ledger is the
        record of attempts that never completed a run) and from a
        current record. Fail-soft: any read error drops the block
        and is ledger-recorded."""
        try:
            from ...tools.proxy_sources import activation_state_for_home
            from ...tools.proxylab_failures import recent_failures

            record = activation_state_for_home(self._proxy_home())
            failures = [f for f in recent_failures(50)
                        if f.site == "proxylab.activate_sources"]
            latest_fail = failures[0] if failures else None

            def _fail_line() -> str:
                when = time.strftime("%Y-%m-%d %H:%M",
                                     time.localtime(latest_fail.ts))
                return (f"  ⚠ the latest activation attempt failed: "
                        f"{latest_fail.message} ({when})")

            if not record or not int(record.get("epoch") or 0):
                lines = [
                    "🧬 catalogue activation: not yet activated on "
                    "this host — the next /proxy refresh merges the "
                    "verified catalogue (or run: nm proxy sources "
                    "sync)"]
                if latest_fail is not None:
                    lines.append(_fail_line())
                return lines
            last = record.get("last_run") or {}
            head = (f"🧬 catalogue activation: epoch "
                    f"{int(record.get('epoch') or 0)}")
            if last.get("registry_after") is not None:
                head += (f" · registry holds "
                         f"{int(last.get('registry_after') or 0)} "
                         f"sources")
            lines = [head]
            if last:
                when = (time.strftime("%Y-%m-%d %H:%M",
                                      time.localtime(
                                          float(last.get("at"))))
                        if last.get("at") else "never")
                lines.append(
                    f"  last merge {when}: "
                    f"+{len(last.get('added') or [])} added · "
                    f"{int(last.get('already_present') or 0)} already "
                    f"present · "
                    f"{len(last.get('excluded_unverified') or [])} "
                    f"excluded (unverified / no URL)")
                if str(last.get("status") or "") == "empty":
                    lines.append(
                        "  ⚠ that merge left the registry EMPTY — "
                        "no sources to scrape (a named stall, not a "
                        "silent no-op)")
                recovery = last.get("corrupt_recovery") or {}
                if recovery:
                    lines.append(
                        "  ♻ a corrupt registry was recovered on the "
                        "way in — the original bytes are preserved "
                        f"as {recovery.get('backup', '?')}")
            if latest_fail is not None and float(latest_fail.ts) > \
                    float(last.get("at") or 0):
                lines.append(_fail_line())
            return lines
        except Exception as exc:  # noqa: BLE001 - block never breaks status
            record_failure("runtime_system._proxy_activation_lines", exc)
            return []

    def _proxy_receipt_lines(self, limit: int = 5) -> list[str]:
        """Doc 17 P4 — the receipts truth block for /proxy status:
        the newest route decisions from P2's journal (outcomes
        folded), bounded to the surface's message discipline —
        a fixed short list plus a pointer at the full journal,
        never a paged dump. Hosts, consumers, reasons and outcomes
        only: no internal decision ids. Fail-soft like the
        activation block."""
        try:
            from ...core.proxy_routing import RouteReceiptJournal

            journal = RouteReceiptJournal(os.path.join(
                os.path.expanduser(self._proxy_home()), "proxies",
                "route_receipts.jsonl"))
            rows = journal.recent(500)
            if not rows:
                return ["🧾 route receipts: none recorded yet — "
                        "decisions land here as traffic routes"]
            shown = list(reversed(rows[-limit:]))
            lines = [f"🧾 route receipts — latest {len(shown)} of "
                     f"{len(rows)} decision(s):"]
            for row in shown:
                route = str(row.get("route") or "")
                label = "NO ROUTE" if route == "none" else route
                host = str(row.get("host") or "")[:48] or "—"
                when = (time.strftime("%Y-%m-%d %H:%M",
                                      time.localtime(
                                          float(row.get("at"))))
                        if row.get("at") else "?")
                line = (f"  {when} {row.get('consumer') or ''} → "
                        f"{label} {host} · "
                        f"{row.get('reason_code') or ''}")
                if row.get("outcome"):
                    line += f" · outcome: {row['outcome']}"
                lines.append(line)
            if len(rows) > len(shown):
                lines.append(
                    f"  … {len(rows) - len(shown)} earlier decision(s) "
                    f"in the journal — nm proxy receipts")
            return lines
        except Exception as exc:  # noqa: BLE001 - block never breaks status
            record_failure("runtime_system._proxy_receipt_lines", exc)
            return []

    def _control_proxy(self, tail: str, chat_key: str = "") -> str:
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        if verb == "status":
            outcome = self.context.tools.call("proxy_status")
            if not outcome.ok:
                return f"proxy failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            known = ", ".join(v["known"]) or "none"
            raw = "raw sockets routed too" if v.get("raw_sockets_routed") \
                else ("socks needs PySocks (pip install pysocks)"
                      if v["active"].lower().startswith(("socks5", "socks5h"))
                      else "http proxies route urllib traffic too")
            lines = [f"outbound: {v['active']}", f"known: {known}",
                     f"{raw} — all clients covered"]
            # doc 17 P4: the two truth blocks the surface was
            # missing — catalogue activation state (P1's record)
            # and the latest route receipts (P2's journal). Each
            # block is fail-soft: a broken read drops the block,
            # never the status reply.
            lines += self._proxy_activation_lines()
            lines += self._proxy_receipt_lines()
            return "\n".join(lines)
        if verb == "list":
            outcome = self.context.tools.call("proxy_list")
            if not outcome.ok:
                return f"proxy failed: {getattr(outcome.error, 'message', outcome.error)}"
            proxies = outcome.value["proxies"]
            return "proxies: " + (", ".join(proxies) if proxies else "none — /proxy set <url>")
        if verb == "test":
            return self._tool_reply("proxy_test", chat_key, proxy=" ".join(parts[1:]))
        if verb == "set":
            url = " ".join(parts[1:])
            if not url:
                return "usage: /proxy set http://host:port | socks5://host:port"
            return self._tool_reply("proxy_set", chat_key, proxy=url)
        if verb == "clear":
            return self._tool_reply("proxy_clear", chat_key)
        # ── proxy lab: free-proxy discovery + SSH tunnels ──────────────────
        if verb == "scrape":
            outcome = self.context.tools.call("proxy_scrape")
            if not outcome.ok:
                return f"scrape failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            lines = [f"🕸️ scraped {v['total']} unique proxies "
                     f"({v['seconds']}s, {len(v['by_source'])} sources)"]
            for src, n in sorted(v["by_source"].items(), key=lambda kv: -kv[1]):
                lines.append(f"  {src}: {n}")
            for src, err in list(v["errors"].items())[:4]:
                lines.append(f"  {src}: FAILED ({err[:60]})")
            disabled = v.get("disabled_sources") or []
            if disabled:
                lines.append(f"  (retired for 24h, dead too often: "
                             f"{', '.join(disabled[:4])})")
            stats = v.get("source_stats") or {}
            if stats.get("discovered"):
                lines.append(f"  sources: {stats['active']} active "
                             f"({stats['discovered']} learned from the "
                             f"internet)")
            if len("\n".join(lines)) > 900:
                return self._send_long_checked(
                    self._ref_from_key(chat_key).platform,
                    self._ref_from_key(chat_key), "\n".join(lines),
                    title="proxy", frame_title="proxy")
            return "\n".join(lines)
        if verb == "discover":
            seeds = " ".join(parts[1:])
            outcome = self.context.tools.call(
                "proxy_discover", seeds=seeds)
            if not outcome.ok:
                return (f"discover failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            reg = v.get("registered") or []
            lines = [f"🔎 mined {v.get('endpoints_tested', 0)} endpoint(s) "
                     f"from {len(v.get('seeds') or [])} seed page(s) — "
                     f"registered {len(reg)} new source(s)"]
            for r in reg[:8]:
                lines.append(f"  + {r['name']} ({r['kind']}, "
                             f"{r['found']} proxies)")
            for seed, err in list((v.get("seed_errors") or {}).items())[:3]:
                lines.append(f"  {seed.split('/')[2] if seed.startswith('http') else seed}: "
                             f"FAILED ({err[:60]})")
            if not reg:
                lines.append("  no new working list endpoints found this "
                             "run — the catalog keeps what already works")
            stats = v.get("source_stats") or {}
            if stats:
                lines.append(f"  catalog now: {stats.get('active', 0)} "
                             f"active ({stats.get('discovered', 0)} learned)")
            return "\n".join(lines)
        if verb == "sources":
            outcome = self.context.tools.call("proxy_sources")
            if not outcome.ok:
                return f"sources failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            rows = v.get("sources") or []
            stats = v.get("stats") or {}
            lines = [f"proxy sources: {stats.get('active', len(rows))} active, "
                     f"{stats.get('disabled', 0)} retired "
                     f"({stats.get('discovered', 0)} learned)"]
            for row in rows[:12]:
                flag = "⛔" if row.get("disabled") else "  "
                found = row.get("last_found")
                lines.append(f"  {flag}{row['name']:28s} "
                             f"tests={row.get('tests', 0)} "
                             f"last={'dead' if row.get('fails') else str(found or 0) + ' found'}")
            if len(rows) > 12:
                lines.append(f"  … {len(rows) - 12} more")
            return "\n".join(lines)
        if verb == "refresh":
            return self._tool_reply("proxy_refresh", chat_key)
        if verb == "health":
            # /proxy health — the dashboard, formatted for chat.
            outcome = self.context.tools.call("proxy_health")
            if not outcome.ok:
                return f"health failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            p = v.get("pool", {})
            lines = ["🏥 <b>proxy pool health</b>"]
            lines.append(
                f"  routable: <b>{p.get('routable', 0)}</b> "
                f"(fresh 24h: {p.get('fresh_24h', 0)}, "
                f"alive: {p.get('alive_total', 0)})")
            if p.get("in_backoff"):
                lines.append(f"  ⏳ in failure backoff: {p['in_backoff']}")
            if p.get("dead"):
                lines.append(f"  ☠ dead records: {p['dead']}")
            by_scheme = p.get("by_scheme") or {}
            if by_scheme:
                lines.append("  by protocol: " + ", ".join(
                    f"{k}={n}" for k, n in by_scheme.items()))
            by_anon = p.get("by_anonymity") or {}
            if by_anon:
                lines.append("  by anonymity: " + ", ".join(
                    f"{k}={n}" for k, n in by_anon.items()))
            top = p.get("top_countries") or {}
            if top:
                lines.append("  top countries: " + ", ".join(
                    f"{k}={n}" for k, n in list(top.items())[:8]))
            if p.get("ng_or_eu"):
                lines.append(f"  🇳🇬/🇪🇺 presence: {p['ng_or_eu']} proxies")
            if p.get("avg_latency_ms"):
                lines.append(
                    f"  avg latency (decayed): {p['avg_latency_ms']}ms")
            lines.append(f"  last refresh: {p.get('last_refresh', 'never')}")
            rot = v.get("rotation", {})
            lines.append(
                f"  rotation: {'on (' + rot['strategy'] + ')' if rot.get('enabled') else 'off'}"
                + (f", cooling {rot['cooling']}" if rot.get("cooling") else "")
                + (f", direct fallbacks {rot['direct_fallbacks']}"
                   if rot.get("direct_fallbacks") else ""))
            lines.append(f"  domain affinity: {v.get('affinity_bindings', 0)} "
                         f"pinned site(s)")
            sched = v.get("schedule") or {}
            lines.append("  auto-refresh: " + (
                f"{sched['spec']} (active)" if sched.get("active")
                else "off — /proxy schedule on to re-check automatically"))
            if v.get("guidance"):
                lines.append("")
                lines.append("⚠ " + v["guidance"])
            return "\n".join(lines)
        if verb == "pick":
            # /proxy pick [udp] [country=XX] [anon=elite] [target=url]
            kwargs: dict[str, str] = {}
            for tok in parts[1:]:
                low = tok.lower()
                if low in {"udp", "socks5"}:
                    kwargs["needs_udp"] = "true"
                elif low.startswith("country="):
                    kwargs["country"] = tok.split("=", 1)[1]
                elif low.startswith("anon="):
                    kwargs["min_anonymity"] = tok.split("=", 1)[1]
                elif low.startswith("target="):
                    kwargs["target"] = tok.split("=", 1)[1]
            outcome = self.context.tools.call("proxy_pick", **kwargs)
            if not outcome.ok:
                return f"pick failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            if v.get("proxy"):
                return (f"🎯 {v['proxy']}\n  {v.get('why', '')}\n"
                        f"  use: /proxy set {v['proxy']}")
            return "⚠ " + v.get("note", "no proxy available")
        if verb == "affinity":
            # /proxy affinity [bind <domain> <url> [ttl_h] | lookup <domain>
            #                | release <domain> | list]
            sub = parts[1].lower() if len(parts) > 1 else "list"
            if sub == "bind" and len(parts) >= 4:
                return self._tool_reply(
                    "proxy_affinity", chat_key, action="bind",
                    domain=parts[2], proxy_url=parts[3],
                    ttl_hours=parts[4] if len(parts) > 4 else "")
            if sub == "lookup" and len(parts) >= 3:
                return self._tool_reply(
                    "proxy_affinity", chat_key, action="lookup",
                    domain=parts[2])
            if sub == "release" and len(parts) >= 3:
                return self._tool_reply(
                    "proxy_affinity", chat_key, action="release",
                    domain=parts[2])
            if sub == "list":
                outcome = self.context.tools.call("proxy_affinity",
                                                  action="list")
                if not outcome.ok:
                    return f"affinity failed: {getattr(outcome.error, 'message', outcome.error)}"
                rows = outcome.value.get("bindings") or []
                if not rows:
                    return ("no pinned sites — /proxy affinity bind "
                            "<domain> <proxy_url>  (or /proxy pick "
                            "target=<url> pins automatically)")
                lines = [f"📌 pinned sites ({len(rows)}):"]
                for r in rows[:12]:
                    lines.append(f"  {r['domain']} → {r['proxy_url']} "
                                 f"({r['age_hours']}h of {r['ttl_hours']}h)")
                return "\n".join(lines)
            return ("usage: /proxy affinity bind <domain> <proxy_url> [ttl_h]"
                    " | lookup <domain> | release <domain> | list")
        if verb == "schedule":
            # /proxy schedule on [minutes] | off — auto-refresh cadence
            sub = parts[1].lower() if len(parts) > 1 else "status"
            if sub in {"on", "start"}:
                minutes = parts[2] if len(parts) > 2 else ""
                return self._tool_reply("proxy_schedule", chat_key,
                                        enabled="true",
                                        every_minutes=minutes)
            if sub in {"off", "stop"}:
                return self._tool_reply("proxy_schedule", chat_key,
                                        enabled="false")
            return self._tool_reply("proxy_schedule", chat_key,
                                    enabled="true")
        if verb == "pool":
            scheme = parts[1] if len(parts) > 1 else ""
            outcome = self.context.tools.call(
                "proxy_pool", action="urls", scheme=scheme, limit="8")
            if not outcome.ok:
                return f"pool failed: {getattr(outcome.error, 'message', outcome.error)}"
            urls = outcome.value["urls"]
            if not urls:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    "pool empty.",
                    [[("🔄 Refresh pool", "proxy refresh")]])
            lines = [f"🧱 working proxies ({outcome.value['count']}):"]
            lines += [f"  {u}" for u in urls]
            lines.append("use: /proxy set <url>  (routes all outbound traffic)")
            return "\n".join(lines)
        if verb == "file":
            # /proxy file — send a CLEAN file of the working proxies.
            outcome = self.context.tools.call("proxy_file")
            if not outcome.ok:
                return f"proxy file failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            if not v.get("written"):
                return f"no working proxies right now — {v.get('note', '/proxy refresh first')}"
            chat = self._ref_from_key(chat_key)
            sent = False
            try:
                result = self.gateway.send_file(chat.platform, chat, v["path"],
                                                caption=f"{v['count']} working proxies "
                                                        f"(fastest first)")
                sent = bool(getattr(result, "ok", False))
            except Exception as exc:  # noqa: BLE001 - console adapter
                record_failure("runtime_system._control_proxy", exc)
                sent = False
            if sent:
                # The result line is the content; "sent the clean
                # file" was narration about the delivery (owner
                # no-meta-narration rule, 2026-11-01) — the file
                # itself already landed with this as its caption.
                return (f"🧱 {v['count']} working proxies "
                        f"(fastest: {v.get('fastest', '?')})")
            return (f"🧱 clean file ready ({v['count']} proxies): {v['path']} "
                    f"\n(plain chat — no file sending on this adapter)")
        if verb == "rotate-probe":
            # /proxy rotate-probe — score the owner's own proxy list
            # (the rotation pool), not the lab's free pool.
            outcome = self.context.tools.call("proxy_rotate_probe")
            if not outcome.ok:
                return (f"rotate-probe failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            if v.get("note"):
                return v["note"]
            lines = [f"🔄 owner pool: {v['healthy']} healthy, "
                     f"{v['quarantined']} quarantined ({v['size']} known)"]
            for r in v.get("rows", []):
                flag = ("⏳" if r["quarantined_for"]
                        else ("✅" if r["ok"] else "❌"))
                lines.append(
                    f"  {flag} {r['proxy']} {r['latency_ms']}ms "
                    f"streak={r['fail_streak']} uses={r['uses']}"
                    + (f" (cooling {r['quarantined_for']}s)"
                       if r["quarantined_for"] else ""))
            return "\n".join(lines)
        if verb == "rotate-pick":
            # /proxy rotate-pick — next owner proxy from the scored
            # pool; apply it with /proxy set <url>. The pool answers
            # "which next"; ProxyManager stays the "which is active"
            # authority, so the pick never applies itself.
            outcome = self.context.tools.call("proxy_rotate_pick")
            if not outcome.ok:
                return (f"rotate-pick failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            if v.get("proxy"):
                return (f"🎯 {v['proxy']}\n"
                        f"  use: /proxy set {v['proxy']}")
            return "⚠ " + v.get("note", "no proxy available — direct")
        if verb == "rotate":
            sub = parts[1].lower() if len(parts) > 1 else "status"
            if sub in {"on", "start"}:
                # /proxy rotate start [strategy] [fail-closed] — the
                # fail-closed flag makes an exhausted pool REFUSE
                # instead of falling back to direct.
                rest = parts[2:]
                strategy = next((t for t in rest
                                 if t.lower() not in
                                 {"fail-closed", "fail_closed",
                                  "failclosed"}), "")
                closed = any(t.lower() in {"fail-closed", "fail_closed",
                                           "failclosed"} for t in rest)
                return self._tool_reply(
                    "proxy_rotate", chat_key, action="start",
                    strategy=strategy,
                    fail_closed="true" if closed else "false")
            if sub in {"off", "stop"}:
                return self._tool_reply("proxy_rotate", chat_key,
                                        action="stop")
            if sub == "next":
                return self._tool_reply("proxy_rotate", chat_key,
                                        action="next")
            return self._tool_reply("proxy_rotate", chat_key, action="status")
        if verb == "ssh":
            sub = parts[1].lower() if len(parts) > 1 else "list"
            if sub == "start":
                # /proxy ssh start <name> <host> <user> [key-path] [port]
                if len(parts) < 5:
                    return ("usage: /proxy ssh start <name> <host> <user> "
                            "[key-path] [port]")
                return self._tool_reply("ssh_socks", chat_key,
                                        action="start",
                                        name=parts[2], host=parts[3],
                                        user=parts[4],
                                        key=parts[5] if len(parts) > 5 else "",
                                        port=parts[6] if len(parts) > 6 else "")
            return self._tool_reply("ssh_socks", chat_key,
                                    action=sub, name=parts[1] if len(parts) > 1 else "")
        return ("usage: /proxy status | list | test [url] | set <url> | clear |"
                " scrape | refresh | health | pool [scheme] | pick [udp] "
                "[country=XX] [anon=elite] [target=url] | file | affinity "
                "bind|lookup|release|list | rotate on [strategy] | rotate-probe | rotate-pick | schedule "
                "on [min] | ssh start <name> <host> <user>")

    def _control_tor(self, tail: str, chat_key: str = "") -> str:
        # /tor status — Tor presence: SOCKS/control ports, rotation.
        # A missing Tor is named, never faked (the organ's own rule).
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        if verb != "status":
            return "usage: /tor status"
        outcome = self.context.tools.call("tor_status")
        if not outcome.ok:
            return (f"tor failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        lines = [f"tor: {'running' if v.get('installed') else 'not running'}",
                 f"  socks: {v.get('socks') or '—'}",
                 f"  control: {v.get('control') or '—'}",
                 f"  rotation: {'yes' if v.get('rotation') else 'no'}"]
        if v.get("note"):
            lines.append(f"  {v['note']}")
        return "\n".join(lines)

    def _control_onion(self, tail: str, chat_key: str = "") -> str:
        # /onion validate <address> | fetch <url> [--rotate] — the
        # owner's onion organ: v3 validation (version byte + SHA3-256
        # checksum) and fetch through Tor (SOCKS5h, hostname resolves
        # at the exit). No Tor → an honest refusal, never a direct fetch.
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else ""
        if verb == "validate":
            if len(parts) < 2:
                return "usage: /onion validate <v3-onion-address>"
            outcome = self.context.tools.call(
                "onion_validate", address=parts[1])
            if not outcome.ok:
                return (f"validate failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            return (f"{v['address']}: "
                    f"{'valid v3 .onion' if v.get('valid') else 'NOT a valid v3 .onion'}")
        if verb == "fetch":
            rest = [p for p in parts[1:] if p != "--rotate"]
            if not rest:
                return "usage: /onion fetch <http(s)://url|.onion-url> [--rotate]"
            outcome = self.context.tools.call(
                "onion_fetch", url=rest[0],
                rotate="true" if "--rotate" in parts else "")
            if not outcome.ok:
                return (f"fetch failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            lines = [f"🔗 {v['url']} → {v['status']} "
                     f"({v['bytes']} bytes, {v['elapsed_s']}s)"]
            if v.get("content_type"):
                lines.append(f"  {v['content_type']}")
            text = (v.get("text") or "")[:1500]
            if text:
                lines.append(text)
            return "\n".join(lines)
        return ("usage: /onion validate <v3-onion-address> | "
                "fetch <http(s)://url|.onion-url> [--rotate]")

    def _control_combo(self, tail: str, chat_key: str = "") -> str:
        # /combo <email:password> [service,...] — check one combo against
        # the service adapters (owner's combo checker). Verdicts come
        # from cookies/redirects/status, never body text; anything the
        # adapter cannot prove is UNKNOWN, never VALID.
        from pathlib import Path

        parts = (tail or "").split()
        if not parts or "@" not in parts[0]:
            return ("usage: /combo <email:password> [service,...] "
                    "(ebay, netflix, google, amazon, oracle, elevenlabs)")
        services = parts[1] if len(parts) > 1 else ""
        out_file = ""
        try:
            home = str(self.settings.home_path)
            if home:
                out_file = str(Path(home) / "data" / "combos_checked.jsonl")
        except Exception:  # noqa: BLE001 — fall back to the tool default
            pass
        outcome = self.context.tools.call(
            "combo_check", combos=parts[0], services=services,
            out_file=out_file)
        if not outcome.ok:
            return (f"combo check failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        counts = v.get("counts") or {}
        lines = [f"combo: {v.get('attempts', 0)} check(s), "
                 f"{v.get('good', 0)} valid — "
                 + ", ".join(f"{k} {n}"
                             for k, n in sorted(counts.items()))]
        for r in v.get("results") or []:
            if str(r.get("verdict", "")).startswith("valid"):
                lines.append(f"  + {r['email']} @ {r['service']} "
                             f"[{r['verdict']}] {r.get('evidence', '')[:60]}")
        return "\n".join(lines)

    def _control_enum(self, tail: str, chat_key: str = "") -> str:
        # /enum <username|email> — social surface enumeration (owner's
        # social_enum). 404 / redirect to signup = free, 200 with a
        # profile marker = taken; a site that answers 200 for
        # everything is INCONCLUSIVE, never counted free.
        parts = (tail or "").split()
        if not parts:
            return "usage: /enum <username|email>"
        target = parts[0]
        kind = "email" if "@" in target else "username"
        outcome = self.context.tools.call(
            "social_enum", target=target, kind=kind)
        if not outcome.ok:
            return (f"enum failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        lines = [f"{target}:"]
        if v.get("free_on"):
            lines.append("  free on: " + ", ".join(v["free_on"]))
        if v.get("taken_on"):
            lines.append("  taken on: " + ", ".join(v["taken_on"]))
        if v.get("inconclusive"):
            lines.append("  inconclusive: " + ", ".join(v["inconclusive"]))
        if len(lines) == 1:
            lines.append("  no answer anywhere — every site errored.")
        return "\n".join(lines)

    def _control_recon(self, tail: str, chat_key: str = "") -> str:
        # /recon <domain> [--no-ct] [--no-axfr] — passive surface
        # discovery (owner's recon): CT logs, DNS over HTTPS, AXFR
        # attempt, wildcard suppression, takeover leads. Nothing is
        # brute-forced here; that is /subbrute.
        parts = (tail or "").split()
        if not parts:
            return "usage: /recon <domain> [--no-ct] [--no-axfr]"
        domain = parts[0]
        outcome = self.context.tools.call(
            "recon_domain", domain=domain,
            no_ct="true" if "--no-ct" in parts else "",
            no_axfr="true" if "--no-axfr" in parts else "")
        if not outcome.ok:
            return (f"recon failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        lines = [f"{v.get('domain', domain)}: {v.get('host_count', 0)} host(s), "
                 f"wildcard: {v.get('wildcard') or 'none'}"]
        cands = v.get("takeover_candidates") or []
        if cands:
            lines.append("takeover leads:")
            for c in cands[:10]:
                lines.append(f"  ? {c['host']} → {c.get('provider')} "
                             f"[{c.get('state')}]")
        for a in (v.get("assets") or [])[:20]:
            recs = a.get("records") or {}
            addr = ",".join(recs.get("A") or []) or \
                ",".join(a.get("cname_chain") or [])
            lines.append(f"  {a['host']} — {addr or '—'} "
                         f"({', '.join(a.get('sources') or [])})")
        return "\n".join(lines)

    def _control_subbrute(self, tail: str, chat_key: str = "") -> str:
        # /subbrute <domain> [rounds] — DNS subdomain brute with
        # wildcard suppression and permutation rounds (owner's
        # subbrute). Wildcard matches are tagged, never counted.
        parts = (tail or "").split()
        if not parts:
            return "usage: /subbrute <domain> [rounds]"
        domain = parts[0]
        rounds = parts[1] if len(parts) > 1 and parts[1].isdigit() else ""
        outcome = self.context.tools.call(
            "subbrute", domain=domain, rounds=rounds)
        if not outcome.ok:
            return (f"subbrute failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        lines = [f"{v.get('domain', domain)}: {v.get('found', 0)} found "
                 f"({v.get('wildcard_matches', 0)} wildcard-tagged), "
                 f"{v.get('queries', 0)} queries in {v.get('seconds', 0)}s, "
                 f"wildcard: {v.get('wildcard') or 'none'}"]
        for h in (v.get("hits") or [])[:25]:
            if h.get("wildcard"):
                continue
            addr = ",".join(h.get("addresses") or []) or \
                ",".join(h.get("cname") or [])
            lines.append(f"  + {h['host']} {addr} [{h.get('via', '')}]")
        return "\n".join(lines)

    def _control_chain(self, tail: str, chat_key: str = "") -> str:
        # /chain <case> verify | export | report <domain> — the
        # hash-chained evidence packs (owner's evidence) and the
        # engagement report built from one (owner's report). A broken
        # chain is refused, never rendered as fact.
        parts = (tail or "").split()
        if len(parts) < 2:
            return ("usage: /chain <case> verify | export | "
                    "report <domain>")
        case, verb = parts[0], parts[1].lower()
        if verb == "verify":
            outcome = self.context.tools.call("evidence_verify", case=case)
            if not outcome.ok:
                return (f"verify failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            line = (f"{case}: chain {v.get('state')} — "
                    f"{v.get('records', 0)} record(s)")
            if v.get("head"):
                line += f", head {str(v['head'])[:16]}…"
            if v.get("broken_at"):
                line += (f" — broken at {v['broken_at']}: "
                         f"{v.get('why', '')}")
            return line
        if verb == "export":
            outcome = self.context.tools.call("evidence_export", case=case)
            if not outcome.ok:
                return (f"export failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            return (f"{case}: exported {v.get('records', 0)} record(s) to "
                    f"{v.get('dir')} — integrity {v.get('verify', '?')}")
        if verb == "report":
            if len(parts) < 3:
                return "usage: /chain report <case> <domain>"
            outcome = self.context.tools.call(
                "report_build", case=case, domain=parts[2])
            if not outcome.ok:
                return (f"report failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            counts = v.get("counts") or {}
            return (f"{case}: report at {v.get('file')} — "
                    + ", ".join(f"{k} {n}"
                                for k, n in sorted(counts.items())
                                if n)
                    + f" — integrity {v.get('integrity', '?')}")
        return ("usage: /chain <case> verify | export | report <domain>")

    def _control_disclose(self, tail: str, chat_key: str = "") -> str:
        # /disclose score <kind> [sensitivity] [reach] [scale] |
        # contacts <domain> | draft <case> <domain> [contact] — the
        # disclosure desk (owner's disclose): a deterministic severity
        # rubric, RFC 9116 contact discovery, and a draft built from a
        # verified evidence chain. Drafts only; sending is your act.
        parts = (tail or "").split()
        if not parts:
            return ("usage: /disclose score <kind> [sensitivity] [reach] "
                    "[scale] | contacts <domain> | draft <case> <domain> "
                    "[contact]")
        verb = parts[0].lower()
        if verb == "score":
            if len(parts) < 2:
                return ("usage: /disclose score <kind> [sensitivity] "
                        "[reach] [scale]")
            kw = {}
            if len(parts) > 2:
                kw["sensitivity"] = parts[2]
            if len(parts) > 3:
                kw["reach"] = parts[3]
            if len(parts) > 4:
                kw["scale"] = parts[4]
            outcome = self.context.tools.call(
                "severity_score", kind=parts[1], **kw)
            if not outcome.ok:
                return (f"score failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            bd = v.get("breakdown") or {}
            return (f"{v.get('kind')}: {v.get('score')}/100 "
                    f"{v.get('tier')} — kind {bd.get('kind')}, "
                    f"sensitivity {bd.get('sensitivity')}, "
                    f"reach {bd.get('reach')}, scale {bd.get('scale')}")
        if verb == "contacts":
            if len(parts) < 2:
                return "usage: /disclose contacts <domain>"
            outcome = self.context.tools.call(
                "disclose_contacts", domain=parts[1])
            if not outcome.ok:
                return (f"contacts failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            contacts = v.get("contacts") or []
            if not contacts:
                return f"{parts[1]}: {v.get('note', 'no contact published')}"
            lines = [f"{parts[1]}: {v.get('count', 0)} contact(s)"]
            for c in contacts:
                lines.append(f"  {c['email']} ({c['source']})")
            return "\n".join(lines)
        if verb == "draft":
            if len(parts) < 3:
                return ("usage: /disclose draft <case> <domain> "
                        "[contact]")
            outcome = self.context.tools.call(
                "disclose_draft", case=parts[1], domain=parts[2],
                contact=parts[3] if len(parts) > 3 else "")
            if not outcome.ok:
                return (f"draft failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            return (f"disclosure draft at {v.get('file')} — "
                    f"{v.get('records', 0)} record(s), "
                    f"integrity {v.get('integrity', '?')}")
        return ("usage: /disclose score <kind> [sensitivity] [reach] "
                "[scale] | contacts <domain> | draft <case> <domain> "
                "[contact]")

    def _control_seed(self, tail: str, chat_key: str = "") -> str:
        # /seed <domain> [only,...] | email <addr> | ip <ip> |
        # words <url>... — keyless seed sources (owner's seed_sources):
        # passive DNS, URL history, scan indexes, host intel, email
        # reputation. Every source answers anonymously; a dead source
        # is a row in sources_failed, never a crash. Keyed providers
        # are listed, never used.
        parts = (tail or "").split()
        if not parts:
            return ("usage: /seed <domain> [only,...] | email <addr> | "
                    "ip <ip> | words <url>...")
        if parts[0].lower() == "ip":
            if len(parts) < 2:
                return "usage: /seed ip <ip>"
            outcome = self.context.tools.call("ip_intel", ip=parts[1])
            if not outcome.ok:
                return (f"ip intel failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            items = v.get("items") or []
            ports = [i["value"] for i in items if i.get("kind") == "port"]
            vulns = [i["value"] for i in items if i.get("kind") == "vuln"]
            lines = [f"{parts[1]}: {len(ports)} port(s), "
                     f"{len(vulns)} vuln(s)"]
            if ports:
                lines.append("  ports: " + ", ".join(ports))
            if vulns:
                lines.append("  vulns: " + ", ".join(vulns))
            return "\n".join(lines)
        if parts[0].lower() == "email":
            if len(parts) < 2:
                return "usage: /seed email <addr>"
            outcome = self.context.tools.call(
                "seed_harvest", email=parts[1])
            if not outcome.ok:
                return (f"seed failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            lines = [f"{parts[1]}: {v.get('total', 0)} item(s)"]
            for item in (v.get("email") or []) + (v.get("profile") or []):
                extra = item.get("extra") or {}
                lines.append(f"  {item.get('kind')}: {item.get('value')} "
                             f"({item.get('source')}) "
                             f"reputation {extra.get('reputation')}")
            if v.get("sources_failed"):
                lines.append("  failed: " + "; ".join(v["sources_failed"]))
            return "\n".join(lines)
        if parts[0].lower() == "words":
            if len(parts) < 2:
                return "usage: /seed words <url>..."
            outcome = self.context.tools.call(
                "seed_wordlist", urls=parts[1:])
            if not outcome.ok:
                return (f"seed words failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            words = v.get("words") or []
            return (f"{v.get('count', 0)} word(s): "
                    + (", ".join(words[:40]) if words else "none"))
        outcome = self.context.tools.call(
            "seed_harvest", domain=parts[0],
            only=parts[1] if len(parts) > 1 else "")
        if not outcome.ok:
            return (f"seed failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        lines = [f"{parts[0]}: {v.get('total', 0)} item(s) from "
                 f"{v.get('sources_run', 0)} source(s)"]
        for kind in ("host", "url", "port", "vuln"):
            rows = v.get(kind) or []
            if rows:
                lines.append(f"  {kind}: "
                             + ", ".join(r["value"] for r in rows[:12])
                             + (" …" if len(rows) > 12 else ""))
        if v.get("sources_failed"):
            lines.append("  failed: " + "; ".join(v["sources_failed"]))
        return "\n".join(lines)

    def _control_sec(self, tail: str, chat_key: str = "") -> str:
        # /sec — the security probe batch (owner's probe organs): scope,
        # params, inject, jwt, graphql, race, cors, planner, leaks,
        # dossier, bans, capture, amplify, replay, chain, attack. The
        # same brain tools the CLI calls, reached the way /combo and
        # /seed reach theirs: self.context.tools.call(...). Every probe
        # runs under a scope file (--case <name> or --scope <file>); no
        # scope, no probe — the tool refuses and the refusal is the
        # reply. Owner-only (not in PUBLIC_COMMANDS).
        def _flags(parts: list[str]) -> tuple[list[str], str, str,
                                              dict[str, str]]:
            rest: list[str] = []
            case = scope = ""
            markers: dict[str, str] = {}
            i = 0
            while i < len(parts):
                if parts[i] == "--case" and i + 1 < len(parts):
                    case = parts[i + 1]
                    i += 2
                elif parts[i] == "--scope" and i + 1 < len(parts):
                    scope = parts[i + 1]
                    i += 2
                elif parts[i] in ("--success", "--dupe", "--id-field") \
                        and i + 1 < len(parts):
                    markers[parts[i][2:].replace("-", "_")] = parts[i + 1]
                    i += 2
                else:
                    rest.append(parts[i])
                    i += 1
            return rest, case, scope, markers

        def _call(tool: str, **kw: object) -> tuple[bool, object]:
            outcome = self.context.tools.call(tool, **kw)
            if not outcome.ok:
                return False, (f"{tool} failed: "
                               f"{getattr(outcome.error, 'message', outcome.error)}")
            return True, (outcome.value or {})

        def _fail(msg: object) -> str:
            return str(msg)

        parts = (tail or "").split()
        if not parts:
            return ("usage: /sec case init <name> | scope check <url> | "
                    "params confirm <url> <names> | inject <url> <param> | "
                    "jwt <token> | graphql probe <url> | race <url> | "
                    "cors <url> | plan next <case> | leaks <addr> | "
                    "dossier <subject> | ban state <subject> | "
                    "chain <case> <usernames> | attack <host> <usernames> "
                    "[--case C | --scope F]")
        verb = parts[0].lower()
        if verb in ("status", "caps", "modules", "backends",
                    "plugins"):
            return self._control_security(verb)
        rest, case, scope, markers = _flags(parts[1:])
        if verb == "case":
            if rest and rest[0] == "init" and len(rest) >= 2:
                from ...security.case import home_of, init_case
                made = init_case(home_of(self.context), rest[1])
                return (f"case {made['case']} ready at {made['dir']}\n"
                        f"scope template: {made['scope']} — list the "
                        f"hosts under test in it before any probe runs")
            if rest and rest[0] == "list":
                from pathlib import Path as _P

                from ...security.case import home_of
                root = _P(home_of(self.context)) / "data" / "evidence"
                names = sorted(p.name for p in root.iterdir()
                               if p.is_dir()) if root.is_dir() else []
                return "cases: " + (", ".join(names) if names else "none yet")
            return "usage: /sec case init <name> | list"
        if verb == "scope":
            if rest and rest[0] == "load":
                ok, v = _call("scope_load", path="", case=case)
                if not ok:
                    return _fail(v)
                return f"scope: {v}"
            if rest and rest[0] == "check" and len(rest) >= 2:
                ok, v = _call("scope_check", path="", url=rest[1], case=case)
                if not ok:
                    return _fail(v)
                return (f"{rest[1]}: "
                        f"{'in scope' if v.get('in_scope') else 'OUT OF SCOPE'}")
            return "usage: /sec scope load | check <url> [--case C | --scope F]"
        if verb == "params":
            if rest and rest[0] == "mine" and len(rest) >= 2:
                ok, v = _call("param_mine", case=rest[1])
                if not ok:
                    return _fail(v)
                cands = v.get("candidates") or {}
                return (f"{len(cands)} host(s): " + ", ".join(
                    f"{h} ({n})" for h, n in sorted(cands.items())))
            if rest and rest[0] == "confirm" and len(rest) >= 3:
                ok, v = _call("param_confirm", url=rest[1], names=rest[2],
                              scope=scope, case=case)
                if not ok:
                    return _fail(v)
                found = v.get("confirmed") or []
                return ("confirmed: " + ", ".join(
                    f"{p.get('name')} ({p.get('where')})" for p in found)
                    if found else "nothing confirmed")
            return ("usage: /sec params mine <case> | confirm <url> "
                    "<names> [--case C | --scope F]")
        if verb == "inject":
            if len(rest) < 2:
                return ("usage: /sec inject <url> <param> "
                        "[--case C | --scope F]")
            ok, v = _call("inject_probe", url=rest[0], param=rest[1],
                          scope=scope, case=case)
            if not ok:
                return _fail(v)
            found = v.get("findings") or []
            lines = [f"{v.get('url')}: {len(found)} finding(s)"]
            for f in found:
                lines.append(f"  {f.get('class')}: {f.get('evidence', '')[:80]}")
            return "\n".join(lines)
        if verb == "jwt":
            if not rest:
                return "usage: /sec jwt <token>"
            ok, v = _call("jwt_attack", token=rest[0])
            if not ok:
                return _fail(v)
            confirmed = v.get("confirmed") or []
            lines = [f"{len(confirmed)} confirmed attack(s)"]
            for r in confirmed:
                lines.append(f"  {r.get('test')}: {str(r.get('detail', ''))[:80]}")
            return "\n".join(lines)
        if verb == "graphql":
            if len(rest) < 2:
                return ("usage: /sec graphql probe <url> | amplify <url> "
                        "[count] [--case C | --scope F]")
            if rest[0] == "probe":
                ok, v = _call("graphql_probe", url=rest[1],
                              scope=scope, case=case)
                if not ok:
                    return _fail(v)
                return (f"{rest[1]}: introspection "
                        f"{'on' if v.get('introspection') else 'off'}, "
                        f"{v.get('types')} type(s), "
                        f"{len(v.get('mutations') or [])} mutation(s), "
                        f"sensitive: {', '.join(v.get('sensitive') or []) or 'none'}")
            if rest[0] == "amplify":
                count = rest[2] if len(rest) >= 3 and rest[2].isdigit() else "50"
                ok, v = _call("graphql_amplify", url=rest[1], count=count,
                              scope=scope, case=case)
                if not ok:
                    return _fail(v)
                return (f"amplified: {v.get('answered')} of "
                        f"{v.get('requested')} answered "
                        f"({'ok' if v.get('ok') else 'rejected'})")
            return "usage: /sec graphql probe <url> | amplify <url> [count]"
        if verb == "race":
            if not rest:
                return "usage: /sec race <url> [count] [--case C | --scope F]"
            count = rest[1] if len(rest) >= 2 and rest[1].isdigit() else "20"
            ok, v = _call("race_wave", url=rest[0], count=count,
                          scope=scope, case=case)
            if not ok:
                return _fail(v)
            return (f"race: {v.get('sent')} sent, {v.get('answered')} "
                    f"answered, verdict {v.get('verdict')}")
        if verb == "cors":
            if not rest:
                return "usage: /sec cors <url> [--case C | --scope F]"
            ok, v = _call("cors_probe", url=rest[0], scope=scope, case=case)
            if not ok:
                return _fail(v)
            hits = v.get("findings") or []
            lines = [f"{rest[0]}: {v.get('verdict')} "
                     f"({len(hits)} origin(s) with headers)"]
            for h in hits:
                lines.append(f"  {h.get('origin')}: "
                             f"{h.get('severity', h.get('error', ''))}")
            return "\n".join(lines)
        if verb == "csrf":
            if not rest:
                return "usage: /sec csrf <action-url> [k=v ...]"
            fields: dict[str, str] = {}
            for token in rest[1:]:
                if "=" in token:
                    key, _, value = token.partition("=")
                    fields[key.strip()] = value.strip()
            ok, v = _call("csrf_poc", action=rest[0], fields=fields)
            if not ok:
                return _fail(v)
            return f"csrf PoC: {v.get('bytes', 0)} bytes" + (
                f" saved to {v.get('file')}" if v.get("file") else "")
        if verb == "plan":
            if len(rest) < 2:
                return ("usage: /sec plan next <case> | add <case> <class> "
                        "<target> | resolve <case> <id> <true|false>")
            if rest[0] == "next":
                ok, v = _call("plan_next", case=rest[1])
                if not ok:
                    return _fail(v)
                nxt = v.get("next") or []
                lines = [f"next ({len(nxt)}):"]
                for h in nxt:
                    lines.append(f"  {h.get('id')}: {h.get('class')} "
                                 f"{h.get('target')} "
                                 f"[{h.get('confidence')}]")
                return "\n".join(lines)
            if rest[0] == "add" and len(rest) >= 4:
                ok, v = _call("plan_add", case=rest[1], cls=rest[2],
                              target=rest[3],
                              param=" ".join(rest[4:]) if len(rest) > 4 else "")
                if not ok:
                    return _fail(v)
                return f"added {v.get('id')}: {v.get('class')} {v.get('target')}"
            if rest[0] == "resolve" and len(rest) >= 4:
                ok, v = _call("plan_resolve", case=rest[1], id=rest[2],
                              confirmed=rest[3])
                if not ok:
                    return _fail(v)
                return f"{v.get('id')}: {v.get('state')}"
            return ("usage: /sec plan next <case> | add <case> <class> "
                    "<target> | resolve <case> <id> <true|false>")
        if verb == "leaks":
            if not rest:
                return "usage: /sec leaks <email|username|domain>"
            target = rest[0]
            kw: dict[str, str] = {}
            if "@" in target:
                kw["email"] = target
            elif "." in target:
                kw["domain"] = target
            else:
                kw["username"] = target
            ok, v = _call("leaks_harvest", **kw)
            if not ok:
                return _fail(v)
            skipped = v.get("sources_skipped_no_key") or []
            lines = [f"{target}: "
                     f"{'EXPOSED' if v.get('exposed') else 'not seen'} "
                     f"({len(v.get('passwords') or [])} password(s), "
                     f"{len(v.get('sessions') or [])} session(s))"]
            if skipped:
                lines.append("keyed sources skipped (no key): "
                             + ", ".join(skipped))
            return "\n".join(lines)
        if verb == "dossier":
            if not rest:
                return "usage: /sec dossier <username|email>"
            kind = "email" if "@" in rest[0] else "username"
            ok, v = _call("dossier_build", subject=rest[0], kind=kind)
            if not ok:
                return _fail(v)
            return (f"{v.get('subject')}: tier {v.get('tier')} "
                    f"({v.get('score')}/100)")
        if verb == "ban":
            if len(rest) < 2:
                return ("usage: /sec ban report <platform> <target> "
                        "<session> | state <subject> | appeal <handle>")
            if rest[0] == "state":
                ok, v = _call("ban_state", subject=rest[1])
                if not ok:
                    return _fail(v)
                states = v.get("states") or {}
                return (f"{rest[1]}: " + ", ".join(
                    f"{p}={s}" for p, s in sorted(states.items()))
                    if states else f"{rest[1]}: no ban state recorded")
            if rest[0] == "appeal":
                ok, v = _call("ban_appeal", handle=rest[1])
                if not ok:
                    return _fail(v)
                return (f"appeal drafts: {len(v.get('files') or [])} file(s) "
                        f"on {', '.join(v.get('platforms') or [])}")
            if rest[0] == "report" and len(rest) >= 4:
                ok, v = _call("ban_report", platform=rest[1], target=rest[2],
                              session_account=rest[3])
                if not ok:
                    return _fail(v)
                return (f"report {v.get('platform')}: "
                        f"{'sent' if v.get('ok') else 'failed'} "
                        f"(HTTP {v.get('status', '?')})")
            return ("usage: /sec ban report <platform> <target> <session> | "
                    "state <subject> | appeal <handle>")
        if verb == "capture":
            if not rest:
                return "usage: /sec capture <platform> — a headed browser opens; file one report by hand"
            ok, v = _call("report_capture", platform=rest[0])
            if not ok:
                return _fail(v)
            return f"captured: {v.get('saved')}"
        if verb == "amplify":
            if not rest:
                return "usage: /sec amplify <template-file> [count] [--case C | --scope F]"
            count = rest[1] if len(rest) >= 2 and rest[1].isdigit() else "20"
            ok, v = _call("report_amplify", template=rest[0], count=count,
                          scope=scope, case=case)
            if not ok:
                return _fail(v)
            return (f"amplified: {v.get('attempted')} attempt(s), "
                    f"{v.get('counted')} counted, {v.get('dupes')} dupes, "
                    f"{v.get('blocked')} blocked")
        if verb in ("replay", "diagnose"):
            if len(rest) < 1:
                return f"usage: /sec {verb} <url> [{{json body}}] [--case C | --scope F]"
            import json as _json
            body: dict[str, object] = {}
            if len(rest) >= 2 and rest[1].startswith("{"):
                try:
                    body = _json.loads(" ".join(rest[1:]))
                except ValueError:
                    return "--body must be a JSON object"
            tool = "replay_run" if verb == "replay" else "replay_diagnose"
            ok, v = _call(tool, url=rest[0], body=body, kinds={},
                          success=markers.get("success", ""),
                          dupe=markers.get("dupe", ""),
                          id_field=markers.get("id_field", ""),
                          scope=scope, case=case)
            if not ok:
                return _fail(v)
            if verb == "replay":
                return (f"replayed: {v.get('attempted')} attempt(s), "
                        f"{v.get('counted')} counted, {v.get('dupes')} dupes, "
                        f"{v.get('blocked')} blocked")
            suspects = v.get("suspects") or []
            return ("suspects: " + ", ".join(suspects)
                    if suspects else "no single field explains the refusal")
        if verb == "chain":
            if len(rest) < 2:
                return "usage: /sec chain <case> <usernames> [passwords]"
            ok, v = _call("sec_chain", case=rest[0], usernames=rest[1],
                          passwords=rest[2] if len(rest) >= 3 else "")
            if not ok:
                return _fail(v)
            runs = v.get("runs") or []
            lines = [f"chain {rest[0]}: {len(runs)} run(s)"]
            for r in runs:
                if r.get("skipped"):
                    lines.append(f"  {r.get('hypothesis')}: skipped — "
                                 f"{r.get('note', '')}")
                    continue
                lines.append(f"  {r.get('hypothesis')}: "
                             f"{len(r.get('found') or [])} found, "
                             f"{r.get('attempts')} attempt(s)")
            return "\n".join(lines)
        if verb == "attack":
            if len(rest) < 2:
                return ("usage: /sec attack <host> <usernames> [passwords] "
                        "[--case C | --scope F]")
            ok, v = _call("attacker", host=rest[0], usernames=rest[1],
                          passwords=rest[2] if len(rest) >= 3 else "",
                          scope=scope, case=case)
            if not ok:
                return _fail(v)
            found = v.get("found") or []
            lines = [f"attack {rest[0]}: {v.get('attempts')} attempt(s), "
                     f"{len(found)} found"]
            for f in found:
                lines.append(f"  + {f.get('login')}")
            return "\n".join(lines)
        return ("unknown /sec verb — try: case, scope, params, inject, jwt, "
                "graphql, race, cors, csrf, plan, leaks, dossier, ban, "
                "capture, amplify, replay, diagnose, chain, attack")

    def _control_security(self, tail: str,
                          chat_key: str = "") -> Any:
        # /security [status|caps|modules|backends|plugins] — the
        # arsenal's honest status (census #16): designed frame,
        # individually copyable commands, buttons that land on
        # the exact view they name. Owner-only (not public).
        from ...security.standalone import FORMATTERS, buttons_for, security_status
        from ...social.chat.tgbot_buttons import actionable, grid_layout
        view = (tail or "status").strip().lower().split()[0] \
            if (tail or "").strip() else "status"
        if view not in FORMATTERS:
            view = "status"
        text = FORMATTERS[view](security_status())
        return actionable(text, grid_layout([buttons_for(view)]))

    def _control_av(self, tail: str, chat_key: str = "") -> Any:
        # /av [status] | /av scan <path> | /av quarantine |
        # /av restore <id> | /av purge <id> — antivirus, thin verb
        # over core/antivirus + security/av_sweep. Owner-only.
        # "unknown" is a real answer (no determination — the builtin
        # engine cannot clear a file), never a synonym for clean.
        from ...core.antivirus import (
            detect_antivirus,
            quarantine_dir_for,
            scan_path,
        )
        from ...security.av_sweep import (
            list_quarantine,
            purge_quarantine,
            read_sweep_state,
            restore_quarantine,
        )

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "status"
        context = self.context
        if verb == "status":
            info = detect_antivirus()
            state = read_sweep_state(context)
            rows = list_quarantine(context)
            lines = [f"🛡️ antivirus: {info.primary or 'none'}"
                     + (f" ({info.detail})" if info.detail else "")]
            if state is None:
                lines.append("  last sweep: never run (daily 03:00)")
            else:
                lines.append(
                    f"  last sweep: scanned {state.get('scanned', 0)}, "
                    f"{state.get('infected', 0)} infected, "
                    f"{state.get('unknown', 0)} unknown")
            lines.append(f"  quarantine: {len(rows)} file(s)")
            lines.append("  /av scan <path> · /av quarantine · "
                         "/av restore <id> · /av purge <id>")
            return "\n".join(lines)
        if verb == "scan":
            if len(parts) < 2:
                return "usage: /av scan <path>"
            target = " ".join(parts[1:])
            try:
                out = scan_path(
                    target,
                    quarantine_dir=quarantine_dir_for(context))
            except Exception as exc:  # noqa: BLE001 - scan never raises
                return f"🛡️ scan failed: {exc}"
            lines = [f"🛡️ {target}: {out.verdict} ({out.engine})"]
            if out.threat:
                lines.append(f"  threat: {out.threat}")
            if out.quarantined_to:
                lines.append(f"  quarantined: {out.quarantined_to}")
            if out.verdict == "unknown":
                lines.append(f"  unverified, not clean: {out.detail}")
            return "\n".join(lines)
        if verb == "quarantine":
            rows = list_quarantine(context)
            if not rows:
                return "🛡️ quarantine: empty"
            lines = ["🛡️ quarantine:"]
            for r in rows[:10]:
                lines.append(
                    f"  {str(r.get('sha256') or '')[:12]} "
                    f"{r.get('threat') or 'unknown threat'} — "
                    f"{r.get('original_path') or ''}")
            lines.append("  /av restore <id> · /av purge <id> "
                         "(id = sha prefix or filename)")
            return "\n".join(lines)
        if verb == "restore":
            if len(parts) < 2:
                return "usage: /av restore <id>"
            out = restore_quarantine(context, parts[1])
            if not out.get("ok"):
                return f"🛡️ restore failed: {out.get('error')}"
            return (f"🛡️ restored to {out.get('restored_to')}\n"
                    f"  {out.get('note', '')}")
        if verb == "purge":
            if len(parts) < 2:
                return "usage: /av purge <id>"
            out = purge_quarantine(context, parts[1])
            if not out.get("ok"):
                return f"🛡️ purge failed: {out.get('error')}"
            return f"🛡️ purged {out.get('purged')} (was: {out.get('threat')})"
        return ("usage: /av [status] | /av scan <path> | "
                "/av quarantine | /av restore <id> | /av purge <id>")

    def _control_bin(self, tail: str, chat_key: str = "") -> str:
        # /bin <digits> | gen <prefix> [count] [length] |
        # check <number> [mm yyyy] [cvv] | spam <prefix> [count] —
        # card tooling (owner's cards). Lookup is keyless BIN intel;
        # generate is Luhn-complete from a prefix; check is structural
        # only from chat — a LIVE verdict needs a gateway key, which
        # chat never carries; that stays a brain-tool call.
        parts = (tail or "").split()
        if not parts:
            return ("usage: /bin <digits> | gen <prefix> [count] [length] "
                    "| check <number> [mm yyyy] [cvv] | spam <prefix> "
                    "[count]")
        verb = parts[0].lower()
        if verb == "gen":
            if len(parts) < 2:
                return "usage: /bin gen <prefix> [count] [length]"
            kw = {"bin": parts[1]}
            if len(parts) > 2:
                kw["count"] = parts[2]
            if len(parts) > 3:
                kw["length"] = parts[3]
            outcome = self.context.tools.call("bin_generate", **kw)
            if not outcome.ok:
                return (f"bin generate failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            lines = [f"{v.get('count', 0)} card(s) from {parts[1]}:"]
            for c in v.get("cards") or []:
                lines.append(f"  {c['number']}|{c['exp']}|{c['cvv']} "
                             f"[{c['brand']}]")
            return "\n".join(lines)
        if verb == "check":
            if len(parts) < 2:
                return "usage: /bin check <number> [mm yyyy] [cvv]"
            kw = {"number": parts[1]}
            if len(parts) > 3:
                kw["month"] = parts[2]
                kw["year"] = parts[3]
            if len(parts) > 4:
                kw["cvv"] = parts[4]
            outcome = self.context.tools.call("card_check", **kw)
            if not outcome.ok:
                return (f"card check failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            return (f"{v.get('number')} [{v.get('brand')}] "
                    f"{v.get('verdict')} — {v.get('reason')} "
                    f"(structural only; a LIVE verdict needs a gateway "
                    f"key via the card_check tool)")
        if verb == "spam":
            if len(parts) < 2:
                return "usage: /bin spam <prefix> [count]"
            kw = {"bin": parts[1]}
            if len(parts) > 2:
                kw["count"] = parts[2]
            outcome = self.context.tools.call("card_spam", **kw)
            if not outcome.ok:
                return (f"card spam failed: "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            counts = v.get("counts") or {}
            return (f"{parts[1]}: {v.get('count', 0)} card(s) in "
                    f"{v.get('seconds', 0)}s — "
                    + ", ".join(f"{k} {n}"
                                for k, n in sorted(counts.items())))
        outcome = self.context.tools.call("bin_lookup", bin=parts[0])
        if not outcome.ok:
            return (f"bin lookup failed: "
                    f"{getattr(outcome.error, 'message', outcome.error)}")
        v = outcome.value
        if not v.get("ok"):
            return f"{parts[0]}: {v.get('reason', 'unknown BIN')}"
        return (f"{v.get('bin')}: {v.get('scheme') or '?'} "
                f"{v.get('brand') or ''} {v.get('type') or ''} — "
                f"{v.get('bank') or 'unknown bank'}, "
                f"{v.get('country') or 'unknown country'}"
                + (" (prepaid)" if v.get("prepaid") else ""))

    def _control_toolhub(self, tail: str, chat_key: str = "") -> Any:
        """Tool hub: /toolhub | /toolhub proxy [run] | /toolhub bin [digits] | /toolhub help.

        (Named toolhub because /hub is already the media hub — see
        control.py. The card itself still says "Devon Hub".)

        Buttons: on Telegram the adapter derives each screen's
        keyboard from the reply text (header markers) / the toolhub
        origin. On WhatsApp there is no derivation, so the handler
        returns the screen's keyboard explicitly (ActionableMessage
        via :meth:`_hub_wrap`) — register #27: the card claimed
        buttons that were silently dropped. Gating is the existing
        grant: ``toolhub`` is not a public kind, so non-owners are
        denied before dispatch.
        """
        from ...social.chat.hub import (
            bin_usage_text,
            format_bin_result,
            hub_help_text,
            hub_text,
            keyboard_for_screen,
            lookup_bin,
            proxy_intro_text,
        )

        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        if verb == "help":
            return self._hub_wrap(chat_key, hub_help_text(), "help")
        if verb == "bin":
            if not rest:
                return self._hub_wrap(chat_key, bin_usage_text(), "bin")
            # The result screen carries its own keyboard (Back to
            # BIN, one level up — the BIN screen itself carries
            # Back to Hub, so the path back is never cut). The
            # map's bin_result screen exists for exactly this, and
            # the Bot API derivation already gives it; the authored
            # wrap used to pass "bin" here and skip a level.
            return self._hub_wrap(
                chat_key, format_bin_result(lookup_bin(rest)),
                "bin_result")
        if verb == "proxy":
            # Stack: /toolhub proxy IS the tool screen (intro + Refresh +
            # Back); only "run" executes the flow.
            if not rest:
                return self._hub_wrap(
                    chat_key, proxy_intro_text(), "proxy")
            if rest == "run":
                return self._hub_proxy_flow(chat_key)
            from ...social.chat.tgbot_buttons import actionable

            return actionable(
                "unknown proxy action.",
                [[("🧰 Proxy screen", "toolhub proxy")],
                 [("🔄 Refresh the pool", "toolhub proxy run")]])
        if verb:
            return ("usage: /toolhub | /toolhub proxy [run] | /toolhub bin <digits> "
                    "| /toolhub help")
        return self._hub_wrap(
            chat_key, hub_text(proxy_line=self._hub_proxy_line()), "hub",
            keyboard=keyboard_for_screen("hub"))

    def _hub_wrap(self, chat_key: str, text: str, screen: str,
                  keyboard: Any = None) -> Any:
        """Attach a hub screen's buttons where the surface needs them.

        Register #27 (2026-11-05): the hub copy says "tap a button
        below" — on Telegram the bot adapter derives the keyboard
        from the text, but WhatsApp has no derivation, so the reply
        went out buttonless while claiming buttons. On WhatsApp the
        handler returns an ActionableMessage carrying the screen's
        real keyboard (the bridges render it natively); every other
        surface keeps the plain-string derivation path. If the
        platform cannot take buttons at send time,
        ``_send_control_reply``'s honesty rule rewrites the copy to
        a numbered fallback — the claim is never left standing
        without the buttons.

        AA-77 (2026-11-05): the Telegram USERBOT surface has no
        derivation either — it now renders real inline keyboards
        (TelegramAdapter._inline_markup + its CallbackQuery
        handler), so it takes the authored keyboard here exactly
        like WhatsApp.

        gapfix144 (2026-11-25): the Bot API surfaces
        (telegram-bot / telegram-personal) take the authored
        keyboard here too. The 2026-11-05 gate left them on the
        derivation path, and the derivation path cannot edit in
        place: the bot-adapter nav-edit gate refuses every
        stamped render (the funnel's "<i>Powered by
        peacethefirst</i>" stamp makes parse_mode="HTML"), so
        every hub tap stacked a new message — the ae8b3ddb
        regression. The authored keyboard IS
        keyboard_for_screen(screen) — the same set derivation
        produces — so nothing changes visually; the session
        declaration is what the gate's refusal was eating.
        """
        platform = (chat_key or "").partition(":")[0].strip().lower()
        if platform != "whatsapp" and not platform.startswith(
                "telegram"):
            return text
        from ...social.chat.hub import keyboard_for_screen
        from ...social.chat.tgbot_buttons import actionable
        # Hub screens are a live session (presentation
        # architecture): on the surfaces that take the authored
        # keyboard here, navigation renders edit the ONE screen
        # message in place — the same live-edit the Bot API
        # surface's nav-edit seam gives its hub. Continuation
        # renders belong in the recorded screen message.
        return actionable(text, keyboard or keyboard_for_screen(screen),
                          session="hub", session_edit=True)

    def _hub_home(self) -> Any:
        """Devon's home dir (cooldown store lives under it)."""
        from pathlib import Path

        home = getattr(getattr(self.context, "settings", None),
                       "home", "") or "~/.nomorals"
        return Path(os.path.expanduser(home))

    def _hub_proxy_line(self) -> str | None:
        """Live pool state for the hub card (best-effort; None →
        the card says the pool is unknown instead of a stale
        number)."""
        try:
            from ...tools.proxylab import ProxyLab

            st = ProxyLab(self.context).status()
            total = int(st.get("working_total", 0))
            fresh = int(st.get("fresh_24h", 0))
            if total <= 0:
                return "empty — tap Proxy to refresh"
            return f"{total} working ({fresh} fresh <24h)"
        except Exception as exc:  # noqa: BLE001 - best-effort card state
            record_failure("runtime_system._hub_proxy_line", exc)
            return None

    def _hub_proxy_flow(self, chat_key: str) -> Any:
        """Proxy screen: cooldown → live progress → file → summary.

        Cooldown is checked FIRST (no wasted scrape on a cooled-down
        user). Progress edits are best-effort: if the progress
        message or adapter edit fails, the flow continues and the
        summary still returns — progress never blocks results.

        Every terminal screen is wrapped (register #27) so the
        surfaces without derivation (WhatsApp/userbot) get their
        buttons: cooldown → proxy_cooldown, every result (failed
        refresh, no working proxies, success) → proxy_result.
        """
        from ...social.chat.hub import PROXY_COOLDOWN_S, CooldownStore, proxy_intro_text
        from ...social.chat.progress import LIVE_TICK_S, ProgressReporter
        from ...tools.proxylab import ProxyLab

        store = CooldownStore(self._hub_home() / "hub" / "cooldowns.json")
        left = store.remaining(chat_key, "proxy", PROXY_COOLDOWN_S)
        if left > 0:
            return self._hub_wrap(
                chat_key,
                ("🌐 Proxy lab\n\n"
                 f"⏳ cooling down — try again in "
                 f"{CooldownStore.remaining_text(left)}.\n"
                 "(one generation per hour per chat)"),
                "proxy_cooldown")
        store.mark(chat_key, "proxy")

        chat = self._ref_from_key(chat_key)
        progress: ProgressReporter | None = None
        try:
            sent = self.gateway.send(chat.platform, chat,
                                     proxy_intro_text())
            message_id = getattr(sent, "message_id", None)
            if message_id:
                adapter = self.gateway._adapter_for(chat.platform)

                def _emit(text: str, _a=adapter, _c=chat,
                          _m=message_id) -> None:
                    _a.edit_progress(_c, _m, text)

                # Titled → the status grammar (design absorption
                # #1): the trace folds into one ✓/✗ line at the
                # end; steps below are bare step labels, the
                # reporter owns the title + glyph + elapsed.
                progress = ProgressReporter(
                    _emit, title="🌐 Proxy lab", tick_s=LIVE_TICK_S,
                    coalescing_emit=True)
        except Exception as exc:  # noqa: BLE001 - progress best-effort
            record_failure("runtime_system._hub_proxy_flow", exc)
            progress = None

        lab = ProxyLab(self.context)
        try:
            if progress is not None:
                progress.milestone("scraping free lists…")

            def _on_source(name: str, added: int, err: str) -> None:
                if progress is None:
                    return
                if err:
                    progress.milestone(
                        f"{name} failed ({err[:60]})")
                else:
                    progress.milestone(
                        f"scraped {name}: {added} candidates")

            def _on_test(done: int, total: int, _p: Any) -> None:
                if progress is not None:
                    progress.count(done, total, "testing")

            report = lab.refresh(on_scrape_source=_on_source,
                                 on_test_progress=_on_test)
        except Exception as exc:  # noqa: BLE001 - named, not swallowed
            if progress is not None:
                progress.fail(f"failed: {exc}")
            return self._hub_wrap(
                chat_key, f"🌐 Proxy lab — refresh failed: {exc}",
                "proxy_result")

        file_out = lab.active_file()
        if not file_out.get("written"):
            if progress is not None:
                progress.finish("no working proxies")
            return self._hub_wrap(
                chat_key,
                ("🌐 Proxy lab — no working proxies right now\n"
                 f"({file_out.get('note', 'refresh found nothing alive')})\n"
                 "Free proxies rot fast — try again later."),
                "proxy_result")
        sent = False
        try:
            result = self.gateway.send_file(
                chat.platform, chat, file_out["path"],
                caption=f"{file_out['count']} working proxies "
                        "(fastest first)")
            sent = bool(getattr(result, "ok", False))
        except Exception as exc:  # noqa: BLE001 - console adapter
            record_failure("runtime_system._hub_proxy_flow", exc)
            sent = False
        if progress is not None:
            progress.finish("done")

        schemes = ", ".join(
            f"{s}×{n}" for s, n in
            sorted((report.get("by_scheme") or {}).items()))
        countries: list[str] = []
        for item in report.get("best") or []:
            code = item.get("country")
            if code and code not in countries:
                countries.append(code)
            if len(countries) >= 5:
                break
        lines = [
            f"🌐 Proxy lab — {file_out['count']} working proxies",
            f"tested: {report.get('tested', '?')} candidates",
        ]
        if schemes:
            lines.append(f"protocols: {schemes}")
        if countries:
            lines.append(f"countries: {', '.join(countries)}")
        lines.append("Free proxies rot fast — expect tens of minutes "
                     "of life; refresh when they die.")
        if sent:
            lines.append("File sent above ☝️")
        else:
            lines.append(f"file: {file_out['path']} "
                         "(plain chat — no file sending on this adapter)")
        return self._hub_wrap(chat_key, "\n".join(lines), "proxy_result")

    def _control_macro(self, tail: str, chat_key: str) -> str:
        parts = (tail or "").split(None, 1)
        if not parts or parts[0].lower() in {"list", ""}:
            outcome = self.context.tools.call("macro_list")
            if not outcome.ok:
                return f"macro failed: {getattr(outcome.error, 'message', outcome.error)}"
            macros = outcome.value["macros"]
            if not macros:
                return "no macros yet — /record start <name>, do things, /record stop"
            lines = ["macros:"]
            for m in macros:
                tools = ", ".join(m["tools"])
                lines.append(f"  {m['name']} — {m['steps']} steps ({tools}) "
                             f"[runs: {m['runs']}]")
            return "\n".join(lines)
        name = parts[0]
        overrides = parts[1].strip() if len(parts) > 1 else ""
        outcome = self.context.tools.call("macro_run", name=name, overrides=overrides)
        if not outcome.ok:
            return f"macro failed: {getattr(outcome.error, 'message', outcome.error)}"
        v = outcome.value
        lines = [f"▶ {v['macro']}: {v['summary']} ({v['seconds']}s)"]
        for step in v["steps"]:
            mark = "✓" if step["ok"] else "✗"
            lines.append(f"  {mark} {step['step']}: {step['tool']} — {step['result'][:120]}")
        chat = self._ref_from_key(chat_key)
        return self._send_long_checked(
            chat.platform, chat, "\n".join(lines),
            title="macro", frame_title="macro")

    def _control_file(self, tail: str, chat_key: str) -> str:
        parts = (tail or "").split()
        if len(parts) < 3:
            return "usage: /file <platform> <chat_id> <path> [caption]"
        platform, chat_id, path = parts[0], parts[1], parts[2]
        caption = " ".join(parts[3:]) if len(parts) > 3 else ""
        outcome = self.context.tools.call(
            "file_send", platform=platform, chat_id=chat_id,
            path=path, caption=caption)
        if not outcome.ok:
            return f"file send failed: {getattr(outcome.error, 'message', outcome.error)}"
        v = outcome.value
        return (f"📎 sent {os.path.basename(v['path'])} "
                f"({v['bytes'] // 1024} KB) → {platform}:{chat_id}")

    # ── database: /db ────────────────────────────────────────────────────────
    def _control_db(self, tail: str) -> str:
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "counts"
        tools = self.context.tools
        if verb == "tables":
            outcome = tools.call("db_tables")
            if not outcome.ok:
                return f"db failed: {getattr(outcome.error, 'message', outcome.error)}"
            value = outcome.value
            lines = [f"tables ({value['count']}):"]
            for table in value["tables"][:100]:
                lines.append(f"  {table['name']} — {table['rows']} rows")
            return "\n".join(lines)
        if verb == "schema":
            if len(parts) < 2:
                return "usage: /db schema <table>"
            outcome = tools.call("db_schema", table=parts[1].strip())
            if not outcome.ok:
                return f"db failed: {getattr(outcome.error, 'message', outcome.error)}"
            value = outcome.value
            lines = [f"{value['table']} ({value['rows']} rows):"]
            for col in value["columns"]:
                flags = "".join(flag for cond, flag in (
                    (col["pk"], "PK"), (col["not_null"], "NN"),
                ) if cond)
                default = f" default={col['default']}" if col.get("default") is not None else ""
                lines.append(f"  {col['name']} {col['type']} {flags}{default}")
            return "\n".join(lines)
        if verb == "query":
            if len(parts) < 2:
                return "usage: /db query <select sql>"
            outcome = tools.call("db_query", sql=parts[1].strip())
            if not outcome.ok:
                return f"db failed: {getattr(outcome.error, 'message', outcome.error)}"
            value = outcome.value
            rows = value["data"][:20]
            if not rows:
                return f"{value['sql']}\n(no rows)"
            cols = value["columns"]
            lines = [" ".join(cols)]
            for row in rows:
                lines.append(" | ".join(str(row.get(c, ""))[:40] for c in cols))
            more = "" if len(rows) == value["rows"] else f"\n… {value['rows'] - len(rows)} more (limit forced ≤ 5000)"
            return "\n".join(lines) + more
        if verb == "counts":
            outcome = tools.call("db_counts")
            if not outcome.ok:
                return f"db failed: {getattr(outcome.error, 'message', outcome.error)}"
            lines = ["largest tables:"]
            for table in outcome.value["tables"]:
                lines.append(f"  {table['rows']:>8,}  {table['name']}")
            return "\n".join(lines)
        return "usage: /db tables | schema <table> | query <select sql> | counts"

    # ── artifacts: /artifact ─────────────────────────────────────────────────
    def _artifact_store(self) -> Any:
        """ArtifactStore over the context db, or None when no db is attached.

        Same construction the missions runner uses: the context's database
        plus a BlobStore in a ``blobs`` directory beside the db file.
        The documents engine's body-text extractor is wired in so the
        store's content search indexes document-format bodies too
        (the store is L2 and cannot import the engine itself).
        """
        from pathlib import Path

        from ...documents import artifact_body_text
        from ...storage.artifacts import ArtifactStore
        from ...storage.blob import BlobStore

        db = getattr(self.context, "db", None)
        if db is None:
            return None
        db_path = getattr(db, "path", None)
        blob_dir = (Path(db_path).parent / "blobs" if db_path
                    else Path("data/blobs"))
        return ArtifactStore(db, BlobStore(db, blob_dir),
                             text_extractor=artifact_body_text)

    @staticmethod
    def _resolve_artifact(store: Any, ref: str) -> Any:
        """Resolve an artifact id, an ``artifact://`` / ``artm://`` URI,
        or an alias name to the artifact (None when nothing matches)."""
        ref = (ref or "").strip()
        if not ref:
            return None
        if ref.lower().startswith("artm://"):
            ref = "artifact://" + ref[len("artm://"):]
        art = store.resolve(ref)
        if art is None:
            art = store.resolve_alias(ref)
        return art

    def _delivery_record_store(self) -> Any:
        """The delivery record registry over the context db (doc 15
        transfer/delivery records), or None when no db is attached."""
        db = getattr(self.context, "db", None)
        if db is None:
            return None
        from ...storage.delivery_records import DeliveryRecordStore

        return DeliveryRecordStore(db)

    def _begin_artifact_transfer(self, art: Any, *, kind: str,
                                 chat: Any) -> Any:
        """Journal an artifact hand-off BEFORE it is attempted
        (doc 15 delivery records: a begun transfer is a queryable
        record, so a send whose outcome is never recorded is a
        question the steward can ask). Fail-open: a registry failure
        is recorded and the send goes ahead unrecorded — recording
        never blocks a delivery. Returns the entry, or None."""
        try:
            records = self._delivery_record_store()
            if records is None:
                return None
            from ...storage.delivery_records import artifact_label

            return records.begin_transfer(
                artifact_id=art.id,
                artifact_label=artifact_label(art), kind=kind,
                from_surface="artifact store",
                platform=str(getattr(chat, "platform", "") or ""),
                chat_key=str(getattr(chat, "key", "") or ""))
        except Exception as exc:  # noqa: BLE001 - recording fails open
            record_failure("runtime_system._begin_artifact_transfer",
                           exc)
            return None

    def _complete_artifact_transfer(self, entry: Any, *, ok: bool,
                                    send_ref: str = "",
                                    error: str = "") -> None:
        """Land a begun transfer's outcome — on success the store
        mints the delivery receipt the steward cites. Fail-open
        like the begin: the send already happened either way."""
        if entry is None:
            return
        try:
            records = self._delivery_record_store()
            if records is None:
                return
            records.complete_transfer(entry.id, ok=ok,
                                      send_ref=send_ref, error=error)
        except Exception as exc:  # noqa: BLE001 - recording fails open
            record_failure(
                "runtime_system._complete_artifact_transfer", exc)

    def _artifact_unknown(self, store: Any, ref: str) -> str:
        """Honest unknown-ref reply: name the miss, show what exists."""
        lines = [f"unknown artifact {ref!r} — no id, URI, or alias matches."]
        recent = store.search(limit=5)
        if recent:
            lines.append("recent artifacts:")
            for art in recent:
                lines.append(f"  {art.id} — {art.type} ({art.size} bytes)")
        aliases = store.aliases()
        if aliases:
            lines.append("aliases: " + ", ".join(sorted(aliases)))
        if not recent and not aliases:
            lines.append("the store is empty — nothing has been saved yet.")
        return "\n".join(lines)

    def _artifact_export_path(self, store: Any, art: Any) -> Any:
        """Where a send materializes the artifact's bytes: a file named
        from its metadata (filename/name/title) or ``<type>-<id>``, with
        an extension from its mime, under ``artifact_exports`` beside
        the database (the file_send tool needs a real path)."""
        import mimetypes
        import re
        from pathlib import Path

        name = ""
        for key in ("filename", "name", "title"):
            value = (art.metadata or {}).get(key)
            if isinstance(value, str) and value.strip():
                name = value.strip()
                break
        if not name:
            name = f"{art.type}-{art.id}"
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or art.id
        if "." not in name:
            # No invented `.bin` for an unknown mime: the name stays
            # extensionless here and the send branch gives the
            # materialized file its real extension from the bytes.
            # (mimetypes maps application/octet-stream to `.bin`
            # itself, which is how nameless octet-stream artifacts
            # used to arrive as binaries — so a `.bin` guess is
            # dropped just like no guess at all.)
            ext = mimetypes.guess_extension(art.mime or "") or ""
            if ext != ".bin":
                name += ext
        db = getattr(self.context, "db", None)
        db_path = getattr(db, "path", None)
        base = Path(db_path).parent if db_path else Path("data")
        return base / "artifact_exports" / name

    #: Send-time conversion formats for /artifact send … as <fmt>:
    #: name → (extension, mime).  Aliases (md/txt) normalize to the
    #: canonical name in _ARTIFACT_CONVERT_ALIASES.
    _ARTIFACT_CONVERT_FORMATS = {
        "markdown": (".md", "text/markdown"),
        "text": (".txt", "text/plain"),
        "html": (".html", "text/html"),
        "pdf": (".pdf", "application/pdf"),
        "json": (".json", "application/json"),
        "csv": (".csv", "text/csv"),
        "docx": (".docx", "application/vnd.openxmlformats-officedocument"
                 ".wordprocessingml.document"),
        "epub": (".epub", "application/epub+zip"),
        "xlsx": (".xlsx", "application/vnd.openxmlformats-officedocument"
                 ".spreadsheetml.sheet"),
        "pptx": (".pptx", "application/vnd.openxmlformats-officedocument"
                 ".presentationml.presentation"),
    }
    _ARTIFACT_CONVERT_ALIASES = {"md": "markdown", "txt": "text"}

    def _artifact_convert(self, art: Any, data: bytes,
                          fmt_raw: str) -> tuple[bytes, str, str]:
        """Convert an artifact body through the documents engine.

        Returns (converted bytes, canonical format, extension).  The
        stored artifact is never touched — this is a derived send.
        Raises ValueError with a user-facing message for an unknown
        format, an unparseable body, or an engine refusal (e.g. csv
        from a document with no table, docx without python-docx).
        """
        from ...documents import (
            DocumentError,
            parse_bytes,
            to_csv,
            to_docx,
            to_epub,
            to_html,
            to_json,
            to_markdown,
            to_pdf,
            to_pptx,
            to_text,
            to_xlsx,
        )

        fmt = self._ARTIFACT_CONVERT_ALIASES.get(fmt_raw, fmt_raw)
        if fmt not in self._ARTIFACT_CONVERT_FORMATS:
            supported = ", ".join(self._ARTIFACT_CONVERT_FORMATS)
            raise ValueError(
                f"unsupported format {fmt_raw!r} — supported: {supported} "
                "(aliases: md, txt). Nothing was sent.")
        filename = ""
        for key in ("filename", "name", "title"):
            value = (art.metadata or {}).get(key)
            if isinstance(value, str) and value.strip():
                filename = value.strip()
                break
        try:
            doc = parse_bytes(data, filename=filename, mime=art.mime)
        except DocumentError as exc:
            raise ValueError(
                f"couldn't convert artifact {art.id}: its body isn't a "
                f"readable document ({exc}) — nothing was sent.") from exc
        renderers = {
            "markdown": lambda: to_markdown(doc).encode("utf-8"),
            "text": lambda: to_text(doc).encode("utf-8"),
            "html": lambda: to_html(doc).encode("utf-8"),
            "pdf": lambda: to_pdf(doc),
            "json": lambda: to_json(doc).encode("utf-8"),
            "csv": lambda: to_csv(doc).encode("utf-8"),
            "docx": lambda: to_docx(doc),
            "epub": lambda: to_epub(doc),
            "xlsx": lambda: to_xlsx(doc),
            "pptx": lambda: to_pptx(doc),
        }
        try:
            converted = renderers[fmt]()
        except DocumentError as exc:
            raise ValueError(
                f"couldn't convert artifact {art.id} to {fmt}: {exc} "
                "— nothing was sent.") from exc
        ext = self._ARTIFACT_CONVERT_FORMATS[fmt][0]
        return converted, fmt, ext

    def _control_artifact(self, tail: str, chat_key: str = "") -> str:
        """Saved artifacts: list, inspect, search, send, or export.

        /artifact list                 — most recent artifacts + aliases
        /artifact info <ref>           — metadata card for one artifact
        /artifact search <words>       — full-text search over bodies
        /artifact send <ref>           — send its file to the current chat
        /artifact send <ref> as <fmt>  — send converted via the documents
                                         engine (original unchanged)
        /artifact export <ref>         — send a bundle of one artifact
        /artifact export type:<t> | creator:<c> | mission:<id> | task:<id>
                                       — send a bundle of a filtered set

        <ref> is an artifact id, an artifact:// (or artm://) URI, or an
        alias. Owner-only (the handle_control grant: /artifact is not a
        public command). Failures are honest: an unknown ref lists what
        exists, an unreadable blob reports the error — nothing is ever
        reported sent that was not.
        """
        import time

        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        ref = parts[1].strip() if len(parts) > 1 else ""
        store = self._artifact_store()
        if store is None:
            return ("artifacts unavailable: no database is attached to "
                    "this chat context — artifacts live in the database.")
        if verb in ("list", "ls"):
            arts = store.search(limit=20)
            if not arts:
                return "no artifacts saved yet."
            lines = [f"artifacts ({len(arts)} most recent):"]
            for art in arts:
                title = str((art.metadata or {}).get("title")
                            or (art.metadata or {}).get("name") or "")
                label = f" — {title}" if title else (
                    f" — by {art.creator}" if art.creator else "")
                when = (time.strftime("%Y-%m-%d %H:%M",
                                      time.localtime(art.created_at))
                        if art.created_at else "")
                lines.append(f"  {art.id} · {art.type} · {art.size} bytes"
                             f"{label}" + (f" · {when}" if when else ""))
            aliases = store.aliases()
            if aliases:
                lines.append("aliases:")
                for name, target in sorted(aliases.items()):
                    lines.append(f"  {name} → {target}")
            return "\n".join(lines)
        if verb in ("info", "open"):
            if not ref:
                return "usage: /artifact info|open <id|alias|artifact://uri>"
            art = self._resolve_artifact(store, ref)
            if art is None:
                return self._artifact_unknown(store, ref)
            return store.format_card(art)
        if verb in ("search", "find"):
            if not ref:
                return "usage: /artifact search <words>"
            hits = store.search_content(ref, limit=10)
            stats = store.content_index_stats()
            if not stats.get("available"):
                census = ("content index unavailable on this database — "
                          "body search is off, nothing was hidden.")
            else:
                kinds = ", ".join(
                    f"{kind} ×{n}" for kind, n in
                    sorted((stats.get("skipped_kinds") or {}).items()))
                census = (f"content index: {stats['indexed']} indexed · "
                          f"{stats['skipped']} skipped"
                          + (f" ({kinds})" if kinds else "")
                          + f" · {stats['superseded']} superseded")
            if not hits:
                return f"no artifact bodies match {ref!r}.\n{census}"
            lines = [f"artifact bodies matching {ref!r}:"]
            for hit in hits:
                snippet = " ".join((hit.snippet or "").split())
                lines.append(f"  {hit.artifact.id} · {hit.artifact.type}"
                             f" · {snippet}")
            lines.append(census)
            return "\n".join(lines)
        if verb == "export":
            if not ref:
                return ("usage: /artifact export <id|alias|uri> | "
                        "export type:<type> | creator:<who> | "
                        "mission:<id> | task:<id>")
            facet_key, _, facet_value = ref.partition(":")
            facet_fields = {"type": "type", "creator": "creator",
                            "mission": "mission_id", "task": "task_id"}
            if facet_key.lower() in facet_fields and facet_value.strip():
                facet_value = facet_value.strip()
                arts = store.search(
                    **{facet_fields[facet_key.lower()]: facet_value},
                    limit=500)
                if not arts:
                    return (f"no artifacts match "
                            f"{facet_key.lower()}:{facet_value} — "
                            "nothing to export.")
                ids = [a.id for a in arts]
                export_arts = arts
                label = f"{facet_key.lower()}:{facet_value}"
            else:
                art = self._resolve_artifact(store, ref)
                if art is None:
                    return self._artifact_unknown(store, ref)
                ids = [art.id]
                export_arts = [art]
                label = art.id
            import re
            from pathlib import Path

            db = getattr(self.context, "db", None)
            db_path = getattr(db, "path", None)
            base = Path(db_path).parent if db_path else Path("data")
            safe_label = re.sub(r"[^A-Za-z0-9._-]+", "_", label)
            dest = (base / "artifact_exports" /
                    f"bundle-{safe_label}-{int(time.time())}.tar.gz")
            try:
                bundle = store.export_bundle(ids, dest)
            except Exception as exc:  # noqa: BLE001 - honest failure
                return (f"artifact export failed for {label}: {exc} "
                        "— nothing was sent.")
            chat = self._ref_from_key(chat_key)
            transfers = [self._begin_artifact_transfer(
                a, kind="export", chat=chat) for a in export_arts]
            outcome = self.context.tools.call(
                "file_send", platform=chat.platform, chat_id=chat.chat_id,
                path=str(bundle),
                caption=(f"artifact bundle — {len(ids)} artifact(s) "
                         f"({label})"))
            if not outcome.ok:
                error = str(getattr(outcome.error, "message",
                                     outcome.error))
                for entry in transfers:
                    self._complete_artifact_transfer(
                        entry, ok=False, error=error)
                return (f"artifact export failed ({label}): "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            value = getattr(outcome, "value", None)
            send_ref = (str(value.get("message_id") or "")
                        if isinstance(value, dict) else "")
            for entry in transfers:
                self._complete_artifact_transfer(
                    entry, ok=True, send_ref=send_ref)
            # Unlike a plain send (whose file IS the whole answer),
            # an export CREATES a new bundle file — the reply names
            # what was made and how much it carries.
            return (f"artifact bundle exported: {len(ids)} artifact(s) "
                    f"({label}) — {bundle.name}")
        if verb == "send":
            tokens = ref.split()
            fmt_raw = ""
            if len(tokens) >= 3 and tokens[-2].lower() in ("as", "to"):
                fmt_raw = tokens[-1].lower().lstrip(".")
                ref = " ".join(tokens[:-2])
            if not ref:
                return ("usage: /artifact send <id|alias|artifact://uri> "
                        "[as <format>]")
            art = self._resolve_artifact(store, ref)
            if art is None:
                return self._artifact_unknown(store, ref)
            try:
                data = store.read(art.id)
            except Exception as exc:  # noqa: BLE001 - honest, never a fake send
                return (f"couldn't read artifact {art.id} "
                        f"({art.size} bytes): {exc} — nothing was sent.")
            path = self._artifact_export_path(store, art)
            caption = f"artifact {art.id} ({art.type})"
            converted_note = ""
            if fmt_raw:
                try:
                    data, fmt_name, ext = self._artifact_convert(
                        art, data, fmt_raw)
                except ValueError as exc:
                    return str(exc)
                path = path.with_suffix(ext)
                caption = (f"artifact {art.id} — converted to {fmt_name} "
                           "(stored original unchanged)")
                converted_note = (
                    f"sent artifact {art.id} converted to {fmt_name} — "
                    "the stored original is unchanged.")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            if not fmt_raw:
                # The export name carries its real format: an
                # artifact with no mime (or octet-stream) lands
                # extensionless above, and the bytes name it now —
                # sniff-only, never a guessed label. A converted
                # send already carries its format's extension.
                from pathlib import Path

                from ...media.platforms import ensure_media_extension

                fixed = ensure_media_extension(
                    str(path), allow_kind_fallback=False)
                if fixed != str(path):
                    path = Path(fixed)
            chat = self._ref_from_key(chat_key)
            transfer = self._begin_artifact_transfer(
                art, kind="send", chat=chat)
            outcome = self.context.tools.call(
                "file_send", platform=chat.platform, chat_id=chat.chat_id,
                path=str(path), caption=caption)
            if not outcome.ok:
                self._complete_artifact_transfer(
                    transfer, ok=False,
                    error=str(getattr(outcome.error, "message",
                                       outcome.error)))
                return (f"artifact send failed ({len(data)} bytes): "
                        f"{getattr(outcome.error, 'message', outcome.error)}")
            value = getattr(outcome, "value", None)
            send_ref = (str(value.get("message_id") or "")
                        if isinstance(value, dict) else "")
            self._complete_artifact_transfer(
                transfer, ok=True, send_ref=send_ref)
            # The file landed through the file_send tool, not
            # _send_long — mark the delivery so handle_control's
            # no-empty law (register #32) reads this "" as a
            # delivered answer, not silence. Without the mark the
            # 2026-11-05 surface-laws wave converts a successful
            # send into the fallback bug text: the no-meta-narration
            # sweep (7729382f) made success return "" while the law
            # only exempts recorded deliveries and MEDIA_DELIVERED
            # kinds — and a tool call records neither.
            self._note_control_delivery()
            # The artifact file IS the delivery — no "📎 sent …"
            # receipt beside it in the same chat (owner
            # no-meta-narration rule, 2026-11-01).  A converted send
            # is the one exception: the reply names the conversion,
            # because the bytes delivered are NOT the stored bytes.
            return converted_note
        return ("usage: /artifact list | info|open <id|alias|uri> | "
                "search <words> | send <id|alias|uri> [as <format>] | "
                "export <id|alias|uri> | export type:<t> | creator:<c> | "
                "mission:<id> | task:<id>")

    # ── goal classes: /goals ───────────────────────────────────────────────
    def _goal_tracker(self) -> Any:
        """GoalTracker over the context db, or None when no db is attached.

        The user-goal store (nomorals/goals) — NOT the finance
        savings GoalStore behind /goal and NOT the agent GoalSystem
        behind the brain's goal tool.  The owner's rows live under
        the ``owner`` user id (the nm idea CLI default).
        """
        from ...goals import GoalTracker

        db = getattr(self.context, "db", None)
        if db is None:
            return None
        return GoalTracker(db)

    def _control_goals(self, tail: str, chat_key: str = "") -> Any:
        """/goals — the goal-class board and the tracker's briefings.

        /goals                       — board: goals grouped by class
        /goals list [class]          — the board, or one class's section
        /goals briefing              — progress briefing (get_briefing)
        /goals review                — weekly review (weekly_review)
        /goals focus                 — today's focus ranking (today_focus)
        /goals progress <goal>       — one goal: class reading + pace
        /goals add <title> [in <class>] | add <class>: <title>
                                     — create, filed under a class
        /goals class <goal> <class>  — re-file a goal under another class
        /goals classes               — the class picker as text
        /goals classes add <id> <title>
                                     — define a custom class as data
        /goals classes remove <id>   — remove an unused custom class
        /goals checkin <goal> [progress] [note]
                                     — record a check-in on a goal
        /goals checkins              — classes whose check-in cadence
                                       has lapsed
        /goals milestones <goal>     — one goal's milestones
        /goals status|actions|search <words>|show <goal>|due|
               history <goal>|health|audit
                                     — wave-228 parity reads
        /goals complete|pause|resume|archive|abandon <goal>
        /goals delete <goal> confirm — remove for good

        <goal> is a goal id (or unique prefix), #n from the board,
        or a unique part of its title.  Owner-only (the handle_control
        grant: /goals is not a public command).  /goal stays the
        finance savings surface — this is the user-goal tracker.
        Progress always renders with its basis: measured (with the
        provider's source) or self-reported — never indistinguishable.
        The board also returns a class-picker keyboard (grid-packed);
        surfaces that cannot take buttons get the numbered fallback
        from _send_control_reply, and the text alone always works.
        Wave 228: every verb delegates to the one composed
        ``goals_query``; legacy text shapes are rebuilt here.
        """
        import re

        from ...goals.query import goals_query

        tracker = self._goal_tracker()
        if tracker is None:
            return ("goals unavailable: no database is attached to this "
                    "chat context — goals live in the database.")
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1].strip() if len(parts) > 1 else ""

        def run(qaction: str, **fields: Any) -> dict[str, Any]:
            return goals_query(qaction, tracker=tracker,
                               limit=1_000_000, **fields)

        def unknown(ref: str, out: dict[str, Any]) -> str:
            candidates = out.get("candidates") or []
            lines = [f"no single goal matches {ref!r}."]
            if candidates:
                lines.append("active goals:")
                for goal in candidates[:10]:
                    lines.append(
                        f"  • {goal.get('title')} "
                        f"({goal.get('goal_class')}) — "
                        f"{goal.get('goal_id')}")
            else:
                lines.append(
                    "no active goals yet — /goals add one first.")
            return "\n".join(lines)

        if verb in ("list", "board", ""):
            only = rest.split()[0] if rest else None
            out = run("board", goal_class=only)
            if not out.get("ok"):
                if only and "unknown goal class" in str(
                        out.get("error")):
                    known = str(out["error"]).split(
                        "known classes:", 1)[-1].strip()
                    return (f"unknown goal class {only.lower()!r} "
                            f"(known classes: {known})"
                            if known and "lists them" not in known
                            else str(out["error"]))
                return str(out.get("error") or "goals failed")
            text = out["text"]
            if only is not None:
                if out.get("goal_class") == "careers":
                    # The class board carries the measured reading;
                    # the pipeline board below it is the drill-down
                    # (the careers organ's own surface).
                    from ...careers.surface import render_pipeline_board
                    text += "\n\n" + render_pipeline_board(
                        self._careers_store())
                return text
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            buttons = [(c.title, f"/goals list {c.id}")
                       for c in tracker.list_all_classes()]
            buttons += [("Briefing", "/goals briefing"),
                        ("Review", "/goals review")]
            return actionable(text, grid_layout([buttons]))
        if verb in ("briefing", "review", "focus", "checkins"):
            out = run(verb)
            return out["text"] if out.get("ok") else str(
                out.get("error") or "goals failed")
        if verb in ("status", "actions", "help", "health",
                    "audit", "due"):
            out = run("actions" if verb == "help" else verb,
                      query=rest if verb in ("actions", "help")
                      else None)
            return out["reply"] if out.get("ok") else str(
                out.get("error") or "goals failed")
        if verb == "search":
            if not rest:
                return "usage: /goals search <words>"
            out = run("search", query=rest)
            return out["reply"] if out.get("ok") else str(
                out.get("error") or "goals failed")
        if verb in ("progress", "show", "history", "milestones"):
            if not rest:
                return (f"usage: /goals {verb} "
                        "<goal id|#n|title part>")
            out = run(verb, ref=rest)
            if not out.get("ok"):
                if out.get("candidates") is not None:
                    return unknown(rest, out)
                return str(out.get("error") or "goals failed")
            return out.get("text") or out["reply"]
        if verb == "classes":
            words = rest.split(None, 2)
            if words and words[0] == "add":
                if len(words) < 3:
                    return ("usage: /goals classes add <id> <title> "
                            "(id: lowercase slug, e.g. gardening)")
                out = run("define_class", class_id=words[1],
                          title=words[2].strip())
                if not out.get("ok"):
                    return str(out.get("error") or "goals failed")
                descriptor = out["class"]
                return (f"defined goal class **{descriptor['title']}** "
                        f"(`{descriptor['id']}`) — file a goal there with "
                        f"/goals add <title> in {descriptor['id']}")
            if words and words[0] == "remove":
                if len(words) < 2:
                    return "usage: /goals classes remove <id>"
                out = run("remove_class", class_id=words[1])
                if not out.get("ok"):
                    return str(out.get("error") or "goals failed")
                return f"removed goal class `{words[1]}`."
            out = run("classes")
            return out["text"] if out.get("ok") else str(
                out.get("error") or "goals failed")
        if verb == "checkin":
            if not rest:
                return ("usage: /goals checkin "
                        "<goal id|#n|title part> [progress] [note]")
            # <ref> [progress] [note]: the first token that parses as a
            # 0–100 number (optional trailing %) is the progress; tokens
            # before it are the goal ref, after it the note.  A number
            # above 100 (e.g. "save 1000") is part of the ref, never a
            # progress value.
            tokens = rest.split()
            ref, progress, note = rest, None, ""
            for i, token in enumerate(tokens):
                try:
                    value = float(token.rstrip("%"))
                except ValueError:
                    continue
                if 0.0 <= value <= 100.0 and i > 0:
                    ref = " ".join(tokens[:i])
                    progress = value
                    note = " ".join(tokens[i + 1:])
                    break
            if not ref:
                return ("usage: /goals checkin "
                        "<goal id|#n|title part> [progress] [note]")
            out = run("checkin", ref=ref, progress=progress,
                      note=note or None)
            if not out.get("ok"):
                if out.get("candidates") is not None:
                    return unknown(ref, out)
                return str(out.get("error") or "goals failed")
            return out["text"]
        if verb == "add":
            if not rest:
                return ("usage: /goals add <title> [in <class>] | "
                        "/goals add <class>: <title>")
            title, class_arg = rest, None
            m = re.match(r"^([A-Za-z][\w-]*)\s*:\s*(.+)$", rest)
            if m:
                class_arg, title = m.group(1), m.group(2).strip()
            else:
                m = re.search(r"\s+in\s+([A-Za-z][\w-]*)\s*$", rest)
                if m:
                    class_arg = m.group(1)
                    title = rest[:m.start()].strip()
            if not title:
                return "a goal needs a title — /goals add <title> [in <class>]"
            out = run("add", title=title, goal_class=class_arg)
            if not out.get("ok"):
                if "unknown goal class" in str(out.get("error")):
                    known = str(out["error"]).split(
                        "known classes:", 1)[-1].strip()
                    return (f"unknown goal class "
                            f"{(class_arg or '').lower()!r} "
                            f"(known classes: {known})"
                            if known and "lists them" not in known
                            else str(out["error"]))
                return (f"couldn't create that goal: "
                        f"{out.get('error')}")
            goal = out["goal"]
            note = (f" — filed under {out['class_title']} from the title; "
                    f"/goals class {goal['goal_id']} <class> moves it"
                    if out["suggested"] else "")
            if out["goal_class"] == "interests" \
                    and out["interest_note"]:
                note += f"\n  {out['interest_note']}"
            return (f"filed **{goal['title']}** under "
                    f"{out['class_title']} "
                    f"(`{out['goal_class']}`){note}\n"
                    f"  goal id: {goal['goal_id']}")
        if verb == "class":
            words = rest.rsplit(None, 1)
            if len(words) != 2:
                return "usage: /goals class <goal id|#n|title part> <class>"
            ref, class_arg = words
            out = run("class", ref=ref, goal_class=class_arg)
            if not out.get("ok"):
                if out.get("candidates") is not None:
                    return unknown(ref, out)
                if "unknown goal class" in str(out.get("error")):
                    known = str(out["error"]).split(
                        "known classes:", 1)[-1].strip()
                    return (f"unknown goal class "
                            f"{class_arg.lower()!r} "
                            f"(known classes: {known})"
                            if known and "lists them" not in known
                            else str(out["error"]))
                return str(out.get("error") or "goals failed")
            return out["text"]
        if verb in ("complete", "done", "pause", "resume",
                    "archive", "unarchive", "abandon", "delete"):
            if not rest:
                return (f"usage: /goals {verb} "
                        "<goal id|#n|title part>"
                        + (" confirm" if verb == "delete" else ""))
            if verb in ("complete", "done"):
                out = run("complete", ref=rest)
            elif verb == "delete":
                ref, _, tail_word = rest.rpartition(" ")
                confirm = tail_word.strip().lower() == "confirm" \
                    and bool(ref.strip())
                out = run("delete",
                          ref=ref.strip() if confirm else rest,
                          confirm=confirm)
            else:
                out = run("set_status", ref=rest, status={
                    "pause": "paused", "resume": "active",
                    "archive": "archived",
                    "unarchive": "active",
                    "abandon": "abandoned"}[verb])
            if not out.get("ok"):
                if out.get("candidates") is not None:
                    return unknown(rest, out)
                return str(out.get("error") or "goals failed")
            return out["reply"]
        return ("usage: /goals [list [class]] | briefing | review | focus | "
                "progress <goal> | add <title> [in <class>] | "
                "class <goal> <class> | classes [add <id> <title> | "
                "remove <id>] | checkin <goal> [progress] [note] | "
                "checkins | milestones <goal> | status | search <words> | "
                "show <goal> | complete <goal>")


    # ── careers: /careers ─────────────────────────────────────────────
    def _careers_store(self) -> Any:
        """The career pipeline store (nomorals/careers), resolved via
        the process settings — the same resolution the careers goal
        provider uses, so surface and measurement read one file."""
        from ...careers.store import CareerStore, careers_path
        from ...core.config import get_settings

        return CareerStore(careers_path(get_settings()))

    def _control_careers(self, tail: str, chat_key: str = "") -> Any:
        """/careers — the career pipeline board and its verbs.

        /careers                          — pipeline board (attention
                                            call-outs, then by stage)
        /careers add <company> | <role> [| <source or link>]
                                          — file an application (saved)
        /careers move <app> <stage> [note]
                                          — move it, history appended
        /careers next <app> | <action> [by YYYY-MM-DD | in Nd]
                                          — set the next action + due
        /careers note <app> | <text>      — append a note
        /careers attach <app> <artifact>  — record the CV artifact sent
        /careers remove <app>             — delete the application
        /careers stages                   — the stage vocabulary

        <app> is an application id (or unique prefix), #n from the
        board, or a unique part of "company role".  Owner-only.
        Careers-class goals measure from this pipeline (the
        application_pipeline provider) — see /goals list careers.
        """
        import re
        from datetime import UTC, datetime

        from ...careers import surface as careers_surface
        from ...careers.store import STAGES, CareerError

        store = self._careers_store()
        from ...careers.query import careers_query as _cq
        _path = str(store.path)
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1].strip() if len(parts) > 1 else ""

        def _resolve(ref: str) -> Any:
            app, candidates = careers_surface.resolve_application(
                store, ref)
            if app is None:
                return None, careers_surface.unknown_application_text(
                    ref, candidates)
            return app, None

        if verb in ("list", "board", ""):
            _out = _cq("board", path=_path)
            if not _out.get("ok"):
                return str(_out.get("error") or "careers failed")
            text = str(_out.get("board") or "")
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            buttons: list[tuple[str, str]] = [
                ("📋 Stages", "careers stages")]
            _apps = _cq("list", path=_path, limit=15).get("applications") or []
            for i, app in enumerate(_apps, 1):
                buttons.append(
                    (f"🚀 #{i} {str(app.get('company') or '')[:18]}",
                     f"careers move {app.get('id')}"))
            return actionable(text, grid_layout([buttons]))
        if verb == "stages":
            _out = _cq("stages", path=_path)
            return str(_out.get("text") or _out.get("error") or "careers failed")
        if verb == "add":
            fields = [f.strip() for f in rest.split("|")]
            if len(fields) < 2 or not fields[0] or not fields[1]:
                return ("usage: /careers add <company> | <role> "
                        "[| <source or link>]")
            source, link = "", ""
            for extra in fields[2:]:
                if extra.startswith(("http://", "https://")):
                    link = extra
                elif extra:
                    source = extra
            _out = _cq("add", path=_path, company=fields[0], role=fields[1], source=source, link=link)
            if not _out.get("ok"):
                return str(_out.get("error") or "careers failed")
            app = _out["application"]
            return (f"filed **{app['company']} — {app['role']}** at saved "
                    f"· `{app['id']}`\n  move it: /careers move "
                    f"{app['id']} applied")
        if verb == "move":
            tokens = rest.split()
            stage_at = next(
                (i for i in range(1, len(tokens))
                 if tokens[i].lower() in STAGES), None)
            if stage_at is None:
                # A bare ref with no stage opens the app's action
                # card: one button per stage (each the typed move
                # for that stage) plus Remove — the board's Move
                # buttons land here, and typed `/careers move <app>`
                # gets the same card instead of a usage line.
                app, _error = _resolve(rest) if rest else (None, None)
                if app is not None:
                    from ...social.chat.tgbot_buttons import actionable, grid_layout
                    buttons = [
                        (stage, f"careers move {app.id} {stage}")
                        for stage in STAGES if stage != app.stage]
                    buttons.append(
                        ("🗑 Remove", f"careers remove {app.id}"))
                    text = (f"**{app.company} — {app.role}** is at "
                            f"**{app.stage}** — move it, or remove "
                            "it:")
                    return actionable(text, grid_layout([buttons]))
                return ("usage: /careers move <app> <stage> [note] — "
                        f"stages: {', '.join(STAGES)}")
            ref = " ".join(tokens[:stage_at])
            stage = tokens[stage_at].lower()
            note = " ".join(tokens[stage_at + 1:]).lstrip("—- ").strip()
            app, error = _resolve(ref)
            if app is None:
                return error
            _out = _cq("move", path=_path, ref=app.id, stage=stage, note=note)
            if not _out.get("ok"):
                return str(_out.get("error") or "careers failed")
            moved = _out["application"]
            return (f"moved **{moved['company']} — {moved['role']}** to "
                    f"{moved['stage']}")
        if verb in ("next", "note"):
            if "|" in rest:
                ref, payload = (p.strip() for p in rest.split("|", 1))
            else:
                head = rest.split(None, 1)
                ref = head[0] if head else ""
                payload = head[1].strip() if len(head) > 1 else ""
            app, error = _resolve(ref)
            if app is None:
                return error
            if verb == "note":
                _out = _cq("note", path=_path, ref=app.id, text=payload)
                if not _out.get("ok"):
                    return str(_out.get("error") or "careers failed")
                return f"noted on **{app.company} — {app.role}**."
            due = None
            m = re.search(r"\s+by\s+(\d{4})-(\d{2})-(\d{2})\s*$", payload)
            if m:
                try:
                    due = datetime(int(m.group(1)), int(m.group(2)),
                                   int(m.group(3)), 12, 0,
                                   tzinfo=UTC).timestamp()
                except ValueError:
                    return (f"that date doesn't exist: "
                            f"{m.group(1)}-{m.group(2)}-{m.group(3)}")
                payload = payload[:m.start()].strip()
            else:
                m = re.search(r"\s+in\s+(\d+)\s*d\s*$", payload)
                if m:
                    import time as _time
                    due = _time.time() + int(m.group(1)) * 86400
                    payload = payload[:m.start()].strip()
            _out = _cq("next_action", path=_path, ref=app.id, text=payload, due=due)
            if not _out.get("ok"):
                return str(_out.get("error") or "careers failed")
            updated_d = _out["application"]
            class _U: pass
            updated = _U(); updated.next_action = updated_d.get("next_action") or ""; updated.next_action_due = updated_d.get("next_action_due")
            if not updated.next_action:
                return (f"next action cleared for "
                        f"**{app.company} — {app.role}**.")
            due_note = ""
            if updated.next_action_due is not None:
                due_note = (" · due " + datetime.fromtimestamp(
                    updated.next_action_due, tz=UTC
                ).strftime("%Y-%m-%d"))
            return (f"next for **{app.company} — {app.role}**: "
                    f"{updated.next_action}{due_note}")
        if verb == "attach":
            head = rest.split(None, 1)
            if len(head) < 2:
                return ("usage: /careers attach <app> "
                        "<artifact id|uri|alias>")
            app, error = _resolve(head[0])
            if app is None:
                return error
            artifacts = self._artifact_store()
            if artifacts is None:
                return ("careers attach unavailable: no database is "
                        "attached to this chat context — artifacts "
                        "live in the database.")
            art = self._resolve_artifact(artifacts, head[1].strip())
            if art is None:
                return self._artifact_unknown(artifacts, head[1].strip())
            _out = _cq("attach_cv", path=_path, ref=app.id, artifact_id=art.id)
            if not _out.get("ok"):
                return str(_out.get("error") or "careers failed")
            return (f"attached 📎 {art.id} ({art.type}) to "
                    f"**{app.company} — {app.role}** — the CV of "
                    "record for this application.")
        if verb == "remove":
            app, error = _resolve(rest)
            if app is None:
                return error
            _out = _cq("remove", path=_path, ref=app.id, confirm=True)
            if not _out.get("ok"):
                return str(_out.get("error") or "careers failed")
            return f"removed **{app.company} — {app.role}** ({app.id})."
        return ("usage: /careers [list] | add <company> | <role> | "
                "move <app> <stage> | next <app> | <action> [by <date>] | "
                "note <app> | <text> | attach <app> <artifact> | "
                "remove <app> | stages")

    # ── recruit: /recruit (B42) ───────────────────────────────────────
    def _recruitment_store(self) -> Any:
        """The recruitment store (nomorals/recruitment), resolved via
        the process settings — the same resolution the recruit brain
        tool uses, so surface and tool read one file."""
        from ...core.config import get_settings
        from ...recruitment.store import RecruitmentStore, recruitment_path

        return RecruitmentStore(recruitment_path(get_settings()))

    def _control_recruit(self, tail: str, chat_key: str = "") -> Any:
        """ /recruit — the recruitment module board and its verbs.

        /recruit                          — the /status board: every
                                            vacancy with queue depth,
                                            tier counts, scrape state
        /recruit status [<vac>]           — the board, or one vacancy
                                            whole (requirements, stats,
                                            candidates by tier)
        /recruit add <title> | <employer> [| <source_url>]
               [| skills: a, b] [| min: N]
               [| deadline: YYYY-MM-DD] [| location: X]
                                          — open a vacancy (its own job)
        /recruit list                     — vacancies, one line each
        /recruit scrape <vac>             — run the vacancy's scrape now
        /recruit source <vac> | <url> [| json|html|auto]
                                          — point it at its applicants
        /recruit candidate <vac> | <name> | <email> [| <phone>]
               [| years: N] [| skills: a, b] [| location: X]
               [| cv: <text>]             — intake one candidate
        /recruit tier <cand>              — one candidate's tier, score,
                                            reasons
        /recruit close|open <vac>         — stop / resume intakes
        /recruit remove <vac>             — delete the vacancy + queue

        <vac> is a vacancy id (or unique prefix), #n from the board,
        or a unique part of "title employer"; <cand> is a candidate
        id (or unique prefix) or a unique part of "name email".
        Owner-only.  /status itself stays her live-state command —
        this board is /recruit status, not a hijack of it.
        """
        from datetime import UTC, datetime

        from ...recruitment import surface as recruit_surface
        from ...recruitment.scraper import scrape_vacancy
        from ...recruitment.store import RecruitmentError

        store = self._recruitment_store()
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "status"
        rest = parts[1].strip() if len(parts) > 1 else ""

        def _resolve_vac(ref: str) -> Any:
            vac, cands = recruit_surface.resolve_vacancy(store, ref)
            if vac is None:
                return None, recruit_surface.unknown_vacancy_text(
                    ref, cands)
            return vac, None

        def _deadline(text: str) -> float | None:
            try:
                return datetime.strptime(text.strip(), "%Y-%m-%d").replace(
                    hour=12, tzinfo=UTC).timestamp()
            except ValueError:
                return None

        if verb in ("status", "board", "list", ""):
            if verb == "status" and rest:
                vac, error = _resolve_vac(rest)
                if vac is None:
                    return error
                return recruit_surface.render_vacancy(store, vac)
            if verb == "list":
                vacs = store.list_vacancies()
                if not vacs:
                    return ("no vacancies yet — /recruit add "
                            "<title> | <employer> opens the first one.")
                return "\n".join(
                    f"#{i} {v.employer} — {v.title} ({v.status}) · "
                    f"queue {store.stats(v.id)['queue_depth']} "
                    f"· `{v.id}`"
                    for i, v in enumerate(vacs, 1))
            text = recruit_surface.render_status_board(store)
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            buttons: list[tuple[str, str]] = []
            for i, vac in enumerate(store.list_vacancies()[:15], 1):
                buttons.append(
                    (f"🔍 #{i} scrape", f"recruit scrape {vac.id}"))
                buttons.append(
                    (f"📋 #{i} view", f"recruit status {vac.id}"))
            if buttons:
                return actionable(text, grid_layout([buttons]))
            return text
        if verb == "add":
            fields = [f.strip() for f in rest.split("|")]
            if len(fields) < 2 or not fields[0] or not fields[1]:
                return ("usage: /recruit add <title> | <employer> "
                        "[| <source_url>] [| skills: a, b] [| min: N] "
                        "[| deadline: YYYY-MM-DD] [| location: X]")
            source_url, skills, location = "", "", ""
            min_years, deadline = 0.0, None
            for extra in fields[2:]:
                if extra.startswith(("http://", "https://")):
                    source_url = extra
                elif extra.lower().startswith("skills:"):
                    skills = extra.split(":", 1)[1].strip()
                elif extra.lower().startswith("min:"):
                    try:
                        min_years = float(
                            extra.split(":", 1)[1].strip())
                    except (TypeError, ValueError):
                        return f"min: needs a number, got {extra!r}"
                elif extra.lower().startswith("deadline:"):
                    deadline = _deadline(extra.split(":", 1)[1])
                    if deadline is None:
                        return (f"deadline: needs YYYY-MM-DD, "
                                f"got {extra!r}")
                elif extra.lower().startswith("location:"):
                    location = extra.split(":", 1)[1].strip()
                elif extra:
                    return (f"don't know what {extra!r} is — "
                            "add takes a source URL, skills:, min:, "
                            "deadline: or location:")
            try:
                vac = store.add_vacancy(
                    fields[0], fields[1], source_url=source_url,
                    required_skills=skills, min_years=min_years,
                    deadline=deadline, location=location)
            except RecruitmentError as exc:
                return str(exc)
            return (f"opened **{vac.employer} — {vac.title}** "
                    f"· `{vac.id}`\n  board: /recruit status")
        if verb == "scrape":
            vac, error = _resolve_vac(rest)
            if vac is None:
                return error
            client = getattr(self, "_recruitment_http_client", None)
            out = scrape_vacancy(store, vac, client=client)
            if out["ok"]:
                return (f"scraped **{vac.employer} — {vac.title}**: "
                        f"{out['new']} new, {out['seen']} seen")
            return (f"scrape failed for **{vac.employer} — "
                    f"{vac.title}**: {out['error']}")
        if verb == "source":
            fields = [f.strip() for f in rest.split("|")]
            if len(fields) < 2 or not fields[0] or not fields[1]:
                return ("usage: /recruit source <vac> | <url> "
                        "[| json|html|auto]")
            vac, error = _resolve_vac(fields[0])
            if vac is None:
                return error
            kind = (fields[2].strip().lower()
                    if len(fields) > 2 else "auto")
            try:
                updated = store.set_source(vac.id, fields[1],
                                           source_kind=kind)
            except RecruitmentError as exc:
                return str(exc)
            return (f"**{updated.employer} — {updated.title}** now "
                    f"scrapes {updated.source_url} ({kind})")
        if verb == "candidate":
            fields = [f.strip() for f in rest.split("|")]
            if len(fields) < 3 or not fields[0] \
                    or not fields[1] or not fields[2]:
                return ("usage: /recruit candidate <vac> | <name> | "
                        "<email> [| <phone>] [| years: N] "
                        "[| skills: a, b] [| location: X] "
                        "[| cv: <text>]")
            vac, error = _resolve_vac(fields[0])
            if vac is None:
                return error
            phone, location, cv_text, skills = "", "", "", ""
            years = 0.0
            for extra in fields[3:]:
                if not extra:
                    continue
                low = extra.lower()
                if low.startswith("years:"):
                    try:
                        years = float(extra.split(":", 1)[1].strip())
                    except (TypeError, ValueError):
                        return f"years: needs a number, got {extra!r}"
                elif low.startswith("skills:"):
                    skills = extra.split(":", 1)[1].strip()
                elif low.startswith("location:"):
                    location = extra.split(":", 1)[1].strip()
                elif low.startswith("cv:"):
                    cv_text = extra.split(":", 1)[1].strip()
                elif ":" not in extra and not phone:
                    phone = extra
                else:
                    return (f"don't know what {extra!r} is — "
                            "candidate takes a phone, years:, skills:, "
                            "location: or cv:")
            try:
                cand, is_new = store.add_candidate(
                    vac.id, name=fields[1], email=fields[2],
                    phone=phone, location=location, years=years,
                    skills=skills, cv_text=cv_text)
            except RecruitmentError as exc:
                return str(exc)
            seen = "intook" if is_new else "already had"
            return (f"{seen} **{cand.name}** for "
                    f"**{vac.employer} — {vac.title}** — tier "
                    f"{cand.tier} (score {cand.score:g})\n  "
                    + "; ".join(cand.tier_reasons))
        if verb == "tier":
            cand, cands = recruit_surface.resolve_candidate(store, rest)
            if cand is None:
                return recruit_surface.unknown_candidate_text(
                    rest, cands)
            return (f"**{cand.name}** — tier {cand.tier} "
                    f"(score {cand.score:g})\n  "
                    + "; ".join(cand.tier_reasons))
        if verb in ("close", "open"):
            vac, error = _resolve_vac(rest)
            if vac is None:
                return error
            status = "closed" if verb == "close" else "open"
            try:
                updated = store.set_vacancy_status(vac.id, status)
            except RecruitmentError as exc:
                return str(exc)
            return (f"**{updated.employer} — {updated.title}** is "
                    f"now {status}.")
        if verb == "remove":
            vac, error = _resolve_vac(rest)
            if vac is None:
                return error
            store.remove_vacancy(vac.id)
            return (f"removed **{vac.employer} — {vac.title}** "
                    f"({vac.id}) and its queue.")
        return ("usage: /recruit [status [<vac>]] | add <title> | "
                "<employer> | list | scrape <vac> | source <vac> | "
                "<url> | candidate <vac> | <name> | <email> | "
                "tier <cand> | close|open <vac> | remove <vac>")

    # ── ticket relay: /ticket ──────────────────────────────────────────
    def _ticket_relay_store(self) -> Any:
        """The ticket relay store — the injected store wins (the test
        seam, same shape as the recruitment lane's injected client);
        otherwise the durable store under the process home, the same
        file the ticket_relay brain tool reads."""
        # Instance-dict only: getattr(self, ...) would return
        # this very method (the bound method is callable),
        # so an un-injected call recursed forever — bare
        # /ticket, /triage, /wiki and /datasci all died with
        # RecursionError and no reply (slice 16 probe).
        injected = self.__dict__.get("_ticket_relay_store")
        if injected is not None:
            return injected() if callable(injected) else injected
        from ...core.config import get_settings
        from ...relay.store import TicketRelayStore, ticket_relay_path

        return TicketRelayStore(ticket_relay_path(get_settings()))

    def _ticket_send_fn(self) -> Any:
        """A ``send(chat_key, text)`` callable over the live chat
        gateway, or None when there is no live gateway — the engine
        then queues sync events on the ticket as pending posts for
        the next sync that has one."""
        from ...agents.notifier import resolve_gateway

        gateway = resolve_gateway(self.context)
        if gateway is None:
            return None

        def _send(chat_key: str, text: str) -> Any:
            platform = str(chat_key or "").split(":", 1)[0] or "discord"
            return gateway.send(platform, chat_key, text)

        return _send

    def _control_ticket(self, tail: str, chat_key: str = "") -> Any:
        """ /ticket — Discord tickets filed as GitHub issues, both ways.

        /ticket                          — the board: every ticket,
                                           one line each
        /ticket list                     — the board
        /ticket open <owner/repo> | <title> [| <body>]
                       [| type: X] [| labels: a, b]
                                         — file this channel's ticket
                                           as an issue (one link per
                                           ticket, never two issues)
        /ticket status <ref>             — one ticket whole
        /ticket comment <ref> | <text>   — a reply here → an issue
                                           comment
        /ticket close <ref>              — close the issue, note it
                                           here
        /ticket sync [ref]               — pull issue comments and
                                           state changes back now
                                           (the hourly tick does it
                                           on its own)

        Owner-only. No repo is invented — open without one refuses
        honestly. Without a GitHub credential every mutating verb
        answers honestly as not connected, never a fabricated link.
        """
        from ...relay.surface import control_ticket
        # Honour injected seams (tests / alternative hosts).
        for _attr in ("_ticket_github_client", "_ticket_send"):
            if getattr(self, _attr, None) is not None:
                setattr(self.context, _attr, getattr(self, _attr))
        try:
            self.context._ticket_relay_store = self._ticket_relay_store
        except Exception:  # noqa: BLE001
            pass
        return control_ticket(
            tail, context=self.context, chat=chat_key,
            reporter=getattr(self, "_ticket_reporter", "") or "",
            reporter_id=getattr(self, "_ticket_reporter_id", "") or "")

    # ── issue triage: /triage ──────────────────────────────────────
    def _triage_store(self) -> Any:
        """The triage store — the injected store wins (the test seam,
        same shape as the ticket relay's); otherwise the durable store
        under the process home, the same file the triage brain tool
        reads."""
        # Instance-dict only: getattr(self, ...) would return
        # this very method (the bound method is callable),
        # so an un-injected call recursed forever — bare
        # /ticket, /triage, /wiki and /datasci all died with
        # RecursionError and no reply (slice 16 probe).
        injected = self.__dict__.get("_triage_store")
        if injected is not None:
            return injected() if callable(injected) else injected
        from ...core.config import get_settings
        from ...triage.store import TriageStore, triage_path

        return TriageStore(triage_path(get_settings()))

    def _triage_suggest(self) -> Any:
        """A ``(prompt) -> text`` model callable, or None.

        The injected suggest wins (the test seam); otherwise the
        brain, wrapped the way the ladder wraps it.
        """
        # Instance-dict only: getattr(self, ...) would return
        # this very method (the bound method is callable),
        # so an un-injected call recursed forever — bare
        # /ticket, /triage, /wiki and /datasci all died with
        # RecursionError and no reply (slice 16 probe).
        injected = self.__dict__.get("_triage_suggest")
        if injected is not None:
            return injected() if callable(injected) else injected
        try:
            from ...llm.base import Message
            from ...llm.brain import brain_for

            brain = brain_for(self.context)
        except Exception:  # noqa: BLE001 - no brain, no model rung
            return None

        def _call(prompt: str) -> str:
            try:
                resp = brain.chat(
                    [Message(role="user", content=prompt)],
                    task_kind="chat", timeout_s=30.0)
                return getattr(resp, "text", "") or ""
            except Exception:  # noqa: BLE001 - model must never kill a job
                return ""

        return _call

    def _control_triage(self, tail: str, chat_key: str = "") -> Any:
        """ /triage — issue triage over tracked GitHub repos
        (autocraft port): mirror, duplicates, classify, P0–P4,
        work rank, decisions.

        /triage                          — the board: every tracked
                                           repo, open counts, top items
        /triage track <owner/repo>      — track a repo's backlog
        /triage untrack <owner/repo>    — stop tracking it
        /triage sync <owner/repo>       — mirror its issues now
        /triage triage <owner/repo>     — one full pass: sync +
                                           duplicates + classify +
                                           prioritize
        /triage queue [owner/repo]      — open items, highest rank
                                           first
        /triage item <owner/repo>#<n>   — one item whole
        /triage duplicates <owner/repo> — find duplicate groups
        /triage decisions [owner/repo]  — open decisions
        /triage answer <id> <option>    — answer a decision
        /triage apply <id>              — apply an answered decision
        /triage urgent [owner/repo]     — open issues by the urgency
                                           points table (repo attention)

        Owner-only. Without a GitHub credential every verb that needs
        GitHub answers honestly as not connected, never a fabricated
        link. With no model the code rung runs and model verdicts are
        recorded as unavailable, never invented.
        """
        from ...triage import github as triage_github
        from ...triage import surface as triage_surface
        from ...triage.engine import TriageEngine

        store = self._triage_store()
        tail = (tail or "").strip()
        verb, _, rest = tail.partition(" ")
        verb = verb.lower()
        rest = rest.strip()
        if not tail or verb in ("list", "board"):
            return triage_surface.render_board(store)
        if verb == "track":
            if not rest:
                return "usage: /triage track <owner/repo>"
            store.track(rest)
            return f"tracking {rest} — /triage sync {rest} mirrors it."
        if verb == "untrack":
            if not rest:
                return "usage: /triage untrack <owner/repo>"
            store.untrack(rest)
            return f"no longer tracking {rest}."
        if verb == "decisions":
            engine = TriageEngine(None, store,
                                  suggest=self._triage_suggest())
            return triage_surface.render_decisions(
                engine.decisions(rest or None))
        if verb == "urgent":
            repo = rest or (store.tracked()[0] if store.tracked()
                            else "")
            if not repo:
                return ("no repos tracked — /triage track <owner/repo> "
                        "to start.")
            engine = TriageEngine(None, store,
                                  suggest=self._triage_suggest())
            return triage_surface.render_urgent(engine.urgent(repo))
        client = getattr(self, "_triage_github_client", None)
        if client is None:
            client = triage_github.github_client(self.context)
        if client is None:
            return triage_github.github_not_connected_reason()
        engine = TriageEngine(client, store,
                              suggest=self._triage_suggest())
        if verb == "sync":
            if not rest:
                return "usage: /triage sync <owner/repo>"
            out = engine.sync(rest)
            if out.get("error"):
                return f"sync of {rest} failed: {out['error']}"
            return (f"synced {rest}: {out['new']} new, "
                    f"{out['updated']} updated, "
                    f"{out['unchanged']} unchanged.")
        if verb == "triage":
            if not rest:
                return "usage: /triage triage <owner/repo>"
            out = engine.triage(rest)
            synced = out.get("synced", {})
            return (f"triaged {rest}: {synced.get('new', 0)} new, "
                    f"{out.get('groups', 0)} duplicate group(s), "
                    f"{out.get('classified', 0)} classified, "
                    f"{out.get('model_calls', 0)} model call(s).")
        if verb == "queue":
            repo = rest or (store.tracked()[0] if store.tracked()
                            else "")
            if not repo:
                return ("no repos tracked — /triage track <owner/repo> "
                        "to start.")
            items = engine.queue(repo)
            return triage_surface.render_queue(items, repo)
        if verb == "item":
            key = rest
            item = store.get_item(key)
            if item is None:
                return (f"no item {key} mirrored — /triage sync the "
                        "repo first.")
            decisions = [d for d in engine.decisions()
                         if d.get("item") == key]
            return triage_surface.render_item(item, decisions)
        if verb == "duplicates":
            if not rest:
                return "usage: /triage duplicates <owner/repo>"
            groups = engine.find_duplicates(rest)
            if not groups:
                return f"no duplicate groups in {rest}."
            lines = [f"duplicate groups in {rest}:"]
            for group in groups:
                members = ", ".join(
                    f"#{m.rsplit('#', 1)[1]}"
                    for m in group.get("members", []))
                lines.append(
                    f"• keep #{group.get('keep', '').rsplit('#', 1)[1]} "
                    f"— {members} (decision "
                    f"{group.get('decision_id')})")
            return "\n".join(lines)
        if verb == "answer":
            dec_id, _, option = rest.partition(" ")
            try:
                decision = engine.answer_decision(
                    dec_id.strip(), option.strip())
            except ValueError as exc:
                return str(exc)
            return (f"decision {decision.get('id')} answered: "
                    f"{decision.get('answer')} — /triage apply "
                    f"{decision.get('id')} to act on it.")
        if verb == "apply":
            try:
                out = engine.apply_decision(rest)
            except ValueError as exc:
                return str(exc)
            if out.get("status") == "already-applied":
                return f"decision {rest} is already applied."
            if out.get("status") == "not-answered":
                return str(out.get("reason", "answer it first."))
            if out.get("status") == "failed":
                return (f"couldn't apply {rest}: "
                        f"{out.get('reason', '')}")
            return (f"decision {rest} applied"
                    + (f" — closed {out.get('closed', 0)} duplicate(s)"
                       if out.get("closed") is not None else "")
                    + (f" — wrote {out.get('wrote', '')}"
                       if out.get("wrote") else "")
                    + ".")
        return ("usage: /triage [board] | track <owner/repo> | untrack "
                "<owner/repo> | sync <owner/repo> | triage <owner/repo> "
                "| queue [owner/repo] | item <owner/repo>#<n> | "
                "duplicates <owner/repo> | decisions [owner/repo] | "
                "answer <id> <option> | apply <id>")

    # ── wiki: /wiki (craft-wiki port) ──────────────────────────────
    def _wiki_store(self) -> Any:
        """The wiki store — the injected store wins (the test seam,
        same shape as the triage relay's); otherwise the durable
        store under the process home, the same file the wiki brain
        tool reads."""
        # Instance-dict only: getattr(self, ...) would return
        # this very method (the bound method is callable),
        # so an un-injected call recursed forever — bare
        # /ticket, /triage, /wiki and /datasci all died with
        # RecursionError and no reply (slice 16 probe).
        injected = self.__dict__.get("_wiki_store")
        if injected is not None:
            return injected() if callable(injected) else injected
        from ...core.config import get_settings
        from ...wiki.store import WikiStore, wiki_path

        return WikiStore(wiki_path(get_settings()))

    def _control_wiki(self, tail: str, chat_key: str = "") -> Any:
        """ /wiki — Devon's wiki: durable knowledge pages (craft-wiki
        patterns, original Devon code).

        /wiki                          — the board: pages by category
        /wiki list [category]          — pages, optionally in one category
        /wiki read <slug>              — one page whole
        /wiki search <query>           — ranked matches
        /wiki new <type> <title>       — a page from a type skeleton
        /wiki template <type> <title>  — same as new
        /wiki edit <slug> | <body>     — replace a page's body
        /wiki retitle <slug> <title>   — rename (the slug never moves)
        /wiki links <slug>             — outgoing links, broken named
        /wiki backlinks <slug>         — pages linking here
        /wiki orphans                  — pages nothing links to
        /wiki broken                   — every broken link, named
        /wiki history <slug>           — revision history
        /wiki revert <slug> <rev>      — restore a revision
        /wiki import <path>            — markdown file with frontmatter
        /wiki from-memory <query> [| <title>] — page from memory recall
        /wiki board <slug>             — page on the board as nodes
        /wiki remove <slug>            — delete a page
        /wiki nav <slug>               — previous/next neighbours
        /wiki sitemap                 — every page as /wiki/<slug>
        /wiki canonical [category]    — canonical five still missing
        /wiki canonical-new <slug> [category] — scaffold one of the five
        /wiki reparent <slug> <parent> — move a page under a parent
        """
        from ...wiki import links as wiki_links
        from ...wiki import render as wiki_render
        from ...wiki import surface as wiki_surface
        from ...wiki.pages import PAGE_TYPES
        from ...wiki.search import search_pages
        from ...wiki.templates import template_body

        store = self._wiki_store()
        tail = (tail or "").strip()
        if not tail:
            return wiki_surface.render_board(store)
        verb, _, rest = tail.partition(" ")
        verb = verb.strip().lower()
        rest = rest.strip()

        if verb == "list":
            return wiki_surface.render_page_list(store, rest)
        if verb == "read":
            if not rest:
                return "usage: /wiki read <slug>"
            page = store.get(rest)
            if page is None:
                return (f"no page {rest!r} — /wiki list shows what "
                        "exists.")
            return wiki_render.render_chat(store, page)
        if verb == "search":
            if not rest:
                return "usage: /wiki search <query>"
            results = search_pages(store, rest)
            return wiki_surface.render_search_results(results, rest)
        if verb in ("new", "template"):
            type_, _, title = rest.partition(" ")
            type_ = type_.strip().lower()
            title = title.strip()
            if type_ not in PAGE_TYPES:
                return ("usage: /wiki new <type> <title> — type is one "
                        "of " + ", ".join(sorted(PAGE_TYPES)))
            if not title:
                return "usage: /wiki new <type> <title>"
            try:
                page = store.create(title, template_body(type_, title),
                                    type=type_)
            except ValueError as exc:
                return str(exc)
            return (f"page {page.slug!r} started from the {type_} "
                    f"skeleton — /wiki edit {page.slug} | <body> to "
                    "write it.")
        if verb == "edit":
            slug, _, body = rest.partition("|")
            slug = slug.strip().lower()
            body = body.strip()
            if not slug or not body:
                return "usage: /wiki edit <slug> | <body>"
            if not store.update(slug, body):
                return (f"no page {slug!r}, or the body was empty — "
                        "/wiki list shows what exists.")
            return f"page {slug!r} updated — /wiki read {slug} to see it."
        if verb == "retitle":
            slug, _, title = rest.partition(" ")
            slug = slug.strip().lower()
            title = title.strip()
            if not slug or not title:
                return "usage: /wiki retitle <slug> <title>"
            if not store.retitle(slug, title):
                return f"no page {slug!r}, or the title was empty."
            return (f"page {slug!r} is now {title!r} — the slug never "
                    "moves, so links still work.")
        if verb == "links":
            if not rest:
                return "usage: /wiki links <slug>"
            page = store.get(rest)
            if page is None:
                return f"no page {rest!r}."
            out = []
            for target in wiki_links.extract_links(page.body):
                slug = wiki_links.resolve_link(store, target)
                out.append(f"• {target}"
                           + (" (broken — no such page)" if slug is None
                              else f" → {slug}"))
            if not out:
                return f"{page.title} links nowhere."
            return f"Links from {page.title}:\n" + "\n".join(out)
        if verb == "backlinks":
            if not rest:
                return "usage: /wiki backlinks <slug>"
            page = store.get(rest)
            if page is None:
                return f"no page {rest!r}."
            backs = wiki_links.backlinks_for(store, page.slug)
            if not backs:
                return f"nothing links to {page.title}."
            return (f"Pages linking to {page.title}:\n" + "\n".join(
                f"• {(store.get(s) or page).title} — /wiki read {s}"
                for s in backs))
        if verb == "orphans":
            return wiki_surface.render_orphans(store)
        if verb == "broken":
            return wiki_surface.render_broken(store)
        if verb == "history":
            if not rest:
                return "usage: /wiki history <slug>"
            page = store.get(rest)
            if page is None:
                return f"no page {rest!r}."
            return wiki_surface.render_history(page)
        if verb == "revert":
            slug, _, rev = rest.partition(" ")
            slug = slug.strip().lower()
            try:
                rev_n = int(rev.strip())
            except ValueError:
                return "usage: /wiki revert <slug> <rev>"
            if not store.revert(slug, rev_n):
                return (f"no page {slug!r}, or no revision {rev_n} — "
                        f"/wiki history {slug} lists them.")
            return f"page {slug!r} reverted to revision {rev_n}."
        if verb == "import":
            if not rest:
                return "usage: /wiki import <path>"
            from pathlib import Path

            try:
                text = Path(rest).expanduser().read_text(encoding="utf-8")
            except OSError as exc:
                return f"couldn't read {rest!r}: {exc}"
            try:
                page = store.import_markdown(text)
            except ValueError as exc:
                return str(exc)
            return (f"imported {page.slug!r} ({page.title}) — "
                    f"/wiki read {page.slug}.")
        if verb == "from-memory":
            query, _, title = rest.partition("|")
            query = query.strip()
            if not query:
                return "usage: /wiki from-memory <query> [| <title>]"
            memory = getattr(self.context, "memory", None)
            if memory is None:
                return "memory is off in this session."
            try:
                page, sources = wiki_surface.build_from_memory(
                    store, memory, query, title.strip())
            except ValueError as exc:
                return str(exc)
            except Exception as exc:  # noqa: BLE001 — recall never kills chat
                return f"memory recall failed: {exc}"
            return (f"page {page.slug!r} built from {sources} memory "
                    f"record(s) — /wiki read {page.slug}.")
        if verb == "board":
            if not rest:
                return "usage: /wiki board <slug>"
            page = store.get(rest)
            if page is None:
                return f"no page {rest!r}."
            from ...media.edit_engine.board import BoardStore
            from ...wiki.board import export_to_board

            doc = export_to_board(store, page.slug)
            home = getattr(
                getattr(self.context, "settings", None), "home_path", None)
            boards = BoardStore(home=home) if home else BoardStore()
            path = boards.save(doc)
            return (f"page {page.slug!r} is on the board {doc.id!r} "
                    f"({path}) — /board show {doc.id} to open it.")
        if verb == "remove":
            if not rest:
                return "usage: /wiki remove <slug>"
            if not store.delete(rest):
                return f"no page {rest!r}."
            return f"page {rest!r} removed."
        if verb == "nav":
            if not rest:
                return "usage: /wiki nav <slug>"
            page = store.get(rest)
            if page is None:
                return f"no page {rest!r}."
            from ...wiki.nav import neighbors

            prev, nxt = neighbors(store, page.slug)
            lines = []
            if prev is not None:
                lines.append(f"Previous: {prev.title} — /wiki read {prev.slug}")
            if nxt is not None:
                lines.append(f"Next: {nxt.title} — /wiki read {nxt.slug}")
            if not lines:
                return f"{page.title} is alone in the wiki."
            return "\n".join(lines)
        if verb == "sitemap":
            return wiki_surface.render_sitemap(store)
        if verb == "canonical":
            return wiki_surface.render_canonical(store, rest)
        if verb == "canonical-new":
            from ...wiki.nav import CANONICAL_PAGES
            from ...wiki.templates import canonical_body

            slug, _, category = rest.partition(" ")
            slug = slug.strip().lower()
            category = category.strip()
            if slug not in CANONICAL_PAGES:
                return ("usage: /wiki canonical-new <slug> [category] — "
                        "slug is one of " + ", ".join(CANONICAL_PAGES))
            if store.get(slug) is not None:
                return f"page {slug!r} already exists."
            title = slug.replace("-", " ").title()
            type_ = ("overview" if slug == "overview"
                     else "troubleshooting" if slug == "troubleshooting"
                     else "guide")
            try:
                page = store.create(title, canonical_body(slug),
                                    type=type_, category=category)
            except ValueError as exc:
                return str(exc)
            return (f"page {page.slug!r} started from the {slug} "
                    f"skeleton — /wiki edit {page.slug} | <body> to "
                    "write it.")
        if verb == "reparent":
            slug, _, parent = rest.partition(" ")
            slug = slug.strip().lower()
            parent = parent.strip().lower()
            if not slug:
                return "usage: /wiki reparent <slug> <parent>"
            try:
                if not store.reparent(slug, parent):
                    return f"no page {slug!r}."
            except ValueError as exc:
                return str(exc)
            return (f"page {slug!r} now sits under "
                    f"{parent!r}." if parent else f"page {slug!r} is top-level now.")
        return ("usage: /wiki [board] | list [category] | read <slug> | "
                "search <query> | new <type> <title> | template <type> "
                "<title> | edit <slug> | <body> | retitle <slug> "
                "<title> | links <slug> | backlinks <slug> | orphans | "
                "broken | history <slug> | revert <slug> <rev> | import "
                "<path> | from-memory <query> [| <title>] | board <slug> "
                "| remove <slug> | nav <slug> | sitemap | canonical "
                "[category] | canonical-new <slug> [category] | "
                "reparent <slug> <parent>")

    # ── datasci: /datasci ────────────────────────────────────────────
    def _datasci_workspace(self) -> Any:
        """The datasci workspace — the injected workspace wins (the
        test seam, same shape as the wiki store's); otherwise the
        durable workspace under the process home, the same dir the
        datasci brain tool and ``nm datasci`` read."""
        # Instance-dict only: getattr(self, ...) would return
        # this very method (the bound method is callable),
        # so an un-injected call recursed forever — bare
        # /ticket, /triage, /wiki and /datasci all died with
        # RecursionError and no reply (slice 16 probe).
        injected = self.__dict__.get("_datasci_workspace")
        if injected is not None:
            return injected() if callable(injected) else injected
        from ...datasci import DataWorkspace
        from ...tools.datasci import workspace_root

        context = getattr(self, "context", None)
        if context is None:
            from types import SimpleNamespace

            from ...core.config import get_settings

            context = SimpleNamespace(settings=get_settings(), db=None)
        return DataWorkspace(workspace_root(context))

    def _datasci_buttons(self, name: str = "") -> Any:
        """Buttons for a /datasci reply: the verbs that act on the
        dataset on screen (each payload is a complete command, never
        a half-filled one), then List, Status and Home. A payload
        over Telegram's 47-byte callback budget drops that button
        only — the command stays in the text, copyable."""
        from ...social.chat.tgbot_buttons import (
            HOME_BUTTON,
            check_callback_data,
            grid_layout,
        )

        flat: list[tuple[str, str]] = []
        if name:
            flat.extend([
                (f"📊 Describe {name}", f"datasci describe {name}"),
                (f"📋 Head {name}", f"datasci head {name}"),
                (f"✅ Validate {name}", f"datasci validate {name}"),
                (f"📈 Plot {name}", f"datasci plot {name}"),
            ])
        flat.extend([
            ("📚 List", "datasci list"),
            ("🩺 Status", "datasci status"),
        ])
        kept: list[tuple[str, str]] = []
        for label, cmd in flat:
            try:
                check_callback_data(cmd)
            except ValueError:
                continue
            kept.append((label, cmd))
        rows = grid_layout([[b] for b in kept]) or []
        rows.append([HOME_BUTTON])
        return rows

    def _datasci_reply(self, text: str, name: str = "",
                       media: dict | None = None) -> Any:
        """A /datasci reply: designed text + the verbs that act on
        it + Home. Platforms without buttons ignore the keyboard —
        every command also stays in the text, one per line in its
        own code span so it copies on its own."""
        from ...social.chat.tgbot_buttons import actionable

        return actionable(text, self._datasci_buttons(name), media=media)

    @staticmethod
    def _datasci_cmds(*lines: str) -> str:
        """Commands block: each command on its own line in its own
        code span, so each copies on its own."""
        return "\n".join(f"`{line}`" for line in lines)

    @staticmethod
    def _datasci_rows_preview(rows: list[dict[str, Any]],
                              total: int, limit: int = 20) -> str:
        """Chat preview of result rows: at most ``limit`` rows (0 =
        every row), always with the total named — a preview, never
        a silent cap: the full result is one `as <name>` away."""
        shown = rows if limit <= 0 else rows[:limit]
        if not shown:
            return "(no rows)"
        cols = list(shown[0].keys())
        lines = [" | ".join(cols)]
        for row in shown:
            lines.append(" | ".join(str(row.get(c, "")) for c in cols))
        if total > len(shown):
            lines.append(f"… {total - len(shown)} more of {total} rows — "
                         "save the full result with `as <name>`.")
        return "\n".join(lines)

    def _control_datasci(self, tail: str, chat_key: str = "") -> Any:
        """ /datasci — Devon's data-science workspace: load a file as
        a named dataset and analyse it with pandas.

        /datasci                          — the board: loaded datasets
        /datasci list                     — same board
        /datasci load <path> [name]       — load a CSV/JSON/JSONL/TSV/Excel file
        /datasci describe <name>          — summary + data-quality alerts
        /datasci head <name> [n]          — first rows
        /datasci tail <name> [n]          — last rows
        /datasci sample <name> [n]        — random rows
        /datasci counts <name> <col> [n]  — value counts (n=0: every value)
        /datasci query <name> <expr> [as <new>] — pandas filter
        /datasci sql <name> <SELECT...> [as <new>] — read-only SQL
        /datasci aggregate <name> <by> <agg> [as <new>]
        /datasci merge <left> <right> <on> <new> [how]
        /datasci clean <name> [as <new>] [--drop-duplicates] [--drop-na any|all]
        /datasci validate <name>          — data-quality report
        /datasci compare <a> <b>          — shape / column / dtype diff
        /datasci export <name> <path>     — write the dataset out
        /datasci plot <name> <kind> <x> [y] [--theme T] [--trend]
        /datasci drop <name>              — drop a dataset
        /datasci rename <old> <new>       — rename a dataset
        /datasci status                   — backends, honestly

        Owner-only. Without pandas every verb that needs it answers
        honestly (pip install pandas), never a fabricated analysis.
        """
        from pathlib import Path

        from ...datasci import PLOT_KINDS, THEMES, DataSciError
        from ...datasci.workspace import (
            _frame_records,
            chat_rows_limit,
            query_rows_limit,
        )

        ws = self._datasci_workspace()
        tail = (tail or "").strip()
        verb, _, rest = tail.partition(" ")
        verb = verb.strip().lower()
        rest = rest.strip()
        context = getattr(self, "context", None)
        settings = getattr(context, "settings", None) if context else None
        chat_limit = chat_rows_limit(settings)

        def _fail(message: str, name: str = "") -> Any:
            return self._datasci_reply(
                f"📊 Data Science — ⚠️ {message}", name)

        if not tail or verb in ("list", "board"):
            try:
                sets = ws.list_datasets()
            except DataSciError as exc:
                return _fail(str(exc))
            if not sets:
                return self._datasci_reply(
                    "📊 Data Science — no datasets loaded yet.\n\n"
                    "Load one from a file on this machine:\n"
                    + self._datasci_cmds(
                        "/datasci load /path/to/data.csv --name sales",
                        "/datasci status"))
            lines = ["📊 Data Science — datasets:\n"]
            for s in sets:
                lines.append(
                    f"• {s['name']} — {s['rows']} rows × "
                    f"{len(s['columns'])} cols · {s['source']}")
            lines.append("\n" + self._datasci_cmds(
                *[f"/datasci describe {s['name']}" for s in sets],
                "/datasci status"))
            return self._datasci_reply("\n".join(lines))

        if verb == "status":
            from types import SimpleNamespace

            from ...tools.datasci import status as _tool_status

            root = getattr(ws, "_root", None)
            base = Path(root).parent if root else Path.cwd() / "workspace"
            shim = SimpleNamespace(
                settings=SimpleNamespace(workspace_dir=base),
                db=getattr(context, "db", None) if context else None)
            info = _tool_status(shim)
            if not info.get("ok"):
                return _fail(str(info.get("error")))
            lines = ["📊 Data Science — status:\n"]
            for name, backend in info["backends"].items():
                if backend["present"]:
                    lines.append(f"• {name}: ok ({backend['version']})")
                else:
                    lines.append(f"• {name}: MISSING — {backend['fix']}")
            lines.append(f"\nworkspace: {info['workspace_root']} "
                         f"({info['dataset_count']} dataset(s))")
            lines.append(
                f"limits: query_rows={info['limits']['query_rows']} "
                f"(0 = unlimited), top_n={info['limits']['top_n']} "
                f"(0 = unlimited)")
            return self._datasci_reply("\n".join(lines))

        if verb == "load":
            parts = rest.split()
            if not parts:
                return _fail("usage: /datasci load <path> [name] "
                             "[--overwrite]")
            path, name = parts[0], (parts[1] if len(parts) > 1 else "")
            name = name or Path(path).stem
            try:
                ds = ws.load(name, path,
                             overwrite="--overwrite" in parts)
            except DataSciError as exc:
                return _fail(f"load failed: {exc}")
            return self._datasci_reply(
                f"📊 Data Science — loaded {ds.name}: {ds.rows} rows × "
                f"{len(ds.columns)} cols\n"
                f"columns: {', '.join(ds.columns)}\n"
                f"source: {ds.source} · sha256: {ds.sha256[:12]}\n\n"
                + self._datasci_cmds(
                    f"/datasci describe {ds.name}",
                    f"/datasci head {ds.name}",
                    f"/datasci plot {ds.name}"),
                ds.name)

        if verb == "describe":
            if not rest:
                return _fail("usage: /datasci describe <name>")
            name = rest.split()[0]
            try:
                info = ws.describe(name)
            except DataSciError as exc:
                return _fail(str(exc), name)
            lines = [f"📊 {name}: {info['rows']} rows, "
                     f"{len(info['columns'])} cols\n",
                     "dtypes:"]
            for c, t in info["dtypes"].items():
                lines.append(f"  {c}: {t} "
                             f"(nulls={info['nulls'].get(c, 0)})")
            lines.append("\nsummary:")
            for col, stats in info["summary"].items():
                lines.append("  " + col + ": " + ", ".join(
                    f"{k}={v}" for k, v in stats.items()
                    if v is not None))
            if info.get("alerts"):
                lines.append(f"\nalerts ({len(info['alerts'])}):")
                for alert in info["alerts"]:
                    col = (f" [{alert['column']}]"
                           if alert.get("column") else "")
                    lines.append(f"  {alert['code']}{col}: "
                                 f"{alert['message']}")
            lines.append("\n" + self._datasci_cmds(
                f"/datasci head {name}",
                f"/datasci validate {name}",
                f"/datasci plot {name}",
                f"/datasci query {name} <expr>"))
            return self._datasci_reply("\n".join(lines), name)

        if verb in ("head", "tail", "sample"):
            parts = rest.split()
            if not parts:
                return _fail(f"usage: /datasci {verb} <name> [n]")
            name = parts[0]
            try:
                n = int(parts[1]) if len(parts) > 1 else 5
            except ValueError:
                return _fail(f"bad row count {parts[1]!r}")
            try:
                if verb == "head":
                    rows = ws.head(name, n)
                elif verb == "tail":
                    rows = ws.tail(name, n)
                else:
                    rows = ws.sample(name, n)
            except DataSciError as exc:
                return _fail(str(exc), name)
            total = ws.get(name).rows
            text = (f"📊 {name} — {verb} ({len(rows)} of {total} rows):\n"
                    + self._datasci_rows_preview(rows, total, chat_limit)
                    + "\n\n" + self._datasci_cmds(
                        f"/datasci describe {name}",
                        f"/datasci validate {name}",
                        f"/datasci plot {name}"))
            return self._datasci_reply(text, name)

        if verb == "counts":
            parts = rest.split()
            if len(parts) < 2:
                return _fail("usage: /datasci counts <name> <column> [n]")
            name, column = parts[0], parts[1]
            try:
                n = int(parts[2]) if len(parts) > 2 else None
            except ValueError:
                return _fail(f"bad count {parts[2]!r}")
            try:
                values = ws.value_counts(name, column, n=n)
            except DataSciError as exc:
                return _fail(str(exc), name)
            lines = [f"📊 {name} — value counts for {column}:"]
            for v in values:
                lines.append(f"  {v['value']}: {v['count']}")
            lines.append("\n" + self._datasci_cmds(
                f"/datasci describe {name}",
                f"/datasci plot {name}"))
            return self._datasci_reply("\n".join(lines), name)

        if verb in ("query", "sql"):
            import re as _re

            name, _, expr = rest.partition(" ")
            name = name.strip()
            expr = expr.strip()
            as_name = None
            m = _re.match(r"^(.*?)\s+as\s+(\S+)\s*$", expr, _re.DOTALL)
            if m:
                expr, as_name = m.group(1).strip(), m.group(2)
            if not name or not expr:
                return _fail(
                    f"usage: /datasci {verb} <name> "
                    f"{'<expr>' if verb == 'query' else '<SELECT...>'} "
                    "[as <new>]")
            try:
                if verb == "query":
                    out = ws.query(name, expr, as_name=as_name)
                else:
                    out = ws.sql(name, expr, as_name=as_name)
            except DataSciError as exc:
                return _fail(str(exc), name)
            if as_name:
                return self._datasci_reply(
                    f"📊 {name} — saved {out.rows} rows as dataset "
                    f"{as_name!r}\n\n" + self._datasci_cmds(
                        f"/datasci describe {as_name}",
                        f"/datasci head {as_name}"),
                    as_name)
            total = int(out.shape[0])
            limit = query_rows_limit(settings)
            view = out if limit <= 0 else out.head(limit)
            rows = _frame_records(view)
            text = (f"📊 {name} — {verb} ({len(rows)} of {total} rows"
                    + (" — bounded by NM_DATASCI_QUERY_ROWS="
                       f"{limit}; 0 = unlimited" if limit > 0 and total > limit
                       else "") + "):\n"
                    + self._datasci_rows_preview(rows, total, chat_limit)
                    + "\n\n" + self._datasci_cmds(
                        f"/datasci {verb} {name} {expr} as {name}_result",
                        f"/datasci describe {name}"))
            return self._datasci_reply(text, name)

        if verb == "aggregate":
            parts = rest.split()
            if len(parts) < 3:
                return _fail("usage: /datasci aggregate <name> <by> "
                             "<col:func,...> [as <new>]")
            name, by, agg = parts[0], parts[1], parts[2]
            as_name = None
            if len(parts) > 3:
                if parts[3] == "as" and len(parts) > 4:
                    as_name = parts[4]
                else:
                    return _fail("usage: /datasci aggregate <name> <by> "
                                 "<col:func,...> [as <new>]")
            by_cols = [c.strip() for c in by.split(",") if c.strip()]
            agg_map: dict[str, str] = {}
            for part in agg.split(","):
                if ":" not in part:
                    return _fail(f"bad agg part {part!r} — use col:func")
                col, _, func = part.partition(":")
                agg_map[col.strip()] = func.strip()
            try:
                out = ws.aggregate(name, by_cols, agg_map, as_name=as_name)
            except DataSciError as exc:
                return _fail(str(exc), name)
            if as_name:
                return self._datasci_reply(
                    f"📊 {name} — saved {out.rows} rows as dataset "
                    f"{as_name!r}\n\n" + self._datasci_cmds(
                        f"/datasci describe {as_name}"),
                    as_name)
            rows = _frame_records(out)
            total = int(out.shape[0])
            text = (f"📊 {name} — aggregate by {by} ({total} rows):\n"
                    + self._datasci_rows_preview(rows, total, chat_limit)
                    + "\n\n" + self._datasci_cmds(
                        f"/datasci describe {name}"))
            return self._datasci_reply(text, name)

        if verb == "merge":
            parts = rest.split()
            if len(parts) < 4:
                return _fail("usage: /datasci merge <left> <right> <on> "
                             "<new> [how]")
            left, right, on, as_name = parts[0], parts[1], parts[2], parts[3]
            how = parts[4] if len(parts) > 4 else "inner"
            on_cols = [c.strip() for c in on.split(",") if c.strip()]
            try:
                ds = ws.merge(left, right, on=on_cols, how=how,
                              as_name=as_name)
            except DataSciError as exc:
                return _fail(str(exc), as_name)
            return self._datasci_reply(
                f"📊 merged {left} + {right} on {on} ({how}) — "
                f"{ds.rows} rows as {as_name!r}\n\n"
                + self._datasci_cmds(
                    f"/datasci describe {as_name}",
                    f"/datasci head {as_name}"),
                as_name)

        if verb == "clean":
            parts = rest.split()
            if not parts:
                return _fail("usage: /datasci clean <name> [as <new>] "
                             "[--drop-duplicates] [--drop-na any|all]")
            name = parts[0]
            as_name = None
            drop_dupes = "--drop-duplicates" in parts
            drop_na = "none"
            if "--drop-na" in parts:
                idx = parts.index("--drop-na")
                if idx + 1 < len(parts):
                    drop_na = parts[idx + 1]
            if "as" in parts:
                idx = parts.index("as")
                if idx + 1 < len(parts):
                    as_name = parts[idx + 1]
            try:
                out = ws.clean(name, drop_duplicates=drop_dupes,
                               drop_na=drop_na, as_name=as_name)
            except DataSciError as exc:
                return _fail(str(exc), name)
            if as_name:
                return self._datasci_reply(
                    f"📊 {name} — cleaned, {out.rows} rows as dataset "
                    f"{as_name!r}\n\n" + self._datasci_cmds(
                        f"/datasci describe {as_name}",
                        f"/datasci validate {as_name}"),
                    as_name)
            rows = _frame_records(out)
            total = int(out.shape[0])
            text = (f"📊 {name} — cleaned ({total} rows):\n"
                    + self._datasci_rows_preview(rows, total, chat_limit)
                    + "\n\n" + self._datasci_cmds(
                        f"/datasci clean {name} as {name}_clean",
                        f"/datasci validate {name}"))
            return self._datasci_reply(text, name)

        if verb == "validate":
            if not rest:
                return _fail("usage: /datasci validate <name>")
            name = rest.split()[0]
            try:
                report = ws.validate(name)
            except DataSciError as exc:
                return _fail(str(exc), name)
            lines = [f"📊 {name} — data quality: {report['rows']} rows, "
                     f"{report['duplicate_rows']} duplicate rows, "
                     f"{report['missing_pct']}% missing cells"]
            if report["alerts"]:
                for alert in report["alerts"]:
                    col = (f" [{alert['column']}]"
                           if alert.get("column") else "")
                    lines.append(f"  {alert['code']}{col}: "
                                 f"{alert['message']}")
            else:
                lines.append("  no alerts")
            lines.append("\n" + self._datasci_cmds(
                f"/datasci describe {name}",
                f"/datasci clean {name} as {name}_clean"))
            return self._datasci_reply("\n".join(lines), name)

        if verb == "compare":
            parts = rest.split()
            if len(parts) < 2:
                return _fail("usage: /datasci compare <a> <b>")
            try:
                diff = ws.compare(parts[0], parts[1])
            except DataSciError as exc:
                return _fail(str(exc))
            lines = [f"📊 compare {diff['a']} vs {diff['b']}:",
                     f"  rows: {diff['rows']['a']} vs {diff['rows']['b']}",
                     f"  common columns: {diff['common_columns']}"]
            if diff["only_in_a"]:
                lines.append("  only in "
                             f"{diff['a']}: {', '.join(diff['only_in_a'])}")
            if diff["only_in_b"]:
                lines.append("  only in "
                             f"{diff['b']}: {', '.join(diff['only_in_b'])}")
            if diff["dtype_changes"]:
                lines.append("  dtype changes: "
                             + ", ".join(f"{c}: {v[0]}→{v[1]}" for c, v
                                         in diff["dtype_changes"].items()))
            return self._datasci_reply("\n".join(lines))

        if verb == "export":
            parts = rest.split()
            if len(parts) < 2:
                return _fail("usage: /datasci export <name> <path>")
            try:
                out = ws.export(parts[0], parts[1])
            except DataSciError as exc:
                return _fail(str(exc), parts[0])
            return self._datasci_reply(
                f"📊 exported {parts[0]} → {out}\n\n"
                + self._datasci_cmds(f"/datasci describe {parts[0]}"),
                parts[0])

        if verb == "plot":
            parts = rest.split()
            if len(parts) < 2:
                return _fail(
                    "usage: /datasci plot <name> <kind> <x> [y] "
                    "[--theme T] [--trend] — kinds: "
                    + ", ".join(PLOT_KINDS))
            name, kind = parts[0], parts[1]
            if kind not in PLOT_KINDS:
                return _fail(f"unknown plot kind {kind!r}; kinds: "
                             f"{PLOT_KINDS}", name)
            # Flags first (a flag's value is never a positional —
            # `--theme dark` must not become y="dark").
            positional: list[str] = []
            theme = "light"
            trend = False
            bins = 30
            top_n: int | None = None
            tokens = parts[2:]
            idx = 0
            while idx < len(tokens):
                tok = tokens[idx]
                if tok == "--theme" and idx + 1 < len(tokens):
                    theme = tokens[idx + 1]
                    idx += 2
                elif tok == "--bins" and idx + 1 < len(tokens):
                    try:
                        bins = int(tokens[idx + 1])
                    except ValueError:
                        return _fail(f"bad --bins {tokens[idx + 1]!r}",
                                     name)
                    idx += 2
                elif tok == "--top-n" and idx + 1 < len(tokens):
                    try:
                        top_n = int(tokens[idx + 1])
                    except ValueError:
                        return _fail(f"bad --top-n {tokens[idx + 1]!r}",
                                     name)
                    idx += 2
                elif tok == "--trend":
                    trend = True
                    idx += 1
                elif tok.startswith("--"):
                    return _fail(f"unknown plot flag {tok!r} — "
                                 "flags: --theme T, --bins N, --top-n N, "
                                 "--trend", name)
                else:
                    positional.append(tok)
                    idx += 1
            x = positional[0] if len(positional) > 0 else ""
            y = positional[1] if len(positional) > 1 else ""
            if theme not in THEMES:
                return _fail(f"unknown theme {theme!r}; themes: "
                             f"{tuple(THEMES)}", name)
            try:
                png = ws.plot(name, kind, x=x, y=y,
                              title=f"{name}: {kind}", theme=theme,
                              bins=bins, top_n=top_n, trend=trend)
            except DataSciError as exc:
                return _fail(f"plot failed: {exc}", name)
            root = getattr(ws, "_root", None)
            charts_dir = (Path(root) / "charts" if root
                          else Path.cwd() / "workspace" / "datasci"
                          / "charts")
            charts_dir.mkdir(parents=True, exist_ok=True)
            import time as _time

            chart_path = (charts_dir
                          / f"{name}-{kind}-"
                          f"{_time.strftime('%Y%m%d-%H%M%S')}.png")
            chart_path.write_bytes(png)
            artifact_id = ""
            store = None
            try:
                store = self._artifact_store()
            except Exception:  # noqa: BLE001 - no store, file copy stands
                store = None
            if store is not None:
                try:
                    ds = ws.get(name)
                    art = store.put(
                        png, type="chart", mime="image/png",
                        creator="datasci",
                        metadata={"dataset": name, "kind": kind,
                                  "x": x, "y": y},
                        provenance={"dataset": ds.name,
                                    "source": ds.source,
                                    "sha256": ds.sha256, "kind": kind,
                                    "x": x, "y": y})
                    artifact_id = art.id
                except Exception:  # noqa: BLE001 - file copy stands
                    artifact_id = ""
            text = (f"📊 {name} — {kind} chart"
                    + (f" ({x} vs {y})" if x and y else
                       f" ({x})" if x else "")
                    + f" · {len(png)} bytes\nfile: {chart_path}")
            if artifact_id:
                text += f"\nartifact: {artifact_id}"
            text += "\n\n" + self._datasci_cmds(
                f"/datasci describe {name}",
                f"/datasci plot {name} bar {x} {y}" if x and y else
                f"/datasci plot {name}")
            return self._datasci_reply(
                text, name,
                media={"path": str(chart_path), "kind": "image"})

        if verb == "drop":
            if not rest:
                return _fail("usage: /datasci drop <name>")
            name = rest.split()[0]
            try:
                ws.drop(name)
            except DataSciError as exc:
                return _fail(str(exc), name)
            return self._datasci_reply(f"📊 dropped dataset {name!r}.")

        if verb == "rename":
            parts = rest.split()
            if len(parts) < 2:
                return _fail("usage: /datasci rename <old> <new>")
            try:
                ws.rename(parts[0], parts[1])
            except DataSciError as exc:
                return _fail(str(exc), parts[1])
            return self._datasci_reply(
                f"📊 renamed {parts[0]!r} → {parts[1]!r}.\n\n"
                + self._datasci_cmds(
                    f"/datasci describe {parts[1]}"),
                parts[1])

        return _fail(
            "usage: /datasci [board] | list | load <path> [name] | "
            "describe <name> | head <name> [n] | tail <name> [n] | "
            "sample <name> [n] | counts <name> <column> [n] | query "
            "<name> <expr> [as <new>] | sql <name> <SELECT...> [as "
            "<new>] | validate <name> | compare <a> <b> | export "
            "<name> <path> | plot <name> <kind> <x> [y] | drop <name> "
            "| rename <old> <new> | status")

    # ── ideas: /ideas (WS3 P5) ────────────────────────────────────────
    def _idea_tracker(self) -> Any:
        """IdeaTracker over the context db, or None when no db is
        attached — the same store the ``nm idea`` CLI drives."""
        from ...goals import IdeaTracker

        db = getattr(self.context, "db", None)
        if db is None:
            return None
        return IdeaTracker(db)

    def _control_ideas(self, tail: str, chat_key: str = "") -> Any:
        """/ideas — raw ideas, captured verbatim, and the development
        cell that grows them (expansion → connections → provenanced
        research → verified verdict: promote-in-class / draft /
        mission / park-with-trigger).

        The raw capture never changes: development lives in its own
        record beside the idea.  Handles are #n in list order —
        internal ids never print.
        """
        import re as _re

        from ...goals.surface import OWNER_USER_ID, run_sync
        from ..idea_development import (
            EXIT_ALIASES,
            IdeaDevelopment,
            make_brain_expand_fn,
            make_research_fn,
            render_record,
            resolve_idea,
        )

        tracker = self._idea_tracker()
        if tracker is None:
            return ("ideas unavailable: no database is attached to "
                    "this chat context — ideas live in the database.")
        user = OWNER_USER_ID
        text = (tail or "").strip()
        verb, _, rest = text.partition(" ")
        verb = verb.lower()
        rest = rest.strip()

        def _board() -> str:
            ideas = run_sync(tracker.list_ideas(user, limit=100))
            cell = IdeaDevelopment(self.context.db)
            lines = ["💡 your ideas — " + str(len(ideas)) + " captured"]
            for pos, idea in enumerate(ideas[:15], start=1):
                record = cell.latest_for(idea.idea_id)
                grown = ""
                if record:
                    exit_name = (record.get("verdict") or {}).get(
                        "exit", "")
                    grown = (" · developed → " + exit_name
                             if exit_name else " · developed")
                ice = (" · ICE " + str(idea.ice_score)
                       if idea.ice_score is not None else "")
                lines.append("#" + str(pos) + " " + idea.title
                             + " (" + idea.status + ")" + ice + grown)
            if len(ideas) > 15:
                lines.append("…and " + str(len(ideas) - 15) + " more")
            lines.append("grow one: /ideas develop <#> — the raw "
                         "words never change")
            # Presentation Phase 3 remainder: a leaderboard
            # Card framing the board's own lines verbatim.
            from ...social.chat.typography import card_for_text

            return card_for_text("\n".join(lines), "leaderboard",
                                 title="Ideas")

        if verb in ("", "list"):
            text = _board()
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            shown = run_sync(tracker.list_ideas(user, limit=100))[:15]
            buttons: list[tuple[str, str]] = []
            for pos in range(1, len(shown) + 1):
                buttons.append((f"💡 #{pos}", f"ideas show {pos}"))
                buttons.append(
                    (f"🌱 Grow #{pos}", f"ideas develop {pos}"))
            if buttons:
                return actionable(text, grid_layout([buttons]))
            return text
        if verb == "add":
            if not rest:
                return ("usage: /ideas add <title> [| <detail>] — the "
                        "words are stored exactly as you give them")
            title, sep, description = rest.partition("|")
            title = title.strip()
            if not title:
                return "the idea needs at least a title"
            created = run_sync(tracker.create(
                user, title,
                description=description.strip() if sep else "",
                source="chat"))
            ideas = run_sync(tracker.list_ideas(user, limit=100))
            pos = next((n for n, i in enumerate(ideas, start=1)
                        if i.idea_id == created.idea_id), 1)
            return ("💡 idea #" + str(pos) + " captured: "
                    + created.title
                    + "\ngrow it when ready: /ideas develop "
                    + str(pos))
        if verb == "show":
            idea, problem = resolve_idea(tracker, user, rest)
            if idea is None:
                return problem
            cell = IdeaDevelopment(self.context.db)
            record = cell.latest_for(idea.idea_id)
            head = ("💡 " + idea.title + " (" + idea.status + ")"
                    + (("\n" + idea.description)
                       if idea.description else ""))
            if record is None:
                body = (head + "\n\nnot developed yet — /ideas develop "
                        "grows it (expansion, connections, research, "
                        "a verdict)")
                label = "🌱 Develop it"
            else:
                body = head + "\n\n" + render_record(record)
                label = "🌱 Develop again"
            all_ideas = run_sync(tracker.list_ideas(user, limit=100))
            pos = next((n for n, i in enumerate(all_ideas, start=1)
                        if i.idea_id == idea.idea_id), None)
            # Presentation Phase 3 remainder: the detail is a
            # briefing Card framing the record's own lines.
            from ...social.chat.typography import card_for_text

            body = card_for_text(
                body, "briefing",
                title=f"Idea #{pos}" if pos is not None else "Idea")
            if pos is None:
                return body
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            return actionable(body, grid_layout(
                [[(label, f"ideas develop {pos}")]]))
        if verb == "develop":
            trigger = ""
            match = _re.search(r"\bwhen\s+(.+)$", rest,
                               flags=_re.IGNORECASE)
            if match:
                trigger = match.group(1).strip()
                rest = rest[:match.start()].strip()
            class_arg = ""
            match = _re.search(r"\bin\s+([a-z0-9_-]+)\s*$", rest,
                               flags=_re.IGNORECASE)
            if match:
                class_arg = match.group(1)
                rest = rest[:match.start()].strip()
            exit_arg = ""
            match = _re.search(
                r"\bas\s+(goal|draft|mission|park)\s*$", rest,
                flags=_re.IGNORECASE)
            if match:
                exit_arg = EXIT_ALIASES.get(match.group(1).lower(),
                                            match.group(1).lower())
                rest = rest[:match.start()].strip()
            idea, problem = resolve_idea(tracker, user, rest)
            if idea is None:
                return problem
            from ...missions.mission import MissionStore

            cell = IdeaDevelopment(self.context.db)
            try:
                record = cell.develop(
                    idea.idea_id, exit_override=exit_arg,
                    class_arg=class_arg, trigger=trigger,
                    expand_fn=make_brain_expand_fn(self.context),
                    research_fn=make_research_fn(
                        self.context.db,
                        getattr(self.context, "tools", None)),
                    draft_queue=self._draft_queue(),
                    mission_store=MissionStore(self.context.db))
            except (KeyError, ValueError) as exc:
                return "couldn't develop that idea: " + str(exc)
            # Presentation Phase 3 remainder: the developed
            # record is a briefing Card framing its own lines.
            from ...social.chat.typography import card_for_text

            return card_for_text(render_record(record), "briefing",
                                 title="Idea development")
        return ("usage: /ideas [list] | add <title> [| <detail>] | "
                "show <#> | develop <#> [as goal|draft|mission|park] "
                "[in <class>] [when <trigger>]")

    # ── post drafts: /drafts + draft: button taps ─────────────────────
    def _draft_queue(self) -> Any:
        """The post DraftQueue — the same default store the #43
        override path opens (social/drafts.py)."""
        from ...social.drafts import DraftQueue

        return DraftQueue()

    def _draft_callback(self, data: str, chat_key: str = "",
                        message: Any = None, *,
                        schedule_answer: float | None = None) -> Any:
        """Route one ``draft:<action>:<id>`` review-button tap.

        The tap re-entered as the text ``/draft:<action>:<id>`` (the
        adapters' callback convention) and ``handle_control`` stripped
        it to here. The drafts organ's own router
        (:func:`...social.drafts.handle_draft_callback`) does the
        act; this method only supplies the runtime's queue, publisher
        and scheduler. A not-yet-decided draft (still ``draft``, or
        ``scheduled`` by the weekly pipeline at an audience window)
        is re-presented for review first — the queue's graph sends
        both back to pending_review, where the callback's approve is
        legal — because a card tap on it means "post it now", not
        "wait for the window". Never raises: a tap always answers.

        Schedule and Edit are two-step acts: the organ's reply to
        the tap is a question ("when should I post it?") or a
        prompt ("send me the revised text") — so the tap ARMS an
        ask for this chat (see :meth:`_note_draft_ask`) and the
        owner's next message completes the act through
        :meth:`_draft_ask_answer`. ``schedule_answer`` is that
        completion re-entering: the parsed time rides the organ's
        own ``ask_schedule_time`` seam into ``schedule_post``, so
        the stored schedule is the tap's answer, not a default.
        """
        from ...social.drafts import (
            DRAFT,
            SCHEDULED,
            handle_draft_callback,
        )

        payload = (data or "").strip().lstrip("/")
        parts = payload.split(":")
        if len(parts) != 3 or parts[0] != "draft":
            return ""
        _, action, draft_id = parts
        queue = self._draft_queue()
        try:
            draft = queue.get(draft_id)
            if draft is not None and action == "post" \
                    and draft.status in (DRAFT, SCHEDULED):
                queue.propose(draft_id)
            if draft is not None and action == "schedule" \
                    and schedule_answer is not None \
                    and draft.status in (DRAFT, SCHEDULED):
                # The completing step of a Schedule tap moves the
                # draft to SCHEDULED, a transition the graph only
                # allows from review — same re-presentation as the
                # post tap above, done at answer time (the asking
                # tap itself moves nothing).
                queue.propose(draft_id)
            manager = None
            if action == "post":
                try:
                    from ...social import SocialManager
                    manager = SocialManager(
                        self.context).register_builtins()
                except Exception as exc:  # noqa: BLE001
                    return f"can't post — no publisher wired: {exc}"
            scheduler = getattr(self, "_scheduler", None) or \
                self.context.extras.get("scheduler")
            reply = handle_draft_callback(
                queue, payload, manager=manager, scheduler=scheduler,
                ask_schedule_time=(
                    (lambda _id: schedule_answer)
                    if schedule_answer is not None else None))
            if chat_key and draft is not None:
                # Arm the second step (see the docstring): a
                # Schedule tap that just asked its question, and
                # every Edit tap, wait on the owner's next message
                # in THIS chat. A completed schedule (an answer
                # re-entering) never re-arms.
                if action == "schedule" and schedule_answer is None:
                    self._note_draft_ask(chat_key, "schedule", draft_id)
                elif action == "edit":
                    self._note_draft_ask(chat_key, "edit", draft_id)
            if action in ("post", "discard") and chat_key:
                # A tap ON the /drafts board live-edits the board in
                # place (the owner's 2026-12-07 shape): the acted
                # draft's line carries its mark and its buttons are
                # gone, the organ's reply rides the footer as the
                # note. A tap on a review card is a different
                # message — the organ's plain reply stands there.
                from ...social.chat.live_session import tapped_message_id

                tapped = tapped_message_id(message)
                live = self._live_session_registry().lookup(
                    chat_key, "drafts")
                if tapped and tapped == live:
                    board = self._render_drafts_board_page(
                        chat_key, note=reply)
                    if board is not None:
                        return board
            return reply
        except Exception as exc:  # noqa: BLE001 — a tap must answer
            return f"draft action failed: {exc}"
        finally:
            queue.close()

    # ── draft asks: the Schedule/Edit second step ─────────────────

    #: How long a Schedule/Edit ask stays armed for its answer —
    #: long enough for the owner to type a time or a revision,
    #: short enough that an unrelated message much later is never
    #: captured as one.
    _DRAFT_ASK_TTL_S = 900.0

    def _draft_ask_store(self) -> dict[str, dict[str, Any]]:
        store = getattr(self, "_draft_asks", None)
        if store is None:
            store = self._draft_asks = {}
        return store

    def _note_draft_ask(self, chat_key: str, action: str,
                        draft_id: str) -> None:
        """Arm one chat's draft ask (single slot per chat — a new
        tap's ask replaces the old, the pending-ask idiom)."""
        self._draft_ask_store()[chat_key] = {
            "action": action, "draft_id": draft_id, "at": time.time()}

    @staticmethod
    def _parse_draft_schedule_answer(text: str) -> float | None:
        """A schedule answer → a timestamp, or None when the text
        carries no readable time. The drafts organ's own grammar
        first ("post at 6" — the exact phrase its question
        suggests), then the scheduler's natural-datetime parser
        for the bare forms ("tomorrow 9am", "in 2 hours",
        "9:30pm")."""
        from ...social.drafts import parse_post_time

        when = parse_post_time(text)
        if when is not None:
            return when
        try:
            from ...scheduler.recurrence import parse_natural_datetime

            return parse_natural_datetime(text).timestamp()
        except Exception:  # noqa: BLE001 - unparseable is an outcome
            return None

    def _draft_ask_answer(self, message: Any) -> str | None:
        """Complete an armed draft Schedule/Edit ask from the
        owner's next message in the same chat.

        Called from ``_process_inner`` for incoming operator
        messages that are not commands. Returns the reply to send,
        or None when no live ask is armed for this chat (the
        message is ordinary chat and flows on untouched). An
        unparseable schedule answer does NOT consume the ask — the
        owner is told how to phrase it and the ask stays armed;
        "cancel" disarms either ask with the draft untouched.
        Never raises.
        """
        chat_key = getattr(getattr(message, "chat", None), "key", "") or ""
        store = self._draft_ask_store()
        ask = store.get(chat_key)
        if not ask:
            return None
        if time.time() - float(ask.get("at") or 0) > self._DRAFT_ASK_TTL_S:
            store.pop(chat_key, None)
            return None
        text = (getattr(message, "text", "") or "").strip()
        if not text:
            return None
        action = str(ask.get("action") or "")
        draft_id = str(ask.get("draft_id") or "")
        if text.lower() in ("cancel", "never mind", "nevermind"):
            store.pop(chat_key, None)
            return "okay — dropped that; the draft stays as it was."
        if action == "schedule":
            when = self._parse_draft_schedule_answer(text)
            if when is None:
                return ("I couldn't read a time in that — say e.g. "
                        "'post at 6' or 'tomorrow 9am', or 'cancel' "
                        "to drop the scheduling.")
            store.pop(chat_key, None)
            return self._draft_callback(
                f"draft:schedule:{draft_id}", chat_key,
                message=message, schedule_answer=when)
        if action == "edit":
            store.pop(chat_key, None)
            from ...social.drafts import DISCARDED, POSTED

            queue = self._draft_queue()
            try:
                draft = queue.get(draft_id)
                if draft is None:
                    return "that draft is gone."
                if draft.status in (POSTED, DISCARDED):
                    # Settled between the tap and the answer: a
                    # late answer must never rewrite history.
                    return (f"that draft is already {draft.status} — "
                            "it can't be edited now.")
                queue.update_content(draft_id, text)
            except Exception as exc:  # noqa: BLE001 - answered in words
                return f"couldn't update the draft: {exc}"
            finally:
                queue.close()
            preview = text[:200] + ("…" if len(text) > 200 else "")
            return f"✏️ draft updated — it now reads:\n\n{preview}"
        store.pop(chat_key, None)
        return None

    # ── the /drafts board: paged, full-detail, live-edited ──────────
    # The owner's 2026-12-07 shape: a long list is ONE live message —
    # full details per item, a Next button (never numbered parts), per-item
    # approve/discard, live-edited in place on tap. The board owns its
    # pager: the generic reader cannot carry per-page item actions
    # (its authored buttons die on the first page-turn), and a page is
    # short enough (~8 full items) that the board never long-sends.

    #: Items per board page — 8 full-detail items stay under the
    #: platform cap in one message, so the board never chunks.
    _DRAFTS_BOARD_PAGE_SIZE = 8

    def _draft_boards_store(self) -> dict[str, dict[str, Any]]:
        store = getattr(self, "_draft_boards", None)
        if store is None:
            store = self._draft_boards = {}
        return store

    def _note_drafts_board(self, chat_key: str, page: int,
                           ids: list[str]) -> None:
        """Snapshot one chat's board: the ordered draft ids + the page
        open now. A decision never renumbers the page — the snapshot
        is the board's numbering until the owner re-opens it."""
        self._draft_boards_store()[chat_key] = {
            "ids": list(ids), "page": page}

    def _render_drafts_board_page(self, chat_key: str, *, page: int | None = None,
                                  session_edit: bool = True,
                                  note: str = "") -> Any | None:
        """Re-render the board's page from its snapshot.

        The page's drafts are fetched by their recorded ids — decided
        or not — so a decision marks its line (✅ posted / 🗑️ discarded)
        without renumbering the page. Undecided items carry their
        approve/discard buttons; decided ones carry none. Returns the
        board as a live-session render (session "drafts"), or None
        when no board is open for this chat.
        """
        from ...social.chat.tgbot_buttons import actionable, grid_layout
        from ...social.chat.typography import card_for_text
        from ...social.drafts import (
            APPROVED,
            DISCARDED,
            POSTED,
            render_review_page,
        )

        state = self._draft_boards_store().get(chat_key)
        if not state or not state.get("ids"):
            return None
        ids = list(state["ids"])
        total = len(ids)
        pages = max(1, (total + self._DRAFTS_BOARD_PAGE_SIZE - 1)
                    // self._DRAFTS_BOARD_PAGE_SIZE)
        page = max(1, min(int(page or state.get("page") or 1), pages))
        state["page"] = page
        queue = self._draft_queue()
        try:
            start = (page - 1) * self._DRAFTS_BOARD_PAGE_SIZE
            items = []
            for n, draft_id in enumerate(
                    ids[start:start + self._DRAFTS_BOARD_PAGE_SIZE],
                    start=start + 1):
                draft = queue.get(draft_id)
                if draft is None:
                    # Gone since the snapshot — the number stays
                    # unused; the page never renumbers around it.
                    continue
                items.append((n, draft))
        finally:
            queue.close()
        if not items:
            return None
        rows: list[list[tuple[str, str]]] = []
        for number, draft in items:
            if draft.status in (APPROVED, POSTED, DISCARDED):
                continue
            rows.append([(f"✅ {number}", f"draft:post:{draft.id}"),
                         (f"🗑️ {number}", f"draft:discard:{draft.id}")])
        nav: list[tuple[str, str]] = []
        if page > 1:
            nav.append(("◀ Prev", f"drafts page {page - 1}"))
        if page < pages:
            nav.append(("Next ▶", f"drafts page {page + 1}"))
        if nav:
            rows.append(nav)
        text = render_review_page(items, page=page, pages=pages,
                                  total=total)
        text = card_for_text(text, "leaderboard", title="Drafts")
        if note:
            text += f"\n\n{note}"
        return actionable(text, grid_layout(rows),
                          session="drafts", session_edit=session_edit)

    def _control_drafts(self, tail: str, chat_key: str = "",
                        message: Any = None) -> Any:
        """/drafts — the post-draft review board (WS3 P2).

        /drafts                — the review board: one live message,
                                 8 full-detail drafts a page, each
                                 with approve/discard buttons; Next
                                 turns the page, a tap live-edits
                                 the board in place
        /drafts page <n>       — turn the board to page <n>
        /drafts show <n>       — one draft's review card + buttons
        /drafts post <n>       — post THAT draft (the one named)
        /drafts discard <n>    — discard THAT draft

        <n> is the number from the board (a full draft id also
        resolves). The text path is complete without buttons: every
        button action has a verb above, and verbs and taps run the
        same callback route. Owner-only (the handle_control grant:
        /drafts is not a public command). Nothing posts without the
        owner's tap, verb, or explicit 'post this' — the #43 rule,
        unchanged.
        """
        from ...social.drafts import (
            DRAFT,
            propose_post,
            review_buttons,
            review_card,
            reviewable_drafts,
        )

        queue = self._draft_queue()
        target: tuple[str, str] | None = None
        try:
            drafts = reviewable_drafts(queue)
            parts = (tail or "").split(None, 1)
            verb = parts[0].lower() if parts else "list"
            rest = parts[1].strip() if len(parts) > 1 else ""

            if verb in ("list", ""):
                # The board, paged: one live message, 8 full-detail
                # items a page — never the whole batch in one send
                # (that is what arrived as (1/5) parts, truncated).
                if not drafts:
                    return "📝 no drafts waiting for review."
                self._note_drafts_board(chat_key, 1,
                                        [d.id for d in drafts])
                return self._render_drafts_board_page(
                    chat_key, page=1, session_edit=False)

            if verb == "page":
                # A board page turn — a Next/Prev tap, or a typed
                # /drafts page <n>. The snapshot is the board's
                # numbering: a turn keeps it, an open refreshes it.
                if not drafts:
                    return "📝 no drafts waiting for review."
                try:
                    page = int((rest or "1").strip())
                except ValueError:
                    return "usage: /drafts page <n>"
                state = self._draft_boards_store().get(chat_key)
                if not state or not state.get("ids"):
                    self._note_drafts_board(chat_key, 1,
                                            [d.id for d in drafts])
                return self._render_drafts_board_page(
                    chat_key, page=page, session_edit=True)

            if verb in ("show", "post", "discard"):
                if not rest:
                    return (f"usage: /drafts {verb} <n> — the number "
                            "from /drafts")
                token = rest.split()[0]
                probe = token[1:] if token.startswith("#") else token
                picked: tuple[int, Any] | None = None
                if probe.isdigit():
                    idx = int(probe)
                    if 1 <= idx <= len(drafts):
                        picked = (idx, drafts[idx - 1])
                else:
                    for i, d in enumerate(drafts, 1):
                        if d.id == token:
                            picked = (i, d)
                            break
                if picked is None:
                    if not drafts:
                        return "📝 no drafts waiting for review."
                    return (f"no draft {token} on the board — "
                            f"{len(drafts)} waiting; /drafts lists them.")
                idx, draft = picked
                if verb in ("post", "discard"):
                    # Act through the callback route — but only after
                    # this queue closes (the route opens its own).
                    target = (verb, draft.id)
                else:
                    from ...social.chat.tgbot_buttons import actionable, grid_layout
                    if draft.status == DRAFT:
                        # Opening an unproposed draft IS proposing
                        # it: the standing-question form is its card.
                        queue.propose(draft.id)
                        draft = queue.get(draft.id) or draft
                        text, buttons = propose_post(draft)
                    else:
                        text = review_card(draft)
                        buttons = review_buttons(draft)
                    text += (f"\n\nor type: /drafts post {idx} · "
                             f"/drafts discard {idx}")
                    # Presentation Phase 3 remainder: the draft
                    # card is a briefing Card framing its own
                    # lines verbatim.
                    from ...social.chat.typography import card_for_text

                    text = card_for_text(text, "briefing",
                                         title=f"Draft #{idx}")
                    return actionable(text, grid_layout([buttons]))
            else:
                return ("usage: /drafts [list] | page <n> | show <n> | "
                        "post <n> | discard <n> — <n> is the number "
                        "from /drafts")
        finally:
            queue.close()
        if target is not None:
            action, draft_id = target
            return self._draft_callback(
                f"draft:{action}:{draft_id}", chat_key, message=message)
        return "📝 no drafts waiting for review."

    # ── motivation: /motivation ─────────────────────────────────────────
    def _control_motivation(self, tail: str) -> str:
        """The /motivation control command — the same tool the
        scheduler fires, reachable by tap (the motivation strip's
        "Another one" / "History") and by typing:

        /motivation            — status: the armed rolls + the last
                                 runs + whether the pool is stocked
        /motivation now [morning|evening] — a fresh piece, now
        /motivation history    — the recent pieces she served

        The plain string returns through the funnel, so the frame,
        the buttons and the stamp apply like any other command reply.
        """
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        window = parts[1].lower() if len(parts) > 1 else ""
        if verb not in {"status", "now", "history"}:
            return ("usage: /motivation [status|now|history] "
                    "[morning|evening]")
        if window and window not in {"morning", "evening"}:
            return ("usage: /motivation [status|now|history] "
                    "[morning|evening]")
        tools = getattr(getattr(self, "context", None), "tools", None)
        if tools is None or not hasattr(tools, "call"):
            return "motivation is unavailable right now."
        try:
            result = tools.call(
                "motivation",
                action={"status": "status", "now": "run",
                        "history": "history"}[verb],
                window=window or None)
        except Exception:  # noqa: BLE001 - the tool answers for
            # itself; a call failure is a plain failure line.
            return "motivation could not run just now."
        if not isinstance(result, dict):
            return "motivation could not run just now."
        if verb == "status":
            return self._motivation_status_line(result)
        if verb == "history":
            pieces = result.get("history") or []
            if not pieces:
                return "no motivation pieces served yet."
            lines = ["recent motivation:"]
            for piece in pieces[:8]:
                when = ""
                last = piece.get("last_served_at") or 0
                if last:
                    when = time.strftime(
                        "%m-%d %H:%M", time.localtime(float(last))) + " "
                lines.append(
                    f"  • {when}{piece.get('title') or 'motivation'} "
                    f"({piece.get('source') or 'library'})")
            return "\n".join(lines)
        # verb == "now": the run's own receipt.
        if not result.get("ok"):
            reason = result.get("reason") or "could not run"
            stocked = result.get("stocked") or {}
            if stocked:
                counts = ", ".join(
                    f"{name} {count}"
                    for name, count in stocked.items())
                return f"motivation could not run: {reason} ({counts})."
            return f"motivation could not run: {reason}."
        body = str(result.get("body") or "").strip()
        title = str(result.get("title") or "Motivation").strip()
        return f"{title}\n\n{body}" if body else title

    def _motivation_status_line(self, status: dict[str, Any]) -> str:
        """One status line for /motivation: the armed rolls, the last
        runs, and whether the pool holds anything to serve — read
        from the tool's real ``motivation_status`` shape (windows
        keyed by window, each with its next_run_lagos and last
        marker; ledger with pool + week counts)."""
        lines = ["motivation:"]
        windows = status.get("windows") or {}
        for window in ("morning", "evening"):
            state = windows.get(window) or {}
            next_run = state.get("next_run_lagos") or "not armed"
            last = (state.get("last") or {}).get("result") or ""
            lines.append(
                f"  {window} {state.get('window') or ''}: next "
                f"{next_run}" + (f" — last {last}" if last else ""))
        backstop = status.get("backstop") or {}
        if backstop.get("next_run"):
            lines.append(
                "  backstop next "
                + time.strftime("%Y-%m-%d %H:%M",
                                time.localtime(
                                    float(backstop["next_run"]))))
        ledger = status.get("ledger") or {}
        pool = ledger.get("pool")
        if pool is not None:
            served = ledger.get("served_this_week") or 0
            lines.append(
                f"  pool: {pool} pieces, {served} served this week")
        if not status.get("enabled", True):
            lines.append("  disabled — /motivation now still works.")
        return "\n".join(lines)

    # ── the day record: /day ─────────────────────────────────────────────
    def _control_day(self, tail: str, chat_key: str = "") -> Any:
        """/day — the day record + evening derivation (WS3 P4).

        /day                   — today, whole: your words, then what
                                 the organs saw (goals, trading,
                                 missions, files), then what was made
        /day tell <text>       — add a note to today, in your words
        /day yesterday         — yesterday's record
        /day show <YYYY-MM-DD> — any day's record
        /day make              — make something of today: draft
                                 posts land in /drafts for review
        /day skip              — tonight's automatic derivation
                                 leaves today alone (recorded on the
                                 record; /day unskip undoes it)
        /day export            — file today's record as an artifact

        Owner-only (not a public command).  Narration in ordinary
        chat reaches the same record through the brain's ``day``
        tool — this surface is the deliberate case.  Nothing here
        posts: drafts land in the review queue, and the automatic
        19:00 run is the same derivation, fired by the durable job.
        """
        from datetime import datetime as _dt

        from ..dayrecord import (
            DayStore,
            brain_llm_fn,
            derive_day,
            export_day,
            render_day,
            today_key,
            yesterday_key,
        )

        db = getattr(self.context, "db", None)
        if db is None:
            return ("🌅 the day record is unavailable — no database"
                    " attached to this chat")
        store = DayStore(db)
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "show"
        rest = parts[1].strip() if len(parts) > 1 else ""

        def _render(day: str) -> Any:
            """One day's record with its acts as buttons: Make,
            Skip/Unskip (the day's own recorded state decides
            which), Export, and the other day's view — each the
            typed verb for the rendered day, date carried."""
            text = render_day(self.context, day,
                              tracker=self._goal_tracker(),
                              artifact_store=self._artifact_store())
            # Presentation Phase 3 remainder: the day is a
            # briefing Card framing the record's own lines
            # verbatim (render_day is shared with the record
            # itself, so the wrap stays at this call site).
            from ...social.chat.typography import card_for_text

            text = card_for_text(text, "briefing",
                                 title=f"Day — {day}")
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            buttons: list[tuple[str, str]] = [
                ("✍️ Make drafts", f"day make {day}")]
            if store.skipped(day):
                buttons.append(("▶️ Unskip", f"day unskip {day}"))
            else:
                buttons.append(
                    ("⏭ Skip tonight", f"day skip {day}"))
            buttons.append(("📎 Export", f"day export {day}"))
            if day == today_key():
                buttons.append(("🌅 Yesterday", "day yesterday"))
            else:
                buttons.append(("🌅 Today", "day"))
            return actionable(text, grid_layout([buttons]))

        def _day_arg() -> str | None:
            if not rest:
                return today_key()
            try:
                _dt.strptime(rest, "%Y-%m-%d")
            except ValueError:
                return None
            return rest

        if verb == "tell":
            if not rest:
                return ("usage: /day tell <what you did> — it goes"
                        " into today's record, in your words")
            frag = store.add_fragment(text=rest, source="chat")
            count = len(store.fragments(frag["day"]))
            return (f"🗣 kept in today's record ({count} note(s) so"
                    " far). /day shows the day; /day make turns it"
                    " into drafts.")
        if verb in ("show", "list", ""):
            day = _day_arg()
            if day is None:
                return "usage: /day show <YYYY-MM-DD>"
            return _render(day)
        if verb == "yesterday":
            return _render(yesterday_key())
        if verb in ("make", "derive"):
            day = _day_arg()
            if day is None:
                return "usage: /day make [YYYY-MM-DD]"
            queue = self._draft_queue()
            try:
                result = derive_day(
                    self.context, day, queue=queue,
                    llm_fn=brain_llm_fn(self.context),
                    tracker=self._goal_tracker(),
                    artifact_store=self._artifact_store())
            finally:
                queue.close()
            if result.drafts:
                return f"✍️ {result.note}\nreview them: /drafts"
            return f"🌅 {result.note}"
        if verb == "skip":
            day = _day_arg()
            if day is None:
                return "usage: /day skip [YYYY-MM-DD]"
            store.set_skip(day, skip=True,
                           note="skipped at the owner's word")
            return (f"⏭ tonight's automatic derivation will skip"
                    f" {day}. /day unskip undoes it; /day make still"
                    " works whenever you ask.")
        if verb == "unskip":
            day = _day_arg()
            if day is None:
                return "usage: /day unskip [YYYY-MM-DD]"
            store.set_skip(day, skip=False)
            return f"▶️ {day} is back on for the evening derivation."
        if verb == "export":
            day = _day_arg()
            if day is None:
                return "usage: /day export [YYYY-MM-DD]"
            art = export_day(self.context, day,
                             tracker=self._goal_tracker(),
                             artifact_store=self._artifact_store())
            if art is None:
                return ("the day could not be filed — no artifact"
                        " store attached")
            return (f"📎 {day} is filed as an artifact ({art.uri})"
                    " — /artifact can send it anywhere")
        return ("usage: /day [show] | tell <text> | yesterday |"
                " make | skip | unskip | export")

    # ── content calendar: /calendar ─────────────────────────────────────
    def _control_calendar(self, tail: str, chat_key: str = "") -> Any:
        """/calendar — the unified content calendar + series (WS3 P6).

        One board: drafts awaiting a decision, the forward timeline
        (scheduled drafts + due shorts + scheduled posts together)
        and the series — a series is a named, ordered run of pieces
        (a campaign is a series with an objective). Pieces attach by
        the numbers the boards show; internal ids never print.
        Owner-only via CONTROL_COMMANDS, like /drafts and /day.
        """
        from ...social.drafts import reviewable_drafts
        from ...social.series import (
            KIND_DRAFT,
            KIND_POST,
            KIND_SHORT,
            SeriesStore,
            render_calendar,
            stamp_draft,
        )

        db = self.context.db
        queue = self._draft_queue()
        store = SeriesStore(db)

        def _shorts() -> list:
            # The planned shorts, read lazily and contained — a
            # broken calendar file never breaks the board.
            try:
                from ...media.contentops.pipeline import ShortPipeline

                return ShortPipeline().calendar.list()
            except Exception:  # noqa: BLE001
                return []

        def _series_named(name: str):
            for s in store.list_series():
                if s["name"].lower() == name.strip().lower():
                    return s
            return None

        try:
            text = (tail or "").strip()
            low = text.lower()

            def _series_buttons() -> list[tuple[str, str]]:
                """One open button per series — the payload is the
                typed open for that series; a name too long for
                the callback budget is skipped, never shipped
                broken (it stays reachable by typing)."""
                from ...social.chat.tgbot_buttons import check_callback_data
                out: list[tuple[str, str]] = []
                for s in store.list_series():
                    payload = f"calendar series {s['name']}"
                    try:
                        check_callback_data(payload)
                    except ValueError:
                        continue
                    out.append((f"📚 {s['name']}", payload))
                return out

            if not text or low == "list":
                board = render_calendar(db, queue, shorts=_shorts(),
                                        store=store)
                # Presentation Phase 3 remainder: a leaderboard
                # Card framing the calendar's own lines verbatim.
                from ...social.chat.typography import card_for_text

                board = card_for_text(board, "leaderboard",
                                      title="Calendar")
                buttons = _series_buttons()
                if not buttons:
                    return board
                from ...social.chat.tgbot_buttons import actionable, grid_layout
                return actionable(board, grid_layout([buttons]))
            if low == "series":
                series = store.list_series()
                if not series:
                    return ("no series yet — start one:"
                            " /calendar new <name> [| <objective>]")
                lines = ["📚 **your series**", ""]
                for s in series:
                    members = store.members(s["id"])
                    obj = (f" — 🎯 {s['objective']}"
                           if s.get("objective") else "")
                    lines.append(
                        f"  • **{s['name']}**{obj} —"
                        f" {len(members)} piece(s)")
                # Presentation Phase 3 remainder: a leaderboard
                # Card framing the list's own lines verbatim.
                # The empty answer above stays a plain honest
                # line — no board exists to frame.
                from ...social.chat.typography import card_for_text

                text = card_for_text("\n".join(lines), "leaderboard",
                                     title="Series")
                buttons = _series_buttons()
                if not buttons:
                    return text
                from ...social.chat.tgbot_buttons import actionable, grid_layout
                return actionable(text, grid_layout([buttons]))
            if low.startswith("series "):
                name = text[len("series "):].strip()
                s = _series_named(name)
                if s is None:
                    return f"no series named {name!r}."
                members = store.members(s["id"])
                lines = [f"📚 **{s['name']}**"
                         + (f" — 🎯 {s['objective']}"
                            if s.get("objective") else "")]
                if not members:
                    lines.append("  (no pieces yet — attach with"
                                 " /calendar add)")
                for i, m in enumerate(members, 1):
                    label = self._calendar_piece_label(
                        m, queue=queue, shorts=_shorts(), db=db)
                    lines.append(f"  {i}. {label}")
                # Presentation Phase 3 remainder: a leaderboard
                # Card framing the series' own lines verbatim.
                from ...social.chat.typography import card_for_text

                return card_for_text("\n".join(lines), "leaderboard",
                                     title=f"Series — {s['name']}")
            if low.startswith("new "):
                body = text[len("new "):].strip()
                name, _, objective = body.partition("|")
                name = name.strip()
                if not name:
                    return ("usage: /calendar new <name>"
                            " [| <objective>]")
                try:
                    s = store.create_series(
                        name, objective=objective.strip())
                except ValueError as exc:
                    return str(exc)
                kind_word = ("campaign" if s["objective"]
                             else "series")
                return (f"📚 {kind_word} **{s['name']}** started"
                        + (f" — 🎯 {s['objective']}"
                           if s["objective"] else "")
                        + "\nattach pieces: /calendar add"
                          f" {s['name']} draft|short|post <n>")
            if low.startswith("add "):
                parts = text.split()
                # add <series words…> <kind> <n> — the kind is the
                # second-to-last token, the number the last.
                if len(parts) < 4:
                    return ("usage: /calendar add <series>"
                            " draft|short|post <n>")
                kind_word = parts[-2].lower()
                num_word = parts[-1]
                name = " ".join(parts[1:-2])
                s = _series_named(name)
                if s is None:
                    return f"no series named {name!r}."
                if not num_word.isdigit():
                    return "the piece number must be a number — the"
                    " boards show them."
                n = int(num_word)
                if kind_word == "draft":
                    waiting = reviewable_drafts(queue)
                    if not 1 <= n <= len(waiting):
                        return (f"there are {len(waiting)} draft(s)"
                                " on the board — pick one of those"
                                " numbers (see /drafts).")
                    draft = waiting[n - 1]
                    store.attach(s["id"], KIND_DRAFT, draft.id)
                    stamp_draft(queue, draft, s["name"])
                    preview = " ".join(draft.content.split())[:60]
                    return (f"📚 added draft #{n} to"
                            f" **{s['name']}**: {preview}")
                if kind_word == "short":
                    shorts = _shorts()
                    if not 1 <= n <= len(shorts):
                        return (f"there are {len(shorts)} planned"
                                " short(s) — pick one of those"
                                " numbers (see /shorts calendar).")
                    post = shorts[n - 1]
                    store.attach(s["id"], KIND_SHORT, post.id)
                    return (f"📚 added short #{n} to"
                            f" **{s['name']}**: {post.topic}")
                if kind_word == "post":
                    rows = db.query(
                        "SELECT id, platform, content FROM"
                        " social_posts WHERE status = 'scheduled'"
                        " ORDER BY scheduled_at LIMIT 20")
                    if not 1 <= n <= len(rows):
                        return (f"there are {len(rows)} scheduled"
                                " post(s) — see /calendar for the"
                                " timeline.")
                    row = rows[n - 1]
                    store.attach(s["id"], KIND_POST, str(row["id"]))
                    preview = " ".join(
                        str(row["content"]).split())[:60]
                    return (f"📚 added scheduled post #{n} to"
                            f" **{s['name']}**:"
                            f" [{row['platform']}] {preview}")
                return ("kind must be draft, short or post:"
                        " /calendar add <series> draft|short|post <n>")
            return ("usage: /calendar [list] | series [<name>] |"
                    " new <name> [| <objective>] |"
                    " add <series> draft|short|post <n>")
        finally:
            queue.close()

    # ── repurposing: /repurpose ──────────────────────────────────────────────
    def _control_repurpose(self, tail: str, chat_key: str = "") -> Any:
        """/repurpose — one asset, other forms (WS3 P7).

        A posted draft spawns a short script or a thread; a day
        record spawns an adapted draft; a short spawns a text
        post.  Every adaptation runs through the content cell
        (source as evidence, the skeptic number-traces the draft
        against the source) and lands as a NEW draft at
        pending_review on /drafts — the source is never mutated
        and nothing posts (#43).  The board numbers its own
        sources; the verbs resolve against the same lists the
        board shows.  Owner-only via CONTROL_COMMANDS.
        """
        from ..dayrecord import brain_llm_fn, today_key
        from ..repurpose import (
            FORM_POST,
            FORM_SHORT_SCRIPT,
            FORM_THREAD,
            day_source,
            posted_draft_sources,
            repurpose_source,
            short_sources,
        )

        db = self.context.db
        queue = self._draft_queue()
        form_words = {"short": FORM_SHORT_SCRIPT,
                      "thread": FORM_THREAD, "post": FORM_POST}

        def _run(source, form: str) -> str:
            result = repurpose_source(
                db, queue, source, form,
                llm_fn=brain_llm_fn(self.context))
            label = {"short_script": "short script",
                     "thread": "thread",
                     "post": "text post"}[form]
            if result.get("ok"):
                draft = queue.get(result["draft_id"])
                preview = (" ".join(draft.content.split())[:70]
                           if draft else "")
                return (f"♻️ repurposed {source.label} → {label}"
                        " draft, waiting on /drafts for your"
                        f" review:\n{preview}")
            if result.get("objection"):
                return ("🛑 the skeptic stopped that adaptation —"
                        f" {result['objection']}  Nothing was"
                        " queued; the source stands as it was.")
            return (f"repurposing failed: "
                    f"{result.get('error') or 'unknown error'}")

        try:
            text = (tail or "").strip()
            low = text.lower()
            if not text or low == "list":
                posted = posted_draft_sources(queue)
                shorts = short_sources()
                lines = ["♻️ **repurpose — one asset, other forms**",
                         ""]
                lines.append("📤 **posted drafts** (→ short script"
                             " or thread)")
                if posted:
                    for i, s in enumerate(posted, 1):
                        lines.append(f"  {i}. {s.label}")
                else:
                    lines.append("  (nothing posted yet)")
                lines.append("")
                lines.append("🎬 **shorts** (→ text post)")
                if shorts:
                    for i, s in enumerate(shorts, 1):
                        lines.append(f"  {i}. {s.label}")
                else:
                    lines.append("  (no shorts planned yet)")
                lines.append("")
                lines.append("📔 **day record** — /repurpose day"
                             " [YYYY-MM-DD] short|thread|post"
                             " (today if no date)")
                lines.append("")
                lines.append("verbs: /repurpose post <n>"
                             " short|thread · /repurpose short <n>"
                             " post · every result lands on"
                             " /drafts for review — nothing posts"
                             " itself.")
                buttons: list[tuple[str, str]] = []
                for i in range(1, len(posted) + 1):
                    buttons.append(
                        (f"🎬 Short #{i}", f"repurpose post {i} short"))
                    buttons.append(
                        (f"🧵 Thread #{i}",
                         f"repurpose post {i} thread"))
                for i in range(1, len(shorts) + 1):
                    buttons.append(
                        (f"📝 Post #{i}", f"repurpose short {i} post"))
                if day_source(db, today_key()) is not None:
                    buttons.append(
                        ("📔 Day → short", "repurpose day short"))
                    buttons.append(
                        ("📔 Day → thread", "repurpose day thread"))
                    buttons.append(
                        ("📔 Day → post", "repurpose day post"))
                # Presentation Phase 3 remainder: a leaderboard
                # Card framing the board's own lines verbatim.
                from ...social.chat.typography import card_for_text

                text = card_for_text("\n".join(lines), "leaderboard",
                                     title="Repurpose")
                if not buttons:
                    return text
                from ...social.chat.tgbot_buttons import actionable, grid_layout
                return actionable(text, grid_layout([buttons]))
            parts = text.split()
            head = parts[0].lower()
            if head == "post" and len(parts) == 3:
                if not parts[1].isdigit():
                    return "usage: /repurpose post <n> short|thread"
                form = form_words.get(parts[2].lower())
                if form not in (FORM_SHORT_SCRIPT, FORM_THREAD):
                    return ("a posted draft repurposes into a"
                            " short script or a thread:"
                            " /repurpose post <n> short|thread")
                posted = posted_draft_sources(queue)
                n = int(parts[1])
                if not 1 <= n <= len(posted):
                    return (f"there are {len(posted)} posted"
                            " draft(s) on the board — pick one of"
                            " those numbers.")
                return _run(posted[n - 1], form)
            if head == "short" and len(parts) == 3:
                if not parts[1].isdigit():
                    return "usage: /repurpose short <n> post"
                if parts[2].lower() != "post":
                    return ("a short repurposes into a text post:"
                            " /repurpose short <n> post")
                shorts = short_sources()
                n = int(parts[1])
                if not 1 <= n <= len(shorts):
                    return (f"there are {len(shorts)} short(s) on"
                            " the board — pick one of those"
                            " numbers.")
                return _run(shorts[n - 1], FORM_POST)
            if head == "day":
                day = today_key()
                form_word = "short"
                for token in parts[1:]:
                    if token.lower() in form_words:
                        form_word = token.lower()
                    elif len(token) == 10 and token[4] == "-":
                        day = token
                source = day_source(db, day)
                if source is None:
                    return (f"the {day} day record is empty —"
                            " nothing to repurpose yet.")
                return _run(source, form_words[form_word])
            return ("usage: /repurpose [list] | post <n>"
                    " short|thread | short <n> post |"
                    " day [YYYY-MM-DD] short|thread|post")
        finally:
            queue.close()

    def _control_engage(self, tail: str, chat_key: str = "") -> Any:
        """/engage — replies & comments on his posts (WS3 P8).

        /engage                — the board: what needs him first
                                 (new items, oldest first), then
                                 what he has in hand; platforms
                                 whose replies cannot be read are
                                 NAMED unavailable, never silent
        /engage show <n>       — one item in full (marks it seen)
        /engage reply <n>      — draft a reply onto /drafts at
                                 pending_review — it posts only on
                                 his approval there (#43, unchanged)
        /engage ignore <n>     — dismiss the item
        /engage done <n>       — he handled it himself

        <n> is the number from the board — the one ordering
        board_items() defines, shared with the morning briefing.
        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        The poll that fills this board is the durable 'social
        engagement poll' job; this surface reads the store and
        reconciles replied state from the queue's own truth.
        """
        from ...social.engagement import (
            STATE_DONE,
            STATE_IGNORED,
            STATE_NEW,
            STATE_TRIAGED,
            EngagementStore,
            board_items,
            draft_reply,
            platform_truth,
            reconcile_replied,
            render_board,
            render_item,
        )
        from ..dayrecord import brain_llm_fn

        db = self.context.db
        store = EngagementStore(db)
        queue = self._draft_queue()
        try:
            reconcile_replied(store, queue)
            items = board_items(store)
            parts = (tail or "").split(None, 1)
            verb = parts[0].lower() if parts else "list"
            rest = parts[1].strip() if len(parts) > 1 else ""

            if verb in ("list", ""):
                truth = None
                try:
                    from ...social.manager import SocialManager

                    manager = SocialManager(self.context)
                    manager.register_builtins()
                    truth = platform_truth(manager.adapters)
                except Exception:  # noqa: BLE001 - board stands alone
                    truth = None
                text = render_board(store, truth=truth)
                # Presentation Phase 3 remainder: a leaderboard
                # Card framing the board's own lines verbatim.
                from ...social.chat.typography import card_for_text

                text = card_for_text(text, "leaderboard",
                                     title="Engage")
                from ...social.chat.tgbot_buttons import actionable, grid_layout
                buttons: list[tuple[str, str]] = []
                for idx in range(1, min(len(items), 10) + 1):
                    buttons.append((f"👁 {idx}", f"engage show {idx}"))
                    buttons.append(
                        (f"✍️ {idx}", f"engage reply {idx}"))
                    buttons.append(
                        (f"🙈 {idx}", f"engage ignore {idx}"))
                    buttons.append((f"✅ {idx}", f"engage done {idx}"))
                if buttons:
                    return actionable(text, grid_layout([buttons]))
                return text

            if verb in ("show", "reply", "ignore", "done"):
                if not rest:
                    return (f"usage: /engage {verb} <n> — the "
                            "number from /engage")
                token = rest.split()[0]
                probe = token[1:] if token.startswith("#") else token
                if not probe.isdigit():
                    return (f"usage: /engage {verb} <n> — the "
                            "number from /engage")
                idx = int(probe)
                if not 1 <= idx <= len(items):
                    if not items:
                        return ("💬 nothing is waiting on you — "
                                "/engage shows the board.")
                    return (f"no item {token} on the board — "
                            f"{len(items)} waiting; /engage lists "
                            "them.")
                item = items[idx - 1]
                if verb == "show":
                    if item["state"] == STATE_NEW:
                        store.set_state(item["id"], STATE_TRIAGED)
                        item = store.get(item["id"]) or item
                    # Presentation Phase 3 remainder: the item
                    # is a briefing Card framing its own lines.
                    from ...social.chat.typography import card_for_text

                    return card_for_text(render_item(item, idx),
                                         "briefing",
                                         title=f"Engagement #{idx}")
                if verb == "ignore":
                    store.set_state(item["id"], STATE_IGNORED)
                    author = item.get("author") or "that item"
                    return (f"ignored — {author} won't come back "
                            "to the board.")
                if verb == "done":
                    store.set_state(item["id"], STATE_DONE)
                    return ("done — marked as handled by you. It "
                            "leaves the board.")
                # reply: draft through the queue; the review flow
                # on /drafts owns every outward step from here.
                from ...social.manager import SocialManager

                manager = SocialManager(self.context)
                manager.register_builtins()
                result = draft_reply(
                    store, queue, item["id"],
                    llm_fn=brain_llm_fn(self.context),
                    adapters=manager.adapters)
                if not result.get("ok"):
                    return f"couldn't draft that reply: "\
                           f"{result.get('error') or 'unknown error'}"
                note = ("threads onto the original post"
                        if result["reply_native"] else
                        "posts as a standalone post — that "
                        "platform has no threaded reply")
                return (f"✍️ reply drafted ({result['drafter']} "
                        f"rung; {note}) — waiting on /drafts for "
                        f"your review:\n{result['text']}")
            return ("usage: /engage [list] | show <n> | reply <n> "
                    "| ignore <n> | done <n> — <n> is the number "
                    "from /engage")
        finally:
            queue.close()

    def _control_cases(self, tail: str) -> Any:
        """/cases — outcome stewardship, owner surface (doc 15 P6).

        /cases              — the board: cases needing attention
                              first (oldest first), closed cases,
                              then acknowledged ones quiet at the
                              tail. Numbers are case_board()'s —
                              the one ordering every surface shares
        /cases <n>          — one case in full, with its evidence
                              trail (who checked, from which source,
                              what the evidence established)
        /cases verify <n>   — re-check case <n> NOW: the steward's
                              real investigation cycle for that case,
                              through the delegation substrate — not
                              a shortcut around it
        /cases ack <n>      — mark case <n> seen/accepted: the ack
                              is recorded on the case and the sweep
                              stops re-running it while it is
                              unchanged; acknowledgement NEVER
                              resolves a case — only cited evidence
                              does (P4's resolve path, unchanged)

        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        Internal ids never print — ordinals and subjects only.
        """
        from ..delegation import DelegationStore
        from ..outcome_cases import OutcomeCaseStore, StaleCaseGeneration
        from ..outcome_steward import (
            OutcomeSteward,
            case_board,
            render_case_board,
            render_case_detail,
        )

        db = self.context.db
        store = OutcomeCaseStore(db)
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1].strip() if len(parts) > 1 else ""

        def resolve_ordinal(word: str):
            board = case_board(store)
            if not word.isdigit():
                return None, ("usage: /cases [list] | <n> | "
                              "verify <n> | ack <n> — <n> is the "
                              "number from /cases")
            n = int(word)
            if not 1 <= n <= len(board):
                return None, (f"case #{n} isn't on the board — "
                              f"{len(board)} case(s) listed")
            return board[n - 1], ""

        def detail(case) -> str:
            contract = None
            if case.contract_id:
                record = DelegationStore(db).get_contract(
                    case.contract_id)
                if record is not None:
                    contract = DelegationStore(db).summary(record)
            return render_case_detail(
                case, store.receipts(case.id), contract)

        if verb in ("list", ""):
            text = render_case_board(store)
            # Presentation Phase 3 remainder: a leaderboard
            # Card framing the board's own lines verbatim.
            from ...social.chat.typography import card_for_text

            text = card_for_text(text, "leaderboard", title="Cases")
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            from ..outcome_steward import ack_changed, ack_snapshot
            buttons: list[tuple[str, str]] = []
            for idx, case in enumerate(case_board(store)[:10], 1):
                buttons.append((f"🔍 {idx}", f"cases {idx}"))
                quiet = (ack_snapshot(case) is not None
                         and not ack_changed(case))
                if quiet:
                    continue
                if case.state in ("open", "investigating"):
                    buttons.append(
                        (f"🔄 Verify {idx}", f"cases verify {idx}"))
                buttons.append((f"👁 Ack {idx}", f"cases ack {idx}"))
            if buttons:
                return actionable(text, grid_layout([buttons]))
            return text
        if verb == "show" or verb.isdigit():
            case, err = resolve_ordinal(rest if verb == "show"
                                        else verb)
            if case is None:
                return err
            # Presentation Phase 3 remainder: the case is a
            # briefing Card framing the detail's own lines.
            from ...social.chat.typography import card_for_text

            return card_for_text(detail(case), "briefing",
                                 title=f"Case — {case.subject}")
        if verb == "verify":
            case, err = resolve_ordinal(rest)
            if case is None:
                return err
            if case.state in ("resolved", "closed-unknown"):
                head = (f"that case is already closed ({case.state}"
                        f"{', verdict ' + case.verdict if case.state == 'resolved' else ''})"
                        " — a closed-unknown case reopens on its own "
                        "when the work is seen again; nothing to "
                        "re-check by hand.")
                # Presentation Phase 3 remainder: the verdict
                # rides as the briefing Card's first paragraph,
                # the detail verbatim beneath it.
                from ...social.chat.typography import card_for_text

                return card_for_text(
                    head + "\n" + detail(case), "briefing",
                    title=f"Case — {case.subject}")
            try:
                result = OutcomeSteward(db).run_case(case.id)
            except StaleCaseGeneration:
                # Another run claimed the case first — the generation
                # fence did its job. The owner asked for a re-check
                # while the sweep (or another verify) is already on
                # the case; say so plainly instead of erroring, and
                # let the other run's verdict land on the case.
                from ...social.chat.typography import card_for_text

                return card_for_text(
                    "another run is already checking this case — "
                    "nothing to re-check by hand; the case stays open "
                    "and the other run's verdict lands on it.",
                    "briefing", title=f"Case — {case.subject}")
            outcome = result.get("outcome", "")
            if outcome == "resolved":
                head = (f"re-checked — resolved: "
                        f"{result.get('verdict', '')} on the cited "
                        "evidence")
            elif outcome == "closed-unknown":
                head = ("re-checked — the outcome is still honestly "
                        "unknown; the checks are recorded on the case")
            else:
                shown = outcome or "incomplete"
                head = (f"re-check ran — outcome: {shown}; the case "
                        "stays open")
            # Presentation Phase 3 remainder: the verdict rides
            # as the briefing Card's first paragraph, the detail
            # verbatim beneath it.
            from ...social.chat.typography import card_for_text

            return card_for_text(
                head + "\n" + detail(store.get(case.id)), "briefing",
                title=f"Case — {case.subject}")
        if verb == "ack":
            case, err = resolve_ordinal(rest)
            if case is None:
                return err
            before = (case.state, case.verdict)
            store.acknowledge(case.id, actor="owner")
            after = store.get(case.id)
            assert (after.state, after.verdict) == before
            return (f"acknowledged — {after.subject} recorded as "
                    f"seen ({after.state}). The sweep will leave it "
                    "quiet unless it changes; acknowledgement does "
                    "not resolve it.")
        return ("usage: /cases [list] | <n> | verify <n> | ack <n> "
                "— <n> is the number from /cases")

    def _runs_board(self) -> dict[str, Any]:
        """Compose the ticket board from the live stores (fix 5).

        Every input is one the projections were built to read: the
        durable records on the context db, the shared job registry
        (the projections' own default), this runtime's tool registry
        and CoreMind when present, the error system's incident
        journal at its production path, the live per-chat immune
        states, and the shared antibody store. A source that cannot
        be built degrades to the projection's own honesty (an
        unread source is NAMED by the coverage, never faked).
        """
        from ..ticket_board import board_rows

        db = self.context.db
        journal = None
        try:
            from ...core.incidents import IncidentJournal
            from ...immune.wiring import default_journal_path

            journal = IncidentJournal(
                path=str(default_journal_path(self.context)))
        except Exception:  # noqa: BLE001 - healing reads degrade named
            journal = None
        immune_states = None
        try:
            from ...immune import chat as _immune_chat

            immune_states = list(_immune_chat._STATES.values())
        except Exception:  # noqa: BLE001 - states stay unread, named
            immune_states = None
        # The healing projection reads an ITERABLE of antibody
        # stores: each live chat state's own store, plus the shared
        # organism store (usually the same object — deduped).
        antibody_stores: list[Any] = []
        seen_stores: set[int] = set()
        for state in immune_states or []:
            store = getattr(state, "store", None)
            if store is not None and id(store) not in seen_stores:
                seen_stores.add(id(store))
                antibody_stores.append(store)
        try:
            from ...immune.wiring import shared_antibody_store

            shared = shared_antibody_store()
            if id(shared) not in seen_stores:
                antibody_stores.append(shared)
        except Exception:  # noqa: BLE001 - store stays unread, named
            pass
        return board_rows(
            db,
            tool_registry=getattr(self, "tools", None),
            coremind=getattr(self, "mind", None),
            journal=journal, immune_states=immune_states,
            antibody_stores=antibody_stores)

    def _control_runs(self, tail: str) -> Any:
        """/runs — the live-work ticket board, owner surface
        (public-surface fix 5; doc 18 P2 + doc 20 P1 projections,
        composed by agents/ticket_board.py).

        /runs               — the board: every execution ticket
                              (delegations, missions, registry jobs,
                              browser runs, media jobs, computer
                              watches, mind queue)
                              and healing ticket (incidents, heals,
                              fever cases, antibodies, receipts,
                              chat state) over the live stores —
                              live work first, settled work after
        /runs <n>           — one ticket in full: every field the
                              projection computed, and every absent
                              field WITH its reason (the honesty
                              design — never papered over)
        /runs stop <n> [why] — stop ticket <n> through the ONE
                              cancellation facade (doc 18 P5): the
                              organ's native mechanism runs first
                              and a CancelReceipt is minted from its
                              answer. Healing tickets are not
                              stoppable work — they close through
                              the immune loop, and the surface says
                              so rather than inventing a cancel
        /runs coverage      — the projections' own field-coverage
                              rollup: what the records can and
                              cannot say, per field and source

        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        Internal ids never print — board ordinals only.
        """
        from ...core.cancellation import cancel_with_receipt
        from ..ticket_board import (
            render_board,
            render_coverage,
            render_ticket,
        )

        db = self.context.db
        board = self._runs_board()
        rows = board["rows"]
        parts = (tail or "").split(None, 1)
        verb = parts[0].lower() if parts else "list"
        rest = parts[1].strip() if len(parts) > 1 else ""

        def resolve_ordinal(word: str):
            if not word.isdigit():
                return None, ("usage: /runs [list] | <n> | stop <n> "
                              "[reason] | coverage — <n> is the "
                              "number from /runs")
            n = int(word)
            if not 1 <= n <= len(rows):
                return None, (f"ticket #{n} isn't on the board — "
                              f"{len(rows)} ticket(s) listed")
            return rows[n - 1], ""

        if verb in ("list", ""):
            text = render_board(board)
            # Presentation Phase 3 remainder: a leaderboard
            # Card framing the board's own lines verbatim —
            # including the empty board, whose head still
            # frames a message.
            from ...social.chat.typography import card_for_text

            text = card_for_text(text, "leaderboard", title="Runs")
            if not rows:
                return text
            from ...social.chat.tgbot_buttons import actionable, grid_layout
            buttons: list[tuple[str, str]] = [
                ("📊 Coverage", "runs coverage")]
            for row in [r for r in rows if r["live"]][:10]:
                buttons.append(
                    (f"🔍 #{row['ordinal']}", f"runs {row['ordinal']}"))
                if row["family"] == "run":
                    buttons.append(
                        (f"⛔ Stop #{row['ordinal']}",
                         f"runs stop {row['ordinal']}"))
            return actionable(text, grid_layout([buttons]))
        if verb == "coverage":
            # Presentation Phase 3 remainder: the coverage
            # view is a briefing Card framing its own lines.
            from ...social.chat.typography import card_for_text

            return card_for_text(render_coverage(board), "briefing",
                                 title="Runs coverage")
        if verb == "show" or verb.isdigit():
            row, err = resolve_ordinal(rest if verb == "show" else verb)
            if row is None:
                return err
            # Presentation Phase 3 remainder: the ticket is a
            # briefing Card framing its own lines verbatim.
            from ...social.chat.typography import card_for_text

            return card_for_text(render_ticket(row), "briefing",
                                 title=f"Ticket #{row['ordinal']}")
        if verb == "stop":
            sub = rest.split(None, 1)
            row, err = resolve_ordinal(sub[0] if sub else "")
            if row is None:
                return err
            if row["family"] != "run":
                return (f"{row['label']} is a healing ticket — "
                        "incidents and cases aren't stoppable work; "
                        "they close through the immune loop "
                        "(see /immune). Nothing was cancelled.")
            reason = sub[1].strip() if len(sub) > 1 else ""
            browser_manager = None
            jobs_fn = getattr(self, "_browser_run_jobs", None)
            if jobs_fn is not None:
                try:
                    browser_manager = jobs_fn()
                except Exception:  # noqa: BLE001 - facade answers honestly
                    browser_manager = None
            media_manager = None
            try:
                from ...media_edit.jobs import get_manager

                media_manager = get_manager(db)
            except Exception:  # noqa: BLE001 - facade answers honestly
                media_manager = None
            watch_manager = None
            watch_fn = getattr(self, "_computer_watch_manager", None)
            if watch_fn is not None:
                try:
                    watch_manager = watch_fn()
                except Exception:  # noqa: BLE001 - facade answers honestly
                    watch_manager = None
            from ...core.jobs import shared_registry
            from ...missions import MissionStore
            from ..delegation import DelegationStore

            try:
                result = cancel_with_receipt(
                    db, row["ref"], requested_by="owner",
                    reason=reason or "stopped from /runs",
                    delegation=DelegationStore(db),
                    missions=MissionStore(db),
                    registry=shared_registry(),
                    browser_manager=browser_manager,
                    media_manager=media_manager,
                    coremind=getattr(self, "mind", None),
                    watch_manager=watch_manager)
            except Exception as exc:  # noqa: BLE001 - the facade
                # receipts a classifiable organ refusal and then
                # re-raises the organ's own exception unchanged
                # (its doctrine) — the surface renders the organ's
                # words; the receipt, when one was minted, is
                # already durable and rides the ticket.
                return (f"{row['label']}: the organ answered the "
                        f"stop in its own words: {exc} — where the "
                        "refusal could be classified, its receipt "
                        "is on the ticket.")
            return _render_runs_stop(row, result)
        return ("usage: /runs [list] | <n> | stop <n> [reason] | "
                "coverage — <n> is the number from /runs")

    # ── world model: /worldmodel ─────────────────────────────────────
    def _control_worldmodel(self, tail: str) -> Any:
        """/worldmodel — the world model board, owner surface (the
        readers pass, 2026-11-10): the provenance-tagged, versioned
        facts the system holds about its codebase, runtime and work
        state (agents/worldmodel.py, Doc 5 §4), fed at the plan
        seam as work settles and read here from the model's own
        persistent board.  (The bare name /world belongs to the
        town game; this board takes /worldmodel.)

        /worldmodel          — the whole map: per-area facts with
                          their kind, source, version and age; a
                          fact unrefreshed for a day reads (stale);
                          an area with no facts does not appear —
                          an absence of record is never rendered as
                          a claim about the world
        /worldmodel <topic>  — every fact under one key prefix, in
                          full, with its version history depth

        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        Internal ids never print — work facts render by the goal
        and step their values carry."""
        from ..world_board import render_topic, render_world
        from ..worldmodel import default_world

        world = default_world(self.context)
        topic = (tail or "").strip()
        if topic:
            # Presentation Phase 3 remainder: the topic is a
            # briefing Card framing the view's own lines.
            from ...social.chat.typography import card_for_text

            return card_for_text(render_topic(world, topic),
                                 "briefing",
                                 title=f"World model — {topic}")
        text = render_world(world)
        # Presentation Phase 3 remainder: a leaderboard Card
        # framing the board's own lines verbatim — including
        # the empty board, whose head still frames a message.
        from ...social.chat.typography import card_for_text

        text = card_for_text(text, "leaderboard",
                             title="World model")
        facts = world.facts()
        if not facts:
            return text
        # One drill-down button per area the board itself shows —
        # the same grouping render_world derives (key prefix, or
        # "general"). The topic view is the board's only operation;
        # an area whose name cannot fit the callback budget stays
        # reachable by typing, never shipped broken.
        areas = sorted({fact.key.split(":", 1)[0] if ":" in fact.key
                        else "general" for fact in facts})
        from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
        buttons: list[tuple[str, str]] = []
        for area in areas:
            payload = f"worldmodel {area}"
            try:
                check_callback_data(payload)
            except ValueError:
                continue
            buttons.append((f"🌍 {area}", payload))
        if not buttons:
            return text
        return actionable(text, grid_layout([buttons]))

    # ── craft cooperative: /craft ────────────────────────────────────
    def _craft_stores(self) -> tuple[Any, Any]:
        """The craft surface's stores: the filebook library and
        the competence-grant store, at their shipped default
        homes. Built per call, so a pack or grant recorded since
        the last call is read fresh (tests inject seeded ones)."""
        from ...craft.temporary import CompetenceGrantStore
        from ...skills.filebook import FileSkillLibrary

        library = getattr(self, "_craft_library", None)
        if library is None:
            library = FileSkillLibrary()
        grants = getattr(self, "_craft_grants", None)
        if grants is None:
            grants = CompetenceGrantStore()
        return library, grants

    def _control_craft(self, tail: str) -> Any:
        """/craft — the craft cooperative board (docs 22+23, the
        chat surface over the shipped craft machinery).

        /craft                — the board: every known domain with
                                the capability level its records
                                DERIVE (levels are computed at read
                                from packs, contracts and receipts
                                — never assigned, never read from a
                                stored token), the facts that earn
                                it, pack states, open items, and
                                absences named in words (a domain
                                known only to the taxonomy seed
                                reads greenfield)
        /craft coverage       — the full measured coverage detail
                                behind the board
        /craft intake <goal>  — a READ-ONLY hire preview: the plan
                                the composer assembles for the goal
                                (the pipeline pattern, or a leading
                                preset name: "intake studio …"),
                                its decomposition, its team (role
                                contracts), the shipped
                                consequential rule's verdict per
                                step IN THE SEAM'S OWN WORDS, risks
                                and cost. It opens nothing, settles
                                nothing and runs nothing — execution
                                stays with the surfaces that run work
        /craft status <field> — one field's capability claim, read
                                from records now: carried by a live
                                pack, carried temporarily by a
                                recorded grant (its expiry and the
                                benchmark it cites named), or unmade
                                with the reason

        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        Internal ids never print — domains, packs and ordinals
        only. Every render is the craft machinery's own; this
        handler composes the stores and routes the verbs, nothing
        more.
        """
        from ...craft import (
            capability_status,
            coverage_report,
            render_board,
            render_capability_status,
            render_coverage,
        )

        text = (tail or "").strip()
        parts = text.split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        library, grants = self._craft_stores()
        db = getattr(self.context, "db", None)
        if verb in ("", "board", "list"):
            report = coverage_report(db, library=library,
                                     grants=grants)
            text = render_board(report)
            # Presentation Phase 3 remainder: a leaderboard
            # Card framing the board's own lines verbatim —
            # including the empty board, whose head still
            # frames a message.
            from ...social.chat.typography import card_for_text

            text = card_for_text(text, "leaderboard", title="Craft")
            if not report.domains:
                return text
            from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
            buttons: list[tuple[str, str]] = [
                ("📊 Coverage", "craft coverage")]
            for row in report.domains[:15]:
                payload = f"craft status {row.domain}"
                try:
                    check_callback_data(payload)
                except ValueError:
                    continue
                buttons.append((f"🔧 {row.title[:18]}", payload))
            return actionable(text, grid_layout([buttons]))
        if verb == "coverage":
            # Presentation Phase 3 remainder: the coverage
            # view is a briefing Card framing its own lines.
            from ...social.chat.typography import card_for_text

            return card_for_text(render_coverage(coverage_report(
                db, library=library, grants=grants)), "briefing",
                title="Craft coverage")
        if verb == "status":
            if not rest:
                return ("usage: /craft status <field> — one "
                        "field's capability claim, read from its "
                        "records: a live pack, a temporary grant, "
                        "or unmade with the reason named")
            # Presentation Phase 3 remainder: the capability
            # claim is a briefing Card framing its own lines.
            from ...social.chat.typography import card_for_text

            return card_for_text(render_capability_status(
                capability_status(library, rest, grants=grants)),
                "briefing", title=f"Craft — {rest}")
        if verb == "intake":
            if not rest:
                return ("usage: /craft intake <goal> — a "
                        "read-only preview of the plan the "
                        "composer assembles for the goal: its "
                        "steps, its team, the gate's verdict per "
                        "step, risks and cost. Nothing is opened "
                        "or run")
            return self._craft_intake(rest, library=library,
                                      grants=grants)
        if verb == "run":
            if not rest:
                return ("usage: /craft run <goal> — compose the "
                        "plan, create a real mission, and open "
                        "the plan's contracts through the "
                        "delegation seam onto that mission; the "
                        "mission runner then executes it")
            return self._craft_run(rest, library=library, grants=grants)
        return (f"unknown /craft verb {verb!r} — usage: /craft "
                "[board] | coverage | intake <goal> | run <goal> | "
                "status <field>")

    def _control_webgame(self, tail: str) -> Any:
        """``/webgame`` — autonomous web-game farming (Life Sim default).

        The same verbs as the ``webgame`` brain tool and ``nm webgame``,
        over the same runner state.  ``/game`` stays the social games
        engine — this organ never shared that verb.
        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        """
        from types import SimpleNamespace

        from ...webgames import handle_game

        # Wave 221: delegate to webgame_query, whose home seam
        # is context > NM_HOME > ~/.nomorals — never the cwd
        # the old "." fallback farmed from.  The runtime keeps
        # settings beside the context, so hand both over.
        context = SimpleNamespace(
            settings=getattr(self, "settings", None) or getattr(
                self.context, "settings", None),
            home=getattr(self.context, "home", None))
        text = handle_game(
            tail if isinstance(tail, str) and tail.strip()
            else "status", context)
        verb = tail.split(None, 1)[0].lower() \
            if isinstance(tail, str) and tail.split() else "status"
        if verb in ("help", "?"):
            return text
        from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
        from ...social.chat.typography import card_for_text

        text = card_for_text(text, "briefing", title="Webgame")
        buttons: list[tuple[str, str]] = []
        for label, payload in (
                ("▶️ Start", "webgame start"),
                ("⏹ Stop", "webgame stop"),
                ("📊 Status", "webgame status"),
                ("🌐 Provision", "webgame provision")):
            try:
                check_callback_data(payload)
            except ValueError:
                continue
            buttons.append((label, payload))
        if not buttons:
            return text
        return actionable(text, grid_layout([buttons]))

    def _control_build(self, tail: str) -> Any:
        """``/build`` — the scaffold-template pipeline in chat.

        Same organ as CLI ``nm build`` and the ``build_project``
        brain tool (``/apps`` is the ten-stack generator; this is
        the template pipeline).  ``verify`` runs the full lifecycle
        and takes minutes on a first run — the reply says so up
        front.  Delivery to a chat needs a gateway, so chat stops
        at the local archive and reports its path.
        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        """
        from pathlib import Path

        # Library import (slice 115): the template pipeline lives in
        # the pinned library half of builders/ (scaffold/verify at
        # L4), not the L7 package — import the submodules directly.
        # Do not "fix" this back to `from ...builders import ...`:
        # the package is L7 and this runtime surface is L5.
        from ...builders.scaffold import KINDS, describe, scaffold
        from ...builders.verify import build_and_verify
        from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
        from ...social.chat.typography import card_for_text

        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "kinds"
        rest = parts[1:]
        try:
            home = Path(str(self.settings.home_path))
        except Exception:  # noqa: BLE001 — fall back to cwd
            home = Path(".")
        dest = home / "builds"

        def _buttons(*pairs: tuple[str, str]) -> Any:
            buttons: list[tuple[str, str]] = []
            for label, payload in pairs:
                try:
                    check_callback_data(payload)
                except ValueError:
                    continue
                buttons.append((label, payload))
            return buttons

        if verb in ("help", "?"):
            return ("/build — scaffold + verify a template project\n"
                    "  /build kinds — list template kinds\n"
                    "  /build describe <kind> — one template's files\n"
                    "  /build scaffold <kind> <name> — render it\n"
                    "  /build verify <kind> <name> — full lifecycle "
                    "(install, tests, serve+smoke, export)")
        if verb == "kinds":
            text = "template kinds:\n" + "\n".join(f"  {k}" for k in KINDS)
            text = card_for_text(text, "briefing", title="Build kinds")
            buttons = _buttons(*[(f"🔧 {k}", f"build describe {k}")
                                 for k in KINDS])
            if not buttons:
                return text
            return actionable(text, grid_layout([buttons]))
        if verb == "describe":
            if not rest:
                return "usage: /build describe <kind>"
            try:
                info = describe(rest[0])
            except Exception as exc:  # noqa: BLE001 - unknown kind
                return str(exc)
            text = (f"{info.title} ({info.kind})\n{info.description}\n"
                    "files:\n" + "\n".join(f"  {f}" for f in info.files))
            text = card_for_text(text, "briefing",
                                 title=f"Build — {info.kind}")
            buttons = _buttons((f"🏗 Scaffold {info.kind}",
                                f"build scaffold {info.kind} myapp"))
            if not buttons:
                return text
            return actionable(text, grid_layout([buttons]))
        if verb in ("scaffold", "verify"):
            if len(rest) < 2:
                return (f"usage: /build {verb} <kind> <name> — "
                        "e.g. /build scaffold webapp myapp")
            kind, name = rest[0], rest[1]
            if verb == "scaffold":
                try:
                    result = scaffold(kind, name, dest)
                except Exception as exc:  # noqa: BLE001 - reported
                    return str(exc)
                text = (f"scaffolded {kind}/{name} → "
                        f"{result.project_dir}\n"
                        f"{len(result.files)} files"
                        + (f"\ntest: {' '.join(result.test_cmd)}"
                           if result.test_cmd else ""))
                return card_for_text(text, "briefing", title="Build")
            try:
                # (slice 37) verify runs as a background chat job; the
                # job sees the stage and stops before the run on cancel.
                from ...core.jobs import job_hooks

                note, cancelled = job_hooks()
                if cancelled():
                    return "🛑 stopped — build verify not started."
                note(f"build: verifying {kind}/{name}…")
                report = build_and_verify(kind, name, dest)
            except Exception as exc:  # noqa: BLE001 - reported
                return str(exc)
            return card_for_text(report.summary(), "briefing",
                                 title=f"Build — {kind}/{name}")
        return (f"unknown /build verb {verb!r} — usage: /build "
                "[kinds] | describe <kind> | scaffold <kind> <name> | "
                "verify <kind> <name>")

    # ── translation glossaries: /glossary ───────────────────────────
    def _glossary_store(self) -> Any:
        """The shipped glossary store, built the way the
        translator's ticket path builds it (context db, else the
        JSON document under <home>/translate/).  Built per call so
        an edit is read fresh; tests inject a seeded store."""
        store = getattr(self, "_glossary_store_instance", None)
        if store is not None:
            return store
        import os

        from ...llm.glossary import GlossaryStore

        db = getattr(self.context, "db", None)
        settings = getattr(self.context, "settings", None)
        home = (getattr(settings, "home", "")
                or os.path.expanduser("~/.nomorals"))
        return GlossaryStore(db, home)

    def _control_glossary(self, tail: str) -> Any:
        """/glossary — the translation glossary board (docs 19+21
        T2's management surface over the shipped store).

        /glossary             — the board: every glossary in the
                                store, its entry count per scope
                                (owner / domain / global — an empty
                                scope is named empty), and where the
                                entries live
        /glossary list [glossary] [scope]
                              — the entries themselves, term →
                                translation, grouped by glossary and
                                scope; a lone scope name lists that
                                scope across every glossary
        /glossary set <glossary> <scope> <term> = <translation>
                              — add or replace one entry through
                                the store's own write path
        /glossary del <glossary> [scope] <term>
                              — remove one entry through the store;
                                an absent term answers in words

        The store's own model, exactly: a glossary is a named set
        (the translator enforces the one a ticket names); inside
        it, a term sits at one scope, and when two rows name the
        same term for a pair the owner scope beats domain beats
        global.  Entries the surface writes apply to any language
        pair.  Every mutation goes through the store — no parallel
        file, no cache edits — and its reply names what changed,
        including the honest consequence of an edit: the glossary's
        fingerprint changes, so translations cached under the old
        fingerprint stop matching and are translated fresh.

        Owner-only via CONTROL_COMMANDS (never PUBLIC_COMMANDS).
        Glossary entries are terms, not ids — nothing internal
        prints.
        """
        store = self._glossary_store()
        text = (tail or "").strip()
        parts = text.split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        usage = ("usage: /glossary [list [glossary] [scope]] | "
                 "set <glossary> <scope> <term> = <translation> | "
                 "del <glossary> [scope] <term> — scope is one of "
                 "owner, domain, global")
        if verb in ("", "board"):
            text = self._glossary_board(store)
            # Presentation Phase 3 remainder: a leaderboard
            # Card framing the board's own lines verbatim
            # (_glossary_board is the shared builder; the wrap
            # stays at this call site).
            from ...social.chat.typography import card_for_text

            text = card_for_text(text, "leaderboard",
                                 title="Translation glossaries")
            from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
            buttons: list[tuple[str, str]] = []
            for gid in store.glossary_ids():
                payload = f"glossary list {gid}"
                try:
                    check_callback_data(payload)
                except ValueError:
                    continue
                buttons.append((f"📖 {gid}", payload))
            if buttons:
                return actionable(text, grid_layout([buttons]))
            return text
        if verb == "list":
            return self._glossary_list(store, rest)
        if verb == "set":
            return self._glossary_set(store, rest)
        if verb == "del":
            return self._glossary_del(store, rest)
        return f"unknown /glossary verb {verb!r} — {usage}"

    def _glossary_board(self, store: Any) -> str:
        from ...llm.glossary import SCOPES

        lines = ["📖 Translation glossaries",
                 f"entries live in {store.describe_storage()}."]
        ids = store.glossary_ids()
        if not ids:
            lines.append(
                "no glossaries yet — the store is empty. Add the "
                "first entry with /glossary set <glossary> <scope> "
                "<term> = <translation>.")
            return "\n".join(lines)
        total = 0
        for gid in ids:
            rows = store.entries(gid)
            total += len(rows)
            counts = {scope: 0 for scope in SCOPES}
            for row in rows:
                counts[row.scope] = counts.get(row.scope, 0) + 1
            per_scope = " · ".join(
                f"{scope}: {counts[scope]}"
                + (" (empty)" if counts[scope] == 0 else "")
                for scope in ("owner", "domain", "global"))
            noun = "entry" if len(rows) == 1 else "entries"
            lines.append(f"\n{gid} — {len(rows)} {noun}\n  {per_scope}")
        lines.append(
            f"\n{len(ids)} "
            + ("glossary" if len(ids) == 1 else "glossaries")
            + f" · {total} "
            + ("entry" if total == 1 else "entries")
            + " in all. /glossary list shows every entry.")
        return "\n".join(lines)

    def _glossary_list(self, store: Any, rest: str) -> Any:
        from ...llm.glossary import SCOPES

        want_glossary = ""
        want_scope = ""
        for token in rest.split():
            if token.lower() in SCOPES and not want_scope:
                want_scope = token.lower()
            elif not want_glossary:
                want_glossary = token
            else:
                return ("usage: /glossary list [glossary] [scope] "
                        "— at most one glossary name and one scope")
        ids = store.glossary_ids()
        if want_glossary and want_glossary not in ids:
            known = ", ".join(ids) if ids else "none yet"
            return (f"no glossary named {want_glossary!r} — the "
                    f"store holds: {known}")
        groups: list[tuple[str, str, list[Any]]] = []
        for gid in ids:
            if want_glossary and gid != want_glossary:
                continue
            rows = store.entries(gid)
            for scope in ("owner", "domain", "global"):
                if want_scope and scope != want_scope:
                    continue
                scoped = [r for r in rows if r.scope == scope]
                if scoped:
                    groups.append((gid, scope, scoped))
        if not groups:
            if want_scope and want_glossary:
                return (f"the {want_glossary} glossary has no "
                        f"entries at {want_scope} scope — that "
                        "scope is empty.")
            if want_scope:
                return (f"no entries at {want_scope} scope in any "
                        "glossary — that scope is empty.")
            if want_glossary:
                return (f"the {want_glossary} glossary holds no "
                        "entries yet.")
            return ("no glossary entries yet — the store is empty. "
                    "Add one with /glossary set <glossary> <scope> "
                    "<term> = <translation>.")
        lines = ["📖 Glossary entries"]
        for gid, scope, rows in groups:
            lines.append(f"\n{gid} · {scope} scope")
            for row in rows:
                pair = ""
                if row.source_lang or row.target_lang:
                    pair = (f"  ({row.source_lang or 'any'}→"
                            f"{row.target_lang or 'any'})")
                lines.append(
                    f"  {row.source_term} → {row.target_term}{pair}")
        # One Del button per entry the del verb can actually
        # remove: any-pair rows only (the verb removes the
        # any-pair entry; pair-specific rows answer in words and
        # get no button), payload carrying glossary + scope +
        # term, budget-checked — an over-budget term stays
        # reachable by typing, never shipped broken.
        from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
        buttons: list[tuple[str, str]] = []
        for gid, scope, rows in groups:
            for row in rows:
                if row.source_lang or row.target_lang:
                    continue
                payload = (f"glossary del {gid} {scope} "
                           f"{row.source_term}")
                try:
                    check_callback_data(payload)
                except ValueError:
                    continue
                buttons.append(
                    (f"🗑 {row.source_term[:16]}", payload))
                if len(buttons) >= 12:
                    break
            if len(buttons) >= 12:
                break
        text = "\n".join(lines)
        # Presentation Phase 3 remainder: a leaderboard Card
        # framing the list's own lines verbatim.  The empty
        # answers above stay plain honest lines — no list
        # exists to frame.
        from ...social.chat.typography import card_for_text

        text = card_for_text(text, "leaderboard",
                             title="Glossary entries")
        if not buttons:
            return text
        return actionable(text, grid_layout([buttons]))

    def _glossary_set(self, store: Any, rest: str) -> str:
        from ...llm.glossary import SCOPES

        left, sep, target = rest.partition("=")
        target = target.strip()
        tokens = left.split()
        if not sep or len(tokens) < 3 or not target:
            return ("usage: /glossary set <glossary> <scope> "
                    "<term> = <translation> — for example: "
                    "/glossary set legal owner bank = Banco "
                    "Central")
        gid, scope = tokens[0], tokens[1].lower()
        term = " ".join(tokens[2:])
        if scope not in SCOPES:
            return (f"{tokens[1]!r} is not a glossary scope — the "
                    "scopes are owner, domain and global (when two "
                    "rows name the same term, owner beats domain "
                    "beats global). Nothing was written.")
        before = store.fingerprint(gid, "", "")
        old = next((r for r in store.entries(gid)
                    if r.source_term == term
                    and not r.source_lang and not r.target_lang),
                   None)
        if not store.put_term(gid, term, target, scope=scope):
            return (f"the glossary store did not save {term!r} — "
                    "nothing was written and nothing changed.")
        changed = store.fingerprint(gid, "", "") != before
        if old is not None:
            head = (f"replaced in the {gid} glossary ({scope} "
                    f"scope): {term} → {target} (was "
                    f"{old.target_term}, at {old.scope} scope)")
        else:
            head = (f"set in the {gid} glossary ({scope} scope): "
                    f"{term} → {target}")
        tail_note = (
            " The glossary's fingerprint changed with this edit, "
            "so translations cached under the old fingerprint stop "
            "matching and will be translated fresh."
            if changed else
            " The resolved terms are unchanged, so cached "
            "translations still match.")
        return head + "." + tail_note

    def _glossary_del(self, store: Any, rest: str) -> str:
        from ...llm.glossary import SCOPES

        tokens = rest.split()
        if len(tokens) < 2:
            return ("usage: /glossary del <glossary> [scope] "
                    "<term> — for example: /glossary del legal "
                    "owner bank")
        gid = tokens[0]
        scope = ""
        if tokens[1].lower() in SCOPES:
            scope = tokens[1].lower()
            term_tokens = tokens[2:]
        else:
            term_tokens = tokens[1:]
        if not term_tokens:
            return ("usage: /glossary del <glossary> [scope] "
                    "<term> — name the term to remove")
        term = " ".join(term_tokens)
        rows = [r for r in store.entries(gid)
                if r.source_term == term]
        if not rows:
            return (f"there is no {term!r} in the {gid} glossary "
                    "— nothing was removed.")
        if scope and not any(r.scope == scope for r in rows):
            present = ", ".join(sorted({r.scope for r in rows}))
            return (f"{term!r} is in the {gid} glossary at "
                    f"{present} scope, not {scope} — nothing was "
                    "removed.")
        any_pair = [r for r in rows
                    if not r.source_lang and not r.target_lang]
        if not any_pair:
            pairs = ", ".join(sorted(
                f"{r.source_lang or 'any'}→{r.target_lang or 'any'}"
                for r in rows))
            return (f"{term!r} in the {gid} glossary exists only "
                    f"for specific language pairs ({pairs}) — "
                    "/glossary del removes the any-pair entry, so "
                    "nothing was removed.")
        if scope and not any(r.scope == scope for r in any_pair):
            present = ", ".join(sorted({r.scope for r in any_pair}))
            return (f"the any-pair entry for {term!r} in the "
                    f"{gid} glossary sits at {present} scope, not "
                    f"{scope} — nothing was removed.")
        before = store.fingerprint(gid, "", "")
        removed = any_pair[0]
        if not store.remove_term(gid, removed.source_term):
            return (f"the glossary store did not remove {term!r} "
                    "— nothing changed.")
        changed = store.fingerprint(gid, "", "") != before
        head = (f"removed from the {gid} glossary "
                f"({removed.scope} scope): {removed.source_term} "
                f"→ {removed.target_term} is gone")
        tail_note = (
            " The glossary's fingerprint changed with this "
            "removal, so translations cached under the old "
            "fingerprint stop matching and will be translated "
            "fresh."
            if changed else
            " The resolved terms are unchanged, so cached "
            "translations still match.")
        return head + "." + tail_note

    def _craft_run(self, goal_text: str, *, library: Any,
                   grants: Any) -> str:
        """``/craft run <goal>`` — the execution path.

        Compose the plan, create a real mission, open the plan's
        contracts through the delegation seam onto that mission.
        The mission runner executes it from there; this handler
        opens contracts and reports them, it runs no handler itself.
        A goal or pack that refuses composes nothing and opens
        nothing — the refusal is the answer, in its own words.
        """
        from ...craft.run import CraftRunError, run_goal
        from ...social.chat.tgbot_buttons import actionable, check_callback_data, grid_layout
        from ...social.chat.typography import card_for_text

        db = getattr(self.context, "db", None)
        try:
            result = run_goal(goal_text, db=db, library=library,
                              grants=grants)
        except CraftRunError as exc:
            return str(exc)
        opening = result["opening"]
        lines = [f"mission {result['mission_id']} — {result['goal']} "
                 f"(preset {result['preset']})"]
        for row in opening["contracted"]:
            lines.append(f"contracted: {row['step']} "
                         f"[{row['contract_id']}]")
        for row in opening["skipped"]:
            lines.append(f"skipped: {row['step']} — {row['reason']}")
        for row in opening["refused"]:
            lines.append(f"refused: {row['step']} — {row['reason']}")
        lines.append("the mission runner executes the contracted "
                     "steps; a mission with open contracts cannot "
                     "complete until every contract is terminal.")
        lines.append(f"run it: {result['next']}")
        text = card_for_text("\n".join(lines), "briefing",
                             title="Craft run")
        buttons: list[tuple[str, str]] = []
        for label, payload in (
                ("🚀 Resume mission", result["next"][1:]),
                ("🔧 Craft board", "craft board")):
            try:
                check_callback_data(payload)
            except ValueError:
                continue
            buttons.append((label, payload))
        if not buttons:
            return text
        return actionable(text, grid_layout([buttons]))

    def _craft_intake(self, goal_text: str, *, library: Any,
                      grants: Any) -> str:
        """Compose (never open) the intake preview for one goal.

        The domain is read off the goal's own words against the
        coverage board's domains; a pack recorded for that domain
        governs the composition and must validate — the composer
        refuses in the schema's own words, carried verbatim. The
        preview composes and renders only: no contract is opened,
        nothing settles, no handler runs."""
        import re as _re

        from ...craft import (
            ComposerError,
            compose_plan,
            coverage_report,
            preset_names,
            render_intake,
        )
        from ...skills.packs import load_pack, pack_docs

        def _slug(value: str) -> str:
            return _re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")

        goal = goal_text.strip()
        preset = "pipeline"
        head, sep, tail = goal.partition(" ")
        if sep and head.rstrip(":").lower() in preset_names():
            preset = head.rstrip(":").lower()
            goal = tail.strip()
        db = getattr(self.context, "db", None)
        report = coverage_report(db, library=library, grants=grants)
        tokens = set(_re.findall(r"[a-z0-9]+", goal.lower()))
        row = None
        for candidate in report.domains:
            names = set(candidate.domain.split("-"))
            names |= {w for w in _re.findall(
                r"[a-z0-9]+", candidate.title.lower())
                if len(w) >= 4}
            if names & tokens:
                row = candidate
                break
        pack = None
        if row is not None:
            for doc in pack_docs(library):
                if _slug(str(doc.domain or "")) == row.domain:
                    pack = load_pack(library, doc.id)
                    break
        try:
            plan = compose_plan(
                goal, preset=preset, pack=pack,
                domain=row.domain if row is not None else "")
        except ComposerError as exc:
            # A refusal stays a plain line — it is not a board.
            return str(exc)
        text = render_intake(plan, row, pack=pack)
        text = (text + "\npreview only — this composed the plan "
                "and read the gate's verdicts; it opened no "
                "contract, settled nothing and ran nothing. "
                "Execution stays with the surfaces that run work "
                "(/mission, /delegate).")
        # Presentation Phase 3 remainder: the intake preview
        # is a briefing Card framing its own lines verbatim.
        from ...social.chat.typography import card_for_text

        return card_for_text(text, "briefing",
                             title="Craft intake")

    def _desk_bundle_hook(self) -> Any:
        """The gateway's inbound-artifact hook (WS3 P7): when a
        file Devon just stored is a GoldenSwing desk bundle, land
        its one draft.  Recognition rides the bundle contract
        inside agents/desk_drafts — this builder only wires the
        live stores.  None when there is no context db (no
        contracts, no landing)."""
        db = getattr(self.context, "db", None)
        if db is None:
            return None

        def _hook(art: Any, data: bytes) -> Any:
            from ..desk_drafts import land_desk_draft

            store = self._artifact_store()
            if store is None:
                return None
            queue = self._draft_queue()
            try:
                result = land_desk_draft(
                    db, queue, store, data, source="chat_inbound")
                # Focus 4: a desk bundle that CLAIMED the kind but
                # failed verification is an external GoldenSwing
                # failure — it banners through the supervisor
                # instead of only landing in a log line.  A
                # non-desk bundle or a good landing reports
                # nothing; reporting never breaks the landing.
                if isinstance(result, dict) and result.get("error"):
                    try:
                        from ..goldenswing_watch import report_desk_bundle_failure

                        sup = None
                        extras = getattr(self.context, "extras", None)
                        if isinstance(extras, dict):
                            sup = extras.get("goldenswing_supervisor")
                        report_desk_bundle_failure(sup, result)
                    except Exception:  # noqa: BLE001 - reporting is optional
                        _log.warning(
                            "goldenswing desk-bundle failure not "
                            "reported", exc_info=True)
                return result
            finally:
                queue.close()

        return _hook

    def _calendar_piece_label(self, member: dict, *, queue: Any,
                              shorts: list, db: Any) -> str:
        """One member of a series, named by what it IS — never by
        its internal id. A piece that no longer exists is named
        honestly as gone."""
        kind, ref = member["kind"], member["ref"]
        if kind == "draft":
            draft = queue.get(ref)
            if draft is None:
                return "📝 draft — gone"
            preview = " ".join(draft.content.split())[:60]
            return f"📝 draft [{draft.status}] — {preview}"
        if kind == "short":
            for p in shorts:
                if p.id == ref:
                    return f"🎬 short [{p.status}] — {p.topic}"
            return "🎬 short — gone"
        if kind == "post":
            rows = db.query(
                "SELECT platform, content, status FROM social_posts"
                " WHERE id = ?", (ref,))
            if not rows:
                return "📤 post — gone"
            r = rows[0]
            preview = " ".join(str(r["content"]).split())[:60]
            return f"📤 {r['platform']} [{r['status']}] — {preview}"
        return f"{kind} — gone"

    # ── api connectors: /api ─────────────────────────────────────────────────
    def _control_api(self, tail: str) -> str:
        parts = (tail or "").split(None, 1)
        if not parts or parts[0].lower() == "list":
            outcome = self.context.tools.call("api_list")
            if not outcome.ok:
                return f"api failed: {getattr(outcome.error, 'message', outcome.error)}"
            lines = ["API connectors:"]
            for conn in outcome.value["connectors"]:
                params = ", ".join(conn["params"]) or "no params"
                lines.append(f"  {conn['name']} — {conn['description'][:70]}\n      params: {params[:120]}")
            return "\n".join(lines)[:4000]
        name = parts[0].strip()
        params = parts[1].strip() if len(parts) > 1 else ""
        outcome = self.context.tools.call("api_call", connector=name, params=params)
        if not outcome.ok:
            return f"api failed: {getattr(outcome.error, 'message', outcome.error)}"
        from ...social.chat.present import canonical_text
        from ..job_reports import tool_result_doc

        return canonical_text(tool_result_doc(name, outcome.value))

    # ── connector management: /connectors ────────────────────────────────
    def _connectors_vault(self) -> Any:
        """The encrypted vault for chat-side connector management.

        Same vault `nm connectors` uses.  Opens with ANY owner
        credential — the power key (partner.owner_key), a presented
        owner seal passphrase, or the legacy NM_VAULT_PASSPHRASE —
        via :func:`nomorals.accounts.vault.open_vault`.  Raises a
        plain, actionable message (naming every source checked) when
        no credential can open it.
        """
        from ...accounts.vault import VaultLockedError, open_vault

        db = getattr(self.context, "db", None)
        if db is None:
            raise _ConnectorsChatError(
                "no database is attached to this chat context — connector "
                "management needs the vault database")
        try:
            return open_vault(db, context=self.context,
                              actor="connectors-chat")
        except VaultLockedError as exc:
            raise _ConnectorsChatError(str(exc)) from exc

    def _control_connectors(self, tail: str, *, chat_key: str = "",
                            message=None) -> Any:
        """Manage the service connectors from chat (whatever the registry holds).

        /connectors                  — status table (vault state, no network)
        /connectors list             — same
        /connectors status <name>    — live status check for one connector
        /connectors connect <name>   — guided connect flow
        /connectors disconnect <name> confirm — remove the stored credential
        /connectors health [name]    — live health (fleet, or one connector)
        /connectors search <word>    — find connectors by id/name/category
        /connectors describe <name>  — capability sheet for one connector
        /connectors categories       — connectors grouped by category
        /connectors limits           — every cap + its env var + live value

        Never raises: every failure becomes a chat-readable message. Secrets
        are never echoed: a connector whose connect() takes a token is fed
        one through the one-time silent handoff (the owner's NEXT message,
        consumed before the brain or any log sees it); anything else still
        resolves its key from environment variables. Keys themselves are
        set with /keys (lookup rungs) or /provision — this command never
        asks for a raw key in chat. List/status/describe/health views
        return designed messages with buttons + copyable commands.
        """
        import difflib
        import inspect
        import io
        from contextlib import redirect_stdout

        from ...social.chat.tgbot_buttons import actionable, grid_layout

        def _connect_takes_token(conn: Any) -> bool:
            """True when the connector's connect() accepts a ``token``
            kwarg — the shape a chat token handoff can feed."""
            try:
                return "token" in inspect.signature(
                    conn.connect).parameters
            except (TypeError, ValueError):
                return False

        def _copyable(commands: list[str]) -> str:
            """Each command on its own line, in its own code span, so it
            copies alone and pastes straight back."""
            return "\n".join(f"`{c}`" for c in commands)

        def _usage() -> str:
            return (
                "connectors — manage the service connectors:\n"
                + _copyable([
                    "/connectors list",
                    "/connectors status <name>",
                    "/connectors connect <name>",
                    "/connectors disconnect <name> confirm",
                    "/connectors health [name]",
                    "/connectors search <word>",
                    "/connectors describe <name>",
                    "/connectors categories",
                    "/connectors limits",
                ])
                + "\nkeys live in the vault — set them with /keys or "
                  "/provision; this command never asks for a raw key."
            )

        def _nav_buttons(cid: str = "") -> list:
            """Buttons that belong on every connectors view."""
            rows = [
                ("📊 Health", "/connectors health"
                 + (f" {cid}" if cid else "")),
                ("🗂 Categories", "/connectors categories"),
                ("⚙️ Limits", "/connectors limits"),
                ("↩️ List", "/connectors list"),
            ]
            if cid:
                rows.insert(0, ("🔌 Connect", f"/connectors connect {cid}"))
                rows.insert(1, ("📋 Describe",
                                f"/connectors describe {cid}"))
            return grid_layout(rows)

        try:
            from ...connectors import (
                connector_categories,
                create_connector,
                describe_connector,
                health_snapshot,
                list_connectors,
                search_connectors,
            )
            from ...connectors.base import ConnectorError
            from ...connectors.limits import limits_table
            from ...core.http import HttpClient
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"connectors unavailable: {exc}"

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "list"
        name = parts[1].strip() if len(parts) > 1 else ""
        rest = " ".join(parts[2:]).strip() if len(parts) > 2 else ""
        if verb not in ("list", "status", "connect", "disconnect", "health",
                        "search", "describe", "categories", "limits"):
            # tolerate "/connectors <name>" as a status shortcut
            if not name:
                name, verb = verb, "status"
            else:
                return _usage()

        try:
            vault = self._connectors_vault()
        except _ConnectorsChatError as exc:
            return f"connectors: {exc}"
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"connectors: could not open the vault: {exc}"

        try:
            infos = list_connectors()
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"connectors: could not list connectors: {exc}"
        known = [c["id"] for c in infos]
        by_id = {c["id"]: c for c in infos}

        def _resolve(target: str) -> str:
            t = (target or "").strip().lower()
            if t in known:
                return t
            hint = difflib.get_close_matches(t, known, n=1, cutoff=0.6)
            raise _ConnectorsChatError(
                f"unknown connector {target!r}"
                + (f" — did you mean {hint[0]!r}?" if hint else
                   "") + f" — /connectors list shows all {len(known)}")

        http = HttpClient()
        if verb == "list":
            lines = [f"connectors ({len(infos)}):"]
            for info in infos:
                cid = info["id"]
                try:
                    conn = create_connector(cid, vault, http=http)
                    cred = conn._load_credential()
                    mark = f"✅ {cred.username}" if cred else "❌"
                except Exception as exc:  # noqa: BLE001 - one bad adapter ≠ dead table
                    record_failure("runtime_system._control_connectors:859", exc)
                    mark = "⚠️"
                cat = info.get("category") or "other"
                lines.append(f"  {mark:24s} {cid:18s} {info['name']} ({cat})")
            lines.append("")
            lines.append("tap a button, or copy one command:")
            lines.append(_copyable([
                "/connectors status <name>",
                "/connectors connect <name>",
                "/connectors health",
                "/connectors search <word>",
                "/connectors describe <name>",
                "/connectors categories",
                "/connectors limits",
            ]))
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "categories":
            groups = connector_categories()
            lines = [f"connector categories "
                     f"({sum(len(v) for v in groups.values())}):"]
            for category in sorted(groups):
                ids = groups[category]
                lines.append(f"\n{category} ({len(ids)})")
                lines.append("  " + ", ".join(ids))
            lines.append("")
            lines.append("copy one command:")
            lines.append(_copyable([
                "/connectors search <word>",
                "/connectors describe <name>",
                "/connectors list",
            ]))
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "limits":
            rows = limits_table()
            lines = ["connector limits — change with environment "
                     "variables; 0 = unlimited where shown:"]
            for row in rows:
                lines.append(f"  {row['setting']}: {row['value']} "
                             f"— {row['scope']}")
            lines.append("")
            lines.append("copy one command:")
            lines.append(_copyable([
                "/connectors list",
                "/connectors health",
            ]))
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "search":
            if not name:
                return "usage: /connectors search <word> — e.g. " \
                       "`/connectors search pay`"
            hits = search_connectors(" ".join(parts[1:]))
            if not hits:
                return (f"no connectors match "
                        f"{' '.join(parts[1:])!r} — try "
                        "`/connectors categories` for the full map.")
            lines = [f"connectors matching {' '.join(parts[1:])!r} "
                     f"({len(hits)}):"]
            for info in hits:
                lines.append(f"  ✅ {info['id']:18s} {info['name']} "
                             f"({info.get('category') or 'other'})")
            lines.append("")
            lines.append("copy one command:")
            lines.append(_copyable([
                f"/connectors describe {hits[0]['id']}",
                f"/connectors status {hits[0]['id']}",
                "/connectors list",
            ]))
            return actionable("\n".join(lines), _nav_buttons(hits[0]["id"]))

        # status / connect / disconnect / health / describe need a
        # concrete connector (health also runs fleet-wide with no name).
        if verb == "health" and not name:
            try:
                snap = health_snapshot(vault)
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"connectors health failed: {exc}"
            from ...connectors import render_health_snapshot

            lines = [render_health_snapshot(snap)]
            unconfigured = [d for d in snap.get("details", [])
                            if not d.get("configured")]
            if unconfigured:
                lines.append("")
                lines.append(f"{len(unconfigured)} not configured yet — "
                             "connect one to light it up:")
                lines.append(_copyable([
                    f"/connectors connect {d['id']}"
                    for d in unconfigured[:5]
                ]))
            lines.append("")
            lines.append("copy one command:")
            lines.append(_copyable([
                "/connectors health <name>",
                "/connectors list",
            ]))
            return actionable("\n".join(lines), _nav_buttons())
        if not name:
            return f"usage: /connectors {verb} <name>"
        try:
            cid = _resolve(name)
        except _ConnectorsChatError as exc:
            return f"connectors: {exc}"
        try:
            conn = create_connector(cid, vault, http=http)
        except ConnectorError as exc:
            return f"connectors: {exc}"
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"connectors: could not build {cid}: {exc}"

        if verb == "describe":
            try:
                manifest = describe_connector(cid)
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"connectors: could not describe {cid}: {exc}"
            info = by_id.get(cid, {})
            features = manifest.get("features", [])
            shown = ", ".join(features[:24])
            if len(features) > 24:
                shown += f" …and {len(features) - 24} more"
            lines = [
                f"{manifest.get('name', cid)} ({cid})",
                str(info.get("description", "") or "").strip(),
                "",
                f"category: {manifest.get('category') or 'other'}",
                "auth: " + (", ".join(manifest.get("auth_methods", []))
                            or "—"),
                "provisionable: " + (", ".join(
                    manifest.get("provisionable", [])) or "—"),
            ]
            if features:
                lines.append(f"features: {shown}")
            caps = manifest.get("capabilities", {}) or {}
            if isinstance(caps, dict) and caps.get("cannot"):
                cannot = caps["cannot"]
                if isinstance(cannot, dict):
                    lines.append("cannot: " + "; ".join(
                        f"{k} — {v}" for k, v in cannot.items()))
            lines.append("")
            lines.append("copy one command:")
            lines.append(_copyable([
                f"/connectors status {cid}",
                f"/connectors connect {cid}",
                f"/connectors health {cid}",
            ]))
            return actionable("\n".join(lines), _nav_buttons(cid))

        if verb == "status":
            try:
                st = conn.status()
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"{cid}: status check failed: {exc}"
            state = ("connected" + (f" as {st.account}" if st.account else "")
                     if st.connected else "not connected")
            detail = f" — {st.detail}" if st.detail else ""
            scopes = (f"  scopes: {', '.join(st.scopes)}"
                      if st.scopes else "")
            lines = [
                f"{conn.name} ({cid}): {state}{detail}",
                scopes,
            ] if scopes else [
                f"{conn.name} ({cid}): {state}{detail}",
            ]
            if not st.connected:
                lines.append("")
                lines.append("connect it:")
                lines.append(_copyable([f"/connectors connect {cid}"]))
            return actionable("\n".join(lines).rstrip(), _nav_buttons(cid))

        if verb == "health":
            try:
                health_fn = getattr(conn, "token_health", None)
                if callable(health_fn):
                    report = dict(health_fn())
                else:
                    st = conn.status()
                    ok = conn.test_connection()
                    report = {
                        "connected": bool(st.connected and ok),
                        "account": st.account,
                        "status": ("healthy" if st.connected and ok
                                   else "unknown"),
                        "nudge": ("" if st.connected and ok
                                  else (st.detail or
                                        "connection check failed")),
                    }
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"{cid}: health check failed: {exc}"
            status = str(report.get("status", "unknown"))
            account = report.get("account") or ""
            nudge = report.get("nudge") or ""
            lines = [f"{conn.name} ({cid}): token {status}"
                     + (f" as {account}" if account else "")]
            if nudge:
                lines.append(f"— {nudge}")
            if not report.get("connected"):
                lines.append("")
                lines.append("connect or re-check it:")
                lines.append(_copyable([
                    f"/connectors connect {cid}",
                    f"/connectors status {cid}",
                ]))
            return actionable("\n".join(lines), _nav_buttons(cid))

        if verb == "disconnect":
            if rest.lower() != "confirm":
                return (
                    f"disconnect {conn.name} ({cid})? This removes the "
                    "stored credential — the service stops working until "
                    "you reconnect. To go ahead, run exactly:\n"
                    f"`/connectors disconnect {cid} confirm`"
                )
            try:
                conn.disconnect()
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"{cid}: disconnect failed: {exc}"
            return actionable(
                f"✅ {conn.name} ({cid}) disconnected — the credential "
                "is gone from the vault.\n\nreconnect any time:\n"
                + _copyable([f"/connectors connect {cid}"]),
                _nav_buttons(cid),
            )

        # verb == "connect": the guided flow. Multiple accounts per
        # connector connect side by side (wave 59) — an existing
        # connection never refuses an additional one; only the
        # owner's own cap can, inside connect() itself.
        # Connectors resolve their own secrets: env var first, else a clear
        # non-TTY error naming the exact variable to set. Some (OAuth) print
        # a grant guide — capture it into the reply instead of stdout.
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                result = conn.connect()
        except ConnectorError as exc:
            guide = buf.getvalue().strip()
            msg = str(exc)
            if guide:
                msg += "\n" + guide[:1500]
            # A connector whose connect() takes a token can be fed one
            # in chat: arm the one-time handoff instead of refusing.
            arm = getattr(self, "_arm_connector_intake", None)
            if chat_key and callable(arm) and _connect_takes_token(conn):
                return arm(chat_key, cid, display=conn.name,
                           guide=guide[:1500], message=message)
            return (f"connect {cid} needs input I can't take in chat:\n{msg}\n"
                    f"set the key in the bot's environment, then run "
                    f"/connectors connect {cid} again — the key is never "
                    f"echoed and never travels through chat.")
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"connect {cid} failed: {exc}"
        guide = buf.getvalue().strip()
        if result.ok:
            return (f"✅ {result.message or f'connected as {result.account}'}"
                    + (f"\n{guide[:1500]}" if guide else ""))
        # ok=False: the connector parked the flow on the owner (e.g. OAuth
        # grant guide) — relay its instructions verbatim.
        out = result.message or f"{cid}: connect needs owner input"
        if guide:
            out += "\n" + guide[:1500]
        return out + ("\nfinish it on the terminal with "
                      f"`nm connectors connect --name {cid}` if the chat "
                      "can't complete it.")

    def _control_integrations(self, tail: str, *, chat_key: str = "") -> Any:
        """The integrations index: email, calendar, smart home, twin,
        shopping, routines, voice, market data, payments.

        /integrations              — every integration + honest backend state
        /integrations status [name] — backend detail for one integration
        /integrations email | calendar | smarthome | twin | shopping |
            routines | voice | market | payments — one integration's backends

        Read-only: this surface describes what is wired and what is not
        (a backend with no code path is shown unavailable, never
        advertised as working). Acting lives on the real surfaces:
        /smarthome, /markets, /connectors, and the brain tools. Never
        raises: every failure becomes a chat-readable message.
        """
        from ...social.chat.tgbot_buttons import actionable, grid_layout

        def _copyable(commands: list[str]) -> str:
            return "\n".join(f"`{c}`" for c in commands)

        def _nav_buttons() -> list:
            return grid_layout([
                ("✉️ Email", "/integrations email"),
                ("📅 Calendar", "/integrations calendar"),
                ("🏠 Smart home", "/integrations smarthome"),
                ("🏠 Twin", "/integrations twin"),
                ("🛒 Shopping", "/integrations shopping"),
                ("🤖 Routines", "/integrations routines"),
                ("🎙 Voice", "/integrations voice"),
                ("📈 Market", "/integrations market"),
                ("💳 Payments", "/integrations payments"),
                ("↩️ Index", "/integrations list"),
            ])

        def _backends_block(title: str, rows: list[dict[str, Any]],
                            *, footer: str = "") -> str:
            lines = [title]
            for row in rows:
                mark = "✅" if row.get("available") else "❌"
                lines.append(f"\n{mark} {row.get('name', '?')} — "
                             f"{row.get('transport', '')}")
                if row.get("note"):
                    lines.append(f"   {row['note']}")
            if footer:
                lines.append("")
                lines.append(footer)
            return "\n".join(lines)

        try:
            from ...integrations import expose as _expose
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"integrations unavailable: {exc}"

        parts = (tail or "").strip().split()
        verb = parts[0].lower() if parts else "list"
        name = parts[1].strip() if len(parts) > 1 else ""
        if verb == "status" and name:
            verb, name = name, ""

        sections: dict[str, tuple[str, Any]] = {
            "email": ("Email — backends",
                      lambda: _expose.describe_email_backends()),
            "calendar": ("Calendar — backends",
                         lambda: _expose.describe_calendar_backends()),
            "smarthome": ("Smart home — backends",
                          lambda: _expose.describe_smart_home_backends()),
        }

        if verb in ("list", "status") and not name:
            try:
                email = _expose.describe_email_backends()
                calendar = _expose.describe_calendar_backends()
                home = _expose.describe_smart_home_backends()
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"integrations: could not describe backends: {exc}"

            def _count(rows: list[dict[str, Any]]) -> str:
                ok = sum(1 for r in rows if r.get("available"))
                return f"{ok}/{len(rows)} available"

            lines = [
                "integrations — every integration, honest backend state:",
                "",
                f"✉️ email — {_count(email)} (gmail_api, imap)",
                f"📅 calendar — {_count(calendar)} (google_api)",
                f"🏠 smart home — {_count(home)} (homeassistant, wemo, "
                "zwave) — live surface: /smarthome",
                "🏠 digital twin — HomeTwin: “what changed since I left?” "
                "— needs Home Assistant configured",
                "🛒 shopping — Naija shopping engine + deal hunter "
                "(Jumia/Konga/Jiji scans, steal scores)",
                "🤖 routines — build → validate → confirm → activate "
                "Home Assistant automations",
                "🎙 voice — whisper / faster-whisper / whisper-api / "
                "assemblyai / google-speech (canonical: voice.stt)",
                "📈 market — keyless-first OHLCV/quotes + Sentinel "
                "trading bridge — live surface: /markets",
                "💳 payments — virtual cards (vault-stored, real); "
                "crypto reads real, on-chain sends refused without "
                "wallet keys — never faked",
                "",
                "tap a button, or copy one command:",
                _copyable([
                    "/integrations email",
                    "/integrations calendar",
                    "/integrations smarthome",
                    "/integrations twin",
                    "/integrations shopping",
                    "/integrations routines",
                    "/integrations voice",
                    "/integrations market",
                    "/integrations payments",
                ]),
            ]
            return actionable("\n".join(lines), _nav_buttons())

        if verb in sections:
            title, fn = sections[verb]
            try:
                rows = fn()
            except Exception as exc:  # noqa: BLE001 - surfaced as text
                return f"integrations: could not describe {verb}: {exc}"
            footer = ""
            if verb == "smarthome":
                footer = ("live surface: `/smarthome` — lists, reads and "
                          "controls real devices")
            text = _backends_block(title, rows, footer=footer)
            return actionable(text, _nav_buttons())

        if verb == "twin":
            lines = [
                "🏠 digital twin — HomeTwin",
                "",
                "✅ what_changed — “what changed since I left?” over the "
                "persisted home model (diff_snapshots)",
                "✅ snapshots — the twin persists across restarts; "
                "queries read the stored model, never a live poll",
                "❌ live device polling — the twin models the home, it "
                "does not poll devices itself (Home Assistant does)",
                "",
                "needs: Home Assistant configured (see "
                "`/integrations smarthome`).",
            ]
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "shopping":
            lines = [
                "🛒 shopping — Naija shopping engine + deal hunter",
                "",
                "✅ NaijaShoppingEngine — Jumia/Konga/Jiji scans, "
                "steal scores (savings vs 30-day median 50% + vs "
                "cross-site best 30% + trust 20%)",
                "✅ NaijaDealHunter — price alerts + deal tracking",
                "✅ price history — the deals brain tool reads the same "
                "engine",
                "",
                "live route: the `deals` brain tool (Devon runs it "
                "herself); no separate chat shop — the engine is the "
                "surface.",
            ]
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "routines":
            lines = [
                "🤖 routines — natural language → Home Assistant automations",
                "",
                "✅ build_routine → validate → confirm → to_ha_automation",
                "✅ activate only runs through an explicit call with a "
                "confirmed routine — nothing activates by itself",
                "",
                "live route: the `smarthome` brain tool + /smarthome; "
                "routines are the validated payload, not a separate "
                "chat verb.",
            ]
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "voice":
            lines = [
                "🎙 voice — speech-to-text engines (canonical: voice.stt)",
                "",
                "✅ faster-whisper — local, first choice (99 languages)",
                "✅ whisper — local openai-whisper",
                "✅ whisper-api — OpenAI cloud (needs OPENAI_API_KEY)",
                "✅ assemblyai — cloud (needs ASSEMBLYAI_API_KEY)",
                "✅ google-speech — free cloud fallback",
                "✅ diarization — who spoke when (pyannote pipeline)",
                "",
                "`integrations.stt.SpeechToText` is the compat façade "
                "over voice.stt — same API, one canonical engine.",
            ]
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "market":
            lines = [
                "📈 market — market data + Sentinel trading bridge",
                "",
                "✅ market_data — keyless-first OHLCV/quotes (ccxt "
                "upgrades when keys exist)",
                "✅ sentinel_bridge — the trading brain tool's bridge",
                "",
                "live surface: `/markets` — quotes, charts, and the "
                "trading desk.",
            ]
            return actionable("\n".join(lines), _nav_buttons())

        if verb == "payments":
            lines = [
                "💳 payments — virtual cards + crypto (honest limits)",
                "",
                "✅ virtual cards — create/list/deactivate, vault-stored "
                "(Flutterwave)",
                "✅ balances — real reads where the provider exposes them",
                "❌ on-chain BTC/ETH sends — refused without wallet keys "
                "(broadcast needs a wallet; never faked, never a zero)",
                "❌ tx history where the provider has none — refused, "
                "not an empty list",
                "",
                "live route: the `finance` / `commerce` brain tools and "
                "`/connectors status virtualcards`.",
            ]
            return actionable("\n".join(lines), _nav_buttons())

        return (
            "integrations — unknown section "
            f"{verb!r}. Try:\n"
            + _copyable([
                "/integrations list",
                "/integrations email",
                "/integrations calendar",
                "/integrations smarthome",
                "/integrations twin",
                "/integrations shopping",
                "/integrations routines",
                "/integrations voice",
                "/integrations market",
                "/integrations payments",
            ])
        )

    # ── shared connector builder for the chat commands below ───────────
    def _chat_connector(self, connector_id: str) -> Any:
        """A connector instance for chat commands; clear message when the
        vault is locked or the connector isn't connected."""
        from ...connectors import create_connector
        from ...connectors.base import ConnectorError
        from ...core.http import HttpClient

        vault = self._connectors_vault()
        try:
            conn = create_connector(connector_id, vault,
                                    http=HttpClient())
        except ConnectorError as exc:
            raise _ConnectorsChatError(str(exc)) from exc
        try:
            if conn._load_credential() is None:
                raise _ConnectorsChatError(
                    f"{connector_id} is not connected — run "
                    f"/connect {connector_id} first")
        except _ConnectorsChatError:
            raise
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            raise _ConnectorsChatError(
                f"{connector_id}: credential check failed: {exc}") from exc
        return conn

    # ── notion: /notion ────────────────────────────────────────────────
    def _control_notion(self, tail: str) -> str:
        """/notion dbs [query] | query <db> [text] | add <page-id> <title> [| <body>]

        Reads and page-writes through the Notion connector. Writes are the
        owner's explicit command (confirmed=True); reads need no approval.
        Never raises — every failure becomes a chat-readable message.
        """
        def _usage() -> str:
            return (
                "/notion dbs [query] — databases shared with the integration\n"
                "/notion query <database-id-or-name> [text] — rows (first 10)\n"
                "/notion add <parent-page-id> <title> [| <body>] — new page\n"
                "share pages/databases with the integration in Notion "
                "(⋯ → Connections) or they won't appear")

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb not in ("dbs", "query", "add"):
            return _usage()
        try:
            conn = self._chat_connector("notion")
        except _ConnectorsChatError as exc:
            return f"notion: {exc}"
        try:
            if verb == "dbs":
                dbs = conn.list_databases(query=rest)
                if not dbs:
                    return ("no databases visible — share them with the "
                            "integration in Notion (⋯ → Connections)")
                lines = ["notion databases:"]
                for db in dbs[:20]:
                    title = self._notion_title_of(db)
                    lines.append(f"  {db.get('id', '?')[:8]}…  {title}")
                return "\n".join(lines)
            if verb == "query":
                toks = rest.split(None, 1)
                if not toks:
                    return "usage: /notion query <database-id-or-name> [text]"
                db_id = self._notion_resolve_db(conn, toks[0])
                text = toks[1] if len(toks) > 1 else ""
                # schema varies per database — filter client-side on title
                data = conn.query_database(db_id, page_size=10)
                rows = data.get("results", []) if isinstance(data, dict) else []
                if text:
                    low = text.lower()
                    rows = [r for r in rows
                            if low in self._notion_title_of(r).lower()]
                if not rows:
                    return "no rows" + (f" matching {text!r}" if text else "")
                lines = [f"notion rows ({len(rows)}):"]
                for r in rows:
                    lines.append(f"  • {self._notion_title_of(r)}")
                return "\n".join(lines)
            # verb == "add"
            head, *body_segs = [s.strip() for s in rest.split("|")]
            hparts = head.split(None, 1)
            if len(hparts) < 2 or not hparts[0] or not hparts[1].strip():
                return ("usage: /notion add <parent-page-id> <title> "
                        "[| <body>] — separate body paragraphs with |")
            parent_id, title = hparts[0], hparts[1].strip()
            children = [self._notion_paragraph(p) for p in body_segs
                        if p.strip()]
            # the owner typed the exact page — explicit approval
            page = conn.create_page(parent_page_id=parent_id, title=title,
                                    children=children, confirmed=True)
            url = page.get("url", "")
            return (f"📝 notion page created: {title}"
                    + (f"\n{url}" if url else ""))
        except _ConnectorsChatError as exc:
            return f"notion: {exc}"
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"notion failed: {exc}"

    @staticmethod
    def _notion_title_of(obj: dict[str, Any]) -> str:
        """Best-effort title of a Notion page/database object.

        Systematic: database objects carry a plain "title" list; pages
        carry it under properties → first property of type "title".
        """
        try:
            title = obj.get("title")
            if isinstance(title, list):
                text = "".join(t.get("plain_text", "") for t in title
                               if isinstance(t, dict)).strip()
                if text:
                    return text
            props = obj.get("properties") or {}
            for _name, prop in props.items():
                if isinstance(prop, dict) and prop.get("type") == "title":
                    text = "".join(t.get("plain_text", "")
                                   for t in prop.get("title", [])
                                   if isinstance(t, dict)).strip()
                    if text:
                        return text
            # fall back to the first non-empty rich text we can find
            for prop in (props.values() if isinstance(props, dict) else []):
                if isinstance(prop, dict) and prop.get("type") == "rich_text":
                    text = "".join(t.get("plain_text", "")
                                   for t in prop.get("rich_text", [])
                                   if isinstance(t, dict)).strip()
                    if text:
                        return text[:80]
        except Exception as exc:  # noqa: BLE001 - best effort only
            record_failure("runtime_system._notion_title_of", exc)
        return "(untitled)"

    def _notion_resolve_db(self, conn: Any, ref: str) -> str:
        """Database id, or unique name match (case-insensitive)."""
        ref = (ref or "").strip()
        if not ref:
            raise _ConnectorsChatError("database id or name is required")
        dbs = conn.list_databases(query="")
        for db in dbs:
            if db.get("id", "").replace("-", "") == ref.replace("-", ""):
                return db["id"]
        matches = [db for db in dbs
                   if self._notion_title_of(db).lower() == ref.lower()]
        if not matches:
            matches = [db for db in dbs
                       if ref.lower() in self._notion_title_of(db).lower()]
        if len(matches) == 1:
            return matches[0]["id"]
        if len(matches) > 1:
            names = ", ".join(self._notion_title_of(m) for m in matches[:5])
            raise _ConnectorsChatError(
                f"{ref!r} matches several databases: {names} — be specific")
        raise _ConnectorsChatError(
            f"no database {ref!r} — /notion dbs lists what's shared")

    @staticmethod
    def _notion_paragraph(text: str) -> dict[str, Any]:
        """One Notion paragraph block (the documented block shape)."""
        return {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [
                {"type": "text", "text": {"content": text[:2000]}}]},
        }

    # ── google calendar: /gcal ─────────────────────────────────────────
    def _control_gcal(self, tail: str) -> str:
        """/gcal [status|home|agenda [days]|search <words>|
        calendars|get <event-id>] [--days/--limit/--offset/
        --calendar-id] | add <summary> | <start> | <end-or-minutes>

        Read verbs delegate to the calendar_query composition
        (identical answers to the HTTP/brain/CLI doors by
        construction): attendee addresses never echoed,
        not-connected / provider failure named, never an empty
        agenda dressed as nothing on.  ``add`` stays the
        owner's explicit chat write through the connector;
        every other write verb surfaces the composition's
        ``write_gate``.  Chat /calendar is the CONTENT
        calendar and the household calendar is separate —
        neither is read here.  Never raises.
        """
        def _usage() -> str:
            return (
                "/gcal — today's agenda\n"
                "/gcal agenda [days] [--limit n] [--offset n] "
                "[--calendar-id id] — upcoming days (default 7)\n"
                "/gcal search <words> [--days n] — search events\n"
                "/gcal calendars — calendars on the account\n"
                "/gcal get <event-id> — one event\n"
                "/gcal status — every calendar stack, named\n"
                "/gcal add <summary> | <YYYY-MM-DD HH:MM> | "
                "<end or minutes>\n"
                '  e.g. /gcal add Dentist | 2026-10-10 14:00 | 60')

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb == "add":
            return self._gcal_add(rest)
        if verb in ("create", "create_event", "update",
                    "update_event", "delete", "delete_event",
                    "remove", "cancel"):
            from ...tools.calendar_query import (
                calendar_query, format_calendar_query)
            return format_calendar_query(calendar_query(verb))
        if verb not in ("", "status", "home", "agenda",
                        "search", "calendars", "get"):
            return f"usage: unknown verb {verb!r}\n" + _usage()
        action = verb or "agenda"
        # Strict flag tail: unknown flags and garbage numbers
        # refuse by name instead of being silently clamped or
        # ignored (the pre-delegation handler clamped days).
        words, kw, i = [], {}, 0
        tokens = rest.split()
        flag_names = {"--days": "days", "--limit": "limit",
                      "--offset": "offset",
                      "--calendar-id": "calendar_id"}
        while i < len(tokens):
            tok = tokens[i]
            if tok.startswith("--"):
                name = flag_names.get(tok)
                if name is None:
                    return f"usage: unknown flag {tok!r}\n" + _usage()
                if i + 1 >= len(tokens):
                    return f"usage: {tok} needs a value\n" + _usage()
                value = tokens[i + 1]
                if name != "calendar_id":
                    try:
                        value = int(value)
                    except ValueError:
                        return (f"usage: {tok} must be an integer, "
                                f"got {value!r}\n" + _usage())
                    if str(value) != tokens[i + 1].lstrip("+"):
                        return (f"usage: {tok} must be an integer, "
                                f"got {tokens[i + 1]!r}\n" + _usage())
                kw[name] = value
                i += 2
            else:
                words.append(tok)
                i += 1
        if action in ("status", "home", "calendars"):
            if words or kw:
                return (f"usage: /gcal {action} takes no "
                        f"arguments\n" + _usage())
        elif action == "agenda":
            if len(words) > 1:
                return "usage: /gcal agenda [days]\n" + _usage()
            if words:
                if "days" in kw:
                    return ("usage: days given twice\n"
                            + _usage())
                try:
                    kw["days"] = int(words[0])
                except ValueError:
                    return (f"usage: days must be an integer, "
                            f"got {words[0]!r}\n" + _usage())
                if str(kw["days"]) != words[0].lstrip("+"):
                    return (f"usage: days must be an integer, "
                            f"got {words[0]!r}\n" + _usage())
            elif not verb:
                kw.setdefault("days", 1)
        elif action == "search":
            if not words:
                return "usage: /gcal search <words>\n" + _usage()
            kw["query"] = " ".join(words)
        elif action == "get":
            if len(words) != 1:
                return "usage: /gcal get <event-id>\n" + _usage()
            if any(name in kw for name in
                   ("days", "limit", "offset")):
                return ("usage: /gcal get takes no "
                        "--days/--limit/--offset\n" + _usage())
            kw["event_id"] = words[0]
        from ...tools.calendar_query import (
            calendar_query, format_calendar_query)
        if action in ("status", "home"):
            # Touches nothing — no vault, no socket.
            return format_calendar_query(calendar_query(action))
        try:
            conn = self._chat_connector("gcalendar")
        except _ConnectorsChatError as exc:
            return f"gcal: {exc}"
        # Preserve the legacy window: agenda/search start at
        # owner-tz midnight today, not rolling now+days.
        now = None
        if action in ("agenda", "search"):
            try:
                from ..weather import now_in_tz, owner_tz
                tz_name = owner_tz(
                    getattr(self.context, "settings", None))
                moment = now_in_tz(tz_name)
                now = moment.replace(hour=0, minute=0, second=0,
                                     microsecond=0)
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_system._control_gcal", exc)
        return format_calendar_query(calendar_query(
            action, connector=conn, now=now, **kw))

    @staticmethod
    def _gcal_line(ev: dict[str, Any], tz_name: str) -> str:
        """One agenda line: 'Mon 14:00 — summary' in the owner's tz."""
        summary = str(ev.get("summary") or "(no title)")
        start = (ev.get("start") or {})
        when = start.get("dateTime") or start.get("date") or ""
        try:
            from datetime import datetime

            from ..weather import _zone
            dt = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone(_zone(tz_name))
            when = dt.strftime("%a %H:%M")
        except Exception as exc:  # noqa: BLE001 - keep the raw value
            record_failure("runtime_system._gcal_line", exc)
        loc = f" @ {ev['location']}" if ev.get("location") else ""
        return f"{when} — {summary}{loc}"

    def _gcal_add(self, rest: str) -> str:
        segs = [s.strip() for s in (rest or "").split("|")]
        if len(segs) < 3 or not all(segs[:3]):
            return ("usage: /gcal add <summary> | <YYYY-MM-DD HH:MM> | "
                    "<end YYYY-MM-DD HH:MM or duration minutes>")
        summary, start_raw, end_raw = segs[0], segs[1], segs[2]
        try:
            from ..weather import owner_tz
            tz_name = owner_tz(getattr(self.context, "settings", None))
            start = self._gcal_parse_time(start_raw, tz_name)
            try:
                minutes = int(end_raw)
                from datetime import timedelta
                end = start + timedelta(minutes=minutes)
            except ValueError:
                end = self._gcal_parse_time(end_raw, tz_name)
            if end <= start:
                return "gcal: the end must be after the start"
        except _ConnectorsChatError as exc:
            return f"gcal: {exc}"
        try:
            conn = self._chat_connector("gcalendar")
        except _ConnectorsChatError as exc:
            return f"gcal: {exc}"
        try:
            # the owner typed the exact event — explicit approval
            ev = conn.create_event(
                summary,
                {"dateTime": start.isoformat()},
                {"dateTime": end.isoformat()},
                confirmed=True)
            link = ev.get("htmlLink", "")
            return (f"📅 event created: {summary}\n"
                    f"{self._gcal_line(ev, tz_name)}"
                    + (f"\n{link}" if link else ""))
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"gcal: could not create the event: {exc}"

    @staticmethod
    def _gcal_parse_time(raw: str, tz_name: str):
        """Parse "YYYY-MM-DD [HH:MM]"; naive → owner's timezone."""
        from datetime import datetime

        from ..weather import _zone
        raw = (raw or "").strip()
        dt = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            raise _ConnectorsChatError(
                f"can't parse time {raw!r} — use YYYY-MM-DD HH:MM")
        return dt.replace(tzinfo=_zone(tz_name))

    # ── trello: /trello ────────────────────────────────────────────────
    def _control_trello(self, tail: str) -> str:
        """/trello boards | lists <board> | cards <list> | add <list> | <name> [| <desc>]

        Boards/lists/cards read, card writes through the Trello connector.
        <board> and <list> accept ids or names (unique match). Writes are
        the owner's explicit command. Never raises.
        """
        def _usage() -> str:
            return (
                "/trello boards — your boards\n"
                "/trello lists <board-id-or-name> — lists on a board\n"
                "/trello cards <list-id-or-name> — cards on a list\n"
                "/trello add <list-id-or-name> | <card name> [| <desc>]")

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb not in ("boards", "lists", "cards", "add"):
            return _usage()
        try:
            conn = self._chat_connector("trello")
        except _ConnectorsChatError as exc:
            return f"trello: {exc}"
        try:
            if verb == "boards":
                boards = conn.list_boards()
                if not boards:
                    return "no open boards"
                lines = ["trello boards:"]
                for b in boards[:20]:
                    lines.append(f"  {b.get('id', '?')}  {b.get('name', '?')}")
                return "\n".join(lines)
            if verb == "lists":
                if not rest.strip():
                    return "usage: /trello lists <board-id-or-name>"
                board_id = self._trello_resolve_board(conn, rest.strip())
                lists = conn.list_lists(board_id)
                if not lists:
                    return "no lists on that board"
                lines = ["trello lists:"]
                for li in lists:
                    lines.append(
                        f"  {li.get('id', '?')}  {li.get('name', '?')}")
                return "\n".join(lines)
            if verb == "cards":
                if not rest.strip():
                    return "usage: /trello cards <list-id-or-name>"
                list_id = self._trello_resolve_list(conn, rest.strip())
                cards = conn.list_cards(list_id)
                if not cards:
                    return "no cards on that list"
                lines = ["trello cards:"]
                for c in cards[:20]:
                    due = f" (due {c['due'][:10]})" if c.get("due") else ""
                    lines.append(f"  • {c.get('name', '?')}{due}")
                return "\n".join(lines)
            # verb == "add"
            segs = [s.strip() for s in rest.split("|")]
            if len(segs) < 2 or not segs[0] or not segs[1]:
                return ("usage: /trello add <list-id-or-name> | <card name> "
                        "[| <desc>]")
            list_id = self._trello_resolve_list(conn, segs[0])
            desc = segs[2] if len(segs) > 2 else ""
            # the owner typed the exact card — explicit approval
            card = conn.create_card(list_id, segs[1], description=desc,
                                    confirmed=True)
            url = card.get("url", "")
            return (f"📌 trello card created: {segs[1]}"
                    + (f"\n{url}" if url else ""))
        except _ConnectorsChatError as exc:
            return f"trello: {exc}"
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"trello failed: {exc}"

    def _trello_resolve_board(self, conn: Any, ref: str) -> str:
        """Board id, or unique name match (case-insensitive)."""
        ref = (ref or "").strip()
        boards = conn.list_boards()
        for b in boards:
            if b.get("id") == ref:
                return b["id"]
        matches = [b for b in boards
                   if str(b.get("name", "")).lower() == ref.lower()]
        if not matches:
            matches = [b for b in boards
                       if ref.lower() in str(b.get("name", "")).lower()]
        if len(matches) == 1:
            return matches[0]["id"]
        if len(matches) > 1:
            names = ", ".join(str(m.get("name")) for m in matches[:5])
            raise _ConnectorsChatError(
                f"{ref!r} matches several boards: {names} — be specific")
        raise _ConnectorsChatError(
            f"no board {ref!r} — /trello boards lists them")

    def _trello_resolve_list(self, conn: Any, ref: str) -> str:
        """List id, or unique name match across all boards."""
        ref = (ref or "").strip()
        if not ref:
            raise _ConnectorsChatError("list id or name is required")
        # fast path: looks like a Trello id — try it directly
        if len(ref) == 24 and all(c in "0123456789abcdefABCDEF"
                                 for c in ref):
            return ref
        found: list[tuple[str, str]] = []
        for b in conn.list_boards():
            try:
                lists = conn.list_lists(b.get("id", ""))
            except Exception as exc:  # noqa: BLE001 - skip unreadable boards
                record_failure("runtime_system._trello_resolve_list", exc)
                continue
            for li in lists:
                name = str(li.get("name", ""))
                if name.lower() == ref.lower() or ref.lower() in name.lower():
                    found.append((li.get("id", ""), name))
        exact = [f for f in found if f[1].lower() == ref.lower()]
        pool = exact or found
        if len(pool) == 1:
            return pool[0][0]
        if len(pool) > 1:
            names = ", ".join(f[1] for f in pool[:5])
            raise _ConnectorsChatError(
                f"{ref!r} matches several lists: {names} — use the list id")
        raise _ConnectorsChatError(
            f"no list {ref!r} — /trello lists <board> shows ids")

    # ── exness: /exness ────────────────────────────────────────────────
    def _control_exness(self, tail: str) -> str:
        """/exness balance | positions | price <symbol> [timeframe] |
        buy <symbol> <lots> [sl] [tp] | sell <symbol> <lots> [sl] [tp] |
        close <position-id> | closeall

        Trading reads + order placement through the Exness connector.
        Orders are the owner's explicit command (confirmed=True); reads
        need no approval. Never raises — failures become chat text.
        """
        def _usage() -> str:
            return (
                "/exness balance — account balance / equity / margin\n"
                "/exness positions — open positions + pending orders\n"
                "/exness price <symbol> [timeframe] — latest candles\n"
                "/exness buy <symbol> <lots> [sl] [tp] — market buy\n"
                "/exness sell <symbol> <lots> [sl] [tp] — market sell\n"
                "/exness close <position-id> — close one position\n"
                "/exness closeall — close EVERYTHING (asks first)")

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb not in ("balance", "positions", "price", "buy", "sell",
                        "close", "closeall"):
            return _usage()
        try:
            conn = self._chat_connector("exness")
        except _ConnectorsChatError as exc:
            return f"exness: {exc}"
        try:
            if verb == "balance":
                snap = conn.get_snapshot()
                state = snap.get("account_state") or {}
                return (
                    "exness balance:\n"
                    f"  balance: {state.get('balance', '?')}\n"
                    f"  equity: {state.get('equity', '?')}\n"
                    f"  used margin: {state.get('used_margin', '?')}")
            if verb == "positions":
                snap = conn.get_snapshot()
                lines = ["exness positions:"]
                positions = snap.get("positions") or []
                orders = snap.get("orders") or []
                if not positions and not orders:
                    return "no open positions or pending orders"
                for p in positions:
                    lines.append(
                        f"  #{p.get('position_id')} "
                        f"{p.get('direction', '?').upper()} "
                        f"{p.get('volume', '?')} {p.get('instrument', '?')} "
                        f"@ {p.get('open_price', '?')}")
                for o in orders[:10]:
                    lines.append(
                        f"  ⏳ {o.get('order_id')} {o.get('order_type', '?')} "
                        f"{o.get('direction', '?')} "
                        f"{o.get('instrument', '?')} @ {o.get('price', '?')}")
                return "\n".join(lines)
            if verb == "price":
                toks = rest.split()
                if not toks:
                    return "usage: /exness price <symbol> [timeframe]"
                symbol = toks[0].upper()
                tf = (toks[1] if len(toks) > 1 else "H1").upper()
                candles = conn.get_candles(symbol, tf, count=3)
                if not candles:
                    return f"no candles for {symbol} {tf}"
                last = candles[-1]
                return (
                    f"{symbol} {tf}: {last.get('close')} "
                    f"(o {last.get('open')} h {last.get('high')} "
                    f"l {last.get('low')}) @ {last.get('time', '?')}")
            if verb in ("buy", "sell"):
                toks = rest.split()
                if len(toks) < 2:
                    return f"usage: /exness {verb} <symbol> <lots> [sl] [tp]"
                symbol = toks[0].upper()
                try:
                    lots = float(toks[1])
                except ValueError:
                    return f"lots must be a number, got {toks[1]!r}"
                sl = float(toks[2]) if len(toks) > 2 else None
                tp = float(toks[3]) if len(toks) > 3 else None
                # the owner typed the exact order — explicit approval
                out = conn.open_position(symbol, verb, lots, stop_loss=sl,
                                         take_profit=tp, confirmed=True)
                op = out.get("operation_id", "?")
                return (f"📈 exness {verb} {lots} {symbol} accepted "
                        f"(operation {op}) — poll with "
                        f"`nm connectors` or /exness positions")
            if verb == "close":
                pid = rest.strip()
                if not pid:
                    return "usage: /exness close <position-id>"
                out = conn.close_position(pid, confirmed=True)
                return (f"✅ exness close {pid} accepted "
                        f"(operation {out.get('operation_id', '?')})")
            # verb == "closeall" — destructive: require the explicit word
            if rest.strip().lower() != "confirm":
                return ("closing ALL positions is destructive — type "
                        "`/exness closeall confirm` to do it for real.")
            out = conn.close_all_positions(confirmed=True)
            return (f"🔥 exness closed all positions "
                    f"(operation {out.get('operation_id', '?')})")
        except _ConnectorsChatError as exc:
            return f"exness: {exc}"
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"exness failed: {exc}"

    # ── stripe: /stripe ────────────────────────────────────────────────
    def _control_stripe(self, tail: str) -> str:
        """/stripe balance | customers [email] | charges | link <amount>
        <currency> <label>

        Payments reads + checkout-link creation through the Stripe
        connector. Link creation is the owner's explicit command
        (confirmed where the connector requires it); reads need no
        approval. Never raises.
        """
        def _usage() -> str:
            return (
                "/stripe balance — available + pending balances\n"
                "/stripe customers [email] — customer list\n"
                "/stripe charges — recent charges\n"
                "/stripe link <amount> <currency> <label> — hosted "
                "checkout link (amount in major units, e.g. 25.50)")

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""
        if verb not in ("balance", "customers", "charges", "link"):
            return _usage()
        try:
            conn = self._chat_connector("stripe")
        except _ConnectorsChatError as exc:
            return f"stripe: {exc}"
        try:
            if verb == "balance":
                bal = conn.get_balance()
                lines = ["stripe balance:"]
                for bucket in ("available", "pending"):
                    for b in bal.get(bucket, []):
                        lines.append(
                            f"  {bucket}: {b.get('amount', 0) / 100:,.2f} "
                            f"{b.get('currency', '').upper()}")
                return "\n".join(lines)
            if verb == "customers":
                customers = conn.list_customers(
                    limit=10, email=rest.strip())
                if not customers:
                    return "no customers found"
                lines = ["stripe customers:"]
                for c in customers:
                    lines.append(
                        f"  {c.get('id')}  "
                        f"{c.get('name') or c.get('email') or '?'}")
                return "\n".join(lines)
            if verb == "charges":
                charges = conn.list_charges(limit=10)
                if not charges:
                    return "no charges yet"
                lines = ["stripe charges:"]
                for ch in charges:
                    lines.append(
                        f"  {ch.get('id')}  "
                        f"{ch.get('amount', 0) / 100:,.2f} "
                        f"{ch.get('currency', '').upper()}  "
                        f"{ch.get('status', '?')}")
                return "\n".join(lines)
            # verb == "link"
            toks = rest.split(None, 2)
            if len(toks) < 3:
                return ("usage: /stripe link <amount> <currency> <label> "
                        "— e.g. /stripe link 25.50 usd logo gig")
            try:
                major = float(toks[0])
            except ValueError:
                return f"amount must be a number, got {toks[0]!r}"
            if major <= 0:
                return "amount must be positive"
            currency, label = toks[1].lower(), toks[2].strip()
            minor = int(round(major * 100))
            link = conn.create_payment_link([{
                "price_data": {
                    "currency": currency,
                    "unit_amount": minor,
                    "product_data": {"name": label},
                },
                "quantity": 1,
            }])
            return (f"🔗 stripe checkout link ({major:,.2f} "
                    f"{currency.upper()} — {label}):\n{link.get('url', '?')}")
        except _ConnectorsChatError as exc:
            return f"stripe: {exc}"
        except Exception as exc:  # noqa: BLE001 - surfaced as text
            return f"stripe failed: {exc}"

    # ── wave 73: media hub / podcast / CI fix ──────────────────────────────
    @staticmethod
    def _hub_stopped_line(out: dict) -> str:
        """The honest partial line for a hub pipeline stopped mid-run."""
        stage = str(out.get("stopped_after") or "?")
        return (f"  🛑 stopped after {stage} — partial result above; "
                f"re-run /hub to finish it.")

    def _control_hub(self, tail: str, chat_key: str = "") -> str:
        """/hub song <topic…> [style] | video <query…> [platform] |
        podcast <query…> | status — the one-call media orchestrator."""
        from ...media import MediaHub

        tail = (tail or "").strip()
        tokens = tail.split() if tail else []
        if tokens and tokens[0].lower() in ("song", "video", "podcast",
                                            "status"):
            action = tokens[0].lower()
            rest = " ".join(tokens[1:]).strip()
        else:
            action = "song"
            rest = tail
        try:
            hub = MediaHub(self.context)
            # (slice 37) the hub pipelines report each stage to the
            # running chat job and stop between stages on cancel —
            # report_progress is a no-op outside a job, so the sync
            # path is untouched.
            from ..core.jobs import job_hooks

            report, cancelled = job_hooks()
            if action == "status":
                out = hub.status()
                backend = out.get("backend") or {}
                bname = (backend.get("name")
                         if isinstance(backend, dict) else str(backend))
                lines = [f"player: {bname or 'unknown'}  "
                         f"playing={out.get('playing')}"]
                if out.get("path"):
                    lines.append(f"  path: {out['path']}")
                if out.get("current"):
                    lines.append(f"  current: {out['current']}")
                return "\n".join(lines)
            if not rest:
                return (f"usage: /hub {action} <topic…>  |  /hub video "
                        "<query…> [platform]  |  /hub podcast <query…>  |  "
                        "/hub status")
            send_to = (chat_key.split(":", 1)[0] if ":" in chat_key else "",
                       chat_key.split(":", 1)[1] if ":" in chat_key else "")
            if action == "song":
                # Smart style detection: only treat the last word as a style
                # if it actually resolves to one (exact, alias, or fuzzy).
                # Otherwise the whole input is the topic ("lucid dream" ->
                # topic="lucid dream", style="pop").
                from ...media.music import resolve_style
                words = rest.split()
                style = "pop"
                topic = rest
                if len(words) > 1:
                    try:
                        resolve_style(words[-1])
                        style = words[-1]
                        topic = " ".join(words[:-1])
                    except Exception:  # noqa: BLE001
                        # Last word isn't a style — whole input is the topic.
                        pass
                elif words:
                    topic = words[0]
                out = hub.run("song", topic=topic, style=style,
                              progress=report, cancel=cancelled)
                song = out.get("song", {})
                lines = [f"🎵 {song.get('title', topic)}  "
                         f"({song.get('style', style)})"]
                if song.get("midi_path"):
                    lines.append(f"  midi: {song['midi_path']}")
                pb = out.get("playback")
                if pb:
                    lines.append(f"  playback: {pb.get('status', pb)}")
                if out.get("cancelled"):
                    lines.append(self._hub_stopped_line(out))
                return "\n".join(lines)
            if action == "video":
                words = rest.split()
                platform = ""
                if len(words) > 1 and words[-1].lower() in (
                        "youtube", "vimeo", "tiktok", "dailymotion",
                        "twitch", "rumble"):
                    platform = words[-1].lower()
                    query = " ".join(words[:-1])
                else:
                    query = rest
                out = hub.run("video", query=query, platform=platform,
                              progress=report, cancel=cancelled)
                pick = out.get("pick") or {}
                fc = (out.get("found_count")
                      or (out.get("found") or {}).get("count", "?"))
                lines = [f"🎬 found {fc}, picked "
                         f"“{(pick.get('title') or pick.get('url') or query)[:70]}”"]
                if out.get("download", {}).get("path"):
                    lines.append(f"  file: {out['download']['path']}")
                if out.get("playback"):
                    lines.append(f"  playback: "
                                 f"{out['playback'].get('status', out['playback'])}")
                if out.get("error"):
                    lines.append(f"  {out['error']}")
                if out.get("cancelled"):
                    lines.append(self._hub_stopped_line(out))
                return "\n".join(lines)
            # podcast — transcript auto-sends to your newest live chat on
            # any connected platform (send_transcript=None = auto)
            out = hub.run("podcast", query=rest, send_transcript=None,
                          send_to=send_to, progress=report,
                          cancel=cancelled)
            pick = out.get("pick") or {}
            fc = (out.get("found_count")
                  or (out.get("found") or {}).get("count", "?"))
            lines = [f"🎙 {rest}: found {fc}, picked "
                     f"“{(pick.get('title') or pick.get('url') or rest)[:70]}”"]
            if out.get("download", {}).get("path"):
                lines.append(f"  file: {out['download']['path']}")
            if out.get("transcript"):
                lines.append(f"  transcript: {len(out['transcript'])} chars "
                             f"(stt: {out.get('stt_provider', 'n/a')})")
            if out.get("summary"):
                lines.append(f"  summary: {out['summary'][:160]}")
            if out.get("chapters"):
                lines.append(f"  chapters: {len(out['chapters'])}")
                for ch in out["chapters"][:8]:
                    lines.append(f"    [{ch['start']}-{ch['end']}] {ch['title']}")
            if out.get("transcript_path"):
                lines.append(f"  saved: {out['transcript_path']}")
            s = out.get("send")
            if isinstance(s, dict):
                lines.append(f"  transcript → {s.get('platform')}:"
                             f"{s.get('chat')} "
                             f"({'sent' if s.get('ok') else 'FAILED: ' + str(s.get('error'))})")
            elif s:
                lines.append(f"  transcript: {s}")
            if out.get("stt_error"):
                lines.append(f"  stt: {out['stt_error']}")
            if out.get("note"):
                lines.append(f"  note: {out['note']}")
            if out.get("error"):
                lines.append(f"  {out['error']}")
            if out.get("cancelled"):
                lines.append(self._hub_stopped_line(out))
            return "\n".join(lines)
        except Exception as exc:  # noqa: BLE001
            return f"hub error: {exc}"

    def _control_data(self, tail: str, chat_key: str) -> str:
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "list"
        if verb == "mine":
            name = parts[1] if len(parts) > 1 else ""
            outcome = self.context.tools.call("train_mine", name=name)
            if not outcome.ok:
                return (f"mine failed: {getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            stats = v.get("stats", {})
            hist = v.get("score_histogram", {})
            text = (f"🧠 mined {v['examples']} training pairs from {stats.get('conversations', 0)} "
                    f"conversations ({stats.get('pairs_seen', 0)} pairs seen, "
                    f"noise {stats.get('noise_dropped', 0)}, dupes {stats.get('duplicates', 0)}, "
                    f"below-score {stats.get('below_score', 0)})\n"
                    f"quality: high {hist.get('high', 0)} / mid {hist.get('mid', 0)} / low {hist.get('low', 0)}\n"
                    f"bundle: {v['dir']}/{v['name']}.* "
                    f"(alpaca + sharegpt + chatml)\n"
                    f"dataset id: {v.get('dataset_id') or '(not registered)'}")
            return self._send_long_checked(
                self._ref_from_key(chat_key).platform,
                self._ref_from_key(chat_key), text,
                title="data", frame_title="data")
        if verb in {"list", ""}:
            outcome = self.context.tools.call("train_datasets")
            if not outcome.ok:
                return (f"data failed: {getattr(outcome.error, 'message', outcome.error)}")
            v = outcome.value
            stats = v.get("registry_stats", {})
            lines = [f"datasets: {stats.get('datasets', 0)} registered "
                     f"({stats.get('rows', 0)} rows, {stats.get('bytes', 0) // 1024} KB)"]
            for row in v.get("datasets", [])[:12]:
                lines.append(f"  {row['id']} — {row['name']} "
                             f"({row['rows']} rows, {row['bytes'] // 1024} KB)")
            mined = v.get("recently_mined", [])
            if mined:
                lines.append(f"recently mined: {mined[0]['name']} "
                             f"({mined[0]['examples'] if 'examples' in mined[0] else ''})")
            free = v.get("free_catalog", [])
            if free:
                lines.append("free datasets (fetch with /data fetch <name>):")
                for e in free[:8]:
                    lines.append(f"  {e['name']} — {e['kind']} · {e['license']}")
            return "\n".join(lines)
        if verb == "fetch" and len(parts) >= 2:
            ref = parts[1]
            max_rows = parts[2] if len(parts) > 2 else ""
            outcome = self.context.tools.call(
                "dataset_fetch", ref=ref, max_rows=max_rows)
            if not outcome.ok:
                return f"fetch failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            return (f"📦 fetched {v['rows']} rows from {v['source']} "
                    f"({v.get('license', '?')}) → {v['path']}\n"
                    f"registered as {v['name']}-fetched — nm train can use it")
        if verb == "mix" and len(parts) >= 2:
            # /data mix <name1,name2,...> [rows] — the fine-tune bundle
            sources = parts[1]
            rows = parts[2] if len(parts) > 2 else ""
            outcome = self.context.tools.call(
                "train_mix", sources=sources, rows=rows)
            if not outcome.ok:
                return f"mix failed: {getattr(outcome.error, 'message', outcome.error)}"
            v = outcome.value
            per_src = ", ".join(f"{n}: {d.get('rows', 0)}"
                                for n, d in v.get("per_source", {}).items())
            text = (f"🧬 persona mix ready — {v['rows']} rows "
                    f"({per_src})\n"
                    f"bundle: {v['outputs']['messages_jsonl']} "
                    f"(+ alpaca/sharegpt/chatml)\n")
            if v.get("colab_script"):
                text += (f"colab script: {v['colab_script']} — upload it + "
                         f"the .jsonl to Colab free and run (auto-resumes "
                         f"after kills)\n")
            if v.get("missing_sources"):
                text += f"not fetched (skipped): {', '.join(v['missing_sources'])}\n"
            text += ("next: /file <platform> <chat> <path> to get the files, "
                     "or nm data on the console")
            return self._send_long_checked(
                self._ref_from_key(chat_key).platform,
                self._ref_from_key(chat_key), text,
                title="data", frame_title="data")
        return ("usage: /data mine [name] | /data list | /data fetch <name> [rows] "
                "| /data mix <name1,name2> [rows]")

    def _control_fix(self, tail: str) -> str:
        """/fix <code> [lang] [--rounds N] — CI loop until green."""
        from ...execbox import CodeRunner

        tail = (tail or "").strip()
        if not tail:
            return "usage: /fix <code> [lang] [--rounds N]"
        tokens = tail.split()
        rounds = 4
        if "--rounds" in tokens:
            i = tokens.index("--rounds")
            if i + 1 < len(tokens):
                try:
                    rounds = int(tokens[i + 1])
                except ValueError:
                    rounds = 4
            tokens = tokens[:i] + tokens[i + 2:]
        known = set(CodeRunner(self.context).languages())
        lang = ""
        if len(tokens) > 1 and tokens[-1].lower() in known:
            lang = tokens[-1].lower()
            tokens = tokens[:-1]
        code = " ".join(tokens)
        try:
            out = CodeRunner(self.context).run_until_green(
                code, lang=lang, max_rounds=rounds)
        except Exception as exc:  # noqa: BLE001
            return f"fix error: {exc}"
        mark = "🟢 GREEN" if out["green"] else "🔴 RED"
        text = f"{mark} after {out['rounds']}/{out['max_rounds']} rounds"
        for h in out["history"]:
            line = (f"  {'✓' if h['ok'] else '✗'} round {h['round']}: "
                    f"exit={h['exit_code']} in {h['seconds']}s")
            if not h["ok"] and h.get("fix_note"):
                line += f"  → {h['fix_note']}"
            if not h["ok"] and not h.get("fix_note") and h.get("stderr_tail"):
                last = h["stderr_tail"].strip().splitlines()
                if last:
                    line += f"\n      {last[-1][:120]}"
            text += line + "\n"
        fr = out["final_run"] or {}
        if fr.get("stdout"):
            text += "--- stdout ---\n" + fr["stdout"].rstrip()
        if fr.get("stderr"):
            text += "--- stderr ---\n" + fr["stderr"].rstrip()
        if out["note"]:
            text += f"\n{out['note']}"
        return text

    # ── feature flags ────────────────────────────────────────────────────────
    def _control_features(self, tail: str) -> str:
        from ..features import FeatureRegistry

        reg = FeatureRegistry(self.context.db)
        if not tail:
            lines = ["features — toggle with /features <name> on|off:"]
            for f in reg.list():
                lines.append(f"  {'✓' if f['on'] else '✗'} {f['name']} — {f['description']}")
            return "\n".join(lines)
        parts = tail.split()
        if len(parts) != 2 or parts[1].lower() not in {"on", "off"}:
            names = ", ".join(f["name"] for f in reg.list())
            return f"usage: /features <name> on|off — names: {names}"
        name = parts[0].strip().lower()
        on = parts[1].lower() == "on"
        if not reg.set(name, on):
            names = ", ".join(f["name"] for f in reg.list())
            return f"unknown feature {name!r}. available: {names}"
        return f"{name}: {'on' if on else 'off'}"
