"""Naira-first personal finance: expense tracking + conversational budgeting.

Integer kobo arithmetic everywhere — never floats for money. The core is
currency-agnostic (``currency`` defaults to ``₦``); Nigerian shorthand
("5k" → ₦5,000, "2.5m" → ₦2.5M) is parsed first.

Hook point for the future: bank auto-import (Mono connector) should write
through :meth:`Ledger.log` with ``source="mono"`` so imported transactions
flow through the same budgets and digest.
"""

from . import department
from .alerts import (
    KIND_BILL_DUE,
    Alert,
    AlertStore,
    add_alert,
    evaluate_alerts,
    render_alerts,
    sync_bill_alerts,
)
from .budgets import (
    BudgetStatus,
    BudgetStore,
    budget_pace,
    budget_status,
    fifty_thirty_twenty,
    overspend_alerts,
    render_budget_grid,
    suggested_budgets,
    weekly_digest,
)
from .goals import (
    GOAL_BY_DATE,
    GOAL_MONTHLY,
    GOAL_TARGET,
    FinanceGoal,
    Goal,
    GoalStore,
    contribution_streak,
    create_goal,
    goal_progress,
    monthly_need,
    render_goals,
)
from .guard import (
    Warning,
    check_outgoing,
    known_recipients,
    median_outgoing,
    render_warning,
    risk_score,
)
from .insights import (
    Insights,
    compute_insights,
    detect_recurring,
    forecast_month_end,
    render_insights,
    render_recurring,
    safe_to_spend,
    spend_series,
    upcoming_bills,
)
from .ledger import (
    CATEGORIES,
    Ledger,
    MerchantMemory,
    Transaction,
    categorize,
    extract_merchant,
    format_naira,
    naira_to_kobo,
    parse_amount,
)
from .mandate import (
    MandateCheck,
    MandateStore,
    PaymentMandate,
    check_mandate,
    daily_transfer_spend,
    issue_mandate,
    mandate_remaining,
    monthly_transfer_spend,
    require_mandate,
    weekly_transfer_spend,
)
from .overview import (
    BalanceCache,
    MoneyOverview,
    RailBalance,
    asset_mix,
    collect_balances,
    net_worth_series,
    render_net_worth_trend,
    render_overview,
    snapshot_net_worth,
)
from .send import (
    RecipientStore,
    confirm_send,
    confirm_send_otp,
    masked_account,
    parse_send_request,
    resolve_recipient,
    send_money,
)
from .standalone import (
    finance_status,
    ledger_cli_help,
    render_finance_status,
    run_ledger_cli,
)
from .style import (
    THEMES,
    Theme,
    bar,
    current_theme,
    header,
    sparkline,
    status_dot,
    table,
)
from .trading_desk import (
    DeskError,
    PaperPosition,
    RiskPolicy,
    TradingDesk,
    expected_value_r,
    size_position,
)
from .trading_mode import (
    CHAT_MODES,
    DEFAULT_CHAT_MODE,
    DEFAULT_MODE_SOURCE,
    LIVE_PHRASE,
    MODE_SOURCES,
    TradingModeStore,
    chat_mode_to_desk_mode,
    desk_mode_to_chat_mode,
    load_mode,
    save_mode,
)

# feed_validation is deliberately NOT imported here: it is a
# standalone organ (`python -m nomorals.finance.feed_validation`)
# and importing it in the package init makes runpy warn/re-execute.
# Import it as `nomorals.finance.feed_validation` (department
# SPECIALISTS registry + health()["feed"] carry it).

__all__ = [
    # style
    "Theme", "THEMES", "current_theme", "bar", "sparkline", "table",
    "header", "status_dot",
    # ledger
    "CATEGORIES", "Transaction", "Ledger", "MerchantMemory",
    "parse_amount", "categorize", "extract_merchant", "format_naira",
    "naira_to_kobo",
    # budgets
    "BudgetStore", "BudgetStatus", "budget_status", "budget_pace",
    "overspend_alerts", "weekly_digest", "suggested_budgets",
    "fifty_thirty_twenty", "render_budget_grid",
    # alerts
    "Alert", "AlertStore", "add_alert", "evaluate_alerts",
    "sync_bill_alerts", "render_alerts", "KIND_BILL_DUE",
    # goals
    "FinanceGoal", "Goal", "GoalStore", "create_goal", "goal_progress",
    "contribution_streak", "monthly_need", "render_goals",
    "GOAL_TARGET", "GOAL_MONTHLY", "GOAL_BY_DATE",
    # guard
    "Warning", "check_outgoing", "known_recipients", "median_outgoing",
    "risk_score", "render_warning",
    # insights
    "Insights", "compute_insights", "detect_recurring", "render_insights",
    "render_recurring", "upcoming_bills", "safe_to_spend",
    "forecast_month_end", "spend_series",
    # mandate
    "PaymentMandate", "MandateStore", "MandateCheck", "issue_mandate",
    "require_mandate", "check_mandate", "daily_transfer_spend",
    "weekly_transfer_spend", "monthly_transfer_spend", "mandate_remaining",
    # overview
    "MoneyOverview", "RailBalance", "collect_balances", "render_overview",
    "BalanceCache", "snapshot_net_worth", "net_worth_series",
    "render_net_worth_trend", "asset_mix",
    # send
    "RecipientStore", "parse_send_request", "resolve_recipient",
    "send_money", "confirm_send", "confirm_send_otp", "masked_account",
    # standalone surface
    "finance_status", "render_finance_status", "run_ledger_cli",
    "ledger_cli_help",
    # corporation organ (wave 11B)
    "department",
    # trading desk
    "RiskPolicy", "PaperPosition", "DeskError", "TradingDesk",
    "size_position", "expected_value_r",
    # trading mode state (Golden Swing demo<->live chat switch)
    "CHAT_MODES", "DEFAULT_CHAT_MODE", "MODE_SOURCES",
    "DEFAULT_MODE_SOURCE", "LIVE_PHRASE", "TradingModeStore",
    "chat_mode_to_desk_mode", "desk_mode_to_chat_mode",
    "load_mode", "save_mode",
]
