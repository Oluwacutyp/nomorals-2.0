"""Consistent per-account fingerprint profiles.

One account = one stable device identity. The profile is derived
deterministically from a per-account seed, so the same account presents
the same UA / viewport / locale / timezone / hardware hints on every run
(the way a real person's browser does), while different accounts differ.
Locale, timezone, and language list are chosen coherently from one region
preset — an incoherent mix (e.g. en-NG with America/New_York) is itself a
fingerprint. Canvas/WebGL/audio noise seeds are stable per account so
noise is consistent rather than re-rolled per page load.

This is consistency for the owner's own accounts (so sites see a stable
returning device and sessions don't break), not impersonation of anyone.
"""
from __future__ import annotations

import hashlib
import random
from dataclasses import asdict, dataclass

# Coherent region presets: (locale, languages, timezone, geo label)
_REGIONS = [
    ("en-NG", ("en-NG", "en"), "Africa/Lagos"),
    ("en-GB", ("en-GB", "en"), "Europe/London"),
    ("en-US", ("en-US", "en"), "America/New_York"),
    ("en-US", ("en-US", "en"), "America/Chicago"),
    ("en-CA", ("en-CA", "en", "fr-CA"), "America/Toronto"),
    ("de-DE", ("de-DE", "de", "en"), "Europe/Berlin"),
    ("fr-FR", ("fr-FR", "fr", "en"), "Europe/Paris"),
    ("en-AU", ("en-AU", "en"), "Australia/Sydney"),
    ("en-ZA", ("en-ZA", "en"), "Africa/Johannesburg"),
    ("en-IN", ("en-IN", "en"), "Asia/Kolkata"),
]
# (platform, ua_template, webgl_vendor, webgl_renderer pool)
_PLATFORMS = [
    ("Win32",
     "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36",
     "Google Inc. (NVIDIA)",
     ("ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)",
      "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)",
      "ANGLE (AMD, AMD Radeon RX 6600 Direct3D11 vs_5_0 ps_5_0, D3D11)")),
    ("MacIntel",
     "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36",
     "Google Inc. (Apple)",
     ("ANGLE (Apple, ANGLE Metal Renderer: Apple M1, Unspecified Version)",
      "ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)")),
    ("Linux x86_64",
     "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36",
     "Google Inc. (Intel)",
     ("ANGLE (Intel, Mesa Intel(R) UHD Graphics 620 (KBL GT2), OpenGL 4.6)",
      "ANGLE (AMD, AMD Radeon RX 580 Series (radeonsi), OpenGL 4.6)")),
]
_VIEWPORTS = [(1920, 1080), (1536, 864), (1440, 900), (1366, 768),
              (1600, 900), (1280, 800), (1728, 1117), (1512, 982)]


@dataclass(frozen=True)
class FingerprintProfile:
    account_id: str
    seed: str
    user_agent: str
    platform: str
    viewport_width: int
    viewport_height: int
    device_scale_factor: float
    locale: str
    languages: tuple
    timezone: str
    hardware_concurrency: int
    device_memory_gb: int
    webgl_vendor: str
    webgl_renderer: str
    canvas_noise_seed: int
    webgl_noise_seed: int
    audio_noise_seed: int
    color_depth: int = 24
    touch: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["languages"] = list(self.languages)
        return d

    def coherence_problems(self) -> list:
        """Self-check: region fields must agree with each other."""
        problems = []
        regions = {(r[0], r[2]) for r in _REGIONS}
        if (self.locale, self.timezone) not in regions:
            problems.append(f"locale/timezone mismatch {self.locale}/{self.timezone}")
        if not self.languages or self.languages[0] != self.locale:
            problems.append("primary language != locale")
        if self.viewport_width < 320 or self.viewport_height < 240:
            problems.append("viewport implausibly small")
        if self.hardware_concurrency < 1:
            problems.append("hardware_concurrency < 1")
        return problems

    def launch_overrides(self) -> dict:
        """Shape a CDP/Playwright context factory consumes."""
        return {
            "user_agent": self.user_agent,
            "viewport": {"width": self.viewport_width,
                         "height": self.viewport_height},
            "device_scale_factor": self.device_scale_factor,
            "locale": self.locale,
            "timezone_id": self.timezone,
            "extra_http_headers": {
                "Accept-Language": ",".join(
                    f"{lang};q={1.0 - i * 0.1:.1f}" if i else lang
                    for i, lang in enumerate(self.languages))},
        }


def _seed_int(account_id: str, salt: str) -> int:
    digest = hashlib.sha256(f"browser-fleet:{salt}:{account_id}".encode()).hexdigest()
    return int(digest[:16], 16)


def fingerprint_for(account_id: str, *, region: str | None = None,
                    salt: str = "v1") -> FingerprintProfile:
    """Deterministic profile for an account. ``region`` (a locale such as
    ``en-NG``) pins the coherent region when the owner knows where the
    account lives; otherwise the seed picks one, stably."""
    rng = random.Random(_seed_int(account_id, salt))
    if region:
        matches = [r for r in _REGIONS if r[0] == region]
        if not matches:
            raise ValueError(f"unknown region locale {region!r}")
        locale, languages, tz = matches[rng.randrange(len(matches))]
    else:
        locale, languages, tz = _REGIONS[rng.randrange(len(_REGIONS))]
    platform, ua_tpl, vendor, renderers = _PLATFORMS[rng.randrange(len(_PLATFORMS))]
    chrome_major = rng.choice([124, 125, 126, 127, 128, 129, 130, 131])
    width, height = _VIEWPORTS[rng.randrange(len(_VIEWPORTS))]
    return FingerprintProfile(
        account_id=account_id,
        seed=hashlib.sha256(f"{salt}:{account_id}".encode()).hexdigest()[:16],
        user_agent=ua_tpl.format(v=chrome_major),
        platform=platform,
        viewport_width=width, viewport_height=height,
        device_scale_factor=rng.choice([1.0, 1.0, 1.25, 1.5, 2.0]),
        locale=locale, languages=tuple(languages), timezone=tz,
        hardware_concurrency=rng.choice([4, 6, 8, 8, 12, 16]),
        device_memory_gb=rng.choice([4, 8, 8, 16]),
        webgl_vendor=vendor,
        webgl_renderer=renderers[rng.randrange(len(renderers))],
        canvas_noise_seed=_seed_int(account_id, salt + ":canvas") % (2 ** 31),
        webgl_noise_seed=_seed_int(account_id, salt + ":webgl") % (2 ** 31),
        audio_noise_seed=_seed_int(account_id, salt + ":audio") % (2 ** 31),
    )
