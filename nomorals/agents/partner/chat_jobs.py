"""Reply-first long chat verbs (slice 36).

A long chat verb — bare ``/tour`` (smoke-tests all ~768 commands),
bare ``/heal`` (the self-healing loop), a ``/models`` install, a
``/dj`` show render — used to block the reply while it ran: the
turn's send step waited minutes, nothing else could be answered in
that chat meanwhile, and a stuck install swallowed its own alarm
(PEP 475 EINTR retry swallowing SIGALRM; the probe's alarm never
firing inside the heal loop).

The fix reuses the two mechanisms that already exist instead of
adding a parallel one:

* :mod:`nomorals.core.jobs` — the shared background-job registry
  (worker thread + heartbeat thread + dead-man's switch +
  cooperative cancel + progress notes). A long verb runs there.
* the chat layer's own reply-first precedent — ``/download`` runs
  behind one ack and delivers the file when it lands
  (``_play_download_bg``), ``/scan <url>`` queues and delivers
  later. This module is the same shape, generalized to verbs whose
  result is text.

Flow: :func:`maybe_async_chat_job` (called from
``PartnerRuntime._handle_control_inner`` after every gate, before
the kind branches) decides whether this invocation is long. A live
chat turn (``message is not None``) for a long verb goes to the
registry behind one ack — ``/jobs <id>`` for status,
``/jobs cancel <id>`` to stop it, the result delivered into the
chat when it finishes. Everything else stays synchronous:
internal calls (``message is None`` — tour/heal probes, CLI,
tests), an explicit ``--sync`` flag, and the fast sub-paths of
each verb (``/tour <cmd>``, ``/models status``, ``/dj trending``).

The synchronous body is literally the same code: the worker thread
re-enters ``handle_control`` with ``message=None``, which bypasses
this interceptor and runs the original branch. No return contract
changes.

Timeouts surface instead of hanging: the registry's dead-man's
switch presumes a silent job dead (honest ``outcome_unknown``),
and ``NM_CHAT_JOB_MAX_ELAPSED_S`` bounds even a heartbeating-but-
stuck job (0 = no bound, the default — no hard caps; the knob is
registered in the caps registry). The watcher thread that collects
a job delivers the presumed-dead verdict into the chat too, so a
stuck job is visible without anyone polling ``/jobs``.

Delivery: the result text goes out through ``gateway.send`` (which
chunks per platform). A failed delivery never loses the result —
it stays in the registry, collectable with ``/jobs collect <id>``,
and the delivery state is recorded on the runner for ``/jobs``.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from typing import Any, Callable

from ...core.jobs import (
    current_job,
    job_cancelled,
    job_hooks,
    shared_registry,
)
# job_hooks / job_cancelled are re-exported here so chat handlers import
# one name from this module; the implementation lives in core.jobs.
from ...core.limits import env_float, register_cap
from .failures import record_failure

#: Absolute bound (seconds) on a background chat job, even while it
#: heartbeats. 0 = no bound (the default — unlimited, per the
#: no-hard-caps rule). Registered here so the caps-status view sees it.
register_cap(
    "NM_CHAT_JOB_MAX_ELAPSED_S", 0.0, area="chat-jobs",
    what="seconds before a background chat job is presumed dead even "
         "while it heartbeats (0 = no bound)")

#: Owner label every chat job carries in the shared registry, so
#: /jobs (and the runs board) can tell a chat job from any other job.
CHAT_JOB_OWNER = "chat-job"

#: How often the watcher re-polls a running job for its verdict.
_WATCH_POLL_S = 2.0


def chat_job_max_elapsed_s() -> float | None:
    """Absolute bound on a background chat job, or None (unlimited)."""
    value = env_float("NM_CHAT_JOB_MAX_ELAPSED_S", 0.0)
    return value if value and value > 0 else None


# ── which invocations are long ──────────────────────────────────────
# Each predicate takes the command tail (``--sync`` already stripped)
# and says whether THIS invocation blocks long enough to go to the
# background. The fast sub-paths stay synchronous on purpose: a
# status/plan/list answer is quick, and re-routing it would only add
# a round trip. Anything not listed here is synchronous, as before.

def _words(tail: str) -> list[str]:
    return (tail or "").split()


def _first(tail: str) -> str:
    words = _words(tail)
    return words[0].lower() if words else ""


def _bare(tail: str) -> bool:
    """No non-flag word — bare, or bare plus flags like --dry."""
    return not [w for w in _words(tail) if not w.startswith("-")]


def _long_tour(tail: str) -> bool:
    # Bare /tour probes every registered command; /tour <cmd> is one
    # probe bounded by the 6s probe timeout.
    return _bare(tail)


def _long_heal(tail: str) -> bool:
    # Bare /heal (and /heal --dry) runs the loop over every command;
    # /heal <cmd> heals one.
    return _bare(tail)


_MODELS_READONLY = frozenset({
    "help", "status", "plan", "dry-run", "learners", "verify",
    "uninstall", "purge", "update", "drift",
})


def _long_models(tail: str) -> bool:
    # Bare (defaults to install), install/force/repair, a named model,
    # or "all" — all run provision_models, i.e. downloads + subprocess
    # installs. The read-only verbs answer from local state.
    return _first(tail) not in _MODELS_READONLY


def _long_dj(tail: str) -> bool:
    # A show (bare, or built around a genre), mix and long all render
    # audio; trending is a chart fetch, live/desk are interactive
    # sessions that return control at once.
    return _first(tail) not in {"trending", "live", "desk"}


def _long_provision(tail: str) -> bool:
    # /provision <service> fetches a key over the network; list/status
    # read local state and login only arms an intake.
    return _first(tail) not in {"", "list", "status", "login", "help"}


_VIDEO_STUDIO = frozenset({"gen", "generate", "qc", "explain", "watch",
                           "brief"})
_VIDEO_MOTION = frozenset({"lyric", "visual", "slideshow", "trailer"})


def _long_video(tail: str) -> bool:
    # Studio renders, watch (download + per-frame vision) and brief
    # (download + transcribe). Plain search stays synchronous.
    words = _words(tail)
    if _first(tail) in _VIDEO_STUDIO:
        return True
    return (len(words) > 1 and words[0].lower() == "motion"
            and words[1].lower() in _VIDEO_MOTION)


def _long_podcast(tail: str) -> bool:
    # The hub pipeline: find → download → transcribe → chapters.
    return bool(_first(tail))


def _long_hub(tail: str) -> bool:
    # Same pipelines as /podcast (podcast) and the song/video
    # pipelines; status is a local read.
    return _first(tail) in {"song", "video", "podcast"} and bool(
        _words(tail)[1:])


def _long_mix(tail: str) -> bool:
    # render/send render the mix to one continuous WAV; the menu and
    # the tracklist edits are local state.
    return _first(tail) in {"render", "send"}


def _long_produce(tail: str) -> bool:
    # Every /produce path composes an original piece of audio.
    return True


def _long_backup(tail: str) -> bool:
    # run/ship/drill/verify run the generation/verification pipeline;
    # status/list/key are local reads.
    return _first(tail) in {"run", "ship", "drill", "verify"}


def _long_osint(tail: str) -> bool:
    # campaign is an automated investigation walk over the web.
    return _first(tail) == "campaign"


# ── slice 37 sweep: the possibly-slow verbs slice 36 skipped ─────────
# Each predicate was decided by evidence (see docs/CAPS_SWEEP_SLICE37.md):
# a single slow batch call converts; an interactive session, a planning
# flow, a live-session control surface, or a verb that already
# backgrounds itself stays synchronous. The fast sub-paths stay sync
# on purpose, exactly like the slice-36 verbs above.

def _long_form(tail: str) -> bool:
    # analyze/gait sample a video and run vision per frame; movements
    # and apply are local reads/writes.
    return _first(tail) in {"analyze", "gait"}


def _long_film(tail: str) -> bool:
    # analyze breaks a whole VOD down (frames + vision); games,
    # fingerprint, list and export are local reads.
    return _first(tail) == "analyze"


def _long_audio(tail: str) -> bool:
    # edit/fillers/enhance transcribe (faster-whisper) or denoise a
    # whole file; status/backends/caps are local reads.
    return _first(tail) in {"edit", "fillers", "enhance"}


def _long_overview(tail: str) -> bool:
    # make writes a script with the LLM and renders it to audio;
    # list/voices/questions/ask/export are reads or one Q&A turn.
    return _first(tail) == "make"


def _long_research(tail: str) -> bool:
    # run is one full research cycle (web + LLM); status/ideas/queue
    # are local reads and from/ask/docs/done/clear are the interactive
    # grounded-research turns.
    return _first(tail) == "run"


def _long_imggen(tail: str) -> bool:
    # A prompt or an upscale runs diffusion; checkpoints/dashboard are
    # local reads. Bare /imggen is usage (fast).
    return bool(tail.strip()) and _first(tail) not in {
        "checkpoints", "dashboard"}


def _long_audiobook(tail: str) -> bool:
    # make renders a whole EPUB to audio; status/stores/check are reads.
    return _first(tail) == "make"


def _long_trellis(tail: str) -> bool:
    # Every invocation runs the image→3D GPU job. Bare is usage.
    return bool(_words(tail))


def _long_unirig(tail: str) -> bool:
    # Every invocation rigs a mesh on the GPU (up to 30 minutes).
    # Bare is usage.
    return bool(_words(tail))


def _long_shorts(tail: str) -> bool:
    # make --now renders, hero is one neural clip, resume re-renders;
    # a plain make only queues, status/niches/calendar/ledger/estimate
    # are reads.
    first = _first(tail)
    if first in {"hero", "resume"}:
        return True
    return first == "make" and "--now" in _words(tail)


def _long_clip(tail: str) -> bool:
    # A bare URL ingests + transcribes + scores the whole clip, and
    # render cuts a moment into a validated vertical clip; status and
    # queue are fast.
    if not tail.strip():
        return False
    return _first(tail) not in {"status", "queue"}


def _long_filmcraft(tail: str) -> bool:
    # render is the ffmpeg render of the finished timeline; every
    # other verb edits local project state.
    return _first(tail) == "render"


def _long_effect(tail: str) -> bool:
    # render is the compositor's video render; the rest edits local
    # composition state.
    return _first(tail) == "render"


def _long_build(tail: str) -> bool:
    # verify runs the full lifecycle (minutes on a first run);
    # kinds/describe/scaffold are fast local work.
    return _first(tail) == "verify"


def _long_evolve(tail: str) -> bool:
    # audit scans the codebase and research runs one evidence pass;
    # revert/git/publish/auto/queue/list/apply/show/diff/approve/deny/
    # applied are the gated planning/approval flow.
    return _first(tail) in {"audit", "research"}


def _long_movie(tail: str) -> bool:
    # A FilmProject timeline render (multi-scene, dialogue, camera);
    # bare is usage. The sibling code-format scenes (map-route,
    # headline, teardown) are single 5s scenes and stay synchronous.
    return bool(_words(tail))


def _long_benchmark(tail: str) -> bool:
    # Bare (all dimensions, 1 task each) or one named dimension runs
    # real LLM tasks; an unknown dimension is usage (fast).
    first = _first(tail)
    return first in {"", "reasoning", "planning", "tool_use",
                     "self_correction"}


def _long_director(tail: str) -> bool:
    # shoot/regen render shots, cover/plan are one LLM pass each over
    # a script; styles/show/list are local reads.
    return _first(tail) in {"shoot", "regen", "cover", "plan"}


#: kind -> does this invocation run long enough to background?
LONG_CHAT_VERBS: dict[str, Callable[[str], bool]] = {
    "tour": _long_tour,
    "heal": _long_heal,
    "models": _long_models,
    "dj": _long_dj,
    "provision": _long_provision,
    "video": _long_video,
    "podcast": _long_podcast,
    "hub": _long_hub,
    "mix": _long_mix,
    "produce": _long_produce,
    "backup": _long_backup,
    "osint": _long_osint,
    "form": _long_form,
    "film": _long_film,
    "audio": _long_audio,
    "overview": _long_overview,
    "research": _long_research,
    "imggen": _long_imggen,
    "audiobook": _long_audiobook,
    "trellis": _long_trellis,
    "unirig": _long_unirig,
    "shorts": _long_shorts,
    "clip": _long_clip,
    "filmcraft": _long_filmcraft,
    "effect": _long_effect,
    "build": _long_build,
    "evolve": _long_evolve,
    "movie": _long_movie,
    "benchmark": _long_benchmark,
    "director": _long_director,
}


def strip_sync_flag(command: Any, text: str
                    ) -> tuple[Any, str, bool]:
    """Strip a standalone ``--sync`` from a long verb's invocation.

    Returns ``(command, text, had_sync)`` — the command (a fresh
    :class:`ControlCommand` with the flag removed from tail/arg) and
    the matching text, so the synchronous dispatch downstream sees a
    clean tail. Invocations without the flag come back unchanged.
    ``--sync`` is unused anywhere else in the repo, and the strip
    only runs for kinds in :data:`LONG_CHAT_VERBS`.
    """
    tail = str(getattr(command, "tail", "") or "")
    words = [w for w in tail.split() if w != "--sync"]
    if len(words) == len(tail.split()):
        return command, text, False
    clean = " ".join(words)
    arg = words[0] if words else ""
    new_command = replace(command, tail=clean, arg=arg)
    addressee = str(getattr(command, "addressee", "") or "")
    head = f"/{command.kind}"
    if addressee:
        head += f"@{addressee}"
    new_text = head + (f" {clean}" if clean else "")
    return new_command, new_text, True


def coerce_result(result: Any) -> str:
    """A job result as deliverable text (ActionableMessage → its text)."""
    if isinstance(result, str):
        return result
    text = getattr(result, "text", None)
    if isinstance(text, str) and text.strip():
        return text
    return str(result or "")


class ChatJobRunner:
    """Background chat jobs behind one ack, delivered on completion.

    A thin shell over :func:`core.jobs.shared_registry`: the registry
    owns the thread, the heartbeat and the dead-man's switch; this
    runner owns the chat shape — the ack, the duplicate guard, the
    watcher that delivers the verdict, and the delivery record
    ``/jobs`` reads.
    """

    def __init__(self, registry: Any = None) -> None:
        self._registry = registry
        #: job_id -> delivery record (delivered / error / at / text).
        self.deliveries: dict[str, dict[str, Any]] = {}
        self._deliveries_lock = threading.Lock()

    @property
    def registry(self) -> Any:
        if self._registry is None:
            self._registry = shared_registry()
        return self._registry

    # ── submission ────────────────────────────────────────────────

    def duplicate_running(self, kind: str, chat_key: str) -> Any | None:
        """A live job for this kind in this chat, if one is running."""
        try:
            for snap in self.registry.list():
                labels = snap.get("labels") or {}
                if (snap.get("status") in ("pending", "running")
                        and labels.get("owner") == CHAT_JOB_OWNER
                        and labels.get("kind") == kind
                        and labels.get("chat") == (chat_key or "")):
                    return self.registry.poll(snap["id"])
        except Exception as exc:  # noqa: BLE001 - guard never blocks
            record_failure("chat_jobs.duplicate_running", exc)
        return None

    def submit(self, *, kind: str, label: str, text: str, chat_key: str,
               run_sync: Callable[[], Any],
               deliver: Callable[[str], bool] | None,
               max_elapsed_s: float | None = None) -> str:
        """Start a chat job; return the ack reply immediately.

        Raises when the registry refuses the job — the caller falls
        back to running the body synchronously rather than dropping
        the command (the ``_play_download_bg`` precedent).
        """
        existing = self.duplicate_running(kind, chat_key)
        if existing is not None:
            return (f"⏳ /{kind} is already running here "
                    f"(job {existing.id}) — /jobs {existing.id} for "
                    f"status, /jobs cancel {existing.id} to stop it.")

        def _body() -> str:
            try:
                return coerce_result(run_sync())
            except Exception as exc:  # noqa: BLE001 - failure is data
                raise RuntimeError(
                    f"{type(exc).__name__}: {exc}") from exc

        job = self.registry.submit(
            _body, tool=f"chat:{kind}",
            args={"command": text},
            labels={"owner": CHAT_JOB_OWNER, "kind": kind,
                    "chat": chat_key or "", "command": text[:120],
                    "label": label},
            max_elapsed_s=max_elapsed_s)
        watcher = threading.Thread(
            target=self._watch, args=(job, kind, label, chat_key, deliver),
            name=f"chat-job-watch-{job.id}", daemon=True)
        watcher.start()
        return (f"⏳ /{kind} is running in the background "
                f"(job {job.id}).\n"
                f"/jobs {job.id} for status · /jobs cancel {job.id} "
                f"to stop it · the result lands here when it's done.")

    # ── watching + delivery ───────────────────────────────────────

    def _watch(self, job: Any, kind: str, label: str, chat_key: str,
               deliver: Callable[[str], bool] | None) -> None:
        """Collect one job and deliver its verdict into the chat.

        Polls (never blocks on the worker forever): a job the
        dead-man's switch presumes dead gets its honest
        outcome-unknown verdict delivered, and the watch ends — a
        late result is still recorded in the registry and collectable
        with ``/jobs collect <id>``, never presented as a fresh
        success.
        """
        registry = self.registry
        final = None
        try:
            while True:
                final = registry.poll(job.id)
                if final is None:
                    break
                if final.done():
                    break
                time.sleep(_WATCH_POLL_S)
        except Exception as exc:  # noqa: BLE001 - the watch never dies
            record_failure("chat_jobs.watch", exc)
            final = final or job
        if final is None:
            return
        delivery = self._verdict_text(final, kind, label)
        delivered, error = False, ""
        if deliver is not None and delivery:
            try:
                delivered = bool(deliver(delivery))
            except Exception as exc:  # noqa: BLE001 - delivery degrades
                error = f"{type(exc).__name__}: {exc}"
                record_failure("chat_jobs.deliver", exc)
        elif deliver is None:
            error = "no live gateway — collect with /jobs collect"
        with self._deliveries_lock:
            self.deliveries[job.id] = {
                "delivered": delivered, "error": error,
                "at": time.time(), "text": delivery,
                "status": str(getattr(final, "status", "")),
            }
        if not delivered:
            record_failure(
                "chat_jobs.deliver",
                RuntimeError(
                    f"chat job {job.id} ({kind}) result not delivered "
                    f"to {chat_key or '?'}: {error or 'gateway refused'}"
                    " — result stays in the registry"))

    def _verdict_text(self, job: Any, kind: str, label: str) -> str:
        """The delivered verdict for a finished job."""
        status = str(getattr(job, "status", ""))
        elapsed = float(getattr(job, "elapsed", 0.0) or 0.0)
        head = f"/{kind}"
        if label and label != kind:
            head = f"/{kind} {label}"
        cancel_note = ""
        if getattr(job, "cancel_requested", False):
            cancel_note = " (stop was requested)"
        if status == "done":
            result = coerce_result(getattr(job, "result", "")).strip()
            if not result:
                result = "(finished with no output — see /jobs " \
                         f"{job.id})"
            return (f"✅ {head} finished in {elapsed:.0f}s "
                    f"(job {job.id}){cancel_note}:\n{result}")
        if status == "failed":
            error = str(getattr(job, "error", "") or "unknown error")
            return (f"❌ {head} failed after {elapsed:.0f}s "
                    f"(job {job.id}){cancel_note}: {error}")
        if status == "presumed-dead":
            error = str(getattr(job, "error", "") or "went quiet")
            return (f"❓ {head} (job {job.id}) went quiet — outcome "
                    f"UNKNOWN{cancel_note}: {error}\n"
                    f"Check state before retrying; /jobs {job.id} "
                    f"for the latest, /jobs collect {job.id} if a "
                    f"late result landed.")
        return (f"⏳ {head} (job {job.id}) ended as {status or '?'}"
                f"{cancel_note} — /jobs {job.id} for the detail.")

    # ── /jobs rendering ───────────────────────────────────────────

    def delivery_for(self, job_id: str) -> dict[str, Any] | None:
        with self._deliveries_lock:
            record = self.deliveries.get(job_id)
        return dict(record) if record else None


def runner_for(runtime: Any) -> ChatJobRunner:
    """The runtime's process-long chat-job runner (lazy, one only)."""
    runner = getattr(runtime, "_chat_job_runner_obj", None)
    if runner is None:
        runner = ChatJobRunner()
        runtime._chat_job_runner_obj = runner
    return runner


