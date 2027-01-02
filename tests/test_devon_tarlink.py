import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.archives.core import Archivist


def _add(tf, name, data=b"x", type_=tarfile.REGTYPE, linkname=""):
    info = tarfile.TarInfo(name)
    info.size = len(data) if type_ == tarfile.REGTYPE else 0
    info.mode = 0o644
    info.type = type_
    info.linkname = linkname
    tf.addfile(info, io.BytesIO(data)
               if type_ == tarfile.REGTYPE else None)


def _extract(root, members, old_python=False):
    archive = root / "in.tar"
    with tarfile.open(archive, "w") as tf:
        for args in members:
            _add(tf, *args)
    ctx = SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(root)))
    archivist = Archivist(ctx)
    if not old_python:
        return archivist.extract("in.tar", dest="out")
    real_extract = tarfile.TarFile.extract

    def extract(self, member, path="", **kw):
        if "filter" in kw:  # Python < 3.12 has no filter kwarg
            raise TypeError("extract() got an unexpected keyword "
                            "argument 'filter'")
        return real_extract(self, member, path, **kw)

    with mock.patch.object(tarfile.TarFile, "extract", extract):
        return archivist.extract("in.tar", dest="out")


class TarLinkTests(unittest.TestCase):
    def test_hardlink_escape_never_lands_old_python(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            victim = root / "victim.txt"
            victim.write_bytes(b"original")
            out = _extract(root, [
                ("h", b"", tarfile.LNKTYPE, "../victim.txt"),
                ("h", b"pwned"),
                ("good.txt", b"good"),
            ], old_python=True)
            self.assertEqual(victim.read_bytes(), b"original",
                             "hardlink member wrote outside dest")
            self.assertIn("h", out["skipped"])
            self.assertEqual((root / "out/good.txt").read_bytes(),
                             b"good")

    def test_absolute_hardlink_never_lands_old_python(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            victim = root / "victim.txt"
            victim.write_bytes(b"original")
            out = _extract(root, [
                ("h", b"", tarfile.LNKTYPE, str(victim)),
                ("good.txt", b"good"),
            ], old_python=True)
            self.assertIn("h", out["skipped"])
            self.assertFalse((root / "out/h").exists())

    def test_subdir_symlink_to_sibling_inside_survives(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = _extract(root, [
                ("lib/libx.so.1", b"lib"),
                ("lib/libx.so", b"", tarfile.SYMTYPE, "libx.so.1"),
                ("sub/link.txt", b"", tarfile.SYMTYPE,
                 "../lib/libx.so.1"),
            ])
            link = root / "out/sub/link.txt"
            self.assertTrue(link.is_symlink(), out)
            self.assertEqual(link.read_bytes(), b"lib")

    def test_internal_hardlink_survives_old_python(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = _extract(root, [
                ("a.txt", b"data"),
                ("b.txt", b"", tarfile.LNKTYPE, "a.txt"),
            ], old_python=True)
            self.assertEqual((root / "out/b.txt").read_bytes(),
                             b"data", out)


if __name__ == "__main__":
    unittest.main()
