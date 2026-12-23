# Audio department

Complete corporation: DSP/edit/fingerprint/melodic/SongRecon/lineage/
understanding/pipeline/audiobook/characters/overview/soundscapes/
caps/failures/models/standalone/benchmarks, registered in
`department.py` (every module incl. soundscapes, capability matrix).

- Standalone proof: `python -m nomorals.audio.department health|qa|speed|parallel|demo|learning|status|capabilities|backends` (hermetic; stdlib core).
- Tool surface: `nomorals/tools/audio_department.py` (`audio_department`, coordinator registers).
- Learning: true labels via `core.department_learning`; wired into `VoicePipeline.run` terminal outcomes (stage-named success/errored), plus QA/speed/parallel proofs. Degraded stages (denoise/master fallbacks) are named in `degraded`, never hidden behind ok.
- Backends: `backend_status()` is the standalone report verbatim — present only when binary/module/token actually present, missing named with fix. Core DSP/fingerprint/melodic/edit/soundscapes run on stdlib alone.
- Caps/speed: `NM_AUDIO_*` caps default unlimited; invalid sample rates and non-finite gain/target are refused/recorded instead of silently poisoning buffers. Parallel lane proof: owner never waits behind background.
