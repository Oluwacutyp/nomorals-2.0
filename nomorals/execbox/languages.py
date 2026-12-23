"""Language registry + detection specialist for the execbox department.

One specialist owns everything language-shaped: the registry of
runnable languages (binary candidates, compile/run command
templates, file extension, shebang names), alias normalization
(``py``/``js``/``ts``/``c++`` … are first-class spellings, not
"unsupported language" errors), availability probing with a
stampede-proof cache, and detection by extension, shebang
(including ``env -S`` and versioned interpreters like
``python3.11``), or content heuristic.

Capability is invariant: every language stays registered on every
profile; only *availability* (is the binary installed here?) is
reported.  Command templates use ``{bin}`` / ``{work}`` / ``{src}``
placeholders; the runner shell-quotes every substitution.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

__all__ = [
    "ALIASES",
    "EXT_TO_LANG",
    "LANGUAGE_SPECS",
    "Language",
    "detect_language",
    "normalize_language",
    "probe_languages",
]

#: name -> {bins, ext, shebang, compile?, run?}.  ``run`` defaults to
#: ``{bin} {src}`` in the runner; languages whose binary needs a
#: subcommand or flag (deno, awk, powershell, sqlite…) declare it.
LANGUAGE_SPECS: dict[str, dict[str, Any]] = {
    "python": {"bins": ("python3", "python"), "ext": "py",
               "shebang": ("python", "python3")},
    "javascript": {"bins": ("node", "nodejs"), "ext": "js",
                   "shebang": ("node", "nodejs")},
    "typescript": {"bins": ("deno", "bun", "ts-node"), "ext": "ts",
                   "shebang": ("deno", "bun", "ts-node"),
                   "run_by_bin": {"deno": "{bin} run --quiet {src}",
                                  "bun": "{bin} {src}",
                                  "ts-node": "{bin} {src}"}},
    "bash": {"bins": ("bash", "sh"), "ext": "sh",
             "shebang": ("bash", "sh")},
    "zsh": {"bins": ("zsh",), "ext": "zsh", "shebang": ("zsh",)},
    "fish": {"bins": ("fish",), "ext": "fish", "shebang": ("fish",)},
    "powershell": {"bins": ("pwsh", "powershell"), "ext": "ps1",
                   "shebang": ("pwsh", "powershell"),
                   "run": "{bin} -NoProfile -File {src}"},
    "ruby": {"bins": ("ruby",), "ext": "rb", "shebang": ("ruby",)},
    "perl": {"bins": ("perl",), "ext": "pl", "shebang": ("perl",)},
    "php": {"bins": ("php",), "ext": "php", "shebang": ("php",)},
    "lua": {"bins": ("lua", "lua5.4", "lua5.3", "luajit"),
            "ext": "lua", "shebang": ("lua", "luajit")},
    "tcl": {"bins": ("tclsh",), "ext": "tcl", "shebang": ("tclsh",)},
    "awk": {"bins": ("awk", "gawk", "mawk"), "ext": "awk",
            "shebang": ("awk", "gawk", "mawk"),
            "run": "{bin} -f {src}"},
    "julia": {"bins": ("julia",), "ext": "jl", "shebang": ("julia",)},
    "deno": {"bins": ("deno",), "ext": "ts", "shebang": ("deno",),
             "run": "{bin} run --quiet {src}"},
    "bun": {"bins": ("bun",), "ext": "ts", "shebang": ("bun",)},
    "r": {"bins": ("Rscript",), "ext": "R", "shebang": ("Rscript",)},
    "haskell": {"bins": ("runghc", "runhaskell"), "ext": "hs",
                "shebang": ("runghc", "runhaskell")},
    "elixir": {"bins": ("elixir",), "ext": "exs",
               "shebang": ("elixir",)},
    "dart": {"bins": ("dart",), "ext": "dart", "shebang": ("dart",)},
    "zig": {"bins": ("zig",), "ext": "zig", "shebang": ("zig",),
            "run": "{bin} run {src}"},
    "swift": {"bins": ("swift",), "ext": "swift",
              "shebang": ("swift",)},
    "kotlin": {"bins": ("kotlin",), "ext": "kts",
               "shebang": ("kotlin",)},
    "groovy": {"bins": ("groovy",), "ext": "groovy",
               "shebang": ("groovy",)},
    "java": {"bins": ("java",), "ext": "java", "shebang": ("java",)},
    "sqlite": {"bins": ("sqlite3",), "ext": "sql",
               "shebang": ("sqlite3",),
               "run": "{bin} :memory: < {src}"},
    "octave": {"bins": ("octave",), "ext": "m",
               "shebang": ("octave",), "run": "{bin} --quiet {src}"},
    "crystal": {"bins": ("crystal",), "ext": "cr",
                "shebang": ("crystal",), "run": "{bin} run {src}"},
    "c": {"bins": ("gcc", "cc", "clang"), "ext": "c",
          "shebang": ("gcc", "cc", "clang"),
          "compile": "{bin} -O1 -o {work}/prog {src}",
          "run": "{work}/prog"},
    "cpp": {"bins": ("g++", "clang++"), "ext": "cpp",
            "shebang": ("g++", "clang++", "c++"),
            "compile": "{bin} -O1 -o {work}/prog {src}",
            "run": "{work}/prog"},
    "rust": {"bins": ("rustc",), "ext": "rs", "shebang": ("rustc",),
             "compile": "{bin} -O -o {work}/prog {src}",
             "run": "{work}/prog"},
    "go": {"bins": ("go",), "ext": "go", "shebang": ("go",),
           "compile": "cd {work} && {bin} build -o prog {src}",
           "run": "cd {work} && ./prog"},
    "nim": {"bins": ("nim",), "ext": "nim", "shebang": ("nim",),
            "compile": "{bin} c --hints:off -o:{work}/prog {src}",
            "run": "{work}/prog"},
}

#: Owner spellings -> canonical language.  Truly free surface: the
#: name the owner naturally types is the name that runs.
ALIASES: dict[str, str] = {
    "py": "python", "python3": "python", "py3": "python",
    "js": "javascript", "node": "javascript", "nodejs": "javascript",
    "mjs": "javascript", "cjs": "javascript",
    "ts": "typescript", "tsx": "typescript", "mts": "typescript",
    "sh": "bash", "shell": "bash",
    "ps1": "powershell", "pwsh": "powershell", "ps": "powershell",
    "rb": "ruby", "pl": "perl", "pm": "perl",
    "c++": "cpp", "cxx": "cpp", "cc": "cpp",
    "rs": "rust", "golang": "go",
    "rscript": "r", "hs": "haskell", "ex": "elixir", "exs": "elixir",
    "sql": "sqlite", "sqlite3": "sqlite",
    "kt": "kotlin", "kts": "kotlin", "cr": "crystal",
    "jl": "julia", "tclsh": "tcl",
}

EXT_TO_LANG: dict[str, str] = {
    "py": "python", "pyw": "python", "pyi": "python",
    "js": "javascript", "mjs": "javascript", "cjs": "javascript",
    "jsx": "javascript",
    "ts": "typescript", "tsx": "typescript", "mts": "typescript",
    "cts": "typescript",
    "sh": "bash", "bash": "bash", "zsh": "zsh", "fish": "fish",
    "ps1": "powershell", "psm1": "powershell",
    "rb": "ruby", "pl": "perl", "pm": "perl", "php": "php",
    "lua": "lua", "tcl": "tcl", "awk": "awk", "jl": "julia",
    "r": "r", "hs": "haskell", "lhs": "haskell",
    "ex": "elixir", "exs": "elixir", "dart": "dart", "zig": "zig",
    "swift": "swift", "kt": "kotlin", "kts": "kotlin",
    "groovy": "groovy", "java": "java", "sql": "sqlite",
    "m": "octave", "cr": "crystal", "nim": "nim",
    "c": "c", "h": "c",
    "cpp": "cpp", "cc": "cpp", "cxx": "cpp", "c++": "cpp",
    "hpp": "cpp", "hh": "cpp", "hxx": "cpp",
    "rs": "rust", "go": "go",
}


@dataclass
class Language:
    """One registered language and its availability on this box."""

    name: str
    binary: str = ""
    available: bool = False
    compiles: bool = False
    extensions: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready registry row."""
        return {"name": self.name, "binary": self.binary,
                "available": self.available, "compiles": self.compiles,
                "extensions": list(self.extensions),
                "aliases": list(self.aliases)}


