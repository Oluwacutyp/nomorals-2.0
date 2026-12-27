"""Accessibility audit + repair (Wave 32).  Beauty that excludes is
a bug: every render can be audited (contrast, styled-alphabet load,
emoji density, line length, colour-only meaning, motion/flash, alt
text) and repaired into an accessible twin that keeps the content
and the identity's words — never a stripped, lesser message."""
from __future__ import annotations

from dataclasses import dataclass

from .icons import density_ok, emoji_count, strip_emoji
from .identity import VisualIdentity
from .motion import MAX_FLASH_HZ, AnimationSpec
from .typography import plain as plain_text
from .typography import styled_ratio, wrap_display

__all__ = ["Finding", "Audit", "audit_text", "audit_identity",
           "audit_card", "accessible_text", "WCAG_AA", "WCAG_AAA"]

WCAG_AA = 4.5
WCAG_AAA = 7.0


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str      # error|warning|info
    detail: str
    fix: str


@dataclass(frozen=True)
class Audit:
    score: float       # 0..100
    findings: tuple[Finding, ...]

    @property
    def ok(self) -> bool:
        return not any(f.severity == "error" for f in self.findings)

    def to_dict(self) -> dict:
        return {"score": self.score, "ok": self.ok,
                "findings": [vars(f) for f in self.findings]}


def _score(findings: list[Finding]) -> float:
    penalty = sum({"error": 25, "warning": 8, "info": 2}[f.severity]
                  for f in findings)
    return max(0.0, 100.0 - penalty)


def audit_text(text: str, *, animation: AnimationSpec | None = None,
               reduced_motion: bool = False) -> Audit:
    text = str(text or "")
    findings: list[Finding] = []
    ratio = styled_ratio(text)
    if ratio > 0.6 and len(text) > 120:
        findings.append(Finding(
            "styled-load", "error",
            f"{ratio:.0%} of letters are styled alphabets in a long text; "
            "screen readers spell these out or skip them",
            "style headers/names only; body in plain or sans"))
    elif ratio > 0.35:
        findings.append(Finding(
            "styled-load", "warning", f"{ratio:.0%} styled letters",
            "keep styled runs to headers and names"))
    ok, per = density_ok(text)
    if not ok:
        findings.append(Finding(
            "emoji-density", "warning",
            f"{emoji_count(text)} emoji ({per}/100 chars)",
            "one semantic icon per idea, with a text label"))
    long_lines = [ln for ln in text.splitlines() if len(ln) > 72]
    if long_lines:
        findings.append(Finding(
            "line-length", "warning",
            f"{len(long_lines)} line(s) over 72 chars",
            "wrap at ~48-72 for narrow chat columns"))
    if animation is not None:
        if animation.flash_hz > MAX_FLASH_HZ:
            findings.append(Finding(
                "flash", "error",
                f"flashes {animation.flash_hz}/s > {MAX_FLASH_HZ}/s",
                "cap flash rate (WCAG 2.3.1)"))
        if animation.loops == 0 and not reduced_motion:
            findings.append(Finding(
                "ambient-loop", "warning",
                f"{animation.name} loops forever",
                "offer reduced-motion rendering; pause off-screen"))
        if animation.duration_ms > 5000:
            findings.append(Finding(
                "motion-duration", "info",
                f"{animation.duration_ms}ms animation",
                "keep delight under ~1s; information first"))
    return Audit(_score(findings), tuple(findings))


def audit_identity(identity: VisualIdentity) -> Audit:
    findings: list[Finding] = []
    for pair, ratio in identity.palette.audit().items():
        minimum = 3.0 if pair == "accent_on_bg" else WCAG_AA
        if ratio < minimum:
            findings.append(Finding(
                "contrast", "error",
                f"{pair} contrast {ratio} < {minimum}",
                "repair_contrast() the foreground, hue preserved"))
        elif ratio < WCAG_AAA and pair.startswith("ink"):
            findings.append(Finding(
                "contrast", "info", f"{pair} {ratio} (AA, not AAA)",
                "AAA where the tenant wants maximum legibility"))
    return Audit(_score(findings), tuple(findings))


def audit_card(card, identity: VisualIdentity) -> Audit:
    findings = list(audit_identity(identity).findings)
    findings += list(audit_text(card.render_text(identity)).findings)
    if not card.alt_text().strip():
        findings.append(Finding("alt-text", "error", "card has no alt text",
                                "alt_text() from title/rows/body"))
    for hook in card.hooks(identity):
        if hook.kind in ("image", "sticker") and not hook.alt_text:
            findings.append(Finding("alt-text", "error",
                                    f"{hook.kind} hook lacks alt text",
                                    "mandatory alt on visual hooks"))
    # Colour-only meaning: badge without words.
    if card.badge and card.badge not in card.alt_text().lower():
        findings.append(Finding(
            "colour-only", "info",
            f"badge {card.badge!r} is icon-only in the visual render",
            "labelled() form in text render / alt text"))
    return Audit(_score(findings), tuple(findings))


def accessible_text(text: str, width: int = 48) -> str:
    """The accessible twin: plain alphabets, emoji as labels, wrapped.
    Content identical, presentation inclusive."""
    plain = strip_emoji(plain_text(str(text or "")))
    lines: list[str] = []
    for para in plain.split("\n"):
        lines.extend(wrap_display(para, width) if para.strip() else [""])
    return "\n".join(lines).strip()
