import unittest

from nomorals.agents.logging_args import ratchet_logging_args, scan_logging_args

HEAD = "import logging\nlog = logging.getLogger(__name__)\n"


def scan(body, **kw):
    return scan_logging_args({"pkg/a.py": HEAD + body}, **kw)


def kinds(result):
    return [f["kind"] for f in result["findings"]]


class LoggingArgsTests(unittest.TestCase):
    def test_eager_fstring_red_lazy_green(self):
        self.assertEqual(kinds(scan("def f(x):\n    log.info(f'hi {x}')\n")),
                         ["eager_fstring"])
        ok = scan("def f(x):\n    log.info('hi %s', x)\n")
        self.assertEqual(ok["verdict"], "clean")

    def test_eager_format_concat_percent(self):
        body = ("def f(x):\n    log.info('hi {}'.format(x))\n"
                "    log.info('hi ' + str(x))\n"
                "    log.info('hi %s' % x)\n")
        self.assertEqual(kinds(scan(body)),
                         ["eager_format", "eager_concat", "eager_percent"])

    def test_arg_mismatch_counts(self):
        body = ("def f(x):\n    log.info('hi %s %s', x)\n"
                "    log.info('hi', x)\n    log.info('hi %s')\n"
                "    log.info('100%% done')\n")
        r = scan(body)
        self.assertEqual(kinds(r), ["arg_mismatch"] * 3)
        self.assertEqual(r["counts"]["safe"], 1)

    def test_mapping_placeholders(self):
        ok = scan("def f(x):\n    log.info('%(a)s', {'a': x})\n")
        self.assertEqual(ok["verdict"], "clean")
        bad = scan("def f(x):\n    log.info('%(a)s', {'b': x})\n")
        self.assertEqual(kinds(bad), ["arg_mismatch"])
        dyn = scan("def f(d):\n    log.info('%(a)s', d)\n")
        self.assertEqual(dyn["verdict"], "unknown")

    def test_exception_outside_except(self):
        bad = scan("def f():\n    log.exception('boom')\n")
        self.assertEqual(kinds(bad), ["exception_outside_except"])
        ok = scan("def f():\n    try:\n        pass\n    except Exception:\n"
                  "        log.exception('boom')\n"
                  "        log.error('x', exc_info=True)\n")
        self.assertEqual(ok["verdict"], "clean")
        bad2 = scan("def f():\n    log.error('x', exc_info=True)\n")
        self.assertEqual(kinds(bad2), ["exception_outside_except"])

    def test_nested_function_loses_except_context(self):
        body = ("def f():\n    try:\n        pass\n    except Exception:\n"
                "        def g():\n            log.exception('x')\n")
        self.assertEqual(kinds(scan(body)), ["exception_outside_except"])

    def test_get_logger_provenance_and_alias(self):
        src = ("from nomorals.core.logging_setup import get_logger\n"
               "_log = get_logger(__name__)\n"
               "def f(x):\n    alias = _log\n    alias.info(f'{x}')\n")
        r = scan_logging_args({"pkg/a.py": src})
        self.assertEqual(kinds(r), ["eager_fstring"])

    def test_from_import_and_module_call(self):
        src = ("from logging import getLogger\nlog = getLogger('x')\n"
               "import logging\n"
               "def f(x):\n    log.info(f'{x}')\n    logging.info(f'{x}')\n")
        self.assertEqual(kinds(scan_logging_args({"a.py": src})),
                         ["eager_fstring", "eager_fstring"])

    def test_unproven_receiver_unknown_not_flagged(self):
        r = scan_logging_args({"a.py": "def f(log, x):\n    log.info(f'{x}')\n"})
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["verdict"], "unknown")

    def test_annotated_logger_param_proven(self):
        body = "def f(logger: logging.Logger, x):\n    logger.info(f'{x}')\n"
        self.assertEqual(kinds(scan(body)), ["eager_fstring"])

    def test_self_attr_logger(self):
        body = ("class C:\n    def __init__(self):\n"
                "        self._log = logging.getLogger('c')\n"
                "    def f(self, x):\n        self._log.info(f'{x}')\n")
        self.assertEqual(kinds(scan(body)), ["eager_fstring"])

    def test_get_child_and_adapter(self):
        body = ("def f(x):\n    log.getChild('s').info(f'{x}')\n"
                "    logging.LoggerAdapter(log, {}).info(f'{x}')\n")
        self.assertEqual(kinds(scan(body)), ["eager_fstring"] * 2)

    def test_shadowed_logging_unknown(self):
        body = "def f(logging, x):\n    logging.info(f'{x}')\n"
        r = scan(body)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["verdict"], "unknown")

    def test_rebound_logger_loses_provenance(self):
        body = "def f(x):\n    log = make_thing()\n    log.info(f'{x}')\n"
        # module-level proven name rebound inside function scope copy
        r = scan(body)
        self.assertEqual(r["findings"], [])

    def test_is_enabled_for_guard_safe(self):
        body = ("def f(x):\n    if log.isEnabledFor(logging.DEBUG):\n"
                "        log.debug(f'{x}')\n")
        self.assertEqual(scan(body)["verdict"], "clean")

    def test_non_int_level(self):
        bad = scan("def f(x):\n    log.log('info', 'hi %s', x)\n")
        self.assertEqual(kinds(bad), ["non_int_level"])
        ok = scan("def f(x):\n    log.log(logging.INFO, 'hi %s', x)\n")
        self.assertNotIn("non_int_level", kinds(ok))

    def test_extra_collision_and_not_mapping(self):
        body = ("def f():\n    log.info('x', extra={'message': 'y'})\n"
                "    log.info('x', extra=['y'])\n"
                "    log.info('x', extra={'user_id': 1})\n")
        self.assertEqual(kinds(scan(body)),
                         ["extra_key_collision", "extra_not_mapping"])

    def test_dynamic_message_and_star_args_unknown(self):
        body = ("def f(msg, args):\n    log.info(msg, *args)\n"
                "    log.info(msg, 1)\n")
        r = scan(body)
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["verdict"], "unknown")

    def test_identity_stable_across_line_moves(self):
        a = scan("def f(x):\n    log.info(f'{x}')\n")
        b = scan("\n\n\ndef f(x):\n    log.info(f'{x}')\n")
        self.assertEqual(a["findings"][0]["identity"],
                         b["findings"][0]["identity"])

    def test_garbage_empty_no_sites_parse(self):
        self.assertEqual(scan_logging_args("nope")["verdict"], "bad_input")
        self.assertEqual(scan_logging_args({})["verdict"], "no_sources")
        self.assertEqual(scan_logging_args({"a.py": "x = 1\n"})["verdict"],
                         "no_log_sites")
        self.assertEqual(scan_logging_args({"a.py": "def ("})["verdict"],
                         "unknown")

    def test_test_exemption_opt_in(self):
        src = {"tests/test_a.py": HEAD + "def f(x):\n    log.info(f'{x}')\n"}
        self.assertEqual(scan_logging_args(src)["verdict"], "findings")
        r = scan_logging_args(src, exclude_tests=True)
        self.assertEqual(r["counts"]["exempt_files"], 1)
        self.assertEqual(r["verdict"], "no_log_sites")

    def test_exclusions_counted_unused_named(self):
        r0 = scan("def f(x):\n    log.info(f'{x}')\n")
        ident = r0["findings"][0]["identity"]
        r = scan("def f(x):\n    log.info(f'{x}')\n",
                 exclusions=[ident, "pkg/a.py:nope:eager_fstring:deadbeef"])
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["excluded"], 1)
        self.assertEqual(len(r["unused_exclusions"]), 1)

    def test_ratchet_tighten_only(self):
        r = scan("def f(x):\n    log.info(f'{x}')\n")
        ident = r["findings"][0]["identity"]
        self.assertEqual(ratchet_logging_args(r, [ident])["verdict"], "ok")
        self.assertEqual(ratchet_logging_args(r, [])["verdict"], "regression")
        clean = scan("def f(x):\n    log.info('hi %s', x)\n")
        out = ratchet_logging_args(clean, [ident])
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["stale"], [ident])
        # falling total with a new identity still regresses
        other = scan("def g(x):\n    log.info(f'{x}')\n")
        self.assertEqual(ratchet_logging_args(other, [ident, ident])["verdict"],
                         "regression")
        unknown = scan_logging_args({"a.py": "def ("})
        self.assertEqual(ratchet_logging_args(unknown, [])["verdict"], "unknown")
        self.assertEqual(ratchet_logging_args(r, "bad")["verdict"], "bad_input")
        self.assertEqual(ratchet_logging_args(r, 5)["verdict"], "bad_input")

    def test_denominator_counts(self):
        body = ("def f(x):\n    log.info('hi %s', x)\n"
                "    log.info(f'{x}')\n    other.info(f'{x}')\n")
        r = scan(body)
        self.assertEqual(r["counts"]["calls"], 2)
        self.assertEqual(r["counts"]["safe"], 1)
        self.assertEqual(r["counts"]["unknown"], 1)
        self.assertEqual(r["by_kind"], {"eager_fstring": 1})


if __name__ == "__main__":
    unittest.main()
