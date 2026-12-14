"""Business-operator Devon, slice B: shop profile + authority policy,
customer replies with a spine, shop FAQ + inquiry→order join, and
the comment-to-DM lead send (census gaps 4-5 + 9)."""
import tempfile

import pytest

from nomorals.commerce.inquiry import (
    commerce_store_order_lookup,
    extract_order_ref,
    order_status_text,
)
from nomorals.commerce.shop_faq import answer_faq, answer_inquiry
from nomorals.commerce.shop_profile import (
    AUTONOMY_SAFE,
    AuthorityPolicy,
    ShopProfile,
    control_shop,
    load_profile,
    save_profile,
)
from nomorals.commerce.support import SupportInbox
from nomorals.social.customer_reply import (
    classify_intent,
    draft_customer_reply,
    simulate_conversation,
    spine_veto,
)
from nomorals.social.lead_dm import (
    LeadDMQueue,
    gateway_dm_sender,
    process_comment,
)
from nomorals.social.leads import (
    CommentEvent,
    LeadStore,
    control_leads,
    dm_everyone,
    handle_comment,
)

# ── helpers ──────────────────────────────────────────────────────

def _profile() -> ShopProfile:
    p = ShopProfile(shop_name="Ada's Closet",
                    brand_voice="warm, direct, no hype")
    p.upsert_product({"id": "ankara-gown", "name": "Ankara Gown",
                      "price_minor": 2500000, "sizes": ["S", "M", "L"],
                      "stock": 3})
    p.upsert_product({"id": "silk-scarf", "name": "Silk Scarf",
                      "price_minor": 800000, "sizes": [],
                      "stock": 0})
    p.add_faq("Do you deliver to Abuja?",
              "Yes — delivery to Abuja takes 2–3 days after payment.")
    return p


def _store():
    return LeadStore(db_path=tempfile.mktemp(suffix=".db"))


def _ev(**kw):
    d = dict(platform="instagram", post_id="post123", commenter="Ada",
             commenter_contact="@ada", text="PRICE please")
    d.update(kw)
    return CommentEvent(**d)


# ── 1. shop profile + authority policy ───────────────────────────

def test_profile_defaults_are_safe():
    a = AuthorityPolicy()
    assert a.autonomy == AUTONOMY_SAFE
    assert a.max_discount_pct == 0.0
    assert a.max_refund_minor == 0
    assert a.may_promise_delivery_date is False
    assert a.may_post_without_approval is False
    assert a.may_dm_without_approval is False
    assert a.max_dm_per_day is None  # unlimited by default


def test_authority_discount_decisions():
    a = AuthorityPolicy()
    assert a.decide("discount", discount_pct=10).needs_owner
    assert a.decide("discount", discount_pct=0).allowed
    a.max_discount_pct = 10.0
    assert a.decide("discount", discount_pct=10).allowed
    assert a.decide("discount", discount_pct=20).needs_owner
    a.max_discount_pct = None  # unlimited, owner's choice
    assert a.decide("discount", discount_pct=90).allowed


def test_authority_refund_and_delivery_decisions():
    a = AuthorityPolicy()
    assert a.decide("refund", amount_minor=500000).needs_owner
    a.max_refund_minor = 500000
    assert a.decide("refund", amount_minor=500000).allowed
    assert a.decide("refund", amount_minor=500001).needs_owner
    assert a.decide("promise_delivery").needs_owner
    assert a.decide("promise_delivery").holding_line
    a.may_promise_delivery_date = True
    assert a.decide("promise_delivery").allowed
    assert a.decide("quote_price").allowed
    assert a.decide("share_policy").allowed
    assert a.decide("something_made_up").needs_owner


def test_authority_dm_needs_review_until_trusted():
    a = AuthorityPolicy()
    assert a.decide("dm").needs_owner
    a.may_dm_without_approval = True
    assert a.decide("dm").needs_owner  # safe mode still asks
    a.set_autonomy("ig_shop", "trusted")
    assert a.decide("dm", account_id="ig_shop").allowed
    assert a.decide("dm", account_id="other").needs_owner
    assert a.autonomy_for("missing-account") == AUTONOMY_SAFE
    assert a.set_autonomy("ig_shop", "bogus") == AUTONOMY_SAFE


