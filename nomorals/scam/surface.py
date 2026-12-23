"""Chat surface for the scam organ: ``/scam``.

Designed system-message rendering (frames, verdict icon, score
bar, flag table) with every command individually copyable
(backticked on its own line) and button rows that correspond to
the screen shown. This module is L2 beside the scoring core: it
never imports property/social — the runtime composition layer
injects ``check_listing_fn`` (property.scam) and ``link_checker``
(group scam-link feed ladder) so listing/feed evidence merges
into the one scoring core.
"""

from __future__ import annotations

from typing import Any

from .signals import (
    assess,
    assess_listing,
    caps,
    extract_urls,
    merge_link_verdict,
    status,
)

__all__ = ["control_scam", "format_assessment", "format_caps",
           "format_status", "scam_buttons", "scam_usage"]

_ICON = {"suspicious": "🚨", "review": "⚠️", "ok": "✅"}
_LABEL = {"suspicious": "SUSPICIOUS", "review": "REVIEW",
          "ok": "NO PATTERNS MATCHED"}


def _bar(score: float) -> str:
    filled = max(0, min(10, round(score * 10)))
    return "█" * filled + "░" * (10 - filled)


def scam_usage() -> str:
    """Usage screen for the ``/scam`` chat surface."""
    return "\n".join([
        "🛡 ━━━ 𝗦𝗖𝗔𝗠 𝗖𝗛𝗘𝗖𝗞 ━━━ 🛡",
        "Assess any message, text, link or listing for scam signals.",
        "",
        "▸ Assess a message / text / link:",
        "`/scam assess <paste the message>`",
        "▸ Assess a listing (adds the property checks):",
        "`/scam listing <link or listing text>`",
        "▸ Rental-only deep check (unchanged):",
        "`/scamcheck <jiji/propertypro link or listing text>`",
        "▸ What scores, and what's heuristic vs verified:",
        "`/scam status`",
        "▸ Limits & thresholds (all configurable, caps unlimited):",
        "`/scam caps`",
        "",
        "Options on assess/listing: `mode=strict|lenient|corroboration`"
        " · `links=feeds|heuristic|off`",
        "Example: `/scam assess mode=strict links=feeds <message>`",
    ])


def format_assessment(result: dict[str, Any], *,
                      title: str = "SCAM ASSESSMENT") -> str:
    """Render one assessment verdict for chat (flags + why)."""
    verdict = str(result.get("verdict") or "ok")
    score = float(result.get("score") or 0.0)
    flags = list(result.get("flags") or [])
    lines = [
        f"🛡 ━━━ 𝗦𝗖𝗔𝗠 · {title} ━━━ 🛡",
        f"{_ICON.get(verdict, '•')} Verdict: *{_LABEL.get(verdict, verdict)}*"
        f"  ·  score {score:.2f}  {_bar(score)}",
        f"   kind {result.get('kind', 'message')} · matched weight "
        f"{result.get('matched_weight', 0)} · thresholds "
        f"review≥{result.get('review_at', '?')} "
        f"suspicious≥{result.get('suspicious_at', '?')} "
        f"({result.get('threshold_mode', 'corroboration')}) · "
        f"links {result.get('link_mode', 'heuristic')}",
    ]
    if result.get("listing_verdict"):
        lines.append(
            f"🏠 Property checks: {result['listing_verdict']} "
            f"(listing score {result.get('listing_score')}/100, "
            f"higher = safer)")
    lines.append("─" * 28)
    if flags:
        lines.append("🚩 Flags:")
        for flag in flags:
            lines.append(f"   • `{flag}`")
        lines.append("🔎 Why:")
        for reason in result.get("reasons") or []:
            lines.append(f"   ↳ {reason}")
    else:
        lines.append("✅ No scam patterns matched.")
        for reason in result.get("reasons") or []:
            lines.append(f"   ↳ {reason}")
    lines.append("─" * 28)
    if result.get("heuristic", True):
        lines.append(
            "🧭 Heuristic scoring — patterns, not proof. A clean "
            "score does not prove safety; sender identity was not "
            "checked. `links=feeds` adds live threat-feed evidence.")
    else:
        lines.append(
            "🧭 A threat feed named a link above — that part is "
            "verified evidence, the rest is heuristic patterns.")
    lines += [
        "",
        "▸ Check another message:",
        "`/scam assess <paste the message>`",
        "▸ Listing checks:",
        "`/scam listing <link or listing text>`",
        "▸ Status / limits:",
        "`/scam status`",
        "`/scam caps`",
    ]
    return "\n".join(lines)


def format_status(info: dict[str, Any] | None = None) -> str:
    """Render descriptor/threshold status for chat."""
    info = info or status()
    kinds = ", ".join(f"{k}×{v}" for k, v in
                      sorted(info["descriptor_kinds"].items()))
    lines = [
        "🛡 ━━━ 𝗦𝗖𝗔𝗠 · 𝗦𝗧𝗔𝗧𝗨𝗦 ━━━ 🛡",
        f"📋 Descriptors: {info['descriptors']} ({kinds})",
        "🔗 Structural URL checks: "
        + ", ".join(f"`{c}`" for c in info["structural_url_checks"]),
        f"🎚 Thresholds: {info['threshold_mode']} "
        f"(review≥{info['review_at']}, "
        f"suspicious≥{info['suspicious_at']}) · "
        f"link mode {info['link_mode']}",
        "─" * 28,
        "📚 Sources:",
    ]
    lines += [f"   • {s}" for s in info["sources"]]
    lines += [
        "─" * 28,
        f"🧭 {info['heuristic_vs_verified']}",
        "",
        "▸ Assess a message:",
        "`/scam assess <paste the message>`",
        "▸ Limits & thresholds:",
        "`/scam caps`",
    ]
    return "\n".join(lines)


