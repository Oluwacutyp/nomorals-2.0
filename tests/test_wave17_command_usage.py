"""Wave 17 — command usage UX: no prose-derived buttons, ever.

Owner live report: bare ``/search`` answered "/search needs 1
argument(s) — /help search shows the usage" with auto-generated
truncated nonsense buttons ("Search Needs 1 Argument(s)", "Help
Search Shows The Usa…") — the button layer mined the error
sentence for "/command …" spans and title-cased the prose.

The contract pinned here, over the WHOLE catalog:

* every arity failure (missing / too many) renders the declared
  usage + example and, for missing args, a capture prompt whose
  pending-input seam completes the command from the next message;
* unknown kinds and invalid choices share the same structured
  path (``usage_error_for`` / ``unknown_command_error``);
* buttons on a usage error come ONLY from declared actions
  (bare-runnable usage verbs, declared choices, /help, catalog
  navigation, Home) — on every derivation layer (content,
  personal, shared, adaptive) — never from error prose, never
  truncated, and every payload itself satisfies arity (a tap
  never lands on another usage error);
* public/personal scope is preserved: a personal command's
  usage/example/actions never render for a public audience.
"""

from __future__ import annotations

from nomorals.social.chat.adaptive_buttons import adaptive_buttons_for
from nomorals.social.chat.content_buttons import content_buttons_for
from nomorals.social.chat.control import (
    COMMAND_DETAILS,
    CONTROL_COMMANDS,
    PendingInputStore,
    callback_may_run,
    command_scope,
    declared_bare_verbs,
    parse_control,
    unknown_command_error,
    usage_error_for,
    usage_error_from_text,
)
from nomorals.social.chat.tgbot_buttons import (
    buttons_for_text,
    personal_buttons_for,
)

_NONSES = ("Needs", "Argument(s)", "Shows The", "Takes At Most",
           "argument(s)")


def _flat(kb):
    return [(label, data) for row in (kb or []) for label, data in row]


def _declared_payloads(kind):
    """Every payload a usage error for *kind* may legitimately
    carry: its declared bare verbs, its help page, catalog
    navigation, Home. Anything else is prose-derived."""
    allowed = {f"{kind} {verb}" for verb in declared_bare_verbs(kind)}
    allowed |= {f"help {kind}", "help", "list", "menu"}
    return allowed


def _assert_declared_only(kind, kb, *, public_only=False):
    allowed = _declared_payloads(kind)
    for label, data in _flat(kb):
        assert data in allowed, (kind, label, data)
        assert len(label) <= 40, (kind, label)
        assert len(data.encode("utf-8")) <= 47, (kind, data)
        for nonsense in _NONSES:
            assert nonsense not in label, (kind, label)
        # A tap must never land on another usage error.
        parsed = parse_control("/" + data)
        assert parsed is not None and parsed.kind != "error", \
            (kind, data, parsed)
        if public_only:
            assert callback_may_run(data, is_owner=False), \
                (kind, data)


def _assert_all_layers(kind, text):
    _assert_declared_only(
        kind, content_buttons_for(text, f"/{kind}"))
    _assert_declared_only(
        kind, content_buttons_for(text, f"/{kind}",
                                  public_only=True),
        public_only=True)
    _assert_declared_only(
        kind, personal_buttons_for(text, f"/{kind}"))
    _assert_declared_only(
        kind, buttons_for_text(text), public_only=True)
    _assert_declared_only(
        kind, adaptive_buttons_for(text=text,
                                   origin_command=f"/{kind}"))


def test_search_no_arg_usage_example_prompt_declared_buttons():
    cmd = parse_control("/search")
    assert cmd.kind == "error"
    error = cmd.usage_error
    assert error is not None and error.reason == "missing_args"
    assert "needs 1 argument(s)" in cmd.arg  # historical head
    assert f"Usage: {COMMAND_DETAILS['search']['usage']}" in cmd.arg
    assert f"Example: {COMMAND_DETAILS['search']['example']}" \
        in cmd.arg
    assert "What should I search for?" in cmd.arg
    # Capture seam: the next plain message completes the command.
    assert error.pending is not None
    assert error.pending.complete("backup tips") == \
        "/search backup tips"
    assert error.pending.complete("/status") is None  # cancel
    assert error.pending.complete("   ") is None
    # Declared search buttons only — status verb + help, no retry
    # of the bare invocation, no example-as-button.
    datas = [d for _l, d in _flat(error.buttons(public_only=True))]
    assert datas == ["search status", "help search"]
    _assert_all_layers("search", cmd.arg)


