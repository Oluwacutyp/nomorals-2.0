"""Slice D — webnav recipes wired into the universal learner.

Every learned webnav technique runs through the learner's own
verify function (``verify_webnav_skill``): a recipe replays
through the real decider + loop + read-back verifier, either
live in a real Chromium or scripted against the recorded page
surfaces from ``docs/BROWSER_FALLBACK_RECIPES.md``. A broken
technique is refused, not learned; the webnav module registers
and the tick learns a webnav technique end to end with a stubbed
researcher; a learned recipe publishes into the durable recipe
store the browser path replays from.

Live tests are gated on ``NM_LEARN_WEBNAV_LIVE=1`` (they need a
real Chromium + a route to the site — the relay + cached build
in this cell, a normal egress on the user's box).
"""

import os

import pytest

import nomorals.browser  # noqa: F401  (registers "webnav")
from nomorals.browser.learn import (
    WEBNAV_INTERESTS,
    corpus_recipe,
    corpus_recipe_names,
    fresh_days,
    implement_webnav_technique,
    publish_recipe,
    register_webnav,
    session_file_for,
    stale_by_age,
    verify_webnav_skill,
)
from nomorals.browser.recipes import DurableRecipeStore, Recipe
from nomorals.learning import (
    UniversalLearner,
    list_modules,
    run_learning_tick,
)
from nomorals.learning.registry import LearnedRegistry
from nomorals.learning.research import Source
from nomorals.storage.db import Database

LIVE = os.environ.get("NM_LEARN_WEBNAV_LIVE") == "1"
live_only = pytest.mark.skipif(not LIVE, reason=(
    "live webnav proofs need NM_LEARN_WEBNAV_LIVE=1 (real Chromium "
    "+ a route to the site)"))


@pytest.fixture(autouse=True)
def _isolate_module_registry():
    """Each test starts with an empty in-memory module registry."""
    from nomorals.learning.registry import _MODULES

    saved = dict(_MODULES)
    _MODULES.clear()
    register_webnav()
    yield
    _MODULES.clear()
    _MODULES.update(saved)


@pytest.fixture(autouse=True)
def _isolate_home(monkeypatch, tmp_path):
    """Session markers resolve under a throwaway NM_HOME."""
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))


def _db(tmp_path, name="learn.db"):
    return Database(str(tmp_path / name))


def _skill(name, implementation):
    return {"name": name, "implementation": implementation}


def _marker(tmp_path, site):
    """A session marker file (existence is the gate; no
    credentials — the content is an empty JSON object)."""
    path = tmp_path / f"{site}-session.json"
    path.write_text("{}", encoding="utf-8")
    return str(path)


# ── 1. registration ──────────────────────────────────────────────────

def test_webnav_registers_on_browser_import():
    """Importing the browser organ registers webnav: interests +
    verify + implement, so the tick sees it with no extra wiring."""
    names = [m.name for m in list_modules()]
    assert "webnav" in names
    reg = next(m for m in list_modules() if m.name == "webnav")
    assert reg.interests == WEBNAV_INTERESTS
    assert reg.verify_path.endswith("verify_webnav_skill")
    assert reg.implement_path.endswith("implement_webnav_technique")
    assert len(WEBNAV_INTERESTS) >= 5


def test_corpus_names_the_first_recipes():
    """The first corpus is the documented fallback recipes plus
    the two mechanism skills."""
    names = corpus_recipe_names()
    assert "threads_dm_send" in names
    assert "threads_dm_read" in names
    assert "threads_home" in names
    assert "threads_inbox_redirect" in names
    assert "jiji_publish_listing" in names
    assert "jiji_home_challenge" in names
    assert "konga_publish_listing" in names
    assert "konga_home_sell_entry" in names
    assert "konga_seller_hq" in names
    assert "konga_seller_center_404" in names
    assert "selector_fallbacks" in names
    assert "session_reuse" in names


# ── 2. the implement hook maps techniques to recipes ────────────────

