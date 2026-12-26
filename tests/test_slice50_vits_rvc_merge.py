"""Slice 50 pins: the VITS/RVC vendored-fork merge.

Slice 14 left the two VITS generations distinct ("diverged vendored
forks", see ``tests/data/duplicate_class_names_allowlist.json``).
Slice 50 re-measured and merged what was still provably the same
implementation, one name at a time:

* ``rvc_runtime/infer_module/transforms.py`` — 4/4 functions
  AST-identical to ``voice.vits.transforms`` (only formatting differed).
  Now a re-export shim.
* ``rvc_runtime/infer_module/commons.py`` — 14/17 functions
  AST-identical to ``voice.vits.commons``; ``generate_path`` identical
  apart from a dead line; ``convert_pad_shape`` same result via pure
  Python instead of a torch tensor; ``fused_add_tanh_sigmoid_multiply``
  identical body, VITS copy carries ``@torch.jit.script``.
  ``slice_segments2`` stays defined in the RVC home (no VITS twin).
  Now a re-export shim + the one local function.
* ``voice.vits.train_utils.load_filepaths_and_text`` — byte-identical
  copy of ``voice.vits.data.load_filepaths_and_text`` with zero
  callers. Now a plain alias to the ``data`` home.

Deliberately NOT merged (evidence in ``git history``):
the nn.Module classes (``Encoder``/``Decoder``/``MultiHeadAttention``/
``FFN``, the ``modules`` blocks, ``TextEncoder``/``Generator``/
``SynthesizerTrn*``) — every shared class differs in AST, with real
behavioural deltas (RVC ``Encoder`` default ``window_size=10`` vs
VITS ``4``; RVC ``Log``/``Flip.forward`` take a speaker-conditioning
``g``; RVC ``TextEncoder`` takes phone+pitch/f0, VITS takes vocab +
torchmoji). The numpy mirrors (``mathutils``) and the two
``TorchMoji`` classes (nn.Module vs frontend wrapper) are likewise
distinct by design, not duplicates.

Tests that need torch are skipped on a torch-less box; the shim
structure itself is pinned by AST so it holds everywhere.
"""

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    import torch
    _HAVE_TORCH = True
except ImportError:  # pragma: no cover - torch-less box
    torch = None
    _HAVE_TORCH = False


def _top_level(path):
    tree = ast.parse((ROOT / path).read_text())
    funcs, classes, imports = {}, {}, []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = node
        elif isinstance(node, ast.ClassDef):
            classes[node.name] = node
        elif isinstance(node, ast.ImportFrom):
            imports.append(node)
    return funcs, classes, imports


VITS_TRANSFORMS = "nomorals/voice/vits/transforms.py"
RVC_TRANSFORMS = "nomorals/voice/rvc_runtime/infer_module/transforms.py"
VITS_COMMONS = "nomorals/voice/vits/commons.py"
RVC_COMMONS = "nomorals/voice/rvc_runtime/infer_module/commons.py"


class ShimStructureTests(unittest.TestCase):
    def test_rvc_transforms_is_a_pure_reexport_shim(self):
        funcs, _, imports = _top_level(RVC_TRANSFORMS)
        self.assertEqual(funcs, {}, "rvc transforms must define no functions")
        vits_names = {"piecewise_rational_quadratic_transform",
                      "searchsorted",
                      "unconstrained_rational_quadratic_spline",
                      "rational_quadratic_spline"}
        imported = {a.name for node in imports
                    for a in node.names
                    if node.module == "nomorals.voice.vits.transforms"}
        self.assertEqual(imported & vits_names, vits_names)
        vits_funcs, _, _ = _top_level(VITS_TRANSFORMS)
        self.assertTrue(vits_names <= set(vits_funcs))

    def test_rvc_commons_reexports_vits_and_keeps_only_slice_segments2(self):
        funcs, _, imports = _top_level(RVC_COMMONS)
        self.assertEqual(set(funcs), {"slice_segments2"},
                         "rvc commons must define only slice_segments2")
        vits_funcs, _, _ = _top_level(VITS_COMMONS)
        imported = {a.name for node in imports
                    for a in node.names
                    if node.module == "nomorals.voice.vits.commons"}
        self.assertEqual(imported, set(vits_funcs),
                         "rvc commons must re-export every vits commons name")
        self.assertNotIn("slice_segments2", vits_funcs)

    def test_train_utils_alias_is_the_data_home(self):
        from nomorals.voice.vits import data, train_utils
        self.assertIs(train_utils.load_filepaths_and_text,
                      data.load_filepaths_and_text)

    def test_alias_still_reads_a_filelist(self):
        from nomorals.voice.vits import train_utils
        rows = train_utils.load_filepaths_and_text(
            str(ROOT / "tests" / "fixtures" / "vits" / "test_filelist.txt"))
        self.assertTrue(rows)
        self.assertTrue(all(len(r) >= 2 for r in rows))

    def test_model_classes_still_distinct_by_design(self):
        # The nn.Module generations were NOT merged: different
        # signatures, not just formatting. Pin the deltas so a future
        # "merge" that silently swaps them fails loudly.
        def _method(cls_node, name):
            return next(n for n in cls_node.body
                        if isinstance(n, ast.FunctionDef) and n.name == name)

        _, vits_attn, _ = _top_level(
            "nomorals/voice/vits/attentions.py")
        _, rvc_attn, _ = _top_level(
            "nomorals/voice/rvc_runtime/infer_module/attentions.py")

        def _default(cls_node, arg):
            init = _method(cls_node, "__init__")
            return next(d.value for a, d in zip(init.args.args[::-1],
                                                init.args.defaults[::-1])
                        if a.arg == arg)

        self.assertEqual(_default(vits_attn["Encoder"], "window_size"), 4)
        self.assertEqual(_default(rvc_attn["Encoder"], "window_size"), 10)
        # RVC Log/Flip take speaker conditioning `g`; VITS ones do not.
        _, vits_mod, _ = _top_level("nomorals/voice/vits/modules.py")
        _, rvc_mod, _ = _top_level(
            "nomorals/voice/rvc_runtime/infer_module/modules.py")
        vits_log_args = [a.arg for a in
                         _method(vits_mod["Log"], "forward").args.args]
        rvc_log_args = [a.arg for a in
                        _method(rvc_mod["Log"], "forward").args.args]
        self.assertNotIn("g", vits_log_args)
        self.assertIn("g", rvc_log_args)
        # RVC TextEncoder is phone+pitch (f0); VITS is vocab+torchmoji.
        _, vits_models, _ = _top_level("nomorals/voice/vits/models.py")
        _, rvc_models, _ = _top_level(
            "nomorals/voice/rvc_runtime/infer_module/models.py")
        self.assertIn("f0", [a.arg for a in
                             _method(rvc_models["TextEncoder"],
                                     "__init__").args.args])
        self.assertIn("tm_last", [a.arg for a in
                                  _method(vits_models["TextEncoder"],
                                          "__init__").args.args])


