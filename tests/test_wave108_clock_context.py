"""Wave 108: clock AST proof tranche 4.

SQL literal in any wrapper argument, bare submit, values.append
beside an epoch clause, row/params tuple handed to execute,
IfExp epoch subscript keys, now fallback, persisted KV set.
Bare sends/cache stamps stay unshaped.
"""
from nomorals.core.clock import scan_clock_sites


def _cats(tmp_path, source):
    mod = tmp_path / "mod.py"
    mod.write_text(source)
    return [s.category for s in scan_clock_sites(mod)]


def test_sql_in_wrapper_argument(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(self, db, job):\n"
        "    self._write(db, 'INSERT INTO t (id, created_at) '\n"
        "                'VALUES (?,?)', (job, time.time()))\n"
        "    self._update(job, {'updated_at': 1},\n"
        "                 'UPDATE t SET updated_at=? WHERE id=?',\n"
        "                 (time.time(), job))\n"))
    assert cats == ["wall_timestamp"] * 2


def test_bare_submit_insert(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, submit, kind):\n"
        "    submit('INSERT INTO a (ts, kind) VALUES (?,?)',\n"
        "           (time.time(), kind))\n"))
    assert cats == ["wall_timestamp"]


def test_values_append_beside_epoch_clause(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, sets, values, run_id):\n"
        "    sets.append('updated_at = ?')\n"
        "    values.append(time.time())\n"
        "    values.append(run_id)\n"))
    assert cats == ["wall_timestamp"]


def test_row_params_tuple_handed_to_execute(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, score_id, model):\n"
        "    row = (score_id, time.time(), model)\n"
        "    db.execute('INSERT INTO s (id, ts, model) '\n"
        "               'VALUES (?,?,?)', row)\n"
        "    sql = ('INSERT INTO b (model, created_at) '\n"
        "           'VALUES (?,?)')\n"
        "    params = (model, time.time())\n"
        "    db.submit(sql, params)\n"))
    assert cats == ["wall_timestamp"] * 2


def test_ifexp_epoch_subscript_key(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(row, success):\n"
        "    row['last_success_at' if success\n"
        "        else 'last_failure_at'] = time.time()\n"))
    assert cats == ["wall_timestamp"]


def test_now_fallback_and_kv_set(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(db, key, now=None):\n"
        "    _kv_set(db, key, time.time())\n"
        "    return now if now is not None else time.time()\n"))
    assert cats == ["wall_timestamp"] * 2


def test_unprovable_still_unshaped(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(value, cache, key, send, log):\n"
        "    a = value if value is not None else time.time()\n"
        "    cache[key] = (True, time.time())\n"
        "    send(time.time())\n"
        "    log('INSERT INTO t (ts) VALUES (?)', time.time())\n"
        "    return a\n"))
    # log() carries SQL text but the wall read is not a bind
    # tuple — not proven, stays honest.
    assert cats == ["wall_unshaped"] * 4
