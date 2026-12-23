"""Same-tab hand-off: one live tab, two drivers, never at once.

The problem it solves: ``/browser give`` used to start Devon on the
SAME URL in HER OWN tab, because the run loop owns its thread and its
tab and Playwright's sync API is thread-bound — a tab created on the
command thread cannot be driven from the job thread. The owner's tab
stayed open and untouched, and a login the owner earned only carried
by cookie, not by state.

The fix: the tab lives on ONE dedicated owner thread for its whole
life, and every Playwright call — whoever makes it — is marshalled
onto that thread through a queue (:class:`SharedTab`). The tab is
created on the owner thread too (``service.open_rendered_tab`` runs
there), so no Playwright object is ever touched from another thread.
The owner keeps driving through the Node live view (CDP, which never
touches Playwright at all); Devon drives through the marshalled
proxy; both see the SAME tab, SAME cookies, SAME login, SAME page
state. No second tab is ever opened.

One control holder at a time (:class:`TabControlLease`): the holder
is ``"owner"``, ``"agent"`` or ``"idle"``. Mutating calls (navigate,
click, fill, type, key, scroll, ...) only run while the caller holds
the lease; a call from anyone else raises :class:`ControlError`
instead of fighting for the mouse. Reads (url, title, text,
snapshot, screenshot) are observe-only and always allowed — the
takeover verdict and the live view read them while either side
drives. Every hand-over is recorded (who, when, which goal) in the
lease's handover log and mirrored to the session audit trail by the
caller.

Threading rules, stated once:
- the owner thread is the ONLY thread that ever calls the wrapped
  tab (or the service's open/close for it);
- callers block on the result queue with a timeout (default 60s —
  a page load can take a while; a stuck tab fails loudly instead
  of hanging the caller forever);
- an exception on the owner thread is re-raised on the caller
  (same type name + message, chained);
- closing the SharedTab closes the tab on the owner thread, then
  stops the thread. A SharedTab whose thread died refuses calls
  honestly instead of queueing into the void.

Stdlib only. No imports from agents/ or tools/ (browser/ is L4).
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Any, Callable

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "ControlError",
    "SharedTab",
    "TabControlLease",
]

#: Who may hold a tab's control lease.
HOLDER_OWNER = "owner"
HOLDER_AGENT = "agent"
HOLDER_IDLE = "idle"
HOLDERS = (HOLDER_OWNER, HOLDER_AGENT, HOLDER_IDLE)

#: Reads that never need the lease (observe-only: they change
#: nothing in the page, so the viewer, the verdict and the other
#: side may all read while one side drives).
READ_METHODS = frozenset({
    "url", "title", "html", "text", "snapshot", "links", "markdown",
    "screenshot", "screenshot_bytes", "screenshot_png",
    "console_messages", "network_requests", "dialogs",
    "describe_fields", "state", "to_dict", "cookies",
    "check_captcha", "element_box", "frames_html",
})

#: The default wait for one marshalled call (a page load can be
#: slow; a stuck tab still fails loudly at the deadline).
DEFAULT_CALL_TIMEOUT_S = 60.0


class ControlError(RuntimeError):
    """A tab action was refused: the caller does not hold control.

    The message names the current holder, so the owner (or Devon)
    can tell "Devon is driving" from "nobody holds it" from "the
    tab is closed" — never a bare refusal.
    """


class TabControlLease:
    """One control holder at a time, with a handover record.

    ``holder`` is ``"owner"`` / ``"agent"`` / ``"idle"``. Only the
    current holder may release, and only an idle lease (or the
    current holder re-acquiring) may be acquired — a hand-over is
    always release-then-acquire, so two drivers can never act at
    once. Every transition is appended to :attr:`handover_log`
    (``{"ts", "from", "to", "by", "note"}``) for the audit trail.
    """

    def __init__(self, *, holder: str = HOLDER_OWNER,
                 clock: Callable[[], float] | None = None) -> None:
        if holder not in HOLDERS:
            raise ValueError(f"unknown holder {holder!r}")
        self._clock = clock or time.time
        self._lock = threading.Lock()
        self._holder = holder
        self.handover_log: list[dict[str, Any]] = [{
            "ts": self._clock(), "from": HOLDER_IDLE, "to": holder,
            "by": "open", "note": "tab opened",
        }]

    @property
    def holder(self) -> str:
        with self._lock:
            return self._holder

    def acquire(self, holder: str, *, by: str = "",
                note: str = "") -> bool:
        """Take control. True when the lease is now held by
        ``holder``; False when someone else holds it (the caller
        must not act — it may retry after a hand-back)."""
        if holder not in HOLDERS or holder == HOLDER_IDLE:
            raise ValueError(
                f"cannot acquire the lease as {holder!r}")
        with self._lock:
            if self._holder not in (HOLDER_IDLE, holder):
                return False
            previous = self._holder
            self._holder = holder
            self.handover_log.append({
                "ts": self._clock(), "from": previous, "to": holder,
                "by": by or holder, "note": note or "",
            })
            return True

    def release(self, holder: str, *, by: str = "",
                note: str = "") -> bool:
        """Give control up. True when released (or already idle);
        False when ``holder`` does not hold the lease — a driver
        may never release another driver's lease."""
        with self._lock:
            if self._holder == HOLDER_IDLE:
                return True
            if self._holder != holder:
                return False
            previous = self._holder
            self._holder = HOLDER_IDLE
            self.handover_log.append({
                "ts": self._clock(), "from": previous,
                "to": HOLDER_IDLE, "by": by or holder,
                "note": note or "",
            })
            return True

    def handover(self, from_holder: str, to_holder: str, *,
                 by: str = "", note: str = "") -> bool:
        """One atomic hand-over: release ``from_holder`` and
        acquire ``to_holder``. True when the lease now belongs to
        ``to_holder``; False when ``from_holder`` did not hold it
        — nothing changes, so no half hand-over can strand the
        tab between drivers."""
        if to_holder not in HOLDERS or to_holder == HOLDER_IDLE:
            raise ValueError(
                f"cannot hand over to {to_holder!r}")
        with self._lock:
            if self._holder != from_holder:
                return False
            self.handover_log.append({
                "ts": self._clock(), "from": from_holder,
                "to": to_holder, "by": by or from_holder,
                "note": note or "",
            })
            self._holder = to_holder
            return True

    def require(self, holder: str) -> None:
        """Raise :class:`ControlError` unless ``holder`` holds the
        lease right now. Mutating tab calls go through here."""
        current = self.holder
        if current != holder:
            raise ControlError(
                f"control is held by {current!r}, not {holder!r} — "
                "hand the tab over first (one driver at a time)")


