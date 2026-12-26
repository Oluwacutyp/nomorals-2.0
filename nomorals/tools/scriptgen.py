"""Script generator: render validated automation scripts into the workspace.

Each generator is a template bound to a schema of config values; the output
is written to ``workspace/generated/`` and VALIDATED before it is returned
(``bash -n`` for shell, ``compile`` for Python) — a generated script that
does not parse is a bug, so it is refused, not shipped.

Kinds ship as a table, so adding one is one entry:
    backup          — tar/rsync backup with retention
    webhook_notify  — push a message to telegram/discord/ntfy/generic webhook
    jsonl_to_csv    — flatten JSONL to CSV (column select, dedupe)
    dedupe_lines    — order-preserving line dedupe
    log_rotate      — size-based rotation, retention
    termux_service  — Termux boot service wrapper (run.sh + description)
    git_autopush    — rebase+push wrapper with failure log
    hf_download     — resumable Hugging Face download wrapper
    cron_sh         — cron line + logged wrapper script

Wave 204 composes the organ into one validated query surface —
``scriptgen_query`` + ``format_scriptgen_query`` — for endpoint /
brain / plain-words parity: status/home/actions/kinds/fields/
services/generated/latest/show/lines reads paged, and
validate/generate POST-only so a config (which may carry a webhook
token) never rides a query string. Validation runs before the
generated folder is touched; reads create nothing, no generated
script is not_found, a symlink/directory/non-text script is
refused, an unwritable folder or missing bash validator is
unavailable, and previews/lines are scrubbed so a webhook token
is never echoed back.
"""

from __future__ import annotations

import json
import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ..core.errors import ToolError
from ..core.logging_setup import get_logger
from ..core.policy import Capability
from .filesystem import safe_path

_log = get_logger(__name__)

__all__ = ["SCRIPT_KINDS", "generate", "register",
           "SCRIPTGEN_QUERY_ACTIONS", "scriptgen_is_write",
           "scriptgen_query", "format_scriptgen_query"]

Name = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _name(value: Any, field: str = "name") -> str:
    if not isinstance(value, str):
        raise ToolError(f"{field} must be a string")
    value = value.strip()
    if not Name.match(value) or ".." in value:
        raise ToolError(f"bad {field} {value!r} — use letters, digits, . _ -")
    return value


# ── typed config access (garbage refuses by name, never coerces) ──


def _cfg_str(cfg: dict, key: str, default: str = "", *,
             allow_empty: bool = False, strip: bool = True) -> str:
    if key not in cfg or cfg[key] is None:
        return default
    value = cfg[key]
    if not isinstance(value, str):
        raise ToolError(f"config {key} must be a string")
    if _CONTROL.search(value):
        raise ToolError(f"config {key} must be a single line")
    value = value.strip() if strip else value
    if not value and not allow_empty:
        raise ToolError(f"config {key} must not be empty")
    return value


def _cfg_command(cfg: dict, key: str, default: str) -> str:
    """Owner shell code (cron/termux command): raw by design, but
    still typed — a non-string or NUL refuses instead of crashing
    or silently becoming the default."""
    if key not in cfg or cfg[key] is None:
        return default
    value = cfg[key]
    if not isinstance(value, str):
        raise ToolError(f"config {key} must be a string")
    if "\x00" in value or not value.strip():
        raise ToolError(f"config {key} must not be empty")
    return value.strip("\n")


def _cfg_int(cfg: dict, key: str, default: int, *, minimum: int = 1) -> int:
    if key not in cfg or cfg[key] is None:
        return default
    value = cfg[key]
    if isinstance(value, bool) or isinstance(value, float):
        raise ToolError(f"config {key} must be an integer")
    if isinstance(value, str):
        if not re.fullmatch(r"-?\d+", value.strip()):
            raise ToolError(f"config {key} must be an integer")
        value = int(value.strip())
    if not isinstance(value, int):
        raise ToolError(f"config {key} must be an integer")
    if value < minimum:
        raise ToolError(f"config {key} must be >= {minimum}")
    return value


def _cfg_bool(cfg: dict, key: str, default: bool = False) -> bool:
    if key not in cfg or cfg[key] is None:
        return default
    if not isinstance(cfg[key], bool):
        raise ToolError(f"config {key} must be true or false")
    return cfg[key]


def _cfg_columns(cfg: dict) -> list[str]:
    if "columns" not in cfg or cfg["columns"] is None:
        return []
    value = cfg["columns"]
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ToolError("config columns must be a list of column names")
    columns: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip() \
                or _CONTROL.search(item):
            raise ToolError(
                "config columns must be a list of column names")
        if item.strip() not in columns:
            columns.append(item.strip())
    return columns


def _q(value: str) -> str:
    """Shell-quote one interpolated value (never Python repr)."""
    return shlex.quote(value)


