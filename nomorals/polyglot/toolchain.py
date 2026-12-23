"""Toolchain detection + self-provision seam.

Honesty rule: a toolchain is 'installed' only if the binary resolves on
PATH *and* its version probe succeeds. Provisioning is a plan + an
injectable executor seam; the default executor refuses to run anything
(it returns the plan labelled not_executed) so no code path can claim a
compiler exists because a plan was written down. Callers that hold
owner approval inject a real executor (apt/brew/rustup/winget/...)."""
from __future__ import annotations

import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

# language -> (binaries in preference order, version args)
TOOLCHAINS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "python": (("python3", "python"), ("--version",)),
    "c": (("cc", "gcc", "clang"), ("--version",)),
    "cpp": (("c++", "g++", "clang++"), ("--version",)),
    "go": (("go",), ("version",)),
    "rust": (("rustc",), ("--version",)),
    "cargo": (("cargo",), ("--version",)),
    "node": (("node",), ("--version",)),
    "typescript": (("tsc",), ("--version",)),
    "cuda": (("nvcc",), ("--version",)),
    "java": (("java",), ("-version",)),
    "ffmpeg": (("ffmpeg",), ("-version",)),
}

_PROVISION: dict[str, dict[str, str]] = {
    # language -> os-family -> command a provisioner WOULD run
    "go": {"linux": "apt-get install -y golang-go  # or tarball from go.dev/dl",
           "darwin": "brew install go", "windows": "winget install GoLang.Go"},
    "rust": {"linux": "curl https://sh.rustup.rs -sSf | sh -s -- -y",
             "darwin": "curl https://sh.rustup.rs -sSf | sh -s -- -y",
             "windows": "winget install Rustlang.Rustup"},
    "c": {"linux": "apt-get install -y build-essential",
          "darwin": "xcode-select --install", "windows": "winget install LLVM.LLVM"},
    "cpp": {"linux": "apt-get install -y build-essential",
            "darwin": "xcode-select --install", "windows": "winget install LLVM.LLVM"},
    "node": {"linux": "apt-get install -y nodejs  # or nodesource setup",
             "darwin": "brew install node", "windows": "winget install OpenJS.NodeJS"},
    "typescript": {"linux": "npm install -g typescript",
                   "darwin": "npm install -g typescript",
                   "windows": "npm install -g typescript"},
    "cuda": {"linux": "apt-get install -y nvidia-cuda-toolkit  # GPU host only",
             "darwin": "unsupported (no CUDA on macOS)",
             "windows": "winget install Nvidia.CUDA"},
    "cargo": {"linux": "curl https://sh.rustup.rs -sSf | sh -s -- -y",
             "darwin": "curl https://sh.rustup.rs -sSf | sh -s -- -y",
             "windows": "winget install Rustlang.Rustup"},
    "java": {"linux": "apt-get install -y default-jdk",
             "darwin": "brew install openjdk", "windows": "winget install Microsoft.OpenJDK.21"},
    "ffmpeg": {"linux": "apt-get install -y ffmpeg",
               "darwin": "brew install ffmpeg", "windows": "winget install Gyan.FFmpeg"},
}


@dataclass
class ToolchainStatus:
    language: str
    installed: bool
    binary: str | None = None
    path: str | None = None
    version: str = ""

    def as_dict(self) -> dict:
        return {"language": self.language, "installed": self.installed,
                "binary": self.binary, "path": self.path, "version": self.version}


def _os_family(system: str | None = None) -> str:
    s = (system or platform.system()).lower()
    return {"linux": "linux", "darwin": "darwin", "windows": "windows"}.get(s, s)


def detect(language: str, which: Callable = shutil.which,
           runner: Callable = subprocess.run) -> ToolchainStatus:
    binaries, vargs = TOOLCHAINS[language]
    for binary in binaries:
        path = which(binary)
        if not path:
            continue
        try:
            proc = runner([path, *vargs], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        if proc.returncode == 0 and out:
            return ToolchainStatus(language, True, binary, path, out[0][:120])
    return ToolchainStatus(language, False)


def detect_all() -> dict[str, ToolchainStatus]:
    return {lang: detect(lang) for lang in TOOLCHAINS}


@dataclass
class ProvisionPlan:
    language: str
    os_family: str
    command: str | None
    already_installed: bool
    executed: bool = False
    status: str = "planned"  # planned|not_executed|installed|failed|unsupported
    detail: str = ""

    def as_dict(self) -> dict:
        return vars(self).copy()


def provision_plan(language: str, system: str | None = None,
                   status: ToolchainStatus | None = None) -> ProvisionPlan:
    fam = _os_family(system)
    st = status or detect(language)
    cmd = _PROVISION.get(language, {}).get(fam)
    if st.installed:
        return ProvisionPlan(language, fam, None, True, status="installed",
                             detail=f"{st.binary} {st.version}")
    if cmd is None or cmd.startswith("unsupported"):
        return ProvisionPlan(language, fam, cmd, False, status="unsupported",
                             detail=cmd or f"no provision route for {language} on {fam}")
    return ProvisionPlan(language, fam, cmd, False)


def provision(language: str, executor: Callable[[str], int] | None = None,
              system: str | None = None) -> ProvisionPlan:
    """Self-provision seam. Without an injected executor this NEVER runs
    anything and NEVER reports installed — it returns the plan. With one,
    success is only claimed after re-detection proves the binary works."""
    plan = provision_plan(language, system=system)
    if plan.already_installed or plan.status == "unsupported":
        return plan
    if executor is None:
        plan.status = "not_executed"
        plan.detail = "no executor injected; plan only (honest: not installed)"
        return plan
    plan.executed = True
    rc = executor(plan.command)  # type: ignore[arg-type]
    after = detect(language)
    if rc == 0 and after.installed:
        plan.status, plan.already_installed = "installed", True
        plan.detail = f"{after.binary} {after.version}"
    else:
        plan.status = "failed"
        plan.detail = f"executor rc={rc}, re-detect installed={after.installed}"
    return plan


# Declared physics: version probes wait on child processes (io);
# provisioning runs installers that can wedge (blocking).
detect.__nm_work_kind__ = "io"  # type: ignore[attr-defined]
detect_all.__nm_work_kind__ = "io"  # type: ignore[attr-defined]
provision.__nm_work_kind__ = "blocking_native"  # type: ignore[attr-defined]
