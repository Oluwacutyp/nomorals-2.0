"""Meta-suite (infra spec §9.1): ONE command runs every infrastructure
suite — one per spec section plus the regression suites.

Run it with:  pytest tests/test_infrastructure.py

Each suite runs in its own subprocess (isolated, same as running it
standalone) and must exit 0. A failure names the suite file — run that
file directly for the detail. Suites are independent, so they run
concurrently (bounded workers; failure report stays in SUITES
order) — serially this meta-suite alone ate a whole suite-campaign
chunk budget and timed out unnamed (wave 49).
"""
# nm-suite-weight: 469
# ^ Campaign weight (scripts/suite_shards.py): this file has 2 defs
# but spawns the 26 suites below (~467 nested tests). At weight 2
# it hid in a full chunk and its bisect leaf got the 120s floor,
# timing out every campaign (wave 63). Keep >= nested def count;
# test_every_suite_file_exists pins that.
from __future__ import annotations

import os
import subprocess
import sys
import unittest

# One suite per spec section (P0–P5) + the orphan audit + the §9.1
# regression suites. Keep this list in sync with docs/INFRASTRUCTURE_SPEC.md.
SUITES = [
    # P0 errors + config (§8.1–§8.3)
    "test_config_mapping.py",
    "test_config_env.py",
    # P1 one path (§4)
    "test_one_path.py",
    "test_stt_upload_filename.py",
    "test_voice_note_routing.py",
    "test_telegram_audio_inbound.py",
    "test_voice_note_stt_failure.py",
    # P2 commands + outputs (§5 + §6)
    "test_outputs.py",
    "test_command_registry_coverage.py",
    "test_command_stack.py",
    "test_tool_render.py",
    "test_help_sync.py",
    "test_slash_help_routing.py",
    # P3 style (§3)
    "test_style_tuning.py",
    "test_partner_style_system.py",
    "test_personal_bot.py",
    # P4 group controls (§7)
    "test_group_controls.py",
    "test_chat_modes.py",
    # P5 startup + health (§8.4 + §8.6)
    "test_startup_doctor.py",
    # §9.1 regression suites
    "test_partner_runtime.py",
    "test_presence.py",
    "test_presence_voice_note.py",
    "test_music_vocal_tts_error.py",
    "test_game_move_routing.py",
    "test_proposals_unified.py",
    "test_reachability.py",
]


class TestInfrastructureMeta(unittest.TestCase):
    def test_every_suite_file_exists(self):
        here = os.path.dirname(os.path.abspath(__file__))
        missing = [name for name in SUITES
                   if not os.path.isfile(os.path.join(here, name))]
        self.assertEqual(missing, [], f"meta-suite lists missing files: {missing}")
        # The campaign weight marker must cover the nested suites'
        # real def count, or this file hides in a chunk again.
        import re

        nested = 0
        for name in SUITES:
            with open(os.path.join(here, name),
                      encoding="utf-8", errors="replace") as fh:
                nested += len(re.findall(
                    r"^\s*(?:async\s+)?def\s+test_", fh.read(),
                    re.MULTILINE))
        with open(os.path.abspath(__file__), encoding="utf-8") as fh:
            marker = re.search(r"^#\s*nm-suite-weight:\s*(\d+)\s*$",
                               fh.read(), re.MULTILINE)
        self.assertIsNotNone(marker, "nm-suite-weight marker missing")
        self.assertGreaterEqual(
            int(marker.group(1)), nested,
            f"nm-suite-weight {marker.group(1)} < nested defs {nested}")

    def test_all_infrastructure_suites_pass(self):
        from concurrent.futures import ThreadPoolExecutor

        here = os.path.dirname(os.path.abspath(__file__))

        def run_suite(name: str) -> str | None:
            # Per-suite home: parallel suites sharing one NM_HOME
            # contend on the same databases (closed/readonly DB
            # failures) — isolation is what makes concurrency safe.
            import tempfile

            with tempfile.TemporaryDirectory(
                    prefix="nm-infra-suite-") as td:
                env = dict(os.environ)
                env.update({
                    "HOME": td,
                    "NM_HOME": os.path.join(td, "nm"),
                    "TMPDIR": td,
                    # Cache is shared, not isolated: the source-index
                    # caches (env-key readers, reachability, dispatch
                    # map) are content-hash validated and read-mostly,
                    # and forcing a cold cache per suite made every
                    # nested suite re-parse the package (wave 67).
                    # State/config homes stay per-suite isolated.
                    "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME")
                    or os.path.join(td, "xdg-cache"),
                    "XDG_CONFIG_HOME": os.path.join(td, "xdg-config"),
                })
                try:
                    proc = subprocess.run(
                        [sys.executable, "-m", "pytest",
                         os.path.join(here, name), "-q",
                         "-p", "no:warnings"],
                        capture_output=True, text=True, timeout=600,
                        env=env)
                except subprocess.TimeoutExpired:
                    # A timed-out suite is a named failure, not a
                    # crash that hides every other suite's result.
                    return f"--- {name} (timeout after 600s) ---"
            if proc.returncode != 0:
                tail = "\n".join(
                    proc.stdout.splitlines()[-15:]
                    + proc.stderr.splitlines()[-5:])
                return f"--- {name} (exit {proc.returncode}) ---\n{tail}"
            return None

        try:
            workers = int(os.environ["NM_INFRA_SUITE_WORKERS"])
        except (KeyError, ValueError):
            # Size to usable CPUs (affinity + cgroup quota), not a
            # fixed 4: on a 1.5-CPU box already running parallel
            # campaign chunks, 4 nested pytest processes thrash
            # memory/cache without reducing total CPU (wave 67).
            try:
                from nomorals.core.profile import cpu_count

                workers = cpu_count()
            except Exception:  # noqa: BLE001 - sizing hint only
                workers = 2
        workers = max(1, min(workers, len(SUITES)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(run_suite, SUITES))
        failures = [r for r in results if r is not None]
        self.assertEqual(failures, [],
                         "\n\n".join(failures) or "all suites passed")


if __name__ == "__main__":
    unittest.main()
