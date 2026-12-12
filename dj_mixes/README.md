# dj_mixes/ — runtime output, not source

`media/dj_mixdrop.py` and `media/dj_long.py` write finished mixes here
at runtime (`mix_<ts>/devon_mix_session.wav`, `long_<ts>/...`). The
WAVs are session output — regenerable, never committed (this directory
is gitignored except for this file). The backup plan
(`nomorals/backup/plan.py`) still backs the directory up on the box.
