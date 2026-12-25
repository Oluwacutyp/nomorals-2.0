"""Wave 106: clock AST proof tranche 2.

DB wrappers (query/submit/scalar) bind params like execute;
scheduled_for/target_date are epoch columns; an epoch fallback
and params.append beside an epoch clause are proven wall.
Cache stamps and bare sends stay unshaped.
"""
from nomorals.core.clock import scan_clock_sites


def _cats(tmp_path, source):
    mod = tmp_path / "mod.py"
    mod.write_text(source)
    return [s.category for s in scan_clock_sites(mod)]


def test_query_wrapper_write_param(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, kind):\n"
        "    db.submit('INSERT INTO t (ts, kind) VALUES (?,?)',\n"
        "              (time.time(), kind))\n"))
    assert cats == ["wall_timestamp"]


def test_query_read_scheduled_for(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, limit):\n"
        "    return db.query(\n"
        "        'SELECT * FROM drafts WHERE scheduled_for > ?'\n"
        "        ' LIMIT ?', (time.time(), limit))\n"))
    assert cats == ["wall_timestamp"]


def test_query_read_target_date(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, uid):\n"
        "    return db.query(\n"
        "        'SELECT COUNT(*) FROM goals WHERE target_date < ?'\n"
        "        ' AND user_id = ?', (time.time(), uid))\n"))
    assert cats == ["wall_timestamp"]


def test_scalar_epoch_read(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db):\n"
        "    return db.scalar(\n"
        "        'SELECT COUNT(*) FROM kv WHERE expires_at > ?',\n"
        "        (time.time(),))\n"))
    assert cats == ["wall_timestamp"]


def test_epoch_fallback_is_wall(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(s):\n"
        "    return float(s.get('round_started') or time.time())\n"))
    assert cats == ["wall_timestamp"]


def test_params_append_beside_epoch_clause(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db):\n"
        "    clauses = ['(\"expires_at\" IS NULL OR'\n"
        "               ' \"expires_at\" > ?)']\n"
        "    params = []\n"
        "    params.append(time.time())\n"
        "    return db.scalar('SELECT COUNT(*) FROM kv',\n"
        "                     tuple(params))\n"))
    assert cats == ["wall_timestamp"]


def test_unprovable_still_unshaped(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(send, cache, key, db):\n"
        "    send(time.time())\n"
        "    cache[key] = (True, time.time())\n"
        "    return db.query('SELECT * FROM t WHERE score > ?',\n"
        "                    (time.time(),))\n"))
    assert cats == ["wall_unshaped"] * 3