def normalize_language(lang: str) -> str:
    """Canonical language name for any owner spelling ('' if empty).

    Unknown names pass through lowercased so the runner can refuse
    them by name with the full registry listed.
    """
    name = (lang or "").strip().lower()
    return ALIASES.get(name, name)


_cache: Optional[dict[str, Language]] = None
_cache_at = 0.0
_cache_lock = threading.Lock()
_CACHE_TTL_S = 30.0


def probe_languages(*, refresh: bool = False) -> dict[str, Language]:
    """Registry probed against this box (cached 30 s, stampede-proof).

    Probing every language's binary candidates with ``shutil.which``
    on every run was pure repeated work; the cache makes repeat
    discovery ~free while ``refresh=True`` (or the TTL) recovers
    instantly when the owner installs a toolchain mid-session.
    Callers receive copies — mutating a returned ``Language`` can
    never poison the cache for the next caller.
    """
    global _cache, _cache_at
    now = time.monotonic()
    with _cache_lock:
        if _cache is not None and not refresh \
                and now - _cache_at < _CACHE_TTL_S:
            return {n: dataclasses.replace(lang)
                    for n, lang in _cache.items()}
        out: dict[str, Language] = {}
        for name, spec in LANGUAGE_SPECS.items():
            binary = ""
            for cand in spec["bins"]:
                binary = shutil.which(cand) or ""
                if binary:
                    break
            out[name] = Language(
                name=name, binary=binary, available=bool(binary),
                compiles="compile" in spec,
                extensions=tuple(sorted(
                    e for e, lang in EXT_TO_LANG.items()
                    if lang == name)),
                aliases=tuple(sorted(
                    a for a, lang in ALIASES.items() if lang == name)))
        _cache = out
        _cache_at = time.monotonic()
        return {n: dataclasses.replace(lang) for n, lang in out.items()}


