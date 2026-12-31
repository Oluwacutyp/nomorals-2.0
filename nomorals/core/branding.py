"""One brand-mark resolution for every file artifact (core, L1).

The typography law gives presented output the Peacethefirst stamp;
file artifacts carry it as a DESIGNED mark, not a text line: a
translucent diagonal watermark on every PDF page, a fixed
translucent layer behind HTML edition content, a visible line on
the EPUB title page, a small corner mark burned into public-bound
images.  Every one of those renderers resolves its mark HERE, so
the policy semantics can never drift between artifact kinds.

Policy follows the manifest's
:class:`~nomorals.core.longdoc.PresentationHints` and mirrors
``social.chat.typography.resolve_style`` exactly — the constants
are mirrored here because core cannot import social, and a test
pins them equal so the two homes cannot drift:

* ``default`` (and any unknown value — an unknown policy is data,
  not an error) → the house mark;
* ``off`` → no mark at all (``None``);
* ``custom`` → the caller's custom text, falling back to the house
  mark when none is supplied, the same way a group ``stamp_text``
  of "" resolves to the default.

The mark is for PUBLIC-bound artifacts — files and images that
leave to other people.  Work made for the owner himself (his own
song scores, his personal image generations) is not marked; that
classification lives with the producers/senders, this module only
resolves what a mark says once one is owed.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["BRAND_NAME", "BRAND_TEXT", "BrandMark", "resolve_brand_mark",
           "HOUSE_SIGNATURE", "HOUSE_TAGLINE", "HOUSE_LINKS",
           "HOUSE_PRODUCTS", "HOUSE_ASSETS", "house_card",
           "house_asset_path"]

#: The brand, mirrored from social.chat.typography (whose
#: DEFAULT_STAMP_TEXT is the canonical chat form) — core cannot
#: import social, and a test pins the two equal.
BRAND_NAME = "Peacethefirst"
BRAND_TEXT = "Powered by peacethefirst"


@dataclass(frozen=True)
class BrandMark:
    """A resolved brand mark: the text every renderer draws.

    ``opacity`` is the PDF watermark's ExtGState alpha (and the
    design anchor the other renderers scale from): strong enough
    to read as a deliberate mark on the page, weak enough to stay
    subordinate to the content it sits under.
    """

    text: str
    opacity: float = 0.15


def resolve_brand_mark(brand_policy: str = "",
                       brand_text: str = "") -> BrandMark | None:
    """Resolve a brand policy to the mark it owes (None = no mark).

    ``brand_policy`` follows PresentationHints semantics:
    ``default``/unknown → the house mark; ``off`` → None;
    ``custom`` → ``brand_text`` when supplied, else the house
    mark.  Callers with a manifest pass
    ``manifest.presentation.brand_policy`` (or their own explicit
    policy parameter first, the manifest as fallback — the same
    precedence core.edition has always used).
    """
    policy = (brand_policy or "default").strip().lower()
    if policy == "off":
        return None
    if policy == "custom":
        custom = (brand_text or "").strip()
        if custom:
            return BrandMark(text=custom)
    return BrandMark(text=BRAND_TEXT)


# ── peacethefirst house registry ─────────────────────────────────────
# One links/products source for every surface (chat cards, menus,
# READMEs, channel posts). Telegram + WhatsApp channels are real;
# env overrides let forks point at their own house.
import os as _os

HOUSE_SIGNATURE = "✦ Think Creativity · Think Peace ✦"
HOUSE_TAGLINE = "building while others flex"

def _house_link(env: str, default: str) -> str:
    """Env override for a house link, sanitized (fix44).

    Empty hides the link (forks may not run every channel);
    whitespace-bearing values are rejected to the default — a
    newline in an env value must never inject fake card lines.
    """
    raw = _os.getenv(env)
    if raw is None:
        return default
    value = raw.strip()
    if not value:
        return ""
    if any(ch.isspace() for ch in value):
        return default
    return value


HOUSE_LINKS = {
    "telegram": _house_link("HOUSE_TELEGRAM_CHANNEL", "https://t.me/mjhmtgrg"),
    "whatsapp": _house_link(
        "HOUSE_WHATSAPP_CHANNEL",
        "https://whatsapp.com/channel/0029Vb98gZO1noz9cuVDbo47"),
    "github": _house_link("HOUSE_GITHUB", "https://github.com/Oluwacutyp"),
    "x": _house_link("HOUSE_X", "https://x.com/Oluwacutyp"),
    "linkedin": _house_link(
        "HOUSE_LINKEDIN", "https://www.linkedin.com/in/pelumi-oluwadare"),
}

HOUSE_PRODUCTS = (
    ("Devon", "universal personal AI OS",
     "https://github.com/Oluwacutyp/nomorals-2.0"),
    ("Devon Canary", "personal agent · browser · proof",
     "https://github.com/Oluwacutyp/devon-canary"),
    ("Peace-xmd", "WhatsApp economy · games · Jianghu",
     "https://github.com/Oluwacutyp/Peace-xmd"),
    ("GoldenSwing", "XAUUSD engine · measured",
     "https://github.com/Oluwacutyp/goldenswing"),
    ("Devon Arena", "playable arena",
     "https://github.com/Oluwacutyp/Devon_arena"),
    ("Jobilate", "recruiter bot",
     "https://github.com/Oluwacutyp/jobilate-recruiter-bot"),
)

HOUSE_ASSETS = {
    "banner": "assets/house/devon-banner-1500x500.png",
    "architecture": "assets/house/devon-architecture-1600x1000.png",
    "menu": "assets/house/devon-menu-1080x1350.png",
    "square": "assets/house/devon-square-1080.png",
    "avatar": "assets/house/peacethefirst-avatar-1024.png",
}


def house_asset_path(name: str) -> str:
    """Filesystem path to a house asset, wheel- and repo-safe (fix79).

    The packaged copy under ``nomorals/core/house_assets/`` ships in
    the wheel (package-data) and sdist (MANIFEST.in); the repo-root
    ``assets/house/`` copy stays for GitHub README rendering. The
    packaged copy wins when present; a bare repo checkout without it
    falls back to the root copy. Unknown names raise ``KeyError`` —
    named, never defaulted to another asset.
    """
    rel = HOUSE_ASSETS[name]
    from pathlib import Path as _Path

    packaged = _Path(__file__).resolve().parent / "house_assets" / _Path(rel).name
    if packaged.is_file():
        return str(packaged)
    return str(_Path(__file__).resolve().parents[2] / rel)


def house_card(kind: str = "house") -> str:
    """Unicode house/channel card for chat surfaces."""
    kind = (kind or "house").strip().lower()
    title = "HOUSE CHANNELS" if kind == "channel" else "THE HOUSE · peacethefirst"
    bar = "═" * max(10, len(title) + 2)
    lines = [f"╔{bar}╗", f"║ ◆ {title} ◆", f"╚{bar}╝"]
    if kind != "channel":
        lines += [f"◆ {n} — {d}\n  {r}" for n, d, r in HOUSE_PRODUCTS] + [""]
    for label, key in (("Telegram", "telegram"), ("WhatsApp", "whatsapp"),
                       ("GitHub", "github"), ("X", "x"),
                       ("LinkedIn", "linkedin")):
        if HOUSE_LINKS[key]:
            lines.append(f"◆ {label:<9} {HOUSE_LINKS[key]}")
    lines += ["", HOUSE_SIGNATURE, BRAND_TEXT]
    return "\n".join(lines)