_SECRET_PATTERNS = (
    (re.compile(r"(api\.telegram\.org/bot)[^/\s'\"]+"),
     r"\g<1><redacted>"),
    (re.compile(r"(discord\.com/api/webhooks/[^/\s'\"]+/)[^/\s'\"]+"),
     r"\g<1><redacted>"),
    (re.compile(r"(?i)\b(token|secret|password|api[_-]?key)"
                r"(\s*[:=]\s*)[^\s'\"]+"),
     r"\g<1>\g<2><redacted>"),
)


def _scrub(text: str) -> str:
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


# ── generators ───────────────────────────────────────────────────────────────


def _gen_backup(cfg: dict) -> tuple[str, str]:
    source = _cfg_str(cfg, "source", "~/data")
    dest = _cfg_str(cfg, "dest", "~/backups")
    keep = _cfg_int(cfg, "keep", 7)
    script = f"""#!/bin/sh
# backup script (keep {keep})
set -eu
SOURCE={_q(source)}
DEST={_q(dest)}
KEEP={keep}
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$DEST"
if command -v rsync >/dev/null 2>&1; then
  rsync -a --delete "$SOURCE" "$DEST/backup-$STAMP/"
  TAG="$DEST/backup-$STAMP"
else
  mkdir -p "$DEST/backup-$STAMP"
  tar -C "$(dirname "$SOURCE")" -cf "$DEST/backup-$STAMP/tar.tgz" "$(basename "$SOURCE")"
  TAG="$DEST/backup-$STAMP"
fi
ln -sfn "$(basename "$TAG")" "$DEST/latest"
# retention
ls -1dt "$DEST"/backup-* 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r OLD; do rm -rf "$OLD"; done
echo "backup done: $TAG"
"""
    return script, "sh"


_WEBHOOK_SERVICES = {
    "telegram": "target 'bot_token:chat_id' (the token keeps its "
                "own colon; only the last colon splits)",
    "discord": "target 'webhook_id:webhook_token'",
    "ntfy": "target 'host/topic', or a bare topic for ntfy.sh",
    "generic": "target is an http(s) URL, message POSTed as text",
}


def _gen_webhook(cfg: dict) -> tuple[str, str]:
    kind = _cfg_str(cfg, "service", "ntfy").lower()
    if kind not in _WEBHOOK_SERVICES:
        raise ToolError(
            f"unknown webhook service {kind!r}; use "
            f"{'|'.join(_WEBHOOK_SERVICES)}")
    target = _cfg_str(cfg, "target", "")
    if not target:
        raise ToolError(
            f"{kind} webhook needs 'target' (chat id / token / host/topic)")
    if any(c.isspace() for c in target):
        raise ToolError("webhook target must not contain spaces")
    if kind == "telegram":
        # A bot token itself contains a colon (123456:ABC-...), so
        # only the LAST colon separates it from the chat id.
        token, sep, chat = target.rpartition(":")
        if not (sep and token and chat):
            raise ToolError("telegram target must be 'token:chat_id'")
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        body = (
            f"API={_q(url)}\n"
            f"curl -fsS -X POST -d {_q('chat_id=' + chat)} "
            f"-d text=\"$MSG\" \"$API\" >/dev/null\n"
        )
    elif kind == "discord":
        webhook_id, sep, token = target.partition(":")
        if not (sep and webhook_id and token) or "/" in target:
            raise ToolError("discord target must be 'webhook_id:token'")
        url = (f"https://discord.com/api/webhooks/"
               f"{webhook_id}/{token}")
        body = (
            f"API={_q(url)}\n"
            f"JSON=$(printf '%s' \"$MSG\" | python3 -c "
            f"'import json,sys; print(json.dumps({{\"content\": sys.stdin.read()}}))')\n"
            f"curl -fsS -X POST -H 'Content-Type: application/json' "
            f"-d \"$JSON\" \"$API\" >/dev/null\n"
        )
    elif kind == "ntfy":
        if "/" in target:
            host, _, topic = target.partition("/")
            host = host or "https://ntfy.sh"
            if "://" not in host:
                host = "https://" + host
        else:
            host, topic = "https://ntfy.sh", target
        if not topic or "'" in topic or '"' in topic:
            raise ToolError("ntfy target must be 'host/topic' or a topic name")
        body = f"curl -fsS {_q(host + '/' + topic)} -d \"$MSG\" >/dev/null\n"
    else:
        if not target.startswith(("http://", "https://")):
            raise ToolError("generic webhook target must be a URL")
        body = (f"curl -fsS -X POST -H 'Content-Type: text/plain' "
                f"--data \"$MSG\" {_q(target)} >/dev/null\n")
    script = f"""#!/bin/sh
# webhook_notify: {kind}  (message via $1 or stdin)
MSG=${{1:-$(cat)}}
[ -n "$MSG" ] || {{ echo "no message" >&2; exit 1; }}
{body}echo "notified via {kind}"
"""
    return script, "sh"


