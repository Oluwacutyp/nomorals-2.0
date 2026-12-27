"""Travel: price watchers (build-map #71) + auto itineraries (#72)
+ white-label clients (#73) + group travel stack (#74)
+ display rules (#75).

One unified control over the whole organ — ``travel/control.py``
(``control_travel``) — shared by ``nm travel`` and the ``travel``
brain tool; chat keeps ``/flight``, ``/trip``, ``/gtrip`` and
``/travelclient`` over the same stores.  The price-watcher's daily
job (``watchers.ensure_schedule``) is registered at runtime boot.
Caps are configurable with unlimited defaults:
``NM_TRAVEL_REFRESH_MAX_ROWS`` / ``NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION``
(airport refresh), ``NM_TRAVEL_LIVE_MAX_AGE_S``,
``NM_TRAVEL_TRACK_MAX_AGE_S`` / ``NM_TRAVEL_TRACK_MAX_POINTS``
(flight tracking)."""
from .airports import (
    airport_country_count,
    countries_for_route,
    country_for_iata,
    lookup_iata,
)
from .control import USAGE as TRAVEL_USAGE
from .control import control_travel
from .display import (
    THEMES,
    TRANSFER_PARTNERS,
    LoyaltyProgram,
    OutputTheme,
    bank_partners,
    best_redemption,
    cpp,
    enrich_alert_text,
    enrich_itinerary_text,
    enrich_offers_text,
    format_best_redemption,
    format_multi_origin,
    format_with_budget,
    multi_origin_search,
    points_vs_cash,
    rate_redemption,
    themed,
)
from .groups import (
    SPLIT_EQUAL,
    SPLIT_EXACT,
    SPLIT_PERCENT,
    GroupExpense,
    GroupPayment,
    GroupPoll,
    GroupTrip,
    GroupTripStore,
    TripLeg,
    TripProposal,
    compute_shares,
    control_gtrip,
    merged_itinerary,
    parse_naira_kobo,
    settle_balances,
)
from .itinerary import (
    AIRLINE_CODES,
    CarRental,
    Flight,
    HotelStay,
    ItineraryBuilder,
    Trip,
    added_message,
    airline_for_flight_number,
    confirmation_hook,
    detect_conflicts,
    export_ics,
    format_countdown,
    packing_list,
    parse_confirmation,
    trip_status,
    trip_timeline,
)
from .watchers import (
    NOTIFY_ANY,
    NOTIFY_DROP,
    NOTIFY_RISE,
    PRICE_WATCH_ACTION,
    VERDICT_BUY,
    VERDICT_WAIT,
    VERDICT_WATCH,
    PriceAlert,
    PricePoint,
    PriceWatch,
    PriceWatcher,
    check_all,
    ensure_schedule,
    forecast,
    format_alert,
    parse_watch_request,
    trend_stats,
    verdict_banner,
)
from .whitelabel import (
    ESCALATION_PATTERNS,
    NG_AIRLINES,
    TEMPLATES,
    TravelClient,
    TravelClientStore,
    answer,
    car_rental_template,
    client_analytics,
    client_knowledge,
    client_onboarding,
    hotel_concierge_template,
    list_knowledge,
    log_client_event,
    route_to_human,
    template_for,
    tour_operator_template,
    viki_template,
)

__all__ = [
    "control_travel", "TRAVEL_USAGE",
    "PriceWatcher", "PriceWatch", "PriceAlert", "PricePoint",
    "PRICE_WATCH_ACTION", "ensure_schedule", "check_all",
    "parse_watch_request", "format_alert",
    "Flight", "HotelStay", "CarRental", "Trip",
    "parse_confirmation", "ItineraryBuilder",
    "confirmation_hook", "added_message",
    "TravelClient", "TravelClientStore", "client_knowledge",
    "answer", "viki_template", "NG_AIRLINES",
    "GroupTrip", "GroupPoll", "GroupExpense", "GroupPayment",
    "TripLeg", "TripProposal",
    "GroupTripStore", "settle_balances", "parse_naira_kobo",
    "merged_itinerary", "control_gtrip",
    "SPLIT_EQUAL", "SPLIT_PERCENT", "SPLIT_EXACT", "compute_shares",
    "TEMPLATES", "template_for",
    "hotel_concierge_template", "tour_operator_template",
    "car_rental_template",
    "log_client_event", "client_analytics",
    "route_to_human", "client_onboarding", "list_knowledge",
    "ESCALATION_PATTERNS",
    "format_with_budget", "points_vs_cash", "multi_origin_search",
    "format_multi_origin", "LoyaltyProgram",
    "enrich_offers_text", "enrich_alert_text", "enrich_itinerary_text",
    "cpp", "rate_redemption", "best_redemption", "format_best_redemption",
    "TRANSFER_PARTNERS", "bank_partners",
    "OutputTheme", "THEMES", "themed",
    "trend_stats", "forecast", "verdict_banner",
    "VERDICT_BUY", "VERDICT_WAIT", "VERDICT_WATCH",
    "NOTIFY_DROP", "NOTIFY_RISE", "NOTIFY_ANY",
    "AIRLINE_CODES", "airline_for_flight_number",
    "trip_status", "trip_timeline", "detect_conflicts",
    "export_ics", "packing_list", "format_countdown",
]

from .visa import (
    UNKNOWN_REASON,
    VISA_TABLE,
    VisaRequirement,
    VisaTable,
    documents_required,
    lookup,
    visa_needed,
)

__all__ += [
    "VisaRequirement",
    "VisaTable",
    "VISA_TABLE",
    "visa_needed",
    "documents_required",
    "lookup",
    "UNKNOWN_REASON",
]

__all__ += [
    "airport_country_count",
    "countries_for_route",
    "country_for_iata",
    "lookup_iata",
]

# Tier 3: travel <-> community group impl (share + RSVP).
from .community_impl import RSVP, CommunityGroupTripBridge, GroupTripShare

__all__ += ["CommunityGroupTripBridge", "GroupTripShare", "RSVP"]

# Wave 9 department corporation (registry/lanes/learning/QA/proofs).
from . import department as department  # noqa: E402,F401
