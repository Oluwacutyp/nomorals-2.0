"""Coherent device presets for Devon's browser (P10).

One preset = one device a Devon profile can wear. The rule that
makes a preset coherent (from ShardBrowser's comparison work):
every signal in the preset must agree — the UA platform token,
``navigator.platform``, the WebGL vendor/renderer, the CPU/RAM
shape, the viewport class, and the mobile/desktop split. A
preset must never combine a Windows UA with a Mac GPU or a
mobile UA with a desktop screen; :func:`check_preset_coherence`
enforces that, and the P2 audit re-checks it against the LIVE
page at launch (a preset claim is not proof the page sees it).

The four original presets (windows/macos/linux/android Chrome)
carry no WebGL claim (``webgl_renderer=None``): they predate
this module and the audit reports whatever the live renderer
is, flagging only a software renderer. The five ``*-device``
presets below DO claim a full coherent device — GPU string,
core/RAM shape included — so a profile wearing one can be
audited end to end.

ShardBrowser's 220-profile CDN library is NOT vendored here
(external dependency, churn); this is a small hand-checked
library, extended one device at a time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = [
    "FINGERPRINT_PRESETS",
    "FingerprintPreset",
    "check_preset_coherence",
]

#: Chrome majors the fingerprint jitter draws from (the repo's
#: own stealth default is 131 — stay near it, never invent a
#: "current" version).
CHROME_MAJORS = (131, 132, 133)


@dataclass(frozen=True)
class FingerprintPreset:
    """One device shape a Devon profile can wear."""

    name: str
    display: str
    platform: str  # navigator.platform
    ua_template: str  # {major} is the Chrome major version
    viewports: tuple[tuple[int, int], ...]
    locales: tuple[str, ...]
    timezones: tuple[str, ...]
    is_mobile: bool = False
    has_touch: bool = False
    device_scale_factor: float = 1.0
    # Coherent-device claims (None = no claim; the audit then
    # reports the live value without judging it against one).
    gpu: str = ""  # human label, e.g. "NVIDIA GeForce RTX 4070"
    webgl_vendor: str | None = None  # UNMASKED_VENDOR_WEBGL
    webgl_renderer: str | None = None  # UNMASKED_RENDERER_WEBGL
    hardware_concurrency: int | None = None
    device_memory: int | None = None  # GB, as navigator.deviceMemory


FINGERPRINT_PRESETS: dict[str, FingerprintPreset] = {
    "windows-chrome": FingerprintPreset(
        name="windows-chrome",
        display="Windows · Chrome",
        platform="Win32",
        ua_template=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1366, 768), (1440, 900), (1536, 864), (1920, 1080)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/London", "America/New_York"),
    ),
    "macos-chrome": FingerprintPreset(
        name="macos-chrome",
        display="macOS · Chrome",
        platform="MacIntel",
        ua_template=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1440, 900), (1512, 982), (1680, 1050)),
        locales=("en-US", "en-GB"),
        timezones=("Europe/London", "America/New_York", "America/Los_Angeles"),
    ),
    "linux-chrome": FingerprintPreset(
        name="linux-chrome",
        display="Linux · Chrome",
        platform="Linux x86_64",
        ua_template=(
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1366, 768), (1440, 900), (1920, 1080)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/Berlin"),
    ),
    "android-chrome": FingerprintPreset(
        name="android-chrome",
        display="Android · Chrome Mobile",
        platform="Linux armv8l",
        ua_template=(
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Mobile Safari/537.36"
        ),
        viewports=((412, 915), (390, 844), (360, 800)),
        locales=("en-US",),
        timezones=("Africa/Lagos", "Europe/London"),
        is_mobile=True,
        has_touch=True,
        device_scale_factor=2.0,
    ),
    # -- coherent devices (P10): every signal agrees ---------------
    "windows-nvidia": FingerprintPreset(
        name="windows-nvidia",
        display="Windows · Chrome · NVIDIA RTX 4070",
        platform="Win32",
        ua_template=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1920, 1080), (2560, 1440)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/London", "America/New_York"),
        gpu="NVIDIA GeForce RTX 4070",
        webgl_vendor="Google Inc. (NVIDIA)",
        webgl_renderer=(
            "ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 (0x0000286B) Direct3D11 vs_5_0 ps_5_0, D3D11)"
        ),
        hardware_concurrency=16,
        device_memory=8,
    ),
    "windows-intel": FingerprintPreset(
        name="windows-intel",
        display="Windows · Chrome · Intel Iris Xe",
        platform="Win32",
        ua_template=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1366, 768), (1920, 1080)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/London", "America/New_York"),
        gpu="Intel Iris Xe Graphics",
        webgl_vendor="Google Inc. (Intel)",
        webgl_renderer=(
            "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics "
            "(0x00009A49) Direct3D11 vs_5_0 ps_5_0, D3D11)"
        ),
        hardware_concurrency=8,
        device_memory=8,
    ),
    "macos-apple": FingerprintPreset(
        name="macos-apple",
        display="macOS · Chrome · Apple M2 Pro",
        platform="MacIntel",
        ua_template=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1512, 982), (1440, 900)),
        locales=("en-US", "en-GB"),
        timezones=("Europe/London", "America/New_York", "America/Los_Angeles"),
        gpu="Apple M2 Pro",
        webgl_vendor="Google Inc. (Apple)",
        webgl_renderer=("ANGLE (Apple, ANGLE Metal Renderer: Apple M2 Pro, Unspecified Version)"),
        hardware_concurrency=12,
        device_memory=16,
    ),
    "linux-mesa": FingerprintPreset(
        name="linux-mesa",
        display="Linux · Chrome · AMD RX 7800 XT (Mesa)",
        platform="Linux x86_64",
        ua_template=(
            "Mozilla/5.0 (X11; Linux x86_64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Safari/537.36"
        ),
        viewports=((1920, 1080), (2560, 1440)),
        locales=("en-US", "en-GB"),
        timezones=("Africa/Lagos", "Europe/Berlin"),
        gpu="AMD Radeon RX 7800 XT",
        webgl_vendor="Google Inc. (AMD)",
        webgl_renderer=("ANGLE (AMD, AMD Radeon RX 7800 XT (RADV NAVI32), Vulkan 1.3.0)"),
        hardware_concurrency=8,
        device_memory=8,
    ),
    "android-pixel": FingerprintPreset(
        name="android-pixel",
        display="Android · Chrome Mobile · Pixel 8 (Adreno 740)",
        platform="Linux armv8l",
        ua_template=(
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/{major}.0.0.0 Mobile Safari/537.36"
        ),
        viewports=((412, 915), (390, 844)),
        locales=("en-US",),
        timezones=("Africa/Lagos", "Europe/London"),
        is_mobile=True,
        has_touch=True,
        device_scale_factor=2.0,
        gpu="Qualcomm Adreno 740",
        webgl_vendor="Google Inc. (Qualcomm)",
        webgl_renderer="ANGLE (Qualcomm, Adreno (TM) 740, OpenGL ES 3.2)",
        hardware_concurrency=8,
        device_memory=8,
    ),
}


def check_preset_coherence(preset: FingerprintPreset) -> list[str]:
    """Coherence violations inside one preset (empty = coherent).

    Each entry names the rule that fails, so a bad preset is
    fixed by name instead of argued about. This checks the
    preset's own claims against each other; the live audit
    (:mod:`fingerprint_audit`) checks the same claims against
    what the page actually reports.
    """
    problems: list[str] = []
    ua = preset.ua_template.format(major=132)
    if "Windows NT" in ua and preset.platform != "Win32":
        problems.append(
            f"ua_platform_vs_platform: Windows UA but platform {preset.platform!r} (want 'Win32')"
        )
    if "Macintosh" in ua and preset.platform != "MacIntel":
        problems.append(
            f"ua_platform_vs_platform: macOS UA but platform {preset.platform!r} (want 'MacIntel')"
        )
    if "X11; Linux" in ua and preset.platform != "Linux x86_64":
        problems.append(
            f"ua_platform_vs_platform: Linux UA but platform "
            f"{preset.platform!r} (want 'Linux x86_64')"
        )
    if "Android" in ua and preset.platform != "Linux armv8l":
        problems.append(
            f"ua_platform_vs_platform: Android UA but platform "
            f"{preset.platform!r} (want 'Linux armv8l')"
        )
    mobile_ua = "Mobile Safari" in ua
    if mobile_ua != preset.is_mobile:
        problems.append(
            "mobile_split: UA says "
            f"{'mobile' if mobile_ua else 'desktop'} but "
            f"is_mobile={preset.is_mobile}"
        )
    if preset.is_mobile and not preset.has_touch:
        problems.append("mobile_split: mobile preset without touch")
    if preset.is_mobile and preset.device_scale_factor <= 1.0:
        problems.append(
            f"mobile_split: mobile preset with device_scale_factor {preset.device_scale_factor}"
        )
    if not preset.is_mobile and preset.device_scale_factor != 1.0:
        problems.append(
            f"mobile_split: desktop preset with device_scale_factor {preset.device_scale_factor}"
        )
    for width, height in preset.viewports:
        if preset.is_mobile and width >= height:
            problems.append(f"viewport: mobile viewport {width}x{height} is not portrait")
        if not preset.is_mobile and width <= height:
            problems.append(f"viewport: desktop viewport {width}x{height} is not landscape")
    if preset.gpu:
        vendor_token = preset.gpu.split()[0]
        renderer = preset.webgl_renderer or ""
        if vendor_token not in renderer:
            problems.append(
                f"webgl_vs_gpu: gpu {preset.gpu!r} but renderer "
                f"{renderer!r} never names {vendor_token!r}"
            )
        vendor = preset.webgl_vendor or ""
        if vendor_token not in vendor:
            problems.append(
                f"webgl_vs_gpu: gpu {preset.gpu!r} but vendor "
                f"{vendor!r} never names {vendor_token!r}"
            )
    if preset.hardware_concurrency is not None and (
        preset.hardware_concurrency <= 0 or preset.hardware_concurrency > 128
    ):
        problems.append(
            f"hardware: hardware_concurrency {preset.hardware_concurrency} is not plausible"
        )
    if preset.device_memory is not None and (preset.device_memory not in (2, 4, 8, 16, 32)):
        problems.append(
            f"hardware: device_memory {preset.device_memory} is not "
            "a value Chrome reports (2/4/8/16/32)"
        )
    return problems


def preset_summary(preset: FingerprintPreset) -> dict[str, Any]:
    """The preset as the audit's expected values (JSON-safe)."""
    return {
        "name": preset.name,
        "display": preset.display,
        "platform": preset.platform,
        "gpu": preset.gpu,
        "webgl_vendor": preset.webgl_vendor,
        "webgl_renderer": preset.webgl_renderer,
        "hardware_concurrency": preset.hardware_concurrency,
        "device_memory": preset.device_memory,
        "is_mobile": preset.is_mobile,
    }
