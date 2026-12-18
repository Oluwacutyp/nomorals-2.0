"""Rational-quadratic spline transforms — single implementation.

Slice 50 merged this module into ``nomorals.voice.vits.transforms``:
the four functions here were AST-identical to the VITS copy (the only
difference in the whole file was formatting — an f-string vs
``.format()`` in one error message — verified by
``cap-sweep-scratch/s50/astcmp.py``). This module now re-exports the
single implementation so the RVC inference path
(``infer_module.models`` / ``modules``) and the VITS training path
resolve to the same function objects. The import path is unchanged,
so existing ``from .transforms import ...`` sites keep working, and
the RVC-Project provenance of the fork lives on in
``voice/rvc_runtime/__init__.py`` (LICENSE-RVC).
"""

from nomorals.voice.vits.transforms import (  # noqa: F401
    DEFAULT_MIN_BIN_HEIGHT,
    DEFAULT_MIN_BIN_WIDTH,
    DEFAULT_MIN_DERIVATIVE,
    piecewise_rational_quadratic_transform,
    rational_quadratic_spline,
    searchsorted,
    unconstrained_rational_quadratic_spline,
)

__all__ = [
    "DEFAULT_MIN_BIN_HEIGHT",
    "DEFAULT_MIN_BIN_WIDTH",
    "DEFAULT_MIN_DERIVATIVE",
    "piecewise_rational_quadratic_transform",
    "rational_quadratic_spline",
    "searchsorted",
    "unconstrained_rational_quadratic_spline",
]
