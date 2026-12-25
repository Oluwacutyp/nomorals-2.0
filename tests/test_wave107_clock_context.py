"""Wave 107: clock AST proof tranche 3.

getattr/IfExp epoch fallbacks, fromtimestamp rendering,
params-list beside an epoch clause, setdefault-epoch subscript
assign, epoch meta setter, day0 dict key. Bare now/cache stay.
"""
from nomorals.core.clock import scan_clock_sites


def _cats(tmp_path, source):
    mod = tmp_path / "mod.py"
    mod.write_text(source)
    return [s.category for s in scan_clock_sites(mod)]


def test_getattr_epoch_fallback(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(message, close):\n"
        "    return close(now=float(getattr(message, 'ts', 0)\n"
        "                           or time.time()))\n"))
    assert cats == ["wall_timestamp"]


def test_ifexp_epoch_fallback(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(created, updated_at, timestamp):\n"
        "    a = float(created if created is not None\n"
        "              else time.time())\n"
        "    b = updated_at if updated_at is not None else time.time()\n"
        "    c = int(timestamp if timestamp is not None\n"
        "            else time.time())\n"
        "    return a, b, c\n"))
    assert cats == ["wall_timestamp"] * 3


def test_fromtimestamp_is_wall(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "from datetime import datetime, timezone\n"
        "def f(clock, now):\n"
        "    a = datetime.fromtimestamp(\n"
        "        max(clock(), time.time()) + 5.0,\n"
        "        tz=timezone.utc).isoformat()\n"
        "    b = datetime.fromtimestamp(max(now, time.time()),\n"
        "                               tz=timezone.utc)\n"
        "    return a, b\n"))
    assert cats == ["wall_timestamp"] * 2


def test_params_list_beside_epoch_clause(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, state, patch):\n"
        "    sets = ['state = ?', 'updated_at = ?']\n"
        "    params = [state, time.time()]\n"
        "    args = [patch, time.time()]\n"
        "    return db.execute('UPDATE t', params, args)\n"))
    assert cats == ["wall_timestamp"] * 2


def test_setdefault_epoch_subscript_assign(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(s, key):\n"
        "    (s.setdefault('last_accrue', {}))[key] = time.time()\n"))
    assert cats == ["wall_timestamp"]


def test_epoch_meta_setter_and_day0(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(self, provider):\n"
        "    self._set_meta('last_ingest', str(time.time()))\n"
        "    return {'provider': provider, 'day0': time.time()}\n"))
    assert cats == ["wall_timestamp"] * 2


def test_unprovable_still_unshaped(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(value, cache, key, send):\n"
        "    a = value if value is not None else time.time()\n"
        "    cache[key] = (True, time.time())\n"
        "    send(time.time())\n"
        "    return a\n"))
    assert cats == ["wall_unshaped"] * 3