def test_old_prose_error_form_never_becomes_buttons():
    # The exact pre-wave-17 sentence from the live report.
    old = ("/search needs 1 argument(s) — /help search shows "
           "the usage")
    for kb in (content_buttons_for(old, "search", public_only=True),
               content_buttons_for(old, "search"),
               personal_buttons_for(old, "/search"),
               buttons_for_text(old),
               adaptive_buttons_for(text=old,
                                    origin_command="/search")):
        _assert_declared_only("search", kb)
        labels = [label for label, _d in _flat(kb)]
        assert not any("Needs" in label or "Usa" in label
                       for label in labels)


def test_catalog_matrix_missing_args():
    checked = 0
    for kind, (min_args, _max) in sorted(CONTROL_COMMANDS.items()):
        if min_args < 1:
            continue
        checked += 1
        cmd = parse_control(f"/{kind}")
        assert cmd.kind == "error", kind
        error = cmd.usage_error
        assert error is not None and error.reason == "missing_args", \
            kind
        details = COMMAND_DETAILS[kind]
        assert f"Usage: {details['usage']}" in cmd.arg, kind
        assert f"Example: {details['example']}" in cmd.arg, kind
        assert error.prompt and error.prompt in cmd.arg, kind
        assert error.pending is not None, kind
        completed = error.pending.complete("x y z")
        assert completed == f"/{kind} x y z", kind
        _assert_declared_only(kind, error.buttons())
        _assert_declared_only(kind, error.buttons(public_only=True),
                              public_only=True)
        _assert_all_layers(kind, cmd.arg)
        # Scope: personal usage never renders publicly.
        if command_scope(kind) == "personal":
            assert error.render(public_only=True) == \
                "that one's just for the owner.", kind
            public_datas = [d for _l, d in
                            _flat(error.buttons(public_only=True))]
            assert set(public_datas) <= {"help", "list"}, kind
    assert checked > 50  # the matrix really covers the catalog


def test_catalog_matrix_too_many_args():
    checked = 0
    for kind, (_min, max_args) in sorted(CONTROL_COMMANDS.items()):
        if max_args is None:
            continue
        checked += 1
        tail = " ".join(["x"] * (max_args + 1))
        cmd = parse_control(f"/{kind} {tail}")
        assert cmd.kind == "error", kind
        error = cmd.usage_error
        assert error is not None \
            and error.reason == "too_many_args", kind
        assert f"takes at most {max_args} argument(s)" in cmd.arg, \
            kind
        details = COMMAND_DETAILS[kind]
        assert f"Usage: {details['usage']}" in cmd.arg, kind
        assert f"Example: {details['example']}" in cmd.arg, kind
        # No capture: they gave too much, not too little — the
        # prompt asks for a resend, it does not arm a completion.
        assert error.pending is None, kind
        _assert_declared_only(kind, error.buttons())
        _assert_declared_only(kind, error.buttons(public_only=True),
                              public_only=True)
        _assert_all_layers(kind, cmd.arg)
    assert checked > 100


def test_unknown_command_declared_suggestions_only():
    # Unknown slashes stay conversation at parse time ("/shrug"
    # is chat); a surface that knows it was a command attempt
    # uses the structured builder.
    assert parse_control("/serach") is None
    error = unknown_command_error("serach")
    assert error.reason == "unknown_command"
    assert "search" in error.suggestions
    assert "I don't know /serach." in error.render()
    for _label, data in _flat(error.buttons()):
        # Suggestion buttons open help pages — never run a guessed
        # command (which might itself fail arity).
        assert data == "help" or data == "list" \
            or data.startswith("help "), data
    public = unknown_command_error("serach", public_only=True)
    assert all(command_scope(s) == "public"
               for s in public.suggestions)
    kb = content_buttons_for(error.render(), "")
    allowed = {f"help {s}" for s in error.suggestions} \
        | {"help", "list", "menu"}
    for label, data in _flat(kb):
        assert data in allowed, (label, data)
        assert len(label) <= 40
    # The recogniser rebuilds it from the rendered text.
    rebuilt = usage_error_from_text(error.render())
    assert rebuilt is not None
    assert rebuilt.reason == "unknown_command"