def _deliver_via_gateway(runtime: Any, chat_key: str
                         ) -> Callable[[str], bool] | None:
    """A deliver closure over the runtime's live gateway, or None."""
    gateway = getattr(runtime, "gateway", None)
    if gateway is None:
        return None
    platform = (chat_key or "").partition(":")[0].strip().lower() or "local"
    try:
        chat = runtime._ref_from_key(chat_key)
    except Exception:  # noqa: BLE001 - the key string also sends
        chat = chat_key

    def _deliver(text: str) -> bool:
        result = gateway.send(platform, chat, text)
        return bool(getattr(result, "ok", False))

    return _deliver


def _has_attached_video(message: Any, kind: str, tail: str) -> bool:
    """True when this invocation's media lives on the message itself.

    Only ``/video watch`` reads attached media today (its handler
    prefers an attached video over any path argument); every other
    long verb takes its input from the tail. The worker thread
    re-enters with ``message=None``, so such an invocation must stay
    synchronous or the attachment is lost.
    """
    if kind != "video" or _first(tail) != "watch":
        return False
    for media in getattr(message, "media", None) or []:
        if getattr(media, "kind", "") in ("video", "video_note"):
            return True
    return False


def maybe_async_chat_job(runtime: Any, command: Any, text: str,
                         chat_key: str, message: Any) -> str | None:
    """Return the ack when this invocation goes to the background.

    Returns None when the invocation stays synchronous: an internal
    call (``message is None`` — tour/heal probes, CLI, tests), a
    verb already running on a worker thread (never re-background),
    a kind with no long form, or a fast sub-path of a long kind.
    A registry refusal also returns None — the caller then runs the
    body synchronously instead of dropping the command.
    """
    if message is None:
        return None
    if current_job() is not None:
        return None
    kind = str(getattr(command, "kind", "") or "")
    predicate = LONG_CHAT_VERBS.get(kind)
    if predicate is None:
        return None
    tail = str(getattr(command, "tail", "") or getattr(command, "arg", "")
               or "")
    if not predicate(tail):
        return None
    if _has_attached_video(message, kind, tail):
        # (slice 37) the worker re-enters with message=None, so an
        # attached video would be lost and the watch would answer with
        # usage instead of watching it (slice 36 gap): an attached
        # video stays synchronous, exactly as before slice 36. URL and
        # path watches still background.
        return None
    try:
        runner = runner_for(runtime)
        deliver = _deliver_via_gateway(runtime, chat_key)
        return runner.submit(
            kind=kind, label=tail.strip(), text=text, chat_key=chat_key,
            run_sync=lambda: runtime.handle_control(
                text, chat_key, message=None),
            deliver=deliver,
            max_elapsed_s=chat_job_max_elapsed_s())
    except Exception as exc:  # noqa: BLE001 - fall back to sync
        record_failure("chat_jobs.maybe_async_chat_job", exc)
        return None


