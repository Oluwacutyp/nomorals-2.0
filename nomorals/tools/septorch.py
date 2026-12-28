"""Legacy alias for :mod:`nomorals.tools.living_economy`.

The organ's Devon name is the Living Economy; this module
name stays importable during migration and IS the same module
object, so state, locks and identity never fork. Benchmark
credit lives in docs/ARENA_BENCHMARK_CREDIT.md only.
"""
import sys as _sys

from . import living_economy as _living_economy
from .living_economy import *  # noqa: F401,F403
from .living_economy import __all__  # noqa: F401

_sys.modules[__name__] = _living_economy
