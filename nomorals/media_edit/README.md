# Media edit department

Complete corporation: images/videos/CV/studio/layers/intent/jobs/
generate/avatar/captions/transcript-edit/segment/upscale/faceswap/
clothes/edittext/product/comfy/models/limits/chat/standalone,
registered in `department.py` (every module, capability matrix).

- Standalone proof: `python -m nomorals.media_edit.department health|qa|speed|parallel|demo|learning|status|capabilities|backends` (hermetic).
- Tool surface: `nomorals/tools/media_edit_department.py` (`media_edit_department`, coordinator registers).
- Jobs: parallel worker pool (adaptive >=4, owner pin `NM_MEDIA_EDIT_JOB_WORKERS`, `workers=1` = explicit serial), lanes interactive/standard/background with owner reserve + aging (background delayed, never starved), condition-based wait (no polling), metrics. Terminal jobs teach under true labels: done=success, failed=errored, cancelled=stale.
- Backends: `backend_status()` is the standalone report verbatim — engines present/missing with named fixes, generative/avatar state from their own probes, never invented.
- Caps: `NM_MEDIA_EDIT_*` limits default unlimited. Op chains validate parameters (finite, positive dimensions) so a validated chain is runnable.
