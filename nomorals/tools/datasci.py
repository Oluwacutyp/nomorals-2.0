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

import json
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

__all__ = ["register", "status", "workspace_root"]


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
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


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
    try:
        ds = ws.get(name)
        png = ws.plot(
            name, kind, x=x, y=y, title=title or f"{name}: {kind}",
            theme=theme, bins=_int_arg(bins, "bins", 30),
            top_n=_int_arg(top_n, "top_n", top_n_limit(_settings(context)))
            if str(top_n or "").strip() else None,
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
            return {"ok": True, "name": name,
                    "rows": ws.head(name, n)}
        if act == "tail":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("tail needs name=")
            n = _int_arg(kw.get("n"), "n", 5)
            return {"ok": True, "name": name,
                    "rows": ws.tail(name, n)}
        if act == "sample":
            name = str(kw.get("name") or "").strip()
            if not name:
                return _err("sample needs name=")
            n = _int_arg(kw.get("n"), "n", 5)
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
    def datasci_tool(*, action: str = "", **kw: Any) -> dict[str, Any]:
        return dispatch(context, action=action, **kw)
