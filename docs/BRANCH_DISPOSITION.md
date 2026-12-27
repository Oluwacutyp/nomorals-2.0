# Branch disposition — 2026-12-27

Fold evidence for the last preserved non-main branches, recorded
before deletion. Base main `935a1be4412cca28e885da59ee809475e07eeb50`, open PRs 0, census 1221
tools / 84 needs-brain (unchanged by this commit; docs only).

The 29 branches preserved in the 2026-12-26 drain-final report
were already reduced to 7 by parallel drain lanes. Each remaining
branch is an audit-watch successor stack whose base organ is on
main; the absent delta is audit-watch/delivery factory material
and inflated organ copies, which the drain rule forbids landing
(no audit/delivery/watch factories, no boilerplate, PR creation
net-negative). No capability is claimed from the deleted delta;
base organs remain reachable on main with their tests.

| branch | head | ahead/behind vs main at audit | disposition |
|---|---|---|---|
| `anu/plain-word-awd14-audit` | `58fb18cb756dea520a35a3c4723da0ac853c9d2d` | 42/549 | plain_word+handler on main, 44/44 added present, 0 absent |
| `anu/scp-delivery-of-audit-watch-pr959` | `93a2fad9200039924f41089bb37b02e815659fbb` | 62/590 | schema_handler_guard on main (974KB vs branch 29KB); absent 161 = ceiling_pin/scp audit-watch factory docs+modules |
| `anu/succ701-ack-audit-watch` | `a5c33b8734b5a2e85a8f9bc4440facdcb72bded6` | 36/547 | team_os on main 2/2 present; branch copy 1.25MB inflated |
| `anu/succ702-retention-audit-watch` | `6edfaa1fa11d7ffa85f55495efed11ce3b7717cf` | 36/547 | team_os on main 2/2 present; branch copy 1.24MB inflated |
| `anu/vf-delivery-audit-watch-delivery-audit-731` | `045f87ef7c80ef5cde82e2bf3f03f9f79c4ec7b8` | 49/546 | verification_fabric on main 2/2; branch 2.29MB inflated, 1 absent doc |
| `delivery-audit-watch-pr944-successor` | `f691bb20fbe633c0b8a599abf9c8fa0b8cd6ad75` | 58/546 | verification_fabric on main 2/2; branch 2.78MB inflated, 26 absent alert audit-watch docs |
| `t943-audit-watch-delivery` | `0a89459d7d7e6de44e54adafb050bbb8b3b15159` | 71/548 | route_place_chem on main 2/2; branch 2.73MB inflated, 41 absent transit audit-watch docs |

Deletion: GraphQL deleteRef per branch after this commit lands,
each verified by GET branch returning 404. High-radius material
(registry/census/workflows in the stale branch diffs) was not
landed and stays gated on main's current versions. Measurement
and CI on the exact new head are owed after landing; pending is
not green. Striker Breaker and Merlin seam verdicts on this
disposition are owed post-landing.
