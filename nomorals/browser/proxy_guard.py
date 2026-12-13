"""Fail-closed proxy enforcement for Devon's browser (P6/P7).

The mechanism already exists in Playwright — the proxy setting
is fail-closed by default (pattern test T3: a dead proxy gives
``ERR_PROXY_CONNECTION_FAILED``, no fallback to direct). The
pattern is the *guarantee*, enforced in the profile launch path:

- **Pre-launch proof**: the exit IP is checked through the
  proxy BEFORE attach (the picker contract's check-on-demand,
  enforced, not optional). A proxy that fails its proof never
  launches a tab — the launch raises naming the proxy, never
  silently browsing direct.
- **Alignment**: on attach, the exit country aligns the
  profile's timezone/locale/geolocation for THIS session only
  (per-session, switchable with the proxy — never sticky; the
  stored profile is not rewritten). When the exit country
  cannot be resolved, the launch says so and keeps the preset
  values — never guesses.
- **WebRTC policy**: ``block`` / ``tcp_only`` / ``auto``
  (default ``auto``: proxy UDP relay where the proxy supports
  it, candidates never reporting the host IP). T3b was
  inconclusive on this VM (zero ICE candidates in both the
  proxied and the direct baseline — no STUN route), so no
  leak/no-leak claim is made here; the check must run on the
  user's box.
- **Cut on drop**: a watcher re-proves the proxy mid-session;
  if the proxy drops, the session is CUT — the tab is closed —
  never silently continued direct (Cabin's rule).
- **Passwords never in Chromium CLI args**: the proxy reaches
  Chromium through Playwright's ``launch(proxy=...)`` dict,
  never a ``--proxy-server`` flag (there is no such flag
  anywhere in this package); the loopback ProxyBridge shape
  is the fallback if auth-in-args ever appears.

``prove_proxy`` takes an injectable ``resolver`` so tests
prove against a local echo server instead of the internet.
"""

from __future__ import annotations

import contextlib
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

__all__ = [
    "COUNTRY_ALIGN",
    "WEBRTC_POLICIES",
    "ProxyDropWatcher",
    "ProxyProof",
    "ProxyProofError",
    "align_from_country",
    "prove_proxy",
    "webrtc_block_js",
    "webrtc_launch_args",
]

#: WebRTC policies a profile can carry (default ``auto``).
WEBRTC_POLICIES = ("block", "tcp_only", "auto")

#: Exit-IP resolver endpoint (one request: IP + country + city).
#: Only used by the DEFAULT resolver; tests inject their own.
_EXIT_IP_URL = "http://ip-api.com/json/?fields=status,countryCode,country,city,query"

#: Country -> (IANA timezone, locale, approx lat, approx lon).
#: Centres, not cities — alignment is country-level, never a
#: fake street address.
COUNTRY_ALIGN: dict[str, tuple[str, str, float, float]] = {
    "US": ("America/New_York", "en-US", 39.0, -98.0),
    "GB": ("Europe/London", "en-GB", 54.0, -2.0),
    "NG": ("Africa/Lagos", "en-NG", 9.0, 8.0),
    "DE": ("Europe/Berlin", "de-DE", 51.0, 10.0),
    "FR": ("Europe/Paris", "fr-FR", 46.0, 2.0),
    "NL": ("Europe/Amsterdam", "nl-NL", 52.0, 5.0),
    "CA": ("America/Toronto", "en-CA", 56.0, -106.0),
    "AU": ("Australia/Sydney", "en-AU", -25.0, 133.0),
    "IN": ("Asia/Kolkata", "en-IN", 21.0, 78.0),
    "BR": ("America/Sao_Paulo", "pt-BR", -10.0, -52.0),
    "JP": ("Asia/Tokyo", "ja-JP", 36.0, 138.0),
    "KR": ("Asia/Seoul", "ko-KR", 36.0, 128.0),
    "ES": ("Europe/Madrid", "es-ES", 40.0, -3.0),
    "IT": ("Europe/Rome", "it-IT", 42.0, 12.0),
    "PL": ("Europe/Warsaw", "pl-PL", 52.0, 19.0),
    "SE": ("Europe/Stockholm", "sv-SE", 62.0, 15.0),
    "CH": ("Europe/Zurich", "de-CH", 46.0, 8.0),
    "MX": ("America/Mexico_City", "es-MX", 23.0, -102.0),
    "ZA": ("Africa/Johannesburg", "en-ZA", -29.0, 24.0),
    "RU": ("Europe/Moscow", "ru-RU", 55.0, 37.0),
    "TR": ("Europe/Istanbul", "tr-TR", 39.0, 35.0),
    "AE": ("Asia/Dubai", "en-AE", 24.0, 54.0),
    "SG": ("Asia/Singapore", "en-SG", 1.0, 103.0),
    "IE": ("Europe/Dublin", "en-IE", 53.0, -8.0),
    "PT": ("Europe/Lisbon", "pt-PT", 39.0, -8.0),
    "NO": ("Europe/Oslo", "nb-NO", 60.0, 10.0),
    "FI": ("Europe/Helsinki", "fi-FI", 64.0, 26.0),
    "DK": ("Europe/Copenhagen", "da-DK", 56.0, 10.0),
    "AT": ("Europe/Vienna", "de-AT", 47.0, 14.0),
    "BE": ("Europe/Brussels", "nl-BE", 50.0, 4.0),
    "CZ": ("Europe/Prague", "cs-CZ", 49.0, 15.0),
    "UA": ("Europe/Kyiv", "uk-UA", 49.0, 32.0),
    "EG": ("Africa/Cairo", "ar-EG", 26.0, 30.0),
    "KE": ("Africa/Nairobi", "en-KE", 0.0, 37.0),
    "GH": ("Africa/Accra", "en-GH", 7.0, -1.0),
    "IL": ("Asia/Jerusalem", "he-IL", 31.0, 34.0),
    "SA": ("Asia/Riyadh", "ar-SA", 25.0, 45.0),
}


