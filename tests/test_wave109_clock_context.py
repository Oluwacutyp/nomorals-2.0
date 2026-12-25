"""Wave 109: clock AST proof tranche 5.

Same-file callee epoch parameters, dataclass epoch fields
(incl. imported), sibling epoch argument/element.  Ambiguous
definitions, non-epoch params/fields and cache stamps stay
unshaped.
"""
from nomorals.core.clock import scan_clock_sites


def _cats(tmp_path, source, name="mod.py"):
    mod = tmp_path / name
    mod.write_text(source)
    return [s.category for s in scan_clock_sites(mod)]


def test_callee_epoch_parameter(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def _next_valid(row, meta, after_ts):\n"
        "    return after_ts\n"
        "class S:\n"
        "    def _record_run(self, task_id, started_at, secs):\n"
        "        pass\n"
        "    def f(self, row, meta, task_id):\n"
        "        a = _next_valid(row, meta, time.time())\n"
        "        self._record_run(task_id, time.time(), 0.0)\n"
        "        return a\n"))
    assert cats == ["wall_timestamp"] * 2


def test_ambiguous_or_plain_parameter_unshaped(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def g(now):\n"
        "    return now\n"
        "def g(value):\n"
        "    return value\n"
        "def h(value):\n"
        "    return value\n"
        "def f():\n"
        "    return g(time.time()), h(time.time())\n"))
    # g is defined twice with disagreeing parameter names —
    # the tree cannot prove which epoch contract applies.
    assert cats == ["wall_unshaped"] * 2


def test_dataclass_epoch_field(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class BlobInfo:\n"
        "    sha256: str\n"
        "    size: int\n"
        "    created_at: float\n"
        "def f(sha, size):\n"
        "    return BlobInfo(sha, size, time.time())\n"))
    assert cats == ["wall_timestamp"]


def test_imported_dataclass_epoch_field(tmp_path):
    (tmp_path / "blob.py").write_text(
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class BlobInfo:\n"
        "    sha256: str\n"
        "    created_at: float\n")
    cats = _cats(tmp_path, (
        "import time\n"
        "from .blob import BlobInfo\n"
        "def f(sha):\n"
        "    return BlobInfo(sha, time.time())\n"), name="s3blob.py")
    assert cats == ["wall_timestamp"]


def test_sibling_epoch_argument_and_element(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def f(log, message):\n"
        "    log('ts %.0f arrived %.0f',\n"
        "        float(message.ts or 0), time.time())\n"
        "    pair = (message.created_at, time.time())\n"
        "    return pair\n"))
    assert cats == ["wall_timestamp"] * 2


def test_unprovable_still_unshaped(tmp_path):
    cats = _cats(tmp_path, (
        "import time\n"
        "def send(value):\n"
        "    return value\n"
        "def f(cache, key, host):\n"
        "    cache[host] = (True, time.time())\n"
        "    cache[key] = time.time()\n"
        "    return send(time.time())\n"))
    assert cats == ["wall_unshaped"] * 3