def _gen_jsonl_to_csv(cfg: dict) -> tuple[str, str]:
    src = _cfg_str(cfg, "src", "in.jsonl")
    dst = _cfg_str(cfg, "dst", "out.csv")
    columns = _cfg_columns(cfg)
    dedupe = _cfg_bool(cfg, "dedupe", False)
    code = f'''"""jsonl_to_csv: flatten one JSONL file to CSV"""
import csv, json, sys

SRC, DST = {src!r}, {dst!r}
COLUMNS = {columns!r}
DEDUPE = {dedupe!r}

def main():
    rows, seen = [], set()
    with open(SRC, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                print(f"line {{lineno}}: skipping bad json ({{exc}})", file=sys.stderr)
                continue
            if not isinstance(obj, dict):
                continue
            if DEDUPE:
                key = tuple(obj.get(c) for c in (COLUMNS or sorted(obj)))
                if key in seen:
                    continue
                seen.add(key)
            rows.append(obj)
    cols = COLUMNS or (sorted({{k for r in rows for k in r}}) if rows else [])
    with open(DST, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    print(f"wrote {{len(rows)}} rows -> {{DST}}")

if __name__ == "__main__":
    main()
'''
    return code, "py"


def _gen_dedupe(cfg: dict) -> tuple[str, str]:
    src = _cfg_str(cfg, "src", "")
    if not src:
        raise ToolError("dedupe_lines needs 'src'")
    dst = _cfg_str(cfg, "dst", "", allow_empty=True)
    if dst:
        body = (f"awk '{{ if (!seen[$0]++) print }}' {_q(src)} "
                f"> {_q(dst)}\n"
                f"echo {_q('deduped -> ' + dst)}\n")
    else:
        body = f"awk '{{ if (!seen[$0]++) print }}' {_q(src)}\n"
    script = f"""#!/bin/sh
# dedupe_lines (order-preserving)
{body}"""
    return script, "sh"


def _gen_log_rotate(cfg: dict) -> tuple[str, str]:
    log = _cfg_str(cfg, "log", "/var/tmp/app.log")
    max_kb = _cfg_int(cfg, "max_kb", 10240)
    keep = _cfg_int(cfg, "keep", 10)
    script = f"""#!/bin/sh
# log_rotate (max {max_kb} KB, keep {keep})
LOG={_q(log)}
MAX={max_kb}
KEEP={keep}
[ -f "$LOG" ] || exit 0
SIZE=$(wc -c < "$LOG" | tr -d ' ')
if [ "$SIZE" -ge $((MAX * 1024)) ]; then
  TS=$(date +%Y%m%d-%H%M%S)
  mv "$LOG" "$LOG.$TS"
  : > "$LOG"
fi
ls -1t "$LOG".* 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r OLD; do rm -f "$OLD"; done
"""
    return script, "sh"


def _gen_termux_service(cfg: dict) -> tuple[str, str]:
    cmd = _cfg_command(
        cfg, "command",
        "python3 /data/data/com.termux/files/home/app.py")
    name = _name(_cfg_str(cfg, "service", "app"), "service")
    script = f"""#!/data/data/com.termux/files/usr/bin/sh
# termux service: {name} — runs at Termux boot, restarts on crash
while true; do
  echo "[{name}] starting"
  {cmd}
  CODE=$?
  echo "[{name}] exited $CODE — restarting in 10s"
  sleep 10
done
"""
    return script, "sh"


def _gen_git_autopush(cfg: dict) -> tuple[str, str]:
    repo = _cfg_str(cfg, "repo", ".")
    branch = _cfg_str(cfg, "branch", "", allow_empty=True)
    if branch and (branch.startswith("-") or ".." in branch
                   or any(c.isspace() for c in branch)):
        raise ToolError(f"bad branch {branch!r}")
    checkout = (f'git checkout {_q(branch)} >>"$LOG" 2>&1'
                if branch else '# branch: current')
    script = f"""#!/bin/sh
# git_autopush (rebase, push, log failures)
set -u
cd {_q(repo)} || exit 1
LOG=/tmp/git-autopush.log
{checkout}
if git pull --rebase >>"$LOG" 2>&1; then
  if git push >>"$LOG" 2>&1; then
    echo "pushed ok"
  else
    echo "push failed — see $LOG"
  fi
else
  git rebase --abort >/dev/null 2>&1
  echo "pull --rebase failed (divergence?) — see $LOG"
fi
"""
    return script, "sh"


def _gen_hf_download(cfg: dict) -> tuple[str, str]:
    repo = _cfg_str(cfg, "repo", "")
    if not repo:
        raise ToolError("hf_download needs 'repo' (owner/name)")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*/"
                        r"[A-Za-z0-9][A-Za-z0-9._-]*", repo):
        raise ToolError(
            f"hf_download repo must be 'owner/name', got {repo!r}")
    files = _cfg_str(cfg, "files", "", allow_empty=True)
    dest = _cfg_str(cfg, "dest", f"~/{repo.split('/')[-1]}")
    extra = f' --include {_q(files)}' if files else ""
    script = f"""#!/bin/sh
# hf_download (resumable)
set -eu
DEST={_q(dest)}
mkdir -p "$DEST"
if command -v huggingface-cli >/dev/null 2>&1; then
  TOKEN=${{HF_TOKEN:-$(grep -E '^HF_TOKEN=' ~/.nomorals/.env 2>/dev/null | cut -d= -f2-)}}
  huggingface-cli download {_q(repo)}{extra} --local-dir "$DEST" \\
    --token "$TOKEN"
else
  echo "huggingface-cli not found: pip install -U 'huggingface_hub[cli]'"
  exit 1
fi
echo {_q('downloaded ' + repo + ' -> ')}$DEST
"""
    return script, "sh"


