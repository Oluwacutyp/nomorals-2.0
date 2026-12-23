"""Language-parity matrix + fitness scoring.

Stephanie's rule: don't force Python — whatever language the job needs.
This module makes that decision auditable: every significant surface is
scored on workload shape, and the matrix records current language,
best-fit language, route (how it integrates), and evidence. Routes:
in-process (ctypes/C ABI), subprocess-contract (nomorals.tool/1),
bridge (long-lived daemon, e.g. Go WhatsApp), service (TS web),
library (Python orchestration importing best-in-class libs).
"""
from __future__ import annotations

from dataclasses import dataclass

# workload trait -> language affinity (0..5). Deliberately opinionated
# and reviewable; recommend() shows its arithmetic.
AFFINITY: dict[str, dict[str, int]] = {
    #          cpu conc io  eco startup safety ml  web
    "python": {"cpu": 1, "concurrency": 2, "io": 3, "ecosystem": 5,
               "startup": 3, "safety": 3, "ml": 5, "web": 3},
    "c":      {"cpu": 5, "concurrency": 3, "io": 3, "ecosystem": 3,
               "startup": 5, "safety": 1, "ml": 2, "web": 1},
    "cpp":    {"cpu": 5, "concurrency": 4, "io": 3, "ecosystem": 4,
               "startup": 5, "safety": 2, "ml": 4, "web": 1},
    "cuda":   {"cpu": 5, "concurrency": 5, "io": 1, "ecosystem": 3,
               "startup": 2, "safety": 1, "ml": 5, "web": 0},
    "go":     {"cpu": 4, "concurrency": 5, "io": 5, "ecosystem": 4,
               "startup": 5, "safety": 4, "ml": 1, "web": 4},
    "rust":   {"cpu": 5, "concurrency": 5, "io": 4, "ecosystem": 3,
               "startup": 5, "safety": 5, "ml": 2, "web": 3},
    "typescript": {"cpu": 2, "concurrency": 4, "io": 4, "ecosystem": 5,
                   "startup": 4, "safety": 3, "ml": 1, "web": 5},
}
TRAITS = ("cpu", "concurrency", "io", "ecosystem", "startup", "safety", "ml", "web")


def recommend(weights: dict[str, float]) -> list[tuple[str, float]]:
    """Ranked (language, score) for a workload profile. Unknown traits
    raise — a typo must not silently score as zero."""
    unknown = set(weights) - set(TRAITS)
    if unknown:
        raise ValueError(f"unknown traits {sorted(unknown)}; known {TRAITS}")
    scored = [(lang, sum(w * aff[t] for t, w in weights.items()))
              for lang, aff in AFFINITY.items()]
    return sorted(scored, key=lambda kv: (-kv[1], kv[0]))


@dataclass(frozen=True)
class MatrixRow:
    module: str
    current: str
    best_fit: str
    route: str
    status: str  # done|partial|planned|keep
    evidence: str
    rationale: str
    # Declared physics of the surface (wave 19): cpu work wants
    # native/process/mesh, io wants lanes/concurrency, blocking
    # wants sacrificial processes.  Language fitness follows it.
    work_kind: str = "unknown"