@pytest.mark.parametrize("words,recipe_name", [
    ("How to DM on Threads", "threads_dm_send"),
    ("Threads direct messages on the web", "threads_dm_send"),
    ("Read Threads direct messages inbox", "threads_dm_read"),
    ("Threads inbox redirects to login", "threads_inbox_redirect"),
    ("How to sell on Jiji post ad", "jiji_publish_listing"),
    ("Jiji Cloudflare challenge Just a moment", "jiji_home_challenge"),
    ("Konga list product add product Seller HQ",
     "konga_publish_listing"),
    ("Konga Seller HQ shq.konga.com", "konga_seller_hq"),
    ("Konga seller-center 404 dead path", "konga_seller_center_404"),
    ("Sell on Konga homepage", "konga_home_sell_entry"),
    ("Playwright aria snapshot getByRole resilient selectors",
     "selector_fallbacks"),
    ("Playwright storage state reuse signed-in state",
     "session_reuse"),
    ("Reusing Signed In State with storageState", "session_reuse"),
    ("Threads login page", "threads_inbox_redirect"),
])
def test_implement_hook_maps_corpus(words, recipe_name):
    impl = implement_webnav_technique(
        {"name": words, "description": words, "sources": []})
    assert impl.get("kind") == "webnav_recipe", impl
    assert impl["recipe"]["name"] == recipe_name


def test_implement_hook_uses_description_words():
    """The hook reads the technique's description, not just its
    name: a bare heading (\"Authentication\") carries no signal,
    but its body does (\"authenticated state\")."""
    impl = implement_webnav_technique({
        "name": "Authentication",
        "description": ("Tests can load existing authenticated state. "
                        "Reuse existing authentication state instead "
                        "of signing in every time."),
        "sources": []})
    assert impl.get("kind") == "webnav_recipe", impl
    assert impl["recipe"]["name"] == "session_reuse"
    bare = implement_webnav_technique(
        {"name": "Authentication", "description": "Authentication",
         "sources": []})
    assert bare.get("kind") == "recipe"


def test_implement_hook_unknown_is_generic_and_refused():
    """A technique that matches nothing gets the generic recipe —
    and the verifier refuses it, so the registry never claims an
    unmapped technique."""
    impl = implement_webnav_technique(
        {"name": "Underwater basket weaving",
         "description": "weave baskets underwater",
         "sources": []})
    assert impl.get("kind") == "recipe"
    result = verify_webnav_skill(_skill("Underwater basket weaving",
                                        impl))
    assert result["ok"] is False
    assert "no runnable webnav recipe" in result["evidence"]


# ── 3. scripted replays run the real loop end to end ───────────────

def test_scripted_threads_dm_send_end_to_end(tmp_path):
    """The doc's Threads DM send replays: inbox → conversation →
    fill the compose box → Send → the sent text is on the page."""
    impl = corpus_recipe("threads_dm_send")
    impl["session_file"] = _marker(tmp_path, "threads")
    result = verify_webnav_skill(_skill("Threads DM send", impl))
    assert result["ok"] is True, result["evidence"]
    assert result["evidence"].startswith("SCRIPTED replay")
    assert "plan complete" in result["evidence"]
    assert "all verified" in result["evidence"]


def test_scripted_threads_dm_read_end_to_end(tmp_path):
    impl = corpus_recipe("threads_dm_read")
    impl["session_file"] = _marker(tmp_path, "threads")
    result = verify_webnav_skill(_skill("Threads DM read", impl))
    assert result["ok"] is True, result["evidence"]


def test_scripted_jiji_publish_end_to_end(tmp_path):
    """Sell → post-ad form → Title/Price/Description → Publish →
    the ad is live."""
    impl = corpus_recipe("jiji_publish_listing")
    impl["session_file"] = _marker(tmp_path, "jiji")
    result = verify_webnav_skill(_skill("Jiji publish", impl))
    assert result["ok"] is True, result["evidence"]
    assert "all verified" in result["evidence"]


