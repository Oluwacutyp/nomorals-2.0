"""Vision parity query: one validated composition.

Wave 279. Delegates to the vision organ: the department
corporation (specialists, capability matrix, profile-aware
sizing, doctor/QA, standalone proof), the native model-free
eyes (metadata, EXIF forensics, colors, quality, perceptual
hashes, pixel compare, OCR/QR/faces/layout/screen-marks with
honest per-backend availability), the parallel pipeline with
its analysis cache, the durable outcome ledger + backend
scores, and fusion grounding (document-kind classify, fusion
prompt, grounded claims). Catalog reads (status/home/actions/
help/specialists/capabilities) create nothing and answer
counts/catalogue only; image content, filters and every write
are POST-only at the endpoint and fail closed without
tenant_id + owner_id. ``python -m nomorals.vision`` (legacy
doctor/capabilities/analyze FILE/stats/self-test/demo/
speed-proof/status JSON shapes preserved), the existing
``vision_capabilities`` brain tool (no-arg shape preserved;
an ``action`` delegates here) and the plain-words ``command``
action (``vision status``, ``/vision analyze``) delegate
here. The chat ``/vision`` verb and ``nm vision`` keep their
legacy image-attachment shapes; no new chat verb is faked.

Honest provenance: durable state is the vision store
(``<home>/vision/vision.db``: outcome ledger, analysis cache,
backend stats) plus the shared department-learning journal
outcomes forward to. Images arrive as base64
(``image_b64`` / ``image2_b64`` / ``images_b64``) or as an
explicitly labelled synthetic (``synthetic=true`` with
seed/width/height) — never an arbitrary host path on this
surface, and image bytes / EXIF content never echo in errors
or catalog reads. Missing store reads empty and is labelled
missing — reads create nothing; analyze/outcome_record/proof
create theirs. A corrupt store is named by scoped ``store``,
blocks its reads/writes, and is never emptied, quarantined
away or overwritten by this surface (the organ's fail-open
store would quarantine + recreate it, so this surface probes
read-only first); a symlinked store/home is refused for
actions that touch it. The process-wide store singleton is
pinned to the caller's home for the call and restored after,
so one tenant's ledger can never launder into another's.
Model describe/screen capture need a live model/display and
are refused in words here, never faked; native stages report
their own availability honestly. A blank NM_HOME never means
the working directory. Falsy-zero semantics are named per
field: ``seed`` 0 is a real synthetic seed, ``latency_ms`` 0
is real, ``psm`` 0 is a real tesseract mode, ``workers`` 0 =
sized to the work, ``width``/``height`` 0 are bad input (not
defaults), ``parallel``/``use_cache``/``owner`` false are
real. Validation runs before any store touch; no absolute
path, tenant/owner id or image content is echoed.

Controls audit (no moral/artificial limits): nothing gates
the owner's images, seeds, sizes, workers or backends;
backend adaptation reorders, never removes. What remains is
owner sovereignty / anti-hijack / reliability only:
tenant+owner scoping, no arbitrary-path image source,
symlink/corrupt-store refusal, strict types (a bare string
is never char-split into images/backends, ``"false"`` is
never a boolean, bool is never a count, garbage base64 is
named, never decoded leniently into different bytes).
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

READS = ("status", "home", "actions", "help", "specialists",
         "capabilities", "department", "health", "metrics",
         "learning", "qa", "doctor", "store", "sizing",
         "matrix", "native", "backends", "failures", "cache",
         "synthetic", "metadata", "exif", "colors", "quality",
         "hashes", "compare", "hash_distance", "classify",
         "grounded", "fusion_prompt", "ocr", "qr", "faces",
         "layout", "marks")
WRITES = ("analyze", "analyze_many", "outcome_record",
          "proof", "command", "dispatch")
VISION_QUERY_ACTIONS = READS + WRITES
GET_READS = ("status", "home", "actions", "help",
             "specialists", "capabilities")
_ALIASES = {"demo": "proof", "selftest": "proof",
            "self_test": "proof", "stats": "store",
            "info": "department", "capability_matrix": "matrix",
            "native_capabilities": "native",
            "backend_scores": "backends",
            "failure_digest": "failures",
            "document_kind": "classify",
            "screen_marks": "marks", "batch": "analyze_many"}
_FIELDS = {"text", "contains", "query", "name", "detail",
           "mode", "profile_kind", "backend", "kind",
           "language", "image_b64", "image2_b64",
           "images_b64", "backends", "ocr_text", "answer",
           "report", "success", "owner", "parallel",
           "use_cache", "synthetic", "seed", "width",
           "height", "workers", "psm", "latency_ms",
           "timeout_s", "home", "tenant_id", "owner_id",
           "actor_id", "limit", "offset"}
_STR = {"text", "contains", "query", "name", "detail", "mode",
        "profile_kind", "backend", "kind", "language",
        "image_b64", "image2_b64", "ocr_text", "answer",
        "tenant_id", "owner_id", "actor_id"}
_BOOL = {"success", "owner", "parallel", "use_cache",
         "synthetic"}
_INT = {"limit", "offset", "seed", "width", "height",
        "workers", "psm"}
_NUM = {"latency_ms", "timeout_s"}
_SCOPED = (set(READS) - set(GET_READS)) | set(WRITES)
_IMAGE_ACTIONS = {"metadata", "exif", "colors", "quality",
                  "hashes", "ocr", "qr", "faces", "layout",
                  "marks", "analyze"}
_STORE_TOUCHES = {"store", "metrics", "learning", "failures",
                  "cache", "backends", "health", "doctor",
                  "department", "qa", "analyze",
                  "analyze_many", "outcome_record", "proof"}
_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
_HELP = ("Vision: Devon's eyes — native metadata/EXIF/colors/"
         "quality/hashes/compare/OCR, pipeline analyze, "
         "ledger/cache. 'python -m nomorals.vision status' "
         "counts, 'python -m nomorals.vision analyze "
         "--synthetic' sees a labelled synthetic, "
         "'vision status' plain words.")
_STRIP_KEYS = {"tenant_id", "owner_id", "api_key", "secret",
               "token", "password", "authorization", "home",
               "root", "path", "_handler"}
_MODEL_ONLY = {"describe", "screen", "screenshot", "see",
               "locate", "extract", "read_text"}


def _canon(action: Any) -> str:
    if not isinstance(action, str):
        return ""
    act = action.strip().lower()
    act = _ALIASES.get(act, act.replace("-", "_"))
    return _ALIASES.get(act, act)


def vision_is_write(action: Any) -> bool:
    return _canon(action) in WRITES


def _err(kind: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "department": "vision",
            "error_kind": kind, "error": message,
            "provenance": "vision organ", **extra}


def _page(items: list, limit: int, offset: int) -> dict[str, Any]:
    return {"items": items[offset:offset + limit],
            "total": len(items), "limit": limit,
            "offset": offset,
            "has_more": offset + limit < len(items)}


def _home(context: Any, home_in: Any) -> Path | dict[str, Any]:
    if home_in is not None:
        if not isinstance(home_in, (str, os.PathLike)):
            return _err("bad_input", "home must be a path string")
        if not str(home_in).strip():
            return _err("bad_input", "home must not be blank")
        return Path(str(home_in).strip()).expanduser()
    settings = getattr(context, "settings", None) if context else None
    for attr in ("home_path", "home"):
        hp = getattr(settings, attr, None) if settings else None
        if hp is not None and not isinstance(hp, (str, os.PathLike)):
            return _err("bad_input", f"{attr} must be a path string")
        if hp and str(hp).strip():
            return Path(str(hp).strip()).expanduser()
    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()


def _store_file(home: Path) -> Path:
    return home / "vision" / "vision.db"


def _probe(home: Path) -> dict[str, Any]:
    """Read-only store census; creates/empties nothing."""
    probe: dict[str, Any] = {
        "state": "missing", "present": False, "corrupt": False,
        "durable_store": "vision outcome ledger + analysis "
                         "cache + backend stats (vision.db)",
        "outcomes": 0, "cache_entries": 0, "backends": 0,
        "corrupt_files": 0}
    chain = (home, home / "vision", _store_file(home))
    if any(p.is_symlink() for p in chain):
        probe["state"] = "symlink"
        return probe
    db = _store_file(home)
    if not db.is_file():
        return probe
    probe["present"] = True
    try:
        with db.open("rb") as fh:
            header = fh.read(16)
        if header != b"SQLite format 3\x00":
            raise ValueError("not a sqlite store")
        uri = f"file:{db}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        try:
            row = conn.execute("PRAGMA quick_check").fetchone()
            if not row or str(row[0]).lower() != "ok":
                raise ValueError("quick_check failed")
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table'")}
            for key, table in (("outcomes", "outcomes"),
                               ("cache_entries",
                                "analysis_cache"),
                               ("backends", "backend_stats")):
                if table in tables:
                    probe[key] = int(conn.execute(
                        f"SELECT COUNT(*) FROM {table}"
                    ).fetchone()[0])
        finally:
            conn.close()
    except (OSError, ValueError, sqlite3.Error):
        probe["corrupt_files"] = 1
        probe["corrupt"] = True
        probe["state"] = "corrupt"
        return probe
    probe["state"] = "ready"
    return probe


def _sanitize(value: Any, home: Path) -> Any:
    if isinstance(value, dict):
        return {key: _sanitize(item, home)
                for key, item in value.items()
                if key not in _STRIP_KEYS}
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, home) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return "inf" if value > 0 else "-inf"
    if isinstance(value, str):
        if str(home) and str(home) in value:
            value = value.replace(str(home), "[home]")
        return value
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return f"<{type(value).__name__}>"


def _jsonish(value: Any, depth: int = 0) -> bool:
    if depth > 12:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(_jsonish(v, depth + 1) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str)
                   and _jsonish(v, depth + 1)
                   for k, v in value.items())
    return False


def _decode_b64(value: Any, label: str) -> bytes | dict[str, Any]:
    if not isinstance(value, str) or not value.strip():
        return _err("bad_input",
                    f"{label} must be a non-empty base64 string")
    text = value.strip()
    if text.startswith("data:"):
        _head, sep, text = text.partition(",")
        if not sep:
            return _err("bad_input",
                        f"{label} data URL is malformed")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return _err("bad_input",
                    f"{label} is not valid base64")
    if not data:
        return _err("bad_input", f"{label} decodes to no bytes")
    return data


def _str_list(value: Any, label: str) -> list[str] | dict[str, Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(
            value, (list, tuple)) or any(
            not isinstance(v, str) for v in value):
        return _err("bad_input",
                    f"{label} must be a list of strings, "
                    "never a bare string")
    return list(value)


class _PinnedStore:
    """Pin env + store singleton to this home; restore after.

    The organ's singleton is process-wide and unkeyed: without
    this, a second home/tenant would read and write the first
    home's ledger (sibling laundering).
    """

    def __init__(self, home: Path) -> None:
        self.home = home
        self._prior_env: dict[str, str | None] = {}
        self._prior_store: Any = None
        self._ours: Any = None

    def __enter__(self) -> "_PinnedStore":
        from . import store as store_mod

        for key, val in (("NM_HOME", str(self.home)),
                         ("NM_VISION_STORE",
                          str(_store_file(self.home)))):
            self._prior_env[key] = os.environ.get(key)
            os.environ[key] = val
        self._prior_store = store_mod._default_store
        prior_path = getattr(self._prior_store, "path", None)
        if prior_path is None or Path(prior_path) != _store_file(
                self.home):
            self._ours = store_mod.VisionStore(
                _store_file(self.home))
            store_mod._default_store = self._ours
        return self

    def __exit__(self, *exc: Any) -> None:
        from . import store as store_mod

        if self._ours is not None:
            if store_mod._default_store is self._ours:
                store_mod._default_store = self._prior_store
            self._ours.close()
        for key, val in self._prior_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val


def vision_query(action: Any = "status", *,
                 context: Any = None,
                 **kw: Any) -> dict[str, Any]:
    if not isinstance(action, str) or not action.strip():
        return _err("bad_input",
                    "action must be a non-empty string")
    act = _canon(action)
    if act in _MODEL_ONLY:
        return _err(
            "refused",
            "that vision verb needs a live vision model or "
            "display and is not run or faked on this surface; "
            "native analyze/metadata/ocr are the model-free "
            "surface here")
    if act not in VISION_QUERY_ACTIONS:
        return _err("bad_input", "unknown vision action")
    unknown = sorted(set(kw) - _FIELDS)
    if unknown:
        return _err("bad_input",
                    f"unknown field(s): {', '.join(unknown)}")
    for key in _STR & set(kw):
        if kw[key] is not None and not isinstance(kw[key], str):
            return _err("bad_input", f"{key} must be a string")
    for key in _BOOL & set(kw):
        if kw[key] is not None and not isinstance(kw[key], bool):
            return _err("bad_input", f"{key} must be a boolean")
    for key in _INT & set(kw):
        if kw[key] is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], int)):
            return _err("bad_input", f"{key} must be an integer")
    for key in _NUM & set(kw):
        if kw[key] is not None and (
                isinstance(kw[key], bool)
                or not isinstance(kw[key], (int, float))
                or not math.isfinite(float(kw[key]))):
            return _err("bad_input", f"{key} must be a number")
    backends_in = _str_list(kw.pop("backends", None), "backends")
    if isinstance(backends_in, dict):
        return backends_in
    images_in = _str_list(kw.pop("images_b64", None),
                          "images_b64")
    if isinstance(images_in, dict):
        return images_in
    report_in = kw.pop("report", None)
    if report_in is not None and (
            not isinstance(report_in, dict)
            or not _jsonish(report_in)):
        return _err("bad_input", "report must be a JSON object")
    limit = kw.pop("limit", 20)
    offset = kw.pop("offset", 0)
    limit = 20 if limit is None else limit
    offset = 0 if offset is None else offset
    if limit < 1:
        return _err("bad_input", "limit must be at least 1")
    if offset < 0:
        return _err("bad_input", "offset must be at least 0")
    workers = kw.pop("workers", None)
    if workers is not None and workers < 0:
        return _err("bad_input",
                    "workers must be at least 0 (0 = sized to "
                    "the work)")
    seed = kw.pop("seed", None)
    width = kw.pop("width", None)
    height = kw.pop("height", None)
    for label, val in (("width", width), ("height", height)):
        if val is not None and val < 1:
            return _err("bad_input",
                        f"{label} must be at least 1 "
                        "(0 is not a default)")
    psm = kw.pop("psm", None)
    if psm is not None and psm < 0:
        return _err("bad_input",
                    "psm must be at least 0 (0 is a real mode)")
    latency_ms = kw.pop("latency_ms", None)
    if latency_ms is not None and latency_ms < 0:
        return _err("bad_input", "latency_ms must be at least 0")
    timeout_s = kw.pop("timeout_s", None)
    if timeout_s is not None and timeout_s <= 0:
        return _err("bad_input", "timeout_s must be above 0")
    success = kw.pop("success", None)
    owner = bool(kw.pop("owner", None))
    parallel = kw.pop("parallel", None)
    use_cache = kw.pop("use_cache", None)
    synthetic = bool(kw.pop("synthetic", None))

    def s(key: str) -> str:
        return (kw.pop(key, None) or "").strip()

    text, contains = s("text"), s("contains")
    query_text, name, detail = s("query"), s("name"), s("detail")
    mode = s("mode").lower()
    profile_kind = s("profile_kind").lower()
    backend, kind = s("backend"), s("kind").lower()
    language = s("language") or "eng"
    ocr_text, answer = s("ocr_text"), s("answer")
    image_b64 = kw.pop("image_b64", None)
    image2_b64 = kw.pop("image2_b64", None)
    tenant_id = s("tenant_id")
    owner_id = s("owner_id") or s("actor_id")
    home_in = kw.pop("home", None)

    if act == "command":
        lowered = text.strip()
        for prefix in ("/vision ", "vision "):
            if lowered.lower().startswith(prefix):
                lowered = lowered[len(prefix):].strip()
                break
        verb, _, rest = lowered.partition(" ")
        verb, rest = verb.lower().replace("-", "_"), rest.strip()
        verb = _ALIASES.get(verb, verb)
        if verb in _MODEL_ONLY:
            return _err(
                "refused",
                "that vision verb needs a live vision model "
                "or display and is not run or faked on this "
                "surface")
        simple = {n for n in VISION_QUERY_ACTIONS
                  if n not in ("command", "dispatch",
                               "specialists", "capabilities",
                               "classify", "grounded",
                               "outcome_record", "cache",
                               "hash_distance", "compare",
                               "analyze_many", "backends",
                               "sizing")}
        if verb in simple and not rest:
            act = verb
        elif verb in ("specialists", "capabilities",
                      "backends"):
            act = verb
            if rest:
                contains = rest
        elif verb == "classify" and rest:
            act, ocr_text = verb, rest
        elif verb == "sizing" and rest:
            act, profile_kind = verb, rest.split()[0].lower()
        elif verb == "cache" and rest:
            act, name = verb, rest.split()[0]
        elif not text.strip():
            return _err("bad_input", "command needs text")
        else:
            return _err("bad_input", "not a vision command")
    if act == "dispatch":
        inner = _canon(text)
        if inner in _MODEL_ONLY:
            return _err(
                "refused",
                "that vision verb needs a live vision model "
                "or display and is not run or faked on this "
                "surface")
        if inner not in VISION_QUERY_ACTIONS \
                or inner in ("command", "dispatch"):
            return _err("bad_input",
                        "dispatch needs a vision action in text")
        act = inner

    # Validate everything before any store touch.
    if act in _SCOPED and not (tenant_id and owner_id):
        return _err("bad_input",
                    f"{act} needs tenant_id and owner_id")
    for label, val in (("tenant_id", tenant_id),
                       ("owner_id", owner_id)):
        if val and (len(val) > 256 or any(
                c in val for c in "\x00/\\ \t\r\n")):
            return _err("bad_input", f"{label} is not valid")
    if name and (len(name) > 512
                 or any(ord(c) < 32 for c in name)):
        return _err("bad_input", "name is not valid")
    if profile_kind:
        from .department import PROFILE_KINDS

        if profile_kind not in PROFILE_KINDS:
            return _err("bad_input",
                        "profile_kind must be a known profile")
    if act == "outcome_record" and not (
            name and success is not None):
        return _err("bad_input",
                    "outcome_record needs name and success")
    if act == "classify" and not (ocr_text or text):
        return _err("bad_input", "classify needs ocr_text")
    if act == "grounded" and not (answer and ocr_text):
        return _err("bad_input",
                    "grounded needs answer and ocr_text")
    if act == "fusion_prompt" and not text:
        return _err("bad_input", "fusion_prompt needs text")
    if act == "cache" and name and not _SHA_RE.match(name):
        return _err("bad_input",
                    "cache name must be a sha256 hex digest")
    if act == "hash_distance":
        parts = [p for p in (name, detail) if p]
        if len(parts) != 2 or any(
                not _HEX_RE.match(p) for p in parts):
            return _err("bad_input",
                        "hash_distance needs name and detail "
                        "as hex perceptual hashes")
    if act == "analyze_many" and not images_in \
            and not synthetic:
        return _err("bad_input",
                    "analyze_many needs images_b64 or "
                    "synthetic=true")
    if act == "compare" and not synthetic and not (
            image_b64 and image2_b64):
        return _err("bad_input",
                    "compare needs image_b64 and image2_b64, "
                    "or synthetic=true")
    image_data: bytes | None = None
    image2_data: bytes | None = None
    batch_data: list[bytes] = []
    if image_b64 is not None:
        decoded = _decode_b64(image_b64, "image_b64")
        if isinstance(decoded, dict):
            return decoded
        image_data = decoded
    if image2_b64 is not None:
        decoded = _decode_b64(image2_b64, "image2_b64")
        if isinstance(decoded, dict):
            return decoded
        image2_data = decoded
    for entry in images_in:
        decoded = _decode_b64(entry, "images_b64 entry")
        if isinstance(decoded, dict):
            return decoded
        batch_data.append(decoded)
    if act in _IMAGE_ACTIONS and image_data is None \
            and not synthetic:
        return _err("bad_input",
                    f"{act} needs image_b64 or synthetic=true")

    home = _home(context, home_in)
    if isinstance(home, dict):
        return home
    probe = _probe(home)
    if act in _STORE_TOUCHES and probe["state"] == "symlink":
        return _err("refused",
                    "vision store must not be a symlink")
    if probe["corrupt"] and act in _STORE_TOUCHES \
            and act != "store":
        return _err("unavailable",
                    "the vision store is damaged; refusing "
                    "to read or write over corruption or "
                    "empty/quarantine/overwrite it (store "
                    "names the damage)")
    base = {"ok": True, "department": "vision", "action": act,
            "provenance": "vision organ"}
    from . import department as dept

    def specialists_items() -> list[dict[str, Any]]:
        items = [spec.to_dict() for spec in dept.SPECIALISTS]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["name"].lower()]
        return items

    if act == "actions":
        items = [{"action": a, "write": a in WRITES}
                 for a in VISION_QUERY_ACTIONS]
        return {**base, **_page(items, limit, offset),
                "commands": ["python -m nomorals.vision status",
                             "python -m nomorals.vision "
                             "analyze --synthetic",
                             "vision status"]}
    if act == "help":
        return {**base, "reply": _HELP}
    if act == "specialists":
        return {**base,
                **_page(specialists_items(), limit, offset)}
    if act == "capabilities":
        items = [{"capability": cap}
                 for cap in dept.CAPABILITIES]
        if contains:
            needle = contains.lower()
            items = [i for i in items
                     if needle in i["capability"].lower()]
        return {**base, **_page(items, limit, offset)}
    if act in ("status", "home"):
        return {**base,
                "stats": {"specialists": len(dept.SPECIALISTS),
                          "capabilities": len(dept.CAPABILITIES),
                          "actions": len(VISION_QUERY_ACTIONS),
                          "profiles": len(dept.PROFILE_KINDS),
                          "store_state": probe["state"],
                          "outcomes": probe["outcomes"],
                          "cache_entries":
                              probe["cache_entries"],
                          "verification": "catalog counts "
                                          "only; no store "
                                          "created on catalog "
                                          "reads"},
                "reply": f"Vision: {len(dept.SPECIALISTS)} "
                         f"specialists, "
                         f"{len(dept.CAPABILITIES)} "
                         f"capabilities, store "
                         f"{probe['state']}."}

    def image_bytes() -> bytes:
        if image_data is not None:
            return image_data
        return dept.synthetic_image(
            seed or 0, size=(width or 320, height or 240))

    def empty_store_payload() -> dict[str, Any]:
        return {"store_state": "missing", "outcomes_total": 0,
                "outcomes_success": 0, "outcomes_failure": 0,
                "cache": {"entries": 0, "hits": 0},
                "backends": {}, "per_action": {}}

    try:
        if act == "store":
            return {**base, "store": probe,
                    "reply": f"Vision store: {probe['state']}, "
                             f"{probe['outcomes']} outcome(s), "
                             f"{probe['cache_entries']} "
                             "cached analysis(es)."}
        if act == "sizing":
            return {**base, "sizing": _sanitize(
                        dept.vision_sizing(profile_kind), home),
                    "reply": "Vision sizing: scheduling "
                             "adapts, capability never does."}
        if act == "matrix":
            matrix = dept.capability_matrix()
            items = [{"profile": key, **val} for key, val
                     in matrix["profiles"].items()]
            return {**base, **_page(items, limit, offset),
                    "capability_invariant_holds":
                        matrix["capability_invariant_holds"],
                    "reply": "Capability invariant: "
                             f"{matrix['capability_invariant_holds']} "
                             "across every profile."}
        if act == "native":
            from . import native

            caps = _sanitize(
                native.capabilities(profile_kind), home)
            native_caps = caps.get("native") or {}
            items = [{"stage": key, **(val if isinstance(
                        val, dict) else {"available": val})}
                     for key, val in sorted(
                        native_caps.items())]
            if contains:
                needle = contains.lower()
                items = [i for i in items
                         if needle in i["stage"].lower()]
            return {**base, **_page(items, limit, offset),
                    "native_capabilities": caps,
                    "reply": f"Native eyes: {len(items)} "
                             "stage(s) reported honestly."}
        if act == "synthetic":
            data = dept.synthetic_image(
                seed or 0, size=(width or 320, height or 240))
            from . import native

            meta = native.header_metadata(data)
            return {**base, "synthetic": True,
                    "seed": seed or 0,
                    "metadata": meta,
                    "image_b64": base64.b64encode(
                        data).decode("ascii"),
                    "reply": "Synthetic image manufactured "
                             f"({meta.get('width')}x"
                             f"{meta.get('height')}, seed "
                             f"{seed or 0}); labelled synthetic, "
                             "not a photograph."}
        if act in ("metadata", "exif", "colors", "quality",
                   "hashes", "ocr", "qr", "faces", "layout",
                   "marks", "compare"):
            from . import native

            data = image_bytes()
            label = "synthetic" if image_data is None \
                else "caller-supplied"
            if act == "metadata":
                payload = native.header_metadata(data)
            elif act == "exif":
                payload = native.exif_data(data)
            elif act == "colors":
                payload = native.color_analysis(data)
            elif act == "quality":
                payload = native.quality_metrics(data)
            elif act == "hashes":
                want = kind or "dhash"
                if want not in ("dhash", "ahash"):
                    return _err("bad_input",
                                "kind must be dhash or ahash")
                payload = {"dhash": native.phash(data, "dhash"),
                           "ahash": native.phash(data, "ahash"),
                           "kind": want,
                           "hash": native.phash(data, want)}
            elif act == "ocr":
                payload = native.ocr_text(
                    data, language=language,
                    psm=11 if psm is None else psm)
            elif act == "qr":
                payload = native.read_qr(data)
            elif act == "faces":
                payload = native.detect_faces(
                    data, profile_kind=profile_kind)
            elif act == "layout":
                payload = native.document_layout(
                    data, language=language)
            elif act == "marks":
                payload = native.screen_marks(
                    data, profile_kind=profile_kind)
            else:
                other = image2_data if image2_data is not None \
                    else dept.synthetic_image(
                        (seed or 0) + 1,
                        size=(width or 320, height or 240))
                payload = native.compare_native(data, other)
            return {**base, "source": label,
                    act if act != "compare" else "compare":
                        _sanitize(payload, home),
                    "reply": f"Vision {act} ({label} image): "
                             "native, no model, no network."}
        if act == "hash_distance":
            from . import native

            distance = native.hash_distance(name, detail)
            return {**base, "distance": distance,
                    "verdict": ("near-duplicate" if distance <= 5
                                else "similar"
                                if distance <= 12
                                else "different"),
                    "reply": f"Hash distance {distance}."}
        if act == "classify":
            from .fusion import classify_document_kind

            payload = classify_document_kind(ocr_text or text)
            return {**base, "classification": payload,
                    "reply": f"Document kind: {payload['kind']}."}
        if act == "grounded":
            from .fusion import grounded_claims

            claims = grounded_claims(answer, ocr_text)
            return {**base, **_page(claims, limit, offset),
                    "reply": f"Grounded claims: "
                             f"{sum(1 for c in claims if c.get('grounded'))}"
                             f"/{len(claims)} grounded."}
        if act == "fusion_prompt":
            from .fusion import build_fusion_prompt

            prompt = build_fusion_prompt(report_in or {}, text)
            return {**base, "prompt": prompt,
                    "reply": "Fusion prompt built from native "
                             "facts; no model was called."}
        if act in ("department", "health", "doctor", "qa"):
            checks = [
                {"check": "specialist-coverage",
                 "ok": not dept.specialist_registry(
                     )["unowned_capabilities"],
                 "detail": f"{len(dept.SPECIALISTS)} "
                           "specialists own "
                           f"{len(dept.CAPABILITIES)} "
                           "capabilities"},
                {"check": "capability-invariant",
                 "ok": dept.capability_matrix(
                     )["capability_invariant_holds"],
                 "detail": "identical capability set on "
                           "every profile"},
                {"check": "store",
                 "ok": probe["state"] in ("missing", "ready"),
                 "detail": f"store {probe['state']}"},
            ]
            payload = {"ok": all(c["ok"] for c in checks),
                       "checks": checks,
                       "sizing": _sanitize(
                           dept.vision_sizing(profile_kind),
                           home),
                       "store_state": probe["state"]}
            if act == "department":
                return {**base,
                        **_page(specialists_items(),
                                limit, offset),
                        "department_status": payload,
                        "reply": "Vision department: "
                                 f"{len(dept.SPECIALISTS)} "
                                 "specialists."}
            key = {"health": "health", "doctor": "doctor",
                   "qa": "qa"}[act]
            return {**base, **_page(checks, limit, offset),
                    key: payload, "store_state": probe["state"],
                    "reply": f"Vision {act}: "
                             f"{'ok' if payload['ok'] else 'FAILED'}"
                             f", store {probe['state']} "
                             "(reads create nothing)."}
        if act in ("metrics", "learning", "failures", "cache",
                   "backends"):
            if probe["state"] == "missing":
                if act == "cache" and name:
                    return _err("not_found",
                                "no such cached analysis")
                payload = empty_store_payload()
                if act == "failures":
                    return {**base, **_page([], limit, offset),
                            "store_state": "missing",
                            "reply": "Failures: store missing, "
                                     "nothing recorded yet."}
                if act == "backends":
                    items = [{"backend": b} for b in backends_in]
                    return {**base,
                            **_page(items, limit, offset),
                            "adapted_order": list(backends_in),
                            "store_state": "missing",
                            "reply": "Backends: store missing; "
                                     "declared order kept, "
                                     "nothing removed."}
                if act == "cache":
                    return {**base, **_page([], limit, offset),
                            "store_state": "missing",
                            "reply": "Analysis cache: store "
                                     "missing, empty."}
                return {**base, act: payload,
                        "store_state": "missing",
                        "reply": f"Vision {act}: store missing, "
                                 "empty (reads create "
                                 "nothing)."}
            from .store import VisionStore

            store = VisionStore(_store_file(home))
            try:
                if act == "metrics":
                    return {**base, "metrics": _sanitize(
                                store.metrics(), home),
                            "store_state": "ready",
                            "reply": "Vision metrics from the "
                                     "durable ledger."}
                if act == "learning":
                    with _PinnedStore(home):
                        from .learning import (
                            vision_learning_stats)

                        payload = vision_learning_stats()
                    return {**base, "learning": _sanitize(
                                payload, home),
                            "store_state": "ready",
                            "reply": "Vision learning: success "
                                     "AND failure, true "
                                     "labels."}
                if act == "failures":
                    rows = store.failure_digest(
                        limit=limit + offset)
                    return {**base, **_page(
                                _sanitize(rows, home),
                                limit, offset),
                            "store_state": "ready",
                            "reply": f"Failures: {len(rows)} "
                                     "group(s)."}
                if act == "backends":
                    scores = store.backend_scores()
                    items = [{"backend": key, **val}
                             for key, val in sorted(
                                scores.items())]
                    if contains:
                        needle = contains.lower()
                        items = [i for i in items
                                 if needle
                                 in i["backend"].lower()]
                    adapted = list(backends_in)
                    if backends_in:
                        with _PinnedStore(home):
                            from .learning import (
                                adapt_backend_order)

                            adapted = adapt_backend_order(
                                backends_in)
                    return {**base,
                            **_page(items, limit, offset),
                            "adapted_order": adapted,
                            "store_state": "ready",
                            "reply": "Backend scores: "
                                     "adaptation reorders, "
                                     "never removes."}
                # cache
                if name:
                    conn = sqlite3.connect(
                        f"file:{_store_file(home)}?mode=ro",
                        uri=True)
                    try:
                        row = conn.execute(
                            "SELECT report_json, hits FROM "
                            "analysis_cache WHERE sha256=?",
                            (name.lower(),)).fetchone()
                    finally:
                        conn.close()
                    if row is None:
                        return _err("not_found",
                                    "no such cached analysis")
                    try:
                        report = json.loads(row[0])
                    except ValueError:
                        return _err(
                            "unavailable",
                            "that cached analysis is damaged; "
                            "refusing to read over corruption")
                    return {**base, "sha256": name.lower(),
                            "hits": int(row[1]),
                            "report": _sanitize(report, home),
                            "store_state": "ready",
                            "reply": "Cached analysis found "
                                     "(read-only; hit count "
                                     "unchanged)."}
                conn = sqlite3.connect(
                    f"file:{_store_file(home)}?mode=ro",
                    uri=True)
                try:
                    rows = conn.execute(
                        "SELECT sha256, hits FROM "
                        "analysis_cache ORDER BY created_ts"
                    ).fetchall()
                finally:
                    conn.close()
                items = [{"sha256": r[0], "hits": int(r[1])}
                         for r in rows]
                if contains:
                    needle = contains.lower()
                    items = [i for i in items
                             if needle in i["sha256"].lower()]
                return {**base, **_page(items, limit, offset),
                        "store_state": "ready",
                        "reply": f"Analysis cache: "
                                 f"{len(items)} entr(ies)."}
            finally:
                store.close()
        if act == "analyze":
            data = image_bytes()
            with _PinnedStore(home):
                with dept.VisionPipeline(
                        workers=workers or None,
                        profile_kind=profile_kind,
                        stage_timeout_s=timeout_s or 120.0
                        ) as pipe:
                    report = pipe.analyze_one(
                        data, profile_kind=profile_kind,
                        use_cache=True if use_cache is None
                        else use_cache,
                        parallel=True if parallel is None
                        else parallel)
            return {**base,
                    "source": "synthetic"
                    if image_data is None else "caller-supplied",
                    "report": _sanitize(report, home),
                    "cached": bool(report.get("cached")),
                    "reply": "Native analysis complete "
                             f"({'cache hit' if report.get('cached') else 'computed'}"
                             "); no model, no network."}
        if act == "analyze_many":
            batch = batch_data or [
                dept.synthetic_image(
                    (seed or 0) + i,
                    size=(width or 320, height or 240))
                for i in range(4)]
            with _PinnedStore(home):
                with dept.VisionPipeline(
                        workers=workers or None,
                        profile_kind=profile_kind,
                        stage_timeout_s=timeout_s or 120.0
                        ) as pipe:
                    results = pipe.analyze_many(
                        batch, owner=owner,
                        profile_kind=profile_kind,
                        timeout_s=timeout_s)
            items = [_sanitize(r, home) for r in results]
            return {**base, **_page(items, limit, offset),
                    "source": "synthetic" if not batch_data
                    else "caller-supplied",
                    "reply": f"Analyzed {len(items)} image(s) "
                             "on parallel lanes; one bad "
                             "image never sinks the batch."}
        if act == "outcome_record":
            with _PinnedStore(home):
                from .learning import record_vision_outcome

                outcome = record_vision_outcome(
                    name, success, detail=detail,
                    latency_ms=latency_ms, backend=backend)
            return {**base, "recorded": True,
                    "outcome": _sanitize(outcome, home),
                    "reply": "Outcome recorded under its true "
                             "label."}
        if act == "proof":
            with _PinnedStore(home):
                payload = dept.self_test()
            return {**base, "proof": _sanitize(payload, home),
                    "reply": "Vision standalone proof: "
                             f"{'ok' if payload.get('ok') else 'FAILED'}"
                             " (synthetic images; proof of "
                             "the organ, not of a live "
                             "camera/model)."}
    except OSError:
        return _err("unavailable", "vision store is unwritable")
    except ValueError:
        return _err("bad_input",
                    "vision organ refused the input")
    except Exception as exc:  # noqa: BLE001 — named below
        if type(exc).__name__ == "BadImage":
            return _err("bad_input",
                        "image bytes are not a decodable image")
        if type(exc).__name__ == "NativeUnavailable":
            return _err("unavailable",
                        "a native vision backend is unavailable "
                        "on this machine")
        return _err("upstream",
                    f"vision organ failed "
                    f"({type(exc).__name__})")
    return _err("bad_input", "unknown vision action")


def format_vision_query(out: dict[str, Any]) -> str:
    if not out.get("ok"):
        return f"Vision: {out.get('error', 'failed')}"
    if out.get("reply"):
        return str(out["reply"])
    act = out.get("action", "status")
    if "items" in out:
        lines = [f"Vision {act}: {out['total']} item(s)"]
        for item in out["items"]:
            if isinstance(item, dict):
                label = (item.get("name")
                         or item.get("capability")
                         or item.get("action")
                         or item.get("stage")
                         or item.get("backend")
                         or item.get("profile")
                         or item.get("check")
                         or item.get("sha256") or "item")
                lines.append(f"- {label}")
            else:
                lines.append(f"- {item}")
        if out.get("has_more"):
            lines.append("More available — page with "
                         "limit/offset.")
        return "\n".join(lines)
    if "stats" in out and act in ("status", "home"):
        stats = out["stats"]
        return (f"Vision: {stats['specialists']} specialists, "
                f"{stats['capabilities']} capabilities, store "
                f"{stats['store_state']}")
    return f"Vision {act}: ok"


__all__ = ["VISION_QUERY_ACTIONS", "GET_READS", "READS",
           "WRITES", "vision_is_write", "vision_query",
           "format_vision_query"]
