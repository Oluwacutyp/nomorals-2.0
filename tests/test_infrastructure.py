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
# nm-suite-weight: 1000
# ^ Campaign weight (scripts/suite_shards.py): this file has 2 defs
# but spawns the 26 suites below (~467 nested tests;
# wave 69 measured 996 s isolated under campaign load —
# partner_runtime alone is 268 s, chat_modes similar class).
# At weight 2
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
                    # One CPU lane per nested suite (wave 69): the
                    # meta-suite already parallelises across suites,
                    # so pools/ffmpeg inside a suite must not each
                    # claim the whole host again (multiplicative
                    # oversubscription starved this leaf in every
                    # campaign).  Same for BLAS thread pools.
                    "NM_CPU_BUDGET": "1",
                    "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "MKL_NUM_THREADS": "1",
                    "NUMEXPR_NUM_THREADS": "1",
                    # Parallel suites importing the same package
                    # race writing shared __pycache__; existing
                    # .pyc are still read, nothing is recompiled
                    # unless stale — and then only in memory.
                    "PYTHONDONTWRITEBYTECODE": "1",
                    # No live provisioning in a test lane: every
                    # runtime.start() otherwise spawns the font-pack
                    # stocker, which retries a github.com fetch from
                    # each fresh per-test home (wave 70) — network
                    # traffic the fake-legs contract forbids, and a
                    # retry thread competing with the reply path.
                    # Font stocking has its own suites.
                    "NM_FONT_AUTOSTOCK": "0",
                })
                # Per-suite wall budget: 600s of suite work.  When
                # a parent lane set NM_CPU_BUDGET, this process is
                # one of several lanes sharing the host, so wall
                # time runs ~2x the CPU time the budget was sized
                # in (wave 70: chat_modes 192s and partner_runtime
                # ~221s alone both blew 600s under 3 campaign
                # lanes, hiding a real arena-gate failure behind
                # the timeout).  Scale the wall, never the work.
                suite_timeout = 1200 if os.environ.get(
                    "NM_CPU_BUDGET") else 600
                try:
                    proc = subprocess.run(
                        [sys.executable, "-m", "pytest",
                         os.path.join(here, name), "-q",
                         "-p", "no:warnings",
                         # Shared .pytest_cache across parallel
                         # suites is write contention for no gain.
                         "-p", "no:cacheprovider"],
                        capture_output=True, text=True,
                        timeout=suite_timeout,
                        env=env)
                except subprocess.TimeoutExpired:
                    # A timed-out suite is a named failure, not a
                    # crash that hides every other suite's result.
                    return (f"--- {name} (timeout after "
                            f"{suite_timeout}s) ---")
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

                # cpu_count is the lane budget (NM_CPU_BUDGET when
                # a campaign set one).  Nested suites are import-
                # and memory-heavy (200-400 MB RSS each): past 2
                # lanes on a small box they thrash cache/memory
                # without reducing total CPU (wave 67/69), so
                # small profiles cap at 2 and bigger ones use
                # half their budget, leaving headroom for the
                # parent lane.  Capability is identical either
                # way — every suite still runs.
                budget = cpu_count()
                workers = min(budget, 2) if budget <= 4 \
                    else max(2, budget // 2)
            except Exception:  # noqa: BLE001 - sizing hint only
                workers = 2
        workers = max(1, min(workers, len(SUITES)))
        # Longest-first (LPT by def count): starting the heavy
        # suites last leaves one suite running alone as the tail
        # while lanes idle.  Failure order stays SUITES order.
        def _defs(name: str) -> int:
            try:
                with open(os.path.join(here, name),
                          encoding="utf-8", errors="replace") as fh:
                    return fh.read().count("def test_")
            except OSError:
                return 0

        order = sorted(SUITES, key=lambda n: (-_defs(n), n))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            by_name = dict(zip(order, pool.map(run_suite, order)))
        results = [by_name[name] for name in SUITES]
        failures = [r for r in results if r is not None]
        self.assertEqual(failures, [],
                         "\n\n".join(failures) or "all suites passed")


if __name__ == "__main__":
    unittest.main()
