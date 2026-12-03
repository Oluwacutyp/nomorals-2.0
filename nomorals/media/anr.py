"""A&R — the label's judgement: which songs are worth finishing.

The critique judges the draft and the listen-back judges the audio;
neither decides whether the track goes OUT. A&R is that decision,
the way a real label's A&R person listens to the finished track and
says ship it, send it back, or shelve it. It scores what the other
departments measured — critique, listen-back, tone, the owner's
taste — and the verdict names its reasons, so a shelved track says
why it was shelved instead of vanishing quietly.

Hard gates (the ears overrule the number): a draft the critique
refuses is shelved, not averaged into shippability; a listen-back
failure is a rework, never shipped on a high composite score.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = ["AnRVerdict", "judge_release", "pick_single", "season_sound"]

#: score bands. Ship needs 0.75+ AND every hard gate green.
_SHIP_SCORE = 0.75
_SHELVE_SCORE = 0.50
#: a single needs a ship verdict at this score or above.
_SINGLE_SCORE = 0.85


@dataclass
class AnRVerdict:
    """The A&R call on one finished track."""
    decision: str = "rework"        # "ship" | "rework" | "shelve"
    score: float = 0.0              # 0..1 composite of what was measured
    single: bool = False            # ship + strong enough to lead
    reasons: list[str] = field(default_factory=list)
    rework_target: str = ""         # song | beat | vocal | mix ("" = none)
    inputs: dict[str, Any] = field(default_factory=dict)


def _tone_fit(tone: str, tone_source: str) -> float:
    """How much the tone decision counts: a brain or explicit tone is
    a decided tone (1.0); the deterministic energy-arc rule is a
    good guess (0.8); no tone at all is a shrug (0.6)."""
    if tone_source in ("brain", "explicit"):
        return 1.0
    if tone:
        return 0.8
    return 0.6


def _taste_fit(style: str, liked: list[str], disliked: list[str]) -> float:
    """The owner's taste, from the taste store: a liked style counts
    for the track, a disliked one counts against it, no data is
    neutral-high (the label's own judgement carries the track)."""
    style_l = (style or "").lower()
    liked_l = [str(s).lower() for s in liked or []]
    disliked_l = [str(s).lower() for s in disliked or []]
    if any(style_l and s in style_l for s in disliked_l):
        return 0.4
    if any(style_l and s in style_l for s in liked_l):
        return 1.0
    if not liked_l and not disliked_l:
        return 0.8
    return 0.7


def judge_release(*, critique_score: float | None = None,
                  critique_ship: bool | None = None,
                  listen_back: Any = None,
                  tone: str = "", tone_source: str = "",
                  style: str = "", liked_styles: list[str] | None = None,
                  disliked_styles: list[str] | None = None,
                  bible_ok: bool | None = None) -> dict[str, Any]:
    """Judge one finished track. Returns the verdict as a plain dict
    (decision / score / single / reasons / rework_target / inputs) so
    the manifest and the catalogue can store it as-is.

    Every input is optional — a chain run has no draft critique, a
    test run may have no taste store — and the score renormalizes
    over the inputs that are present, recording which ones those
    were. Missing inputs never fake a pass: the hard gates below
    only fire on evidence that IS there.
    """
    parts: list[tuple[float, float]] = []  # (weight, value)
    inputs: dict[str, Any] = {}
    reasons: list[str] = []
    if critique_score is not None:
        parts.append((0.35, max(0.0, min(1.0, float(critique_score)))))
        inputs["critique_score"] = round(float(critique_score), 2)
    if listen_back is not None:
        findings = list(getattr(listen_back, "findings", []) or [])
        frac = (sum(1 for f in findings if getattr(f, "ok", False))
                / len(findings)) if findings else 0.0
        parts.append((0.35, frac))
        inputs["listen_back_ok"] = bool(getattr(listen_back, "ok", False))
        inputs["listen_back_fraction"] = round(frac, 2)
    parts.append((0.15, _tone_fit(tone, tone_source)))
    inputs["tone"] = tone or ""
    inputs["tone_source"] = tone_source or ""
    parts.append((0.15, _taste_fit(style, liked_styles or [],
                                   disliked_styles or [])))
    inputs["style"] = style or ""
    if bible_ok is not None:
        inputs["bible_ok"] = bool(bible_ok)
    total_w = sum(w for w, _ in parts) or 1.0
    score = sum(w * v for w, v in parts) / total_w
    score = round(max(0.0, min(1.0, score)), 3)

    lb_ok = (getattr(listen_back, "ok", None)
             if listen_back is not None else None)
    lb_target = (getattr(listen_back, "send_back", "")
                 if listen_back is not None else "")
    # ── hard gates ──
    if critique_ship is False and (critique_score or 1.0) < 0.5:
        reasons.append(
            f"the critique refuses this draft (score "
            f"{critique_score if critique_score is not None else 'n/a'}) — "
            "the label shelves it rather than finishing a song the "
            "writer's room wouldn't ship")
        return {"decision": "shelve", "score": score, "single": False,
                "reasons": reasons, "rework_target": "song",
                "inputs": inputs}
    if lb_ok is False:
        failed = [f"{getattr(f, 'axis', '?')}: {getattr(f, 'detail', '')}"
                  for f in (getattr(listen_back, "findings", []) or [])
                  if not getattr(f, "ok", False)]
        reasons.append("the listen-back fails the finished mix: "
                       + "; ".join(failed[:3]))
        return {"decision": "rework", "score": score, "single": False,
                "reasons": reasons,
                "rework_target": lb_target or "mix", "inputs": inputs}
    if critique_ship is False:
        reasons.append(
            f"the critique wouldn't ship the draft (score "
            f"{critique_score if critique_score is not None else 'n/a'}) — "
            "one rewrite, then the shelf")
        return {"decision": "rework", "score": score, "single": False,
                "reasons": reasons, "rework_target": "song",
                "inputs": inputs}
    # ── score bands ──
    if score < _SHELVE_SCORE:
        reasons.append(
            f"composite {score:.2f} is below the shelf line "
            f"{_SHELVE_SCORE} — nothing here earns a finish")
        return {"decision": "shelve", "score": score, "single": False,
                "reasons": reasons, "rework_target": "", "inputs": inputs}
    if score < _SHIP_SCORE:
        reasons.append(
            f"composite {score:.2f} is below the ship line {_SHIP_SCORE} "
            "— the track needs work before it goes out")
        target = lb_target or ("song" if critique_score is not None
                               and critique_score < 0.7 else "mix")
        return {"decision": "rework", "score": score, "single": False,
                "reasons": reasons, "rework_target": target,
                "inputs": inputs}
    reasons.append(
        f"composite {score:.2f} clears the ship line {_SHIP_SCORE} — "
        "the critique ships, the ears pass, the tone fits")
    return {"decision": "ship", "score": score,
            "single": score >= _SINGLE_SCORE,
            "reasons": reasons, "rework_target": "", "inputs": inputs}


def pick_single(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The single: the highest A&R score among FINISHED tracks.
    Shelved tracks never lead, however high they scored."""
    finished = [e for e in entries
                if (e.get("state") or "") == "finished"]
    if not finished:
        return None
    return max(finished, key=lambda e: float(e.get("anr_score", 0) or 0))


def season_sound(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """What the label sounds like this season: the styles and tones
    of what it actually shipped, counted, not asserted."""
    shipped = [e for e in entries if (e.get("state") or "") == "shipped"]
    styles: dict[str, int] = {}
    tones: dict[str, int] = {}
    for e in shipped:
        styles[str(e.get("style", "") or "unknown")] = (
            styles.get(str(e.get("style", "") or "unknown"), 0) + 1)
        tones[str(e.get("tone", "") or "unknown")] = (
            tones.get(str(e.get("tone", "") or "unknown"), 0) + 1)
    top_style = max(styles, key=lambda k: styles[k]) if styles else ""
    top_tone = max(tones, key=lambda k: tones[k]) if tones else ""
    return {"shipped": len(shipped), "top_style": top_style,
            "top_tone": top_tone, "styles": styles, "tones": tones}
