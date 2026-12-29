"""House Marks — Devon's design tokens + surface audit checklist.

Benchmark idea, Devon names: a design system is only real when its
values have names, every surface spends those names instead of raw
hex/px, and an audit checklist can prove a surface obeyed.  This
module is that department inside designux:

* :class:`Mark` — one named token (``devon.pigment.ink``,
  ``devon.measure.palm``, ``devon.tempo.snap`` …).  Marks may alias
  other marks; alias chains resolve, cycles are refused by name.
* :func:`marks_for_theme` — the full mark set for a theme family
  (Neon Empire / Royal Ledger / Lagos Pop) in a season, light or
  dark, per tenant: pigment from the identity palette (contrast
  floors already repaired there), script from the modular type
  scale, measure/edge/lift/tempo/strata house scales that every
  surface shares so a card, a web page and a sticker agree.
* Emitters: CSS custom properties, a JSON dict (W3C-ish
  ``$value``/``$type``), and a flat python dict — one source,
  every surface's dialect.
* Tenant overrides: a room may re-mark any slot (sovereignty);
  unknown names are refused (a typo must not silently fork the
  system), illegible pigment is *flagged with a repair*, never
  silently shipped and never hard-blocked.
* :data:`CHECKLIST` + :func:`audit_surface` — the audit checklist
  as data, run against a surface spec: pigment contrast, script
  floors, measure discipline (raw values flagged), touch targets,
  interaction states, focus, reduced motion, alt/plain twins,
  responsive breakpoints, surface parity.  Unknown evidence is
  labelled ``unknown`` — never counted as a pass.

Stdlib only, imports nothing outside designux.  Nothing sends.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .identity import contrast_ratio, repair_contrast, theme_family, theme_palette
from .wave46_design import type_scale

__all__ = [
    "Mark", "MarkSet", "MarkError", "marks_for_theme", "house_marks",
    "apply_overrides", "diff_marks", "validate_marks",
    "Check", "CHECKLIST", "CHECKLIST_CATEGORIES", "audit_surface",
    "audit_mark_set", "checklist_markdown", "marks_card",
]

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_NAME = re.compile(r"^devon\.[a-z]+\.[a-z][a-z0-9_]*$")


class MarkError(ValueError):
    """A mark name/value/alias the atelier refuses, by name."""


@dataclass(frozen=True)
class Mark:
    """One named design value.  ``alias`` points at another mark
    name; the value then lives in exactly one place."""

    name: str
    value: str | float | int
    kind: str            # pigment|script|measure|edge|lift|tempo|strata|reach
    role: str = ""
    alias: str = ""

    def __post_init__(self):
        if not _NAME.match(str(self.name)):
            raise MarkError(f"mark name {self.name!r} is not devon.<group>.<slot>")
        if self.alias and not _NAME.match(str(self.alias)):
            raise MarkError(f"alias {self.alias!r} is not a mark name")
        if self.kind == "pigment" and not self.alias \
                and not _HEX.match(str(self.value)):
            raise MarkError(f"pigment {self.name} value {self.value!r} is not #RRGGBB")

    def to_dict(self) -> dict:
        out = {"name": self.name, "value": self.value,
               "kind": self.kind, "role": self.role}
        if self.alias:
            out["alias"] = self.alias
        return out


@dataclass(frozen=True)
class MarkSet:
    """A resolved, immutable set of marks for one wearing."""

    theme: str
    display: str
    season: str
    dark: bool
    tenant: str
    marks: tuple[Mark, ...] = field(default_factory=tuple)

    def get(self, name: str) -> Mark:
        for m in self.marks:
            if m.name == name:
                return m
        raise MarkError(f"unknown mark {name!r}")

    def resolve(self, name: str) -> str | float | int:
        seen: list[str] = []
        cur = self.get(name)
        while cur.alias:
            if cur.name in seen:
                raise MarkError(
                    "alias cycle: " + " -> ".join(seen + [cur.name]))
            seen.append(cur.name)
            cur = self.get(cur.alias)
        return cur.value

    def resolved(self) -> dict[str, str | float | int]:
        return {m.name: self.resolve(m.name) for m in self.marks}

    def group(self, kind: str) -> dict[str, str | float | int]:
        return {m.name: self.resolve(m.name)
                for m in self.marks if m.kind == kind}

    def to_css(self, selector: str = ":root") -> str:
        lines = [f"{selector} {{"]
        for name, value in sorted(self.resolved().items()):
            var = "--" + name.replace(".", "-").replace("_", "-")
            lines.append(f"  {var}: {_css_value(name, value)};")
        lines.append("}")
        return "\n".join(lines)

    def to_json_dict(self) -> dict:
        out: dict = {}
        for m in self.marks:
            node = out
            for part in m.name.split(".")[:-1]:
                node = node.setdefault(part, {})
            node[m.name.split(".")[-1]] = {
                "$value": self.resolve(m.name), "$type": m.kind,
                **({"$description": m.role} if m.role else {})}
        return {"theme": self.theme, "season": self.season,
                "dark": self.dark, "tenant": self.tenant, "marks": out}

    def to_dict(self) -> dict:
        return {"theme": self.theme, "display": self.display,
                "season": self.season, "dark": self.dark,
                "tenant": self.tenant, "count": len(self.marks),
                "marks": [m.to_dict() for m in self.marks],
                "resolved": self.resolved()}


def _css_value(name: str, value) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if ".tempo." in name:
            return f"{value:g}ms"
        if ".strata." in name or name.endswith("_ratio") \
                or name.endswith("line_height"):
            return f"{value:g}"
        return f"{value:g}px"
    return str(value)


# -- house scales (shared by every surface; theme bends pigment/script) --
_MEASURE = (("hair", 2), ("breath", 4), ("palm", 8), ("stride", 12),
            ("court", 16), ("hall", 24), ("plaza", 32), ("avenue", 48),
            ("district", 64), ("skyline", 96))
_EDGE = (("sharp", 0), ("soft", 6), ("card", 14), ("sheet", 20),
         ("pill", 999))
_LIFT = (("flat", "none"),
         ("rest", "0 1px 2px rgba(0,0,0,.14)"),
         ("raised", "0 6px 18px rgba(0,0,0,.18)"),
         ("floating", "0 16px 40px rgba(0,0,0,.24)"))
_TEMPO = (("instant", 80), ("snap", 160), ("glide", 260),
          ("settle", 420), ("ceremony", 720))
_EASING = (("arrive", "cubic-bezier(.2,.9,.25,1)"),
           ("depart", "cubic-bezier(.5,0,.75,.4)"),
           ("settle_ease", "cubic-bezier(.3,1.4,.4,1)"))
_STRATA = (("base", 0), ("card", 10), ("sticky", 100),
           ("sheet", 200), ("toast", 300), ("modal", 400))
_REACH = (("target_min", 44), ("target_comfort", 52),
          ("measure_max_ch", 66), ("phone_max", 480),
          ("tablet_max", 834), ("desk_max", 1280))


def house_marks() -> tuple[Mark, ...]:
    """The theme-independent house scales."""
    out: list[Mark] = []
    for slot, px in _MEASURE:
        out.append(Mark(f"devon.measure.{slot}", px, "measure",
                        f"spacing step {slot}"))
    for slot, px in _EDGE:
        out.append(Mark(f"devon.edge.{slot}", px, "edge",
                        f"corner radius {slot}"))
    for slot, shadow in _LIFT:
        out.append(Mark(f"devon.lift.{slot}", shadow, "lift",
                        f"elevation {slot}"))
    for slot, ms in _TEMPO:
        out.append(Mark(f"devon.tempo.{slot}", ms, "tempo",
                        f"duration {slot}"))
    for slot, curve in _EASING:
        out.append(Mark(f"devon.tempo.{slot}", curve, "tempo",
                        f"easing {slot}"))
    for slot, z in _STRATA:
        out.append(Mark(f"devon.strata.{slot}", z, "strata",
                        f"layer {slot}"))
    for slot, px in _REACH:
        out.append(Mark(f"devon.reach.{slot}", px, "reach",
                        f"reach/breakpoint {slot}"))
    return tuple(out)


def marks_for_theme(name: str = "neon", season: str = "neutral",
                    dark: bool | None = None,
                    tenant: str = "house") -> MarkSet:
    """Full mark set for a family/season/tenant wearing."""
    fam = theme_family(name)
    dark = fam.default_dark if dark is None else bool(dark)
    pal = theme_palette(fam, season, dark, tenant)
    sw = dict(fam.swatches(dark))
    pigment = (
        ("ground", pal.background, "page ground"),
        ("surface", pal.surface, "card surface"),
        ("ink", pal.ink, "body text"),
        ("muted", pal.muted, "secondary text"),
        ("accent", pal.accent, "brand accent / primary action"),
        ("accent_ink", pal.accent_ink, "text on accent"),
        ("secondary", sw["secondary"], "supporting graphic"),
        ("tertiary", sw["tertiary"], "third graphic"),
        ("success", pal.success, "success (always labelled)"),
        ("warning", pal.warning, "warning (always labelled)"),
        ("danger", pal.danger, "danger (always labelled)"),
        ("focus", repair_contrast(pal.accent, pal.background, 3.0),
         "focus ring, >=3:1 on ground"),
    )
    marks: list[Mark] = [Mark(f"devon.pigment.{slot}", hexv,
                              "pigment", role)
                         for slot, hexv, role in pigment]
    # Semantic aliases: components spend the alias, pigment stays one place.
    marks += [
        Mark("devon.pigment.action", "", "pigment",
             "primary action fill", alias="devon.pigment.accent"),
        Mark("devon.pigment.action_ink", "", "pigment",
             "primary action label", alias="devon.pigment.accent_ink"),
        Mark("devon.pigment.link", "", "pigment",
             "link text", alias="devon.pigment.accent"),
    ]
    scale = type_scale()
    marks.append(Mark("devon.script.header_face", fam.header_font,
                      "script", "header face"))
    marks.append(Mark("devon.script.body_face", fam.body_font,
                      "script", "body face (never a display alphabet)"))
    marks.append(Mark("devon.script.accent_face", fam.accent_font,
                      "script", "accent face"))
    for role, spec in scale["roles"].items():
        marks.append(Mark(f"devon.script.{role}_size",
                          spec["size_px"], "script", f"{role} size"))
        marks.append(Mark(f"devon.script.{role}_line_height",
                          spec["line_height"], "script",
                          f"{role} line height ratio"))
    marks.extend(house_marks())
    return MarkSet(theme=fam.name, display=fam.display,
                   season=season, dark=dark, tenant=tenant,
                   marks=tuple(marks))


def apply_overrides(mark_set: MarkSet,
                    overrides: dict) -> tuple[MarkSet, list[dict]]:
    """Tenant re-marks slots.  Unknown names refused by name;
    illegible pigment kept (sovereignty) but flagged with repair."""
    by_name = {m.name: m for m in mark_set.marks}
    findings: list[dict] = []
    for name, value in dict(overrides or {}).items():
        if name not in by_name:
            raise MarkError(f"unknown mark {name!r}; refusing to fork the system")
        old = by_name[name]
        by_name[name] = Mark(name, value, old.kind, old.role)
    new = MarkSet(mark_set.theme, mark_set.display, mark_set.season,
                  mark_set.dark, mark_set.tenant,
                  tuple(by_name[m.name] for m in mark_set.marks))
    findings.extend(validate_marks(new))
    return new, findings


def validate_marks(mark_set: MarkSet) -> list[dict]:
    """Contrast + scale discipline over a resolved set."""
    findings: list[dict] = []
    r = mark_set.resolved()
    pairs = (("ink", "ground", 4.5), ("ink", "surface", 4.5),
             ("muted", "ground", 4.5),
             ("accent_ink", "accent", 4.5),
             ("focus", "ground", 3.0),
             ("success", "ground", 3.0),
             ("warning", "ground", 3.0),
             ("danger", "ground", 3.0))
    for fg, bg, floor in pairs:
        ratio = contrast_ratio(str(r[f"devon.pigment.{fg}"]),
                               str(r[f"devon.pigment.{bg}"]))
        if ratio < floor:
            findings.append({
                "rule": "pigment-contrast", "severity": "error",
                "detail": f"{fg} on {bg} {ratio}:1 < {floor}:1",
                "fix": f"repair to {repair_contrast(str(r[f'devon.pigment.{fg}']), str(r[f'devon.pigment.{bg}']), floor)}"})
    measure = [r[f"devon.measure.{slot}"] for slot, _ in _MEASURE]
    if measure != sorted(measure) or len(set(measure)) != len(measure):
        findings.append({"rule": "measure-order", "severity": "error",
                         "detail": "measure scale not strictly rising",
                         "fix": "keep hair<breath<palm<…<skyline"})
    if float(r["devon.script.body_size"]) < 16:
        findings.append({"rule": "script-floor", "severity": "error",
                         "detail": "body size under 16px floor",
                         "fix": "body never under 16"})
    if float(r["devon.reach.target_min"]) < 44:
        findings.append({"rule": "target-floor", "severity": "error",
                         "detail": "touch target under 44px",
                         "fix": "target_min >= 44"})
    if float(r["devon.tempo.ceremony"]) > 1000:
        findings.append({"rule": "tempo-cap", "severity": "warning",
                         "detail": "ceremony tempo over 1s",
                         "fix": "keep ceremony <= 720ms house cap"})
    return findings


def diff_marks(a: MarkSet, b: MarkSet) -> dict:
    ra, rb = a.resolved(), b.resolved()
    return {"changed": {k: {"from": ra[k], "to": rb[k]}
                        for k in sorted(ra.keys() & rb.keys())
                        if ra[k] != rb[k]},
            "added": sorted(rb.keys() - ra.keys()),
            "removed": sorted(ra.keys() - rb.keys())}


# -- the audit checklist -------------------------------------------------
@dataclass(frozen=True)
class Check:
    id: str
    category: str
    title: str
    why: str
    severity: str = "error"      # error|warning
    evidence: str = ""           # spec key that proves it


CHECKLIST: tuple[Check, ...] = (
    Check("pigment-contrast", "pigment", "Text contrast AA",
          "ink/muted/accent-ink >=4.5:1, graphics/focus >=3:1",
          evidence="pigment"),
    Check("pigment-labelled", "pigment", "Colour never alone",
          "success/warning/danger ship with a text label or icon",
          evidence="status_labels"),
    Check("pigment-marks", "pigment", "No raw hex",
          "surfaces spend devon.pigment.* marks, not literals",
          evidence="raw_values"),
    Check("script-floor", "script", "Body floor + line height",
          "body >=16px, line-height >=1.5, measure <=66ch",
          evidence="script"),
    Check("script-roles", "script", "Type roles, not ad-hoc sizes",
          "caption/body/subhead/headline/display only",
          evidence="raw_values"),
    Check("measure-grid", "measure", "Spacing on the house scale",
          "gaps/padding are devon.measure.* steps",
          evidence="spacing_px"),
    Check("edge-lift", "measure", "Radius/elevation from marks",
          "devon.edge.* / devon.lift.* only", "warning",
          evidence="raw_values"),
    Check("target-size", "reach", "Touch targets >=44px",
          "phone-first: every tappable thing is thumb-sized",
          evidence="touch_targets_px"),
    Check("focus-visible", "reach", "Focus ring visible",
          "keyboard/tap focus uses devon.pigment.focus >=3:1",
          evidence="focus_visible"),
    Check("states-complete", "states", "All interaction states",
          "hover/focus/active/disabled/loading/empty/error designed",
          evidence="states"),
    Check("tempo-reduced", "tempo", "Reduced motion honoured",
          "prefers-reduced-motion / reduced flag stops ceremony",
          evidence="reduced_motion"),
    Check("tempo-cap", "tempo", "Motion durations on tempo marks",
          "80..720ms house tempos, no flash >3Hz",
          evidence="durations_ms"),
    Check("twin-plain", "content", "Plain twin rides along",
          "styled text always carries a plain/accessible twin",
          evidence="plain_twin"),
    Check("twin-alt", "content", "Alt text for media",
          "images/cards carry alt that says the meaning",
          evidence="alt_text"),
    Check("responsive-phone", "responsive", "Phone layout proven",
          "checked at phone_max width, no horizontal scroll",
          evidence="breakpoints_tested"),
    Check("responsive-wide", "responsive", "Wide layout proven",
          "checked at desk width, measure still capped", "warning",
          evidence="breakpoints_tested"),
    Check("parity-surfaces", "parity", "Surface parity",
          "same meaning on telegram/whatsapp/web/plain",
          evidence="surfaces_tested"),
    Check("parity-fallback", "parity", "Clean fallback per surface",
          "no silent no-reply where a control cannot render",
          evidence="fallback"),
)
CHECKLIST_CATEGORIES = tuple(dict.fromkeys(c.category for c in CHECKLIST))
_STATES = ("hover", "focus", "active", "disabled", "loading",
           "empty", "error")
_RAW_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_RAW_PX = re.compile(r"\b\d+(?:\.\d+)?px\b")


def audit_surface(spec: dict, mark_set: MarkSet | None = None) -> dict:
    """Run the checklist over a surface spec.  Missing evidence is
    ``unknown``, never a pass; score counts only proven checks."""
    spec = dict(spec or {})
    mark_set = mark_set or marks_for_theme(
        str(spec.get("theme", "neon")), str(spec.get("season", "neutral")),
        spec.get("dark"), str(spec.get("tenant", "house")))
    r = mark_set.resolved()
    results: list[dict] = []

    def record(check: Check, status: str, detail: str, fix: str = ""):
        results.append({"id": check.id, "category": check.category,
                        "title": check.title, "status": status,
                        "severity": check.severity,
                        "detail": detail, "fix": fix})

    for check in CHECKLIST:
        cid = check.id
        if cid == "pigment-contrast":
            bad = [f for f in validate_marks(mark_set)
                   if f["rule"] == "pigment-contrast"]
            record(check, "fail" if bad else "pass",
                   "; ".join(f["detail"] for f in bad) or "all pairs AA",
                   bad[0]["fix"] if bad else "")
        elif cid == "pigment-labelled":
            v = spec.get("status_labels")
            record(check, "unknown" if v is None else
                   ("pass" if v else "fail"),
                   "status_labels evidence" if v is not None
                   else "no evidence supplied",
                   "label every status colour")
        elif cid in ("pigment-marks", "script-roles", "edge-lift"):
            raw = spec.get("raw_values")
            if raw is None:
                record(check, "unknown", "no raw_values evidence")
            else:
                hits = [str(x) for x in raw
                        if _RAW_HEX.search(str(x)) or _RAW_PX.search(str(x))]
                record(check, "fail" if hits else "pass",
                       f"raw literals: {hits[:5]}" if hits
                       else "marks only",
                       "spend devon.* marks instead of literals")
        elif cid == "script-floor":
            body = float(spec.get("body_px", r["devon.script.body_size"]))
            lh = float(spec.get("line_height",
                                r["devon.script.body_line_height"]))
            ok = body >= 16 and lh >= 1.5
            record(check, "pass" if ok else "fail",
                   f"body {body:g}px line-height {lh:g}",
                   "body >=16, line-height >=1.5")
        elif cid == "measure-grid":
            vals = spec.get("spacing_px")
            if vals is None:
                record(check, "unknown", "no spacing evidence")
            else:
                steps = {float(v) for v in mark_set.group("measure").values()}
                off = [v for v in vals if float(v) not in steps]
                record(check, "fail" if off else "pass",
                       f"off-scale spacing {off[:5]}" if off
                       else "all spacing on house scale",
                       "snap to devon.measure.* steps")
        elif cid == "target-size":
            vals = spec.get("touch_targets_px")
            if vals is None:
                record(check, "unknown", "no touch target evidence")
            else:
                small = [v for v in vals if float(v) < 44]
                record(check, "fail" if small else "pass",
                       f"targets under 44px: {small[:5]}" if small
                       else "all targets >=44px", "grow to target_min")
        elif cid == "focus-visible":
            v = spec.get("focus_visible")
            record(check, "unknown" if v is None else
                   ("pass" if v else "fail"),
                   "focus evidence" if v is not None else "no evidence",
                   "show devon.pigment.focus ring")
        elif cid == "states-complete":
            states = spec.get("states")
            if states is None:
                record(check, "unknown", "no states evidence")
            else:
                missing = [s for s in _STATES if s not in states]
                record(check, "fail" if missing else "pass",
                       f"missing states {missing}" if missing
                       else "all seven states designed",
                       "design the missing states")
        elif cid == "tempo-reduced":
            v = spec.get("reduced_motion")
            record(check, "unknown" if v is None else
                   ("pass" if v else "fail"),
                   "reduced-motion evidence" if v is not None
                   else "no evidence", "honour reduced motion")
        elif cid == "tempo-cap":
            vals = spec.get("durations_ms")
            if vals is None:
                record(check, "unknown", "no duration evidence")
            else:
                tempos = {float(v) for v in mark_set.group("tempo").values()
                          if isinstance(v, (int, float))}
                off = [v for v in vals if float(v) not in tempos]
                record(check, "fail" if off else "pass",
                       f"off-tempo durations {off[:5]}" if off
                       else "durations on house tempos",
                       "snap to devon.tempo.*")
        elif cid in ("twin-plain", "twin-alt"):
            key = "plain_twin" if cid == "twin-plain" else "alt_text"
            v = spec.get(key)
            record(check, "unknown" if v is None else
                   ("pass" if str(v).strip() else "fail"),
                   f"{key} present" if v else f"no {key}",
                   f"ship a {key.replace('_', ' ')}")
        elif cid in ("responsive-phone", "responsive-wide"):
            vals = spec.get("breakpoints_tested")
            if vals is None:
                record(check, "unknown", "no breakpoint evidence")
            else:
                want = float(r["devon.reach.phone_max"]) \
                    if cid.endswith("phone") else \
                    float(r["devon.reach.desk_max"])
                hit = any(abs(float(v) - want) <= 40 for v in vals)
                record(check, "pass" if hit else "fail",
                       f"tested {list(vals)}; want ~{want:g}px",
                       f"test at {want:g}px")
        elif cid == "parity-surfaces":
            vals = spec.get("surfaces_tested")
            if vals is None:
                record(check, "unknown", "no surface evidence")
            else:
                missing = [s for s in ("telegram", "whatsapp", "web",
                                       "plain") if s not in vals]
                record(check, "fail" if missing else "pass",
                       f"missing surfaces {missing}" if missing
                       else "telegram/whatsapp/web/plain proven",
                       "prove the missing surfaces")
        elif cid == "parity-fallback":
            v = spec.get("fallback")
            record(check, "unknown" if v is None else
                   ("pass" if v else "fail"),
                   "fallback evidence" if v is not None else "no evidence",
                   "clean fallback, never silent")
    passed = sum(1 for x in results if x["status"] == "pass")
    failed = [x for x in results if x["status"] == "fail"]
    unknown = [x for x in results if x["status"] == "unknown"]
    proven = passed + len(failed)
    return {"theme": mark_set.theme, "season": mark_set.season,
            "dark": mark_set.dark, "tenant": mark_set.tenant,
            "checks": len(results), "passed": passed,
            "failed": len(failed), "unknown": len(unknown),
            "score": round(100.0 * passed / proven, 1) if proven else 0.0,
            "ok": not any(x["severity"] == "error" for x in failed),
            "results": results,
            "next_fixes": [x["fix"] for x in failed if x["fix"]][:5]}


def audit_mark_set(mark_set: MarkSet) -> dict:
    findings = validate_marks(mark_set)
    return {"theme": mark_set.theme, "marks": len(mark_set.marks),
            "ok": not any(f["severity"] == "error" for f in findings),
            "findings": findings}


def checklist_markdown() -> str:
    lines = ["# Devon surface audit checklist", ""]
    for category in CHECKLIST_CATEGORIES:
        lines.append(f"## {category}")
        for c in CHECKLIST:
            if c.category == category:
                lines.append(f"- [ ] **{c.title}** (`{c.id}`) — {c.why}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def marks_card(mark_set: MarkSet) -> str:
    """Phone-readable card: what to tap, what success looks like."""
    r = mark_set.resolved()
    audit = audit_mark_set(mark_set)
    lines = [
        f"🎨 {mark_set.display} marks · {mark_set.season} · "
        f"{'dark' if mark_set.dark else 'light'} · {mark_set.tenant}",
        f"{len(mark_set.marks)} house marks · audit "
        f"{'clean' if audit['ok'] else 'findings below'}",
        f"ink {r['devon.pigment.ink']} on ground "
        f"{r['devon.pigment.ground']} · accent {r['devon.pigment.accent']}",
        f"body {r['devon.script.body_size']:g}px/{r['devon.script.body_line_height']:g} "
        f"· target {r['devon.reach.target_min']:g}px · "
        f"tempo snap {r['devon.tempo.snap']:g}ms",
        "tap: /design_tokens [neon|royal|lagos_pop] [season] · "
        "/design_checklist",
    ]
    for f in audit["findings"]:
        lines.append(f"⚠ {f['detail']} — {f['fix']}")
    return "\n".join(lines)