def test_invalid_choice_declared_choice_buttons_and_capture():
    error = usage_error_for(
        "mode", "invalid_choice", tail="banana",
        choices=["off", "suggest", "auto"])
    text = error.render()
    assert "/mode doesn't take 'banana'." in text
    assert "off | suggest | auto" in text
    assert f"Usage: {COMMAND_DETAILS['mode']['usage']}" in text
    assert f"Example: {COMMAND_DETAILS['mode']['example']}" in text
    datas = [d for _l, d in _flat(error.buttons())]
    assert datas == ["mode off", "mode suggest", "mode auto",
                     "help mode"]
    assert error.pending is not None
    assert error.pending.complete("auto") == "/mode auto"
    # mode is personal: public audience gets neither choices nor
    # usage, only catalog navigation.
    assert error.render(public_only=True) == \
        "that one's just for the owner."
    public_datas = [d for _l, d in
                    _flat(error.buttons(public_only=True))]
    assert set(public_datas) <= {"help", "list"}
    # Every layer derives declared actions from the render.
    for kb in (content_buttons_for(text, "/mode"),
               personal_buttons_for(text, "/mode"),
               adaptive_buttons_for(text=text,
                                    origin_command="/mode")):
        for _label, data in _flat(kb):
            assert data in {"mode off", "mode suggest", "mode auto",
                            "help mode", "menu"}, data
    _assert_declared_only("mode", buttons_for_text(text),
                          public_only=True)


def test_plain_prose_mentions_must_match_declared_shape():
    # A sentence that happens to contain a command name is not a
    # button; trimming it to fit would still be prose-derived.
    kb = content_buttons_for("see /status errors 2 please", "")
    assert "status errors 2 please" not in \
        [d for _l, d in _flat(kb)]
    kb = content_buttons_for("run /search backup tips now", "")
    assert not any(d.startswith("search backup")
                   for _l, d in _flat(kb))
    # Declared-shape plain mentions still ride.
    kb = content_buttons_for("try /game list to see what's on", "")
    assert "game list" in [d for _l, d in _flat(kb)]
    kb = content_buttons_for("check this first: /search status", "")
    assert "search status" in [d for _l, d in _flat(kb)]
    # Authored code-span commands are declarations, taken exact.
    kb = content_buttons_for(
        "Draft 3 is ready.\nPost it — `/drafts post 3`", "/drafts")
    assert "drafts post 3" in [d for _l, d in _flat(kb)]
    # An authored invocation that would fail arity is no action.
    kb = content_buttons_for("just type `/search`", "")
    assert "search" not in [d for _l, d in _flat(kb)]


def test_help_page_example_is_not_a_truncated_button():
    from nomorals.social.chat.control import detailed_help

    kb = content_buttons_for(detailed_help("search"), "help search")
    for label, data in _flat(kb):
        assert len(label) <= 40, label
        assert not label.endswith("Back"), label
        assert data != "search all what did we decide about backups"


def test_pending_input_store_seam():
    store = PendingInputStore(ttl_s=60, max_entries=2)
    error = parse_control("/search").usage_error
    key = ("telegram:123", "user-1")
    store.put(key, error.pending, now=1000.0)
    # Only the person who was asked can answer.
    assert store.take(("telegram:123", "user-2"),
                      "backup tips", now=1001.0) is None
    assert store.take(key, "backup tips", now=1001.0) == \
        "/search backup tips"
    # One-shot.
    assert store.take(key, "again", now=1002.0) is None
    # A slash command cancels instead of completing.
    store.put(key, error.pending, now=1000.0)
    assert store.take(key, "/status", now=1001.0) is None
    assert store.peek(key, now=1001.0) is None
    # Expiry: a stale prompt never fires as a surprise command.
    store.put(key, error.pending, now=1000.0)
    assert store.take(key, "backup tips", now=2000.0) is None
    # Partial invocations keep their given args in the prefix.
    predict = parse_control("/predict 50")
    if predict.kind == "error":
        assert predict.usage_error.pending.complete("over 60") == \
            "/predict 50 over 60"
