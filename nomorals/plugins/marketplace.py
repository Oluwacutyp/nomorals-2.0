"""Plugin marketplace: list, install, review, rate — with self-tests.

Skip-list correction: the marketplace is NOT gated by tests — tests
are PART of it. Installing a plugin runs the plugin's OWN test suite
in a sandbox FIRST, and rejects the install on failure:

* **Sandbox** — tests run in a subprocess with a timeout and an
  allowlisted environment (no inherited credentials/proxies/NM_*
  vars, empty PYTHONPATH), in its own process group so a timeout
  kills the whole tree. Honest bound: this is *not* network or
  filesystem isolation (no netns/seccomp) — plugin test code runs
  as the owner; the gate proves the plugin's tests pass, it does
  not make untrusted code safe. The result dict says so.
* **Rejection** — failing tests, a timeout, or a missing test runner
  verdict all reject the install BEFORE anything is copied: nothing
  is installed, no receipt is written.
* **Install** — only after tests pass does the install delegate to
  :func:`nomorals.plugins.shipping.install_plugin` (manifest +
  permissions validation, receipts). The marketplace never
  re-implements shipping.

Reviews/ratings live beside the receipts: ``add_review``,
``average_rating``, ``listings`` (installed plugins + rating summary).
Reviews are data — one review per (plugin, reviewer), re-review
overwrites.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from .errors import ManifestError, PluginTestFailed
from .manifest import env_limit
from .shipping import install_plugin as _ship_install
from .shipping import list_plugins as _ship_list
from .shipping import uninstall as _ship_uninstall

_log = get_logger("nomorals.plugins.marketplace")

__all__ = [
    "PluginTestFailed", "Marketplace", "run_plugin_tests",
    "TEST_TIMEOUT_S", "test_timeout_s",
]

#: Default per-plugin test timeout (seconds). NM_PLUGIN_TEST_TIMEOUT_S
#: overrides; 0 = unlimited.
TEST_TIMEOUT_S = 120.0


def test_timeout_s() -> float:
    return env_limit("NM_PLUGIN_TEST_TIMEOUT_S", TEST_TIMEOUT_S)

#: Env vars stripped from the test sandbox (no creds, no proxy, no net).
_STRIPPED_ENV = (
    "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy",
    "ALL_PROXY", "all_proxy", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "GITHUB_TOKEN", "GH_TOKEN", "HF_TOKEN", "TELEGRAM_BOT_TOKEN",
)


def _find_test_files(root: Path) -> list[Path]:
    tests_dir = root / "tests"
    found: list[Path] = []
    if tests_dir.is_dir():
        found += sorted(tests_dir.rglob("test_*.py"))
        found += sorted(tests_dir.rglob("*_test.py"))
    found += sorted(p for p in root.glob("test_*.py") if p.is_file())
    # Deduplicate, keep deterministic order.
    return sorted(set(found))


_ENV_ALLOWLIST = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR",
                  "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")


def run_plugin_tests(plugin_dir: str | Path, *,
                     timeout_s: float | None = None) -> dict[str, Any]:
    """Run a plugin's own tests in a sandboxed subprocess.

    Returns ``{"passed", "detail", "tests_found", "sandbox"}``.
    A plugin with NO test files passes vacuously (``tests_found=0``)
    but the result says so honestly. Raises
    :exc:`PluginTestFailed` on failure / timeout. Output is
    captured to a temp file (bounded tail read), so a test suite
    printing gigabytes cannot OOM the host; on timeout the whole
    process group is killed, not just pytest.
    """
    if timeout_s is None:
        timeout_s = test_timeout_s()
    root = Path(plugin_dir)
    tests = _find_test_files(root)
    sandbox = {
        "kind": "subprocess",
        "env": "allowlist (no credentials/proxies/NM_* inherited)",
        "network_isolation": "not-enforced (no netns)",
        "filesystem_isolation": "not-enforced (runs as owner)",
        "timeout_s": timeout_s or None,
    }
    if not tests:
        return {"passed": True,
                "detail": "no test files found (vacuous pass)",
                "tests_found": 0, "sandbox": sandbox}
    env = {k: os.environ[k] for k in _ENV_ALLOWLIST if k in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = ""
    env["PYTHONNOUSERSITE"] = "1"
    cmd = [sys.executable, "-m", "pytest", "-q",
           "-p", "no:cacheprovider", "--tb=short",
           *[str(t) for t in tests]]
    with tempfile.TemporaryFile() as out_fh:
        proc = subprocess.Popen(
            cmd, cwd=str(root), env=env, stdout=out_fh,
            stderr=subprocess.STDOUT, start_new_session=True)
        try:
            returncode = proc.wait(timeout=timeout_s or None)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()
            proc.wait()
            raise PluginTestFailed(
                f"plugin tests timed out after {timeout_s}s — "
                f"install rejected (process group killed)")
        out_fh.seek(0, os.SEEK_END)
        size = out_fh.tell()
        out_fh.seek(max(0, size - 65536))
        tail = out_fh.read().decode("utf-8", "replace")[-2000:]
    if returncode != 0:
        raise PluginTestFailed(
            f"plugin's own tests failed (exit {returncode}): {tail}")
    return {"passed": True, "detail": tail[-500:],
            "tests_found": len(tests), "sandbox": sandbox}


class Marketplace:
    """Marketplace over the shipping path + reviews/ratings."""

    def __init__(self, plugins_dir: str | Path | None = None) -> None:
        self.plugins_dir = Path(plugins_dir) if plugins_dir else (Path.cwd() / "plugins")
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self._reviews_path = self.plugins_dir / "marketplace_reviews.json"
        self._reviews_lock = threading.Lock()

    # ── reviews / ratings ──────────────────────────────────────────────────
    def _load_reviews(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self._reviews_path.read_text(
                encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            # Corrupt reviews are preserved aside, never silently
            # wiped by the next save.
            try:
                backup = self._reviews_path.with_suffix(
                    f".corrupt-{int(time.time())}.json")
                self._reviews_path.rename(backup)
                _log.warning("marketplace reviews corrupt; kept %s",
                             backup)
            except OSError:
                pass
            return {}
        if not isinstance(data, dict):
            return {}
        clean: dict[str, dict[str, Any]] = {}
        for plugin, entry in data.items():
            if not isinstance(entry, dict):
                continue
            reviews = [r for r in entry.get("reviews", [])
                       if isinstance(r, dict)
                       and isinstance(r.get("rating"), int)
                       and not isinstance(r.get("rating"), bool)
                       and 1 <= r["rating"] <= 5]
            clean[str(plugin)] = {"reviews": reviews}
        return clean

    def _save_reviews(self, reviews: dict[str, dict[str, Any]]) -> None:
        # Atomic replace: a crash mid-write never truncates reviews.
        tmp = self._reviews_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(reviews, indent=1, sort_keys=True),
                       encoding="utf-8")
        tmp.replace(self._reviews_path)

    def add_review(self, plugin: str, reviewer: str, rating: int,
                   text: str = "") -> dict[str, Any]:
        """Add/overwrite one review. Rating must be an int 1–5."""
        if isinstance(rating, bool) or not isinstance(rating, int) \
                or not 1 <= rating <= 5:
            raise ValueError("rating must be an integer 1-5")
        if not str(plugin).strip() or not str(reviewer).strip():
            raise ValueError("plugin and reviewer are required")
        with self._reviews_lock:
            reviews = self._load_reviews()
            entry = reviews.setdefault(plugin, {"reviews": []})
            entry["reviews"] = [
                r for r in entry["reviews"]
                if r.get("reviewer") != reviewer]
            entry["reviews"].append({
                "reviewer": reviewer, "rating": rating,
                "text": text, "at": time.time()})
            self._save_reviews(reviews)
        return {"plugin": plugin, "reviewer": reviewer,
                "rating": rating}

    def average_rating(self, plugin: str) -> float | None:
        reviews = self._load_reviews().get(plugin, {}).get("reviews", [])
        if not reviews:
            return None
        return round(sum(r["rating"] for r in reviews) / len(reviews), 2)

    def reviews(self, plugin: str) -> list[dict[str, Any]]:
        return list(self._load_reviews().get(plugin, {}).get("reviews", []))

    # ── list / install / uninstall ─────────────────────────────────────────
    def listings(self) -> list[dict[str, Any]]:
        """Installed plugins + their rating summary."""
        all_reviews = self._load_reviews()
        out = []
        for receipt in _ship_list(self.plugins_dir):
            name = receipt.get("name", "")
            reviews = all_reviews.get(name, {}).get("reviews", [])
            out.append({
                **receipt,
                "average_rating": (
                    round(sum(r["rating"] for r in reviews)
                          / len(reviews), 2) if reviews else None),
                "review_count": len(reviews)})
        return out

    def install(self, path: str | Path, *, overwrite: bool = False,
                run_tests: bool = True,
                timeout_s: float | None = None) -> dict[str, Any]:
        """Install a plugin: own-tests first, shipping install second.

        ``run_tests=False`` is the escape hatch for plugins that
        legitimately ship no tests — the receipt records
        ``tests_run=False`` honestly. With tests present and failing,
        :exc:`PluginTestFailed` is raised and NOTHING is installed.
        """
        src = Path(path)
        if not src.exists():
            raise ManifestError(f"plugin path does not exist: {path!r}")
        test_result: dict[str, Any] = {"passed": None, "detail": "tests skipped",
                                       "tests_found": 0}
        if run_tests:
            test_result = run_plugin_tests(src, timeout_s=timeout_s)
        receipt = _ship_install(src, plugins_dir=self.plugins_dir, overwrite=overwrite)
        try:
            from .department import record_plugins_outcome
            record_plugins_outcome(
                "marketplace_install", True,
                detail=f"{receipt.get('name')} "
                       f"tests_found={test_result.get('tests_found')}")
        except Exception:  # noqa: BLE001 - learning fail-open
            pass
        receipt["tests_run"] = bool(run_tests)
        receipt["tests_found"] = test_result.get("tests_found", 0)
        receipt["tests_passed"] = test_result.get("passed")
        return receipt

    def search(self, query: str) -> list[dict[str, Any]]:
        """Case-insensitive search over marketplace listings."""
        q = str(query or "").strip().lower()
        if not q:
            return []
        return [row for row in self.listings()
                if q in " ".join(str(row.get(k, "")) for k in
                                 ("name", "version", "description",
                                  "author")).lower()]

    def uninstall(self, name: str, **kwargs: Any) -> bool:
        return _ship_uninstall(name, plugins_dir=self.plugins_dir, **kwargs)
