# Cmdline department

The `nm` surface: 253 commands + 131 aliases, lazy everything.

| Specialist | Module | Responsibility |
|---|---|---|
| lazy-parser | `parser.py` | Shallow index for help/version/unknown, per-command builders, parser cache for console/dispatch_many |
| dispatch-lanes | `dispatch.py` | Command registry, alias/global-proof terminal refusal, parallel `dispatch_many` (fast/brain departments, owner reserve, same-command FIFO, concurrent batches via refcounted routed streams), core-lanes fallback |
| command-modules | `commands/` | ~180 handlers imported on first dispatch only |
| emit/style | `emit.py`, `style.py` | JSON-or-prose contract, terminal styling |
| department | `department.py` | Surface census, true-label learning, health/QA/speed |

Boot contract: `nm --help` / `--version` / a known command never
build the full parser tree and never import command modules.
Repeated in-process parses (GodConsole, chat bridge,
`dispatch_many`) hit the parser cache (~0.03ms vs ~20-30ms build);
concurrent `dispatch_many` batches overlap (capture is thread-local,
routed streams refcounted) so an owner batch never queues behind a
whole background batch;
mutable defaults are copied per parse so handlers cannot pollute
the cache. Parallel dispatch routes stdout/stderr per thread.

Profile surface: `nm profile` is the switchable per-person
profile; `nm profile runtime|meanings|gaps|doctor|capability`
shows the environment profile beside it (settings-only, no brain
boot). Mesh surface: `nm mesh shard|department health|qa|speed`
is the standalone shard-forwarding proof.

```
python -m nomorals.cmdline.department health|qa|speed|boot|surface|learning
```

Exit codes: 0 ok · 1 command failed · 2 usage/unknown · 130
interrupted. Every dispatch records a true-label department
outcome (unknown = denied access-path, exception = errored).