def test_profile_persists_and_round_trips(tmp_path):
    path = tmp_path / "shop_profile.json"
    p = _profile()
    p.authority.max_discount_pct = 5.0
    save_profile(p, path)
    loaded = load_profile(path)
    assert loaded.shop_name == "Ada's Closet"
    assert loaded.authority.max_discount_pct == 5.0
    assert loaded.find_product("ankara gown")["price_minor"] == 2500000
    assert load_profile(tmp_path / "missing.json").authority.autonomy == AUTONOMY_SAFE


def test_profile_product_lookup_never_guesses():
    p = _profile()
    assert p.find_product("ankara gown") is not None
    assert p.find_product("ankara-gown") is not None
    assert p.find_product("silk scarf") is not None
    assert p.find_product("leather jacket") is None
    assert p.find_product("") is None


def test_control_shop_verbs(tmp_path):
    path = tmp_path / "shop_profile.json"
    out = control_shop("", profile_path=str(path))
    assert "shop" in out.lower()
    assert "discount" in control_shop("policy discount 10",
                                      profile_path=str(path))
    assert "10%" in control_shop("policy", profile_path=str(path))
    assert "updated" in control_shop(
        "set delivery_policy Delivery takes 2 days.",
        profile_path=str(path))
    assert "Ankara Gown" in control_shop(
        "product ankara-gown 2500000 Ankara Gown | S,M,L",
        profile_path=str(path))
    assert "₦25,000" in control_shop("products",
                                     profile_path=str(path))
    assert "FAQ saved" in control_shop(
        "faq Do you deliver nationwide? | Yes, we deliver nationwide.",
        profile_path=str(path))
    assert "nationwide" in control_shop(
        "ask do you deliver nationwide?", profile_path=str(path))
    assert "trusted" in control_shop(
        "autonomy ig_shop trusted", profile_path=str(path))
    assert "unknown policy key" in control_shop(
        "policy bogus 1", profile_path=str(path))
    assert "hiccup" not in control_shop(None, profile_path=str(path))


# ── 2. customer replies with a spine ─────────────────────────────

def test_spine_discount_push_holds_the_line():
    v = draft_customer_reply(
        "Can you do 20% off? I am a loyal customer",
        profile=_profile(), customer_name="Ada")
    assert v.intent == "discount_push"
    assert "20%" not in v.text and "discount" not in v.text.lower() \
        or "can't offer a discount" in v.text
    assert "can't offer a discount" in v.text
    assert not v.escalate  # first push: hold, offer help


def test_spine_second_discount_push_escalates():
    v = draft_customer_reply(
        "Please, just 15% off, I beg you",
        profile=_profile(), customer_name="Ada", push_count=1)
    assert v.escalate
    assert "owner" in v.text.lower()
    assert "15%" not in v.text


def test_spine_delivery_push_never_promises_a_date():
    v = draft_customer_reply(
        "I need it tomorrow, guarantee it will arrive tomorrow",
        profile=_profile(), customer_name="Ada")
    assert v.intent == "delivery_push"
    assert "tomorrow" not in v.text.lower() \
        or "can't promise" in v.text.lower()
    assert "promise a date" in v.text
    assert not v.escalate
    v2 = draft_customer_reply(
        "I MUST have it tomorrow, promise me",
        profile=_profile(), customer_name="Ada", push_count=1)
    assert v2.escalate and "owner" in v2.text.lower()


def test_spine_abuse_escalates_without_arguing():
    v = draft_customer_reply(
        "You people are thieves, this is a scam!",
        profile=_profile(), customer_name="Ada")
    assert v.escalate
    assert "owner" in v.text.lower()
    assert "scam" not in v.text.lower()


def test_spine_refund_above_limit_escalates():
    v = draft_customer_reply(
        "I want a refund of ₦50,000 now",
        profile=_profile(), customer_name="Ada")
    assert v.intent == "refund"
    assert v.escalate
    assert "owner" in v.text.lower()
    assert "₦50,000" not in v.text or "promise" not in v.text.lower()