def _shebang_language(first_line: str) -> str:
    """Language from a shebang, incl. ``env -S``/assignments/versions."""
    if not first_line.startswith("#!"):
        return ""
    parts = first_line[2:].strip().split()
    if not parts:
        return ""
    prog = os.path.basename(parts[0])
    args = parts[1:]
    if prog == "env":
        # Skip flags (-S, -i, --) and VAR=value assignments.
        while args and (args[0].startswith("-") or "=" in args[0]):
            args = args[1:]
        if not args:
            return ""
        prog = os.path.basename(args[0])
    # Versioned interpreters: python3.11 -> python, lua5.4 -> lua,
    # node18 -> node, ruby3.2 -> ruby.
    base = re.sub(r"[\d.]+$", "", prog) or prog
    for candidate in (prog, base, prog.rstrip("0123456789.")):
        canonical = normalize_language(candidate)
        if canonical in LANGUAGE_SPECS:
            return canonical
        for name, spec in LANGUAGE_SPECS.items():
            if candidate in spec.get("shebang", ()):
                return name
    return ""


def detect_language(code: str = "", filename: str = "") -> str:
    """Detect language by extension, shebang, or content heuristic.

    Heuristic order matters and is deliberate: unambiguous markers
    (C++ headers, Go package, Java main, SQL, PHP tag) win before
    the overlapping families (JS ESM ``import … from`` before
    Python ``import``; PHP ``echo`` before shell ``echo``).
    """
    fname = (filename or "").strip()
    if fname and "." in fname:
        ext = fname.rsplit(".", 1)[-1].lower()
        if ext in EXT_TO_LANG:
            return EXT_TO_LANG[ext]
    text = code or ""
    first = text.strip().splitlines()[:1]
    if first:
        found = _shebang_language(first[0].strip())
        if found:
            return found
    lowered = text.lower()
    if "#include <iostream>" in lowered or "std::" in lowered \
            or "cout" in lowered:
        return "cpp"
    if "#include" in lowered and "int main" in lowered:
        return "c"
    if "package main" in lowered or re.search(r"\bfunc\s+main\s*\(",
                                              lowered):
        return "go"
    if re.search(r"\bfn\s+main\b|use\s+std::|println!", lowered):
        return "rust"
    if "public static void main" in lowered \
            or "system.out.print" in lowered:
        return "java"
    if lowered.lstrip().startswith("<?php"):
        return "php"
    if re.search(r"(?m)^\s*(select|insert\s+into|create\s+table|"
                 r"update\s+\w+\s+set|delete\s+from)\b", lowered) \
            and re.search(r"\b(from|values|where|table)\b", lowered):
        return "sqlite"
    if re.search(r"\binterface\s+\w+\s*\{|:\s*(string|number|boolean)"
                 r"\b|enum\s+\w+\s*\{", text) \
            and re.search(r"\b(const|let|function|export)\b", lowered):
        return "typescript"
    if re.search(r"\bimport\s+[\w{*'\"].*\bfrom\s+['\"]|"
                 r"\bexport\s+(default|const|function|class)\b|"
                 r"console\.|require\(|=>|"
                 r"\b(const|let|var)\s+\w+\s*=", lowered):
        return "javascript"
    if re.search(r"\b(def\s+\w+\s*\(|import\s+\w|from\s+\w+\s+import|"
                 r"print\(|if\s+__name__|class\s+\w+\s*(\(|:))",
                 lowered):
        return "python"
    if re.search(r"\b(write-host|get-childitem|\$env:|\$_\b)", lowered):
        return "powershell"
    if re.search(r"(^|\n)\s*(echo|export|source|readonly|cd\s|"
                 r"if\s*\[|for\s+\w+\s+in|while\s)", lowered):
        return "bash"
    if re.search(r"\b(my|our|say)\s+\$\w|\bprint\s+\$\w|use\s+strict",
                 lowered):
        return "perl"
    if re.search(r"\b(attr_accessor|require_relative|puts\s+['\"]|"
                 r"def\s+\w+.*\bend\b)", lowered, re.S):
        return "ruby"
    if re.search(r"\blocal\s+[a-z_]+\s*=|function\s+\w+\s*\(.*\)\s*"
                 r".*\bend\b", lowered, re.S):
        return "lua"
    if re.search(r"\b(library|require)\s*\(\s*['\"]?\w+['\"]?\s*\)|"
                 r"\w+\s*<-\s", text):
        return "r"
    if re.search(r"(?m)^\s*module\s+\w+|::\s*IO\s|main\s*=\s*do\b",
                 text):
        return "haskell"
    if "println!" in lowered or re.search(r"\bprintln\s*\(", lowered):
        return "julia"
    if re.search(r"\b(puts|proc|set)\s+[\"{a-z]", lowered):
        return "tcl"
    return ""
