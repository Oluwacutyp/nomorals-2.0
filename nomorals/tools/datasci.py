"""Brain tool ``datasci`` — Devon's handle on the data-science workspace.

One tool, action-dispatched, over :mod:`nomorals.datasci` (the organ
owns loading, querying, quality reporting and charting; this module
is only the surface, the way ``tools/triage.py`` is the surface over
:mod:`nomorals.triage`).

``action=load`` loads a file as a named dataset (``path=``,
``name=`` defaults to the file stem, ``overwrite=``); ``action=list``
lists loaded datasets; ``action=describe`` is the full summary +
quality report (``name=``); ``action=head`` / ``action=tail`` /
``action=sample`` show rows (``name=``, ``n=``); ``action=counts``
is value counts (``name=``, ``column=``, ``n=`` — 0 = every value);
``action=query`` runs a pandas filter (``name=``, ``expr=``,
``as_name=`` to save the result); ``action=sql`` runs read-only SQL
(``name=``, ``statement=``, ``as_name=``); ``action=aggregate``
groups (``name=``, ``by=``, ``agg=`` as ``col:func,...`` or a single
func, ``as_name=``); ``action=merge`` joins two datasets
(``left=``, ``right=``, ``on=``, ``how=``, ``as_name=`` — required);
``action=clean`` drops dupes / NAs / coerces types (``name=``,
``drop_duplicates=``, ``drop_na=``, ``coerce=`` as ``col:kind,...``,
``as_name=``); ``action=validate`` is the data-quality report
(``name=``); ``action=compare`` diffs two datasets (``a=``, ``b=``);
``action=export`` writes a dataset out (``name=``, ``path=``,
``format=``); ``action=plot`` renders a chart (``name=``,
``kind=``, ``x=``, ``y=``, ``title=``, ``theme=``, ``bins=``,
``top_n=``, ``trend=``) and stores it as an artifact she can send,
plus a file copy under the workspace charts dir; ``action=drop`` /
``action=rename`` manage datasets (``name=`` / ``old=``,
``new=``); ``action=status`` reports the backends honestly —
pandas / matplotlib / numpy / scipy / pyarrow / openpyxl present or
missing, each with its named fix, plus the workspace and its
datasets.

Limits: bare query/sql/aggregate rows are bounded by
``NM_DATASCI_QUERY_ROWS`` (0 = unlimited, the default) and chart /
count categories by ``NM_DATASCI_TOP_N`` (0 = unlimited); both are
also ``datasci.query_rows`` / ``datasci.top_n`` in Settings. A saved
result (``as_name``) is always the full result.

``tools/datatools.py`` is NOT this organ — it is the codews textfmt
family (format/validate/convert text). This tool is the pandas
workspace.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from ..datasci import (
    PLOT_KINDS,
    THEMES,
    DataSciError,
    DataWorkspace,
    query_rows_limit,
    top_n_limit,
)

_log = get_logger(__name__)

__all__ = ["DATASCI_QUERY_ACTIONS", "datasci_query",
           "format_datasci_query", "register", "status",
           "workspace_root"]


def workspace_root(context: Any) -> Path:
    """The datasci workspace dir — the same dir the ``nm datasci``
    CLI uses (``<workspace_dir>/datasci``)."""
    settings = getattr(context, "settings", None)
    root = getattr(settings, "workspace_dir", None) if settings else None
    base = Path(root) if root else Path.cwd() / "workspace"
    return base / "datasci"


def _workspace(context: Any) -> DataWorkspace:
    return DataWorkspace(workspace_root(context))


def _artifact_store(context: Any) -> Any:
    """ArtifactStore over the context db, or None when no db is
    attached — the same construction runtime_system._artifact_store
    uses (context db + a ``blobs`` dir beside the db file)."""
    from ..storage.artifacts import ArtifactStore
    from ..storage.blob import BlobStore

    db = getattr(context, "db", None)
    if db is None:
        return None
    db_path = getattr(db, "path", None)
    blob_dir = (Path(db_path).parent / "blobs" if db_path
                else Path("data/blobs"))
    return ArtifactStore(db, BlobStore(db, blob_dir))


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "error": message}


def _settings(context: Any) -> Any:
    return getattr(context, "settings", None)


def _int_arg(value: Any, name: str, default: int) -> int:
    if value is None or str(value).strip() == "":
        return default
    try:
        return int(str(value).strip())
    except ValueError:
        raise ToolError(f"bad {name} {value!r}") from None


def _bool_arg(value: Any, default: bool = False) -> bool:
    if value is None or str(value).strip() == "":
        return default
    word = str(value).strip().lower()
    if word in {"1", "true", "yes", "on"}:
        return True
    if word in {"0", "false", "no", "off"}:
        return False
    raise ToolError(f"bad boolean {value!r} — use true/false")


def _rows_out(frame: Any, settings: Any) -> dict[str, Any]:
    """A bare (unsaved) frame as rows, bounded by the query-rows
    limit — 0 = unlimited. Always reports the total so a bounded
    reply can never pass as the whole result."""
    from ..datasci.workspace import _frame_records

    total = int(frame.shape[0])
    limit = query_rows_limit(settings)
    view = frame if limit <= 0 else frame.head(limit)
    return {
        "rows_total": total,
        "rows_returned": int(view.shape[0]),
        "truncated": limit > 0 and total > limit,
        "rows": _frame_records(view),
    }


def _backend(name: str, import_name: str | None = None) -> dict[str, Any]:
    """One backend, probed honestly: present + version, or missing
    with the named fix. Never a guess."""
    import importlib

    try:
        mod = importlib.import_module(import_name or name)
    except ImportError:
        return {
            "present": False,
            "version": None,
            "fix": f"pip install {import_name or name}",
        }
    return {
        "present": True,
        "version": str(getattr(mod, "__version__", "?")),
        "fix": None,
    }


def status(context: Any) -> dict[str, Any]:
    """Backend + workspace status, honest about what's missing."""
    ws = _workspace(context)
    backends = {
        "pandas": _backend("pandas"),
        "numpy": _backend("numpy"),
        "matplotlib": _backend("matplotlib"),
        "scipy": _backend("scipy"),
        "pyarrow": _backend("pyarrow"),
        "openpyxl": _backend("openpyxl"),
    }
    datasets: list[dict[str, Any]] = []
    try:
        datasets = ws.list_datasets()
    except Exception as exc:  # noqa: BLE001 - status never raises
        _log.debug("datasci status list failed", exc_info=True)
        return {
            "ok": False,
            "error": f"workspace unreadable: {exc}",
            "backends": backends,
            "workspace_root": str(workspace_root(context)),
        }
    return {
        "ok": True,
        "backends": backends,
        "ready": bool(backends["pandas"]["present"]),
        "plot_ready": bool(backends["matplotlib"]["present"]),
        "workspace_root": str(workspace_root(context)),
        "datasets": datasets,
        "dataset_count": len(datasets),
        "limits": {
            "query_rows": query_rows_limit(_settings(context)),
            "top_n": top_n_limit(_settings(context)),
            "query_rows_env": "NM_DATASCI_QUERY_ROWS (0 = unlimited)",
            "top_n_env": "NM_DATASCI_TOP_N (0 = unlimited)",
        },
    }


