"""Service-bridge sensitive-action gating must fail closed.

Regression cover for the 6b scout D5 defect: substring verb matching
missed ``book_flight`` / ``delete_event`` / ``cancel_orders``, and a
context with no capabilities object skipped the finance check
entirely (fail-open on money movement).
"""

from nomorals.core.policy import Capability, CapabilitySet
from nomorals.tools import services


class _Ctx:
    def __init__(self, capabilities):
        self.capabilities = capabilities
        self.vault = None


class _FakeRegistry:
    """Captures registered tool functions without the full registry."""

    def __init__(self, context):
        self.context = context
        self.tools = {}

    def register(self, name, **_kwargs):
        def deco(fn):
            self.tools[name] = fn
            return fn

        return deco


def _service_call(context):
    registry = _FakeRegistry(context)
    services.register(registry)
    return registry.tools["service_call"]


def test_mutating_actions_are_sensitive():
    for action in (
        "book_flight", "delete_event", "create_event",
        "cancel_orders", "create_order", "send_money",
        "transfer_funds", "withdraw", "update_profile",
        "remove_member", "bookFlight", "delete-event",
    ):
        assert services._is_sensitive(action), action


def test_read_actions_are_not_sensitive():
    for action in (
        "list_orders", "get_payment_methods", "list_books",
        "get_bookmarks", "search_flights", "list_events",
        "get_balance", "list_repos",
    ):
        assert not services._is_sensitive(action), action


def test_finance_granted_fails_closed_without_caps():
    assert services._finance_granted(None) is False
    assert services._finance_granted(_Ctx(None)) is False
    assert services._finance_granted(object()) is False
    assert services._finance_granted(
        _Ctx(CapabilitySet.none())) is False
    assert services._finance_granted(
        _Ctx(CapabilitySet.of(Capability.NET_OUT))) is False


def test_finance_granted_accepts_owner_grants():
    assert services._finance_granted(_Ctx(CapabilitySet.all())) is True
    assert services._finance_granted(
        _Ctx(CapabilitySet.of(Capability.FINANCE))) is True
    assert services._finance_granted(_Ctx({"finance"})) is True
    assert services._finance_granted(_Ctx({"*"})) is True


def test_finance_granted_refuses_broken_grant():
    class _Broken:
        def grants(self, _capability):
            raise RuntimeError("grant store down")

    assert services._finance_granted(_Ctx(_Broken())) is False
    assert services._finance_granted(_Ctx(42)) is False


def test_book_flight_refused_without_caps():
    # The gate runs before connector lookup, so even an unknown
    # connector proves the refusal happens first.
    call = _service_call(_Ctx(None))
    out = call(connector="duffel", action="book_flight", params={})
    assert out["ok"] is False
    assert out["error_code"] == "finance_capability_required"


def test_delete_event_refused_with_net_out_only():
    call = _service_call(_Ctx(CapabilitySet.of(Capability.NET_OUT)))
    out = call(connector="gcalendar", action="delete_event",
               params={"event_id": "x"})
    assert out["ok"] is False
    assert out["error_code"] == "finance_capability_required"


def test_sensitive_action_passes_gate_with_finance():
    call = _service_call(_Ctx(CapabilitySet.all()))
    out = call(connector="nope", action="book_flight", params={})
    # Gate passed; the refusal is now about the connector, proving
    # the finance check did not block an owner-scoped call.
    assert out["ok"] is False
    assert "finance" not in out["error"]


def test_read_action_not_blocked_without_caps():
    call = _service_call(_Ctx(None))
    out = call(connector="nope", action="list_orders", params={})
    assert out["ok"] is False
    assert "finance" not in out["error"]


def test_params_must_be_dict():
    call = _service_call(_Ctx(CapabilitySet.all()))
    for bad in ("event_id=x", ["x"], 42, True):
        out = call(connector="gcalendar", action="list_events",
                   params=bad)
        assert out["ok"] is False
        assert out["error_code"] == "bad_input"
