"""A2A SPEC SERVER — Devon discoverable and callable by peer agents.

The inbound counterpart to ``nomorals/tools/a2a_client.py`` (Devon
calling peers) built on the pure substrate in
``nomorals/agents/a2a_peer.py`` (self-card, attenuation grants,
inbound task gate), which until now had no server consuming it:
no peer could fetch Devon's card or send her a task.

Routes (mounted by :func:`register_a2a`, only when the operator
enables ``a2a.server_enabled`` with an endpoint URL):

* ``GET /.well-known/agent-card.json`` — the A2A 1.0 Agent Card
  (``build_self_card``; skills are exactly the declared
  capabilities, authority ceiling clamped below ``owner``).
  Bearer-gated like every non-public route: this API's public
  routes are static liveness only, so discovery is for
  authenticated peers, named here rather than silently widened.
* ``GET /.well-known/agent.json`` — legacy card path, same card.
* ``POST /a2a`` — JSON-RPC 2.0: ``SendMessage`` / ``GetTask`` /
  ``ListTasks`` / ``CancelTask`` (1.0 PascalCase) and the pre-1.0
  ``message/send`` / ``tasks/get`` / ``tasks/list`` /
  ``tasks/cancel`` spellings. Streaming is NOT offered (the card
  says ``streaming: false``); a stream call is refused by name.

Authority: a task runs only inside a verified attenuation chain
(``inbound_task_gate``) whose final holder is Devon, for a
declared capability the grant carries, at/under the granted
authority/scope/budget. No grants configured, or no executor
wired, means every task is ``TASK_STATE_REJECTED`` with the
reason named in the status message — never a fake completion.
The executor is injected (``executor(text, skill, context_id)``
-> reply text); wiring it to a brain turn under a peer principal
is the named slice-2 residual, as is operator grant provisioning.

Garbage is a JSON-RPC error naming the field (``-32602``), unknown
methods ``-32601``, unknown tasks ``-32001``; task state is
bounded (``max_tasks``, oldest terminal evicted first, eviction
never drops a live task silently — a full store of live tasks
refuses new sends by name).
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

from ..agents.a2a_peer import Grant, PeerError, build_self_card, inbound_task_gate
from ..agents.agent_directory import AgentDescriptor, AgentKind, Authority, Presence

__all__ = ["A2AServer", "register_a2a"]

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
TASK_NOT_FOUND = -32001
TASK_NOT_CANCELABLE = -32002

_METHODS = {
    "SendMessage": "send", "message/send": "send",
    "GetTask": "get", "tasks/get": "get",
    "ListTasks": "list", "tasks/list": "list",
    "CancelTask": "cancel", "tasks/cancel": "cancel",
}
_STREAM_METHODS = {"SendStreamingMessage", "message/stream",
                   "SubscribeToTask", "tasks/resubscribe"}
_TERMINAL = {"TASK_STATE_COMPLETED", "TASK_STATE_FAILED",
             "TASK_STATE_CANCELED", "TASK_STATE_REJECTED"}


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _bad(field: str, want: str) -> _RpcError:
    return _RpcError(INVALID_PARAMS, f"bad_input: {field} must be {want}")


class A2AServer:
    """Transport-agnostic A2A server core; see module docstring."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        descriptor: Optional[AgentDescriptor] = None,
        name: str = "Devon",
        description: str = "Devon, a peer agent (Nomorals).",
        version: str = "2.0",
        executor: Optional[Callable[[str, Optional[str], str], str]] = None,
        grants: Sequence[Grant] = (),
        clock: Callable[[], float] = time.time,
        max_tasks: int = 256,
    ) -> None:
        self.descriptor = descriptor or AgentDescriptor(
            agent_id="devon", kind=AgentKind.INTERNAL,
            capabilities=frozenset(), transports=frozenset({"a2a_jsonrpc"}),
            authority=Authority.READ_ONLY, presence=Presence.READY,
            source="a2a_server")
        self.endpoint_url = endpoint_url
        self.name = name
        self.description = description
        self.version = version
        self.executor = executor
        self.grants = tuple(grants)
        self.clock = clock
        if isinstance(max_tasks, bool) or not isinstance(max_tasks, int) \
                or max_tasks < 1:
            raise ValueError("max_tasks must be an int >= 1")
        self.max_tasks = max_tasks
        self._tasks: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        # Validate the card eagerly: a bad endpoint/name fails at
        # mount time, not on the first peer fetch.
        self.card()

    # -- card ------------------------------------------------------
    def card(self) -> dict[str, Any]:
        card = build_self_card(
            self.descriptor, name=self.name,
            description=self.description, version=self.version,
            endpoint_url=self.endpoint_url, streaming=False,
            push_notifications=False)
        card["securitySchemes"] = {
            "bearer": {"type": "http", "scheme": "bearer"}}
        card["securityRequirements"] = [{"bearer": []}]
        return card

    # -- JSON-RPC plumbing -----------------------------------------
    @staticmethod
    def _ok(msg_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _err(msg_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message}}

    def handle(self, body: Any) -> Any:
        """One JSON-RPC object, or a batch list of them."""
        if isinstance(body, list):
            if not body:
                return self._err(None, INVALID_REQUEST,
                                 "bad_input: empty batch")
            return [self.handle(item) for item in body]
        if not isinstance(body, dict):
            return self._err(None, INVALID_REQUEST,
                             "bad_input: body must be a JSON-RPC object")
        msg_id = body.get("id")
        if body.get("jsonrpc") != "2.0":
            return self._err(msg_id, INVALID_REQUEST,
                             "bad_input: jsonrpc must be '2.0'")
        method = body.get("method")
        if not isinstance(method, str) or not method:
            return self._err(msg_id, INVALID_REQUEST,
                             "bad_input: method must be a non-empty string")
        if method in _STREAM_METHODS:
            return self._err(
                msg_id, METHOD_NOT_FOUND,
                f"streaming_not_offered: {method} (card streaming=false)")
        verb = _METHODS.get(method)
        if verb is None:
            return self._err(msg_id, METHOD_NOT_FOUND,
                             f"method_not_found: {method}")
        params = body.get("params", {})
        if not isinstance(params, dict):
            return self._err(msg_id, INVALID_PARAMS,
                             "bad_input: params must be an object")
        try:
            result = getattr(self, f"_do_{verb}")(params)
        except _RpcError as exc:
            return self._err(msg_id, exc.code, exc.message)
        except PeerError as exc:
            return self._err(msg_id, INVALID_PARAMS,
                             f"bad_input: {exc}")
        except Exception as exc:  # noqa: BLE001 - never leak internals
            return self._err(msg_id, INTERNAL_ERROR,
                             f"internal_error: {type(exc).__name__}")
        return self._ok(msg_id, result)

    # -- helpers -----------------------------------------------------
    def _now_iso(self) -> str:
        return datetime.fromtimestamp(
            self.clock(), tz=timezone.utc).isoformat()

    @staticmethod
    def _message_text(message: Any) -> str:
        if not isinstance(message, dict):
            raise _bad("params.message", "an object")
        parts = message.get("parts")
        if not isinstance(parts, list) or not parts:
            raise _bad("params.message.parts", "a non-empty list")
        texts = []
        for part in parts:
            if not isinstance(part, dict):
                raise _bad("params.message.parts[]", "objects")
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                texts.append(text.strip())
            elif "data" in part or "url" in part or "raw" in part \
                    or "file" in part:
                raise _RpcError(
                    INVALID_PARAMS,
                    "unsupported_part: only text parts are accepted "
                    "(card defaultInputModes text/plain)")
            else:
                raise _bad("params.message.parts[].text",
                           "a non-empty string")
        return "\n".join(texts)

    def _new_task(self, context_id: str, text: str) -> dict[str, Any]:
        with self._lock:
            if len(self._tasks) >= self.max_tasks:
                terminal = [tid for tid, t in self._tasks.items()
                            if t["status"]["state"] in _TERMINAL]
                if not terminal:
                    raise _RpcError(
                        INTERNAL_ERROR,
                        f"task_store_full: {self.max_tasks} live tasks")
                for tid in terminal[:len(self._tasks) - self.max_tasks + 1]:
                    del self._tasks[tid]
            task_id = uuid.uuid4().hex
            task = {
                "id": task_id,
                "contextId": context_id,
                "status": {"state": "TASK_STATE_SUBMITTED",
                           "timestamp": self._now_iso()},
                "history": [{
                    "messageId": uuid.uuid4().hex, "role": "ROLE_USER",
                    "parts": [{"text": text}],
                    "contextId": context_id, "taskId": task_id}],
                "artifacts": [],
                "kind": "task",
            }
            self._tasks[task_id] = task
            return task

    def _finish(self, task: dict[str, Any], state: str,
                reply: Optional[str] = None) -> dict[str, Any]:
        task["status"] = {"state": state, "timestamp": self._now_iso()}
        if reply:
            task["status"]["message"] = {
                "messageId": uuid.uuid4().hex, "role": "ROLE_AGENT",
                "parts": [{"text": reply}],
                "contextId": task["contextId"], "taskId": task["id"]}
            if state == "TASK_STATE_COMPLETED":
                task["artifacts"] = [{
                    "artifactId": uuid.uuid4().hex, "name": "reply",
                    "parts": [{"text": reply}]}]
        return task

    # -- verbs -------------------------------------------------------
    def _do_send(self, params: dict[str, Any]) -> dict[str, Any]:
        message = params.get("message")
        text = self._message_text(message)
        context_id = message.get("contextId") or uuid.uuid4().hex
        if not isinstance(context_id, str) or not context_id.strip():
            raise _bad("params.message.contextId", "a non-empty string")
        metadata = params.get("metadata") or {}
        if not isinstance(metadata, dict):
            raise _bad("params.metadata", "an object")
        skill = metadata.get("skill", params.get("skill"))
        if skill is not None and (not isinstance(skill, str)
                                  or not skill.strip()):
            raise _bad("metadata.skill", "a non-empty string")
        scope = metadata.get("scope", [])
        if not isinstance(scope, list) or not all(
                isinstance(s, str) for s in scope):
            raise _bad("metadata.scope", "a list of strings")
        cost = metadata.get("cost", 0.0)
        if isinstance(cost, bool) or not isinstance(cost, (int, float)):
            raise _bad("metadata.cost", "a number")
        authority = metadata.get("authority", "read_only")
        if not isinstance(authority, str):
            raise _bad("metadata.authority", "a string")
        task = self._new_task(context_id, text)
        if self.executor is None:
            return self._finish(
                task, "TASK_STATE_REJECTED",
                "executor_not_configured: no executor wired on this "
                "server; task not run")
        if not self.grants:
            return self._finish(
                task, "TASK_STATE_REJECTED",
                "no_grants_configured: inbound tasks need a verified "
                "attenuation chain; task not run")
        capability = skill
        if capability is None:
            if len(self.descriptor.capabilities) == 1:
                capability = next(iter(self.descriptor.capabilities))
            else:
                return self._finish(
                    task, "TASK_STATE_REJECTED",
                    "skill_required: name metadata.skill (declared: "
                    + (", ".join(sorted(self.descriptor.capabilities))
                       or "none") + ")")
        verdict = inbound_task_gate(
            self.descriptor, self.grants, capability=capability,
            authority=authority, scope=scope, cost=float(cost),
            now_s=self.clock())
        if not verdict.accepted:
            return self._finish(
                task, "TASK_STATE_REJECTED",
                "gate_refused: " + "; ".join(verdict.reasons))
        task["status"] = {"state": "TASK_STATE_WORKING",
                          "timestamp": self._now_iso()}
        try:
            reply = self.executor(text, capability, context_id)
        except Exception as exc:  # noqa: BLE001 - named, not leaked
            return self._finish(
                task, "TASK_STATE_FAILED",
                f"executor_failed: {type(exc).__name__}")
        if not isinstance(reply, str) or not reply.strip():
            return self._finish(
                task, "TASK_STATE_FAILED",
                "executor_failed: empty reply")
        return self._finish(task, "TASK_STATE_COMPLETED", reply.strip())

    def _task_or_raise(self, params: dict[str, Any]) -> dict[str, Any]:
        task_id = params.get("id", params.get("taskId"))
        if not isinstance(task_id, str) or not task_id.strip():
            raise _bad("params.id", "a non-empty string")
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            raise _RpcError(TASK_NOT_FOUND,
                            f"task_not_found: {task_id}")
        return task

    def _do_get(self, params: dict[str, Any]) -> dict[str, Any]:
        return self._task_or_raise(params)

    def _do_list(self, params: dict[str, Any]) -> dict[str, Any]:
        page_size = params.get("pageSize", 50)
        if isinstance(page_size, bool) \
                or not isinstance(page_size, int) or page_size < 1:
            raise _bad("params.pageSize", "an int >= 1")
        context_id = params.get("contextId")
        if context_id is not None and not isinstance(context_id, str):
            raise _bad("params.contextId", "a string")
        with self._lock:
            tasks = list(self._tasks.values())
        if context_id:
            tasks = [t for t in tasks if t["contextId"] == context_id]
        total = len(tasks)
        page = tasks[:min(page_size, 100)]
        return {"tasks": page, "totalSize": total,
                "pageSize": len(page), "nextPageToken": ""}

    def _do_cancel(self, params: dict[str, Any]) -> dict[str, Any]:
        task = self._task_or_raise(params)
        if task["status"]["state"] in _TERMINAL:
            raise _RpcError(
                TASK_NOT_CANCELABLE,
                f"task_not_cancelable: {task['id']} is "
                f"{task['status']['state']}")
        return self._finish(task, "TASK_STATE_CANCELED",
                            "canceled by peer request")