def _plot(context: Any, ws: DataWorkspace, *, name: str, kind: str,
          x: str = "", y: str = "", title: str = "", theme: str = "light",
          bins: str = "", top_n: str = "", trend: str = "") -> dict[str, Any]:
    if kind not in PLOT_KINDS:
        return _err(f"unknown plot kind {kind!r}; kinds: {PLOT_KINDS}")
    if theme not in THEMES:
        return _err(f"unknown theme {theme!r}; themes: {tuple(THEMES)}")
    bins_i = _int_arg(bins, "bins", 30)
    if bins_i < 1:
        return _err("plot bins must be >= 1")
    top_i = (_int_arg(top_n, "top_n", top_n_limit(_settings(context)))
             if str(top_n or "").strip() else None)
    if top_i is not None and top_i < 0:
        return _err("plot top_n must be >= 0 (0 = every category)")
    try:
        ds = ws.get(name)
        png = ws.plot(
            name, kind, x=x, y=y, title=title or f"{name}: {kind}",
            theme=theme, bins=bins_i, top_n=top_i,
            trend=_bool_arg(trend))
    except DataSciError as exc:
        return _err(str(exc))
    # A file copy she can send directly, next to the datasets.
    charts_dir = workspace_root(context) / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    chart_path = charts_dir / f"{name}-{kind}-{stamp}.png"
    chart_path.write_bytes(png)
    out: dict[str, Any] = {
        "ok": True,
        "name": name,
        "kind": kind,
        "x": x,
        "y": y,
        "theme": theme,
        "bytes": len(png),
        "path": str(chart_path),
        "sha256": ds.sha256,
        "source": ds.source,
    }
    store = _artifact_store(context)
    if store is not None:
        try:
            art = store.put(
                png, type="chart", mime="image/png", creator="datasci",
                metadata={"dataset": name, "kind": kind, "x": x, "y": y},
                provenance={"dataset": ds.name, "source": ds.source,
                            "sha256": ds.sha256, "kind": kind,
                            "x": x, "y": y})
            out["artifact_id"] = art.id
            out["artifact_uri"] = f"artifact://{art.id}"
        except Exception as exc:  # noqa: BLE001 - the file copy stands
            _log.warning("datasci plot artifact store failed: %s", exc)
            out["artifact_error"] = str(exc)
    else:
        out["artifact_note"] = ("no db attached, so no artifact was "
                                "registered — the file copy at path is "
                                "the chart to send.")
    return out