def test_scripted_konga_publish_end_to_end(tmp_path):
    """Sell on Konga → Products → Add Product → form → Save →
    submitted for review."""
    impl = corpus_recipe("konga_publish_listing")
    impl["session_file"] = _marker(tmp_path, "konga")
    result = verify_webnav_skill(_skill("Konga publish", impl))
    assert result["ok"] is True, result["evidence"]
    assert "all verified" in result["evidence"]


def test_selector_fallbacks_prove_alternatives():
    """The compose box is named ``Write something`` — the primary
    ``Message`` and the doc's other compose names all miss, so
    this passes ONLY because the decider tries alternatives."""
    impl = corpus_recipe("selector_fallbacks")
    result = verify_webnav_skill(_skill("Selector fallbacks", impl))
    assert result["ok"] is True, result["evidence"]


def test_selector_fallbacks_without_alternatives_fails():
    """The control: the same recipe with the alternatives
    stripped must fail — otherwise the mechanism proves nothing."""
    impl = corpus_recipe("selector_fallbacks")
    for step in impl["recipe"]["steps"]:
        step["alternatives"] = []
    result = verify_webnav_skill(
        _skill("Selector fallbacks, no alternatives", impl))
    assert result["ok"] is False, result["evidence"]
    assert "Write something" in result["evidence"] or \
        "no textbox" in result["evidence"]


def test_press_submits_when_there_is_no_send_button():
    """The ``press`` step kind: Enter on the compose box submits
    when the page has no Send button (the doc's Threads fallback)."""
    from nomorals.browser.recipes import RecipeStep

    recipe = Recipe(
        name="press_submit", site="example.test",
        goal="Submit with Enter when there is no Send button",
        steps=[
            RecipeStep(kind="goto", target="https://example.test/form"),
            RecipeStep(kind="fill", label="Message",
                       payload={"role": "textbox",
                                "value": "{{message}}"}),
            RecipeStep(kind="press", label="submit with Enter",
                       payload={"key": "Enter"}),
            RecipeStep(kind="assert", label="submitted",
                       assertion={"text_contains": "Form submitted"}),
        ])
    recipe.slots = {"message": {"label": "Message", "kind": "fill"}}
    pages = [{
        "url": "https://example.test/form", "title": "Form",
        "on_press_enter": {"add_nodes": [
            {"role": "paragraph", "name": "Form submitted",
             "ref": "e9"}]},
        "nodes": [
            {"role": "textbox", "name": "Message", "ref": "e1"},
        ]}]
    impl = {"kind": "webnav_recipe", "recipe": recipe.to_dict(),
            "mode": "scripted", "site": "example.test",
            "slots": {"message": "press proof"}, "pages": pages}
    result = verify_webnav_skill(_skill("Press submit", impl))
    assert result["ok"] is True, result["evidence"]


# ── 4. the gates refuse honestly ────────────────────────────────────

def test_login_gate_refuses_without_session():
    """A login-gated recipe with no session marker refuses —
    never a fake login, never a claimed proof."""
    impl = corpus_recipe("threads_dm_send")
    result = verify_webnav_skill(_skill("Threads DM send", impl))
    assert result["ok"] is False
    assert "login-gated" in result["evidence"]
    assert "no signed-in session" in result["evidence"]


def test_session_gate_passes_with_marker_then_replays(tmp_path):
    """Session reuse: the gate and the replay are exercised
    together — marker present, the inbox read runs."""
    impl = corpus_recipe("session_reuse")
    impl["session_file"] = _marker(tmp_path, "threads")
    result = verify_webnav_skill(_skill("Session reuse", impl))
    assert result["ok"] is True, result["evidence"]