# Evidence counts: grep over nomorals/**/*.py at base 62a9389d
# (3817 py files): json.loads 949 files, re.* 615, hashlib 417,
# numpy/torch 315, subprocess 252, ffmpeg 162, ThreadPoolExecutor 164,
# sqlite3 116, asyncio 65, ProcessPoolExecutor 7.
MATRIX: tuple[MatrixRow, ...] = (
    MatrixRow("nomorals/native vecsim/bpe/mlptrain/memextract", "cpp", "cpp",
              "in-process", "done", "4 .cpp kernels, ctypes C ABI",
              "SIMD dot/BPE/MLP already native with Python reference parity"),
    MatrixRow("polyglot scan_text/scan_jsonl (this wave)", "python", "c",
              "in-process", "done", "jsonl stores + token/hash loops repo-wide",
              "per-byte Python loop is the bottleneck; C kernel exact-parity"),
    MatrixRow("bridge/gobridge (WhatsApp)", "go", "go", "bridge", "done",
              "bridge/gobridge/*.go + tests", "whatsmeow ecosystem is Go; goroutines per group"),
    MatrixRow("bridge/desktopbridge", "go", "go", "bridge", "done",
              "bridge/desktopbridge/*.go", "single static binary, OS drivers"),
    MatrixRow("bridge/*.mjs (WhatsApp/call/motion)", "typescript/js", "typescript",
              "bridge", "partial", "bridge/whatsapp-bridge.mjs etc",
              "Baileys/JS ecosystem; type it, keep route"),
    MatrixRow("web/ (pairing, vercel, wordpress)", "php/js", "typescript",
              "service", "planned", "web/pairing.php, web/vercel",
              "web surface belongs in TS end-to-end"),
    MatrixRow("core scheduler/lanes/farm (queueing)", "python", "go",
              "bridge", "planned", "ThreadPoolExecutor in 164 files; queue slowness flagged",
              "many-group fan-out + per-conversation ordering = Go/Rust concurrency; Python keeps policy"),
    MatrixRow("memory retrieval ranking beyond vecsim", "python", "rust",
              "subprocess-contract", "planned", "sqlite3 116 files, re 615 files",
              "index scan/tokenize CPU-bound; Rust safety for long-lived index"),
    MatrixRow("context compression / token counting", "python", "rust",
              "in-process", "planned", "context/engine.py token paths",
              "tokenizer hot loop; bpe.cpp precedent"),
    MatrixRow("media edit / ffmpeg pipelines", "python+ffmpeg", "cpp/cuda",
              "subprocess-contract", "partial", "ffmpeg refs in 162 files",
              "ffmpeg is already native; CUDA filters where GPU exists, honest CPU fallback"),
    MatrixRow("audio/TTS/vision ML inference", "python", "cpp/cuda",
              "subprocess-contract", "partial", "numpy/torch refs in 315 files",
              "Python orchestrates, native runtime (onnx/whisper.cpp style) executes"),
    MatrixRow("llm orchestration / agents / cognition", "python", "python",
              "library", "keep", "largest surface; ecosystem-bound",
              "orchestration is I/O+logic, Python ecosystem wins; push hot leaves out"),
    MatrixRow("finance/trading signal math", "python", "rust",
              "subprocess-contract", "planned", "marketdesk/betdesk jsonl+math",
              "latency + correctness; deterministic native kernels"),
    MatrixRow("browser automation", "python", "typescript",
              "bridge", "planned", "nomorals/browser",
              "Playwright/Puppeteer native ecosystem is TS"),
    MatrixRow("crypto/hashing/signing leaves", "python(hashlib)", "rust",
              "in-process", "partial", "hashlib in 417 files (already C via OpenSSL)",
              "hashlib already native — only move custom loops, not OpenSSL calls"),
    MatrixRow("json/jsonl bulk scan & ETL", "python", "c/rust",
              "in-process", "partial", "json.loads in 949 files",
              "bulk census via scan_jsonl now; full parse stays Python unless profiled"),
    MatrixRow("execbox / sandbox runners", "python", "go/rust",
              "bridge", "planned", "subprocess in 252 files",
              "process supervision, timeouts, cgroups = systems language"),
    MatrixRow("cli/cmdline surface", "python", "python",
              "library", "keep", "nomorals/cmdline",
              "startup acceptable, logic-heavy; native only for proven hot commands"),
)


_ROW_WORK_KINDS = {
    "nomorals/native": "cpu", "polyglot scan": "cpu",
    "bridge/gobridge": "io", "bridge/desktopbridge": "io",
    "bridge/*.mjs": "io", "web/": "io",
    "core scheduler": "io", "memory retrieval": "cpu",
    "context compression": "cpu", "media edit": "blocking_native",
    "audio/TTS": "blocking_native", "llm orchestration": "io",
    "finance/trading": "cpu", "browser automation": "blocking_native",
    "crypto/hashing": "cpu", "json/jsonl": "cpu",
    "execbox": "blocking_native", "cli/cmdline": "io",
}
MATRIX = tuple(
    MatrixRow(r.module, r.current, r.best_fit, r.route, r.status,
              r.evidence, r.rationale,
              next((kind for prefix, kind in _ROW_WORK_KINDS.items()
                    if r.module.startswith(prefix)), "unknown"))
    for r in MATRIX)


def recommend_for_work_kind(kind: str) -> list[tuple[str, float]]:
    """Language ranking for a declared work kind: cpu weights raw
    compute, io weights concurrency+io, blocking weights
    concurrency+safety (supervision), unknown is balanced."""
    profiles = {
        "cpu": {"cpu": 3.0, "safety": 1.0, "startup": 0.5},
        "io": {"io": 3.0, "concurrency": 2.0, "ecosystem": 1.0},
        "blocking_native": {"concurrency": 2.0, "safety": 2.0,
                            "cpu": 1.0},
        "blocking": {"concurrency": 2.0, "safety": 2.0, "cpu": 1.0},
        "unknown": {"ecosystem": 1.0, "concurrency": 1.0,
                    "cpu": 1.0, "io": 1.0},
    }
    key = str(kind or "unknown").strip().lower()
    if key not in profiles:
        raise ValueError(f"unknown work_kind {kind!r}")
    return recommend(profiles[key])


def matrix_as_dicts() -> list[dict]:
    return [vars(r) for r in MATRIX]


def gaps() -> list[MatrixRow]:
    """Rows where current != best fit and work remains — the honest backlog."""
    return [r for r in MATRIX if r.status in ("planned", "partial")]
