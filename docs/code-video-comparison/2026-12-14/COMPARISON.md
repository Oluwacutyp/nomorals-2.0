# Code-video comparison — ours vs Claude Code

**PUBLISHED-REFERENCE — ours measured 2026-12-15 on this VM (1.5 shared CPUs, 6 GB RAM; ffmpeg 8.1.2); theirs as published in video-edit skill (melvynx/video-agent-skills), 2026-12-14, on not stated in source**

Claude Code is not installed on this machine, so no head-to-head claim is made anywhere in this report. Our numbers are measured; theirs are published numbers with source, date and machine, or `NOT PUBLISHED` where no number exists.

## Conditions

- Machine: this VM (1.5 shared CPUs, 6 GB RAM; ffmpeg 8.1.2)
- Date: 2026-12-15
- Tasks: T1, T2, T3, T4, T5 (briefs verbatim from the comparison census §4.2)
- Quality tier: hd; runs per renderer: 3 (median of 3 for a scored run)
- Iteration budget: 3 cycles
- Setup time: 1.203 s — reported separately, NEVER folded into wall time
- Fixtures: synthetic (ffmpeg lavfi / PIL), see fixtures/manifest.json

| Task | Renderer | Wall (s) | s per video-s | QA | Status |
| --- | --- | ---: | ---: | --- | --- |
| T1 | fast | 48.81 | 8.13 | False | quality-fail |
| T1 | python | 62.59 | 10.43 | pass | pass |
| T2 | captions.burn_captions/hormozi+pop | 13.692 | None | pass | pass |
| T3 | edit_engine.assemble_segments/dissolve+loudnorm | 43.586 | None | pass | GAP-OPEN |
| T4 | render_vertical+ken_burns+TextLayer | 33.734 | None | pass | pass |
| T5 | atempo=0.8+aecho+neon-captions | 74.094 | None | pass | pass |
| T5 | atempo=1.25+neon-captions | 21.85 | None | pass | pass |

## Verdicts

- **T1**: not-comparable — no live Claude Code side — our axis results stand alone; no win is claimed
- **T2**: not-comparable — no live Claude Code side — our axis results stand alone; no win is claimed
- **T3**: incomplete — beat-sync cutting: no engine rung cuts clips to a beat grid (beat grid itself exists via TimingDept.beat_times) (GAP-OPEN)
- **T4**: not-comparable — no live Claude Code side — our axis results stand alone; no win is claimed
- **T5**: not-comparable — no live Claude Code side — our axis results stand alone; no win is claimed

**Overall: not-comparable** — overall wins are only claimable in HEAD-TO-HEAD mode

## Published references

- **claude-code-video-edit-skill-render**: 3.0–5.0 s per video-s (best end 3.0 s) — video-edit skill (melvynx/video-agent-skills), 2026-12-14, machine: not stated in source.
- **ours-fast-renderer**: 0.28 s per video-s — Lyric-video benchmark (this repo), 2026-12-14, machine: this VM (1.5 shared CPUs, 6 GB RAM).

## Quality detail (same QA for every render)

- **T1 fast**: violations=1 (motion); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=fail; loudness=pass
- **T1 python**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; loudness=pass
- **T2 captions.burn_captions/hormozi+pop**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; loudness=fail; caption_sync=unmeasured; safe_area_contrast=pass
  - synthetic fixture: no speech, so silence/filler removal is not exercised; captions burned from committed fixture word timings
- **T3 edit_engine.assemble_segments/dissolve+loudnorm**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; loudness=pass
  - beat grid measured from music bed: [0.5, 1.5, 2.4, 3.5, 4.4, 5.5]
  - beat-sync cutting is GAP-OPEN — segments are sized so the dissolves land on 6.0 s total, but the cuts are even, not beat cuts
  - GAP-OPEN: beat-sync cutting: no engine rung cuts clips to a beat grid (beat grid itself exists via TimingDept.beat_times)
- **T4 render_vertical+ken_burns+TextLayer**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; safe_area_contrast=pass
  - product Aurora Bottle $24.99; name in at 0.5 s, price in at 3.0 s, ends on the price
- **T5 atempo=0.8+aecho+neon-captions**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; loudness=fail; caption_sync=unmeasured; safe_area_contrast=pass
  - slowed variant: audio rendered from the source (atempo + aecho reverb), never fetched
- **T5 atempo=1.25+neon-captions**: violations=0 (none); resolution=pass; fps=pass; duration=pass; streams=pass; decode=pass; frames_vary=pass; lighting=pass; motion=pass; loudness=fail; caption_sync=unmeasured; safe_area_contrast=pass
  - nightcore variant: audio rendered from the source (atempo), never fetched