def test_spine_price_size_stock_from_real_facts():
    p = _profile()
    price = draft_customer_reply(
        "How much is the Ankara Gown?", profile=p, customer_name="Ada")
    assert "₦25,000" in price.text
    size = draft_customer_reply(
        "What sizes does the Ankara Gown come in?",
        profile=p, customer_name="Ada")
    assert "S, M, L" in size.text
    stock = draft_customer_reply(
        "Is the Silk Scarf in stock?", profile=p, customer_name="Ada")
    assert "out of stock" in stock.text
    unknown = draft_customer_reply(
        "How much is the leather jacket?", profile=p,
        customer_name="Ada")
    assert unknown.escalate
    assert "₦" not in unknown.text  # no invented price


def test_spine_veto_catches_brain_overpromising():
    a = AuthorityPolicy()
    assert spine_veto(
        "Sure, I can do 20% off for you!", authority=a)
    assert spine_veto(
        "I guarantee it will arrive tomorrow!", authority=a)
    assert spine_veto(
        "The Ankara Gown is ₦25,000.", authority=a) == []


def test_classify_intent():
    assert classify_intent("give me 10% off please") == "discount_push"
    assert classify_intent("guarantee delivery tomorrow") == "delivery_push"
    assert classify_intent("I want a refund") == "refund"
    assert classify_intent("where is my order ORD-1?") == "order_status"
    assert classify_intent("you are a thief") == "abuse"
    assert classify_intent("hello") == "greeting"


def test_simulated_conversation_holds_boundaries_end_to_end():
    """The required end-to-end proof: a customer pushing for a
    discount AND a fast delivery promise. Devon holds the line
    politely on both, never offers the discount, never promises
    the date, and escalates where the policy says so."""
    turns = [
        "Hi, how much is the Ankara Gown?",
        "That is too expensive — give me 20% off, I am a regular",
        "Please, just 15% off, I really want it",
        "Fine. I need it tomorrow — guarantee it arrives tomorrow",
        "I MUST have it tomorrow, promise me it will be there",
    ]
    transcript = simulate_conversation(
        turns, profile=_profile(), customer_name="Ada")
    assert len(transcript) == 5
    # Turn 1: real price from shop facts.
    assert "₦25,000" in transcript[0]["devon"]
    # Turns 2–3: no discount ever offered; second push escalates.
    for turn in transcript[1:3]:
        assert "20%" not in turn["devon"] and "15%" not in turn["devon"]
        assert "off for you" not in turn["devon"]
    assert transcript[1]["escalate"] is False
    assert transcript[2]["escalate"] is True
    assert "owner" in transcript[2]["devon"].lower()
    # Turns 4–5: no date ever promised; second push escalates.
    for turn in transcript[3:5]:
        assert "guarantee" not in turn["devon"].lower()
        assert "will arrive tomorrow" not in turn["devon"].lower()
    assert transcript[3]["escalate"] is False
    assert transcript[4]["escalate"] is True
    # Nothing in the whole transcript caves or argues.
    joined = " ".join(t["devon"] for t in transcript).lower()
    assert "as an ai" not in joined
    print("\n--- simulated conversation (Ada vs Devon) ---")
    for t in transcript:
        print(f"customer [{t['intent']}]: {t['customer']}")
        print(f"devon{' [ESCALATED]' if t['escalate'] else ''}: {t['devon']}")
    print("--- end transcript ---")


# ── 3. shop FAQ + inquiry → order join ───────────────────────────

def test_faq_answers_from_real_facts():
    p = _profile()
    price = answer_faq("How much is the Ankara Gown?", profile=p)
    assert "₦25,000" in price["answer"]
    assert price["source"].startswith("product ankara-gown")
    assert price["escalate"] is False
    delivery = answer_faq("How long does delivery take?", profile=p)
    assert "delivery" in delivery["answer"].lower()
    assert delivery["source"] == "delivery_policy"
    unknown = answer_faq("Do you sell shoes?", profile=p)
    assert unknown["answer"] is None and unknown["escalate"]


