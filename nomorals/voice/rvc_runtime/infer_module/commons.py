"""Shared VITS math helpers — single implementation.

Slice 50 merged this module into ``nomorals.voice.vits.commons``.
The two copies had drifted only cosmetically; verified by
``cap-sweep-scratch/s50/astcmp.py`` + ``astdiff.py``:

* 14 functions AST-identical: ``init_weights``, ``get_padding``,
  ``kl_divergence``, ``rand_gumbel``, ``rand_gumbel_like``,
  ``slice_segments``, ``rand_slice_segments``,
  ``get_timing_signal_1d``, ``add_timing_signal_1d``,
  ``cat_timing_signal_1d``, ``subsequent_mask``, ``sequence_mask``,
  ``shift_1d``, ``clip_grad_value_``.
* ``generate_path``: identical body; the RVC copy carried one dead
  line (``device = duration.device``, never used) and a docstring
  indent difference. Dropped with the merge.
* ``convert_pad_shape``: the VITS copy is pure Python (reverse the
  pair list, flatten); the RVC copy did the same through a torch
  tensor (``flip(0).reshape(-1).int().tolist()``). Same result on
  the integer-pair inputs every call site passes; the pure-Python
  form is kept (it also works before torch is usable).
* ``fused_add_tanh_sigmoid_multiply``: identical body; the VITS copy
  carries ``@torch.jit.script`` and the RVC copy did not. The
  scripted form is kept — it is the upstream VITS canonical form and
  the same call shape (``WN`` forward) already uses it in the VITS
  tree. Live-torch numerical proof is owed on a torch box (this VM
  has no torch); see ``tests/test_slice50_vits_rvc_merge.py``.
* ``intersperse``: the RVC copy had it commented out; it is restored
  here via the re-export (harmless — nothing in the RVC tree calls
  it, and the name now exists in both homes).
* ``slice_segments2`` stays defined here: it is RVC-only (2-D pitch
  slicing in ``SynthesizerTrnMs*``) and has no VITS twin.

The import path is unchanged, so ``from . import commons`` and
``from .commons import get_padding, init_weights`` in
``infer_module.attentions`` / ``modules`` / ``models`` keep working,
and the RVC-Project provenance of the fork lives on in
``voice/rvc_runtime/__init__.py`` (LICENSE-RVC).
"""

import torch

from nomorals.voice.vits.commons import (  # noqa: F401
    add_timing_signal_1d,
    cat_timing_signal_1d,
    clip_grad_value_,
    convert_pad_shape,
    fused_add_tanh_sigmoid_multiply,
    generate_path,
    get_padding,
    get_timing_signal_1d,
    init_weights,
    intersperse,
    kl_divergence,
    rand_gumbel,
    rand_gumbel_like,
    rand_slice_segments,
    sequence_mask,
    shift_1d,
    slice_segments,
    subsequent_mask,
)

__all__ = [
    "add_timing_signal_1d",
    "cat_timing_signal_1d",
    "clip_grad_value_",
    "convert_pad_shape",
    "fused_add_tanh_sigmoid_multiply",
    "generate_path",
    "get_padding",
    "get_timing_signal_1d",
    "init_weights",
    "intersperse",
    "kl_divergence",
    "rand_gumbel",
    "rand_gumbel_like",
    "rand_slice_segments",
    "sequence_mask",
    "shift_1d",
    "slice_segments",
    "slice_segments2",
    "subsequent_mask",
]


def slice_segments2(x, ids_str, segment_size=4):
    """RVC-only: 2-D variant of ``slice_segments`` (pitch track slicing).

    Kept here because it has no VITS twin — the VITS tree only ever
    slices 3-D ``[b, d, t]`` tensors. Used by ``SynthesizerTrnMs*``.
    """
    ret = torch.zeros_like(x[:, :segment_size])
    for i in range(x.size(0)):
        idx_str = ids_str[i]
        idx_end = idx_str + segment_size
        ret[i] = x[i, idx_str:idx_end]
    return ret