def _agg_map(raw: str) -> dict[str, str] | str:
    """``agg`` as ``col:func,col:func`` or a single func name."""
    raw = (raw or "").strip()
    if not raw:
        raise ToolError("aggregate needs agg= (col:func,... or one func)")
    if ":" not in raw and "," not in raw:
        return raw
    out: dict[str, str] = {}
    for part in raw.split(","):
        if ":" not in part:
            raise ToolError(f"bad agg part {part!r} — use col:func")
        col, _, func = part.partition(":")
        out[col.strip()] = func.strip()
    return out


def _coerce_map(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ToolError(f"bad coerce part {part!r} — use col:kind")
        col, _, kind = part.partition(":")
        out[col.strip()] = kind.strip()
    return out


def dispatch(context: Any, *, action: str = "", **kw: Any) -> dict[str, Any]:
    """The action dispatch — one function so the chat handler and the
    CLI can drive the same verbs without re-implementing them."""
    ws = _workspace(context)
    settings = _settings(context)
    act = (action or "").strip().lower() or "list"
    try:
        if act == "status":
            return status(context)
        if act == "list":
            return {"ok": True, "datasets": ws.list_datasets()}
        if act == "load":
            path = str(kw.get("path") or "").strip()
            if not path:
                return _err("load needs path= (a CSV/JSON/JSONL/TSV/Excel file)")
            name = str(kw.get("name") or "").strip() or Path(path).stem
            ds = ws.load(name, path,
                         overwrite=_bool_arg(kw.get("overwrite")))
            return {"ok": True, "dataset": ds.provenance()}
        if act == "describe":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("describe needs name=")
            return {"ok": True, "describe": ws.describe(name)}
        if act == "head":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("head needs name=")
            n = _int_arg(kw.get("n"), "n", 5)
            if n < 0:
                return _err("head n must be >= 0")
            return {"ok": True, "name": name,
                    "rows": ws.head(name, n)}
        if act == "tail":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("tail needs name=")
            n = _int_arg(kw.get("n"), "n", 5)
            if n < 0:
                return _err("tail n must be >= 0")
            return {"ok": True, "name": name,
                    "rows": ws.tail(name, n)}
        if act == "sample":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("sample needs name=")
            n = _int_arg(kw.get("n"), "n", 5)
            if n < 0:
                return _err("sample n must be >= 0")
            seed = kw.get("seed")
            seed_i = _int_arg(seed, "seed", 0) if str(seed or "").strip() else None
            return {"ok": True, "name": name,
                    "rows": ws.sample(name, n, seed=seed_i)}
        if act == "counts":
            name = str(kw.get("name") or "").strip()
            column = str(kw.get("column") or "").strip()
            if not name or not column:
                return _err("counts needs name= and column=")
            n = _int_arg(kw.get("n"), "n", 0)
            if n < 0:
                return _err("counts n must be >= 0 (0 = every value)")
            return {"ok": True, "name": name, "column": column,
                    "values": ws.value_counts(
                        name, column,
                        n=None if n == 0 and not str(kw.get("n") or "").strip()
                        else n)}
        if act == "query":
            name = str(kw.get("name") or "").strip()
            expr = str(kw.get("expr") or "").strip()
            if not name or not expr:
                return _err("query needs name= and expr= (a pandas query)")
            as_name = str(kw.get("as_name") or "").strip() or None
            out = ws.query(name, expr, as_name=as_name)
            if as_name:
                return {"ok": True, "saved_as": as_name,
                        "dataset": out.provenance()}
            result = {"ok": True, "name": name, "expr": expr}
            result.update(_rows_out(out, settings))
            return result
        if act == "sql":
            name = str(kw.get("name") or "").strip()
            statement = str(kw.get("statement") or "").strip()
            if not name or not statement:
                return _err("sql needs name= and statement= (read-only SELECT/WITH)")
            as_name = str(kw.get("as_name") or "").strip() or None
            out = ws.sql(name, statement, as_name=as_name)
            if as_name:
                return {"ok": True, "saved_as": as_name,
                        "dataset": out.provenance()}
            result = {"ok": True, "name": name, "statement": statement}
            result.update(_rows_out(out, settings))
            return result
        if act == "aggregate":
            name = str(kw.get("name") or "").strip()
            by = str(kw.get("by") or "").strip()
            if not name or not by:
                return _err("aggregate needs name= and by= (group column(s))")
            by_cols = [c.strip() for c in by.split(",") if c.strip()]
            agg = _agg_map(str(kw.get("agg") or ""))
            as_name = str(kw.get("as_name") or "").strip() or None
            out = ws.aggregate(name, by_cols, agg, as_name=as_name)
            if as_name:
                return {"ok": True, "saved_as": as_name,
                        "dataset": out.provenance()}
            result = {"ok": True, "name": name, "by": by_cols, "agg": agg}
            result.update(_rows_out(out, settings))
            return result
        if act == "merge":
            left = str(kw.get("left") or "").strip()
            right = str(kw.get("right") or "").strip()
            on = str(kw.get("on") or "").strip()
            as_name = str(kw.get("as_name") or "").strip()
            if not left or not right or not on or not as_name:
                return _err("merge needs left=, right=, on= and as_name=")
            on_cols = [c.strip() for c in on.split(",") if c.strip()]
            how = str(kw.get("how") or "inner").strip()
            ds = ws.merge(left, right, on=on_cols, how=how, as_name=as_name)
            return {"ok": True, "saved_as": as_name,
                    "dataset": ds.provenance()}
        if act == "clean":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("clean needs name=")
            as_name = str(kw.get("as_name") or "").strip() or None
            out = ws.clean(
                name,
                drop_duplicates=_bool_arg(kw.get("drop_duplicates")),
                drop_na=str(kw.get("drop_na") or "none").strip(),
                coerce=_coerce_map(str(kw.get("coerce") or "")),
                as_name=as_name)
            if as_name:
                return {"ok": True, "saved_as": as_name,
                        "dataset": out.provenance()}
            result = {"ok": True, "name": name}
            result.update(_rows_out(out, settings))
            return result
        if act == "validate":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("validate needs name=")
            return {"ok": True, "validate": ws.validate(name)}
        if act == "compare":
            a = str(kw.get("a") or "").strip()
            b = str(kw.get("b") or "").strip()
            if not a or not b:
                return _err("compare needs a= and b=")
            return {"ok": True, "compare": ws.compare(a, b)}
        if act == "export":
            name = str(kw.get("name") or "").strip()
            path = str(kw.get("path") or "").strip()
            if not name or not path:
                return _err("export needs name= and path=")
            fmt = str(kw.get("format") or "").strip() or None
            out_path = ws.export(name, path, format=fmt)
            return {"ok": True, "name": name, "path": str(out_path)}
        if act == "plot":
            name = str(kw.get("name") or "").strip()
            kind = str(kw.get("kind") or "").strip()
            if not name or not kind:
                return _err("plot needs name= and kind= "
                            f"(one of {PLOT_KINDS})")
            return _plot(
                context, ws, name=name, kind=kind,
                x=str(kw.get("x") or ""), y=str(kw.get("y") or ""),
                title=str(kw.get("title") or ""),
                theme=str(kw.get("theme") or "light"),
                bins=str(kw.get("bins") or ""),
                top_n=str(kw.get("top_n") or ""),
                trend=str(kw.get("trend") or ""))
        if act == "drop":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("drop needs name=")
            ws.drop(name)
            return {"ok": True, "dropped": name}
        if act == "rename":
            old = str(kw.get("old") or kw.get("name") or "").strip()
            new = str(kw.get("new") or "").strip()
            if not old or not new:
                return _err("rename needs old= and new=")
            ds = ws.rename(old, new)
            return {"ok": True, "renamed": {"old": old, "new": new},
                    "dataset": ds.provenance()}
        return _err(f"unknown datasci action {act!r} — actions: load, "
                    "list, describe, head, tail, sample, counts, query, "
                    "sql, aggregate, merge, clean, validate, compare, "
                    "export, plot, drop, rename, status")
    except DataSciError as exc:
        return _err(str(exc))
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - brain tools answer, never raise
        _log.warning("datasci %s failed: %s", act, exc)
        return _err(f"datasci {act} failed: {exc}")


def register(registry: Any) -> None:
    """Attach the ``datasci`` tool."""
    context = registry.context

    @registry.register(
        "datasci",
        description=(
            "Devon's data-science workspace: load a CSV/JSON/JSONL/TSV/"
            "Excel file as a named dataset and analyse it with pandas — "
            "describe, query, SQL, aggregate, merge, clean, validate, "
            "compare, export, and matplotlib charts returned as "
            "artifacts she can send. action=load (path=, name=, "
            "overwrite=); action=list; action=describe (name=); "
            "action=head/tail/sample (name=, n=); action=counts "
            "(name=, column=, n=, 0 = every value); action=query "
            "(name=, expr= a pandas query, as_name= to save); "
            "action=sql (name=, statement= read-only SELECT/WITH, "
            "as_name=); action=aggregate (name=, by=, agg= col:func,... "
            "or one func, as_name=); action=merge (left=, right=, on=, "
            "how=, as_name= required); action=clean (name=, "
            "drop_duplicates=, drop_na= none|any|all, coerce= "
            "col:kind,..., as_name=); action=validate (name=); "
            "action=compare (a=, b=); action=export (name=, path=, "
            "format=); action=plot (name=, kind= line|bar|barh|scatter|"
            "hist|kde|box|violin|heatmap|area|pie, x=, y=, title=, "
            "theme= light|dark|ninja|minimal, bins=, top_n=, trend=) — "
            "returns artifact_id + file path; action=drop (name=); "
            "action=rename (old=, new=); action=status reports the "
            "backends honestly (pandas/matplotlib/numpy/scipy/pyarrow/"
            "openpyxl present or missing, each with its named fix). "
            "Bare query/sql/aggregate rows are bounded by "
            "NM_DATASCI_QUERY_ROWS (0 = unlimited); chart categories "
            "by NM_DATASCI_TOP_N (0 = unlimited)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — load|list|describe|head|tail|sample|counts|query|sql|aggregate|merge|clean|validate|compare|export|plot|drop|rename|status",
            "name": "str — dataset name",
            "path": "str — file path (load) or export destination (export)",
            "expr": "str — pandas query expression",
            "statement": "str — read-only SQL (SELECT/WITH) over table 'dataset'",
            "kind": "str — plot kind",
            "x": "str — plot x column",
            "y": "str — plot y column",
        },
    )
    def datasci_tool(action: Any = "", name: Any = None, path: Any = None,
            expr: Any = None, statement: Any = None, kind: Any = None, x: Any = None,
            y: Any = None) -> dict[str, Any]:
        _kw = {k: v for k, v in {"name": name, "path": path, "expr": expr, "statement": statement, "kind": kind, "x": x, "y": y}.items() if v is not None}
        return dispatch(context, action=action, **_kw)


# ── Wave 174: composed parity query ───────────────────────────────
# One query surface over the same datasci organ the brain tool
# drives (dispatch exactly — no second workspace/parser/plotter).
# Catalogue/status/home touch nothing (no workspace dir created);
# row lists page; writes are POST-only at the endpoint. Nothing
# here imposes a moral or artificial limit: row/top-n caps stay
# the organ's owner settings, 0 = unlimited.

DATASCI_QUERY_ACTIONS = (
    "status", "home", "actions", "formats", "plot_kinds", "themes",
    "backends", "list", "describe", "head", "tail", "sample",
    "counts", "validate", "compare", "load", "query", "sql",
    "aggregate", "merge", "clean", "export", "plot", "drop",
    "rename",
)
_DSQ_READS = DATASCI_QUERY_ACTIONS[:15]
_DSQ_POST_ONLY = tuple(a for a in DATASCI_QUERY_ACTIONS
                       if a not in _DSQ_READS)
_DSQ_PROVENANCE = ("local datasci organ (nomorals.datasci "
                   "DataWorkspace over pandas, matplotlib charts; "
                   "datasets persist under the workspace datasci "
                   "dir, provenance sha256/source on every dataset)")
_DSQ_HOW = ("inner", "left", "right", "outer", "cross")
_DSQ_DROP_NA = ("none", "any", "all")
_DSQ_FORMATS = ("csv", "json", "jsonl", "tsv", "xlsx", "xls")
_DSQ_EXPORT = ("csv", "json", "jsonl", "xlsx")
_DSQ_BACKENDS = ("pandas", "numpy", "matplotlib", "scipy",
                 "pyarrow", "openpyxl")


def _dsq_err(message, *, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": message,
            "error_kind": kind, "provenance": _DSQ_PROVENANCE}


def _dsq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows),
                  "limit": limit, "offset": offset}


