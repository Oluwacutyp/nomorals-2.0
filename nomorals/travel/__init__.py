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
from .control import USAGE as TRAVEL_USAGE
from .control import control_travel
from .display import (
    format_with_budget, points_vs_cash, multi_origin_search,
    format_multi_origin, LoyaltyProgram,
    enrich_offers_text, enrich_alert_text, enrich_itinerary_text,
    cpp, rate_redemption, best_redemption, format_best_redemption,
    TRANSFER_PARTNERS, bank_partners,
    OutputTheme, THEMES, themed,
)
from .watchers import (
    PriceWatcher, PriceWatch, PriceAlert, PricePoint,
    PRICE_WATCH_ACTION, ensure_schedule, check_all,
    parse_watch_request, format_alert,
    trend_stats, forecast, verdict_banner,
    VERDICT_BUY, VERDICT_WAIT, VERDICT_WATCH,
    NOTIFY_DROP, NOTIFY_RISE, NOTIFY_ANY,
)
from .itinerary import (
    Flight, HotelStay, CarRental, Trip,
    parse_confirmation, ItineraryBuilder,
    confirmation_hook, added_message,
    AIRLINE_CODES, airline_for_flight_number,
    trip_status, trip_timeline, detect_conflicts,
    export_ics, packing_list, format_countdown,
)
from .whitelabel import (
    TravelClient, TravelClientStore, client_knowledge,
    answer, viki_template, NG_AIRLINES,
    TEMPLATES, template_for,
    hotel_concierge_template, tour_operator_template, car_rental_template,
    log_client_event, client_analytics,
    route_to_human, client_onboarding, list_knowledge,
    ESCALATION_PATTERNS,
)
from .groups import (
    GroupTrip, GroupPoll, GroupExpense, GroupPayment, TripLeg, TripProposal,
    GroupTripStore, settle_balances, parse_naira_kobo,
    merged_itinerary, control_gtrip,
    SPLIT_EQUAL, SPLIT_PERCENT, SPLIT_EXACT, compute_shares,
)
from .airports import (
    airport_country_count,
    countries_for_route,
    country_for_iata,
    lookup_iata,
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
    VisaRequirement,
    VisaTable,
    VISA_TABLE,
    visa_needed,
    documents_required,
    lookup,
    UNKNOWN_REASON,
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
from .community_impl import CommunityGroupTripBridge, GroupTripShare, RSVP

__all__ += ["CommunityGroupTripBridge", "GroupTripShare", "RSVP"]

# Wave 9 department corporation (registry/lanes/learning/QA/proofs).
from . import department as department  # noqa: E402,F401
