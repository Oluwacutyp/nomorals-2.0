"""Planning substrate: world graph, routing pipeline, estimates."""

from .graph import (
    WorldGraph,
    GraphNode,
    GraphEdge,
    PlanningGraphNode,
    PlanningGraphEdge,
    control_graph,
    disruption_alerts,
)
from .counterfactual import (
    DecisionOption,
    CounterfactualResult,
    simulate_counterfactual,
    compare_options,
    recommend_option,
    whatif_for_options,
)
from .route import (
    Stop,
    Leg,
    RouteResult,
    CostModel,
    GeoIndex,
    RouteSolver,
    RoutePlanner,
    control_route,
    cell_for,
    h3_available,
)
from .estimates import (
    Estimate,
    Segment,
    EstimateStore,
    MonteCarloResult,
    estimate,
    pert,
    pert_sample,
    pert_estimate,
    aggregate,
    monte_carlo,
    reference_class_check,
    calibration,
    record_actual,
    control_eta,
    eta_text,
)
from .congestion import (
    Resource,
    Hold,
    ContentionMonitor,
    hold,
    route_around,
    pre_fanout_check,
    format_status,
    control_congestion,
)

__all__ = [
    "WorldGraph",
    "GraphNode",
    "GraphEdge",
    "PlanningGraphNode",
    "PlanningGraphEdge",
    "control_graph",
    "disruption_alerts",
    "DecisionOption",
    "CounterfactualResult",
    "simulate_counterfactual",
    "compare_options",
    "recommend_option",
    "whatif_for_options",
    "Stop",
    "Leg",
    "RouteResult",
    "CostModel",
    "GeoIndex",
    "RouteSolver",
    "RoutePlanner",
    "control_route",
    "cell_for",
    "h3_available",
    "Estimate",
    "Segment",
    "EstimateStore",
    "MonteCarloResult",
    "estimate",
    "pert",
    "pert_sample",
    "pert_estimate",
    "aggregate",
    "monte_carlo",
    "reference_class_check",
    "calibration",
    "record_actual",
    "control_eta",
    "eta_text",
    "Resource",
    "Hold",
    "ContentionMonitor",
    "hold",
    "route_around",
    "pre_fanout_check",
    "format_status",
    "control_congestion",
]

from .graph_missions import (
    PlanNode,
    PlanEdge,
    PlanGraph,
    CompiledPlan,
    ExecutionResult,
    plan_authoring,
    compiled,
    execute_graph,
)

__all__ += [
    "PlanNode",
    "PlanEdge",
    "PlanGraph",
    "CompiledPlan",
    "ExecutionResult",
    "plan_authoring",
    "compiled",
    "execute_graph",
]

# Tier 3: planning -> commerce logistics (injected quotes; no commerce import).
from .commerce_logistics import (
    LogisticsDescriptor,
    LogisticsPlanStep,
    attach_logistics_step,
    estimate_cost,
    estimate_eta,
    plan_logistics_step,
)

__all__ += [
    "LogisticsDescriptor",
    "LogisticsPlanStep",
    "attach_logistics_step",
    "estimate_cost",
    "estimate_eta",
    "plan_logistics_step",
]

# Tier 4: the unified service + caps (census #20) — service imports
# only .config at module level, so this cannot cycle.
from .config import cap_list, max_failures, mc_max_iterations, mc_max_steps
from .service import (
    PLANNING_VERBS,
    PlanningService,
    buttons_for_planning,
    copyable,
    handle_planning_command,
    render_frame,
)

__all__ += [
    "PlanningService",
    "PLANNING_VERBS",
    "buttons_for_planning",
    "copyable",
    "handle_planning_command",
    "render_frame",
    "cap_list",
    "max_failures",
    "mc_max_iterations",
    "mc_max_steps",
]

# Department corporation: learning/health/QA/speed (department.py
# imports only stdlib at module level; service wiring is lazy).
from .department import (
    capability_matrix as planning_capability_matrix,
)
from .department import (
    health as planning_health,
)
from .department import (
    learning_stats as planning_learning_stats,
)
from .department import (
    qa_self_check as planning_qa_self_check,
)
from .department import (
    record_planning_outcome,
)

__all__ += [
    "planning_capability_matrix",
    "planning_health",
    "planning_learning_stats",
    "planning_qa_self_check",
    "record_planning_outcome",
]

# Wave 17: the ONE plan verdict every producer emits + canonical
# TaskGraph execution (verdict.py imports core only at module level).
from .verdict import (
    FAILURE_LABELS,
    FailureLabel,
    PlanVerdict,
    VerdictStep,
    apply_owner_override,
    execute_verdict,
    verdict_from_plan,
    verdict_from_steps,
)

__all__ += [
    "FAILURE_LABELS", "FailureLabel", "PlanVerdict", "VerdictStep",
    "apply_owner_override", "execute_verdict", "verdict_from_plan",
    "verdict_from_steps",
]