def _gen_cron(cfg: dict) -> tuple[str, str]:
    schedule = _cfg_str(cfg, "schedule", "0 6 * * *")
    fields = schedule.split()
    if schedule.startswith("@"):
        if schedule not in ("@hourly", "@daily", "@weekly",
                            "@monthly", "@yearly", "@annually",
                            "@midnight", "@reboot"):
            raise ToolError(f"bad cron schedule {schedule!r}")
    elif len(fields) != 5 or not all(
            re.fullmatch(r"[A-Za-z0-9*/,\-]+", f) for f in fields):
        raise ToolError(
            f"cron schedule must be 5 fields or @daily-style, "
            f"got {schedule!r}")
    command = _cfg_command(cfg, "command", "true")
    name = _name(_cfg_str(cfg, "name", "job"), "name")
    script = f"""#!/bin/sh
# cron wrapper: {name}  ({schedule})
# add to crontab:  {schedule} $0
LOG=/tmp/cron-{name}.log
echo "=== $(date '+%F %T') ===" >> "$LOG"
{command} >> "$LOG" 2>&1
RC=$?
# keep the log small
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 1048576 ]; then
  tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
exit $RC
"""
    return script, "sh"


SCRIPT_KINDS: dict[str, dict[str, Any]] = {
    "backup": {"gen": _gen_backup, "ext": "sh",
               "config": {"source": "dir to back up", "dest": "backup dir", "keep": "int (optional, 7)"}},
    "webhook_notify": {"gen": _gen_webhook, "ext": "sh",
                       "config": {"service": "telegram|discord|ntfy|generic",
                                  "target": "telegram 'token:chat_id' | discord 'webhook_id:token' | ntfy 'host/topic' or topic | url"}},
    "jsonl_to_csv": {"gen": _gen_jsonl_to_csv, "ext": "py",
                     "config": {"src": "in.jsonl path", "dst": "out.csv path",
                                "columns": "list (optional)", "dedupe": "bool (optional)"}},
    "dedupe_lines": {"gen": _gen_dedupe, "ext": "sh",
                     "config": {"src": "file to dedupe", "dst": "output file (optional = stdout)"}},
    "log_rotate": {"gen": _gen_log_rotate, "ext": "sh",
                   "config": {"log": "log file", "max_kb": "int (optional, 10240)", "keep": "int (optional, 10)"}},
    "termux_service": {"gen": _gen_termux_service, "ext": "sh",
                       "config": {"command": "the command to keep running", "service": "name (optional)"}},
    "git_autopush": {"gen": _gen_git_autopush, "ext": "sh",
                     "config": {"repo": "path (optional, .)", "branch": "str (optional)"}},
    "hf_download": {"gen": _gen_hf_download, "ext": "sh",
                    "config": {"repo": "owner/name", "files": "include pattern (optional)",
                               "dest": "dir (optional)"}},
    "cron_sh": {"gen": _gen_cron, "ext": "sh",
                "config": {"schedule": "cron expression", "command": "the command", "name": "job name (optional)"}},
}


# ── render + validate ────────────────────────────────────────────────────────


def _validate(text: str, ext: str) -> None:
    if ext == "sh":
        bash = shutil.which("bash")
        if not bash:
            raise ToolError(
                "bash validator unavailable on this host")
        try:
            proc = subprocess.run([bash, "-n"], input=text.encode(),
                                  capture_output=True, timeout=10,
                                  check=False)
        except subprocess.TimeoutExpired:
            raise ToolError(
                "bash validator timed out") from None
        except OSError as exc:
            raise ToolError(
                f"bash validator unavailable: {exc}") from None
        if proc.returncode != 0:
            raise ToolError(
                f"generated shell failed bash -n: "
                f"{(proc.stderr or b'').decode('utf-8', 'replace')[:300]}"
            )
    elif ext == "py":
        try:
            compile(text, "<generated>", "exec")
        except SyntaxError as exc:
            raise ToolError(
                f"generated python failed compile: {exc}") from None


def _render(kind: Any, config: Any) -> tuple[str, str, str]:
    """(kind, text, ext) — typed, unknown config keys refused."""
    if not isinstance(kind, str) or not kind.strip():
        raise ToolError("kind must be a string")
    kind = kind.strip().lower()
    entry = SCRIPT_KINDS.get(kind)
    if entry is None:
        raise ToolError(
            f"unknown script kind {kind!r}; available: "
            f"{', '.join(sorted(SCRIPT_KINDS))}")
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise ToolError("config must be an object")
    unknown = sorted(str(k) for k in config
                     if k not in entry["config"])
    if unknown:
        raise ToolError(
            f"unknown config field(s) for {kind}: "
            f"{', '.join(unknown)}")
    text, ext = entry["gen"](config)
    _validate(text, ext)
    return kind, text, ext