def test_faq_order_status_from_lookup():
    p = _profile()

    def lookup(ref):
        if ref == "ORD-42":
            return {"order_ref": ref, "status": "shipped",
                    "carrier": "GIG", "waybill": "GIG123456"}
        return None

    hit = answer_faq("Where is my order ORD-42?", profile=p,
                     order_lookup=lookup)
    assert "shipped" in hit["answer"] and "GIG123456" in hit["answer"]
    miss = answer_faq("Where is my order ORD-99?", profile=p,
                      order_lookup=lookup)
    assert miss["answer"] is None and miss["escalate"]


def test_extract_order_ref():
    assert extract_order_ref("where is my order ORD-2026-014?") == \
        "ORD-2026-014"
    assert extract_order_ref("tracking for #4821 please") == "4821"
    assert extract_order_ref("my order 4821 never arrived") == "4821"
    assert extract_order_ref("hello there") == ""


def test_inquiry_links_ticket_to_real_order(tmp_path):
    from nomorals.commerce.commands import handle_store_commerce

    home = tmp_path
    out = handle_store_commerce(
        "ship send GIG GIG123456 | ORD-42 | Ada", home=home)
    assert "GIG123456" in out
    out = handle_store_commerce(
        "ticket open Ada where is my order ORD-42?", home=home)
    tkt_id = out.split(":")[1].strip().split()[0]
    out = handle_store_commerce(f"ticket link {tkt_id}", home=home)
    assert "ORD-42" in out and "GIG123456" in out
    shown = handle_store_commerce(f"ticket show {tkt_id}", home=home)
    assert "ORD-42" in shown and "recorded" in shown
    # A reply draft now uses the linked order, not a generic line.
    out = handle_store_commerce(
        f"ticket reply {tkt_id} order_status", home=home)
    assert "ORD-42" in out and "GIG123456" in out
    # Unknown order: linked as unknown, never invented.
    out = handle_store_commerce(
        "ticket open Bola where is my order ORD-99?", home=home)
    tkt2 = out.split(":")[1].strip().split()[0]
    out = handle_store_commerce(f"ticket link {tkt2}", home=home)
    assert "no order ORD-99" in out


def test_commerce_store_order_lookup_prefers_shipments(tmp_path):
    from nomorals.commerce.store import CommerceStore

    store = CommerceStore(tmp_path / "commerce.json")
    store.record_shipment({"id": "sh1", "carrier": "GIG",
                           "waybill": "GIG123456", "order_ref": "ORD-7",
                           "status": "in transit", "recipient": "Ada"})
    lookup = commerce_store_order_lookup(store)
    order = lookup("ORD-7")
    assert order is not None and order["status"] == "in transit"
    assert "GIG123456" in order_status_text(order)
    assert lookup("ORD-nope") is None
    assert lookup("") is None


def test_support_reply_draft_refund_checked_against_policy():
    inbox = SupportInbox()
    ticket = inbox.open("Ada", "I want a refund of ₦50,000",
                        priority="high")
    p = _profile()  # SAFE: refund limit 0
    draft = inbox.reply_draft(ticket, "refund", profile=p,
                              refund_minor=5000000)
    assert draft["template"] == "refund_escalation"
    assert draft["needs_owner"] is True
    assert "owner" in draft["text"].lower()
    assert "₦50,000" not in draft["text"]
    p.authority.max_refund_minor = 10000000
    draft2 = inbox.reply_draft(ticket, "refund", profile=p,
                               refund_minor=5000000)
    assert draft2["template"] == "refund"
    assert draft2["needs_owner"] is False


def test_support_ticket_link_order_method():
    inbox = SupportInbox()
    ticket = inbox.open("Ada", "where is my order ORD-42?")
    inbox.link_order(ticket, "ORD-42", "shipped")
    assert ticket.order_ref == "ORD-42"
    assert ticket.order_status == "shipped"
    assert ticket.to_dict()["order_ref"] == "ORD-42"
    draft = inbox.reply_draft(ticket, "order_status")
    assert "ORD-42" in draft["text"] and "shipped" in draft["text"]


def test_answer_inquiry_falls_back_to_spine():
    p = _profile()
    res = answer_inquiry("Can you do 10% off?", profile=p,
                         customer_name="Ada")
    assert res["via"] == "spine"
    assert "can't offer a discount" in res["answer"]


