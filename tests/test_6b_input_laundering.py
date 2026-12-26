"""6b D3/D4 pins: health/finance brain-tool input laundering.

Garbage must refuse by name (bad_input) before any store is
touched: amount=True must not log ₦1, confirmed="false" must not
satisfy the live-order gate, days=0/garbage must not widen a
window, and unknown actions/kwargs must not fall through to a
default verb.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from nomorals.finance import tools as fin
from nomorals.tools import health_standalone as health_mod


class _CaptureRegistry:
    def __init__(self) -> None:
        self.fns: dict = {}
        self.context = None

    def register(self, name, **kwargs):
        def deco(fn):
            self.fns[name] = fn
            return fn
        return deco


def _fin_fns() -> dict:
    cap = _CaptureRegistry()
    fin.register(cap)
    return cap.fns


def _health_fn():
    cap = _CaptureRegistry()
    health_mod.register(cap)
    return cap.fns["health"]


# --- health (D3) -----------------------------------------------------

def test_health_garbage_days_refuses_not_widens():
    fn = _health_fn()
    with mock.patch.object(health_mod, "health_action") as act:
        for bad in (True, "garbage", -1, 1.5, [7]):
            out = fn(action="summary", days=bad)
            assert out["ok"] is False and out["error"] == "bad_input", bad
        act.assert_not_called()


def test_health_non_str_action_and_unknown_kwarg_refuse():
    fn = _health_fn()
    with mock.patch.object(health_mod, "health_action") as act:
        assert fn(action=7)["error"] == "bad_input"
        assert fn(action="status", bogus=1)["error"] == "bad_input"
        assert fn(action="log", text=7)["error"] == "bad_input"
        act.assert_not_called()


def test_health_valid_and_documented_zero_pass_through():
    fn = _health_fn()
    with mock.patch.object(health_mod, "health_action",
                           return_value={"ok": True}) as act:
        assert fn(action="summary", days=0, limit=0)["ok"] is True
        assert act.call_args.kwargs["days"] == 0
        assert fn(action="summary", days="7")["ok"] is True
        assert act.call_args.kwargs["days"] == 7
        # None limit used to widen to all rows; now the default.
        assert fn(action="timeline", limit=None)["ok"] is True
        assert act.call_args.kwargs["limit"] == 50


# --- finance amount/kind (D4) ----------------------------------------

def test_finance_log_amount_true_never_logs_one_naira():
    fns = _fin_fns()
    with mock.patch.object(fin, "_ledger_budgets") as stores:
        for bad in (True, False, 1.005, float("nan"), [5], None):
            out = fns["finance_log"](amount=bad, note="x")
            assert out["ok"] is False, bad
        stores.assert_not_called()


def test_finance_log_kind_and_types_validated():
    fns = _fin_fns()
    with mock.patch.object(fin, "_ledger_budgets") as stores:
        assert fns["finance_log"](amount=5, kind="gift")["error"] == "bad_input"
        assert fns["finance_log"](amount=5, kind=7)["error"] == "bad_input"
        assert fns["finance_log"](amount=5, note=7)["error"] == "bad_input"
        assert fns["finance_log"](amount=5, bogus=1)["error"] == "bad_input"
        stores.assert_not_called()


def test_finance_log_valid_amounts_still_log():
    fns = _fin_fns()
    txn = SimpleNamespace(amount_kobo=500000, category="food",
                          kind="spend", note="mama put")
    ledger = mock.Mock()
    ledger.log.return_value = txn
    with mock.patch.object(fin, "_ledger_budgets",
                           return_value=(ledger, mock.Mock())):
        out = fns["finance_log"](amount="5k", note="mama put")
        assert out["ok"] is True
        assert ledger.log.call_args.args[0] == 500000
        out = fns["finance_log"](amount=1500.5, kind="income")
        assert out["ok"] is True
        assert ledger.log.call_args.args[0] == 150050


def test_finance_budget_goal_mandate_bool_amounts_refuse():
    fns = _fin_fns()
    with mock.patch.object(fin, "_ledger_budgets") as stores:
        assert fns["finance_budget"](action="set", category="food",
                                     amount=True)["ok"] is False
        assert fns["finance_budget"](action="bogus")["error"] == "bad_input"
        stores.assert_not_called()
    # goal/mandate validate before store construction too
    assert fns["finance_goal"](action="bogus")["error"] == "bad_input"
    assert fns["finance_goal"](action="add", name="x",
                               snooze_days=0)["error"] == "bad_input"
    assert fns["finance_mandate"](action="issue", per_txn=True,
                                  per_day="200k")["ok"] is False
    assert fns["finance_mandate"](action="issue", per_txn="50k",
                                  per_day="200k",
                                  ttl_days=0)["error"] == "bad_input"


def test_finance_windows_and_actions_refuse_garbage():
    fns = _fin_fns()
    with mock.patch.object(fin, "_ledger_budgets") as stores:
        assert fns["finance_summary"](period="year")["error"] == "bad_input"
        assert fns["finance_search"](query="x", limit=True)["error"] == "bad_input"
        assert fns["finance_search"](query="x", limit=-1)["error"] == "bad_input"
        assert fns["finance_recurring"](action="bogus")["error"] == "bad_input"
        assert fns["finance_recurring"](action="upcoming",
                                        days=0)["error"] == "bad_input"
        assert fns["finance_subscriptions"](action="bogus")["error"] == "bad_input"
        assert fns["finance_insights"](days="garbage")["error"] == "bad_input"
        assert fns["finance_insights"](days=0)["error"] == "bad_input"
        assert fns["finance_alert"](action="bogus")["error"] == "bad_input"
        assert fns["finance_alert"](action="add", kind="price_above",
                                    target="BTC",
                                    threshold=True)["error"] == "bad_input"
        assert fns["finance_import"](path="x.csv",
                                     kind="gift")["error"] == "bad_input"
        stores.assert_not_called()


def test_finance_send_string_override_never_arms():
    fns = _fin_fns()
    out = fns["finance_send"](to="Mama", amount="5k",
                              override_warning="false")
    assert out["error"] == "bad_input"
    out = fns["finance_send"](to="Mama", amount=True)
    assert out["error"] == "bad_input"


def test_finance_trade_string_confirmed_never_arms_live():
    fns = _fin_fns()
    out = fns["finance_trade"](action="open", instrument="XAUUSD",
                               side="buy", volume=0.1, stop_loss=1,
                               confirmed="false")
    assert out["error"] == "bad_input"
    out = fns["finance_trade"](action="open", volume=True)
    assert out["error"] == "bad_input"
    out = fns["finance_trade"](action=7)
    assert out["error"] == "bad_input"
