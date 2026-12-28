"""Legacy alias for :mod:`nomorals.arena.living_floor`.

The floor's Devon name is the Living Floor; this module name
stays importable during migration and IS the same module
object, so state and identity never fork. Benchmark credit
lives in docs/ARENA_BENCHMARK_CREDIT.md only.
"""
import sys as _sys

from . import living_floor as _living_floor
from .living_floor import *  # noqa: F401,F403
from .living_floor import __all__  # noqa: F401

_sys.modules[__name__] = _living_floor