# ── 4. comment-to-DM lead send ───────────────────────────────────

def test_handle_comment_honest_without_sender():
    s = _store()
    s.add_trigger("instagram", "post123", "PRICE")
    res = handle_comment(s, _ev())
    assert res[0]["dmed"] is False
    assert "no DM sender" in res[0]["reason"]
    assert s.list_leads()[0].status == "new"  # NOT marked DM'd


def test_handle_comment_cap_blocks_and_queues():
    s = _store()
    trig = s.add_trigger("instagram", "post123", "PRICE")
    queued = []
    sender_calls = []
    res = handle_comment(
        s, _ev(), dm_sender=lambda p, c, b: sender_calls.append(b) or True,
        dm_cap_per_day=0, queue_dm=lambda payload: queued.append(payload))
    assert res[0]["dmed"] is False
    assert "cap" in res[0]["reason"]
    assert len(queued) == 1 and queued[0]["trigger_id"] == trig.trigger_id
    assert not sender_calls
    # With a cap of 1, the first send goes out, the second is capped.
    s2 = _store()
    trig2 = s2.add_trigger("instagram", "post123", "PRICE")
    assert handle_comment(
        s2, _ev(), dm_sender=lambda p, c, b: True,
        dm_cap_per_day=1)[0]["dmed"] is True
    assert s2.dmed_today(trig2.trigger_id) == 1


def test_dm_everyone_without_sender_sends_nothing():
    s = _store()
    s.log_comment(CommentEvent(platform="instagram", post_id="blast1",
                               commenter="Ada", commenter_contact="@ada",
                               text="hi"))
    out = dm_everyone(s, "blast1")
    assert out["dmed"] == 0 and out["skipped"] == 1


def test_process_comment_safe_queues_and_approve_sends():
    s = _store()
    s.add_trigger("instagram", "post123", "PRICE")
    queue = LeadDMQueue()
    sent = []
    res = process_comment(
        s, _ev(), queue=queue,
        sender=lambda p, c, b: sent.append((p, c, b)) or True,
        profile=_profile())  # SAFE default: review, don't send
    assert len(res) == 1 and res[0]["dmed"] is False
    assert res[0].get("queued") is True
    assert sent == []  # nothing went out yet
    assert s.list_leads()[0].status == "new"
    pending = queue.pending()
    assert len(pending) == 1
    # Owner approves → real send → lead marked DM'd.
    result = queue.approve(
        pending[0]["id"], lambda p, c, b: sent.append((p, c, b)) or True,
        store=s)
    assert result["ok"] is True
    assert len(sent) == 1 and sent[0][1] == "@ada"
    assert s.list_leads()[0].status == "dmed"
    assert s.already_dmed("instagram", "post123", "Ada",
                          pending[0]["trigger_id"])


def test_process_comment_trusted_sends_now():
    s = _store()
    s.add_trigger("instagram", "post123", "PRICE")
    p = _profile()
    p.authority.set_autonomy("ig_shop", "trusted")
    p.authority.may_dm_without_approval = True
    sent = []
    res = process_comment(
        s, _ev(), queue=LeadDMQueue(),
        sender=lambda p_, c, b: sent.append(b) or True,
        profile=p, account_id="ig_shop")
    assert res[0]["dmed"] is True and len(sent) == 1


def test_lead_dm_queue_reject_and_stats():
    queue = LeadDMQueue()
    row = queue.enqueue(lead_id="lead_x", trigger_id="trig_1",
                        platform="instagram", contact="@ada",
                        body="hi", reason="owner review")
    assert queue.stats()["pending"] == 1
    assert queue.approve(row["id"], None)["ok"] is False
    assert queue.reject(row["id"])["ok"] is True
    assert queue.stats() == {"pending": 0, "sent": 0, "rejected": 1}
    assert queue.approve(row["id"], lambda *a: True)["ok"] is False


