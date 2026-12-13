"""Fingerprint consistency audit for Devon's browser (P2).

A self-check that reports inconsistencies instead of asserting
stealth (Moltskin's ``verify_moltskin.py`` + detector snapshot;
ShardBrowser's 9-category checker; Cabin's live audit). It runs
against the LIVE profile at launch — not the preset — and every
mismatch is named individually: there is deliberately no single
pass/fail, because one boolean hides which signal leaked.

What it catches (pattern test T4 proved all three on a seeded
profile): ``platform: "Linux x86_64"`` under a Windows UA
(Playwright's ``user_agent`` does not change
``navigator.platform``), ``webdriver: true``, and the SwiftShader
WebGL renderer string. It also checks UA vs Sec-CH-UA platform,
timezone, locale, WebGL vendor/renderer, hardware shape, and
canvas stability (the T1 regression: two reads of one canvas
must hash identically).

Known residuals are reported separately from mismatches
(:attr:`AuditResult.residuals`): font pinning (P9) was REJECTED
— Playwright cannot hide host fonts, so host fonts are a known
residual, never faked with a JS shim — and every P3/P4 override
that is switched on is a detectable CDP-layer approximation,
listed as a residual so a profile never mistakes it for engine
spoofing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "PROBE_JS",
    "AuditResult",
    "Mismatch",
    "audit_fingerprint",
    "run_audit",
]

#: Fonts the probe checks (host fonts are the P9 residual).
_PROBE_FONTS = ("Arial", "Times New Roman", "Courier New", "Verdana", "Georgia")

#: The live-page probe: fingerprint signals + a canvas
#: stability probe (gradient + solid blocks, hashed twice).
PROBE_JS = """(() => {
  let gl = null; try { gl = document.createElement('canvas').getContext('webgl'); } catch(e){}
  let dbg = null, vendor = '?', renderer = '?';
  if (gl) { dbg = gl.getExtension('WEBGL_debug_renderer_info');
    if (dbg) { vendor = gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL);
               renderer = gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL); } }
  let chUaPlatform = null;
  try { if (navigator.userAgentData) chUaPlatform = navigator.userAgentData.platform || null; } catch(e){}
  const c = document.createElement('canvas'); c.width = 200; c.height = 100;
  const ctx = c.getContext('2d');
  const g = ctx.createLinearGradient(0,0,200,0);
  g.addColorStop(0,'#ff0000'); g.addColorStop(1,'#0000ff');
  ctx.fillStyle = g; ctx.fillRect(0,0,200,50);
  ctx.fillStyle = '#00ff00'; ctx.fillRect(0,50,100,50);
  ctx.fillStyle = '#ffffff'; ctx.fillRect(100,50,100,50);
  function hashImg(img){ let h = 0; for (let i=0;i<img.length;i++){ h = (Math.imul(h,31) + img[i])|0; } return h; }
  const h1 = hashImg(ctx.getImageData(0,0,200,100).data);
  const h2 = hashImg(ctx.getImageData(0,0,200,100).data);
  let solidChanged = 0;
  const s = ctx.getImageData(0,50,100,50).data;
  for (let i=0;i<s.length;i+=4){ if(!(s[i]===0&&s[i+1]===255&&s[i+2]===0&&s[i+3]===255)) solidChanged++; }
  return {ua: navigator.userAgent, platform: navigator.platform,
    chUaPlatform: chUaPlatform, lang: navigator.language,
    langs: navigator.languages,
    tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
    tzOffset: new Date().getTimezoneOffset(),
    webdriver: navigator.webdriver,
    hw: navigator.hardwareConcurrency, mem: navigator.deviceMemory,
    webglVendor: vendor, webglRenderer: renderer,
    plugins: navigator.plugins.length,
    fonts: __PROBE_FONTS__.map(f=>document.fonts.check('12px "'+f+'"')),
    canvasHash1: h1, canvasHash2: h2, solidChanged: solidChanged};
})();""".replace("__PROBE_FONTS__", repr(list(_PROBE_FONTS)))


@dataclass(frozen=True)
class Mismatch:
    """One named inconsistency: what was expected, what the
    live page reported, and why it matters."""

    name: str
    expected: Any
    observed: Any
    detail: str = ""


@dataclass
class AuditResult:
    """The audit's findings: mismatches (leaks) and residuals
    (known, accepted limitations) — never a single pass/fail."""

    mismatches: list[Mismatch] = field(default_factory=list)
    residuals: list[str] = field(default_factory=list)
    observed: dict[str, Any] = field(default_factory=dict)

    def describe(self) -> str:
        """Human report: every mismatch by name, then residuals."""
        lines = [
            f"fingerprint audit: {len(self.mismatches)} "
            f"mismatch(es), {len(self.residuals)} known "
            "residual(s)"
        ]
        for m in self.mismatches:
            lines.append(
                f"  ✗ {m.name}: expected {m.expected!r}, "
                f"page reports {m.observed!r}" + (f" — {m.detail}" if m.detail else "")
            )
        for r in self.residuals:
            lines.append(f"  ~ residual: {r}")
        if not self.mismatches and not self.residuals:
            lines.append("  (clean: every checked signal agrees)")
        return "\n".join(lines)


def _ua_platform_token(ua: str) -> str | None:
    """The OS token inside a UA string, or None."""
    ua = ua or ""
    if "Windows NT" in ua:
        return "Win32"
    if "Macintosh" in ua:
        return "MacIntel"
    if "Android" in ua:
        return "Linux armv8l"
    if "X11; Linux" in ua or "Linux x86_64" in ua:
        return "Linux x86_64"
    return None


def _normalize_ch_ua_platform(value: str | None) -> str | None:
    """Sec-CH-UA platform names (``Windows``, ``macOS``,
    ``Linux``, ``Android``) to ``navigator.platform`` names."""
    mapping = {
        "Windows": "Win32",
        "macOS": "MacIntel",
        "Linux": "Linux x86_64",
        "Android": "Linux armv8l",
        "Chrome OS": "CrOS",
    }
    if value is None:
        return None
    return mapping.get(str(value), str(value))


def audit_fingerprint(observed: dict[str, Any], expected: dict[str, Any]) -> AuditResult:
    """Compare live-page signals against a profile's claims.

    ``observed`` is the :data:`PROBE_JS` result (or a test
    double with the same keys); ``expected`` is the profile's
    fingerprint dict (``generate_fingerprint`` shape, plus the
    preset's WebGL/hardware claims and the spoof flags).
    Pure — no browser needed, so the mismatch rules are unit
    tested without Chromium.
    """
    mismatches: list[Mismatch] = []
    residuals: list[str] = []
    exp_platform = str(expected.get("platform") or "")
    obs_platform = str(observed.get("platform") or "")

    # -- platform: the T4 leak --------------------------------
    if exp_platform and obs_platform != exp_platform:
        mismatches.append(
            Mismatch(
                "platform",
                exp_platform,
                obs_platform,
                "navigator.platform disagrees with the preset — "
                "Playwright user_agent does not change it; enable "
                "spoof_platform or fix the preset",
            )
        )
    ua_token = _ua_platform_token(str(observed.get("ua") or ""))
    if ua_token and obs_platform and ua_token != obs_platform:
        mismatches.append(
            Mismatch(
                "ua_platform",
                ua_token,
                obs_platform,
                "the UA's OS token disagrees with navigator.platform",
            )
        )
    ch_ua = _normalize_ch_ua_platform(observed.get("chUaPlatform"))
    if ch_ua and exp_platform and str(ch_ua) != exp_platform:
        mismatches.append(
            Mismatch(
                "ch_ua_platform",
                exp_platform,
                ch_ua,
                "Sec-CH-UA platform disagrees with the preset",
            )
        )

    # -- automation tell ---------------------------------------
    if observed.get("webdriver") is True:
        mismatches.append(
            Mismatch(
                "webdriver",
                False,
                True,
                "navigator.webdriver is true — the page can see "
                "automation; the service stealth script should hide "
                "it (CDP-layer approximation, see residuals)",
            )
        )

    # -- locale / timezone -------------------------------------
    exp_locale = str(expected.get("locale") or "")
    obs_lang = str(observed.get("lang") or "")
    if exp_locale and obs_lang and obs_lang != exp_locale:
        mismatches.append(
            Mismatch(
                "locale",
                exp_locale,
                obs_lang,
                "navigator.language disagrees with the profile locale",
            )
        )
    exp_tz = str(expected.get("timezone_id") or "")
    obs_tz = str(observed.get("tz") or "")
    if exp_tz and obs_tz and obs_tz != exp_tz:
        mismatches.append(
            Mismatch(
                "timezone", exp_tz, obs_tz, "Intl timezone disagrees with the profile timezone"
            )
        )

    # -- WebGL --------------------------------------------------
    exp_vendor = expected.get("webgl_vendor")
    exp_renderer = expected.get("webgl_renderer")
    obs_vendor = str(observed.get("webglVendor") or "")
    obs_renderer = str(observed.get("webglRenderer") or "")
    if exp_vendor and obs_vendor not in ("?", "") and obs_vendor != exp_vendor:
        mismatches.append(
            Mismatch(
                "webgl_vendor",
                exp_vendor,
                obs_vendor,
                "the page sees the real GPU vendor, not the preset's device",
            )
        )
    if exp_renderer and obs_renderer not in ("?", "") and obs_renderer != exp_renderer:
        mismatches.append(
            Mismatch(
                "webgl_renderer",
                exp_renderer,
                obs_renderer,
                "the page sees the real GPU string, not the preset's device",
            )
        )
    if "SwiftShader" in obs_renderer:
        mismatches.append(
            Mismatch(
                "webgl_software_renderer",
                "hardware GPU string",
                obs_renderer,
                "software (SwiftShader) renderer — the host has no "
                "GPU in this session; a hardware preset cannot be "
                "believed here",
            )
        )

    # -- hardware shape ----------------------------------------
    exp_hw = expected.get("hardware_concurrency")
    if exp_hw is not None and observed.get("hw") is not None and int(observed["hw"]) != int(exp_hw):
        mismatches.append(
            Mismatch(
                "hardware_concurrency",
                exp_hw,
                observed.get("hw"),
                "navigator.hardwareConcurrency disagrees with the preset's device",
            )
        )
    exp_mem = expected.get("device_memory")
    if (
        exp_mem is not None
        and observed.get("mem") is not None
        and int(observed["mem"]) != int(exp_mem)
    ):
        mismatches.append(
            Mismatch(
                "device_memory",
                exp_mem,
                observed.get("mem"),
                "navigator.deviceMemory disagrees with the preset's device",
            )
        )

    # -- canvas stability (the T1 regression) -------------------
    h1, h2 = observed.get("canvasHash1"), observed.get("canvasHash2")
    if h1 is not None and h2 is not None and h1 != h2:
        mismatches.append(
            Mismatch(
                "canvas_stability",
                h1,
                h2,
                "two reads of the same untouched canvas differ — "
                "the noise is stateful (the T1 defect); see "
                "fingerprint_noise",
            )
        )
    solid = observed.get("solidChanged")
    if solid is not None and int(solid) != 0:
        mismatches.append(
            Mismatch(
                "canvas_solid_fill",
                0,
                solid,
                f"{solid} pixels changed inside a solid fill — "
                "noise must only touch non-uniform neighbourhoods",
            )
        )

    # -- known residuals (accepted, recorded — not mismatches) --
    residuals.append(
        "fonts_unpinned (P9 rejected): host fonts are visible to "
        "document.fonts.check(); engine-level pinning needs a "
        "Chromium fork and is not faked with a JS shim"
    )
    if expected.get("spoof_platform"):
        residuals.append(
            "platform_approximation (P3): navigator.platform is a "
            "CDP-layer override, detectable by getter probes"
        )
    if expected.get("spoof_webgl"):
        residuals.append(
            "webgl_approximation (P4): renderer strings are "
            "overridden, but extensions/limits still report the "
            "real GPU — not engine spoofing"
        )
    if expected.get("spoof_audio"):
        residuals.append(
            "audio_approximation (P4): OfflineAudioContext output "
            "is noised, but compressor/sample-rate behaviour is "
            "the real engine's"
        )
    if observed.get("webdriver") is not True:
        residuals.append(
            "webdriver_hidden (P3): navigator.webdriver is hidden "
            "by a CDP-layer stub, detectable by getter probes — "
            "engine-level hiding needs a Chromium fork"
        )

    return AuditResult(mismatches=mismatches, residuals=residuals, observed=dict(observed))


def run_audit(page: Any, expected: dict[str, Any]) -> AuditResult:
    """Run the probe on a live page and audit the result.

    ``page`` is duck-typed (Playwright page or a test double
    with ``evaluate(js)``). Never raises: a probe failure is
    reported as a mismatch named ``probe_failed``.
    """
    try:
        observed = page.evaluate(PROBE_JS)
    except Exception as exc:  # noqa: BLE001 - audit never raises
        return AuditResult(
            mismatches=[
                Mismatch(
                    "probe_failed",
                    "probe result",
                    None,
                    f"the audit probe could not run in the page: {exc}",
                )
            ],
            residuals=["audit did not run — treat the profile as unaudited"],
            observed={},
        )
    if not isinstance(observed, dict):
        return AuditResult(
            mismatches=[
                Mismatch(
                    "probe_failed",
                    "probe dict",
                    type(observed).__name__,
                    "the audit probe returned a non-dict",
                )
            ],
            residuals=[],
            observed={},
        )
    return audit_fingerprint(observed, expected)
