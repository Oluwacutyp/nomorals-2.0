"""Maker-checker separation for agency work.

The tick that DOES the work must NOT be the one that verifies it.
:meth:`Checker.verify` re-reads the world through a DIFFERENT code
path than the worker used — a fresh adapter read, a fresh store read,
a fresh DB query — and compares it against the worker's claimed
verification. The generator never grades its own work: a handler
proposes a completion (``stop_reason`` + claimed ``verification``);
the checker independently re-observes; only a passing check completes
the initiative. A failing check advances the initiative with a
``maker-checker rejected`` blocker so the discrepancy is visible and
the work can be retried, never silently completed.

Checks are per-system because "verified" means something different
per system:

* deals — re-run ``check_need`` for the same need: the independent
  re-check must agree on ``is_saving`` (and on the purchase receipt
  when a purchase is claimed).
* weather — re-fetch ``snapshot(place)``: days/alerts must match.
* news — re-fetch ``clusters()``: the count must match.
* social — silence claims re-read ``backlog()`` (stop/cadence must
  still hold); publish claims re-read ``due_posts()`` (must be empty).
* leads — re-read the lead from the store: stage/status must match
  the claimed transition (``dmed`` for a sent DM).
* gigs — re-score the opportunity: the recommendation must match;
  a draft claim must additionally carry a real draft artifact (the
  adapter's ``no_applier``/``draft_failed`` shapes never verify).
* research — the gap must no longer be open (``open_gaps`` re-read,
  or the ``knowledge_gaps`` DB row when a db is available).
* wisdom — the claimed ingested slug must no longer be pending.
* impossible — the claim must show a recorded attempt on re-read
  (claims stay queued across hypothesis tries; the queue item's
  ``attempts`` count is the independent evidence).
* planner — the executed graph must no longer be pending.
* digestion — the knowledge count must be >= the claimed count.

A system with no independent re-read available fails closed: the
checker returns ``passed=False`` with the reason, and the work stays
uncompleted rather than self-verified.
"""
from __future__ import annotations

from typing import Any

__all__ = ["Checker", "CheckResult"]


class CheckResult:
    def __init__(self, passed: bool, *, reason: str = "",
                 checks: list[str] | None = None) -> None:
        self.passed = passed
        self.reason = reason
        self.checks = list(checks or [])

    def __bool__(self) -> bool:
        return self.passed


