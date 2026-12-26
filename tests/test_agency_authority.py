"""Authority wiring tests: the agency layer uses the EXISTING
standing-authority systems (core/policy.py + finance/mandate.py +
trial pattern) — it does not build a parallel one.

Verdict: PARTIAL. The trial system is SIGNUP-SCOPED ONLY (one account
per service, disposable persona, explicit confirmation for THAT
signup). General autonomous-work authority already exists in
core/policy.py (Policy + PermissionGradient) and finance/mandate.py
(PaymentMandate) — AgencyAuthority is the mapping onto those, not a
parallel system.
"""
from __future__ import annotations

from functools import partial

from nomorals.agency.adapters import AgencyAuthority
from nomorals.agency.initiatives import InitiativeStore
from nomorals.agency.systems import ActiveSystems
from nomorals.core.policy import (
    CapabilitySet,
    PermissionGradient,
    Policy,
)
from nomorals.finance.mandate import (
    MandateStore,
    check_mandate,
    issue_mandate,
)
from nomorals.storage.db import Database


def _auth(**kw):
    """AgencyAuthority with the REAL gradient injected (tests are
    outside the layering boundary, so they may import core.policy)."""
    kw.setdefault("gradient", PermissionGradient(Policy()))
    return AgencyAuthority(**kw)


def test_bare_authority_without_injected_gradient_fails_closed():
    auth = AgencyAuthority()
    assert auth.may_post().allowed is False
    assert auth.may_dm().allowed is False
    assert auth.may_submit("g1", explicit=True).allowed is False
    assert auth.can_spend(1.0) is False


def test_default_deny_and_proposal_recorded():
    auth = _auth()
    decision = auth.may_post()
    assert decision.allowed is False
    assert decision.needs_proposal is True
    assert decision.proposal_id
    assert auth.gradient.get_proposal(decision.proposal_id) is not None


def test_allow_rule_plus_grant_act_silent():
    policy = Policy()
    policy.allow("social.post")
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.of("social.post"))
    decision = auth.may_post()
    assert decision.allowed is True
    assert decision.gradient == "act_silent"


def test_deny_rule_beats_grant():
    policy = Policy()
    policy.allow("social.post")
    policy.deny("social.post")
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.of("social.post"))
    assert auth.may_post().allowed is False


def test_dm_needs_approval_not_silent():
    auth = _auth()
    decision = auth.may_dm()
    assert decision.allowed is False
    assert decision.gradient == "act_with_approval"


def test_explicit_override_still_needs_grant():
    # Trial pattern: explicit go-ahead for THAT gig, but grants apply.
    auth = AgencyAuthority(gradient=PermissionGradient(Policy()),
                           explicit_submit_ids=frozenset({"g1"}))
    assert auth.may_submit("g1", explicit=True).allowed is False


def test_explicit_override_obeys_deny():
    policy = Policy()
    policy.allow("gig.submit")
    policy.deny("gig.submit")
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.of("gig.submit"),
                           explicit_submit_ids=frozenset({"g1"}))
    assert auth.may_submit("g1", explicit=True).allowed is False


def test_explicit_submit_with_grant_allowed():
    # H-24 (audit fix 73e1daf, 2026-12-10): a bare ``explicit=True``
    # never bypasses the confirmation gate — the bypass is a structured
    # ``ExplicitOverride`` minted from the operator's own words.
    # ``gig.submit`` is NOT confirmable (it is not in
    # ``Capability.CONFIRMABLE``), so the refusal carries
    # ``needs_confirmation=False``: there is no confirmation gate
    # standing here, the override claim itself is refused before any
    # gate (``Policy.check`` validates the claim first; a failed claim
    # is a denial, not a fall-through). Re-pinned slice 95 — the same
    # staleness slice 94 fixed for ``social.dm``.
    policy = Policy()
    policy.allow("gig.submit")
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.of("gig.submit"),
                           explicit_submit_ids=frozenset({"g1"}))
    # Bare True: refused, exactly as H-24 requires.
    decision = auth.may_submit("g1", explicit=True)
    assert decision.allowed is False
    assert decision.explicit_override is False
    assert decision.needs_confirmation is False
    assert "structured" in decision.reason
    # The gradient is the honest capability level (allow rule ->
    # act_silent), not a bypass claim: the decision is denied and
    # claims no override.
    assert decision.gradient == "act_silent"
    # Structured override minted from the operator's words: the bypass
    # that still exists. Non-confirmable, so no args_digest binding is
    # required; the context matches what may_submit passes
    # ({"gig_id": "g1"}). Pinned at the gradient, as slice 94 did —
    # may_submit itself takes only the bool, so the structured form
    # goes through the layer it delegates to (see Leftovers in the
    # slice doc for the adapters follow-up).
    override = policy.mint_explicit_override("Yes, do it",
                                             capability="gig.submit")
    bypass = auth.gradient.check(
        "gig.submit", actor="agency", grant=CapabilitySet.of("gig.submit"),
        explicit_override=override, context={"gig_id": "g1"})
    assert bypass.allowed is True
    assert bypass.explicit_override is True
    assert bypass.gradient == "act_silent"