def format_job_line(snap: dict[str, Any],
                    delivery: dict[str, Any] | None = None) -> str:
    """One /jobs list row — nothing about a job is hidden."""
    labels = snap.get("labels") or {}
    job_id = str(snap.get("id") or "?")
    kind = str(labels.get("kind") or snap.get("tool") or "?")
    command = str(labels.get("command") or "")
    status = str(snap.get("status") or "?")
    elapsed = float(snap.get("elapsed_s") or 0.0)
    progress = str(snap.get("last_progress") or "")
    line = f"  {job_id} · /{kind} · {status} · {elapsed:.0f}s"
    if command and command != f"/{kind}":
        line += f" · {command[:60]}"
    if progress:
        line += f"\n     …{progress[:120]}"
    if delivery is not None:
        state = ("delivered ✓" if delivery.get("delivered")
                 else "not delivered — /jobs collect "
                      f"{job_id} for the result")
        line += f"\n     {state}"
    return line


def format_job_detail(job: Any,
                      delivery: dict[str, Any] | None = None) -> str:
    """The /jobs <id> card — status, progress, verdict, delivery."""
    snap = job.snapshot() if hasattr(job, "snapshot") else {}
    labels = snap.get("labels") or {}
    job_id = str(snap.get("id") or "?")
    kind = str(labels.get("kind") or snap.get("tool") or "?")
    command = str(labels.get("command") or f"/{kind}")
    lines = [f"🧵 job {job_id} — {command}",
             f"  status: {snap.get('status', '?')}"
             f" · elapsed: {float(snap.get('elapsed_s') or 0.0):.1f}s"
             f" · heartbeats: {snap.get('heartbeat_count', 0)}"]
    progress = str(snap.get("last_progress") or "")
    if progress:
        lines.append(f"  progress: {progress[:300]}")
    if getattr(job, "cancel_requested", False):
        lines.append("  🛑 stop requested — the worker stops at its "
                     "next checkpoint (or reports it never checked)")
    error = str(snap.get("error") or "")
    if error:
        lines.append(f"  error: {error[:300]}")
    if snap.get("outcome_unknown"):
        lines.append("  outcome UNKNOWN — the job may still be running; "
                     "check state before retrying, never re-issue blindly")
    if snap.get("late_result"):
        lines.append("  (a late result landed after the verdict — "
                     "/jobs collect shows it)")
    if delivery is not None:
        if delivery.get("delivered"):
            lines.append("  delivered ✓ — the result already landed in "
                         "this chat")
        else:
            lines.append("  not delivered yet"
                         + (f" ({delivery.get('error', '')[:120]})"
                            if delivery.get("error") else "")
                         + f" — /jobs collect {job_id} shows it here")
    else:
        status = str(snap.get("status") or "")
        if status in ("done", "failed", "presumed-dead"):
            lines.append(f"  /jobs collect {job_id} — show the result here")
    return "\n".join(lines)