def test_session_file_for_reads_env_then_state_file(monkeypatch,
                                                    tmp_path):
    """The gate's lookup order: explicit override, per-site env,
    then the fallback state file."""
    home = tmp_path / "home"
    state_dir = home / "browser-fallback"
    state_dir.mkdir(parents=True)
    (state_dir / "threads-session.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("NM_HOME", str(home))
    assert session_file_for("threads") is not None
    assert session_file_for("jiji") is None
    marker = tmp_path / "env-threads.json"
    marker.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("NM_BROWSER_THREADS_STATE", str(marker))
    assert session_file_for("threads") == str(marker)


def test_unresolved_slot_is_a_named_refusal():
    """A recipe whose slot has no value fails fast, named — a
    replay never types a literal the first run stored."""
    impl = corpus_recipe("selector_fallbacks")
    impl["slots"] = {}
    result = verify_webnav_skill(_skill("Selector fallbacks", impl))
    assert result["ok"] is False
    assert "slot" in result["evidence"] and "message" in result["evidence"]


def test_empty_recipe_is_refused():
    result = verify_webnav_skill(_skill("Empty", {
        "kind": "webnav_recipe", "recipe": {"name": "empty"},
        "mode": "scripted"}))
    assert result["ok"] is False
    assert "empty" in result["evidence"]


# ── 5. the live leg, cell-blocked and live ──────────────────────────

def test_live_run_dying_on_the_cell_network_is_cell_blocked(
        monkeypatch):
    """A live run that dies on the cell's network (egress 403 /
    tunnel failure) is rejected as cell-blocked — not as a bad
    recipe — and the evidence says to re-run on the user's box."""
    def _dead_driver(_impl):
        raise RuntimeError(
            "Page.goto: net::ERR_TUNNEL_CONNECTION_FAILED at "
            "https://www.konga.com/")
    import nomorals.browser.learn as learn_mod
    monkeypatch.setattr(learn_mod, "_live_driver", _dead_driver)
    impl = corpus_recipe("konga_home_sell_entry")
    result = verify_webnav_skill(_skill("Konga home", impl))
    assert result["ok"] is False
    assert "unreachable from this cell" in result["evidence"]
    assert "user's box" in result["evidence"]


@live_only
def test_live_threads_home():
    impl = corpus_recipe("threads_home")
    result = verify_webnav_skill(_skill("Threads home", impl))
    assert result["ok"] is True, result["evidence"]
    assert result["evidence"].startswith("LIVE replay")


@live_only
def test_live_threads_inbox_redirect():
    impl = corpus_recipe("threads_inbox_redirect")
    result = verify_webnav_skill(_skill("Threads inbox redirect", impl))
    assert result["ok"] is True, result["evidence"]
    assert "/login" in result["evidence"]


# ── 6. the learner pass over the corpus ─────────────────────────────

_CORPUS_TEXTS = {
    "Threads DM send": (
        "# How to DM on Threads\n\n"
        "1. Open Threads and sign in.\n"
        "2. Look for the Messages label or inbox icon.\n"
        "3. Open the inbox and choose the control for starting a "
        "new message.\n"
        "4. Search for the person's Threads username and select "
        "the intended account.\n"
        "5. Write the message and send it.\n"),
    "Jiji publish": (
        "# How to Sell on Jiji\n\n"
        "1. Log into your Jiji account.\n"
        "2. Click on the Sell button.\n"
        "3. Fill in the title, description, category, location, "
        "and price.\n"
        "4. Click on the Post Ad button to publish your listing.\n"),
    "Konga publish": (
        "# How to List Your Products on Konga\n\n"
        "1. Log in to Konga Seller HQ.\n"
        "2. Click on Products, then Add Product.\n"
        "3. Enter your product title and select category.\n"
        "4. Set the price and save the product for review.\n"),
    "Selector resilience": (
        "# Playwright Locators Best Practices\n\n"
        "Prioritise role locators: getByRole first, always. "
        "Alternative accessible names fall back when a site "
        "renames a control across rollouts. CSS selectors are "
        "the last resort.\n"),
    "Session reuse": (
        "# Reusing Signed In State\n\n"
        "Sign in once and save the storage state. Later contexts "
        "load the saved state and start already signed in.\n"),
}


def _corpus_researcher(area, *, max_sources=0):
    srcs = []
    for title, text in _CORPUS_TEXTS.items():
        if title.lower().split()[0] in area.lower() or \
                area.lower() in title.lower():
            srcs.append(Source(
                url=f"https://example.test/{title.lower().replace(' ', '-')}",
                title=title, text=text, snippet=text[:200]))
    if not srcs:
        srcs = [Source(url="https://example.test/all",
                       title="All techniques",
                       text="\n\n".join(
                           f"# {t}\n\n{x}" for t, x in
                           _CORPUS_TEXTS.items()),
                       snippet="all")]
    return srcs


def test_learner_pass_learns_scripted_recipes(tmp_path, monkeypatch):
    """The full pipeline over the transcribed corpus: research →
    extract → implement → verify (scripted) → record. Session
    markers stand in for the owner's sign-in, as in the proof
    run."""
    for site in ("threads", "jiji", "konga"):
        monkeypatch.setenv(f"NM_BROWSER_{site.upper()}_STATE",
                           _marker(tmp_path, site))
    db = _db(tmp_path)
    learner = UniversalLearner(db, researcher=_corpus_researcher)
    report = learner.learn("Threads DM send", module="webnav")
    assert report["researched"] >= 1
    assert report["extracted"] >= 1
    assert report["learned"] >= 1, report
    assert report["rejected"] == 0, report
    assert "How to DM on Threads" in report["skills"]
    stored = LearnedRegistry(db).get_skill(
        "webnav", "How to DM on Threads")
    assert stored is not None
    assert stored["status"] == "learned"
    assert "SCRIPTED replay" in stored["verification"]["evidence"]


def test_tick_picks_webnav_interests(tmp_path, monkeypatch):
    """The hourly tick sees webnav's interests and learns one."""
    for site in ("threads", "jiji", "konga"):
        monkeypatch.setenv(f"NM_BROWSER_{site.upper()}_STATE",
                           _marker(tmp_path, site))
    db = _db(tmp_path)
    register_webnav(db=db)
    report = run_learning_tick(db, researcher=_corpus_researcher)
    assert report["module"] == "webnav", report
    assert report["area"] in WEBNAV_INTERESTS, report
    assert report["learned"] >= 1, report


def test_learner_pass_refuses_unmapped_technique(tmp_path):
    """A technique the hook cannot map is recorded rejected, not
    learned — the registry never claims it."""
    def _researcher(area, *, max_sources=0):
        return [Source(url="https://example.test/x",
                       title="Basket weaving",
                       text="# Underwater basket weaving\n\n"
                            "Weave baskets underwater.\n",
                       snippet="weave")]
    learner = UniversalLearner(_db(tmp_path), researcher=_researcher)
    report = learner.learn("basket weaving", module="webnav")
    assert report["learned"] == 0
    assert report["rejected"] == 1
    assert "no runnable webnav recipe" in \
        report["refused"][0]["reason"]


# ── 7. publish + freshness ──────────────────────────────────────────

def test_learned_recipe_publishes_to_durable_store(tmp_path):
    """A learned recipe joins the browser path: it lands in
    ``browser_recipes`` and the drive-time lookup finds it."""
    db = _db(tmp_path)
    impl = corpus_recipe("threads_dm_send")
    name = publish_recipe(db, impl)
    assert name == "threads_dm_send"
    store = DurableRecipeStore(db)
    stored = store.get("threads_dm_send")
    assert stored is not None
    assert stored.site == "threads.com"
    found = store.find_for(
        url="https://www.threads.com/inbox",
        labels=["Messages", "Test conversation", "Send"],
        goal="Send a Threads direct message from the web inbox")
    assert found is not None
    assert found.name == "threads_dm_send"


def test_freshness_window_is_unlimited_by_default():
    """No caps: a learned recipe never goes stale by age unless
    the owner sets NM_LEARN_WEBNAV_FRESH_DAYS."""
    assert fresh_days() == 0
    skill = {"verification": {"verified_at": 1000.0}}
    assert stale_by_age(skill) is False
    assert stale_by_age(skill, fresh=1) is True
    assert stale_by_age(skill, fresh=0) is False
    assert stale_by_age({}) is False