@unittest.skipUnless(_HAVE_TORCH, "torch not installed")
class TorchIdentityTests(unittest.TestCase):
    def test_rvc_transforms_are_the_vits_functions(self):
        from nomorals.voice.rvc_runtime.infer_module import transforms as rt
        from nomorals.voice.vits import transforms as vt
        for name in ("piecewise_rational_quadratic_transform",
                     "searchsorted",
                     "unconstrained_rational_quadratic_spline",
                     "rational_quadratic_spline"):
            self.assertIs(getattr(rt, name), getattr(vt, name), name)

    def test_rvc_commons_are_the_vits_functions(self):
        from nomorals.voice.rvc_runtime.infer_module import commons as rc
        from nomorals.voice.vits import commons as vc
        for name in ("init_weights", "get_padding", "convert_pad_shape",
                     "kl_divergence", "rand_gumbel", "rand_gumbel_like",
                     "slice_segments", "rand_slice_segments",
                     "get_timing_signal_1d", "add_timing_signal_1d",
                     "cat_timing_signal_1d", "subsequent_mask",
                     "fused_add_tanh_sigmoid_multiply", "shift_1d",
                     "sequence_mask", "generate_path", "clip_grad_value_",
                     "intersperse"):
            self.assertIs(getattr(rc, name), getattr(vc, name), name)
        self.assertFalse(hasattr(vc, "slice_segments2"),
                         "slice_segments2 must stay RVC-only")

    def test_rvc_call_sites_resolve_to_the_merged_modules(self):
        from nomorals.voice.rvc_runtime.infer_module import commons as rc
        from nomorals.voice.rvc_runtime.infer_module import models as rmodels
        from nomorals.voice.rvc_runtime.infer_module import modules as rmod
        from nomorals.voice.rvc_runtime.infer_module import transforms as rt
        from nomorals.voice.vits import commons as vc
        from nomorals.voice.vits import transforms as vt
        self.assertIs(rmod.commons, rc)
        self.assertIs(rmodels.commons, rc)
        self.assertIs(rmod.piecewise_rational_quadratic_transform,
                      vt.piecewise_rational_quadratic_transform)
        self.assertIs(rt.piecewise_rational_quadratic_transform,
                      vt.piecewise_rational_quadratic_transform)
        self.assertIs(rc.fused_add_tanh_sigmoid_multiply,
                      vc.fused_add_tanh_sigmoid_multiply)

    def test_convert_pad_shape_matches_old_rvc_form(self):
        # Pre-merge RVC body (torch-tensor form) vs the surviving
        # pure-Python VITS form, on every shape the call sites use.
        from nomorals.voice.rvc_runtime.infer_module import commons as rc

        def old_rvc(pad_shape):
            return (torch.tensor(pad_shape).flip(0)
                    .reshape(-1).int().tolist())

        for shape in ([[0, 0], [0, 0], [1, 0]],
                      [[0, 0], [1, 0], [0, 0]],
                      [[0, 0], [0, 1]],
                      [[1, 2], [3, 4], [5, 6]]):
            self.assertEqual(rc.convert_pad_shape(shape), old_rvc(shape))

    def test_fused_matches_old_rvc_eager_form(self):
        # Pre-merge RVC body (eager) vs the surviving scripted VITS
        # form, on the WN call shape.
        from nomorals.voice.rvc_runtime.infer_module import commons as rc

        def old_rvc_eager(input_a, input_b, n_channels):
            n_channels_int = n_channels[0]
            in_act = input_a + input_b
            t_act = torch.tanh(in_act[:, :n_channels_int, :])
            s_act = torch.sigmoid(in_act[:, n_channels_int:, :])
            return t_act * s_act

        torch.manual_seed(0)
        a = torch.randn(2, 8, 5)
        b = torch.randn(2, 8, 5)
        n = torch.tensor([4])
        got = rc.fused_add_tanh_sigmoid_multiply(a, b, n)
        want = old_rvc_eager(a, b, n)
        self.assertTrue(torch.allclose(got, want))


if __name__ == "__main__":
    unittest.main()
