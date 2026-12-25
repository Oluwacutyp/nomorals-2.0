"""Wave 88: clock AST context provenance.

A SQL tuple parameter is unshaped on its own line; inside an
execute() with a write statement the epoch is persisted, so wall
is proven correct.  Anything the tree cannot prove stays
wall_unshaped — the ratchet shrinks by proof, never by relabel.
"""
from nomorals.core.clock import scan_clock_sites


def _cats(tmp_path, source):
    mod = tmp_path / "mod.py"
    mod.write_text(source)
    return [s.category for s in scan_clock_sites(mod)]


def test_sql_write_param_is_proven_wall(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, service, username):\n"
        "    db.execute(\n"
        "        'INSERT INTO t (service, username, created_at)'\n"
        "        ' VALUES (?,?,?)',\n"
        "        (service, username, time.time()))\n"))
    assert cats == ["wall_timestamp"]


def test_sql_read_param_needs_epoch_column(tmp_path):
    proven = _cats(tmp_path, (
        "import time\n"
        "def f(db):\n"
        "    return db.execute(\n"
        "        'SELECT * FROM t WHERE expires_at > ?',\n"
        "        (time.time(),)).fetchall()\n"))
    assert proven == ["wall_timestamp"]
    unproven = _cats(tmp_path, (
        "import time\n"
        "def f(db):\n"
        "    return db.execute(\n"
        "        'SELECT * FROM t WHERE score > ?',\n"
        "        (time.time(),)).fetchall()\n"))
    assert unproven == ["wall_unshaped"]


def test_epoch_keyed_writes_are_proven_wall(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(row):\n"
        "    row.setdefault('at', time.time())\n"
        "    return {'stored_at_s': time.time(),\n"
        "            'built_at_unix': time.time()}\n"))
    assert cats == ["wall_timestamp"] * 3


def test_elapsed_vs_stored_epoch_is_proven_wall(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(s):\n"
        "    return time.time() - float(\n"
        "        s.get('round_started') or 0)\n"))
    assert cats == ["wall_timestamp"]


def test_unprovable_reads_stay_unshaped(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(send, cache, key):\n"
        "    send(time.time())\n"
        "    cache[key] = (True, time.time())\n"
        "    values = []\n"
        "    values.append(time.time())\n"))
    assert cats == ["wall_unshaped"] * 3


def test_duration_sites_never_reclassified(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db):\n"
        "    started = time.time()\n"
        "    db.execute('INSERT INTO t (created_at) VALUES (?)',\n"
        "               (started,))\n"
        "    return time.time() - started\n"))
    assert "duration_anchor" in cats
    assert "duration_elapsed" in cats
