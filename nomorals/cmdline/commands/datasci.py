"""``nm datasci`` — data-science workspace: load, describe, query, plot.

Datasets persist as CSV plus a JSON sidecar (dtypes, provenance) in the
workspace dir, so separate invocations share them:
``nm datasci load data.csv --name sales`` then ``nm datasci describe sales``.

Limits: bare query/sql/aggregate rows are bounded by
``NM_DATASCI_QUERY_ROWS`` (0 = unlimited, the default) and chart /
value-count categories by ``NM_DATASCI_TOP_N`` (0 = unlimited) —
both also ``datasci.query_rows`` / ``datasci.top_n`` in Settings.
A saved result (``--as``) is always the full result.
"""

from __future__ import annotations

__all__ = [
    "_cmd_datasci",
]

import json
import sys
from pathlib import Path
from typing import Any


def _workspace(context: Any) -> Any:
    from ...datasci import DataWorkspace
    settings = getattr(context, "settings", None)
    root = getattr(settings, "workspace_dir", None) if settings else None
    base = Path(root) if root else Path.cwd() / "workspace"
    return DataWorkspace(base / "datasci")


def _settings(context: Any) -> Any:
    return getattr(context, "settings", None)


def _artifacts(context: Any) -> Any:
    from ...storage.artifacts import ArtifactStore
    from ...storage.blob import BlobStore
    settings = getattr(context, "settings", None)
    root = getattr(settings, "workspace_dir", None) if settings else None
    base = Path(root) if root else Path.cwd() / "workspace"
    db = context.db
    return ArtifactStore(db, BlobStore(db, str(base / "blobs")))


def _cmd_datasci(args: Any, context: Any) -> int:
    """Route ``nm datasci <verb>``."""
    words = list(getattr(args, "task", None) or [])
    if not words:
        print("usage: nm datasci load <file> [--name N] [--overwrite]\n"
              "       nm datasci list [--json]\n"
              "       nm datasci describe <name> [--json]\n"
              "       nm datasci head <name> [--rows N] [--json]\n"
              "       nm datasci tail <name> [--rows N] [--json]\n"
              "       nm datasci sample <name> [--rows N] [--json]\n"
              "       nm datasci counts <name> <column> [--rows N] [--json]\n"
              "       nm datasci query <name> \"<pandas expr>\" [--as NEW] [--json]\n"
              "       nm datasci sql <name> \"<SELECT ...>\" [--as NEW] [--json]\n"
              "       nm datasci validate <name> [--json]\n"
              "       nm datasci export <name> <path> [--format F]\n"
              "       nm datasci rename <old> <new>\n"
              "       nm datasci plot <name> --kind KIND --x COL [--y COL]\n"
              "                      [--title T] [--theme T] [--bins N]\n"
              "                      [--top-n N] [--trend] [--out PATH]\n"
              "       nm datasci drop <name>\n"
              "       nm datasci status [--json]",
              file=sys.stderr)
        return 2
    verb, rest = words[0], words[1:]
    if verb == "load":
        return _ds_load(args, context, rest)
    if verb == "list":
        return _ds_list(args, context)
    if verb == "describe":
        return _ds_describe(args, context, rest)
    if verb == "head":
        return _ds_head(args, context, rest)
    if verb == "tail":
        return _ds_tail(args, context, rest)
    if verb == "sample":
        return _ds_sample(args, context, rest)
    if verb == "counts":
        return _ds_counts(args, context, rest)
    if verb == "query":
        return _ds_query(args, context, rest)
    if verb == "sql":
        return _ds_sql(args, context, rest)
    if verb == "validate":
        return _ds_validate(args, context, rest)
    if verb == "export":
        return _ds_export(args, context, rest)
    if verb == "rename":
        return _ds_rename(args, context, rest)
    if verb == "plot":
        return _ds_plot(args, context, rest)
    if verb == "drop":
        return _ds_drop(args, context, rest)
    if verb == "status":
        return _ds_status(args, context)
    print(f"unknown datasci verb: {verb}", file=sys.stderr)
    return 2


def _as_json(args: Any) -> bool:
    return bool(getattr(args, "json", False))


def _out(obj: Any, args: Any) -> int:
    print(json.dumps(obj, indent=2, default=str))
    return 0