def format_caps(info: dict[str, Any] | None = None) -> str:
    """Render limits/threshold caps for chat (unlimited shown)."""
    info = info or caps()
    def _cap(value: Any) -> str:
        return "unlimited" if not value else str(value)
    lines = [
        "🛡 ━━━ 𝗦𝗖𝗔𝗠 · 𝗟𝗜𝗠𝗜𝗧𝗦 ━━━ 🛡",
        f"🎚 Threshold mode: {info['threshold_mode']} "
        f"(review≥{info['review_at']}, "
        f"suspicious≥{info['suspicious_at']}, "
        f"overlap≥{info['overlap_at']})",
        f"🔗 Link mode: {info['link_mode']}",
        f"📏 Max text chars: {_cap(info['max_text_chars'])}",
        f"🔗 Max links assessed: {_cap(info['max_urls'])}",
        f"📝 Max reasons shown: {_cap(info['max_reasons'])}",
        "─" * 28,
        "⚙️ Configure (env, caps default unlimited):",
    ]
    lines += [f"   • `{name}` — {what}"
              for name, what in info["env"].items()]
    lines += [
        "",
        "▸ Per-check override:",
        "`/scam assess mode=strict links=feeds <message>`",
        "▸ Status:",
        "`/scam status`",
    ]
    return "\n".join(lines)


def scam_buttons(tail: str = "") -> list[list[tuple[str, str]]]:
    """Button rows corresponding to the /scam screen shown.

    Payloads are chat commands within the 47-byte callback budget;
    a listing re-check button for the exact assessed text is only
    offered when it fits — never a button to a random page.
    """
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else ""
    body = parts[1].strip() if len(parts) > 1 else ""
    flat: list[tuple[str, str]] = []
    if verb in ("assess", "listing") and body:
        other = "listing" if verb == "assess" else "assess"
        payload = f"scam {other} {body}"
        if len(payload.encode("utf-8")) <= 47:
            flat.append((f"🏠 As {other}" if other == "listing"
                         else "💬 As message", payload))
        flat.append(("🛡 Scam home", "scam"))
    elif verb == "status":
        flat.append(("🎚 Limits", "scam caps"))
        flat.append(("🛡 Scam home", "scam"))
    elif verb == "caps":
        flat.append(("📋 Status", "scam status"))
        flat.append(("🛡 Scam home", "scam"))
    else:
        flat.append(("📋 Status", "scam status"))
        flat.append(("🎚 Limits", "scam caps"))
        flat.append(("🏠 Rental check", "scamcheck"))
    flat.append(("🏠 Home", "menu"))
    return [flat[i:i + 2] for i in range(0, len(flat), 2)]


def _parse_options(body: str) -> tuple[dict[str, Any], str]:
    """Leading ``mode=…`` / ``links=…`` tokens -> assess kwargs."""
    kwargs: dict[str, Any] = {}
    rest = body.strip()
    while True:
        head, _, tail = rest.partition(" ")
        key, sep, value = head.partition("=")
        if not sep or key.lower() not in ("mode", "links"):
            break
        if key.lower() == "mode":
            kwargs["threshold_mode"] = value.strip().lower()
        else:
            kwargs["link_mode"] = value.strip().lower()
        rest = tail.strip()
        if not rest:
            break
    return kwargs, rest


def control_scam(tail: str, context=None, chat=None, *,
                 check_listing_fn=None, link_checker=None,
                 **kwargs: Any) -> str:
    """Chat entry: /scam assess|listing|status|caps. Never raises."""
    try:
        rest = (tail or "").strip()
        if not rest or rest.lower() in ("help", "?", "home"):
            return scam_usage()
        parts = rest.split(None, 1)
        verb = parts[0].lower()
        body = parts[1].strip() if len(parts) > 1 else ""
        if verb == "status":
            return format_status()
        if verb == "caps":
            return format_caps()
        if verb not in ("assess", "listing"):
            # Bare text after /scam is the message to assess.
            verb, body = "assess", rest
        options, body = _parse_options(body)
        if not body:
            return scam_usage()
        if verb == "listing":
            result = assess_listing(
                body, check_listing_fn=check_listing_fn,
                assess_kwargs=options)
            title = "LISTING ASSESSMENT"
        else:
            result = assess(body, kind="message", **options)
            title = "MESSAGE ASSESSMENT"
        link_mode = options.get("link_mode") or caps()["link_mode"]
        if link_mode == "feeds":
            if link_checker is None:
                result = dict(result)
                result["reasons"] = list(result.get("reasons") or []) + [
                    "links=feeds requested but no feed checker was "
                    "supplied on this surface — links NOT verified"]
            else:
                for url in extract_urls(body):
                    try:
                        verdict = link_checker(url)
                    except Exception as exc:  # noqa: BLE001
                        verdict = {"url": url, "verdict": "unknown",
                                   "detail": f"feed check failed: {exc}",
                                   "sources": []}
                    result = merge_link_verdict(result, verdict)
        return format_assessment(result, title=title)
    except Exception as exc:  # noqa: BLE001 — honest failure, never fake-safe
        return (f"🛡 scam check failed ({exc}) — the text was NOT "
                f"assessed; inspect it manually.\n`/scam status`")
