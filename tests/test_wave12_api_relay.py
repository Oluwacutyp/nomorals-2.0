"""Wave 12E: api/relay surface+docs, console/marketing remainder.

Pins: api.surface docs generation/QA/audit/drift/parallel + the
/api/docs & /api/surface-qa routes; relay /ticket refile+pending
verbs and true-label surface learning; console slash parity,
command learning, handle_many; marketing brain-tool true-label
learning (send gate = denied, never success). No network, no
credentials, fake seams only.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.fixture()
def learned(monkeypatch):
    calls = []

    def fake(department, action, success, *, detail="",
             status=None, latency_ms=None):
        calls.append({"department": department, "action": action,
                      "success": success, "detail": detail,
                      "status": status})
        return {}

    monkeypatch.setattr(
        "nomorals.core.department_learning.record_outcome", fake)
    return calls


# ── api surface ──────────────────────────────────────────────────────

def test_api_surface_qa_names_undocumented_and_public(learned):
    from nomorals.api.surface import _proof_server, docs_qa
    qa = docs_qa(_proof_server())
    assert qa["undocumented"] == ["GET /mystery"]
    assert qa["public_routes"] == ["GET /health"]
    assert qa["ok"] is False
    assert abs(qa["docs_coverage"] - 2 / 3) < 1e-9
    # QA with problems learns as failure, not success
    assert learned[-1]["action"] == "surface_docs_qa"
    assert learned[-1]["success"] is False


def test_api_surface_docs_deterministic_drift_and_many(learned):
    from nomorals.api.surface import (
        _proof_server,
        docs_drift,
        qa_many,
        render_many,
        render_markdown_docs,
    )
    srv = _proof_server()
    docs = render_markdown_docs(srv)
    assert "_(undocumented)_" in docs and "**public**" in docs
    assert docs == render_markdown_docs(srv)
    assert docs_drift(srv, docs)["ok"] is True
    assert docs_drift(srv, docs + "stale")["drifted"] is True
    assert render_many([srv] * 4) == [docs] * 4
    assert [q["route_count"] for q in qa_many([srv] * 3)] == [3] * 3


def test_api_surface_standalone_proof(learned):
    from nomorals.api.surface import main, qa_self_check, self_proof
    assert qa_self_check()["ok"] is True
    assert self_proof()["ok"] is True
    assert main(["doctor"]) == 0


def test_api_department_routes_include_docs_and_surface_qa():
    from nomorals.api.department import _API_ROUTES
    paths = {(m, p) for m, p, _ in _API_ROUTES}
    assert ("GET", "/api/docs") in paths
    assert ("GET", "/api/surface-qa") in paths
    assert all(d.strip() for _, _, d in _API_ROUTES)


def test_api_package_lazy_surface_exports():
    import nomorals.api as api
    assert callable(api.render_markdown_docs)
    assert callable(api.docs_qa)


# ── relay surface ────────────────────────────────────────────────────

class _FakeGitHub:
    def __init__(self):
        self.issues = {}
        self.n = 0

    def create_issue(self, repo, title, body, labels=None):
        self.n += 1
        self.issues[self.n] = {"number": self.n, "state": "open",
                               "html_url": f"https://x/{self.n}"}
        return dict(self.issues[self.n])

    def get_issue(self, repo, number):
        return dict(self.issues[number])

    def list_issue_comments(self, repo, number):
        return []

    def close_issue(self, repo, number):
        self.issues[number]["state"] = "closed"
        return dict(self.issues[number])

    def create_comment(self, repo, number, body):
        return {"id": 1, "html_url": "https://x/c1"}


def _relay_ctx(tmp_path):
    from nomorals.relay.store import TicketRelayStore
    store = TicketRelayStore(tmp_path / "tickets.json")
    ctx = SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path,
                                 workspace_dir=str(tmp_path)),
        extras={}, _ticket_relay_store=store,
        _ticket_github_client=_FakeGitHub(),
        _ticket_send=lambda chat, text: {"ok": True})
    return ctx, store


def _text(msg):
    return getattr(msg, "text", str(msg))


def test_relay_refile_and_pending_verbs(tmp_path, learned):
    from nomorals.relay.surface import VERBS, control_ticket
    assert "refile" in VERBS and "pending" in VERBS
    ctx, store = _relay_ctx(tmp_path)
    # nothing failed / nothing pending: honest quiet success
    out = control_ticket("refile", context=ctx, chat="discord:1")
    assert "no failed tickets" in _text(out)
    out = control_ticket("pending", context=ctx, chat="discord:1")
    assert "delivered 0" in _text(out)
    verbs = {(c["action"], c["success"]) for c in learned
             if c["department"] == "relay"}
    assert ("surface_refile", True) in verbs
    assert ("surface_pending", True) in verbs


def test_relay_surface_learning_true_labels(tmp_path, learned):
    from nomorals.relay.surface import control_ticket
    ctx, _store = _relay_ctx(tmp_path)
    control_ticket("status NOPE", context=ctx, chat="discord:1")
    control_ticket("bogusverb", context=ctx, chat="discord:1")
    control_ticket("open notitle", context=ctx, chat="discord:1")
    by_action = {c["action"]: c for c in learned
                 if c["department"] == "relay"}
    assert by_action["surface_status"]["success"] is False
    assert by_action["surface_bogusverb"]["success"] is False
    assert by_action["surface_open"]["success"] is False


def test_relay_not_connected_is_denied_not_success(tmp_path, learned,
                                                    monkeypatch):
    from nomorals.relay import surface
    ctx, _store = _relay_ctx(tmp_path)
    monkeypatch.setattr(surface, "build_engine", lambda c: None)
    surface.control_ticket("sync", context=ctx, chat="discord:1")
    denied = [c for c in learned if c["action"] == "surface_sync"]
    assert denied and denied[-1]["success"] is False
    assert denied[-1]["status"] == "denied"


# ── console remainder ────────────────────────────────────────────────

def test_console_slash_parity_and_learning(learned):
    from nomorals.console.commands import ConsoleCommands
    cc = ConsoleCommands(lambda: {})
    assert cc.handle("/theme") is not None
    assert cc.handle("theme") is not None
    assert cc.handle("/help") is not None
    assert cc.handle("some chat for the brain") is None
    actions = [c["action"] for c in learned
               if c["department"] == "console"]
    assert actions == ["command_theme", "command_theme",
                       "command_help"]  # brain line records nothing
    assert all(c["success"] for c in learned)


def test_console_handle_many_parallel_ordered(learned):
    from nomorals.console.commands import ConsoleCommands
    cc = ConsoleCommands(lambda: {"uptime_s": 5})
    out = cc.handle_many(["uptime", "tip", "uptime", "help theme",
                          "chat line"])
    assert len(out) == 5
    assert out[0] == out[2] and out[0] is not None
    assert out[4] is None


# ── marketing remainder ──────────────────────────────────────────────

def test_marketing_tool_learning_true_labels(learned, monkeypatch):
    from nomorals.marketing import tools
    assert tools.marketing_action("help")["ok"] is True
    with pytest.raises(ValueError):
        tools.marketing_action("nope")
    monkeypatch.setattr(
        tools, "_send_gate",
        lambda: {"ok": False,
                 "error": "no send backend configured — refusing"})
    refused = tools.marketing_action("send", "process")
    assert refused["ok"] is False
    by_action = {}
    for c in learned:
        if c["department"] == "marketing":
            by_action.setdefault(c["action"], []).append(c)
    assert by_action["tool_help"][-1]["success"] is True
    assert by_action["tool_nope"][-1]["success"] is False
    gate = by_action["tool_send"][-1]
    assert gate["success"] is False and gate["status"] == "denied"
