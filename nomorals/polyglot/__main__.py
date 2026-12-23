"""python -m nomorals.polyglot [doctor|matrix|bench|json]"""
from __future__ import annotations

import json
import sys

from .hotpath import benchmark, native
from .matrix import matrix_as_dicts
from .toolchain import detect_all, provision_plan


def main(argv: list[str] | None = None) -> int:
    cmd = (argv or sys.argv[1:2] or ["doctor"])[0]
    if cmd == "doctor":
        for lang, st in detect_all().items():
            print(f"{lang:12} {'OK ' if st.installed else 'MISSING'} "
                  f"{st.binary or '-'} {st.version}")
            if not st.installed:
                plan = provision_plan(lang, status=st)
                print(f"{'':12} provision[{plan.status}]: {plan.command}")
        handle, status = native()
        print(f"hotpath C kernel: {status} {handle.lib_path if handle else ''}")
    elif cmd == "matrix":
        for r in matrix_as_dicts():
            print(f"{r['module']}\n  {r['current']} -> {r['best_fit']} "
                  f"via {r['route']} [{r['status']}] {r['rationale']}")
    elif cmd == "bench":
        print(json.dumps(benchmark(), indent=1))
    elif cmd == "json":
        print(json.dumps({"toolchains": {k: v.as_dict() for k, v in
                                         detect_all().items()},
                          "matrix": matrix_as_dicts(),
                          "benchmark": benchmark()}, indent=1))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
