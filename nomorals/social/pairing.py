"""Pairing-with-code system (group build §15): the account registry
and the WhatsApp bridge supervisor.

Devon's pool of personal accounts — the reach behind the group and
channel tools — is built by pairing accounts in, one explicit act at
a time:

- ``/pair whatsapp <number>`` registers the number, spawns a
  dedicated bridge process for it (own port, own creds dir) in
  pairing-code mode, and returns the 8-character code WhatsApp
  issues for that number. The owner types it into WhatsApp →
  Linked Devices → Link with phone number instead; the account is
  then a live Devon session.
- Every account lives in ONE registry (WhatsApp numbers today,
  Telegram userbots as they pair) with registered vs connected
  counts — the header the §14 mass tools and the social status
  surface read.
- Supervision is per account: start / stop / restart from chat,
  health probed over the bridge's own protocol.
- TWO bridge engines speak that one protocol: the Go program
  (``bridge/bin/whatsapp-bridge-*``, whatsmeow — the default)
  and the Node/Baileys bridge (``bridge/whatsapp-bridge.mjs``)
  as the second rung.  The supervisor's ``engine`` (or
  ``NM_WHATSAPP_BRIDGE_ENGINE``) picks which one launches; each
  live entry remembers its engine.  Both engines may only ever
  display a pairing code the server confirmed.

Store discipline: the registry is a JSON file written atomically;
an unreadable registry RAISES (quarantined aside) — it is never
silently reset to empty, because an empty registry would orphan
live sessions and forget which numbers are whose.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..core.inflight import run_inflight
from .bridge_process import AdoptedProcess, default_inspector

_ACCOUNT_ID_RE = re.compile(r"[^a-z0-9]+")
_CODE_LINE_RE = re.compile(r"PAIRING CODE for \+(\d+):\s*(\S+)")
#: The bridge logs a refused pairing-code request in this shape
#: (bridge/whatsapp-bridge.mjs) — the refusal reason rides the
#: line, and the drain captures it instead of swallowing it.
_REFUSAL_RE = re.compile(r"pairing code request failed:\s*(.+)$")
#: The confirmed-code bridges (the Go/whatsmeow program, and the
#: hardened Node bridge) report a refusal in this shape instead:
#: the code request was answered by WhatsApp's server and the
#: answer was no — printed only when no code was registered.
_REFUSED_RE = re.compile(r"PAIRING REFUSED:\s*(.+)$")
#: …and a pairing that was issued but died before the link
#: completed (disconnect / pair failure) in this shape: the
#: confirmed-code bridges print it when an issued code's link
#: dies, and the Node bridge prints it when a socket with a
#: code outstanding closes terminally — the classified reason
#: rides the line, and the drain captures it instead of
#: leaving a corpse code live.
_LINK_FAILED_RE = re.compile(r"PAIRING LINK FAILED:\s*(.+)$")
#: The bridge's log() prefixes an ISO timestamp; display cleaning
#: strips it (and the [bridge] tag) from lines shown to the owner.
_TS_PREFIX_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?"
    r"(?:Z|[+-]\d{2}:?\d{2})?\s+")

#: Bounded waits for Devon's self-provisioning: installing the
#: bridge's npm packages gets five minutes; installing Node.js
#: itself (a ~30 MB download plus a system installer) gets ten.
BRIDGE_DEPS_TIMEOUT_S = 300.0
NODE_INSTALL_TIMEOUT_S = 600.0

#: The Node.js LTS the self-installer falls back to when winget
#: cannot do it: a version-pinned official dist build (v22 Jod).
NODE_LTS_VERSION = "22.14.0"
NODE_MSI_URL = (f"https://nodejs.org/dist/v{NODE_LTS_VERSION}/"
                f"node-v{NODE_LTS_VERSION}-x64.msi")


#: How long the bridge-program probe (``--version``) may take
#: before the Go rung is declared not-runnable on this machine.
BRIDGE_PROBE_TIMEOUT_S = 10.0


def bridge_binary_name(os_name: str | None = None) -> str:
    """The committed bridge program for a platform: the Windows
    build for the EC2 host, the Linux build everywhere else.
    (Termux/arm64 is a later rung — not built yet.)"""
    return "whatsapp-bridge.exe" if (os_name or os.name) == "nt" \
        else "whatsapp-bridge-linux"


def bridge_binary_path(repo_root: str | Path | None = None,
                       os_name: str | None = None) -> Path:
    """``<repo>/bridge/bin/<binary>`` — the Go bridge is ONE
    self-contained program per platform.  Wave 63: it is no
    longer committed to git (~64 MB of binaries); Devon provisions
    it into this same path from the sha256-pinned GitHub Release
    artifact or by building from source
    (``nomorals.bridge_artifacts``)."""
    root = Path(repo_root) if repo_root is not None else Path(
        __file__).resolve().parents[2]
    return root / "bridge" / "bin" / bridge_binary_name(os_name)


def _binary_missing_message(binary: str | Path,
                            attempts: list[str] | None = None) -> str:
    tried = ""
    if attempts:
        tried = (" Devon already tried to provision it: "
                 + "; ".join(attempts) + ".")
    return (
        "WhatsApp pairing is unavailable on this machine: the "
        f"bridge program is missing ({binary}). It is one "
        "self-contained file, provisioned from the pinned "
        "release artifact or built from source — it no longer "
        "ships inside the git repo, so re-pulling will not "
        f"restore it.{tried} Say 'update' (or run /pair again) "
        "and Devon re-provisions the bridge herself — no host "
        "commands for you. Telegram pairing does not need the "
        "bridge and still works.")


def _binary_probe_failed_message(binary: str | Path,
                                 detail: str) -> str:
    return (
        "WhatsApp pairing is unavailable on this machine: the "
        f"bridge program exists but does not run here "
        f"({detail}) — {binary}. It is one self-contained file; "
        "if it was damaged, say 'update' (or run /pair again) "
        "and Devon replaces it with the verified release "
        "artifact herself. Telegram pairing "
        "does not need the bridge and still works.")


def _default_probe_runner(binary: str) -> tuple[int, str]:
    """Run the bridge program's ``--version`` once: exit code +
    combined output.  Never raises — a spawn failure is a probe
    failure with the OS error as its text."""
    try:
        done = subprocess.run(
            [binary, "--version"], capture_output=True, text=True,
            timeout=BRIDGE_PROBE_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - the failure IS the
        return 1, f"{type(exc).__name__}: {exc}"  # probe's answer
    return done.returncode, (done.stdout or "") + (done.stderr
                                                  or "")


class PairingStoreError(RuntimeError):
    """The registry file exists but cannot be read — never a reset."""


class PairingUnavailable(RuntimeError):
    """WhatsApp pairing cannot run on this machine right now — the
    message IS the user-facing guidance (what is missing, how to
    fix it), so surfaces render it as a plain reply, never as a
    traceback digest.  Raised BEFORE any account record claims to
    be pairing, so the pool never shows a phantom session."""


#: The one plain sentence every surface may show when the bridge
#: cannot launch for want of Node.js.
NODE_MISSING_MESSAGE = (
    "WhatsApp pairing needs Node.js on this machine — no node "
    "executable was found in PATH or in the standard install "
    "locations. Install Node.js LTS (https://nodejs.org) and run "
    "/pair again. Telegram pairing does not need Node and still "
    "works.")


class NodeProvisionFailed(RuntimeError):
    """Devon tried to install Node.js herself and every route
    failed.  ``attempts`` is the plain list of what was tried and
    how each route ended — the supervisor folds it into the
    PairingUnavailable guidance, so the owner is pinged only at
    this genuine wall, with the receipts attached."""

    def __init__(self, attempts: list[str]) -> None:
        self.attempts = list(attempts)
        super().__init__("; ".join(self.attempts))


def _node_install_failed_message(attempts: list[str]) -> str:
    """PairingUnavailable text for a machine with no node where
    the self-install was attempted and failed: what was tried is
    stated, because 'install Node' as a bare chore is exactly
    what the self-provisioning doctrine forbids handing back."""
    tried = "; ".join(attempts) if attempts else \
        "no install route applies on this machine"
    return (
        "WhatsApp pairing needs Node.js on this machine. Devon "
        f"tried to install it herself and could not: {tried}. "
        "Install Node.js LTS (https://nodejs.org) by hand and "
        "run /pair again. Telegram pairing does not need Node "
        "and still works.")


def _output_tail(output: str, limit: int = 280) -> str:
    """The last meaningful lines of a captured command output,
    trimmed for a chat reply — enough to name the failure,
    never a dump."""
    lines = [ln.strip() for ln in (output or "").splitlines()
             if ln.strip()]
    tail = " · ".join(lines[-3:]) if lines else "no output"
    if len(tail) > limit:
        tail = "…" + tail[-(limit - 1):]
    return tail


def _run_capture(argv: list[str], cwd: str | Path | None,
                 timeout: float) -> tuple[int, str]:
    """Run a provisioning command to completion, output captured.
    TimeoutExpired and OSError propagate — callers turn them
    into named attempts / guidance."""
    done = subprocess.run(
        argv, cwd=str(cwd) if cwd else None,
        capture_output=True, text=True, timeout=timeout)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _default_deps_runner(argv: list[str],
                         cwd: Path) -> tuple[int, str]:
    return _run_capture(argv, cwd, BRIDGE_DEPS_TIMEOUT_S)


def _default_install_runner(argv: list[str],
                            cwd: Path | None) -> tuple[int, str]:
    return _run_capture(argv, cwd, NODE_INSTALL_TIMEOUT_S)


def _download_file(url: str, dest: Path) -> None:
    import urllib.request

    req = urllib.request.Request(
        url, headers={"User-Agent": "devon-pairing"})
    with urllib.request.urlopen(req, timeout=180) as resp, \
            open(dest, "wb") as fh:
        shutil.copyfileobj(resp, fh)


def provision_node(*, env: dict | None = None,
                   platform: str | None = None,
                   home: str | Path | None = None,
                   runner: Callable[..., tuple[int, str]] | None
                   = None,
                   downloader: Callable[[str, Path], None] | None
                   = None,
                   resolver: Callable[..., str | None] | None
                   = None,
                   euid: Any = None) -> str:
    """Install Node.js on this machine — Devon's job, not a chore
    handed to the owner (self-provisioning doctrine).

    Routes, in order.  Windows: winget when it resolves, then the
    official version-pinned LTS MSI run silently.  POSIX: Termux
    ``pkg`` on a Termux profile (no root needed); ``apt-get`` only
    when the process already runs as root — without privilege the
    route is SKIPPED and recorded, never a sudo prompt.  After
    any successful install the node ladder is re-resolved (the
    MSI lands in C:\\Program Files\\nodejs, ladder location #1)
    and the found path returned.  Every route that fails or does
    not apply is recorded; when none lands a node,
    NodeProvisionFailed carries the attempts.  ``runner`` /
    ``downloader`` / ``resolver`` / ``euid`` are injectable so
    tests stage whole machines — no real install ever runs in a
    test."""
    env = os.environ if env is None else env
    platform = ("windows" if os.name == "nt" else "posix") \
        if platform is None else platform
    home = Path.home() if home is None else Path(home)
    runner = runner or _default_install_runner
    downloader = downloader or _download_file
    resolver = resolver or resolve_node
    attempts: list[str] = []

    def _reresolve() -> str | None:
        try:
            return resolver("", env=env, platform=platform,
                            home=home)
        except Exception:  # noqa: BLE001 - a resolver quirk is
            return None     # not an install verdict

    def _attempt(label: str, argv: list[str]) -> str | None:
        try:
            rc, output = runner(argv, None)
        except subprocess.TimeoutExpired:
            attempts.append(
                f"{label} timed out after "
                f"{NODE_INSTALL_TIMEOUT_S:.0f}s")
            return None
        except OSError as exc:  # noqa: BLE001 - named attempt
            attempts.append(f"{label} could not run ({exc})")
            return None
        if rc != 0:
            attempts.append(
                f"{label} failed (exit {rc}): "
                f"{_output_tail(output)}")
            return None
        found = _reresolve()
        if found:
            return found
        attempts.append(
            f"{label} ran, but node is still not in PATH or any "
            "standard install location")
        return None

    if platform.startswith("win"):
        winget = shutil.which("winget", path=env.get("PATH"))
        if winget:
            found = _attempt(
                "winget install of Node.js LTS "
                "(OpenJS.NodeJS.LTS)",
                [winget, "install", "-e", "--id",
                 "OpenJS.NodeJS.LTS",
                 "--accept-source-agreements",
                 "--accept-package-agreements"])
            if found:
                return found
        else:
            attempts.append("winget is not available on this "
                            "machine")
        label = (f"the official Node.js installer "
                 f"(node-v{NODE_LTS_VERSION}-x64.msi)")
        msi = Path(tempfile.gettempdir()) / \
            f"node-v{NODE_LTS_VERSION}-x64.msi"
        try:
            downloader(NODE_MSI_URL, msi)
        except Exception as exc:  # noqa: BLE001 - named attempt
            attempts.append(
                f"{label} could not be downloaded ({exc})")
        else:
            found = _attempt(
                label, ["msiexec", "/i", str(msi), "/quiet",
                        "/norestart"])
            if found:
                return found
    else:
        prefix = env.get("PREFIX", "")
        if prefix.startswith("/data/data/com.termux") \
                or "TERMUX_VERSION" in env:
            pkg = shutil.which("pkg", path=env.get("PATH"))
            if pkg:
                found = _attempt(
                    "pkg install of nodejs",
                    [pkg, "install", "-y", "nodejs"])
                if found:
                    return found
            else:
                attempts.append("pkg is not available on this "
                                "machine")
        apt = shutil.which("apt-get", path=env.get("PATH"))
        if apt:
            uid = euid() if callable(euid) else euid
            if uid is None and hasattr(os, "geteuid"):
                uid = os.geteuid()
            if uid == 0:
                found = _attempt(
                    "apt-get install of nodejs",
                    [apt, "install", "-y", "nodejs"])
                if found:
                    return found
            else:
                attempts.append(
                    "apt-get install was skipped: Devon is not "
                    "running as root and never asks for a sudo "
                    "password")
    if not attempts:
        attempts.append("no install route applies on this machine")
    raise NodeProvisionFailed(attempts)


def _node_ladder_paths(env: dict, platform: str,
                       home: Path) -> list[Path]:
    """Absolute node candidates outside PATH, most standard first.

    Windows: the nodejs.org installer dirs, the per-user install,
    nvm-windows' ``current`` dir and the ``NVM_SYMLINK`` target.
    POSIX: system package dirs, the nvm shim under the user's
    home, and Termux's prefix (Devon also lives on phones)."""
    if platform.startswith("win"):
        out: list[Path] = []
        pf = env.get("ProgramFiles")
        if pf:
            out.append(Path(pf) / "nodejs" / "node.exe")
        pfx = env.get("ProgramFiles(x86)")
        if pfx:
            out.append(Path(pfx) / "nodejs" / "node.exe")
        local = env.get("LOCALAPPDATA")
        if local:
            out.append(Path(local) / "Programs" / "nodejs"
                       / "node.exe")
        appdata = env.get("APPDATA")
        if appdata:
            out.append(Path(appdata) / "nvm" / "current"
                       / "node.exe")
        symlink = env.get("NVM_SYMLINK")
        if symlink:
            out.append(Path(symlink) / "node.exe")
        return out
    return [
        Path("/usr/local/bin/node"),
        Path("/usr/bin/node"),
        home / ".nvm" / "current" / "bin" / "node",
        Path("/data/data/com.termux/files/usr/bin/node"),
    ]


def resolve_node(explicit: str = "", *,
                 env: dict | None = None,
                 platform: str | None = None,
                 home: str | Path | None = None,
                 ladder: list[Path] | None = None) -> str | None:
    """Resolve the node executable the bridge will launch with.

    An explicit (non-default) ``explicit`` wins outright: it is
    used when it names a real file or resolves on PATH, and the
    resolution fails (None) when it does not — a configured node
    that does not exist is a configuration fact to report, not a
    reason to silently fall back.  Otherwise: ``node`` on PATH,
    then the platform install ladder.  Returns an absolute path,
    or None when this machine has no node anywhere we looked —
    the caller turns that into PairingUnavailable guidance.
    ``env`` / ``platform`` / ``home`` / ``ladder`` are injectable
    so tests can stage a whole machine in a tmp dir."""
    env = os.environ if env is None else env
    explicit = (explicit or "").strip()
    if explicit and explicit != "node":
        if Path(explicit).is_file():
            return str(Path(explicit).absolute())
        return shutil.which(explicit, path=env.get("PATH"))
    found = shutil.which("node", path=env.get("PATH"))
    if found:
        return found
    if ladder is None:
        platform = ("windows" if os.name == "nt" else "posix") \
            if platform is None else platform
        home = Path.home() if home is None else Path(home)
        ladder = _node_ladder_paths(env, platform, home)
    for cand in ladder:
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def resolve_npm(node_path: str = "", *,
                env: dict | None = None) -> str | None:
    """Resolve npm for the bridge dependency install: beside the
    resolved node binary first (npm.cmd / npm.exe / npm — the
    nodejs.org installers always ship npm next to node), then
    PATH.  None when this machine has no npm anywhere we looked."""
    env = os.environ if env is None else env
    node_path = (node_path or "").strip()
    if node_path:
        bindir = Path(node_path).parent
        for name in ("npm.cmd", "npm.exe", "npm"):
            cand = bindir / name
            try:
                if cand.is_file():
                    return str(cand)
            except OSError:
                continue
    return shutil.which("npm", path=env.get("PATH"))


def _clean_bridge_line(line: str) -> str:
    """A bridge output line as the owner should see it: no ISO
    timestamp, no [bridge] tag, no surrounding whitespace."""
    text = _TS_PREFIX_RE.sub("", (line or "").strip())
    if text.startswith("[bridge]"):
        text = text[len("[bridge]"):].strip()
    return text


def _trim_line(text: str, limit: int = 220) -> str:
    if len(text) > limit:
        return text[:limit - 1].rstrip() + "…"
    return text


def _pick_error_line(lines: list[str]) -> str:
    """The one bridge line that names why the process died —
    the module-resolution error when there is one (a fresh
    checkout's missing node_modules speaks exactly this), else
    the last Error line, else the last line that is not stack
    noise.  Cleaned and trimmed; '' when nothing speaks."""
    cleaned = [c for c in (_clean_bridge_line(ln) for ln in lines)
               if c]
    for cand in reversed(cleaned):
        if "Cannot find module" in cand \
                or "Cannot find package" in cand:
            return _trim_line(cand)
    for cand in reversed(cleaned):
        if cand.startswith("panic:"):
            return _trim_line(cand)
    for cand in reversed(cleaned):
        if cand.startswith("Error"):
            return _trim_line(cand)
    for cand in reversed(cleaned):
        if cand.startswith(("at ", "goroutine ", "node:",
                            "Node.js v")):
            continue
        return _trim_line(cand)
    return ""


def account_id_for(platform: str, identity: str) -> str:
    slug = _ACCOUNT_ID_RE.sub("-", identity.strip().lower()).strip("-")
    return f"{platform}:{slug}"


#: Personal-surface toggles every account carries (§15 slices 2–3,
#: plus the presence pack).  All default OFF — the owner enables
#: each surface per account; Devon never starts saving a man's
#: statuses, holding his account online, or reading his contacts'
#: statuses as him because a default said so.  The chat & privacy
#: wave (FEI gap wave F) added four more, same law: status_react
#: (react to contacts' statuses as him), anticall (reject WhatsApp
#: calls as him), antitag (DM him when a group message mass-tags
#: him) and antiedit (edit recovery — the recovery organ's edit
#: half; it shares the antidelete message cache, so observe gates
#: read antidelete OR antiedit and delete recovery itself stays
#: antidelete's).  The presence-parity wave added two more, same
#: law: autoread (mark incoming DMs read as him, exactly once per
#: message) and autotyping (show a typing pulse in a DM when a
#: message lands, throttled per chat).  The autodl wave added
#: one more, same law: autodl (a supported media link posted
#: in a DM or group on his account is downloaded and the file
#: sent back into that chat, exactly once per link).
PERSONAL_TOGGLES = ("status_saving", "view_once", "antidelete",
                    "always_online", "status_viewing",
                    "status_react", "anticall", "antitag",
                    "antiedit", "autoread", "autotyping", "autodl",
                    "autoreact", "pmblocker", "autobio")
#: message lands, throttled per chat).  The autovv wave added
#: one more, same law: autovv (an incoming view-once is captured
#: and forwarded to the owner's self-chat exactly once, sender
#: name only — never a phone number or group title).
PERSONAL_TOGGLES = ("status_saving", "view_once", "antidelete",
                    "always_online", "status_viewing",
                    "status_react", "anticall", "antitag",
                    "antiedit", "autoread", "autotyping", "autovv")

#: Two-letter codes for the twelve toggles, used where the full name
#: cannot ride: the /pair toggle buttons carry the toggle in their
#: callback data, and the full "pair toggle <id> <name> <on|off>"
#: payload is 51 bytes for a real account — over Telegram's 47-byte
#: callback budget — so the button silently vanished (and the /pair
#: summary itself died on the over-long payload wherever the
#: per-button skip did not run). The code keeps every payload under
#: the budget for any E.164 number (worst case 43 bytes). The toggle
#: handler expands a code back to the full name; the typed command
#: still takes the full name, and an unknown code fails loudly at
#: set_toggle. The user never sees the code: the button label
#: still shows the full toggle name.
TOGGLE_SHORT_CODES = {
    "status_saving": "ss", "view_once": "vo", "antidelete": "ad",
    "always_online": "ao", "status_viewing": "sv",
    "status_react": "sr", "anticall": "ac", "antitag": "at",
    "antiedit": "ae", "autoread": "ar", "autotyping": "tp",
    "autodl": "dl",
    "autoreact": "rx", "pmblocker": "pb", "autobio": "ab",
    "autovv": "av",
}

#: Reverse of TOGGLE_SHORT_CODES: two-letter code -> full toggle name.
TOGGLE_SHORT_NAMES = {v: k for k, v in TOGGLE_SHORT_CODES.items()}


def default_toggles() -> dict[str, bool]:
    return {name: False for name in PERSONAL_TOGGLES}


@dataclass
class AccountRecord:
    id: str
    platform: str            # "whatsapp" | "telegram"
    identity: str            # WA: international digits; TG: user id/phone
    label: str = ""
    #: The WhatsApp-side outcome of the account's label (D5): "" =
    #: no label was ever named; "pending" = named at link time, not
    #: yet applied to WhatsApp; "set" = the bridge confirmed the
    #: label definition (its id in ``label_id``); "failed" = the last
    #: attempt was refused, the reason in ``label_error``.  Additive
    #: with defaults — registries written before this field load
    #: unchanged, exactly like ``last_error`` above.
    label_state: str = ""
    #: The last refusal for the account's label, in the bridge's own
    #: words ("labels are a Business feature …") — '' when the label
    #: is unattempted or set.
    label_error: str = ""
    #: The WhatsApp label definition's id once the bridge has minted
    #: (or reused) one: a later rename reuses THIS definition (an
    #: edit with the same id + the new name) instead of minting a
    #: duplicate, and carries the definition's current color.
    label_id: str = ""
    creds_dir: str = ""      # WA: this account's bridge creds directory
    port: int = 0            # WA: this account's bridge port
    status: str = "registered"   # registered|pairing|linked|down|stopped
    created_at: float = 0.0
    last_seen: float = 0.0
    # ── slices 2–3 ──
    session_path: str = ""   # TG: Telethon session file stem (no suffix)
    remote_id: str = ""      # TG: numeric user id once linked
    primary: bool = False    # routing: the platform's named default
    toggles: dict[str, bool] = field(default_factory=default_toggles)
    # ── bridgefix ──
    #: The last bridge failure in plain words ("bridge exited:
    #: Error: Cannot find package …", "WhatsApp refused the code
    #: request: …").  Additive with a default — registries written
    #: before this field load unchanged, and older code reading a
    #: newer file filters it out (from_dict keeps known keys).
    last_error: str = ""
    # ── chat & privacy wave (FEI gap wave F) ──
    #: The emoji the status_react toggle reacts with, per account
    #: (the owner's pick, set by /statusreact emoji).  Additive
    #: with a default, exactly like last_error above.
    status_react_emoji: str = "❤️"
    # ── expression completion (2026-11-07) ──
    #: Status reactions ROTATE (owner order: not one fixed ❤️ on
    #: every status).  ``status_react_rotate`` is the mode — ON
    #: draws each reaction from the rotation pool (her custom
    #: set ∪ the account's own additions ∪ the built-in pool);
    #: /statusreact emoji PINS one emoji and turns rotation off.
    #: ``status_react_pool`` holds the account's own additions;
    #: ``status_react_cursor`` / ``status_react_last`` are the
    #: rotation state (the walk position + the last face used,
    #: so no status ever gets the same face twice in a row).
    #: All additive with defaults, exactly like the fields above.
    status_react_rotate: bool = True
    status_react_pool: list = field(default_factory=list)
    status_react_cursor: int = 0
    status_react_last: str = ""
    #: Anticall video (peer-parity upgrade): the owner's chosen
    #: clip for incoming WhatsApp calls, per account —
    #: {"path", "kind", "source_id", "set_at"} or {} when none
    #: is chosen.  Additive with a default, exactly like the
    #: fields above: older registries load unchanged, and the
    #: clip is only ever STREAMED when a bridge verb that can
    #: answer+stream a call actually exists (none does today —
    #: both engines are reject-only), otherwise the call route
    #: names that limit and falls back to reject + notify.
    anticall_video: dict = field(default_factory=dict)

    def toggle(self, name: str) -> bool:
        return bool((self.toggles or {}).get(name, False))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AccountRecord":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


#: The built-in status-reaction pool — warm, ordinary faces a
#: person would actually tap on a friend's status.  The full
#: rotation pool is this ∪ the account's own additions ∪ HER
#: custom emoji set (expression completion, 2026-11-07).
STATUS_REACT_BUILTIN_POOL: tuple[str, ...] = (
    "❤️", "🔥", "🙌", "💯", "😍", "🤩", "✨", "👏",
    "💪", "🎉", "😂", "🫶", "😮", "👍", "🥰", "🙏",
)


def status_react_pool_for(rec: AccountRecord,
                          custom: Any = ()) -> list[str]:
    """The account's full rotation pool, in draw order: her
    custom set first (her signature leads), then the account's
    own additions, then the built-in pool — deduped, order
    preserved, empties dropped.  The pinned emoji is always a
    member (it is the pool of one when rotation is off)."""
    pool: list[str] = []
    for source in (custom, list(rec.status_react_pool or []),
                   STATUS_REACT_BUILTIN_POOL,
                   [rec.status_react_emoji or "❤️"]):
        for emoji in source or ():
            emoji = str(emoji or "").strip()
            if emoji and emoji not in pool:
                pool.append(emoji)
    return pool or ["❤️"]


def status_react_pick(rec: AccountRecord,
                      custom: Any = ()) -> tuple[str, int]:
    """The next status-reaction emoji for this account, as
    ``(emoji, new_cursor)`` — a PEEK: nothing mutates; the
    caller commits cursor + last onto the record only when the
    reaction actually lands (a miss stays unreacted AND
    un-rotated).  Rotation off → the pinned emoji.  Rotation
    on → the walk advances from the cursor, skipping the last
    face used, so consecutive statuses never repeat a face
    while the pool holds more than one."""
    pinned = str(rec.status_react_emoji or "❤️")
    if not rec.status_react_rotate:
        return pinned, int(rec.status_react_cursor or 0)
    pool = status_react_pool_for(rec, custom)
    if len(pool) == 1:
        return pool[0], 0
    start = int(rec.status_react_cursor or 0) % len(pool)
    idx = start
    while pool[idx] == str(rec.status_react_last or ""):
        idx = (idx + 1) % len(pool)
    return pool[idx], (idx + 1) % len(pool)


def label_state_line(rec: AccountRecord) -> str:
    """One shared line for an account's label state (D5) — the
    wording every surface (chat /pair, the pairing page, the web
    state) uses, so the label's fate never reads differently in
    two places.  "" when the account was never named: an unnamed
    account has no label story to tell."""
    label = (rec.label or "").strip()
    if not label:
        return ""
    state = (rec.label_state or "").strip().lower()
    if state == "set":
        return f"label “{label}” — set in WhatsApp"
    if state == "failed":
        reason = (rec.label_error or "").strip()
        line = f"label “{label}” — WhatsApp refused it"
        return f"{line}: {reason}" if reason else line
    if state == "pending":
        return (f"label “{label}” — pending, applies in WhatsApp "
                "when the account links")
    return f"label “{label}”"


class PairingRegistry:
    """The durable account registry (one JSON file, atomic writes)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._accounts: dict[str, AccountRecord] = {}
        #: Owner stop orders, per platform: platform → when the
        #: owner stopped it.  An account's liveness (linked, bridge
        #: running) is a fact about the pool; this is a fact about
        #: the OWNER's intent, and the two must never be conflated —
        #: the WhatsApp live-attach reconcile resurrecting a surface
        #: the owner had /stop'd (2026-11-04) is what happens when
        #: the reconcile can only see the pool.  Additive top-level
        #: payload key: registries written before it load with no
        #: stops recorded, and older code reading a newer file
        #: ignores it (only "accounts" is ever required).
        self._owner_stopped: dict[str, float] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            rows = data.get("accounts") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                raise ValueError("registry has no accounts list")
            for row in rows:
                rec = AccountRecord.from_dict(row)
                self._accounts[rec.id] = rec
            stops = data.get("owner_stopped")
            if isinstance(stops, dict):
                for platform, ts in stops.items():
                    try:
                        self._owner_stopped[str(platform).strip(
                            ).lower()] = float(ts)
                    except (TypeError, ValueError):
                        continue
        except Exception as exc:  # noqa: BLE001 - quarantine, never reset
            aside = self.path.with_suffix(
                f".corrupt-{int(time.time())}.json")
            try:
                os.replace(self.path, aside)
            except OSError:
                aside = self.path  # type: ignore[assignment]
            raise PairingStoreError(
                f"paired-account registry unreadable ({exc}); "
                f"original moved to {aside} — no accounts were "
                "forgotten silently") from exc

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"accounts": [r.to_dict() for r in
                                sorted(self._accounts.values(),
                                       key=lambda r: r.created_at)],
                   "owner_stopped": dict(self._owner_stopped)}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def upsert(self, rec: AccountRecord) -> AccountRecord:
        with self._lock:
            self._accounts[rec.id] = rec
            self._save()
            return rec

    def get(self, account_id: str) -> AccountRecord | None:
        with self._lock:
            return self._accounts.get(account_id)

    def remove(self, account_id: str) -> bool:
        with self._lock:
            if account_id not in self._accounts:
                return False
            del self._accounts[account_id]
            self._save()
            return True

    def all(self) -> list[AccountRecord]:
        with self._lock:
            return sorted(self._accounts.values(),
                          key=lambda r: r.created_at)

    def set_status(self, account_id: str, status: str) -> None:
        with self._lock:
            rec = self._accounts.get(account_id)
            if rec is None:
                return
            rec.status = status
            rec.last_seen = time.time()
            self._save()

    def set_error(self, account_id: str, message: str) -> None:
        """Record (or clear, with '') the account's last bridge
        failure in plain words.  Deliberately separate from
        set_status: an error is evidence about the last attempt,
        not a lifecycle state, and it must not bump last_seen."""
        with self._lock:
            rec = self._accounts.get(account_id)
            if rec is None or rec.last_error == message:
                return
            rec.last_error = message
            self._save()

    def set_owner_stopped(self, platform: str, stopped: bool) -> None:
        """Record (or clear) the owner's explicit stop order for a
        platform.  Set by every owner stop path (/stop <platform>,
        /pair stop) and cleared by every owner start path — the
        durable intent the live-attach reconcile must honor so an
        owner's /stop STICKS across beats and restarts instead of
        being silently undone the next time the pool looks live.
        Persisted with the registry; a no-op write is skipped."""
        platform = (platform or "").strip().lower()
        if not platform:
            return
        with self._lock:
            if stopped:
                if platform not in self._owner_stopped:
                    self._owner_stopped[platform] = time.time()
                    self._save()
            elif platform in self._owner_stopped:
                del self._owner_stopped[platform]
                self._save()

    def owner_stopped(self, platform: str) -> bool:
        """True while an owner stop order stands for *platform*."""
        with self._lock:
            return (platform or "").strip().lower() in \
                self._owner_stopped

    def accounts_for(self, platform: str) -> list[AccountRecord]:
        with self._lock:
            return [r for r in self.all() if r.platform == platform]

    def set_toggles(self, account_id: str, **kw: bool) -> AccountRecord:
        """Flip personal-surface toggles on one account.  Unknown
        toggle names raise — a typo must never read as success."""
        unknown = set(kw) - set(PERSONAL_TOGGLES)
        if unknown:
            raise ValueError(
                f"unknown personal toggle(s): {', '.join(sorted(unknown))} "
                f"— known: {', '.join(PERSONAL_TOGGLES)}")
        with self._lock:
            rec = self._accounts.get(account_id)
            if rec is None:
                raise ValueError(f"no paired account {account_id}")
            toggles = default_toggles()
            toggles.update(rec.toggles or {})
            toggles.update({k: bool(v) for k, v in kw.items()})
            rec.toggles = toggles
            self._save()
            return rec

    def set_primary(self, account_id: str) -> AccountRecord:
        """Name one account its platform's routing default.  Exactly
        one primary per platform — setting a new one clears the old."""
        with self._lock:
            rec = self._accounts.get(account_id)
            if rec is None:
                raise ValueError(f"no paired account {account_id}")
            for other in self._accounts.values():
                if other.platform == rec.platform:
                    other.primary = other.id == rec.id
            self._save()
            return rec

    def set_label(self, account_id: str, label: str) -> AccountRecord:
        """Name (or rename) an account's label — the EXPLICIT rename
        (D5: ``/pair rename``, the web ``rename`` action, the
        ``whatsapp_account_label`` tool).  The only path that ever
        overwrites an existing label: a re-pair keeps the old one
        unless it routes here.  The definition id is KEPT, so the
        rename reuses the WhatsApp definition instead of minting a
        duplicate; the state goes back to "pending" (the new name
        still has to land in WhatsApp) and any old refusal clears.
        Empty names and unknown accounts raise — a typo must never
        read as success."""
        clean = (label or "").strip()
        if not clean:
            raise ValueError(
                "a label needs a name — /pair rename <id> <label>")
        with self._lock:
            rec = self._accounts.get(account_id)
            if rec is None:
                raise ValueError(f"no paired account {account_id}")
            rec.label = clean
            if rec.platform == "whatsapp":
                # WhatsApp only: the new name still has to land in
                # WhatsApp (state "pending", old refusal cleared).
                # Telegram has no WhatsApp-side application, so its
                # label state stays empty — the name IS the story.
                rec.label_state = "pending"
                rec.label_error = ""
            self._save()
            return rec

    def set_label_outcome(self, account_id: str, state: str, *,
                          label_id: str | None = None,
                          error: str = "") -> AccountRecord | None:
        """Record the WhatsApp-side outcome of the account's label
        (D5): "set" with the definition's id, or "failed" with the
        refusal in plain words.  None when the account is gone —
        the caller already decided what that means."""
        with self._lock:
            rec = self._accounts.get(account_id)
            if rec is None:
                return None
            rec.label_state = state
            if label_id is not None:
                rec.label_id = label_id
            rec.label_error = error or ""
            self._save()
            return rec


def select_account(rows: list[AccountRecord],
                   account_id: str = "") -> AccountRecord | None:
    """Pick the speaking account from one platform's records.

    The selection every routing consumer shares: an explicit id wins
    (and must be among ``rows``); otherwise the account the owner
    named primary; otherwise the earliest-created LINKED account
    (first-connected); otherwise the earliest-registered account;
    otherwise None — the platform has no paired account and callers
    must say so, never silently borrow another platform's session.
    ``rows`` must arrive in registry order (created_at ascending).
    """
    if not rows:
        return None
    if account_id:
        for rec in rows:
            if rec.id == account_id:
                return rec
        return None
    for rec in rows:
        if rec.primary:
            return rec
    for rec in rows:
        if rec.status == "linked":
            return rec
    return rows[0]


def resolve_account(registry: PairingRegistry, platform: str,
                    account_id: str = "") -> AccountRecord | None:
    """The routing primitive (§15 slice 3): which account speaks for
    a platform — see :func:`select_account` for the order."""
    return select_account(registry.accounts_for(platform), account_id)


def same_session_path(a: str | Path, b: str | Path) -> bool:
    """True when two session paths name the same file: the
    live-attach reconciles compare the adapter's serving session
    against the resolved account's session file, and the two arrive
    in different spellings (a ``settings.resolve`` absolute path, a
    pairer stem, a test tmp path).  Empty never matches."""
    from pathlib import Path as _Path

    left, right = str(a or ""), str(b or "")
    if not left or not right:
        return False
    return _Path(left).expanduser().resolve() == \
        _Path(right).expanduser().resolve()


def registry_path_for(workspace_dir: str | Path) -> Path:
    """Where the durable registry lives under a workspace — the one
    path derivation, shared with :func:`default_supervisor`."""
    return (Path(workspace_dir) / "data" / "social"
            / "paired_accounts.json")


@dataclass(frozen=True)
class RegistrySnapshot:
    """One read-only pass over the registry file (WS3 P3).

    For consumers that must consult pairing truth — is an account
    paired? is the platform under the owner's standing stop? —
    WITHOUT constructing a :class:`PairingRegistry`: a second live
    instance would hold a stale in-memory copy of the stop state and
    its load path quarantines an unreadable file aside. A snapshot is
    fresh bytes on every read and never writes anything.

    ``error`` is non-empty when the file exists but could not be
    read as a registry: consumers must fail CLOSED on it (an
    unreadable registry is never read as "no stops, no accounts").
    A MISSING file is not an error — it is the registry's own empty
    state, exactly as :meth:`PairingRegistry._load` treats it.
    """

    accounts: tuple[AccountRecord, ...] = ()
    owner_stopped: frozenset[str] = frozenset()
    error: str = ""

    def records(self, platform: str) -> list[AccountRecord]:
        key = (platform or "").strip().lower()
        rows = [r for r in self.accounts if r.platform == key]
        rows.sort(key=lambda r: r.created_at)
        return rows


def read_registry_snapshot(path: str | Path) -> RegistrySnapshot:
    """Read the registry file read-only into a :class:`RegistrySnapshot`.

    Never constructs a registry, never writes, never quarantines.
    Structural damage (bad JSON, no accounts list, an unparseable
    row) yields an error snapshot — the same fail-closed posture the
    registry itself takes, minus the file move.
    """
    p = Path(path)
    if not p.exists():
        return RegistrySnapshot()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        rows = data.get("accounts") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError("registry has no accounts list")
        accounts = tuple(AccountRecord.from_dict(row) for row in rows)
        stopped: set[str] = set()
        raw_stops = data.get("owner_stopped")
        if isinstance(raw_stops, dict):
            for platform in raw_stops:
                stopped.add(str(platform).strip().lower())
        return RegistrySnapshot(accounts=accounts,
                                owner_stopped=frozenset(stopped))
    except Exception as exc:  # noqa: BLE001 - verdict, not crash
        return RegistrySnapshot(
            error=f"the paired-account registry could not be read ({exc})")


#: /pair verdict evidence (2026-11-08): for these toggles a
#: bare "✓ live" must carry the organ's last-activity fact —
#: the label for a toggle WITH journal activity, and the words
#: that replace the naked check when it has produced NOTHING
#: ever.  The owner's vault was completely empty while /pair
#: called view_once live: toggle-on + bridge-connected was
#: the whole verdict, and a dead organ read identical to a
#: working one.
_ACTIVITY_LABELS: dict[str, tuple[str, str]] = {
    "view_once": ("last capture", "NO capture ever recorded"),
    "status_saving": ("last save", "nothing ever saved"),
    "status_viewing": ("last view landed",
                       "NO view ever landed"),
    "status_react": ("last reaction", "NO reaction ever landed"),
    "autoread": ("last read receipt", "NO read receipt ever landed"),
    "autotyping": ("last typing pulse", "NO typing pulse ever landed"),
    "autodl": ("last auto-download", "NO auto-download ever landed"),
    "autovv": ("last self-chat forward",
               "NO self-chat forward ever landed"),
}


def _live_with_evidence(name: str,
                        activity: dict[str, float] | None) -> str:
    """The verdict for *name* on the evidence-bearing toggles.

    "✓ live" is EARNED: it prints only with a landed-activity
    timestamp behind it ("✓ live · last capture 08 Nov 12:23").
    A toggle whose organ has never produced anything — or a
    caller that cannot see the journal at all — reads as what
    it is: on, and unproven.  The previous form led with the
    checkmark and trailed the confession ("✓ live · NO capture
    ever recorded"), so a dead organ and a working one opened
    with the same words; for view-once that borrowed verdict
    sat over a vault that had never held a single capture.
    Non-evidence toggles keep the plain verdict: for them
    "live" is the attachment fact the caller already proved,
    not an organ output."""
    if name not in _ACTIVITY_LABELS:
        return "✓ live"
    label, none_words = _ACTIVITY_LABELS[name]
    if activity is None:
        return "on · unproven — no journal evidence in reach"
    ts = float(activity.get(name) or 0.0)
    if ts:
        when = time.strftime("%d %b %H:%M", time.localtime(ts))
        return f"✓ live · {label} {when}"
    if name == "view_once":
        # Middle state (2026-11-12 view-once diagnostic):
        # arrivals were observed but none ever saved — the
        # organ sees the photos and loses them.  "NO capture
        # ever recorded" alone reads as "nothing ever arrived",
        # which is the exact lie the second live failure told.
        arrival = float(activity.get("view_once_arrival") or 0.0)
        if arrival:
            when = time.strftime(
                "%d %b %H:%M", time.localtime(arrival))
            return ("on · arrivals seen, none saved — "
                    f"last arrival {when}")
    return f"on · {none_words} — unproven"


def toggle_live_verdicts(rec: AccountRecord, *, stopped: bool,
                         running: bool, attached: bool | None,
                         connected: bool | None,
                         presence_state: str | None = None,
                         status_receipt_mode: str | None = None,
                         activity: dict[str, float] | None = None
                         ) -> dict[str, str]:
    """Per-toggle LIVE verdicts for one account's ON toggles.

    Set-state alone cannot tell "off" from "broken" — the owner's
    2026-11-07 trap: he turned status_viewing / always_online /
    status_react on, the surface was dead, and every display said
    nothing.  A verdict is computed from the legs the CALLER can
    actually see (this function is pure; each /pair surface passes
    its own evidence):

    * ``stopped`` — a standing owner stop for the platform: every
      ON toggle is armed but HELD, and the verdict says so.
    * ``running`` — the supervisor holds a live bridge process
      for this account in the caller's process.
    * ``attached`` / ``connected`` — the conversational adapter
      leg (runtime surfaces only): an adapter attached for THIS
      account (its port), and that adapter connected.  ``None``
      means the caller cannot see this leg (the web rung) and the
      verdict falls back to the process leg.
    * ``presence_state`` — the personal organ's presence truth
      for always_online, when the caller owns the organ.
    * ``status_receipt_mode`` — the last receipt mode the
      status_view bridge reported for this account ("read" /
      "read-self" / "unknown"), when the caller owns the seam
      that learned it.  "read-self" means the account's WhatsApp
      read receipts are OFF: views fire, but WhatsApp downgrades
      every receipt so posters are never notified — the
      status_viewing verdict names the setting (which only the
      owner can flip, in WhatsApp itself) instead of calling
      the toggle live.
    * ``activity`` — the organ's last-activity timestamps per
      toggle, read from the personal vault's journal by the
      caller (``PersonalSurfaces.toggle_activity``).  For the
      evidence-bearing toggles (view_once / status_saving /
      status_viewing / status_react) the checkmark is earned:
      landed activity carries the fact — "✓ live · last
      capture 07 Nov 19:55" — and a toggle with NO recorded
      activity reads "on · NO capture ever recorded —
      unproven", never a check over an organ that has never
      produced anything (the 2026-11-08 empty-vault trap,
      whose first fix still led with "✓ live" and trailed
      the confession).  ``None`` = the caller cannot see the
      journal; an evidence-bearing toggle then reads
      "on · unproven — no journal evidence in reach" rather
      than borrowing the check from set-state + connection.

    Returns {toggle: verdict} for ON toggles only.  A live verdict
    starts "✓ live"; anything else names the reason in plain
    words — set-on-but-not-live is a WARNING, never silence."""
    on = [name for name in PERSONAL_TOGGLES if rec.toggle(name)]
    if not on:
        return {}
    if stopped:
        return {name: ("held — your standing stop for "
                       f"{rec.platform} is in force")
                for name in on}
    if rec.status != "linked":
        reason = f"the account is {rec.status}, not linked"
        return {name: f"⚠ not live — {reason}" for name in on}
    if attached is not None:
        if not attached:
            reason = ("no live chat surface is attached for this "
                      "account in this process")
            return {name: f"⚠ not live — {reason}" for name in on}
        if connected is False:
            reason = "the surface is attached but not connected"
            return {name: f"⚠ not live — {reason}" for name in on}
    elif not running:
        reason = "the bridge process is not running"
        return {name: f"⚠ not live — {reason}" for name in on}
    verdicts: dict[str, str] = {}
    for name in on:
        if name == "status_viewing" \
                and status_receipt_mode == "read-self":
            verdicts[name] = (
                "⚠ on but can't register — WhatsApp read "
                "receipts are OFF on this account (Settings → "
                "Privacy → Read receipts): views fire, but "
                "posters aren't notified")
        elif name == "always_online" and presence_state is not None:
            if presence_state == "online":
                verdicts[name] = "✓ live — presence online"
            elif presence_state:
                verdicts[name] = f"⚠ not live — {presence_state}"
            else:
                verdicts[name] = ("⚠ not live — presence has not "
                                  "been asserted yet; the next "
                                  "housekeeping beat asserts it")
        else:
            verdicts[name] = _live_with_evidence(name, activity)
    return verdicts


#: The honest route limit, named wherever anticall video is
#: shown or a call is routed: neither bridge engine can answer
#: a WhatsApp call or stream media into one today (whatsmeow
#: and Baileys both expose call-offer events + reject only —
#: bridge/call-spike.mjs).  A chosen clip is stored and ready;
#: claiming it streamed would be a fake.
ANTICALL_STREAM_LIMIT = (
    "no bridge route can answer/stream a WhatsApp call yet "
    "(both engines see call offers and can reject only)")


def anticall_video_of(rec: AccountRecord) -> dict[str, Any]:
    """The account's chosen anticall clip, normalized — {} when
    none is chosen or the stored shape is junk (a registry row
    hand-edited into nonsense reads as no clip, never crashes
    a surface)."""
    raw = getattr(rec, "anticall_video", None)
    if not isinstance(raw, dict):
        return {}
    path = str(raw.get("path") or "").strip()
    if not path:
        return {}
    return {"path": path,
            "kind": str(raw.get("kind") or "video"),
            "source_id": str(raw.get("source_id") or ""),
            "set_at": float(raw.get("set_at") or 0.0)}


def anticall_video_line(rec: AccountRecord) -> str:
    """One plain line naming the anticall video state — the
    wording /anticall, /pair and /pair health all share."""
    clip = anticall_video_of(rec)
    if not clip:
        return ("anticall video: none chosen — reply to a video "
                "with /anticall set to choose one")
    name = clip["path"].replace("\\", "/").rsplit("/", 1)[-1]
    return (f"anticall video: {name} chosen — {ANTICALL_STREAM_LIMIT}; "
            "calls fall back to reject + notify until a bridge "
            "stream verb lands")


def bridge_version_line(program: str = "",
                        build: dict | None = None,
                        stale: Any = ()) -> str:
    """The running bridge's version in plain words, from the
    adapter's handshake evidence (program marker + build
    block).  No evidence reads as unknown — never as current."""
    build = build if isinstance(build, dict) else {}
    program = str(program or build.get("program") or "").strip()
    if not program and not build:
        return "bridge: version unknown — no bridge handshake seen yet"
    bits = [program or "bridge"]
    commit = str(build.get("commit") or "").strip()
    if commit and commit != "dev":
        bits.append(f"commit {commit}")
    whatsmeow = str(build.get("whatsmeow") or "").strip()
    if whatsmeow and whatsmeow != "unknown":
        bits.append(f"whatsmeow {whatsmeow}")
    baileys = str(build.get("baileys") or "").strip()
    if baileys and baileys != "unknown":
        bits.append(f"baileys {baileys}")
    line = "bridge: " + " · ".join(bits)
    reasons = [str(r) for r in (stale or ()) if str(r).strip()]
    if reasons:
        line += " · ⚠ stale — " + "; ".join(reasons)
    return line


def pairing_health(rec: AccountRecord, *, stopped: bool = False,
                   running: bool = False,
                   attached: bool | None = None,
                   connected: bool | None = None,
                   presence_state: str | None = None,
                   status_receipt_mode: str | None = None,
                   activity: dict[str, float] | None = None,
                   bridge_program: str = "",
                   bridge_build: dict | None = None,
                   bridge_stale: Any = ()) -> dict[str, Any]:
    """One account's pairing health, plain and complete: paired
    or not (and why), the bridge version evidence, every
    toggle's set state with its LIVE verdict for the ON ones,
    and the anticall video state.  Pure — callers pass the legs
    they can see, exactly like toggle_live_verdicts; a leg the
    caller cannot see is named unknown, never borrowed."""
    verdicts = toggle_live_verdicts(
        rec, stopped=stopped, running=running, attached=attached,
        connected=connected, presence_state=presence_state,
        status_receipt_mode=status_receipt_mode, activity=activity)
    paired = rec.status == "linked"
    if paired and connected:
        paired_line = "paired ✓ linked and connected"
    elif paired and attached is False:
        paired_line = ("paired ✓ linked, but no live chat surface "
                       "is attached in this process")
    elif paired and connected is False:
        paired_line = "paired ✓ linked, surface attached but not connected"
    elif paired:
        paired_line = "paired ✓ linked"
    else:
        paired_line = f"not paired — account is {rec.status}, not linked"
    if stopped:
        paired_line += " · held by your standing stop"
    toggles = {name: {"on": bool(rec.toggle(name)),
                      "live": verdicts.get(name, "")}
               for name in PERSONAL_TOGGLES}
    lines = [paired_line,
             bridge_version_line(bridge_program, bridge_build,
                                 bridge_stale)]
    for name in PERSONAL_TOGGLES:
        state = "ON" if rec.toggle(name) else "off"
        verdict = verdicts.get(name, "")
        lines.append(f"{name}: {state}"
                     + (f" — {verdict}" if verdict else ""))
    if rec.platform == "whatsapp":
        lines.append(anticall_video_line(rec))
    if rec.last_error:
        lines.append(f"last error: {rec.last_error}")
    return {"account": rec.id, "platform": rec.platform,
            "paired": paired, "status": rec.status,
            "stopped": bool(stopped), "running": bool(running),
            "attached": attached, "connected": connected,
            "bridge": bridge_version_line(bridge_program,
                                          bridge_build, bridge_stale),
            "toggles": toggles,
            "anticall_video": anticall_video_of(rec),
            "lines": lines}


@dataclass
class BridgeIdentity:
    """The verdict on a bridge process this Devon did NOT spawn
    (orphanfix): ownership is identity, never parentage.

    ``verified`` is earned by evidence, itemized in ``via``:
    ``protocol`` — the process on the account's port answers the
    bridge protocol AS this account (its status payload names
    the account's JID) and names a bridge program; ``process``
    — the OS says the listening pid IS her bridge program (its
    image, and where exposed its command line carrying this
    account's ``--port``/``--creds``).  A not-yet-linked bridge
    (no JID to check) verifies on ``process`` evidence alone.
    When ``verified`` is False, ``reason`` says precisely which
    check failed — the quiesce names it rather than guessing.
    """

    verified: bool = False
    engine: str = ""
    program: str = ""
    #: The bridge's build block from its status payload
    #: (2026-11-12 view-once diagnostic): commit + built time +
    #: the unwrap_inbound capability flag.  {} when the bridge
    #: sends none (an older binary) — the age question then
    #: stays open instead of borrowing the program marker.
    build: dict = field(default_factory=dict)
    user: str = ""
    pid: int | None = None
    via: tuple[str, ...] = ()
    reason: str = ""

    @property
    def proves_view_once(self) -> bool:
        """True when the bridge's status proves the view-once
        capability (2026-11-14 vvfix): the build block's
        unwrap_inbound flag.  Both engines report it in current
        builds; a pre-2026-11-12 binary sends no build block at
        all, so it cannot prove the fix it predates.  The program
        marker alone (\"gobridge/1.0.0\") is identical in every
        build and proves nothing about age — that is the hole
        this closes: adoption verified on the marker alone and
        served through a pre-fix orphan forever, so no view-once
        event ever arrived and the journal held zero rows."""
        build = self.build or {}
        return bool(build.get("unwrap_inbound"))


@dataclass
class _Live:
    proc: Any = None
    code: str = ""
    code_at: float = 0.0
    #: True when this entry was ADOPTED (orphanfix): the process
    #: was started by an earlier Devon (it survived a restart)
    #: and brought under supervision after its identity verified
    #: — ``proc`` is then an AdoptedProcess handle over its pid,
    #: not a Popen this process owns.
    adopted: bool = False
    #: Which bridge engine this process is ("go" | "node") —
    #: relaunches of a live account keep its engine.
    bridge_engine: str = "go"
    reader: threading.Thread | None = field(default=None, repr=False)
    # ── bridgefix: the bridge speaks, the supervisor remembers ──
    #: Bounded tail of the bridge's own output lines — when the
    #: process dies, its last meaningful line is in here.
    lines: deque = field(default_factory=lambda: deque(maxlen=20))
    #: The last failure in display form ("bridge exited: …" /
    #: "WhatsApp refused the code request: …"), '' while healthy.
    last_error: str = ""
    #: The drain saw this process end (set once, under the lock).
    exited: bool = False
    #: When this process was launched (supervisor clock) — the
    #: throttle base for AUTOMATIC relaunches (ensure_running):
    #: a bridge that died seconds after launch is not fork-looped,
    #: while one that lived for hours earns an immediate retry.
    launched_at: float = 0.0


class BridgeSupervisor:
    """One bridge process per WhatsApp account, supervised.

    Spawning is injectable (``spawn``) so tests drive the whole
    lifecycle without node; production uses subprocess.Popen with
    the bridge's stdout drained on a reader thread (the pairing
    code arrives on stdout and on the bridge protocol alike).

    The node executable is RESOLVED, never assumed: PATH first,
    then the platform install ladder (``resolve_node``) — a Devon
    process whose PATH lacks node (a service account, a scheduled
    task) still finds a standard install.  A ``node`` constructor
    arg other than the default overrides the ladder outright.
    Resolution is cached once it succeeds; while it fails it is
    re-checked on every launch, so installing Node fixes /pair
    without restarting Devon.  ``node_resolver`` is injectable
    beside ``spawn`` so tests can stage node-less machines.

    Self-provisioning (the owner's doctrine: a missing tool is
    Devon's job to fix, never a chore handed back): when no node
    resolves, Devon installs Node.js herself once per missing
    state (``provision_node``); before every bridge launch she
    installs the bridge's npm packages when node_modules is
    absent (``_ensure_bridge_deps``).  And the bridge's output
    is never swallowed: the drain keeps a bounded tail, a death
    before linking flips the record to "down" with the bridge's
    own last line as the reason, and a WhatsApp refusal of the
    code request is recorded verbatim; a pairing WhatsApp
    terminates mid-flight (its PAIRING LINK FAILED line) drops
    the dead code and flips the record to "down" with the
    classified reason — ``pairing_error`` is how surfaces
    answer with the truth.  The Node bridge's pairing codes are
    server-confirmed before they are ever printed (the bridge
    sends the stage-1 request through an awaited query, not
    Baileys' fire-and-forget requestPairingCode — see
    bridge/whatsapp-bridge.mjs), and a stage-1 refusal clears
    any buffered code here too, so a code a surface shows is
    a code WhatsApp accepted.

    Engines: ``engine`` picks the bridge program — "go" (the
    default: the self-contained whatsmeow binary under
    bridge/bin/, gated by presence + a ``--version`` probe) or
    "node" (the Node/Baileys bridge, gated by everything above).
    ``NM_WHATSAPP_BRIDGE_ENGINE`` sets the default when no
    engine is passed; a single pairing can override per call.
    Each live entry names the engine that launched it
    (``bridge_engine``).
    """

    #: The bridge engines a launch can use.
    ENGINES = ("go", "node")

    @staticmethod
    def _clean_engine(engine: str | None) -> str:
        eng = (engine or "").strip().lower()
        return eng if eng in BridgeSupervisor.ENGINES else ""

    def __init__(self, registry: PairingRegistry, *,
                 bridge_path: str | Path,
                 sessions_root: str | Path,
                 base_port: int = 8787,
                 node: str = "node",
                 spawn: Callable[..., Any] | None = None,
                 node_resolver: Callable[[], str | None] | None
                 = None,
                 deps_runner: Callable[..., tuple[int, str]] | None
                 = None,
                 npm_resolver: Callable[[str], str | None] | None
                 = None,
                 node_provisioner: Callable[[], str] | None
                 = None,
                 engine: str | None = None,
                 binary_resolver: Callable[[], str | None] | None
                 = None,
                 artifact_provisioner: Callable[[], Any] | None
                 = None,
                 probe_runner: Callable[..., tuple[int, str]]
                 | None = None,
                 process_inspector: Any = None) -> None:
        self.registry = registry
        self.bridge_path = Path(bridge_path)
        self.sessions_root = Path(sessions_root)
        self.base_port = int(base_port)
        self.node = node
        # ── engine selection (gobridge) ──
        # The default engine for launches: explicit arg, else
        # the env default, else "go" (the self-contained binary
        # is the primary rung; node is the alternate).
        self.engine = self._clean_engine(engine) \
            or self._clean_engine(
                os.environ.get("NM_WHATSAPP_BRIDGE_ENGINE")) \
            or "go"
        self._binary_resolver = binary_resolver
        self._probe_runner = probe_runner
        # ── orphanfix: the OS process table (port → pid, image,
        # stop verbs) behind identity verification and adoption.
        # Injectable like spawn; production uses the stdlib
        # inspector (bridge_process.ProcessInspector).
        self._inspector = process_inspector \
            if process_inspector is not None else default_inspector()
        self._binary_cache: str | None = None
        self._binary_probe_ok: bool | None = None
        self._binary_probe_detail = ""
        self._spawn = spawn or self._default_spawn
        self._spawn_is_default = spawn is None
        self._node_resolver = node_resolver
        self._node_cache: str | None = None
        self._live: dict[str, _Live] = {}
        #: The self-update quiesce's launch hold: while set, no new
        #: bridge launches (see stop_all_processes) — a supervision
        #: beat must not relaunch a bridge into the middle of a pull
        #: that is replacing the bridge's own program file.
        self._launch_hold = False
        self._lock = threading.RLock()
        # ── self-provisioning seams (bridgefix) ──
        # deps_runner / npm_resolver stage the npm dependency
        # install; node_provisioner stages the Node.js install.
        # Injected seams opt INTO provisioning under an injected
        # spawn; production (all defaults) provisions for real.
        self._deps_runner = deps_runner
        self._npm_resolver = npm_resolver
        self._node_provisioner = node_provisioner
        # One Node install attempt per supervisor per missing
        # state — a broken environment must not reinstall-loop
        # on every /pair; the recorded attempts ride the failure
        # message from then on.
        self._provision_tried = False
        self._provision_attempts: list[str] = []
        # Wave 63: the Go binary is a release artifact, not a
        # committed file.  One provisioning attempt (fetch the
        # sha256-pinned artifact, else build) per supervisor per
        # missing state — the same contract as node provisioning.
        # An injected artifact_provisioner opts in explicitly (the
        # test seam); production is default spawn + default
        # binary resolution.
        self._artifact_provisioner = artifact_provisioner
        self._artifact_tried = False
        self._artifact_attempts: list[str] = []

    # ── node + launch preflight ─────────────────────────────────────
    def _provisioning_applies(self) -> bool:
        """Whether a missing node triggers Devon's self-install.

        Never over an explicit node configuration (a configured
        path that does not exist is a configuration fact, not a
        missing runtime).  An injected node_provisioner opts in
        explicitly (the test seam).  Otherwise production only:
        default spawn AND the default resolution machinery — an
        injected node_resolver stages the whole machine, install
        attempts included."""
        if (self.node or "").strip() not in ("", "node"):
            return False
        if self._node_provisioner is not None:
            return True
        return self._spawn_is_default and self._node_resolver is None

    def resolve_node_path(self) -> str | None:
        """The node executable launches will use — resolved fresh
        until it succeeds, cached from then on.

        A resolution miss is not the end: when provisioning
        applies, Devon installs Node.js herself ONCE
        (``provision_node`` — winget / official MSI / package
        manager) and the installed path is used from then on.
        A failed attempt is recorded, not retried on every call:
        its attempts ride the PairingUnavailable guidance."""
        if self._node_cache:
            return self._node_cache
        if self._node_resolver is not None:
            found = self._node_resolver()
        else:
            found = resolve_node(self.node)
        if found:
            self._node_cache = str(found)
            return self._node_cache
        if self._provisioning_applies():
            # §3.9: the install runs as a deduplicated flight —
            # concurrent resolutions (this supervisor's threads,
            # or another supervisor instance for the same
            # machine) attach to the one install instead of
            # starting parallel ones. Attaching counts as this
            # supervisor's attempt: the shared outcome is adopted
            # into its cache / attempts below.
            installed, attempts = run_inflight(
                "provision:node", self._provision_node_once)
            self._provision_tried = True
            if attempts and not self._provision_attempts:
                self._provision_attempts = attempts
            if installed:
                self._node_cache = str(installed)
                return self._node_cache
        return None

    def _provision_node_once(self) -> tuple[str | None, list[str]]:
        """One Node install attempt, as a flight callable: the
        (installed path, recorded attempts) outcome every caller
        of the flight shares. The tried-guard lives INSIDE the
        flight — a flight led later by a supervisor that already
        attempted returns its recorded outcome without running
        the installer again, so nothing reinstall-loops and the
        recorded attempts keep riding the failure guidance,
        exactly the shipped contract, now concurrency-safe."""
        if self._provision_tried:
            if self._node_cache:
                return self._node_cache, []
            return None, list(self._provision_attempts)
        self._provision_tried = True
        provisioner = self._node_provisioner or provision_node
        try:
            installed = provisioner()
        except NodeProvisionFailed as exc:
            return None, list(exc.attempts)
        if installed:
            return str(installed), []
        return None, [
            "the Node.js installer finished without "
            "leaving a node Devon can find"]

    # ── go rung: the bridge program ──────────────────────────────
    def _provision_bridge_artifact(self) -> None:
        """Wave 63: missing Go binary → Devon provisions it once
        (pinned release fetch → build from source → setup card
        attempts recorded for the failure message).  Never over
        an injected binary_resolver (that stages the machine);
        an injected artifact_provisioner opts in explicitly."""
        if self._artifact_tried:
            return
        if self._artifact_provisioner is None and not (
                self._spawn_is_default
                and self._binary_resolver is None):
            return
        self._artifact_tried = True
        try:
            if self._artifact_provisioner is not None:
                report = self._artifact_provisioner()
            else:
                from ..bridge_artifacts import ensure_artifact
                report = ensure_artifact("whatsapp")
            steps = getattr(report, "steps", None) or []
            self._artifact_attempts = [str(s) for s in steps] or [
                f"{getattr(report, 'action', 'provision')}: "
                f"{getattr(report, 'detail', '')}"]
        except Exception as exc:  # noqa: BLE001 - recorded, not raised
            self._artifact_attempts = [
                f"artifact provisioning failed "
                f"({type(exc).__name__}: {exc})"]

    def resolve_bridge_binary(self) -> str | None:
        """The bridge program launches will use — re-checked on
        every call while missing (restoring bridge/bin/ fixes
        /pair without restarting Devon), cached once found:
        the same resolution contract the node ladder has.
        Wave 63: a miss first triggers one self-provisioning
        attempt (release fetch / build) before giving up."""
        if self._binary_cache:
            return self._binary_cache
        if self._binary_resolver is not None:
            found = self._binary_resolver()
            if not found and self._artifact_provisioner is not None:
                self._provision_bridge_artifact()
                found = self._binary_resolver()
        else:
            path = bridge_binary_path()
            found = str(path) if path.is_file() else None
            if not found:
                self._provision_bridge_artifact()
                found = str(path) if path.is_file() else None
        if found:
            self._binary_cache = str(found)
            return self._binary_cache
        return None

    def _probe_binary(self, binary: str) -> bool:
        """The program runs: one ``--version`` invocation, its
        verdict cached for the supervisor's life (a program that
        ran once is not re-probed per account).  Production
        (default spawn) always probes; with an injected spawn
        the caller owns the process layer (the test seam) and
        the probe runs only when a probe_runner is injected
        explicitly — the same seam logic as node provisioning."""
        if self._binary_probe_ok is not None:
            return self._binary_probe_ok
        if not self._spawn_is_default and self._probe_runner is None:
            return True
        runner = self._probe_runner or _default_probe_runner
        code, output = runner(binary)
        self._binary_probe_ok = code == 0
        if code != 0:
            tail = _output_tail(output) or f"exit code {code}"
            self._binary_probe_detail = tail
        return self._binary_probe_ok

    def _require_launchable_go(self) -> str:
        """The bridge program argv[0] for a Go launch, or
        PairingUnavailable naming the true blocker: the program
        is missing (after one wave-63 self-provisioning attempt:
        pinned release fetch, else build), or it exists but does
        not run here.  With an injected spawn and no binary
        resolver the caller owns the process layer (the test
        seam): the staged bridge_path stands in as argv[0]."""
        binary = self.resolve_bridge_binary()
        if binary is None:
            if not self._spawn_is_default \
                    and self._binary_resolver is None:
                return str(self.bridge_path)
            raise PairingUnavailable(_binary_missing_message(
                bridge_binary_path(), self._artifact_attempts))
        if self._spawn_is_default \
                and not Path(binary).is_file():
            raise PairingUnavailable(_binary_missing_message(
                binary, self._artifact_attempts))
        if not self._probe_binary(binary):
            raise PairingUnavailable(_binary_probe_failed_message(
                binary, self._binary_probe_detail))
        return binary

    def _engine_of(self, account_id: str) -> str:
        """The engine a (re)launch of this account uses: the
        live entry's engine while one exists, else the
        supervisor's default."""
        with self._lock:
            live = self._live.get(account_id)
        if live is not None and live.bridge_engine:
            return live.bridge_engine
        return self.engine

    def _require_launchable(self, engine: str | None = None) -> str:
        """The argv[0] for a launch on ``engine`` (the account's
        engine, else the supervisor default), or
        PairingUnavailable naming the true blocker in plain
        words.  Called BEFORE any account record claims to be
        pairing, and again at launch."""
        eng = self._clean_engine(engine) or self.engine
        if eng == "node":
            return self._require_launchable_node()
        return self._require_launchable_go()

    def _require_launchable_node(self) -> str:
        """The node argv[0] for a launch, or PairingUnavailable
        naming the true blocker in plain words.

        Production (default spawn) is strict: no resolvable node
        even after the self-install attempt, or a missing bridge
        script, fails HERE — before any account record claims to
        be pairing.  With an injected spawn the caller owns the
        process layer (the test seam): the resolved path still
        lands in argv when one is found, but a miss falls back to
        the configured name rather than raising, exactly as
        launches behaved before resolution existed."""
        node = self.resolve_node_path()
        if node is None:
            if not self._spawn_is_default \
                    and self._node_provisioner is None:
                return self.node
            explicit = (self.node or "").strip()
            if explicit and explicit != "node":
                raise PairingUnavailable(
                    "WhatsApp pairing is unavailable on this "
                    f"machine: the bridge is configured to run "
                    f"with '{explicit}', and that executable was "
                    "not found. Fix the configured path or install "
                    "Node.js LTS (https://nodejs.org) and run "
                    "/pair again. Telegram pairing does not need "
                    "Node and still works.")
            if self._provision_attempts:
                raise PairingUnavailable(
                    _node_install_failed_message(
                        self._provision_attempts))
            raise PairingUnavailable(NODE_MISSING_MESSAGE)
        if self._spawn_is_default and not self.bridge_path.is_file():
            raise PairingUnavailable(
                "WhatsApp pairing is unavailable on this machine: "
                f"the bridge script is missing ({self.bridge_path}) "
                "— the Devon install is incomplete, this is not a "
                "Node problem. Restore bridge/whatsapp-bridge.mjs "
                "(re-pull the repo) and run /pair again.")
        return node

    # ── bridge dependencies (self-provisioned) ─────────────────────
    def _ensure_bridge_deps(self, node: str) -> None:
        """The bridge's npm packages, installed by Devon herself.

        bridge/node_modules is gitignored, so a fresh checkout
        has none and the bridge dies on its first import — the
        silent death this fixes at the root.  When node_modules
        is absent (and the bridge dir carries a package.json to
        install from), npm runs ONCE per missing state: ``npm
        ci`` when the lockfile exists, else ``npm install``.
        The install is a deduplicated flight (§3.9): concurrent
        launches attach to the one install and share its outcome
        — on failure every waiter gets the same
        PairingUnavailable instead of each retrying npm in turn.
        npm unresolvable, a timeout, or a failed install raises
        PairingUnavailable naming what failed plus the tail of
        npm's own output.  With an injected spawn and no injected
        deps_runner, the caller owns its staging and this is
        skipped — the same seam contract as node resolution."""
        bridge_dir = self.bridge_path.parent
        if (bridge_dir / "node_modules").is_dir():
            return
        if not (bridge_dir / "package.json").is_file():
            return
        if self._deps_runner is None and not self._spawn_is_default:
            return
        run_inflight(f"provision:bridge-deps:{bridge_dir}",
                     lambda: self._install_bridge_deps(node))

    def _install_bridge_deps(self, node: str) -> None:
        """The npm install itself, as a flight callable: at most
        one runs per bridge dir at a time, and its verdict —
        return, or the PairingUnavailable it raises — is the
        outcome every attached launch shares."""
        bridge_dir = self.bridge_path.parent
        if (bridge_dir / "node_modules").is_dir():
            return  # landed while this flight was forming
        npm = self._npm_resolver(node) \
            if self._npm_resolver is not None \
            else resolve_npm(node)
        if not npm:
            raise PairingUnavailable(
                "WhatsApp pairing is unavailable on this "
                "machine: the bridge's packages are not "
                "installed and npm was not found beside node "
                f"({node}) or on PATH, so Devon cannot "
                "install them herself. Run `npm ci` in "
                f"{bridge_dir} by hand, or reinstall Node.js "
                "LTS (https://nodejs.org), then run /pair "
                "again. Telegram pairing does not need the "
                "bridge and still works.")
        argv = [npm, "ci"] \
            if (bridge_dir / "package-lock.json").is_file() \
            else [npm, "install"]
        runner = self._deps_runner or _default_deps_runner
        try:
            rc, output = runner(argv, bridge_dir)
        except subprocess.TimeoutExpired:
            raise PairingUnavailable(
                "WhatsApp pairing is unavailable on this "
                "machine: installing the bridge's packages "
                f"(`{' '.join(argv)}` in {bridge_dir}) timed "
                f"out after {BRIDGE_DEPS_TIMEOUT_S:.0f}s. "
                "Check the machine's network and run /pair "
                "again. Telegram pairing does not need the "
                "bridge and still works.") from None
        except OSError as exc:  # noqa: BLE001 - named, plain
            raise PairingUnavailable(
                "WhatsApp pairing is unavailable on this "
                "machine: Devon could not run npm to install "
                f"the bridge's packages ({exc}). Run "
                f"`{' '.join(argv)}` in {bridge_dir} by "
                "hand, then run /pair again. Telegram "
                "pairing does not need the bridge and still "
                "works.") from exc
        if rc != 0 or not (bridge_dir / "node_modules").is_dir():
            raise PairingUnavailable(
                "WhatsApp pairing is unavailable on this "
                "machine: the bridge's packages are not "
                "installed, and Devon's own install — "
                f"`{' '.join(argv)}` in {bridge_dir} — "
                f"failed (exit {rc}): {_output_tail(output)}. "
                "Check the machine's network, or run that "
                "command by hand, then run /pair again. "
                "Telegram pairing does not need the bridge "
                "and still works.")

    # ── process plumbing ────────────────────────────────────────────
    @staticmethod
    def _default_spawn(argv: list[str], env: dict[str, str]) -> Any:
        return subprocess.Popen(
            argv, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1)

    def _alloc_port(self) -> int:
        used = {r.port for r in self.registry.all() if r.port}
        port = self.base_port
        while port in used:
            port += 1
        return port

    def _launch(self, rec: AccountRecord, *, pairing_number: str = "",
                engine: str | None = None) -> _Live:
        if self._launch_hold:
            # The update quiesce owns the process table until it
            # releases: a launch now would re-lock the very files
            # the pull is replacing. PairingUnavailable is the
            # module's plain-words refusal; every launch caller
            # (start, ensure_running, the sweep) already surfaces it.
            raise PairingUnavailable(
                "bridge launches are held while a self-update is "
                "applying — the bridge restarts when the update "
                "finishes")
        eng = self._clean_engine(engine) or self._engine_of(rec.id)
        program = self._require_launchable(eng)
        creds = Path(rec.creds_dir)
        creds.mkdir(parents=True, exist_ok=True)
        media = creds.parent / (creds.name + "-media")
        if eng == "node":
            # The Node rung keeps its self-provisioning: npm
            # packages installed by Devon before the launch.
            self._ensure_bridge_deps(program)
            argv = [program, str(self.bridge_path),
                    "--port", str(rec.port),
                    "--creds", str(creds),
                    "--media", str(media)]
        else:
            # The Go rung IS the program: same flags, same env,
            # same JSON-lines contract — nothing to install.
            argv = [program,
                    "--port", str(rec.port),
                    "--creds", str(creds),
                    "--media", str(media)]
        env = dict(os.environ)
        if pairing_number:
            env["WA_PAIRING_CODE"] = "1"
            env["WA_PAIRING_NUMBER"] = pairing_number
        try:
            proc = self._spawn(argv, env)
        except OSError as exc:  # noqa: BLE001 - named, not a digest
            if eng == "node":
                raise PairingUnavailable(
                    "the WhatsApp bridge process could not be "
                    f"started ({exc}) — node resolved to "
                    f"{program}, bridge at {self.bridge_path}. "
                    "Nothing was paired; fix the cause and run "
                    "/pair again.") from exc
            raise PairingUnavailable(
                "the WhatsApp bridge process could not be "
                f"started ({exc}) — bridge program at {program}. "
                "Nothing was paired; fix the cause and run "
                "/pair again.") from exc
        live = _Live(proc=proc, bridge_engine=eng,
                     launched_at=time.time())
        # register BEFORE the reader starts: a fast bridge can emit
        # its pairing code immediately, and a code that arrives before
        # the live entry exists would be dropped on the floor.
        with self._lock:
            self._live[rec.id] = live
        # A fresh launch supersedes the last attempt's failure —
        # the stored error clears so surfaces report THIS attempt.
        current = self.registry.get(rec.id)
        if current is not None and current.last_error:
            self.registry.set_error(rec.id, "")
        reader = threading.Thread(
            target=self._drain, args=(rec.id, proc),
            name=f"pair-reader-{rec.id}", daemon=True)
        live.reader = reader
        reader.start()
        return live

    def _drain(self, account_id: str, proc: Any) -> None:
        stream = getattr(proc, "stdout", None)
        if stream is None:
            return
        try:
            for line in stream:
                text = (line or "").rstrip("\n")
                with self._lock:
                    live = self._live.get(account_id)
                    if live is not None and live.proc is proc:
                        live.lines.append(text)
                m = _CODE_LINE_RE.search(text)
                if m:
                    with self._lock:
                        live = self._live.get(account_id)
                        if live is not None:
                            live.code = m.group(2)
                            live.code_at = time.time()
                    self.registry.set_status(account_id, "pairing")
                f = _REFUSED_RE.search(text) \
                    or _REFUSAL_RE.search(text)
                if f:
                    # WhatsApp said no at stage 1 — the reason is
                    # the answer /pair code owes the owner, not
                    # "no live code".  Recorded on the live entry
                    # AND the registry, and any code this attempt
                    # buffered is dropped with it: a refusal means
                    # no code from this attempt is valid.  The
                    # status stays "pairing" (the bridge lives;
                    # a fresh /pair retries).
                    self._note_request_refused(
                        account_id, proc,
                        "WhatsApp refused the code request: "
                        + f.group(1).strip())
                lf = _LINK_FAILED_RE.search(text)
                if lf:
                    # The code was issued but the link died
                    # before WhatsApp confirmed it: WhatsApp
                    # closed the pairing itself, the issued code
                    # died with the session, and the bridge
                    # parks — no fresh code is coming from this
                    # attempt.  Record the reason verbatim, drop
                    # the corpse code, flip the record to "down"
                    # (linked/stopped records untouched); a
                    # fresh /pair whatsapp relaunches the bridge
                    # and is the recovery.
                    self._note_pairing_dead(
                        account_id, proc,
                        "WhatsApp closed the pairing: "
                        + lf.group(1).strip())
                if "connected as" in text:
                    # The link landed — the record flips AND a
                    # pending label is applied (D5: _on_linked).
                    self._on_linked(account_id)
        except Exception:  # noqa: BLE001 - a dead stream ends the
            pass                    # drain; the exit is handled
        self._finish_dead(account_id, proc)

    def _note_live_error(self, account_id: str, proc: Any,
                         text: str) -> None:
        """Record a bridge-reported failure on the live entry and
        the registry (surfaces read whichever survives)."""
        with self._lock:
            live = self._live.get(account_id)
            if live is not None and live.proc is proc:
                live.last_error = text
        self.registry.set_error(account_id, text)

    def _note_request_refused(self, account_id: str, proc: Any,
                              text: str) -> None:
        """A stage-1 code-request refusal: WhatsApp evaluated the
        request and said no, so NO code from this attempt is
        valid — clear any buffered code from the live entry
        before recording the reason, so a later /pair code can
        never display one.  The bridge's confirmed request path
        never prints a code ahead of the server's answer, so in
        the normal run there is nothing to clear; this is the
        supervisor-side half of the same guarantee, and it also
        covers a refusal that lands on an attempt which somehow
        did show one.  The record stays "pairing" — the bridge
        lives and a fresh /pair retries."""
        with self._lock:
            live = self._live.get(account_id)
            if live is not None and live.proc is proc:
                live.code = ""
                live.code_at = 0.0
        self._note_live_error(account_id, proc, text)

    def _note_pairing_dead(self, account_id: str, proc: Any,
                           text: str) -> None:
        """A pairing WhatsApp terminated mid-flight: the issued
        code is a corpse, so clear it from the live entry (a
        /pair code consult must fall through to the reason, not
        re-show the dead code), record the reason, and flip the
        record to "down" — the bridge is parked, so nothing
        about this attempt is still in flight.  A record that
        meanwhile linked or was stopped is not this line's
        business and keeps its state."""
        with self._lock:
            live = self._live.get(account_id)
            if live is not None and live.proc is proc:
                live.code = ""
                live.code_at = 0.0
        self._note_live_error(account_id, proc, text)
        rec = self.registry.get(account_id)
        if rec is not None and rec.status not in ("linked",
                                                  "stopped"):
            self.registry.set_status(account_id, "down")

    def _finish_dead(self, account_id: str, proc: Any) -> None:
        """The drain ended: if the process really exited before
        the account linked, stop pretending it is pairing.

        The record flips to "down" and the bridge's own last
        meaningful line becomes the stored reason — "bridge
        exited: Error: Cannot find package '@whiskeysockets/
        baileys'…", "bridge exited: panic: …" — instead of a
        silent record and a bare
        "no live code".  A stream that merely ended while the
        process lives on (poll says so) changes nothing.  A
        LINKED account's dead bridge is supervision's domain
        (probe + relaunch); its state and error are left alone
        here.  Stopped/replaced entries are not this proc's
        business — the identity check sees to that."""
        with self._lock:
            live = self._live.get(account_id)
            if live is None or live.proc is not proc \
                    or live.exited:
                return
        # The pipe closing precedes the exit code by a hair on
        # real processes; give poll() a short grace before
        # believing the process is gone.
        exited = False
        for _ in range(25):
            try:
                exited = proc.poll() is not None
            except Exception:  # noqa: BLE001 - unpollable = gone
                exited = True
            if exited:
                break
            time.sleep(0.02)
        if not exited:
            return
        with self._lock:
            live = self._live.get(account_id)
            if live is None or live.proc is not proc \
                    or live.exited:
                return
            live.exited = True
            lines = list(live.lines)
            have_error = bool(live.last_error)
        rec = self.registry.get(account_id)
        if rec is None or rec.status == "linked":
            return
        if not have_error:
            line = _pick_error_line(lines)
            if line:
                self._note_live_error(
                    account_id, proc, f"bridge exited: {line}")
        if rec.status != "down":
            self.registry.set_status(account_id, "down")

    def _reap(self, account_id: str) -> None:
        """Consult-time death check: a bridge found dead when its
        code/status is asked after gets the same truth-telling as
        a drain-observed death.  Idempotent — the exited flag and
        the proc identity check do the guarding."""
        with self._lock:
            live = self._live.get(account_id)
        if live is None or live.proc is None or live.exited:
            return
        try:
            if live.proc.poll() is None:
                return
        except Exception:  # noqa: BLE001
            return
        self._finish_dead(account_id, live.proc)

    def pairing_error(self, account_id: str) -> str:
        """The account's last bridge failure in plain words, or
        '' — the live entry's word first (freshest), then the
        registry's stored one (survives restarts)."""
        self._reap(account_id)
        with self._lock:
            live = self._live.get(account_id)
            if live is not None and live.last_error:
                return live.last_error
        rec = self.registry.get(account_id)
        return rec.last_error if rec is not None else ""

    def _alive(self, account_id: str) -> bool:
        with self._lock:
            live = self._live.get(account_id)
        if live is None or live.proc is None:
            return False
        try:
            return live.proc.poll() is None
        except Exception:  # noqa: BLE001
            return False

    def is_running(self, account_id: str) -> bool:
        """Public view of the process table (supervision reads it)."""
        return self._alive(account_id)

    def _port_listening(self, rec: AccountRecord) -> bool:
        """Something accepts TCP on the record's bridge port.

        A bridge Devon did not spawn — one that survived a Devon
        restart, or a hand-run bridge — still counts as serving:
        it is adopted, never double-launched (a second process
        could not bind the port anyway, and two bridges on one
        account would fight over the session)."""
        if not rec.port:
            return False
        try:
            with socket.create_connection(("127.0.0.1", rec.port),
                                          timeout=1.0):
                return True
        except OSError:
            return False

    def bridge_serving(self, rec: AccountRecord) -> bool:
        """Is this account's bridge reachable right now — a
        process this supervisor runs, or anything listening on
        the record's port?  The truth the honest surfaces read
        (/platforms, the live-attach reconcile) before anyone
        claims a WhatsApp surface is up."""
        return self._alive(rec.id) or self._port_listening(rec)

    def ensure_running(self, account_id: str, *,
                       relaunch_interval: float = 300.0
                       ) -> tuple[bool, str]:
        """Make sure a bridge process serves this account, or
        say why none can — the AUTOMATIC ensure the surface
        lifecycle rides (boot reconcile, supervision beats,
        surface starts).  Owner-explicit starts (``start()``)
        never pass through here and are never throttled.

        Returns ``(True, "")`` when a bridge serves: already
        running under this supervisor, listening on the record's
        port (a survivor — adopted, never double-launched), or
        launched here through the same ``start()`` every other
        path uses (per-engine preflight included: the Go binary
        probe, the node ladder + npm deps).

        Returns ``(False, reason)`` in plain words when none
        can: the launch blocker verbatim (PairingUnavailable),
        a stopped account (an owner's stop is never an automatic
        path's business to undo), or a death still inside its
        relaunch throttle window — a bridge that died seconds
        after launch is not fork-looped; its own last line (via
        pairing_error) is the reason when it left one."""
        rec = self.registry.get(account_id)
        if rec is None:
            return False, f"no paired account {account_id}"
        if rec.platform != "whatsapp":
            return False, (f"{account_id} is a {rec.platform} "
                           "account — it has no WhatsApp bridge")
        if self._alive(account_id):
            return True, ""
        if rec.status == "stopped":
            return False, (f"{rec.id} is stopped — start it "
                           f"with /pair start {rec.id}")
        if not rec.port:
            return False, (f"{rec.id} has no bridge port "
                           "recorded — re-pair the account")
        if self._port_listening(rec):
            # Serving.  When the survivor's identity verifies AND
            # its build proves the current capability it is also
            # ADOPTED — supervision gains a handle (the reap
            # path, stop(), the update quiesce) instead of a
            # by-port shrug; an unverifiable listener keeps the
            # passive behavior (it answers, it is left alone).
            if self.adopt(rec) is not None:
                return True, ""
            # A verified-but-stale survivor is REPLACED, not
            # served through: its recognition predates the
            # view-once fix, so no view-once event ever arrives
            # while it holds the port.  The stop frees the port;
            # execution falls through to start() below, which
            # launches the current binary.
            status, why = self._replace_stale_survivor(rec)
            if status == "replaced":
                pass  # fall through to start() below
            elif status == "blocked":
                # The stale bridge could not be stopped: say so
                # by name instead of serving through it or
                # launching into its port.
                return False, why
            else:  # "current" (a current bridge landed
                # meanwhile) or "stranger" (an unverifiable
                # listener: passive behavior)
                return True, ""
        with self._lock:
            live = self._live.get(account_id)
        if live is not None and relaunch_interval > 0 and \
                time.time() - live.launched_at < relaunch_interval:
            reason = self.pairing_error(account_id)
            return False, reason or (
                "the bridge process exited and its relaunch is "
                "throttled — it will be retried shortly")
        try:
            self.start(account_id)
        except PairingUnavailable as exc:
            return False, str(exc)
        return True, ""

    # ── pairing ─────────────────────────────────────────────────────
    def pair_whatsapp(self, number: str, label: str = "",
                      *, engine: str | None = None,
                      rename: bool = False) -> AccountRecord:
        digits = re.sub(r"\D", "", number or "")
        if len(digits) < 7:
            raise ValueError(
                "that doesn't look like a phone number — give the "
                "number in international format, e.g. 2348012345678")
        eng = self._clean_engine(engine) or self.engine
        # Preflight BEFORE the record exists: a machine that cannot
        # launch the chosen bridge engine fails here, so the
        # registry never gains a record claiming "pairing" with
        # no process behind it.
        self._require_launchable(eng)
        rec_id = account_id_for("whatsapp", digits)
        rec = self.registry.get(rec_id)
        created = rec is None
        prior_status = "" if created else rec.status
        clean_label = (label or "").strip()
        if created:
            creds = self.sessions_root / f"wa-{digits}"
            rec = AccountRecord(
                id=rec_id, platform="whatsapp", identity=digits,
                label=clean_label, creds_dir=str(creds),
                label_state="pending" if clean_label else "",
                port=self._alloc_port(), status="pairing",
                created_at=time.time())
            self.registry.upsert(rec)
        else:
            rec.status = "pairing"
            if clean_label:
                # D5: an existing label SURVIVES a re-pair.  A new
                # name lands only when the account never had one
                # (first naming) or the owner explicitly renames
                # (rename=True — the /pair rename path).  A
                # different name on a plain re-pair is kept out
                # here; the caller tells the owner how to rename.
                if not rec.label or (
                        rec.label != clean_label and rename):
                    rec.label = clean_label
                    rec.label_state = "pending"
                    rec.label_error = ""
            self.registry.upsert(rec)
        was_running = self._alive(rec.id)
        if was_running:
            self.stop(rec.id)
        try:
            self._launch(rec, pairing_number=digits, engine=eng)
        except PairingUnavailable:
            # Roll the record back to the truth: a brand-new pairing
            # that never launched leaves no record at all; an
            # existing account returns to its prior state ("down"
            # when this attempt stopped its live bridge to re-pair
            # — the sweep's probes own its state from there).
            if created:
                self.registry.remove(rec.id)
            elif was_running:
                self.registry.set_status(rec.id, "down")
            else:
                self.registry.set_status(rec.id,
                                         prior_status or "registered")
            raise
        return rec

    def pairing_code(self, account_id: str) -> tuple[str, float] | None:
        """(code, age_seconds) once the bridge has issued one."""
        self._reap(account_id)
        with self._lock:
            live = self._live.get(account_id)
            if live is None or not live.code:
                return None
            return live.code, max(0.0, time.time() - live.code_at)

    # ── lifecycle ───────────────────────────────────────────────────
    def start(self, account_id: str) -> AccountRecord:
        rec = self.registry.get(account_id)
        if rec is None:
            raise ValueError(f"no paired account {account_id}")
        if rec.platform != "whatsapp":
            raise ValueError(
                f"{account_id} is a {rec.platform} account — its "
                "session is supervised by its own adapter, not the "
                "WhatsApp bridge")
        if not self._alive(account_id):
            # A verified survivor is ADOPTED, never double-
            # launched (a second process could not bind the
            # port anyway, and two bridges on one account would
            # fight over the session).
            if self._port_listening(rec):
                if self.adopt(rec) is not None:
                    return rec
                # A verified-but-stale survivor holds the port:
                # stop it so the current binary can launch.  A
                # stranger is left alone and _launch reports the
                # bind failure as it always has; a current bridge
                # that landed meanwhile serves, so there is
                # nothing to launch.
                status, why = self._replace_stale_survivor(rec)
                if status == "blocked":
                    raise PairingUnavailable(why)
                if status == "current":
                    return rec
            self._launch(rec)
        return rec

    def stop(self, account_id: str) -> bool:
        with self._lock:
            live = self._live.pop(account_id, None)
        if live is None or live.proc is None:
            return False
        try:
            live.proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        self.registry.set_status(account_id, "stopped")
        return True

    # ── update quiesce ─────────────────────────────────────────────
    @staticmethod
    def _proc_dead(proc: Any) -> bool:
        try:
            return proc.poll() is not None
        except Exception:  # noqa: BLE001 - unpollable = gone (the
            return True             # _finish_dead verdict too)

    def _wait_dead(self, proc: Any, timeout: float) -> bool:
        """Poll until the process exits or the budget runs out."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if self._proc_dead(proc):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def stop_all_processes(self, *,
                           timeout: float = 5.0) -> tuple[bool, str]:
        """Stop EVERY bridge process — the self-update quiesce.

        The update replaces files in the repo tree while Devon
        runs, and a running bridge LOCKS its own program file on
        Windows: the 2026-11-07 EC2 update died mid-pull on
        exactly that (git could not unlink the running
        whatsapp-bridge.exe) and left the tree half-written. So
        before a pull, every process this supervisor owns is
        terminated and WAITED OUT — with a kill() escalation for
        one that ignores terminate — and launches are HELD
        (:meth:`release_launch_hold` ends the hold) so a
        supervision beat cannot relaunch a bridge into the middle
        of the pull.

        Registry state is deliberately untouched: no record flips
        to "stopped" (that is an owner order with its own durable
        meaning), so afterwards the ordinary lifecycle — the same
        reconcile that recovers a bridge that merely died —
        brings the bridges back.

        A bridge this process did NOT spawn can still be serving:
        bridges survive a Devon restart by design.  Ownership is
        identity, not parentage (orphanfix): a survivor whose
        identity verifies as this account's bridge (its status
        payload names the program + the account; the OS image of
        the listening pid agrees) is stopped like any owned
        bridge.  Only a listener whose identity does NOT verify
        is a BLOCKER, named per account with the failed check:
        Devon never kills a process she cannot prove is hers,
        and the update must not pull while one may be holding
        its program file.

        Returns (True, detail) when no bridge process is running,
        else (False, detail naming what is still running).
        """
        with self._lock:
            self._launch_hold = True
            owned = [(account_id, live)
                     for account_id, live in self._live.items()
                     if live.proc is not None]
        stopped: list[str] = []
        blockers: list[str] = []
        for account_id, live in owned:
            proc = live.proc
            if not self._proc_dead(proc):
                # terminate/kill are requests; the waits are the
                # verdict — a raise from either changes nothing.
                with contextlib.suppress(Exception):
                    proc.terminate()
                if not self._wait_dead(proc, timeout):
                    kill = getattr(proc, "kill", None)
                    if kill is not None:
                        with contextlib.suppress(Exception):
                            kill()
                        self._wait_dead(proc, 2.0)
            if self._proc_dead(proc):
                with self._lock:
                    if self._live.get(account_id) is live:
                        self._live.pop(account_id, None)
                stopped.append(f"{account_id} ({live.bridge_engine})")
            else:
                blockers.append(
                    f"{account_id} ({live.bridge_engine} engine) is "
                    "still running after terminate and kill")
        for rec in self.registry.all():
            if rec.platform != "whatsapp" or not rec.port:
                continue
            if self._alive(rec.id) or not self._port_listening(rec):
                continue
            # No live handle (never spawned here, or its entry
            # is gone) but the port still serves: identity
            # decides.  A verified survivor is stopped; an
            # unverifiable listener is a named blocker and is
            # NEVER signalled.
            ok, detail = self.stop_bridge_process(
                rec, timeout=timeout)
            if ok:
                stopped.append(f"{rec.id} (surviving bridge)")
            else:
                blockers.append(f"{rec.id}: {detail}")
        if blockers:
            return False, ("bridge processes still running: "
                           + "; ".join(blockers))
        if stopped:
            return True, ("stopped the WhatsApp bridge process(es) "
                          "for " + ", ".join(stopped)
                          + "; launches are held until the update "
                          "finishes")
        return True, "no WhatsApp bridge processes were running"

    def release_launch_hold(self) -> None:
        """End the update quiesce's launch hold (idempotent).

        Called by the update flow when the update is over: on the
        failure paths the bridges relaunch through the ordinary
        reconcile; on the success path the process restarts anyway
        and the hold would die with it.
        """
        with self._lock:
            self._launch_hold = False

    def remove(self, account_id: str) -> bool:
        self.stop(account_id)
        return self.registry.remove(account_id)

    # ── health ──────────────────────────────────────────────────────
    def _status_reply(self, rec: AccountRecord,
                      timeout: float = 2.0) -> dict[str, Any] | None:
        """One bridge-protocol status exchange with whatever is
        on the record's port: the first status-shaped object it
        sends (the connect broadcast, or the reply to our status
        request), or None when nothing there speaks the bridge
        protocol.  The full payload rides back — identity
        verification reads the program marker, account and port
        fields the state probe ignores."""
        if rec.platform != "whatsapp" or not rec.port:
            return None
        try:
            with socket.create_connection(("127.0.0.1", rec.port),
                                          timeout=timeout) as sock:
                sock.sendall(b'{"id":"probe","cmd":"status"}\n')
                sock.settimeout(timeout)
                buf = b""
                while b"\n" not in buf and len(buf) < 65536:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
        except OSError:
            return None
        for line in buf.decode("utf-8", "replace").splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("type") == "status":
                return obj
            if obj.get("id") == "probe" and "state" in obj:
                return obj
        return None

    def probe(self, rec: AccountRecord, timeout: float = 2.0) -> str:
        """Live session state over the bridge protocol: the bridge
        answers a status request with its connection state."""
        if rec.platform != "whatsapp" or not rec.port:
            return rec.status
        obj = self._status_reply(rec, timeout)
        if obj is None:
            return "down"
        return "linked" if obj.get("state") == "open" else "down"

    def _bridge_cmd(self, rec: AccountRecord, cmd: str,
                    payload: dict[str, Any], *,
                    timeout: float = 10.0) -> dict[str, Any]:
        """One admin command over the bridge protocol (D5): the same
        newline-JSON wire the adapter's ``_admin_cmd`` speaks, on a
        fresh one-shot socket like :meth:`_status_reply` — the
        supervisor's only bridge channel.  The reply is matched by
        its correlation id; broadcasts the bridge sends first are
        skipped, never mistaken for the answer.  Transport failure
        is a verdict dict, never a raise: a dead bridge is the
        commonest honest reason a label cannot land."""
        if rec.platform != "whatsapp" or not rec.port:
            return {"ok": False,
                    "error": "no bridge port for this account"}
        req_id = uuid.uuid4().hex[:12]
        line = json.dumps({"id": req_id, "cmd": cmd, **payload}) + "\n"
        try:
            with socket.create_connection(
                    ("127.0.0.1", rec.port),
                    timeout=timeout) as sock:
                sock.sendall(line.encode("utf-8"))
                sock.settimeout(timeout)
                buf = ""
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    try:
                        chunk = sock.recv(4096)
                    except TimeoutError:
                        break
                    if not chunk:
                        break
                    buf += chunk.decode("utf-8", "replace")
                    while "\n" in buf:
                        raw, buf = buf.split("\n", 1)
                        if not raw.strip():
                            continue
                        try:
                            obj = json.loads(raw)
                        except ValueError:
                            continue
                        if isinstance(obj, dict) \
                                and obj.get("id") == req_id:
                            return obj
                    if len(buf) > 65536:
                        break
        except OSError as exc:
            return {"ok": False,
                    "error": ("whatsapp bridge not reachable on port "
                              f"{rec.port} ({exc})")}
        return {"ok": False, "error": "bridge response timeout"}

    def apply_account_label(
            self, rec: AccountRecord, *,
            timeout: float = 10.0) -> dict[str, Any]:
        """Apply the account's registry label as a WhatsApp label
        definition on the account itself (D5) — the bridge's own
        ``labels`` / ``label_edit`` verbs, the same ones
        :meth:`WhatsAppClient.edit_label` speaks.  The read comes
        first: a definition already carrying this name is REUSED
        (no duplicate minted), and a stored definition id found
        under another name is a RENAME — the edit carries that id
        plus the definition's current color, exactly as
        ``edit_label`` demands.  "set" is earned only by a reply
        carrying the definition's id (the ``edit_label`` proof
        rule); anything else records "failed" with the bridge's
        own reason on the record and returns it.  The link itself
        never depends on this — a failed label leaves the account
        exactly as linked as it was.  A no-label / non-WhatsApp
        record is a no-op verdict, never a write."""
        label = (rec.label or "").strip()
        if rec.platform != "whatsapp" or not label:
            return {"ok": False, "error": "no account label to apply"}
        read = self._bridge_cmd(rec, "labels", {}, timeout=timeout)
        definitions = []
        if read.get("ok") and isinstance(read.get("labels"), list):
            definitions = [row for row in read["labels"]
                           if isinstance(row, dict)]
        for row in definitions:
            name = str(row.get("name") or "")
            if name == label or name.casefold() == label.casefold():
                found_id = str(row.get("id") or "")
                if found_id:
                    self.registry.set_label_outcome(
                        rec.id, "set", label_id=found_id)
                    return {"ok": True, "label_id": found_id,
                            "label": label, "label_state": "set",
                            "reused": True}
        color: Any = None
        if rec.label_id:
            for row in definitions:
                if str(row.get("id") or "") == rec.label_id:
                    color = row.get("color")
                    break
        payload: dict[str, Any] = {
            "label_id": rec.label_id or "", "name": label,
            "deleted": False}
        if isinstance(color, int) and not isinstance(color, bool):
            payload["color"] = color
        verdict = self._bridge_cmd(rec, "label_edit", payload,
                                   timeout=timeout)
        if verdict.get("ok"):
            label_id = str(verdict.get("label_id") or "")
            if not label_id:
                return self._label_failed(
                    rec, "the bridge accepted the label but returned "
                         "no id for it — the write is unproven")
            self.registry.set_label_outcome(rec.id, "set",
                                            label_id=label_id)
            return {"ok": True, "label_id": label_id,
                    "label": label, "label_state": "set"}
        return self._label_failed(
            rec, str(verdict.get("error") or
                     "the bridge refused the label"))

    def _label_failed(self, rec: AccountRecord,
                      reason: str) -> dict[str, Any]:
        """Record a refused label attempt (D5) and return the same
        verdict the caller reports: state "failed", the reason in
        plain words, the link untouched."""
        self.registry.set_label_outcome(rec.id, "failed", error=reason)
        return {"ok": False, "error": reason,
                "label": (rec.label or "").strip(),
                "label_state": "failed"}

    def _on_linked(self, account_id: str) -> None:
        """The link just landed (D5): record it, then apply a
        pending account label over the bridge's own label verbs.
        Only "pending" / "failed" labels are attempted here — a
        "set" label is already WhatsApp's truth, and re-applying
        it on every reconnect would resurrect a definition the
        owner deleted in WhatsApp on purpose.  A failed apply
        records its reason on the record; the link stands either
        way.  Never raises: a label attempt must not break the
        link it rides on."""
        self.registry.set_status(account_id, "linked")
        try:
            rec = self.registry.get(account_id)
            if rec is not None and (rec.label or "").strip() \
                    and (rec.label_state or "").strip().lower() \
                    in ("pending", "failed"):
                self.apply_account_label(rec)
        except Exception:  # noqa: BLE001 - the link is the fact;
            pass            # a label attempt never breaks it

    # ── identity + adoption (orphanfix) ─────────────────────────
    @staticmethod
    def _jid_digits(user: Any) -> str:
        """The digits of a JID's local part (device suffix and
        domain stripped) — the account binding in a status
        payload."""
        local = str(user or "").split("@")[0].split(":")[0]
        return re.sub(r"\D", "", local)

    def _process_evidence(self, rec: AccountRecord,
                          pid: int | None) -> tuple[str, str, bool]:
        """(engine, cmdline, binds) from the OS's view of the
        listening pid: the engine its image names ("" when the
        image is not a bridge program), its command line, and
        whether that command line carries THIS account's
        ``--port`` and ``--creds`` (the launch shape every Devon
        bridge runs with — account binding in OS evidence)."""
        if pid is None:
            return "", "", False
        image = self._inspector.process_image(pid)
        if not image:
            return "", "", False
        exe, cmdline = str(image[0] or ""), str(image[1] or "")
        engine = ""
        base = Path(exe).name.lower() if exe else ""
        if base in ("whatsapp-bridge", "whatsapp-bridge.exe",
                    "whatsapp-bridge-linux"):
            engine = "go"
        elif "whatsapp-bridge.mjs" in cmdline:
            engine = "node"
        binds = False
        if cmdline and rec.creds_dir:
            creds = str(Path(rec.creds_dir))
            alt = creds.replace("\\", "/")
            port_ok = (f"--port {rec.port}" in cmdline
                       or f"--port={rec.port}" in cmdline)
            binds = bool(port_ok and (creds in cmdline
                                      or alt in cmdline))
        return engine, cmdline, binds

    def verify_bridge_identity(self, rec: AccountRecord,
                               ) -> BridgeIdentity:
        """Decide whether the process serving ``rec``'s port is
        THIS account's bridge, on evidence — never on whether
        this process spawned it.  See :class:`BridgeIdentity`
        for the evidence rules; a refusal always names the check
        that failed."""
        ident = BridgeIdentity()
        if rec.platform != "whatsapp" or not rec.port:
            ident.reason = "not a WhatsApp bridge record"
            return ident
        ident.pid = self._inspector.listener_pid(rec.port)
        reply = self._status_reply(rec)
        if reply is None:
            ident.reason = ("nothing on the port answers the "
                            "bridge protocol")
            return ident
        ident.program = str(reply.get("program") or "")
        ident.user = str(reply.get("user") or "")
        _build = reply.get("build")
        ident.build = dict(_build) if isinstance(_build, dict) else {}
        program_engine = ""
        for prefix, eng in (("gobridge/", "go"),
                            ("nomorals-whatsapp-bridge/", "node")):
            if ident.program.startswith(prefix):
                program_engine = eng
                break
        proc_engine, _cmdline, binds = self._process_evidence(
            rec, ident.pid)
        account_digits = re.sub(r"\D", "", str(rec.identity or ""))
        user_digits = self._jid_digits(ident.user)
        if user_digits:
            if user_digits != account_digits:
                ident.reason = ("the bridge on the port serves a "
                                "different account")
                return ident
            # The payload names this account.  Program evidence:
            # the payload's own marker, or the OS image of the
            # listening pid (a pre-marker bridge binary still
            # proves itself by image).
            if program_engine:
                ident.verified = True
                ident.engine = program_engine
                ident.via = ("protocol",) + (("process",)
                                             if proc_engine else ())
                return ident
            if proc_engine:
                ident.verified = True
                ident.engine = proc_engine
                ident.via = ("protocol", "process")
                return ident
            ident.reason = ("it answers as this account but "
                            "carries no program identity Devon "
                            "can verify (no program marker in its "
                            "status, and its process image is not "
                            "readable as her bridge program)")
            return ident
        # Not linked (pairing, logged out): no JID to bind.  The
        # OS evidence must carry it alone — her bridge program,
        # launched with this account's port + session directory.
        if binds and (program_engine or proc_engine):
            ident.verified = True
            ident.engine = program_engine or proc_engine
            ident.via = ("process",)
            return ident
        ident.reason = ("it is not linked to any account, and "
                        "its process does not carry this "
                        "account's port and session directory")
        return ident

    def adopt(self, rec: AccountRecord) -> BridgeIdentity | None:
        """Bring a surviving bridge under supervision: when the
        process on the record's port verifies as this account's
        bridge AND its build proves the current capability, it
        gains a live entry with an adopted-process handle —
        health, the reap path and stop() (including the update
        quiesce) work on it exactly as on a spawned bridge.
        Returns the verified identity, or None when nothing
        verifiable is there (the caller keeps today's passive
        by-port behavior) or when the survivor is verified but
        stale — a pre-fix binary is never adopted, it is
        replaced (see _replace_stale_survivor).  Identity for
        STOPPING is untouched: stop_bridge_process still
        verifies a stale survivor, so it can be stopped."""
        if rec.platform != "whatsapp" or not rec.port:
            return None
        if self._alive(rec.id):
            return None
        ident = self.verify_bridge_identity(rec)
        if not ident.verified or ident.pid is None:
            return None
        if not ident.proves_view_once:
            # Verified as this account's bridge, but its build
            # cannot prove the view-once capability (a
            # pre-2026-11-12 binary: no build block).  NOT
            # adopted: serving through it keeps the pre-fix
            # recognition dead — no view-once event ever arrives
            # — and ensure_running would report "Serving" while
            # the current binary never launches.
            return None
        handle = AdoptedProcess(self._inspector, ident.pid)
        live = _Live(proc=handle,
                     bridge_engine=ident.engine
                     or self._engine_of(rec.id),
                     launched_at=time.time(), adopted=True)
        with self._lock:
            current = self._live.get(rec.id)
            if current is not None and current.proc is not None \
                    and not self._proc_dead(current.proc):
                return None  # a live entry landed meanwhile
            self._live[rec.id] = live
        return ident

    def _replace_stale_survivor(
            self, rec: AccountRecord) -> tuple[str, str]:
        """Stop a verified-but-stale survivor so the current
        bridge binary can launch in its place.

        Returns (status, detail): \"replaced\" when a stale
        survivor was stopped and the port is free; \"current\"
        when the bridge on the port already proves the
        capability (nothing to replace — reachable only when
        the bridge changed between two probes); \"stranger\"
        when nothing verifiable is there; \"blocked\" when the
        survivor is stale but could not be stopped.  Identity
        first: only a process verified as THIS account's bridge
        is ever signalled — the stop runs through
        stop_bridge_process, whose own identity check is the
        gate.  A stale survivor is Devon's own bridge, so it is
        stoppable; a stranger is never touched."""
        ident = self.verify_bridge_identity(rec)
        if not ident.verified or ident.pid is None:
            return "stranger", (ident.reason or
                                "nothing verifiable on the port")
        if ident.proves_view_once:
            return "current", ""
        ok, detail = self.stop_bridge_process(rec)
        if not ok:
            return "blocked", detail
        return "replaced", ""

    def stop_bridge_process(self, rec: AccountRecord, *,
                            timeout: float = 5.0,
                            ) -> tuple[bool, str]:
        """Stop the bridge serving ``rec``'s port when this
        process holds no handle for it — the quiesce's orphan
        path and the owner-stop enforcement.  Identity first:
        only a process verified as THIS account's bridge is
        ever signalled; anything else is refused by name and
        left running.  Graceful first (terminate), kill only on
        timeout — the same escalation a spawned bridge gets."""
        ident = self.verify_bridge_identity(rec)
        if not ident.verified:
            return False, (
                f"a bridge is listening on port {rec.port} but "
                f"is not a process this Devon started, and it "
                f"does not identify as Devon's bridge for this "
                f"account ({ident.reason}) — Devon cannot stop "
                f"it, and it may hold its program file")
        if ident.pid is None:
            return False, (
                f"the bridge on port {rec.port} verifies as "
                f"Devon's ({ident.program or 'her bridge program'}"
                f") but this platform cannot resolve the "
                f"listening process to stop it — it may hold "
                f"its program file")
        handle = AdoptedProcess(self._inspector, ident.pid)
        if not self._proc_dead(handle):
            with contextlib.suppress(Exception):
                handle.terminate()
            if not self._wait_dead(handle, timeout):
                with contextlib.suppress(Exception):
                    handle.kill()
                self._wait_dead(handle, 2.0)
        if self._proc_dead(handle):
            return True, (f"stopped the surviving bridge for "
                          f"{rec.id} (identity verified via "
                          f"{', '.join(ident.via)})")
        return False, (f"the surviving bridge for {rec.id} is "
                       f"still running after terminate and kill")

    def status_all(self, *, probe: bool = True) -> list[dict[str, Any]]:
        for rec in self.registry.all():
            if rec.platform == "whatsapp":
                self._reap(rec.id)
        out = []
        for rec in self.registry.all():
            row = rec.to_dict()
            with self._lock:
                live = self._live.get(rec.id)
                if live is not None and live.last_error:
                    # the live entry's word is fresher than the
                    # stored one (a death this process witnessed)
                    row["last_error"] = live.last_error
            row["process"] = "running" if self._alive(rec.id) else "—"
            if probe and rec.platform == "whatsapp" \
                    and row["process"] == "running":
                row["status"] = self.probe(rec)
            out.append(row)
        return out

    def counts(self, *, probe: bool = True) -> dict[str, int]:
        rows = self.status_all(probe=probe)
        return {
            "registered": len(rows),
            "connected": sum(1 for r in rows
                             if r.get("status") == "linked"),
            # dropped: known to the registry, believed linked once,
            # currently unreachable — the supervision sweep's quarry.
            "dropped": sum(1 for r in rows
                           if r.get("status") == "down"),
        }


class PoolSupervision:
    """The supervision sweep (§15): one pass over the registry that
    flips account states to what is TRUE right now.

    - WhatsApp: an account believed linked whose bridge process is
      gone gets probed over the bridge protocol (a bridge Devon did
      not spawn — e.g. surviving a Devon restart — still answers).
      Probe says down → the record flips to ``down`` (dropped) and
      the bridge is relaunched through the supervisor's own start —
      the bridge's internal reconnect policy then owns the session;
      the sweep never writes "linked" itself, the next probe earns
      it back.  Relaunches are throttled per account so a bridge
      that keeps dying is not fork-bombed.
    - Telegram: a linked account is probed through the pairer's
      session prober (throttled — an MTProto authorization check is
      a network round-trip).  Unauthorized → ``down``.  A down
      Telegram account is NEVER auto-relaunched: re-login needs a
      fresh code from the owner, and pretending otherwise would be
      a fake "connected".
    - Pairing flows that outlived their TTL are expired by the
      pairer as part of the same pass.

    ``pairer`` is duck-typed (probe / expire_flows) so this module
    never imports the Telethon layer.
    """

    def __init__(self, registry: PairingRegistry,
                 supervisor: "BridgeSupervisor | None" = None,
                 pairer: Any = None, *,
                 clock: Callable[[], float] = time.time,
                 tg_probe_interval: float = 300.0,
                 relaunch_interval: float = 300.0) -> None:
        self.registry = registry
        self.supervisor = supervisor
        self.pairer = pairer
        self._clock = clock
        self.tg_probe_interval = float(tg_probe_interval)
        self.relaunch_interval = float(relaunch_interval)
        self._tg_probed_at: dict[str, float] = {}
        self._relaunched_at: dict[str, float] = {}

    def sweep(self) -> list[dict[str, Any]]:
        """Run one pass; returns the list of state changes made."""
        changes: list[dict[str, Any]] = []
        if self.pairer is not None:
            try:
                for account_id in self.pairer.expire_flows():
                    changes.append({"account": account_id,
                                    "change": "pairing flow expired"})
            except Exception:  # noqa: BLE001 - expiry is best-effort
                pass
        for rec in self.registry.all():
            if rec.platform == "whatsapp" and self.supervisor is not None:
                change = self._sweep_whatsapp(rec)
            elif rec.platform == "telegram" and self.pairer is not None:
                change = self._sweep_telegram(rec)
            else:
                change = None
            if change:
                changes.append(change)
        return changes

    def _sweep_whatsapp(self, rec: AccountRecord) -> dict[str, Any] | None:
        sup = self.supervisor
        assert sup is not None
        if rec.status == "stopped":
            # The owner's stop is STICKY (the personal-surface
            # live gate): a bridge that survived its own stop —
            # or the restart that carried the stop — is never
            # adopted back into service.  When one is still
            # serving on the account's port and verifies as this
            # account's bridge, the stop is enforced again; an
            # unverifiable listener is left alone (Devon never
            # kills a process she cannot prove is hers — the
            # update quiesce names it instead).
            if sup.is_running(rec.id) \
                    or not sup.bridge_serving(rec):
                return None
            ok, detail = sup.stop_bridge_process(rec)
            if ok:
                return {"account": rec.id,
                        "change": "owner-stopped account's "
                                  f"surviving bridge stopped "
                                  f"({detail})"}
            return None
        if sup.is_running(rec.id):
            return None  # the bridge's own policy owns a live process
        probed = sup.probe(rec)
        if probed == "linked":
            # A survivor answering as this account is ADOPTED
            # when its identity verifies AND its build proves
            # the current capability — supervision gains a
            # handle (health, reap, stop) instead of a by-port
            # shrug.  Unverifiable: today's passive behavior.
            if sup.adopt(rec) is not None:
                if rec.status != "linked":
                    # A survivor answering as this account: the
                    # link is earned back AND a pending label is
                    # applied (D5: _on_linked).
                    sup._on_linked(rec.id)
                    return {"account": rec.id,
                            "change": "probe found the bridge linked"}
                return None
            # A verified-but-stale survivor is REPLACED, not
            # adopted: serving through it keeps the pre-fix
            # recognition dead (view-once never arrives).  The
            # stop frees the port; fall through to the
            # down+relaunch path below, which brings up the
            # current binary (throttled, like any relaunch).  A
            # stranger stays passive; a blocked stop retries on
            # a later sweep.
            status, _why = sup._replace_stale_survivor(rec)
            if status != "replaced":
                return None
            # fall through to the down+relaunch path below
        change = None
        if rec.status != "down":
            self.registry.set_status(rec.id, "down")
            change = {"account": rec.id,
                      "change": f"{rec.status} → down (bridge gone)"}
        now = self._clock()
        last = self._relaunched_at.get(rec.id, 0.0)
        if now - last >= self.relaunch_interval:
            self._relaunched_at[rec.id] = now
            try:
                sup.start(rec.id)
                change = {"account": rec.id,
                          "change": "dropped — bridge relaunched; "
                                    "its reconnect policy owns the "
                                    "session until a probe earns "
                                    "'linked' back"}
            except PairingUnavailable as exc:  # noqa: BLE001
                # The machine cannot run the bridge at all (no
                # node): say so by name, once per throttled attempt
                # — never a crash-loop, never a bare "failed".
                change = {"account": rec.id,
                          "change": f"relaunch blocked: {exc}"}
            except Exception as exc:  # noqa: BLE001
                change = {"account": rec.id,
                          "change": f"relaunch failed: {exc}"}
        return change

    def _sweep_telegram(self, rec: AccountRecord) -> dict[str, Any] | None:
        if rec.status != "linked":
            return None
        now = self._clock()
        last = self._tg_probed_at.get(rec.id, 0.0)
        if now - last < self.tg_probe_interval:
            return None
        self._tg_probed_at[rec.id] = now
        try:
            state = self.pairer.probe(rec)
        except Exception:  # noqa: BLE001 - a failed probe is not a
            return None                 # verdict; state stays as-is
        if state != "linked" and rec.status != "down":
            self.registry.set_status(rec.id, "down")
            return {"account": rec.id,
                    "change": "linked → down (session probe: "
                              "not authorized)"}
        return None


def default_supervisor(workspace_dir: str | Path) -> BridgeSupervisor:
    """The production supervisor rooted at the runtime workspace:
    registry under data/social/, sessions under data/whatsapp_sessions/,
    bridge script at the repo's bridge/whatsapp-bridge.mjs."""
    root = Path(workspace_dir)
    registry = PairingRegistry(root / "data" / "social"
                               / "paired_accounts.json")
    repo_root = Path(__file__).resolve().parents[2]
    return BridgeSupervisor(
        registry,
        bridge_path=repo_root / "bridge" / "whatsapp-bridge.mjs",
        sessions_root=root / "data" / "whatsapp_sessions")