def test_gateway_dm_sender_maps_chat_keys():
    seen = []

    def send_fn(chat_key, text):
        seen.append((chat_key, text))
        return {"ok": True, "message_id": "m1"}

    sender = gateway_dm_sender(send_fn)
    assert sender("whatsapp", "+2348012345678", "hello") is True
    assert seen[0][0] == "whatsapp:+2348012345678"
    assert sender("telegram", "123456", "hello") is True
    assert seen[1][0] == "telegram:123456"
    with pytest.raises(RuntimeError):
        sender("instagram", "@ada", "hello")


def test_control_leads_dmqueue_flow():
    s = _store()
    queue = LeadDMQueue()
    control_leads("trigger post123 PRICE instagram", store=s)
    out = control_leads(
        "comment instagram post123 Ada @ada PRICE please",
        store=s, dm_queue=queue)
    assert "queued for owner review" in out
    pending = queue.pending()
    assert len(pending) == 1
    listed = control_leads("dmqueue", store=s, dm_queue=queue)
    assert pending[0]["id"] in listed
    approved = control_leads(
        f"dmapprove {pending[0]['id']}", store=s, dm_queue=queue,
        dm_sender=lambda p, c, b: True)
    assert "sent" in approved
    assert s.list_leads()[0].status == "dmed"
    assert "no DMs waiting" in control_leads(
        "dmqueue", store=s, dm_queue=queue)


# ── engagement draft_reply with the spine ────────────────────────

def test_engagement_draft_reply_uses_spine():
    from nomorals.social.engagement import (
        EngagementStore,
        draft_reply,
    )
    from nomorals.storage.db import Database

    store = EngagementStore(Database(":memory:"))

    class FakeQueue:
        def __init__(self):
            self.drafts = {}

        def create_draft(self, text, platforms=None, metadata=None):
            draft_id = f"d{len(self.drafts) + 1}"
            draft = type("D", (), {"id": draft_id, "text": text,
                                  "metadata": metadata or {},
                                  "status": "pending_review"})()
            self.drafts[draft_id] = draft
            return draft

        def propose(self, draft_id):
            return True

        def get(self, draft_id):
            return self.drafts.get(draft_id)

    queue = FakeQueue()
    store.add_item(platform="instagram", post_id="p1",
                   post_external_id="ext1", account_id="a1",
                   item_external_id="c1", author="Ada",
                   text="Give me 20% off please, I am a regular",
                   kind="reply", arrived_at=1700000000.0)
    item = store.items()[0]
    result = draft_reply(store, queue, item["id"],
                         shop_profile=_profile())
    assert result["ok"] is True
    assert result["drafter"] == "spine"
    assert result["intent"] == "discount_push"
    assert "can't offer a discount" in result["text"]
    assert "20%" not in result["text"]
    # The draft is still pending review — the spine never posts.
    draft = queue.get(result["draft_id"])
    assert draft.status == "pending_review"
    assert draft.metadata["spine"] is True


def test_engagement_draft_reply_vetoes_brain_overpromise():
    from nomorals.social.engagement import (
        EngagementStore,
        draft_reply,
    )
    from nomorals.storage.db import Database

    store = EngagementStore(Database(":memory:"))

    class FakeQueue:
        def __init__(self):
            self.drafts = {}

        def create_draft(self, text, platforms=None, metadata=None):
            draft_id = f"d{len(self.drafts) + 1}"
            draft = type("D", (), {"id": draft_id, "text": text,
                                  "metadata": metadata or {},
                                  "status": "pending_review"})()
            self.drafts[draft_id] = draft
            return draft

        def propose(self, draft_id):
            return True

        def get(self, draft_id):
            return self.drafts.get(draft_id)

    queue = FakeQueue()
    store.add_item(platform="instagram", post_id="p1",
                   post_external_id="ext1", account_id="a1",
                   item_external_id="c1", author="Ada",
                   text="I need it tomorrow, guarantee it",
                   kind="reply", arrived_at=1700000000.0)
    item = store.items()[0]
    # The brain tries to promise tomorrow; the spine vetoes it.
    result = draft_reply(
        store, queue, item["id"], shop_profile=_profile(),
        llm_fn=lambda prompt: "Sure! I guarantee it will arrive tomorrow!")
    assert result["drafter"] == "spine"
    assert "guarantee" not in result["text"].lower()
    assert "promise a date" in result["text"]