def _dsq_catalogue():
    detail = {
        "status": "backends + datasets, nothing created",
        "home": "same as status, plain-words entry",
        "actions": "paged action catalogue",
        "formats": "paged load/export formats",
        "plot_kinds": "paged chart kinds",
        "themes": "paged chart themes",
        "backends": "paged backend probe, fix named if missing",
        "list": "paged loaded datasets with provenance",
        "describe": "summary + quality report (name)",
        "head": "first rows paged (name)",
        "tail": "last rows paged (name)",
        "sample": "seeded sample rows paged (name, seed)",
        "counts": "value counts paged (name, column)",
        "validate": "data-quality report (name)",
        "compare": "diff two datasets (a, b)",
        "load": "load a file as a dataset (path, name) write",
        "query": "pandas filter (name, expr, as_name) write",
        "sql": "read-only SQL (name, statement, as_name) write",
        "aggregate": "group by (name, by, agg, as_name) write",
        "merge": "join datasets (left, right, on, as_name) write",
        "clean": "dedupe/drop-na/coerce (name, as_name) write",
        "export": "write dataset out (name, path, format) write",
        "plot": "render chart PNG (name, kind, x, y) write",
        "drop": "drop a dataset (name) write",
        "rename": "rename a dataset (old, new) write",
    }
    return [{"name": n, "detail": detail[n],
             "write": n in _DSQ_POST_ONLY}
            for n in DATASCI_QUERY_ACTIONS]