def register_a2a(api_server: Any, a2a: A2AServer) -> None:
    """Mount the card + JSON-RPC routes on an APIServer.

    Non-public on purpose (see module docstring): the API's bearer
    principal check runs first, matching the card's advertised
    bearer scheme.
    """
    api_server._a2a_server = a2a  # noqa: SLF001 - mount record
    batch_routes = getattr(api_server, "_batch_routes", None)
    if batch_routes is not None:
        batch_routes.add(("POST", "/a2a"))

    @api_server.route(
        "GET", "/.well-known/agent-card.json",
        description="A2A 1.0 Agent Card (bearer-gated discovery).")
    def a2a_card(body: dict[str, Any],
                 query: dict[str, str]) -> dict[str, Any]:
        _ = body, query
        return a2a.card()

    @api_server.route(
        "GET", "/.well-known/agent.json",
        description="Legacy A2A Agent Card path (same card).")
    def a2a_card_legacy(body: dict[str, Any],
                        query: dict[str, str]) -> dict[str, Any]:
        _ = body, query
        return a2a.card()

    @api_server.route(
        "POST", "/a2a",
        description="A2A JSON-RPC 2.0 endpoint (SendMessage, GetTask, "
                    "ListTasks, CancelTask; pre-1.0 spellings too). "
                    "Tasks run only inside a verified grant chain.")
    def a2a_endpoint(body: Any, query: dict[str, str]) -> Any:
        _ = query
        return a2a.handle(body)
