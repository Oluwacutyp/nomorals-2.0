"""Media slice 6 canary: checkpoint loads must never execute pickle,
and the remote-render client must refuse an over-cap payload before
decoding it.

Describing/merging/loading a ``.pt`` used to run
``torch.load(..., weights_only=False)`` — opening an untrusted
checkpoint was arbitrary code execution. The devon-imggen-1 payload
is tensors + primitives only (see train.save_checkpoint), so
``weights_only=True`` loses nothing and fails closed on anything
else.
"""

from __future__ import annotations

import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMGGEN = os.path.join(ROOT, "nomorals", "media", "imggen")


class CheckpointLoadSafetyTests(unittest.TestCase):
    def test_no_unsafe_torch_load_in_imggen(self) -> None:
        offenders = []
        for name in sorted(os.listdir(IMGGEN)):
            if not name.endswith(".py"):
                continue
            path = os.path.join(IMGGEN, name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not (isinstance(func, ast.Attribute)
                        and func.attr == "load"
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "torch"):
                    continue
                kwargs = {kw.arg: kw.value for kw in node.keywords}
                weights_only = kwargs.get("weights_only")
                if not (isinstance(weights_only, ast.Constant)
                        and weights_only.value is True):
                    offenders.append(f"{name}:{node.lineno}")
        self.assertEqual(
            offenders, [],
            "torch.load without weights_only=True executes pickle: "
            + ", ".join(offenders))

    def test_malicious_checkpoint_does_not_execute(self) -> None:
        try:
            import torch
        except ImportError:
            self.skipTest("torch not installed")
        import tempfile

        marker = os.path.join(tempfile.mkdtemp(), "pwned")

        class Exploit:
            def __reduce__(self):  # noqa: ANN204 - pickle payload
                return (os.system, (f"touch {marker}",))

        path = os.path.join(tempfile.mkdtemp(), "evil.pt")
        torch.save({"format": "devon-imggen-1", "x": Exploit()}, path)
        from nomorals.media.imggen import ImgGenError
        from nomorals.media.imggen.studio import Studio

        with self.assertRaises(Exception):
            Studio().describe_checkpoint(path)
        self.assertFalse(os.path.exists(marker),
                         "checkpoint pickle executed during describe")
        self.assertTrue(issubclass(ImgGenError, Exception))


class RemoteRenderCapTests(unittest.TestCase):
    def test_over_cap_refused_before_decode(self) -> None:
        from nomorals.media.imggen import ImgGenError, remote

        # Invalid base64 AND over cap: if decoding ran first the
        # error would be "invalid image bytes"; the cap must win.
        body = {"ok": True, "image_b64": "!" * 4096, "format": "png"}
        resp = SimpleNamespace(ok=True, status=200, text="",
                               json=lambda: body)
        gpu = SimpleNamespace(forward_url="http://gpu.invalid")
        with mock.patch.object(remote, "remote_available",
                               return_value=(True, "")), \
                mock.patch.object(remote, "detect_gpu",
                                  return_value=gpu), \
                mock.patch.object(remote, "max_remote_image_bytes",
                                  return_value=64):
            with self.assertRaises(ImgGenError) as ctx:
                remote.remote_generate(
                    "a cat", http_post=lambda url, payload: resp)
        self.assertIn("before decoding", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
