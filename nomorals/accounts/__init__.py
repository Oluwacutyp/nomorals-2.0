"""Account management and credential vault.

This module provides secure credential storage, account lifecycle management,
and session handling for the bot's various service integrations.

The bot can:
- Create and manage its own accounts (email, social, etc.)
- Store credentials securely (AES-256 encryption)
- Handle OAuth tokens, API keys, session cookies
- Rotate credentials and manage expiry
- Support multiple identity profiles

Account creation follows the human-in-the-loop checkpoint discipline:
no default limit on accounts per service (only the owner's own
``max_accounts_per_service`` cap), identity of the owner's choosing
(recorded, supplied, or persona of any name shape), and human
verification steps (CAPTCHA, email/phone checks) pause on a persisted
checkpoint instead of being bypassed.
"""

from .browser_login import (
    PASSWORD_FIELD_CANDIDATES,
    USERNAME_FIELD_CANDIDATES,
    LoginCaptchaRequired,
    LoginConfig,
    LoginFailed,
    PasswordChangeConfig,
    change_password_on_site,
    ensure_login,
    login_with_vault,
    type_like_human,
)
from .creator import (
    AccountCheckpoint,
    AccountCheckpointPending,
    AccountCreator,
    AccountExistsError,
    AccountOwnerOptions,
    CheckpointKind,
    CheckpointState,
    CheckpointStore,
    CreatedAccount,
    MissingOwnerIdentity,
    resolve_account_owner_options,
)
from .deletion import (
    DIFFICULTIES,
    SEEDS,
    STALE_AFTER_DAYS,
    DeletionGuide,
    DeletionStep,
    DeletionStore,
    is_stale,
    parse_delete_request,
    render_guide,
    render_walk_step,
    slugify_service,
    walk_advance,
    walk_current,
    walk_reset,
)
from .health import (
    LOCKED_MARKERS,
    LOGGED_OUT_MARKERS,
    VERIFICATION_MARKERS,
    AccountHealth,
    check_account_health,
    check_all_health,
    render_health_board,
)
from .identity_bank import (
    DISPOSABLE_SURNAMES,
    HAUSA_FIRST_NAMES,
    IGBO_FIRST_NAMES,
    INTERNATIONAL_FIRST_NAMES,
    LOCALE_FIRST_NAMES,
    LOCALE_LAST_NAMES,
    NIGERIAN_FIRST_NAMES,
    YORUBA_FIRST_NAMES,
    ConfirmationGate,
    ConfirmationRequired,
    IdentityBank,
    Persona,
    render_persona_card,
)
from .manager import AccountManager, estimate_secret_strength
from .provisioning import (
    PROVISION_REGISTRY,
    LicenseStep,
    ProvisionDriver,
    ProvisionOutcome,
    ProvisionResult,
    ProvisionService,
    bridge_vault_credentials,
    classify_missing_credential,
    get_provision_bundle,
    get_provision_service,
    provisioned_status,
    register_provision_bundle,
    register_provision_service,
    resolve_provision_services,
)
from .sessions import (
    OAuthToken,
    Session,
    SessionInvalid,
    SessionManager,
    TokenRefreshError,
)
from .signup_driver import (
    ALLOWED_TRANSITIONS,
    KNOWN_SIGNUP_URLS,
    PageDriver,
    SignupAttempt,
    SignupAttemptStore,
    SignupDriver,
    SignupStage,
    WallKind,
    classify_wall,
    render_attempt_progress,
    render_attempt_summary,
)
from .temp_mail import (
    CASCADE_PROVIDERS as MAIL_CASCADE_PROVIDERS,
)
from .temp_mail import (
    PROVIDERS as MAIL_PROVIDERS,
)
from .temp_mail import (
    GuerrillaMailProvider,
    MailMessage,
    MailTmProvider,
    OneSecMailProvider,
    OwnDomainListener,
    OwnDomainProvider,
    OwnDomainStore,
    TempAddress,
    TempMailProvider,
    ensure_own_domain_mail_job,
    own_domain_listener_alive,
    own_domain_name,
    own_domain_status,
    run_own_domain_mail_tick_once,
    start_own_domain_listener,
    stop_own_domain_listener,
)
from .temp_mail import (
    default_store_path as own_domain_store_path,
)
from .temp_mail import (
    delete_message as delete_temp_mail_message,
)
from .temp_mail import (
    get_provider as get_mail_provider,
)
from .temp_mail import (
    grab_address as grab_temp_address,
)
from .temp_mail import (
    grab_address_cascade as grab_temp_address_cascade,
)
from .temp_mail import (
    wait_code as wait_temp_mail_code,
)
from .temp_sms import (
    CASCADE_PROVIDERS as SMS_CASCADE_PROVIDERS,
)
from .temp_sms import (
    PROVIDERS as SMS_PROVIDERS,
)
from .temp_sms import (
    SevenSimProvider,
    SimcodesProvider,
    SmsMessage,
    TempNumber,
    TempSmsProvider,
)
from .temp_sms import (
    get_provider as get_sms_provider,
)
from .temp_sms import (
    grab_number as grab_temp_number,
)
from .temp_sms import (
    grab_number_cascade as grab_temp_number_cascade,
)
from .temp_sms import (
    wait_code as wait_temp_sms_code,
)
from .vault import AccountProfile, Credential, CredentialVault

