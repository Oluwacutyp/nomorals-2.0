"""Polyglot fitness department: right language per job, one contract.

Don't force Python (Stephanie): Rust/Go for hot/concurrency/bridges,
TypeScript for web, C/C++/CUDA for media/ML kernels, Python for
orchestration. This package is the decision + plumbing layer:
contract (wire format), toolchain (detect/provision honestly),
matrix (parity audit + fitness scoring), buildcache (content-hash),
hotpath (real C kernel + Python reference + benchmark).
Docs: docs/POLYGLOT.md. Standalone: python -m nomorals.polyglot
"""
from .buildcache import BuildCache, content_key
from .contract import (
                       CONTRACT,
                       TOOL_CONTRACT_SCHEMA,
                       WORK_KINDS,
                       ContractError,
                       ToolResult,
                       make_request,
                       normalize_contract_work_kind,
                       run_subprocess_tool,
                       validate_request,
                       validate_response,
)
from .hotpath import (
                       JsonlResult,
                       ScanResult,
                       benchmark,
                       build_or_none,
                       native,
                       scan_jsonl,
                       scan_jsonl_python,
                       scan_text,
                       scan_text_python,
)
from .matrix import MATRIX, MatrixRow, gaps, matrix_as_dicts, recommend, recommend_for_work_kind
from .toolchain import ProvisionPlan, ToolchainStatus, detect, detect_all, provision, provision_plan

__all__ = [
    "CONTRACT", "MATRIX", "TOOL_CONTRACT_SCHEMA", "WORK_KINDS",
    "BuildCache",
    "ContractError", "JsonlResult", "MatrixRow", "ProvisionPlan",
    "ScanResult", "ToolResult", "ToolchainStatus", "benchmark",
    "build_or_none", "content_key", "detect", "detect_all", "gaps",
    "make_request", "matrix_as_dicts", "native", "provision",
    "provision_plan", "recommend", "recommend_for_work_kind",
    "run_subprocess_tool", "scan_jsonl",
    "scan_jsonl_python", "scan_text", "scan_text_python",
    "validate_request", "validate_response",
]