def _workspace_root(context: Any) -> Path:
    """The workspace safe_path would confine to, without creating
    anything (reads create nothing)."""
    settings = getattr(context, "settings", None) \
        if context is not None else None
    if settings is not None and getattr(
            settings, "workspace_dir", None):
        return Path(str(settings.workspace_dir)).expanduser()
    return Path.cwd() / "workspace"


def generate(context: Any, kind: str, name: str,
             config: dict[str, Any],
             out_root: str = "generated") -> dict[str, Any]:
    kind, text, ext = _render(kind, config)
    name = _name(name)
    if not isinstance(out_root, str) or not out_root.strip() \
            or _CONTROL.search(out_root):
        raise ToolError("out_root must be a workspace-relative path")
    base = safe_path(context, out_root)
    if base.exists() and not base.is_dir():
        raise ToolError(f"generated folder {base} is not a directory")
    base.mkdir(parents=True, exist_ok=True)
    target = base / f"{name}.{ext}"
    if target.is_symlink():
        raise ToolError(
            f"refusing to write through symlink {target.name}")
    if target.exists() and not target.is_file():
        raise ToolError(f"{target.name} exists and is not a file")
    # Atomic replace: a crash never leaves a half-written script.
    fd, tmp = tempfile.mkstemp(dir=str(base),
                               prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o755 if ext == "sh" else 0o644)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return {
        "path": str(target), "kind": kind, "name": name, "ext": ext,
        "bytes": len(text.encode("utf-8")), "validated": True,
        "preview": _scrub(text[:600]),
    }


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "script_kinds",
        description="List the available script generator kinds with their config.",
        capability=Capability.FS_READ,
    )
    def script_kinds() -> dict[str, Any]:
        # Brain parity: the same validated query the endpoint drives.
        out = scriptgen_query("kinds", context=context,
                              limit=1000000)
        return {"kinds": {row["name"]: row["config"]
                          for row in out.get("kinds", [])}}

    @registry.register(
        "script_gen",
        description=(
            "Generate a validated automation script (backup, webhook, jsonl→csv, "
            "log rotation, termux service, git autopush, hf download, cron wrapper) "
            "into the workspace."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "kind": "str — one of: " + ", ".join(sorted(SCRIPT_KINDS)),
            "name": "str — output base name",
            "config": "str — JSON object of the kind's config values",
        },
    )
    def script_gen(kind: str, name: str, *, config: str = "") -> dict[str, Any]:
        out = scriptgen_query("generate", kind=kind, name=name,
                              config=config, context=context,
                              limit=1000000)
        if not out.get("ok"):
            raise ToolError(str(out.get("error")
                                or "script generation failed"))
        return {key: out[key] for key in
                ("path", "kind", "name", "ext", "bytes",
                 "validated", "preview")}


# ── scriptgen_query: parity composition (Wave 204) ───────────
# Composes the script generator exactly — the same SCRIPT_KINDS
# table, renderers, bash -n / compile validation and
# workspace/generated folder the brain tools drive. No second
# template set or store. Validation (unknown action/kind/config
# field, bool/non-int paging, garbage-typed or irrelevant
# fields, a missing required field) runs before the generated
# folder is touched. validate/generate are POST-only (a config
# may carry a webhook token); catalogue reads touch nothing and
# folder reads create nothing. No generated script is
# not_found, a symlink/directory/non-text/ambiguous script is
# refused, an unwritable folder or missing bash is unavailable,
# and a config that renders invalid shell/python is bad_input —
# never a faked validated script, never a token echoed.

SCRIPTGEN_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "fields", "services",
    "generated", "latest", "show", "lines", "validate",
    "generate")
_SG_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "list": "generated", "history": "generated",
               "newest": "latest", "preview": "validate",
               "render": "validate", "create": "generate",
               "gen": "generate"}
_SG_WRITE_ACTIONS = frozenset(("validate", "generate"))
_SG_SOURCE = (
    "Devon script generator (nomorals.tools.scriptgen over the "
    "SCRIPT_KINDS template table — backup/webhook/jsonl-to-csv/"
    "dedupe/log-rotate/termux/git-autopush/hf-download/cron, "
    "every render validated with bash -n or compile before it "
    "lands in workspace/generated, shell values quoted, "
    "previews scrubbed so webhook tokens are never echoed)")
_SG_RELEVANCE = {
    "query": ("actions", "kinds", "fields", "services",
              "generated"),
    "kind": ("fields", "validate", "generate"),
    "name": ("show", "lines", "validate", "generate"),
    "config": ("validate", "generate"),
    "ext": ("generated",),
}
_SG_REQUIRED = {
    "show": ("name",), "lines": ("name",),
    "validate": ("kind",), "generate": ("kind", "name"),
}