class ProxyProofError(RuntimeError):
    """A proxy failed its pre-launch proof (dead, or the exit
    IP could not be established through it). Fail closed."""


@dataclass(frozen=True)
class ProxyProof:
    """What the exit-IP check established through the proxy."""

    exit_ip: str
    country: str = ""  # ISO code, "" when unresolvable
    city: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


def _default_resolver(proxy_url: str, timeout_s: float) -> dict[str, Any]:
    """Exit-IP + country through ``proxy_url`` (urllib).

    The proxy auth (if any) travels inside the urllib opener,
    never in a process argument. Any transport failure raises
    — the caller turns it into a fail-closed refusal.
    """
    parsed = urlparse(proxy_url)
    proxy_handler = urllib.request.ProxyHandler({parsed.scheme or "http": proxy_url})
    opener = urllib.request.build_opener(proxy_handler)
    req = urllib.request.Request(_EXIT_IP_URL, headers={"User-Agent": "nomorals-devon-browser/1.0"})
    with opener.open(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def prove_proxy(
    proxy_url: str,
    *,
    resolver: Callable[[str, float], dict[str, Any]] | None = None,
    timeout_s: float = 10.0,
) -> ProxyProof:
    """Prove a proxy by fetching the exit IP through it.

    Returns the proof (exit IP + country when resolvable).
    Raises :class:`ProxyProofError` on ANY failure — dead
    proxy, timeout, non-200, or an unparseable answer. The
    launch path treats that as a refusal to launch, never as
    a reason to browse direct.
    """
    proxy_url = (proxy_url or "").strip()
    if not proxy_url:
        raise ProxyProofError("no proxy to prove (direct)")
    check = resolver or _default_resolver
    try:
        data = check(proxy_url, float(timeout_s))
    except Exception as exc:  # noqa: BLE001 - proof failure is data
        raise ProxyProofError(f"proxy proof failed for {mask_proxy_url(proxy_url)}: {exc}") from exc
    if not isinstance(data, dict) or data.get("status") not in ("success", None):
        raise ProxyProofError(
            f"proxy proof failed for {mask_proxy_url(proxy_url)}: resolver answered {data!r}"
        )
    exit_ip = str(data.get("query") or data.get("ip") or "")
    if not exit_ip:
        raise ProxyProofError(
            f"proxy proof failed for {mask_proxy_url(proxy_url)}: resolver returned no exit IP"
        )
    return ProxyProof(
        exit_ip=exit_ip,
        country=str(data.get("countryCode") or "").upper(),
        city=str(data.get("city") or ""),
        raw=dict(data),
    )


def mask_proxy_url(proxy_url: str) -> str:
    """``scheme://host:port`` — auth stripped (duplicate of the
    devon_browser helper, kept local so this module has no
    import cycle)."""
    try:
        parsed = urlparse(proxy_url or "")
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        if not host:
            return "direct"
        return f"{parsed.scheme or 'http'}://{host}{port}"
    except Exception:  # noqa: BLE001 - display never raises
        return "proxy"


def align_from_country(country: str, *, preset_timezone: str, preset_locale: str) -> dict[str, Any]:
    """Session alignment for an exit country (P7).

    Returns ``{"timezone_id", "locale", "geolocation",
    "aligned", "note"}``. The alignment is per-session: the
    caller applies it to the launch, never writes it back to
    the stored profile. When the country is unknown or
    unresolvable, ``aligned`` is False and the preset values
    are kept — the note says so, and nothing is guessed.
    """
    code = (country or "").strip().upper()
    entry = COUNTRY_ALIGN.get(code)
    if entry is None:
        return {
            "timezone_id": preset_timezone,
            "locale": preset_locale,
            "geolocation": None,
            "aligned": False,
            "note": (
                f"exit country {code or '(unresolved)'} has no "
                "alignment entry — keeping the preset "
                "timezone/locale, never guessing"
            ),
        }
    tz, locale, lat, lon = entry
    return {
        "timezone_id": tz,
        "locale": locale,
        "geolocation": {"latitude": lat, "longitude": lon, "accuracy": 50000},
        "aligned": True,
        "note": (f"aligned to exit country {code}: {tz} / {locale}"),
    }


def webrtc_launch_args(policy: str, *, has_proxy: bool) -> list[str]:
    """Chromium flags for a WebRTC policy.

    ``tcp_only``: force non-proxied UDP off, so ICE candidates
    can only travel over the proxy's TCP relay — the host IP
    never appears in a candidate. ``auto``: the same flag, but
    only when a proxy is actually in use (no proxy, no flag —
    nothing to protect). ``block``: the flag plus the
    :func:`webrtc_block_js` init script (Chromium has no
    "disable WebRTC" flag; the script is the block, and the
    audit names it as a CDP-layer approximation).
    """
    policy = (policy or "auto").strip().lower()
    if policy not in WEBRTC_POLICIES:
        raise ValueError(f"unknown WebRTC policy {policy!r} — want {', '.join(WEBRTC_POLICIES)}")
    if policy == "block" or (
        policy in ("tcp_only", "auto") and (has_proxy or policy == "tcp_only")
    ):
        return ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]
    return []