def test_may_submit_structured_override_allowed_through_adapter():
    # Slice 96: the H-24 bypass CAN be expressed through may_submit
    # itself now — pass an ExplicitOverride minted from the operator's
    # words as ``override=``. The override is the credential (minted
    # from a real operator turn, single-use, capability-matched by the
    # policy), so the trial-pattern per-gig list — a scoping device
    # for the weak bool go-ahead — does not gate it: "g1" is
    # deliberately NOT in explicit_submit_ids here.
    policy = Policy()
    policy.allow("gig.submit")
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.of("gig.submit"))
    override = policy.mint_explicit_override("Yes, do it",
                                             capability="gig.submit")
    decision = auth.may_submit("g1", override=override)
    assert decision.allowed is True
    assert decision.explicit_override is True
    assert decision.gradient == "act_silent"
    # Single-use holds through the adapter: the same override cannot
    # be spent twice.
    again = auth.may_submit("g1", override=override)
    assert again.allowed is False
    assert again.explicit_override is False
    assert "already used" in again.reason


def test_may_submit_bool_callers_unchanged():
    # Slice 96: the new ``override`` parameter defaults to None, and
    # the bool path keeps its exact H-24 meaning — existing callers
    # passing only the bool behave exactly as before.
    policy = Policy()
    policy.allow("gig.submit")
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.of("gig.submit"),
                           explicit_submit_ids=frozenset({"g1"}))
    # Plain call and explicit override=None agree (no allow-rule
    # difference: the plain path is allowed here, per slice 95).
    plain = auth.may_submit("g1")
    assert plain.allowed is True
    assert auth.may_submit("g1", override=None).allowed is True
    # Bare True is still refused (H-24), exactly as slice 95 pinned.
    bare = auth.may_submit("g1", explicit=True)
    assert bare.allowed is False
    assert bare.explicit_override is False
    assert "structured" in bare.reason
    # And the trial-pattern gate on the bool is unchanged: explicit
    # for a gig NOT in explicit_submit_ids is denied at the adapter,
    # before the policy is even consulted.
    assert auth.may_submit("g2", explicit=True).allowed is False
    assert "no explicit go-ahead" in \
        auth.may_submit("g2", explicit=True).reason


def test_may_dm_bare_true_still_refused():
    # Slice 96: may_dm's docstring used to claim explicit=True
    # bypasses the confirmation gate. Under H-24 it is refused by the
    # policy — the same pin slice 94 made at the gradient layer, now
    # at the adapter layer. Setup mirrors slice 94: owner grant, no
    # allow rule, so the plain check is denied with needs_confirmation.
    auth = AgencyAuthority(gradient=PermissionGradient(Policy()),
                           grant=CapabilitySet.all())
    bare = auth.may_dm(explicit=True)
    assert bare.allowed is False
    assert bare.needs_confirmation is True
    assert bare.explicit_override is False
    assert "structured" in bare.reason
    assert bare.gradient == "act_with_approval"


def test_may_dm_structured_override_allowed_through_adapter():
    # Slice 96: the H-24 bypass through may_dm — a structured
    # override minted from the operator's words, args-digest-bound
    # because social.dm is confirmable. The adapter passes the
    # override's own args_digest as the call context, so the policy
    # can match the exact arguments approved (the same context slice
    # 94 passed at the gradient layer).
    policy = Policy()
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.all())
    override = policy.mint_explicit_override(
        "Yes, do it", capability="social.dm", args_digest="dm-abc")
    decision = auth.may_dm(override=override)
    assert decision.allowed is True
    assert decision.explicit_override is True
    assert decision.gradient == "act_silent"
    # The structured override wins over the bare bool when both are
    # given: the bool alone would be refused, the override allows.
    override2 = policy.mint_explicit_override(
        "Yes, do it", capability="social.dm", args_digest="dm-abc")
    both = auth.may_dm(explicit=True, override=override2)
    assert both.allowed is True
    assert both.explicit_override is True