__all__ = [
    "CredentialVault",
    "Credential",
    "AccountProfile",
    "AccountManager",
    "estimate_secret_strength",
    "PROVISION_REGISTRY",
    "LicenseStep",
    "ProvisionDriver",
    "ProvisionOutcome",
    "ProvisionResult",
    "ProvisionService",
    "bridge_vault_credentials",
    "classify_missing_credential",
    "get_provision_bundle",
    "get_provision_service",
    "provisioned_status",
    "register_provision_bundle",
    "register_provision_service",
    "resolve_provision_services",
    "LoginConfig",
    "LoginFailed",
    "LoginCaptchaRequired",
    "login_with_vault",
    "ensure_login",
    "type_like_human",
    "PasswordChangeConfig",
    "change_password_on_site",
    "USERNAME_FIELD_CANDIDATES",
    "PASSWORD_FIELD_CANDIDATES",
    "AccountCreator",
    "AccountOwnerOptions",
    "resolve_account_owner_options",
    "CreatedAccount",
    "AccountCheckpoint",
    "AccountCheckpointPending",
    "AccountExistsError",
    "MissingOwnerIdentity",
    "CheckpointKind",
    "CheckpointState",
    "CheckpointStore",
    "SessionManager",
    "Session",
    "OAuthToken",
    "SessionInvalid",
    "TokenRefreshError",
    "AccountHealth",
    "check_account_health",
    "check_all_health",
    "render_health_board",
    "LOCKED_MARKERS",
    "VERIFICATION_MARKERS",
    "LOGGED_OUT_MARKERS",
    "TempMailProvider",
    "OneSecMailProvider",
    "GuerrillaMailProvider",
    "MailTmProvider",
    "OwnDomainProvider",
    "OwnDomainStore",
    "OwnDomainListener",
    "TempAddress",
    "MailMessage",
    "get_mail_provider",
    "grab_temp_address",
    "grab_temp_address_cascade",
    "wait_temp_mail_code",
    "delete_temp_mail_message",
    "start_own_domain_listener",
    "stop_own_domain_listener",
    "own_domain_listener_alive",
    "own_domain_status",
    "own_domain_name",
    "own_domain_store_path",
    "run_own_domain_mail_tick_once",
    "ensure_own_domain_mail_job",
    "MAIL_PROVIDERS",
    "MAIL_CASCADE_PROVIDERS",
    "TempSmsProvider",
    "SimcodesProvider",
    "SevenSimProvider",
    "TempNumber",
    "SmsMessage",
    "get_sms_provider",
    "grab_temp_number",
    "grab_temp_number_cascade",
    "wait_temp_sms_code",
    "SMS_PROVIDERS",
    "SMS_CASCADE_PROVIDERS",
    "Persona",
    "IdentityBank",
    "ConfirmationGate",
    "ConfirmationRequired",
    "NIGERIAN_FIRST_NAMES",
    "INTERNATIONAL_FIRST_NAMES",
    "DISPOSABLE_SURNAMES",
    "LOCALE_LAST_NAMES",
    "render_persona_card",
    "LOCALE_FIRST_NAMES",
    "YORUBA_FIRST_NAMES",
    "HAUSA_FIRST_NAMES",
    "IGBO_FIRST_NAMES",
    "SignupStage",
    "WallKind",
    "SignupAttempt",
    "SignupAttemptStore",
    "SignupDriver",
    "PageDriver",
    "classify_wall",
    "KNOWN_SIGNUP_URLS",
    "ALLOWED_TRANSITIONS",
    "render_attempt_summary",
    "render_attempt_progress",
    "DIFFICULTIES",
    "STALE_AFTER_DAYS",
    "DeletionGuide",
    "DeletionStep",
    "DeletionStore",
    "SEEDS",
    "is_stale",
    "parse_delete_request",
    "render_guide",
    "render_walk_step",
    "slugify_service",
    "walk_advance",
    "walk_current",
    "walk_reset",
    "AccountsPipeline",
    "health_sweep_parallel",
    "run_accounts_department",
    "accounts_department_health",
]


# Department corporation surface (wave 10), loaded lazily so
# `python -m nomorals.accounts.department` stays warning-free and
# package import never pays for the department organ.
_DEPARTMENT_EXPORTS = {'AccountsPipeline': 'AccountsPipeline', 'health_sweep_parallel': 'health_sweep_parallel', 'run_accounts_department': 'run_accounts_department', 'accounts_department_health': 'health'}


def __getattr__(name: str):
    if name in _DEPARTMENT_EXPORTS:
        from . import department as _dept
        return getattr(_dept, _DEPARTMENT_EXPORTS[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
