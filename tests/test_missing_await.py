import unittest
from nomorals.agents.missing_await import (
    scan_missing_awaits as scan, check_ratchet, make_baseline,
    validate_baseline_transition)

def one(src, path="nomorals/store.py", **kw):
    return scan({path: src}, **kw)

ASYNC = "async def save_state():\n    pass\n"

class MissingAwaitTests(unittest.TestCase):
    def test_seeded_discarded_red_awaited_green(self):
        r = one(ASYNC + "def handler():\n    save_state()\n")
        self.assertEqual(r["verdict"], "findings")
        self.assertEqual(r["sites"][0]["kind"], "discarded_coroutine")
        r2 = one(ASYNC + "async def handler():\n    await save_state()\n")
        self.assertEqual(r2["verdict"], "clean")
        self.assertEqual(r2["counts"]["awaited"], 1)

    def test_returned_handed_stored_held_safe(self):
        src = ASYNC + (
            "import asyncio\n"
            "def a():\n    return save_state()\n"
            "def b():\n    asyncio.create_task(save_state())\n"
            "def c(box):\n    box.pending = save_state()\n"
            "async def d():\n    coro = save_state()\n    await coro\n")
        r = one(src)
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["known_async_calls"], 4)

    def test_dropped_assigned_and_bare_name_read(self):
        r = one(ASYNC + "def h():\n    coro = save_state()\n    coro\n")
        self.assertEqual(r["sites"][0]["kind"],
                         "dropped_assigned_coroutine")

    def test_truthiness_and_stringified(self):
        src = ASYNC + (
            "def h():\n"
            "    if save_state():\n        pass\n"
            "    label = f'{save_state()}'\n"
            "    return label\n")
        r = one(src)
        self.assertEqual({s["kind"] for s in r["sites"]},
                         {"coroutine_truthiness", "coroutine_stringified"})

    def test_method_self_and_class_and_inherited(self):
        src = (
            "class Base:\n"
            "    async def flush(self):\n        pass\n"
            "class Store(Base):\n"
            "    def close(self):\n        self.flush()\n"
            "def boot():\n    Store.flush(None)\n")
        r = one(src)
        self.assertEqual(len(r["sites"]), 2)
        self.assertIn("Store.close", r["sites"][0]["id"])

    def test_nested_async_and_sync_shadow(self):
        src = (
            "async def outer():\n"
            "    async def inner():\n        pass\n"
            "    inner()\n"
            "def sync_outer():\n"
            "    def inner():\n        pass\n"
            "    inner()\n")
        r = one(src)
        self.assertEqual(len(r["sites"]), 1)
        self.assertEqual(r["counts"]["sync_calls"], 1)

    def test_async_generator_and_decorated_unknown(self):
        src = (
            "async def stream():\n    yield 1\n"
            "def deco(fn):\n    return fn\n"
            "@deco\nasync def wrapped():\n    pass\n"
            "def h():\n    stream()\n    wrapped()\n")
        r = one(src)
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["async_generator_calls"], 1)
        self.assertEqual(r["counts"]["decorated_unknown_calls"], 1)
        self.assertEqual(r["verdict"], "no_coroutine_sites")

    def test_ambiguous_and_shadowed_and_unknown_receiver(self):
        src = ASYNC + (
            "def save_state():\n    pass\n"
            "class Store:\n"
            "    async def flush(self):\n        pass\n"
            "def h(save_state, other):\n"
            "    save_state()\n    other.flush()\n")
        r = one(src)
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["shadowed_calls"], 1)
        self.assertEqual(r["counts"]["unknown_receiver_potential"], 1)

    def test_module_rebinding_ambiguous(self):
        r = one(ASYNC + "save_state = lambda: None\n"
                "def h():\n    save_state()\n")
        self.assertEqual(r["sites"], [])
        self.assertEqual(r["counts"]["ambiguous_calls"], 1)

    def test_imported_name_never_guessed(self):
        r = one("from elsewhere import save_state\n"
                "def h():\n    save_state()\n")
        self.assertEqual(r["verdict"], "no_coroutine_sites")
        self.assertEqual(r["counts"]["known_async_calls"], 0)

    def test_close_call_is_handled(self):
        r = one(ASYNC + "def h():\n    save_state().close()\n")
        self.assertEqual(r["verdict"], "clean")
        self.assertEqual(r["counts"]["handed_off"], 1)

    def test_collection_and_conditional_return_safe(self):
        src = ASYNC + (
            "def h(flag):\n"
            "    batch = [save_state()]\n"
            "    return save_state() if flag else batch\n")
        self.assertEqual(one(src)["verdict"], "clean")

    def test_test_files_exempt_and_opt_in(self):
        src = ASYNC + "def test_x():\n    save_state()\n"
        r = one(src, path="tests/test_store.py")
        self.assertEqual(r["counts"]["test_files_exempt"], 1)
        r2 = one(src, path="tests/test_store.py", include_tests=True)
        self.assertEqual(len(r2["sites"]), 1)

    def test_line_move_identity_stable(self):
        a = one(ASYNC + "def h():\n    save_state()\n")
        b = one("\n\n\n" + ASYNC + "def h():\n    save_state()\n")
        self.assertEqual(a["sites"][0]["id"], b["sites"][0]["id"])

    def test_garbage_empty_parse(self):
        self.assertEqual(scan("nope")["verdict"], "bad_input")
        self.assertEqual(scan({})["verdict"], "no_sources")
        self.assertEqual(one("def broken(:\n")["verdict"], "unknown")
        self.assertEqual(scan({"a.py": 3})["verdict"], "bad_input")

    def test_exclusions_counted_unused_named_all_excluded_unknown(self):
        r = scan({"nomorals/a.py": ASYNC + "def h():\n    save_state()\n"},
                 exclusions=["nomorals/a.py", "nope/*"])
        self.assertEqual(r["verdict"], "unknown")
        self.assertEqual(r["unused_exclusions"], ["nope/*"])

    def test_ratchet_new_site_despite_falling_total(self):
        old = one(ASYNC + "async def wipe():\n    pass\n"
                  "def h():\n    save_state()\n    wipe()\n")
        base = make_baseline(old, recorded_at=100)
        new = one("async def wipe():\n    pass\n"
                  "def h():\n    if wipe():\n        pass\n")
        r = check_ratchet(new, base, now=200)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(r["problems"][0]["kind"], "new_sites")

    def test_ratchet_ok_removed_stale_future_unknown_widening(self):
        old = one(ASYNC + "def h():\n    save_state()\n")
        base = make_baseline(old, recorded_at=100)
        new = one(ASYNC + "async def h():\n    await save_state()\n")
        r = check_ratchet(new, base, now=200)
        self.assertEqual(r["verdict"], "ratchet_ok")
        self.assertEqual(len(r["removed_sites"]), 1)
        self.assertEqual(check_ratchet(old, base, now=10**9,
                                       max_age_s=10)["verdict"],
                         "regression")
        self.assertEqual(check_ratchet(old, base, now=50)["verdict"],
                         "regression")
        self.assertEqual(check_ratchet({"verdict": "unknown"}, base)
                         ["verdict"], "unknown_scan")
        widened = scan({"nomorals/a.py": ASYNC,
                        "nomorals/b.py": "x = 1\n"},
                       exclusions=["nomorals/b.py"])
        self.assertEqual(check_ratchet(widened, base, now=200)["verdict"],
                         "regression")

    def test_transition_blessing_refused(self):
        old = {"site_ids": ["a"], "exclusions": []}
        new = {"site_ids": ["a", "b"], "exclusions": []}
        self.assertEqual(validate_baseline_transition(old, new)["verdict"],
                         "regression")
        self.assertEqual(validate_baseline_transition(new, old)["verdict"],
                         "tighten_only_ok")

if __name__ == "__main__":
    unittest.main()
