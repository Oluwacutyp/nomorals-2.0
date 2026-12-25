"""Tests for the error-handling scanner."""

import textwrap
import unittest

from nomorals.tools.error_scan import Finding, check_ratchet, scan, update_ratchet


def run_scan(source: str) -> list[Finding]:
    import tempfile
    import os
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
        fh.write(textwrap.dedent(source))
        path = fh.name
    try:
        return scan([path]).findings
    finally:
        os.unlink(path)


def rules(findings):
    return sorted(f.rule for f in findings)


class TestErrorScan(unittest.TestCase):
    def test_bare_except_is_error(self):
        f = run_scan("""
            try:
                x()
            except:
                pass
        """)
        self.assertIn("E101", rules(f))

    def test_except_base_exception_is_error(self):
        f = run_scan("""
            try:
                x()
            except BaseException as e:
                log(e)
        """)
        self.assertIn("E102", rules(f))

    def test_swallowed_pass_is_error(self):
        f = run_scan("""
            try:
                x()
            except ValueError:
                pass
        """)
        self.assertIn("E103", rules(f))

    def test_broad_except_ignoring_value_is_warning(self):
        f = run_scan("""
            try:
                x()
            except Exception:
                print("oops")
        """)
        self.assertIn("E104", rules(f))

    def test_broad_except_that_logs_is_clean(self):
        f = run_scan("""
            try:
                x()
            except Exception as e:
                log.warning("failed: %s", e)
        """)
        self.assertEqual(rules(f), [])

    def test_broad_except_that_reraises_is_clean(self):
        f = run_scan("""
            try:
                x()
            except Exception:
                cleanup()
                raise
        """)
        self.assertEqual(rules(f), [])

    def test_broad_except_that_classifies_is_clean(self):
        f = run_scan("""
            try:
                x()
            except Exception as e:
                err = classify(e)
                task.mark_failed(err.message)
        """)
        self.assertEqual(rules(f), [])

    def test_broad_except_debug_exc_info_true_unbound_is_clean(self):
        # Debug-honest shape: the handler never binds the exception, but
        # the traceback is preserved in the log via exc_info=True.
        f = run_scan("""
            try:
                x()
            except Exception:
                _log.debug("failed", exc_info=True)
        """)
        self.assertEqual(rules(f), [])

    def test_broad_except_debug_exc_info_true_bound_without_name_is_clean(self):
        # Bound handler that never references the bound name: only the
        # exc_info=True keyword proves the exception is visible.
        f = run_scan("""
            try:
                x()
            except Exception as e:
                _log.debug("failed", exc_info=True)
        """)
        self.assertEqual(rules(f), [])

    def test_broad_except_debug_exc_info_true_nested_in_if_is_clean(self):
        # Keywords are walked always, never gated on the bound name or
        # on the statement shape around the call.
        f = run_scan("""
            try:
                x()
            except Exception:
                if verbose:
                    _log.debug("failed", exc_info=True)
        """)
        self.assertEqual(rules(f), [])

    def test_broad_except_debug_without_exc_info_still_warning(self):
        # Plain logging without exc_info is NOT widened: the traceback
        # is not preserved, so the exception value is still ignored.
        f = run_scan("""
            try:
                x()
            except Exception:
                _log.debug("failed")
        """)
        self.assertIn("E104", rules(f))

    def test_broad_except_debug_exc_info_false_still_warning(self):
        f = run_scan("""
            try:
                x()
            except Exception:
                _log.debug("failed", exc_info=False)
        """)
        self.assertIn("E104", rules(f))

    def test_narrow_except_ignoring_value_is_clean(self):
        # specific catches are deliberate; the scanner only polices broad ones
        f = run_scan("""
            try:
                x()
            except ValueError:
                use_default()
        """)
        self.assertEqual(rules(f), [])

    def test_redundant_tuple_is_info(self):
        f = run_scan("""
            try:
                x()
            except (ValueError, Exception) as e:
                log(e)
        """)
        self.assertIn("E105", rules(f))

    def test_keyboard_interrupt_is_warning(self):
        f = run_scan("""
            try:
                x()
            except KeyboardInterrupt:
                shutdown()
        """)
        self.assertIn("E106", rules(f))

    def test_clean_code_has_no_findings(self):
        f = run_scan("""
            try:
                x()
            except ValueError as e:
                raise ConfigError(str(e)) from e
            except OSError as e:
                log.error("io: %s", e)
                return None
        """)
        self.assertEqual(rules(f), [])

    def test_report_ok_reflects_errors_only(self):
        import tempfile
        import os
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
            fh.write("try:\n    x()\nexcept KeyboardInterrupt:\n    shutdown()\n")
            path = fh.name
        try:
            report = scan([path])
        finally:
            os.unlink(path)
        # warnings alone do not fail the scan
        self.assertTrue(report.ok)
        self.assertEqual(len(report.findings), 1)

    def test_noqa_suppresses_reviewed_catches(self):
        f = run_scan("""
            try:
                x()
            except Exception:  # noqa: BLE001 - deliberately resilient
                pass
        """)
        self.assertEqual(rules(f), [])

    def test_bare_noqa_suppresses_all(self):
        f = run_scan("""
            try:
                x()
            except:  # noqa
                pass
        """)
        self.assertEqual(rules(f), [])

    def test_noqa_after_pragma_is_honored(self):
        f = run_scan("""
            try:
                x()
            except ValueError:  # pragma: no cover, noqa: E103 - deliberate
                pass
        """)
        self.assertEqual(rules(f), [])

    def test_unparseable_file_does_not_crash_scan(self):
        import tempfile
        import os
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
            fh.write("def broken(:\n")
            path = fh.name
        try:
            report = scan([path])
        finally:
            os.unlink(path)
        self.assertEqual(report.files_failed, 1)
        self.assertEqual(report.findings, [])


