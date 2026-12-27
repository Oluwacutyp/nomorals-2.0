"""Devon connectors: the bridge from advice to action on external services.

A connector owns one service's auth flow, credential lifecycle (encrypted
vault — never chat, logs, or argv), live status, and API-legitimate
provisioning (repos, webhooks, keys, releases, ...).

Adding a service: subclass :class:`Connector`, decorate with
:func:`register_connector`, and it appears in ``nm connectors list``.
Shipped: GitHub, Mono (NG bank data), Plaid (US/EU bank data), virtual
cards (Flutterwave), proxy pool, Jumia seller API, Konga buyer browse,
Shopify selling (Admin REST API),
Jiji listings, Telegram Bot API, Discord Bot API, Gmail, Google Drive,
Paystack (NG payments), Stripe (payments), Binance spot, Coinbase
Advanced Trade, Exness (forex/CFD trading), Wise transfers, Notion,
Google Calendar, Trello, X/Twitter, Instagram, LinkedIn, Slack, Twilio,
AWS, Dropbox, YouTube, Spotify, AudD (music recognition), Duffel
(flights) — the framework is deliberately service-agnostic so more slot in.
"""

from __future__ import annotations

from .audd import AudDConnector, AudDError, AudDNetworkError
from .auth import device_flow_token, new_state, pick_scopes, pkce_pair, prompt_secret
from .aws import AWSConnector, AWSError
from .base import (
    AuthMethod,
    Connector,
    ConnectorAccountCapError,
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorRateLimitError,
    ConnectorStatus,
    ConnectorValidationError,
    ConnectResult,
    paginate,
    request_with_retry,
)
from .binance import BinanceConnector, BinanceError
from .checkpoints import (
    CheckpointKind,
    CheckpointState,
    CheckpointStore,
    HumanCheckpoint,
    HumanCheckpointPending,
    request_human_action,
)
from .coinbase import CoinbaseConnector, CoinbaseError
from .discord import DiscordConnector, DiscordError
from .drive import DriveConnector, DriveError
from .dropbox import DropboxConnector, DropboxError
from .duffel import DuffelConnector, DuffelError
from .exness import ExnessConnector, ExnessError
from .gcalendar import GCalendarConnector, GCalendarError
from .github import GitHubConnector, GitHubError
from .gmail import GmailConnector, GmailError
from .googleflow import GoogleFlowConnector, GoogleFlowError
from .instagram import InstagramConnector, InstagramError
from .jiji import JijiConnector, JijiError
from .jumia import JumiaConnector
from .konga import KongaConnector, KongaError
from .leonardo import LeonardoConnector, LeonardoError
from .limits import limits_table
from .linkedin import LinkedInConnector, LinkedInError
from .mono import MonoConnector
from .nanobanana import NanoBananaConnector, NanoBananaError
from .notion import NotionConnector, NotionError
from .paystack import PaystackConnector, PaystackError
from .plaid import PlaidConnector
from .present import (
    render_capabilities,
    render_categories,
    render_checkpoint_list,
    render_connect_guide,
    render_connector_table,
    render_health_snapshot,
    render_limits,
    render_status,
)
from .proxypool import ProxyPoolConnector
from .registry import (
    connector_categories,
    create_connector,
    describe_connector,
    get_connector,
    health_snapshot,
    list_connectors,
    register_connector,
    search_connectors,
)
from .shopify import ShopifyConnector, ShopifyError
from .slack import SlackConnector, SlackError
from .soundcloud import SoundCloudConnector, SoundCloudError
from .spotify import SpotifyConnector, SpotifyError
from .stabilityai import StabilityAIConnector, StabilityAIError
from .stripe import StripeConnector, StripeError
from .telegram import TelegramConnector, TelegramError
from .trello import TrelloConnector, TrelloError
from .twilio import TwilioConnector, TwilioError
from .virtualcards import VirtualCardsConnector
from .webhooks import (
    WebhookDeduper,
    WebhookEvent,
    parse_event,
    supported_providers,
    verify_signature,
)
from .wise import WiseConnector, WiseError
from .x import XConnector, XError
from .youtube import YouTubeConnector, YouTubeError

__all__ = [
    "AuthMethod",
    "AudDConnector",
    "AudDError",
    "AudDNetworkError",
    "AWSConnector",
    "AWSError",
    "BinanceConnector",
    "BinanceError",
    "CheckpointKind",
    "CheckpointState",
    "CheckpointStore",
    "CoinbaseConnector",
    "CoinbaseError",
    "Connector",
    "ConnectorAccountCapError",
    "ConnectorAuthError",
    "ConnectorError",
    "ConnectorNetworkError",
    "ConnectorNotFoundError",
    "ConnectorRateLimitError",
    "ConnectorValidationError",
    "ConnectorStatus",
    "ConnectResult",
    "DiscordConnector",
    "DiscordError",
    "DropboxConnector",
    "DropboxError",
    "DriveConnector",
    "DriveError",
    "DuffelConnector",
    "DuffelError",
    "ExnessConnector",
    "ExnessError",
    "GCalendarConnector",
    "GCalendarError",
    "GitHubConnector",
    "GitHubError",
    "GmailConnector",
    "GmailError",
    "GoogleFlowConnector",
    "GoogleFlowError",
    "HumanCheckpoint",
    "HumanCheckpointPending",
    "InstagramConnector",
    "InstagramError",
    "JijiConnector",
    "JijiError",
    "JumiaConnector",
    "LinkedInConnector",
    "LinkedInError",
    "KongaConnector",
    "KongaError",
    "ShopifyConnector",
    "ShopifyError",
    "LeonardoConnector",
    "LeonardoError",
    "MonoConnector",
    "NanoBananaConnector",
    "NanoBananaError",
    "NotionConnector",
    "NotionError",
    "PaystackConnector",
    "PaystackError",
    "PlaidConnector",
    "ProxyPoolConnector",
    "SlackConnector",
    "SlackError",
    "SoundCloudConnector",
    "SoundCloudError",
    "SpotifyConnector",
    "SpotifyError",
    "StabilityAIConnector",
    "StabilityAIError",
    "StripeConnector",
    "StripeError",
    "TelegramConnector",
    "TelegramError",
    "TrelloConnector",
    "TrelloError",
    "TwilioConnector",
    "TwilioError",
    "VirtualCardsConnector",
    "WiseConnector",
    "WiseError",
    "YouTubeConnector",
    "YouTubeError",
    "XConnector",
    "XError",
    "connector_categories",
    "create_connector",
    "describe_connector",
    "device_flow_token",
    "get_connector",
    "health_snapshot",
    "list_connectors",
    "new_state",
    "paginate",
    "parse_event",
    "pick_scopes",
    "pkce_pair",
    "prompt_secret",
    "register_connector",
    "limits_table",
    "render_capabilities",
    "render_categories",
    "render_checkpoint_list",
    "render_connect_guide",
    "render_connector_table",
    "render_health_snapshot",
    "render_limits",
    "render_status",
    "request_human_action",
    "request_with_retry",
    "search_connectors",
    "supported_providers",
    "verify_signature",
    "WebhookDeduper",
    "WebhookEvent",
]