def _ds_load(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci load <file> [--name N]", file=sys.stderr)
        return 2
    path = rest[0]
    name = getattr(args, "name", "") or Path(path).stem
    try:
        ds = _workspace(context).load(
            name, path, overwrite=bool(getattr(args, "overwrite", False)))
    except DataSciError as exc:
        print(f"load failed: {exc}", file=sys.stderr)
        return 1
    print(f"loaded {ds.name}: {ds.rows} rows x {len(ds.columns)} cols")
    print(f"  columns: {', '.join(ds.columns)}")
    print(f"  source: {ds.source}  sha256: {ds.sha256[:12]}")
    return 0


def _ds_list(args: Any, context: Any) -> int:
    sets = _workspace(context).list_datasets()
    if _as_json(args):
        return _out(sets, args)
    if not sets:
        print("no datasets loaded. `nm datasci load <file> [--name N]`")
        return 0
    for s in sets:
        print(f"  {s['name']:20s} {s['rows']:>8d} rows  "
              f"{len(s['columns'])} cols  {s['source']}")
    return 0


def _ds_describe(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci describe <name>", file=sys.stderr)
        return 2
    try:
        info = _workspace(context).describe(rest[0])
    except DataSciError as exc:
        print(f"describe failed: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        return _out(info, args)
    print(f"{info['name']}: {info['rows']} rows, {len(info['columns'])} cols")
    print("dtypes:")
    for c, t in info["dtypes"].items():
        nulls = info["nulls"].get(c, 0)
        print(f"  {c:24s} {t:12s} nulls={nulls}")
    print("summary (describe):")
    for col, stats in info["summary"].items():
        line = "  " + col + ": " + ", ".join(
            f"{k}={v}" for k, v in stats.items() if v is not None)
        print(line)
    if info.get("alerts"):
        print(f"alerts ({len(info['alerts'])}):")
        for alert in info["alerts"]:
            col = f" [{alert['column']}]" if alert.get("column") else ""
            print(f"  {alert['code']}{col}: {alert['message']}")
    return 0


def _ds_head(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci head <name> [--rows N]", file=sys.stderr)
        return 2
    n = int(getattr(args, "rows", 0) or 5)
    try:
        rows = _workspace(context).head(rest[0], n)
    except DataSciError as exc:
        print(f"head failed: {exc}", file=sys.stderr)
        return 1
    return _out(rows, args)


def _ds_tail(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci tail <name> [--rows N]", file=sys.stderr)
        return 2
    n = int(getattr(args, "rows", 0) or 5)
    try:
        rows = _workspace(context).tail(rest[0], n)
    except DataSciError as exc:
        print(f"tail failed: {exc}", file=sys.stderr)
        return 1
    return _out(rows, args)


def _ds_sample(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci sample <name> [--rows N]", file=sys.stderr)
        return 2
    n = int(getattr(args, "rows", 0) or 5)
    try:
        rows = _workspace(context).sample(rest[0], n)
    except DataSciError as exc:
        print(f"sample failed: {exc}", file=sys.stderr)
        return 1
    return _out(rows, args)


def _ds_counts(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if len(rest) < 2:
        print("usage: nm datasci counts <name> <column> [--rows N]",
              file=sys.stderr)
        return 2
    n = int(getattr(args, "rows", 0) or 0)
    try:
        values = _workspace(context).value_counts(
            rest[0], rest[1], n=None if n == 0 else n)
    except DataSciError as exc:
        print(f"counts failed: {exc}", file=sys.stderr)
        return 1
    return _out(values, args)


def _print_frame(frame: Any, args: Any, context: Any) -> int:
    """Print a bare query result: rows bounded by
    NM_DATASCI_QUERY_ROWS (0 = unlimited), with the total named so a
    bounded reply can never pass as the whole result."""
    from ...datasci import query_rows_limit
    from ...datasci.workspace import _frame_records

    total = int(frame.shape[0])
    limit = query_rows_limit(_settings(context))
    view = frame if limit <= 0 else frame.head(limit)
    rows = _frame_records(view)
    if _as_json(args):
        return _out({"rows_total": total,
                     "rows_returned": len(rows),
                     "truncated": limit > 0 and total > limit,
                     "rows": rows}, args)
    print(json.dumps(rows, indent=2, default=str))
    if limit > 0 and total > limit:
        print(f"… {total - limit} more rows "
              f"(NM_DATASCI_QUERY_ROWS={limit}; 0 = unlimited)")
    return 0


def _ds_query(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if len(rest) < 2:
        print("usage: nm datasci query <name> \"<pandas expr>\" [--as NEW]",
              file=sys.stderr)
        return 2
    name, expr = rest[0], rest[1]
    as_name = getattr(args, "as_name", "") or None
    try:
        out = _workspace(context).query(name, expr, as_name=as_name)
    except DataSciError as exc:
        print(f"query failed: {exc}", file=sys.stderr)
        return 1
    if as_name:
        print(f"saved {out.rows} rows as dataset {as_name!r}")
        return 0
    return _print_frame(out, args, context)


def _ds_sql(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if len(rest) < 2:
        print("usage: nm datasci sql <name> \"<SELECT ...>\" [--as NEW]",
              file=sys.stderr)
        return 2
    name, statement = rest[0], rest[1]
    as_name = getattr(args, "as_name", "") or None
    try:
        out = _workspace(context).sql(name, statement, as_name=as_name)
    except DataSciError as exc:
        print(f"sql failed: {exc}", file=sys.stderr)
        return 1
    if as_name:
        print(f"saved {out.rows} rows as dataset {as_name!r}")
        return 0
    return _print_frame(out, args, context)


def _ds_validate(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci validate <name>", file=sys.stderr)
        return 2
    try:
        report = _workspace(context).validate(rest[0])
    except DataSciError as exc:
        print(f"validate failed: {exc}", file=sys.stderr)
        return 1
    if _as_json(args):
        return _out(report, args)
    print(f"{report['name']}: {report['rows']} rows, "
          f"{report['duplicate_rows']} duplicate rows, "
          f"{report['missing_pct']}% missing cells")
    if report["alerts"]:
        for alert in report["alerts"]:
            col = f" [{alert['column']}]" if alert.get("column") else ""
            print(f"  {alert['code']}{col}: {alert['message']}")
    else:
        print("  no alerts")
    return 0


def _ds_export(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if len(rest) < 2:
        print("usage: nm datasci export <name> <path> [--format F]",
              file=sys.stderr)
        return 2
    fmt = getattr(args, "format", "") or None
    try:
        out = _workspace(context).export(rest[0], rest[1], format=fmt)
    except DataSciError as exc:
        print(f"export failed: {exc}", file=sys.stderr)
        return 1
    print(f"exported {rest[0]} -> {out}")
    return 0


def _ds_rename(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if len(rest) < 2:
        print("usage: nm datasci rename <old> <new>", file=sys.stderr)
        return 2
    try:
        _workspace(context).rename(rest[0], rest[1])
    except DataSciError as exc:
        print(f"rename failed: {exc}", file=sys.stderr)
        return 1
    print(f"renamed {rest[0]} -> {rest[1]}")
    return 0


def _ds_plot(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import PLOT_KINDS, THEMES, DataSciError
    if not rest:
        print("usage: nm datasci plot <name> --kind KIND --x COL [--y COL]",
              file=sys.stderr)
        return 2
    name = rest[0]
    kind = getattr(args, "kind", "") or "line"
    if kind not in PLOT_KINDS:
        print(f"plot failed: unknown kind {kind!r}; kinds: {PLOT_KINDS}",
              file=sys.stderr)
        return 1
    theme = getattr(args, "theme", "") or "light"
    if theme not in THEMES:
        print(f"plot failed: unknown theme {theme!r}; "
              f"themes: {tuple(THEMES)}", file=sys.stderr)
        return 1
    x = getattr(args, "x", "") or ""
    y = getattr(args, "y", "") or ""
    title = getattr(args, "title", "") or f"{name}: {kind}"
    bins = int(getattr(args, "bins", 0) or 30)
    top_n = getattr(args, "top_n", None)
    top_n = None if top_n is None else int(top_n)
    trend = bool(getattr(args, "trend", False))
    out_path = getattr(args, "out", "") or ""
    try:
        ws = _workspace(context)
        ds = ws.get(name)
        png = ws.plot(name, kind, x=x, y=y, title=title, theme=theme,
                      bins=bins, top_n=top_n, trend=trend)
    except DataSciError as exc:
        print(f"plot failed: {exc}", file=sys.stderr)
        return 1
    printed = []
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(png)
        printed.append(f"chart file: {p} ({len(png)} bytes)")
    db = getattr(context, "db", None)
    if db is not None:
        try:
            art = _artifacts(context).put(
                png, type="chart", mime="image/png", creator="datasci",
                metadata={"dataset": name, "kind": kind, "x": x, "y": y},
                provenance={"dataset": ds.name, "source": ds.source,
                            "sha256": ds.sha256, "kind": kind,
                            "x": x, "y": y})
            printed.append(f"chart artifact: {art.id} ({len(png)} bytes)")
        except Exception as exc:  # noqa: BLE001 - the file copy stands
            printed.append(f"chart artifact failed: {exc}")
    if not printed:
        print("plot failed: no db attached, so no artifact was registered "
              "— pass --out <path> to write the chart to a file",
              file=sys.stderr)
        return 1
    for line in printed:
        print(line)
    return 0


def _ds_drop(args: Any, context: Any, rest: list[str]) -> int:
    from ...datasci import DataSciError
    if not rest:
        print("usage: nm datasci drop <name>", file=sys.stderr)
        return 2
    try:
        _workspace(context).drop(rest[0])
    except DataSciError as exc:
        print(f"drop failed: {exc}", file=sys.stderr)
        return 1
    print(f"dropped {rest[0]}")
    return 0


def _ds_status(args: Any, context: Any) -> int:
    from ...tools.datasci import status as _tool_status
    info = _tool_status(context)
    if _as_json(args):
        return _out(info, args)
    if not info.get("ok"):
        print(f"datasci status: {info.get('error')}", file=sys.stderr)
        return 1
    print("datasci backends:")
    for name, backend in info["backends"].items():
        if backend["present"]:
            print(f"  {name:12s} ok ({backend['version']})")
        else:
            print(f"  {name:12s} MISSING — {backend['fix']}")
    print(f"workspace: {info['workspace_root']} "
          f"({info['dataset_count']} dataset(s))")
    print(f"limits: query_rows={info['limits']['query_rows']} "
          f"(0 = unlimited), top_n={info['limits']['top_n']} "
          f"(0 = unlimited)")
    return 0
