# Browser department

Sessions/profiles estate, navigation + DOM driving, challenge
solving, provision/launch lanes, concurrency, jobs/downloads,
shared-tab hand-off, recipes/playbooks, standalone status.

Invariants: session/profile lanes in parallel; launch lanes parallel
(`NM_BROWSER_LAUNCH_WORKERS`, default 4, 0 = machine-sized) with a
reserved owner lane (`run_browser_work(..., owner=True)`) and a
single-flight post-cooldown probe; concurrency caps 0 = unlimited by
default, owner reserve when set, one deadline budget per acquire;
jobs/downloads/shared-tab queues are priority + aging (no starving
groups/commands); expired queued tab calls are skipped, never
executed late; mutating tab calls re-check the lease at execution;
truly free — nothing filters what the owner may browse.

Standalone proof (hermetic: fakes only, no network/browsing):

    python -m nomorals.browser.department health|qa|speed|demo|learning|status|capabilities

Brain tool: `nomorals/browser/tools.py` (`browser_department`,
coordinator registers). Learning: true labels via
`core.department_learning` (navigation, jobs, downloads, QA;
bot-walls/blocks = `denied` access-path, never success).