class _Call:
    """One marshalled call: the work + where the answer goes.

    ``priority`` orders the owner-thread queue (close > owner/read >
    mutation, aging below the close band so nothing starves);
    ``deadline`` is when the caller stops waiting — a call still
    queued past it is SKIPPED, never executed late (a click landing
    a minute after its caller gave up is a side effect nobody
    asked for anymore); ``mutating`` calls re-check the lease at
    execution time, not just queue time.
    """

    __slots__ = ("fn", "args", "kwargs", "result", "priority",
                 "deadline", "mutating", "enqueued_at", "seq")

    def __init__(self, fn: Any, args: tuple[Any, ...],
                 kwargs: dict[str, Any], *, priority: int = 0,
                 deadline: float = 0.0, mutating: bool = False,
                 seq: int = 0) -> None:
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.result: queue.Queue = queue.Queue(maxsize=1)
        self.priority = int(priority)
        self.deadline = float(deadline or 0.0)
        self.mutating = bool(mutating)
        self.enqueued_at = time.monotonic()
        self.seq = int(seq)


class _CallQueue:
    """Priority queue for the tab owner thread, with aging."""

    def __init__(self) -> None:
        self._items: list[_Call] = []
        self._cond = threading.Condition()
        self._seq = 0

    def put(self, call: _Call) -> None:
        with self._cond:
            self._seq += 1
            call.seq = self._seq
            self._items.append(call)
            self._cond.notify_all()

    def get(self, timeout: float = 0.2) -> _Call:
        with self._cond:
            if not self._items:
                self._cond.wait(timeout=timeout)
            if not self._items:
                raise queue.Empty
            now = time.monotonic()
            def eff(c: _Call) -> float:
                if c.priority >= 100:
                    return float(c.priority)
                aged = c.priority + (now - c.enqueued_at) / 5.0
                return min(99.0, aged)
            best = min(range(len(self._items)),
                       key=lambda i: (-eff(self._items[i]),
                                      self._items[i].seq))
            return self._items.pop(best)

    def drain_pending(self) -> list[_Call]:
        with self._cond:
            items, self._items = self._items, []
            return items

    def depth(self) -> int:
        with self._cond:
            return len(self._items)


