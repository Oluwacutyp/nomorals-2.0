"""Tech-radar source descriptors for WhatsApp feature tracking.

For the integrator to wire into ``nomorals/tech_radar`` watchlists -- this
module deliberately does NOT edit the watchlist files (another builder owns
them this wave). Honesty rules, same as wave 24 radar: only well-known
canonical domains are named, every entry is labelled **unverified fetch**
until someone actually fetches it from the deployment host, and the
birthday-feature evidence is recorded as what it is -- a WABetaInfo beta
teardown screenshot reportedly showing a Dec 2026 rollout, not a live
verified feature.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RadarSourceDescriptor:
    name: str
    kind: str                    # beta_teardown | help_center | beta_changelog
    url: str | None              # only well-known canonical URLs; else None
    fetch_verified: bool = False  # nobody has fetched these for this wave
    evidence_note: str = ""
    departments: tuple[str, ...] = ("community", "social")
    integrator_note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "url": self.url,
            "fetch_verified": self.fetch_verified,
            "fetch_status": "unverified" if not self.fetch_verified else "verified",
            "evidence_note": self.evidence_note,
            "departments": list(self.departments),
            "integrator_note": self.integrator_note,
        }


_BIRTHDAY_EVIDENCE = (
    "Wave 25 trigger: WABetaInfo beta teardown screenshot reportedly "
    "showing WhatsApp birthday reminders rolling out Dec 2026, with the "
    "group banner limited to groups of <=32 members. Screenshot evidence "
    "only -- not independently fetched/verified this wave. Devon's "
    "nomorals/birthdays department surpasses it (all group sizes, "
    "consent-first) regardless of WhatsApp's final rollout shape."
)

RADAR_SOURCES: tuple[RadarSourceDescriptor, ...] = (
    RadarSourceDescriptor(
        name="wabetainfo",
        kind="beta_teardown",
        url="https://wabetainfo.com/",
        evidence_note=_BIRTHDAY_EVIDENCE,
        integrator_note=(
            "Unofficial but long-standing WhatsApp beta tracker. Wire as a "
            "disabled-by-default watch entry; verify feed/parse shape with "
            "a real fetch before enabling. Trust below official sources."
        ),
    ),
    RadarSourceDescriptor(
        name="whatsapp-help-center",
        kind="help_center",
        url="https://faq.whatsapp.com/",
        evidence_note=(
            "Official WhatsApp Help Center (well-known canonical domain). "
            "Birthday-reminder help article, if/when published, is the "
            "official confirmation of rollout + the <=32-member banner rule."
        ),
        integrator_note=(
            "Official source; verify fetchability/parse shape before "
            "enabling. Help-center pages are prose, not a changelog feed -- "
            "expect heading-diff style parsing, not RSS."
        ),
    ),
    RadarSourceDescriptor(
        name="whatsapp-beta-changelogs",
        kind="beta_changelog",
        url=None,  # no canonical public beta-changelog URL asserted here
        evidence_note=(
            "WhatsApp Android/iOS beta changelogs (store beta notes / "
            "in-app 'what's new') are where a birthday-reminders rollout "
            "would first be documented officially. No URL is guessed for "
            "this entry."
        ),
        integrator_note=(
            "Integrator: find and verify the real beta-changelog route "
            "(store listing, beta programme page) before wiring; ship "
            "disabled with this note until then, per wave-24 honesty rules."
        ),
    ),
)


def radar_source_descriptors() -> list[dict[str, Any]]:
    """Plain-dict descriptors for the tech_radar integrator."""
    return [s.as_dict() for s in RADAR_SOURCES]