def test_may_dm_unbound_override_refused():
    # Slice 96: a structured override that is NOT args-digest-bound
    # cannot bypass a confirmable capability — the policy refuses it,
    # and the adapter passes that refusal through honestly.
    policy = Policy()
    auth = AgencyAuthority(gradient=PermissionGradient(policy),
                           grant=CapabilitySet.all())
    override = policy.mint_explicit_override("Yes, do it",
                                             capability="social.dm")
    decision = auth.may_dm(override=override)
    assert decision.allowed is False
    assert decision.explicit_override is False
    assert "args_digest" in decision.reason


def test_decisions_are_audit_verifiable():
    auth = _auth()
    decision = auth.may_post()
    assert auth.gradient.policy.verify_decision(decision) is True


def test_no_mandate_no_spend():
    auth = _auth()
    assert auth.can_spend(1.0) is False
    assert "mandate" in auth.spend_reason(1.0)


def test_mandate_gates_within_and_above_caps(tmp_path):
    store = MandateStore(path=str(tmp_path / "mandates.json"))
    issue_mandate(store, scope="purchase", cap_per_txn=5_000_000,
                  cap_per_day=50_000_000)
    auth = _auth(mandate_check=partial(check_mandate, store))
    assert auth.can_spend(42_000.0) is True   # ₦42,000 < ₦50,000/txn cap
    assert auth.can_spend(60_000.0) is False  # exceeds per-txn cap


def test_revoked_mandate_kills_spending(tmp_path):
    store = MandateStore(path=str(tmp_path / "mandates.json"))
    mandate = issue_mandate(store, scope="purchase",
                            cap_per_txn=5_000_000, cap_per_day=50_000_000)
    auth = _auth(mandate_check=partial(check_mandate, store))
    assert auth.can_spend(1_000.0) is True
    store.revoke(mandate.id)
    assert auth.can_spend(1_000.0) is False


def test_trial_is_signup_scoped_not_general_authority():
    """The trial system grants authority for signups only — it has no
    may_post / may_submit / can_spend surface at all."""
    from pathlib import Path
    flow = Path(__file__).resolve().parent.parent \
        / "nomorals" / "agents" / "trial" / "flow.py"
    text = flow.read_text(encoding="utf-8")
    assert "def may_post" not in text
    assert "def may_submit" not in text
    assert "def can_spend" not in text
    assert "confirm" in text.lower()  # confirmation gate for THAT signup


def test_social_trigger_end_to_end_authority():
    class FakeSocial:
        def __init__(self):
            self.due = [{"post_id": "p1", "text": "hello"}]
            self.published = []

        def backlog(self):
            return {"unanswered": 0, "promised_replies": 1,
                    "milestones": 0, "stop_signal": False,
                    "cadence_ok": True}

        def due_posts(self):
            return list(self.due)

        def publish_due(self):
            out = list(self.due)
            self.published.extend(out)
            self.due = []
            return out

        def draft_for(self, action):
            return f"draft: {action}"

    # Default: proposal, no publish.
    soc = FakeSocial()
    db = Database(":memory:")
    store = InitiativeStore(db)
    systems = ActiveSystems(db=db, store=store, adapters={"social": soc},
                            authority=_auth())
    systems.seed_initiatives(now=1000.0)
    systems.scan_proactive(now=2000.0)
    systems.tick("social", now=2000.0)
    assert soc.published == []
    blocked = [it for it in store.list_active()
               if it.objective == "social" and it.blocker]
    assert blocked and "proposal" in blocked[0].blocker

    # Act-silent: publishes.
    soc2 = FakeSocial()
    policy = Policy()
    policy.allow("social.post")
    auth2 = AgencyAuthority(
        gradient=PermissionGradient(policy),
        grant=CapabilitySet.of("social.post"))
    db2 = Database(":memory:")
    store2 = InitiativeStore(db2)
    systems2 = ActiveSystems(db=db2, store=store2, adapters={"social": soc2},
                             authority=auth2)
    systems2.seed_initiatives(now=1000.0)
    systems2.scan_proactive(now=2000.0)
    systems2.tick("social", now=2000.0)
    assert len(soc2.published) == 1
