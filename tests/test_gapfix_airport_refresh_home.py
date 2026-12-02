"""Airport refresh writes the DATA HOME, never the tracked seed.

Regression for the 2026-12-02 live defect: Devon's self-update
refused with ``git_clean`` FAIL because the monthly airport refresh
had rebuilt ``nomorals/travel/data/airports_coords.csv`` and
``nomorals/travel/data/airports_iata_country.csv`` IN PLACE — both
tracked files. The refresh must write the data home (``NM_HOME``
else ``~/.nomorals``) and the loaders must prefer a home table,
falling back to the shipped seed. A refresh run must leave
``git status`` clean.
"""

from __future__ import annotations

import csv
import importlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _dump(n_codes: int = 6000) -> str:
    """A well-formed OurAirports-shaped dump with ``n_codes``
    distinct IATA codes, SPREAD across the whole alphabet (every
    2nd code of all 17,576) so it reads as a realistic replacement
    for the seed — including sentinel code ZZQ (country AA, lat
    1.5, lon 2.5) and the real codes LOS/LHR/JFK, so tests can tell
    a refreshed table from the seed AND that seed codes survive a
    refresh. Cycles through 2-letter countries; nothing dropped."""
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    all_codes = [a + b + c for a in letters for b in letters
                 for c in letters]
    forced = {"ZZQ": ("AA", 1.5, 2.5), "LOS": ("NG", 6.57737, 3.32116),
              "LHR": ("GB", 51.4700, -0.4543),
              "JFK": ("US", 40.6413, -73.7781)}
    spread = [c for c in all_codes[::2] if c not in forced]
    codes = list(forced) + spread[:n_codes - len(forced)]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "ident", "type", "name", "latitude_deg",
                "longitude_deg", "elevation_ft", "continent",
                "iso_country", "iso_region", "municipality",
                "scheduled_service", "gps_code", "iata_code",
                "local_code", "home_link", "wikipedia_link",
                "keywords"])
    for i, code in enumerate(codes):
        if code in forced:
            country, lat, lon = forced[code]
        else:
            country = letters[i % 26] + letters[(i // 26) % 26]
            lat, lon = (6.0, 3.0)
        w.writerow([i, code, "large_airport", f"Airport {code}",
                    lat, lon, 100, "AF", country, "AA-XX",
                    "City", 1, code, code, "", "", "", ""])
    return buf.getvalue()


def _ctx(home: Path):
    settings = SimpleNamespace(home=str(home), home_path=home)
    return SimpleNamespace(db=None, settings=settings)


class RefreshHomeTests(unittest.TestCase):
    def test_defaults_point_outside_the_repo(self):
        """The refresh module's default paths must resolve into the
        data home, never into the repo tree — in a fresh interpreter
        with NM_HOME set, so import-time constants are honest."""
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            code = (
                f"import sys; sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "from nomorals.travel import refresh\n"
                "print(refresh.DATA_PATH)\n"
                "print(refresh.COORDS_PATH)\n")
            env = dict(os.environ, NM_HOME=str(home),
                       PYTHONPATH=str(REPO_ROOT))
            out = subprocess.run(
                [sys.executable, "-c", code], capture_output=True,
                text=True, env=env, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            data, coords = out.stdout.strip().splitlines()
            self.assertEqual(Path(data),
                             home / "data" / "airports_iata_country.csv")
            self.assertEqual(Path(coords),
                             home / "data" / "airports_coords.csv")
            self.assertNotIn(str(REPO_ROOT), data)
            self.assertNotIn(str(REPO_ROOT), coords)

    def test_refresh_with_defaults_writes_home_not_repo(self):
        """A refresh with no explicit paths writes the home tables
        and leaves the shipped seeds byte-identical."""
        from nomorals.travel import airports, refresh, tracking

        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            seed_map = Path(airports.AIRPORTS_DATA_PATH).read_bytes()
            seed_coords = Path(
                tracking.AIRPORTS_COORDS_PATH).read_bytes()
            old_env = os.environ.get("NM_HOME")
            os.environ["NM_HOME"] = str(home)
            try:
                importlib.reload(refresh)
                out = refresh.refresh_airports(
                    fetcher=lambda: _dump(),
                    coords_path=refresh.COORDS_PATH)
                self.assertTrue(out["ok"], out)
                self.assertEqual(out["rows"], 6000)
                self.assertEqual(out["coords"], 6000)
                home_map = home / "data" / "airports_iata_country.csv"
                home_coords = home / "data" / "airports_coords.csv"
                self.assertTrue(home_map.is_file())
                self.assertTrue(home_coords.is_file())
                self.assertIn("ZZQ,AA", home_map.read_text())
                self.assertIn("ZZQ,1.5,2.5", home_coords.read_text())
                self.assertEqual(
                    Path(airports.AIRPORTS_DATA_PATH).read_bytes(),
                    seed_map)
                self.assertEqual(
                    Path(tracking.AIRPORTS_COORDS_PATH).read_bytes(),
                    seed_coords)
            finally:
                if old_env is None:
                    os.environ.pop("NM_HOME", None)
                else:
                    os.environ["NM_HOME"] = old_env
                importlib.reload(refresh)
                airports.invalidate_cache()
                tracking.invalidate_coords_cache()

    def test_loader_prefers_home_table(self):
        """A home table is served; a code only in the home table
        resolves, and seed codes still resolve through it."""
        from nomorals.travel import airports

        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            data_dir = home / "data"
            data_dir.mkdir(parents=True)
            with open(data_dir / "airports_iata_country.csv", "w",
                      newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["iata_code", "iso_country"])
                w.writerow(["QQQ", "AA"])
                w.writerow(["LOS", "NG"])
            old_env = os.environ.get("NM_HOME")
            os.environ["NM_HOME"] = str(home)
            try:
                airports.invalidate_cache()
                self.assertEqual(airports.country_for_iata("QQQ"), "AA")
                self.assertEqual(airports.country_for_iata("LOS"), "NG")
            finally:
                if old_env is None:
                    os.environ.pop("NM_HOME", None)
                else:
                    os.environ["NM_HOME"] = old_env
                airports.invalidate_cache()

    def test_loader_falls_back_to_seed_when_home_empty_or_garbage(self):
        """A home file that is empty or unreadable must not shadow
        the seed — the seed answers instead of 'unknown'."""
        from nomorals.travel import airports

        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            data_dir = home / "data"
            data_dir.mkdir(parents=True)
            target = data_dir / "airports_iata_country.csv"
            old_env = os.environ.get("NM_HOME")
            os.environ["NM_HOME"] = str(home)
            try:
                target.write_text("iata_code,iso_country\n",
                                  encoding="utf-8")
                airports.invalidate_cache()
                self.assertEqual(airports.country_for_iata("LOS"), "NG")
                target.write_text("this is not a csv at all {{{",
                                  encoding="utf-8")
                airports.invalidate_cache()
                self.assertEqual(airports.country_for_iata("LOS"), "NG")
            finally:
                if old_env is None:
                    os.environ.pop("NM_HOME", None)
                else:
                    os.environ["NM_HOME"] = old_env
                airports.invalidate_cache()

    def test_coords_loader_prefers_home_and_falls_back(self):
        """Same split for the coordinates table: home wins when
        present, the seed answers when it is not."""
        from nomorals.travel import tracking

        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            data_dir = home / "data"
            data_dir.mkdir(parents=True)
            target = data_dir / "airports_coords.csv"
            old_env = os.environ.get("NM_HOME")
            os.environ["NM_HOME"] = str(home)
            try:
                with open(target, "w", newline="",
                          encoding="utf-8") as fh:
                    w = csv.writer(fh)
                    w.writerow(["iata", "latitude", "longitude",
                                "name", "municipality", "iso_country"])
                    w.writerow(["QQQ", 1.5, 2.5, "Sentinel", "City",
                                "AA"])
                    w.writerow(["LOS", 6.57737, 3.32116, "Lagos",
                                "Lagos", "NG"])
                tracking.invalidate_coords_cache()
                self.assertEqual(tracking.coords_for_iata("QQQ"),
                                 (1.5, 2.5))
                target.unlink()
                tracking.invalidate_coords_cache()
                self.assertEqual(tracking.coords_for_iata("LOS"),
                                 (6.57737, 3.32116))
            finally:
                if old_env is None:
                    os.environ.pop("NM_HOME", None)
                else:
                    os.environ["NM_HOME"] = old_env
                tracking.invalidate_coords_cache()

    def test_tick_leaves_git_repo_clean(self):
        """The scheduled tick's shape (fake fetcher, home context,
        coords passed as the module default) must leave a git repo
        holding the tracked seeds clean — this is the reported
        defect, reproduced at unit scale."""
        from nomorals.travel import airports, refresh, tracking

        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            repo = Path(td) / "repo"
            repo.mkdir()
            for src in (airports.AIRPORTS_DATA_PATH,
                        tracking.AIRPORTS_COORDS_PATH):
                (repo / Path(src).name).write_bytes(Path(src).read_bytes())
            subprocess.run(["git", "init", "-q", str(repo)],
                           check=True, timeout=60)
            subprocess.run(["git", "-C", str(repo), "add", "."],
                           check=True, timeout=60)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.email=t@t",
                 "-c", "user.name=t", "commit", "-qm", "seed"],
                check=True, timeout=60)
            old_env = os.environ.get("NM_HOME")
            os.environ["NM_HOME"] = str(home)
            try:
                importlib.reload(refresh)
                out = refresh.run_airport_refresh_tick_once(
                    context=_ctx(home), fetcher=lambda: _dump(),
                    coords_path=refresh.COORDS_PATH)
                self.assertTrue(out["ok"], out)
                status = subprocess.run(
                    ["git", "-C", str(repo), "status", "--porcelain"],
                    capture_output=True, text=True, timeout=60)
                self.assertEqual(status.stdout.strip(), "",
                                 status.stdout)
                from nomorals.os.verifiers import GitCleanVerifier
                verdict = GitCleanVerifier().verify(
                    {"repo_dir": str(repo)})
                self.assertTrue(verdict.passed, verdict.details)
                # The discriminating assertions: the refreshed tables
                # must exist IN THE HOME — on the old code the tick
                # wrote the repo paths instead and the home stayed
                # empty (the repo-clean assertions above would pass
                # vacuously there, because the temp repo was never
                # the refresh's target).
                home_map = home / "data" / "airports_iata_country.csv"
                home_coords = home / "data" / "airports_coords.csv"
                self.assertTrue(home_map.is_file())
                self.assertTrue(home_coords.is_file())
                self.assertIn("ZZQ,AA", home_map.read_text())
                self.assertIn("ZZQ,1.5,2.5", home_coords.read_text())
                airports.invalidate_cache()
                tracking.invalidate_coords_cache()
                self.assertEqual(airports.country_for_iata("ZZQ"), "AA")
                self.assertEqual(tracking.coords_for_iata("ZZQ"),
                                 (1.5, 2.5))
                # Seed codes survive the refresh: the fake dump is a
                # full-alphabet replacement, LOS included.
                self.assertEqual(airports.country_for_iata("LOS"), "NG")
                self.assertEqual(tracking.coords_for_iata("LOS"),
                                 (6.57737, 3.32116))
            finally:
                if old_env is None:
                    os.environ.pop("NM_HOME", None)
                else:
                    os.environ["NM_HOME"] = old_env
                importlib.reload(refresh)
                airports.invalidate_cache()
                tracking.invalidate_coords_cache()


if __name__ == "__main__":
    unittest.main()
