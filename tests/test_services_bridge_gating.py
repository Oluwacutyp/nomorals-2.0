"""Service-bridge sensitive-action gating must fail closed.

Regression cover for the 6b scout D5 defect: substring verb matching
missed ``book_flight`` / ``delete_event`` / ``cancel_orders``, and a
context with no capabilities object skipped the finance check
entirely (fail-open on money movement).

Second regression (post-merge Breaker audit of the first fix): a
sensitive-verb allowlist still failed open for every mutating/money
action whose verb was unlisted (``open_position``,
``merge_pull_request``, ``post_tweet`` ... executed with no
capabilities), the grant-shape fallback returned True for
``{"finance": False}`` / ``"notfinance"`` / a ``grants()`` returning
``"false"``, and a raising ``capabilities`` property crashed the
call. Classification is now default-deny (explicit read allowlist),
the grant must be a real CapabilitySet whose ``grants(...) is
True``, and every failure shape is a structured refusal.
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


# Real connector actions that bypassed the verb allowlist, named
# with their connector. Every one must be sensitive and refused
# with no capabilities before any connector lookup/execution.
_BYPASS_ACTIONS = (
    ("exness", "open_position"),
    ("mt5_bridge", "open_position"),
    ("stripe", "confirm_payment_intent"),
    ("stripe", "finalize_invoice"),
    ("virtualcards", "fund_card"),
    ("virtualcards", "block_card"),
    ("virtualcards", "unblock_card"),
    ("virtualcards", "reveal_card"),
    ("github", "merge_pull_request"),
    ("github", "push_code"),
    ("github", "add_deploy_key"),
    ("github", "comment_issue"),
    ("github", "set_issue_labels"),
    ("x", "post_tweet"),
    ("instagram", "publish_media"),
    ("instagram", "publish_image"),
    ("dropbox", "upload"),
    ("drive", "upload"),
    ("drive", "trash"),
    ("aws", "s3_upload"),
    ("spotify", "add_tracks"),
    ("spotify", "play"),
    ("spotify", "pause"),
    ("trello", "move_card"),
    ("twilio", "make_call"),
    ("telegram", "set_webhook"),
    ("telegram", "leave_chat"),
    ("mono", "unlink_account"),
    ("paystack", "initialize_transaction"),
    ("paystack", "initiate_transfer"),
    ("jumia", "submit_feed"),
    # Inherited base-connector actions.
    ("github", "provision"),
    ("github", "select_account"),
    ("github", "request_human"),
    ("github", "connect_url"),
    # Same-shape mutations beyond the audit list.
    ("binance", "place_order"),
    ("exness", "modify_order"),
    ("exness", "close_all_positions"),
    ("gmail", "send_message"),
    ("twilio", "send_sms"),
    ("drive", "download"),
    ("drive", "export_file"),
    ("aws", "s3_download"),
    ("leonardo", "generate_image"),
    ("mono", "sync_data"),
    ("plaid", "sync_transactions"),
    ("dropbox", "authorize_url"),
    ("spotify", "authorize_url"),
    ("proxypool", "healthy_proxies"),
    ("proxypool", "get_proxy"),
    ("jiji", "login"),
    ("jiji", "contact_seller"),
    ("jumia", "mark_ready_to_ship"),
    ("webhooks", "check_and_mark"),
    ("duffel", "request_order_change"),
    ("plaid", "sandbox_public_token"),
    ("mono", "reauthorise"),
)


def test_mutating_actions_are_sensitive():
    for action in (
        "book_flight", "delete_event", "create_event",
        "cancel_orders", "create_order", "send_money",
        "transfer_funds", "withdraw", "update_profile",
        "remove_member", "bookFlight", "delete-event",
    ):
        assert services._is_sensitive(action), action


def test_bypass_actions_are_sensitive():
    for connector, action in _BYPASS_ACTIONS:
        assert services._is_sensitive(action, connector), (
            connector, action)


def test_unknown_and_concatenated_actions_are_sensitive():
    # Default-deny: a verb nobody classified, a concatenated name,
    # and an empty name are owner-only, never read by default.
    for action in (
        "frobnicate_widget", "bookflight", "sendmoney",
        "confirm_booking", "make_payment", "openposition",
        "", "   ",
    ):
        assert services._is_sensitive(action), action


def test_read_prefix_does_not_cover_mutation():
    for action in (
        "get_or_create_account", "search_and_delete",
        "list_and_purge", "check_and_mark", "verify_and_submit",
        "get_and_send_report",
    ):
        assert services._is_sensitive(action), action


def test_read_actions_are_not_sensitive():
    for action in (
        "list_orders", "get_payment_methods", "list_books",
        "get_bookmarks", "search_flights", "list_events",
        "get_balance", "list_repos", "get_public_repo",
        "list_public_repos", "get_me", "get_payment_intent",
        "list_open_orders", "list_transfer_events",
        "query_database", "summarize_transactions",
        "verify_transaction", "verify_webhook_signature",
        "read_history", "lookup_number", "search_offers",
        "get_ticker_24h", "list_s3_buckets", "list_ec2_instances",
        "balance", "s3_list", "now_playing", "capabilities",
        "can_provision", "health_check", "token_health",
        "container_status", "feed_status", "orders_history",
        "deals", "playlist_tracks", "user_tracks",
    ):
        assert not services._is_sensitive(action), action


def test_inherited_actions_are_lifecycle_not_exposed():
    for action in (
        "provision", "select_account", "request_human",
        "connect_url",
    ):
        assert action in services._LIFECYCLE, action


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


def test_finance_granted_refuses_malformed_grant_shapes():
    # Only a real CapabilitySet grants. Dict/set/list/str shapes
    # refuse even when a containment check would say yes:
    # {"finance": False} contains the key, "notfinance" contains
    # the substring.
    for caps in (
        {"finance": False}, {"*": False}, {"finance": True},
        {"finance"}, {"*"}, ["finance"], ("finance",),
        "finance", "notfinance", "*", b"finance", 42, True,
    ):
        assert services._finance_granted(_Ctx(caps)) is False, caps


def test_finance_granted_refuses_broken_grant():
    class _Broken:
        def grants(self, _capability):
            raise RuntimeError("grant store down")

    class _StringFalse:
        def grants(self, _capability):
            return "false"

    class _Truthy:
        def grants(self, _capability):
            return 1

    assert services._finance_granted(_Ctx(_Broken())) is False
    assert services._finance_granted(_Ctx(_StringFalse())) is False
    assert services._finance_granted(_Ctx(_Truthy())) is False
    assert services._finance_granted(_Ctx(42)) is False


def test_finance_granted_refuses_raising_capabilities():
    class _RaisingCtx:
        @property
        def capabilities(self):
            raise RuntimeError("context store down")

    assert services._finance_granted(_RaisingCtx()) is False
    # The call shape is a structured refusal, not a crash.
    call = _service_call(_RaisingCtx())
    out = call(connector="exness", action="open_position",
               params={"confirmed": True})
    assert out["ok"] is False
    assert out["error_code"] == "finance_capability_required"


def test_book_flight_refused_without_caps():
    # The gate runs before connector lookup, so even an unknown
    # connector proves the refusal happens first.
    call = _service_call(_Ctx(None))
    out = call(connector="duffel", action="book_flight", params={})
    assert out["ok"] is False
    assert out["error_code"] == "finance_capability_required"


def test_bypass_actions_refused_without_caps_before_lookup():
    # No capabilities: every named bypass action is refused at the
    # gate. Connector names are the real ones; refusal before
    # lookup/execution is what error_code proves (a lookup or
    # execution failure would carry a different shape).
    call = _service_call(_Ctx(None))
    for connector, action in _BYPASS_ACTIONS:
        out = call(connector=connector, action=action,
                   params={"confirmed": True})
        assert out["ok"] is False, (connector, action, out)
        assert out["error_code"] == "finance_capability_required", (
            connector, action, out)


def test_bypass_actions_refused_with_net_out_only():
    call = _service_call(_Ctx(CapabilitySet.of(Capability.NET_OUT)))
    for connector, action in (
        ("exness", "open_position"),
        ("github", "merge_pull_request"),
        ("stripe", "confirm_payment_intent"),
        ("virtualcards", "fund_card"),
    ):
        out = call(connector=connector, action=action, params={})
        assert out["ok"] is False, (connector, action, out)
        assert out["error_code"] == "finance_capability_required", (
            connector, action, out)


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


def test_bypass_action_passes_gate_with_finance():
    call = _service_call(_Ctx(CapabilitySet.all()))
    out = call(connector="nope", action="open_position", params={})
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


def test_residual_mutating_verbs_are_sensitive():
    # Audited against every connector action: these mutations
    # carried no verb from the first list and slipped through.
    for action in (
        "open_position", "openPosition", "block_card",
        "unblock_card", "reveal_card", "fund_card",
        "confirm_payment_intent", "initialize_transaction",
        "finalize_invoice", "reverse_payment",
        "merge_pull_request", "push_code", "add_deploy_key",
        "provision", "publish_listing", "publish_media",
        "post_tweet", "post", "make_call", "comment_issue",
        "move_card", "add_tracks", "upload", "upload_video",
        "s3_upload", "trash", "leave_chat", "set_webhook",
        "set_session_cookies", "set_issue_labels",
        "link_account", "unlink_account", "link_bank",
        "reauthorise", "login", "generate_image",
        "generate_video", "compose_images", "mark_ready_to_ship",
        "submit_feed", "print_labels", "backup_repo",
        "goldenswing_start", "goldenswing_stop",
        "start_signal_engine", "force_include_symbol",
        "retry_symbol", "ingest_goldenswing_banner",
        "select_account", "request_human", "contact_seller",
        "answer_callback_query", "sync_data", "pause", "play",
        "place_order", "modify_order", "request_order_change",
    ):
        assert services._is_sensitive(action), action


def test_unknown_verb_fails_closed():
    # A future connector verb nobody listed must gate, not slip.
    # Secret-bearing / ambiguous lookalikes stay gated too:
    # authorize_url and connect_instructions hand out usable
    # URLs, download/export move data out, audit_log and
    # prepare_listing carry no read verb (main's default-deny
    # classification superseded the branch's wider read list).
    for action in ("frobnicate_widget", "goldenswing",
                   "authorize_url", "connect_instructions",
                   "audit_log", "prepare_listing",
                   "poll_statement_pdf", "s3_download",
                   "download", "export_file", "", "   "):
        assert services._is_sensitive(action), action


def test_audited_reads_stay_ungated():
    for action in (
        "get_order", "list_open_orders", "orders_history",
        "deals_history", "goldenswing_status", "feed_status",
        "container_status", "s3_list", "capabilities",
        "can_provision", "verify_transaction",
        "parse_webhook_event", "summarize_account",
        "format_order", "resolve",
    ):
        assert not services._is_sensitive(action), action


def test_read_prefix_cannot_launder_a_write():
    assert services._is_sensitive("get_and_delete_file")
    assert services._is_sensitive("list_and_publish_items")


def test_open_position_refused_without_caps():
    call = _service_call(_Ctx(None))
    out = call(connector="exness", action="open_position", params={})
    assert out["ok"] is False
    assert out["error_code"] == "finance_capability_required"


def test_spend_mutation_secret_reads_are_sensitive():
    # Re-audit of every connector action at ad51a0c1: these
    # read-shaped names spend, write state, or return secret
    # material on their own connector, so they are owner-only
    # there even though the generic name is a read elsewhere.
    for connector, action in (
        ("audd", "recognize"),
        ("proxypool", "health_check"),
        ("telegram", "get_updates"),
        ("twilio", "lookup_number"),
        ("mono", "get_identity"),
        ("mono", "get_statement"),
    ):
        assert services._is_sensitive(action, connector), (
            connector, action)
    # ``recognize`` is not a read verb at all: it uploads the
    # audio file and spends recognition API on any connector.
    assert services._is_sensitive("recognize")
    assert services._is_sensitive("recognize_song")
    # Masked / generic counterparts stay reads.
    for connector, action in (
        ("mono", "summarize_identity"),
        ("mono", "summarize_transactions"),
        ("proxypool", "list_proxies"),
        ("telegram", "get_webhook_info"),
        ("telegram", "get_chat"),
        ("twilio", "list_numbers"),
    ):
        assert not services._is_sensitive(action, connector), (
            connector, action)


def test_spend_mutation_secret_reads_refused_without_caps():
    call = _service_call(_Ctx(None))
    for connector, action in (
        ("audd", "recognize"),
        ("telegram", "get_updates"),
        ("mono", "get_identity"),
    ):
        out = call(connector=connector, action=action, params={})
        assert out["ok"] is False, (connector, action, out)
        assert out["error_code"] == "finance_capability_required", (
            connector, action, out)


def test_read_prefix_conjunction_cannot_launder_a_write():
    # The veto set cannot carry noun/verb ambiguities (``post``
    # in ``get_post``, ``open`` in ``list_open_orders``), so a
    # conjunction clause must start with a read verb too.
    for action in (
        "get_and_post_tweet", "list_and_close_positions",
        "check_and_start_engine", "get_and_block_card",
        "search_and_link_account", "list_and_play_track",
        "get_and_make_call", "check_and_backup_repo",
        "get_and_comment_issue", "list_and_request_human",
        "get_and_open_position", "search_or_transfer_funds",
        "get_and", "list_or",
    ):
        assert services._is_sensitive(action), action
    # Noun reads and read-and-read names stay ungated.
    for action in (
        "get_post", "get_pull_request", "list_open_orders",
        "list_transfer_events",
        "get_and_list_orders", "search_and_summarize_results",
    ):
        assert not services._is_sensitive(action), action
