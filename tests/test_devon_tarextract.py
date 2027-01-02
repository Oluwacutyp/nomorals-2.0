import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from nomorals.media.edit_engine.render3d_blender import BlenderLocator


def _add(tf, name, data=b"x", mode=0o644, type_=tarfile.REGTYPE,
         linkname=""):
    info = tarfile.TarInfo(name)
    info.size = len(data) if type_ == tarfile.REGTYPE else 0
    info.mode = mode
    info.type = type_
    info.linkname = linkname
    tf.addfile(info, io.BytesIO(data)
               if type_ == tarfile.REGTYPE else None)


def _locator(root, members):
    tools = root / "tools"

    def download(url, archive):
        with tarfile.open(archive, "w:xz") as tf:
            for args in members:
                _add(tf, *args)

    def runner(argv, **kw):
        return subprocess.CompletedProcess(
            argv, 0, stdout="Blender 4.2.3\n", stderr="")

    return BlenderLocator(tools_dir=tools, environ={},
                          downloader=download, runner=runner), tools


class TarExtractTests(unittest.TestCase):
    def test_traversal_member_never_writes_outside_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            loc, tools = _locator(root, [
                ("../evil.txt", b"pwned"),
                ("blender-4.2.3/blender", b"#!/bin/sh\n", 0o755),
            ])
            binary, reason = loc.provision()
            self.assertFalse((root / "evil.txt").exists(),
                             "traversal member escaped tools dir")
            self.assertIsNotNone(binary, reason)
            self.assertTrue((tools / "blender-4.2.3/blender").exists())

    def test_link_escape_never_writes_outside_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outside = root / "outside"
            outside.mkdir()
            loc, tools = _locator(root, [
                ("blender-4.2.3/link", b"", 0o777,
                 tarfile.SYMTYPE, str(outside)),
                ("blender-4.2.3/link/evil.txt", b"pwned"),
                ("blender-4.2.3/abs.txt", b"pwned"),
                (str(root / "abs-evil.txt"), b"pwned"),
                ("blender-4.2.3/blender", b"#!/bin/sh\n", 0o755),
            ])
            binary, reason = loc.provision()
            self.assertFalse((outside / "evil.txt").exists(),
                             "symlink member escaped tools dir")
            self.assertFalse((root / "abs-evil.txt").exists(),
                             "absolute member escaped tools dir")
            self.assertIsNotNone(binary, reason)

    def test_internal_relative_symlink_survives(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            loc, tools = _locator(root, [
                ("blender-4.2.3/lib/libx.so.1", b"lib"),
                ("blender-4.2.3/lib/libx.so", b"", 0o777,
                 tarfile.SYMTYPE, "libx.so.1"),
                ("blender-4.2.3/blender", b"#!/bin/sh\n", 0o755),
            ])
            binary, reason = loc.provision()
            self.assertIsNotNone(binary, reason)
            link = tools / "blender-4.2.3/lib/libx.so"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.read_bytes(), b"lib")


if __name__ == "__main__":
    unittest.main()