def _dsq_classify(message):
    low = message.lower()
    if "no dataset" in low or "not a file" in low:
        return "not_found"
    if "already loaded" in low:
        return "refused"
    if "is required" in low or "pip install" in low:
        return "unavailable"
    if low.startswith("datasci ") and " failed:" in low:
        return "upstream"
    return "bad_input"


def datasci_query(action="status", *, context=None, name="",
                  path="", expr="", statement="", column="",
                  as_name="", by="", agg="", left="", right="",
                  on="", how="inner", a="", b="", old="", new="",
                  kind="", x="", y="", title="", theme="light",
                  format="", coerce="", drop_na="none", n=None,
                  seed=0, bins=30, top_n=None, overwrite=False,
                  drop_duplicates=False, trend=False,
                  limit=20, offset=0):
    """Composed datasci surface; validation before touch."""
    if not isinstance(action, str):
        return _dsq_err("action must be a string")
    action = (action or "status").strip().lower()
    if action not in DATASCI_QUERY_ACTIONS:
        return _dsq_err(
            f"unknown datasci action {action!r} — one of "
            f"{', '.join(DATASCI_QUERY_ACTIONS)}", action=action)
    for nm, val in (("limit", limit), ("offset", offset),
                    ("seed", seed), ("bins", bins)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _dsq_err(f"{nm} must be an integer",
                            action=action)
    if limit < 1:
        return _dsq_err("limit must be >= 1", action=action)
    if offset < 0:
        return _dsq_err("offset must be >= 0", action=action)
    if bins < 1:
        return _dsq_err("bins must be >= 1", action=action)
    if n is not None and (isinstance(n, bool)
                          or not isinstance(n, int) or n < 0):
        return _dsq_err("n must be an integer >= 0", action=action)
    if top_n is not None and (isinstance(top_n, bool)
                              or not isinstance(top_n, int)
                              or top_n < 0):
        return _dsq_err("top_n must be an integer >= 0 "
                        "(0 = every category)", action=action)
    for nm, val in (("overwrite", overwrite),
                    ("drop_duplicates", drop_duplicates),
                    ("trend", trend)):
        if not isinstance(val, bool):
            return _dsq_err(f"{nm} must be a boolean",
                            action=action)
    text = {}
    for nm, val in (("name", name), ("path", path), ("expr", expr),
                    ("statement", statement), ("column", column),
                    ("as_name", as_name), ("by", by), ("agg", agg),
                    ("left", left), ("right", right), ("on", on),
                    ("how", how), ("a", a), ("b", b), ("old", old),
                    ("new", new), ("kind", kind), ("x", x),
                    ("y", y), ("title", title), ("theme", theme),
                    ("format", format), ("coerce", coerce),
                    ("drop_na", drop_na)):
        if val is not None and not isinstance(val, str):
            return _dsq_err(f"{nm} must be a string",
                            action=action)
        text[nm] = (val or "").strip()
    how = (text["how"] or "inner").lower()
    drop_na_v = (text["drop_na"] or "none").lower()
    theme_v = (text["theme"] or "light").lower()
    kind_v = text["kind"].lower()
    fmt_v = text["format"].lower()
    # Per-action required fields + enums, before any workspace touch.
    need = {
        "describe": ("name",), "head": ("name",), "tail": ("name",),
        "sample": ("name",), "validate": ("name",),
        "drop": ("name",), "counts": ("name", "column"),
        "compare": ("a", "b"), "load": ("path",),
        "query": ("name", "expr"), "sql": ("name", "statement"),
        "aggregate": ("name", "by", "agg"),
        "merge": ("left", "right", "on", "as_name"),
        "clean": ("name",), "export": ("name", "path"),
        "plot": ("name", "kind"), "rename": ("old", "new"),
    }.get(action, ())
    if action == "rename" and not text["old"] and text["name"]:
        text["old"] = text["name"]
        need = ("new",)
    for field in need:
        if not text[field]:
            return _dsq_err(f"{action} needs {field}=",
                            action=action)
    if action == "merge" and how not in _DSQ_HOW:
        return _dsq_err(f"unknown join type {how!r} — one of "
                        f"{', '.join(_DSQ_HOW)}", action=action)
    if action == "clean" and drop_na_v not in _DSQ_DROP_NA:
        return _dsq_err(f"bad drop_na mode {drop_na_v!r} — one of "
                        f"{', '.join(_DSQ_DROP_NA)}", action=action)
    if action == "plot" and kind_v not in PLOT_KINDS:
        return _dsq_err(f"unknown plot kind {kind_v!r}; kinds: "
                        f"{', '.join(PLOT_KINDS)}", action=action)
    if action == "plot" and theme_v not in THEMES:
        return _dsq_err(f"unknown theme {theme_v!r}; themes: "
                        f"{', '.join(THEMES)}", action=action)
    if action == "load":
        suffix = Path(text["path"]).suffix.lower().lstrip(".")
        if suffix not in _DSQ_FORMATS:
            return _dsq_err(
                f"unsupported load format {suffix!r}; supported: "
                f"{', '.join(_DSQ_FORMATS)}", action=action)
    if action == "export" and fmt_v and fmt_v not in _DSQ_EXPORT:
        return _dsq_err(f"unsupported export format {fmt_v!r}; "
                        f"supported: {', '.join(_DSQ_EXPORT)}",
                        action=action)
    if action == "aggregate":
        try:
            _agg_map(text["agg"])
        except ToolError as exc:
            return _dsq_err(str(exc), action=action)
    if action == "clean" and text["coerce"]:
        try:
            _coerce_map(text["coerce"])
        except ToolError as exc:
            return _dsq_err(str(exc), action=action)

    base = {"ok": True, "action": action,
            "provenance": _DSQ_PROVENANCE,
            "post_only": list(_DSQ_POST_ONLY)}
    if action in ("status", "home", "actions", "formats",
                  "plot_kinds", "themes", "backends"):
        backends = {b: _backend(b) for b in _DSQ_BACKENDS}
        root = workspace_root(context)
        datasets = []
        if root.is_dir():  # never create on a catalogue read
            try:
                datasets = _workspace(context).list_datasets()
            except Exception as exc:  # noqa: BLE001
                return _dsq_err(f"workspace unreadable: {exc}",
                                kind="upstream", action=action)
        out = {**base, "backends": backends,
               "ready": bool(backends["pandas"]["present"]),
               "plot_ready": bool(backends["matplotlib"]["present"]),
               "workspace_root": str(root),
               "dataset_count": len(datasets),
               "limits": {
                   "query_rows": query_rows_limit(
                       _settings(context)),
                   "top_n": top_n_limit(_settings(context)),
                   "note": "0 = unlimited (owner settings)"},
               "actions": list(DATASCI_QUERY_ACTIONS)}
        if action == "actions":
            page, meta = _dsq_page(_dsq_catalogue(), limit, offset)
            out.update(catalogue=page, **meta)
        elif action == "formats":
            rows = ([{"format": f, "direction": "load"}
                     for f in _DSQ_FORMATS]
                    + [{"format": f, "direction": "export"}
                       for f in _DSQ_EXPORT])
            page, meta = _dsq_page(rows, limit, offset)
            out.update(formats=page, **meta)
        elif action == "plot_kinds":
            page, meta = _dsq_page(
                [{"kind": k} for k in PLOT_KINDS], limit, offset)
            out.update(plot_kinds=page, **meta)
        elif action == "themes":
            page, meta = _dsq_page(
                [{"theme": t} for t in THEMES], limit, offset)
            out.update(themes=page, **meta)
        elif action == "backends":
            rows = [{"name": b, **backends[b]}
                    for b in _DSQ_BACKENDS]
            page, meta = _dsq_page(rows, limit, offset)
            out.update(backend_rows=page, **meta)
        else:
            page, meta = _dsq_page(datasets, limit, offset)
            out.update(datasets=page, **meta)
        return out

    # Everything else drives dispatch exactly (same workspace).
    fetch = offset + limit
    kw: dict[str, Any] = {}
    if action == "load":
        kw = {"path": text["path"], "name": text["name"],
              "overwrite": str(overwrite).lower()}
    elif action in ("describe", "validate", "drop"):
        kw = {"name": text["name"]}
    elif action in ("head", "tail", "sample"):
        kw = {"name": text["name"],
              "n": str(n if n is not None else fetch)}
        if action == "sample":
            kw["seed"] = str(seed)
    elif action == "counts":
        kw = {"name": text["name"], "column": text["column"],
              "n": str(n) if n is not None else ""}
    elif action == "compare":
        kw = {"a": text["a"], "b": text["b"]}
    elif action == "query":
        kw = {"name": text["name"], "expr": text["expr"],
              "as_name": text["as_name"]}
    elif action == "sql":
        kw = {"name": text["name"], "statement": text["statement"],
              "as_name": text["as_name"]}
    elif action == "aggregate":
        kw = {"name": text["name"], "by": text["by"],
              "agg": text["agg"], "as_name": text["as_name"]}
    elif action == "merge":
        kw = {"left": text["left"], "right": text["right"],
              "on": text["on"], "how": how,
              "as_name": text["as_name"]}
    elif action == "clean":
        kw = {"name": text["name"],
              "drop_duplicates": str(drop_duplicates).lower(),
              "drop_na": drop_na_v, "coerce": text["coerce"],
              "as_name": text["as_name"]}
    elif action == "export":
        kw = {"name": text["name"], "path": text["path"],
              "format": fmt_v}
    elif action == "plot":
        kw = {"name": text["name"], "kind": kind_v, "x": text["x"],
              "y": text["y"], "title": text["title"],
              "theme": theme_v, "bins": str(bins),
              "top_n": "" if top_n is None else str(top_n),
              "trend": str(trend).lower()}
    elif action == "rename":
        kw = {"old": text["old"], "new": text["new"]}
    try:
        result = dispatch(context, action=action, **kw)
    except ToolError as exc:
        return _dsq_err(str(exc), action=action)
    if not result.get("ok"):
        message = str(result.get("error") or "datasci failed")
        return _dsq_err(message, kind=_dsq_classify(message),
                        action=action)
    out = {**base, **{k: v for k, v in result.items()
                      if k != "ok"}}
    if action == "list":
        page, meta = _dsq_page(result.get("datasets") or [],
                               limit, offset)
        out.update(datasets=page, **meta)
    elif action in ("head", "tail", "sample"):
        rows = result.get("rows") or []
        page, meta = _dsq_page(rows, limit, offset)
        # total is the fetched window; has_more only within it
        # unless a full window came back (more may exist).
        meta["total_is_floor"] = (
            n is None and len(rows) >= fetch)
        out.update(rows=page, **meta)
        if action == "sample":
            out["seed"] = seed
    elif action == "counts":
        page, meta = _dsq_page(result.get("values") or [],
                               limit, offset)
        out.update(values=page, **meta)
    elif "rows" in result:
        page, meta = _dsq_page(result.get("rows") or [],
                               limit, offset)
        meta["total"] = int(result.get("rows_total",
                                      meta["total"]))
        meta["has_more"] = offset + len(page) < meta["total"]
        meta["total_is_floor"] = bool(result.get("truncated"))
        out.update(rows=page, **meta)
    return out


def format_datasci_query(out):
    """Plain-words datasci reply for TG/WA parity."""
    if not isinstance(out, dict) or not out.get("ok"):
        msg = (out or {}).get("error", "datasci failed")
        return f"datasci: {msg}"
    action = out.get("action", "status")
    lines = [f"datasci {action}:"]
    if "catalogue" in out:
        lines += [f"- {r['name']}: {r['detail']}"
                  for r in out["catalogue"]]
    elif "datasets" in out and action in ("status", "home",
                                          "list"):
        lines.append(
            f"ready={out.get('ready')} "
            f"plot_ready={out.get('plot_ready')} "
            f"datasets={out.get('dataset_count', out.get('total'))}")
        lines += [f"- {d['name']}: {d['rows']} rows, "
                  f"{', '.join(d['columns'])}"
                  for d in out["datasets"]]
    elif "rows" in out:
        lines.append(f"{out.get('count')} of {out.get('total')} "
                     f"rows")
        lines += [f"- {row}" for row in out["rows"][:10]]
    elif "values" in out:
        lines += [f"- {v['value']}: {v['count']}"
                  for v in out["values"]]
    elif "dataset" in out:
        d = out["dataset"]
        lines.append(f"{d['name']}: {d['rows']} rows, "
                     f"{', '.join(d['columns'])} "
                     f"(source {d['source']})")
    elif action == "plot":
        lines.append(f"{out.get('kind')} chart for "
                     f"{out.get('name')}: {out.get('bytes')} bytes "
                     f"at {out.get('path')}")
    elif "formats" in out:
        lines += [f"- {r['direction']} {r['format']}"
                  for r in out["formats"]]
    elif "plot_kinds" in out:
        lines.append(", ".join(r["kind"]
                               for r in out["plot_kinds"]))
    elif "themes" in out:
        lines.append(", ".join(r["theme"] for r in out["themes"]))
    elif "backend_rows" in out:
        lines += [f"- {r['name']}: "
                  + (r["version"] if r["present"]
                     else f"missing ({r['fix']})")
                  for r in out["backend_rows"]]
    else:
        for key in ("describe", "validate", "compare", "saved_as",
                    "dropped", "renamed", "path"):
            if key in out:
                lines.append(f"{key}: {out[key]}")
    if out.get("has_more"):
        lines.append(f"more available (offset "
                     f"{out.get('offset', 0) + out.get('count', 0)})")
    lines.append(f"provenance: {out.get('provenance', '')}")
    return "\n".join(lines)
