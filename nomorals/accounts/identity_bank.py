"""Persona bank for signups — any name shape the owner chooses.

A persona is a consistent identity draft for a service's signup: the
same persona supplies the name on the form, the username, and the
email address, so a signup never mixes identities halfway through.
As many personas per service as the owner wants (the browser fleet's
disposable accounts each get their own).

Name shape is the owner's choice, never a gate:

* **owner-supplied** — ``mint(name="…")`` / ``first_name``/``last_name``
  recorded verbatim, any shape;
* **realistic generated** (default) — first+surname drawn from the
  locale's real name pools;
* **disposable-labelled** — ``name_shape="disposable"`` draws from the
  obviously-disposable surname pool (Trial/Demo/Test/…) when the owner
  wants the draft visibly synthetic.

``disposable`` on a persona is an honesty LABEL shown on the draft
card (this identity is a throwaway draft, not the owner's recorded
identity) — it never gates whether the persona may be used.

Confirmation is owner sovereignty, owner-configurable: by default a
drafted persona is used only after one explicit owner confirmation
(:class:`ConfirmationGate`, one-shot, defaults to "no"; the chat flow
shows the card and proceeds on ``--yes`` or ``/trial confirm
<token>``). A standing owner authorization
(``auto_confirm_personas`` / ``ConfirmationGate(standing_authorization
=True)``) bypasses the per-persona step — the owner already said yes,
standingly. There is no account-count, purpose, or bulk limit here;
the only cap is the owner's own ``max_accounts_per_service`` (see
:mod:`nomorals.accounts.creator`), enforced by the creator/driver.

Personas are stored vault-side (``CredentialVault``, service
``identity_bank``) so they survive restarts and stay encrypted at rest
next to the credentials they belong to. When no vault is available (unit
tests) a plain ``identity_bank_personas`` table in the app DB is used
instead.
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from ..core.errors import NoMoralsError
from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..storage.db import Database
from .creator import generate_password
from .vault import CredentialVault

__all__ = [
    "Persona",
    "IdentityBank",
    "ConfirmationGate",
    "ConfirmationRequired",
    "NIGERIAN_FIRST_NAMES",
    "INTERNATIONAL_FIRST_NAMES",
    "DISPOSABLE_SURNAMES",
    "LOCALE_LAST_NAMES",
    "YORUBA_LAST_NAMES",
    "HAUSA_LAST_NAMES",
    "IGBO_LAST_NAMES",
    "NIGERIAN_LAST_NAMES",
    "INTERNATIONAL_LAST_NAMES",
    "LOCALE_FIRST_NAMES",
    "YORUBA_FIRST_NAMES",
    "HAUSA_FIRST_NAMES",
    "IGBO_FIRST_NAMES",
    "render_persona_card",
]

_log = get_logger(__name__)

#: Nigerian first-name pool — the owner is Nigerian; trial personas draw
#: from here first, then the international pool.
NIGERIAN_FIRST_NAMES = (
    "Chinedu", "Adebayo", "Ngozi", "Adaeze", "Oluwaseun", "Funke",
    "Emeka", "Chiamaka", "Tunde", "Yetunde", "Ibrahim", "Fatima",
    "Nnamdi", "Blessing", "Kelechi", "Halima", "Segun", "Amara",
    "Olumide", "Zainab", "Ifeanyi", "Aisha", "Damilola", "Ngozika",
)

#: International first-name pool (fallback variety).
INTERNATIONAL_FIRST_NAMES = (
    "Alex", "Sam", "Jordan", "Casey", "Riley", "Morgan",
    "Priya", "Diego", "Mei", "Lucas", "Sofia", "Yuki",
)

#: Surnames that mark a persona as obviously disposable. An
#: owner-selectable name shape (``name_shape="disposable"``) for when
#: a visibly-synthetic draft is wanted — no longer the forced default.
DISPOSABLE_SURNAMES = (
    "Trial", "Demo", "Test", "Temp", "Guest",
)

#: Realistic surname pools per locale — the default generated shape.
YORUBA_LAST_NAMES = (
    "Adeyemi", "Ogunleye", "Adebayo", "Olawale", "Bakare",
    "Oyelaran", "Adebowale", "Ogundele", "Akinola", "Fashola",
    "Oyetola", "Adepoju", "Ogunrinde", "Afolabi", "Oyelami",
)
HAUSA_LAST_NAMES = (
    "Musa", "Bello", "Abubakar", "Sani", "Usman",
    "Aminu", "Garba", "Ibrahim", "Yusuf", "Aliyu",
)
IGBO_LAST_NAMES = (
    "Okafor", "Eze", "Okonkwo", "Nwosu", "Obi",
    "Okeke", "Nnamdi", "Umeh", "Onyema", "Ekwueme",
)
NIGERIAN_LAST_NAMES = YORUBA_LAST_NAMES + HAUSA_LAST_NAMES + IGBO_LAST_NAMES
INTERNATIONAL_LAST_NAMES = (
    "Smith", "Garcia", "Kim", "Novak", "Haddad",
    "Meyer", "Rossi", "Dubois", "Silva", "Nair",
)

#: locale -> realistic surname pool
LOCALE_LAST_NAMES: dict[str, tuple[str, ...]] = {
    "ng_yoruba": YORUBA_LAST_NAMES,
    "ng_hausa": HAUSA_LAST_NAMES,
    "ng_igbo": IGBO_LAST_NAMES,
    "ng": NIGERIAN_LAST_NAMES,
    "intl": INTERNATIONAL_LAST_NAMES,
}

#: Locale name pools — the user's language scope puts Ekiti/Ilawe
#: Ekiti Yoruba first, then Hausa, Igbo, then international.
YORUBA_FIRST_NAMES = (
    "Adeyinka", "Oluwadamilola", "Ayomide", "Temilade", "Oluwatosin",
    "Ifeoluwa", "Oluwaseyi", "Adedayo", "Oluwabukola", "Kayode",
    "Folashade", "Omolola", "Adebisi", "Olanrewaju", "Titilayo",
    "Oluwafemi", "Adeola", "Oluwaseun", "Morenikeji", "Ayodele",
    "Tunde", "Yetunde", "Funke", "Segun", "Olumide", "Damilola",
)
HAUSA_FIRST_NAMES = (
    "Ibrahim", "Fatima", "Aisha", "Musa", "Halima",
    "Zainab", "Abubakar", "Hadiza", "Usman", "Aminu",
    "Maryam", "Sani", "Bilkisu", "Nasir", "Hauwa",
)
IGBO_FIRST_NAMES = (
    "Chinedu", "Ngozi", "Adaeze", "Emeka", "Chiamaka",
    "Nnamdi", "Kelechi", "Ifeanyi", "Amara", "Obinna",
    "Nkechi", "Obioma", "Uchenna", "Chioma", "Ebuka",
)

#: locale -> first-name pool
LOCALE_FIRST_NAMES: dict[str, tuple[str, ...]] = {
    "ng_yoruba": YORUBA_FIRST_NAMES,
    "ng_hausa": HAUSA_FIRST_NAMES,
    "ng_igbo": IGBO_FIRST_NAMES,
    "ng": NIGERIAN_FIRST_NAMES,
    "intl": INTERNATIONAL_FIRST_NAMES,
}

#: Lagos-shaped address components for generated personas
_NG_STREETS = (
    "Allen Avenue", "Awolowo Road", "Admiralty Way", "Opebi Road",
    "Herbert Macaulay Way", "Adeola Odeku Street", "Cameron Road",
    "Toyin Street", "Mobolaji Bank Anthony Way", "Adeniran Ogunsanya Street",
    "Bode Thomas Street", "Acme Road", "Ogunnusi Road", "Ikotun Road",
)
_NG_AREAS = (
    "Ikeja", "Lekki Phase 1", "Ikoyi", "Yaba", "Victoria Island",
    "Surulere", "Ogba", "Maryland", "Gbagada", "Ajah",
)

#: Nigerian mobile prefixes (NCC allocations)
_NG_MOBILE_PREFIXES = (
    "803", "805", "807", "809", "810", "813", "816", "817", "818",
    "819", "703", "706", "708", "802", "808", "812", "701", "902",
    "903", "915",
)

#: neutral interest lines — personas need a bio on many signup forms
_BIO_LINES = (
    "football & afrobeats 🎶", "tech enthusiast 💻", "foodie 🍲",
    "gaming 🎮", "movies & series 🎬", "fitness 🏋️",
    "photography 📸", "music lover 🎧", "reading & travel ✈️",
    "fashion 👗", "crypto curious 🪙", "content creator 📱",
)


def _ng_address(rng: random.Random) -> str:
    """A Lagos-shaped street address (synthetic, disposable)."""
    num = rng.randint(1, 120)
    street = rng.choice(_NG_STREETS)
    area = rng.choice(_NG_AREAS)
    return f"{num} {street}, {area}, Lagos"


def _ng_phone(rng: random.Random) -> str:
    """A +234 mobile-shaped number (synthetic, disposable)."""
    prefix = rng.choice(_NG_MOBILE_PREFIXES)
    rest = rng.randint(1_000_000, 9_999_999)
    return f"+234 {prefix} {rest // 10000:04d} {rest % 10000:04d}"


def _persona_bio(rng: random.Random) -> str:
    return rng.choice(_BIO_LINES)


def _handle_variants(first: str, last: str,
                     rng: random.Random) -> list[str]:
    """Social-handle candidates (no dots — handles, not emails)."""
    import re
    f = re.sub(r"[^a-z]", "", first.lower()) or "user"
    l = re.sub(r"[^a-z]", "", last.lower()) or "trial"
    suffix = f"{rng.randint(10, 99)}"
    cands = [f"{f}_{l}", f"{f}{l}{suffix}", f"the{f}{suffix}",
             f"{f}.{l}{suffix}"]
    seen: set[str] = set()
    return [c for c in cands if not (c in seen or seen.add(c))]


#: vault service under which personas are stored.
VAULT_SERVICE = "identity_bank"

#: persona reuse window — a persona minted for a service is reused for
#: that service's retries inside this window instead of minting anew.
REUSE_WINDOW_SECONDS = 7 * 24 * 3600


class ConfirmationRequired(NoMoralsError):
    """Raised when a signup is attempted without owner confirmation
    (per-persona or standing authorization). Sovereignty, not a
    purpose screen: the owner confirms once, or standingly."""


@dataclass
class Persona:
    """One consistent persona for a service's signup, any name shape.

    ``disposable`` is an honesty label (throwaway draft vs owner-chosen
    identity), ``name_shape`` records how the name was chosen
    (``realistic`` / ``disposable`` / ``owner`` / any owner label).
    Neither gates use."""

    id: str
    service: str
    first_name: str
    last_name: str
    username_variants: list[str] = field(default_factory=list)
    handle_variants: list[str] = field(default_factory=list)
    dob: str = ""  # ISO date, always an adult (21–45y)
    address: str = ""  # generated Nigerian address shape
    phone: str = ""  # generated +234 mobile shape (disposable)
    bio: str = ""  # short neutral interests line
    locale: str = "ng_yoruba"  # name-pool locale
    email: str = ""  # filled at drive time from a disposable address
    email_provider: str = ""
    password: str = ""
    disposable: bool = True
    name_shape: str = "realistic"
    created_at: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "service": self.service,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "username_variants": list(self.username_variants),
            "handle_variants": list(self.handle_variants),
            "dob": self.dob,
            "address": self.address,
            "phone": self.phone,
            "bio": self.bio,
            "locale": self.locale,
            "email": self.email,
            "email_provider": self.email_provider,
            "password": self.password,
            "disposable": self.disposable,
            "name_shape": self.name_shape,
            "created_at": self.created_at,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Persona":
        return cls(
            id=str(data.get("id", "")),
            service=str(data.get("service", "")),
            first_name=str(data.get("first_name", "")),
            last_name=str(data.get("last_name", "")),
            username_variants=list(data.get("username_variants") or []),
            handle_variants=list(data.get("handle_variants") or []),
            dob=str(data.get("dob", "")),
            address=str(data.get("address", "")),
            phone=str(data.get("phone", "")),
            bio=str(data.get("bio", "")),
            locale=str(data.get("locale", "ng_yoruba")),
            email=str(data.get("email", "")),
            email_provider=str(data.get("email_provider", "")),
            password=str(data.get("password", "")),
            disposable=bool(data.get("disposable", True)),
            name_shape=str(data.get("name_shape") or (
                "disposable"
                if str(data.get("last_name", "")) in DISPOSABLE_SURNAMES
                else "realistic")),
            created_at=float(data.get("created_at", 0) or 0),
            metadata=dict(data.get("metadata") or {}),
        )

    @classmethod
    def from_trial_identity(cls, identity: dict[str, Any], *,
                            rng: random.Random | None = None) -> Persona:
        """Build a driver-ready Persona from a sealed binder identity.

        Takes a plain identity dict — the shape
        :func:`nomorals.agents.trial.identity.generate_trial_identity`
        returns — so this module stays trial-agnostic (no import of the
        trial package). Identity fields (name, email, phone, password,
        username) come from the binder; the form-filling remainder
        (dob, address, bio, username/handle variants) comes from this
        module's own generators. The id is deterministic from the
        binder identity (``persona-trial-<service>-<username>``) so
        re-deriving the same bound identity yields the same bank row
        instead of orphan rows.
        """
        rng = rng or random.Random()
        service = str(identity.get("service") or "").strip().lower()
        full = str(identity.get("name") or "").strip()
        first = str(identity.get("first_name") or "").strip()
        last = str(identity.get("last_name") or "").strip()
        if full and not (first and last):
            parts = full.split(None, 1)
            first = first or parts[0]
            last = last or (parts[1] if len(parts) > 1 else "")
        if not first:
            first = rng.choice(YORUBA_FIRST_NAMES)
        if not last:
            last = rng.choice(YORUBA_LAST_NAMES)
        username = str(identity.get("username") or "")
        email = str(identity.get("email") or "")
        variants = ([username] + _username_variants(first, last, rng)
                    if username else _username_variants(first, last, rng))
        seen: set[str] = set()
        username_variants = [v for v in variants
                             if not (v in seen or seen.add(v))]
        handles = ([username] + _handle_variants(first, last, rng)
                   if username else _handle_variants(first, last, rng))
        seen = set()
        handle_variants = [h for h in handles
                           if not (h in seen or seen.add(h))]
        return cls(
            id=(f"persona-trial-{service}-{username}" if username
                else new_id("persona")),
            service=service,
            first_name=first,
            last_name=last,
            username_variants=username_variants,
            handle_variants=handle_variants,
            dob=_adult_dob(rng),
            address=_ng_address(rng),
            phone=str(identity.get("phone") or ""),
            bio=_persona_bio(rng),
            locale="ng_yoruba",
            email=email,
            email_provider=email.split("@")[1] if "@" in email else "",
            password=str(identity.get("password") or ""),
            disposable=bool(identity.get("disposable", True)),
            name_shape=str(identity.get("name_shape") or "realistic"),
            created_at=float(identity.get("created_at") or time.time()),
            metadata={"pool": "trial-identity",
                      "disposable": bool(identity.get("disposable", True)),
                      "trial_binder": True},
        )


def _username_variants(first: str, last: str, rng: random.Random) -> list[str]:
    """Deterministic-per-persona username candidates, most-likely first."""
    import re

    f = re.sub(r"[^a-z]", "", first.lower()) or "user"
    l = re.sub(r"[^a-z]", "", last.lower()) or "trial"
    suffix = f"{rng.randint(1000, 9999)}"
    cands = [
        f"{f}.{l}{suffix}",
        f"{f}_{l}{suffix}",
        f"{f}{l}{suffix}",
        f"{f[0]}{l}{suffix}",
        f"{f}.{l}",
    ]
    # de-dupe, keep order
    seen: set[str] = set()
    out = []
    for c in cands:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _adult_dob(rng: random.Random) -> str:
    """Random adult date of birth (21–45 years ago), ISO format."""
    import datetime

    today = datetime.date.today()
    years = rng.randint(21, 45)
    try:
        dob = today.replace(year=today.year - years)
    except ValueError:  # Feb 29 edge
        dob = today.replace(year=today.year - years, day=28)
    return dob.isoformat()


class IdentityBank:
    """Mints, stores (vault-side), and reuses signup personas —
    as many per service as the owner wants, any name shape."""

    def __init__(
        self,
        db: Database | None = None,
        vault: CredentialVault | None = None,
    ) -> None:
        self.db = db
        self.vault = vault
        if db is not None and vault is None:
            self._ensure_table()

    # ── persistence ───────────────────────────────────────────────

    def _ensure_table(self) -> None:
        assert self.db is not None
        with self.db.transaction():
            self.db.execute(
                """
                CREATE TABLE IF NOT EXISTS identity_bank_personas (
                    id TEXT PRIMARY KEY,
                    service TEXT NOT NULL DEFAULT '',
                    data TEXT NOT NULL DEFAULT '{}',
                    updated_at REAL NOT NULL DEFAULT 0
                )
                """
            )
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_identity_bank_service "
                "ON identity_bank_personas(service)"
            )

    def _save(self, persona: Persona) -> None:
        if self.vault is not None:
            self.vault.store(
                service=VAULT_SERVICE,
                username=persona.id,
                password="",
                credential_type="persona",
                tags=(["persona", persona.service]
                      + (["disposable"] if persona.disposable else [])),
                metadata=persona.to_dict(),
            )
            return
        if self.db is None:
            return
        with self.db.transaction():
            self.db.execute(
                "INSERT OR REPLACE INTO identity_bank_personas "
                "(id, service, data, updated_at) VALUES (?, ?, ?, ?)",
                (persona.id, persona.service, json.dumps(persona.to_dict()),
                 time.time()),
            )

    def _load_all(self, service: str) -> list[Persona]:
        service = service.strip().lower()
        out: list[Persona] = []
        if self.vault is not None:
            for cred in self.vault.list_all(service=VAULT_SERVICE,
                                            active_only=True):
                meta = cred.metadata or {}
                if str(meta.get("service", "")).lower() != service:
                    continue
                try:
                    out.append(Persona.from_dict(meta))
                except Exception:  # noqa: BLE001 - skip corrupt rows
                    continue
            return sorted(out, key=lambda p: p.created_at)
        if self.db is None:
            return out
        rows = self.db.query(
            "SELECT data FROM identity_bank_personas WHERE service = ? "
            "ORDER BY updated_at",
            (service,),
        )
        for row in rows or []:
            try:
                out.append(Persona.from_dict(json.loads(row["data"] or "{}")))
            except Exception:  # noqa: BLE001 - skip corrupt rows
                continue
        return out

    # ── minting ───────────────────────────────────────────────────

    def mint(self, service: str, *,
             rng: random.Random | None = None,
             locale: str = "ng_yoruba",
             name: str | None = None,
             first_name: str | None = None,
             last_name: str | None = None,
             name_shape: str = "realistic",
             disposable: bool | None = None,
             email: str = "") -> Persona:
        """Mint a fresh persona for ``service`` and store it.

        Always mints a NEW persona — minting is never capped here, so
        a service can hold as many personas (fleet accounts) as the
        owner wants. The persona is a *draft* until the owner confirms
        it (per-persona or standing authorization).

        Args:
            service: Service the persona is minted for
            rng: Seeded RNG for reproducible personas (default: fresh)
            locale: Name-pool locale — ``ng_yoruba`` (Ekiti/Ilawe Ekiti
                Yoruba first), ``ng_hausa``, ``ng_igbo``, ``ng``,
                ``intl``. Unknown locales fall back to ``ng_yoruba``.
            name: Owner-supplied full name, recorded verbatim (any
                shape). Wins over generated names.
            first_name / last_name: Owner-supplied parts, verbatim;
                a missing part is generated in the chosen shape.
            name_shape: ``"realistic"`` (default, locale surname pool),
                ``"disposable"`` (visibly-synthetic surname pool), or
                any owner label (generated realistically, labelled as
                given). Never a refusal.
            disposable: Honesty label for the card. Defaults to True
                for generated drafts, False for owner-supplied names.
            email: Owner-supplied email for the persona, if any.
        """
        rng = rng or random.Random()
        service = service.strip().lower()
        locale = (locale or "ng_yoruba").strip().lower()
        shape = (name_shape or "realistic").strip().lower() or "realistic"
        first_pool = LOCALE_FIRST_NAMES.get(locale) or YORUBA_FIRST_NAMES
        last_pool = (DISPOSABLE_SURNAMES if shape == "disposable"
                     else LOCALE_LAST_NAMES.get(locale)
                     or YORUBA_LAST_NAMES)
        supplied_name = bool((name or "").strip()
                             or (first_name or "").strip()
                             or (last_name or "").strip())
        first = (first_name or "").strip()
        last = (last_name or "").strip()
        if (name or "").strip() and not (first and last):
            parts = str(name).strip().split(None, 1)
            first = first or parts[0]
            last = last or (parts[1] if len(parts) > 1 else "")
        if not first:
            first = rng.choice(first_pool)
        if not last:
            last = rng.choice(last_pool)
        if supplied_name and shape == "realistic":
            shape = "owner"
        is_disposable = (not supplied_name) if disposable is None \
            else bool(disposable)
        persona = Persona(
            id=new_id("persona"),
            service=service,
            first_name=first,
            last_name=last,
            username_variants=_username_variants(first, last, rng),
            handle_variants=_handle_variants(first, last, rng),
            dob=_adult_dob(rng),
            address=_ng_address(rng),
            phone=_ng_phone(rng),
            bio=_persona_bio(rng),
            locale=locale,
            email=(email or "").strip(),
            email_provider=(email.split("@")[1]
                            if email and "@" in email else ""),
            password=generate_password(20),
            disposable=is_disposable,
            name_shape=shape,
            created_at=time.time(),
            metadata={"pool": locale, "disposable": is_disposable,
                      "name_shape": shape},
        )
        self._save(persona)
        _log.info("minted persona %s for %s (shape=%s)",
                  persona.id, service, shape)
        return persona

    def get_or_mint(self, service: str, *,
                    rng: random.Random | None = None,
                    locale: str = "ng_yoruba",
                    fresh: bool = False,
                    **mint_kwargs: Any) -> Persona:
        """Reuse the service's current persona, or mint one.

        Default reuse is exactly-once for ONE creation flow: the same
        persona across a signup's retries (same name, username
        attempts, temp email) inside the reuse window. ``fresh=True``
        mints a distinct persona instead — the second-account / fleet
        path — and never refuses because one already exists.
        """
        service = service.strip().lower()
        if not fresh and not mint_kwargs:
            now = time.time()
            for persona in reversed(self._load_all(service)):
                if now - persona.created_at < REUSE_WINDOW_SECONDS:
                    return persona
        return self.mint(service, rng=rng, locale=locale, **mint_kwargs)

    def adopt(self, persona: Persona) -> Persona:
        """Store a persona minted elsewhere so the driver can resolve
        it by id — e.g. a persona built from a sealed trial-binder
        identity via :meth:`Persona.from_trial_identity`. The bank
        stays the working store; the minting source stays the caller.
        """
        self._save(persona)
        _log.info("adopted persona %s for %s", persona.id, persona.service)
        return persona

    def get(self, persona_id: str) -> Persona | None:
        """Fetch a persona by id (vault or table backend)."""
        if self.vault is not None:
            for cred in self.vault.list_all(service=VAULT_SERVICE,
                                            active_only=True):
                if cred.username == persona_id:
                    try:
                        return Persona.from_dict(cred.metadata or {})
                    except Exception:  # noqa: BLE001
                        return None
            return None
        if self.db is None:
            return None
        row = self.db.query_one(
            "SELECT data FROM identity_bank_personas WHERE id = ?",
            (persona_id,),
        )
        if not row:
            return None
        try:
            return Persona.from_dict(json.loads(row["data"] or "{}"))
        except Exception:  # noqa: BLE001
            return None

    def list(self, service: str | None = None) -> list[Persona]:
        """All stored personas, optionally filtered by service."""
        if service:
            return self._load_all(service)
        # unfiltered: scan everything (small table by design)
        if self.vault is not None:
            out = []
            for cred in self.vault.list_all(service=VAULT_SERVICE,
                                            active_only=True):
                try:
                    out.append(Persona.from_dict(cred.metadata or {}))
                except Exception:  # noqa: BLE001
                    continue
            return sorted(out, key=lambda p: p.created_at)
        if self.db is None:
            return []
        rows = self.db.query(
            "SELECT data FROM identity_bank_personas ORDER BY updated_at")
        out = []
        for row in rows or []:
            try:
                out.append(Persona.from_dict(json.loads(row["data"] or "{}")))
            except Exception:  # noqa: BLE001
                continue
        return out


def render_persona_card(persona: Persona, service: str) -> str:
    """The draft-identity card shown before confirmation.

    Styled as a full identity dossier — everything a signup form asks
    for, in one glance. The disposable/owner-chosen label is honesty
    labelling on the card, never a gate on using the persona.
    """
    top_user = (persona.username_variants[0]
                if persona.username_variants else "?")
    top_handle = (persona.handle_variants[0]
                  if persona.handle_variants else "?")
    if persona.email:
        email_lines = [f"✉️   email:     {persona.email}"]
    else:
        email_lines = [
            "✉️   email:     temp address (minted at signup time)"]
    phone_label = "  (temp SMS)" if persona.disposable else ""
    lines = [
        "⚠️  SIGNUP IDENTITY DRAFT — confirm before I use it",
        "┈" * 46,
        f"👤  name:      {persona.name}",
        f"🌍  locale:    {persona.locale}",
        f"🎂  dob:       {persona.dob} (adult)",
        f"🏠  address:   {persona.address or '—'}",
        f"📱  phone:     {persona.phone or '—'}{phone_label}",
        *email_lines,
        f"👾  username:  {top_user}",
        f"📣  handle:    @{top_handle}",
        f"📝  bio:       {persona.bio or '—'}",
        "",
        "username options: " + (", ".join(persona.username_variants[:5])
                               or "—"),
        "┈" * 46,
    ]
    if persona.disposable:
        lines.append(
            "This is a DISPOSABLE draft identity — a throwaway persona, "
            "not your recorded details.")
    else:
        lines.append(
            "This is an owner-chosen identity draft, as supplied.")
    lines.append(
        "I will not proceed without your confirmation (or your "
        "standing authorization). Credentials are stored in your vault.")
    return "\n".join(lines)


class ConfirmationGate:
    """One-shot explicit confirmation for persona use — owner
    sovereignty, owner-configurable.

    ``request()`` registers a pending confirmation and returns a token.
    ``confirm(token, reply)`` returns True only for an explicit yes —
    anything else (including empty/ambiguous replies) is False and the
    token stays pending. ``consume(token)`` one-shot-redeems a token
    that was explicitly confirmed (exactly-once: a token never
    redeems twice). The gate never defaults to yes — UNLESS the owner
    gave a standing authorization (``standing_authorization=True``,
    from ``auto_confirm_personas``): then requests arrive
    pre-confirmed and no per-persona magic words are needed. That is
    the owner's own standing yes, revocable via
    :meth:`set_standing_authorization`.
    """

    #: replies that count as explicit confirmation (case-insensitive,
    #: stripped). Anything else is not confirmation.
    YES_REPLIES = frozenset({"yes", "y", "confirm", "confirmed",
                             "proceed", "go ahead", "do it", "ok"})

    def __init__(self, ttl_seconds: float = 3600.0, *,
                 standing_authorization: bool = False) -> None:
        self.ttl_seconds = ttl_seconds
        self.standing_authorization = bool(standing_authorization)
        self._pending: dict[str, dict[str, Any]] = {}

    def set_standing_authorization(self, authorized: bool) -> None:
        """Record/revoke the owner's standing persona authorization."""
        self.standing_authorization = bool(authorized)

    def request(self, *, subject: str, card: str,
                payload: dict[str, Any] | None = None) -> str:
        """Register a pending confirmation. Returns the token."""
        token = new_id("confirm")
        self._pending[token] = {
            "subject": subject,
            "card": card,
            "payload": dict(payload or {}),
            "expires_at": time.time() + self.ttl_seconds,
            # Standing owner authorization pre-confirms; consume()
            # stays one-shot either way.
            "confirmed": self.standing_authorization,
        }
        self._prune()
        return token

    def confirm(self, token: str, reply: str) -> bool:
        """Record an explicit yes. Returns True only on explicit yes."""
        entry = self._pending.get(token)
        if entry is None or time.time() > entry["expires_at"]:
            self._pending.pop(token, None)
            return False
        if (reply or "").strip().lower() in self.YES_REPLIES:
            entry["confirmed"] = True
            return True
        return False

    def consume(self, token: str) -> dict[str, Any] | None:
        """One-shot redeem: returns the payload iff explicitly confirmed,
        then invalidates the token. Never returns a payload twice."""
        entry = self._pending.pop(token, None)
        if entry is None or time.time() > entry["expires_at"]:
            return None
        if not entry.get("confirmed"):
            return None
        return dict(entry.get("payload") or {})

    def is_pending(self, token: str) -> bool:
        entry = self._pending.get(token)
        return bool(entry and time.time() <= entry["expires_at"]
                    and not entry.get("confirmed"))

    def _prune(self) -> None:
        now = time.time()
        for token in [t for t, e in self._pending.items()
                      if now > e["expires_at"]]:
            del self._pending[token]