def webrtc_block_js() -> str:
    """Init script for the ``block`` WebRTC policy: constructing
    an ``RTCPeerConnection`` throws, so no ICE gathering can
    happen at all. Labelled: a page can see the constructor is
    stubbed — that is the price of a block at this layer."""
    return (
        "(function(){"
        "const err=function(){throw new Error('WebRTC is disabled "
        "by this profile (webrtc_policy=block)');};"
        "Object.defineProperty(window,'RTCPeerConnection',"
        "{get:err,set:err,configurable:true});"
        "})();"
        "/* CDP-layer approximation: WebRTC block */"
    )


class ProxyDropWatcher:
    """Re-prove a proxy mid-session; cut the session on drop.

    ``on_drop`` is called ONCE with the :class:`ProxyProofError`
    when a re-proof fails; the launch path wires it to closing
    the tab. The watcher never retries silently and never
    falls back to direct — a dropped proxy ends the session.
    ``interval_s`` is configurable (0 disables the watcher).
    """

    def __init__(
        self,
        proxy_url: str,
        *,
        on_drop: Callable[[ProxyProofError], None],
        interval_s: float = 60.0,
        resolver: Callable[[str, float], dict[str, Any]] | None = None,
        timeout_s: float = 10.0,
    ) -> None:
        self.proxy_url = proxy_url
        self._on_drop = on_drop
        self.interval_s = float(interval_s)
        self._resolver = resolver
        self._timeout_s = float(timeout_s)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._fired = False

    def start(self) -> None:
        """Start watching (no-op when disabled or already up)."""
        if self.interval_s <= 0 or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._watch, daemon=True, name="devon-proxy-watch")
        self._thread.start()

    def stop(self) -> None:
        """Stop watching (best-effort, joins briefly)."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=2.0)

    def _watch(self) -> None:
        while not self._stop.wait(self.interval_s):
            try:
                prove_proxy(self.proxy_url, resolver=self._resolver, timeout_s=self._timeout_s)
            except ProxyProofError as exc:
                if not self._fired:
                    self._fired = True
                    with contextlib.suppress(Exception):
                        # watcher never raises
                        self._on_drop(exc)
                return
            except Exception as exc:  # noqa: BLE001 - treat as drop
                if not self._fired:
                    self._fired = True
                    with contextlib.suppress(Exception):
                        # watcher never raises
                        self._on_drop(ProxyProofError(str(exc)))
                return