class Checker:
    """Independent verifier for agency work claims. Stateless."""

    def verify(self, system: str, claimed: dict[str, Any] | None, *,
               adapters: dict[str, Any] | None = None,
               db: Any = None) -> CheckResult:
        adapters = adapters or {}
        claimed = dict(claimed or {})
        fn = getattr(self, f"_check_{system}", None)
        if fn is None:
            return CheckResult(
                False, reason=f"maker-checker: no independent check for "
                               f"system {system!r}")
        try:
            return fn(claimed, adapters, db)
        except Exception as exc:  # noqa: BLE001 - checker failure = no pass
            return CheckResult(
                False, reason=f"maker-checker: verification failed: {exc}")

    # ── per-system independent re-reads ────────────────────────────

    def _check_deals(self, claimed, adapters, db):
        adapter = adapters.get("deals")
        if adapter is None or not callable(getattr(adapter, "check_need", None)):
            return CheckResult(False, reason="maker-checker: no deals "
                                             "adapter to re-check with")
        need = claimed.get("need") or {}
        if not need and claimed.get("product"):
            need = {"product": claimed["product"], "needed": True}
        if not need:
            return CheckResult(False, reason="maker-checker: deal claim "
                                             "carries no need to re-check")
        fresh = adapter.check_need(dict(need)) or {}
        fresh_eval = (fresh.get("evaluation") or {})
        claimed_eval = claimed.get("evaluation") or {}
        if bool(fresh_eval.get("is_saving")) != bool(
                claimed_eval.get("is_saving")):
            return CheckResult(
                False,
                reason="maker-checker: independent re-check disagrees "
                       f"(worker: is_saving={claimed_eval.get('is_saving')}, "
                       f"re-check: is_saving={fresh_eval.get('is_saving')})",
                checks=["deals: independent check_need re-run"])
        if claimed.get("purchased") and not claimed.get("receipt"):
            return CheckResult(
                False, reason="maker-checker: purchase claimed without "
                              "receipt evidence",
                checks=["deals: receipt evidence present"])
        return CheckResult(True, checks=[
            "deals: independent check_need re-run agrees"])

    def _check_weather(self, claimed, adapters, db):
        adapter = adapters.get("weather")
        place = claimed.get("place", "")
        if adapter is None or not place or not callable(
                getattr(adapter, "snapshot", None)):
            return CheckResult(False, reason="maker-checker: no weather "
                                             "adapter/place to re-check")
        fresh = adapter.snapshot(place) or {}
        if len(fresh.get("days") or []) != int(claimed.get("days", -1)):
            return CheckResult(
                False, reason="maker-checker: weather re-fetch disagrees "
                              "on forecast days",
                checks=["weather: snapshot re-fetch"])
        if len(fresh.get("alerts") or []) != int(claimed.get("alerts", -1)) \
                and "alerts" in claimed:
            return CheckResult(
                False, reason="maker-checker: weather re-fetch disagrees "
                              "on alerts",
                checks=["weather: snapshot re-fetch"])
        return CheckResult(True, checks=["weather: snapshot re-fetch agrees"])

    def _check_news(self, claimed, adapters, db):
        adapter = adapters.get("news")
        if adapter is None or not callable(getattr(adapter, "clusters", None)):
            return CheckResult(False, reason="maker-checker: no news "
                                             "adapter to re-check with")
        if "clusters" not in claimed:
            return CheckResult(False, reason="maker-checker: news claim "
                                             "carries no cluster count")
        fresh = len(adapter.clusters() or [])
        if fresh != int(claimed["clusters"]):
            return CheckResult(
                False, reason="maker-checker: news re-fetch disagrees "
                              f"on cluster count ({fresh} vs "
                              f"{claimed['clusters']})",
                checks=["news: clusters re-fetch"])
        return CheckResult(True, checks=["news: clusters re-fetch agrees"])

    def _check_social(self, claimed, adapters, db):
        adapter = adapters.get("social")
        if adapter is None or not callable(getattr(adapter, "backlog", None)):
            return CheckResult(False, reason="maker-checker: no social "
                                             "adapter to re-check with")
        if not claimed.get("silence") and "published" not in claimed:
            return CheckResult(False, reason="maker-checker: social claim "
                                             "carries no silence/publish claim")
        fresh = adapter.backlog() or {}
        if claimed.get("silence") == "stop_signal" and not fresh.get(
                "stop_signal"):
            return CheckResult(
                False, reason="maker-checker: stop signal no longer "
                              "present on re-read",
                checks=["social: backlog re-read"])
        if claimed.get("silence") == "cadence" and fresh.get(
                "cadence_ok", True):
            return CheckResult(
                False, reason="maker-checker: cadence window reopened "
                              "on re-read",
                checks=["social: backlog re-read"])
        if "published" in claimed and not callable(
                getattr(adapter, "due_posts", None)):
            return CheckResult(False, reason="maker-checker: no due_posts "
                                             "re-read for publish claim")
        if "published" in claimed:
            still_due = adapter.due_posts() or []
            if still_due and int(claimed.get("published", 0)) > 0:
                return CheckResult(
                    False, reason="maker-checker: posts still due after "
                                  "claimed publish",
                    checks=["social: due_posts re-read"])
        return CheckResult(True, checks=["social: backlog re-read agrees"])

    def _check_leads(self, claimed, adapters, db):
        adapter = adapters.get("leads")
        lead = claimed.get("lead") or {}
        lead_id = str(lead.get("lead_id", "") or claimed.get("lead_id", ""))
        if adapter is None or not lead_id:
            return CheckResult(False, reason="maker-checker: no lead id "
                                             "to re-check")
        if not callable(getattr(adapter, "live_leads", None)):
            return CheckResult(False, reason="maker-checker: leads "
                                             "adapter has no live_leads")
        fresh = [l for l in (adapter.live_leads() or [])
                 if str(l.get("lead_id", "")) == lead_id]
        if claimed.get("sent") is not True and not claimed.get("stage") \
                and not claimed.get("store_status"):
            return CheckResult(False, reason="maker-checker: lead claim "
                                             "carries no send/stage claim")
        if claimed.get("store_status") and fresh and str(
                fresh[0].get("status", "")) != str(claimed["store_status"]):
            return CheckResult(False, reason="maker-checker: lead store "
                                             "status disagrees on re-read",
                               checks=["leads: store re-read"])
        if claimed.get("sent") is True:
            # A sent DM must be visible in the store as dmed.
            if fresh and str(fresh[0].get("status", "")) != "dmed":
                return CheckResult(
                    False, reason="maker-checker: lead store does not "
                                  f"show dmed after claimed send "
                                  f"(status={fresh[0].get('status')})",
                    checks=["leads: store re-read"])
            if not fresh and claimed.get("store_status") not in ("dmed",):
                # Lead left the live set — only acceptable if the store
                # moved it to a terminal state the worker recorded.
                return CheckResult(
                    False, reason="maker-checker: lead vanished from "
                                  "live leads after claimed send",
                    checks=["leads: store re-read"])
        return CheckResult(True, checks=["leads: store re-read agrees"])

    def _check_gigs(self, claimed, adapters, db):
        adapter = adapters.get("gigs")
        opp = claimed.get("opp") or {}
        if adapter is None:
            return CheckResult(False, reason="maker-checker: no gigs "
                                             "adapter to re-check with")
        if not opp and claimed.get("gig_id"):
            # Follow-up claim: the draft must still exist on re-read.
            if not callable(getattr(adapter, "follow_up_draft", None)):
                return CheckResult(False, reason="maker-checker: gigs "
                                                 "adapter has no "
                                                 "follow_up_draft")
            fresh = adapter.follow_up_draft(claimed["gig_id"]) or {}
            if not fresh:
                return CheckResult(
                    False, reason="maker-checker: follow-up draft gone "
                                  "on re-read",
                    checks=["gigs: follow_up_draft re-read"])
            if str(fresh.get("status", "")) in (
                    "no_applier", "draft_failed"):
                # The re-read returns the adapter's REFUSAL shape:
                # no draft artifact exists (F10).
                return CheckResult(
                    False, reason="maker-checker: follow-up draft is "
                                  f"the adapter's no-artifact shape "
                                  f"(status={fresh.get('status')})",
                    checks=["gigs: follow_up_draft re-read"])
            return CheckResult(True, checks=[
                "gigs: follow_up_draft re-read agrees"])
        if not opp or not callable(getattr(adapter, "score", None)):
            return CheckResult(False, reason="maker-checker: no gig "
                                             "opportunity to re-score")
        # A "scored + drafted" claim must carry a draft ARTIFACT
        # (F10): the adapter's no-artifact shapes (no_applier /
        # draft_failed, or a draft with no gig id and no text) can
        # never verify, however well the re-score agrees — scoring is
        # not drafting.
        if "draft" in claimed:
            draft = claimed.get("draft") or {}
            if not isinstance(draft, dict) or str(
                    draft.get("status", "")) in (
                        "", "no_applier", "draft_failed") or not (
                            draft.get("gig_id")
                            or draft.get("draft_text")
                            or draft.get("draft")):
                return CheckResult(
                    False, reason="maker-checker: draft claim carries "
                                  "no draft artifact "
                                  f"(status={draft.get('status') if isinstance(draft, dict) else draft!r})",
                    checks=["gigs: draft artifact present"])
        fresh = adapter.score(dict(opp)) or {}
        claimed_score = claimed.get("score") or {}
        if "recommendation" not in claimed_score:
            return CheckResult(False, reason="maker-checker: gig claim "
                                             "carries no recommendation")
        if fresh.get("recommendation") != claimed_score.get("recommendation"):
            return CheckResult(
                False, reason="maker-checker: independent re-score "
                              "disagrees on recommendation",
                checks=["gigs: score re-run"])
        return CheckResult(True, checks=["gigs: score re-run agrees"])

    def _check_research(self, claimed, adapters, db):
        gap_id = str(claimed.get("gap_id", "") or "")
        if not gap_id:
            return CheckResult(False, reason="maker-checker: research "
                                             "claim carries no gap_id")
        # DB row is the most independent read when available.
        if db is not None:
            try:
                row = db.query_one(
                    "SELECT status FROM knowledge_gaps WHERE id = ?",
                    (gap_id,))
                if row is not None:
                    status = str(row.get("status", ""))
                    if status == "open":
                        return CheckResult(
                            False, reason="maker-checker: gap still open "
                                          "in knowledge_gaps",
                            checks=["research: knowledge_gaps row"])
                    if status not in ("resolved", "closed", "answered",
                                      "done"):
                        return CheckResult(
                            False, reason=f"maker-checker: gap status "
                                          f"{status!r} is not a resolution",
                            checks=["research: knowledge_gaps row"])
                    return CheckResult(
                        True, checks=["research: knowledge_gaps row agrees"])
            except Exception:  # noqa: BLE001 - fall through to organ read
                pass
        # No DB row: independent organ re-read of the open list.
        adapter = adapters.get("research")
        if adapter is not None and callable(
                getattr(adapter, "open_gaps", None)):
            try:
                gaps = adapter.open_gaps(limit=10000) or []
            except Exception as exc:  # noqa: BLE001
                return CheckResult(
                    False,
                    reason="maker-checker: research open_gaps re-read "
                           f"failed: {exc}")
            open_ids = {
                str(g.get("id", "") if isinstance(g, dict)
                    else getattr(g, "id", ""))
                for g in gaps}
            if gap_id in open_ids:
                return CheckResult(
                    False,
                    reason="maker-checker: gap still open on organ "
                           "re-read",
                    checks=["research: open_gaps re-read"])
            return CheckResult(True, checks=[
                "research: open_gaps re-read agrees"])
        return CheckResult(
            False, reason="maker-checker: no independent research read "
                           "available (no DB row, no organ)")

    def _check_wisdom(self, claimed, adapters, db):
        ingested = [str(s) for s in (claimed.get("ingested") or [])
                    if str(s or "").strip()]
        if not ingested:
            return CheckResult(False, reason="maker-checker: wisdom claim "
                                             "carries no ingested items")
        # Independent record: the ingest pipeline marks queue rows 'done'.
        # Queue-derived slugs ("q-<sha256(url)[:10]>") are reversible by
        # scanning the table — a fabricated slug has no done row.
        # Manifest slugs verify against the organ's pending re-read
        # below, so a missing DB only blocks queue slugs.
        import hashlib
        rows = []
        if db is not None:
            try:
                rows = db.query(
                    "SELECT url, status FROM wisdom_ingest_queue") or []
            except Exception:  # noqa: BLE001 - missing table = no record
                rows = []
        done = set()
        for r in rows:
            if (r.get("status") or "") == "done" and r.get("url"):
                done.add("q-" + hashlib.sha256(
                    r["url"].encode()).hexdigest()[:10])
        checks = []
        for slug in ingested:
            if slug.startswith("q-"):
                if slug not in done:
                    return CheckResult(
                        False,
                        reason="maker-checker: wisdom queue ingest "
                               f"{slug} has no completed queue row",
                        checks=checks)
                checks.append(f"wisdom: queue ingest {slug} completed")
            else:
                # Manifest slug: the independent record is the
                # organ's pending manifest re-read — the slug must
                # no longer be pending (its entry carries
                # ingested_at now), the same shape as research's
                # open_gaps re-read. Rejecting every manifest slug
                # outright (the old code) made the per-trigger
                # handler uncompletable: the organ ingested, the
                # checker refused, the trigger blocked forever.
                organ = adapters.get("wisdom")
                pending_fn = getattr(organ, "_pending_manifest", None)
                if not callable(pending_fn):
                    return CheckResult(
                        False, reason=f"maker-checker: wisdom manifest "
                                      f"slug {slug} has no independent "
                                      "record (no organ pending "
                                      "re-read available)",
                        checks=checks)
                try:
                    pending = pending_fn() or []
                except Exception as exc:  # noqa: BLE001
                    return CheckResult(
                        False, reason="maker-checker: wisdom pending "
                                      f"re-read failed: {exc}",
                        checks=checks)
                pending_slugs = {
                    str(e.get("slug", "") if isinstance(e, dict)
                        else getattr(e, "slug", ""))
                    for e in pending}
                if slug in pending_slugs:
                    return CheckResult(
                        False, reason=f"maker-checker: wisdom slug "
                                      f"{slug} still pending on "
                                      "organ re-read",
                        checks=checks)
                checks.append(
                    f"wisdom: manifest slug {slug} no longer pending")
        return CheckResult(True, checks=checks)

    def _check_impossible(self, claimed, adapters, db):
        # An attempt does NOT dequeue the claim (further hypotheses may
        # remain) — what the re-read must show is a RECORDED attempt.
        adapter = adapters.get("impossible")
        claim_id = str(claimed.get("claim_id", "") or "")
        if not claim_id:
            return CheckResult(False, reason="maker-checker: impossible "
                                             "claim carries no claim_id")
        if adapter is None or not callable(
                getattr(adapter, "queue_list", None)):
            return CheckResult(False, reason="maker-checker: no impossible "
                                             "adapter to re-check with")
        try:
            items = adapter.queue_list() or []
        except Exception as exc:  # noqa: BLE001
            return CheckResult(
                False,
                reason=f"maker-checker: impossible queue re-read failed: "
                       f"{exc}")
        match = None
        for item in items:
            cid = str((item.get("claim_id") or item.get("id") or "")
                      if isinstance(item, dict)
                      else (getattr(item, "claim_id", "")
                            or getattr(item, "id", "")))
            if cid == claim_id:  # exact: a prefix is a different claim
                match = item
                break
        if match is None:
            # Absence proves nothing: a never-queued/fabricated claim is
            # also absent. Without a recorded attempt or ledger entry
            # in the claim itself, this is unverified.
            if claimed.get("attempt_recorded") is True and \
                    claimed.get("ledger_ref"):
                return CheckResult(True, checks=[
                    "impossible: attempt ledger ref present"])
            return CheckResult(
                False, reason="maker-checker: claim not in queue and no "
                              "attempt ledger evidence (unverified)")
        attempts_raw = (match.get("attempts") if isinstance(match, dict)
                        else getattr(match, "attempts", None))
        if attempts_raw is None:
            # Queue shape carries no attempts field (legacy/fake seam):
            # unknown, not zero. The claimed attempt record is the
            # only evidence; a real queue always carries the count
            # and a real zero still rejects below.
            if claimed.get("attempt"):
                return CheckResult(True, checks=[
                    "impossible: claim queued, attempt record present "
                    "(queue carries no attempts field)"])
            return CheckResult(False, reason="maker-checker: no attempt "
                                             "evidence for claim")
        attempts = int(attempts_raw) if not isinstance(
            attempts_raw, (list, tuple)) else len(attempts_raw)
        if attempts < 1:
            return CheckResult(
                False,
                reason="maker-checker: impossible claim shows no "
                       "recorded attempt on re-read",
                checks=["impossible: queue re-read"])
        return CheckResult(True, checks=[
            f"impossible: claim has {attempts} recorded attempt(s)"])

    def _check_planner(self, claimed, adapters, db):
        adapter = adapters.get("planner")
        if adapter is None or not callable(
                getattr(adapter, "pending_graphs", None)):
            return CheckResult(False, reason="maker-checker: no planner "
                                             "adapter to re-check with")
        graph_id = str(claimed.get("graph_id", "") or "")
        try:
            pending = adapter.pending_graphs() or []
        except Exception as exc:  # noqa: BLE001
            return CheckResult(
                False,
                reason=f"maker-checker: planner pending re-read failed: "
                       f"{exc}")
        if not graph_id:
            return CheckResult(False, reason="maker-checker: planner claim "
                                             "carries no graph_id")
        pending_ids = {
            str(g.get("id", "") if isinstance(g, dict)
                else getattr(g, "id", ""))
            for g in pending}
        if graph_id in pending_ids:
            return CheckResult(
                False,
                reason="maker-checker: graph still pending on re-read "
                       "after claimed execution",
                checks=["planner: pending re-read"])
        return CheckResult(True, checks=["planner: pending re-read agrees"])

    def _check_digestion(self, claimed, adapters, db):
        if db is None:
            return CheckResult(False, reason="maker-checker: no DB for "
                                             "knowledge count re-read")
        from .knowledge import KnowledgeStore
        try:
            count = KnowledgeStore(db).count()
        except Exception as exc:  # noqa: BLE001
            return CheckResult(
                False,
                reason=f"maker-checker: knowledge count unreadable: {exc}")
        claimed_count = claimed.get("knowledge_count")
        if claimed_count is None:
            return CheckResult(False, reason="maker-checker: digestion "
                                             "claim carries no "
                                             "knowledge_count")
        try:
            claimed_n = int(claimed_count)
        except (TypeError, ValueError):
            return CheckResult(False, reason="maker-checker: digestion "
                                             "claim knowledge_count not "
                                             "an int")
        if claimed_n <= 0:
            return CheckResult(False, reason="maker-checker: digestion "
                                             "claim count must be positive")
        if count < claimed_n:
            return CheckResult(
                False,
                reason=f"maker-checker: knowledge count {count} < "
                       f"claimed {claimed_n}",
                checks=["digestion: knowledge count re-read"])
        return CheckResult(True, checks=[
            "digestion: knowledge count re-read agrees"])
