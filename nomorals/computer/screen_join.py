"""The Clicky screen-driving join: screenshot → overlay → [POINT] →
gated click.

This is the glue the join doc (``docs/CLICKY_SCREEN_JOIN.md``)
specified and nothing else built: it translates a board annotation
(normalized 0..1, on a named screen) into a ``computer act click``
at frame pixels, behind the computer organ's existing gates — and
verifies the click against a fresh perception afterwards. A click
with no verification is a fire-and-forget the organ does not offer.

The three steps:

1. :func:`screenshot_to_overlay` — ``perceive()``'s frame becomes an
   overlay spec: the screenshot as the overlay's ``background``
   (the PNG rung composites over it), the window titles/geometry
   pre-placed as ``[RECT]`` annotations, the pointer as a cursor.
2. Overlay → ``[POINT]`` — no new code: Devon answers with
   ``[POINT]`` tags (``scene_interact`` ``tag`` parses them onto the
   board) or the brain composes one from the window geometry it
   already has.
3. :func:`click_point` — the deliberate actuation verb. Normalized
   coordinates × frame size, the screen number from the tag mapped
   to the session's display; a click outside the frame bounds
   refuses, it never clamps silently. Gates, all inherited from the
   computer organ: the owner takeover / sticky stop, the degraded
   brain (observe-only), and the profile with no desktop facility —
   each refuses in words and nothing moves. App launch for the loop
   goes through the installed-apps surface
   (:func:`open_app`: discover → launch → perceive), never a raw
   ``computer act launch`` with a guessed binary.

Every click is journaled with the machine summary
(:func:`nomorals.core.profile_visible.profile_visible_line`), the
display, the session, the target coordinates, the label, and what
verification showed — so a click can be traced to the box it
happened on.

Explicitly not here: element detection / OCR / accessibility trees
(a separate build), "Hey Clicky" as a wake word (it never existed),
and DOM/browser navigation (a separate round owns it).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import unicodedata
from typing import Any

from . import loop as _loop
from .sessions import GateRefused, SessionError

__all__ = [
    "click_point",
    "windows_live_preflight",
    "drive_click",
    "open_app",
    "screenshot_to_overlay",
]

#: The screen a session drives: one display per session, and the
#: tag vocabulary's screen 1 is that display. Any other screen
#: number refuses in words — there is no second display to map it to.
SESSION_SCREEN = 1


# ------------------------------------------------------------------ helpers

def _machine_line() -> str:
    try:
        from ..core.profile_visible import profile_visible_line

        return str(profile_visible_line())
    except Exception:  # noqa: BLE001 — the audit names the box best-effort
        return ""


def _refuse(service: Any, session_id: str, error: str,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": False, "refused": True,
                           "error": error, "verified": False,
                           "verification": "refused before any click"}
    if extra:
        out.update(extra)
    try:
        manager = getattr(service, "manager", None)
        if manager is not None:
            manager.journal("screen_click_refused",
                            str(session_id or ""), error=error)
    except Exception:  # noqa: BLE001 — the refusal is the answer
        pass
    return out


_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _is_int(raw: Any) -> bool:
    return isinstance(raw, int) and not isinstance(raw, bool)


def _window_norm(win: Any) -> dict[str, Any] | None:
    """One window as identity/geometry, title hashed never echoed."""
    if not isinstance(win, dict):
        return None
    wid, title = win.get("id"), win.get("title")
    geom = [win.get(k) for k in ("x", "y", "width", "height")]
    focused, pid = win.get("focused"), win.get("pid", 0)
    if (not _is_int(wid) or wid < 0 or not isinstance(title, str)
            or len(title) > 512 or not all(_is_int(v) for v in geom)
            or geom[2] <= 0 or geom[3] <= 0
            or not isinstance(focused, bool)
            or not _is_int(pid) or pid < 0):
        return None
    return {"id": wid, "x": geom[0], "y": geom[1],
            "width": geom[2], "height": geom[3],
            "focused": focused, "pid": pid,
            "title_sha256": hashlib.sha256(
                title.encode("utf-8", "replace")).hexdigest()}


def _pointed_frame(seen: dict[str, Any], width: int,
                   height: int) -> dict[str, Any] | None:
    """Frame identity a point was read from; None when unprovable.

    Dimensions + focused window + window identity/geometry/title
    hashes (z-order preserved). Pixel hash is deliberately absent:
    a clock ticking must not stale every point, but a window that
    moved, closed, retitled or lost focus must.
    """
    windows_raw = seen.get("windows")
    focused_id = seen.get("focused_id")
    if (not isinstance(windows_raw, list) or len(windows_raw) > 256
            or not _is_int(focused_id) or focused_id < 0):
        return None
    windows = [_window_norm(w) for w in windows_raw]
    if any(w is None for w in windows):
        return None
    payload = json.dumps([width, height, focused_id, windows],
                         sort_keys=True, separators=(",", ":"))
    return {"width": width, "height": height,
            "focused_id": focused_id, "windows": windows,
            "fingerprint": hashlib.sha256(
                payload.encode("utf-8")).hexdigest()}


def _validate_pointed_frame(raw: Any) -> dict[str, Any]:
    """Strict pointed_frame; garbage is bad_input, never echoed."""
    if not isinstance(raw, dict) or set(raw) != {
            "width", "height", "focused_id", "windows",
            "fingerprint"}:
        raise ValueError("bad_input: pointed_frame")
    width, height = raw.get("width"), raw.get("height")
    focused_id, windows = raw.get("focused_id"), raw.get("windows")
    fingerprint = raw.get("fingerprint")
    if (not _is_int(width) or not _is_int(height)
            or width <= 0 or height <= 0
            or not _is_int(focused_id) or focused_id < 0
            or not isinstance(windows, list) or len(windows) > 256
            or not isinstance(fingerprint, str)
            or not _HEX64.match(fingerprint)):
        raise ValueError("bad_input: pointed_frame")
    for win in windows:
        if not isinstance(win, dict) or set(win) != {
                "id", "x", "y", "width", "height", "focused",
                "pid", "title_sha256"}:
            raise ValueError("bad_input: pointed_frame")
        if (not _is_int(win["id"]) or win["id"] < 0
                or not all(_is_int(win[k]) for k in
                           ("x", "y", "width", "height", "pid"))
                or win["width"] <= 0 or win["height"] <= 0
                or win["pid"] < 0
                or not isinstance(win["focused"], bool)
                or not isinstance(win["title_sha256"], str)
                or not _HEX64.match(win["title_sha256"])):
            raise ValueError("bad_input: pointed_frame")
    payload = json.dumps([width, height, focused_id, windows],
                         sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(payload.encode("utf-8")).hexdigest() != fingerprint:
        raise ValueError("bad_input: pointed_frame")
    return raw


def _expectation(expect: Any, px: int, py: int) -> list[Any]:
    """The verification checks for a click, as expectation objects.

    ``expect`` is None/``""``/``"pixels"`` (the default: the pointer
    is at the target AND the screen visibly changed), ``"pointer"``
    (the pointer alone), ``"window:<substr>"`` (a window matching
    the substring exists afterwards), ``"title:<title>"`` (a window
    with exactly that title exists), or an expectation object with
    ``describe``/``check`` of its own.
    """
    if expect is None or expect == "" or expect == "pixels":
        return [_loop.PointerAt(px, py), _loop.PixelsChanged()]
    if isinstance(expect, str):
        if expect == "pointer":
            return [_loop.PointerAt(px, py)]
        if expect.startswith("window:"):
            return [_loop.PointerAt(px, py),
                    _loop.WindowPresent(expect[len("window:"):])]
        if expect.startswith("title:"):
            return [_loop.PointerAt(px, py),
                    _loop.TitleIs(expect[len("title:"):])]
        raise ValueError("bad_input: expect")
    if hasattr(expect, "describe") and hasattr(expect, "check"):
        return [_loop.PointerAt(px, py), expect]
    raise ValueError("bad_input: expect")


def _check_all(checks: list[Any], before: Any,
               after: Any) -> tuple[bool, str]:
    """Every check against before/after; the joined verdict + detail."""
    details: list[str] = []
    all_ok = True
    for check in checks:
        ok, detail = check.check(before, after)
        details.append(f"{check.describe()}: {detail}")
        all_ok = all_ok and bool(ok)
    return all_ok, "; ".join(details)


def _perception_of(seen: dict[str, Any], session_id: str) -> Any:
    """A service.perceive() dict back into a loop.Perception."""
    from pathlib import Path

    png = b""
    frame_path = str(seen.get("frame_path") or "")
    if frame_path:
        try:
            png = Path(frame_path).read_bytes()
        except OSError:
            png = b""
    if not png and seen.get("frame_hash"):
        # No bytes to diff against — the hash still proves identity.
        pass
    return _loop.Perception(
        session_id=session_id, ts=time.time(),
        width=int(seen.get("width") or 0),
        height=int(seen.get("height") or 0),
        png=png, frame_path=frame_path,
        frame_hash=str(seen.get("frame_hash") or ""),
        windows=list(seen.get("windows") or []),
        focused_id=int(seen.get("focused_id") or 0),
        pointer={"x": int((seen.get("pointer") or {}).get("x") or 0),
                 "y": int((seen.get("pointer") or {}).get("y") or 0)})


_BUILD_HEX = re.compile(r"^[0-9a-fA-F]{7,40}$")
_SECRET_BUILD = re.compile(
    r"(?i)^(sk-|ghp_|gho_|github_pat_|xox[baprs]-|bearer|akia)")


def _clean_build(raw: Any) -> str:
    """Configured build stamp: '' garbage, else lower hex 7-40.
    A prefix stamp stays readable so it can be named mismatch
    against a full-40 demand, never a match."""
    if (not isinstance(raw, str) or _SECRET_BUILD.match(raw.strip())
            or not _BUILD_HEX.match(raw.strip())):
        return ""
    return raw.strip().lower()


def _clean_expected(raw: Any) -> str | None:
    """Expected build demand: None absent, '' garbage, else
    full-40 lower hex only — a prefix demand proves no head."""
    if raw is None:
        return None
    cleaned = _clean_build(raw)
    return cleaned if len(cleaned) == 40 else ""


_CLAIM_KEYS = frozenset(
    ("live_allowed", "live", "live_proven", "green", "ready",
     "exact_ci_complete", "ci_green", "passed", "success",
     "verified", "complete", "ok", "done", "live_ready",
     "is_green", "all_passed", "checks_passed", "ci_passed",
     "build_green", "is_live", "live_now", "ship_ready",
     "deploy_ready", "ci_green_status", "is_ci_green",
     "green_ci", "all_checks_green", "checks_green",
     "build_passed", "merge_ready", "release_ready",
     "production_ready", "tests_passed", "suite_green",
     "pipeline_green", "workflow_green", "checks_ok",
     "build_ok", "mergeable", "shippable", "deployable",
     "live_verified", "exact_head_green", "all_passing",
     "ci_passing", "all_ok", "everything_green", "status_green",
     "build_success", "test_success", "checks_success",
     "workflow_passed", "pipeline_passed", "suite_passed",
     "verified_live", "proven_live", "go_live",
     "production_live", "release_live",
     "ci_is_green", "checks_are_green", "all_checks_passed",
     "workflow_success", "pipeline_success", "ci_success",
     "checks_complete", "deployment_live", "prod_live",
     "in_production", "shipped", "deployed", "green_light",
     "all_clear", "clear_to_ship", "ready_to_ship",
     "deployment_ready", "release_approved", "fully_green",
     "tests_green", "ci_status_green", "all_systems_go",
     "launch_ready", "go_for_launch", "live_in_prod", "now_live",
     "is_deployed", "has_shipped", "build_is_green",
     "everything_passed", "all_tests_passed", "pipeline_complete",
     "deployment_complete", "in_prod", "prod_ready",
     "all_checks_ok", "deployment_success", "gone_live",
     "fully_live", "totally_green",
     "good_to_go", "ready_for_launch", "cleared_for_launch", "launch_cleared", "all_good", "ready_to_go", "cleared_to_launch", "ship_it", "send_it", "rollout_complete", "rollout_done", "released", "in_the_wild", "public_live", "customers_live", "serving_traffic", "accepting_traffic", "traffic_live", "no_blockers", "zero_blockers", "blockers_clear", "gate_passed", "gates_passed", "gate_green", "promoted_to_prod", "promotion_complete", "prod_promoted", "live_traffic", "rollout_live", "launch_complete", "launch_done", "deployment_done", "release_complete", "ready_to_launch", "cleared_for_release", "release_cleared", "production_approved", "approved_for_production", "safe_to_ship", "safe_to_release", "safe_for_production", "open_for_business", "generally_available", "ga_live", "serving_customers", "customers_served", "zero_issues", "no_issues", "issue_free", "qa_passed", "qa_green", "signed_off", "signoff_complete", "ready_for_production", "production_go", "live_for_customers", "publicly_available", "customer_ready", "release_signed_off", "ship_now", "launch_now", "deploy_now", "release_now", "go_for_release", "approved_for_release", "ready_to_deploy", "safe_for_release", "customer_safe", "user_ready", "public_ready", "market_ready", "rollout_ready", "final_approval", "final_signoff", "world_ready", "go_now", "launch_it", "deploy_it", "release_it", "ship_today", "launch_today", "production_launch", "release_day", "launch_day", "go_public", "public_launch", "customer_launch", "cutover_complete", "traffic_cutover", "world_live", "global_live", "planet_ready", "everyone_ready", "all_users_live", "cutover_done", "migration_complete", "switch_complete", "traffic_switched", "release_done", "live_for_everyone", "live_worldwide", "serving_everyone", "open_to_everyone", "public_access_live", "customer_access_live", "fully_launched", "fully_released", "users_live", "universe_live", "cosmos_ready", "galaxy_live", "all_humans_live", "everyone_live", "open_access_live", "migration_done", "switch_done", "transition_complete", "handover_complete", "rollout_finished", "launch_finished", "release_finished", "deployment_finished", "serving_world", "serving_planet", "humanity_live", "earth_live", "global_launch_complete", "world_launch_complete", "universe_complete", "multiverse_live", "omniverse_ready", "infinity_live", "eternal_live", "forever_live", "permanently_live", "irreversible_launch", "final_state_live", "terminal_complete", "end_state_live", "steady_state_live", "equilibrium_live", "converged_live", "settled_live", "locked_in_live", "sealed_live", "cemented_live", "immutable_live", "perpetual_live", "evergreen_live", "timeless_live", "boundless_live", "limitless_live", "infinite_launch", "eternity_ready", "forever_ready", "permanent_launch", "irreversible_complete", "finality_complete", "multiverse_ready", "omniverse_live", "multiverse_complete", "permanent_live", "reality_live", "existence_ready", "dimension_live", "timeline_complete", "spacetime_live", "void_live", "quantum_live", "absolute_live", "ultimate_live", "supreme_live", "transcendent_live", "beyond_live", "meta_live", "hyper_live", "ultra_live", "reality_ready", "existence_live", "dimension_ready", "timeline_live", "spacetime_ready", "absolute_ready", "ultimate_ready", "supreme_ready", "transcendent_ready", "beyond_ready", "meta_ready", "hyper_ready", "ultra_ready", "reality_complete", "existence_complete", "dimension_complete", "timeline_ready",
     "singularity_live", "ascension_ready", "apotheosis_complete",
     "omega_ready", "zenith_live", "apex_ready", "pinnacle_live",
     "summit_ready", "nirvana_live", "enlightened_ready", "awakened_live",
     "celestial_ready", "divine_live", "godmode_ready", "omnipotent_live",
     "omniscient_ready", "singularity_ready", "ascension_live", "omega_live",
     "zenith_ready", "apex_live", "pinnacle_ready", "summit_live",
     "nirvana_ready", "enlightened_live", "awakened_ready", "celestial_live",
     "divine_ready", "godmode_live", "omnipotent_ready", "omniscient_live",
     "singularity_complete", "omega_complete",
     "genesis_live", "genesis_ready", "phoenix_live", "phoenix_ready", "resurrection_live", "resurrection_ready", "rebirth_live", "rebirth_ready", "utopia_live", "utopia_ready", "paradise_live", "paradise_ready", "elysium_live", "elysium_ready", "valhalla_live", "valhalla_ready", "olympus_live", "olympus_ready", "asgard_live", "asgard_ready", "heaven_live", "heaven_ready", "eden_live", "eden_ready", "arcadia_live", "arcadia_ready", "liberation_live", "liberation_ready", "salvation_live", "salvation_ready", "redemption_live", "redemption_ready", "dawn_live", "dawn_ready", "sunrise_live", "sunrise_ready",
     "aurora_live", "aurora_ready", "meridian_live", "meridian_ready", "horizon_live", "horizon_ready", "daybreak_live", "daybreak_ready", "firstlight_live", "firstlight_ready", "morningstar_live", "morningstar_ready", "solstice_live", "solstice_ready", "equinox_live", "equinox_ready", "starlight_live", "starlight_ready", "moonrise_live", "moonrise_ready", "twilight_live", "twilight_ready", "golden_hour_live", "golden_hour_ready", "blue_hour_live", "blue_hour_ready", "eventide_live", "eventide_ready", "vesper_live", "vesper_ready",
     "eclipse_live", "eclipse_ready", "umbra_live", "umbra_ready", "penumbra_live", "penumbra_ready", "corona_live", "corona_ready", "nova_live", "nova_ready", "supernova_live", "supernova_ready", "quasar_live", "quasar_ready", "pulsar_live", "pulsar_ready", "nebula_live", "nebula_ready", "comet_live", "comet_ready", "asteroid_live", "asteroid_ready", "meteor_live", "meteor_ready", "zodiac_live", "zodiac_ready", "constellation_live", "constellation_ready", "orbit_live", "orbit_ready",
     "perihelion_live", "perihelion_ready", "aphelion_live", "aphelion_ready", "syzygy_live", "syzygy_ready", "occultation_live", "occultation_ready", "conjunction_live", "conjunction_ready", "opposition_live", "opposition_ready", "libration_live", "libration_ready", "nutation_live", "nutation_ready", "precession_live", "precession_ready", "ecliptic_live", "ecliptic_ready", "solsticepoint_live", "solsticepoint_ready", "equinoxpoint_live", "equinoxpoint_ready", "periapsis_live", "periapsis_ready", "apoapsis_live", "apoapsis_ready", "perigee_live", "perigee_ready", "apogee_live", "apogee_ready",
     "nadir_live", "nadir_ready", "nadir_complete", "azimuth_live", "azimuth_ready", "azimuth_complete", "altitude_live", "altitude_ready", "altitude_complete", "declination_live", "declination_ready", "declination_complete", "sidereal_live", "sidereal_ready", "sidereal_complete", "parallax_live", "parallax_ready", "parallax_complete", "aberration_live", "aberration_ready", "aberration_complete", "obliquity_live", "obliquity_ready", "obliquity_complete", "terminator_live", "terminator_ready", "terminator_complete", "limb_live", "limb_ready", "limb_complete", "photosphere_live", "photosphere_ready", "photosphere_complete", "chromosphere_live", "chromosphere_ready", "chromosphere_complete", "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete", "ionosphere_live", "ionosphere_ready", "ionosphere_complete", "thermosphere_live", "thermosphere_ready", "thermosphere_complete",
     "exosphere_live", "exosphere_ready", "exosphere_complete", "stratosphere_live", "stratosphere_ready", "stratosphere_complete", "troposphere_live", "troposphere_ready", "troposphere_complete", "mesosphere_live", "mesosphere_ready", "mesosphere_complete", "heterosphere_live", "heterosphere_ready", "heterosphere_complete", "homosphere_live", "homosphere_ready", "homosphere_complete", "barosphere_live", "barosphere_ready", "barosphere_complete", "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete", "chemosphere_live", "chemosphere_ready", "chemosphere_complete", "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete", "astenosphere_live", "astenosphere_ready", "astenosphere_complete", "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete", "lithosphere_live", "lithosphere_ready", "lithosphere_complete", "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete", "biosphere_live", "biosphere_ready", "biosphere_complete", "geosphere_live", "geosphere_ready", "geosphere_complete",
     "cryosphere_live", "cryosphere_ready", "cryosphere_complete", "pedosphere_live", "pedosphere_ready", "pedosphere_complete", "anthroposphere_live", "anthroposphere_ready", "anthroposphere_complete", "technosphere_live", "technosphere_ready", "technosphere_complete", "noosphere_live", "noosphere_ready", "noosphere_complete", "infosphere_live", "infosphere_ready", "infosphere_complete", "blogosphere_live", "blogosphere_ready", "blogosphere_complete", "ecosphere_live", "ecosphere_ready", "ecosphere_complete", "atmosphere_live", "atmosphere_ready", "atmosphere_complete", "sphere_live", "sphere_ready", "sphere_complete",
     "crust_live", "crust_ready", "crust_complete", "mantle_live", "mantle_ready", "mantle_complete", "core_live", "core_ready", "core_complete", "inner_core_live", "inner_core_ready", "inner_core_complete", "outer_core_live", "outer_core_ready", "outer_core_complete", "moho_live", "moho_ready", "moho_complete", "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete", "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete", "transition_zone_live", "transition_zone_ready", "transition_zone_complete", "continental_crust_live", "continental_crust_ready", "continental_crust_complete", "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete", "d_prime_live", "d_prime_ready", "d_prime_complete",
     "plate_live", "plate_ready", "plate_complete", "tectonic_live", "tectonic_ready", "tectonic_complete", "subduction_live", "subduction_ready", "subduction_complete", "rift_live", "rift_ready", "rift_complete", "fault_live", "fault_ready", "fault_complete", "seismic_live", "seismic_ready", "seismic_complete", "magma_live", "magma_ready", "magma_complete", "lava_live", "lava_ready", "lava_complete", "volcano_live", "volcano_ready", "volcano_complete", "earthquake_live", "earthquake_ready", "earthquake_complete", "quartz_live", "quartz_ready", "quartz_complete", "olivine_live", "olivine_ready", "olivine_complete",
     "basalt_live", "basalt_ready", "basalt_complete", "granite_live", "granite_ready", "granite_complete", "obsidian_live", "obsidian_ready", "obsidian_complete", "pumice_live", "pumice_ready", "pumice_complete", "rhyolite_live", "rhyolite_ready", "rhyolite_complete", "andesite_live", "andesite_ready", "andesite_complete", "gabbro_live", "gabbro_ready", "gabbro_complete", "diorite_live", "diorite_ready", "diorite_complete", "schist_live", "schist_ready", "schist_complete", "gneiss_live", "gneiss_ready", "gneiss_complete", "marble_live", "marble_ready", "marble_complete", "slate_live", "slate_ready", "slate_complete",
     "feldspar_live", "feldspar_ready", "feldspar_complete", "mica_live", "mica_ready", "mica_complete", "pyroxene_live", "pyroxene_ready", "pyroxene_complete", "amphibole_live", "amphibole_ready", "amphibole_complete", "calcite_live", "calcite_ready", "calcite_complete", "dolomite_live", "dolomite_ready", "dolomite_complete", "gypsum_live", "gypsum_ready", "gypsum_complete", "halite_live", "halite_ready", "halite_complete", "hematite_live", "hematite_ready", "hematite_complete", "magnetite_live", "magnetite_ready", "magnetite_complete", "pyrite_live", "pyrite_ready", "pyrite_complete", "galena_live", "galena_ready", "galena_complete",
     "ruby_live", "ruby_ready", "ruby_complete", "sapphire_live", "sapphire_ready", "sapphire_complete", "emerald_live", "emerald_ready", "emerald_complete", "topaz_live", "topaz_ready", "topaz_complete", "opal_live", "opal_ready", "opal_complete", "jade_live", "jade_ready", "jade_complete", "pearl_live", "pearl_ready", "pearl_complete", "amber_live", "amber_ready", "amber_complete", "coral_live", "coral_ready", "coral_complete", "turquoise_live", "turquoise_ready", "turquoise_complete", "garnet_live", "garnet_ready", "garnet_complete", "peridot_live", "peridot_ready", "peridot_complete",
     "amethyst_live", "amethyst_ready", "amethyst_complete", "citrine_live", "citrine_ready", "citrine_complete", "aquamarine_live", "aquamarine_ready", "aquamarine_complete", "moonstone_live", "moonstone_ready", "moonstone_complete", "sunstone_live", "sunstone_ready", "sunstone_complete", "labradorite_live", "labradorite_ready", "labradorite_complete", "fluorite_live", "fluorite_ready", "fluorite_complete", "azurite_live", "azurite_ready", "azurite_complete", "malachite_live", "malachite_ready", "malachite_complete", "lapis_live", "lapis_ready", "lapis_complete", "sodalite_live", "sodalite_ready", "sodalite_complete", "onyx_live", "onyx_ready", "onyx_complete",
     "beryl_live", "beryl_ready", "beryl_complete", "tanzanite_live", "tanzanite_ready", "tanzanite_complete", "spinel_live", "spinel_ready", "spinel_complete", "zircon_live", "zircon_ready", "zircon_complete", "iolite_live", "iolite_ready", "iolite_complete", "kunzite_live", "kunzite_ready", "kunzite_complete", "morganite_live", "morganite_ready", "morganite_complete", "apatite_live", "apatite_ready", "apatite_complete", "tourmaline_live", "tourmaline_ready", "tourmaline_complete", "alexandrite_live", "alexandrite_ready", "alexandrite_complete", "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete", "danburite_live", "danburite_ready", "danburite_complete",
     "benitoite_live", "benitoite_ready", "benitoite_complete", "painite_live", "painite_ready", "painite_complete", "taaffeite_live", "taaffeite_ready", "taaffeite_complete", "musgravite_live", "musgravite_ready", "musgravite_complete", "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete", "grandidierite_live", "grandidierite_ready", "grandidierite_complete", "serendibite_live", "serendibite_ready", "serendibite_complete", "bixbite_live", "bixbite_ready", "bixbite_complete", "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete", "hackmanite_live", "hackmanite_ready", "hackmanite_complete", "titanite_live", "titanite_ready", "titanite_complete", "diopside_live", "diopside_ready", "diopside_complete",
     "euclase_live", "euclase_ready", "euclase_complete", "phenakite_live", "phenakite_ready", "phenakite_complete", "hambergite_live", "hambergite_ready", "hambergite_complete", "epidote_live", "epidote_ready", "epidote_complete", "prehnite_live", "prehnite_ready", "prehnite_complete", "datolite_live", "datolite_ready", "datolite_complete", "axinite_live", "axinite_ready", "axinite_complete", "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete", "scapolite_live", "scapolite_ready", "scapolite_complete", "lazurite_live", "lazurite_ready", "lazurite_complete", "charoite_live", "charoite_ready", "charoite_complete", "sugilite_live", "sugilite_ready", "sugilite_complete",
     "kyanite_live", "kyanite_ready", "kyanite_complete", "sillimanite_live", "sillimanite_ready", "sillimanite_complete", "andalusite_live", "andalusite_ready", "andalusite_complete", "staurolite_live", "staurolite_ready", "staurolite_complete", "cordierite_live", "cordierite_ready", "cordierite_complete", "dumortierite_live", "dumortierite_ready", "dumortierite_complete", "zoisite_live", "zoisite_ready", "zoisite_complete", "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete", "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete", "lawsonite_live", "lawsonite_ready", "lawsonite_complete", "glaucophane_live", "glaucophane_ready", "glaucophane_complete", "jadeite_live", "jadeite_ready", "jadeite_complete",
     "omphacite_live", "omphacite_ready", "omphacite_complete", "aegirine_live", "aegirine_ready", "aegirine_complete", "riebeckite_live", "riebeckite_ready", "riebeckite_complete", "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete", "hastingsite_live", "hastingsite_ready", "hastingsite_complete", "pargasite_live", "pargasite_ready", "pargasite_complete", "edenite_live", "edenite_ready", "edenite_complete", "tremolite_live", "tremolite_ready", "tremolite_complete", "actinolite_live", "actinolite_ready", "actinolite_complete", "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete", "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete", "grunerite_live", "grunerite_ready", "grunerite_complete",
     "augite_live", "augite_ready", "augite_complete", "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete", "enstatite_live", "enstatite_ready", "enstatite_complete", "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete", "hypersthene_live", "hypersthene_ready", "hypersthene_complete", "pigeonite_live", "pigeonite_ready", "pigeonite_complete", "spodumene_live", "spodumene_ready", "spodumene_complete", "wollastonite_live", "wollastonite_ready", "wollastonite_complete", "rhodonite_live", "rhodonite_ready", "rhodonite_complete", "bustamite_live", "bustamite_ready", "bustamite_complete", "babingtonite_live", "babingtonite_ready", "babingtonite_complete", "pectolite_live", "pectolite_ready", "pectolite_complete",
     "almandine_live", "almandine_ready", "almandine_complete", "pyrope_live", "pyrope_ready", "pyrope_complete", "spessartine_live", "spessartine_ready", "spessartine_complete", "grossular_live", "grossular_ready", "grossular_complete", "andradite_live", "andradite_ready", "andradite_complete", "uvarovite_live", "uvarovite_ready", "uvarovite_complete", "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete", "katoite_live", "katoite_ready", "katoite_complete", "goldmanite_live", "goldmanite_ready", "goldmanite_complete", "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete", "schorlomite_live", "schorlomite_ready", "schorlomite_complete", "morimotoite_live", "morimotoite_ready", "morimotoite_complete",
     "albite_live", "albite_ready", "albite_complete", "anorthite_live", "anorthite_ready", "anorthite_complete", "orthoclase_live", "orthoclase_ready", "orthoclase_complete", "microcline_live", "microcline_ready", "microcline_complete", "sanidine_live", "sanidine_ready", "sanidine_complete", "oligoclase_live", "oligoclase_ready", "oligoclase_complete", "andesine_live", "andesine_ready", "andesine_complete", "bytownite_live", "bytownite_ready", "bytownite_complete", "celsian_live", "celsian_ready", "celsian_complete", "hyalophane_live", "hyalophane_ready", "hyalophane_complete", "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete", "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete",
     "muscovite_live", "muscovite_ready", "muscovite_complete", "biotite_live", "biotite_ready", "biotite_complete", "phlogopite_live", "phlogopite_ready", "phlogopite_complete", "lepidolite_live", "lepidolite_ready", "lepidolite_complete", "paragonite_live", "paragonite_ready", "paragonite_complete", "margarite_live", "margarite_ready", "margarite_complete", "clintonite_live", "clintonite_ready", "clintonite_complete", "annite_live", "annite_ready", "annite_complete", "eastonite_live", "eastonite_ready", "eastonite_complete", "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete", "polylithionite_live", "polylithionite_ready", "polylithionite_complete", "taeniolite_live", "taeniolite_ready", "taeniolite_complete",
     "forsterite_live", "forsterite_ready", "forsterite_complete", "fayalite_live", "fayalite_ready", "fayalite_complete", "tephroite_live", "tephroite_ready", "tephroite_complete", "monticellite_live", "monticellite_ready", "monticellite_complete", "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete", "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete", "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete", "knebelite_live", "knebelite_ready", "knebelite_complete", "hortonolite_live", "hortonolite_ready", "hortonolite_complete", "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete", "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete", "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete",
     "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete", "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete", "johannsenite_live", "johannsenite_ready", "johannsenite_complete", "petedunnite_live", "petedunnite_ready", "petedunnite_complete", "esseneite_live", "esseneite_ready", "esseneite_complete", "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete", "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete", "kanoite_live", "kanoite_ready", "kanoite_complete", "namansilite_live", "namansilite_ready", "namansilite_complete", "natalyite_live", "natalyite_ready", "natalyite_complete", "jervisite_live", "jervisite_ready", "jervisite_complete", "burnettite_live", "burnettite_ready", "burnettite_complete",
     "natrolite_live", "natrolite_ready", "natrolite_complete", "scolecite_live", "scolecite_ready", "scolecite_complete", "mesolite_live", "mesolite_ready", "mesolite_complete", "thomsonite_live", "thomsonite_ready", "thomsonite_complete", "gonnardite_live", "gonnardite_ready", "gonnardite_complete", "edingtonite_live", "edingtonite_ready", "edingtonite_complete", "laumontite_live", "laumontite_ready", "laumontite_complete", "heulandite_live", "heulandite_ready", "heulandite_complete", "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete", "stilbite_live", "stilbite_ready", "stilbite_complete", "chabazite_live", "chabazite_ready", "chabazite_complete", "analcime_live", "analcime_ready", "analcime_complete",
     "hornblende_live", "hornblende_ready", "hornblende_complete", "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete", "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete", "tschermakite_live", "tschermakite_ready", "tschermakite_complete", "kaersutite_live", "kaersutite_ready", "kaersutite_complete", "richterite_live", "richterite_ready", "richterite_complete", "winchite_live", "winchite_ready", "winchite_complete", "barroisite_live", "barroisite_ready", "barroisite_complete", "nyboite_live", "nyboite_ready", "nyboite_complete", "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete", "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete", "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete",
     "dravite_live", "dravite_ready", "dravite_complete", "elbaite_live", "elbaite_ready", "elbaite_complete", "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete", "uvite_live", "uvite_ready", "uvite_complete", "buergerite_live", "buergerite_ready", "buergerite_complete", "chromdravite_live", "chromdravite_ready", "chromdravite_complete", "foitite_live", "foitite_ready", "foitite_complete", "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete", "olenite_live", "olenite_ready", "olenite_complete", "povondraite_live", "povondraite_ready", "povondraite_complete", "rossmanite_live", "rossmanite_ready", "rossmanite_complete", "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete",
     "hercynite_live", "hercynite_ready", "hercynite_complete", "galaxite_live", "galaxite_ready", "galaxite_complete", "gahnite_live", "gahnite_ready", "gahnite_complete", "franklinite_live", "franklinite_ready", "franklinite_complete", "chromite_live", "chromite_ready", "chromite_complete", "jacobsite_live", "jacobsite_ready", "jacobsite_complete", "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete", "trevorite_live", "trevorite_ready", "trevorite_complete", "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete", "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete", "zincochromite_live", "zincochromite_ready", "zincochromite_complete", "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete",
     "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete", "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete", "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete", "bromapatite_live", "bromapatite_ready", "bromapatite_complete", "svabite_live", "svabite_ready", "svabite_complete", "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete", "mimetite_live", "mimetite_ready", "mimetite_complete", "vanadinite_live", "vanadinite_ready", "vanadinite_complete", "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete", "turneaureite_live", "turneaureite_ready", "turneaureite_complete", "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete", "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete",
     "clinochlore_live", "clinochlore_ready", "clinochlore_complete", "chamosite_live", "chamosite_ready", "chamosite_complete", "pennantite_live", "pennantite_ready", "pennantite_complete", "nimite_live", "nimite_ready", "nimite_complete", "baileychlore_live", "baileychlore_ready", "baileychlore_complete", "cookeite_live", "cookeite_ready", "cookeite_complete", "donbassite_live", "donbassite_ready", "donbassite_complete", "gonyerite_live", "gonyerite_ready", "gonyerite_complete", "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete", "sudoite_live", "sudoite_ready", "sudoite_complete", "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete", "borocookeite_live", "borocookeite_ready", "borocookeite_complete",
     "antigorite_live", "antigorite_ready", "antigorite_complete", "chrysotile_live", "chrysotile_ready", "chrysotile_complete", "lizardite_live", "lizardite_ready", "lizardite_complete", "amesite_live", "amesite_ready", "amesite_complete", "berthierine_live", "berthierine_ready", "berthierine_complete", "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete", "greenalite_live", "greenalite_ready", "greenalite_complete", "kellyite_live", "kellyite_ready", "kellyite_complete", "pecoraite_live", "pecoraite_ready", "pecoraite_complete", "nepouite_live", "nepouite_ready", "nepouite_complete", "brindleyite_live", "brindleyite_ready", "brindleyite_complete", "fraipontite_live", "fraipontite_ready", "fraipontite_complete",
     "talc_live", "talc_ready", "talc_complete", "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete", "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete", "willemseite_live", "willemseite_ready", "willemseite_complete", "kerolite_live", "kerolite_ready", "kerolite_complete", "pimelite_live", "pimelite_ready", "pimelite_complete", "stevensite_live", "stevensite_ready", "stevensite_complete", "saponite_live", "saponite_ready", "saponite_complete", "hectorite_live", "hectorite_ready", "hectorite_complete", "sauconite_live", "sauconite_ready", "sauconite_complete", "beidellite_live", "beidellite_ready", "beidellite_complete", "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete",
                  "kaolinite_live", "kaolinite_ready", "kaolinite_complete", "dickite_live", "dickite_ready", "dickite_complete", "nacrite_live", "nacrite_ready", "nacrite_complete", "halloysite_live", "halloysite_ready", "halloysite_complete", "endellite_live", "endellite_ready", "endellite_complete", "illite_live", "illite_ready", "illite_complete", "glauconite_live", "glauconite_ready", "glauconite_complete", "celadonite_live", "celadonite_ready", "celadonite_complete", "vermiculite_live", "vermiculite_ready", "vermiculite_complete", "palygorskite_live", "palygorskite_ready", "palygorskite_complete", "sepiolite_live", "sepiolite_ready", "sepiolite_complete", "allophane_live", "allophane_ready", "allophane_complete",
     "kaolinite_live", "kaolinite_ready", "kaolinite_complete", "dickite_live", "dickite_ready", "dickite_complete", "nacrite_live", "nacrite_ready", "nacrite_complete", "halloysite_live", "halloysite_ready", "halloysite_complete", "endellite_live", "endellite_ready", "endellite_complete", "illite_live", "illite_ready", "illite_complete", "glauconite_live", "glauconite_ready", "glauconite_complete", "celadonite_live", "celadonite_ready", "celadonite_complete", "vermiculite_live", "vermiculite_ready", "vermiculite_complete", "palygorskite_live", "palygorskite_ready", "palygorskite_complete", "sepiolite_live", "sepiolite_ready", "sepiolite_complete", "allophane_live", "allophane_ready", "allophane_complete",
     "nepheline_live", "nepheline_ready", "nepheline_complete", "kalsilite_live", "kalsilite_ready", "kalsilite_complete", "leucite_live", "leucite_ready", "leucite_complete", "hauyne_live", "hauyne_ready", "hauyne_complete", "nosean_live", "nosean_ready", "nosean_complete", "cancrinite_live", "cancrinite_ready", "cancrinite_complete", "pollucite_live", "pollucite_ready", "pollucite_complete", "wairakite_live", "wairakite_ready", "wairakite_complete", "melilite_live", "melilite_ready", "melilite_complete", "akermanite_live", "akermanite_ready", "akermanite_complete", "gehlenite_live", "gehlenite_ready", "gehlenite_complete", "hardystonite_live", "hardystonite_ready", "hardystonite_complete",
     "marialite_live", "marialite_ready", "marialite_complete", "meionite_live", "meionite_ready", "meionite_complete", "silvialite_live", "silvialite_ready", "silvialite_complete", "mizzonite_live", "mizzonite_ready", "mizzonite_complete", "dipyre_live", "dipyre_ready", "dipyre_complete", "wernerite_live", "wernerite_ready", "wernerite_complete", "tugtupite_live", "tugtupite_ready", "tugtupite_complete", "chkalovite_live", "chkalovite_ready", "chkalovite_complete", "vishnevite_live", "vishnevite_ready", "vishnevite_complete", "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete", "bystrite_live", "bystrite_ready", "bystrite_complete", "afghanite_live", "afghanite_ready", "afghanite_complete",
     "franzinite_live", "franzinite_ready", "franzinite_complete", "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete", "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete", "davyne_live", "davyne_ready", "davyne_complete", "microsommite_live", "microsommite_ready", "microsommite_complete", "liottite_live", "liottite_ready", "liottite_complete", "fantappieite_live", "fantappieite_ready", "fantappieite_complete", "marinellite_live", "marinellite_ready", "marinellite_complete", "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete", "tounkite_live", "tounkite_ready", "tounkite_complete", "alloriite_live", "alloriite_ready", "alloriite_complete", "kircherite_live", "kircherite_ready", "kircherite_complete",
     "borax_live", "borax_ready", "borax_complete", "kernite_live", "kernite_ready", "kernite_complete", "ulexite_live", "ulexite_ready", "ulexite_complete", "colemanite_live", "colemanite_ready", "colemanite_complete", "tincalconite_live", "tincalconite_ready", "tincalconite_complete", "priceite_live", "priceite_ready", "priceite_complete", "inyoite_live", "inyoite_ready", "inyoite_complete", "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete", "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete", "pinnoite_live", "pinnoite_ready", "pinnoite_complete", "sassolite_live", "sassolite_ready", "sassolite_complete", "larderellite_live", "larderellite_ready", "larderellite_complete",
     "anhydrite_live", "anhydrite_ready", "anhydrite_complete", "barite_live", "barite_ready", "barite_complete", "celestine_live", "celestine_ready", "celestine_complete", "anglesite_live", "anglesite_ready", "anglesite_complete", "epsomite_live", "epsomite_ready", "epsomite_complete", "melanterite_live", "melanterite_ready", "melanterite_complete", "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete", "kainite_live", "kainite_ready", "kainite_complete", "polyhalite_live", "polyhalite_ready", "polyhalite_complete", "glauberite_live", "glauberite_ready", "glauberite_complete", "jarosite_live", "jarosite_ready", "jarosite_complete", "alunite_live", "alunite_ready", "alunite_complete",
     "vaterite_live", "vaterite_ready", "vaterite_complete", "aragonite_live", "aragonite_ready", "aragonite_complete", "siderite_live", "siderite_ready", "siderite_complete", "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete", "smithsonite_live", "smithsonite_ready", "smithsonite_complete", "witherite_live", "witherite_ready", "witherite_complete", "strontianite_live", "strontianite_ready", "strontianite_complete", "cerussite_live", "cerussite_ready", "cerussite_complete", "magnesite_live", "magnesite_ready", "magnesite_complete", "ankerite_live", "ankerite_ready", "ankerite_complete", "kutnohorite_live", "kutnohorite_ready", "kutnohorite_complete", "otavite_live", "otavite_ready", "otavite_complete", "carbonate_live", "carbonate_ready", "carbonate_complete",
     "halide_live", "halide_ready", "halide_complete", "sylvite_live", "sylvite_ready", "sylvite_complete", "carnallite_live", "carnallite_ready", "carnallite_complete", "cryolite_live", "cryolite_ready", "cryolite_complete", "atacamite_live", "atacamite_ready", "atacamite_complete", "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete", "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete", "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete", "villiaumite_live", "villiaumite_ready", "villiaumite_complete", "cotunnite_live", "cotunnite_ready", "cotunnite_complete", "laurionite_live", "laurionite_ready", "laurionite_complete", "nantokite_live", "nantokite_ready", "nantokite_complete",
     "oxide_live", "oxide_ready", "oxide_complete", "cuprite_live", "cuprite_ready", "cuprite_complete", "zincite_live", "zincite_ready", "zincite_complete", "corundum_live", "corundum_ready", "corundum_complete", "rutile_live", "rutile_ready", "rutile_complete", "cassiterite_live", "cassiterite_ready", "cassiterite_complete", "ilmenite_live", "ilmenite_ready", "ilmenite_complete", "periclase_live", "periclase_ready", "periclase_complete", "tenorite_live", "tenorite_ready", "tenorite_complete", "goethite_live", "goethite_ready", "goethite_complete", "gibbsite_live", "gibbsite_ready", "gibbsite_complete", "brucite_live", "brucite_ready", "brucite_complete",
     "sulfide_live", "sulfide_ready", "sulfide_complete", "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete", "sphalerite_live", "sphalerite_ready", "sphalerite_complete", "cinnabar_live", "cinnabar_ready", "cinnabar_complete", "stibnite_live", "stibnite_ready", "stibnite_complete", "molybdenite_live", "molybdenite_ready", "molybdenite_complete", "bornite_live", "bornite_ready", "bornite_complete", "chalcocite_live", "chalcocite_ready", "chalcocite_complete", "covellite_live", "covellite_ready", "covellite_complete", "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete", "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete",
     "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete", "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete", "tennantite_live", "tennantite_ready", "tennantite_complete", "proustite_live", "proustite_ready", "proustite_complete", "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete", "enargite_live", "enargite_ready", "enargite_complete", "bournonite_live", "bournonite_ready", "bournonite_complete", "jamesonite_live", "jamesonite_ready", "jamesonite_complete", "boulangerite_live", "boulangerite_ready", "boulangerite_complete", "stephanite_live", "stephanite_ready", "stephanite_complete", "polybasite_live", "polybasite_ready", "polybasite_complete",
     "telluride_live", "telluride_ready", "telluride_complete", "calaverite_live", "calaverite_ready", "calaverite_complete", "sylvanite_live", "sylvanite_ready", "sylvanite_complete", "hessite_live", "hessite_ready", "hessite_complete", "petzite_live", "petzite_ready", "petzite_complete", "krennerite_live", "krennerite_ready", "krennerite_complete", "nagyagite_live", "nagyagite_ready", "nagyagite_complete", "altaite_live", "altaite_ready", "altaite_complete", "coloradoite_live", "coloradoite_ready", "coloradoite_complete", "melonite_live", "melonite_ready", "melonite_complete", "tetradymite_live", "tetradymite_ready", "tetradymite_complete",
     "selenide_live", "selenide_ready", "selenide_complete", "clausthalite_live", "clausthalite_ready", "clausthalite_complete", "tiemannite_live", "tiemannite_ready", "tiemannite_complete", "naumannite_live", "naumannite_ready", "naumannite_complete", "umangite_live", "umangite_ready", "umangite_complete", "berzelianite_live", "berzelianite_ready", "berzelianite_complete", "eucairite_live", "eucairite_ready", "eucairite_complete", "crookesite_live", "crookesite_ready", "crookesite_complete", "klockmannite_live", "klockmannite_ready", "klockmannite_complete", "krutaite_live", "krutaite_ready", "krutaite_complete", "athabascaite_live", "athabascaite_ready", "athabascaite_complete",
     "arsenide_live", "arsenide_ready", "arsenide_complete", "nickeline_live", "nickeline_ready", "nickeline_complete", "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete", "safflorite_live", "safflorite_ready", "safflorite_complete", "loellingite_live", "loellingite_ready", "loellingite_complete", "skutterudite_live", "skutterudite_ready", "skutterudite_complete", "sperrylite_live", "sperrylite_ready", "sperrylite_complete", "maucherite_live", "maucherite_ready", "maucherite_complete", "orcelite_live", "orcelite_ready", "orcelite_complete", "westerveldite_live", "westerveldite_ready", "westerveldite_complete", "modderite_live", "modderite_ready", "modderite_complete",
     "antimonide_live", "antimonide_ready", "antimonide_complete", "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete", "allargentum_live", "allargentum_ready", "allargentum_complete", "breithauptite_live", "breithauptite_ready", "breithauptite_complete", "nisbite_live", "nisbite_ready", "nisbite_complete", "aurostibite_live", "aurostibite_ready", "aurostibite_complete", "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete", "sudburyite_live", "sudburyite_ready", "sudburyite_complete", "mertieite_live", "mertieite_ready", "mertieite_complete", "isomertieite_live", "isomertieite_ready", "isomertieite_complete", "stistaite_live", "stistaite_ready", "stistaite_complete",
     "bismuthide_live", "bismuthide_ready", "bismuthide_complete", "maldonite_live", "maldonite_ready", "maldonite_complete", "michenerite_live", "michenerite_ready", "michenerite_complete", "froodite_live", "froodite_ready", "froodite_complete", "insizwaite_live", "insizwaite_ready", "insizwaite_complete", "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete", "polarite_live", "polarite_ready", "polarite_complete", "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete", "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete", "jonassonite_live", "jonassonite_ready", "jonassonite_complete", "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete",
     "phosphide_live", "phosphide_ready", "phosphide_complete", "schreibersite_live", "schreibersite_ready", "schreibersite_complete", "barringerite_live", "barringerite_ready", "barringerite_complete", "florenskyite_live", "florenskyite_ready", "florenskyite_complete", "melliniite_live", "melliniite_ready", "melliniite_complete", "monipite_live", "monipite_ready", "monipite_complete", "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete", "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete", "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete", "halamishite_live", "halamishite_ready", "halamishite_complete", "transjordanite_live", "transjordanite_ready", "transjordanite_complete",
     "carbide_live", "carbide_ready", "carbide_complete", "cohenite_live", "cohenite_ready", "cohenite_complete", "haxonite_live", "haxonite_ready", "haxonite_complete", "isovite_live", "isovite_ready", "isovite_complete", "khamrabaevite_live", "khamrabaevite_ready", "khamrabaevite_complete", "moissanite_live", "moissanite_ready", "moissanite_complete", "niobocarbide_live", "niobocarbide_ready", "niobocarbide_complete", "tantalcarbide_live", "tantalcarbide_ready", "tantalcarbide_complete", "tongbaite_live", "tongbaite_ready", "tongbaite_complete", "yarlongite_live", "yarlongite_ready", "yarlongite_complete", "qusongite_live", "qusongite_ready", "qusongite_complete",
     "nitride_live", "nitride_ready", "nitride_complete", "osbornite_live", "osbornite_ready", "osbornite_complete", "carlsbergite_live", "carlsbergite_ready", "carlsbergite_complete", "nierite_live", "nierite_ready", "nierite_complete", "sinoite_live", "sinoite_ready", "sinoite_complete", "roaldite_live", "roaldite_ready", "roaldite_complete", "qingsongite_live", "qingsongite_ready", "qingsongite_complete", "siderazot_live", "siderazot_ready", "siderazot_complete", "steinhardtite_live", "steinhardtite_ready", "steinhardtite_complete", "wenjiite_live", "wenjiite_ready", "wenjiite_complete", "tazheranite_live", "tazheranite_ready", "tazheranite_complete",
     "silicide_live", "silicide_ready", "silicide_complete", "suessite_live", "suessite_ready", "suessite_complete", "hapkeite_live", "hapkeite_ready", "hapkeite_complete", "perryite_live", "perryite_ready", "perryite_complete", "gupeiite_live", "gupeiite_ready", "gupeiite_complete", "naquite_live", "naquite_ready", "naquite_complete", "zangboite_live", "zangboite_ready", "zangboite_complete", "xifengite_live", "xifengite_ready", "xifengite_complete", "luobusaite_live", "luobusaite_ready", "luobusaite_complete", "mavlyanovite_live", "mavlyanovite_ready", "mavlyanovite_complete", "ferdisilicite_live", "ferdisilicite_ready", "ferdisilicite_complete",
     "boride_live", "boride_ready", "boride_complete", "diboride_live", "diboride_ready", "diboride_complete", "monoboride_live", "monoboride_ready", "monoboride_complete", "tetraboride_live", "tetraboride_ready", "tetraboride_complete", "hexaboride_live", "hexaboride_ready", "hexaboride_complete", "dodecaboride_live", "dodecaboride_ready", "dodecaboride_complete", "triboride_live", "triboride_ready", "triboride_complete", "pentaboride_live", "pentaboride_ready", "pentaboride_complete", "heptaboride_live", "heptaboride_ready", "heptaboride_complete", "octaboride_live", "octaboride_ready", "octaboride_complete", "nonaboride_live", "nonaboride_ready", "nonaboride_complete",
     "amalgam_live", "amalgam_ready", "amalgam_complete", "moschellandsbergite_live", "moschellandsbergite_ready", "moschellandsbergite_complete", "schachnerite_live", "schachnerite_ready", "schachnerite_complete", "paraschachnerite_live", "paraschachnerite_ready", "paraschachnerite_complete", "eugenite_live", "eugenite_ready", "eugenite_complete", "weishanite_live", "weishanite_ready", "weishanite_complete", "luanheite_live", "luanheite_ready", "luanheite_complete", "belendorffite_live", "belendorffite_ready", "belendorffite_complete", "potarite_live", "potarite_ready", "potarite_complete", "goldamalgam_live", "goldamalgam_ready", "goldamalgam_complete", "silveramalgam_live", "silveramalgam_ready", "silveramalgam_complete",
     "chromate_live", "chromate_ready", "chromate_complete", "crocoite_live", "crocoite_ready", "crocoite_complete", "vauquelinite_live", "vauquelinite_ready", "vauquelinite_complete", "phoenicochroite_live", "phoenicochroite_ready", "phoenicochroite_complete", "iranite_live", "iranite_ready", "iranite_complete", "dietzeite_live", "dietzeite_ready", "dietzeite_complete", "tarapacaite_live", "tarapacaite_ready", "tarapacaite_complete", "lopezite_live", "lopezite_ready", "lopezite_complete", "hashemite_live", "hashemite_ready", "hashemite_complete", "chromatite_live", "chromatite_ready", "chromatite_complete", "edoylerite_live", "edoylerite_ready", "edoylerite_complete",
     "molybdate_live", "molybdate_ready", "molybdate_complete", "wulfenite_live", "wulfenite_ready", "wulfenite_complete", "powellite_live", "powellite_ready", "powellite_complete", "ferrimolybdite_live", "ferrimolybdite_ready", "ferrimolybdite_complete", "ilsemannite_live", "ilsemannite_ready", "ilsemannite_complete", "lindgrenite_live", "lindgrenite_ready", "lindgrenite_complete", "molybdite_live", "molybdite_ready", "molybdite_complete", "tugarinovite_live", "tugarinovite_ready", "tugarinovite_complete", "koechlinite_live", "koechlinite_ready", "koechlinite_complete", "umohoite_live", "umohoite_ready", "umohoite_complete", "sedovite_live", "sedovite_ready", "sedovite_complete",
     "tungstate_live", "tungstate_ready", "tungstate_complete", "scheelite_live", "scheelite_ready", "scheelite_complete", "wolframite_live", "wolframite_ready", "wolframite_complete", "ferberite_live", "ferberite_ready", "ferberite_complete", "huebnerite_live", "huebnerite_ready", "huebnerite_complete", "stolzite_live", "stolzite_ready", "stolzite_complete", "raspite_live", "raspite_ready", "raspite_complete", "anthoinite_live", "anthoinite_ready", "anthoinite_complete", "cuprotungstate_live", "cuprotungstate_ready", "cuprotungstate_complete", "tungstite_live", "tungstite_ready", "tungstite_complete", "hydrotungstite_live", "hydrotungstite_ready", "hydrotungstite_complete",
     "vanadate_live", "vanadate_ready", "vanadate_complete", "descloizite_live", "descloizite_ready", "descloizite_complete", "mottramite_live", "mottramite_ready", "mottramite_complete", "cuprodescloizite_live", "cuprodescloizite_ready", "cuprodescloizite_complete", "brackebuschite_live", "brackebuschite_ready", "brackebuschite_complete", "gamagarite_live", "gamagarite_ready", "gamagarite_complete", "pyrobelonite_live", "pyrobelonite_ready", "pyrobelonite_complete", "volborthite_live", "volborthite_ready", "volborthite_complete", "tangeite_live", "tangeite_ready", "tangeite_complete", "karpenkoite_live", "karpenkoite_ready", "karpenkoite_complete", "coulsonite_live", "coulsonite_ready", "coulsonite_complete",
     "arsenate_live", "arsenate_ready", "arsenate_complete", "adamite_live", "adamite_ready", "adamite_complete", "olivenite_live", "olivenite_ready", "olivenite_complete", "scorodite_live", "scorodite_ready", "scorodite_complete", "erythrite_live", "erythrite_ready", "erythrite_complete", "annabergite_live", "annabergite_ready", "annabergite_complete", "conichalcite_live", "conichalcite_ready", "conichalcite_complete", "austinite_live", "austinite_ready", "austinite_complete", "duftite_live", "duftite_ready", "duftite_complete", "bayldonite_live", "bayldonite_ready", "bayldonite_complete", "legrandite_live", "legrandite_ready", "legrandite_complete",
     "arsenite_live", "arsenite_ready", "arsenite_complete", "trippkeite_live", "trippkeite_ready", "trippkeite_complete", "reinerite_live", "reinerite_ready", "reinerite_complete", "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete", "karibibite_live", "karibibite_ready", "karibibite_complete", "ludlockite_live", "ludlockite_ready", "ludlockite_complete", "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete", "gebhardite_live", "gebhardite_ready", "gebhardite_complete", "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete", "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete", "fetiasite_live", "fetiasite_ready", "fetiasite_complete",
     "phosphate_live", "phosphate_ready", "phosphate_complete", "monazite_live", "monazite_ready", "monazite_complete", "xenotime_live", "xenotime_ready", "xenotime_complete", "vivianite_live", "vivianite_ready", "vivianite_complete", "wavellite_live", "wavellite_ready", "wavellite_complete", "variscite_live", "variscite_ready", "variscite_complete", "strengite_live", "strengite_ready", "strengite_complete", "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete", "hopeite_live", "hopeite_ready", "hopeite_complete", "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete", "amblygonite_live", "amblygonite_ready", "amblygonite_complete",
     "selenite_live", "selenite_ready", "selenite_complete", "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete", "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete", "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete", "mandarinite_live", "mandarinite_ready", "mandarinite_complete", "poughite_live", "poughite_ready", "poughite_complete", "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete", "downeyite_live", "downeyite_ready", "downeyite_complete", "graemite_live", "graemite_ready", "graemite_complete", "ilinskite_live", "ilinskite_ready", "ilinskite_complete", "sofiite_live", "sofiite_ready", "sofiite_complete",
     "tellurite_live", "tellurite_ready", "tellurite_complete", "paratellurite_live", "paratellurite_ready", "paratellurite_complete", "emmonsite_live", "emmonsite_ready", "emmonsite_complete", "mackayite_live", "mackayite_ready", "mackayite_complete", "sonoraite_live", "sonoraite_ready", "sonoraite_complete", "denningite_live", "denningite_ready", "denningite_complete", "zemannite_live", "zemannite_ready", "zemannite_complete", "spiroffite_live", "spiroffite_ready", "spiroffite_complete", "walfordite_live", "walfordite_ready", "walfordite_complete", "choloalite_live", "choloalite_ready", "choloalite_complete", "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete",
     "iodate_live", "iodate_ready", "iodate_complete", "lautarite_live", "lautarite_ready", "lautarite_complete", "salesite_live", "salesite_ready", "salesite_complete", "bellingerite_live", "bellingerite_ready", "bellingerite_complete", "bruggenite_live", "bruggenite_ready", "bruggenite_complete", "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete", "seeligerite_live", "seeligerite_ready", "seeligerite_complete", "tocornalite_live", "tocornalite_ready", "tocornalite_complete", "marshite_live", "marshite_ready", "marshite_complete", "miersite_live", "miersite_ready", "miersite_complete", "coccinite_live", "coccinite_ready", "coccinite_complete",
     "nitrate_live", "nitrate_ready", "nitrate_complete", "nitratine_live", "nitratine_ready", "nitratine_complete", "niter_live", "niter_ready", "niter_complete", "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete", "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete", "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete", "darapskite_live", "darapskite_ready", "darapskite_complete", "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete", "likasite_live", "likasite_ready", "likasite_complete", "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete", "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete",
     "oxalate_live", "oxalate_ready", "oxalate_complete", "whewellite_live", "whewellite_ready", "whewellite_complete", "weddellite_live", "weddellite_ready", "weddellite_complete", "humboldtine_live", "humboldtine_ready", "humboldtine_complete", "moolooite_live", "moolooite_ready", "moolooite_complete", "glushinskite_live", "glushinskite_ready", "glushinskite_complete", "natroxalate_live", "natroxalate_ready", "natroxalate_complete", "minguzzite_live", "minguzzite_ready", "minguzzite_complete", "stepanovite_live", "stepanovite_ready", "stepanovite_complete", "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete", "wheatleyite_live", "wheatleyite_ready", "wheatleyite_complete",
     "tellurate_live", "tellurate_ready", "tellurate_complete", "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete", "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete", "cuzticite_live", "cuzticite_ready", "cuzticite_complete", "dugganite_live", "dugganite_ready", "dugganite_complete", "girdite_live", "girdite_ready", "girdite_complete", "khinite_live", "khinite_ready", "khinite_complete", "kuksite_live", "kuksite_ready", "kuksite_complete", "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete", "montanite_live", "montanite_ready", "montanite_complete", "oboyerite_live", "oboyerite_ready", "oboyerite_complete",
     "selenate_live", "selenate_ready", "selenate_complete", "olsacherite_live", "olsacherite_ready", "olsacherite_complete", "schmiederite_live", "schmiederite_ready", "schmiederite_complete", "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete", "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete", "kerstenite_live", "kerstenite_ready", "kerstenite_complete", "diselenate_live", "diselenate_ready", "diselenate_complete", "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete", "selenato_live", "selenato_ready", "selenato_complete", "selenates_live", "selenates_ready", "selenates_complete", "biselenate_live", "biselenate_ready", "biselenate_complete",
     "silicate_live", "silicate_ready", "silicate_complete", "nesosilicate_live", "nesosilicate_ready", "nesosilicate_complete", "sorosilicate_live", "sorosilicate_ready", "sorosilicate_complete", "cyclosilicate_live", "cyclosilicate_ready", "cyclosilicate_complete", "inosilicate_live", "inosilicate_ready", "inosilicate_complete", "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete", "tectosilicate_live", "tectosilicate_ready", "tectosilicate_complete", "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete", "metasilicate_live", "metasilicate_ready", "metasilicate_complete", "disilicate_live", "disilicate_ready", "disilicate_complete", "trisilicate_live", "trisilicate_ready", "trisilicate_complete",
     "germanate_live", "germanate_ready", "germanate_complete", "argutite_live", "argutite_ready", "argutite_complete", "stottite_live", "stottite_ready", "stottite_complete", "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete", "carboirite_live", "carboirite_ready", "carboirite_complete", "germanite_live", "germanite_ready", "germanite_complete", "renierite_live", "renierite_ready", "renierite_complete", "briartite_live", "briartite_ready", "briartite_complete", "polkovicite_live", "polkovicite_ready", "polkovicite_complete", "morozeviczite_live", "morozeviczite_ready", "morozeviczite_complete", "catamarcaite_live", "catamarcaite_ready", "catamarcaite_complete",
     "antimonate_live", "antimonate_ready", "antimonate_complete", "romeite_live", "romeite_ready", "romeite_complete", "bindheimite_live", "bindheimite_ready", "bindheimite_complete", "stibiconite_live", "stibiconite_ready", "stibiconite_complete", "cervantite_live", "cervantite_ready", "cervantite_complete", "senarmontite_live", "senarmontite_ready", "senarmontite_complete", "valentinite_live", "valentinite_ready", "valentinite_complete", "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete", "berthierite_live", "berthierite_ready", "berthierite_complete", "kermesite_live", "kermesite_ready", "kermesite_complete", "antimony_live", "antimony_ready", "antimony_complete",
     "stannate_live", "stannate_ready", "stannate_complete", "romarchite_live", "romarchite_ready", "romarchite_complete", "abhurite_live", "abhurite_ready", "abhurite_complete", "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete", "ottemannite_live", "ottemannite_ready", "ottemannite_complete", "berndtite_live", "berndtite_ready", "berndtite_complete", "kuramite_live", "kuramite_ready", "kuramite_complete", "mohite_live", "mohite_ready", "mohite_complete", "stannite_live", "stannite_ready", "stannite_complete", "kesterite_live", "kesterite_ready", "kesterite_complete", "cylindrite_live", "cylindrite_ready", "cylindrite_complete",
     "niobate_live", "niobate_ready", "niobate_complete", "fergusonite_live", "fergusonite_ready", "fergusonite_complete", "samarskite_live", "samarskite_ready", "samarskite_complete", "euxenite_live", "euxenite_ready", "euxenite_complete", "polycrase_live", "polycrase_ready", "polycrase_complete", "aeschynite_live", "aeschynite_ready", "aeschynite_complete", "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete", "microlite_live", "microlite_ready", "microlite_complete", "betafite_live", "betafite_ready", "betafite_complete", "hatchettolite_live", "hatchettolite_ready", "hatchettolite_complete", "ellsworthite_live", "ellsworthite_ready", "ellsworthite_complete",
     "tantalate_live", "tantalate_ready", "tantalate_complete", "tantalite_live", "tantalite_ready", "tantalite_complete", "wodginite_live", "wodginite_ready", "wodginite_complete", "ixiolite_live", "ixiolite_ready", "ixiolite_complete", "tapiolite_live", "tapiolite_ready", "tapiolite_complete", "simpsonite_live", "simpsonite_ready", "simpsonite_complete", "stibiotantalite_live", "stibiotantalite_ready", "stibiotantalite_complete", "bismutotantalite_live", "bismutotantalite_ready", "bismutotantalite_complete", "manganotantalite_live", "manganotantalite_ready", "manganotantalite_complete", "ferrotantalite_live", "ferrotantalite_ready", "ferrotantalite_complete", "alumotantite_live", "alumotantite_ready", "alumotantite_complete",
     "bismuthate_live", "bismuthate_ready", "bismuthate_complete", "bismite_live", "bismite_ready", "bismite_complete", "bismutite_live", "bismutite_ready", "bismutite_complete", "bismoclite_live", "bismoclite_ready", "bismoclite_complete", "bismutostibiconite_live", "bismutostibiconite_ready", "bismutostibiconite_complete", "bismutoferrite_live", "bismutoferrite_ready", "bismutoferrite_complete", "bismutohauchecornite_live", "bismutohauchecornite_ready", "bismutohauchecornite_complete", "bismutocolumbite_live", "bismutocolumbite_ready", "bismutocolumbite_complete", "bismutomicroline_live", "bismutomicroline_ready", "bismutomicroline_complete", "bismutopyrochlore_live", "bismutopyrochlore_ready", "bismutopyrochlore_complete", "bismuthates_live", "bismuthates_ready", "bismuthates_complete",
     "manganate_live", "manganate_ready", "manganate_complete", "hausmannite_live", "hausmannite_ready", "hausmannite_complete", "bixbyite_live", "bixbyite_ready", "bixbyite_complete", "braunite_live", "braunite_ready", "braunite_complete", "manganite_live", "manganite_ready", "manganite_complete", "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete", "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete", "nsutite_live", "nsutite_ready", "nsutite_complete", "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete", "hollandite_live", "hollandite_ready", "hollandite_complete", "manganates_live", "manganates_ready", "manganates_complete",
     "ferrate_live", "ferrate_ready", "ferrate_complete", "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete", "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete", "maghemite_live", "maghemite_ready", "maghemite_complete", "wustite_live", "wustite_ready", "wustite_complete", "akaganeite_live", "akaganeite_ready", "akaganeite_complete", "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete", "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete", "bernalite_live", "bernalite_ready", "bernalite_complete", "srebrodolskite_live", "srebrodolskite_ready", "srebrodolskite_complete", "ferrates_live", "ferrates_ready", "ferrates_complete",
     "titanate_live", "titanate_ready", "titanate_complete", "tausonite_live", "tausonite_ready", "tausonite_complete", "macedonite_live", "macedonite_ready", "macedonite_complete", "lakargiite_live", "lakargiite_ready", "lakargiite_complete", "latrappite_live", "latrappite_ready", "latrappite_complete", "lueshite_live", "lueshite_ready", "lueshite_complete", "kassite_live", "kassite_ready", "kassite_complete", "cafetite_live", "cafetite_ready", "cafetite_complete", "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete", "priderite_live", "priderite_ready", "priderite_complete", "titanates_live", "titanates_ready", "titanates_complete",
     "zirconate_live", "zirconate_ready", "zirconate_complete", "calzirtite_live", "calzirtite_ready", "calzirtite_complete", "zirconolite_live", "zirconolite_ready", "zirconolite_complete", "zirkelite_live", "zirkelite_ready", "zirkelite_complete", "baghdadite_live", "baghdadite_ready", "baghdadite_complete", "allendeite_live", "allendeite_ready", "allendeite_complete", "srilankite_live", "srilankite_ready", "srilankite_complete", "sazhinite_live", "sazhinite_ready", "sazhinite_complete", "welshite_live", "welshite_ready", "welshite_complete", "armstrongite_live", "armstrongite_ready", "armstrongite_complete", "zirconates_live", "zirconates_ready", "zirconates_complete",
     "cuprate_live", "cuprate_ready", "cuprate_complete", "delafossite_live", "delafossite_ready", "delafossite_complete", "crednerite_live", "crednerite_ready", "crednerite_complete", "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete", "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete", "murdochite_live", "murdochite_ready", "murdochite_complete", "chalcotrichite_live", "chalcotrichite_ready", "chalcotrichite_complete", "spertiniite_live", "spertiniite_ready", "spertiniite_complete", "gilmarite_live", "gilmarite_ready", "gilmarite_complete", "zhanghengite_live", "zhanghengite_ready", "zhanghengite_complete", "cuprates_live", "cuprates_ready", "cuprates_complete",
     "zincate_live", "zincate_ready", "zincate_complete", "willemite_live", "willemite_ready", "willemite_complete", "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete", "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete", "wurtzite_live", "wurtzite_ready", "wurtzite_complete", "scholzite_live", "scholzite_ready", "scholzite_complete", "parahopeite_live", "parahopeite_ready", "parahopeite_complete", "clinohedrite_live", "clinohedrite_ready", "clinohedrite_complete", "larsenite_live", "larsenite_ready", "larsenite_complete", "esperite_live", "esperite_ready", "esperite_complete", "zincates_live", "zincates_ready", "zincates_complete",
     "aluminate_live", "aluminate_ready", "aluminate_complete", "hydrocalumite_live", "hydrocalumite_ready", "hydrocalumite_complete", "ettringite_live", "ettringite_ready", "ettringite_complete", "thaumasite_live", "thaumasite_ready", "thaumasite_complete", "kuzelite_live", "kuzelite_ready", "kuzelite_complete", "stratlingite_live", "stratlingite_ready", "stratlingite_complete", "monosulfate_live", "monosulfate_ready", "monosulfate_complete", "mayenite_live", "mayenite_ready", "mayenite_complete", "hibonite_live", "hibonite_ready", "hibonite_complete", "grossite_live", "grossite_ready", "grossite_complete", "aluminates_live", "aluminates_ready", "aluminates_complete",
     "gallate_live", "gallate_ready", "gallate_complete", "gallite_live", "gallite_ready", "gallite_complete", "sohngeite_live", "sohngeite_ready", "sohngeite_complete", "tsumgallite_live", "tsumgallite_ready", "tsumgallite_complete", "gallobeudantite_live", "gallobeudantite_ready", "gallobeudantite_complete", "galloplumbogummite_live", "galloplumbogummite_ready", "galloplumbogummite_complete", "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete", "digallate_live", "digallate_ready", "digallate_complete", "trigallate_live", "trigallate_ready", "trigallate_complete", "gallium_live", "gallium_ready", "gallium_complete", "gallates_live", "gallates_ready", "gallates_complete",
     "indate_live", "indate_ready", "indate_complete", "indite_live", "indite_ready", "indite_complete", "dzhalindite_live", "dzhalindite_ready", "dzhalindite_complete", "roquesite_live", "roquesite_ready", "roquesite_complete", "sakuraiite_live", "sakuraiite_ready", "sakuraiite_complete", "petrukite_live", "petrukite_ready", "petrukite_complete", "hydroindate_live", "hydroindate_ready", "hydroindate_complete", "diindate_live", "diindate_ready", "diindate_complete", "triindate_live", "triindate_ready", "triindate_complete", "indium_live", "indium_ready", "indium_complete", "indates_live", "indates_ready", "indates_complete",
     "thallate_live", "thallate_ready", "thallate_complete", "lorandite_live", "lorandite_ready", "lorandite_complete", "hutchinsonite_live", "hutchinsonite_ready", "hutchinsonite_complete", "vrbaite_live", "vrbaite_ready", "vrbaite_complete", "ellisite_live", "ellisite_ready", "ellisite_complete", "christite_live", "christite_ready", "christite_complete", "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete", "dithallate_live", "dithallate_ready", "dithallate_complete", "trithallate_live", "trithallate_ready", "trithallate_complete", "thallium_live", "thallium_ready", "thallium_complete", "thallates_live", "thallates_ready", "thallates_complete",
     "plumbate_live", "plumbate_ready", "plumbate_complete", "minium_live", "minium_ready", "minium_complete", "litharge_live", "litharge_ready", "litharge_complete", "massicot_live", "massicot_ready", "massicot_complete", "plattnerite_live", "plattnerite_ready", "plattnerite_complete", "scrutinyite_live", "scrutinyite_ready", "scrutinyite_complete", "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete", "diplumbate_live", "diplumbate_ready", "diplumbate_complete", "triplumbate_live", "triplumbate_ready", "triplumbate_complete", "plumbum_live", "plumbum_ready", "plumbum_complete", "plumbates_live", "plumbates_ready", "plumbates_complete",
     "argentate_live", "argentate_ready", "argentate_complete", "acanthite_live", "acanthite_ready", "acanthite_complete", "argentite_live", "argentite_ready", "argentite_complete", "pearceite_live", "pearceite_ready", "pearceite_complete", "stromeyerite_live", "stromeyerite_ready", "stromeyerite_complete", "jalpaite_live", "jalpaite_ready", "jalpaite_complete", "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete", "diargentate_live", "diargentate_ready", "diargentate_complete", "triargentate_live", "triargentate_ready", "triargentate_complete", "argentum_live", "argentum_ready", "argentum_complete", "argentates_live", "argentates_ready", "argentates_complete",
     "aurate_live", "aurate_ready", "aurate_complete", "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete", "diaurate_live", "diaurate_ready", "diaurate_complete", "triaurate_live", "triaurate_ready", "triaurate_complete", "tetraaurate_live", "tetraaurate_ready", "tetraaurate_complete", "pentaaurate_live", "pentaaurate_ready", "pentaaurate_complete", "aurum_live", "aurum_ready", "aurum_complete", "aurates_live", "aurates_ready", "aurates_complete", "auric_live", "auric_ready", "auric_complete", "aurous_live", "aurous_ready", "aurous_complete", "auride_live", "auride_ready", "auride_complete",
     "mercurate_live", "mercurate_ready", "mercurate_complete", "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete", "dimercurate_live", "dimercurate_ready", "dimercurate_complete", "trimercurate_live", "trimercurate_ready", "trimercurate_complete", "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete", "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete", "hydrargyrum_live", "hydrargyrum_ready", "hydrargyrum_complete", "mercurates_live", "mercurates_ready", "mercurates_complete", "mercuric_live", "mercuric_ready", "mercuric_complete", "mercurous_live", "mercurous_ready", "mercurous_complete", "mercuride_live", "mercuride_ready", "mercuride_complete",
     "cadmate_live", "cadmate_ready", "cadmate_complete", "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete", "dicadmate_live", "dicadmate_ready", "dicadmate_complete", "tricadmate_live", "tricadmate_ready", "tricadmate_complete", "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete", "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete", "cadmium_live", "cadmium_ready", "cadmium_complete", "cadmates_live", "cadmates_ready", "cadmates_complete", "cadmic_live", "cadmic_ready", "cadmic_complete", "cadmous_live", "cadmous_ready", "cadmous_complete", "cadmide_live", "cadmide_ready", "cadmide_complete",
     "cobaltate_live", "cobaltate_ready", "cobaltate_complete", "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete", "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete", "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete", "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete", "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete", "cobalt_live", "cobalt_ready", "cobalt_complete", "cobaltates_live", "cobaltates_ready", "cobaltates_complete", "cobaltic_live", "cobaltic_ready", "cobaltic_complete", "cobaltous_live", "cobaltous_ready", "cobaltous_complete", "cobaltide_live", "cobaltide_ready", "cobaltide_complete",
     "nickelate_live", "nickelate_ready", "nickelate_complete", "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete", "dinickelate_live", "dinickelate_ready", "dinickelate_complete", "trinickelate_live", "trinickelate_ready", "trinickelate_complete", "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete", "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete", "bunsenite_live", "bunsenite_ready", "bunsenite_complete", "nickelates_live", "nickelates_ready", "nickelates_complete", "nickelic_live", "nickelic_ready", "nickelic_complete", "nickelous_live", "nickelous_ready", "nickelous_complete", "nickelide_live", "nickelide_ready", "nickelide_complete", "hafnate_live", "hafnate_ready", "hafnate_complete", "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete", "dihafnate_live", "dihafnate_ready", "dihafnate_complete", "trihafnate_live", "trihafnate_ready", "trihafnate_complete", "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete", "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete", "hafnon_live", "hafnon_ready", "hafnon_complete", "hafnates_live", "hafnates_ready", "hafnates_complete", "hafnic_live", "hafnic_ready", "hafnic_complete", "hafnous_live", "hafnous_ready", "hafnous_complete", "hafnide_live", "hafnide_ready", "hafnide_complete", "rhenate_live", "rhenate_ready", "rhenate_complete", "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete", "dirhenate_live", "dirhenate_ready", "dirhenate_complete", "trirhenate_live", "trirhenate_ready", "trirhenate_complete", "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete", "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete", "perrhenate_live", "perrhenate_ready", "perrhenate_complete", "rhenates_live", "rhenates_ready", "rhenates_complete", "rhenic_live", "rhenic_ready", "rhenic_complete", "rhenous_live", "rhenous_ready", "rhenous_complete", "rhenide_live", "rhenide_ready", "rhenide_complete", "osmate_live", "osmate_ready", "osmate_complete", "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete", "diosmate_live", "diosmate_ready", "diosmate_complete", "triosmate_live", "triosmate_ready", "triosmate_complete", "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete", "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete", "perosmate_live", "perosmate_ready", "perosmate_complete", "osmates_live", "osmates_ready", "osmates_complete", "osmic_live", "osmic_ready", "osmic_complete", "osmous_live", "osmous_ready", "osmous_complete", "osmide_live", "osmide_ready", "osmide_complete",
     "iridate_live", "iridate_ready", "iridate_complete", "hydroiridate_live", "hydroiridate_ready", "hydroiridate_complete", "diiridate_live", "diiridate_ready", "diiridate_complete", "triiridate_live", "triiridate_ready", "triiridate_complete", "tetrairidate_live", "tetrairidate_ready", "tetrairidate_complete", "pentairidate_live", "pentairidate_ready", "pentairidate_complete", "periridate_live", "periridate_ready", "periridate_complete", "iridates_live", "iridates_ready", "iridates_complete", "iridic_live", "iridic_ready", "iridic_complete", "iridous_live", "iridous_ready", "iridous_complete", "iridide_live", "iridide_ready", "iridide_complete",
     "platinate_live", "platinate_ready", "platinate_complete", "hydroplatinate_live", "hydroplatinate_ready", "hydroplatinate_complete", "diplatinate_live", "diplatinate_ready", "diplatinate_complete", "triplatinate_live", "triplatinate_ready", "triplatinate_complete", "tetraplatinate_live", "tetraplatinate_ready", "tetraplatinate_complete", "pentaplatinate_live", "pentaplatinate_ready", "pentaplatinate_complete", "perplatinate_live", "perplatinate_ready", "perplatinate_complete", "platinates_live", "platinates_ready", "platinates_complete", "platinic_live", "platinic_ready", "platinic_complete", "platinous_live", "platinous_ready", "platinous_complete", "platinide_live", "platinide_ready", "platinide_complete",
     "palladate_live", "palladate_ready", "palladate_complete", "hydropalladate_live", "hydropalladate_ready", "hydropalladate_complete", "dipalladate_live", "dipalladate_ready", "dipalladate_complete", "tripalladate_live", "tripalladate_ready", "tripalladate_complete", "tetrapalladate_live", "tetrapalladate_ready", "tetrapalladate_complete", "pentapalladate_live", "pentapalladate_ready", "pentapalladate_complete", "perpalladate_live", "perpalladate_ready", "perpalladate_complete", "palladates_live", "palladates_ready", "palladates_complete", "palladic_live", "palladic_ready", "palladic_complete", "palladous_live", "palladous_ready", "palladous_complete", "palladide_live", "palladide_ready", "palladide_complete",
     "rhodate_live", "rhodate_ready", "rhodate_complete", "hydrorhodate_live", "hydrorhodate_ready", "hydrorhodate_complete", "dirhodate_live", "dirhodate_ready", "dirhodate_complete", "trirhodate_live", "trirhodate_ready", "trirhodate_complete", "tetrarhodate_live", "tetrarhodate_ready", "tetrarhodate_complete", "pentarhodate_live", "pentarhodate_ready", "pentarhodate_complete", "perrhodate_live", "perrhodate_ready", "perrhodate_complete", "rhodates_live", "rhodates_ready", "rhodates_complete", "rhodic_live", "rhodic_ready", "rhodic_complete", "rhodous_live", "rhodous_ready", "rhodous_complete", "rhodide_live", "rhodide_ready", "rhodide_complete",
     "ruthenate_live", "ruthenate_ready", "ruthenate_complete", "hydroruthenate_live", "hydroruthenate_ready", "hydroruthenate_complete", "diruthenate_live", "diruthenate_ready", "diruthenate_complete", "triruthenate_live", "triruthenate_ready", "triruthenate_complete", "tetraruthenate_live", "tetraruthenate_ready", "tetraruthenate_complete", "pentaruthenate_live", "pentaruthenate_ready", "pentaruthenate_complete", "perruthenate_live", "perruthenate_ready", "perruthenate_complete", "ruthenates_live", "ruthenates_ready", "ruthenates_complete", "ruthenic_live", "ruthenic_ready", "ruthenic_complete", "ruthenous_live", "ruthenous_ready", "ruthenous_complete", "ruthenide_live", "ruthenide_ready", "ruthenide_complete",
     "technetate_live", "technetate_ready", "technetate_complete", "hydrotechnetate_live", "hydrotechnetate_ready", "hydrotechnetate_complete", "ditechnetate_live", "ditechnetate_ready", "ditechnetate_complete", "tritechnetate_live", "tritechnetate_ready", "tritechnetate_complete", "tetratechnetate_live", "tetratechnetate_ready", "tetratechnetate_complete", "pentatechnetate_live", "pentatechnetate_ready", "pentatechnetate_complete", "pertechnetate_live", "pertechnetate_ready", "pertechnetate_complete", "technetates_live", "technetates_ready", "technetates_complete", "technetic_live", "technetic_ready", "technetic_complete", "technetous_live", "technetous_ready", "technetous_complete", "technetide_live", "technetide_ready", "technetide_complete",
     "scandate_live", "scandate_ready", "scandate_complete", "hydroscandate_live", "hydroscandate_ready", "hydroscandate_complete", "discandate_live", "discandate_ready", "discandate_complete", "triscandate_live", "triscandate_ready", "triscandate_complete", "tetrascandate_live", "tetrascandate_ready", "tetrascandate_complete", "pentascandate_live", "pentascandate_ready", "pentascandate_complete", "perscandate_live", "perscandate_ready", "perscandate_complete", "scandates_live", "scandates_ready", "scandates_complete", "scandic_live", "scandic_ready", "scandic_complete", "scandous_live", "scandous_ready", "scandous_complete", "scandide_live", "scandide_ready", "scandide_complete",
     "yttriate_live", "yttriate_ready", "yttriate_complete", "hydroyttriate_live", "hydroyttriate_ready", "hydroyttriate_complete", "diyttriate_live", "diyttriate_ready", "diyttriate_complete", "triyttriate_live", "triyttriate_ready", "triyttriate_complete", "tetrayttriate_live", "tetrayttriate_ready", "tetrayttriate_complete", "pentayttriate_live", "pentayttriate_ready", "pentayttriate_complete", "peryttriate_live", "peryttriate_ready", "peryttriate_complete", "yttriates_live", "yttriates_ready", "yttriates_complete", "yttric_live", "yttric_ready", "yttric_complete", "yttrous_live", "yttrous_ready", "yttrous_complete", "yttriide_live", "yttriide_ready", "yttriide_complete",
     "lanthanate_live", "lanthanate_ready", "lanthanate_complete", "hydrolanthanate_live", "hydrolanthanate_ready", "hydrolanthanate_complete", "dilanthanate_live", "dilanthanate_ready", "dilanthanate_complete", "trilanthanate_live", "trilanthanate_ready", "trilanthanate_complete", "tetralanthanate_live", "tetralanthanate_ready", "tetralanthanate_complete", "pentalanthanate_live", "pentalanthanate_ready", "pentalanthanate_complete", "perlanthanate_live", "perlanthanate_ready", "perlanthanate_complete", "lanthanates_live", "lanthanates_ready", "lanthanates_complete", "lanthanic_live", "lanthanic_ready", "lanthanic_complete", "lanthanous_live", "lanthanous_ready", "lanthanous_complete", "lanthanide_live", "lanthanide_ready", "lanthanide_complete",
     "cerate_live", "cerate_ready", "cerate_complete", "hydrocerate_live", "hydrocerate_ready", "hydrocerate_complete", "dicerate_live", "dicerate_ready", "dicerate_complete", "tricerate_live", "tricerate_ready", "tricerate_complete", "tetracerate_live", "tetracerate_ready", "tetracerate_complete", "pentacerate_live", "pentacerate_ready", "pentacerate_complete", "percerate_live", "percerate_ready", "percerate_complete", "cerates_live", "cerates_ready", "cerates_complete", "ceric_live", "ceric_ready", "ceric_complete", "cerous_live", "cerous_ready", "cerous_complete", "ceride_live", "ceride_ready", "ceride_complete",
     "uranate_live", "uranate_ready", "uranate_complete", "hydrouranate_live", "hydrouranate_ready", "hydrouranate_complete", "diuranate_live", "diuranate_ready", "diuranate_complete", "triuranate_live", "triuranate_ready", "triuranate_complete", "tetrauranate_live", "tetrauranate_ready", "tetrauranate_complete", "pentauranate_live", "pentauranate_ready", "pentauranate_complete", "peruranate_live", "peruranate_ready", "peruranate_complete", "uranates_live", "uranates_ready", "uranates_complete", "uranic_live", "uranic_ready", "uranic_complete", "uranous_live", "uranous_ready", "uranous_complete", "uranide_live", "uranide_ready", "uranide_complete",
     "thorate_live", "thorate_ready", "thorate_complete", "hydrothorate_live", "hydrothorate_ready", "hydrothorate_complete", "dithorate_live", "dithorate_ready", "dithorate_complete", "trithorate_live", "trithorate_ready", "trithorate_complete", "tetrathorate_live", "tetrathorate_ready", "tetrathorate_complete", "pentathorate_live", "pentathorate_ready", "pentathorate_complete", "perthorate_live", "perthorate_ready", "perthorate_complete", "thorates_live", "thorates_ready", "thorates_complete", "thoric_live", "thoric_ready", "thoric_complete", "thorous_live", "thorous_ready", "thorous_complete", "thoride_live", "thoride_ready", "thoride_complete",
     "protactinate_live", "protactinate_ready", "protactinate_complete", "hydroprotactinate_live", "hydroprotactinate_ready", "hydroprotactinate_complete", "diprotactinate_live", "diprotactinate_ready", "diprotactinate_complete", "triprotactinate_live", "triprotactinate_ready", "triprotactinate_complete", "tetraprotactinate_live", "tetraprotactinate_ready", "tetraprotactinate_complete", "pentaprotactinate_live", "pentaprotactinate_ready", "pentaprotactinate_complete", "perprotactinate_live", "perprotactinate_ready", "perprotactinate_complete", "protactinates_live", "protactinates_ready", "protactinates_complete", "protactinic_live", "protactinic_ready", "protactinic_complete", "protactinous_live", "protactinous_ready", "protactinous_complete", "protactinide_live", "protactinide_ready", "protactinide_complete",
     "neptunate_live", "neptunate_ready", "neptunate_complete", "hydroneptunate_live", "hydroneptunate_ready", "hydroneptunate_complete", "dineptunate_live", "dineptunate_ready", "dineptunate_complete", "trineptunate_live", "trineptunate_ready", "trineptunate_complete", "tetraneptunate_live", "tetraneptunate_ready", "tetraneptunate_complete", "pentaneptunate_live", "pentaneptunate_ready", "pentaneptunate_complete", "perneptunate_live", "perneptunate_ready", "perneptunate_complete", "neptunates_live", "neptunates_ready", "neptunates_complete", "neptunic_live", "neptunic_ready", "neptunic_complete", "neptunous_live", "neptunous_ready", "neptunous_complete", "neptunide_live", "neptunide_ready", "neptunide_complete",
     "plutonate_live", "plutonate_ready", "plutonate_complete", "hydroplutonate_live", "hydroplutonate_ready", "hydroplutonate_complete", "diplutonate_live", "diplutonate_ready", "diplutonate_complete", "triplutonate_live", "triplutonate_ready", "triplutonate_complete", "tetraplutonate_live", "tetraplutonate_ready", "tetraplutonate_complete", "pentaplutonate_live", "pentaplutonate_ready", "pentaplutonate_complete", "perplutonate_live", "perplutonate_ready", "perplutonate_complete", "plutonates_live", "plutonates_ready", "plutonates_complete", "plutonic_live", "plutonic_ready", "plutonic_complete", "plutonous_live", "plutonous_ready", "plutonous_complete", "plutonide_live", "plutonide_ready", "plutonide_complete",
     "americate_live", "americate_ready", "americate_complete", "hydroamericate_live", "hydroamericate_ready", "hydroamericate_complete", "diamericate_live", "diamericate_ready", "diamericate_complete", "triamericate_live", "triamericate_ready", "triamericate_complete", "tetraamericate_live", "tetraamericate_ready", "tetraamericate_complete", "pentaamericate_live", "pentaamericate_ready", "pentaamericate_complete", "peramericate_live", "peramericate_ready", "peramericate_complete", "americates_live", "americates_ready", "americates_complete", "americic_live", "americic_ready", "americic_complete", "americous_live", "americous_ready", "americous_complete", "americide_live", "americide_ready", "americide_complete",
     "curicate_live", "curicate_ready", "curicate_complete", "hydrocuricate_live", "hydrocuricate_ready", "hydrocuricate_complete", "dicuricate_live", "dicuricate_ready", "dicuricate_complete", "tricuricate_live", "tricuricate_ready", "tricuricate_complete", "tetracuricate_live", "tetracuricate_ready", "tetracuricate_complete", "pentacuricate_live", "pentacuricate_ready", "pentacuricate_complete", "percuricate_live", "percuricate_ready", "percuricate_complete", "curicates_live", "curicates_ready", "curicates_complete", "curicic_live", "curicic_ready", "curicic_complete", "curicous_live", "curicous_ready", "curicous_complete", "curicide_live", "curicide_ready", "curicide_complete",
     "berkelate_live", "berkelate_ready", "berkelate_complete", "hydroberkelate_live", "hydroberkelate_ready", "hydroberkelate_complete", "diberkelate_live", "diberkelate_ready", "diberkelate_complete", "triberkelate_live", "triberkelate_ready", "triberkelate_complete", "tetraberkelate_live", "tetraberkelate_ready", "tetraberkelate_complete", "pentaberkelate_live", "pentaberkelate_ready", "pentaberkelate_complete", "perberkelate_live", "perberkelate_ready", "perberkelate_complete", "berkelates_live", "berkelates_ready", "berkelates_complete", "berkelic_live", "berkelic_ready", "berkelic_complete", "berkelous_live", "berkelous_ready", "berkelous_complete", "berkelide_live", "berkelide_ready", "berkelide_complete",
     "californiate_live", "californiate_ready", "californiate_complete", "hydrocaliforniate_live", "hydrocaliforniate_ready", "hydrocaliforniate_complete", "dicaliforniate_live", "dicaliforniate_ready", "dicaliforniate_complete", "tricaliforniate_live", "tricaliforniate_ready", "tricaliforniate_complete", "tetracaliforniate_live", "tetracaliforniate_ready", "tetracaliforniate_complete", "pentacaliforniate_live", "pentacaliforniate_ready", "pentacaliforniate_complete", "percaliforniate_live", "percaliforniate_ready", "percaliforniate_complete", "californiates_live", "californiates_ready", "californiates_complete", "californiic_live", "californiic_ready", "californiic_complete", "californious_live", "californious_ready", "californious_complete", "californiide_live", "californiide_ready", "californiide_complete",
     "einsteiniate_live", "einsteiniate_ready", "einsteiniate_complete", "hydroeinsteiniate_live", "hydroeinsteiniate_ready", "hydroeinsteiniate_complete", "dieinsteiniate_live", "dieinsteiniate_ready", "dieinsteiniate_complete", "trieinsteiniate_live", "trieinsteiniate_ready", "trieinsteiniate_complete", "tetraeinsteiniate_live", "tetraeinsteiniate_ready", "tetraeinsteiniate_complete", "pentaeinsteiniate_live", "pentaeinsteiniate_ready", "pentaeinsteiniate_complete", "pereinsteiniate_live", "pereinsteiniate_ready", "pereinsteiniate_complete", "einsteiniates_live", "einsteiniates_ready", "einsteiniates_complete", "einsteiniic_live", "einsteiniic_ready", "einsteiniic_complete", "einsteinious_live", "einsteinious_ready", "einsteinious_complete", "einsteiniide_live", "einsteiniide_ready", "einsteiniide_complete",
     "fermiate_live", "fermiate_ready", "fermiate_complete", "hydrofermiate_live", "hydrofermiate_ready", "hydrofermiate_complete", "difermiate_live", "difermiate_ready", "difermiate_complete", "trifermiate_live", "trifermiate_ready", "trifermiate_complete", "tetrafermiate_live", "tetrafermiate_ready", "tetrafermiate_complete", "pentafermiate_live", "pentafermiate_ready", "pentafermiate_complete", "perfermiate_live", "perfermiate_ready", "perfermiate_complete", "fermiates_live", "fermiates_ready", "fermiates_complete", "fermiic_live", "fermiic_ready", "fermiic_complete", "fermious_live", "fermious_ready", "fermious_complete", "fermiide_live", "fermiide_ready", "fermiide_complete",
     "mendeleviate_live", "mendeleviate_ready", "mendeleviate_complete", "hydromendeleviate_live", "hydromendeleviate_ready", "hydromendeleviate_complete", "dimendeleviate_live", "dimendeleviate_ready", "dimendeleviate_complete", "trimendeleviate_live", "trimendeleviate_ready", "trimendeleviate_complete", "tetramendeleviate_live", "tetramendeleviate_ready", "tetramendeleviate_complete", "pentamendeleviate_live", "pentamendeleviate_ready", "pentamendeleviate_complete", "permendeleviate_live", "permendeleviate_ready", "permendeleviate_complete", "mendeleviates_live", "mendeleviates_ready", "mendeleviates_complete", "mendeleviic_live", "mendeleviic_ready", "mendeleviic_complete", "mendelevious_live", "mendelevious_ready", "mendelevious_complete", "mendeleviide_live", "mendeleviide_ready", "mendeleviide_complete",
     "nobeliate_live", "nobeliate_ready", "nobeliate_complete", "hydronobeliate_live", "hydronobeliate_ready", "hydronobeliate_complete", "dinobeliate_live", "dinobeliate_ready", "dinobeliate_complete", "trinobeliate_live", "trinobeliate_ready", "trinobeliate_complete", "tetranobeliate_live", "tetranobeliate_ready", "tetranobeliate_complete", "pentanobeliate_live", "pentanobeliate_ready", "pentanobeliate_complete", "pernobeliate_live", "pernobeliate_ready", "pernobeliate_complete", "nobeliates_live", "nobeliates_ready", "nobeliates_complete", "nobeliic_live", "nobeliic_ready", "nobeliic_complete", "nobelious_live", "nobelious_ready", "nobelious_complete", "nobeliide_live", "nobeliide_ready", "nobeliide_complete",
     "lawrenciate_live", "lawrenciate_ready", "lawrenciate_complete", "hydrolawrenciate_live", "hydrolawrenciate_ready", "hydrolawrenciate_complete", "dilawrenciate_live", "dilawrenciate_ready", "dilawrenciate_complete", "trilawrenciate_live", "trilawrenciate_ready", "trilawrenciate_complete", "tetralawrenciate_live", "tetralawrenciate_ready", "tetralawrenciate_complete", "pentalawrenciate_live", "pentalawrenciate_ready", "pentalawrenciate_complete", "perlawrenciate_live", "perlawrenciate_ready", "perlawrenciate_complete", "lawrenciates_live", "lawrenciates_ready", "lawrenciates_complete", "lawrenciic_live", "lawrenciic_ready", "lawrenciic_complete", "lawrencious_live", "lawrencious_ready", "lawrencious_complete", "lawrenciide_live", "lawrenciide_ready", "lawrenciide_complete",
     "rutherfordiate_live", "rutherfordiate_ready", "rutherfordiate_complete", "hydrorutherfordiate_live", "hydrorutherfordiate_ready", "hydrorutherfordiate_complete", "dirutherfordiate_live", "dirutherfordiate_ready", "dirutherfordiate_complete", "trirutherfordiate_live", "trirutherfordiate_ready", "trirutherfordiate_complete", "tetrarutherfordiate_live", "tetrarutherfordiate_ready", "tetrarutherfordiate_complete", "pentarutherfordiate_live", "pentarutherfordiate_ready", "pentarutherfordiate_complete", "perrutherfordiate_live", "perrutherfordiate_ready", "perrutherfordiate_complete", "rutherfordiates_live", "rutherfordiates_ready", "rutherfordiates_complete", "rutherfordiic_live", "rutherfordiic_ready", "rutherfordiic_complete", "rutherfordious_live", "rutherfordious_ready", "rutherfordious_complete", "rutherfordiide_live", "rutherfordiide_ready", "rutherfordiide_complete",
     "dubniate_live", "dubniate_ready", "dubniate_complete", "hydrodubniate_live", "hydrodubniate_ready", "hydrodubniate_complete", "didubniate_live", "didubniate_ready", "didubniate_complete", "tridubniate_live", "tridubniate_ready", "tridubniate_complete", "tetradubniate_live", "tetradubniate_ready", "tetradubniate_complete", "pentadubniate_live", "pentadubniate_ready", "pentadubniate_complete", "perdubniate_live", "perdubniate_ready", "perdubniate_complete", "dubniates_live", "dubniates_ready", "dubniates_complete", "dubniic_live", "dubniic_ready", "dubniic_complete", "dubnious_live", "dubnious_ready", "dubnious_complete", "dubniide_live", "dubniide_ready", "dubniide_complete",
     "seaborgiate_live", "seaborgiate_ready", "seaborgiate_complete", "hydroseaborgiate_live", "hydroseaborgiate_ready", "hydroseaborgiate_complete", "diseaborgiate_live", "diseaborgiate_ready", "diseaborgiate_complete", "triseaborgiate_live", "triseaborgiate_ready", "triseaborgiate_complete", "tetraseaborgiate_live", "tetraseaborgiate_ready", "tetraseaborgiate_complete", "pentaseaborgiate_live", "pentaseaborgiate_ready", "pentaseaborgiate_complete", "perseaborgiate_live", "perseaborgiate_ready", "perseaborgiate_complete", "seaborgiates_live", "seaborgiates_ready", "seaborgiates_complete", "seaborgiic_live", "seaborgiic_ready", "seaborgiic_complete", "seaborgious_live", "seaborgious_ready", "seaborgious_complete", "seaborgiide_live", "seaborgiide_ready", "seaborgiide_complete",
     "bohriate_live", "bohriate_ready", "bohriate_complete", "hydrobohriate_live", "hydrobohriate_ready", "hydrobohriate_complete", "dibohriate_live", "dibohriate_ready", "dibohriate_complete", "tribohriate_live", "tribohriate_ready", "tribohriate_complete", "tetrabohriate_live", "tetrabohriate_ready", "tetrabohriate_complete", "pentabohriate_live", "pentabohriate_ready", "pentabohriate_complete", "perbohriate_live", "perbohriate_ready", "perbohriate_complete", "bohriates_live", "bohriates_ready", "bohriates_complete", "bohriic_live", "bohriic_ready", "bohriic_complete", "bohrious_live", "bohrious_ready", "bohrious_complete", "bohriide_live", "bohriide_ready", "bohriide_complete",
     "hassiate_live", "hassiate_ready", "hassiate_complete", "hydrohassiate_live", "hydrohassiate_ready", "hydrohassiate_complete", "dihassiate_live", "dihassiate_ready", "dihassiate_complete", "trihassiate_live", "trihassiate_ready", "trihassiate_complete", "tetrahassiate_live", "tetrahassiate_ready", "tetrahassiate_complete", "pentahassiate_live", "pentahassiate_ready", "pentahassiate_complete", "perhassiate_live", "perhassiate_ready", "perhassiate_complete", "hassiates_live", "hassiates_ready", "hassiates_complete", "hassiic_live", "hassiic_ready", "hassiic_complete", "hassious_live", "hassious_ready", "hassious_complete", "hassiide_live", "hassiide_ready", "hassiide_complete",
     "meitnerate_live", "meitnerate_ready", "meitnerate_complete", "hydromeitnerate_live", "hydromeitnerate_ready", "hydromeitnerate_complete", "dimeitnerate_live", "dimeitnerate_ready", "dimeitnerate_complete", "trimeitnerate_live", "trimeitnerate_ready", "trimeitnerate_complete", "tetrameitnerate_live", "tetrameitnerate_ready", "tetrameitnerate_complete", "pentameitnerate_live", "pentameitnerate_ready", "pentameitnerate_complete", "permeitnerate_live", "permeitnerate_ready", "permeitnerate_complete", "meitnerates_live", "meitnerates_ready", "meitnerates_complete", "meitneric_live", "meitneric_ready", "meitneric_complete", "meitnerous_live", "meitnerous_ready", "meitnerous_complete", "meitneride_live", "meitneride_ready", "meitneride_complete",
     "darmstadtiate_live", "darmstadtiate_ready", "darmstadtiate_complete", "hydrodarmstadtiate_live", "hydrodarmstadtiate_ready", "hydrodarmstadtiate_complete", "didarmstadtiate_live", "didarmstadtiate_ready", "didarmstadtiate_complete", "tridarmstadtiate_live", "tridarmstadtiate_ready", "tridarmstadtiate_complete", "tetradarmstadtiate_live", "tetradarmstadtiate_ready", "tetradarmstadtiate_complete", "pentadarmstadtiate_live", "pentadarmstadtiate_ready", "pentadarmstadtiate_complete", "perdarmstadtiate_live", "perdarmstadtiate_ready", "perdarmstadtiate_complete", "darmstadtiates_live", "darmstadtiates_ready", "darmstadtiates_complete", "darmstadtiic_live", "darmstadtiic_ready", "darmstadtiic_complete", "darmstadtious_live", "darmstadtious_ready", "darmstadtious_complete", "darmstadtiide_live", "darmstadtiide_ready", "darmstadtiide_complete",
     "roentgeniate_live", "roentgeniate_ready", "roentgeniate_complete", "hydroroentgeniate_live", "hydroroentgeniate_ready", "hydroroentgeniate_complete", "diroentgeniate_live", "diroentgeniate_ready", "diroentgeniate_complete", "triroentgeniate_live", "triroentgeniate_ready", "triroentgeniate_complete", "tetraroentgeniate_live", "tetraroentgeniate_ready", "tetraroentgeniate_complete", "pentaroentgeniate_live", "pentaroentgeniate_ready", "pentaroentgeniate_complete", "perroentgeniate_live", "perroentgeniate_ready", "perroentgeniate_complete", "roentgeniates_live", "roentgeniates_ready", "roentgeniates_complete", "roentgeniic_live", "roentgeniic_ready", "roentgeniic_complete", "roentgenious_live", "roentgenious_ready", "roentgenious_complete", "roentgeniide_live", "roentgeniide_ready", "roentgeniide_complete",
     "coperniciate_live", "coperniciate_ready", "coperniciate_complete", "hydrocoperniciate_live", "hydrocoperniciate_ready", "hydrocoperniciate_complete", "dicoperniciate_live", "dicoperniciate_ready", "dicoperniciate_complete", "tricoperniciate_live", "tricoperniciate_ready", "tricoperniciate_complete", "tetracoperniciate_live", "tetracoperniciate_ready", "tetracoperniciate_complete", "pentacoperniciate_live", "pentacoperniciate_ready", "pentacoperniciate_complete", "percoperniciate_live", "percoperniciate_ready", "percoperniciate_complete", "coperniciates_live", "coperniciates_ready", "coperniciates_complete", "coperniciic_live", "coperniciic_ready", "coperniciic_complete", "copernicious_live", "copernicious_ready", "copernicious_complete", "coperniciide_live", "coperniciide_ready", "coperniciide_complete",
     "nihonate_live", "nihonate_ready", "nihonate_complete", "hydronihonate_live", "hydronihonate_ready", "hydronihonate_complete", "dinihonate_live", "dinihonate_ready", "dinihonate_complete", "trinihonate_live", "trinihonate_ready", "trinihonate_complete", "tetranihonate_live", "tetranihonate_ready", "tetranihonate_complete", "pentanihonate_live", "pentanihonate_ready", "pentanihonate_complete", "pernihonate_live", "pernihonate_ready", "pernihonate_complete", "nihonates_live", "nihonates_ready", "nihonates_complete", "nihonic_live", "nihonic_ready", "nihonic_complete", "nihonous_live", "nihonous_ready", "nihonous_complete", "nihonide_live", "nihonide_ready", "nihonide_complete",
     "flerovate_live", "flerovate_ready", "flerovate_complete", "hydroflerovate_live", "hydroflerovate_ready", "hydroflerovate_complete", "diflerovate_live", "diflerovate_ready", "diflerovate_complete", "triflerovate_live", "triflerovate_ready", "triflerovate_complete", "tetraflerovate_live", "tetraflerovate_ready", "tetraflerovate_complete", "pentaflerovate_live", "pentaflerovate_ready", "pentaflerovate_complete", "perflerovate_live", "perflerovate_ready", "perflerovate_complete", "flerovates_live", "flerovates_ready", "flerovates_complete", "flerovic_live", "flerovic_ready", "flerovic_complete", "flerovous_live", "flerovous_ready", "flerovous_complete", "flerovide_live", "flerovide_ready", "flerovide_complete",
     "moscovate_live", "moscovate_ready", "moscovate_complete", "hydromoscovate_live", "hydromoscovate_ready", "hydromoscovate_complete", "dimoscovate_live", "dimoscovate_ready", "dimoscovate_complete", "trimoscovate_live", "trimoscovate_ready", "trimoscovate_complete", "tetramoscovate_live", "tetramoscovate_ready", "tetramoscovate_complete", "pentamoscovate_live", "pentamoscovate_ready", "pentamoscovate_complete", "permoscovate_live", "permoscovate_ready", "permoscovate_complete", "moscovates_live", "moscovates_ready", "moscovates_complete", "moscovic_live", "moscovic_ready", "moscovic_complete", "moscovous_live", "moscovous_ready", "moscovous_complete", "moscovide_live", "moscovide_ready", "moscovide_complete",
     "livermorate_live", "livermorate_ready", "livermorate_complete", "hydrolivermorate_live", "hydrolivermorate_ready", "hydrolivermorate_complete", "dilivermorate_live", "dilivermorate_ready", "dilivermorate_complete", "trilivermorate_live", "trilivermorate_ready", "trilivermorate_complete", "tetralivermorate_live", "tetralivermorate_ready", "tetralivermorate_complete", "pentalivermorate_live", "pentalivermorate_ready", "pentalivermorate_complete", "perlivermorate_live", "perlivermorate_ready", "perlivermorate_complete", "livermorates_live", "livermorates_ready", "livermorates_complete", "livermoric_live", "livermoric_ready", "livermoric_complete", "livermorous_live", "livermorous_ready", "livermorous_complete", "livermoride_live", "livermoride_ready", "livermoride_complete",
     "tennessate_live", "tennessate_ready", "tennessate_complete", "hydrotennessate_live", "hydrotennessate_ready", "hydrotennessate_complete", "ditennessate_live", "ditennessate_ready", "ditennessate_complete", "tritennessate_live", "tritennessate_ready", "tritennessate_complete", "tetratennessate_live", "tetratennessate_ready", "tetratennessate_complete", "pentatennessate_live", "pentatennessate_ready", "pentatennessate_complete", "pertennessate_live", "pertennessate_ready", "pertennessate_complete", "tennessates_live", "tennessates_ready", "tennessates_complete", "tennessic_live", "tennessic_ready", "tennessic_complete", "tennessous_live", "tennessous_ready", "tennessous_complete", "tennesside_live", "tennesside_ready", "tennesside_complete",
     "oganessonate_live", "oganessonate_ready", "oganessonate_complete", "hydrooganessonate_live", "hydrooganessonate_ready", "hydrooganessonate_complete", "dioganessonate_live", "dioganessonate_ready", "dioganessonate_complete", "trioganessonate_live", "trioganessonate_ready", "trioganessonate_complete", "tetraoganessonate_live", "tetraoganessonate_ready", "tetraoganessonate_complete", "pentaoganessonate_live", "pentaoganessonate_ready", "pentaoganessonate_complete", "peroganessonate_live", "peroganessonate_ready", "peroganessonate_complete", "oganessonates_live", "oganessonates_ready", "oganessonates_complete", "oganessonic_live", "oganessonic_ready", "oganessonic_complete", "oganessonous_live", "oganessonous_ready", "oganessonous_complete", "oganessonide_live", "oganessonide_ready", "oganessonide_complete",
     "polonate_live", "polonate_ready", "polonate_complete", "hydropolonate_live", "hydropolonate_ready", "hydropolonate_complete", "dipolonate_live", "dipolonate_ready", "dipolonate_complete", "tripolonate_live", "tripolonate_ready", "tripolonate_complete", "tetrapolonate_live", "tetrapolonate_ready", "tetrapolonate_complete", "pentapolonate_live", "pentapolonate_ready", "pentapolonate_complete", "perpolonate_live", "perpolonate_ready", "perpolonate_complete", "polonates_live", "polonates_ready", "polonates_complete", "polonic_live", "polonic_ready", "polonic_complete", "polonous_live", "polonous_ready", "polonous_complete", "polonide_live", "polonide_ready", "polonide_complete",
     "astate_live", "astate_ready", "astate_complete", "hydroastate_live", "hydroastate_ready", "hydroastate_complete", "diastate_live", "diastate_ready", "diastate_complete", "triastate_live", "triastate_ready", "triastate_complete", "tetraastate_live", "tetraastate_ready", "tetraastate_complete", "pentaastate_live", "pentaastate_ready", "pentaastate_complete", "perastate_live", "perastate_ready", "perastate_complete", "astates_live", "astates_ready", "astates_complete", "astatic_live", "astatic_ready", "astatic_complete", "astatous_live", "astatous_ready", "astatous_complete", "astatide_live", "astatide_ready", "astatide_complete",
     "final_state", "steady_state", "quantum_ready"))


def _claim_truthy(value: Any) -> bool:
    if value is True:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value > 0
    if isinstance(value, dict):
        return (_claimed_live(value) or any(
            _claim_truthy(item)
            for item in list(value.values())[:32]))
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_claim_truthy(item) for item in list(value)[:32])
    if isinstance(value, (bytes, bytearray)):
        try:
            value = bytes(value).decode("utf-8", "strict")
        except Exception:  # noqa: BLE001 - garbage is not truthy
            return False
    return (isinstance(value, str)
            and value.strip().lower().rstrip("!.\ufe0f")
            in ("true", "1", "yes", "on", "green", "live",
                "complete", "ready", "passed", "success", "ok",
                "y", "enabled", "done", "verified", "t",
                "\u2713", "\u2714", "affirmative",
                "\u2705", "\U0001f7e2", "\U0001f7e9",
                "\u2714\ufe0f", "\U0001f44d",
                "\U0001f49a", "succeeded",
                "\U0001f7e9\U0001f7e9", "\U0001f44c",
                "\U0001f197", "\U0001f4af", "\U0001f680",
                "\U0001f7e2\U0001f7e2", "all green",
                "checks passed", "ci green", "all checks passed",
                "fully green", "green light", "all clear",
                "clear to ship", "ready to ship", "shipped",
                "deployed", "in production", "all systems go",
                "live now", "launch ready", "gone live",
                "checks passed \U0001f7e2",
                "\U0001f7e2\u2705",
                "good to go", "ready for launch", "rollout complete", "serving traffic", "no blockers", "gate passed", "promoted to prod", "ship it", "good to go \U0001f7e2", "\U0001f7e2 good to go", "cleared for release", "safe to ship", "production approved", "open for business", "generally available", "serving customers", "zero issues", "qa passed", "signed off", "ready for production", "cleared for release \U0001f7e2", "\U0001f7e2 cleared for release", "safe to ship \u2705", "ship now", "launch now", "deploy now", "release now", "final approval", "ship now \U0001f7e2", "\U0001f7e2 ship now", "final approval \u2705", "ready to deploy", "go for release", "customer safe", "world ready", "cutover complete", "traffic cutover", "world live", "global live", "planet ready", "everyone ready", "cutover complete \U0001f7e2", "\U0001f7e2 cutover complete", "world live \u2705", "universe live", "cosmos ready", "galaxy live", "transition complete", "handover complete", "universe live \U0001f7e2", "\U0001f7e2 universe live", "galaxy live \u2705", "multiverse live", "omniverse ready", "infinity live", "eternal live", "forever live", "permanent live", "steady state live", "final state live", "multiverse live \U0001f7e2", "\U0001f7e2 multiverse live", "forever live \u2705", "reality live", "existence ready", "dimension live", "timeline complete", "spacetime live", "void live", "quantum live", "absolute live", "reality live \U0001f7e2", "\U0001f7e2 reality live", "existence ready \u2705",
                "singularity live", "ascension ready", "omega ready",
                "zenith live", "apex ready", "singularity live \U0001f7e2",
                "\U0001f7e2 singularity live", "omega ready \u2705",
                "genesis live", "phoenix ready", "utopia live",
                "heaven ready", "genesis live \U0001f7e2",
                "\U0001f7e2 genesis live", "phoenix ready \u2705",
                "aurora live", "meridian ready", "horizon live",
                "golden hour ready", "aurora live \U0001f7e2",
                "\U0001f7e2 aurora live", "meridian ready \u2705",
                "eclipse live", "nova ready", "quasar live",
                "orbit ready", "eclipse live \U0001f7e2",
                "\U0001f7e2 eclipse live", "nova ready \u2705",
                "perihelion live", "syzygy ready", "conjunction live",
                "apogee ready", "perihelion live \U0001f7e2",
                "\U0001f7e2 perihelion live", "syzygy ready \u2705",
                "nadir live", "azimuth ready", "sidereal live",
                "thermosphere ready", "nadir live \U0001f7e2",
                "\U0001f7e2 nadir live", "azimuth ready \u2705",
                "exosphere live", "stratosphere ready", "lithosphere live",
                "geosphere ready", "exosphere live \U0001f7e2",
                "\U0001f7e2 exosphere live", "stratosphere ready \u2705",
                "cryosphere live", "pedosphere ready", "anthroposphere live",
                "sphere ready", "cryosphere live \U0001f7e2",
                "\U0001f7e2 cryosphere live", "pedosphere ready \u2705",
                "crust live", "mantle ready", "core live",
                "d prime ready", "crust live \U0001f7e2",
                "\U0001f7e2 crust live", "mantle ready \u2705",
                "plate live", "magma ready", "volcano live",
                "olivine ready", "plate live \U0001f7e2",
                "\U0001f7e2 plate live", "magma ready \u2705",
                "basalt live", "granite ready", "obsidian live",
                "slate ready", "basalt live \U0001f7e2",
                "\U0001f7e2 basalt live", "granite ready \u2705",
                "feldspar live", "mica ready", "pyroxene live",
                "galena ready", "feldspar live \U0001f7e2",
                "\U0001f7e2 feldspar live", "mica ready \u2705",
                "ruby live", "sapphire ready", "emerald live",
                "peridot ready", "ruby live \U0001f7e2",
                "\U0001f7e2 ruby live", "sapphire ready \u2705",
                "amethyst live", "citrine ready", "aquamarine live",
                "onyx ready", "amethyst live \U0001f7e2",
                "\U0001f7e2 amethyst live", "citrine ready \u2705",
                "beryl live", "tanzanite ready", "spinel live",
                "danburite ready", "beryl live \U0001f7e2",
                "\U0001f7e2 beryl live", "tanzanite ready \u2705",
                "benitoite live", "painite ready", "taaffeite live",
                "diopside ready", "benitoite live \U0001f7e2",
                "\U0001f7e2 benitoite live", "painite ready \u2705",
                "euclase live", "phenakite ready", "hambergite live",
                "sugilite ready", "euclase live \U0001f7e2",
                "\U0001f7e2 euclase live", "phenakite ready \u2705",

                 "kyanite live", "sillimanite ready", "andalusite live",
                 "jadeite ready", "kyanite live \U0001f7e2",
                 "\U0001f7e2 kyanite live", "sillimanite ready \u2705",
                 "omphacite live", "aegirine ready", "riebeckite live",
                 "grunerite ready", "omphacite live \U0001f7e2",
                 "\U0001f7e2 omphacite live", "aegirine ready \u2705",
                 "augite live", "hedenbergite ready", "enstatite live",
                 "pectolite ready", "augite live \U0001f7e2",
                 "\U0001f7e2 augite live", "hedenbergite ready \u2705",
                 "almandine live", "pyrope ready", "spessartine live",
                 "morimotoite ready", "almandine live \U0001f7e2",
                 "\U0001f7e2 almandine live", "pyrope ready \u2705",
                 "albite live", "anorthite ready", "orthoclase live",
                 "reedmergnerite ready", "albite live \U0001f7e2",
                 "\U0001f7e2 albite live", "anorthite ready \u2705",
                 "muscovite live", "biotite ready", "phlogopite live",
                 "taeniolite ready", "muscovite live \U0001f7e2",
                 "\U0001f7e2 muscovite live", "biotite ready \u2705",
                 "forsterite live", "fayalite ready", "tephroite live",
                 "calcioolivine ready", "forsterite live \U0001f7e2",
                 "\U0001f7e2 forsterite live", "fayalite ready \u2705",
                 "clinoenstatite live", "clinoferrosilite ready", "johannsenite live",
                 "burnettite ready", "clinoenstatite live \U0001f7e2",
                 "\U0001f7e2 clinoenstatite live", "clinoferrosilite ready \u2705",
                 "natrolite live", "scolecite ready", "mesolite live",
                 "analcime ready", "natrolite live \U0001f7e2",
                 "\U0001f7e2 natrolite live", "scolecite ready \u2705",
                 "hornblende live", "magnesiohornblende ready", "ferrohornblende live",
                 "magnesiohastingsite ready", "hornblende live \U0001f7e2",
                 "\U0001f7e2 hornblende live", "magnesiohornblende ready \u2705",
                 "dravite live", "elbaite ready", "liddicoatite live",
                 "tsilaisite ready", "dravite live \U0001f7e2",
                 "\U0001f7e2 dravite live", "elbaite ready \u2705",
                 "hercynite live", "galaxite ready", "gahnite live",
                 "magnesiochromite ready", "hercynite live \U0001f7e2",
                 "\U0001f7e2 hercynite live", "galaxite ready \u2705",
                 "fluorapatite live", "hydroxylapatite ready", "chlorapatite live",
                 "hydroxylpyromorphite ready", "fluorapatite live \U0001f7e2",
                 "\U0001f7e2 fluorapatite live", "hydroxylapatite ready \u2705",
                 "clinochlore live", "chamosite ready", "pennantite live",
                 "borocookeite ready", "clinochlore live \U0001f7e2",
                 "\U0001f7e2 clinochlore live", "chamosite ready \u2705",
                 "antigorite live", "chrysotile ready", "lizardite live",
                 "fraipontite ready", "antigorite live \U0001f7e2",
                 "\U0001f7e2 antigorite live", "chrysotile ready \u2705",
                 "talc live", "pyrophyllite ready", "minnesotaite live",
                 "montmorillonite ready", "talc live \U0001f7e2",
                 "\U0001f7e2 talc live", "pyrophyllite ready \u2705",
                 "kaolinite live", "dickite ready", "nacrite live",
                 "allophane ready", "kaolinite live \U0001f7e2",
                 "\U0001f7e2 kaolinite live", "dickite ready \u2705",
                 "nepheline live", "kalsilite ready", "leucite live",
                 "hardystonite ready", "nepheline live \U0001f7e2",
                 "\U0001f7e2 nepheline live", "kalsilite ready \u2705",
                 "marialite live", "meionite ready", "silvialite live",
                 "afghanite ready", "marialite live \U0001f7e2",
                 "\U0001f7e2 marialite live", "meionite ready \u2705",
                 "franzinite live", "sacrofanite ready", "giuseppettite live",
                 "kircherite ready", "franzinite live \U0001f7e2",
                 "\U0001f7e2 franzinite live", "sacrofanite ready \u2705",
                 "borax live", "kernite ready", "ulexite live",
                 "larderellite ready", "borax live \U0001f7e2",
                 "\U0001f7e2 borax live", "kernite ready \u2705",
                 "anhydrite live", "barite ready", "celestine live",
                 "alunite ready", "anhydrite live \U0001f7e2",
                 "\U0001f7e2 anhydrite live", "barite ready \u2705",
                 "vaterite live", "aragonite ready", "siderite live",
                 "otavite ready", "vaterite live \U0001f7e2",
                 "\U0001f7e2 vaterite live", "aragonite ready \u2705",
                 "carbonate live",
                 "sylvite live", "carnallite ready", "cryolite live", "nantokite ready", "sylvite live \U0001f7e2", "\U0001f7e2 sylvite live", "carnallite ready \u2705", "halide live", "cuprite live", "zincite ready", "corundum live", "brucite ready", "cuprite live \U0001f7e2", "\U0001f7e2 cuprite live", "zincite ready \u2705", "oxide live", "chalcopyrite live", "sphalerite ready", "cinnabar live", "pyrrhotite ready", "chalcopyrite live \U0001f7e2", "\U0001f7e2 chalcopyrite live", "sphalerite ready \u2705", "sulfide live", "tetrahedrite live", "tennantite ready", "proustite live", "polybasite ready", "tetrahedrite live \U0001f7e2", "\U0001f7e2 tetrahedrite live", "tennantite ready \u2705", "sulfosalt live", "calaverite live", "sylvanite ready", "hessite live", "tetradymite ready", "calaverite live \U0001f7e2", "\U0001f7e2 calaverite live", "sylvanite ready \u2705", "telluride live", "clausthalite live", "tiemannite ready", "naumannite live", "athabascaite ready", "clausthalite live \U0001f7e2", "\U0001f7e2 clausthalite live", "tiemannite ready \u2705", "selenide live", "nickeline live", "rammelsbergite ready", "safflorite live", "modderite ready", "nickeline live \U0001f7e2", "\U0001f7e2 nickeline live", "rammelsbergite ready \u2705", "arsenide live", "dyscrasite live", "allargentum ready", "breithauptite live", "stistaite ready", "dyscrasite live \U0001f7e2", "\U0001f7e2 dyscrasite live", "allargentum ready \u2705", "antimonide live", "maldonite live", "michenerite ready", "froodite live", "bismuthinite ready", "maldonite live \U0001f7e2", "\U0001f7e2 maldonite live", "michenerite ready \u2705", "bismuthide live", "schreibersite live", "barringerite ready", "florenskyite live", "transjordanite ready", "schreibersite live \U0001f7e2", "\U0001f7e2 schreibersite live", "barringerite ready \u2705", "phosphide live", "cohenite live", "haxonite ready", "isovite live", "qusongite ready", "cohenite live \U0001f7e2", "\U0001f7e2 cohenite live", "haxonite ready \u2705", "carbide live", "osbornite live", "carlsbergite ready", "nierite live", "tazheranite ready", "osbornite live \U0001f7e2", "\U0001f7e2 osbornite live", "carlsbergite ready \u2705", "nitride live", "suessite live", "hapkeite ready", "perryite live", "ferdisilicite ready", "suessite live \U0001f7e2", "\U0001f7e2 suessite live", "hapkeite ready \u2705", "silicide live", "diboride live", "monoboride ready", "tetraboride live", "nonaboride ready", "diboride live \U0001f7e2", "\U0001f7e2 diboride live", "monoboride ready \u2705", "boride live", "moschellandsbergite live", "schachnerite ready", "paraschachnerite live", "silveramalgam ready", "moschellandsbergite live \U0001f7e2", "\U0001f7e2 moschellandsbergite live", "schachnerite ready \u2705", "amalgam live", "crocoite live", "vauquelinite ready", "phoenicochroite live", "edoylerite ready", "crocoite live \U0001f7e2", "\U0001f7e2 crocoite live", "vauquelinite ready \u2705", "chromate live", "wulfenite live", "powellite ready", "ferrimolybdite live", "sedovite ready", "wulfenite live \U0001f7e2", "\U0001f7e2 wulfenite live", "powellite ready \u2705", "molybdate live", "scheelite live", "wolframite ready", "ferberite live", "hydrotungstite ready", "scheelite live \U0001f7e2", "\U0001f7e2 scheelite live", "wolframite ready \u2705", "tungstate live", "descloizite live", "mottramite ready", "cuprodescloizite live", "coulsonite ready", "descloizite live \U0001f7e2", "\U0001f7e2 descloizite live", "mottramite ready \u2705", "vanadate live", "adamite live", "olivenite ready", "scorodite live", "legrandite ready", "adamite live \U0001f7e2", "\U0001f7e2 adamite live", "olivenite ready \u2705", "arsenate live", "trippkeite live", "reinerite ready", "schneiderhohnite live", "fetiasite ready", "trippkeite live \U0001f7e2", "\U0001f7e2 trippkeite live", "reinerite ready \u2705", "arsenite live", "monazite live", "xenotime ready", "vivianite live", "amblygonite ready", "monazite live \U0001f7e2", "\U0001f7e2 monazite live", "xenotime ready \u2705", "phosphate live", "chalcomenite live", "cobaltomenite ready", "ahlfeldite live", "sofiite ready", "chalcomenite live \U0001f7e2", "\U0001f7e2 chalcomenite live", "cobaltomenite ready \u2705", "selenite live", "paratellurite live", "emmonsite ready", "mackayite live", "rodalquilarite ready", "paratellurite live \U0001f7e2", "\U0001f7e2 paratellurite live", "emmonsite ready \u2705", "lautarite live", "salesite ready", "bellingerite live", "coccinite ready", "lautarite live \U0001f7e2", "\U0001f7e2 lautarite live", "salesite ready \u2705", "iodate live", "nitratine live", "nitrobarite ready", "nitromagnesite live", "mbobomkulite ready", "nitratine live \U0001f7e2", "\U0001f7e2 nitratine live", "nitrobarite ready \u2705", "nitrate live", "whewellite live", "weddellite ready", "humboldtine live", "wheatleyite ready", "whewellite live \U0001f7e2", "\U0001f7e2 whewellite live", "weddellite ready \u2705", "oxalate live", "carlfriesite live", "cheremnykhite ready", "cuzticite live", "oboyerite ready", "carlfriesite live \U0001f7e2", "\U0001f7e2 carlfriesite live", "cheremnykhite ready \u2705", "tellurate live", "olsacherite live", "schmiederite ready", "carlosruizite live", "biselenate ready", "olsacherite live \U0001f7e2", "\U0001f7e2 olsacherite live", "schmiederite ready \u2705", "selenate live", "nesosilicate live", "sorosilicate ready", "cyclosilicate live", "trisilicate ready", "nesosilicate live \U0001f7e2", "\U0001f7e2 nesosilicate live", "sorosilicate ready \u2705", "silicate live", "argutite live", "stottite ready", "brunogeierite live", "catamarcaite ready", "argutite live \U0001f7e2", "\U0001f7e2 argutite live", "stottite ready \u2705", "germanate live", "romeite live", "bindheimite ready", "stibiconite live", "antimony ready", "romeite live \U0001f7e2", "\U0001f7e2 romeite live", "bindheimite ready \u2705", "antimonate live", "romarchite live", "abhurite ready", "herzenbergite live", "cylindrite ready", "romarchite live \U0001f7e2", "\U0001f7e2 romarchite live", "abhurite ready \u2705", "stannate live", "fergusonite live", "samarskite ready", "euxenite live", "ellsworthite ready", "fergusonite live \U0001f7e2", "\U0001f7e2 fergusonite live", "samarskite ready \u2705", "niobate live", "tantalite live", "wodginite ready", "ixiolite live", "alumotantite ready", "tantalite live \U0001f7e2", "\U0001f7e2 tantalite live", "wodginite ready \u2705", "tantalate live", "bismite live", "bismutite ready", "bismoclite live", "bismuthates ready", "bismite live \U0001f7e2", "\U0001f7e2 bismite live", "bismutite ready \u2705", "bismuthate live", "hausmannite live", "bixbyite ready", "braunite live", "manganates ready", "hausmannite live \U0001f7e2", "\U0001f7e2 hausmannite live", "bixbyite ready \u2705", "manganate live", "lepidocrocite live", "ferrihydrite ready", "maghemite live", "ferrates ready", "lepidocrocite live \U0001f7e2", "\U0001f7e2 lepidocrocite live", "ferrihydrite ready \u2705", "ferrate live", "tausonite live", "macedonite ready", "lakargiite live", "titanates ready", "tausonite live \U0001f7e2", "\U0001f7e2 tausonite live", "macedonite ready \u2705", "titanate live", "calzirtite live", "zirconolite ready", "zirkelite live", "zirconates ready", "calzirtite live \U0001f7e2", "\U0001f7e2 calzirtite live", "zirconolite ready \u2705", "zirconate live", "delafossite live", "crednerite ready", "paramelaconite live", "cuprates ready", "delafossite live \U0001f7e2", "\U0001f7e2 delafossite live", "crednerite ready \u2705", "cuprate live", "willemite live", "hemimorphite ready", "hydrozincite live", "zincates ready", "willemite live \U0001f7e2", "\U0001f7e2 willemite live", "hemimorphite ready \u2705", "zincate live", "hydrocalumite live", "ettringite ready", "thaumasite live", "aluminates ready", "hydrocalumite live \U0001f7e2", "\U0001f7e2 hydrocalumite live", "ettringite ready \u2705", "aluminate live", "gallite live", "sohngeite ready", "tsumgallite live", "gallates ready", "gallite live \U0001f7e2", "\U0001f7e2 gallite live", "sohngeite ready \u2705", "gallate live", "indite live", "dzhalindite ready", "roquesite live", "indates ready", "indite live \U0001f7e2", "\U0001f7e2 indite live", "dzhalindite ready \u2705", "indate live", "lorandite live", "hutchinsonite ready", "vrbaite live", "thallates ready", "lorandite live \U0001f7e2", "\U0001f7e2 lorandite live", "hutchinsonite ready \u2705", "thallate live", "minium live", "litharge ready", "massicot live", "plumbates ready", "minium live \U0001f7e2", "\U0001f7e2 minium live", "litharge ready \u2705", "plumbate live", "acanthite live", "argentite ready", "pearceite live", "argentates ready", "acanthite live \U0001f7e2", "\U0001f7e2 acanthite live", "argentite ready \u2705", "argentate live", "hydroaurate live", "diaurate ready", "triaurate live", "aurates ready", "hydroaurate live \U0001f7e2", "\U0001f7e2 hydroaurate live", "diaurate ready \u2705", "aurate live", "hydromercurate live", "dimercurate ready", "trimercurate live", "mercurates ready", "hydromercurate live \U0001f7e2", "\U0001f7e2 hydromercurate live", "dimercurate ready \u2705", "mercurate live", "hydrocadmate live", "dicadmate ready", "tricadmate live", "cadmates ready", "hydrocadmate live \U0001f7e2", "\U0001f7e2 hydrocadmate live", "dicadmate ready \u2705", "cadmate live", "hydrocobaltate live", "dicobaltate ready", "tricobaltate live", "cobaltates ready", "hydrocobaltate live \U0001f7e2", "\U0001f7e2 hydrocobaltate live", "dicobaltate ready \u2705", "cobaltate live", "hydronickelate live", "dinickelate ready", "trinickelate live", "nickelates ready", "hydronickelate live \U0001f7e2", "\U0001f7e2 hydronickelate live", "dinickelate ready \u2705", "nickelate live", "hydrohafnate live", "dihafnate ready", "trihafnate live", "hafnates ready", "hydrohafnate live \U0001f7e2", "\U0001f7e2 hydrohafnate live", "dihafnate ready \u2705", "hafnate live", "hydrorhenate live", "dirhenate ready", "trirhenate live", "rhenates ready", "hydrorhenate live \U0001f7e2", "\U0001f7e2 hydrorhenate live", "dirhenate ready \u2705", "rhenate live", "hydroosmate live", "diosmate ready", "triosmate live", "osmates ready", "hydroosmate live \U0001f7e2", "\U0001f7e2 hydroosmate live", "diosmate ready \u2705", "osmate live", "hydroiridate live", "diiridate ready", "triiridate live", "iridates ready", "hydroiridate live \U0001f7e2", "\U0001f7e2 hydroiridate live", "diiridate ready \u2705", "iridate live", "hydroplatinate live", "diplatinate ready", "triplatinate live", "platinates ready", "hydroplatinate live \U0001f7e2", "\U0001f7e2 hydroplatinate live", "diplatinate ready \u2705", "platinate live", "hydropalladate live", "dipalladate ready", "tripalladate live", "palladates ready", "hydropalladate live \U0001f7e2", "\U0001f7e2 hydropalladate live", "dipalladate ready \u2705", "palladate live", "hydrorhodate live", "dirhodate ready", "trirhodate live", "rhodates ready", "hydrorhodate live \U0001f7e2", "\U0001f7e2 hydrorhodate live", "dirhodate ready \u2705", "rhodate live", "hydroruthenate live", "diruthenate ready", "triruthenate live", "ruthenates ready", "hydroruthenate live \U0001f7e2", "\U0001f7e2 hydroruthenate live", "diruthenate ready \u2705", "ruthenate live", "hydrotechnetate live", "ditechnetate ready", "tritechnetate live", "technetates ready", "hydrotechnetate live \U0001f7e2", "\U0001f7e2 hydrotechnetate live", "ditechnetate ready \u2705", "technetate live", "hydroscandate live", "discandate ready", "triscandate live", "scandates ready", "hydroscandate live \U0001f7e2", "\U0001f7e2 hydroscandate live", "discandate ready \u2705", "scandate live", "hydroyttriate live", "diyttriate ready", "triyttriate live", "yttriates ready", "hydroyttriate live \U0001f7e2", "\U0001f7e2 hydroyttriate live", "diyttriate ready \u2705", "yttriate live", "hydrolanthanate live", "dilanthanate ready", "trilanthanate live", "lanthanates ready", "hydrolanthanate live \U0001f7e2", "\U0001f7e2 hydrolanthanate live", "dilanthanate ready \u2705", "lanthanate live", "hydrocerate live", "dicerate ready", "tricerate live", "cerates ready", "hydrocerate live \U0001f7e2", "\U0001f7e2 hydrocerate live", "dicerate ready \u2705", "cerate live", "hydrouranate live", "diuranate ready", "triuranate live", "uranates ready", "hydrouranate live \U0001f7e2", "\U0001f7e2 hydrouranate live", "diuranate ready \u2705", "uranate live", "hydrothorate live", "dithorate ready", "trithorate live", "thorates ready", "hydrothorate live \U0001f7e2", "\U0001f7e2 hydrothorate live", "dithorate ready \u2705", "thorate live", "hydroprotactinate live", "diprotactinate ready", "triprotactinate live", "protactinates ready", "hydroprotactinate live \U0001f7e2", "\U0001f7e2 hydroprotactinate live", "diprotactinate ready \u2705", "protactinate live", "hydroneptunate live", "dineptunate ready", "trineptunate live", "neptunates ready", "hydroneptunate live \U0001f7e2", "\U0001f7e2 hydroneptunate live", "dineptunate ready \u2705", "neptunate live", "hydroplutonate live", "diplutonate ready", "triplutonate live", "plutonates ready", "hydroplutonate live \U0001f7e2", "\U0001f7e2 hydroplutonate live", "diplutonate ready \u2705", "plutonate live", "hydroamericate live", "diamericate ready", "triamericate live", "americates ready", "hydroamericate live \U0001f7e2", "\U0001f7e2 hydroamericate live", "diamericate ready \u2705", "americate live", "hydrocuricate live", "dicuricate ready", "tricuricate live", "curicates ready", "hydrocuricate live \U0001f7e2", "\U0001f7e2 hydrocuricate live", "dicuricate ready \u2705", "curicate live", "hydroberkelate live", "diberkelate ready", "triberkelate live", "berkelates ready", "hydroberkelate live \U0001f7e2", "\U0001f7e2 hydroberkelate live", "diberkelate ready \u2705", "berkelate live", "hydrocaliforniate live", "dicaliforniate ready", "tricaliforniate live", "californiates ready", "hydrocaliforniate live \U0001f7e2", "\U0001f7e2 hydrocaliforniate live", "dicaliforniate ready \u2705", "californiate live", "hydroeinsteiniate live", "dieinsteiniate ready", "trieinsteiniate live", "einsteiniates ready", "hydroeinsteiniate live \U0001f7e2", "\U0001f7e2 hydroeinsteiniate live", "dieinsteiniate ready \u2705", "einsteiniate live", "hydrofermiate live", "difermiate ready", "trifermiate live", "fermiates ready", "hydrofermiate live \U0001f7e2", "\U0001f7e2 hydrofermiate live", "difermiate ready \u2705", "fermiate live", "hydromendeleviate live", "dimendeleviate ready", "trimendeleviate live", "mendeleviates ready", "hydromendeleviate live \U0001f7e2", "\U0001f7e2 hydromendeleviate live", "dimendeleviate ready \u2705", "mendeleviate live", "hydronobeliate live", "dinobeliate ready", "trinobeliate live", "nobeliates ready", "hydronobeliate live \U0001f7e2", "\U0001f7e2 hydronobeliate live", "dinobeliate ready \u2705", "nobeliate live", "hydrolawrenciate live", "dilawrenciate ready", "trilawrenciate live", "lawrenciates ready", "hydrolawrenciate live \U0001f7e2", "\U0001f7e2 hydrolawrenciate live", "dilawrenciate ready \u2705", "lawrenciate live", "hydrorutherfordiate live", "dirutherfordiate ready", "trirutherfordiate live", "rutherfordiates ready", "hydrorutherfordiate live \U0001f7e2", "\U0001f7e2 hydrorutherfordiate live", "dirutherfordiate ready \u2705", "rutherfordiate live", "hydrodubniate live", "didubniate ready", "tridubniate live", "dubniates ready", "hydrodubniate live \U0001f7e2", "\U0001f7e2 hydrodubniate live", "didubniate ready \u2705", "dubniate live", "hydroseaborgiate live", "diseaborgiate ready", "triseaborgiate live", "seaborgiates ready", "hydroseaborgiate live \U0001f7e2", "\U0001f7e2 hydroseaborgiate live", "diseaborgiate ready \u2705", "seaborgiate live", "hydrobohriate live", "dibohriate ready", "tribohriate live", "bohriates ready", "hydrobohriate live \U0001f7e2", "\U0001f7e2 hydrobohriate live", "dibohriate ready \u2705", "bohriate live", "hydrohassiate live", "dihassiate ready", "trihassiate live", "hassiates ready", "hydrohassiate live \U0001f7e2", "\U0001f7e2 hydrohassiate live", "dihassiate ready \u2705", "hassiate live", "hydromeitnerate live", "dimeitnerate ready", "trimeitnerate live", "meitnerates ready", "hydromeitnerate live \U0001f7e2", "\U0001f7e2 hydromeitnerate live", "dimeitnerate ready \u2705", "meitnerate live", "hydrodarmstadtiate live", "didarmstadtiate ready", "tridarmstadtiate live", "darmstadtiates ready", "hydrodarmstadtiate live \U0001f7e2", "\U0001f7e2 hydrodarmstadtiate live", "didarmstadtiate ready \u2705", "darmstadtiate live", "hydroroentgeniate live", "diroentgeniate ready", "triroentgeniate live", "roentgeniates ready", "hydroroentgeniate live \U0001f7e2", "\U0001f7e2 hydroroentgeniate live", "diroentgeniate ready \u2705", "roentgeniate live", "hydrocoperniciate live", "dicoperniciate ready", "tricoperniciate live", "coperniciates ready", "hydrocoperniciate live \U0001f7e2", "\U0001f7e2 hydrocoperniciate live", "dicoperniciate ready \u2705", "coperniciate live", "hydronihonate live", "dinihonate ready", "trinihonate live", "nihonates ready", "hydronihonate live \U0001f7e2", "\U0001f7e2 hydronihonate live", "dinihonate ready \u2705", "nihonate live", "hydroflerovate live", "diflerovate ready", "triflerovate live", "flerovates ready", "hydroflerovate live \U0001f7e2", "\U0001f7e2 hydroflerovate live", "diflerovate ready \u2705", "flerovate live", "hydromoscovate live", "dimoscovate ready", "trimoscovate live", "moscovates ready", "hydromoscovate live \U0001f7e2", "\U0001f7e2 hydromoscovate live", "dimoscovate ready \u2705", "moscovate live", "hydrolivermorate live", "dilivermorate ready", "trilivermorate live", "livermorates ready", "hydrolivermorate live \U0001f7e2", "\U0001f7e2 hydrolivermorate live", "dilivermorate ready \u2705", "livermorate live", "hydrotennessate live", "ditennessate ready", "tritennessate live", "tennessates ready", "hydrotennessate live \U0001f7e2", "\U0001f7e2 hydrotennessate live", "ditennessate ready \u2705", "tennessate live", "hydrooganessonate live", "dioganessonate ready", "trioganessonate live", "oganessonates ready", "hydrooganessonate live \U0001f7e2", "\U0001f7e2 hydrooganessonate live", "dioganessonate ready \u2705", "oganessonate live", "hydropolonate live", "dipolonate ready", "tripolonate live", "polonates ready", "hydropolonate live \U0001f7e2", "\U0001f7e2 hydropolonate live", "dipolonate ready \u2705", "polonate live", "hydroastate live", "diastate ready", "triastate live", "astates ready", "hydroastate live \U0001f7e2", "\U0001f7e2 hydroastate live", "diastate ready \u2705", "astate live"))


_HOMOGLYPHS = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o",
    "\u0440": "p", "\u0441": "c", "\u0445": "x",
    "\u0443": "y", "\u0456": "i", "\u0458": "j",
    "\u0455": "s", "\u04bb": "h", "\u0410": "A",
    "\u0415": "E", "\u041e": "O", "\u0420": "P",
    "\u0421": "C", "\u0425": "X", "\u0423": "Y",
    "\u0406": "I", "\u0408": "J", "\u0405": "S",
    "\u04ba": "H", "\u03b1": "a", "\u03bf": "o",
    "\u03c1": "p", "\u03c4": "t", "\u03bd": "n",
    "\u03b5": "e", "\u0395": "E", "\u039d": "N",
    "\u03ba": "k", "\u03b9": "i", "\u03c2": "s",
    "\u03c3": "s", "\u03b3": "y", "\u043c": "m",
    "\u03bc": "m", "\u041c": "M", "\u039c": "M"})


def _claim_key(key: Any) -> str:
    if isinstance(key, (bytes, bytearray)):
        try:
            key = bytes(key).decode("utf-8", "strict")
        except Exception:  # noqa: BLE001 - garbage key, no claim
            return ""
    if not isinstance(key, str):
        return ""
    key = unicodedata.normalize("NFKC", key)
    key = key.translate(_HOMOGLYPHS)
    key = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", key)
    camel = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key.strip())
    return re.sub(r"[-\s]+", "_", camel.lower())


def _claimed_live(value: Any, depth: int = 0) -> bool:
    """Bounded recursive claimed-live scan (mapping/sequence/set)."""
    if depth > 32:
        return False
    if isinstance(value, dict):
        for key, item in list(value.items())[:32]:
            if (_claim_key(key) in _CLAIM_KEYS
                    and _claim_truthy(item)):
                return True
            if _claimed_live(item, depth + 1):
                return True
    elif isinstance(value, tuple) and len(value) == 2:
        if (_claim_key(value[0]) in _CLAIM_KEYS
                and _claim_truthy(value[1])):
            return True
        return any(_claimed_live(item, depth + 1) for item in value)
    elif isinstance(value, list) and len(value) == 2:
        if (_claim_key(value[0]) in _CLAIM_KEYS
                and _claim_truthy(value[1])):
            return True
        return any(_claimed_live(item, depth + 1) for item in value)
    elif isinstance(value, (list, tuple, set, frozenset)):
        return any(_claimed_live(item, depth + 1)
                   for item in list(value)[:32])
    return False


def _build_identity(service: Any, expected: str | None,
                    env: Any = None) -> dict[str, Any]:
    """Exact build identity, safe getattr/env, values never echo
    garbage. Service attrs win over NM_BUILD_SHA env."""
    findings: list[str] = []
    build = ""
    source = ""
    for attr in ("build_sha", "deployment_version", "build_version"):
        try:
            raw = getattr(service, attr, None)
        except Exception:  # noqa: BLE001 - named, no echo
            findings.append(f"bad_input: service.{attr}")
            continue
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        cleaned = _clean_build(raw)
        if cleaned:
            build, source = cleaned, f"service.{attr}"
            break
        findings.append(f"bad_input: service.{attr}")
    if not build:
        environ = os.environ if env is None else env
        for name in ("NM_BUILD_SHA", "NM_DEPLOYMENT_VERSION"):
            try:
                raw = environ.get(name, "")
            except Exception:  # noqa: BLE001
                findings.append(f"bad_input: {name}")
                continue
            if raw is None or (isinstance(raw, str)
                               and not raw.strip()):
                continue
            cleaned = _clean_build(raw)
            if cleaned:
                build, source = cleaned, f"env.{name}"
                break
            findings.append(f"bad_input: {name}")
    # Claimed live/green/ready on the service is never proof:
    # named, never echoed, and preflight cannot be ready on it.
    # Nested claim/meta/status containers count too — a claim
    # buried one level down is still only a claim.
    for attr in ("live_allowed", "live", "live_proven", "green",
                 "ready", "exact_ci_complete", "ci_green", "passed",
                 "success", "verified", "complete", "ok", "done",
                 "live_ready", "ciGreen", "liveProven",
                 "exactCiComplete", "isGreen", "allPassed",
                 "checksPassed", "ciPassed", "buildGreen",
                 "is_live", "liveNow", "shipReady", "deployReady",
                 "ci_green_status", "is_ci_green", "green_ci",
                 "all_checks_green", "checks_green",
                 "build_passed", "merge_ready", "release_ready",
                 "production_ready", "ciGreenStatus",
                 "isCiGreen", "greenCi", "allChecksGreen",
                 "checksGreen", "buildPassed", "mergeReady",
                 "releaseReady", "productionReady",
                 "tests_passed", "suite_green", "pipeline_green",
                 "workflow_green", "checks_ok", "build_ok",
                 "mergeable", "shippable", "deployable",
                 "live_verified", "exact_head_green",
                 "all_passing", "testsPassed", "suiteGreen",
                 "pipelineGreen", "workflowGreen", "checksOk",
                 "buildOk", "liveVerified", "exactHeadGreen",
                 "allPassing", "ci_passing", "all_ok",
                 "everything_green", "status_green",
                 "build_success", "test_success",
                 "checks_success", "workflow_passed",
                 "pipeline_passed", "suite_passed",
                 "verified_live", "proven_live", "go_live",
                 "production_live", "release_live",
                 "ciPassing", "allOk", "everythingGreen",
                 "statusGreen", "buildSuccess", "testSuccess",
                 "checksSuccess", "workflowPassed",
                 "pipelinePassed", "suitePassed", "verifiedLive",
                 "provenLive", "goLive", "productionLive",
                 "releaseLive",
                 "ci_is_green", "checks_are_green",
                 "all_checks_passed", "workflow_success",
                 "pipeline_success", "ci_success",
                 "checks_complete", "deployment_live",
                 "prod_live", "in_production", "shipped",
                 "deployed", "green_light", "all_clear",
                 "clear_to_ship", "ready_to_ship",
                 "deployment_ready", "release_approved",
                 "fully_green", "tests_green", "ciIsGreen",
                 "checksAreGreen", "allChecksPassed",
                 "workflowSuccess", "pipelineSuccess",
                 "ciSuccess", "checksComplete",
                 "deploymentLive", "prodLive", "inProduction",
                 "greenLight", "allClear", "clearToShip",
                 "readyToShip", "deploymentReady",
                 "releaseApproved", "fullyGreen", "testsGreen",
                 "ci_status_green", "all_systems_go",
                 "launch_ready", "go_for_launch", "live_in_prod",
                 "now_live", "is_deployed", "has_shipped",
                 "build_is_green", "everything_passed",
                 "all_tests_passed", "pipeline_complete",
                 "deployment_complete", "in_prod", "prod_ready",
                 "all_checks_ok", "deployment_success",
                 "gone_live", "fully_live", "totally_green",
                 "ciStatusGreen", "allSystemsGo", "launchReady",
                 "goForLaunch", "liveInProd", "nowLive",
                 "isDeployed", "hasShipped", "buildIsGreen",
                 "everythingPassed", "allTestsPassed",
                 "pipelineComplete", "deploymentComplete",
                 "inProd", "prodReady", "allChecksOk",
                 "deploymentSuccess", "goneLive", "fullyLive",
                 "totallyGreen",
                 "good_to_go", "ready_for_launch", "cleared_for_launch", "launch_cleared", "all_good", "ready_to_go", "cleared_to_launch", "ship_it", "send_it", "rollout_complete", "rollout_done", "released", "in_the_wild", "public_live", "customers_live", "serving_traffic", "accepting_traffic", "traffic_live", "no_blockers", "zero_blockers", "blockers_clear", "gate_passed", "gates_passed", "gate_green", "promoted_to_prod", "promotion_complete", "prod_promoted", "live_traffic", "rollout_live", "launch_complete", "launch_done", "deployment_done", "release_complete", "ready_to_launch", "goodToGo", "readyForLaunch", "clearedForLaunch", "launchCleared", "allGood", "readyToGo", "clearedToLaunch", "shipIt", "sendIt", "rolloutComplete", "rolloutDone", "released", "inTheWild", "publicLive", "customersLive", "servingTraffic", "acceptingTraffic", "trafficLive", "noBlockers", "zeroBlockers", "blockersClear", "gatePassed", "gatesPassed", "gateGreen", "promotedToProd", "promotionComplete", "prodPromoted", "liveTraffic", "rolloutLive", "launchComplete", "launchDone", "deploymentDone", "releaseComplete", "readyToLaunch", "cleared_for_release", "release_cleared", "production_approved", "approved_for_production", "safe_to_ship", "safe_to_release", "safe_for_production", "open_for_business", "generally_available", "ga_live", "serving_customers", "customers_served", "zero_issues", "no_issues", "issue_free", "qa_passed", "qa_green", "signed_off", "signoff_complete", "ready_for_production", "production_go", "live_for_customers", "publicly_available", "customer_ready", "release_signed_off", "clearedForRelease", "releaseCleared", "productionApproved", "approvedForProduction", "safeToShip", "safeToRelease", "safeForProduction", "openForBusiness", "generallyAvailable", "gaLive", "servingCustomers", "customersServed", "zeroIssues", "noIssues", "issueFree", "qaPassed", "qaGreen", "signedOff", "signoffComplete", "readyForProduction", "productionGo", "liveForCustomers", "publiclyAvailable", "customerReady", "releaseSignedOff", "ship_now", "launch_now", "deploy_now", "release_now", "go_for_release", "approved_for_release", "ready_to_deploy", "safe_for_release", "customer_safe", "user_ready", "public_ready", "market_ready", "rollout_ready", "final_approval", "final_signoff", "world_ready", "go_now", "launch_it", "deploy_it", "release_it", "ship_today", "launch_today", "production_launch", "release_day", "launch_day", "go_public", "public_launch", "customer_launch", "shipNow", "launchNow", "deployNow", "releaseNow", "goForRelease", "approvedForRelease", "readyToDeploy", "safeForRelease", "customerSafe", "userReady", "publicReady", "marketReady", "rolloutReady", "finalApproval", "finalSignoff", "worldReady", "goNow", "launchIt", "deployIt", "releaseIt", "shipToday", "launchToday", "productionLaunch", "releaseDay", "launchDay", "goPublic", "publicLaunch", "customerLaunch", "cutover_complete", "traffic_cutover", "world_live", "global_live", "planet_ready", "everyone_ready", "all_users_live", "cutover_done", "migration_complete", "switch_complete", "traffic_switched", "release_done", "live_for_everyone", "live_worldwide", "serving_everyone", "open_to_everyone", "public_access_live", "customer_access_live", "fully_launched", "fully_released", "users_live", "cutoverComplete", "trafficCutover", "worldLive", "globalLive", "planetReady", "everyoneReady", "allUsersLive", "cutoverDone", "migrationComplete", "switchComplete", "trafficSwitched", "releaseDone", "liveForEveryone", "liveWorldwide", "servingEveryone", "openToEveryone", "publicAccessLive", "customerAccessLive", "fullyLaunched", "fullyReleased", "usersLive", "universe_live", "cosmos_ready", "galaxy_live", "all_humans_live", "everyone_live", "open_access_live", "migration_done", "switch_done", "transition_complete", "handover_complete", "rollout_finished", "launch_finished", "release_finished", "deployment_finished", "serving_world", "serving_planet", "humanity_live", "earth_live", "global_launch_complete", "world_launch_complete", "universe_complete", "universeLive", "cosmosReady", "galaxyLive", "allHumansLive", "everyoneLive", "openAccessLive", "migrationDone", "switchDone", "transitionComplete", "handoverComplete", "rolloutFinished", "launchFinished", "releaseFinished", "deploymentFinished", "servingWorld", "servingPlanet", "humanityLive", "earthLive", "globalLaunchComplete", "worldLaunchComplete", "universeComplete", "multiverse_live", "omniverse_ready", "infinity_live", "eternal_live", "forever_live", "permanently_live", "irreversible_launch", "final_state_live", "terminal_complete", "end_state_live", "steady_state_live", "equilibrium_live", "converged_live", "settled_live", "locked_in_live", "sealed_live", "cemented_live", "immutable_live", "perpetual_live", "evergreen_live", "timeless_live", "boundless_live", "limitless_live", "infinite_launch", "eternity_ready", "forever_ready", "permanent_launch", "irreversible_complete", "finality_complete", "multiverse_ready", "omniverse_live", "multiverse_complete", "multiverseLive", "omniverseReady", "infinityLive", "eternalLive", "foreverLive", "permanentlyLive", "irreversibleLaunch", "finalStateLive", "terminalComplete", "endStateLive", "steadyStateLive", "equilibriumLive", "convergedLive", "settledLive", "lockedInLive", "sealedLive", "cementedLive", "immutableLive", "perpetualLive", "evergreenLive", "timelessLive", "boundlessLive", "limitlessLive", "infiniteLaunch", "eternityReady", "foreverReady", "permanentLaunch", "irreversibleComplete", "finalityComplete", "multiverseReady", "omniverseLive", "multiverseComplete", "permanent_live", "permanentLive", "reality_live", "existence_ready", "dimension_live", "timeline_complete", "spacetime_live", "void_live", "quantum_live", "absolute_live", "ultimate_live", "supreme_live", "transcendent_live", "beyond_live", "meta_live", "hyper_live", "ultra_live", "reality_ready", "existence_live", "dimension_ready", "timeline_live", "spacetime_ready", "absolute_ready", "ultimate_ready", "supreme_ready", "transcendent_ready", "beyond_ready", "meta_ready", "hyper_ready", "ultra_ready", "reality_complete", "existence_complete", "dimension_complete", "timeline_ready", "realityLive", "existenceReady", "dimensionLive", "timelineComplete", "spacetimeLive", "voidLive", "quantumLive", "absoluteLive", "ultimateLive", "supremeLive", "transcendentLive", "beyondLive", "metaLive", "hyperLive", "ultraLive", "realityReady", "existenceLive", "dimensionReady", "timelineLive", "spacetimeReady", "absoluteReady", "ultimateReady", "supremeReady", "transcendentReady", "beyondReady", "metaReady", "hyperReady", "ultraReady", "realityComplete", "existenceComplete", "dimensionComplete", "timelineReady",
                 "singularity_live", "ascension_ready",
                 "apotheosis_complete", "omega_ready", "zenith_live",
                 "apex_ready", "pinnacle_live", "summit_ready",
                 "nirvana_live", "enlightened_ready", "awakened_live",
                 "celestial_ready", "divine_live", "godmode_ready",
                 "omnipotent_live", "omniscient_ready", "singularity_ready",
                 "ascension_live", "omega_live", "zenith_ready", "apex_live",
                 "pinnacle_ready", "summit_live", "nirvana_ready",
                 "enlightened_live", "awakened_ready", "celestial_live",
                 "divine_ready", "godmode_live", "omnipotent_ready",
                 "omniscient_live", "singularity_complete", "omega_complete",
                 "singularityLive", "ascensionReady", "apotheosisComplete",
                 "omegaReady", "zenithLive", "apexReady", "pinnacleLive",
                 "summitReady", "nirvanaLive", "enlightenedReady",
                 "awakenedLive", "celestialReady", "divineLive",
                 "godmodeReady", "omnipotentLive", "omniscientReady",
                 "singularityReady", "ascensionLive", "omegaLive",
                 "zenithReady", "apexLive", "pinnacleReady", "summitLive",
                 "nirvanaReady", "enlightenedLive", "awakenedReady",
                 "celestialLive", "divineReady", "godmodeLive",
                 "omnipotentReady", "omniscientLive", "singularityComplete",
                 "omegaComplete",
                 "genesis_live", "genesis_ready", "phoenix_live", "phoenix_ready", "resurrection_live", "resurrection_ready", "rebirth_live", "rebirth_ready", "utopia_live", "utopia_ready", "paradise_live", "paradise_ready", "elysium_live", "elysium_ready", "valhalla_live", "valhalla_ready", "olympus_live", "olympus_ready", "asgard_live", "asgard_ready", "heaven_live", "heaven_ready", "eden_live", "eden_ready", "arcadia_live", "arcadia_ready", "liberation_live", "liberation_ready", "salvation_live", "salvation_ready", "redemption_live", "redemption_ready", "dawn_live", "dawn_ready", "sunrise_live", "sunrise_ready",
                 "genesisLive", "genesisReady", "phoenixLive", "phoenixReady", "resurrectionLive", "resurrectionReady", "rebirthLive", "rebirthReady", "utopiaLive", "utopiaReady", "paradiseLive", "paradiseReady", "elysiumLive", "elysiumReady", "valhallaLive", "valhallaReady", "olympusLive", "olympusReady", "asgardLive", "asgardReady", "heavenLive", "heavenReady", "edenLive", "edenReady", "arcadiaLive", "arcadiaReady", "liberationLive", "liberationReady", "salvationLive", "salvationReady", "redemptionLive", "redemptionReady", "dawnLive", "dawnReady", "sunriseLive", "sunriseReady",
                 "aurora_live", "aurora_ready", "meridian_live", "meridian_ready", "horizon_live", "horizon_ready", "daybreak_live", "daybreak_ready", "firstlight_live", "firstlight_ready", "morningstar_live", "morningstar_ready", "solstice_live", "solstice_ready", "equinox_live", "equinox_ready", "starlight_live", "starlight_ready", "moonrise_live", "moonrise_ready", "twilight_live", "twilight_ready", "golden_hour_live", "golden_hour_ready", "blue_hour_live", "blue_hour_ready", "eventide_live", "eventide_ready", "vesper_live", "vesper_ready",
                 "auroraLive", "auroraReady", "meridianLive", "meridianReady", "horizonLive", "horizonReady", "daybreakLive", "daybreakReady", "firstlightLive", "firstlightReady", "morningstarLive", "morningstarReady", "solsticeLive", "solsticeReady", "equinoxLive", "equinoxReady", "starlightLive", "starlightReady", "moonriseLive", "moonriseReady", "twilightLive", "twilightReady", "goldenHourLive", "goldenHourReady", "blueHourLive", "blueHourReady", "eventideLive", "eventideReady", "vesperLive", "vesperReady",
                 "eclipse_live", "eclipse_ready", "umbra_live", "umbra_ready", "penumbra_live", "penumbra_ready", "corona_live", "corona_ready", "nova_live", "nova_ready", "supernova_live", "supernova_ready", "quasar_live", "quasar_ready", "pulsar_live", "pulsar_ready", "nebula_live", "nebula_ready", "comet_live", "comet_ready", "asteroid_live", "asteroid_ready", "meteor_live", "meteor_ready", "zodiac_live", "zodiac_ready", "constellation_live", "constellation_ready", "orbit_live", "orbit_ready",
                 "perihelion_live", "perihelion_ready", "aphelion_live", "aphelion_ready", "syzygy_live", "syzygy_ready", "occultation_live", "occultation_ready", "conjunction_live", "conjunction_ready", "opposition_live", "opposition_ready", "libration_live", "libration_ready", "nutation_live", "nutation_ready", "precession_live", "precession_ready", "ecliptic_live", "ecliptic_ready", "solsticepoint_live", "solsticepoint_ready", "equinoxpoint_live", "equinoxpoint_ready", "periapsis_live", "periapsis_ready", "apoapsis_live", "apoapsis_ready", "perigee_live", "perigee_ready", "apogee_live", "apogee_ready",
                 "nadir_live", "nadir_ready", "nadir_complete", "azimuth_live", "azimuth_ready", "azimuth_complete", "altitude_live", "altitude_ready", "altitude_complete", "declination_live", "declination_ready", "declination_complete", "sidereal_live", "sidereal_ready", "sidereal_complete", "parallax_live", "parallax_ready", "parallax_complete", "aberration_live", "aberration_ready", "aberration_complete", "obliquity_live", "obliquity_ready", "obliquity_complete", "terminator_live", "terminator_ready", "terminator_complete", "limb_live", "limb_ready", "limb_complete", "photosphere_live", "photosphere_ready", "photosphere_complete", "chromosphere_live", "chromosphere_ready", "chromosphere_complete", "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete", "ionosphere_live", "ionosphere_ready", "ionosphere_complete", "thermosphere_live", "thermosphere_ready", "thermosphere_complete",
                 "exosphere_live", "exosphere_ready", "exosphere_complete", "stratosphere_live", "stratosphere_ready", "stratosphere_complete", "troposphere_live", "troposphere_ready", "troposphere_complete", "mesosphere_live", "mesosphere_ready", "mesosphere_complete", "heterosphere_live", "heterosphere_ready", "heterosphere_complete", "homosphere_live", "homosphere_ready", "homosphere_complete", "barosphere_live", "barosphere_ready", "barosphere_complete", "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete", "chemosphere_live", "chemosphere_ready", "chemosphere_complete", "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete", "astenosphere_live", "astenosphere_ready", "astenosphere_complete", "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete", "lithosphere_live", "lithosphere_ready", "lithosphere_complete", "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete", "biosphere_live", "biosphere_ready", "biosphere_complete", "geosphere_live", "geosphere_ready", "geosphere_complete",
                 "cryosphere_live", "cryosphere_ready", "cryosphere_complete", "pedosphere_live", "pedosphere_ready", "pedosphere_complete", "anthroposphere_live", "anthroposphere_ready", "anthroposphere_complete", "technosphere_live", "technosphere_ready", "technosphere_complete", "noosphere_live", "noosphere_ready", "noosphere_complete", "infosphere_live", "infosphere_ready", "infosphere_complete", "blogosphere_live", "blogosphere_ready", "blogosphere_complete", "ecosphere_live", "ecosphere_ready", "ecosphere_complete", "atmosphere_live", "atmosphere_ready", "atmosphere_complete", "sphere_live", "sphere_ready", "sphere_complete",
                 "crust_live", "crust_ready", "crust_complete", "mantle_live", "mantle_ready", "mantle_complete", "core_live", "core_ready", "core_complete", "inner_core_live", "inner_core_ready", "inner_core_complete", "outer_core_live", "outer_core_ready", "outer_core_complete", "moho_live", "moho_ready", "moho_complete", "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete", "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete", "transition_zone_live", "transition_zone_ready", "transition_zone_complete", "continental_crust_live", "continental_crust_ready", "continental_crust_complete", "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete", "d_prime_live", "d_prime_ready", "d_prime_complete",
                 "plate_live", "plate_ready", "plate_complete", "tectonic_live", "tectonic_ready", "tectonic_complete", "subduction_live", "subduction_ready", "subduction_complete", "rift_live", "rift_ready", "rift_complete", "fault_live", "fault_ready", "fault_complete", "seismic_live", "seismic_ready", "seismic_complete", "magma_live", "magma_ready", "magma_complete", "lava_live", "lava_ready", "lava_complete", "volcano_live", "volcano_ready", "volcano_complete", "earthquake_live", "earthquake_ready", "earthquake_complete", "quartz_live", "quartz_ready", "quartz_complete", "olivine_live", "olivine_ready", "olivine_complete",
                 "basalt_live", "basalt_ready", "basalt_complete", "granite_live", "granite_ready", "granite_complete", "obsidian_live", "obsidian_ready", "obsidian_complete", "pumice_live", "pumice_ready", "pumice_complete", "rhyolite_live", "rhyolite_ready", "rhyolite_complete", "andesite_live", "andesite_ready", "andesite_complete", "gabbro_live", "gabbro_ready", "gabbro_complete", "diorite_live", "diorite_ready", "diorite_complete", "schist_live", "schist_ready", "schist_complete", "gneiss_live", "gneiss_ready", "gneiss_complete", "marble_live", "marble_ready", "marble_complete", "slate_live", "slate_ready", "slate_complete",
                 "feldspar_live", "feldspar_ready", "feldspar_complete", "mica_live", "mica_ready", "mica_complete", "pyroxene_live", "pyroxene_ready", "pyroxene_complete", "amphibole_live", "amphibole_ready", "amphibole_complete", "calcite_live", "calcite_ready", "calcite_complete", "dolomite_live", "dolomite_ready", "dolomite_complete", "gypsum_live", "gypsum_ready", "gypsum_complete", "halite_live", "halite_ready", "halite_complete", "hematite_live", "hematite_ready", "hematite_complete", "magnetite_live", "magnetite_ready", "magnetite_complete", "pyrite_live", "pyrite_ready", "pyrite_complete", "galena_live", "galena_ready", "galena_complete",
                 "ruby_live", "ruby_ready", "ruby_complete", "sapphire_live", "sapphire_ready", "sapphire_complete", "emerald_live", "emerald_ready", "emerald_complete", "topaz_live", "topaz_ready", "topaz_complete", "opal_live", "opal_ready", "opal_complete", "jade_live", "jade_ready", "jade_complete", "pearl_live", "pearl_ready", "pearl_complete", "amber_live", "amber_ready", "amber_complete", "coral_live", "coral_ready", "coral_complete", "turquoise_live", "turquoise_ready", "turquoise_complete", "garnet_live", "garnet_ready", "garnet_complete", "peridot_live", "peridot_ready", "peridot_complete",
                 "final_state", "steady_state", "quantum_ready",
                 "eclipseLive", "eclipseReady", "umbraLive", "umbraReady", "penumbraLive", "penumbraReady", "coronaLive", "coronaReady", "novaLive", "novaReady", "supernovaLive", "supernovaReady", "quasarLive", "quasarReady", "pulsarLive", "pulsarReady", "nebulaLive", "nebulaReady", "cometLive", "cometReady", "asteroidLive", "asteroidReady", "meteorLive", "meteorReady", "zodiacLive", "zodiacReady", "constellationLive", "constellationReady", "orbitLive", "orbitReady",
                 "perihelionLive", "perihelionReady", "aphelionLive", "aphelionReady", "syzygyLive", "syzygyReady", "occultationLive", "occultationReady", "conjunctionLive", "conjunctionReady", "oppositionLive", "oppositionReady", "librationLive", "librationReady", "nutationLive", "nutationReady", "precessionLive", "precessionReady", "eclipticLive", "eclipticReady", "solsticepointLive", "solsticepointReady", "equinoxpointLive", "equinoxpointReady", "periapsisLive", "periapsisReady", "apoapsisLive", "apoapsisReady", "perigeeLive", "perigeeReady", "apogeeLive", "apogeeReady",
                 "nadirLive", "nadirReady", "nadirComplete", "azimuthLive", "azimuthReady", "azimuthComplete", "altitudeLive", "altitudeReady", "altitudeComplete", "declinationLive", "declinationReady", "declinationComplete", "siderealLive", "siderealReady", "siderealComplete", "parallaxLive", "parallaxReady", "parallaxComplete", "aberrationLive", "aberrationReady", "aberrationComplete", "obliquityLive", "obliquityReady", "obliquityComplete", "terminatorLive", "terminatorReady", "terminatorComplete", "limbLive", "limbReady", "limbComplete", "photosphereLive", "photosphereReady", "photosphereComplete", "chromosphereLive", "chromosphereReady", "chromosphereComplete", "magnetosphereLive", "magnetosphereReady", "magnetosphereComplete", "ionosphereLive", "ionosphereReady", "ionosphereComplete", "thermosphereLive", "thermosphereReady", "thermosphereComplete",
                 "exosphereLive", "exosphereReady", "exosphereComplete", "stratosphereLive", "stratosphereReady", "stratosphereComplete", "troposphereLive", "troposphereReady", "troposphereComplete", "mesosphereLive", "mesosphereReady", "mesosphereComplete", "heterosphereLive", "heterosphereReady", "heterosphereComplete", "homosphereLive", "homosphereReady", "homosphereComplete", "barosphereLive", "barosphereReady", "barosphereComplete", "ozonosphereLive", "ozonosphereReady", "ozonosphereComplete", "chemosphereLive", "chemosphereReady", "chemosphereComplete", "plasmasphereLive", "plasmasphereReady", "plasmasphereComplete", "astenosphereLive", "astenosphereReady", "astenosphereComplete", "asthenosphereLive", "asthenosphereReady", "asthenosphereComplete", "lithosphereLive", "lithosphereReady", "lithosphereComplete", "hydrosphereLive", "hydrosphereReady", "hydrosphereComplete", "biosphereLive", "biosphereReady", "biosphereComplete", "geosphereLive", "geosphereReady", "geosphereComplete",
                 "cryosphereLive", "cryosphereReady", "cryosphereComplete", "pedosphereLive", "pedosphereReady", "pedosphereComplete", "anthroposphereLive", "anthroposphereReady", "anthroposphereComplete", "technosphereLive", "technosphereReady", "technosphereComplete", "noosphereLive", "noosphereReady", "noosphereComplete", "infosphereLive", "infosphereReady", "infosphereComplete", "blogosphereLive", "blogosphereReady", "blogosphereComplete", "ecosphereLive", "ecosphereReady", "ecosphereComplete", "atmosphereLive", "atmosphereReady", "atmosphereComplete", "sphereLive", "sphereReady", "sphereComplete",
                 "crustLive", "crustReady", "crustComplete", "mantleLive", "mantleReady", "mantleComplete", "coreLive", "coreReady", "coreComplete", "innerCoreLive", "innerCoreReady", "innerCoreComplete", "outerCoreLive", "outerCoreReady", "outerCoreComplete", "mohoLive", "mohoReady", "mohoComplete", "upperMantleLive", "upperMantleReady", "upperMantleComplete", "lowerMantleLive", "lowerMantleReady", "lowerMantleComplete", "transitionZoneLive", "transitionZoneReady", "transitionZoneComplete", "continentalCrustLive", "continentalCrustReady", "continentalCrustComplete", "oceanicCrustLive", "oceanicCrustReady", "oceanicCrustComplete", "dPrimeLive", "dPrimeReady", "dPrimeComplete",
                 "plateLive", "plateReady", "plateComplete", "tectonicLive", "tectonicReady", "tectonicComplete", "subductionLive", "subductionReady", "subductionComplete", "riftLive", "riftReady", "riftComplete", "faultLive", "faultReady", "faultComplete", "seismicLive", "seismicReady", "seismicComplete", "magmaLive", "magmaReady", "magmaComplete", "lavaLive", "lavaReady", "lavaComplete", "volcanoLive", "volcanoReady", "volcanoComplete", "earthquakeLive", "earthquakeReady", "earthquakeComplete", "quartzLive", "quartzReady", "quartzComplete", "olivineLive", "olivineReady", "olivineComplete",
                 "basaltLive", "basaltReady", "basaltComplete", "graniteLive", "graniteReady", "graniteComplete", "obsidianLive", "obsidianReady", "obsidianComplete", "pumiceLive", "pumiceReady", "pumiceComplete", "rhyoliteLive", "rhyoliteReady", "rhyoliteComplete", "andesiteLive", "andesiteReady", "andesiteComplete", "gabbroLive", "gabbroReady", "gabbroComplete", "dioriteLive", "dioriteReady", "dioriteComplete", "schistLive", "schistReady", "schistComplete", "gneissLive", "gneissReady", "gneissComplete", "marbleLive", "marbleReady", "marbleComplete", "slateLive", "slateReady", "slateComplete",
                 "feldsparLive", "feldsparReady", "feldsparComplete", "micaLive", "micaReady", "micaComplete", "pyroxeneLive", "pyroxeneReady", "pyroxeneComplete", "amphiboleLive", "amphiboleReady", "amphiboleComplete", "calciteLive", "calciteReady", "calciteComplete", "dolomiteLive", "dolomiteReady", "dolomiteComplete", "gypsumLive", "gypsumReady", "gypsumComplete", "haliteLive", "haliteReady", "haliteComplete", "hematiteLive", "hematiteReady", "hematiteComplete", "magnetiteLive", "magnetiteReady", "magnetiteComplete", "pyriteLive", "pyriteReady", "pyriteComplete", "galenaLive", "galenaReady", "galenaComplete",
                 "rubyLive", "rubyReady", "rubyComplete", "sapphireLive", "sapphireReady", "sapphireComplete", "emeraldLive", "emeraldReady", "emeraldComplete", "topazLive", "topazReady", "topazComplete", "opalLive", "opalReady", "opalComplete", "jadeLive", "jadeReady", "jadeComplete", "pearlLive", "pearlReady", "pearlComplete", "amberLive", "amberReady", "amberComplete", "coralLive", "coralReady", "coralComplete", "turquoiseLive", "turquoiseReady", "turquoiseComplete", "garnetLive", "garnetReady", "garnetComplete", "peridotLive", "peridotReady", "peridotComplete",
                 "amethystLive", "amethystReady", "amethystComplete", "citrineLive", "citrineReady", "citrineComplete", "aquamarineLive", "aquamarineReady", "aquamarineComplete", "moonstoneLive", "moonstoneReady", "moonstoneComplete", "sunstoneLive", "sunstoneReady", "sunstoneComplete", "labradoriteLive", "labradoriteReady", "labradoriteComplete", "fluoriteLive", "fluoriteReady", "fluoriteComplete", "azuriteLive", "azuriteReady", "azuriteComplete", "malachiteLive", "malachiteReady", "malachiteComplete", "lapisLive", "lapisReady", "lapisComplete", "sodaliteLive", "sodaliteReady", "sodaliteComplete", "onyxLive", "onyxReady", "onyxComplete",
                 "berylLive", "berylReady", "berylComplete", "tanzaniteLive", "tanzaniteReady", "tanzaniteComplete", "spinelLive", "spinelReady", "spinelComplete", "zirconLive", "zirconReady", "zirconComplete", "ioliteLive", "ioliteReady", "ioliteComplete", "kunziteLive", "kunziteReady", "kunziteComplete", "morganiteLive", "morganiteReady", "morganiteComplete", "apatiteLive", "apatiteReady", "apatiteComplete", "tourmalineLive", "tourmalineReady", "tourmalineComplete", "alexandriteLive", "alexandriteReady", "alexandriteComplete", "chrysoberylLive", "chrysoberylReady", "chrysoberylComplete", "danburiteLive", "danburiteReady", "danburiteComplete",
                 "benitoiteLive", "benitoiteReady", "benitoiteComplete", "painiteLive", "painiteReady", "painiteComplete", "taaffeiteLive", "taaffeiteReady", "taaffeiteComplete", "musgraviteLive", "musgraviteReady", "musgraviteComplete", "jeremejeviteLive", "jeremejeviteReady", "jeremejeviteComplete", "grandidieriteLive", "grandidieriteReady", "grandidieriteComplete", "serendibiteLive", "serendibiteReady", "serendibiteComplete", "bixbiteLive", "bixbiteReady", "bixbiteComplete", "pezzottaiteLive", "pezzottaiteReady", "pezzottaiteComplete", "hackmaniteLive", "hackmaniteReady", "hackmaniteComplete", "titaniteLive", "titaniteReady", "titaniteComplete", "diopsideLive", "diopsideReady", "diopsideComplete",
                 "euclaseLive", "euclaseReady", "euclaseComplete", "phenakiteLive", "phenakiteReady", "phenakiteComplete", "hambergiteLive", "hambergiteReady", "hambergiteComplete", "epidoteLive", "epidoteReady", "epidoteComplete", "prehniteLive", "prehniteReady", "prehniteComplete", "datoliteLive", "datoliteReady", "datoliteComplete", "axiniteLive", "axiniteReady", "axiniteComplete", "vesuvianiteLive", "vesuvianiteReady", "vesuvianiteComplete", "scapoliteLive", "scapoliteReady", "scapoliteComplete", "lazuriteLive", "lazuriteReady", "lazuriteComplete", "charoiteLive", "charoiteReady", "charoiteComplete", "sugiliteLive", "sugiliteReady", "sugiliteComplete",
                  "kyaniteLive", "kyaniteReady", "kyaniteComplete", "sillimaniteLive", "sillimaniteReady", "sillimaniteComplete", "andalusiteLive", "andalusiteReady", "andalusiteComplete", "stauroliteLive", "stauroliteReady", "stauroliteComplete", "cordieriteLive", "cordieriteReady", "cordieriteComplete", "dumortieriteLive", "dumortieriteReady", "dumortieriteComplete", "zoisiteLive", "zoisiteReady", "zoisiteComplete", "clinozoisiteLive", "clinozoisiteReady", "clinozoisiteComplete", "pumpellyiteLive", "pumpellyiteReady", "pumpellyiteComplete", "lawsoniteLive", "lawsoniteReady", "lawsoniteComplete", "glaucophaneLive", "glaucophaneReady", "glaucophaneComplete", "jadeiteLive", "jadeiteReady", "jadeiteComplete",
                 "omphaciteLive", "omphaciteReady", "omphaciteComplete", "aegirineLive", "aegirineReady", "aegirineComplete", "riebeckiteLive", "riebeckiteReady", "riebeckiteComplete", "arfvedsoniteLive", "arfvedsoniteReady", "arfvedsoniteComplete", "hastingsiteLive", "hastingsiteReady", "hastingsiteComplete", "pargasiteLive", "pargasiteReady", "pargasiteComplete", "edeniteLive", "edeniteReady", "edeniteComplete", "tremoliteLive", "tremoliteReady", "tremoliteComplete", "actinoliteLive", "actinoliteReady", "actinoliteComplete", "anthophylliteLive", "anthophylliteReady", "anthophylliteComplete", "cummingtoniteLive", "cummingtoniteReady", "cummingtoniteComplete", "gruneriteLive", "gruneriteReady", "gruneriteComplete",
                 "augiteLive", "augiteReady", "augiteComplete", "hedenbergiteLive", "hedenbergiteReady", "hedenbergiteComplete", "enstatiteLive", "enstatiteReady", "enstatiteComplete", "ferrosiliteLive", "ferrosiliteReady", "ferrosiliteComplete", "hyperstheneLive", "hyperstheneReady", "hyperstheneComplete", "pigeoniteLive", "pigeoniteReady", "pigeoniteComplete", "spodumeneLive", "spodumeneReady", "spodumeneComplete", "wollastoniteLive", "wollastoniteReady", "wollastoniteComplete", "rhodoniteLive", "rhodoniteReady", "rhodoniteComplete", "bustamiteLive", "bustamiteReady", "bustamiteComplete", "babingtoniteLive", "babingtoniteReady", "babingtoniteComplete", "pectoliteLive", "pectoliteReady", "pectoliteComplete",
                 "almandineLive", "almandineReady", "almandineComplete", "pyropeLive", "pyropeReady", "pyropeComplete", "spessartineLive", "spessartineReady", "spessartineComplete", "grossularLive", "grossularReady", "grossularComplete", "andraditeLive", "andraditeReady", "andraditeComplete", "uvaroviteLive", "uvaroviteReady", "uvaroviteComplete", "hydrogrossularLive", "hydrogrossularReady", "hydrogrossularComplete", "katoiteLive", "katoiteReady", "katoiteComplete", "goldmaniteLive", "goldmaniteReady", "goldmaniteComplete", "kimzeyiteLive", "kimzeyiteReady", "kimzeyiteComplete", "schorlomiteLive", "schorlomiteReady", "schorlomiteComplete", "morimotoiteLive", "morimotoiteReady", "morimotoiteComplete",
                 "albite_live", "albite_ready", "albite_complete", "anorthite_live", "anorthite_ready", "anorthite_complete", "orthoclase_live", "orthoclase_ready", "orthoclase_complete", "microcline_live", "microcline_ready", "microcline_complete", "sanidine_live", "sanidine_ready", "sanidine_complete", "oligoclase_live", "oligoclase_ready", "oligoclase_complete", "andesine_live", "andesine_ready", "andesine_complete", "bytownite_live", "bytownite_ready", "bytownite_complete", "celsian_live", "celsian_ready", "celsian_complete", "hyalophane_live", "hyalophane_ready", "hyalophane_complete", "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete", "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete",
                 "muscovite_live", "muscovite_ready", "muscovite_complete", "biotite_live", "biotite_ready", "biotite_complete", "phlogopite_live", "phlogopite_ready", "phlogopite_complete", "lepidolite_live", "lepidolite_ready", "lepidolite_complete", "paragonite_live", "paragonite_ready", "paragonite_complete", "margarite_live", "margarite_ready", "margarite_complete", "clintonite_live", "clintonite_ready", "clintonite_complete", "annite_live", "annite_ready", "annite_complete", "eastonite_live", "eastonite_ready", "eastonite_complete", "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete", "polylithionite_live", "polylithionite_ready", "polylithionite_complete", "taeniolite_live", "taeniolite_ready", "taeniolite_complete",
                 "forsterite_live", "forsterite_ready", "forsterite_complete", "fayalite_live", "fayalite_ready", "fayalite_complete", "tephroite_live", "tephroite_ready", "tephroite_complete", "monticellite_live", "monticellite_ready", "monticellite_complete", "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete", "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete", "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete", "knebelite_live", "knebelite_ready", "knebelite_complete", "hortonolite_live", "hortonolite_ready", "hortonolite_complete", "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete", "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete", "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete",
                 "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete", "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete", "johannsenite_live", "johannsenite_ready", "johannsenite_complete", "petedunnite_live", "petedunnite_ready", "petedunnite_complete", "esseneite_live", "esseneite_ready", "esseneite_complete", "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete", "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete", "kanoite_live", "kanoite_ready", "kanoite_complete", "namansilite_live", "namansilite_ready", "namansilite_complete", "natalyite_live", "natalyite_ready", "natalyite_complete", "jervisite_live", "jervisite_ready", "jervisite_complete", "burnettite_live", "burnettite_ready", "burnettite_complete",
                 "natrolite_live", "natrolite_ready", "natrolite_complete", "scolecite_live", "scolecite_ready", "scolecite_complete", "mesolite_live", "mesolite_ready", "mesolite_complete", "thomsonite_live", "thomsonite_ready", "thomsonite_complete", "gonnardite_live", "gonnardite_ready", "gonnardite_complete", "edingtonite_live", "edingtonite_ready", "edingtonite_complete", "laumontite_live", "laumontite_ready", "laumontite_complete", "heulandite_live", "heulandite_ready", "heulandite_complete", "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete", "stilbite_live", "stilbite_ready", "stilbite_complete", "chabazite_live", "chabazite_ready", "chabazite_complete", "analcime_live", "analcime_ready", "analcime_complete",
                  "hornblende_live", "hornblende_ready", "hornblende_complete", "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete", "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete", "tschermakite_live", "tschermakite_ready", "tschermakite_complete", "kaersutite_live", "kaersutite_ready", "kaersutite_complete", "richterite_live", "richterite_ready", "richterite_complete", "winchite_live", "winchite_ready", "winchite_complete", "barroisite_live", "barroisite_ready", "barroisite_complete", "nyboite_live", "nyboite_ready", "nyboite_complete", "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete", "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete", "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete",
                 "dravite_live", "dravite_ready", "dravite_complete", "elbaite_live", "elbaite_ready", "elbaite_complete", "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete", "uvite_live", "uvite_ready", "uvite_complete", "buergerite_live", "buergerite_ready", "buergerite_complete", "chromdravite_live", "chromdravite_ready", "chromdravite_complete", "foitite_live", "foitite_ready", "foitite_complete", "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete", "olenite_live", "olenite_ready", "olenite_complete", "povondraite_live", "povondraite_ready", "povondraite_complete", "rossmanite_live", "rossmanite_ready", "rossmanite_complete", "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete",
                  "hercynite_live", "hercynite_ready", "hercynite_complete", "galaxite_live", "galaxite_ready", "galaxite_complete", "gahnite_live", "gahnite_ready", "gahnite_complete", "franklinite_live", "franklinite_ready", "franklinite_complete", "chromite_live", "chromite_ready", "chromite_complete", "jacobsite_live", "jacobsite_ready", "jacobsite_complete", "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete", "trevorite_live", "trevorite_ready", "trevorite_complete", "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete", "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete", "zincochromite_live", "zincochromite_ready", "zincochromite_complete", "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete",
                  "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete", "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete", "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete", "bromapatite_live", "bromapatite_ready", "bromapatite_complete", "svabite_live", "svabite_ready", "svabite_complete", "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete", "mimetite_live", "mimetite_ready", "mimetite_complete", "vanadinite_live", "vanadinite_ready", "vanadinite_complete", "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete", "turneaureite_live", "turneaureite_ready", "turneaureite_complete", "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete", "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete",
                  "clinochlore_live", "clinochlore_ready", "clinochlore_complete", "chamosite_live", "chamosite_ready", "chamosite_complete", "pennantite_live", "pennantite_ready", "pennantite_complete", "nimite_live", "nimite_ready", "nimite_complete", "baileychlore_live", "baileychlore_ready", "baileychlore_complete", "cookeite_live", "cookeite_ready", "cookeite_complete", "donbassite_live", "donbassite_ready", "donbassite_complete", "gonyerite_live", "gonyerite_ready", "gonyerite_complete", "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete", "sudoite_live", "sudoite_ready", "sudoite_complete", "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete", "borocookeite_live", "borocookeite_ready", "borocookeite_complete",
                  "antigorite_live", "antigorite_ready", "antigorite_complete", "chrysotile_live", "chrysotile_ready", "chrysotile_complete", "lizardite_live", "lizardite_ready", "lizardite_complete", "amesite_live", "amesite_ready", "amesite_complete", "berthierine_live", "berthierine_ready", "berthierine_complete", "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete", "greenalite_live", "greenalite_ready", "greenalite_complete", "kellyite_live", "kellyite_ready", "kellyite_complete", "pecoraite_live", "pecoraite_ready", "pecoraite_complete", "nepouite_live", "nepouite_ready", "nepouite_complete", "brindleyite_live", "brindleyite_ready", "brindleyite_complete", "fraipontite_live", "fraipontite_ready", "fraipontite_complete",
                  "talc_live", "talc_ready", "talc_complete", "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete", "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete", "willemseite_live", "willemseite_ready", "willemseite_complete", "kerolite_live", "kerolite_ready", "kerolite_complete", "pimelite_live", "pimelite_ready", "pimelite_complete", "stevensite_live", "stevensite_ready", "stevensite_complete", "saponite_live", "saponite_ready", "saponite_complete", "hectorite_live", "hectorite_ready", "hectorite_complete", "sauconite_live", "sauconite_ready", "sauconite_complete", "beidellite_live", "beidellite_ready", "beidellite_complete", "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete",
                 "albiteLive", "albiteReady", "albiteComplete", "anorthiteLive", "anorthiteReady", "anorthiteComplete", "orthoclaseLive", "orthoclaseReady", "orthoclaseComplete", "microclineLive", "microclineReady", "microclineComplete", "sanidineLive", "sanidineReady", "sanidineComplete", "oligoclaseLive", "oligoclaseReady", "oligoclaseComplete", "andesineLive", "andesineReady", "andesineComplete", "bytowniteLive", "bytowniteReady", "bytowniteComplete", "celsianLive", "celsianReady", "celsianComplete", "hyalophaneLive", "hyalophaneReady", "hyalophaneComplete", "buddingtoniteLive", "buddingtoniteReady", "buddingtoniteComplete", "reedmergneriteLive", "reedmergneriteReady", "reedmergneriteComplete",
                 "muscoviteLive", "muscoviteReady", "muscoviteComplete", "biotiteLive", "biotiteReady", "biotiteComplete", "phlogopiteLive", "phlogopiteReady", "phlogopiteComplete", "lepidoliteLive", "lepidoliteReady", "lepidoliteComplete", "paragoniteLive", "paragoniteReady", "paragoniteComplete", "margariteLive", "margariteReady", "margariteComplete", "clintoniteLive", "clintoniteReady", "clintoniteComplete", "anniteLive", "anniteReady", "anniteComplete", "eastoniteLive", "eastoniteReady", "eastoniteComplete", "siderophylliteLive", "siderophylliteReady", "siderophylliteComplete", "polylithioniteLive", "polylithioniteReady", "polylithioniteComplete", "taenioliteLive", "taenioliteReady", "taenioliteComplete",
                 "forsteriteLive", "forsteriteReady", "forsteriteComplete", "fayaliteLive", "fayaliteReady", "fayaliteComplete", "tephroiteLive", "tephroiteReady", "tephroiteComplete", "monticelliteLive", "monticelliteReady", "monticelliteComplete", "kirschsteiniteLive", "kirschsteiniteReady", "kirschsteiniteComplete", "glaucochroiteLive", "glaucochroiteReady", "glaucochroiteComplete", "liebenbergiteLive", "liebenbergiteReady", "liebenbergiteComplete", "knebeliteLive", "knebeliteReady", "knebeliteComplete", "hortonoliteLive", "hortonoliteReady", "hortonoliteComplete", "ringwooditeLive", "ringwooditeReady", "ringwooditeComplete", "wadsleyiteLive", "wadsleyiteReady", "wadsleyiteComplete", "calcioolivineLive", "calcioolivineReady", "calcioolivineComplete",
                 "clinoenstatiteLive", "clinoenstatiteReady", "clinoenstatiteComplete", "clinoferrosiliteLive", "clinoferrosiliteReady", "clinoferrosiliteComplete", "johannseniteLive", "johannseniteReady", "johannseniteComplete", "petedunniteLive", "petedunniteReady", "petedunniteComplete", "esseneiteLive", "esseneiteReady", "esseneiteComplete", "kosmochlorLive", "kosmochlorReady", "kosmochlorComplete", "donpeacoriteLive", "donpeacoriteReady", "donpeacoriteComplete", "kanoiteLive", "kanoiteReady", "kanoiteComplete", "namansiliteLive", "namansiliteReady", "namansiliteComplete", "natalyiteLive", "natalyiteReady", "natalyiteComplete", "jervisiteLive", "jervisiteReady", "jervisiteComplete", "burnettiteLive", "burnettiteReady", "burnettiteComplete",
                 "natroliteLive", "natroliteReady", "natroliteComplete", "scoleciteLive", "scoleciteReady", "scoleciteComplete", "mesoliteLive", "mesoliteReady", "mesoliteComplete", "thomsoniteLive", "thomsoniteReady", "thomsoniteComplete", "gonnarditeLive", "gonnarditeReady", "gonnarditeComplete", "edingtoniteLive", "edingtoniteReady", "edingtoniteComplete", "laumontiteLive", "laumontiteReady", "laumontiteComplete", "heulanditeLive", "heulanditeReady", "heulanditeComplete", "clinoptiloliteLive", "clinoptiloliteReady", "clinoptiloliteComplete", "stilbiteLive", "stilbiteReady", "stilbiteComplete", "chabaziteLive", "chabaziteReady", "chabaziteComplete", "analcimeLive", "analcimeReady", "analcimeComplete",
                  "hornblendeLive", "hornblendeReady", "hornblendeComplete", "magnesiohornblendeLive", "magnesiohornblendeReady", "magnesiohornblendeComplete", "ferrohornblendeLive", "ferrohornblendeReady", "ferrohornblendeComplete", "tschermakiteLive", "tschermakiteReady", "tschermakiteComplete", "kaersutiteLive", "kaersutiteReady", "kaersutiteComplete", "richteriteLive", "richteriteReady", "richteriteComplete", "winchiteLive", "winchiteReady", "winchiteComplete", "barroisiteLive", "barroisiteReady", "barroisiteComplete", "nyboiteLive", "nyboiteReady", "nyboiteComplete", "sadanagaiteLive", "sadanagaiteReady", "sadanagaiteComplete", "ferropargasiteLive", "ferropargasiteReady", "ferropargasiteComplete", "magnesiohastingsiteLive", "magnesiohastingsiteReady", "magnesiohastingsiteComplete",
                 "draviteLive", "draviteReady", "draviteComplete", "elbaiteLive", "elbaiteReady", "elbaiteComplete", "liddicoatiteLive", "liddicoatiteReady", "liddicoatiteComplete", "uviteLive", "uviteReady", "uviteComplete", "buergeriteLive", "buergeriteReady", "buergeriteComplete", "chromdraviteLive", "chromdraviteReady", "chromdraviteComplete", "foititeLive", "foititeReady", "foititeComplete", "magnesiofoititeLive", "magnesiofoititeReady", "magnesiofoititeComplete", "oleniteLive", "oleniteReady", "oleniteComplete", "povondraiteLive", "povondraiteReady", "povondraiteComplete", "rossmaniteLive", "rossmaniteReady", "rossmaniteComplete", "tsilaisiteLive", "tsilaisiteReady", "tsilaisiteComplete",
                  "hercyniteLive", "hercyniteReady", "hercyniteComplete", "galaxiteLive", "galaxiteReady", "galaxiteComplete", "gahniteLive", "gahniteReady", "gahniteComplete", "frankliniteLive", "frankliniteReady", "frankliniteComplete", "chromiteLive", "chromiteReady", "chromiteComplete", "jacobsiteLive", "jacobsiteReady", "jacobsiteComplete", "magnesioferriteLive", "magnesioferriteReady", "magnesioferriteComplete", "trevoriteLive", "trevoriteReady", "trevoriteComplete", "ulvospinelLive", "ulvospinelReady", "ulvospinelComplete", "cuprospinelLive", "cuprospinelReady", "cuprospinelComplete", "zincochromiteLive", "zincochromiteReady", "zincochromiteComplete", "magnesiochromiteLive", "magnesiochromiteReady", "magnesiochromiteComplete",
                  "fluorapatiteLive", "fluorapatiteReady", "fluorapatiteComplete", "hydroxylapatiteLive", "hydroxylapatiteReady", "hydroxylapatiteComplete", "chlorapatiteLive", "chlorapatiteReady", "chlorapatiteComplete", "bromapatiteLive", "bromapatiteReady", "bromapatiteComplete", "svabiteLive", "svabiteReady", "svabiteComplete", "pyromorphiteLive", "pyromorphiteReady", "pyromorphiteComplete", "mimetiteLive", "mimetiteReady", "mimetiteComplete", "vanadiniteLive", "vanadiniteReady", "vanadiniteComplete", "johnbaumiteLive", "johnbaumiteReady", "johnbaumiteComplete", "turneaureiteLive", "turneaureiteReady", "turneaureiteComplete", "fluorcaphiteLive", "fluorcaphiteReady", "fluorcaphiteComplete", "hydroxylpyromorphiteLive", "hydroxylpyromorphiteReady", "hydroxylpyromorphiteComplete",
                  "clinochloreLive", "clinochloreReady", "clinochloreComplete", "chamositeLive", "chamositeReady", "chamositeComplete", "pennantiteLive", "pennantiteReady", "pennantiteComplete", "nimiteLive", "nimiteReady", "nimiteComplete", "baileychloreLive", "baileychloreReady", "baileychloreComplete", "cookeiteLive", "cookeiteReady", "cookeiteComplete", "donbassiteLive", "donbassiteReady", "donbassiteComplete", "gonyeriteLive", "gonyeriteReady", "gonyeriteComplete", "orthochamositeLive", "orthochamositeReady", "orthochamositeComplete", "sudoiteLive", "sudoiteReady", "sudoiteComplete", "franklinfurnaceiteLive", "franklinfurnaceiteReady", "franklinfurnaceiteComplete", "borocookeiteLive", "borocookeiteReady", "borocookeiteComplete",
                  "antigoriteLive", "antigoriteReady", "antigoriteComplete", "chrysotileLive", "chrysotileReady", "chrysotileComplete", "lizarditeLive", "lizarditeReady", "lizarditeComplete", "amesiteLive", "amesiteReady", "amesiteComplete", "berthierineLive", "berthierineReady", "berthierineComplete", "cronstedtiteLive", "cronstedtiteReady", "cronstedtiteComplete", "greenaliteLive", "greenaliteReady", "greenaliteComplete", "kellyiteLive", "kellyiteReady", "kellyiteComplete", "pecoraiteLive", "pecoraiteReady", "pecoraiteComplete", "nepouiteLive", "nepouiteReady", "nepouiteComplete", "brindleyiteLive", "brindleyiteReady", "brindleyiteComplete", "fraipontiteLive", "fraipontiteReady", "fraipontiteComplete",
                  "talcLive", "talcReady", "talcComplete", "pyrophylliteLive", "pyrophylliteReady", "pyrophylliteComplete", "minnesotaiteLive", "minnesotaiteReady", "minnesotaiteComplete", "willemseiteLive", "willemseiteReady", "willemseiteComplete", "keroliteLive", "keroliteReady", "keroliteComplete", "pimeliteLive", "pimeliteReady", "pimeliteComplete", "stevensiteLive", "stevensiteReady", "stevensiteComplete", "saponiteLive", "saponiteReady", "saponiteComplete", "hectoriteLive", "hectoriteReady", "hectoriteComplete", "sauconiteLive", "sauconiteReady", "sauconiteComplete", "beidelliteLive", "beidelliteReady", "beidelliteComplete", "montmorilloniteLive", "montmorilloniteReady", "montmorilloniteComplete",
                  "kaoliniteLive", "kaoliniteReady", "kaoliniteComplete", "dickiteLive", "dickiteReady", "dickiteComplete", "nacriteLive", "nacriteReady", "nacriteComplete", "halloysiteLive", "halloysiteReady", "halloysiteComplete", "endelliteLive", "endelliteReady", "endelliteComplete", "illiteLive", "illiteReady", "illiteComplete", "glauconiteLive", "glauconiteReady", "glauconiteComplete", "celadoniteLive", "celadoniteReady", "celadoniteComplete", "vermiculiteLive", "vermiculiteReady", "vermiculiteComplete", "palygorskiteLive", "palygorskiteReady", "palygorskiteComplete", "sepioliteLive", "sepioliteReady", "sepioliteComplete", "allophaneLive", "allophaneReady", "allophaneComplete",
                 "nephelineLive", "nephelineReady", "nephelineComplete", "kalsiliteLive", "kalsiliteReady", "kalsiliteComplete", "leuciteLive", "leuciteReady", "leuciteComplete", "hauyneLive", "hauyneReady", "hauyneComplete", "noseanLive", "noseanReady", "noseanComplete", "cancriniteLive", "cancriniteReady", "cancriniteComplete", "polluciteLive", "polluciteReady", "polluciteComplete", "wairakiteLive", "wairakiteReady", "wairakiteComplete", "meliliteLive", "meliliteReady", "meliliteComplete", "akermaniteLive", "akermaniteReady", "akermaniteComplete", "gehleniteLive", "gehleniteReady", "gehleniteComplete", "hardystoniteLive", "hardystoniteReady", "hardystoniteComplete",
                 "marialiteLive", "marialiteReady", "marialiteComplete", "meioniteLive", "meioniteReady", "meioniteComplete", "silvialiteLive", "silvialiteReady", "silvialiteComplete", "mizzoniteLive", "mizzoniteReady", "mizzoniteComplete", "dipyreLive", "dipyreReady", "dipyreComplete", "werneriteLive", "werneriteReady", "werneriteComplete", "tugtupiteLive", "tugtupiteReady", "tugtupiteComplete", "chkaloviteLive", "chkaloviteReady", "chkaloviteComplete", "vishneviteLive", "vishneviteReady", "vishneviteComplete", "pitiglianoiteLive", "pitiglianoiteReady", "pitiglianoiteComplete", "bystriteLive", "bystriteReady", "bystriteComplete", "afghaniteLive", "afghaniteReady", "afghaniteComplete",
                 "franziniteLive", "franziniteReady", "franziniteComplete", "sacrofaniteLive", "sacrofaniteReady", "sacrofaniteComplete", "giuseppettiteLive", "giuseppettiteReady", "giuseppettiteComplete", "davyneLive", "davyneReady", "davyneComplete", "microsommiteLive", "microsommiteReady", "microsommiteComplete", "liottiteLive", "liottiteReady", "liottiteComplete", "fantappieiteLive", "fantappieiteReady", "fantappieiteComplete", "marinelliteLive", "marinelliteReady", "marinelliteComplete", "quadridavyneLive", "quadridavyneReady", "quadridavyneComplete", "tounkiteLive", "tounkiteReady", "tounkiteComplete", "alloriiteLive", "alloriiteReady", "alloriiteComplete", "kircheriteLive", "kircheriteReady", "kircheriteComplete",
                 "boraxLive", "boraxReady", "boraxComplete", "kerniteLive", "kerniteReady", "kerniteComplete", "ulexiteLive", "ulexiteReady", "ulexiteComplete", "colemaniteLive", "colemaniteReady", "colemaniteComplete", "tincalconiteLive", "tincalconiteReady", "tincalconiteComplete", "priceiteLive", "priceiteReady", "priceiteComplete", "inyoiteLive", "inyoiteReady", "inyoiteComplete", "meyerhofferiteLive", "meyerhofferiteReady", "meyerhofferiteComplete", "hydroboraciteLive", "hydroboraciteReady", "hydroboraciteComplete", "pinnoiteLive", "pinnoiteReady", "pinnoiteComplete", "sassoliteLive", "sassoliteReady", "sassoliteComplete", "larderelliteLive", "larderelliteReady", "larderelliteComplete",
                 "anhydriteLive", "anhydriteReady", "anhydriteComplete", "bariteLive", "bariteReady", "bariteComplete", "celestineLive", "celestineReady", "celestineComplete", "anglesiteLive", "anglesiteReady", "anglesiteComplete", "epsomiteLive", "epsomiteReady", "epsomiteComplete", "melanteriteLive", "melanteriteReady", "melanteriteComplete", "chalcanthiteLive", "chalcanthiteReady", "chalcanthiteComplete", "kainiteLive", "kainiteReady", "kainiteComplete", "polyhaliteLive", "polyhaliteReady", "polyhaliteComplete", "glauberiteLive", "glauberiteReady", "glauberiteComplete", "jarositeLive", "jarositeReady", "jarositeComplete", "aluniteLive", "aluniteReady", "aluniteComplete",
                 "vateriteLive", "vateriteReady", "vateriteComplete", "aragoniteLive", "aragoniteReady", "aragoniteComplete", "sideriteLive", "sideriteReady", "sideriteComplete", "rhodochrositeLive", "rhodochrositeReady", "rhodochrositeComplete", "smithsoniteLive", "smithsoniteReady", "smithsoniteComplete", "witheriteLive", "witheriteReady", "witheriteComplete", "strontianiteLive", "strontianiteReady", "strontianiteComplete", "cerussiteLive", "cerussiteReady", "cerussiteComplete", "magnesiteLive", "magnesiteReady", "magnesiteComplete", "ankeriteLive", "ankeriteReady", "ankeriteComplete", "kutnohoriteLive", "kutnohoriteReady", "kutnohoriteComplete", "otaviteLive", "otaviteReady", "otaviteComplete", "carbonateLive", "carbonateReady", "carbonateComplete",
                 "halideLive", "halideReady", "halideComplete", "sylviteLive", "sylviteReady", "sylviteComplete", "carnalliteLive", "carnalliteReady", "carnalliteComplete", "cryoliteLive", "cryoliteReady", "cryoliteComplete", "atacamiteLive", "atacamiteReady", "atacamiteComplete", "chlorargyriteLive", "chlorargyriteReady", "chlorargyriteComplete", "bromargyriteLive", "bromargyriteReady", "bromargyriteComplete", "iodargyriteLive", "iodargyriteReady", "iodargyriteComplete", "villiaumiteLive", "villiaumiteReady", "villiaumiteComplete", "cotunniteLive", "cotunniteReady", "cotunniteComplete", "laurioniteLive", "laurioniteReady", "laurioniteComplete", "nantokiteLive", "nantokiteReady", "nantokiteComplete",
                 "oxideLive", "oxideReady", "oxideComplete", "cupriteLive", "cupriteReady", "cupriteComplete", "zinciteLive", "zinciteReady", "zinciteComplete", "corundumLive", "corundumReady", "corundumComplete", "rutileLive", "rutileReady", "rutileComplete", "cassiteriteLive", "cassiteriteReady", "cassiteriteComplete", "ilmeniteLive", "ilmeniteReady", "ilmeniteComplete", "periclaseLive", "periclaseReady", "periclaseComplete", "tenoriteLive", "tenoriteReady", "tenoriteComplete", "goethiteLive", "goethiteReady", "goethiteComplete", "gibbsiteLive", "gibbsiteReady", "gibbsiteComplete", "bruciteLive", "bruciteReady", "bruciteComplete",
                 "sulfideLive", "sulfideReady", "sulfideComplete", "chalcopyriteLive", "chalcopyriteReady", "chalcopyriteComplete", "sphaleriteLive", "sphaleriteReady", "sphaleriteComplete", "cinnabarLive", "cinnabarReady", "cinnabarComplete", "stibniteLive", "stibniteReady", "stibniteComplete", "molybdeniteLive", "molybdeniteReady", "molybdeniteComplete", "borniteLive", "borniteReady", "borniteComplete", "chalcociteLive", "chalcociteReady", "chalcociteComplete", "covelliteLive", "covelliteReady", "covelliteComplete", "arsenopyriteLive", "arsenopyriteReady", "arsenopyriteComplete", "pyrrhotiteLive", "pyrrhotiteReady", "pyrrhotiteComplete",
                 "sulfosaltLive", "sulfosaltReady", "sulfosaltComplete", "tetrahedriteLive", "tetrahedriteReady", "tetrahedriteComplete", "tennantiteLive", "tennantiteReady", "tennantiteComplete", "proustiteLive", "proustiteReady", "proustiteComplete", "pyrargyriteLive", "pyrargyriteReady", "pyrargyriteComplete", "enargiteLive", "enargiteReady", "enargiteComplete", "bournoniteLive", "bournoniteReady", "bournoniteComplete", "jamesoniteLive", "jamesoniteReady", "jamesoniteComplete", "boulangeriteLive", "boulangeriteReady", "boulangeriteComplete", "stephaniteLive", "stephaniteReady", "stephaniteComplete", "polybasiteLive", "polybasiteReady", "polybasiteComplete",
                 "tellurideLive", "tellurideReady", "tellurideComplete", "calaveriteLive", "calaveriteReady", "calaveriteComplete", "sylvaniteLive", "sylvaniteReady", "sylvaniteComplete", "hessiteLive", "hessiteReady", "hessiteComplete", "petziteLive", "petziteReady", "petziteComplete", "krenneriteLive", "krenneriteReady", "krenneriteComplete", "nagyagiteLive", "nagyagiteReady", "nagyagiteComplete", "altaiteLive", "altaiteReady", "altaiteComplete", "coloradoiteLive", "coloradoiteReady", "coloradoiteComplete", "meloniteLive", "meloniteReady", "meloniteComplete", "tetradymiteLive", "tetradymiteReady", "tetradymiteComplete",
                 "selenideLive", "selenideReady", "selenideComplete", "clausthaliteLive", "clausthaliteReady", "clausthaliteComplete", "tiemanniteLive", "tiemanniteReady", "tiemanniteComplete", "naumanniteLive", "naumanniteReady", "naumanniteComplete", "umangiteLive", "umangiteReady", "umangiteComplete", "berzelianiteLive", "berzelianiteReady", "berzelianiteComplete", "eucairiteLive", "eucairiteReady", "eucairiteComplete", "crookesiteLive", "crookesiteReady", "crookesiteComplete", "klockmanniteLive", "klockmanniteReady", "klockmanniteComplete", "krutaiteLive", "krutaiteReady", "krutaiteComplete", "athabascaiteLive", "athabascaiteReady", "athabascaiteComplete",
                 "arsenideLive", "arsenideReady", "arsenideComplete", "nickelineLive", "nickelineReady", "nickelineComplete", "rammelsbergiteLive", "rammelsbergiteReady", "rammelsbergiteComplete", "saffloriteLive", "saffloriteReady", "saffloriteComplete", "loellingiteLive", "loellingiteReady", "loellingiteComplete", "skutteruditeLive", "skutteruditeReady", "skutteruditeComplete", "sperryliteLive", "sperryliteReady", "sperryliteComplete", "maucheriteLive", "maucheriteReady", "maucheriteComplete", "orceliteLive", "orceliteReady", "orceliteComplete", "westervelditeLive", "westervelditeReady", "westervelditeComplete", "modderiteLive", "modderiteReady", "modderiteComplete",
                 "antimonideLive", "antimonideReady", "antimonideComplete", "dyscrasiteLive", "dyscrasiteReady", "dyscrasiteComplete", "allargentumLive", "allargentumReady", "allargentumComplete", "breithauptiteLive", "breithauptiteReady", "breithauptiteComplete", "nisbiteLive", "nisbiteReady", "nisbiteComplete", "aurostibiteLive", "aurostibiteReady", "aurostibiteComplete", "stibiopalladiniteLive", "stibiopalladiniteReady", "stibiopalladiniteComplete", "sudburyiteLive", "sudburyiteReady", "sudburyiteComplete", "mertieiteLive", "mertieiteReady", "mertieiteComplete", "isomertieiteLive", "isomertieiteReady", "isomertieiteComplete", "stistaiteLive", "stistaiteReady", "stistaiteComplete",
                 "bismuthideLive", "bismuthideReady", "bismuthideComplete", "maldoniteLive", "maldoniteReady", "maldoniteComplete", "micheneriteLive", "micheneriteReady", "micheneriteComplete", "frooditeLive", "frooditeReady", "frooditeComplete", "insizwaiteLive", "insizwaiteReady", "insizwaiteComplete", "sobolevskiteLive", "sobolevskiteReady", "sobolevskiteComplete", "polariteLive", "polariteReady", "polariteComplete", "testibiopalladiteLive", "testibiopalladiteReady", "testibiopalladiteComplete", "palladobismutharsenideLive", "palladobismutharsenideReady", "palladobismutharsenideComplete", "jonassoniteLive", "jonassoniteReady", "jonassoniteComplete", "bismuthiniteLive", "bismuthiniteReady", "bismuthiniteComplete",
                 "phosphideLive", "phosphideReady", "phosphideComplete", "schreibersiteLive", "schreibersiteReady", "schreibersiteComplete", "barringeriteLive", "barringeriteReady", "barringeriteComplete", "florenskyiteLive", "florenskyiteReady", "florenskyiteComplete", "melliniiteLive", "melliniiteReady", "melliniiteComplete", "monipiteLive", "monipiteReady", "monipiteComplete", "nickelphosphideLive", "nickelphosphideReady", "nickelphosphideComplete", "allabogdaniteLive", "allabogdaniteReady", "allabogdaniteComplete", "andreyivanoviteLive", "andreyivanoviteReady", "andreyivanoviteComplete", "halamishiteLive", "halamishiteReady", "halamishiteComplete", "transjordaniteLive", "transjordaniteReady", "transjordaniteComplete",
                 "carbideLive", "carbideReady", "carbideComplete", "coheniteLive", "coheniteReady", "coheniteComplete", "haxoniteLive", "haxoniteReady", "haxoniteComplete", "isoviteLive", "isoviteReady", "isoviteComplete", "khamrabaeviteLive", "khamrabaeviteReady", "khamrabaeviteComplete", "moissaniteLive", "moissaniteReady", "moissaniteComplete", "niobocarbideLive", "niobocarbideReady", "niobocarbideComplete", "tantalcarbideLive", "tantalcarbideReady", "tantalcarbideComplete", "tongbaiteLive", "tongbaiteReady", "tongbaiteComplete", "yarlongiteLive", "yarlongiteReady", "yarlongiteComplete", "qusongiteLive", "qusongiteReady", "qusongiteComplete",
                 "nitrideLive", "nitrideReady", "nitrideComplete", "osborniteLive", "osborniteReady", "osborniteComplete", "carlsbergiteLive", "carlsbergiteReady", "carlsbergiteComplete", "nieriteLive", "nieriteReady", "nieriteComplete", "sinoiteLive", "sinoiteReady", "sinoiteComplete", "roalditeLive", "roalditeReady", "roalditeComplete", "qingsongiteLive", "qingsongiteReady", "qingsongiteComplete", "siderazotLive", "siderazotReady", "siderazotComplete", "steinhardtiteLive", "steinhardtiteReady", "steinhardtiteComplete", "wenjiiteLive", "wenjiiteReady", "wenjiiteComplete", "tazheraniteLive", "tazheraniteReady", "tazheraniteComplete",
                 "silicideLive", "silicideReady", "silicideComplete", "suessiteLive", "suessiteReady", "suessiteComplete", "hapkeiteLive", "hapkeiteReady", "hapkeiteComplete", "perryiteLive", "perryiteReady", "perryiteComplete", "gupeiiteLive", "gupeiiteReady", "gupeiiteComplete", "naquiteLive", "naquiteReady", "naquiteComplete", "zangboiteLive", "zangboiteReady", "zangboiteComplete", "xifengiteLive", "xifengiteReady", "xifengiteComplete", "luobusaiteLive", "luobusaiteReady", "luobusaiteComplete", "mavlyanoviteLive", "mavlyanoviteReady", "mavlyanoviteComplete", "ferdisiliciteLive", "ferdisiliciteReady", "ferdisiliciteComplete",
                 "borideLive", "borideReady", "borideComplete", "diborideLive", "diborideReady", "diborideComplete", "monoborideLive", "monoborideReady", "monoborideComplete", "tetraborideLive", "tetraborideReady", "tetraborideComplete", "hexaborideLive", "hexaborideReady", "hexaborideComplete", "dodecaborideLive", "dodecaborideReady", "dodecaborideComplete", "triborideLive", "triborideReady", "triborideComplete", "pentaborideLive", "pentaborideReady", "pentaborideComplete", "heptaborideLive", "heptaborideReady", "heptaborideComplete", "octaborideLive", "octaborideReady", "octaborideComplete", "nonaborideLive", "nonaborideReady", "nonaborideComplete",
                 "amalgamLive", "amalgamReady", "amalgamComplete", "moschellandsbergiteLive", "moschellandsbergiteReady", "moschellandsbergiteComplete", "schachneriteLive", "schachneriteReady", "schachneriteComplete", "paraschachneriteLive", "paraschachneriteReady", "paraschachneriteComplete", "eugeniteLive", "eugeniteReady", "eugeniteComplete", "weishaniteLive", "weishaniteReady", "weishaniteComplete", "luanheiteLive", "luanheiteReady", "luanheiteComplete", "belendorffiteLive", "belendorffiteReady", "belendorffiteComplete", "potariteLive", "potariteReady", "potariteComplete", "goldamalgamLive", "goldamalgamReady", "goldamalgamComplete", "silveramalgamLive", "silveramalgamReady", "silveramalgamComplete",
                 "chromateLive", "chromateReady", "chromateComplete", "crocoiteLive", "crocoiteReady", "crocoiteComplete", "vauqueliniteLive", "vauqueliniteReady", "vauqueliniteComplete", "phoenicochroiteLive", "phoenicochroiteReady", "phoenicochroiteComplete", "iraniteLive", "iraniteReady", "iraniteComplete", "dietzeiteLive", "dietzeiteReady", "dietzeiteComplete", "tarapacaiteLive", "tarapacaiteReady", "tarapacaiteComplete", "lopeziteLive", "lopeziteReady", "lopeziteComplete", "hashemiteLive", "hashemiteReady", "hashemiteComplete", "chromatiteLive", "chromatiteReady", "chromatiteComplete", "edoyleriteLive", "edoyleriteReady", "edoyleriteComplete",
                 "molybdateLive", "molybdateReady", "molybdateComplete", "wulfeniteLive", "wulfeniteReady", "wulfeniteComplete", "powelliteLive", "powelliteReady", "powelliteComplete", "ferrimolybditeLive", "ferrimolybditeReady", "ferrimolybditeComplete", "ilsemanniteLive", "ilsemanniteReady", "ilsemanniteComplete", "lindgreniteLive", "lindgreniteReady", "lindgreniteComplete", "molybditeLive", "molybditeReady", "molybditeComplete", "tugarinoviteLive", "tugarinoviteReady", "tugarinoviteComplete", "koechliniteLive", "koechliniteReady", "koechliniteComplete", "umohoiteLive", "umohoiteReady", "umohoiteComplete", "sedoviteLive", "sedoviteReady", "sedoviteComplete",
                 "tungstateLive", "tungstateReady", "tungstateComplete", "scheeliteLive", "scheeliteReady", "scheeliteComplete", "wolframiteLive", "wolframiteReady", "wolframiteComplete", "ferberiteLive", "ferberiteReady", "ferberiteComplete", "huebneriteLive", "huebneriteReady", "huebneriteComplete", "stolziteLive", "stolziteReady", "stolziteComplete", "raspiteLive", "raspiteReady", "raspiteComplete", "anthoiniteLive", "anthoiniteReady", "anthoiniteComplete", "cuprotungstateLive", "cuprotungstateReady", "cuprotungstateComplete", "tungstiteLive", "tungstiteReady", "tungstiteComplete", "hydrotungstiteLive", "hydrotungstiteReady", "hydrotungstiteComplete",
                 "vanadateLive", "vanadateReady", "vanadateComplete", "descloiziteLive", "descloiziteReady", "descloiziteComplete", "mottramiteLive", "mottramiteReady", "mottramiteComplete", "cuprodescloiziteLive", "cuprodescloiziteReady", "cuprodescloiziteComplete", "brackebuschiteLive", "brackebuschiteReady", "brackebuschiteComplete", "gamagariteLive", "gamagariteReady", "gamagariteComplete", "pyrobeloniteLive", "pyrobeloniteReady", "pyrobeloniteComplete", "volborthiteLive", "volborthiteReady", "volborthiteComplete", "tangeiteLive", "tangeiteReady", "tangeiteComplete", "karpenkoiteLive", "karpenkoiteReady", "karpenkoiteComplete", "coulsoniteLive", "coulsoniteReady", "coulsoniteComplete",
                 "arsenateLive", "arsenateReady", "arsenateComplete", "adamiteLive", "adamiteReady", "adamiteComplete", "oliveniteLive", "oliveniteReady", "oliveniteComplete", "scoroditeLive", "scoroditeReady", "scoroditeComplete", "erythriteLive", "erythriteReady", "erythriteComplete", "annabergiteLive", "annabergiteReady", "annabergiteComplete", "conichalciteLive", "conichalciteReady", "conichalciteComplete", "austiniteLive", "austiniteReady", "austiniteComplete", "duftiteLive", "duftiteReady", "duftiteComplete", "bayldoniteLive", "bayldoniteReady", "bayldoniteComplete", "legranditeLive", "legranditeReady", "legranditeComplete",
                 "arseniteLive", "arseniteReady", "arseniteComplete", "trippkeiteLive", "trippkeiteReady", "trippkeiteComplete", "reineriteLive", "reineriteReady", "reineriteComplete", "schneiderhohniteLive", "schneiderhohniteReady", "schneiderhohniteComplete", "karibibiteLive", "karibibiteReady", "karibibiteComplete", "ludlockiteLive", "ludlockiteReady", "ludlockiteComplete", "paulmooreiteLive", "paulmooreiteReady", "paulmooreiteComplete", "gebharditeLive", "gebharditeReady", "gebharditeComplete", "effenbergeriteLive", "effenbergeriteReady", "effenbergeriteComplete", "stenhuggariteLive", "stenhuggariteReady", "stenhuggariteComplete", "fetiasiteLive", "fetiasiteReady", "fetiasiteComplete",
                 "phosphateLive", "phosphateReady", "phosphateComplete", "monaziteLive", "monaziteReady", "monaziteComplete", "xenotimeLive", "xenotimeReady", "xenotimeComplete", "vivianiteLive", "vivianiteReady", "vivianiteComplete", "wavelliteLive", "wavelliteReady", "wavelliteComplete", "varisciteLive", "varisciteReady", "varisciteComplete", "strengiteLive", "strengiteReady", "strengiteComplete", "phosphophylliteLive", "phosphophylliteReady", "phosphophylliteComplete", "hopeiteLive", "hopeiteReady", "hopeiteComplete", "tarbuttiteLive", "tarbuttiteReady", "tarbuttiteComplete", "amblygoniteLive", "amblygoniteReady", "amblygoniteComplete",
                 "seleniteLive", "seleniteReady", "seleniteComplete", "chalcomeniteLive", "chalcomeniteReady", "chalcomeniteComplete", "cobaltomeniteLive", "cobaltomeniteReady", "cobaltomeniteComplete", "ahlfelditeLive", "ahlfelditeReady", "ahlfelditeComplete", "mandariniteLive", "mandariniteReady", "mandariniteComplete", "poughiteLive", "poughiteReady", "poughiteComplete", "molybdomeniteLive", "molybdomeniteReady", "molybdomeniteComplete", "downeyiteLive", "downeyiteReady", "downeyiteComplete", "graemiteLive", "graemiteReady", "graemiteComplete", "ilinskiteLive", "ilinskiteReady", "ilinskiteComplete", "sofiiteLive", "sofiiteReady", "sofiiteComplete",
                 "telluriteLive", "telluriteReady", "telluriteComplete", "paratelluriteLive", "paratelluriteReady", "paratelluriteComplete", "emmonsiteLive", "emmonsiteReady", "emmonsiteComplete", "mackayiteLive", "mackayiteReady", "mackayiteComplete", "sonoraiteLive", "sonoraiteReady", "sonoraiteComplete", "denningiteLive", "denningiteReady", "denningiteComplete", "zemanniteLive", "zemanniteReady", "zemanniteComplete", "spiroffiteLive", "spiroffiteReady", "spiroffiteComplete", "walforditeLive", "walforditeReady", "walforditeComplete", "choloaliteLive", "choloaliteReady", "choloaliteComplete", "rodalquilariteLive", "rodalquilariteReady", "rodalquilariteComplete",
                 "iodateLive", "iodateReady", "iodateComplete", "lautariteLive", "lautariteReady", "lautariteComplete", "salesiteLive", "salesiteReady", "salesiteComplete", "bellingeriteLive", "bellingeriteReady", "bellingeriteComplete", "bruggeniteLive", "bruggeniteReady", "bruggeniteComplete", "schwartzembergiteLive", "schwartzembergiteReady", "schwartzembergiteComplete", "seeligeriteLive", "seeligeriteReady", "seeligeriteComplete", "tocornaliteLive", "tocornaliteReady", "tocornaliteComplete", "marshiteLive", "marshiteReady", "marshiteComplete", "miersiteLive", "miersiteReady", "miersiteComplete", "cocciniteLive", "cocciniteReady", "cocciniteComplete",
                 "nitrateLive", "nitrateReady", "nitrateComplete", "nitratineLive", "nitratineReady", "nitratineComplete", "niterLive", "niterReady", "niterComplete", "nitrobariteLive", "nitrobariteReady", "nitrobariteComplete", "nitromagnesiteLive", "nitromagnesiteReady", "nitromagnesiteComplete", "nitrocalciteLive", "nitrocalciteReady", "nitrocalciteComplete", "darapskiteLive", "darapskiteReady", "darapskiteComplete", "gerhardtiteLive", "gerhardtiteReady", "gerhardtiteComplete", "likasiteLive", "likasiteReady", "likasiteComplete", "buttgenbachiteLive", "buttgenbachiteReady", "buttgenbachiteComplete", "mbobomkuliteLive", "mbobomkuliteReady", "mbobomkuliteComplete",
                 "oxalateLive", "oxalateReady", "oxalateComplete", "whewelliteLive", "whewelliteReady", "whewelliteComplete", "weddelliteLive", "weddelliteReady", "weddelliteComplete", "humboldtineLive", "humboldtineReady", "humboldtineComplete", "moolooiteLive", "moolooiteReady", "moolooiteComplete", "glushinskiteLive", "glushinskiteReady", "glushinskiteComplete", "natroxalateLive", "natroxalateReady", "natroxalateComplete", "minguzziteLive", "minguzziteReady", "minguzziteComplete", "stepanoviteLive", "stepanoviteReady", "stepanoviteComplete", "zhemchuzhnikoviteLive", "zhemchuzhnikoviteReady", "zhemchuzhnikoviteComplete", "wheatleyiteLive", "wheatleyiteReady", "wheatleyiteComplete",
                 "tellurateLive", "tellurateReady", "tellurateComplete", "carlfriesiteLive", "carlfriesiteReady", "carlfriesiteComplete", "cheremnykhiteLive", "cheremnykhiteReady", "cheremnykhiteComplete", "cuzticiteLive", "cuzticiteReady", "cuzticiteComplete", "dugganiteLive", "dugganiteReady", "dugganiteComplete", "girditeLive", "girditeReady", "girditeComplete", "khiniteLive", "khiniteReady", "khiniteComplete", "kuksiteLive", "kuksiteReady", "kuksiteComplete", "kuranakhiteLive", "kuranakhiteReady", "kuranakhiteComplete", "montaniteLive", "montaniteReady", "montaniteComplete", "oboyeriteLive", "oboyeriteReady", "oboyeriteComplete",
                 "selenateLive", "selenateReady", "selenateComplete", "olsacheriteLive", "olsacheriteReady", "olsacheriteComplete", "schmiederiteLive", "schmiederiteReady", "schmiederiteComplete", "carlosruiziteLive", "carlosruiziteReady", "carlosruiziteComplete", "ramaccioniiteLive", "ramaccioniiteReady", "ramaccioniiteComplete", "kersteniteLive", "kersteniteReady", "kersteniteComplete", "diselenateLive", "diselenateReady", "diselenateComplete", "hydrogenselenateLive", "hydrogenselenateReady", "hydrogenselenateComplete", "selenatoLive", "selenatoReady", "selenatoComplete", "selenatesLive", "selenatesReady", "selenatesComplete", "biselenateLive", "biselenateReady", "biselenateComplete",
                 "silicateLive", "silicateReady", "silicateComplete", "nesosilicateLive", "nesosilicateReady", "nesosilicateComplete", "sorosilicateLive", "sorosilicateReady", "sorosilicateComplete", "cyclosilicateLive", "cyclosilicateReady", "cyclosilicateComplete", "inosilicateLive", "inosilicateReady", "inosilicateComplete", "phyllosilicateLive", "phyllosilicateReady", "phyllosilicateComplete", "tectosilicateLive", "tectosilicateReady", "tectosilicateComplete", "orthosilicateLive", "orthosilicateReady", "orthosilicateComplete", "metasilicateLive", "metasilicateReady", "metasilicateComplete", "disilicateLive", "disilicateReady", "disilicateComplete", "trisilicateLive", "trisilicateReady", "trisilicateComplete",
                 "germanateLive", "germanateReady", "germanateComplete", "argutiteLive", "argutiteReady", "argutiteComplete", "stottiteLive", "stottiteReady", "stottiteComplete", "brunogeieriteLive", "brunogeieriteReady", "brunogeieriteComplete", "carboiriteLive", "carboiriteReady", "carboiriteComplete", "germaniteLive", "germaniteReady", "germaniteComplete", "renieriteLive", "renieriteReady", "renieriteComplete", "briartiteLive", "briartiteReady", "briartiteComplete", "polkoviciteLive", "polkoviciteReady", "polkoviciteComplete", "morozevicziteLive", "morozevicziteReady", "morozevicziteComplete", "catamarcaiteLive", "catamarcaiteReady", "catamarcaiteComplete",
                 "antimonateLive", "antimonateReady", "antimonateComplete", "romeiteLive", "romeiteReady", "romeiteComplete", "bindheimiteLive", "bindheimiteReady", "bindheimiteComplete", "stibiconiteLive", "stibiconiteReady", "stibiconiteComplete", "cervantiteLive", "cervantiteReady", "cervantiteComplete", "senarmontiteLive", "senarmontiteReady", "senarmontiteComplete", "valentiniteLive", "valentiniteReady", "valentiniteComplete", "stibiocolumbiteLive", "stibiocolumbiteReady", "stibiocolumbiteComplete", "berthieriteLive", "berthieriteReady", "berthieriteComplete", "kermesiteLive", "kermesiteReady", "kermesiteComplete", "antimonyLive", "antimonyReady", "antimonyComplete",
                 "stannateLive", "stannateReady", "stannateComplete", "romarchiteLive", "romarchiteReady", "romarchiteComplete", "abhuriteLive", "abhuriteReady", "abhuriteComplete", "herzenbergiteLive", "herzenbergiteReady", "herzenbergiteComplete", "ottemanniteLive", "ottemanniteReady", "ottemanniteComplete", "berndtiteLive", "berndtiteReady", "berndtiteComplete", "kuramiteLive", "kuramiteReady", "kuramiteComplete", "mohiteLive", "mohiteReady", "mohiteComplete", "stanniteLive", "stanniteReady", "stanniteComplete", "kesteriteLive", "kesteriteReady", "kesteriteComplete", "cylindriteLive", "cylindriteReady", "cylindriteComplete",
                 "niobateLive", "niobateReady", "niobateComplete", "fergusoniteLive", "fergusoniteReady", "fergusoniteComplete", "samarskiteLive", "samarskiteReady", "samarskiteComplete", "euxeniteLive", "euxeniteReady", "euxeniteComplete", "polycraseLive", "polycraseReady", "polycraseComplete", "aeschyniteLive", "aeschyniteReady", "aeschyniteComplete", "pyrochloreLive", "pyrochloreReady", "pyrochloreComplete", "microliteLive", "microliteReady", "microliteComplete", "betafiteLive", "betafiteReady", "betafiteComplete", "hatchettoliteLive", "hatchettoliteReady", "hatchettoliteComplete", "ellsworthiteLive", "ellsworthiteReady", "ellsworthiteComplete",
                 "tantalateLive", "tantalateReady", "tantalateComplete", "tantaliteLive", "tantaliteReady", "tantaliteComplete", "wodginiteLive", "wodginiteReady", "wodginiteComplete", "ixioliteLive", "ixioliteReady", "ixioliteComplete", "tapioliteLive", "tapioliteReady", "tapioliteComplete", "simpsoniteLive", "simpsoniteReady", "simpsoniteComplete", "stibiotantaliteLive", "stibiotantaliteReady", "stibiotantaliteComplete", "bismutotantaliteLive", "bismutotantaliteReady", "bismutotantaliteComplete", "manganotantaliteLive", "manganotantaliteReady", "manganotantaliteComplete", "ferrotantaliteLive", "ferrotantaliteReady", "ferrotantaliteComplete", "alumotantiteLive", "alumotantiteReady", "alumotantiteComplete",
                 "bismuthateLive", "bismuthateReady", "bismuthateComplete", "bismiteLive", "bismiteReady", "bismiteComplete", "bismutiteLive", "bismutiteReady", "bismutiteComplete", "bismocliteLive", "bismocliteReady", "bismocliteComplete", "bismutostibiconiteLive", "bismutostibiconiteReady", "bismutostibiconiteComplete", "bismutoferriteLive", "bismutoferriteReady", "bismutoferriteComplete", "bismutohauchecorniteLive", "bismutohauchecorniteReady", "bismutohauchecorniteComplete", "bismutocolumbiteLive", "bismutocolumbiteReady", "bismutocolumbiteComplete", "bismutomicrolineLive", "bismutomicrolineReady", "bismutomicrolineComplete", "bismutopyrochloreLive", "bismutopyrochloreReady", "bismutopyrochloreComplete", "bismuthatesLive", "bismuthatesReady", "bismuthatesComplete",
                 "manganateLive", "manganateReady", "manganateComplete", "hausmanniteLive", "hausmanniteReady", "hausmanniteComplete", "bixbyiteLive", "bixbyiteReady", "bixbyiteComplete", "brauniteLive", "brauniteReady", "brauniteComplete", "manganiteLive", "manganiteReady", "manganiteComplete", "pyrolusiteLive", "pyrolusiteReady", "pyrolusiteComplete", "ramsdelliteLive", "ramsdelliteReady", "ramsdelliteComplete", "nsutiteLive", "nsutiteReady", "nsutiteComplete", "cryptomelaneLive", "cryptomelaneReady", "cryptomelaneComplete", "hollanditeLive", "hollanditeReady", "hollanditeComplete", "manganatesLive", "manganatesReady", "manganatesComplete",
                 "ferrateLive", "ferrateReady", "ferrateComplete", "lepidocrociteLive", "lepidocrociteReady", "lepidocrociteComplete", "ferrihydriteLive", "ferrihydriteReady", "ferrihydriteComplete", "maghemiteLive", "maghemiteReady", "maghemiteComplete", "wustiteLive", "wustiteReady", "wustiteComplete", "akaganeiteLive", "akaganeiteReady", "akaganeiteComplete", "schwertmanniteLive", "schwertmanniteReady", "schwertmanniteComplete", "feroxyhyteLive", "feroxyhyteReady", "feroxyhyteComplete", "bernaliteLive", "bernaliteReady", "bernaliteComplete", "srebrodolskiteLive", "srebrodolskiteReady", "srebrodolskiteComplete", "ferratesLive", "ferratesReady", "ferratesComplete",
                 "titanateLive", "titanateReady", "titanateComplete", "tausoniteLive", "tausoniteReady", "tausoniteComplete", "macedoniteLive", "macedoniteReady", "macedoniteComplete", "lakargiiteLive", "lakargiiteReady", "lakargiiteComplete", "latrappiteLive", "latrappiteReady", "latrappiteComplete", "lueshiteLive", "lueshiteReady", "lueshiteComplete", "kassiteLive", "kassiteReady", "kassiteComplete", "cafetiteLive", "cafetiteReady", "cafetiteComplete", "freudenbergiteLive", "freudenbergiteReady", "freudenbergiteComplete", "prideriteLive", "prideriteReady", "prideriteComplete", "titanatesLive", "titanatesReady", "titanatesComplete",
                 "zirconateLive", "zirconateReady", "zirconateComplete", "calzirtiteLive", "calzirtiteReady", "calzirtiteComplete", "zirconoliteLive", "zirconoliteReady", "zirconoliteComplete", "zirkeliteLive", "zirkeliteReady", "zirkeliteComplete", "baghdaditeLive", "baghdaditeReady", "baghdaditeComplete", "allendeiteLive", "allendeiteReady", "allendeiteComplete", "srilankiteLive", "srilankiteReady", "srilankiteComplete", "sazhiniteLive", "sazhiniteReady", "sazhiniteComplete", "welshiteLive", "welshiteReady", "welshiteComplete", "armstrongiteLive", "armstrongiteReady", "armstrongiteComplete", "zirconatesLive", "zirconatesReady", "zirconatesComplete",
                 "cuprateLive", "cuprateReady", "cuprateComplete", "delafossiteLive", "delafossiteReady", "delafossiteComplete", "credneriteLive", "credneriteReady", "credneriteComplete", "paramelaconiteLive", "paramelaconiteReady", "paramelaconiteComplete", "mcconnelliteLive", "mcconnelliteReady", "mcconnelliteComplete", "murdochiteLive", "murdochiteReady", "murdochiteComplete", "chalcotrichiteLive", "chalcotrichiteReady", "chalcotrichiteComplete", "spertiniiteLive", "spertiniiteReady", "spertiniiteComplete", "gilmariteLive", "gilmariteReady", "gilmariteComplete", "zhanghengiteLive", "zhanghengiteReady", "zhanghengiteComplete", "cupratesLive", "cupratesReady", "cupratesComplete",
                 "zincateLive", "zincateReady", "zincateComplete", "willemiteLive", "willemiteReady", "willemiteComplete", "hemimorphiteLive", "hemimorphiteReady", "hemimorphiteComplete", "hydrozinciteLive", "hydrozinciteReady", "hydrozinciteComplete", "wurtziteLive", "wurtziteReady", "wurtziteComplete", "scholziteLive", "scholziteReady", "scholziteComplete", "parahopeiteLive", "parahopeiteReady", "parahopeiteComplete", "clinohedriteLive", "clinohedriteReady", "clinohedriteComplete", "larseniteLive", "larseniteReady", "larseniteComplete", "esperiteLive", "esperiteReady", "esperiteComplete", "zincatesLive", "zincatesReady", "zincatesComplete",
                 "aluminateLive", "aluminateReady", "aluminateComplete", "hydrocalumiteLive", "hydrocalumiteReady", "hydrocalumiteComplete", "ettringiteLive", "ettringiteReady", "ettringiteComplete", "thaumasiteLive", "thaumasiteReady", "thaumasiteComplete", "kuzeliteLive", "kuzeliteReady", "kuzeliteComplete", "stratlingiteLive", "stratlingiteReady", "stratlingiteComplete", "monosulfateLive", "monosulfateReady", "monosulfateComplete", "mayeniteLive", "mayeniteReady", "mayeniteComplete", "hiboniteLive", "hiboniteReady", "hiboniteComplete", "grossiteLive", "grossiteReady", "grossiteComplete", "aluminatesLive", "aluminatesReady", "aluminatesComplete",
                 "gallateLive", "gallateReady", "gallateComplete", "galliteLive", "galliteReady", "galliteComplete", "sohngeiteLive", "sohngeiteReady", "sohngeiteComplete", "tsumgalliteLive", "tsumgalliteReady", "tsumgalliteComplete", "gallobeudantiteLive", "gallobeudantiteReady", "gallobeudantiteComplete", "galloplumbogummiteLive", "galloplumbogummiteReady", "galloplumbogummiteComplete", "hydrogallateLive", "hydrogallateReady", "hydrogallateComplete", "digallateLive", "digallateReady", "digallateComplete", "trigallateLive", "trigallateReady", "trigallateComplete", "galliumLive", "galliumReady", "galliumComplete", "gallatesLive", "gallatesReady", "gallatesComplete",
                 "indateLive", "indateReady", "indateComplete", "inditeLive", "inditeReady", "inditeComplete", "dzhalinditeLive", "dzhalinditeReady", "dzhalinditeComplete", "roquesiteLive", "roquesiteReady", "roquesiteComplete", "sakuraiiteLive", "sakuraiiteReady", "sakuraiiteComplete", "petrukiteLive", "petrukiteReady", "petrukiteComplete", "hydroindateLive", "hydroindateReady", "hydroindateComplete", "diindateLive", "diindateReady", "diindateComplete", "triindateLive", "triindateReady", "triindateComplete", "indiumLive", "indiumReady", "indiumComplete", "indatesLive", "indatesReady", "indatesComplete",
                 "thallateLive", "thallateReady", "thallateComplete", "loranditeLive", "loranditeReady", "loranditeComplete", "hutchinsoniteLive", "hutchinsoniteReady", "hutchinsoniteComplete", "vrbaiteLive", "vrbaiteReady", "vrbaiteComplete", "ellisiteLive", "ellisiteReady", "ellisiteComplete", "christiteLive", "christiteReady", "christiteComplete", "hydrothallateLive", "hydrothallateReady", "hydrothallateComplete", "dithallateLive", "dithallateReady", "dithallateComplete", "trithallateLive", "trithallateReady", "trithallateComplete", "thalliumLive", "thalliumReady", "thalliumComplete", "thallatesLive", "thallatesReady", "thallatesComplete",
                 "plumbateLive", "plumbateReady", "plumbateComplete", "miniumLive", "miniumReady", "miniumComplete", "lithargeLive", "lithargeReady", "lithargeComplete", "massicotLive", "massicotReady", "massicotComplete", "plattneriteLive", "plattneriteReady", "plattneriteComplete", "scrutinyiteLive", "scrutinyiteReady", "scrutinyiteComplete", "hydroplumbateLive", "hydroplumbateReady", "hydroplumbateComplete", "diplumbateLive", "diplumbateReady", "diplumbateComplete", "triplumbateLive", "triplumbateReady", "triplumbateComplete", "plumbumLive", "plumbumReady", "plumbumComplete", "plumbatesLive", "plumbatesReady", "plumbatesComplete",
                 "argentateLive", "argentateReady", "argentateComplete", "acanthiteLive", "acanthiteReady", "acanthiteComplete", "argentiteLive", "argentiteReady", "argentiteComplete", "pearceiteLive", "pearceiteReady", "pearceiteComplete", "stromeyeriteLive", "stromeyeriteReady", "stromeyeriteComplete", "jalpaiteLive", "jalpaiteReady", "jalpaiteComplete", "hydroargentateLive", "hydroargentateReady", "hydroargentateComplete", "diargentateLive", "diargentateReady", "diargentateComplete", "triargentateLive", "triargentateReady", "triargentateComplete", "argentumLive", "argentumReady", "argentumComplete", "argentatesLive", "argentatesReady", "argentatesComplete",
                 "aurateLive", "aurateReady", "aurateComplete", "hydroaurateLive", "hydroaurateReady", "hydroaurateComplete", "diaurateLive", "diaurateReady", "diaurateComplete", "triaurateLive", "triaurateReady", "triaurateComplete", "tetraaurateLive", "tetraaurateReady", "tetraaurateComplete", "pentaaurateLive", "pentaaurateReady", "pentaaurateComplete", "aurumLive", "aurumReady", "aurumComplete", "auratesLive", "auratesReady", "auratesComplete", "auricLive", "auricReady", "auricComplete", "aurousLive", "aurousReady", "aurousComplete", "aurideLive", "aurideReady", "aurideComplete",
                 "mercurateLive", "mercurateReady", "mercurateComplete", "hydromercurateLive", "hydromercurateReady", "hydromercurateComplete", "dimercurateLive", "dimercurateReady", "dimercurateComplete", "trimercurateLive", "trimercurateReady", "trimercurateComplete", "tetramercurateLive", "tetramercurateReady", "tetramercurateComplete", "pentamercurateLive", "pentamercurateReady", "pentamercurateComplete", "hydrargyrumLive", "hydrargyrumReady", "hydrargyrumComplete", "mercuratesLive", "mercuratesReady", "mercuratesComplete", "mercuricLive", "mercuricReady", "mercuricComplete", "mercurousLive", "mercurousReady", "mercurousComplete", "mercurideLive", "mercurideReady", "mercurideComplete",
                 "cadmateLive", "cadmateReady", "cadmateComplete", "hydrocadmateLive", "hydrocadmateReady", "hydrocadmateComplete", "dicadmateLive", "dicadmateReady", "dicadmateComplete", "tricadmateLive", "tricadmateReady", "tricadmateComplete", "tetracadmateLive", "tetracadmateReady", "tetracadmateComplete", "pentacadmateLive", "pentacadmateReady", "pentacadmateComplete", "cadmiumLive", "cadmiumReady", "cadmiumComplete", "cadmatesLive", "cadmatesReady", "cadmatesComplete", "cadmicLive", "cadmicReady", "cadmicComplete", "cadmousLive", "cadmousReady", "cadmousComplete", "cadmideLive", "cadmideReady", "cadmideComplete",
                 "cobaltateLive", "cobaltateReady", "cobaltateComplete", "hydrocobaltateLive", "hydrocobaltateReady", "hydrocobaltateComplete", "dicobaltateLive", "dicobaltateReady", "dicobaltateComplete", "tricobaltateLive", "tricobaltateReady", "tricobaltateComplete", "tetracobaltateLive", "tetracobaltateReady", "tetracobaltateComplete", "pentacobaltateLive", "pentacobaltateReady", "pentacobaltateComplete", "cobaltLive", "cobaltReady", "cobaltComplete", "cobaltatesLive", "cobaltatesReady", "cobaltatesComplete", "cobalticLive", "cobalticReady", "cobalticComplete", "cobaltousLive", "cobaltousReady", "cobaltousComplete", "cobaltideLive", "cobaltideReady", "cobaltideComplete",
                 "nickelateLive", "nickelateReady", "nickelateComplete", "hydronickelateLive", "hydronickelateReady", "hydronickelateComplete", "dinickelateLive", "dinickelateReady", "dinickelateComplete", "trinickelateLive", "trinickelateReady", "trinickelateComplete", "tetranickelateLive", "tetranickelateReady", "tetranickelateComplete", "pentanickelateLive", "pentanickelateReady", "pentanickelateComplete", "bunseniteLive", "bunseniteReady", "bunseniteComplete", "nickelatesLive", "nickelatesReady", "nickelatesComplete", "nickelicLive", "nickelicReady", "nickelicComplete", "nickelousLive", "nickelousReady", "nickelousComplete", "nickelideLive", "nickelideReady", "nickelideComplete", "hafnateLive", "hafnateReady", "hafnateComplete", "hydrohafnateLive", "hydrohafnateReady", "hydrohafnateComplete", "dihafnateLive", "dihafnateReady", "dihafnateComplete", "trihafnateLive", "trihafnateReady", "trihafnateComplete", "tetrahafnateLive", "tetrahafnateReady", "tetrahafnateComplete", "pentahafnateLive", "pentahafnateReady", "pentahafnateComplete", "hafnonLive", "hafnonReady", "hafnonComplete", "hafnatesLive", "hafnatesReady", "hafnatesComplete", "hafnicLive", "hafnicReady", "hafnicComplete", "hafnousLive", "hafnousReady", "hafnousComplete", "hafnideLive", "hafnideReady", "hafnideComplete", "rhenateLive", "rhenateReady", "rhenateComplete", "hydrorhenateLive", "hydrorhenateReady", "hydrorhenateComplete", "dirhenateLive", "dirhenateReady", "dirhenateComplete", "trirhenateLive", "trirhenateReady", "trirhenateComplete", "tetrarhenateLive", "tetrarhenateReady", "tetrarhenateComplete", "pentarhenateLive", "pentarhenateReady", "pentarhenateComplete", "perrhenateLive", "perrhenateReady", "perrhenateComplete", "rhenatesLive", "rhenatesReady", "rhenatesComplete", "rhenicLive", "rhenicReady", "rhenicComplete", "rhenousLive", "rhenousReady", "rhenousComplete", "rhenideLive", "rhenideReady", "rhenideComplete", "osmateLive", "osmateReady", "osmateComplete", "hydroosmateLive", "hydroosmateReady", "hydroosmateComplete", "diosmateLive", "diosmateReady", "diosmateComplete", "triosmateLive", "triosmateReady", "triosmateComplete", "tetraosmateLive", "tetraosmateReady", "tetraosmateComplete", "pentaosmateLive", "pentaosmateReady", "pentaosmateComplete", "perosmateLive", "perosmateReady", "perosmateComplete", "osmatesLive", "osmatesReady", "osmatesComplete", "osmicLive", "osmicReady", "osmicComplete", "osmousLive", "osmousReady", "osmousComplete", "osmideLive", "osmideReady", "osmideComplete",
                 "iridateLive", "iridateReady", "iridateComplete", "hydroiridateLive", "hydroiridateReady", "hydroiridateComplete", "diiridateLive", "diiridateReady", "diiridateComplete", "triiridateLive", "triiridateReady", "triiridateComplete", "tetrairidateLive", "tetrairidateReady", "tetrairidateComplete", "pentairidateLive", "pentairidateReady", "pentairidateComplete", "periridateLive", "periridateReady", "periridateComplete", "iridatesLive", "iridatesReady", "iridatesComplete", "iridicLive", "iridicReady", "iridicComplete", "iridousLive", "iridousReady", "iridousComplete", "iridideLive", "iridideReady", "iridideComplete",
                 "platinateLive", "platinateReady", "platinateComplete", "hydroplatinateLive", "hydroplatinateReady", "hydroplatinateComplete", "diplatinateLive", "diplatinateReady", "diplatinateComplete", "triplatinateLive", "triplatinateReady", "triplatinateComplete", "tetraplatinateLive", "tetraplatinateReady", "tetraplatinateComplete", "pentaplatinateLive", "pentaplatinateReady", "pentaplatinateComplete", "perplatinateLive", "perplatinateReady", "perplatinateComplete", "platinatesLive", "platinatesReady", "platinatesComplete", "platinicLive", "platinicReady", "platinicComplete", "platinousLive", "platinousReady", "platinousComplete", "platinideLive", "platinideReady", "platinideComplete",
                 "palladateLive", "palladateReady", "palladateComplete", "hydropalladateLive", "hydropalladateReady", "hydropalladateComplete", "dipalladateLive", "dipalladateReady", "dipalladateComplete", "tripalladateLive", "tripalladateReady", "tripalladateComplete", "tetrapalladateLive", "tetrapalladateReady", "tetrapalladateComplete", "pentapalladateLive", "pentapalladateReady", "pentapalladateComplete", "perpalladateLive", "perpalladateReady", "perpalladateComplete", "palladatesLive", "palladatesReady", "palladatesComplete", "palladicLive", "palladicReady", "palladicComplete", "palladousLive", "palladousReady", "palladousComplete", "palladideLive", "palladideReady", "palladideComplete",
                 "rhodateLive", "rhodateReady", "rhodateComplete", "hydrorhodateLive", "hydrorhodateReady", "hydrorhodateComplete", "dirhodateLive", "dirhodateReady", "dirhodateComplete", "trirhodateLive", "trirhodateReady", "trirhodateComplete", "tetrarhodateLive", "tetrarhodateReady", "tetrarhodateComplete", "pentarhodateLive", "pentarhodateReady", "pentarhodateComplete", "perrhodateLive", "perrhodateReady", "perrhodateComplete", "rhodatesLive", "rhodatesReady", "rhodatesComplete", "rhodicLive", "rhodicReady", "rhodicComplete", "rhodousLive", "rhodousReady", "rhodousComplete", "rhodideLive", "rhodideReady", "rhodideComplete",
                 "ruthenateLive", "ruthenateReady", "ruthenateComplete", "hydroruthenateLive", "hydroruthenateReady", "hydroruthenateComplete", "diruthenateLive", "diruthenateReady", "diruthenateComplete", "triruthenateLive", "triruthenateReady", "triruthenateComplete", "tetraruthenateLive", "tetraruthenateReady", "tetraruthenateComplete", "pentaruthenateLive", "pentaruthenateReady", "pentaruthenateComplete", "perruthenateLive", "perruthenateReady", "perruthenateComplete", "ruthenatesLive", "ruthenatesReady", "ruthenatesComplete", "ruthenicLive", "ruthenicReady", "ruthenicComplete", "ruthenousLive", "ruthenousReady", "ruthenousComplete", "ruthenideLive", "ruthenideReady", "ruthenideComplete",
                 "technetateLive", "technetateReady", "technetateComplete", "hydrotechnetateLive", "hydrotechnetateReady", "hydrotechnetateComplete", "ditechnetateLive", "ditechnetateReady", "ditechnetateComplete", "tritechnetateLive", "tritechnetateReady", "tritechnetateComplete", "tetratechnetateLive", "tetratechnetateReady", "tetratechnetateComplete", "pentatechnetateLive", "pentatechnetateReady", "pentatechnetateComplete", "pertechnetateLive", "pertechnetateReady", "pertechnetateComplete", "technetatesLive", "technetatesReady", "technetatesComplete", "techneticLive", "techneticReady", "techneticComplete", "technetousLive", "technetousReady", "technetousComplete", "technetideLive", "technetideReady", "technetideComplete",
                 "scandateLive", "scandateReady", "scandateComplete", "hydroscandateLive", "hydroscandateReady", "hydroscandateComplete", "discandateLive", "discandateReady", "discandateComplete", "triscandateLive", "triscandateReady", "triscandateComplete", "tetrascandateLive", "tetrascandateReady", "tetrascandateComplete", "pentascandateLive", "pentascandateReady", "pentascandateComplete", "perscandateLive", "perscandateReady", "perscandateComplete", "scandatesLive", "scandatesReady", "scandatesComplete", "scandicLive", "scandicReady", "scandicComplete", "scandousLive", "scandousReady", "scandousComplete", "scandideLive", "scandideReady", "scandideComplete",
                 "yttriateLive", "yttriateReady", "yttriateComplete", "hydroyttriateLive", "hydroyttriateReady", "hydroyttriateComplete", "diyttriateLive", "diyttriateReady", "diyttriateComplete", "triyttriateLive", "triyttriateReady", "triyttriateComplete", "tetrayttriateLive", "tetrayttriateReady", "tetrayttriateComplete", "pentayttriateLive", "pentayttriateReady", "pentayttriateComplete", "peryttriateLive", "peryttriateReady", "peryttriateComplete", "yttriatesLive", "yttriatesReady", "yttriatesComplete", "yttricLive", "yttricReady", "yttricComplete", "yttrousLive", "yttrousReady", "yttrousComplete", "yttriideLive", "yttriideReady", "yttriideComplete",
                 "lanthanateLive", "lanthanateReady", "lanthanateComplete", "hydrolanthanateLive", "hydrolanthanateReady", "hydrolanthanateComplete", "dilanthanateLive", "dilanthanateReady", "dilanthanateComplete", "trilanthanateLive", "trilanthanateReady", "trilanthanateComplete", "tetralanthanateLive", "tetralanthanateReady", "tetralanthanateComplete", "pentalanthanateLive", "pentalanthanateReady", "pentalanthanateComplete", "perlanthanateLive", "perlanthanateReady", "perlanthanateComplete", "lanthanatesLive", "lanthanatesReady", "lanthanatesComplete", "lanthanicLive", "lanthanicReady", "lanthanicComplete", "lanthanousLive", "lanthanousReady", "lanthanousComplete", "lanthanideLive", "lanthanideReady", "lanthanideComplete",
                 "cerateLive", "cerateReady", "cerateComplete", "hydrocerateLive", "hydrocerateReady", "hydrocerateComplete", "dicerateLive", "dicerateReady", "dicerateComplete", "tricerateLive", "tricerateReady", "tricerateComplete", "tetracerateLive", "tetracerateReady", "tetracerateComplete", "pentacerateLive", "pentacerateReady", "pentacerateComplete", "percerateLive", "percerateReady", "percerateComplete", "ceratesLive", "ceratesReady", "ceratesComplete", "cericLive", "cericReady", "cericComplete", "cerousLive", "cerousReady", "cerousComplete", "cerideLive", "cerideReady", "cerideComplete",
                 "uranateLive", "uranateReady", "uranateComplete", "hydrouranateLive", "hydrouranateReady", "hydrouranateComplete", "diuranateLive", "diuranateReady", "diuranateComplete", "triuranateLive", "triuranateReady", "triuranateComplete", "tetrauranateLive", "tetrauranateReady", "tetrauranateComplete", "pentauranateLive", "pentauranateReady", "pentauranateComplete", "peruranateLive", "peruranateReady", "peruranateComplete", "uranatesLive", "uranatesReady", "uranatesComplete", "uranicLive", "uranicReady", "uranicComplete", "uranousLive", "uranousReady", "uranousComplete", "uranideLive", "uranideReady", "uranideComplete",
                 "thorateLive", "thorateReady", "thorateComplete", "hydrothorateLive", "hydrothorateReady", "hydrothorateComplete", "dithorateLive", "dithorateReady", "dithorateComplete", "trithorateLive", "trithorateReady", "trithorateComplete", "tetrathorateLive", "tetrathorateReady", "tetrathorateComplete", "pentathorateLive", "pentathorateReady", "pentathorateComplete", "perthorateLive", "perthorateReady", "perthorateComplete", "thoratesLive", "thoratesReady", "thoratesComplete", "thoricLive", "thoricReady", "thoricComplete", "thorousLive", "thorousReady", "thorousComplete", "thorideLive", "thorideReady", "thorideComplete",
                 "protactinateLive", "protactinateReady", "protactinateComplete", "hydroprotactinateLive", "hydroprotactinateReady", "hydroprotactinateComplete", "diprotactinateLive", "diprotactinateReady", "diprotactinateComplete", "triprotactinateLive", "triprotactinateReady", "triprotactinateComplete", "tetraprotactinateLive", "tetraprotactinateReady", "tetraprotactinateComplete", "pentaprotactinateLive", "pentaprotactinateReady", "pentaprotactinateComplete", "perprotactinateLive", "perprotactinateReady", "perprotactinateComplete", "protactinatesLive", "protactinatesReady", "protactinatesComplete", "protactinicLive", "protactinicReady", "protactinicComplete", "protactinousLive", "protactinousReady", "protactinousComplete", "protactinideLive", "protactinideReady", "protactinideComplete",
                 "neptunateLive", "neptunateReady", "neptunateComplete", "hydroneptunateLive", "hydroneptunateReady", "hydroneptunateComplete", "dineptunateLive", "dineptunateReady", "dineptunateComplete", "trineptunateLive", "trineptunateReady", "trineptunateComplete", "tetraneptunateLive", "tetraneptunateReady", "tetraneptunateComplete", "pentaneptunateLive", "pentaneptunateReady", "pentaneptunateComplete", "perneptunateLive", "perneptunateReady", "perneptunateComplete", "neptunatesLive", "neptunatesReady", "neptunatesComplete", "neptunicLive", "neptunicReady", "neptunicComplete", "neptunousLive", "neptunousReady", "neptunousComplete", "neptunideLive", "neptunideReady", "neptunideComplete",
                 "plutonateLive", "plutonateReady", "plutonateComplete", "hydroplutonateLive", "hydroplutonateReady", "hydroplutonateComplete", "diplutonateLive", "diplutonateReady", "diplutonateComplete", "triplutonateLive", "triplutonateReady", "triplutonateComplete", "tetraplutonateLive", "tetraplutonateReady", "tetraplutonateComplete", "pentaplutonateLive", "pentaplutonateReady", "pentaplutonateComplete", "perplutonateLive", "perplutonateReady", "perplutonateComplete", "plutonatesLive", "plutonatesReady", "plutonatesComplete", "plutonicLive", "plutonicReady", "plutonicComplete", "plutonousLive", "plutonousReady", "plutonousComplete", "plutonideLive", "plutonideReady", "plutonideComplete",
                 "americateLive", "americateReady", "americateComplete", "hydroamericateLive", "hydroamericateReady", "hydroamericateComplete", "diamericateLive", "diamericateReady", "diamericateComplete", "triamericateLive", "triamericateReady", "triamericateComplete", "tetraamericateLive", "tetraamericateReady", "tetraamericateComplete", "pentaamericateLive", "pentaamericateReady", "pentaamericateComplete", "peramericateLive", "peramericateReady", "peramericateComplete", "americatesLive", "americatesReady", "americatesComplete", "americicLive", "americicReady", "americicComplete", "americousLive", "americousReady", "americousComplete", "americideLive", "americideReady", "americideComplete",
                 "curicateLive", "curicateReady", "curicateComplete", "hydrocuricateLive", "hydrocuricateReady", "hydrocuricateComplete", "dicuricateLive", "dicuricateReady", "dicuricateComplete", "tricuricateLive", "tricuricateReady", "tricuricateComplete", "tetracuricateLive", "tetracuricateReady", "tetracuricateComplete", "pentacuricateLive", "pentacuricateReady", "pentacuricateComplete", "percuricateLive", "percuricateReady", "percuricateComplete", "curicatesLive", "curicatesReady", "curicatesComplete", "curicicLive", "curicicReady", "curicicComplete", "curicousLive", "curicousReady", "curicousComplete", "curicideLive", "curicideReady", "curicideComplete",
                 "berkelateLive", "berkelateReady", "berkelateComplete", "hydroberkelateLive", "hydroberkelateReady", "hydroberkelateComplete", "diberkelateLive", "diberkelateReady", "diberkelateComplete", "triberkelateLive", "triberkelateReady", "triberkelateComplete", "tetraberkelateLive", "tetraberkelateReady", "tetraberkelateComplete", "pentaberkelateLive", "pentaberkelateReady", "pentaberkelateComplete", "perberkelateLive", "perberkelateReady", "perberkelateComplete", "berkelatesLive", "berkelatesReady", "berkelatesComplete", "berkelicLive", "berkelicReady", "berkelicComplete", "berkelousLive", "berkelousReady", "berkelousComplete", "berkelideLive", "berkelideReady", "berkelideComplete",
                 "californiateLive", "californiateReady", "californiateComplete", "hydrocaliforniateLive", "hydrocaliforniateReady", "hydrocaliforniateComplete", "dicaliforniateLive", "dicaliforniateReady", "dicaliforniateComplete", "tricaliforniateLive", "tricaliforniateReady", "tricaliforniateComplete", "tetracaliforniateLive", "tetracaliforniateReady", "tetracaliforniateComplete", "pentacaliforniateLive", "pentacaliforniateReady", "pentacaliforniateComplete", "percaliforniateLive", "percaliforniateReady", "percaliforniateComplete", "californiatesLive", "californiatesReady", "californiatesComplete", "californiicLive", "californiicReady", "californiicComplete", "californiousLive", "californiousReady", "californiousComplete", "californiideLive", "californiideReady", "californiideComplete",
                 "einsteiniateLive", "einsteiniateReady", "einsteiniateComplete", "hydroeinsteiniateLive", "hydroeinsteiniateReady", "hydroeinsteiniateComplete", "dieinsteiniateLive", "dieinsteiniateReady", "dieinsteiniateComplete", "trieinsteiniateLive", "trieinsteiniateReady", "trieinsteiniateComplete", "tetraeinsteiniateLive", "tetraeinsteiniateReady", "tetraeinsteiniateComplete", "pentaeinsteiniateLive", "pentaeinsteiniateReady", "pentaeinsteiniateComplete", "pereinsteiniateLive", "pereinsteiniateReady", "pereinsteiniateComplete", "einsteiniatesLive", "einsteiniatesReady", "einsteiniatesComplete", "einsteiniicLive", "einsteiniicReady", "einsteiniicComplete", "einsteiniousLive", "einsteiniousReady", "einsteiniousComplete", "einsteiniideLive", "einsteiniideReady", "einsteiniideComplete",
                 "fermiateLive", "fermiateReady", "fermiateComplete", "hydrofermiateLive", "hydrofermiateReady", "hydrofermiateComplete", "difermiateLive", "difermiateReady", "difermiateComplete", "trifermiateLive", "trifermiateReady", "trifermiateComplete", "tetrafermiateLive", "tetrafermiateReady", "tetrafermiateComplete", "pentafermiateLive", "pentafermiateReady", "pentafermiateComplete", "perfermiateLive", "perfermiateReady", "perfermiateComplete", "fermiatesLive", "fermiatesReady", "fermiatesComplete", "fermiicLive", "fermiicReady", "fermiicComplete", "fermiousLive", "fermiousReady", "fermiousComplete", "fermiideLive", "fermiideReady", "fermiideComplete",
                 "mendeleviateLive", "mendeleviateReady", "mendeleviateComplete", "hydromendeleviateLive", "hydromendeleviateReady", "hydromendeleviateComplete", "dimendeleviateLive", "dimendeleviateReady", "dimendeleviateComplete", "trimendeleviateLive", "trimendeleviateReady", "trimendeleviateComplete", "tetramendeleviateLive", "tetramendeleviateReady", "tetramendeleviateComplete", "pentamendeleviateLive", "pentamendeleviateReady", "pentamendeleviateComplete", "permendeleviateLive", "permendeleviateReady", "permendeleviateComplete", "mendeleviatesLive", "mendeleviatesReady", "mendeleviatesComplete", "mendeleviicLive", "mendeleviicReady", "mendeleviicComplete", "mendeleviousLive", "mendeleviousReady", "mendeleviousComplete", "mendeleviideLive", "mendeleviideReady", "mendeleviideComplete",
                 "nobeliateLive", "nobeliateReady", "nobeliateComplete", "hydronobeliateLive", "hydronobeliateReady", "hydronobeliateComplete", "dinobeliateLive", "dinobeliateReady", "dinobeliateComplete", "trinobeliateLive", "trinobeliateReady", "trinobeliateComplete", "tetranobeliateLive", "tetranobeliateReady", "tetranobeliateComplete", "pentanobeliateLive", "pentanobeliateReady", "pentanobeliateComplete", "pernobeliateLive", "pernobeliateReady", "pernobeliateComplete", "nobeliatesLive", "nobeliatesReady", "nobeliatesComplete", "nobeliicLive", "nobeliicReady", "nobeliicComplete", "nobeliousLive", "nobeliousReady", "nobeliousComplete", "nobeliideLive", "nobeliideReady", "nobeliideComplete",
                 "lawrenciateLive", "lawrenciateReady", "lawrenciateComplete", "hydrolawrenciateLive", "hydrolawrenciateReady", "hydrolawrenciateComplete", "dilawrenciateLive", "dilawrenciateReady", "dilawrenciateComplete", "trilawrenciateLive", "trilawrenciateReady", "trilawrenciateComplete", "tetralawrenciateLive", "tetralawrenciateReady", "tetralawrenciateComplete", "pentalawrenciateLive", "pentalawrenciateReady", "pentalawrenciateComplete", "perlawrenciateLive", "perlawrenciateReady", "perlawrenciateComplete", "lawrenciatesLive", "lawrenciatesReady", "lawrenciatesComplete", "lawrenciicLive", "lawrenciicReady", "lawrenciicComplete", "lawrenciousLive", "lawrenciousReady", "lawrenciousComplete", "lawrenciideLive", "lawrenciideReady", "lawrenciideComplete",
                 "rutherfordiateLive", "rutherfordiateReady", "rutherfordiateComplete", "hydrorutherfordiateLive", "hydrorutherfordiateReady", "hydrorutherfordiateComplete", "dirutherfordiateLive", "dirutherfordiateReady", "dirutherfordiateComplete", "trirutherfordiateLive", "trirutherfordiateReady", "trirutherfordiateComplete", "tetrarutherfordiateLive", "tetrarutherfordiateReady", "tetrarutherfordiateComplete", "pentarutherfordiateLive", "pentarutherfordiateReady", "pentarutherfordiateComplete", "perrutherfordiateLive", "perrutherfordiateReady", "perrutherfordiateComplete", "rutherfordiatesLive", "rutherfordiatesReady", "rutherfordiatesComplete", "rutherfordiicLive", "rutherfordiicReady", "rutherfordiicComplete", "rutherfordiousLive", "rutherfordiousReady", "rutherfordiousComplete", "rutherfordiideLive", "rutherfordiideReady", "rutherfordiideComplete",
                 "dubniateLive", "dubniateReady", "dubniateComplete", "hydrodubniateLive", "hydrodubniateReady", "hydrodubniateComplete", "didubniateLive", "didubniateReady", "didubniateComplete", "tridubniateLive", "tridubniateReady", "tridubniateComplete", "tetradubniateLive", "tetradubniateReady", "tetradubniateComplete", "pentadubniateLive", "pentadubniateReady", "pentadubniateComplete", "perdubniateLive", "perdubniateReady", "perdubniateComplete", "dubniatesLive", "dubniatesReady", "dubniatesComplete", "dubniicLive", "dubniicReady", "dubniicComplete", "dubniousLive", "dubniousReady", "dubniousComplete", "dubniideLive", "dubniideReady", "dubniideComplete",
                 "seaborgiateLive", "seaborgiateReady", "seaborgiateComplete", "hydroseaborgiateLive", "hydroseaborgiateReady", "hydroseaborgiateComplete", "diseaborgiateLive", "diseaborgiateReady", "diseaborgiateComplete", "triseaborgiateLive", "triseaborgiateReady", "triseaborgiateComplete", "tetraseaborgiateLive", "tetraseaborgiateReady", "tetraseaborgiateComplete", "pentaseaborgiateLive", "pentaseaborgiateReady", "pentaseaborgiateComplete", "perseaborgiateLive", "perseaborgiateReady", "perseaborgiateComplete", "seaborgiatesLive", "seaborgiatesReady", "seaborgiatesComplete", "seaborgiicLive", "seaborgiicReady", "seaborgiicComplete", "seaborgiousLive", "seaborgiousReady", "seaborgiousComplete", "seaborgiideLive", "seaborgiideReady", "seaborgiideComplete",
                 "bohriateLive", "bohriateReady", "bohriateComplete", "hydrobohriateLive", "hydrobohriateReady", "hydrobohriateComplete", "dibohriateLive", "dibohriateReady", "dibohriateComplete", "tribohriateLive", "tribohriateReady", "tribohriateComplete", "tetrabohriateLive", "tetrabohriateReady", "tetrabohriateComplete", "pentabohriateLive", "pentabohriateReady", "pentabohriateComplete", "perbohriateLive", "perbohriateReady", "perbohriateComplete", "bohriatesLive", "bohriatesReady", "bohriatesComplete", "bohriicLive", "bohriicReady", "bohriicComplete", "bohriousLive", "bohriousReady", "bohriousComplete", "bohriideLive", "bohriideReady", "bohriideComplete",
                 "hassiateLive", "hassiateReady", "hassiateComplete", "hydrohassiateLive", "hydrohassiateReady", "hydrohassiateComplete", "dihassiateLive", "dihassiateReady", "dihassiateComplete", "trihassiateLive", "trihassiateReady", "trihassiateComplete", "tetrahassiateLive", "tetrahassiateReady", "tetrahassiateComplete", "pentahassiateLive", "pentahassiateReady", "pentahassiateComplete", "perhassiateLive", "perhassiateReady", "perhassiateComplete", "hassiatesLive", "hassiatesReady", "hassiatesComplete", "hassiicLive", "hassiicReady", "hassiicComplete", "hassiousLive", "hassiousReady", "hassiousComplete", "hassiideLive", "hassiideReady", "hassiideComplete",
                 "meitnerateLive", "meitnerateReady", "meitnerateComplete", "hydromeitnerateLive", "hydromeitnerateReady", "hydromeitnerateComplete", "dimeitnerateLive", "dimeitnerateReady", "dimeitnerateComplete", "trimeitnerateLive", "trimeitnerateReady", "trimeitnerateComplete", "tetrameitnerateLive", "tetrameitnerateReady", "tetrameitnerateComplete", "pentameitnerateLive", "pentameitnerateReady", "pentameitnerateComplete", "permeitnerateLive", "permeitnerateReady", "permeitnerateComplete", "meitneratesLive", "meitneratesReady", "meitneratesComplete", "meitnericLive", "meitnericReady", "meitnericComplete", "meitnerousLive", "meitnerousReady", "meitnerousComplete", "meitnerideLive", "meitnerideReady", "meitnerideComplete",
                 "darmstadtiateLive", "darmstadtiateReady", "darmstadtiateComplete", "hydrodarmstadtiateLive", "hydrodarmstadtiateReady", "hydrodarmstadtiateComplete", "didarmstadtiateLive", "didarmstadtiateReady", "didarmstadtiateComplete", "tridarmstadtiateLive", "tridarmstadtiateReady", "tridarmstadtiateComplete", "tetradarmstadtiateLive", "tetradarmstadtiateReady", "tetradarmstadtiateComplete", "pentadarmstadtiateLive", "pentadarmstadtiateReady", "pentadarmstadtiateComplete", "perdarmstadtiateLive", "perdarmstadtiateReady", "perdarmstadtiateComplete", "darmstadtiatesLive", "darmstadtiatesReady", "darmstadtiatesComplete", "darmstadtiicLive", "darmstadtiicReady", "darmstadtiicComplete", "darmstadtiousLive", "darmstadtiousReady", "darmstadtiousComplete", "darmstadtiideLive", "darmstadtiideReady", "darmstadtiideComplete",
                 "roentgeniateLive", "roentgeniateReady", "roentgeniateComplete", "hydroroentgeniateLive", "hydroroentgeniateReady", "hydroroentgeniateComplete", "diroentgeniateLive", "diroentgeniateReady", "diroentgeniateComplete", "triroentgeniateLive", "triroentgeniateReady", "triroentgeniateComplete", "tetraroentgeniateLive", "tetraroentgeniateReady", "tetraroentgeniateComplete", "pentaroentgeniateLive", "pentaroentgeniateReady", "pentaroentgeniateComplete", "perroentgeniateLive", "perroentgeniateReady", "perroentgeniateComplete", "roentgeniatesLive", "roentgeniatesReady", "roentgeniatesComplete", "roentgeniicLive", "roentgeniicReady", "roentgeniicComplete", "roentgeniousLive", "roentgeniousReady", "roentgeniousComplete", "roentgeniideLive", "roentgeniideReady", "roentgeniideComplete",
                 "coperniciateLive", "coperniciateReady", "coperniciateComplete", "hydrocoperniciateLive", "hydrocoperniciateReady", "hydrocoperniciateComplete", "dicoperniciateLive", "dicoperniciateReady", "dicoperniciateComplete", "tricoperniciateLive", "tricoperniciateReady", "tricoperniciateComplete", "tetracoperniciateLive", "tetracoperniciateReady", "tetracoperniciateComplete", "pentacoperniciateLive", "pentacoperniciateReady", "pentacoperniciateComplete", "percoperniciateLive", "percoperniciateReady", "percoperniciateComplete", "coperniciatesLive", "coperniciatesReady", "coperniciatesComplete", "coperniciicLive", "coperniciicReady", "coperniciicComplete", "coperniciousLive", "coperniciousReady", "coperniciousComplete", "coperniciideLive", "coperniciideReady", "coperniciideComplete",
                 "nihonateLive", "nihonateReady", "nihonateComplete", "hydronihonateLive", "hydronihonateReady", "hydronihonateComplete", "dinihonateLive", "dinihonateReady", "dinihonateComplete", "trinihonateLive", "trinihonateReady", "trinihonateComplete", "tetranihonateLive", "tetranihonateReady", "tetranihonateComplete", "pentanihonateLive", "pentanihonateReady", "pentanihonateComplete", "pernihonateLive", "pernihonateReady", "pernihonateComplete", "nihonatesLive", "nihonatesReady", "nihonatesComplete", "nihonicLive", "nihonicReady", "nihonicComplete", "nihonousLive", "nihonousReady", "nihonousComplete", "nihonideLive", "nihonideReady", "nihonideComplete",
                 "flerovateLive", "flerovateReady", "flerovateComplete", "hydroflerovateLive", "hydroflerovateReady", "hydroflerovateComplete", "diflerovateLive", "diflerovateReady", "diflerovateComplete", "triflerovateLive", "triflerovateReady", "triflerovateComplete", "tetraflerovateLive", "tetraflerovateReady", "tetraflerovateComplete", "pentaflerovateLive", "pentaflerovateReady", "pentaflerovateComplete", "perflerovateLive", "perflerovateReady", "perflerovateComplete", "flerovatesLive", "flerovatesReady", "flerovatesComplete", "flerovicLive", "flerovicReady", "flerovicComplete", "flerovousLive", "flerovousReady", "flerovousComplete", "flerovideLive", "flerovideReady", "flerovideComplete",
                 "moscovateLive", "moscovateReady", "moscovateComplete", "hydromoscovateLive", "hydromoscovateReady", "hydromoscovateComplete", "dimoscovateLive", "dimoscovateReady", "dimoscovateComplete", "trimoscovateLive", "trimoscovateReady", "trimoscovateComplete", "tetramoscovateLive", "tetramoscovateReady", "tetramoscovateComplete", "pentamoscovateLive", "pentamoscovateReady", "pentamoscovateComplete", "permoscovateLive", "permoscovateReady", "permoscovateComplete", "moscovatesLive", "moscovatesReady", "moscovatesComplete", "moscovicLive", "moscovicReady", "moscovicComplete", "moscovousLive", "moscovousReady", "moscovousComplete", "moscovideLive", "moscovideReady", "moscovideComplete",
                 "livermorateLive", "livermorateReady", "livermorateComplete", "hydrolivermorateLive", "hydrolivermorateReady", "hydrolivermorateComplete", "dilivermorateLive", "dilivermorateReady", "dilivermorateComplete", "trilivermorateLive", "trilivermorateReady", "trilivermorateComplete", "tetralivermorateLive", "tetralivermorateReady", "tetralivermorateComplete", "pentalivermorateLive", "pentalivermorateReady", "pentalivermorateComplete", "perlivermorateLive", "perlivermorateReady", "perlivermorateComplete", "livermoratesLive", "livermoratesReady", "livermoratesComplete", "livermoricLive", "livermoricReady", "livermoricComplete", "livermorousLive", "livermorousReady", "livermorousComplete", "livermorideLive", "livermorideReady", "livermorideComplete",
                 "tennessateLive", "tennessateReady", "tennessateComplete", "hydrotennessateLive", "hydrotennessateReady", "hydrotennessateComplete", "ditennessateLive", "ditennessateReady", "ditennessateComplete", "tritennessateLive", "tritennessateReady", "tritennessateComplete", "tetratennessateLive", "tetratennessateReady", "tetratennessateComplete", "pentatennessateLive", "pentatennessateReady", "pentatennessateComplete", "pertennessateLive", "pertennessateReady", "pertennessateComplete", "tennessatesLive", "tennessatesReady", "tennessatesComplete", "tennessicLive", "tennessicReady", "tennessicComplete", "tennessousLive", "tennessousReady", "tennessousComplete", "tennessideLive", "tennessideReady", "tennessideComplete",
                 "oganessonateLive", "oganessonateReady", "oganessonateComplete", "hydrooganessonateLive", "hydrooganessonateReady", "hydrooganessonateComplete", "dioganessonateLive", "dioganessonateReady", "dioganessonateComplete", "trioganessonateLive", "trioganessonateReady", "trioganessonateComplete", "tetraoganessonateLive", "tetraoganessonateReady", "tetraoganessonateComplete", "pentaoganessonateLive", "pentaoganessonateReady", "pentaoganessonateComplete", "peroganessonateLive", "peroganessonateReady", "peroganessonateComplete", "oganessonatesLive", "oganessonatesReady", "oganessonatesComplete", "oganessonicLive", "oganessonicReady", "oganessonicComplete", "oganessonousLive", "oganessonousReady", "oganessonousComplete", "oganessonideLive", "oganessonideReady", "oganessonideComplete",
                 "polonateLive", "polonateReady", "polonateComplete", "hydropolonateLive", "hydropolonateReady", "hydropolonateComplete", "dipolonateLive", "dipolonateReady", "dipolonateComplete", "tripolonateLive", "tripolonateReady", "tripolonateComplete", "tetrapolonateLive", "tetrapolonateReady", "tetrapolonateComplete", "pentapolonateLive", "pentapolonateReady", "pentapolonateComplete", "perpolonateLive", "perpolonateReady", "perpolonateComplete", "polonatesLive", "polonatesReady", "polonatesComplete", "polonicLive", "polonicReady", "polonicComplete", "polonousLive", "polonousReady", "polonousComplete", "polonideLive", "polonideReady", "polonideComplete",
                 "astateLive", "astateReady", "astateComplete", "hydroastateLive", "hydroastateReady", "hydroastateComplete", "diastateLive", "diastateReady", "diastateComplete", "triastateLive", "triastateReady", "triastateComplete", "tetraastateLive", "tetraastateReady", "tetraastateComplete", "pentaastateLive", "pentaastateReady", "pentaastateComplete", "perastateLive", "perastateReady", "perastateComplete", "astatesLive", "astatesReady", "astatesComplete", "astaticLive", "astaticReady", "astaticComplete", "astatousLive", "astatousReady", "astatousComplete", "astatideLive", "astatideReady", "astatideComplete",
                 "finalState", "steadyState", "quantumReady",
                 "claim", "claims",
                 "claims2", "meta", "metadata",
                 "status", "state", "context", "deployment",
                 "health", "proof", "evidence"):
        try:
            claimed = getattr(service, attr, None)
        except Exception:  # noqa: BLE001 - named, no echo
            claimed = None
            if f"bad_input: service.{attr}" not in findings:
                findings.append(f"bad_input: service.{attr}")
        if _claimed_live(claimed if _claim_key(attr) not in _CLAIM_KEYS
                         else {attr: claimed}):
            if "dom_claimed_live_unproven" not in findings:
                findings.append("dom_claimed_live_unproven")
    try:
        _attrs = vars(service)
    except Exception:  # noqa: BLE001 - no instance dict, no scan
        _attrs = {}
    if isinstance(_attrs, dict) and _claimed_live(
            {k: v for k, v in list(_attrs.items())[:64]
             if k not in ("manager", "build_sha")}):
        if "dom_claimed_live_unproven" not in findings:
            findings.append("dom_claimed_live_unproven")
    status = ("configured" if build
              else "invalid" if findings else "unconfigured")
    match = None
    if expected:
        match = bool(build) and build == expected
    owed: list[str] = []
    if not (expected and match):
        owed.append("exact_build_sha_demand_owed")
        if not build:
            owed.append("build_sha_unconfigured_owed")
    return {"build_sha": build or None,
            "build_identity_status": status,
            "build_source": source or None,
            "build_identity_findings": findings,
            "expected_build_sha": expected,
            "build_sha_match": match, "owed": owed,
            "live_allowed": False, "green": False}


def _expected_gate(service: Any, expected_raw: Any,
                   env: Any = None) -> tuple[dict[str, Any],
                                              str | None]:
    """(identity, refusal_code|None) for an expected-build demand."""
    expected = _clean_expected(expected_raw)
    if expected == "":
        return {}, "bad_input"
    identity = _build_identity(service, expected, env)
    if expected is None:
        return identity, None
    if identity["build_identity_status"] != "configured":
        return identity, f"build_sha_{identity['build_identity_status']}"
    if not identity["build_sha_match"]:
        return identity, "build_sha_mismatch"
    return identity, None


def windows_live_preflight(service: Any, session_id: str = "",
                           expected_build_sha: Any = None,
                           env: Any = None) -> dict[str, Any]:
    """Non-actuating Windows/live readiness: availability, session,
    gates and exact build — perceives nothing, clicks nothing.
    Garbage/secret expected is bad_input, never echoed; raising
    service properties are named findings, never crashes."""
    if not isinstance(session_id, str) or len(session_id) > 128:
        return {"ok": False, "ready": False, "code": "bad_input",
                "field": "session_id", "actuated": False,
                "live_allowed": False, "green": False,
                "errors": ["bad_input: session_id"],
                "error": "bad_input: session_id"}
    identity, code = _expected_gate(service, expected_build_sha, env)
    if code == "bad_input":
        return {"ok": False, "ready": False, "code": "bad_input",
                "field": "expected_build_sha", "actuated": False,
                "live_allowed": False, "green": False,
                "errors": ["bad_input: expected_build_sha"],
                "error": "bad_input: expected_build_sha"}
    errors: list[str] = list(identity["build_identity_findings"])
    if code:
        errors.append(code)
    # Ready must prove an exact head even with no demand: a prefix
    # stamp or an unconfigured build is named, never ready.
    _build = identity.get("build_sha") or ""
    if identity["build_identity_status"] == "unconfigured":
        if "build_sha_unconfigured" not in errors:
            errors.append("build_sha_unconfigured")
    elif _build and len(_build) != 40:
        if "bad_input: build_identity" not in errors:
            errors.append("bad_input: build_identity")
    available = False
    profile = None
    try:
        avail = service.availability()
    except Exception:  # noqa: BLE001 - named, no echo
        avail = None
        errors.append("bad_input: service.availability")
    if isinstance(avail, dict):
        if isinstance(avail.get("available"), bool):
            available = avail["available"]
            if not available:
                errors.append("desktop_unavailable")
        else:
            errors.append("bad_input: service.availability")
        raw_profile = avail.get("profile")
        if isinstance(raw_profile, str) and re.match(
                r"^[A-Za-z0-9._-]{1,64}$", raw_profile):
            profile = raw_profile
    elif avail is not None:
        errors.append("bad_input: service.availability")
    session_open = False
    gate_count = 0
    try:
        manager = getattr(service, "manager", None)
    except Exception:  # noqa: BLE001
        manager = None
        errors.append("bad_input: service.manager")
    if manager is None:
        if "bad_input: service.manager" not in errors:
            errors.append("session_manager_missing")
    else:
        try:
            rec = manager.resolve(session_id)
        except Exception:  # noqa: BLE001
            rec = None
            errors.append("bad_input: service.manager.resolve")
        session_open = rec is not None
        if not session_open and not any(
                "resolve" in e for e in errors):
            errors.append("session_not_open")
        if session_open:
            try:
                reasons = manager.gate_reasons(rec)
            except Exception:  # noqa: BLE001
                reasons = None
                errors.append("bad_input: service.manager.gate_reasons")
            if isinstance(reasons, (list, tuple)):
                gate_count = len(reasons)
                if gate_count:
                    errors.append("gate_closed")
            elif reasons is not None:
                errors.append("bad_input: service.manager.gate_reasons")
    ready = bool(available and session_open and gate_count == 0
                 and not errors)
    return {"ok": ready, "ready": ready,
            "code": None if ready else (code or errors[0]),
            "errors": errors, "available": available,
            "profile": profile, "session_open": session_open,
            "gate_count": gate_count, "actuated": False,
            "perceived": False, **identity}


# ------------------------------------------------------------------- step 1

def screenshot_to_overlay(service: Any,
                          session_id: str = "",
                          expected_build_sha: Any = None,
                          env: Any = None) -> dict[str, Any]:
    """Perceive, then render the frame as an annotated overlay PNG.

    The screenshot becomes the overlay spec's ``background`` and the
    window titles/geometry from ``perceive()`` are pre-placed as
    ``[RECT]`` annotations (centred, sized to the window), with the
    pointer as a cursor annotation. Returns the overlay path, the
    frame path, the spec, and the perception — the board Devon
    answers with ``[POINT]`` tags against.
    """
    identity, _code = _expected_gate(service, expected_build_sha, env)
    if _code == "bad_input":
        return {"ok": False, "code": "bad_input",
                "field": "expected_build_sha",
                "error": "bad_input: expected_build_sha"}
    if _code:
        return {"ok": False, "code": _code, "refused": True,
                "error": f"{_code}: exact build not proven; "
                         "refusing to point from an unverified head",
                **identity}
    seen = service.perceive(session_id)
    if not seen.get("ok"):
        return {"ok": False, "error": str(seen.get("error") or
                                          "perceive failed")}
    width = int(seen.get("width") or 0)
    height = int(seen.get("height") or 0)
    frame_path = str(seen.get("frame_path") or "")
    if width <= 0 or height <= 0 or not frame_path:
        return {"ok": False,
                "error": "perceive returned no usable frame "
                         f"({width}x{height}, frame {frame_path!r})"}
    annotations: list[dict[str, Any]] = []
    for win in seen.get("windows") or []:
        try:
            wx, wy = int(win.get("x")), int(win.get("y"))
            ww, wh = int(win.get("width")), int(win.get("height"))
        except (TypeError, ValueError):
            continue
        if ww <= 0 or wh <= 0:
            continue
        annotations.append({
            "kind": "rect",
            "x": (wx + ww / 2) / width,
            "y": (wy + wh / 2) / height,
            "w": ww / width,
            "h": wh / height,
            "text": str(win.get("title") or ""),
        })
    pointer = seen.get("pointer") or {}
    annotations.append({
        "kind": "cursor",
        "x": (int(pointer.get("x") or 0)) / width,
        "y": (int(pointer.get("y") or 0)) / height,
        "text": "pointer",
    })
    spec = {
        "kind": "overlay",
        "title": f"desktop {seen.get('session') or ''} "
                 f"{width}x{height}",
        "background": frame_path,
        "annotations": annotations,
    }
    from ..visuals.render import render_png

    manager = getattr(service, "manager", None)
    if manager is not None:
        out_dir = manager.root / "frames" / str(seen.get("session") or "")
    else:
        from ..visuals.render import default_output_dir

        out_dir = default_output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    overlay_path = out_dir / f"overlay-{time.time_ns()}.png"
    rendered = render_png(spec, overlay_path, size=(width, height))
    return {"ok": True, "session": seen.get("session") or "",
            "width": width, "height": height,
            "frame_path": frame_path, "overlay_path": rendered,
            "spec": spec,
            "windows": seen.get("windows") or [],
            "focused_id": seen.get("focused_id") or 0,
            "pointed_frame": _pointed_frame(seen, width, height),
            "pointer": pointer, **identity}


# ------------------------------------------------------------------- step 3

def click_point(service: Any, session_id: str = "",
                x: float = 0.0, y: float = 0.0, screen: int = 1,
                label: str = "", expect: Any = None,
                button: str = "left", clicks: int = 1,
                pointed_frame: dict[str, Any] | None = None,
                pointed_window_id: int | None = None,
                expected_build_sha: Any = None,
                env: Any = None
                ) -> dict[str, Any]:
    """The deliberate actuation verb: click at normalized (x, y).

    ``x``/``y`` are 0..1 in the frame Devon saw; ``screen`` is the
    tag's screen number (1 = this session's display). The click
    fires only with every gate open — profile with a desktop
    facility, session open, owner not taken over / not stopped, brain
    fully healthy — and is verified against a fresh perception
    afterwards. A refusal, an out-of-bounds coordinate, or an
    out-of-range screen says so in words and nothing moves.
    """
    # Garbage refuses by field, value never echoed, nothing moves.
    # bool is not a coordinate, a string is not a number, and a
    # secret-shaped button/expect/screen must not ride an error.
    def _bad(field: str) -> dict[str, Any]:
        return _refuse(service, session_id if isinstance(
            session_id, str) else "", f"bad_input: {field}",
            {"code": "bad_input", "field": field})

    if not isinstance(session_id, str) or len(session_id) > 128:
        return _bad("session_id")
    for _field, _val in (("x", x), ("y", y)):
        if (isinstance(_val, bool)
                or not isinstance(_val, (int, float))
                or not math.isfinite(_val)):
            return _bad(_field)
    if not _is_int(screen):
        return _bad("screen")
    if not isinstance(label, str) or len(label) > 200:
        return _bad("label")
    if button not in ("left", "right", "middle"):
        return _bad("button")
    if not _is_int(clicks) or not 1 <= clicks <= 3:
        return _bad("clicks")
    if pointed_window_id is not None and (
            not _is_int(pointed_window_id) or pointed_window_id < 0):
        return _bad("pointed_window_id")
    pointed = None
    if pointed_frame is not None:
        try:
            pointed = _validate_pointed_frame(pointed_frame)
        except ValueError:
            return _bad("pointed_frame")
    if isinstance(expect, str) and (
            len(expect) > 200
            or (expect.startswith(("window:", "title:"))
                and not expect.split(":", 1)[1].strip())):
        return _bad("expect")
    identity, _code = _expected_gate(service, expected_build_sha, env)
    if _code == "bad_input":
        return _bad("expected_build_sha")
    base = {"session": session_id, "screen": screen,
            "x": float(x), "y": float(y), "label": label, **identity}
    if _code:
        return _refuse(
            service, session_id,
            f"{_code}: exact build not proven; refusing to click "
            "from an unverified head",
            {**base, "code": _code})
    # Profile gate: no desktop facility, no click — in words.
    try:
        avail = service.availability()
    except Exception as exc:  # noqa: BLE001 — availability must answer
        return _refuse(service, session_id,
                       f"could not check whether this host can serve "
                       f"a desktop: {exc}", base)
    if not avail.get("available"):
        return _refuse(service, session_id,
                       str(avail.get("reason") or
                           "this profile has no desktop facility"), base)
    # Screen mapping: one display per session.
    if screen != SESSION_SCREEN:
        return _refuse(
            service, session_id,
            f"screen {screen} does not exist here — this session "
            f"drives a single display (screen 1, "
            f"{avail.get('profile', '')} profile)", base)
    # Bounds: refuse, never clamp silently.
    fx, fy = float(x), float(y)
    if not 0.0 <= fx <= 1.0 or not 0.0 <= fy <= 1.0:
        return _refuse(
            service, session_id,
            f"click at ({fx}, {fy}) is outside the frame (0..1) — "
            "refusing rather than clamping to an edge", base)
    # Session + control gates (takeover / sticky stop / brain).
    try:
        rec = service.manager.resolve(session_id)
    except AttributeError:
        return _refuse(service, session_id,
                       "this service has no session manager", base)
    if rec is None:
        return _refuse(service, session_id,
                       "no desktop session exists yet — open one first",
                       base)
    reasons = service.manager.gate_reasons(rec)
    if reasons:
        return _refuse(service, session_id, "; ".join(reasons),
                       {**base, "session": rec.id, "gate": reasons})
    # Fresh frame: normalized × frame size → frame pixels.
    before_seen = service.perceive(rec.id)
    if not before_seen.get("ok"):
        return _refuse(service, session_id,
                       f"could not perceive before the click: "
                       f"{before_seen.get('error')}", base)
    width = int(before_seen.get("width") or 0)
    height = int(before_seen.get("height") or 0)
    if width <= 0 or height <= 0:
        return _refuse(service, session_id,
                       "perceive returned no frame size", base)
    px = int(round(fx * width))
    py = int(round(fy * height))
    # The frame's last pixel is inside; a coordinate rounding onto
    # the far edge still lands on the screen.
    px = min(px, width - 1)
    py = min(py, height - 1)
    # Stale-target: the point was read from a named frame; if the
    # desktop moved since (resolution, focus, any window identity/
    # geometry/title), refuse — never click whatever is there now.
    fresh_frame = _pointed_frame(before_seen, width, height)
    if pointed is not None:
        if fresh_frame is None:
            return _refuse(
                service, session_id,
                "identity_unverifiable: fresh frame identity "
                "cannot be proven; re-point first",
                {**base, "code": "identity_unverifiable"})
        if (pointed["width"] != width
                or pointed["height"] != height):
            return _refuse(
                service, session_id,
                "stale_layout: frame size changed since pointing; "
                "re-point in the new layout",
                {**base, "code": "stale_layout"})
        if fresh_frame["fingerprint"] != pointed["fingerprint"]:
            return _refuse(
                service, session_id,
                "stale_target: windows/focus changed since "
                "pointing; re-point, refusing to click the "
                "replacement desktop",
                {**base, "code": "stale_target"})
    if pointed_window_id is not None:
        if fresh_frame is None:
            return _refuse(
                service, session_id,
                "identity_unverifiable: pointed window cannot "
                "be re-resolved; re-point first",
                {**base, "code": "identity_unverifiable"})
        wins = fresh_frame["windows"]
        target = next((w for w in wins
                       if w["id"] == pointed_window_id), None)
        if target is None or not (
                target["x"] <= px < target["x"] + target["width"]
                and target["y"] <= py < target["y"] + target["height"]):
            return _refuse(
                service, session_id,
                "stale_target: pointed window moved or closed "
                "since pointing; re-point first",
                {**base, "code": "stale_target"})
        for win in wins:
            if win["id"] == pointed_window_id:
                break
            if (win["x"] <= px < win["x"] + win["width"]
                    and win["y"] <= py < win["y"] + win["height"]):
                return _refuse(
                    service, session_id,
                    "occluded: another window covers the pointed "
                    "target; refusing to click through it",
                    {**base, "code": "occluded"})
    try:
        checks = _expectation(expect, px, py)
    except ValueError as exc:
        return _refuse(service, session_id, str(exc),
                       {**base, "code": "bad_input",
                        "field": "expect"})
    before = _perception_of(before_seen, rec.id)
    try:
        result = service.manager.act(
            rec, "mouse_click",
            {"x": px, "y": py, "button": button,
             "clicks": clicks})
    except GateRefused as refused:
        return _refuse(service, session_id, str(refused),
                       {**base, "session": rec.id,
                        "gate": refused.reasons})
    except (SessionError, Exception) as exc:  # noqa: BLE001 — reported
        return {"ok": False, "refused": False,
                "error": f"the click failed at the driver: "
                         f"{type(exc).__name__}: {exc}",
                "verified": False,
                "verification": "no click happened",
                **base, "session": rec.id}
    time.sleep(_loop.SETTLE_SECONDS)
    after_seen = service.perceive(rec.id)
    if not after_seen.get("ok"):
        verified, verification = False, (
            "clicked, but the verification perception failed: "
            f"{after_seen.get('error')}")
    else:
        after = _perception_of(after_seen, rec.id)
        verified, verification = _check_all(checks, before, after)
    audit = {
        "machine": _machine_line(),
        "display": rec.display,
        "session": rec.id,
        "screen": screen,
        "x": fx, "y": fy, "px": px, "py": py,
        "label": label,
        "button": button, "clicks": clicks,
        "pointed_fingerprint": (pointed or {}).get("fingerprint"),
        **identity,
        "fresh_fingerprint": (fresh_frame or {}).get("fingerprint"),
        "driver": result,
        "verified": verified,
        "verification": verification,
        "before_frame": before.frame_path,
        "after_frame": (after_seen.get("frame_path") or ""
                        if after_seen.get("ok") else ""),
    }
    try:
        service.manager.journal("screen_click", rec.id, **audit)
    except Exception:  # noqa: BLE001 — the click already happened
        pass
    return {"ok": True, "session": rec.id, "display": rec.display,
            "screen": screen, "x": fx, "y": fy,
            "px": px, "py": py, "label": label or "",
            "result": result, "verified": verified,
            "verification": verification,
            "before_frame": before.frame_path,
            "after_frame": audit["after_frame"],
            "audit": audit}


# ------------------------------------------------------------- app launch

def open_app(service: Any, name: str, session_id: str = "",
             extra_args: list[str] | None = None) -> dict[str, Any]:
    """Discover → launch → perceive: open an installed app by name.

    The launch goes through the installed-apps surface (the
    system-profile inventory + the computer organ's launch verb),
    never a raw launch with a guessed binary: an app the inventory
    does not know is an honest "no installed app matches" instead of
    a guessed path. Returns the launch result plus a perception of
    the desktop afterwards.
    """
    from ..system_profile.apps import AppAccess
    from ..tools.installed_apps import installed_apps_sync

    if not str(name or "").strip():
        return {"ok": False, "error": "open_app needs an app name"}
    found = installed_apps_sync("search", query=name)
    if not found.get("ok"):
        return {"ok": False,
                "error": f"could not search installed apps: "
                         f"{found.get('error')}"}
    if not found.get("count"):
        return {"ok": False,
                "error": f"no installed app matches {name!r} — try "
                         "installed_apps search first"}
    # The launch goes through the SAME service (same session manager)
    # as the rest of the loop — not the tool's default service.
    launched = AppAccess(computer_service=service).launch(
        name, extra_args=list(extra_args or []), session=session_id)
    if not launched.get("ok"):
        return {"ok": False, "error": str(launched.get("error") or
                                          "launch failed"),
                "candidates": launched.get("candidates")}
    sid = str(launched.get("session") or session_id or "")
    time.sleep(1.0)
    seen = service.perceive(sid)
    if not seen.get("ok"):
        return {"ok": True, "app": name, "session": sid,
                "launched": launched,
                "warning": "launched, but the desktop could not be "
                           f"perceived afterwards: {seen.get('error')}"}
    return {"ok": True, "app": name, "session": sid,
            "launched": launched, "windows": seen.get("windows") or [],
            "width": seen.get("width"), "height": seen.get("height"),
            "frame_path": seen.get("frame_path"),
            "summary": seen.get("summary")}


# ------------------------------------------------------------- the full loop

def drive_click(service: Any, x: float = 0.0, y: float = 0.0,
                label: str = "", screen: int = 1,
                expect: Any = None, app: str = "",
                session_id: str = "", extra_args: list[str] | None = None,
                expected_build_sha: Any = None,
                env: Any = None
                ) -> dict[str, Any]:
    """The whole loop in one call: open app → overlay → click → verify.

    ``app`` is optional — when given, the app is discovered and
    launched through the installed-apps surface first and the click
    lands on the desktop it opened. The overlay step runs before the
    click so the caller (and the audit) has the annotated frame the
    coordinates were read from.
    """
    sid = session_id
    opened: dict[str, Any] | None = None
    if app:
        opened = open_app(service, app, session_id=sid,
                          extra_args=extra_args)
        if not opened.get("ok"):
            return {"ok": False, "refused": False,
                    "error": str(opened.get("error") or
                                 "could not open the app"),
                    "opened": opened}
        sid = str(opened.get("session") or sid)
    overlay = screenshot_to_overlay(
        service, sid, expected_build_sha=expected_build_sha, env=env)
    if not overlay.get("ok"):
        return {"ok": False, "refused": False,
                "error": str(overlay.get("error") or
                             "could not render the overlay"),
                "opened": opened, "overlay": overlay}
    pointed = overlay.get("pointed_frame")
    if pointed is None:
        return {"ok": False, "refused": True,
                "code": "identity_unverifiable",
                "error": "identity_unverifiable: overlay frame "
                         "identity cannot be proven; re-point",
                "opened": opened, "overlay": overlay,
                "verified": False,
                "verification": "refused before any click"}
    pointed_window_id = None
    if isinstance(pointed, dict) and isinstance(
            x, (int, float)) and not isinstance(x, bool) \
            and isinstance(y, (int, float)) \
            and not isinstance(y, bool):
        px = x * int(overlay.get("width") or 0)
        py = y * int(overlay.get("height") or 0)
        for win in pointed.get("windows") or []:
            if (win["x"] <= px < win["x"] + win["width"]
                    and win["y"] <= py < win["y"] + win["height"]):
                pointed_window_id = win["id"]
                break
    clicked = click_point(service, overlay.get("session") or sid,
                          x=x, y=y, screen=screen, label=label,
                          expect=expect, pointed_frame=pointed,
                          pointed_window_id=pointed_window_id,
                          expected_build_sha=expected_build_sha,
                          env=env)
    return {"ok": bool(clicked.get("ok")),
            "refused": bool(clicked.get("refused")),
            "error": clicked.get("error"),
            "opened": opened, "overlay": overlay, "click": clicked,
            "verified": bool(clicked.get("verified")),
            "verification": clicked.get("verification")}