def scriptgen_is_write(action: Any) -> bool:
    """True when the action carries a config (POST-only):
    validate renders it, generate renders and writes it — a
    config may carry a webhook token, so it never rides a
    query string."""
    act = str(action or "").strip().lower().replace("-", "_")
    return _SG_ALIASES.get(act, act) in _SG_WRITE_ACTIONS


def _sg_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _SG_SOURCE, **extra}
    if not out.get("reply"):
        out["reply"] = format_scriptgen_query(out)
    return out


def _sg_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _sg_scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _sg_scrub(v) for k, v in value.items()
                if not any(t in str(k).lower() for t in
                           ("api_key", "apikey", "password",
                            "secret", "token", "authorization"))}
    if isinstance(value, (list, tuple)):
        return [_sg_scrub(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, str):
        return _scrub(value)
    return value


def scriptgen_query(action: str = "status", *, query: str = "",
                    kind: str = "", name: str = "",
                    config: Any = None, ext: str = "",
                    limit: Any = 20, offset: Any = 0,
                    context: Any = None) -> dict[str, Any]:
    """Compose the script generator exactly. ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip."""
    if action is not None and not isinstance(action, str):
        return _sg_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _SG_ALIASES.get(raw, raw)
    if action not in SCRIPTGEN_QUERY_ACTIONS:
        return _sg_err(
            f"unknown action {action!r} — one of "
            f"{', '.join(SCRIPTGEN_QUERY_ACTIONS)}", action=action)
    for fname, value in (("limit", limit), ("offset", offset)):
        if isinstance(value, bool) or not isinstance(value, int):
            return _sg_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _sg_err("limit must be >= 1 and offset >= 0",
                       action=action)
    fields = {"query": query, "kind": kind, "name": name,
              "ext": ext}
    for fname, value in fields.items():
        if value is not None and not isinstance(value, str):
            return _sg_err(f"{fname} must be a string",
                           action=action)
        fields[fname] = (value or "").strip()
    fields["kind"] = fields["kind"].lower()
    fields["ext"] = fields["ext"].lower().lstrip(".")
    # config: a dict, a JSON-object string (the brain shape), or
    # absent. Anything else refuses before the folder is touched.
    cfg: dict[str, Any] = {}
    config_given = config not in (None, "")
    if config_given:
        if isinstance(config, str):
            try:
                parsed = json.loads(config)
            except ValueError as exc:
                return _sg_err(
                    f"config must be a JSON object: {exc}",
                    action=action)
            if not isinstance(parsed, dict):
                return _sg_err("config must be a JSON object",
                               action=action)
            cfg = parsed
        elif isinstance(config, dict):
            cfg = config
        else:
            return _sg_err("config must be an object",
                           action=action)
    given = {"query": bool(fields["query"]),
             "kind": bool(fields["kind"]),
             "name": bool(fields["name"]),
             "config": config_given,
             "ext": bool(fields["ext"])}
    for fname, actions in _SG_RELEVANCE.items():
        if given[fname] and action not in actions:
            return _sg_err(
                f"{fname} belongs to {'/'.join(actions)}; "
                f"{action} does not take it", action=action)
    for fname in _SG_REQUIRED.get(action, ()):
        if not fields[fname]:
            return _sg_err(f"{action} needs {fname}=", action=action)
    if fields["kind"] and fields["kind"] not in SCRIPT_KINDS:
        return _sg_err(
            f"unknown script kind {fields['kind']!r}; available: "
            f"{', '.join(sorted(SCRIPT_KINDS))}", action=action)
    if fields["ext"] and fields["ext"] not in ("sh", "py"):
        return _sg_err("ext must be sh|py", action=action)
    if action in ("show", "lines"):
        # A plain generated filename or stem, never a path.
        if "/" in fields["name"] or "\\" in fields["name"] \
                or fields["name"] in (".", ".."):
            return _sg_err(
                "name must be a generated script name, not a path",
                action=action)
    if action == "generate":
        try:
            _name(fields["name"])
        except ToolError as exc:
            return _sg_err(str(exc), action=action)
    if action == "validate" and fields["name"]:
        try:
            _name(fields["name"])
        except ToolError as exc:
            return _sg_err(str(exc), action=action)

    workspace = _workspace_root(context)
    generated_dir = workspace / "generated"
    base: dict[str, Any] = {
        "ok": True, "action": action,
        "actions": list(SCRIPTGEN_QUERY_ACTIONS),
        "post_only": [a for a in SCRIPTGEN_QUERY_ACTIONS
                      if scriptgen_is_write(a)],
        "source": _SG_SOURCE}
    q = fields["query"].lower()

    def _catalogue(rows: list[dict[str, Any]], key: str):
        rows = [r for r in rows if not q or q in " ".join(
            str(r.get(k, "")) for k in r).lower()]
        page, meta = _sg_page(rows, limit, offset)
        out = {**base, key: page, **meta}
        out["reply"] = format_scriptgen_query(out)
        return out

    # Catalogue reads touch no folder.
    if action == "actions":
        return _catalogue(
            [{"name": a, "write": scriptgen_is_write(a)}
             for a in SCRIPTGEN_QUERY_ACTIONS], "catalogue")
    if action == "kinds":
        return _catalogue(
            [{"name": name_, "ext": entry["ext"],
              "config": dict(entry["config"]),
              "fields": sorted(entry["config"])}
             for name_, entry in sorted(SCRIPT_KINDS.items())],
            "kinds")
    if action == "fields":
        rows = []
        for name_, entry in sorted(SCRIPT_KINDS.items()):
            if fields["kind"] and name_ != fields["kind"]:
                continue
            for field_, note in sorted(entry["config"].items()):
                rows.append({"kind": name_, "field": field_,
                             "note": note})
        return _catalogue(rows, "fields")
    if action == "services":
        return _catalogue(
            [{"name": name_, "note": note}
             for name_, note in _WEBHOOK_SERVICES.items()],
            "services")
    if action == "home":
        out = {**base, "home": str(generated_dir),
               "generated_dir": str(generated_dir),
               "workspace": str(workspace),
               "note": "generated scripts land in "
                       "workspace/generated, validated with "
                       "bash -n or compile before they are "
                       "written; give me a kind, a name and a "
                       "config and I will generate one"}
        out["reply"] = format_scriptgen_query(out)
        return out

    def _generated_rows() -> list[dict[str, Any]]:
        """Stored scripts, newest first; reads create nothing."""
        if not generated_dir.exists():
            return []
        if not generated_dir.is_dir():
            raise ToolError(
                f"generated folder {generated_dir} is not a "
                "directory")
        rows = []
        for entry in generated_dir.iterdir():
            if entry.name.startswith("."):
                continue
            try:
                stat = entry.lstat()
            except OSError:
                continue
            rows.append({
                "name": entry.name,
                "stem": entry.stem,
                "ext": entry.suffix.lstrip("."),
                "bytes": stat.st_size,
                "modified": stat.st_mtime,
                "symlink": entry.is_symlink(),
                "directory": entry.is_dir()
                and not entry.is_symlink(),
                "path": str(entry)})
        rows.sort(key=lambda r: (-r["modified"], r["name"]))
        return rows

    def _resolve(name_: str) -> Path | dict[str, Any]:
        rows = _generated_rows()
        matches = [r for r in rows if r["name"] == name_]
        if not matches and "." not in name_:
            matches = [r for r in rows if r["stem"] == name_
                       and r["ext"] in ("sh", "py")]
            if len(matches) > 1:
                return _sg_err(
                    f"“{name_}” matches "
                    f"{', '.join(r['name'] for r in matches)} — "
                    "name the full file", kind="refused",
                    action=action, name=name_)
        if not matches:
            return _sg_err(
                f"no generated script “{name_}”",
                kind="not_found", action=action, name=name_)
        row = matches[0]
        if row["symlink"]:
            return _sg_err(
                f"“{name_}” is a symlink — refusing to read "
                "through it", kind="refused", action=action,
                name=name_)
        if row["directory"]:
            return _sg_err(
                f"“{name_}” is a directory, not a script",
                kind="refused", action=action, name=name_)
        if row["ext"] not in ("sh", "py"):
            return _sg_err(
                f"“{name_}” is not a generated .sh/.py script",
                kind="refused", action=action, name=name_)
        return generated_dir / row["name"]

    try:
        if action == "status":
            rows = _generated_rows()
            out = {**base, "kinds": len(SCRIPT_KINDS),
                   "generated": len(rows),
                   "latest": rows[0]["name"] if rows else "",
                   "generated_dir": str(generated_dir),
                   "bash_validator": bool(shutil.which("bash"))}
            out["reply"] = format_scriptgen_query(out)
            return out
        if action == "generated":
            rows = _generated_rows()
            if fields["ext"]:
                rows = [r for r in rows
                        if r["ext"] == fields["ext"]]
            if q:
                rows = [r for r in rows
                        if q in r["name"].lower()]
            page, meta = _sg_page(rows, limit, offset)
            out = {**base, "generated": page, **meta}
            out["reply"] = format_scriptgen_query(out)
            return out
        if action == "latest":
            rows = [r for r in _generated_rows()
                    if not r["symlink"] and not r["directory"]
                    and r["ext"] in ("sh", "py")]
            if not rows:
                return _sg_err(
                    "no generated scripts yet — generate one "
                    "from a kind and a name first",
                    kind="not_found", action=action)
            out = {**base, "script": rows[0],
                   "name": rows[0]["name"]}
            out["reply"] = format_scriptgen_query(out)
            return out
        if action in ("show", "lines"):
            resolved = _resolve(fields["name"])
            if isinstance(resolved, dict):
                return resolved
            try:
                text = resolved.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                return _sg_err(
                    f"“{resolved.name}” is not utf-8 text",
                    kind="refused", action=action,
                    name=resolved.name)
            lines = text.splitlines()
            if action == "show":
                out = {**base, "name": resolved.name,
                       "path": str(resolved),
                       "ext": resolved.suffix.lstrip("."),
                       "bytes": len(text.encode("utf-8")),
                       "line_count": len(lines),
                       "preview": _scrub(text[:600])}
                out["reply"] = format_scriptgen_query(out)
                return out
            rows = [{"line": i + 1, "text": _scrub(line)}
                    for i, line in enumerate(lines)]
            page, meta = _sg_page(rows, limit, offset)
            out = {**base, "name": resolved.name,
                   "lines": page, **meta}
            out["reply"] = format_scriptgen_query(out)
            return out
        if action == "validate":
            kind_, text, ext_ = _render(fields["kind"], cfg)
            rows = [{"line": i + 1, "text": _scrub(line)}
                    for i, line in enumerate(text.splitlines())]
            page, meta = _sg_page(rows, limit, offset)
            out = {**base, "kind": kind_, "ext": ext_,
                   "name": fields["name"],
                   "bytes": len(text.encode("utf-8")),
                   "validated": True, "written": False,
                   "preview": _scrub(text[:600]),
                   "lines": page, **meta}
            out["reply"] = format_scriptgen_query(out)
            return out
        if action == "generate":
            result = generate(context, fields["kind"],
                              fields["name"], cfg)
            out = {**base, **result, "written": True}
            out["reply"] = format_scriptgen_query(out)
            return out
    except ToolError as exc:
        message = str(exc)
        if "validator unavailable" in message \
                or "validator timed out" in message \
                or "is not a directory" in message:
            kind_ = "unavailable"
        elif "symlink" in message or "not a file" in message:
            kind_ = "refused"
        else:
            kind_ = "bad_input"
        return _sg_err(message, kind=kind_, action=action)
    except OSError as exc:
        return _sg_err(f"generated folder unavailable: {exc}",
                       kind="unavailable", action=action)
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _sg_err(f"scriptgen {action} failed: {exc}",
                       kind="upstream", action=action)
    return _sg_err(f"unhandled action {action!r}", action=action)


def format_scriptgen_query(out: dict[str, Any]) -> str:
    """Plain-words reply for TG/WA — no markup, tap-readable."""
    if not isinstance(out, dict):
        return "Script generator: no result."
    if not out.get("ok"):
        return f"Script generator: {out.get('error') or 'failed'}"
    action = out.get("action", "status")
    if action == "home":
        return (f"Script generator home: {out.get('generated_dir')}"
                f"\n{out.get('note', '')}")
    if action == "status":
        return (f"Script generator: {out.get('kinds', 0)} kinds, "
                f"{out.get('generated', 0)} generated script(s)"
                + (f", latest {out['latest']}"
                   if out.get("latest") else "")
                + "\nGive me a kind and a name and I will "
                  "generate a validated script.")
    if action in ("show", "latest"):
        script = out.get("script") or out
        return (f"Generated script {script.get('name', '')} "
                f"({script.get('bytes', 0)} bytes"
                + (f", {out['line_count']} lines"
                   if out.get("line_count") is not None else "")
                + ")")
    if action == "validate":
        return (f"Script generator: {out.get('kind')} renders "
                f"and validates ({out.get('bytes', 0)} bytes, "
                f".{out.get('ext')}) — nothing written yet.")
    if action == "generate":
        return (f"Script generator: generated {out.get('path')} "
                f"({out.get('bytes', 0)} bytes, validated "
                f".{out.get('ext')}).")
    for key, label in (("catalogue", "actions"),
                       ("kinds", "kinds"),
                       ("fields", "config fields"),
                       ("services", "webhook services"),
                       ("generated", "generated scripts"),
                       ("lines", "lines")):
        if key in out and isinstance(out[key], list):
            rows = out[key]
            lines = [f"Script generator {label}: "
                     f"{out.get('count', 0)} of "
                     f"{out.get('total', 0)}"
                     + (" (more — ask for the next page)"
                        if out.get("has_more") else "")]
            for row in rows:
                if not isinstance(row, dict):
                    lines.append(f"• {row}")
                elif key == "generated":
                    lines.append(
                        f"• {row.get('name')} "
                        f"({row.get('bytes')} bytes)"
                        + (" symlink" if row.get("symlink")
                           else ""))
                elif key == "lines":
                    lines.append(
                        f"{row.get('line')}: {row.get('text')}")
                elif key == "fields":
                    lines.append(
                        f"• {row.get('kind')}.{row.get('field')}"
                        f" — {row.get('note', '')}")
                elif key == "kinds":
                    lines.append(
                        f"• {row.get('name')} (.{row.get('ext')})"
                        f" — {', '.join(row.get('fields') or [])}")
                elif key == "catalogue":
                    lines.append(
                        f"• {row.get('name')}"
                        + (" (write)" if row.get("write") else ""))
                else:
                    lines.append(
                        f"• {row.get('name')} — "
                        f"{row.get('note', '')}")
            if not rows:
                lines.append("• none yet")
            return "\n".join(lines)
    return f"Script generator {action}: done."
