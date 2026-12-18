"""Caps sweep slice 91: _ENV_MAP entries for the slice-89 leftover caps.

Slice 89 surfaced four registered caps with no ``_ENV_MAP`` entry:

- ``NM_MATH_LEAGUE_BANK_SIZE`` (0, games, unlimited),
  ``NM_MATH_LEAGUE_SET_SIZE`` (5, games) and ``NM_FILM_LEAGUE_WEEKS``
  (4, games) — games slice 40, :mod:`nomorals.games.leagues`.
- ``NM_CHAT_JOB_MAX_ELAPSED_S`` (0.0, chat-jobs, unlimited) —
  slice 36, :mod:`nomorals.agents.partner.chat_jobs`.

No coverage test enforced them: ``test_slice13_keys_in_env_map``
only covers a fixed prefix list (``NM_GAMES_`` et al.) and none of
``NM_MATH_``, ``NM_FILM_`` or ``NM_CHAT_JOB_`` is in it, so it
passed vacuously while the gap stood. Extending that test's prefix
list would change what slice 13 pins (its own knobs), so this slice
pins the four keys directly instead, slice-20 style, and proves
each knob changes behaviour end to end. The league caps resolve at
import time (module-level ``register_cap`` results), so their
end-to-end leg runs in a fresh interpreter with the env vars set.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from nomorals.core.limits import cap_value, registered_caps
from nomorals.tools.core_surfaces import caps_data

#: key -> (default, area, owner module, _ENV_MAP value)
SLICE91_CAPS = {
    "NM_MATH_LEAGUE_BANK_SIZE": (
        0, "games", "nomorals.games.leagues",
        "direct:nomorals/games/leagues.py"),
    "NM_MATH_LEAGUE_SET_SIZE": (
        5, "games", "nomorals.games.leagues",
        "direct:nomorals/games/leagues.py"),
    "NM_FILM_LEAGUE_WEEKS": (
        4, "games", "nomorals.games.leagues",
        "direct:nomorals/games/leagues.py"),
    "NM_CHAT_JOB_MAX_ELAPSED_S": (
        0.0, "chat-jobs", "nomorals.agents.partner.chat_jobs",
        "direct:nomorals/agents/partner/chat_jobs.py"),
}

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_slice91_keys_in_env_map():
    """The four slice-89 leftover caps have exact direct: entries."""
    from nomorals.core.config import _ENV_MAP

    for key, (_default, _area, _module, expected) in SLICE91_CAPS.items():
        assert _ENV_MAP.get(key) == expected, key


def test_slice91_keys_registered_with_right_defaults():
    """The four keys are registered caps with the expected specs."""
    caps_data()  # import every owner module so the registry is full
    specs = {s.env_key: s for s in registered_caps()}
    for key, (default, area, module, _mapped) in SLICE91_CAPS.items():
        spec = specs[key]
        assert spec.default == default, key
        assert spec.area == area, key
        assert spec.module == module, key
        assert spec.protective is False, key


def _check_cap_value(monkeypatch, key, default):
    monkeypatch.delenv(key, raising=False)
    assert cap_value(key, default) == default
    probe = 7 if default == 0 else default + 1
    monkeypatch.setenv(key, str(probe))
    assert cap_value(key, default) == probe
    monkeypatch.setenv(key, "0")
    assert cap_value(key, default) == 0


def test_slice91_cap_values_follow_env(monkeypatch):
    """Every knob's live value follows the env var (0 = unlimited)."""
    for key, (default, _area, _module, _mapped) in SLICE91_CAPS.items():
        _check_cap_value(monkeypatch, key, default)


def test_slice91_chat_job_resolver_follows_env(monkeypatch):
    """chat_job_max_elapsed_s() reads the knob live; 0 = no bound."""
    from nomorals.agents.partner.chat_jobs import chat_job_max_elapsed_s

    monkeypatch.delenv("NM_CHAT_JOB_MAX_ELAPSED_S", raising=False)
    assert chat_job_max_elapsed_s() is None
    monkeypatch.setenv("NM_CHAT_JOB_MAX_ELAPSED_S", "120")
    assert chat_job_max_elapsed_s() == 120.0
    monkeypatch.setenv("NM_CHAT_JOB_MAX_ELAPSED_S", "0")
    assert chat_job_max_elapsed_s() is None


def test_slice91_league_caps_take_effect_at_import():
    """Env vars set before import drive the league behaviour.

    The league caps are module-level ``register_cap`` results, so a
    league built in this process already froze the defaults; the
    proof runs in a fresh interpreter: the module constants, a
    ``MathLeague`` with no explicit set size, and a ``FilmLeague``
    with no explicit week count all follow the env vars.
    """
    code = (
        "import nomorals.games.leagues as L; "
        "m = L.MathLeague(id='x', group_id='g'); "
        "f = L.FilmLeague(id='x', group_id='g'); "
        "print(L._BANK_SIZE, L._SET_SIZE, L._FILM_WEEKS,"
        " m._set_size(), f.weeks)"
    )
    env = dict(os.environ)
    env.update({
        "NM_MATH_LEAGUE_BANK_SIZE": "7",
        "NM_MATH_LEAGUE_SET_SIZE": "9",
        "NM_FILM_LEAGUE_WEEKS": "6",
    })
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True,
        text=True, cwd=REPO_ROOT, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "7 9 6 9 6", result.stdout