class SharedTab:
    """One live tab, driven from any thread, owned by exactly one.

    The wrapped tab (a :class:`RenderedTab`, an
    :class:`AttachedPageTab`, or a test fake) is only ever touched
    on the owner thread. Every attribute access that is a method
    call is marshalled there; ``url`` / ``title`` / ``tab_id`` are
    marshalled reads too (they are plain attributes on a real tab,
    but reading them through the queue keeps cross-thread reads
    honest when the page is mid-navigation).

    The proxy enforces the lease for MUTATING calls: before the
    call is queued, :meth:`TabControlLease.require` runs for the
    lease's ``agent`` holder — Devon is the only Playwright caller
    (the owner drives over CDP, never through this proxy), so a
    mutating call while the owner holds the lease raises
    :class:`ControlError` instead of racing the owner's mouse.
    Reads (see :data:`READ_METHODS`) skip the lease check.
    ``as_agent`` is the run loop's bracket: acquire on entry,
    release on exit, so a run that dies mid-step never strands
    the lease with Devon.
    """

    def __init__(self, tab: Any, *, owner_thread_name: str = "",
                 call_timeout_s: float = DEFAULT_CALL_TIMEOUT_S,
                 lease: TabControlLease | None = None) -> None:
        self._tab = tab
        self._timeout = max(1.0, float(call_timeout_s))
        self.lease = lease or TabControlLease()
        self.stats = {"calls": 0, "errors": 0, "skipped_expired": 0,
                      "lease_refused": 0, "timeouts": 0}
        self._queue = _CallQueue()
        self._closed = threading.Event()
        self._thread = threading.Thread(
            target=self._owner_loop, daemon=True,
            name=(owner_thread_name or
                  f"shared-tab-{getattr(tab, 'tab_id', '') or 'tab'}"))
        self._thread.start()
        # Cache the tab id at wrap time: it never changes, and the
        # service needs it to close the tab without a round-trip.
        try:
            self._tab_id = str(getattr(tab, "tab_id", "") or "")
        except Exception:  # noqa: BLE001 - id is best-effort
            self._tab_id = ""

    # -- construction ---------------------------------------------------------
    @classmethod
    def open(cls, service: Any, session_name: str, url: str = "",
             *, proxy: str = "", call_timeout_s: float = DEFAULT_CALL_TIMEOUT_S,
             **open_kwargs: Any) -> "SharedTab":
        """Open a rendered tab on its own owner thread.

        ``service.open_rendered_tab`` runs ON the owner thread, so
        the Playwright objects are born there and never leave it.
        The call blocks until the tab is open (or the open fails —
        the error is re-raised here, on the caller).
        """
        holder: dict[str, Any] = {}

        def _open() -> Any:
            tab = service.open_rendered_tab(
                session_name, url, proxy=proxy, **open_kwargs)
            holder["tab"] = tab
            return tab

        shared = cls.__new__(cls)
        shared._tab = None
        shared._timeout = max(1.0, float(call_timeout_s))
        shared.lease = TabControlLease()
        shared.stats = {"calls": 0, "errors": 0, "skipped_expired": 0,
                        "lease_refused": 0, "timeouts": 0}
        shared._queue = _CallQueue()
        shared._closed = threading.Event()
        shared._thread = threading.Thread(
            target=shared._owner_loop, daemon=True,
            name=f"shared-tab-{session_name}")
        shared._thread.start()
        try:
            shared.call(_open)
        except Exception:
            shared.close()
            raise
        tab = holder["tab"]
        shared._tab = tab
        try:
            shared._tab_id = str(getattr(tab, "tab_id", "") or "")
        except Exception:  # noqa: BLE001 - id is best-effort
            shared._tab_id = ""
        return shared

    @classmethod
    def wrap(cls, tab: Any, *,
             call_timeout_s: float = DEFAULT_CALL_TIMEOUT_S,
             lease: TabControlLease | None = None) -> "SharedTab":
        """Wrap an already-open tab (tests, or a tab the caller
        opened on a thread that is about to go away — the wrapped
        tab is still only touched on the owner thread from here
        on)."""
        return cls(tab, call_timeout_s=call_timeout_s, lease=lease)

    # -- owner thread -----------------------------------------------------------
    #: Sentinel queued to stop the owner loop (after any close call).
    _STOP = object()

    def _owner_loop(self) -> None:
        while True:
            try:
                call = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if call.fn is self._STOP:
                return
            if call.deadline and time.monotonic() > call.deadline:
                self.stats["skipped_expired"] += 1
                call.result.put(("error", ControlError(
                    "tab call expired in queue — skipped, not "
                    "executed late")))
                continue
            if call.mutating:
                # Lease re-check at EXECUTION: a mutation queued
                # while the agent held the lease must not land after
                # the owner took the tab back.
                try:
                    self.lease.require(HOLDER_AGENT)
                except ControlError as exc:
                    self.stats["lease_refused"] += 1
                    call.result.put(("error", exc))
                    continue
            try:
                fn = call.fn
                if isinstance(fn, str):
                    target = getattr(self._tab, fn)
                    outcome = target(*call.args, **call.kwargs)
                elif callable(fn):
                    outcome = fn(*call.args, **call.kwargs)
                else:
                    raise TypeError(f"not callable: {fn!r}")
                self.stats["calls"] += 1
                call.result.put(("ok", outcome))
            except BaseException as exc:  # noqa: BLE001 - re-raised
                self.stats["errors"] += 1
                call.result.put(("error", exc))

    def call(self, fn: Any, *args: Any, priority: int = 0,
             owner: bool = False, mutating: bool = False,
             **kwargs: Any) -> Any:
        """Run ``fn`` on the owner thread and return its result.

        ``fn`` is a method name on the wrapped tab, or any
        callable (a service close, a lambda). Raises
        :class:`ControlError` when the owner thread is gone.
        """
        if self._closed.is_set() or not self._thread.is_alive():
            raise ControlError(
                "the tab's owner thread is gone — the tab is closed")
        work = _Call(fn, args, kwargs,
                     priority=50 if owner else priority,
                     deadline=time.monotonic() + self._timeout,
                     mutating=mutating)
        self._queue.put(work)
        try:
            kind, value = work.result.get(timeout=self._timeout)
        except queue.Empty as exc:
            self.stats["timeouts"] += 1
            raise ControlError(
                f"tab call {fn!r} timed out after "
                f"{self._timeout:g}s — the tab may be stuck") from exc
        if kind == "error":
            raise value
        return value

    def close(self) -> None:
        """Close the tab on the owner thread, then stop the thread.

        Best-effort and idempotent: a second close is a no-op,
        and a dead owner thread never raises here. The tab object
        is captured in the queued closure (not re-read from
        ``self._tab``, which is cleared first).
        """
        if self._closed.is_set():
            return
        self._closed.set()
        tab, self._tab = self._tab, None
        # Pending callers fail fast instead of waiting out their
        # full call timeout behind a closing tab.
        for pending in self._queue.drain_pending():
            try:
                pending.result.put_nowait(("error", ControlError(
                    "tab closed while the call was queued")))
            except queue.Full:
                pass
        if tab is not None and self._thread.is_alive():
            work = _Call(lambda tab=tab: tab.close(), (), {},
                         priority=100)
            self._queue.put(work)
            try:
                work.result.get(timeout=10)
            except queue.Empty:
                pass
            except Exception:  # noqa: BLE001 - close never raises
                _log.debug("shared tab close failed", exc_info=True)
        self._queue.put(_Call(self._STOP, (), {}, priority=100))
        self._thread.join(timeout=5)

    def queue_depth(self) -> int:
        return self._queue.depth()

    def metrics(self) -> dict[str, Any]:
        return {**self.stats, "queue_depth": self.queue_depth(),
                "holder": self.lease.holder,
                "closed": self._closed.is_set()}

    # -- lease-guarded proxy ----------------------------------------------------
    @property
    def tab_id(self) -> str:
        return self._tab_id

    @property
    def url(self) -> str:
        if self._tab is None:
            return ""
        try:
            return str(self._read_attr("url"))
        except Exception:  # noqa: BLE001 - url reads are data
            return ""

    @property
    def title(self) -> str:
        if self._tab is None:
            return ""
        try:
            return str(self._read_attr("title"))
        except Exception:  # noqa: BLE001 - title reads are data
            return ""

    @property
    def cdp_http_url(self) -> str:
        """The tab's CDP HTTP endpoint for the Node transport, or
        "" when the tab has none (a fake, or a tab that never
        launched a browser). Read through the queue like url."""
        if self._tab is None:
            return ""
        try:
            value = self._read_attr("cdp_http_url")
        except Exception:  # noqa: BLE001 - cdp reads are data
            return ""
        if callable(value):
            try:
                return str(self.call(value))
            except Exception:  # noqa: BLE001 - cdp reads are data
                return ""
        return str(value or "")

    def _read_attr(self, name: str) -> Any:
        """Read a (possibly plain) attribute on the owner thread.

        The tab object is captured at queue time — ``self._tab``
        may be cleared by close() before the owner thread runs.
        """
        tab = self._tab
        if tab is None or self._closed.is_set() \
                or not self._thread.is_alive():
            raise ControlError("the tab is closed")
        work = _Call(lambda tab=tab: getattr(tab, name), (), {},
                     priority=5,
                     deadline=time.monotonic() + self._timeout)
        self._queue.put(work)
        try:
            kind, value = work.result.get(timeout=self._timeout)
        except queue.Empty as exc:
            raise ControlError(
                f"tab read {name!r} timed out") from exc
        if kind == "error":
            raise value
        return value

    def __getattr__(self, name: str) -> Any:
        # Only method calls arrive here (url/title/tab_id/cdp are
        # real properties above). A missing attribute on the
        # wrapped tab must raise AttributeError — the takeover
        # adapter probes for optional methods with getattr defaults.
        if name.startswith("_"):
            raise AttributeError(name)
        tab = object.__getattribute__(self, "_tab")
        if tab is None:
            raise AttributeError(name)
        try:
            attr = getattr(tab, name)
        except AttributeError:
            raise
        if not callable(attr):
            # A plain attribute read through the queue.
            return self._read_attr(name)
        if name in READ_METHODS:
            def _read_call(*args: Any, **kwargs: Any) -> Any:
                return self.call(name, *args, priority=5, **kwargs)
            return _read_call

        def _guarded_call(*args: Any, **kwargs: Any) -> Any:
            # Devon is the only Playwright caller: a mutating call
            # needs her lease, or it never reaches the tab.
            self.lease.require(HOLDER_AGENT)
            return self.call(name, *args, mutating=True, **kwargs)
        return _guarded_call

    # -- agent bracket ------------------------------------------------------------
    def acquire_for_agent(self, *, by: str = "",
                          note: str = "") -> bool:
        """Hand the tab to Devon: the lease moves owner -> agent,
        or idle -> agent (a parked tab starts from idle — the
        owner tapped Done and nobody holds it). False when the
        owner still holds it (Devon must wait for a hand-back,
        never act anyway). True when Devon already holds it."""
        if self.lease.holder == HOLDER_IDLE:
            return self.lease.acquire(HOLDER_AGENT, by=by or "owner",
                                      note=note)
        return self.lease.handover(HOLDER_OWNER, HOLDER_AGENT,
                                   by=by or "owner", note=note)

    def release_from_agent(self, *, by: str = "",
                           note: str = "") -> bool:
        """Hand the tab back: the lease moves agent -> owner.
        False when Devon does not hold it."""
        return self.lease.handover(HOLDER_AGENT, HOLDER_OWNER,
                                   by=by or "agent", note=note)

    def park(self, *, by: str = "", note: str = "") -> bool:
        """Park the tab idle: whoever holds it gives it up. Used
        when the owner taps Done — the tab waits, nobody drives."""
        holder = self.lease.holder
        if holder == HOLDER_IDLE:
            return True
        return self.lease.release(holder, by=by or holder,
                                  note=note or "parked")

    def hand_back(self, *, by: str = "", note: str = "") -> bool:
        """The owner takes the tab back from Devon (the takeover
        path): agent -> owner in one atomic hand-over."""
        return self.release_from_agent(by=by or "owner",
                                       note=note or "owner took over")
