"""Property intelligence department: rental scam detection,
passports, true cost, valuations, cross-listing identity — a
complete corporation (``department.py``: specialist registry,
parallel priority lanes, learning/evolution, metrics, doctor,
standalone proof) over the specialist modules. Standalone:
``python -m nomorals.property doctor|self-test|speed-proof``.
"""

from nomorals.property.scam import (
    AREA_NORMS,
    ILLEGAL_FEE_TERMS,
    ScamFlag,
    ScamReport,
    ScamStore,
    check_listing,
    control_scamcheck,
)
from nomorals.property.passport import (
    AFFORDABILITY_RATIO,
    AGENCY_PCT,
    LEGAL_PCT,
    INCOME_BANDS,
    ATTESTATION_VALID_DAYS,
    NIGERIA_KYC_DOCS,
    CostBreakdown,
    DocRef,
    RentalHistory,
    RentalPassport,
    Reference,
    PassportStore,
    affordability,
    can_afford,
    can_guarantee,
    combined_affordability,
    control_passport,
    control_truecost,
    missing_kyc_docs,
    referencing_readiness,
    required_income_band,
    required_monthly_income,
    true_cost,
)

from nomorals.property.value import (
    DISCLAIMER as VALUE_DISCLAIMER,
    Comp,
    ValueEstimate,
    ValueStore,
    estimate_value,
    pick_comps,
    control_value,
    control_valuepick,
)

__all__ = [
    "AREA_NORMS",
    "ILLEGAL_FEE_TERMS",
    "ScamFlag",
    "ScamReport",
    "ScamStore",
    "check_listing",
    "control_scamcheck",
    "AFFORDABILITY_RATIO",
    "AGENCY_PCT",
    "LEGAL_PCT",
    "INCOME_BANDS",
    "ATTESTATION_VALID_DAYS",
    "NIGERIA_KYC_DOCS",
    "CostBreakdown",
    "DocRef",
    "RentalHistory",
    "RentalPassport",
    "Reference",
    "PassportStore",
    "affordability",
    "can_afford",
    "can_guarantee",
    "combined_affordability",
    "control_passport",
    "control_truecost",
    "missing_kyc_docs",
    "referencing_readiness",
    "required_income_band",
    "required_monthly_income",
    "true_cost",
    "VALUE_DISCLAIMER",
    "Comp",
    "ValueEstimate",
    "ValueStore",
    "estimate_value",
    "pick_comps",
    "control_value",
    "control_valuepick",
]

from .cross_listing import (
    Listing,
    PropertyPassport,
    PassportEvent,
    DocRef,
    Viewing,
    PropertyPassportStore,
    normalize_address,
    same_property,
    group_listings,
    cross_listing_score,
)

__all__ += [
    "Listing",
    "PropertyPassport",
    "PassportEvent",
    "DocRef",
    "Viewing",
    "PropertyPassportStore",
    "normalize_address",
    "same_property",
    "group_listings",
    "cross_listing_score",
]

from .limits import KNOBS as PROPERTY_KNOBS, cap as property_cap
from .standalone import render_status as render_property_status
from .standalone import status as property_status
from .tools import ACTIONS as PROPERTY_ACTIONS
from .tools import register as register_property_tool
from .tools import run_property
from .query import (PROPERTY_QUERY_ACTIONS, format_property_query,
                    property_is_write, property_query)

__all__ += [
    "PROPERTY_KNOBS",
    "property_cap",
    "render_property_status",
    "property_status",
    "PROPERTY_ACTIONS",
    "register_property_tool",
    "run_property",
    "PROPERTY_QUERY_ACTIONS",
    "format_property_query",
    "property_is_write",
    "property_query",
]


# -- department corporation surface (lazy: importing the package
# must stay cheap; the lanes/learning organ loads on first use) --
_DEPARTMENT_NAMES = (
    "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC", "PropertyPipeline",
    "assess_listing", "assess_many", "capability_matrix",
    "cross_listing_groups", "department_status", "doctor", "health",
    "learning_stats", "metrics", "property_sizing",
    "qa_self_check", "record_property_outcome",
    "run_property_department", "self_test", "specialist_registry",
    "speed_proof",
)
__all__ += list(_DEPARTMENT_NAMES)


def __getattr__(name: str):
    """Lazy department surface (PEP 562)."""
    if name in _DEPARTMENT_NAMES:
        from . import department as _department

        return getattr(_department, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
