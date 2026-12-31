"""Cross-platform identity: one person, every surface.

The problem: the same human is "Mama" on WhatsApp, @mama_vee on Telegram,
and mama.vee on Discord — three strangers to the system. Memories split,
relationships split, context splits. She talks to the same person three
times without knowing it.

The fix: identity resolution. Link platform identities into one person
record, mined from actual signals — never guessed:

* **Phone number** — the strongest link. A WhatsApp *phone* JID
  (2348012345678@s.whatsapp.net / @c.us) IS a phone number; a Telegram
  contact sharing the same number is the same person. Deterministic.
  A WhatsApp LID (…@lid), group/broadcast/newsletter id, bare digit
  id, or any other platform's numeric id is NEVER a phone: LID digits
  stored as a phone auto-merged strangers whose number happened to
  equal the LID. Bare-digit / phone-JID / LID surfaces of one human
  join only through the attested bridge door
  (:meth:`PersonIdentityStore.bridge_whatsapp_surfaces`).
* **Username** — @handle on Telegram matching a Discord username, or an
  explicit owner-confirmed link. Strong but not deterministic alone.
* **Display name** — weak signal, used only to *suggest* links, never to
  merge automatically.
* **Owner confirmation** — the owner saying "that's the same person" is
  authoritative and overrides everything.

Design rules:
- Merges are explicit and auditable: every link records WHY (signal +
  confidence). Nothing merges silently on a weak signal.
- The owner is always identity #1 — recognized on every platform via the
  existing owner JID/ID allowlists.
- Splits are supported: a wrong merge can be undone without data loss.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import threading
import re
import time
from dataclasses import dataclass, field
from typing import Any

from ..core.cross_stack_bridge import (
    BRIDGE_ATTESTORS as _CORE_BRIDGE_ATTESTORS,
    canon_platform as _bridge_canon_platform,
    canon_surface_id as _bridge_canon_surface_id,
    normalize_explicit_phone_provenance
    as _normalize_phone_provenance,
    phone_provenance_tier as _phone_tier,
    resolve_separated_salt as _resolve_salt,
    whatsapp_id_kind,
)
from ..core.logging_setup import get_logger

_log = get_logger(__name__)

#: Confidence tiers. Only HIGH links merge automatically.
CONF_HIGH = "high"      # phone-number match, owner confirmation
CONF_MEDIUM = "medium"  # username match across platforms
CONF_LOW = "low"
#: Who may attest a bare/JID/LID bridge mapping.  Closed
#: enum, never caller free text — an exposed bridge door
#: with a user-supplied attestor is a merge-anyone primitive.
BRIDGE_ATTESTORS = _CORE_BRIDGE_ATTESTORS
# display-name similarity (suggest only, never merge)


@dataclass
class PlatformIdentity:
    """One face of a person on one platform."""

    platform: str
    platform_id: str  # JID, numeric Telegram ID, Discord user ID…
    display_name: str = ""
    username: str = ""
    phone: str = ""  # digits only, when known
    #: Closed enum (core PHONE_PROVENANCES):
    #: whatsapp_jid | explicit_contact_share |
    #: explicit_operator_asserted | explicit (legacy
    #: stored only) | explicit_member_typed (claim only)
    #: | "" (legacy unlabelled).
    #: A phone key is only as trustworthy as its provenance.
    phone_source: str = ""
    #: Tier-0 claims (member-typed / legacy explicit) are
    #: NEVER stored as plaintext digits: only this salted
    #: HMAC of the claimed number, enough for a same-number
    #: tier>=1 re-attestation to upgrade the label, useless
    #: as a phone book if the JSON leaks.  ``phone`` stays
    #: "" for tier-0 rows.
    phone_claim_hmac: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "platform_id": self.platform_id,
            "display_name": self.display_name,
            "username": self.username,
            "phone": self.phone,
            "phone_source": self.phone_source,
            **({"phone_claim_hmac": self.phone_claim_hmac}
               if self.phone_claim_hmac else {}),
        }


@dataclass
class Person:
    """One human across every surface."""

    person_id: str
    display_name: str = ""
    identities: list[PlatformIdentity] = field(default_factory=list)
    #: person_id -> {"signal": …, "confidence": …, "ts": …}
    links: dict[str, dict[str, Any]] = field(default_factory=dict)
    is_owner: bool = False
    notes: str = ""
    #: Legacy merged-poison quarantine: {} or
    #: {reason, suspect_surfaces, detected_at, status}.
    #: A conflated person is never auto-split; an operator
    #: resolves via resolve_quarantine.
    quarantine: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "person_id": self.person_id,
            "display_name": self.display_name,
            "identities": [i.to_dict() for i in self.identities],
            "links": self.links,
            "is_owner": self.is_owner,
            "notes": self.notes,
            "quarantine": self.quarantine,
            "created_at": self.created_at,
        }

    def has_platform(self, platform: str, platform_id: str) -> bool:
        plat = _canon_platform(platform)
        sid = _canon_surface_id(plat, str(platform_id))
        return any(
            _canon_platform(i.platform) == plat
            and _canon_surface_id(i.platform, i.platform_id) == sid
            for i in self.identities
        )


def _digits(phone: str) -> str:
    return re.sub(r"\D", "", phone or "")


def _canon_platform(platform: str) -> str:
    return _bridge_canon_platform(platform)


def _canon_surface_id(platform: str, platform_id: str) -> str:
    return _bridge_canon_surface_id(platform, platform_id)


def _strong_digits(digits: str) -> str:
    """Full-international digits usable as a phone strong key."""
    return digits if 10 <= len(digits) <= 15 \
        and not digits.startswith("0") else ""


def _phone_from_jid(jid: str) -> str:
    """2348012345678@s.whatsapp.net -> 2348012345678.

    ONLY the phone-JID namespaces.  ``…@lid`` / ``@g.us`` /
    ``@broadcast`` / bare digits / foreign JIDs return ``""`` —
    their digits are an opaque id, never a phone number."""
    text = str(jid or "").strip()
    if whatsapp_id_kind(text) != "phone_jid":
        return ""
    local = text.split("@", 1)[0].split(":", 1)[0]
    if not local.isdigit():
        return ""
    return _strong_digits(local)


def _explicit_phone(phone: str) -> str:
    """Caller-supplied phone strong key, or ``""``.

    Stored/merged on only when unambiguously international
    (``+``/``00`` prefix, 10-15 digits, phone charset only) —
    bare digits collide with national forms and with LIDs, so
    a bare ``phone=`` claim is discarded, never stored."""
    raw = str(phone or "").strip()
    if not re.fullmatch(r"\+?[\d\s().-]+", raw):
        return ""
    digits = _digits(raw)
    if raw.startswith("+"):
        return _strong_digits(digits)
    if raw.startswith("00"):
        return _strong_digits(digits[2:])
    return ""


def _lookup_phone(phone: str) -> str:
    """Digits for a find_by_phone lookup: explicit forms, or
    bare full-international (11-15) against labelled owners."""
    explicit = _explicit_phone(phone)
    if explicit:
        return explicit
    raw = str(phone or "").strip()
    if raw.isdigit() and 11 <= len(raw) <= 15 \
            and not raw.startswith("0"):
        return raw
    return ""


def _trusted_phone(ident: "PlatformIdentity") -> str:
    """The stored phone digits a merge may trust, or ``""``.

    Legacy rows predate provenance: a stored phone equal to
    the surface's own id digits on any surface that is not a
    WhatsApp phone JID is the LID/id-as-phone poison and is
    never trusted (an explicit number coincidentally equal
    to a numeric platform id is sacrificed fail-closed)."""
    digits = _digits(ident.phone)
    if not _strong_digits(digits):
        return ""
    jid_phone = _phone_from_jid(ident.platform_id) \
        if _canon_platform(ident.platform) == "whatsapp" else ""
    if jid_phone:
        return digits if digits == jid_phone else ""
    local = str(ident.platform_id or "").split("@", 1)[0] \
        .split(":", 1)[0]
    if digits == _digits(local) and local.strip("+").isdigit():
        return ""
    # Tier discipline (registry mirror): only tier>=1
    # provenance trusts.  A member-typed claim, legacy-
    # unlabelled row, or forged source label never
    # absorbs or resolves a person.
    if ident.phone_source == "whatsapp_jid":
        # Platform label is only true on the JID surface
        # itself (handled above); anywhere else forged.
        return ""
    return digits if _phone_tier(ident.phone_source) >= 1 \
        else ""


class PersonIdentityStore:
    """Person records with cross-platform linking. JSON-backed."""

    def __init__(self, path: str = "data/social_identities.json") -> None:
        self.path = path
        self._people: dict[str, Person] = {}
        self._by_platform: dict[tuple[str, str], str] = {}
        #: Salt for tier-0 phone-claim HMACs.  SEPARATED:
        #: env NM_IDENTITY_PHONE_CLAIM_SALT or the 0600
        #: ``<path>.claim-salt`` file — never again in the
        #: JSON beside the claims (one leaked file was a
        #: dictionary oracle).  Legacy JSON salt migrates
        #: to the file on load and is stripped on save;
        #: the JSON keeps only a fingerprint.  A differing
        #: env/file salt dual-verifies legacy claims.
        self._claim_salt = ""
        self._claim_salt_legacy: list = []
        self._claim_salt_source = "unresolved"
        self._claim_salt_strip_ok = True
        self._claim_salt_legacy_raw = ""
        self._claim_salt_fp_mismatch = False
        #: One lock for every mutation + save: adapter
        #: reader threads (lid event, inbound register,
        #: contact attestation) race on the same .tmp
        #: path otherwise.  RLock: bridge -> merge -> save.
        self._lock = threading.RLock()
        self._load()
        if not self._claim_salt:
            # No store file yet: resolve env/file salt now
            # so an invalid env salt fails at boot, not at
            # first claim.
            self._resolve_claim_salt("")

    # ── tier-0 phone claims (HMAC only, never plaintext) ──
    def _claim_hmac(self, digits: str,
                    salt: str = "") -> str:
        if not digits:
            return ""
        if not self._claim_salt:
            self._resolve_claim_salt("")
        return hmac.new(
            (salt or self._claim_salt).encode(),
            f"phone-claim:{digits}".encode(),
            hashlib.sha256).hexdigest()

    def _resolve_claim_salt(self, legacy_salt: str,
                            expected_fp: str = "") -> None:
        resolved = _resolve_salt(
            env_name="NM_IDENTITY_PHONE_CLAIM_SALT",
            salt_path=self.path + ".claim-salt",
            legacy_salt=legacy_salt,
            expected_fingerprint=expected_fp)
        self._claim_salt = resolved["salt"]
        self._claim_salt_legacy = resolved["legacy_salts"]
        self._claim_salt_source = resolved["source"]
        self._claim_salt_strip_ok = \
            resolved["strip_legacy_ok"]
        self._claim_salt_legacy_raw = legacy_salt
        self._claim_salt_fp_mismatch = \
            resolved["fingerprint_mismatch"]
        if resolved["source"] in (
                "legacy_colocated", "ephemeral_unpersisted"):
            _log.warning(
                "identity: claim salt %s (separation owed)",
                resolved["source"])
        if self._claim_salt_fp_mismatch:
            _log.error(
                "identity: claim salt fingerprint mismatch "
                "(salt file lost or env unset?); existing "
                "tier-0 claims may not verify, new tier-0 "
                "claims refused until salt restored")

    def _phone_fields(self, digits: str,
                      source: str) -> dict[str, str]:
        """Storage fields for a phone claim: tier>=1 keeps
        digits (a trusted key other surfaces resolve on);
        tier-0 keeps only the claim HMAC."""
        if not digits or not source:
            return {"phone": "", "phone_source": "",
                    "phone_claim_hmac": ""}
        if _phone_tier(source) >= 1:
            return {"phone": digits, "phone_source": source,
                    "phone_claim_hmac": ""}
        if self._claim_salt_fp_mismatch:
            raise RuntimeError(
                "claim_salt_fingerprint_mismatch")
        return {"phone": "", "phone_source": source,
                "phone_claim_hmac": self._claim_hmac(digits)}

    def _set_phone(self, ident: "PlatformIdentity",
                   digits: str, source: str) -> None:
        fields = self._phone_fields(digits, source)
        ident.phone = fields["phone"]
        ident.phone_source = fields["phone_source"]
        ident.phone_claim_hmac = fields["phone_claim_hmac"]

    def _claim_matches(self, ident: "PlatformIdentity",
                       digits: str) -> bool:
        if not digits:
            return False
        if _digits(ident.phone) == digits:
            return True
        if not ident.phone_claim_hmac:
            return False
        if hmac.compare_digest(
                ident.phone_claim_hmac,
                self._claim_hmac(digits)):
            return True
        # Legacy-salt claims dual-verify after an env/file
        # rotation; the tier>=1 upgrade that follows this
        # match rewrites the row under the primary salt.
        return any(
            hmac.compare_digest(
                ident.phone_claim_hmac,
                self._claim_hmac(digits, legacy))
            for legacy in self._claim_salt_legacy)

    # ── persistence ──────────────────────────────────────────────
    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            # fix96: corrupt top level (list/str/number store)
            # crashed load; corrupt rows already skip, so must
            # the whole file. Legit dict stores unchanged.
            return
        _folded = False
        _salt = str(raw.get("phone_claim_salt") or "")
        self._resolve_claim_salt(
            _salt,
            str(raw.get("phone_claim_salt_fp") or ""))
        if _salt and self._claim_salt_strip_ok:
            # Legacy co-located salt migrated/persisted
            # elsewhere: strip from disk now, same
            # discipline as folded plaintext digits.  When
            # strip is NOT ok the only copy stays put.
            _folded = True
        for pid, prow in (raw.get("people") if isinstance(raw.get("people"), dict) else {}).items():
            try:
                person = Person(
                    person_id=pid,
                    display_name=prow.get("display_name", ""),
                    is_owner=bool(prow.get("is_owner")),
                    notes=prow.get("notes", ""),
                    created_at=prow.get("created_at", time.time()),
                    links=dict(prow.get("links") or {}),
                    quarantine=dict(prow.get("quarantine") or {}),
                )
                _poison: list[tuple[str, str]] = []
                _pre_phones: list[tuple[str, str]] = []
                person.links = {
                    (f"{_canon_platform(k.split(':',1)[0])}:"
                     f"{_canon_surface_id(k.split(':',1)[0], k.split(':',1)[1])}"
                     if ":" in k else k): v
                    for k, v in person.links.items()
                    if isinstance(v, dict)}
                for irow in prow.get("identities") or []:
                    _plat = _canon_platform(
                        irow.get("platform", ""))
                    ident = PlatformIdentity(
                        platform=_plat,
                        platform_id=_canon_surface_id(
                            _plat,
                            str(irow.get("platform_id", ""))),
                        display_name=irow.get("display_name", ""),
                        username=irow.get("username", ""),
                        phone=_digits(irow.get("phone", "")),
                        phone_source=str(
                            irow.get("phone_source", "") or ""),
                        phone_claim_hmac=str(
                            irow.get("phone_claim_hmac", "")
                            or "") if re.fullmatch(
                                r"[0-9a-f]{64}", str(
                                    irow.get(
                                        "phone_claim_hmac", "")
                                    or "")) else "",
                    )
                    # Remember poison rows BEFORE scrubbing:
                    # phone == own id digits on a non-phone-JID
                    # surface is the pre-fix auto-merge source.
                    _local = ident.platform_id.split("@", 1)[0] \
                        .split(":", 1)[0]
                    if ident.phone and _strong_digits(ident.phone) \
                            and ident.phone == _digits(_local) \
                            and _local.strip("+").isdigit() \
                            and not _phone_from_jid(
                                ident.platform_id):
                        _poison.append(
                            (f"{ident.platform}:"
                             f"{ident.platform_id}", ident.phone))
                    # Scrub legacy LID/id-as-phone poison on
                    # load so it can never merge or backfill.
                    # A labelled member-typed claim is kept
                    # as a claim (tier 0, never trusted);
                    # forged/unknown labels scrub.
                    _keep_claim = (
                        ident.phone_source in (
                            "explicit_member_typed",
                            "explicit")
                        and _strong_digits(ident.phone)
                        and not (
                            ident.phone == _digits(_local)
                            and _local.strip("+").isdigit()
                            and not _phone_from_jid(
                                ident.platform_id)))
                    if ident.phone \
                            and not _trusted_phone(ident) \
                            and _keep_claim:
                        # Tier-0 plaintext on disk (pre-fix
                        # rows): fold to claim HMAC at load;
                        # the next save rewrites the file
                        # without the digits.
                        self._set_phone(
                            ident, ident.phone,
                            ident.phone_source)
                        _folded = True
                    elif ident.phone \
                            and not _trusted_phone(ident) \
                            and not _keep_claim:
                        ident.phone = ""
                        ident.phone_source = ""
                        ident.phone_claim_hmac = ""
                    elif ident.phone and not ident.phone_source \
                            and _phone_from_jid(
                                ident.platform_id) == ident.phone:
                        ident.phone_source = "whatsapp_jid"
                    _pre_phones.append(
                        (f"{ident.platform}:{ident.platform_id}",
                         _digits(irow.get("phone", ""))
                         or _phone_from_jid(ident.platform_id)
                         or (_digits(ident.platform_id)
                             if ident.platform == "whatsapp"
                             and ident.platform_id.isdigit()
                             else "")))
                    if not person.has_platform(
                            ident.platform, ident.platform_id):
                        person.identities.append(ident)
                    self._by_platform[(ident.platform, ident.platform_id)] = pid
                # Already-merged poison: a poison surface
                # co-resident with the human whose trusted
                # phone equals the poison digits, with no
                # bridge/merge/owner audit covering it, is a
                # conflated person.  Quarantine for split
                # review — never auto-split, never absorb.
                if _poison and not person.quarantine:
                    _suspects = []
                    for _key, _digits_poison in _poison:
                        _audit = person.links.get(_key) or {}
                        _sig = str(_audit.get("signal", ""))
                        # Structured audit only: basis + named
                        # attestor/owner in signal.  Free-text
                        # link() signals carry no basis and
                        # never exempt.
                        if (_audit.get("basis") in
                                ("whatsapp-bridge", "merge",
                                 "quarantine-resolution")
                                and any(a in _sig for a in
                                        ("attested by operator",
                                         "attested by owner-confirmed",
                                         "attested by baileys-lid-mapping",
                                         "attested by adapter-pn",
                                         "owner-confirmed",
                                         "quarantine confirm by",
                                         "quarantine split by"))):
                            continue
                        # Tier-2: any co-resident pre-scrub
                        # phone / bare / JID digits equal to
                        # poison digits, labelled or not.
                        if any(_ph == _digits_poison
                               and _k != _key
                               for _k, _ph in _pre_phones):
                            _suspects.append(_key)
                    if _suspects:
                        person.quarantine = {
                            "reason": "legacy_merged_poison",
                            "suspect_surfaces": _suspects,
                            "detected_at": time.time(),
                            "status": "pending_split_review",
                        }
                        _log.warning(
                            "identity: quarantined %s "
                            "(legacy merged poison, %d suspect)",
                            pid, len(_suspects))
                _q = person.quarantine
                if _q and not (isinstance(
                        _q.get("suspect_surfaces"), list)
                        and _q["suspect_surfaces"]
                        and all(isinstance(x, str)
                                for x in _q["suspect_surfaces"])):
                    person.quarantine = {
                        "reason": "malformed_quarantine_state",
                        "suspect_surfaces": [],
                        "status": "malformed_unresolvable"}
                self._people[pid] = person
            except Exception:  # noqa: BLE001 — one bad row, not all
                _log.warning("identity store: skipping bad row %s", pid)
        # Legacy split owners (devon-identity3): duplicates
        # minted before the owner flag auto-linked are ONE
        # owner by definition — merge them into the earliest
        # record at load instead of leaving settings/memory
        # split until an operator notices.  Quarantined
        # records never absorb or fold; conflicting trusted
        # phones refuse by name (split review, not a guess).
        self._reconcile_split_owners_locked()
        if _folded:
            # Plaintext tier-0 digits folded in memory must
            # leave the DISK now, not at some unrelated
            # future save (crash/read-only = never).
            self._save()

    def _save(self) -> bool:
        import os

        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            if not self._claim_salt:
                self._resolve_claim_salt("")
            from ..core.cross_stack_bridge import (
                salt_fingerprint as _salt_fp)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(
                    # Fingerprint only — the salt itself
                    # lives in env / the 0600 salt file.
                    {"phone_claim_salt_fp": _salt_fp(
                        self._claim_salt),
                     **({} if self._claim_salt_strip_ok
                         or not self._claim_salt_legacy_raw
                         else {"phone_claim_salt":
                               self._claim_salt_legacy_raw}),
                     "people": {p: q.to_dict() for p, q in self._people.items()}},
                    fh,
                    ensure_ascii=False,
                )
            os.replace(tmp, self.path)
            return True
        except OSError as exc:
            _log.warning("identity store: save failed: %s", exc)
            return False

    # ── lookup ───────────────────────────────────────────────────
    def people(self) -> list[Person]:
        """Snapshot of every person record (backfill /
        integrator door — callers never reach into _people)."""
        with self._lock:
            return copy.deepcopy(
                list(self._people.values()))

    def _find_live(self, platform: str,
                   platform_id: str) -> Person | None:
        plat = _canon_platform(platform)
        pid = self._by_platform.get(
            (plat, _canon_surface_id(plat, str(platform_id))))
        return self._people.get(pid) if pid else None

    def find(self, platform: str,
             platform_id: str) -> Person | None:
        """Snapshot copy — mutating the result (identities,
        links, quarantine, is_owner) never touches the
        store.  Internal mutation paths use _find_live."""
        with self._lock:
            person = self._find_live(platform, platform_id)
            return copy.deepcopy(person) if person else None

    def surface_person(
            self, platform: str, platform_id: str,
    ) -> tuple[str, bool, bool] | None:
        """``(person_id, is_owner, quarantined)`` for one
        surface, or None — the cheap stamp lookup (no
        deepcopy) for per-message meta stamping."""
        with self._lock:
            person = self._find_live(platform, platform_id)
            if person is None:
                return None
            return (person.person_id, bool(person.is_owner),
                    bool(person.quarantine))

    def _owner_person_live(
            self, exclude_id: str = "") -> Person | None:
        """The canonical owner person: earliest-created
        non-quarantined ``is_owner`` record.  Legacy stores
        may hold split owner duplicates (minted before the
        owner flag auto-linked); earliest wins so every
        new owner surface joins ONE record."""
        owners = [p for p in self._people.values()
                  if p.is_owner and not p.quarantine
                  and p.person_id != exclude_id]
        if not owners:
            return None
        return min(owners, key=lambda p: (
            p.created_at or 0.0, p.person_id))

    def reconcile_split_owners(self) -> dict[str, Any]:
        """Merge legacy split-owner duplicates into one.

        Public door for the load-time reconciliation
        (devon-identity3): every non-quarantined
        ``is_owner`` record is the same human by the
        owner-flag definition, so duplicates fold into
        the earliest-created record with a
        ``legacy-split-owner`` audit signal.  Quarantined
        owner records are split-review state and never
        fold or absorb.  Distinct trusted phones across
        the duplicates refuse the whole merge by name —
        that shape is two humans or a poisoned flag, and
        guessing would conflated them.  Kinds/counts
        only; phone digits never echoed."""
        with self._lock:
            return self._reconcile_split_owners_locked()

    def _reconcile_split_owners_locked(
            self) -> dict[str, Any]:
        owners = sorted(
            (p for p in self._people.values()
             if p.is_owner and not p.quarantine),
            key=lambda p: (p.created_at or 0.0,
                           p.person_id))
        if len(owners) < 2:
            return {"ok": True, "merged": 0,
                    "person_id": owners[0].person_id
                    if owners else ""}
        phones = {
            _trusted_phone(i) or _phone_from_jid(
                i.platform_id)
            for person in owners
            for i in person.identities} - {""}
        if len(phones) > 1:
            _log.warning(
                "identity: split-owner merge refused "
                "(%d owner records, conflicting trusted "
                "phones)", len(owners))
            return {"ok": False,
                    "error": "split_owner_phone_conflict",
                    "merged": 0, "owners": len(owners)}
        keep = owners[0]
        merged = 0
        for absorb in owners[1:]:
            if self._merge_locked(
                    keep.person_id, absorb.person_id,
                    signal="legacy-split-owner"):
                merged += 1
        return {"ok": merged == len(owners) - 1,
                "merged": merged,
                "person_id": keep.person_id}

    def _find_by_phone_live(
            self, phone: str) -> Person | None:
        digits = _lookup_phone(phone)
        if not digits:
            return None
        owners = []
        for person in self._people.values():
            if person.quarantine:
                continue  # conflated: never absorb by phone
            for ident in person.identities:
                if _trusted_phone(ident) == digits or (
                        _canon_platform(ident.platform)
                        == "whatsapp" and _phone_from_jid(
                            ident.platform_id) == digits):
                    if person not in owners:
                        owners.append(person)
                    break
        # Ambiguous owners never absorb: caller registers
        # as self instead of first-in-dict winning.
        return owners[0] if len(owners) == 1 else None

    def find_by_phone(self, phone: str) -> Person | None:
        with self._lock:
            person = self._find_by_phone_live(phone)
            return copy.deepcopy(person) if person else None

    def owner(self) -> Person | None:
        with self._lock:
            for person in self._people.values():
                if person.is_owner and not person.quarantine:
                    return copy.deepcopy(person)
            return None

    # ── registration ─────────────────────────────────────────────
    def register(self, *args: Any, **kwargs: Any) -> Person:
        with self._lock:
            return copy.deepcopy(
                self._register_locked(*args, **kwargs))

    def _register_locked(
        self,
        platform: str,
        platform_id: str,
        *,
        display_name: str = "",
        username: str = "",
        phone: str = "",
        phone_provenance: str = "",
        phone_absorb: bool = True,
        is_owner: bool = False,
    ) -> Person:
        """Register (or fetch) a platform identity. Auto-links on HIGH
        confidence signals only — phone match or owner flag."""
        platform = _canon_platform(platform)
        platform_id = _canon_surface_id(
            platform, str(platform_id))
        existing = self._find_live(platform, platform_id)
        if existing:
            # Provenance upgrade on the SAME surface: a
            # contact-share/operator assertion for the
            # number already claimed (or an empty phone
            # slot) upgrades the label; a different
            # number or weaker label never overwrites.
            _digits_in = _explicit_phone(phone)
            _src_in = _normalize_phone_provenance(
                phone_provenance) if _digits_in else ""
            if platform == "whatsapp":
                _jid = _phone_from_jid(platform_id)
                if _jid:
                    _digits_in, _src_in = _jid, "whatsapp_jid"
            _other_owner = any(
                p.person_id != existing.person_id
                and not p.quarantine and any(
                    (_trusted_phone(i) or _phone_from_jid(
                        i.platform_id)) == _digits_in
                    for i in p.identities)
                for p in self._people.values())
            _person_phones = {
                _trusted_phone(i) or _phone_from_jid(
                    i.platform_id)
                for i in existing.identities} - {""}
            if _digits_in and _src_in \
                    and not existing.quarantine \
                    and not _other_owner \
                    and _person_phones <= {_digits_in}:
                for _ident in existing.identities:
                    if _canon_platform(_ident.platform) \
                            == platform and \
                            _canon_surface_id(
                                _ident.platform,
                                _ident.platform_id) \
                            == platform_id:
                        if not _ident.phone and \
                                not _ident.phone_claim_hmac:
                            self._set_phone(
                                _ident, _digits_in, _src_in)
                            self._save()
                        elif self._claim_matches(
                                _ident, _digits_in) and \
                                _phone_tier(_src_in) > \
                                _phone_tier(
                                    _ident.phone_source):
                            # Same number, stronger channel:
                            # tier-0 HMAC claim upgrades to
                            # the tier>=1 digits row.  A
                            # DIFFERENT number never
                            # overwrites a claim.
                            self._set_phone(
                                _ident, _digits_in, _src_in)
                            self._save()
                        break
            if is_owner and not existing.quarantine:
                # Owner verdict on a known surface (devon-
                # identity2): the flag is HIGH-confidence
                # same-human evidence.  A distinct owner
                # record absorbs this surface's person;
                # otherwise this person becomes the owner.
                # Before this, a second owner surface minted
                # a second owner person and settings/memory
                # split by platform.
                _other = self._owner_person_live(
                    exclude_id=existing.person_id)
                if _other is not None:
                    if self._merge_locked(
                            _other.person_id,
                            existing.person_id,
                            signal="owner-flag"):
                        return _other
                elif not existing.is_owner:
                    existing.is_owner = True
                    self._save()
            return existing

        # HIGH-confidence auto-link: same phone number.  The
        # number comes from an explicit international claim
        # or from THIS surface being a WhatsApp phone JID —
        # never from LID/group/bare/foreign id digits.
        digits = _explicit_phone(phone)
        source = _normalize_phone_provenance(
            phone_provenance) if digits else ""
        if digits and not source:
            digits = ""  # forged/whatsapp_jid claim
        if platform == "whatsapp":
            jid_phone = _phone_from_jid(platform_id)
            if jid_phone:
                digits, source = jid_phone, "whatsapp_jid"
        if digits and any(
                p.quarantine and any(
                    (_trusted_phone(i) or _phone_from_jid(
                        i.platform_id)) == digits
                    for i in p.identities)
                for p in self._people.values()):
            # Quarantined owner exists: a competing claim
            # must not become sole trusted phone owner.
            digits, source = "", ""
        if digits and _phone_tier(source) >= 1:
            _owners = [p for p in self._people.values()
                       if not p.quarantine and any(
                           (_trusted_phone(i) or
                            _phone_from_jid(
                                i.platform_id)) == digits
                           for i in p.identities)]
            if len(_owners) > 1 or (
                    _owners and not phone_absorb):
                # Ambiguous trusted owners: never mint a
                # third.  No-absorb registration against
                # an existing owner stores no phone key
                # (surface row only).
                digits, source = "", ""
        if digits and not is_owner and phone_absorb \
                and _phone_tier(source) >= 1:
            linked = self._find_by_phone_live(digits)
            if linked:
                linked.identities.append(
                    PlatformIdentity(
                        platform=platform,
                        platform_id=platform_id,
                        display_name=display_name,
                        username=username,
                        **self._phone_fields(digits, source),
                    )
                )
                self._by_platform[(platform, platform_id)] = linked.person_id
                self._save()
                _log.info(
                    "identity: auto-linked %s:%s to %s (phone match)",
                    platform,
                    platform_id,
                    linked.person_id,
                )
                return linked

        # HIGH-confidence auto-link: owner flag.  A new
        # surface the gateway verdicts as the owner joins
        # the existing owner person instead of minting a
        # second owner (the docstring always promised
        # this; the code only auto-linked on phone).
        if is_owner:
            _owner = self._owner_person_live()
            if _owner is not None:
                _owner.identities.append(
                    PlatformIdentity(
                        platform=platform,
                        platform_id=platform_id,
                        display_name=display_name,
                        username=username,
                        **self._phone_fields(digits, source),
                    )
                )
                self._by_platform[
                    (platform, platform_id)] = _owner.person_id
                _owner.links[
                    f"{platform}:{platform_id}"] = {
                    "signal": "owner-flag",
                    "confidence": CONF_HIGH,
                    "ts": time.time(),
                    "basis": "owner-flag",
                }
                self._save()
                _log.info(
                    "identity: auto-linked %s:%s to %s "
                    "(owner flag)", platform, platform_id,
                    _owner.person_id)
                return _owner

        # New person.
        import random as _random
        pid = f"p{int(time.time() * 1000)}{_random.randint(1000, 9999)}"
        person = Person(
            person_id=pid,
            display_name=display_name or username or platform_id,
            is_owner=is_owner,
        )
        person.identities.append(
            PlatformIdentity(
                platform=platform,
                platform_id=platform_id,
                display_name=display_name,
                username=username,
                **self._phone_fields(digits, source),
            )
        )
        self._people[pid] = person
        self._by_platform[(platform, platform_id)] = pid
        self._save()
        return person

    def link(self, *args: Any, **kwargs: Any) -> bool:
        with self._lock:
            return self._link_locked(*args, **kwargs)

    def _link_locked(
        self,
        person_id: str,
        platform: str,
        platform_id: str,
        *,
        signal: str,
        confidence: str = CONF_HIGH,
        display_name: str = "",
        username: str = "",
        phone: str = "",
        phone_provenance: str = "",
        basis: str = "",
    ) -> bool:
        """Explicitly link a platform identity to a person (owner-confirmed
        or username match). Records WHY for audit."""
        person = self._people.get(person_id)
        if person is None or person.quarantine:
            return False
        if confidence not in (CONF_HIGH, CONF_MEDIUM):
            _log.warning(
                "identity: refusing %s-confidence link for %s", confidence, person_id
            )
            return False
        platform = _canon_platform(platform)
        platform_id = _canon_surface_id(
            platform, str(platform_id))
        owner = self._find_live(platform, platform_id)
        if owner is not None and owner.person_id != person_id:
            # A surface belongs to one person; linking must
            # never silently steal it (merge/bridge instead).
            _log.warning(
                "identity: refusing link steal %s:%s",
                platform, platform_id)
            return False
        if not person.has_platform(platform, platform_id):
            digits = _explicit_phone(phone)
            source = _normalize_phone_provenance(
                phone_provenance) if digits else ""
            if digits and not source:
                digits = ""
            if platform == "whatsapp":
                jid_phone = _phone_from_jid(platform_id)
                if jid_phone:
                    digits, source = jid_phone, "whatsapp_jid"
            if digits and _phone_tier(source) >= 1 and any(
                    p.person_id != person_id
                    and not p.quarantine and any(
                        (_trusted_phone(i) or
                         _phone_from_jid(i.platform_id))
                        == digits for i in p.identities)
                    for p in self._people.values()):
                digits, source = "", ""
            person.identities.append(
                PlatformIdentity(
                    platform=platform,
                    platform_id=platform_id,
                    display_name=display_name,
                    username=username,
                    **self._phone_fields(digits, source),
                )
            )
            self._by_platform[(platform, platform_id)] = person_id
        person.links[f"{platform}:{platform_id}"] = {
            "signal": signal,
            "confidence": confidence,
            "ts": time.time(),
            **({"basis": basis} if basis else {}),
        }
        self._save()
        return True

    def suggest_links(self, platform: str, platform_id: str) -> list[dict[str, Any]]:
        """LOW-confidence suggestions (display-name similarity). Never merge
        automatically — returned for the owner to confirm."""
        target = self._find_live(platform, platform_id)
        if target is None or target.quarantine:
            return []
        suggestions: list[dict[str, Any]] = []
        names = {
            i.display_name.lower().strip()
            for i in target.identities
            if i.display_name
        } | {target.display_name.lower().strip()}
        names.discard("")
        for person in self._people.values():
            if person.person_id == target.person_id \
                    or person.quarantine:
                continue
            for ident in person.identities:
                cand = (ident.display_name or "").lower().strip()
                if cand and cand in names:
                    suggestions.append(
                        {
                            "person_id": person.person_id,
                            "display_name": person.display_name,
                            "matched_name": cand,
                            "confidence": CONF_LOW,
                            "signal": "display-name similarity (confirm before linking)",
                        }
                    )
                    break
        return suggestions

    def merge(self, *args: Any, **kwargs: Any) -> bool:
        with self._lock:
            return self._merge_locked(*args, **kwargs)

    def _merge_locked(self, keep_id: str, absorb_id: str, *,
              signal: str = "owner-confirmed") -> bool:
        """Owner-confirmed merge: fold ``absorb_id``'s identities into
        ``keep_id``. The audit trail records WHY. The inverse of
        :meth:`unlink` — together they make identity mistakes reversible
        in both directions."""
        if keep_id == absorb_id:
            return False
        keep = self._people.get(keep_id)
        absorb = self._people.get(absorb_id)
        if keep is None or absorb is None \
                or keep.quarantine or absorb.quarantine:
            return False
        for ident in absorb.identities:
            if not keep.has_platform(ident.platform, ident.platform_id):
                keep.identities.append(ident)
            self._by_platform[(ident.platform, ident.platform_id)] = keep_id
            keep.links[f"{ident.platform}:{ident.platform_id}"] = {
                "signal": f"merged from {absorb_id}: {signal}",
                "confidence": CONF_HIGH,
                "ts": time.time(),
                "basis": "whatsapp-bridge"
                if signal.startswith("whatsapp-bridge")
                else "merge",
            }
        if not keep.display_name and absorb.display_name:
            keep.display_name = absorb.display_name
        # Absorb's audit trail and notes survive the fold:
        # a merge that drops WHY a surface linked (or what
        # the operator noted) makes the next split review
        # guess.  Keep's own link rows win on conflict.
        for _key, _row in absorb.links.items():
            keep.links.setdefault(_key, _row)
        if absorb.notes and absorb.notes not in keep.notes:
            keep.notes = (
                f"{keep.notes}\n{absorb.notes}".strip()
                if keep.notes else absorb.notes)
        if absorb.is_owner:
            keep.is_owner = True
        del self._people[absorb_id]
        self._save()
        _log.info("identity: merged %s into %s (%s)", absorb_id, keep_id, signal)
        return True

    def all_platforms(self, person_id: str) -> list[str]:
        """Every platform a person is known on. Empty when unknown."""
        person = self._people.get(person_id)
        if person is None:
            return []
        seen: list[str] = []
        for ident in person.identities:
            if ident.platform and ident.platform not in seen:
                seen.append(ident.platform)
        return seen

    def bridge_whatsapp_surfaces(
            self, first_id: str, second_id: str, *,
            attestor: str, signal: str = "",
            dry_run: bool = False) -> dict[str, Any]:
        """Attested bare / phone-JID / LID bridge mapping.

        One human arrives as bare digits from one adapter, a
        phone JID from another, and an opaque LID from a
        third.  No digit comparison can join them honestly —
        LID digits are not a phone, and bare digits assert
        nothing — so the ONLY join is an attestation: an
        operator / adapter that observed the mapping (e.g.
        Baileys ``lid-mapping`` / ``senderPn``) names itself
        in ``attestor`` and both already-registered surfaces
        merge with that audit trail.  Unknown surfaces refuse
        (nothing minted), group/broadcast/newsletter refuse,
        bare<->phone-JID requires equal digits, LID digits
        are never compared to a phone.  Returns kinds only —
        phone/LID digits are never echoed."""
        attestor = str(attestor or "").strip()
        if attestor not in BRIDGE_ATTESTORS:
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        sides = []
        for raw in (first_id, second_id):
            sid = _canon_surface_id("whatsapp", str(raw or ""))
            kind = whatsapp_id_kind(sid)
            if kind not in ("phone_jid", "lid", "bare"):
                return {"ok": False,
                        "error": f"surface_kind_refused:{kind}"}
            local = sid.split("@", 1)[0]
            if kind == "bare" and not _strong_digits(sid):
                return {"ok": False,
                        "error": "bare_id_not_strong_digits"}
            if kind == "phone_jid" and not _phone_from_jid(sid):
                return {"ok": False,
                        "error": "phone_jid_not_strong_digits"}
            if kind == "lid" and not local.isdigit():
                return {"ok": False,
                        "error": "lid_not_digit_id"}
            sides.append((sid, kind))
        (a_id, a_kind), (b_id, b_kind) = sides
        if a_id == b_id:
            return {"ok": False, "error": "same_surface"}
        if {a_kind, b_kind} not in (
                {"bare", "phone_jid"}, {"lid", "phone_jid"},
                {"lid", "bare"}):
            return {"ok": False,
                    "error": "kind_pair_refused"}
        if {a_kind, b_kind} == {"bare", "phone_jid"}:
            bare = a_id if a_kind == "bare" else b_id
            jid = b_id if a_kind == "bare" else a_id
            if bare != _phone_from_jid(jid):
                return {"ok": False,
                        "error": "bare_jid_digit_mismatch"}
        first = self._find_live("whatsapp", a_id)
        second = self._find_live("whatsapp", b_id)
        if (first is not None and first.quarantine) or \
                (second is not None and second.quarantine):
            # Known-side quarantine outranks unknown: the
            # coordinator must not mint the missing side
            # behind a quarantine refusal.
            if not (first is not None
                    and second is not None
                    and first.person_id
                    == second.person_id):
                return {"ok": False,
                        "error":
                        "quarantined_split_review"}
        if first is None or second is None:
            return {"ok": False,
                    "error": "unknown_surface",
                    "first_found": first is not None,
                    "second_found": second is not None}
        if first.person_id == second.person_id:
            # Already joined: replay is ok even under
            # later quarantine/conflict — both stores
            # already agree.
            return {"ok": True, "merged": False,
                    "already_joined": True,
                    "person_id": first.person_id,
                    "kinds": [a_kind, b_kind],
                    "basis": "bridge_attested",
                    "attestor": attestor}
        if first.quarantine or second.quarantine:
            return {"ok": False,
                    "error": "quarantined_split_review"}
        # Conflict never absorbs: different trusted phones
        # (incl. LID already bridged to JID-A, now claimed
        # for JID-B) or owner+non-owner refuse by name.
        phones = {
            _trusted_phone(i) or _phone_from_jid(i.platform_id)
            or (i.platform_id if _canon_platform(
                i.platform) == "whatsapp"
                and whatsapp_id_kind(i.platform_id)
                == "bare" else "")
            for person in (first, second)
            for i in person.identities} - {""}
        if len(phones) > 1:
            return {"ok": False,
                    "error": "bridge_phone_conflict"}
        if first.is_owner != second.is_owner and \
                attestor != "owner-confirmed":
            return {"ok": False,
                    "error": "bridge_owner_conflict"}
        if dry_run:
            return {"ok": True, "dry_run": True,
                    "merged": False,
                    "already_joined":
                        first.person_id == second.person_id,
                    "would_merge":
                        first.person_id != second.person_id,
                    "person_id": first.person_id
                    if first.person_id == second.person_id
                    else "",
                    "kinds": [a_kind, b_kind],
                    "basis": "bridge_attested",
                    "attestor": attestor}
        if first.person_id == second.person_id:
            return {"ok": True, "merged": False,
                    "already_joined": True,
                    "person_id": first.person_id,
                    "kinds": [a_kind, b_kind],
                    "basis": "bridge_attested"}
        keep, absorb = (first, second) \
            if a_kind == "phone_jid" else (second, first)
        audit = (f"whatsapp-bridge {a_kind}<->{b_kind} "
                 f"attested by {attestor}")
        if signal:
            audit += f": {str(signal)[:200]}"
        if not self.merge(keep.person_id, absorb.person_id,
                          signal=audit):
            return {"ok": False, "error": "merge_refused"}
        if not self._save():
            return {"ok": False, "error": "save_failed",
                    "merged": True}
        return {"ok": True, "merged": True,
                "already_joined": False,
                "person_id": keep.person_id,
                "kinds": [a_kind, b_kind],
                "basis": "bridge_attested",
                "attestor": attestor}

    def split_review(self) -> list[dict[str, Any]]:
        """Quarantined conflated persons awaiting operator
        split/confirm.  Kinds/platforms only — suspect
        surface digits are never echoed."""
        out = []
        for person in self._people.values():
            if not person.quarantine:
                continue
            suspects = [
                (f"{_canon_platform(k.split(':', 1)[0])}:"
                 f"{_canon_surface_id(k.split(':', 1)[0], k.split(':', 1)[1])}"
                 if ":" in k else k)
                for k in person.quarantine.get(
                    "suspect_surfaces", [])]
            residual = [
                i for i in person.identities
                if f"{_canon_platform(i.platform)}:"
                   f"{_canon_surface_id(i.platform, i.platform_id)}"
                not in suspects]
            out.append({
                "person_id": person.person_id,
                "reason": person.quarantine.get("reason", ""),
                "status": person.quarantine.get("status", ""),
                "identity_count": len(person.identities),
                "suspects": [
                    {"platform": k.split(":", 1)[0],
                     "kind": whatsapp_id_kind(
                         k.split(":", 1)[1])
                     if k.startswith("whatsapp:") else "surface"}
                    for k in suspects],
                # Non-suspect surfaces are NOT proven to be
                # one human either: >1 residual surface
                # needs an operator partition re-attesting
                # which surfaces stay together.
                "residual": [
                    {"platform": _canon_platform(i.platform),
                     "kind": whatsapp_id_kind(i.platform_id)
                     if _canon_platform(i.platform)
                     == "whatsapp" else "surface"}
                    for i in residual],
                "partition_required": len(residual) > 1,
            })
        return out

    def resolve_quarantine(
            self, person_id: str, *, action: str,
            attestor: str,
            partition: dict[str, str] | None = None,
            ) -> dict[str, Any]:
        """Operator resolution of a quarantined conflation.

        ``split``: each suspect surface becomes its own
        person (suspects are never grouped — two poison
        surfaces may be two different strangers).  The
        non-suspect residual is not proven one human
        either: with >1 residual surface the operator
        must supply ``partition`` mapping EVERY surface
        key (``platform:platform_id``, canonical) to a
        bucket label — surfaces sharing a label are
        re-attested as one human, the ``residual`` bucket
        keeps ``person_id``, every other bucket becomes
        a new person, and a suspect surface must be
        alone in its bucket.  ``confirm``: operator
        asserts one human; quarantine clears with audit.
        Attestor is a closed enum."""
        if attestor not in ("operator", "owner-confirmed"):
            return {"ok": False,
                    "error": "attestor_not_allowlisted"}
        if action not in ("split", "confirm"):
            return {"ok": False, "error": "action_refused"}
        person = self._people.get(person_id)
        if person is None or not person.quarantine:
            return {"ok": False, "error": "not_quarantined"}
        if not person.quarantine.get("suspect_surfaces"):
            return {"ok": False,
                    "error": "malformed_quarantine_state"}
        suspects = [
            (f"{_canon_platform(k.split(':', 1)[0])}:"
             f"{_canon_surface_id(k.split(':', 1)[0], k.split(':', 1)[1])}"
             if ":" in k else k)
            for k in person.quarantine.get(
                "suspect_surfaces", [])]

        def _key(ident: Any) -> str:
            return (f"{_canon_platform(ident.platform)}:"
                    f"{_canon_surface_id(ident.platform, ident.platform_id)}")

        new_ids: list[str] = []
        _snapshot = copy.deepcopy(person)
        _by_snapshot = dict(self._by_platform)
        if action == "split":
            by_key = {_key(i): i for i in person.identities}
            if len(by_key) != len(person.identities):
                return {"ok": False,
                        "error": "duplicate_surface"}
            if not set(suspects) <= set(by_key):
                return {"ok": False,
                        "error": "malformed_quarantine_state"}
            residual_keys = [k for k in by_key
                             if k not in suspects]
            if partition is None:
                if len(residual_keys) > 1:
                    return {"ok": False,
                            "error": "partition_required",
                            "residual_surfaces":
                                len(residual_keys)}
                partition = {k: "residual"
                             for k in residual_keys}
                partition.update(
                    {k: f"suspect:{n}" for n, k in
                     enumerate(suspects) if k in by_key})
            # Validate the operator partition exactly:
            # every surface assigned once, no extras,
            # labels sane, suspects never grouped.
            if not isinstance(partition, dict) or \
                    set(partition) != set(by_key):
                return {"ok": False,
                        "error": "partition_mismatch"}
            buckets: dict[str, list[str]] = {}
            for key, label in partition.items():
                if not isinstance(label, str) or \
                        not label.strip() or len(label) > 64:
                    return {"ok": False,
                            "error": "partition_label_refused"}
                buckets.setdefault(label.strip(),
                                   []).append(key)
            for label, keys in buckets.items():
                if any(k in suspects for k in keys) and \
                        len(keys) > 1:
                    return {"ok": False,
                            "error": "suspect_grouped"}
            if "residual" not in buckets:
                return {"ok": False,
                        "error": "partition_no_residual"}
            if any(k in suspects
                   for k in buckets["residual"]):
                # Suspect never inherits person_id/name/notes.
                return {"ok": False,
                        "error": "suspect_residual"}
            import random as _random
            old_links = dict(person.links)
            person.identities = [
                by_key[k] for k in buckets["residual"]]
            person.links = {
                k: v for k, v in old_links.items()
                if k in buckets["residual"]}
            for label in sorted(buckets):
                if label == "residual":
                    continue
                keys = buckets[label]
                new_pid = (f"p{int(time.time() * 1000)}"
                           f"{_random.randint(1000, 9999)}")
                while new_pid in self._people:
                    new_pid += "x"
                first = by_key[keys[0]]
                split_person = Person(
                    person_id=new_pid,
                    display_name=first.display_name or (
                        "member" if whatsapp_id_kind(
                            first.platform_id) == "phone_jid"
                        else first.platform_id))
                for key in keys:
                    ident = by_key[key]
                    split_person.identities.append(ident)
                    if key in old_links:
                        split_person.links[key] = \
                            old_links[key]
                    split_person.links[key] = {
                        "signal": f"quarantine split from "
                                  f"{person_id} by {attestor}"
                                  f" bucket {label}",
                        "confidence": CONF_HIGH,
                        "ts": time.time(),
                        "basis": "quarantine-split",
                    }
                    self._by_platform[
                        (_canon_platform(ident.platform),
                         _canon_surface_id(
                             ident.platform,
                             ident.platform_id))] = new_pid
                self._people[new_pid] = split_person
                new_ids.append(new_pid)
            # Owner privilege never survives a split
            # unexamined: residual/split persons re-attest.
            person.is_owner = False
        if action == "confirm":
            for key in suspects:
                person.links[key] = {
                    "signal": f"quarantine {action} by {attestor}",
                    "confidence": CONF_HIGH,
                    "ts": time.time(),
                    "basis": "quarantine-resolution",
                }
        person.quarantine = {}
        try:
            saved = self._save()
        except Exception:
            saved = False
        if not saved:
            # Roll the in-memory split back: a failed save
            # must not leave a half-split store that the
            # next save would persist unexamined.
            for pid in new_ids:
                self._people.pop(pid, None)
            self._people[person_id] = _snapshot
            self._by_platform = _by_snapshot
            return {"ok": False, "error": "save_failed"}
        return {"ok": True, "action": action,
                "person_id": person_id,
                "split_person_ids": new_ids,
                "attestor": attestor}

    def unlink(self, person_id: str, platform: str, platform_id: str) -> bool:
        """Split a wrong merge. The identity becomes its own person."""
        person = self._people.get(person_id)
        if person is None or person.quarantine:
            return False
        platform = _canon_platform(platform)
        platform_id = _canon_surface_id(
            platform, str(platform_id))
        ident = next(
            (
                i
                for i in person.identities
                if _canon_platform(i.platform) == platform
                and _canon_surface_id(
                    i.platform, i.platform_id) == platform_id
            ),
            None,
        )
        if ident is None:
            return False
        person.identities.remove(ident)
        self._by_platform.pop((platform, platform_id), None)
        person.links.pop(f"{platform}:{platform_id}", None)
        # The split identity becomes its own person record.
        import random as _random
        new_pid = f"p{int(time.time() * 1000)}{_random.randint(1000, 9999)}"
        new_person = Person(
            person_id=new_pid, display_name=ident.display_name or platform_id
        )
        new_person.identities.append(ident)
        self._people[new_pid] = new_person
        self._by_platform[(platform, platform_id)] = new_pid
        self._save()
        return True


# Compatibility alias (slice 8, census #7): the pre-rename name stays
# importable so existing callers keep working. new code uses PersonIdentityStore; the old name stays importable.
IdentityStore = PersonIdentityStore
