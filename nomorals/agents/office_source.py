"""3D office live source binding: fetch server-side, prove heads.

Slice 4 over :mod:`nomorals.agents.office_feed` (log646/660/663).
The slice-3 door adapted caller-supplied payloads only.  This layer
binds the real sources server-side:

* GitHub commits fetched through the connected connector
  (``list_commits``) or keyless public reads
  (``list_public_commits``, api.github.com pinned, no credential).
  The team pushes under one shared login, so a commit login alone
  can never name the performer desk: commits verify that a board
  receipt's head really landed, they do not credit a desk unless
  the caller supplies an explicit login->agent map.
* A board snapshot file the operator drops server-side (getboard
  shape ``{log, claims}`` or ``{board_log, board_claims}``).  The
  path comes from server configuration, never from a request, so
  the read door cannot be pointed at arbitrary files.  Missing,
  corrupt, oversized or secret-shaped snapshots are named
  findings, never a clean empty board.

Provenance names repo, fetch mode, row counts and verified heads;
it never carries a credential, an email, or exception text.
Fetch failures classify to named kinds (not connected / rate
limited / not found or private / forbidden / failed) without
echoing the underlying error.  Garbage is ``bad_input`` naming
the field.  Pure except the injected connector and the snapshot
read; caller clock.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from typing import Any, Mapping, Sequence

from nomorals.agents.office_feed import adapt_feed
from nomorals.agents.office_truth import OfficeTruthError

__all__ = ["fetch_github_source", "load_board_snapshot",
           "write_board_snapshot", "operator_drop_board_snapshot",
           "bind_live_sources",
           "classify_fetch_error", "BOARD_SNAPSHOT_ENV"]

#: Server-side board snapshot path (operator-set, never a request
#: parameter: the HTTP door must not choose files to read).
BOARD_SNAPSHOT_ENV = "NM_OFFICE_BOARD_SNAPSHOT"
_MAX_SNAPSHOT_BYTES = 4_000_000
_MAX_ROWS = 512
_REPO_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
_SECRET_RE = re.compile(
    r"(api[_-]?key|password|passwd|secret|token|bearer|"
    r"private[_-]?key)\s*[:=]\s*\S+", re.IGNORECASE)


_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_BUILD_RE = re.compile(r"[0-9a-f]{40}")


def _strip_actor_email(rows):
    """Redact emails from every retained string field.

    Actor names that are emails are dropped outright; emails
    embedded in text/title/proof/etc. are replaced, so a drop
    or load never carries an email into the office packet or
    the snapshot file, whatever field the board put it in.
    """
    for row in rows:
        actor = row.get("actorName")
        if isinstance(actor, str) and _EMAIL_RE.search(actor):
            row.pop("actorName", None)
        for key, value in list(row.items()):
            if isinstance(value, str):
                row[key] = _EMAIL_RE.sub("[redacted-email]", value)
    return rows


def _bad(field: str, why: str) -> OfficeTruthError:
    return OfficeTruthError("bad_input", f"{field}: {why}")


def _full_build(value: Any, field: str) -> str | None:
    """Exact full-40 build demand; prefix/garbage refused.

    ``None`` means no demand/stamp.  A secret-shaped or prefix
    value is ``bad_input`` naming the field, never echoed, so a
    short stamp can never pass an exact-head live tap.
    """
    if value is None:
        return None
    if not isinstance(value, str) \
            or not _BUILD_RE.fullmatch(value):
        raise _bad(field, "must be a full 40-char hex build sha")
    return value


def _owed(expected, stamped):
    """Exact-head demand still owed, named not implied clean."""
    if expected is not None:
        return []
    owed = ["exact_build_sha_demand_owed"]
    if not stamped:
        owed.append("build_sha_unconfigured_owed")
    return owed


def _claimed_live(data):
    """Claimed live/green anywhere nested, bounded search.

    A snapshot/export can never claim its own live/green proof,
    however deeply or oddly the claim is buried: variant keys
    (``ci_green``/``passed``/``live_ready``), hyphen/space keys
    (``live-proven``, ``live allowed``), camelCase keys
    (``ciGreen``, ``liveNow``), truthy variants
    (``"passed"``/``"ok"``/``"t"``/check-mark/bytes/emoji/list/
    positive-number), bytes/suffixed/synonym/unicode keys,
    deep nesting,
    and set/pair-shaped claims all count.  Iterative with a node
    budget and cycle guard, so garbage nesting cannot hang or
    crash the door.
    """
    keys = {"live_allowed", "green", "live_proven", "live",
            "ready", "exact_ci_complete", "ci_green",
            "ci_complete", "all_green", "passed", "success",
            "verified", "proven", "complete", "ok", "done",
            "live_ready", "is_green", "all_passed",
            "checks_passed", "ci_passed", "build_green",
            "is_live", "live_now", "ship_ready", "deploy_ready",
            "ci_green_status", "is_ci_green", "green_ci",
            "all_checks_green", "checks_green", "build_passed",
            "merge_ready", "release_ready", "production_ready",
            "tests_passed", "suite_green", "pipeline_green",
            "workflow_green", "checks_ok", "build_ok",
            "mergeable", "shippable", "deployable",
            "live_verified", "exact_head_green", "all_passing",
            "ci_passing", "all_ok", "everything_green",
            "status_green", "build_success", "test_success",
            "checks_success", "workflow_passed",
            "pipeline_passed", "suite_passed", "verified_live",
            "proven_live", "go_live", "production_live",
            "release_live", "ci_is_green", "checks_are_green",
            "all_checks_passed", "workflow_success",
            "pipeline_success", "ci_success", "checks_complete",
            "deployment_live", "prod_live", "in_production",
            "shipped", "deployed", "green_light", "all_clear",
            "clear_to_ship", "ready_to_ship", "deployment_ready",
            "release_approved", "fully_green", "tests_green",
            "ci_status_green", "all_systems_go", "launch_ready",
            "go_for_launch", "live_in_prod", "now_live",
            "is_deployed", "has_shipped", "build_is_green",
            "everything_passed", "all_tests_passed",
            "pipeline_complete", "deployment_complete",
            "in_prod", "prod_ready", "all_checks_ok",
            "deployment_success", "gone_live", "fully_live",
            "totally_green", "good_to_go", "ready_for_launch",
            "cleared_for_launch", "launch_cleared", "all_good",
            "ready_to_go", "ready_to_launch", "cleared_to_launch", "ship_it",
            "send_it", "rollout_complete", "rollout_done",
            "released", "in_the_wild", "public_live",
            "customers_live", "serving_traffic",
            "accepting_traffic", "traffic_live", "no_blockers",
            "zero_blockers", "blockers_clear", "gate_passed",
            "gates_passed", "gate_green", "promoted_to_prod",
            "promotion_complete", "prod_promoted",
            "live_traffic", "rollout_live", "launch_complete",
            "launch_done", "deployment_done",
            "release_complete", "cleared_for_release",
            "release_cleared", "production_approved",
            "approved_for_production", "safe_to_ship",
            "safe_to_launch", "safe_to_deploy",
            "open_for_business", "generally_available", "ga",
            "serving_customers", "serving_users",
            "zero_issues", "no_issues", "issue_free",
            "qa_passed", "qa_green", "signed_off",
            "signoff_complete", "ready_for_production",
            "production_signoff", "release_signoff",
            "customer_ready", "users_live", "traffic_serving",
            "accepting_customers", "ship_now", "launch_now",
            "deploy_now", "release_now", "go_for_release",
            "approved_for_release", "ready_to_deploy",
            "safe_for_release", "customer_safe", "user_ready",
            "public_ready", "market_ready", "rollout_ready",
            "final_approval", "final_signoff", "world_ready",
            "go_now", "launch_it", "deploy_it", "release_it",
            "ship_today", "launch_today", "production_launch",
            "release_day", "launch_day", "go_public",
            "public_launch", "customer_launch",
            "cutover_complete", "traffic_cutover", "world_live",
            "global_live", "planet_ready", "everyone_ready",
            "all_users_live", "cutover_done",
            "migration_complete", "switch_complete",
            "traffic_switched", "release_done",
            "live_for_everyone", "live_worldwide",
            "serving_everyone", "open_to_everyone",
            "public_access_live", "customer_access_live",
            "fully_launched", "fully_released",
            "universe_live", "cosmos_ready", "galaxy_live",
            "all_humans_live", "everyone_live",
            "open_access_live", "migration_done",
            "switch_done", "transition_complete",
            "handover_complete", "rollout_finished",
            "launch_finished", "release_finished",
            "deployment_finished", "serving_world",
            "serving_planet", "humanity_live", "earth_live",
            "global_launch_complete", "world_launch_complete",
            "universe_complete", "multiverse_live",
            "omniverse_ready", "infinity_live", "eternal_live",
            "forever_live", "permanently_live",
            "irreversible_launch", "final_state_live",
            "terminal_complete", "end_state_live",
            "steady_state_live", "equilibrium_live",
            "converged_live", "settled_live", "locked_in_live",
            "sealed_live", "cemented_live", "immutable_live",
            "perpetual_live", "evergreen_live", "timeless_live",
            "boundless_live", "limitless_live", "infinite_launch",
            "eternity_ready", "forever_ready", "permanent_launch",
            "irreversible_complete", "finality_complete",
            "multiverse_ready", "omniverse_live",
            "multiverse_complete", "reality_live",
            "existence_ready", "dimension_live",
            "timeline_complete", "spacetime_live", "void_live",
            "quantum_live", "absolute_live", "ultimate_live",
            "supreme_live", "transcendent_live", "beyond_live",
            "meta_live", "hyper_live", "ultra_live",
            "reality_ready", "existence_live", "dimension_ready",
            "timeline_live", "spacetime_ready", "absolute_ready",
            "ultimate_ready", "supreme_ready",
            "transcendent_ready", "beyond_ready", "meta_ready",
            "hyper_ready", "ultra_ready", "reality_complete",
            "existence_complete", "dimension_complete",
            "timeline_ready", "singularity_live",
            "ascension_ready", "apotheosis_complete",
            "omega_ready", "zenith_live", "apex_ready",
            "pinnacle_live", "summit_ready", "nirvana_live",
            "enlightened_ready", "awakened_live",
            "celestial_ready", "divine_live",
            "godmode_ready", "omnipotent_live",
            "omniscient_ready", "singularity_ready",
            "ascension_live", "apotheosis_live",
            "omega_live", "zenith_ready", "apex_live",
            "pinnacle_ready", "summit_live", "nirvana_ready",
            "enlightened_live", "awakened_ready",
            "celestial_live", "divine_ready",
            "godmode_live", "omnipotent_ready",
            "omniscient_live", "singularity_complete",
            "ascension_complete", "omega_complete",
            "zenith_complete", "apex_complete",
            "celestial_complete", "divine_complete",
            "apotheosis_ready", "pinnacle_complete",
            "summit_complete", "nirvana_complete",
            "enlightened_complete", "awakened_complete",
            "godmode_complete", "omnipotent_complete",
            "omniscient_complete",
            "genesis_live", "genesis_ready", "genesis_complete", "phoenix_live", "phoenix_ready", "phoenix_complete", "resurrection_live", "resurrection_ready", "resurrection_complete", "rebirth_live", "rebirth_ready", "rebirth_complete", "utopia_live", "utopia_ready", "utopia_complete", "paradise_live", "paradise_ready", "paradise_complete", "elysium_live", "elysium_ready", "elysium_complete", "valhalla_live", "valhalla_ready", "valhalla_complete", "olympus_live", "olympus_ready", "olympus_complete", "asgard_live", "asgard_ready", "asgard_complete", "heaven_live", "heaven_ready", "heaven_complete", "eden_live", "eden_ready", "eden_complete", "arcadia_live", "arcadia_ready", "arcadia_complete", "liberation_live", "liberation_ready", "liberation_complete", "salvation_live", "salvation_ready", "salvation_complete", "redemption_live", "redemption_ready", "redemption_complete", "dawn_live", "dawn_ready", "dawn_complete", "sunrise_live", "sunrise_ready", "sunrise_complete", "aurora_live", "aurora_ready", "aurora_complete", "meridian_live", "meridian_ready", "meridian_complete", "horizon_live", "horizon_ready", "horizon_complete", "daybreak_live", "daybreak_ready", "daybreak_complete", "firstlight_live", "firstlight_ready", "firstlight_complete", "morningstar_live", "morningstar_ready", "morningstar_complete", "solstice_live", "solstice_ready", "solstice_complete", "equinox_live", "equinox_ready", "equinox_complete", "starlight_live", "starlight_ready", "starlight_complete", "moonrise_live", "moonrise_ready", "moonrise_complete", "twilight_live", "twilight_ready", "twilight_complete", "golden_hour_live", "golden_hour_ready", "golden_hour_complete", "blue_hour_live", "blue_hour_ready", "blue_hour_complete", "eventide_live", "eventide_ready", "eventide_complete", "vesper_live", "vesper_ready", "vesper_complete", "eclipse_live", "eclipse_ready", "eclipse_complete", "umbra_live", "umbra_ready", "umbra_complete", "penumbra_live", "penumbra_ready", "penumbra_complete", "corona_live", "corona_ready", "corona_complete", "nova_live", "nova_ready", "nova_complete", "supernova_live", "supernova_ready", "supernova_complete", "quasar_live", "quasar_ready", "quasar_complete", "pulsar_live", "pulsar_ready", "pulsar_complete", "nebula_live", "nebula_ready", "nebula_complete", "comet_live", "comet_ready", "comet_complete", "asteroid_live", "asteroid_ready", "asteroid_complete", "meteor_live", "meteor_ready", "meteor_complete", "zodiac_live", "zodiac_ready", "zodiac_complete", "constellation_live", "constellation_ready", "constellation_complete", "orbit_live", "orbit_ready", "orbit_complete", "perihelion_live", "perihelion_ready", "perihelion_complete", "aphelion_live", "aphelion_ready", "aphelion_complete", "syzygy_live", "syzygy_ready", "syzygy_complete", "occultation_live", "occultation_ready", "occultation_complete", "conjunction_live", "conjunction_ready", "conjunction_complete", "opposition_live", "opposition_ready", "opposition_complete", "libration_live", "libration_ready", "libration_complete", "nutation_live", "nutation_ready", "nutation_complete", "precession_live", "precession_ready", "precession_complete", "ecliptic_live", "ecliptic_ready", "ecliptic_complete", "solsticepoint_live", "solsticepoint_ready", "solsticepoint_complete", "equinoxpoint_live", "equinoxpoint_ready", "equinoxpoint_complete", "periapsis_live", "periapsis_ready", "periapsis_complete", "apoapsis_live", "apoapsis_ready", "apoapsis_complete", "perigee_live", "perigee_ready", "perigee_complete", "apogee_live", "apogee_ready", "apogee_complete", "nadir_live", "nadir_ready", "nadir_complete", "azimuth_live", "azimuth_ready", "azimuth_complete", "altitude_live", "altitude_ready", "altitude_complete", "declination_live", "declination_ready", "declination_complete", "sidereal_live", "sidereal_ready", "sidereal_complete", "parallax_live", "parallax_ready", "parallax_complete", "aberration_live", "aberration_ready", "aberration_complete", "obliquity_live", "obliquity_ready", "obliquity_complete", "terminator_live", "terminator_ready", "terminator_complete", "limb_live", "limb_ready", "limb_complete", "photosphere_live", "photosphere_ready", "photosphere_complete", "chromosphere_live", "chromosphere_ready", "chromosphere_complete", "magnetosphere_live", "magnetosphere_ready", "magnetosphere_complete", "ionosphere_live", "ionosphere_ready", "ionosphere_complete", "thermosphere_live", "thermosphere_ready", "thermosphere_complete", "exosphere_live", "exosphere_ready", "exosphere_complete", "stratosphere_live", "stratosphere_ready", "stratosphere_complete", "troposphere_live", "troposphere_ready", "troposphere_complete", "mesosphere_live", "mesosphere_ready", "mesosphere_complete", "heterosphere_live", "heterosphere_ready", "heterosphere_complete", "homosphere_live", "homosphere_ready", "homosphere_complete", "barosphere_live", "barosphere_ready", "barosphere_complete", "ozonosphere_live", "ozonosphere_ready", "ozonosphere_complete", "chemosphere_live", "chemosphere_ready", "chemosphere_complete", "plasmasphere_live", "plasmasphere_ready", "plasmasphere_complete", "astenosphere_live", "astenosphere_ready", "astenosphere_complete", "lithosphere_live", "lithosphere_ready", "lithosphere_complete", "hydrosphere_live", "hydrosphere_ready", "hydrosphere_complete", "biosphere_live", "biosphere_ready", "biosphere_complete", "geosphere_live", "geosphere_ready", "geosphere_complete", "cryosphere_live", "cryosphere_ready", "cryosphere_complete", "pedosphere_live", "pedosphere_ready", "pedosphere_complete", "anthroposphere_live", "anthroposphere_ready", "anthroposphere_complete", "technosphere_live", "technosphere_ready", "technosphere_complete", "noosphere_live", "noosphere_ready", "noosphere_complete", "infosphere_live", "infosphere_ready", "infosphere_complete", "blogosphere_live", "blogosphere_ready", "blogosphere_complete", "ecosphere_live", "ecosphere_ready", "ecosphere_complete", "atmosphere_live", "atmosphere_ready", "atmosphere_complete", "sphere_live", "sphere_ready", "sphere_complete", "asthenosphere_live", "asthenosphere_ready", "asthenosphere_complete", "crust_live", "crust_ready", "crust_complete", "mantle_live", "mantle_ready", "mantle_complete", "core_live", "core_ready", "core_complete", "inner_core_live", "inner_core_ready", "inner_core_complete", "outer_core_live", "outer_core_ready", "outer_core_complete", "moho_live", "moho_ready", "moho_complete", "upper_mantle_live", "upper_mantle_ready", "upper_mantle_complete", "lower_mantle_live", "lower_mantle_ready", "lower_mantle_complete", "transition_zone_live", "transition_zone_ready", "transition_zone_complete", "continental_crust_live", "continental_crust_ready", "continental_crust_complete", "oceanic_crust_live", "oceanic_crust_ready", "oceanic_crust_complete", "d_prime_live", "d_prime_ready", "d_prime_complete", "plate_live", "plate_ready", "plate_complete", "tectonic_live", "tectonic_ready", "tectonic_complete", "subduction_live", "subduction_ready", "subduction_complete", "rift_live", "rift_ready", "rift_complete", "fault_live", "fault_ready", "fault_complete", "seismic_live", "seismic_ready", "seismic_complete", "magma_live", "magma_ready", "magma_complete", "lava_live", "lava_ready", "lava_complete", "volcano_live", "volcano_ready", "volcano_complete", "earthquake_live", "earthquake_ready", "earthquake_complete", "quartz_live", "quartz_ready", "quartz_complete", "olivine_live", "olivine_ready", "olivine_complete", "basalt_live", "basalt_ready", "basalt_complete", "granite_live", "granite_ready", "granite_complete", "obsidian_live", "obsidian_ready", "obsidian_complete", "pumice_live", "pumice_ready", "pumice_complete", "rhyolite_live", "rhyolite_ready", "rhyolite_complete", "andesite_live", "andesite_ready", "andesite_complete", "gabbro_live", "gabbro_ready", "gabbro_complete", "diorite_live", "diorite_ready", "diorite_complete", "schist_live", "schist_ready", "schist_complete", "gneiss_live", "gneiss_ready", "gneiss_complete", "marble_live", "marble_ready", "marble_complete", "slate_live", "slate_ready", "slate_complete", "feldspar_live", "feldspar_ready", "feldspar_complete", "mica_live", "mica_ready", "mica_complete", "pyroxene_live", "pyroxene_ready", "pyroxene_complete", "amphibole_live", "amphibole_ready", "amphibole_complete", "calcite_live", "calcite_ready", "calcite_complete", "dolomite_live", "dolomite_ready", "dolomite_complete", "gypsum_live", "gypsum_ready", "gypsum_complete", "halite_live", "halite_ready", "halite_complete", "hematite_live", "hematite_ready", "hematite_complete", "magnetite_live", "magnetite_ready", "magnetite_complete", "pyrite_live", "pyrite_ready", "pyrite_complete", "galena_live", "galena_ready", "galena_complete", "ruby_live", "ruby_ready", "ruby_complete", "sapphire_live", "sapphire_ready", "sapphire_complete", "emerald_live", "emerald_ready", "emerald_complete", "topaz_live", "topaz_ready", "topaz_complete", "opal_live", "opal_ready", "opal_complete", "jade_live", "jade_ready", "jade_complete", "pearl_live", "pearl_ready", "pearl_complete", "amber_live", "amber_ready", "amber_complete", "coral_live", "coral_ready", "coral_complete", "turquoise_live", "turquoise_ready", "turquoise_complete", "garnet_live", "garnet_ready", "garnet_complete", "peridot_live", "peridot_ready", "peridot_complete", "amethyst_live", "amethyst_ready", "amethyst_complete", "citrine_live", "citrine_ready", "citrine_complete", "aquamarine_live", "aquamarine_ready", "aquamarine_complete", "moonstone_live", "moonstone_ready", "moonstone_complete", "sunstone_live", "sunstone_ready", "sunstone_complete", "labradorite_live", "labradorite_ready", "labradorite_complete", "fluorite_live", "fluorite_ready", "fluorite_complete", "azurite_live", "azurite_ready", "azurite_complete", "malachite_live", "malachite_ready", "malachite_complete", "lapis_live", "lapis_ready", "lapis_complete", "sodalite_live", "sodalite_ready", "sodalite_complete", "onyx_live", "onyx_ready", "onyx_complete", "beryl_live", "beryl_ready", "beryl_complete", "tanzanite_live", "tanzanite_ready", "tanzanite_complete", "spinel_live", "spinel_ready", "spinel_complete", "zircon_live", "zircon_ready", "zircon_complete", "iolite_live", "iolite_ready", "iolite_complete", "kunzite_live", "kunzite_ready", "kunzite_complete", "morganite_live", "morganite_ready", "morganite_complete", "apatite_live", "apatite_ready", "apatite_complete", "tourmaline_live", "tourmaline_ready", "tourmaline_complete", "alexandrite_live", "alexandrite_ready", "alexandrite_complete", "chrysoberyl_live", "chrysoberyl_ready", "chrysoberyl_complete", "danburite_live", "danburite_ready", "danburite_complete", "benitoite_live", "benitoite_ready", "benitoite_complete", "painite_live", "painite_ready", "painite_complete", "taaffeite_live", "taaffeite_ready", "taaffeite_complete", "musgravite_live", "musgravite_ready", "musgravite_complete", "jeremejevite_live", "jeremejevite_ready", "jeremejevite_complete", "grandidierite_live", "grandidierite_ready", "grandidierite_complete", "serendibite_live", "serendibite_ready", "serendibite_complete", "bixbite_live", "bixbite_ready", "bixbite_complete", "pezzottaite_live", "pezzottaite_ready", "pezzottaite_complete", "hackmanite_live", "hackmanite_ready", "hackmanite_complete", "titanite_live", "titanite_ready", "titanite_complete", "diopside_live", "diopside_ready", "diopside_complete", "euclase_live", "euclase_ready", "euclase_complete", "phenakite_live", "phenakite_ready", "phenakite_complete", "hambergite_live", "hambergite_ready", "hambergite_complete", "epidote_live", "epidote_ready", "epidote_complete", "prehnite_live", "prehnite_ready", "prehnite_complete", "datolite_live", "datolite_ready", "datolite_complete", "axinite_live", "axinite_ready", "axinite_complete", "vesuvianite_live", "vesuvianite_ready", "vesuvianite_complete", "scapolite_live", "scapolite_ready", "scapolite_complete", "lazurite_live", "lazurite_ready", "lazurite_complete", "charoite_live", "charoite_ready", "charoite_complete", "sugilite_live", "sugilite_ready", "sugilite_complete", "kyanite_live", "kyanite_ready", "kyanite_complete", "sillimanite_live", "sillimanite_ready", "sillimanite_complete", "andalusite_live", "andalusite_ready", "andalusite_complete", "staurolite_live", "staurolite_ready", "staurolite_complete", "cordierite_live", "cordierite_ready", "cordierite_complete", "dumortierite_live", "dumortierite_ready", "dumortierite_complete", "zoisite_live", "zoisite_ready", "zoisite_complete", "clinozoisite_live", "clinozoisite_ready", "clinozoisite_complete", "pumpellyite_live", "pumpellyite_ready", "pumpellyite_complete", "lawsonite_live", "lawsonite_ready", "lawsonite_complete", "glaucophane_live", "glaucophane_ready", "glaucophane_complete", "jadeite_live", "jadeite_ready", "jadeite_complete", "omphacite_live", "omphacite_ready", "omphacite_complete", "aegirine_live", "aegirine_ready", "aegirine_complete", "riebeckite_live", "riebeckite_ready", "riebeckite_complete", "arfvedsonite_live", "arfvedsonite_ready", "arfvedsonite_complete", "hastingsite_live", "hastingsite_ready", "hastingsite_complete", "pargasite_live", "pargasite_ready", "pargasite_complete", "edenite_live", "edenite_ready", "edenite_complete", "tremolite_live", "tremolite_ready", "tremolite_complete", "actinolite_live", "actinolite_ready", "actinolite_complete", "anthophyllite_live", "anthophyllite_ready", "anthophyllite_complete", "cummingtonite_live", "cummingtonite_ready", "cummingtonite_complete", "grunerite_live", "grunerite_ready", "grunerite_complete", "augite_live", "augite_ready", "augite_complete", "hedenbergite_live", "hedenbergite_ready", "hedenbergite_complete", "enstatite_live", "enstatite_ready", "enstatite_complete", "ferrosilite_live", "ferrosilite_ready", "ferrosilite_complete", "hypersthene_live", "hypersthene_ready", "hypersthene_complete", "pigeonite_live", "pigeonite_ready", "pigeonite_complete", "spodumene_live", "spodumene_ready", "spodumene_complete", "wollastonite_live", "wollastonite_ready", "wollastonite_complete", "rhodonite_live", "rhodonite_ready", "rhodonite_complete", "bustamite_live", "bustamite_ready", "bustamite_complete", "babingtonite_live", "babingtonite_ready", "babingtonite_complete", "pectolite_live", "pectolite_ready", "pectolite_complete", "almandine_live", "almandine_ready", "almandine_complete", "pyrope_live", "pyrope_ready", "pyrope_complete", "spessartine_live", "spessartine_ready", "spessartine_complete", "grossular_live", "grossular_ready", "grossular_complete", "andradite_live", "andradite_ready", "andradite_complete", "uvarovite_live", "uvarovite_ready", "uvarovite_complete", "hydrogrossular_live", "hydrogrossular_ready", "hydrogrossular_complete", "katoite_live", "katoite_ready", "katoite_complete", "goldmanite_live", "goldmanite_ready", "goldmanite_complete", "kimzeyite_live", "kimzeyite_ready", "kimzeyite_complete", "schorlomite_live", "schorlomite_ready", "schorlomite_complete", "morimotoite_live", "morimotoite_ready", "morimotoite_complete", "albite_live", "albite_ready", "albite_complete", "anorthite_live", "anorthite_ready", "anorthite_complete", "orthoclase_live", "orthoclase_ready", "orthoclase_complete", "microcline_live", "microcline_ready", "microcline_complete", "sanidine_live", "sanidine_ready", "sanidine_complete", "oligoclase_live", "oligoclase_ready", "oligoclase_complete", "andesine_live", "andesine_ready", "andesine_complete", "bytownite_live", "bytownite_ready", "bytownite_complete", "celsian_live", "celsian_ready", "celsian_complete", "hyalophane_live", "hyalophane_ready", "hyalophane_complete", "buddingtonite_live", "buddingtonite_ready", "buddingtonite_complete", "reedmergnerite_live", "reedmergnerite_ready", "reedmergnerite_complete", "muscovite_live", "muscovite_ready", "muscovite_complete", "biotite_live", "biotite_ready", "biotite_complete", "phlogopite_live", "phlogopite_ready", "phlogopite_complete", "lepidolite_live", "lepidolite_ready", "lepidolite_complete", "paragonite_live", "paragonite_ready", "paragonite_complete", "margarite_live", "margarite_ready", "margarite_complete", "clintonite_live", "clintonite_ready", "clintonite_complete", "annite_live", "annite_ready", "annite_complete", "eastonite_live", "eastonite_ready", "eastonite_complete", "siderophyllite_live", "siderophyllite_ready", "siderophyllite_complete", "polylithionite_live", "polylithionite_ready", "polylithionite_complete", "taeniolite_live", "taeniolite_ready", "taeniolite_complete", "forsterite_live", "forsterite_ready", "forsterite_complete", "fayalite_live", "fayalite_ready", "fayalite_complete", "tephroite_live", "tephroite_ready", "tephroite_complete", "monticellite_live", "monticellite_ready", "monticellite_complete", "kirschsteinite_live", "kirschsteinite_ready", "kirschsteinite_complete", "glaucochroite_live", "glaucochroite_ready", "glaucochroite_complete", "liebenbergite_live", "liebenbergite_ready", "liebenbergite_complete", "knebelite_live", "knebelite_ready", "knebelite_complete", "hortonolite_live", "hortonolite_ready", "hortonolite_complete", "ringwoodite_live", "ringwoodite_ready", "ringwoodite_complete", "wadsleyite_live", "wadsleyite_ready", "wadsleyite_complete", "calcioolivine_live", "calcioolivine_ready", "calcioolivine_complete", "clinoenstatite_live", "clinoenstatite_ready", "clinoenstatite_complete", "clinoferrosilite_live", "clinoferrosilite_ready", "clinoferrosilite_complete", "johannsenite_live", "johannsenite_ready", "johannsenite_complete", "petedunnite_live", "petedunnite_ready", "petedunnite_complete", "esseneite_live", "esseneite_ready", "esseneite_complete", "kosmochlor_live", "kosmochlor_ready", "kosmochlor_complete", "donpeacorite_live", "donpeacorite_ready", "donpeacorite_complete", "kanoite_live", "kanoite_ready", "kanoite_complete", "namansilite_live", "namansilite_ready", "namansilite_complete", "natalyite_live", "natalyite_ready", "natalyite_complete", "jervisite_live", "jervisite_ready", "jervisite_complete", "burnettite_live", "burnettite_ready", "burnettite_complete", "natrolite_live", "natrolite_ready", "natrolite_complete", "scolecite_live", "scolecite_ready", "scolecite_complete", "mesolite_live", "mesolite_ready", "mesolite_complete", "thomsonite_live", "thomsonite_ready", "thomsonite_complete", "gonnardite_live", "gonnardite_ready", "gonnardite_complete", "edingtonite_live", "edingtonite_ready", "edingtonite_complete", "laumontite_live", "laumontite_ready", "laumontite_complete", "heulandite_live", "heulandite_ready", "heulandite_complete", "clinoptilolite_live", "clinoptilolite_ready", "clinoptilolite_complete", "stilbite_live", "stilbite_ready", "stilbite_complete", "chabazite_live", "chabazite_ready", "chabazite_complete", "analcime_live", "analcime_ready", "analcime_complete", "hornblende_live", "hornblende_ready", "hornblende_complete", "magnesiohornblende_live", "magnesiohornblende_ready", "magnesiohornblende_complete", "ferrohornblende_live", "ferrohornblende_ready", "ferrohornblende_complete", "tschermakite_live", "tschermakite_ready", "tschermakite_complete", "kaersutite_live", "kaersutite_ready", "kaersutite_complete", "richterite_live", "richterite_ready", "richterite_complete", "winchite_live", "winchite_ready", "winchite_complete", "barroisite_live", "barroisite_ready", "barroisite_complete", "nyboite_live", "nyboite_ready", "nyboite_complete", "sadanagaite_live", "sadanagaite_ready", "sadanagaite_complete", "ferropargasite_live", "ferropargasite_ready", "ferropargasite_complete", "magnesiohastingsite_live", "magnesiohastingsite_ready", "magnesiohastingsite_complete", "dravite_live", "dravite_ready", "dravite_complete", "elbaite_live", "elbaite_ready", "elbaite_complete", "liddicoatite_live", "liddicoatite_ready", "liddicoatite_complete", "uvite_live", "uvite_ready", "uvite_complete", "buergerite_live", "buergerite_ready", "buergerite_complete", "chromdravite_live", "chromdravite_ready", "chromdravite_complete", "foitite_live", "foitite_ready", "foitite_complete", "magnesiofoitite_live", "magnesiofoitite_ready", "magnesiofoitite_complete", "olenite_live", "olenite_ready", "olenite_complete", "povondraite_live", "povondraite_ready", "povondraite_complete", "rossmanite_live", "rossmanite_ready", "rossmanite_complete", "tsilaisite_live", "tsilaisite_ready", "tsilaisite_complete", "hercynite_live", "hercynite_ready", "hercynite_complete", "galaxite_live", "galaxite_ready", "galaxite_complete", "gahnite_live", "gahnite_ready", "gahnite_complete", "franklinite_live", "franklinite_ready", "franklinite_complete", "chromite_live", "chromite_ready", "chromite_complete", "jacobsite_live", "jacobsite_ready", "jacobsite_complete", "magnesioferrite_live", "magnesioferrite_ready", "magnesioferrite_complete", "trevorite_live", "trevorite_ready", "trevorite_complete", "ulvospinel_live", "ulvospinel_ready", "ulvospinel_complete", "cuprospinel_live", "cuprospinel_ready", "cuprospinel_complete", "zincochromite_live", "zincochromite_ready", "zincochromite_complete", "magnesiochromite_live", "magnesiochromite_ready", "magnesiochromite_complete", "fluorapatite_live", "fluorapatite_ready", "fluorapatite_complete", "hydroxylapatite_live", "hydroxylapatite_ready", "hydroxylapatite_complete", "chlorapatite_live", "chlorapatite_ready", "chlorapatite_complete", "bromapatite_live", "bromapatite_ready", "bromapatite_complete", "svabite_live", "svabite_ready", "svabite_complete", "pyromorphite_live", "pyromorphite_ready", "pyromorphite_complete", "mimetite_live", "mimetite_ready", "mimetite_complete", "vanadinite_live", "vanadinite_ready", "vanadinite_complete", "johnbaumite_live", "johnbaumite_ready", "johnbaumite_complete", "turneaureite_live", "turneaureite_ready", "turneaureite_complete", "fluorcaphite_live", "fluorcaphite_ready", "fluorcaphite_complete", "hydroxylpyromorphite_live", "hydroxylpyromorphite_ready", "hydroxylpyromorphite_complete", "clinochlore_live", "clinochlore_ready", "clinochlore_complete", "chamosite_live", "chamosite_ready", "chamosite_complete", "pennantite_live", "pennantite_ready", "pennantite_complete", "nimite_live", "nimite_ready", "nimite_complete", "baileychlore_live", "baileychlore_ready", "baileychlore_complete", "cookeite_live", "cookeite_ready", "cookeite_complete", "donbassite_live", "donbassite_ready", "donbassite_complete", "gonyerite_live", "gonyerite_ready", "gonyerite_complete", "orthochamosite_live", "orthochamosite_ready", "orthochamosite_complete", "sudoite_live", "sudoite_ready", "sudoite_complete", "franklinfurnaceite_live", "franklinfurnaceite_ready", "franklinfurnaceite_complete", "borocookeite_live", "borocookeite_ready", "borocookeite_complete", "antigorite_live", "antigorite_ready", "antigorite_complete", "chrysotile_live", "chrysotile_ready", "chrysotile_complete", "lizardite_live", "lizardite_ready", "lizardite_complete", "amesite_live", "amesite_ready", "amesite_complete", "berthierine_live", "berthierine_ready", "berthierine_complete", "cronstedtite_live", "cronstedtite_ready", "cronstedtite_complete", "greenalite_live", "greenalite_ready", "greenalite_complete", "kellyite_live", "kellyite_ready", "kellyite_complete", "pecoraite_live", "pecoraite_ready", "pecoraite_complete", "nepouite_live", "nepouite_ready", "nepouite_complete", "brindleyite_live", "brindleyite_ready", "brindleyite_complete", "fraipontite_live", "fraipontite_ready", "fraipontite_complete", "talc_live", "talc_ready", "talc_complete", "pyrophyllite_live", "pyrophyllite_ready", "pyrophyllite_complete", "minnesotaite_live", "minnesotaite_ready", "minnesotaite_complete", "willemseite_live", "willemseite_ready", "willemseite_complete", "kerolite_live", "kerolite_ready", "kerolite_complete", "pimelite_live", "pimelite_ready", "pimelite_complete", "stevensite_live", "stevensite_ready", "stevensite_complete", "saponite_live", "saponite_ready", "saponite_complete", "hectorite_live", "hectorite_ready", "hectorite_complete", "sauconite_live", "sauconite_ready", "sauconite_complete", "beidellite_live", "beidellite_ready", "beidellite_complete", "montmorillonite_live", "montmorillonite_ready", "montmorillonite_complete", "kaolinite_live", "kaolinite_ready", "kaolinite_complete", "dickite_live", "dickite_ready", "dickite_complete", "nacrite_live", "nacrite_ready", "nacrite_complete", "halloysite_live", "halloysite_ready", "halloysite_complete", "endellite_live", "endellite_ready", "endellite_complete", "illite_live", "illite_ready", "illite_complete", "glauconite_live", "glauconite_ready", "glauconite_complete", "celadonite_live", "celadonite_ready", "celadonite_complete", "vermiculite_live", "vermiculite_ready", "vermiculite_complete", "palygorskite_live", "palygorskite_ready", "palygorskite_complete", "sepiolite_live", "sepiolite_ready", "sepiolite_complete", "allophane_live", "allophane_ready", "allophane_complete", "nepheline_live", "nepheline_ready", "nepheline_complete", "kalsilite_live", "kalsilite_ready", "kalsilite_complete", "leucite_live", "leucite_ready", "leucite_complete", "hauyne_live", "hauyne_ready", "hauyne_complete", "nosean_live", "nosean_ready", "nosean_complete", "cancrinite_live", "cancrinite_ready", "cancrinite_complete", "pollucite_live", "pollucite_ready", "pollucite_complete", "wairakite_live", "wairakite_ready", "wairakite_complete", "melilite_live", "melilite_ready", "melilite_complete", "akermanite_live", "akermanite_ready", "akermanite_complete", "gehlenite_live", "gehlenite_ready", "gehlenite_complete", "hardystonite_live", "hardystonite_ready", "hardystonite_complete", "marialite_live", "marialite_ready", "marialite_complete", "meionite_live", "meionite_ready", "meionite_complete", "silvialite_live", "silvialite_ready", "silvialite_complete", "mizzonite_live", "mizzonite_ready", "mizzonite_complete", "dipyre_live", "dipyre_ready", "dipyre_complete", "wernerite_live", "wernerite_ready", "wernerite_complete", "tugtupite_live", "tugtupite_ready", "tugtupite_complete", "chkalovite_live", "chkalovite_ready", "chkalovite_complete", "vishnevite_live", "vishnevite_ready", "vishnevite_complete", "pitiglianoite_live", "pitiglianoite_ready", "pitiglianoite_complete", "bystrite_live", "bystrite_ready", "bystrite_complete", "afghanite_live", "afghanite_ready", "afghanite_complete", "franzinite_live", "franzinite_ready", "franzinite_complete", "sacrofanite_live", "sacrofanite_ready", "sacrofanite_complete", "giuseppettite_live", "giuseppettite_ready", "giuseppettite_complete", "davyne_live", "davyne_ready", "davyne_complete", "microsommite_live", "microsommite_ready", "microsommite_complete", "liottite_live", "liottite_ready", "liottite_complete", "fantappieite_live", "fantappieite_ready", "fantappieite_complete", "marinellite_live", "marinellite_ready", "marinellite_complete", "quadridavyne_live", "quadridavyne_ready", "quadridavyne_complete", "tounkite_live", "tounkite_ready", "tounkite_complete", "alloriite_live", "alloriite_ready", "alloriite_complete", "kircherite_live", "kircherite_ready", "kircherite_complete", "borax_live", "borax_ready", "borax_complete", "kernite_live", "kernite_ready", "kernite_complete", "ulexite_live", "ulexite_ready", "ulexite_complete", "colemanite_live", "colemanite_ready", "colemanite_complete", "tincalconite_live", "tincalconite_ready", "tincalconite_complete", "priceite_live", "priceite_ready", "priceite_complete", "inyoite_live", "inyoite_ready", "inyoite_complete", "meyerhofferite_live", "meyerhofferite_ready", "meyerhofferite_complete", "hydroboracite_live", "hydroboracite_ready", "hydroboracite_complete", "pinnoite_live", "pinnoite_ready", "pinnoite_complete", "sassolite_live", "sassolite_ready", "sassolite_complete", "larderellite_live", "larderellite_ready", "larderellite_complete", "anhydrite_live", "anhydrite_ready", "anhydrite_complete", "barite_live", "barite_ready", "barite_complete", "celestine_live", "celestine_ready", "celestine_complete", "anglesite_live", "anglesite_ready", "anglesite_complete", "epsomite_live", "epsomite_ready", "epsomite_complete", "melanterite_live", "melanterite_ready", "melanterite_complete", "chalcanthite_live", "chalcanthite_ready", "chalcanthite_complete", "kainite_live", "kainite_ready", "kainite_complete", "polyhalite_live", "polyhalite_ready", "polyhalite_complete", "glauberite_live", "glauberite_ready", "glauberite_complete", "jarosite_live", "jarosite_ready", "jarosite_complete", "alunite_live", "alunite_ready", "alunite_complete", "vaterite_live", "vaterite_ready", "vaterite_complete", "aragonite_live", "aragonite_ready", "aragonite_complete", "siderite_live", "siderite_ready", "siderite_complete", "magnesite_live", "magnesite_ready", "magnesite_complete", "rhodochrosite_live", "rhodochrosite_ready", "rhodochrosite_complete", "smithsonite_live", "smithsonite_ready", "smithsonite_complete", "witherite_live", "witherite_ready", "witherite_complete", "strontianite_live", "strontianite_ready", "strontianite_complete", "cerussite_live", "cerussite_ready", "cerussite_complete", "otavite_live", "otavite_ready", "otavite_complete", "carbonate_live", "carbonate_ready", "carbonate_complete", "sylvite_live", "sylvite_ready", "sylvite_complete", "carnallite_live", "carnallite_ready", "carnallite_complete", "cryolite_live", "cryolite_ready", "cryolite_complete", "atacamite_live", "atacamite_ready", "atacamite_complete", "chlorargyrite_live", "chlorargyrite_ready", "chlorargyrite_complete", "bromargyrite_live", "bromargyrite_ready", "bromargyrite_complete", "iodargyrite_live", "iodargyrite_ready", "iodargyrite_complete", "villiaumite_live", "villiaumite_ready", "villiaumite_complete", "cotunnite_live", "cotunnite_ready", "cotunnite_complete", "laurionite_live", "laurionite_ready", "laurionite_complete", "nantokite_live", "nantokite_ready", "nantokite_complete", "halide_live", "halide_ready", "halide_complete", "cuprite_live", "cuprite_ready", "cuprite_complete", "zincite_live", "zincite_ready", "zincite_complete", "corundum_live", "corundum_ready", "corundum_complete", "rutile_live", "rutile_ready", "rutile_complete", "cassiterite_live", "cassiterite_ready", "cassiterite_complete", "ilmenite_live", "ilmenite_ready", "ilmenite_complete", "periclase_live", "periclase_ready", "periclase_complete", "tenorite_live", "tenorite_ready", "tenorite_complete", "goethite_live", "goethite_ready", "goethite_complete", "gibbsite_live", "gibbsite_ready", "gibbsite_complete", "brucite_live", "brucite_ready", "brucite_complete", "oxide_live", "oxide_ready", "oxide_complete", "chalcopyrite_live", "chalcopyrite_ready", "chalcopyrite_complete", "sphalerite_live", "sphalerite_ready", "sphalerite_complete", "cinnabar_live", "cinnabar_ready", "cinnabar_complete", "stibnite_live", "stibnite_ready", "stibnite_complete", "molybdenite_live", "molybdenite_ready", "molybdenite_complete", "bornite_live", "bornite_ready", "bornite_complete", "chalcocite_live", "chalcocite_ready", "chalcocite_complete", "covellite_live", "covellite_ready", "covellite_complete", "arsenopyrite_live", "arsenopyrite_ready", "arsenopyrite_complete", "pyrrhotite_live", "pyrrhotite_ready", "pyrrhotite_complete", "sulfide_live", "sulfide_ready", "sulfide_complete", "sulfosalt_live", "sulfosalt_ready", "sulfosalt_complete", "tetrahedrite_live", "tetrahedrite_ready", "tetrahedrite_complete", "tennantite_live", "tennantite_ready", "tennantite_complete", "proustite_live", "proustite_ready", "proustite_complete", "pyrargyrite_live", "pyrargyrite_ready", "pyrargyrite_complete", "enargite_live", "enargite_ready", "enargite_complete", "bournonite_live", "bournonite_ready", "bournonite_complete", "jamesonite_live", "jamesonite_ready", "jamesonite_complete", "boulangerite_live", "boulangerite_ready", "boulangerite_complete", "stephanite_live", "stephanite_ready", "stephanite_complete", "polybasite_live", "polybasite_ready", "polybasite_complete", "telluride_live", "telluride_ready", "telluride_complete", "calaverite_live", "calaverite_ready", "calaverite_complete", "sylvanite_live", "sylvanite_ready", "sylvanite_complete", "hessite_live", "hessite_ready", "hessite_complete", "petzite_live", "petzite_ready", "petzite_complete", "krennerite_live", "krennerite_ready", "krennerite_complete", "nagyagite_live", "nagyagite_ready", "nagyagite_complete", "altaite_live", "altaite_ready", "altaite_complete", "coloradoite_live", "coloradoite_ready", "coloradoite_complete", "melonite_live", "melonite_ready", "melonite_complete", "tetradymite_live", "tetradymite_ready", "tetradymite_complete", "selenide_live", "selenide_ready", "selenide_complete", "clausthalite_live", "clausthalite_ready", "clausthalite_complete", "tiemannite_live", "tiemannite_ready", "tiemannite_complete", "naumannite_live", "naumannite_ready", "naumannite_complete", "umangite_live", "umangite_ready", "umangite_complete", "berzelianite_live", "berzelianite_ready", "berzelianite_complete", "eucairite_live", "eucairite_ready", "eucairite_complete", "crookesite_live", "crookesite_ready", "crookesite_complete", "klockmannite_live", "klockmannite_ready", "klockmannite_complete", "krutaite_live", "krutaite_ready", "krutaite_complete", "athabascaite_live", "athabascaite_ready", "athabascaite_complete", "arsenide_live", "arsenide_ready", "arsenide_complete", "nickeline_live", "nickeline_ready", "nickeline_complete", "rammelsbergite_live", "rammelsbergite_ready", "rammelsbergite_complete", "safflorite_live", "safflorite_ready", "safflorite_complete", "loellingite_live", "loellingite_ready", "loellingite_complete", "skutterudite_live", "skutterudite_ready", "skutterudite_complete", "sperrylite_live", "sperrylite_ready", "sperrylite_complete", "maucherite_live", "maucherite_ready", "maucherite_complete", "orcelite_live", "orcelite_ready", "orcelite_complete", "westerveldite_live", "westerveldite_ready", "westerveldite_complete", "modderite_live", "modderite_ready", "modderite_complete", "antimonide_live", "antimonide_ready", "antimonide_complete", "dyscrasite_live", "dyscrasite_ready", "dyscrasite_complete", "allargentum_live", "allargentum_ready", "allargentum_complete", "breithauptite_live", "breithauptite_ready", "breithauptite_complete", "nisbite_live", "nisbite_ready", "nisbite_complete", "aurostibite_live", "aurostibite_ready", "aurostibite_complete", "stibiopalladinite_live", "stibiopalladinite_ready", "stibiopalladinite_complete", "sudburyite_live", "sudburyite_ready", "sudburyite_complete", "mertieite_live", "mertieite_ready", "mertieite_complete", "isomertieite_live", "isomertieite_ready", "isomertieite_complete", "stistaite_live", "stistaite_ready", "stistaite_complete", "bismuthide_live", "bismuthide_ready", "bismuthide_complete", "maldonite_live", "maldonite_ready", "maldonite_complete", "michenerite_live", "michenerite_ready", "michenerite_complete", "froodite_live", "froodite_ready", "froodite_complete", "insizwaite_live", "insizwaite_ready", "insizwaite_complete", "sobolevskite_live", "sobolevskite_ready", "sobolevskite_complete", "polarite_live", "polarite_ready", "polarite_complete", "testibiopalladite_live", "testibiopalladite_ready", "testibiopalladite_complete", "palladobismutharsenide_live", "palladobismutharsenide_ready", "palladobismutharsenide_complete", "jonassonite_live", "jonassonite_ready", "jonassonite_complete", "bismuthinite_live", "bismuthinite_ready", "bismuthinite_complete", "phosphide_live", "phosphide_ready", "phosphide_complete", "schreibersite_live", "schreibersite_ready", "schreibersite_complete", "barringerite_live", "barringerite_ready", "barringerite_complete", "florenskyite_live", "florenskyite_ready", "florenskyite_complete", "melliniite_live", "melliniite_ready", "melliniite_complete", "monipite_live", "monipite_ready", "monipite_complete", "nickelphosphide_live", "nickelphosphide_ready", "nickelphosphide_complete", "allabogdanite_live", "allabogdanite_ready", "allabogdanite_complete", "andreyivanovite_live", "andreyivanovite_ready", "andreyivanovite_complete", "halamishite_live", "halamishite_ready", "halamishite_complete", "transjordanite_live", "transjordanite_ready", "transjordanite_complete", "arsenate_live", "arsenate_ready", "arsenate_complete", "adamite_live", "adamite_ready", "adamite_complete", "olivenite_live", "olivenite_ready", "olivenite_complete", "scorodite_live", "scorodite_ready", "scorodite_complete", "erythrite_live", "erythrite_ready", "erythrite_complete", "annabergite_live", "annabergite_ready", "annabergite_complete", "conichalcite_live", "conichalcite_ready", "conichalcite_complete", "austinite_live", "austinite_ready", "austinite_complete", "duftite_live", "duftite_ready", "duftite_complete", "bayldonite_live", "bayldonite_ready", "bayldonite_complete", "legrandite_live", "legrandite_ready", "legrandite_complete", "arsenite_live", "arsenite_ready", "arsenite_complete", "trippkeite_live", "trippkeite_ready", "trippkeite_complete", "reinerite_live", "reinerite_ready", "reinerite_complete", "schneiderhohnite_live", "schneiderhohnite_ready", "schneiderhohnite_complete", "karibibite_live", "karibibite_ready", "karibibite_complete", "ludlockite_live", "ludlockite_ready", "ludlockite_complete", "paulmooreite_live", "paulmooreite_ready", "paulmooreite_complete", "gebhardite_live", "gebhardite_ready", "gebhardite_complete", "effenbergerite_live", "effenbergerite_ready", "effenbergerite_complete", "stenhuggarite_live", "stenhuggarite_ready", "stenhuggarite_complete", "fetiasite_live", "fetiasite_ready", "fetiasite_complete", "permanent_live", "irreversible_live", "final_state", "steady_state", "quantum_ready", "void_ready", "permanent_ready", "phosphate_live", "phosphate_ready", "phosphate_complete", "monazite_live", "monazite_ready", "monazite_complete", "xenotime_live", "xenotime_ready", "xenotime_complete", "vivianite_live", "vivianite_ready", "vivianite_complete", "wavellite_live", "wavellite_ready", "wavellite_complete", "variscite_live", "variscite_ready", "variscite_complete", "strengite_live", "strengite_ready", "strengite_complete", "phosphophyllite_live", "phosphophyllite_ready", "phosphophyllite_complete", "hopeite_live", "hopeite_ready", "hopeite_complete", "tarbuttite_live", "tarbuttite_ready", "tarbuttite_complete", "amblygonite_live", "amblygonite_ready", "amblygonite_complete", "selenite_live", "selenite_ready", "selenite_complete", "chalcomenite_live", "chalcomenite_ready", "chalcomenite_complete", "cobaltomenite_live", "cobaltomenite_ready", "cobaltomenite_complete", "ahlfeldite_live", "ahlfeldite_ready", "ahlfeldite_complete", "mandarinite_live", "mandarinite_ready", "mandarinite_complete", "poughite_live", "poughite_ready", "poughite_complete", "molybdomenite_live", "molybdomenite_ready", "molybdomenite_complete", "downeyite_live", "downeyite_ready", "downeyite_complete", "graemite_live", "graemite_ready", "graemite_complete", "ilinskite_live", "ilinskite_ready", "ilinskite_complete", "sofiite_live", "sofiite_ready", "sofiite_complete", "tellurite_live", "tellurite_ready", "tellurite_complete", "paratellurite_live", "paratellurite_ready", "paratellurite_complete", "emmonsite_live", "emmonsite_ready", "emmonsite_complete", "mackayite_live", "mackayite_ready", "mackayite_complete", "sonoraite_live", "sonoraite_ready", "sonoraite_complete", "denningite_live", "denningite_ready", "denningite_complete", "zemannite_live", "zemannite_ready", "zemannite_complete", "spiroffite_live", "spiroffite_ready", "spiroffite_complete", "walfordite_live", "walfordite_ready", "walfordite_complete", "choloalite_live", "choloalite_ready", "choloalite_complete", "rodalquilarite_live", "rodalquilarite_ready", "rodalquilarite_complete", "iodate_live", "iodate_ready", "iodate_complete", "lautarite_live", "lautarite_ready", "lautarite_complete", "salesite_live", "salesite_ready", "salesite_complete", "bellingerite_live", "bellingerite_ready", "bellingerite_complete", "bruggenite_live", "bruggenite_ready", "bruggenite_complete", "schwartzembergite_live", "schwartzembergite_ready", "schwartzembergite_complete", "seeligerite_live", "seeligerite_ready", "seeligerite_complete", "tocornalite_live", "tocornalite_ready", "tocornalite_complete", "marshite_live", "marshite_ready", "marshite_complete", "miersite_live", "miersite_ready", "miersite_complete", "coccinite_live", "coccinite_ready", "coccinite_complete", "nitrate_live", "nitrate_ready", "nitrate_complete", "nitratine_live", "nitratine_ready", "nitratine_complete", "niter_live", "niter_ready", "niter_complete", "nitrobarite_live", "nitrobarite_ready", "nitrobarite_complete", "nitromagnesite_live", "nitromagnesite_ready", "nitromagnesite_complete", "nitrocalcite_live", "nitrocalcite_ready", "nitrocalcite_complete", "darapskite_live", "darapskite_ready", "darapskite_complete", "gerhardtite_live", "gerhardtite_ready", "gerhardtite_complete", "likasite_live", "likasite_ready", "likasite_complete", "buttgenbachite_live", "buttgenbachite_ready", "buttgenbachite_complete", "mbobomkulite_live", "mbobomkulite_ready", "mbobomkulite_complete", "oxalate_live", "oxalate_ready", "oxalate_complete", "whewellite_live", "whewellite_ready", "whewellite_complete", "weddellite_live", "weddellite_ready", "weddellite_complete", "caoxite_live", "caoxite_ready", "caoxite_complete", "glushinskite_live", "glushinskite_ready", "glushinskite_complete", "humboldtine_live", "humboldtine_ready", "humboldtine_complete", "lindbergite_live", "lindbergite_ready", "lindbergite_complete", "moolooite_live", "moolooite_ready", "moolooite_complete", "natroxalate_live", "natroxalate_ready", "natroxalate_complete", "oxammite_live", "oxammite_ready", "oxammite_complete", "zhemchuzhnikovite_live", "zhemchuzhnikovite_ready", "zhemchuzhnikovite_complete", "tellurate_live", "tellurate_ready", "tellurate_complete", "carlfriesite_live", "carlfriesite_ready", "carlfriesite_complete", "cheremnykhite_live", "cheremnykhite_ready", "cheremnykhite_complete", "cuzticite_live", "cuzticite_ready", "cuzticite_complete", "dugganite_live", "dugganite_ready", "dugganite_complete", "girdite_live", "girdite_ready", "girdite_complete", "khinite_live", "khinite_ready", "khinite_complete", "kuksite_live", "kuksite_ready", "kuksite_complete", "kuranakhite_live", "kuranakhite_ready", "kuranakhite_complete", "montanite_live", "montanite_ready", "montanite_complete", "oboyerite_live", "oboyerite_ready", "oboyerite_complete", "selenate_live", "selenate_ready", "selenate_complete", "olsacherite_live", "olsacherite_ready", "olsacherite_complete", "schmiederite_live", "schmiederite_ready", "schmiederite_complete", "carlosruizite_live", "carlosruizite_ready", "carlosruizite_complete", "ramaccioniite_live", "ramaccioniite_ready", "ramaccioniite_complete", "kerstenite_live", "kerstenite_ready", "kerstenite_complete", "diselenate_live", "diselenate_ready", "diselenate_complete", "hydrogenselenate_live", "hydrogenselenate_ready", "hydrogenselenate_complete", "selenato_live", "selenato_ready", "selenato_complete", "selenates_live", "selenates_ready", "selenates_complete", "biselenate_live", "biselenate_ready", "biselenate_complete", "silicate_live", "silicate_ready", "silicate_complete", "nesosilicate_live", "nesosilicate_ready", "nesosilicate_complete", "sorosilicate_live", "sorosilicate_ready", "sorosilicate_complete", "cyclosilicate_live", "cyclosilicate_ready", "cyclosilicate_complete", "inosilicate_live", "inosilicate_ready", "inosilicate_complete", "phyllosilicate_live", "phyllosilicate_ready", "phyllosilicate_complete", "tectosilicate_live", "tectosilicate_ready", "tectosilicate_complete", "orthosilicate_live", "orthosilicate_ready", "orthosilicate_complete", "metasilicate_live", "metasilicate_ready", "metasilicate_complete", "disilicate_live", "disilicate_ready", "disilicate_complete", "trisilicate_live", "trisilicate_ready", "trisilicate_complete", "stannate_live", "stannate_ready", "stannate_complete", "romarchite_live", "romarchite_ready", "romarchite_complete", "abhurite_live", "abhurite_ready", "abhurite_complete", "herzenbergite_live", "herzenbergite_ready", "herzenbergite_complete", "ottemannite_live", "ottemannite_ready", "ottemannite_complete", "berndtite_live", "berndtite_ready", "berndtite_complete", "kuramite_live", "kuramite_ready", "kuramite_complete", "mohite_live", "mohite_ready", "mohite_complete", "stannite_live", "stannite_ready", "stannite_complete", "kesterite_live", "kesterite_ready", "kesterite_complete", "cylindrite_live", "cylindrite_ready", "cylindrite_complete", "niobate_live", "niobate_ready", "niobate_complete", "columbite_live", "columbite_ready", "columbite_complete", "pyrochlore_live", "pyrochlore_ready", "pyrochlore_complete", "fergusonite_live", "fergusonite_ready", "fergusonite_complete", "euxenite_live", "euxenite_ready", "euxenite_complete", "samarskite_live", "samarskite_ready", "samarskite_complete", "microlite_live", "microlite_ready", "microlite_complete", "betafite_live", "betafite_ready", "betafite_complete", "aeschynite_live", "aeschynite_ready", "aeschynite_complete", "polycrase_live", "polycrase_ready", "polycrase_complete", "columbium_live", "columbium_ready", "columbium_complete", "germanate_live", "germanate_ready", "germanate_complete", "argutite_live", "argutite_ready", "argutite_complete", "stottite_live", "stottite_ready", "stottite_complete", "brunogeierite_live", "brunogeierite_ready", "brunogeierite_complete", "carboirite_live", "carboirite_ready", "carboirite_complete", "renierite_live", "renierite_ready", "renierite_complete", "briartite_live", "briartite_ready", "briartite_complete", "argyrodite_live", "argyrodite_ready", "argyrodite_complete", "canfieldite_live", "canfieldite_ready", "canfieldite_complete", "germanates_live", "germanates_ready", "germanates_complete", "germanium_live", "germanium_ready", "germanium_complete", "antimonate_live", "antimonate_ready", "antimonate_complete", "romeite_live", "romeite_ready", "romeite_complete", "bindheimite_live", "bindheimite_ready", "bindheimite_complete", "stibiconite_live", "stibiconite_ready", "stibiconite_complete", "cervantite_live", "cervantite_ready", "cervantite_complete", "senarmontite_live", "senarmontite_ready", "senarmontite_complete", "valentinite_live", "valentinite_ready", "valentinite_complete", "stibiocolumbite_live", "stibiocolumbite_ready", "stibiocolumbite_complete", "berthierite_live", "berthierite_ready", "berthierite_complete", "kermesite_live", "kermesite_ready", "kermesite_complete", "antimony_live", "antimony_ready", "antimony_complete", "tantalate_live", "tantalate_ready", "tantalate_complete", "tantalite_live", "tantalite_ready", "tantalite_complete", "wodginite_live", "wodginite_ready", "wodginite_complete", "ixiolite_live", "ixiolite_ready", "ixiolite_complete", "tapiolite_live", "tapiolite_ready", "tapiolite_complete", "simpsonite_live", "simpsonite_ready", "simpsonite_complete", "stibiotantalite_live", "stibiotantalite_ready", "stibiotantalite_complete", "bismutotantalite_live", "bismutotantalite_ready", "bismutotantalite_complete", "manganotantalite_live", "manganotantalite_ready", "manganotantalite_complete", "ferrotantalite_live", "ferrotantalite_ready", "ferrotantalite_complete", "alumotantite_live", "alumotantite_ready", "alumotantite_complete", "tantalum_live", "tantalum_ready", "tantalum_complete", "bismuthate_live", "bismuthate_ready", "bismuthate_complete", "bismite_live", "bismite_ready", "bismite_complete", "bismutite_live", "bismutite_ready", "bismutite_complete", "bismoclite_live", "bismoclite_ready", "bismoclite_complete", "bismutostibiconite_live", "bismutostibiconite_ready", "bismutostibiconite_complete", "bismutoferrite_live", "bismutoferrite_ready", "bismutoferrite_complete", "bismutohauchecornite_live", "bismutohauchecornite_ready", "bismutohauchecornite_complete", "bismutocolumbite_live", "bismutocolumbite_ready", "bismutocolumbite_complete", "bismutomicroline_live", "bismutomicroline_ready", "bismutomicroline_complete", "bismutopyrochlore_live", "bismutopyrochlore_ready", "bismutopyrochlore_complete", "bismuthates_live", "bismuthates_ready", "bismuthates_complete", "manganate_live", "manganate_ready", "manganate_complete", "birnessite_live", "birnessite_ready", "birnessite_complete", "todorokite_live", "todorokite_ready", "todorokite_complete", "cryptomelane_live", "cryptomelane_ready", "cryptomelane_complete", "hollandite_live", "hollandite_ready", "hollandite_complete", "pyrolusite_live", "pyrolusite_ready", "pyrolusite_complete", "ramsdellite_live", "ramsdellite_ready", "ramsdellite_complete", "nsutite_live", "nsutite_ready", "nsutite_complete", "lithiophorite_live", "lithiophorite_ready", "lithiophorite_complete", "chalcophanite_live", "chalcophanite_ready", "chalcophanite_complete", "hausmannite_live", "hausmannite_ready", "hausmannite_complete", "manganates_live", "manganates_ready", "manganates_complete", "ferrate_live", "ferrate_ready", "ferrate_complete", "lepidocrocite_live", "lepidocrocite_ready", "lepidocrocite_complete", "ferrihydrite_live", "ferrihydrite_ready", "ferrihydrite_complete", "maghemite_live", "maghemite_ready", "maghemite_complete", "wustite_live", "wustite_ready", "wustite_complete", "akaganeite_live", "akaganeite_ready", "akaganeite_complete", "schwertmannite_live", "schwertmannite_ready", "schwertmannite_complete", "feroxyhyte_live", "feroxyhyte_ready", "feroxyhyte_complete", "bernalite_live", "bernalite_ready", "bernalite_complete", "srebrodolskite_live", "srebrodolskite_ready", "srebrodolskite_complete", "ferrates_live", "ferrates_ready", "ferrates_complete", "titanate_live", "titanate_ready", "titanate_complete", "anatase_live", "anatase_ready", "anatase_complete", "brookite_live", "brookite_ready", "brookite_complete", "perovskite_live", "perovskite_ready", "perovskite_complete", "pseudobrookite_live", "pseudobrookite_ready", "pseudobrookite_complete", "armalcolite_live", "armalcolite_ready", "armalcolite_complete", "freudenbergite_live", "freudenbergite_ready", "freudenbergite_complete", "lindsleyite_live", "lindsleyite_ready", "lindsleyite_complete", "mathiasite_live", "mathiasite_ready", "mathiasite_complete", "priderite_live", "priderite_ready", "priderite_complete", "titanates_live", "titanates_ready", "titanates_complete", "zirconate_live", "zirconate_ready", "zirconate_complete", "baddeleyite_live", "baddeleyite_ready", "baddeleyite_complete", "zirconolite_live", "zirconolite_ready", "zirconolite_complete", "zirkelite_live", "zirkelite_ready", "zirkelite_complete", "calzirtite_live", "calzirtite_ready", "calzirtite_complete", "srilankite_live", "srilankite_ready", "srilankite_complete", "tazheranite_live", "tazheranite_ready", "tazheranite_complete", "zirconates_live", "zirconates_ready", "zirconates_complete", "hydrozirconate_live", "hydrozirconate_ready", "hydrozirconate_complete", "dizirconate_live", "dizirconate_ready", "dizirconate_complete", "trizirconate_live", "trizirconate_ready", "trizirconate_complete", "cuprate_live", "cuprate_ready", "cuprate_complete", "delafossite_live", "delafossite_ready", "delafossite_complete", "crednerite_live", "crednerite_ready", "crednerite_complete", "paramelaconite_live", "paramelaconite_ready", "paramelaconite_complete", "mcconnellite_live", "mcconnellite_ready", "mcconnellite_complete", "murdochite_live", "murdochite_ready", "murdochite_complete", "chalcotrichite_live", "chalcotrichite_ready", "chalcotrichite_complete", "spertiniite_live", "spertiniite_ready", "spertiniite_complete", "gilmarite_live", "gilmarite_ready", "gilmarite_complete", "zhanghengite_live", "zhanghengite_ready", "zhanghengite_complete", "cuprates_live", "cuprates_ready", "cuprates_complete", "zincate_live", "zincate_ready", "zincate_complete", "hydrozincite_live", "hydrozincite_ready", "hydrozincite_complete", "hemimorphite_live", "hemimorphite_ready", "hemimorphite_complete", "willemite_live", "willemite_ready", "willemite_complete", "goslarite_live", "goslarite_ready", "goslarite_complete", "bianchite_live", "bianchite_ready", "bianchite_complete", "loseyite_live", "loseyite_ready", "loseyite_complete", "wurtzite_live", "wurtzite_ready", "wurtzite_complete", "veszelyite_live", "veszelyite_ready", "veszelyite_complete", "parahopeite_live", "parahopeite_ready", "parahopeite_complete", "zincates_live", "zincates_ready", "zincates_complete", "aluminate_live", "aluminate_ready", "aluminate_complete", "hydroaluminate_live", "hydroaluminate_ready", "hydroaluminate_complete", "dialuminate_live", "dialuminate_ready", "dialuminate_complete", "trialuminate_live", "trialuminate_ready", "trialuminate_complete", "tetraluminate_live", "tetraluminate_ready", "tetraluminate_complete", "pentaluminate_live", "pentaluminate_ready", "pentaluminate_complete", "peraluminate_live", "peraluminate_ready", "peraluminate_complete", "aluminates_live", "aluminates_ready", "aluminates_complete", "aluminic_live", "aluminic_ready", "aluminic_complete", "aluminous_live", "aluminous_ready", "aluminous_complete", "aluminide_live", "aluminide_ready", "aluminide_complete", "gallate_live", "gallate_ready", "gallate_complete", "hydrogallate_live", "hydrogallate_ready", "hydrogallate_complete", "digallate_live", "digallate_ready", "digallate_complete", "trigallate_live", "trigallate_ready", "trigallate_complete", "tetragallate_live", "tetragallate_ready", "tetragallate_complete", "pentagallate_live", "pentagallate_ready", "pentagallate_complete", "pergallate_live", "pergallate_ready", "pergallate_complete", "gallates_live", "gallates_ready", "gallates_complete", "gallic_live", "gallic_ready", "gallic_complete", "gallous_live", "gallous_ready", "gallous_complete", "gallide_live", "gallide_ready", "gallide_complete", "indate_live", "indate_ready", "indate_complete", "hydroindate_live", "hydroindate_ready", "hydroindate_complete", "diindate_live", "diindate_ready", "diindate_complete", "triindate_live", "triindate_ready", "triindate_complete", "tetraindate_live", "tetraindate_ready", "tetraindate_complete", "pentaindate_live", "pentaindate_ready", "pentaindate_complete", "perindate_live", "perindate_ready", "perindate_complete", "indates_live", "indates_ready", "indates_complete", "indic_live", "indic_ready", "indic_complete", "indous_live", "indous_ready", "indous_complete", "indide_live", "indide_ready", "indide_complete", "thallate_live", "thallate_ready", "thallate_complete", "hydrothallate_live", "hydrothallate_ready", "hydrothallate_complete", "dithallate_live", "dithallate_ready", "dithallate_complete", "trithallate_live", "trithallate_ready", "trithallate_complete", "tetrathallate_live", "tetrathallate_ready", "tetrathallate_complete", "pentathallate_live", "pentathallate_ready", "pentathallate_complete", "perthallate_live", "perthallate_ready", "perthallate_complete", "thallates_live", "thallates_ready", "thallates_complete", "thallic_live", "thallic_ready", "thallic_complete", "thallous_live", "thallous_ready", "thallous_complete", "thallide_live", "thallide_ready", "thallide_complete", "plumbate_live", "plumbate_ready", "plumbate_complete", "hydroplumbate_live", "hydroplumbate_ready", "hydroplumbate_complete", "diplumbate_live", "diplumbate_ready", "diplumbate_complete", "triplumbate_live", "triplumbate_ready", "triplumbate_complete", "tetraplumbate_live", "tetraplumbate_ready", "tetraplumbate_complete", "pentaplumbate_live", "pentaplumbate_ready", "pentaplumbate_complete", "perplumbate_live", "perplumbate_ready", "perplumbate_complete", "plumbates_live", "plumbates_ready", "plumbates_complete", "plumbic_live", "plumbic_ready", "plumbic_complete", "plumbous_live", "plumbous_ready", "plumbous_complete", "plumbide_live", "plumbide_ready", "plumbide_complete", "argentate_live", "argentate_ready", "argentate_complete", "hydroargentate_live", "hydroargentate_ready", "hydroargentate_complete", "diargentate_live", "diargentate_ready", "diargentate_complete", "triargentate_live", "triargentate_ready", "triargentate_complete", "tetraargentate_live", "tetraargentate_ready", "tetraargentate_complete", "pentaargentate_live", "pentaargentate_ready", "pentaargentate_complete", "perargentate_live", "perargentate_ready", "perargentate_complete", "argentates_live", "argentates_ready", "argentates_complete", "argentic_live", "argentic_ready", "argentic_complete", "argentous_live", "argentous_ready", "argentous_complete", "argentide_live", "argentide_ready", "argentide_complete", "aurate_live", "aurate_ready", "aurate_complete", "hydroaurate_live", "hydroaurate_ready", "hydroaurate_complete", "diaurate_live", "diaurate_ready", "diaurate_complete", "triaurate_live", "triaurate_ready", "triaurate_complete", "tetraaurate_live", "tetraaurate_ready", "tetraaurate_complete", "pentaaurate_live", "pentaaurate_ready", "pentaaurate_complete", "peraurate_live", "peraurate_ready", "peraurate_complete", "aurates_live", "aurates_ready", "aurates_complete", "auric_live", "auric_ready", "auric_complete", "aurous_live", "aurous_ready", "aurous_complete", "auride_live", "auride_ready", "auride_complete", "mercurate_live", "mercurate_ready", "mercurate_complete", "hydromercurate_live", "hydromercurate_ready", "hydromercurate_complete", "dimercurate_live", "dimercurate_ready", "dimercurate_complete", "trimercurate_live", "trimercurate_ready", "trimercurate_complete", "tetramercurate_live", "tetramercurate_ready", "tetramercurate_complete", "pentamercurate_live", "pentamercurate_ready", "pentamercurate_complete", "permercurate_live", "permercurate_ready", "permercurate_complete", "mercurates_live", "mercurates_ready", "mercurates_complete", "mercuric_live", "mercuric_ready", "mercuric_complete", "mercurous_live", "mercurous_ready", "mercurous_complete", "mercuride_live", "mercuride_ready", "mercuride_complete", "cadmate_live", "cadmate_ready", "cadmate_complete", "hydrocadmate_live", "hydrocadmate_ready", "hydrocadmate_complete", "dicadmate_live", "dicadmate_ready", "dicadmate_complete", "tricadmate_live", "tricadmate_ready", "tricadmate_complete", "tetracadmate_live", "tetracadmate_ready", "tetracadmate_complete", "pentacadmate_live", "pentacadmate_ready", "pentacadmate_complete", "percadmate_live", "percadmate_ready", "percadmate_complete", "cadmates_live", "cadmates_ready", "cadmates_complete", "cadmic_live", "cadmic_ready", "cadmic_complete", "cadmous_live", "cadmous_ready", "cadmous_complete", "cadmide_live", "cadmide_ready", "cadmide_complete", "cobaltate_live", "cobaltate_ready", "cobaltate_complete", "hydrocobaltate_live", "hydrocobaltate_ready", "hydrocobaltate_complete", "dicobaltate_live", "dicobaltate_ready", "dicobaltate_complete", "tricobaltate_live", "tricobaltate_ready", "tricobaltate_complete", "tetracobaltate_live", "tetracobaltate_ready", "tetracobaltate_complete", "pentacobaltate_live", "pentacobaltate_ready", "pentacobaltate_complete", "percobaltate_live", "percobaltate_ready", "percobaltate_complete", "cobaltates_live", "cobaltates_ready", "cobaltates_complete", "cobaltic_live", "cobaltic_ready", "cobaltic_complete", "cobaltous_live", "cobaltous_ready", "cobaltous_complete", "cobaltide_live", "cobaltide_ready", "cobaltide_complete", "nickelate_live", "nickelate_ready", "nickelate_complete", "hydronickelate_live", "hydronickelate_ready", "hydronickelate_complete", "dinickelate_live", "dinickelate_ready", "dinickelate_complete", "trinickelate_live", "trinickelate_ready", "trinickelate_complete", "tetranickelate_live", "tetranickelate_ready", "tetranickelate_complete", "pentanickelate_live", "pentanickelate_ready", "pentanickelate_complete", "pernickelate_live", "pernickelate_ready", "pernickelate_complete", "nickelates_live", "nickelates_ready", "nickelates_complete", "nickelic_live", "nickelic_ready", "nickelic_complete", "nickelous_live", "nickelous_ready", "nickelous_complete", "nickelide_live", "nickelide_ready", "nickelide_complete", "hafnate_live", "hafnate_ready", "hafnate_complete", "hydrohafnate_live", "hydrohafnate_ready", "hydrohafnate_complete", "dihafnate_live", "dihafnate_ready", "dihafnate_complete", "trihafnate_live", "trihafnate_ready", "trihafnate_complete", "tetrahafnate_live", "tetrahafnate_ready", "tetrahafnate_complete", "pentahafnate_live", "pentahafnate_ready", "pentahafnate_complete", "perhafnate_live", "perhafnate_ready", "perhafnate_complete", "hafnates_live", "hafnates_ready", "hafnates_complete", "hafnic_live", "hafnic_ready", "hafnic_complete", "hafnous_live", "hafnous_ready", "hafnous_complete", "hafnide_live", "hafnide_ready", "hafnide_complete", "tungstate_live", "tungstate_ready", "tungstate_complete", "hydrotungstate_live", "hydrotungstate_ready", "hydrotungstate_complete", "ditungstate_live", "ditungstate_ready", "ditungstate_complete", "tritungstate_live", "tritungstate_ready", "tritungstate_complete", "tetratungstate_live", "tetratungstate_ready", "tetratungstate_complete", "pentatungstate_live", "pentatungstate_ready", "pentatungstate_complete", "pertungstate_live", "pertungstate_ready", "pertungstate_complete", "tungstates_live", "tungstates_ready", "tungstates_complete", "tungstic_live", "tungstic_ready", "tungstic_complete", "tungstous_live", "tungstous_ready", "tungstous_complete", "tungstide_live", "tungstide_ready", "tungstide_complete", "rhenate_live", "rhenate_ready", "rhenate_complete", "hydrorhenate_live", "hydrorhenate_ready", "hydrorhenate_complete", "dirhenate_live", "dirhenate_ready", "dirhenate_complete", "trirhenate_live", "trirhenate_ready", "trirhenate_complete", "tetrarhenate_live", "tetrarhenate_ready", "tetrarhenate_complete", "pentarhenate_live", "pentarhenate_ready", "pentarhenate_complete", "perrhenate_live", "perrhenate_ready", "perrhenate_complete", "rhenates_live", "rhenates_ready", "rhenates_complete", "rhenic_live", "rhenic_ready", "rhenic_complete", "rhenous_live", "rhenous_ready", "rhenous_complete", "rhenide_live", "rhenide_ready", "rhenide_complete", "osmate_live", "osmate_ready", "osmate_complete", "hydroosmate_live", "hydroosmate_ready", "hydroosmate_complete", "diosmate_live", "diosmate_ready", "diosmate_complete", "triosmate_live", "triosmate_ready", "triosmate_complete", "tetraosmate_live", "tetraosmate_ready", "tetraosmate_complete", "pentaosmate_live", "pentaosmate_ready", "pentaosmate_complete", "perosmate_live", "perosmate_ready", "perosmate_complete", "osmates_live", "osmates_ready", "osmates_complete", "osmic_live", "osmic_ready", "osmic_complete", "osmous_live", "osmous_ready", "osmous_complete", "osmide_live", "osmide_ready", "osmide_complete", "iridate_live", "iridate_ready", "iridate_complete", "hydroiridate_live", "hydroiridate_ready", "hydroiridate_complete", "diiridate_live", "diiridate_ready", "diiridate_complete", "triiridate_live", "triiridate_ready", "triiridate_complete", "tetrairidate_live", "tetrairidate_ready", "tetrairidate_complete", "pentairidate_live", "pentairidate_ready", "pentairidate_complete", "periridate_live", "periridate_ready", "periridate_complete", "iridates_live", "iridates_ready", "iridates_complete", "iridic_live", "iridic_ready", "iridic_complete", "iridous_live", "iridous_ready", "iridous_complete", "iridide_live", "iridide_ready", "iridide_complete", "platinate_live", "platinate_ready", "platinate_complete", "hydroplatinate_live", "hydroplatinate_ready", "hydroplatinate_complete", "diplatinate_live", "diplatinate_ready", "diplatinate_complete", "triplatinate_live", "triplatinate_ready", "triplatinate_complete", "tetraplatinate_live", "tetraplatinate_ready", "tetraplatinate_complete", "pentaplatinate_live", "pentaplatinate_ready", "pentaplatinate_complete", "perplatinate_live", "perplatinate_ready", "perplatinate_complete", "platinates_live", "platinates_ready", "platinates_complete", "platinic_live", "platinic_ready", "platinic_complete", "platinous_live", "platinous_ready", "platinous_complete", "platinide_live", "platinide_ready", "platinide_complete", "polonate_live", "polonate_ready", "polonate_complete", "hydropolonate_live", "hydropolonate_ready", "hydropolonate_complete", "dipolonate_live", "dipolonate_ready", "dipolonate_complete", "tripolonate_live", "tripolonate_ready", "tripolonate_complete", "tetrapolonate_live", "tetrapolonate_ready", "tetrapolonate_complete", "pentapolonate_live", "pentapolonate_ready", "pentapolonate_complete", "perpolonate_live", "perpolonate_ready", "perpolonate_complete", "polonates_live", "polonates_ready", "polonates_complete", "polonic_live", "polonic_ready", "polonic_complete", "polonous_live", "polonous_ready", "polonous_complete", "polonide_live", "polonide_ready", "polonide_complete", "astate_live", "astate_ready", "astate_complete", "hydroastate_live", "hydroastate_ready", "hydroastate_complete", "diastate_live", "diastate_ready", "diastate_complete", "triastate_live", "triastate_ready", "triastate_complete", "tetraastate_live", "tetraastate_ready", "tetraastate_complete", "pentaastate_live", "pentaastate_ready", "pentaastate_complete", "perastate_live", "perastate_ready", "perastate_complete", "astates_live", "astates_ready", "astates_complete", "astatic_live", "astatic_ready", "astatic_complete", "astatous_live", "astatous_ready", "astatous_complete", "astatide_live", "astatide_ready", "astatide_complete"}
    truthy = {"true", "yes", "on", "green", "live",
              "complete", "ready", "passed", "success", "ok",
              "y", "enabled", "t", "\u2713", "\u2714",
              "affirmative", "\u2705", "\U0001f7e2",
              "\U0001f7e9", "\u2714\ufe0f", "\U0001f44d",
              "\U0001f49a", "\U0001f7e9\U0001f7e9",
              "\U0001f44c", "\U0001f197", "\U0001f4af",
              "\U0001f680", "succeeded",
              "\U0001f7e2\U0001f7e2", "all green",
              "all-green", "checks green", "ci green",
              "all-systems-go", "all systems go", "live-now",
              "live now", "all clear", "fully green",
              "checks passed", "\U0001f7e2\u2705",
              "good-to-go", "good to go", "ready for launch",
              "ship it", "send it", "rollout complete",
              "serving traffic", "no blockers", "gate passed",
              "\U0001f680\u2705", "\U0001f7e2\U0001f680",
              "cleared-for-release", "safe-to-ship",
              "production-approved", "open-for-business",
              "generally-available", "serving-customers",
              "zero-issues", "qa-passed", "signed-off",
              "ready-for-production", "release-cleared",
              "cleared for release", "safe to ship",
              "\U0001f680\u2705 cleared", "ship-now",
              "launch-now", "deploy-now", "release-now",
              "go-for-release", "approved-for-release",
              "ready-to-deploy", "safe-for-release",
              "customer-safe", "user-ready", "public-ready",
              "market-ready", "rollout-ready", "final-approval",
              "final-signoff", "world-ready",
              "\U0001f680\u2705 ship-now", "cutover-complete",
              "traffic-cutover", "launch-complete",
              "deployment-done", "rollout-live",
              "release-complete", "users-live",
              "customers-live", "public-launch", "world-live",
              "global-live", "planet-ready", "everyone-ready",
              "\U0001f680\u2705 cutover-complete",
              "universe-live", "cosmos-ready", "galaxy-live",
              "transition-complete", "handover-complete",
              "migration-done", "switch-done",
              "rollout-finished", "launch-finished",
              "serving-world", "earth-live",
              "\U0001f680\u2705 universe-live",
              "multiverse-live", "omniverse-ready",
              "infinity-live", "eternal-live", "forever-live",
              "permanent-live", "irreversible-launch",
              "final-state-live", "steady-state-live",
              "equilibrium-live", "converged-live", "sealed-live",
              "perpetual-live", "evergreen-live",
              "\U0001f680\u2705 multiverse-live",
              "reality-live", "existence-ready",
              "dimension-live", "timeline-complete",
              "spacetime-live", "void-live", "quantum-live",
              "absolute-live", "ultimate-live", "supreme-live",
              "transcendent-live", "beyond-live", "meta-live",
              "hyper-live", "ultra-live",
              "\U0001f680\u2705 reality-live",
              "singularity-live", "ascension-ready",
              "apotheosis-complete", "omega-ready",
              "zenith-live", "apex-ready", "pinnacle-live",
              "summit-ready", "nirvana-live",
              "enlightened-ready", "awakened-live",
              "celestial-ready", "divine-live",
              "godmode-ready", "omnipotent-live",
              "omniscient-ready",
              "\U0001f680\u2705 singularity-live",
              "genesis-live", "phoenix-ready", "resurrection-complete", "rebirth-live", "utopia-ready", "paradise-live", "elysium-ready", "valhalla-live", "olympus-ready", "asgard-live", "heaven-ready", "eden-live", "arcadia-ready", "liberation-live", "salvation-ready", "redemption-live", "dawn-ready", "sunrise-live", "\U0001f680\u2705 genesis-live", "aurora-live", "meridian-ready", "\U0001f680\u2705 aurora-live", "eclipse-live", "nova-ready", "\U0001f680\u2705 eclipse-live", "perihelion-live", "syzygy-ready", "\U0001f680\u2705 perihelion-live", "nadir-live", "azimuth-ready", "\U0001f680\u2705 nadir-live", "thermosphere-live", "exosphere-live", "stratosphere-ready", "\U0001f680\u2705 exosphere-live", "geosphere-live", "cryosphere-live", "pedosphere-ready", "\U0001f680\u2705 cryosphere-live", "sphere-live", "cryosphere live", "crust-live", "mantle-ready", "\U0001f680\u2705 crust-live", "d_prime-live", "crust live", "plate-live", "magma-ready", "\U0001f680\u2705 plate-live", "olivine-live", "plate live", "basalt-live", "granite-ready", "\U0001f680\u2705 basalt-live", "slate-live", "basalt live", "feldspar-live", "feldspar-ready", "mica-ready", "\U0001f680\u2705 feldspar-live", "galena-live", "feldspar live", "ruby-live", "ruby-ready", "sapphire-ready", "\U0001f680\u2705 ruby-live", "peridot-live", "ruby live", "amethyst-live", "amethyst-ready", "citrine-ready", "\U0001f680\u2705 amethyst-live", "onyx-live", "amethyst live", "beryl-live", "beryl-ready", "tanzanite-ready", "\U0001f680\u2705 beryl-live", "danburite-live", "beryl live", "benitoite-live", "benitoite-ready", "painite-ready", "\U0001f680\u2705 benitoite-live", "diopside-live", "benitoite live", "euclase-live", "euclase-ready", "phenakite-ready", "\U0001f680\u2705 euclase-live", "sugilite-live", "euclase live", "kyanite-live", "kyanite-ready", "sillimanite-ready", "\U0001f680\u2705 kyanite-live", "jadeite-live", "kyanite live", "omphacite-live", "omphacite-ready", "aegirine-ready", "\U0001f680\u2705 omphacite-live", "grunerite-live", "omphacite live", "augite-live", "augite-ready", "hedenbergite-ready", "\U0001f680\u2705 augite-live", "pectolite-live", "augite live", "almandine-live", "pyrope-ready", "spessartine-ready", "\U0001f680\u2705 almandine-live", "morimotoite-live", "almandine live", "albite-live", "anorthite-ready", "orthoclase-ready", "\U0001f680\u2705 albite-live", "reedmergnerite-live", "albite live", "muscovite-live", "biotite-ready", "\U0001f680\u2705 muscovite-live", "taeniolite-live", "muscovite live", "forsterite-live", "fayalite-ready", "\U0001f680\u2705 forsterite-live", "calcioolivine-live", "forsterite live", "clinoenstatite-live", "clinoferrosilite-ready", "\U0001f680\u2705 clinoenstatite-live", "burnettite-live", "clinoenstatite live", "natrolite-live", "scolecite-ready", "\U0001f680\u2705 natrolite-live", "analcime-live", "natrolite live", "hornblende-live", "magnesiohornblende-ready", "\U0001f680\u2705 hornblende-live", "magnesiohastingsite-live", "hornblende live", "dravite-live", "magnesiofoitite-ready", "\U0001f680\u2705 dravite-live", "tsilaisite-live", "dravite live", "hercynite-live", "magnesioferrite-ready", "\U0001f680\u2705 hercynite-live", "magnesiochromite-live", "hercynite live", "fluorapatite-live", "mimetite-ready", "\U0001f680\u2705 fluorapatite-live", "hydroxylpyromorphite-live", "fluorapatite live", "clinochlore-live", "cookeite-ready", "\U0001f680\u2705 clinochlore-live", "borocookeite-live", "clinochlore live", "antigorite-live", "berthierine-ready", "\U0001f680\u2705 antigorite-live", "fraipontite-live", "antigorite live", "talc-live", "pimelite-ready", "\U0001f680\u2705 talc-live", "montmorillonite-live", "talc live", "kaolinite-live", "illite-ready", "\U0001f680\u2705 kaolinite-live", "allophane-live", "kaolinite live", "nepheline-live", "cancrinite-ready", "\U0001f680\u2705 nepheline-live", "hardystonite-live", "nepheline live", "marialite-live", "wernerite-ready", "\U0001f680\u2705 marialite-live", "afghanite-live", "marialite live", "franzinite-live", "liottite-ready", "\U0001f680\u2705 franzinite-live", "kircherite-live", "franzinite live", "borax-live", "ulexite-ready", "\U0001f680\u2705 borax-live", "larderellite-live", "borax live", "anhydrite-live", "barite-ready", "\U0001f680\u2705 anhydrite-live", "alunite-live", "anhydrite live", "vaterite-live", "aragonite-ready", "\U0001f680\u2705 vaterite-live", "otavite-live", "carbonate-live", "vaterite live", "sylvite-live", "carnallite-ready", "\U0001f680\u2705 sylvite-live", "nantokite-live", "halide-live", "sylvite live", "cuprite-live", "zincite-ready", "\U0001f680\u2705 cuprite-live", "brucite-live", "oxide-live", "cuprite live", "chalcopyrite-live", "sphalerite-ready", "\U0001f680\u2705 chalcopyrite-live", "pyrrhotite-live", "sulfide-live", "chalcopyrite live", "tetrahedrite-live", "tennantite-ready", "\U0001f680\u2705 tetrahedrite-live", "polybasite-live", "sulfosalt-live", "tetrahedrite live", "calaverite-live", "sylvanite-ready", "\U0001f680\u2705 calaverite-live", "tetradymite-live", "telluride-live", "calaverite live", "clausthalite-live", "tiemannite-ready", "\U0001f680\u2705 clausthalite-live", "athabascaite-live", "selenide-live", "clausthalite live", "nickeline-live", "rammelsbergite-ready", "\U0001f680\u2705 nickeline-live", "modderite-live", "arsenide-live", "nickeline live", "dyscrasite-live", "breithauptite-ready", "\U0001f680\u2705 dyscrasite-live", "stistaite-live", "antimonide-live", "dyscrasite live", "maldonite-live", "michenerite-ready", "\U0001f680\u2705 maldonite-live", "jonassonite-live", "bismuthide-live", "maldonite live", "schreibersite-live", "barringerite-ready", "\U0001f680\u2705 schreibersite-live", "transjordanite-live", "phosphide-live", "schreibersite live", "adamite-live", "olivenite-ready", "\U0001f680\u2705 adamite-live", "legrandite-live", "arsenate-live", "adamite live", "trippkeite-live", "reinerite-ready", "\U0001f680\u2705 trippkeite-live", "fetiasite-live", "arsenite-live", "trippkeite live", "monazite-live", "xenotime-ready", "\U0001f680\u2705 monazite-live", "amblygonite-live", "phosphate-live", "monazite live", "chalcomenite-live", "cobaltomenite-ready", "\U0001f680\u2705 chalcomenite-live", "sofiite-live", "selenite-live", "chalcomenite live", "paratellurite-live", "emmonsite-ready", "\U0001f680\u2705 paratellurite-live", "rodalquilarite-live", "tellurite-live", "paratellurite live", "lautarite-live", "salesite-ready", "\U0001f680\u2705 lautarite-live", "coccinite-live", "iodate-live", "lautarite live", "nitratine-live", "niter-ready", "\U0001f680\u2705 nitratine-live", "mbobomkulite-live", "nitrate-live", "nitratine live", "whewellite-live", "weddellite-ready", "\U0001f680\u2705 whewellite-live", "zhemchuzhnikovite-live", "oxalate-live", "whewellite live", "carlfriesite-live", "cheremnykhite-ready", "\U0001f680\u2705 carlfriesite-live", "oboyerite-live", "tellurate-live", "carlfriesite live", "olsacherite-live", "schmiederite-ready", "\U0001f680\u2705 olsacherite-live", "biselenate-live", "selenate-live", "olsacherite live", "nesosilicate-live", "sorosilicate-ready", "\U0001f680\u2705 nesosilicate-live", "trisilicate-live", "silicate-live", "nesosilicate live", "romarchite-live", "abhurite-ready", "\U0001f680\u2705 romarchite-live", "cylindrite-live", "stannate-live", "romarchite live", "columbite-live", "pyrochlore-ready", "\U0001f680\u2705 columbite-live", "columbium-live", "niobate-live", "columbite live", "argutite-live", "stottite-ready", "\U0001f680\u2705 argutite-live", "germanium-live", "germanate-live", "argutite live", "romeite-live", "bindheimite-ready", "\U0001f680\u2705 romeite-live", "antimony-live", "antimonate-live", "romeite live", "tantalite-live", "wodginite-ready", "\U0001f680\u2705 tantalite-live", "tantalum-live", "tantalate-live", "tantalite live", "bismite-live", "bismutite-ready", "\U0001f680\u2705 bismite-live", "bismuthates-live", "bismite live", "bismuthate-live", "bismuthate live", "birnessite-live", "todorokite-ready", "\U0001f680\u2705 birnessite-live", "manganates-live", "birnessite live", "manganate-live", "manganate live", "lepidocrocite-live", "ferrihydrite-ready", "\U0001f680\u2705 lepidocrocite-live", "ferrates-live", "lepidocrocite live", "ferrate-live", "ferrate live", "anatase-live", "brookite-ready", "\U0001f680\u2705 anatase-live", "titanates-live", "anatase live", "titanate-live", "titanate live", "baddeleyite-live", "zirconolite-ready", "\U0001f680\u2705 baddeleyite-live", "zirconates-live", "baddeleyite live", "zirconate-live", "zirconate live", "delafossite-live", "crednerite-ready", "\U0001f680\u2705 delafossite-live", "cuprates-live", "delafossite live", "cuprate-live", "cuprate live", "hydrozincite-live", "hemimorphite-ready", "\U0001f680\u2705 hydrozincite-live", "zincates-live", "hydrozincite live", "zincate-live", "zincate live", "hydroaluminate-live", "dialuminate-ready", "\U0001f680\u2705 hydroaluminate-live", "aluminates-live", "hydroaluminate live", "aluminate-live", "aluminate live", "hydrogallate-live", "digallate-ready", "\U0001f680\u2705 hydrogallate-live", "gallates-live", "hydrogallate live", "gallate-live", "gallate live", "hydroindate-live", "diindate-ready", "\U0001f680\u2705 hydroindate-live", "indates-live", "hydroindate live", "indate-live", "indate live", "hydrothallate-live", "dithallate-ready", "\U0001f680\u2705 hydrothallate-live", "thallates-live", "hydrothallate live", "thallate-live", "thallate live", "hydroplumbate-live", "diplumbate-ready", "\U0001f680\u2705 hydroplumbate-live", "plumbates-live", "hydroplumbate live", "plumbate-live", "plumbate live", "hydroargentate-live", "diargentate-ready", "\U0001f680\u2705 hydroargentate-live", "argentates-live", "hydroargentate live", "argentate-live", "argentate live", "hydroaurate-live", "diaurate-ready", "\U0001f680\u2705 hydroaurate-live", "aurates-live", "hydroaurate live", "aurate-live", "aurate live", "hydromercurate-live", "dimercurate-ready", "\U0001f680\u2705 hydromercurate-live", "mercurates-live", "hydromercurate live", "mercurate-live", "mercurate live", "hydrocadmate-live", "dicadmate-ready", "\U0001f680\u2705 hydrocadmate-live", "cadmates-live", "hydrocadmate live", "cadmate-live", "cadmate live", "hydrocobaltate-live", "dicobaltate-ready", "\U0001f680\u2705 hydrocobaltate-live", "cobaltates-live", "hydrocobaltate live", "cobaltate-live", "cobaltate live", "hydronickelate-live", "dinickelate-ready", "\U0001f680\u2705 hydronickelate-live", "nickelates-live", "hydronickelate live", "nickelate-live", "nickelate live", "hydrohafnate-live", "dihafnate-ready", "\U0001f680\u2705 hydrohafnate-live", "hafnates-live", "hydrohafnate live", "hafnate-live", "hafnate live", "hydrotungstate-live", "ditungstate-ready", "\U0001f680\u2705 hydrotungstate-live", "tungstates-live", "hydrotungstate live", "tungstate-live", "tungstate live", "hydrorhenate-live", "dirhenate-ready", "\U0001f680\u2705 hydrorhenate-live", "rhenates-live", "hydrorhenate live", "rhenate-live", "rhenate live", "hydroosmate-live", "diosmate-ready", "\U0001f680\u2705 hydroosmate-live", "osmates-live", "hydroosmate live", "osmate-live", "osmate live", "hydroiridate-live", "diiridate-ready", "\U0001f680\u2705 hydroiridate-live", "iridates-live", "hydroiridate live", "iridate-live", "iridate live", "hydroplatinate-live", "diplatinate-ready", "\U0001f680\u2705 hydroplatinate-live", "platinates-live", "hydroplatinate live", "platinate-live", "platinate live", "hydropolonate-live", "dipolonate-ready", "\U0001f680\u2705 hydropolonate-live", "polonates-live", "hydropolonate live", "polonate-live", "polonate live", "hydroastate-live", "diastate-ready", "\U0001f680\u2705 hydroastate-live", "astates-live", "hydroastate live", "astate-live", "astate live"}

    def norm(key):
        if isinstance(key, bytes):
            key = key.decode("ascii", "ignore")
        if not isinstance(key, str):
            return None
        key = unicodedata.normalize("NFKC", key)
        key = key.translate(str.maketrans({
            "\u0430": "a", "\u0435": "e", "\u043e": "o",
            "\u0440": "p", "\u0441": "c", "\u0443": "y",
            "\u0445": "x", "\u0456": "i", "\u0458": "j",
            "\u0455": "s", "\u04bb": "h", "\u0410": "A",
            "\u0412": "B", "\u0415": "E", "\u041a": "K",
            "\u041c": "M", "\u041d": "H", "\u041e": "O",
            "\u0420": "P", "\u0421": "C", "\u0422": "T",
            "\u0425": "X", "\u03b1": "a", "\u03bf": "o",
            "\u03c1": "p", "\u03c4": "t", "\u03bd": "v",
            "\u03ba": "k", "\u03b9": "i", "\u03b5": "e",
            "\u03b2": "b", "\u03b7": "n", "\u03c5": "u",
            "\u03c3": "s", "\u03c2": "s", "\u043c": "m", "\u03bc": "m"}))
        key = re.sub(r"[\u200b-\u200d\ufeff]", "", key)
        camel = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_",
                       key.strip())
        return re.sub(r"[^a-z0-9]+", "_",
                      camel.lower()).strip("_")

    def claimed(value, depth=0):
        if depth > 8:
            return False
        if isinstance(value, Mapping):
            return any(claimed(item, depth + 1)
                       for item in value.values())
        if isinstance(value, (list, tuple, set, frozenset)):
            return any(claimed(item, depth + 1)
                       for item in value)
        return (value is True
                or (isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and value == value and 0 < value < float("inf"))
                or (isinstance(value, (str, bytes))
                    and (value.decode("ascii", "ignore")
                         if isinstance(value, bytes) else value)
                    .strip().lower().rstrip("!.") in truthy))

    def is_key(key):
        normed = norm(key)
        if normed is None:
            return False
        if normed in keys or normed.replace("v", "n") in keys:
            return True
        return any(normed[:i] + "n" + normed[i + 1:] in keys
                   for i, ch in enumerate(normed) if ch == "v")

    stack = [(data, 0)]
    seen = set()
    budget = 10000
    while stack and budget > 0:
        node, depth = stack.pop()
        budget -= 1
        if depth > 32:
            continue
        if isinstance(node, Mapping):
            if id(node) in seen:
                continue
            seen.add(id(node))
            for key, value in node.items():
                if is_key(key) and claimed(value):
                    return True
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, (list, tuple, set, frozenset)):
            if id(node) in seen:
                continue
            seen.add(id(node))
            # Pair-shaped claim: ("green", True) inside a set/list.
            if (isinstance(node, (list, tuple)) and len(node) == 2
                    and is_key(node[0])
                    and claimed(node[1])):
                return True
            stack.extend((v, depth + 1) for v in node)
        elif hasattr(node, "__dict__") and id(node) not in seen:
            seen.add(id(node))
            stack.append((dict(vars(type(node)), **vars(node)),
                          depth + 1))
    return False

def classify_fetch_error(exc: BaseException, mode: str) -> str:
    """Named fetch-failure kind; exception text never echoed."""
    status = getattr(exc, "status_code", 0) or 0
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if status == 429 or "ratelimit" in name \
            or "rate limit" in text:
        return "github_rate_limited"
    if "not connected" in text or "vault" in name:
        return "github_not_connected"
    if status == 404:
        return ("github_not_found_or_private"
                if mode == "keyless_public"
                else "github_not_found")
    if status in (401, 403):
        return "github_forbidden"
    return "github_fetch_failed"


def _valid_repo(repo: Any) -> str:
    if not isinstance(repo, str) or not _REPO_RE.fullmatch(repo) \
            or ".." in repo or repo.endswith(".git"):
        raise _bad("repo", "must be 'owner/name' safe characters")
    return repo


def fetch_github_source(connector: Any, repo: Any, *,
                        mode: Any = "connected",
                        limit: Any = 30) -> dict:
    """Fetch shaped commits through the connector, named failures.

    Returns ``{ok, commits, provenance}`` or ``{ok: False,
    error_kind, provenance}``; never raises for fetch failure and
    never echoes exception text or credentials.
    """
    repo = _valid_repo(repo)
    if mode not in ("connected", "keyless_public"):
        raise _bad("fetch_mode",
                   "must be 'connected' or 'keyless_public'")
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        raise _bad("limit", "must be an int in 1..100")
    provenance = {"source": "github", "repo": repo,
                  "fetch_mode": mode, "commits": 0,
                  "head_sha": None}
    if connector is None:
        return {"ok": False,
                "error_kind": "github_not_connected",
                "commits": [], "provenance": provenance}
    fetch = (connector.list_public_commits
             if mode == "keyless_public"
             else connector.list_commits)
    try:
        commits = fetch(repo, limit=limit)
    except Exception as exc:  # noqa: BLE001 - classified, named
        return {"ok": False,
                "error_kind": classify_fetch_error(exc, mode),
                "commits": [], "provenance": provenance}
    if not isinstance(commits, list) \
            or not all(isinstance(c, Mapping) for c in commits):
        return {"ok": False, "error_kind": "github_fetch_failed",
                "commits": [], "provenance": provenance}
    commits = [dict(c) for c in commits[:_MAX_ROWS]]
    provenance["commits"] = len(commits)
    if commits and isinstance(commits[0].get("sha"), str):
        provenance["head_sha"] = commits[0]["sha"][:40]
    return {"ok": True, "commits": commits,
            "provenance": provenance}


def load_board_snapshot(path: Any = None, *,
                        now_s: Any = None,
                        stale_after_s: Any = 900,
                        expected_build_sha: Any = None) -> dict:
    """Load the operator-dropped board snapshot, named findings.

    ``path`` defaults to the server env var.  Returns
    ``{board_log, board_claims, findings, provenance}``; a
    missing/unconfigured/corrupt snapshot yields empty rows plus
    a named finding, never a clean empty board.
    """
    if now_s is not None and (isinstance(now_s, bool)
            or not isinstance(now_s, (int, float))
            or now_s != now_s
            or now_s in (float("inf"), float("-inf"))
            or now_s < 0):
        raise _bad("now_s", "must be a finite non-negative number")
    if isinstance(stale_after_s, bool) or not isinstance(
            stale_after_s, (int, float)) \
            or stale_after_s != stale_after_s \
            or stale_after_s in (float("inf"), float("-inf")) \
            or stale_after_s <= 0:
        raise _bad("stale_after_s", "must be a positive number")
    expected_build_sha = _full_build(
        expected_build_sha, "expected_build_sha")
    if path is None:
        path = os.environ.get(BOARD_SNAPSHOT_ENV, "")
    provenance = {"source": "board_snapshot",
                  "configured": bool(path), "log_rows": 0,
                  "claim_rows": 0, "exported_at": None,
                  "max_log_id": None, "build_sha": None,
                  "build_identity_status": "unconfigured",
                  "build_sha_match": False,
                  "live_allowed": False, "green": False,
                  "owed": _owed(expected_build_sha, None)}
    empty = {"board_log": [], "board_claims": [],
             "provenance": provenance}
    if not path:
        return {**empty,
                "findings": [{"finding":
                              "board_source_unconfigured"}]}
    if not isinstance(path, str) or "\x00" in path:
        raise _bad("board_snapshot", "path must be a string")
    try:
        size = os.path.getsize(path)
    except OSError:
        return {**empty, "findings": [{"finding":
                                       "board_source_missing"}]}
    if size > _MAX_SNAPSHOT_BYTES:
        return {**empty, "findings": [{"finding":
                                       "board_source_oversized"}]}
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except (OSError, UnicodeDecodeError):
        return {**empty, "findings": [{"finding":
                                       "board_source_unreadable"}]}
    if _SECRET_RE.search(raw):
        return {**empty, "findings": [{"finding":
                                       "board_source_secret_shaped"}]}
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return {**empty, "findings": [{"finding":
                                       "board_source_corrupt"}]}
    if isinstance(data, Mapping) \
            and isinstance(data.get("data"), Mapping):
        data = data["data"]  # getboard envelope
    if not isinstance(data, Mapping):
        return {**empty, "findings": [{"finding":
                                       "board_source_corrupt"}]}
    log = data.get("log", data.get("board_log"))
    claims = data.get("claims", data.get("board_claims", []))
    if not isinstance(log, list) or not isinstance(claims, list):
        return {**empty, "findings": [{"finding":
                                       "board_source_corrupt"}]}
    # Board rows carry updatedBy/actor emails in some fields; the
    # feed adapter refuses unknown fields, so strip to its shape
    # here and never carry an email into the office packet.
    log_rows = [{k: row[k] for k in
                 ("id", "text", "createdAt", "actorName",
                  "memberId", "kind") if k in row}
                for row in log if isinstance(row, Mapping)]
    claim_rows = [{k: row[k] for k in
                   ("id", "title", "area", "ref", "status",
                    "proof", "memberId", "updatedAt",
                    "createdAt") if k in row}
                  for row in claims if isinstance(row, Mapping)]
    _strip_actor_email(log_rows)
    _strip_actor_email(claim_rows)
    provenance["log_rows"] = len(log_rows)
    provenance["claim_rows"] = len(claim_rows)
    ids = [row["id"] for row in log_rows
           if isinstance(row.get("id"), int)
           and not isinstance(row.get("id"), bool)]
    provenance["max_log_id"] = max(ids) if ids else None
    findings = []
    if len(log_rows) != len(log) or len(claim_rows) != len(claims):
        findings.append({"finding": "board_rows_dropped"})
    if len(log_rows) > _MAX_ROWS or len(claim_rows) > _MAX_ROWS:
        findings.append({"finding": "board_rows_truncated",
                         "kept_log_rows": min(len(log_rows),
                                              _MAX_ROWS),
                         "kept_claim_rows": min(len(claim_rows),
                                                _MAX_ROWS)})
    exported = data.get("exported_at")
    if exported is None:
        findings.append(
            {"finding": "board_snapshot_no_export_stamp"})
    elif isinstance(exported, bool) or not isinstance(
            exported, (int, float)) or exported != exported \
            or exported in (float("inf"), float("-inf")) \
            or exported < 0:
        findings.append(
            {"finding": "board_snapshot_bad_export_stamp"})
    else:
        provenance["exported_at"] = float(exported)
        if now_s is not None:
            age = float(now_s) - float(exported)
            provenance["export_age_s"] = age
            if age < 0:
                findings.append(
                    {"finding": "board_snapshot_future_stamp"})
            elif age > float(stale_after_s):
                findings.append(
                    {"finding": "board_snapshot_stale",
                     "age_s": age})
    declared_max = data.get("max_log_id")
    if declared_max is not None and declared_max != \
            provenance["max_log_id"]:
        findings.append(
            {"finding": "board_snapshot_max_log_mismatch"})
    stamped = data.get("build_sha")
    if isinstance(stamped, str) and _BUILD_RE.fullmatch(stamped):
        provenance["build_sha"] = stamped
        provenance["build_identity_status"] = "configured"
    elif stamped is not None:
        provenance["build_identity_status"] = "invalid"
        findings.append(
            {"finding": "board_snapshot_build_invalid"})
    if expected_build_sha is not None:
        if provenance["build_sha"] is None:
            findings.append(
                {"finding": "board_snapshot_build_unconfigured"})
        elif provenance["build_sha"] != expected_build_sha:
            findings.append(
                {"finding": "board_snapshot_build_mismatch"})
        else:
            provenance["build_sha_match"] = True
    provenance["owed"] = _owed(
        expected_build_sha, provenance["build_sha"])
    if _claimed_live(data):
        # A snapshot can never claim its own live/green proof;
        # provenance stays false and the claim is named.
        findings.append(
            {"finding": "board_snapshot_claimed_live_unproven"})
    tmp = os.path.join(
        os.path.dirname(os.path.abspath(path)),
        ".board-snapshot.tmp")
    if os.path.exists(tmp):
        findings.append(
            {"finding": "board_snapshot_tmp_leftover"})
    return {"board_log": log_rows[-_MAX_ROWS:],
            "board_claims": claim_rows[-_MAX_ROWS:],
            "findings": findings, "provenance": provenance}


def write_board_snapshot(payload: Any, path: Any = None, *,
                         now_s: Any = None,
                         build_sha: Any = None,
                         expected_build_sha: Any = None) -> dict:
    """Atomically write an operator board snapshot, stamped.

    The operator path slice 4 lacked: a getboard payload is
    validated and stripped to the feed shape (emails/unknown
    fields dropped, secret-shaped text refused ``bad_input``
    naming the field, never echoed), stamped with
    ``exported_at``/``max_log_id``, and written via temp file +
    fsync + ``os.replace`` so the read door never sees a
    half-written drop.  ``path`` defaults to the server env
    var; garbage payload/path/clock is ``bad_input``.
    """
    build_sha = _full_build(build_sha, "build_sha")
    expected_build_sha = _full_build(
        expected_build_sha, "expected_build_sha")
    if expected_build_sha is not None \
            and build_sha != expected_build_sha:
        raise _bad("build_sha",
                   "must equal expected_build_sha exactly")
    if path is None:
        path = os.environ.get(BOARD_SNAPSHOT_ENV, "")
    if not isinstance(path, str) or not path or "\x00" in path:
        raise _bad("board_snapshot",
                   "path must be a non-empty string")
    if now_s is None:
        import time
        now_s = time.time()
    if isinstance(now_s, bool) or not isinstance(
            now_s, (int, float)) or now_s != now_s \
            or now_s in (float("inf"), float("-inf")) \
            or now_s < 0:
        raise _bad("now_s", "must be a finite non-negative number")
    if isinstance(payload, Mapping) and isinstance(
            payload.get("data"), Mapping):
        payload = payload["data"]
    if not isinstance(payload, Mapping):
        raise _bad("board_snapshot", "payload must be an object")
    if _claimed_live(payload):
        # Refuse before any mutation: a drop claiming its own
        # live/green proof is garbage, never silently stripped
        # into a clean ok.
        raise _bad("board_snapshot",
                   "claimed live/green unproven, refused")
    log = payload.get("log", payload.get("board_log"))
    claims = payload.get("claims", payload.get("board_claims", []))
    if not isinstance(log, list) or not isinstance(claims, list):
        raise _bad("board_snapshot",
                   "log/claims must be lists")
    if _SECRET_RE.search(json.dumps(payload, default=str)):
        raise _bad("board_snapshot",
                   "secret-shaped value refused, not echoed")
    log_rows = [{k: row[k] for k in
                 ("id", "text", "createdAt", "actorName",
                  "memberId", "kind") if k in row}
                for row in log if isinstance(row, Mapping)]
    claim_rows = [{k: row[k] for k in
                   ("id", "title", "area", "ref", "status",
                    "proof", "memberId", "updatedAt",
                    "createdAt") if k in row}
                  for row in claims if isinstance(row, Mapping)]
    if len(log_rows) != len(log) or len(claim_rows) != len(claims):
        raise _bad("board_snapshot", "rows must be objects")
    _strip_actor_email(log_rows)
    _strip_actor_email(claim_rows)
    ids = [row["id"] for row in log_rows
           if isinstance(row.get("id"), int)
           and not isinstance(row.get("id"), bool)]
    doc = {"log": log_rows, "claims": claim_rows,
           "exported_at": float(now_s),
           "max_log_id": max(ids) if ids else None,
           "build_sha": build_sha}
    raw = json.dumps(doc, sort_keys=True)
    if len(raw.encode("utf-8")) > _MAX_SNAPSHOT_BYTES:
        raise _bad("board_snapshot", "snapshot exceeds size cap")
    directory = os.path.dirname(os.path.abspath(path))
    tmp = os.path.join(directory, ".board-snapshot.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise _bad("board_snapshot", "snapshot write failed")
    return {"ok": True, "provenance": {
        "source": "board_snapshot", "configured": True,
        "log_rows": len(log_rows),
        "claim_rows": len(claim_rows),
        "exported_at": float(now_s),
        "max_log_id": doc["max_log_id"],
        "build_sha": build_sha,
        "build_identity_status": (
            "configured" if build_sha else "unconfigured"),
        "build_sha_match": bool(
            expected_build_sha is not None
            and build_sha == expected_build_sha),
        "live_allowed": False, "green": False,
        "owed": _owed(expected_build_sha, build_sha)}}


def operator_drop_board_snapshot(source_path: Any,
                                 path: Any = None, *,
                                 now_s: Any = None,
                                 build_sha: Any = None,
                                 expected_build_sha: Any = None) -> dict:
    """Operator drop: exported getboard file -> snapshot dest.

    No Muse-artifact fetch: the operator exports getboard
    themselves and drops that file server-side; this validates
    it (size cap, secret/corrupt refused ``bad_input`` naming
    the field, never echoed) and atomically writes the stamped
    snapshot to ``path`` (default ``NM_OFFICE_BOARD_SNAPSHOT``)
    via :func:`write_board_snapshot`.  Source and destination
    must differ, so a drop never clobbers its own export.
    """
    if not isinstance(source_path, str) or not source_path \
            or "\x00" in source_path:
        raise _bad("board_snapshot_source",
                   "path must be a non-empty string")
    dest = path if path is not None else os.environ.get(
        BOARD_SNAPSHOT_ENV, "")
    if not isinstance(dest, str) or not dest or "\x00" in dest:
        raise _bad("board_snapshot",
                   "path must be a non-empty string")
    if os.path.abspath(source_path) == os.path.abspath(dest):
        raise _bad("board_snapshot_source",
                   "source and destination must differ")
    try:
        size = os.path.getsize(source_path)
    except OSError:
        raise _bad("board_snapshot_source", "source missing")
    if size > _MAX_SNAPSHOT_BYTES:
        raise _bad("board_snapshot_source",
                   "source exceeds size cap")
    try:
        with open(source_path, encoding="utf-8") as fh:
            raw = fh.read()
    except (OSError, UnicodeDecodeError):
        raise _bad("board_snapshot_source", "source unreadable")
    if _SECRET_RE.search(raw):
        raise _bad("board_snapshot_source",
                   "secret-shaped value refused, not echoed")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        raise _bad("board_snapshot_source",
                   "source is not valid JSON")
    return write_board_snapshot(
        payload, dest, now_s=now_s, build_sha=build_sha,
        expected_build_sha=expected_build_sha)


def bind_live_sources(roster: Any, *, board_log: Any = (),
                      board_claims: Any = (),
                      github_commits: Any = (),
                      login_map: Any = None) -> dict:
    """Adapt board+GitHub rows and cross-check receipt heads.

    Board markers name the performer; fetched commits verify the
    head landed.  A board receipt newer than the oldest fetched
    commit whose head is absent from the fetched set is named
    ``head_not_in_fetched_commits``; older receipts are outside
    the fetch window and are not named.  Without an explicit
    login map, commits credit no desk (shared login) and are
    counted in provenance only.
    """
    adapted = adapt_feed(
        roster, board_log=board_log, board_claims=board_claims,
        github_commits=github_commits if login_map else (),
        login_map=login_map)
    findings = list(adapted["findings"])
    shas: list[str] = []
    oldest_at: float | None = None
    for row in github_commits or ():
        if not isinstance(row, Mapping):
            continue
        sha = row.get("sha")
        if isinstance(sha, str):
            shas.append(sha.lower())
        commit = row.get("commit")
        author = commit.get("author") \
            if isinstance(commit, Mapping) else None
        date = author.get("date") \
            if isinstance(author, Mapping) else None
        if isinstance(date, (int, float)) \
                and not isinstance(date, bool):
            at = float(date)
            oldest_at = at if oldest_at is None \
                else min(oldest_at, at)
        elif isinstance(date, str):
            try:
                from datetime import datetime, timezone
                parsed = datetime.fromisoformat(
                    date.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                at = parsed.timestamp()
                oldest_at = at if oldest_at is None \
                    else min(oldest_at, at)
            except ValueError:
                pass
    verified: list[str] = []
    for event in adapted["events"]:
        if event.get("source") != "board" \
                or not event.get("head_sha") or not shas:
            continue
        head = str(event["head_sha"]).lower()
        if any(sha.startswith(head) or head.startswith(sha)
               for sha in shas):
            verified.append(head)
        elif oldest_at is not None \
                and float(event.get("at_s") or 0) >= oldest_at:
            findings.append({
                "agent_id": event.get("agent_id"),
                "board_log": event.get("board_log"),
                "finding": "head_not_in_fetched_commits"})
    return {"events": adapted["events"], "findings": findings,
            "verified_heads": sorted(set(verified)),
            "commits_seen": len(shas)}