class TestErrorRatchet(unittest.TestCase):
    """Ratchet semantics on a synthetic tree: at-ceiling / overrun /
    unrecorded / stale / drift / files-failed / update-refuses-raise."""

    def _tree(self, files, record):
        import json
        import tempfile
        from pathlib import Path
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for rel, src in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(src), encoding="utf-8")
        if record is not None:
            (root / "error-ratchet.json").write_text(
                json.dumps(record), encoding="utf-8")
        return str(root)

    def _record(self, ceilings=None, depts=None, **kw):
        rec = {"schema": 1, "scanner_version": 1,
               "paths": ["nomorals/"],
               "exclude": ["nomorals/voice/rvc_runtime",
                           "nomorals/voice/vits"],
               "ceilings": ceilings or {"E101": 0, "E102": 0, "E103": 1},
               "e103_by_department": depts if depts is not None else {"core": 1},
               "total_error_debt": 1, "note": "test"}
        rec.update(kw)
        return rec

    SWALLOW = """
        try:
            x()
        except ValueError:
            pass
    """

    def test_trystar_swallow_is_scanned(self):
        f = run_scan("""
            try:
                x()
            except* ValueError:
                pass
        """)
        self.assertIn("E103", rules(f))

    def test_at_ceiling_is_ok_but_named_debt(self):
        root = self._tree({"nomorals/core/a.py": self.SWALLOW},
                          self._record())
        v = check_ratchet(root)
        self.assertTrue(v["ok_at_ceiling"], v["detail"])
        self.assertIn("not zero", v["detail"])

    def test_overrun_fails(self):
        root = self._tree(
            {"nomorals/core/a.py": self.SWALLOW + self.SWALLOW},
            self._record())
        v = check_ratchet(root)
        self.assertFalse(v["ok_at_ceiling"])
        self.assertTrue(v["overruns"])

    def test_unrecorded_department_fails(self):
        root = self._tree({"nomorals/media/a.py": self.SWALLOW},
                          self._record())
        v = check_ratchet(root)
        self.assertFalse(v["ok_at_ceiling"])
        self.assertEqual(v["unrecorded"][0]["department"], "media")

    def test_stale_ceiling_fails_then_update_tightens(self):
        root = self._tree(
            {"nomorals/core/a.py": "x = 1\n"},
            self._record())
        v = check_ratchet(root)
        self.assertFalse(v["ok_at_ceiling"])
        self.assertTrue(v["stale_ceilings"])
        u = update_ratchet(root)
        self.assertTrue(u["updated"], u["detail"])
        self.assertTrue(check_ratchet(root)["ok_at_ceiling"])

    def test_update_refuses_raise(self):
        import json
        from pathlib import Path
        root = self._tree(
            {"nomorals/core/a.py": self.SWALLOW + self.SWALLOW},
            self._record())
        before = (Path(root) / "error-ratchet.json").read_text()
        u = update_ratchet(root)
        self.assertFalse(u["updated"])
        self.assertEqual((Path(root) / "error-ratchet.json").read_text(),
                         before)
        self.assertEqual(json.loads(before)["ceilings"]["E103"], 1)

    def test_scanner_drift_and_missing_baseline(self):
        root = self._tree({"nomorals/core/a.py": self.SWALLOW},
                          self._record(scanner_version=99))
        self.assertTrue(check_ratchet(root)["scanner_drift"])
        root = self._tree({"nomorals/core/a.py": self.SWALLOW}, None)
        v = check_ratchet(root)
        self.assertTrue(v["scanner_drift"])
        self.assertFalse(update_ratchet(root)["updated"])

    def test_files_failed_fails_gate(self):
        root = self._tree(
            {"nomorals/core/a.py": self.SWALLOW,
             "nomorals/core/broken.py": "def broken(:\n"},
            self._record())
        v = check_ratchet(root)
        self.assertEqual(v["files_failed"], 1)
        self.assertFalse(v["ok_at_ceiling"])

    def test_vendored_excluded(self):
        root = self._tree(
            {"nomorals/core/a.py": self.SWALLOW,
             "nomorals/voice/vits/v.py": "try:\n    x()\nexcept:\n    pass\n"},
            self._record())
        self.assertTrue(check_ratchet(root)["ok_at_ceiling"])

    def test_real_tree_matches_baseline(self):
        # The committed baseline must describe this tree exactly:
        # at ceiling, no overrun/unrecorded/stale, nothing unparseable.
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        if not (root / "error-ratchet.json").is_file():
            self.skipTest("no baseline in this tree")
        v = check_ratchet(str(root))
        self.assertTrue(v["ok_at_ceiling"], v["detail"])
        self.assertEqual(v["live"]["E101"], 0)


if __name__ == "__main__":
    unittest.main()
