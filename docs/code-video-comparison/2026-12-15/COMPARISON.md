# Code-video comparison — ours vs Claude Code

**PUBLISHED-REFERENCE — ours measured 2026-12-15 on this VM (1.5 shared CPUs, 6 GB RAM; ffmpeg 8.1.2); theirs as published in video-edit skill (melvynx/video-agent-skills), 2026-12-14, on not stated in source**

Claude Code is not installed on this machine, so no head-to-head claim is made anywhere in this report. Our numbers are measured; theirs are published numbers with source, date and machine, or `NOT PUBLISHED` where no number exists.

## Conditions

- Machine: this VM (1.5 shared CPUs, 6 GB RAM; ffmpeg 8.1.2)
- Date: 2026-12-15
- Tasks: T3 (briefs verbatim from the comparison census §4.2)
- Quality tier: hd; runs per renderer: 3 (median of 3 for a scored run)
- Iteration budget: 3 cycles
- Setup time: 0.868 s — reported separately, NEVER folded into wall time
- Fixtures: synthetic (ffmpeg lavfi / PIL), see fixtures/manifest.json

| Task | Renderer | Wall (s) | s per video-s | QA | Status |
| --- | --- | ---: | ---: | --- | --- |
| T3 | edit_engine.cut_to_beats/dissolve-0.15s+loudnorm | 34.129 | None | pass | pass |

## Verdicts

- **T3**: not-comparable — no live Claude Code side — our axis results stand alone; no win is claimed

**Overall: not-comparable** — overall wins are only claimable in HEAD-TO-HEAD mode

## Published references

- **claude-code-video-edit-skill-render**: 3.0–5.0 s per video-s (best end 3.0 s) — video-edit skill (melvynx/video-agent-skills), 2026-12-14, machine: not stated in source.
- **ours-fast-renderer**: 0.28 s per video-s — Lyric-video benchmark (this repo), 2026-12-14, machine: this VM (1.5 shared CPUs, 6 GB RAM).

## Quality detail (same QA for every render)

- **T3 edit_engine.cut_to_beats/dissolve-0.15s+loudnorm**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; loudness=pass; beat_sync=pass
  - beat grid measured from music bed (onsets): [0.012, 0.975, 1.974, 2.972, 3.971, 4.969]
  - envelope grid (coarse, for the record): [0.5, 1.5, 2.4, 3.5, 4.4, 5.5]
  - cuts land on [0.975, 1.974, 2.972, 3.971, 4.969]; dissolves end on each beat (0.15 s) — nominal cut points [0.0, 0.975, 2.124, 3.272, 4.421, 5.569, 6.75]
  - onset at 0.012 s is in the measured grid but is not a cut beat (< min_segment_s from the start)
