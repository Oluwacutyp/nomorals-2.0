"""RuntimeLiveMixin: PartnerRuntime command group (live)."""

from __future__ import annotations

from .failures import record_failure


class RuntimeLiveMixin:
    """RuntimeLiveMixin for :class:`PartnerRuntime`."""

    def _offline_feature_refusal(self, matrix_feature: str):
        """Fallback when the composed runtime's offline host is absent.

        PartnerRuntime overrides this with the real matrix consult;
        a bare mixin (tests, partial compositions) has observed no
        transport state, so nothing is refused — and handlers that
        call it must not crash on the missing method.
        """
        host = getattr(self, "_offline_host", None)
        if host is None:
            return None
        status = host.feature_status(matrix_feature)
        if not status["offline"] or status["allowed"]:
            return None
        note = status.get("note") or "needs the network."
        return f"offline — {matrix_feature} is unavailable: {note}"


    # ── weather awareness + USA situations + timezones ───────────────────
    def _control_weather(self, tail: str) -> str:
        """/weather [place] | now|forecast [days]|hourly [hours]|alerts|
        places <name>|compare <a> vs <b>|usa|status|tz — keyless live
        weather; add the plain word metric or imperial anywhere at
        the end to pick units."""
        from ..weather import (Weather, format_weather_query, owner_tz,
                               tz_note, weather_query)

        sub = (tail or "").strip()
        units = "imperial"
        words = sub.split()
        if words and words[-1].lower() in ("metric", "imperial",
                                           "celsius", "fahrenheit"):
            units = ("metric" if words[-1].lower()
                     in ("metric", "celsius") else "imperial")
            sub = " ".join(words[:-1]).strip()
        if not sub:
            return Weather().now(units=units)["text"]
        verb, _, rest = sub.partition(" ")
        verb, rest = verb.lower(), rest.strip()
        if verb == "tz":
            return tz_note(owner_tz())
        if verb in ("usa", "status", "sources"):
            return format_weather_query(weather_query(verb, units=units))
        if verb == "places":
            if not rest:
                return "usage: /weather places <name>"
            return format_weather_query(
                weather_query("places", place=rest, units=units))
        if verb == "compare":
            names = [p.strip() for p in rest.replace(" vs ", ",")
                     .split(",") if p.strip()]
            if len(names) < 2:
                return "usage: /weather compare <place> vs <place>"
            return format_weather_query(weather_query(
                "compare", places=names, units=units))
        if verb in ("now", "forecast", "hourly", "alerts"):
            # Optional leading number: forecast 5 Lagos / hourly 12 Lagos
            number, place = None, rest
            head, _, tail_words = rest.partition(" ")
            if head.isdigit():
                number, place = int(head), tail_words.strip()
            if verb == "forecast":
                return format_weather_query(weather_query(
                    "forecast", place=place or "New York",
                    days=number or 3, units=units))
            if verb == "hourly":
                return format_weather_query(weather_query(
                    "hourly", place=place or "New York",
                    hours=number or 24, units=units))
            return format_weather_query(weather_query(
                verb, place=place or "New York", units=units))
        return format_weather_query(
            weather_query("now", place=sub, units=units))

    # ── places: food / hotels / places search ─────────────────────────
    def _control_places(self, tail: str, kind: str = "places") -> str:
        """/places [status|home] | /places <category> [query]
        [in <near>] | /places <query> [in <near>] | /food … |
        /hotels … — search only over the places composition
        (identical answers to the HTTP/brain/CLI doors).

        Owner-only by scope (not in PUBLIC_COMMANDS, like
        /weather): the live search spends the owner's
        federation policy, so a stranger never reaches it.
        Booking-shaped verbs surface the composition's
        ``spend_gate`` refusal; policy-off surfaces
        ``not_configured`` naming the env; garbage flags refuse
        by name here, range refusal stays composition
        ``bad_input``. No silent default city: a category with
        no query and no near refuses in the composition.
        """
        from ...tools.places import format_places_query, places_query

        categories = {
            "food": "food", "restaurant": "food",
            "restaurants": "food", "cafe": "cafe",
            "cafes": "cafe", "hotel": "hotel",
            "hotels": "hotel", "stay": "hotel",
            "stays": "hotel", "lodging": "hotel",
            "grocery": "grocery", "groceries": "grocery",
            "supermarket": "grocery", "pharmacy": "pharmacy",
            "place": "place", "poi": "place",
        }
        usage = ("usage: /places [status|home] | /places "
                 "food|cafe|hotel|grocery|pharmacy|place "
                 "[query] [in <near>] [--limit N] "
                 "[--offset N] | /food [query] [in <near>] | "
                 "/hotels [query] [in <near>]")
        words = (tail or "").strip().split()
        limit, offset = 10, 0
        rest: list[str] = []
        i = 0
        while i < len(words):
            word = words[i]
            if word in ("--limit", "--offset"):
                if i + 1 >= len(words) \
                        or not words[i + 1].isdigit():
                    return (f"places: {word} needs a whole "
                            f"number\n{usage}")
                if word == "--limit":
                    limit = int(words[i + 1])
                else:
                    offset = int(words[i + 1])
                i += 2
            elif word.startswith("--"):
                return f"places: unknown flag {word!r}\n{usage}"
            else:
                rest.append(word)
                i += 1
        text = " ".join(rest).strip()
        verb, _, after = text.partition(" ")
        verb, after = verb.lower(), after.strip()

        if kind in ("food", "hotels"):
            action = "food" if kind == "food" else "hotel"
            body = text
        elif not text or verb in ("status", "home"):
            if after:
                return (f"places: {verb} takes no arguments\n"
                        f"{usage}")
            return format_places_query(
                places_query(verb or "status"))
        elif verb in ("book", "booking", "reserve",
                      "reservation", "order", "checkout",
                      "pay"):
            return format_places_query(places_query(verb))
        elif verb == "search":
            action, body = "search", after
        elif verb in categories:
            action, body = categories[verb], after
        else:
            # Free-text search: /places Eko Hotel in Lagos
            action, body = "search", text

        query, near = body, ""
        for sep in (" in ", " near "):
            head, found, tail_text = body.rpartition(sep)
            if found and head.strip() and tail_text.strip():
                query, near = head.strip(), tail_text.strip()
                break
        if action in ("food", "hotel") and query and not near \
                and kind in ("food", "hotels"):
            # /food Lekki / /hotels Lagos: the bare tail is the
            # place to search in, not a dish/hotel name — unless
            # the caller spelled "in", handled above. A named
            # search keeps its query: /food suya in Lekki.
            query, near = "", query
        return format_places_query(places_query(
            action, query=query, near=near,
            limit=limit, offset=offset))

    # ── personal health / finance: read-only chat doors ─────────────
    def _control_personal(self, tail: str,
                          kind: str = "personal_health") -> str:
        """/personal_health [status|summary|timeline|readiness|
        week|patterns|costs|gate|burnout|failures|caps|help
        [--days N] [--limit N]|search|ask|prep <words>] and
        /personal_finance [status|summary [--period P]
        [--category C]|budgets|goals|alerts|mandates|
        recurring|upcoming|subscriptions|insights [--days N]|
        search <words> [--limit N]|mandate <id>] — read-only
        doors over the personal_query composition (identical
        answers to the HTTP/brain/CLI doors by construction).

        Owner-only by scope (not in PUBLIC_COMMANDS) plus the
        dispatch operator check, like /health: personal data
        private-lanes out of groups and strangers never reach
        it.  The owner's write doors are unchanged and
        separate — /health log/meal/exercise/route/visited,
        /spend + /budget logging, /finance market prices —
        while write/spend verbs typed HERE surface the
        composition's write_gate/spend_gate by name before any
        store is touched.  path/exercise are never suppliable
        on this door; health is tracking/coaching only, never
        diagnosis; personal finance is the ledger, distinct
        from market prices and bank linking.  Strict tail:
        unknown verbs/flags, duplicate flags, garbage numbers
        and extra words refuse by name; range refusal stays
        composition bad_input.  Never raises.
        """
        import json as _json
        import re as _re

        health = kind == "personal_health"
        door = "/personal_health" if health else "/personal_finance"
        reads = (
            ("status", "caps", "timeline", "summary", "search",
             "ask", "readiness", "week", "patterns", "costs",
             "prep", "gate", "burnout", "failures", "help")
            if health else
            ("status", "summary", "budgets", "search",
             "recurring", "upcoming", "subscriptions",
             "insights", "goals", "alerts", "mandates",
             "mandate"))
        writes = (
            ("log", "visited", "exercise", "meal", "form",
             "gait", "proof", "route", "family", "department",
             "metrics", "learning", "qa")
            if health else
            ("log", "set", "import", "send", "confirm_send",
             "cancel", "add", "remove", "done", "snooze",
             "sync_alerts", "sync_bills", "check", "issue",
             "revoke", "revoke-all", "trade", "unlock", "open",
             "close", "digest", "balances"))
        usage = (
            "usage: /personal_health [status] | summary|timeline|"
            "readiness|week|patterns|costs|gate|burnout|failures|"
            "caps|help [--days N] [--limit N] | search|ask|prep "
            "<words> (read-only; logging is /health)"
            if health else
            "usage: /personal_finance [status] | summary "
            "[--period P] [--category C] | budgets|goals|alerts|"
            "mandates | recurring|upcoming|subscriptions|insights "
            "[--days N] | search <words> [--limit N] | mandate "
            "<id> (read-only ledger; market is /finance)")

        def _render(payload) -> str:
            if not isinstance(payload, dict):
                return f"{door}: no result"
            if not payload.get("ok"):
                kind_name = payload.get("error_kind") or "failed"
                detail = (payload.get("error")
                          or payload.get("text") or "failed")
                return f"{kind_name}: {detail}"
            text = payload.get("text")
            source = payload.get("source")
            if isinstance(text, str) and text:
                return (f"{source}\n{text}" if source else text)
            return _json.dumps(payload, indent=2, default=str)

        words_in = (tail or "").strip().split()
        verb = words_in[0].lower() if words_in else "status"
        rest = words_in[1:] if words_in else []
        if verb not in reads + writes:
            return (f"usage: unknown {door} verb {verb!r} — "
                    + " | ".join(reads) + f"\n{usage}")
        if verb in writes:
            # Route INTO the composition so its write_gate /
            # spend_gate refusal surfaces identically, before
            # any store is touched.  Words ride as text only
            # (health) — path/exercise are never suppliable
            # here, whatever words follow the verb.
            try:
                from ...tools.personal_query import (
                    health_query, personal_finance_query)
                if health:
                    text = " ".join(rest)
                    return _render(health_query(
                        verb, **({"text": text} if text else {})))
                return _render(personal_finance_query(verb))
            except Exception as exc:  # noqa: BLE001
                record_failure(
                    "runtime_live._control_personal", exc)
                return f"{door}: unavailable: {exc}"
        # Strict flag tail, per-verb applicable flags only.
        if health:
            allowed = {"--days": "days", "--limit": "limit"}
        elif verb == "summary":
            allowed = {"--period": "period",
                       "--category": "category"}
        elif verb in ("recurring", "upcoming", "subscriptions",
                      "insights"):
            allowed = {"--days": "days"}
        elif verb == "search":
            allowed = {"--limit": "limit"}
        else:
            allowed = {}
        words, kw, i = [], {}, 0
        while i < len(rest):
            tok = rest[i]
            if tok.startswith("--"):
                name = allowed.get(tok)
                if name is None:
                    return (f"usage: unknown flag {tok!r} for "
                            f"{door} {verb}\n{usage}")
                if name in kw:
                    return (f"usage: {tok} given twice\n{usage}")
                if i + 1 >= len(rest):
                    return f"usage: {tok} needs a value\n{usage}"
                value = rest[i + 1]
                if name in ("days", "limit"):
                    if not _re.match(r"^-?\d+$", value):
                        return (f"usage: {tok} must be an "
                                f"integer, got {value!r}\n{usage}")
                    value = int(value)
                kw[name] = value
                i += 2
            else:
                words.append(tok)
                i += 1
        if verb == "status":
            if words or kw:
                return (f"usage: {door} status takes no "
                        f"arguments\n{usage}")
        elif health and verb in ("search", "ask", "prep"):
            if verb != "prep" and not words:
                return f"usage: {door} {verb} <words>\n{usage}"
            if words:
                kw["text"] = " ".join(words)
        elif not health and verb == "search":
            if not words:
                return f"usage: {door} search <words>\n{usage}"
            kw["query"] = " ".join(words)
        elif not health and verb == "mandate":
            if len(words) != 1:
                return f"usage: {door} mandate <id>\n{usage}"
            kw["mandate_id"] = words[0]
        elif words:
            return (f"usage: {door} {verb} takes no extra "
                    f"words {words!r}\n{usage}")
        try:
            from ...tools.personal_query import (
                health_query, personal_finance_query)
            query = health_query if health else personal_finance_query
            return _render(query(verb, **kw))
        except Exception as exc:  # noqa: BLE001 - never traceback
            record_failure("runtime_live._control_personal", exc)
            return f"{door}: unavailable: {exc}"

    def _control_tz(self, tail: str) -> str:
        """/tz [YYYY-MM-DD HH:MM [from-zone] [to-zone]] — convert time zones."""
        from ..weather import convert_time, owner_tz, tz_note

        toks = (tail or "").strip().split()
        if not toks:
            return tz_note(owner_tz())
        # optional "YYYY-MM-DD HH:MM" glued at the front
        raw = " ".join(toks[:2]) if len(toks) > 1 and toks[1].count(":") else toks[0]
        rest = toks[2:] if len(toks) > 1 and toks[1].count(":") else toks[1:]
        from_zone = rest[0] if len(rest) > 0 else owner_tz()
        to_zone = rest[1] if len(rest) > 1 else owner_tz()
        res = convert_time(raw, from_zone, to_zone)
        return res.get("text") or f"couldn't parse that: {res.get('error','')}"

    # ── Devon Atlas ─────────────────────────────────────────────────────
    def _map_packs_dir(self):
        """Where Atlas packs live: ``NM_MAPS_PACKS_DIR``, else
        ``<home>/maps/packs`` (the M1 settings' own shape)."""
        from pathlib import Path

        from ...maps.settings import map_settings

        configured = map_settings().packs_dir
        if configured:
            return Path(configured).expanduser()
        settings = getattr(self.context, "settings", None)
        home = getattr(settings, "home_path", None)
        base = Path(home) if home else Path.home() / ".nomorals"
        return base / "maps" / "packs"

    def _map_receipt_store(self):
        from ...maps.receipts import MapReceiptStore

        settings = getattr(self.context, "settings", None)
        home = getattr(settings, "home_path", None)
        return MapReceiptStore(
            db=getattr(self.context, "db", None),
            home=str(home) if home else "")

    def _map_installed(self):
        """Installed packs as ``(dir, manifest|None, error)`` triples —
        a directory whose manifest will not load is carried as a
        named corrupt entry, never silently skipped."""
        from ...maps.manifest import PackError, load_manifest

        root = self._map_packs_dir()
        found = []
        if not root.is_dir():
            return found
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            try:
                found.append((entry, load_manifest(entry), ""))
            except PackError as exc:
                found.append((entry, None, str(exc)))
        return found

    def _control_map(self, tail: str, chat_key: str = "",
                     message=None) -> str:
        """/map packs | /map view <lat,lon> [zoom] | /map view <west,south,east,north> [zoom] | /map find <place name> | /map near <lat,lon> | /map route <place or lat,lon> to <place or lat,lon>

        Devon Atlas on chat: renders the owner's installed packs —
        Devon's own basemap data — into a photo, the attribution
        riding the caption (it is manifest data, a license fact).

        Gating: owner-only.  A render spends the owner's host on
        the owner's installed data, and every other Atlas surface
        is an owner surface; the platform distinguishes the owner
        here (:meth:`_is_operator`), and a message-less internal
        call runs as the owner, exactly as /decode's gate reads
        it.  There is no provider fallback behind this verb: when
        no installed pack covers the view, the reply names what is
        installed and what is missing — local-first is the Atlas
        doctrine (doc 21 S1), providers are owner-policy
        federation territory (M4/M5), never a silent substitute.

        /map find and /map near (M4) answer from the local
        gazetteer indexed from those same packs — the index builds
        itself on first use and rebuilds only when a pack's digest
        moves.  Federation (doc 21 S3) is owner policy
        (NM_MAPS_GEOCODE_FEDERATION) and off by default: an empty
        local answer is the final answer unless the owner turns
        federation on and a provider is wired.

        /map route (M5) routes over a road graph extracted from
        one installed vector pack's own tiles — endpoints resolve
        through the gazetteer (or raw coordinates), the answer is
        a text summary plus the route drawn gold on the pack's
        map as a photo, and a no-route is answered honestly with
        its reason (snap failure, disconnected graph, corridor
        bound) — unless routing federation is on, in which case
        the no-route falls to a live router (OSRM, then Valhalla;
        census C3) and the answer names its rung.  Routing
        federation is the same owner policy
        (NM_MAPS_ROUTING_FEDERATION), off by default.

        /map share (M6) runs the LiveLocationBroker over
        location/'s ConsentStore: the owner's command IS the
        opt-in grant (scope "live-share"), a session is a
        time-boxed share of the owner's own SUPPLIED location
        updates to one chat at a declared precision, the
        recipient gets one card naming the precision + TTL up
        front, and every supplied update is evaluated — and its
        decision recorded — by the broker.  A second owner
        policy (NM_MAPS_LIVE_SHARE) gates the whole surface,
        off by default: Atlas on is not share on.

        /map overlay (M7) is the owner's own layer over those
        packs: named marker/polyline/polygon documents stored
        as data (nomorals.maps.overlays), rendered through the
        same overlay seam routes draw through.  Polygons fill:
        the style document's overlay paint lays its translucent
        fill under the ring stroke and holes stay unfilled.
        A polygon whose geometry cannot be filled honestly
        (a self-intersecting ring, a hole outside its outer
        ring) degrades to its outline instead, and the show
        caption says so, never silently.  The verbs here are
        the chat-thin paths (one-marker add); the MapAgent +
        map tool carry the same store and renderer to the
        brain.

        /map mark (M9) saves where the owner is standing:
        /map mark <label> captures the location of that moment
        — the command message's own location meta when it
        carries one, else a durable pending mark arms (per
        platform+chat+sender, ten minutes) and his next
        location pin in that chat completes it through
        :meth:`_maybe_pending_mark_update`, which runs ahead of
        the broker hook on the same inbound seam.  Marks are
        his personal gazetteer: find resolves them first, view
        renders them, route accepts them as endpoints, and
        re-marking a label moves the mark.  Capture is armed
        intent only — a location share never creates a mark
        unarmed.

        /map fence (audit gap R1-45) is arrival / departure
        alerts over the location geofence organ: /map fence add
        circle|polygon saves a fence, /map fence list shows it
        with its live state, /map fence edit changes one field
        (re-baselining the live state when the shape moves),
        /map fence remind saves a fire-once
        reminder that speaks when the fence is entered or left.
        The add command IS the opt-in grant (scope "geofence",
        reminders "reminders") — the same shape as /map share.
        Every location the owner sends in chat is evaluated
        against his fences by :meth:`_maybe_fence_update`, which
        runs on the same inbound seam as the mark + share hooks;
        consent is re-checked at evaluation time, a stranger's
        location never touches his fences, and events go out
        through the notifier (never a reply in the room)."""
        from ...maps.settings import map_settings

        tail = (tail or "").strip()
        if not tail:
            return ("usage: /map packs  |  /map view <lat,lon> [zoom]  |  "
                    "/map view <west,south,east,north> [zoom]  |  "
                    "/map find <place name>  |  /map near <lat,lon>  |  "
                    "/map route <place or lat,lon> to <place or lat,lon>  |  "
                    "/map share <chat> <minutes> [exact|neighborhood|city]  |  "
                    "/map share stop [chat]  |  /map share status  |  "
                    "/map overlay list  |  /map overlay show <name>  |  "
                    "/map overlay add <name> <lat,lon> [label]  |  "
                    "/map overlay drop <name>  |  "
                    "/map mark <label>  |  /map marks  |  "
                    "/map unmark <label>  |  "
                    "/map fence add circle <lat,lon> <radius_m> <label>  |  "
                    "/map fence add polygon <lat,lon>;<lat,lon>;... <label>  |  "
                    "/map fence list  |  /map fence remove <id|label>  |  "
                    "/map fence remind <fence> <enter|exit> <message>  |  "
                    "/map fence reminders  |  /map fence unremind <id>  |  "
                    "/map fence rearm <id>  |  /map fence edit <fence> <field> <value>")
        is_owner = True if message is None else self._is_operator(message)
        if not is_owner:
            return ("owner-only: Atlas renders the owner's installed "
                    "map packs on the owner's host.")
        if not map_settings().enabled:
            return ("Devon Atlas is off on this host — set "
                    "NM_MAPS_ENABLED=1 to light the map surfaces "
                    "(packs live under NM_MAPS_PACKS_DIR, or "
                    "<home>/maps/packs).")
        verb, _, rest = tail.partition(" ")
        verb = verb.lower()
        if verb == "packs":
            return self._map_packs_text()
        if verb == "view":
            return self._map_view(rest.strip(), chat_key)
        if verb == "find":
            return self._map_find(rest.strip(), chat_key)
        if verb == "near":
            return self._map_near(rest.strip())
        if verb == "route":
            return self._map_route(rest.strip(), chat_key)
        if verb == "share":
            return self._map_share(rest.strip())
        if verb == "overlay":
            return self._map_overlay(rest.strip(), chat_key)
        if verb == "mark":
            return self._map_mark(rest.strip(), chat_key, message)
        if verb == "marks":
            return self._map_marks()
        if verb == "unmark":
            return self._map_unmark(rest.strip())
        if verb == "fence":
            return self._map_fence(rest.strip())
        return (f"unknown /map verb {verb!r} — /map packs | "
                "/map view <lat,lon> [zoom] | /map find <place name> | "
                "/map near <lat,lon> | "
                "/map route <place or lat,lon> to <place or lat,lon> | "
                "/map share <chat> <minutes> [precision] | "
                "/map share stop [chat] | /map share status | "
                "/map overlay list | /map overlay show <name> | "
                "/map overlay add <name> <lat,lon> [label] | "
                "/map overlay drop <name> | /map mark <label> | "
                "/map marks | /map unmark <label> | "
                "/map fence add circle <lat,lon> <radius_m> <label> | "
                "/map fence add polygon <lat,lon>;<lat,lon>;... <label> | "
                "/map fence list | /map fence remove <id|label> | "
                "/map fence remind <fence> <enter|exit> <message> | "
                "/map fence reminders | /map fence unremind <id> | "
                "/map fence rearm <id> | /map fence edit <fence> <field> <value>")

    def _fence_store(self):
        """The FenceStore over the location root — the same root
        the broker and ConsentStore use, so fences, consent and
        live shares agree on where state lives."""
        from pathlib import Path

        from ...location.fences import FenceStore
        from ...location.privacy import default_location_root

        settings = getattr(self.context, "settings", None)
        home = getattr(settings, "home_path", None)
        root = (Path(home) / "location") if home \
            else default_location_root()
        return FenceStore(root)

    def _map_fence(self, spec: str) -> str:
        """`/map fence ...` — geofence + reminder verbs (R1-45).

        add circle|polygon saves a fence (and IS the opt-in
        grant, scope "geofence", mirroring /map share); list
        shows fences with their live inside/outside state;
        edit changes one field (name / radius / center / points /
        locale) and re-baselines the live state when the shape
        moves; remove drops a fence and its reminders; remind saves a
        fire-once reminder (and grants scope "reminders");
        reminders lists them; unremind drops one; rearm makes a
        fired one fireable again. Bad geometry is refused with
        the reason named; resolve is by exact id, unique id
        prefix, or exact label."""
        import time as _time

        from ...location.fences import (
            SCOPE_GEOFENCE,
            SCOPE_REMINDERS,
            new_fence_id,
            new_reminder_id,
        )
        from ...location.geofence import circle_fence, polygon_fence
        from ...location.primitives import LatLon
        from ...location.privacy import ConsentStore
        from ...location.reminders import LocationReminder
        from ...maps.coords import validate_lat, validate_lon

        usage = ("usage: /map fence add circle <lat,lon> <radius_m> "
                 "<label>  |  /map fence add polygon "
                 "<lat,lon>;<lat,lon>;... <label>  |  /map fence list  |  "
                 "/map fence remove <id|label>  |  /map fence remind "
                 "<fence> <enter|exit> <message>  |  /map fence "
                 "reminders  |  /map fence unremind <id>  |  /map fence "
                 "rearm <id>  |  /map fence edit <fence> "
                 "<name|radius|center|points|locale> <value>")
        toks = (spec or "").split()
        if not toks:
            return usage
        sub = toks[0].lower()
        store = self._fence_store()
        if sub == "list":
            fences = store.fences()
            if not fences:
                return ("no fences yet — /map fence add circle "
                        "<lat,lon> <radius_m> <label> saves one.")
            _, states, _ = store.load_all()
            lines = [f"📍 {len(fences)} fence(s):"]
            for fence in fences:
                state = states.get(fence.id)
                where = ("inside" if state and state.inside else
                         "outside" if state and state.inside is False
                         else "unknown")
                if fence.kind == "circle":
                    shape = (f"circle, {fence.radius_m:g} m around "
                             f"{fence.center.lat:.4f},"
                             f"{fence.center.lon:.4f}")
                else:
                    shape = f"polygon, {len(fence.vertices)} vertices"
                lines.append(f"  • {fence.name} — {shape} · {where} "
                             f"(id {fence.id})")
            return "\n".join(lines)
        if sub == "add":
            if len(toks) < 2:
                return usage
            kind = toks[1].lower()
            if kind == "circle":
                if len(toks) < 4:
                    return ("usage: /map fence add circle <lat,lon> "
                            "<radius_m> <label>")
                try:
                    nums = [float(v) for v in toks[2].split(",")]
                except ValueError:
                    nums = []
                if len(nums) != 2:
                    return (f"couldn't parse coordinates {toks[2]!r} — "
                            "/map fence add circle <lat,lon> <radius_m> "
                            "<label>")
                lat, lon = nums
                try:
                    validate_lat(lat)
                    validate_lon(lon)
                except ValueError as exc:
                    return f"bad fence point: {exc}"
                try:
                    radius = float(toks[3])
                except ValueError:
                    return (f"radius must be a number, got {toks[3]!r} "
                            "— /map fence add circle <lat,lon> "
                            "<radius_m> <label>")
                if radius <= 0:
                    return (f"radius must be > 0, got {radius:g} — a "
                            "circle fence needs a positive radius in "
                            "metres.")
                label = " ".join(toks[4:]).strip()
                if not label:
                    return ("a fence needs a label — /map fence add "
                            "circle <lat,lon> <radius_m> <label>")
                try:
                    fence = circle_fence(new_fence_id(), label,
                                         LatLon(lat, lon), radius)
                except ValueError as exc:
                    return f"couldn't save fence {label!r}: {exc}"
                store.add_fence(fence)
                ConsentStore(store.root).grant("owner", SCOPE_GEOFENCE)
                return (f"📍 fence {label!r} saved — circle, "
                        f"{radius:g} m around {lat:.4f},{lon:.4f} "
                        f"(id {fence.id}). I'll tell you when you "
                        "arrive or leave.")
            if kind == "polygon":
                if len(toks) < 3:
                    return ("usage: /map fence add polygon "
                            "<lat,lon>;<lat,lon>;... <label>")
                verts = []
                for part in toks[2].split(";"):
                    try:
                        nums = [float(v) for v in part.split(",")]
                    except ValueError:
                        nums = []
                    if len(nums) != 2:
                        return (f"couldn't parse coordinates {part!r} "
                                "— /map fence add polygon "
                                "<lat,lon>;<lat,lon>;... <label>")
                    try:
                        validate_lat(nums[0])
                        validate_lon(nums[1])
                    except ValueError as exc:
                        return f"bad fence point: {exc}"
                    verts.append(LatLon(nums[0], nums[1]))
                label = " ".join(toks[3:]).strip()
                if not label:
                    return ("a fence needs a label — /map fence add "
                            "polygon <lat,lon>;<lat,lon>;... <label>")
                try:
                    fence = polygon_fence(new_fence_id(), label, verts)
                except ValueError as exc:
                    return f"couldn't save fence {label!r}: {exc}"
                store.add_fence(fence)
                ConsentStore(store.root).grant("owner", SCOPE_GEOFENCE)
                return (f"📍 fence {label!r} saved — polygon, "
                        f"{len(verts)} vertices (id {fence.id}). I'll "
                        "tell you when you arrive or leave.")
            return ("unknown fence shape — /map fence add circle "
                    "<lat,lon> <radius_m> <label>  |  /map fence add "
                    "polygon <lat,lon>;<lat,lon>;... <label>")
        if sub == "remove":
            ref = " ".join(toks[1:]).strip()
            if not ref:
                return "usage: /map fence remove <id|label>"
            fence = store.resolve_fence(ref)
            if fence is None:
                return f"no fence {ref!r}."
            dropped = len([r for r in store.reminders()
                           if r.fence_id == fence.id])
            store.remove_fence(fence.id)
            note = (f" ({dropped} reminder(s) removed too)"
                    if dropped else "")
            return f"fence {fence.name!r} removed{note}."
        if sub == "remind":
            if len(toks) < 4:
                return ("usage: /map fence remind <fence> <enter|exit> "
                        "<message>")
            fence = store.resolve_fence(toks[1])
            if fence is None:
                return f"no fence {toks[1]!r}."
            fire_on = toks[2].lower()
            if fire_on not in ("enter", "exit"):
                return (f"fire_on must be 'enter' or 'exit', got "
                        f"{toks[2]!r} — /map fence remind <fence> "
                        "<enter|exit> <message>")
            message = " ".join(toks[3:]).strip()
            if not message:
                return ("a reminder needs a message — /map fence "
                        "remind <fence> <enter|exit> <message>")
            rem = LocationReminder(id=new_reminder_id(),
                                   person_id="owner",
                                   fence_id=fence.id, message=message,
                                   fire_on=fire_on)
            store.add_reminder(rem)
            ConsentStore(store.root).grant("owner", SCOPE_REMINDERS)
            return (f"⏰ reminder saved — when you {fire_on} "
                    f"{fence.name!r} I'll say: {message}")
        if sub == "reminders":
            rems = store.reminders()
            if not rems:
                return ("no reminders yet — /map fence remind <fence> "
                        "<enter|exit> <message> saves one.")
            fences, _, _ = store.load_all()
            lines = [f"⏰ {len(rems)} reminder(s):"]
            for rem in rems:
                fence = fences.get(rem.fence_id)
                where = fence.name if fence else rem.fence_id
                if rem.fired:
                    when = _time.strftime(
                        "%H:%M", _time.localtime(rem.fired_ts))
                    state = f"fired {when}"
                elif not rem.active:
                    state = "paused"
                else:
                    state = "active"
                lines.append(f"  • {rem.message} — when you "
                             f"{rem.fire_on} {where} · {state} "
                             f"(id {rem.id})")
            return "\n".join(lines)
        if sub == "unremind":
            ref = " ".join(toks[1:]).strip()
            if not ref:
                return "usage: /map fence unremind <id>"
            rem = store.resolve_reminder(ref)
            if rem is None:
                return f"no reminder {ref!r}."
            store.remove_reminder(rem.id)
            return f"reminder {rem.message!r} removed."
        if sub == "rearm":
            ref = " ".join(toks[1:]).strip()
            if not ref:
                return "usage: /map fence rearm <id>"
            rem = store.resolve_reminder(ref)
            if rem is None:
                return f"no reminder {ref!r}."
            store.rearm_reminder(rem.id)
            return (f"reminder {rem.message!r} re-armed — it will "
                    "fire again.")
        if sub == "edit":
            if len(toks) < 3:
                return ("usage: /map fence edit <fence> "
                        "<name|radius|center|points|locale> <value>")
            ref = toks[1]
            fence = store.resolve_fence(ref)
            if fence is None:
                names = ", ".join(f.name for f in store.fences())
                known = f" Fences: {names}." if names else " No fences yet."
                return f"no fence {ref!r}.{known}"
            field = toks[2].lower()
            value = " ".join(toks[3:]).strip()
            if field not in ("name", "radius", "center", "points",
                             "locale"):
                return (f"unknown fence field {field!r} — edit name | "
                        "radius | center | points | locale")
            if not value:
                return (f"usage: /map fence edit <fence> {field} <value>")
            fences, states, reminders = store.load_all()
            current = fences.get(fence.id)
            if current is None:
                return f"no fence {ref!r}."
            geometry_changed = False
            if field == "name":
                if current.kind == "circle":
                    new = circle_fence(current.id, value, current.center,
                                       current.radius_m,
                                       locale=current.locale)
                else:
                    new = polygon_fence(current.id, value,
                                        list(current.vertices),
                                        locale=current.locale)
            elif field == "locale":
                if current.kind == "circle":
                    new = circle_fence(current.id, current.name,
                                       current.center, current.radius_m,
                                       locale=value)
                else:
                    new = polygon_fence(current.id, current.name,
                                        list(current.vertices),
                                        locale=value)
            elif field == "radius":
                if current.kind != "circle":
                    return (f"radius is a circle-fence field — "
                            f"{current.name!r} is a polygon; edit its "
                            f"points instead.")
                try:
                    radius = float(value)
                except ValueError:
                    return (f"radius must be a number, got {value!r} — "
                            "/map fence edit <fence> radius <radius_m>")
                if radius <= 0:
                    return (f"radius must be > 0, got {radius:g} — a "
                            "circle fence needs a positive radius in "
                            "metres.")
                new = circle_fence(current.id, current.name,
                                   current.center, radius,
                                   locale=current.locale)
                geometry_changed = True
            elif field == "center":
                if current.kind != "circle":
                    return (f"center is a circle-fence field — "
                            f"{current.name!r} is a polygon; edit its "
                            f"points instead.")
                try:
                    nums = [float(v) for v in value.split(",")]
                except ValueError:
                    nums = []
                if len(nums) != 2:
                    return (f"couldn't parse coordinates {value!r} — "
                            "/map fence edit <fence> center <lat,lon>")
                try:
                    validate_lat(nums[0])
                    validate_lon(nums[1])
                except ValueError as exc:
                    return f"bad fence point: {exc}"
                new = circle_fence(current.id, current.name,
                                   LatLon(nums[0], nums[1]),
                                   current.radius_m,
                                   locale=current.locale)
                geometry_changed = True
            else:  # points
                if current.kind != "polygon":
                    return (f"points is a polygon-fence field — "
                            f"{current.name!r} is a circle; edit its "
                            f"center or radius instead.")
                verts: list[LatLon] = []
                for part in value.split(";"):
                    try:
                        nums = [float(v) for v in part.split(",")]
                    except ValueError:
                        nums = []
                    if len(nums) != 2:
                        return (f"couldn't parse coordinates {part!r} "
                                "— /map fence edit <fence> points "
                                "<lat,lon>;<lat,lon>;...")
                    try:
                        validate_lat(nums[0])
                        validate_lon(nums[1])
                    except ValueError as exc:
                        return f"bad fence point: {exc}"
                    verts.append(LatLon(nums[0], nums[1]))
                try:
                    new = polygon_fence(current.id, current.name, verts,
                                        locale=current.locale)
                except ValueError as exc:
                    return f"couldn't save fence {current.name!r}: {exc}"
                geometry_changed = True
            fences[current.id] = new
            if geometry_changed:
                # A moved fence re-baselines: the old inside/outside
                # was measured against the old shape, so keeping it
                # would fire a spurious exit/enter on the next update.
                states.pop(current.id, None)
            store.save_all(fences, states, reminders)
            if new.kind == "circle":
                shape = (f"circle, {new.radius_m:g} m around "
                         f"{new.center.lat:.4f},{new.center.lon:.4f}")
            else:
                shape = f"polygon, {len(new.vertices)} vertices"
            return (f"📍 fence {new.name!r} updated — {field} is now "
                    f"{value!r} · {shape} (id {new.id}).")
        return (f"unknown /map fence verb {sub!r} — /map fence add "
                "circle|polygon ... | /map fence list | /map fence "
                "remove <id|label> | /map fence remind <fence> "
                "<enter|exit> <message> | /map fence reminders | "
                "/map fence unremind <id> | /map fence rearm <id> | "
                "/map fence edit <fence> "
                "<name|radius|center|points|locale> <value>")

    def _map_packs_text(self) -> str:
        from ...maps.packs import verify_pack_dir

        installed = self._map_installed()
        root = self._map_packs_dir()
        if not installed:
            return (f"no map packs installed — Atlas packs live in "
                    f"{root} (built by the basemap pipeline; each pack "
                    "is a directory holding a manifest.json).")
        store = self._map_receipt_store()
        lines = [f"🗺 Devon Atlas — {len(installed)} pack(s):"]
        for entry, manifest, error in installed:
            if manifest is None:
                lines.append(f"  ✗ {entry.name} — corrupt: manifest "
                             f"unreadable ({error})")
                continue
            verdict, _receipt = verify_pack_dir(entry, store=store)
            state = "✓ verified" if verdict.ok else "✗ corrupt"
            lines.append(
                f"  {state} · {manifest.name} ({manifest.pack_id}) · "
                f"z{manifest.zoom_min}–{manifest.zoom_max} · "
                f"{manifest.tile_format} · signature "
                f"{verdict.signature_state}")
            if not verdict.ok:
                bad = list(verdict.missing) + list(verdict.mismatched)
                lines.append("      defective members: "
                             + ", ".join(bad[:6]))
            lines.append(f"      {manifest.attribution}")
        return "\n".join(lines)

    def _map_gazetteer(self):
        """(gazetteer, installed) — the local geocoder (M4) over
        the shelf, federation posture from settings."""
        from ...maps.gazetteer import Gazetteer
        from ...maps.providers import live_geocode_provider
        from ...maps.settings import map_settings

        # The live rungs are wired, not just permitted (census
        # B9): federation on + local miss falls to Nominatim,
        # then Overpass.  Federation off never calls the provider.
        gazetteer = Gazetteer(
            self._map_packs_dir(), store=self._map_receipt_store(),
            provider=live_geocode_provider(),
            federation=map_settings().geocode_federation)
        installed = [(d, m) for d, m, err in self._map_installed()
                     if m is not None]
        return gazetteer, installed

    @staticmethod
    def _map_index_line(gazetteer, installed) -> str:
        """The named-state line for a not-current gazetteer
        index, or "" when every installed pack's index is
        current.  Query surfaces read the index as it stands —
        they never trigger the minutes-long build inline; this
        line names the state and the build command instead."""
        from ...maps.gazetteer import index_status_line

        line = index_status_line(gazetteer.index_status(installed))
        return "(" + line + ".)" if line else ""

    def _map_router(self):
        """The local router (M5) over the shelf, federation
        posture from settings."""
        from ...maps.providers import live_route_provider
        from ...maps.routing import Router
        from ...maps.settings import map_settings

        # The live rungs are wired, not just permitted (census
        # C3): federation on + local no-route falls to OSRM,
        # then Valhalla.  Federation off never calls the provider.
        return Router(
            self._map_packs_dir(), store=self._map_receipt_store(),
            provider=live_route_provider(),
            federation=map_settings().routing_federation)

    def _map_agent(self):
        """The MapAgent (M7) over this runtime's context — the
        overlay verbs ride the agent, so the chat surface, the
        tool plane and the brain share one store + renderer."""
        from ..map import MapAgent

        return MapAgent(self.context)

    def _map_overlay(self, spec: str, chat_key: str = "") -> str:
        """/map overlay list | show <name> | add <name> <lat,lon>
        [label] | drop <name> — the owner's own layers (M7)."""
        from ...maps.coords import validate_lat, validate_lon
        from ...maps.overlays import OverlayError, OverlayFeature

        usage = ("usage: /map overlay list  |  /map overlay "
                 "show <name>  |  /map overlay add <name> "
                 "<lat,lon> [label]  |  /map overlay drop <name>")
        toks = (spec or "").split()
        if not toks:
            return usage
        sub = toks[0].lower()
        agent = self._map_agent()
        if sub == "list":
            rows = agent.overlays()["overlays"]
            if not rows:
                return ("no overlays yet — /map overlay add "
                        "<name> <lat,lon> [label] saves a marker "
                        "overlay; richer documents are authored "
                        "through the MapAgent.")
            lines = [f"🗺 {len(rows)} overlay(s):"]
            for row in rows:
                kinds = ", ".join(row["kinds"])
                lines.append(
                    f"  • {row['name']} — "
                    f"{row['feature_count']} feature(s) ({kinds})")
            return "\n".join(lines)
        if sub == "add":
            if len(toks) < 3:
                return ("usage: /map overlay add <name> <lat,lon> "
                        "[label]")
            name = toks[1]
            try:
                nums = [float(v) for v in toks[2].split(",")]
            except ValueError:
                nums = []
            if len(nums) != 2:
                return (f"couldn't parse coordinates {toks[2]!r} "
                        "— /map overlay add <name> <lat,lon> "
                        "[label]")
            lat, lon = nums
            try:
                validate_lat(lat)
                validate_lon(lon)
            except ValueError as exc:
                return f"bad marker point: {exc}"
            label = " ".join(toks[3:])
            try:
                agent.overlay_store().create(
                    name, [OverlayFeature(
                        "marker", ((lat, lon),), label)])
            except OverlayError as exc:
                return f"couldn't save overlay {name!r}: {exc}"
            return (f"📌 overlay {name!r} saved — a marker at "
                    f"{lat:.4f},{lon:.4f}. /map overlay show "
                    f"{name} renders it over its pack.")
        if sub == "show":
            name = " ".join(toks[1:]).strip()
            if not name:
                return "usage: /map overlay show <name>"
            ticket = agent.overlay_render(name)
            if ticket["outcome"] != "ok":
                return ("🗺 " + (ticket["detail"]
                                 or "that overlay couldn't be "
                                    "rendered"))
            caption = (f"🗺 overlay {ticket['overlay']['name']} · "
                       f"{ticket['pack_name']} · "
                       f"z{ticket['zoom']}")
            for note in ticket["notes"]:
                caption += f"\n{note}"
            caption += f"\n{ticket['attribution']}"
            chat = self._ref_from_key(chat_key)
            try:
                res = self.gateway.send_file(
                    chat.platform, chat, ticket["image_path"],
                    caption=caption, kind="image",
                    name=f"overlay-{ticket['overlay']['name']}.png")
                if getattr(res, "ok", False):
                    return ""
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_live._map_overlay", exc)
            return (f"(the overlay rendered from "
                    f"{ticket['pack_name']} but the photo "
                    "couldn't be sent on this surface)")
        if sub == "drop":
            name = " ".join(toks[1:]).strip()
            if not name:
                return "usage: /map overlay drop <name>"
            if agent.overlay_store().delete(name):
                return f"overlay {name!r} dropped."
            return f"no overlay named {name!r}."
        return (f"unknown /map overlay verb {sub!r} — list | "
                "show <name> | add <name> <lat,lon> [label] | "
                "drop <name>")

    # ── personal marks (M9) ──────────────────────────────────

    @staticmethod
    def _message_location(message):
        """(lat, lon, accuracy|None) from a message's location
        meta — the inbound shape M6 built (an adapter surfaces a
        pin/venue as meta["location"] = {"lat", "lon", ...}) —
        or None when the message carries no usable location."""
        if message is None:
            return None
        meta = getattr(message, "meta", None)
        if not isinstance(meta, dict):
            return None
        supplied = meta.get("location")
        if not isinstance(supplied, dict):
            return None
        try:
            lat = float(supplied.get("lat"))
            lon = float(supplied.get("lon"))
        except (TypeError, ValueError):
            return None
        from ...maps.coords import validate_lat, validate_lon

        try:
            validate_lat(lat)
            validate_lon(lon)
        except ValueError:
            return None
        accuracy = supplied.get("accuracy")
        if accuracy is None:
            accuracy = supplied.get("horizontal_accuracy")
        return lat, lon, accuracy

    @staticmethod
    def _map_age_text(ts: float, now: float) -> str:
        secs = max(0, int(now - ts))
        if secs < 60:
            return "just now"
        if secs < 3600:
            return f"{secs // 60} min ago"
        if secs < 86400:
            return f"{secs // 3600} h ago"
        return f"{secs // 86400} d ago"

    @staticmethod
    def _map_mark_confirmation(mark, moved: bool) -> str:
        if mark.place_hint:
            where = (f"near {mark.place_hint} "
                     f"({mark.lat:.4f},{mark.lon:.4f})")
        else:
            where = f"{mark.lat:.4f},{mark.lon:.4f}"
        if moved:
            head = f"📌 moved your {mark.label!r} mark — now {where}."
        else:
            head = f"📌 {mark.label!r} marked — {where}."
        return (head + f" Saved: /map marks lists it, /map view "
                f"{mark.label} shows it, and /map route can use "
                "it as an end.")

    def _map_mark_line(self, mark) -> str:
        """One mark as a find/list line: label, place, age."""
        import time as _time

        where = (f"near {mark.place_hint}" if mark.place_hint
                 else f"{mark.lat:.4f},{mark.lon:.4f}")
        via = f" · via {mark.platform}" if mark.platform else ""
        return (f"📌 your mark {mark.label!r} — {where} · "
                f"{mark.lat:.4f},{mark.lon:.4f} · marked "
                + self._map_age_text(mark.updated_at, _time.time())
                + via)

    def _map_mark(self, label: str, chat_key: str = "",
                  message=None) -> str:
        """/map mark <label> — save where you're standing (M9).

        Flow A (immediate): the command message itself carries
        location meta (the owner sent it with a pin/venue
        attached on a surface that surfaces one) — the mark
        completes on the spot.  Flow B (pending): no location
        attached — a durable pending mark arms for
        platform+chat+sender and his next location pin in this
        chat completes it (see _maybe_pending_mark_update).
        Re-marking an existing label MOVES the mark."""
        from ...maps.marks import (
            METHOD_MESSAGE,
            MarkError,
            pending_key,
        )

        usage = ("usage: /map mark <label> — send it standing "
                 "where you want saved (with your location "
                 "attached, or drop your location pin right "
                 "after when asked)")
        label = " ".join((label or "").split())
        if not label:
            return usage
        agent = self._map_agent()
        store = agent.mark_store()
        key = chat_key or ""
        if not key and message is not None:
            chat = getattr(message, "chat", None)
            key = str(getattr(chat, "key", "") or "")
        platform = key.partition(":")[0] if key else ""
        supplied = self._message_location(message)
        if supplied is not None:
            lat, lon, accuracy = supplied
            hint = agent.place_hint(lat, lon)
            try:
                mark, moved = store.save(
                    label, lat, lon, platform=platform,
                    method=METHOD_MESSAGE, accuracy=accuracy,
                    place_hint=hint)
            except MarkError as exc:
                return f"couldn't save that mark: {exc}"
            return self._map_mark_confirmation(mark, moved)
        sender_id = ""
        if message is not None:
            sender_id = str(getattr(message, "sender_id", "") or "")
        if not key:
            return ("marking needs the place itself: send /map "
                    "mark <label> from the chat you're standing "
                    "in — with your location attached, or drop "
                    "the pin when asked.")
        try:
            store.arm(pending_key(platform, key, sender_id), label,
                      platform=platform, chat_key=key,
                      sender_id=sender_id)
        except MarkError as exc:
            return f"couldn't arm that mark: {exc}"
        return (f"📌 marking {label!r} — drop your location pin "
                "here in this chat (attach → Location) within "
                f"the next 10 minutes and I'll save that spot "
                f"as {label!r}. It stays armed only for you, "
                "only in this chat; if no pin lands in time it "
                "lapses and nothing is saved.")

    def _map_marks(self) -> str:
        """/map marks — the owner's saved places, plus any
        pending arm still waiting for his pin (and any that just
        lapsed, said honestly)."""
        agent = self._map_agent()
        store = agent.mark_store()
        lapsed = store.lapsed()
        rows = agent.marks()["marks"]
        live = store.pendings()
        if not rows and not live and not lapsed:
            return ("no marks yet — stand somewhere and send "
                    "/map mark <label>; it saves the spot under "
                    "your name for later.")
        import time as _time

        now = _time.time()
        lines: list[str] = []
        if rows:
            lines.append(f"📌 your marks ({len(rows)}):")
            for row in rows:
                where = (f"near {row['place_hint']}"
                         if row["place_hint"]
                         else f"{row['lat']:.4f},{row['lon']:.4f}")
                via = (f" · via {row['platform']}"
                       if row["platform"] else "")
                lines.append(
                    f"  • {row['label']} — {where} · "
                    + self._map_age_text(row["updated_at"], now)
                    + via)
        for pend in live:
            left = max(1, int((pend.expires_at - now + 59) // 60))
            lines.append(
                f"  ⏳ waiting for your location pin for "
                f"{pend.label!r} in {pend.chat_key} — about "
                f"{left} min left")
        for pend in lapsed:
            lines.append(
                f"  ⌛ a pending mark for {pend.label!r} lapsed "
                "unused — /map mark it again when you're there")
        return "\n".join(lines)

    def _map_unmark(self, label: str) -> str:
        label = " ".join((label or "").split())
        if not label:
            return "usage: /map unmark <label>"
        if self._map_agent().mark_store().delete(label):
            return f"mark {label!r} removed."
        return f"no mark named {label!r}."

    def _map_view_mark(self, label: str, chat_key: str,
                       zoom: int | None = None) -> str:
        """Send the mark's map photo (the agent's view_mark
        ticket) — the overlay-show send idiom."""
        ticket = self._map_agent().view_mark(label, zoom=zoom)
        if ticket["outcome"] != "ok":
            return ("🗺 " + (ticket["detail"]
                             or "that mark couldn't be rendered"))
        mark = ticket["mark"]
        caption = (f"📌 mark {mark['label']} · "
                   f"{ticket['pack_name']} · z{ticket['zoom']}")
        if mark["place_hint"]:
            caption += f"\nnear {mark['place_hint']}"
        for note in ticket["notes"]:
            caption += f"\n{note}"
        caption += f"\n{ticket['attribution']}"
        chat = self._ref_from_key(chat_key)
        try:
            res = self.gateway.send_file(
                chat.platform, chat, ticket["image_path"],
                caption=caption, kind="image",
                name=f"mark-{mark['label']}.png")
            if getattr(res, "ok", False):
                return ""
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_live._map_view_mark", exc)
        return (f"(the mark rendered from {ticket['pack_name']} "
                "but the photo couldn't be sent on this surface)")

    @staticmethod
    def _map_find_winner(candidates):
        """A clear winner, or None: a sole candidate found exactly
        or by prefix, or an exact top hit the runner-up does not
        tie.  Anything less is a list, not a verdict."""
        if not candidates:
            return None
        top = candidates[0]
        if len(candidates) == 1:
            return top if top.matched_as in ("exact", "prefix") \
                else None
        if top.matched_as == "exact" \
                and candidates[1].matched_as != "exact":
            return top
        return None

    @staticmethod
    def _map_find_zoom(kind: str) -> int:
        """The view zoom a found place earns, by its kind: a
        country is not viewed at street depth."""
        return {"continent": 4, "country": 5, "state": 7,
                "city": 12, "town": 13, "village": 14}.get(kind, 13)

    @staticmethod
    def _map_result_source(result) -> str:
        """The honest source label for a gazetteer result: the
        local index, or the live provider that answered (census
        B9 — a federated answer must never wear the local
        label)."""
        if result.posture == "federated":
            return "via provider " + result.provider
        return "local Atlas index"

    @staticmethod
    def _map_candidate_source(names: dict, cand,
                              provider: str) -> str:
        """Where one listed candidate came from: its pack's name,
        or the live provider for a federated hit — a provider
        candidate carries no pack_id, so the pack lookup would
        leave a dangling separator."""
        if cand.pack_id:
            return names.get(cand.pack_id, cand.pack_id)
        return "provider " + provider

    def _map_find(self, query: str, chat_key: str = "") -> str:
        if not query:
            return "usage: /map find <place name>"
        # M9: the owner's own marks resolve FIRST — find("hostel")
        # is his saved place before it is any indexed name, and a
        # mark answers even on an empty shelf.
        mark = self._map_agent().mark_for(query)
        gazetteer, installed = self._map_gazetteer()
        if not installed:
            if mark is not None:
                return (self._map_mark_line(mark)
                        + "\n(no map packs are installed, so there "
                          "is no gazetteer answer beneath it — "
                          "your mark stands on its own.)")
            return ("no map packs installed — /map packs shows the "
                    "shelf, and it is empty. The geocoder indexes "
                    "installed packs only; there is no provider "
                    "fallback.")
        names = {m.pack_id: m.name for _d, m in installed}
        lines: list[str] = []
        index_line = self._map_index_line(gazetteer, installed)
        if index_line:
            lines.append(index_line)
        result = gazetteer.search(query, packs=installed)
        if not result.candidates:
            if mark is not None:
                lines.append(self._map_mark_line(mark))
            if result.posture == "federated":
                # The miss is the provider's answer (or failure),
                # not a local-index claim — the note says which.
                lines.append("no place named " + repr(query)
                             + " — " + result.note + ".")
            else:
                lines.append(
                    f"no place named {query!r} in the local Atlas "
                    "index — " + result.note + ".")
            return "\n".join(lines)
        if mark is not None:
            lines.append(self._map_mark_line(mark))
        lines.append(
            f"🔎 {len(result.candidates)} place(s) matching "
            f"{query!r} (" + self._map_result_source(result)
            + "):")
        for cand in result.candidates:
            lines.append(
                f"  • {cand.name} — {cand.kind} · "
                f"{cand.lat:.4f},{cand.lon:.4f} · "
                + self._map_candidate_source(
                    names, cand, result.provider))
        if mark is not None:
            # His own place is the winner when he named it: its
            # photo is the mark's view, not a gazetteer hit's.
            self._map_view_mark(mark.label, chat_key)
        else:
            winner = self._map_find_winner(result.candidates)
            if winner is not None:
                # A clear winner also gets its map photo; the list is
                # the reply either way (a failed photo send never
                # rewrites the answer into a claim).
                self._map_view(
                    f"{winner.lat:.6f},{winner.lon:.6f} "
                    f"{self._map_find_zoom(winner.kind)}", chat_key)
        return "\n".join(lines)

    def _map_near(self, spec: str) -> str:
        usage = "usage: /map near <lat,lon>"
        toks = spec.split()
        if not toks:
            return usage
        try:
            nums = [float(v) for v in toks[0].split(",")]
        except ValueError:
            return f"couldn't parse coordinates {toks[0]!r} — " + usage
        if len(nums) != 2:
            return usage
        lat, lon = nums
        from ...maps.coords import validate_lat, validate_lon

        try:
            validate_lat(lat)
            validate_lon(lon)
        except ValueError as exc:
            return f"bad point: {exc}"
        gazetteer, installed = self._map_gazetteer()
        if not installed:
            return ("no map packs installed — /map packs shows the "
                    "shelf, and it is empty. The geocoder indexes "
                    "installed packs only; there is no provider "
                    "fallback.")
        names = {m.pack_id: m.name for _d, m in installed}
        lines: list[str] = []
        index_line = self._map_index_line(gazetteer, installed)
        if index_line:
            lines.append(index_line)
        result = gazetteer.reverse(lat, lon, packs=installed)
        if not result.candidates:
            lines.append(result.note + ".")
            return "\n".join(lines)
        lines.append(
            f"📍 named places near {lat:.4f},{lon:.4f} "
            "(" + self._map_result_source(result) + "):")
        for cand in result.candidates:
            if cand.distance_km >= 1.0:
                dist = f"{cand.distance_km:.1f} km"
            else:
                dist = f"{cand.distance_km * 1000:.0f} m"
            lines.append(
                f"  • {cand.name} — {cand.kind} · {dist} · "
                + self._map_candidate_source(
                    names, cand, result.provider))
        return "\n".join(lines)

    @staticmethod
    def _map_distance_text(meters: float) -> str:
        if meters >= 1000:
            return f"{meters / 1000:.1f} km"
        return f"{meters:.0f} m"

    @staticmethod
    def _map_duration_text(seconds: float) -> str:
        """A duration as an estimate reads: "~35 min"."""
        total = int(round(seconds))
        if total < 60:
            return f"~{total} sec"
        minutes = (total + 30) // 60
        if minutes < 60:
            return f"~{minutes} min"
        return f"~{minutes // 60} h {minutes % 60:02d} min"

    def _map_route_endpoint(self, text, gazetteer, packs=None):
        """One route end as ``(point, label)`` — or ``(None,
        error)``.  Raw "lat,lon" wins first; then the OWNER'S
        MARKS by label (M9); otherwise the gazetteer's top hit,
        its display name the label the summary answers with.
        A name that fails against a not-current index names
        that state — the miss may be the index, not the place."""
        from ...location.primitives import LatLon
        from ...maps.coords import validate_lat, validate_lon
        from ...maps.gazetteer import index_status_line

        raw = (text or "").strip()
        nums: list[float] = []
        try:
            nums = [float(v) for v in raw.split(",")]
        except ValueError:
            nums = []
        if len(nums) == 2:
            lat, lon = nums
            try:
                validate_lat(lat)
                validate_lon(lon)
            except ValueError as exc:
                return None, f"bad point {raw!r}: {exc}"
            return LatLon(lat, lon), f"{lat:.4f},{lon:.4f}"
        mark = self._map_agent().mark_store().get(raw)
        if mark is not None:
            return LatLon(mark.lat, mark.lon), mark.label
        result = gazetteer.search(raw, packs=packs)
        if not result.candidates:
            note = result.note
            if packs is not None:
                state_line = index_status_line(
                    gazetteer.index_status(packs))
                if state_line:
                    note = state_line
            return None, (f"no place named {raw!r} in the local "
                          "Atlas index — " + note)
        top = result.candidates[0]
        return LatLon(top.lat, top.lon), top.name

    def _map_route(self, spec: str, chat_key: str = "") -> str:
        import re

        from ...maps.settings import map_settings

        usage = ("usage: /map route <place or lat,lon> to "
                 "<place or lat,lon>")
        parts = re.split(r"\s+to\s+", (spec or "").strip(),
                         flags=re.IGNORECASE)
        if len(parts) < 2 or not parts[0].strip() \
                or not parts[-1].strip():
            return usage
        from_text = parts[0].strip()
        to_text = " to ".join(parts[1:]).strip()
        gazetteer, installed = self._map_gazetteer()
        if not installed:
            return ("no map packs installed — /map packs shows the "
                    "shelf, and it is empty. Routing runs on "
                    "installed packs only; no provider fallback "
                    "without at least one installed vector pack as "
                    "its local-attempt vehicle.")
        lines: list[str] = []
        index_line = self._map_index_line(gazetteer, installed)
        if index_line:
            lines.append(index_line)
        start, from_label = self._map_route_endpoint(
            from_text, gazetteer, packs=installed)
        if start is None:
            lines.append(from_label + ".")
            return "\n".join(lines)
        end, to_label = self._map_route_endpoint(
            to_text, gazetteer, packs=installed)
        if end is None:
            lines.append(to_label + ".")
            return "\n".join(lines)

        def _covers(manifest, point) -> bool:
            box = manifest.bbox
            if box.crosses_antimeridian:
                return False
            return (box.south <= point.lat <= box.north
                    and box.west <= point.lon <= box.east)

        vector = [(d, m) for d, m in installed
                  if m.tile_format == "mvt"]
        both = [(d, m) for d, m in vector
                if _covers(m, start) and _covers(m, end)]
        if both:
            entry, manifest = sorted(
                both, key=lambda dm: (-dm[1].zoom_max,
                                      dm[1].name))[0]
        elif not vector:
            lines.append(
                "routing needs a vector (mvt) pack — the "
                "installed packs are raster, which carry no "
                "road graph. Nothing was fetched from a "
                "provider.")
            return "\n".join(lines)
        elif not map_settings().routing_federation:
            covering = [m.name for _d, m in vector
                        if _covers(m, start) or _covers(m, end)]
            if covering:
                lines.append(
                    "no single installed vector pack covers "
                    "both ends — " + ", ".join(covering)
                    + " cover one end only. Routing is per-pack "
                    "and local; nothing was fetched from a "
                    "provider.")
            else:
                lines.append(
                    "no installed vector pack covers both ends "
                    "of this route. Routing is per-pack and "
                    "local; nothing was fetched from a provider.")
            return "\n".join(lines)
        else:
            # Federation on: the best vector pack is the
            # local-attempt vehicle — its corridor holds no
            # tiles for this route, so the local attempt
            # answers no-road-data and the Router falls to
            # the wired provider (census C3).  The local
            # answer is still tried first; the provider only
            # runs on its miss.
            entry, manifest = sorted(
                vector, key=lambda dm: (-dm[1].zoom_max,
                                        dm[1].name))[0]
        result = self._map_router().route(
            entry, manifest, start, end,
            from_label=from_label, to_label=to_label)
        if not result.ok:
            lines.append(
                f"🧭 no route {from_label} → {to_label} — "
                + result.detail)
            return "\n".join(lines)
        if result.provider == "local":
            via = f"(local Atlas routing · {manifest.name})"
        else:
            # A federated answer never wears the local label
            # (census C3): the rung and its attribution ride
            # the line instead.
            via = (f"(via provider {result.provider} · "
                   "© OpenStreetMap contributors)")
        lines.append(
            f"🧭 {from_label} → {to_label} — "
            f"{self._map_distance_text(result.distance_m)} · "
            f"{self._map_duration_text(result.duration_s)} by road "
            f"{via}")
        for step in result.steps:
            lines.append(
                f"  • {step.name} — "
                f"{self._map_distance_text(step.length_m)}")
        snaps = []
        if result.from_snap_m is not None \
                and result.from_snap_m >= 10:
            snaps.append(
                f"starts {result.from_snap_m:.0f} m from the "
                "nearest road")
        if result.to_snap_m is not None and result.to_snap_m >= 10:
            snaps.append(
                f"ends {result.to_snap_m:.0f} m from the nearest "
                "road")
        if snaps:
            lines.append("  (" + "; ".join(snaps) + ")")
        if result.provider == "local":
            if not self._map_route_photo(entry, manifest, result,
                                         chat_key):
                lines.append(
                    "(route found; its map photo couldn't be rendered "
                    "or sent on this surface.)")
        else:
            # No installed pack covers a federated route, so
            # there is no map photo for it — the text summary
            # above is the answer, and the line says so.
            lines.append(
                "(no installed pack covers this route, so there "
                "is no map photo for it.)")
        return "\n".join(lines)

    def _map_route_photo(self, entry, manifest, result,
                         chat_key) -> bool:
        """Send the route drawn over the pack as a photo.

        A side effect in the /map find winner's shape: the text
        summary is the answer either way — a photo that cannot
        render or send changes nothing but its own presence (the
        caller notes it, in one line)."""
        import os
        import tempfile
        from pathlib import Path

        from ...maps.coords import BBox
        from ...maps.vector_render import MapOverlay, VectorRenderer

        if not result.geometry:
            return False
        lats = [p[0] for p in result.geometry]
        lons = [p[1] for p in result.geometry]
        pad_lat = max(0.01, 0.15 * (max(lats) - min(lats)))
        pad_lon = max(0.01, 0.15 * (max(lons) - min(lons)))
        try:
            bbox = BBox(west=max(-180.0, min(lons) - pad_lon),
                        south=max(-85.0, min(lats) - pad_lat),
                        east=min(180.0, max(lons) + pad_lon),
                        north=min(85.0, max(lats) + pad_lat))
        except ValueError:
            return False
        zoom = max(manifest.zoom_min,
                   min(manifest.zoom_max, self._map_zoom_for(bbox)))
        overlay = MapOverlay(
            polylines=(tuple(result.geometry),),
            markers=(result.geometry[0], result.geometry[-1]))
        renderer = VectorRenderer(
            entry, manifest, store=self._map_receipt_store())
        rendered = renderer.render(bbox, zoom, size=(768, 768),
                                   overlay=overlay)
        if rendered.image is None:
            return False
        caption = (f"🧭 {result.from_label} → {result.to_label} · "
                   f"{self._map_distance_text(result.distance_m)} · "
                   f"{self._map_duration_text(result.duration_s)}\n"
                   f"{manifest.attribution}")
        chat = self._ref_from_key(chat_key)
        tmp_path = ""
        try:
            fd, tmp_path = tempfile.mkstemp(prefix="atlas-route-",
                                            suffix=".png")
            os.close(fd)
            Path(tmp_path).write_bytes(rendered.image)
            res = self.gateway.send_file(
                chat.platform, chat, tmp_path, caption=caption,
                kind="image", name=f"{manifest.pack_id}-route.png")
            return bool(getattr(res, "ok", False))
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_live._map_route_photo", exc)
            return False
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError as exc:  # transient send copy
                    record_failure(
                        "runtime_live._map_route_photo.unlink", exc)

    # ── live location sharing (M6) ──────────────────────────────

    def _live_broker(self):
        """The LiveLocationBroker over the location root, wired to
        the platform adapters as its sender.  State lives under
        ``<home>/location`` when a home is configured, else the
        location foundation's own root."""
        from pathlib import Path

        from ...location.live import LiveLocationBroker
        from ...location.privacy import ConsentStore, default_location_root

        broker = getattr(self, "_live_broker_obj", None)
        if broker is not None:
            return broker
        settings = getattr(self.context, "settings", None)
        home = getattr(settings, "home_path", None)
        root = (Path(home) / "location") if home \
            else default_location_root()
        broker = LiveLocationBroker(
            root, consent=ConsentStore(root),
            sender=self._live_share_send)
        self._live_broker_obj = broker
        return broker

    def _live_share_send(self, chat_key: str, loc) -> bool:
        """The broker's sender: one location pin to one chat via
        its platform adapter.  False when no adapter serves the
        platform or the send does not land — the broker records
        the failure; a pin is never claimed sent unproven."""
        from ...social.chat.base import ChatRef

        platform, _, _ = chat_key.partition(":")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return False
        try:
            chat = ChatRef.parse(chat_key)
        except ValueError:
            chat = self._ref_from_key(chat_key)
        result = adapter.send_location(chat, loc.lat, loc.lon)
        return bool(getattr(result, "ok", result))

    def _live_share_card(self, chat_key: str, session) -> bool:
        """The recipient's one up-front card: that a live share
        started, at what precision, and when it stops — visible
        on the share itself, never a silent feed."""
        import time as _time

        platform, _, _ = chat_key.partition(":")
        adapter = self._adapter_for(platform)
        if adapter is None:
            return False
        from ...social.chat.base import ChatRef

        try:
            chat = ChatRef.parse(chat_key)
        except ValueError:
            chat = self._ref_from_key(chat_key)
        minutes = max(1, round(
            (session.expires_at - session.started_at) / 60))
        until = _time.strftime(
            "%H:%M", _time.localtime(session.expires_at))
        card = (
            "📍 live location sharing started — the owner is "
            "sharing their live location with this chat for the "
            f"next {minutes} min (until {until}).\n"
            f"precision: {session.precision} · updates arrive "
            "here as location pins when they move · the share "
            "stops on its own at the end of the window, or the "
            "moment the owner stops it.")
        result = adapter.send(chat, card)
        return bool(getattr(result, "ok", result))

    def _map_share(self, spec: str) -> str:
        """/map share <chat> <minutes> [precision] | stop [chat] |
        status — the owner verbs over the LiveLocationBroker."""
        import time as _time

        from ...location.live import PRECISIONS, SCOPE_LIVE_SHARE, LiveLocationError
        from ...maps.settings import map_settings

        usage = ("usage: /map share <chat> <minutes> "
                 "[exact|neighborhood|city]  |  /map share stop "
                 "[chat]  |  /map share status")
        if not map_settings().live_share_enabled:
            return ("live location sharing is off on this host — "
                    "set NM_MAPS_LIVE_SHARE=1 to light it (Atlas "
                    "being on is not share being on; a share also "
                    "needs your consent grant, which the start "
                    "command itself records).")
        toks = spec.split()
        if not toks:
            return usage
        head = toks[0].lower()
        broker = self._live_broker()
        if head == "status":
            return self._map_share_status(broker)
        if head == "stop":
            return self._map_share_stop(broker, toks[1:])
        # start: <chat-key> <minutes> [precision]
        if len(toks) < 2:
            return usage
        chat_key = toks[0]
        try:
            minutes = float(toks[1])
        except ValueError:
            return (f"minutes must be a number, got {toks[1]!r} — "
                    + usage)
        precision = toks[2].lower() if len(toks) > 2 else "exact"
        if precision not in PRECISIONS:
            return ("precision must be one of "
                    + "|".join(PRECISIONS)
                    + f", got {toks[2]!r}")
        from ...location.privacy import ConsentStore

        # The owner's own start command IS the opt-in act: record
        # the grant the session rides, then open the session.  A
        # ConsentStore over the broker's root writes the same
        # consent.json the broker's own store reads per call.
        ConsentStore(broker.root).grant("owner", SCOPE_LIVE_SHARE)
        try:
            session = broker.start_session(
                "owner", (chat_key,), ttl_s=minutes * 60.0,
                precision=precision)
        except LiveLocationError as exc:
            return f"couldn't start the share: {exc}"
        card_ok = self._live_share_card(chat_key, session)
        until = _time.strftime(
            "%H:%M", _time.localtime(session.expires_at))
        lines = [
            f"📍 live share started → {chat_key} · "
            f"{precision} precision · until {until} "
            f"({minutes:g} min).",
            "updates you send Devon as a location share are "
            "forwarded as pins; every decision is recorded.",
        ]
        if not card_ok:
            lines.append(
                "(the recipient's share card couldn't be sent on "
                "that surface — the share itself is live; they "
                "will simply start seeing pins.)")
        return "\n".join(lines)

    def _map_share_stop(self, broker, args) -> str:
        """stop [chat] — end the owner's live sessions (all, or
        the ones feeding one chat).  The stop is durable: ended
        sessions never resume.  (A consent revoke recorded in the
        ConsentStore by any surface halts forwarding just as
        finally — the broker re-checks consent on every update —
        it just leaves the session record to expire on its own
        clock rather than ending it here.)"""
        targets = [s for s in broker.sessions("owner")]
        if args:
            chat_key = args[0]
            targets = [s for s in targets
                       if chat_key in s.recipients]
            if not targets:
                return (f"no live share is feeding {chat_key} — "
                        "nothing to stop.")
        if not targets:
            return "no live share is running — nothing to stop."
        stopped = []
        for session in targets:
            broker.stop_session(session.id)
            stopped.extend(session.recipients)
        return ("⏹ live share stopped → "
                + ", ".join(sorted(set(stopped)))
                + ". Ended shares stay ended; a new share is a "
                  "new /map share command.")

    def _map_share_status(self, broker) -> str:
        """Active shares (recipients + precision + time left) and
        the broker's most recent decisions."""
        import time as _time

        now = _time.time()
        active = broker.sessions("owner")
        lines: list[str] = []
        if active:
            lines.append("📍 live shares running:")
            for session in active:
                left = max(0, int(session.expires_at - now))
                until = _time.strftime(
                    "%H:%M", _time.localtime(session.expires_at))
                lines.append(
                    f"  • → {', '.join(session.recipients)} · "
                    f"{session.precision} · {left // 60}m "
                    f"{left % 60:02d}s left (until {until})")
        else:
            lines.append("📍 no live share is running.")
        recent = broker.recent_decisions(limit=5, subject="owner")
        if recent:
            lines.append("recent decisions:")
            for rec in recent:
                when = _time.strftime(
                    "%H:%M", _time.localtime(float(rec.get("at", 0))))
                who = ", ".join(rec.get("recipients") or []) or "—"
                lines.append(
                    f"  • {when} {rec.get('decision', '')} → {who}"
                    f" ({rec.get('reason', '')})")
        return "\n".join(lines)

    def _maybe_live_share_update(self, message) -> None:
        """The supplied-update intake for the LiveLocationBroker.

        Runs only when ALL of these hold: live sharing is enabled
        (NM_MAPS_LIVE_SHARE — the hook is dark otherwise, and the
        message flows on untouched), the message is the OWNER's
        (only the owner's supplied position is ever brokered —
        anyone else's location share is their own business, left
        to ordinary chat), and meta carries a location an adapter
        surfaced from the message itself.  The broker evaluates;
        this hook never replies and never raises (the caller also
        guards it)."""
        from ...location.primitives import LatLon
        from ...maps.settings import map_settings

        settings = map_settings()
        if not settings.enabled or not settings.live_share_enabled:
            return
        if not self._is_operator(message):
            return
        supplied = (message.meta or {}).get("location") or {}
        try:
            loc = LatLon(lat=float(supplied["lat"]),
                         lon=float(supplied["lon"]))
        except (KeyError, TypeError, ValueError):
            return  # meta claimed a location it cannot back
        platform = str(getattr(message.chat, "platform", "") or "")
        self._live_broker().evaluate(
            "owner", loc, ts=float(getattr(message, "ts", 0.0) or 0.0)
            or None, source=platform)

    def _maybe_pending_mark_update(self, message) -> None:
        """Pending-mark intake for one inbound location (M9).

        The pipeline calls this BEFORE the broker hook: an armed
        /map mark is explicit intent and completes FIRST; the
        broker still evaluates the same share afterwards, exactly
        as shipped (M6 behavior untouched).  Runs when Atlas is
        enabled (marks ride the master /map gate — they are NOT
        gated on NM_MAPS_LIVE_SHARE; a mark is not a share) and
        the sender is the operator: the pending lookup is keyed
        by platform+chat+sender, so a stranger's location can
        never complete — or consume — the owner's pending mark,
        and a location with no pending armed marks nothing.
        Fail-open by contract: never replies except the one
        completion confirmation, never raises (the caller also
        guards it)."""
        from ...maps.marks import METHOD_PENDING, MarkError, pending_key
        from ...maps.settings import map_settings

        try:
            if not map_settings().enabled:
                return
            if not self._is_operator(message):
                return
            supplied = self._message_location(message)
            if supplied is None:
                return
            lat, lon, accuracy = supplied
            chat = getattr(message, "chat", None)
            key = str(getattr(chat, "key", "") or "")
            if not key:
                return
            platform = key.partition(":")[0]
            sender_id = str(getattr(message, "sender_id", "") or "")
            agent = self._map_agent()
            store = agent.mark_store()
            pkey = pending_key(platform, key, sender_id)
            pending = store.pending(pkey)
            if pending is None:
                return
            hint = agent.place_hint(lat, lon)
            try:
                mark, moved = store.save(
                    pending.label, lat, lon, platform=platform,
                    method=METHOD_PENDING, accuracy=accuracy,
                    place_hint=hint)
            except MarkError as exc:
                record_failure("runtime_live.pending_mark_save", exc)
                return  # the arm survives a failed save; TTL rules
            store.clear(pkey)
            try:
                adapter = self._adapter_for(platform)
                if adapter is not None:
                    from ...social.chat.output_style import mark_copyable_commands
                    adapter.send(
                        self._ref_from_key(key),
                        mark_copyable_commands(
                            self._map_mark_confirmation(mark, moved),
                            platform))
            except Exception as exc:  # noqa: BLE001 - best-effort
                record_failure("runtime_live.pending_mark_confirm",
                               exc)
        except Exception as exc:  # noqa: BLE001 - never eat chat
            record_failure("runtime_live.pending_mark_hook", exc)

    def _maybe_fence_update(self, message) -> None:
        """Geofence intake for one inbound location (R1-45).

        The third hook on the inbound-location seam (after the
        pending-mark hook, before the live-share hook): an
        owner location pin is evaluated against his fences and
        any enter/exit events + fired reminders go out through
        the notifier — never a reply in the room, never a raise.
        Consent is re-checked at evaluation time
        (:func:`location.fences.evaluate_fence_update`); a
        stranger's location never touches his fences — the
        hook is owner-only, and the evaluation needs his live
        ``"geofence"`` grant. Atlas off (``NM_MAPS_ENABLED``)
        means the whole surface is dark, same as /map."""
        import time as _time

        from ...location.fences import evaluate_fence_update
        from ...location.primitives import LatLon
        from ...location.privacy import ConsentStore
        from ...maps.settings import map_settings

        try:
            if not map_settings().enabled:
                return
            if not self._is_operator(message):
                return
            supplied = self._message_location(message)
            if supplied is None:
                return
            lat, lon, _accuracy = supplied
            store = self._fence_store()
            consent = ConsentStore(store.root)
            ts = float(getattr(message, "ts", 0.0) or 0.0) or None
            result = evaluate_fence_update(
                store, consent, person_id="owner",
                loc=LatLon(lat=lat, lon=lon), ts=ts)
            if not result["events"] and not result["fired"]:
                return
            try:
                from ..notifier import notify
            except Exception:  # noqa: BLE001 - alerts are best-effort
                return
            for ev in result["events"]:
                verb = ("entered" if ev.get("event") == "entered"
                        else "exited")
                when = _time.strftime(
                    "%H:%M", _time.localtime(float(ev.get("ts", 0) or 0)))
                notify(self.context, "geofence",
                       f"📍 {verb} {ev.get('fence_name')}",
                       f"you {verb} {ev.get('fence_name')} at {when}.")
            for rem in result["fired"]:
                notify(self.context, "geofence", "⏰ Reminder",
                       rem.message)
        except Exception as exc:  # noqa: BLE001 - never eat chat
            record_failure("runtime_live.fence_hook", exc)

    @staticmethod
    def _map_zoom_for(bbox) -> int:
        """The deepest zoom whose tile count for ``bbox`` stays
        modest — the /map view default when no zoom is given."""
        import math

        from ...maps.coords import lat_to_y_float, lon_to_x_float

        for z in range(0, 19):
            n = 1 << z
            cols = lon_to_x_float(bbox.east, z) \
                - lon_to_x_float(bbox.west, z)
            if bbox.crosses_antimeridian:
                cols += n
            rows = lat_to_y_float(bbox.south, z) \
                - lat_to_y_float(bbox.north, z)
            if math.ceil(cols) * math.ceil(rows) > 64:
                return max(0, z - 1)
        return 18

    def _map_view(self, spec: str, chat_key: str) -> str:
        import os
        import tempfile
        from pathlib import Path

        from ...maps.coords import (
            BBox,
            TileCoord,
            tile_x_to_lon,
            tile_y_to_lat,
        )
        from ...maps.render import FixtureRenderer
        from ...maps.vector_render import VectorRenderer

        usage = ("usage: /map view <lat,lon> [zoom]  |  "
                 "/map view <west,south,east,north> [zoom]  |  "
                 "/map view <mark label> [zoom]")
        toks = spec.split()
        if not toks:
            return usage
        try:
            nums = [float(v) for v in toks[0].split(",")]
        except ValueError:
            nums = []
        if not nums:
            # Not coordinates: a mark label is the other viewable
            # thing (M9) — "/map view hostel" shows his own mark,
            # rendered through the agent's overlay seam.
            store = self._map_agent().mark_store()
            label = spec.strip()
            mark_zoom = None
            if store.get(label) is None and len(toks) > 1:
                try:
                    mark_zoom = int(toks[-1])
                except ValueError:
                    mark_zoom = None
                if mark_zoom is not None:
                    head = " ".join(toks[:-1])
                    if store.get(head) is not None:
                        label = head
                    else:
                        mark_zoom = None
            if store.get(label) is not None:
                return self._map_view_mark(label, chat_key,
                                           zoom=mark_zoom)
            return (f"couldn't parse coordinates {toks[0]!r} — "
                    + usage + " (and no mark by that name: "
                    "/map marks lists yours)")
        zoom = None
        if len(toks) > 1:
            try:
                zoom = int(toks[1])
            except ValueError:
                return f"zoom must be a whole number, got {toks[1]!r}"
        if len(nums) == 2:
            lat, lon = nums
            zoom = 13 if zoom is None else zoom
            try:
                tile = TileCoord.from_latlon(lat, lon, zoom)
            except ValueError as exc:
                return f"bad view point: {exc}"
            n = 1 << zoom
            x0, x1 = max(0, tile.x - 1), min(n - 1, tile.x + 1)
            y0, y1 = max(0, tile.y - 1), min(n - 1, tile.y + 1)
            bbox = BBox(west=tile_x_to_lon(x0, zoom),
                        south=tile_y_to_lat(y1 + 1, zoom),
                        east=tile_x_to_lon(x1 + 1, zoom),
                        north=tile_y_to_lat(y0, zoom))
            view_desc = f"{lat:.4f},{lon:.4f}"
        elif len(nums) == 4:
            try:
                bbox = BBox(west=nums[0], south=nums[1],
                            east=nums[2], north=nums[3])
            except ValueError as exc:
                return f"bad view box: {exc}"
            if zoom is None:
                zoom = self._map_zoom_for(bbox)
            view_desc = (f"{nums[0]:.2f},{nums[1]:.2f} → "
                         f"{nums[2]:.2f},{nums[3]:.2f}")
        else:
            return usage

        installed = [(d, m) for d, m, err in self._map_installed()
                     if m is not None]
        if not installed:
            return ("no map packs installed — /map packs shows the "
                    "shelf, and it is empty. Atlas renders installed "
                    "packs only; there is no provider fallback.")

        def _contains(outer, inner) -> bool:
            if outer.crosses_antimeridian or inner.crosses_antimeridian:
                return False
            return (outer.south <= inner.south
                    and inner.north <= outer.north
                    and outer.west <= inner.west
                    and inner.east <= outer.east)

        def _intersects(outer, inner) -> bool:
            if inner.south > outer.north or inner.north < outer.south:
                return False
            if outer.crosses_antimeridian or inner.crosses_antimeridian:
                return True
            return not (inner.east < outer.west
                        or inner.west > outer.east)

        def _pick(pool):
            return sorted(pool, key=lambda dm: (-dm[1].zoom_max,
                                                dm[1].name))[0]

        in_zoom = [(d, m) for d, m in installed
                   if m.zoom_min <= zoom <= m.zoom_max]
        full = [(d, m) for d, m in in_zoom if _contains(m.bbox, bbox)]
        partial = [(d, m) for d, m in in_zoom
                   if _intersects(m.bbox, bbox)]
        if full:
            entry, manifest = _pick(full)
        elif partial:
            entry, manifest = _pick(partial)
        else:
            shelf = "; ".join(
                f"{m.name} (z{m.zoom_min}–{m.zoom_max}, "
                f"{m.bbox.west:.1f},{m.bbox.south:.1f} → "
                f"{m.bbox.east:.1f},{m.bbox.north:.1f})"
                for _d, m in installed)
            return (f"no installed pack covers {view_desc} at "
                    f"z{zoom} — installed: {shelf}. Atlas is "
                    "local-first: nothing was fetched from a "
                    "provider.")
        store = self._map_receipt_store()
        if manifest.tile_format == "mvt":
            renderer = VectorRenderer(entry, manifest, store=store)
        elif manifest.tile_format == "png":
            renderer = FixtureRenderer(entry, manifest, store=store)
        else:
            return (f"pack {manifest.name} uses tile format "
                    f"{manifest.tile_format!r}, which no shipped "
                    "renderer draws yet (mvt and png packs render).")
        result = renderer.render(bbox, zoom, size=(768, 768))
        if result.image is None:
            return (f"Atlas could not render {view_desc} from "
                    f"{manifest.name}: {result.receipt.detail}")
        caption = f"🗺 {manifest.name} · z{zoom}"
        if result.missing_tiles:
            caption += (f" · {len(result.missing_tiles)} tile(s) "
                        "with no data")
        if "labels skipped" in result.receipt.detail:
            caption += " · place labels unavailable on this host"
        caption += f"\n{manifest.attribution}"
        chat = self._ref_from_key(chat_key)
        tmp_path = ""
        try:
            fd, tmp_path = tempfile.mkstemp(prefix="atlas-",
                                            suffix=".png")
            os.close(fd)
            Path(tmp_path).write_bytes(result.image)
            res = self.gateway.send_file(
                chat.platform, chat, tmp_path, caption=caption,
                kind="image", name=f"{manifest.pack_id}-z{zoom}.png")
            if getattr(res, "ok", False):
                # The photo landing IS the confirmation — no
                # narration appended (owner no-meta-narration rule).
                return ""
            return (f"(the map rendered from {manifest.name} but "
                    "the photo couldn't be sent on this surface)")
        except Exception as exc:  # noqa: BLE001
            record_failure("runtime_live._control_map", exc)
            return (f"(the map rendered from {manifest.name} but "
                    "the photo couldn't be sent on this surface)")
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError as exc:  # transient send copy
                    record_failure(
                        "runtime_live._control_map.unlink", exc)

    # ── translate ────────────────────────────────────────────────────
    def _control_translate(self, tail: str, message=None) -> str:
        """/translate [to <lang>] <text> | <url> | (as a reply) |
        lang <code> | status — the translation organ, on demand.

        News and briefings already arrive in the owner's language on
        their own; this is the explicit form: text, a replied-to
        message, or a link.  The ladder's marked identity fallback is
        surfaced as-is — original text is never dressed up as a
        translation.
        """
        from ...llm.languages import language_name, normalize_code
        from ...llm.translate import translator_for

        translator = translator_for(self.context)
        owner_lang = translator.owner_language()

        def _replied_text() -> str:
            if message is None:
                return ""
            meta = getattr(message, "meta", None) or {}
            for key in ("reply_to_text", "quoted_text", "reply_text"):
                val = meta.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
            return ""

        def _render(outcome, source_text: str) -> str:
            if outcome.rung == "same-language":
                return (f"that's already in "
                        f"{language_name(outcome.target_lang)} — "
                        f"nothing to translate.")
            if not outcome.translated:
                return (f"{source_text}\n"
                        f"⚠ {outcome.note}")
            footer = "— translated"
            if outcome.source_lang:
                footer += f" from {language_name(outcome.source_lang)}"
            if outcome.target_lang != owner_lang:
                footer += f" to {language_name(outcome.target_lang)}"
            return f"{outcome.text}\n{footer}"

        text = (tail or "").strip()
        words = text.split()
        first = words[0].lower() if words else ""

        # /translate lang [code] — the owner-language setting itself.
        if first in ("lang", "language"):
            if len(words) < 2:
                return (f"your language: "
                        f"{language_name(owner_lang)} ({owner_lang}) — "
                        f"news, briefings and /translate land in it. "
                        f"/translate lang <code> changes it.")
            try:
                code = translator.set_owner_language(words[1])
            except ValueError as exc:
                return str(exc)
            return (f"your language is now "
                    f"{language_name(code)} ({code}) — deliveries and "
                    f"/translate will use it.")

        # /translate status — the ladder, honestly.
        if first == "status" and len(words) == 1:
            lines = [f"translation ladder — your language: "
                     f"{language_name(owner_lang)} ({owner_lang})"]
            for rung in translator.ladder_status():
                mark = "✓" if rung["available"] else "✗"
                lines.append(f"  {mark} {rung['rung']}: {rung['detail']}")
            return "\n".join(lines)

        # Target override: "to <lang>" prefix, or a leading language
        # token (/tl es …).  A bare code with nothing after it applies
        # to a replied-to message, or asks for the text.
        target = ""
        rest = text
        if first == "to" and len(words) >= 2 and normalize_code(words[1]):
            target = normalize_code(words[1])
            rest = text.split(None, 2)[2] if len(words) > 2 else ""
        elif first and normalize_code(first) and first not in ("http",):
            code = normalize_code(first)
            # a leading code only counts as a target when something
            # follows it or a reply supplies the text — a one-word
            # message that happens to be a code is likelier text.
            if len(words) > 1 or _replied_text():
                target = code
                rest = text.split(None, 1)[1] if len(words) > 1 else ""

        rest = rest.strip()
        if rest.lower().startswith(("http://", "https://")):
            url = rest.split()[0]
            res = translator.translate_url(url, target=target)
            if not res.get("ok"):
                return f"couldn't translate that page — {res.get('error')}"
            lines = []
            if res.get("title"):
                lines.append(str(res["title"]))
                if (res.get("translated")
                        and res.get("title_original")
                        and res["title_original"] != res["title"]):
                    lines.append(f"  ◦ original: {res['title_original']}")
            lines.append(str(res.get("text") or ""))
            if res.get("translated"):
                foot = "— translated"
                if res.get("source_lang"):
                    foot += f" from {language_name(res['source_lang'])}"
                foot += (" · full text" if res.get("full") else
                         f" · gist of a {res.get('words', 0)}-word page "
                         f"— the link has the whole thing")
                lines.append(foot)
            else:
                lines.append(f"⚠ {res.get('note') or 'untranslated'}")
            return "\n".join(lines)
        if rest:
            outcome = translator.translate(rest, target=target)
            return _render(outcome, rest)
        replied = _replied_text()
        if replied:
            outcome = translator.translate(replied, target=target)
            return _render(outcome, replied)
        if message is not None and getattr(message, "reply_to", ""):
            return ("I can see you replied to a message, but this "
                    "surface didn't hand me its text — paste the text "
                    "and I'll translate it.")
        return ("nothing to translate — give me text, a link, or "
                "reply to a message with /translate. "
                f"Your language: {language_name(owner_lang)} "
                f"({owner_lang}); /translate lang <code> changes it.")

    # ── news ─────────────────────────────────────────────────────────────────
    def _control_news(self, tail: str) -> str:
        from ..features import feature_enabled
        from ..news import NewsAgent, publisher_of

        if not feature_enabled(self.context, "news"):
            return "news is off. /features news on"
        refusal = self._offline_feature_refusal("news")
        if refusal:
            return refusal
        # The command reply IS the delivery — NewsAgent is constructed
        # with NO notifier on purpose. NewsAgent.run() publishes through
        # a notifier when given one, and attaching it here pushed the
        # full digest to every owner channel on EVERY /news run: a
        # duplicate inside the owner's own chat, and worse, an
        # owner-channel push triggerable by any non-owner (/news is a
        # PUBLIC command).
        agent = NewsAgent(self.context)
        parts = tail.split()
        verb = parts[0].lower() if parts else "run"
        if verb == "status":
            rows = agent.recent(8)
            if not rows:
                from ...social.chat.tgbot_buttons import actionable

                return actionable(
                    "no news stored yet.",
                    [[("🗞️ Fetch the feeds", "news run")]])
            lines = ["recent news:"]
            for row in rows:
                # credit the publisher when the row carries attribution
                # (pass #83); legacy rows show their feed name as before
                lines.append(f"  [{publisher_of(row)}] {row['title'][:70]}")
            # Delivery-state census + interest health (pass #85): the
            # degraded no-brain state is VISIBLE here, never silent.
            try:
                st = agent.status()
                lines.append(
                    f"delivery: {st['undelivered']} undelivered, "
                    f"{st['pushed_today']} pushed today "
                    f"(cap {st['push_cap_per_day']}/day), "
                    f"{st['archived']} archived")
                lines.append(
                    f"interest: {st['interest']}"
                    + (" (quiet hours — pushes held)"
                       if st.get("quiet_now") else ""))
                lines.append(
                    "beats: " + ", ".join(st["beats"])
                    + (f" | pins: {', '.join(st['pins'])}"
                       if st["pins"] else ""))
                tr = st.get("translation") or {}
                if tr.get("enabled"):
                    lines.append(
                        "translation: on → "
                        f"{tr.get('effective_target') or '?'} "
                        "(stories translated before summarizing)")
                else:
                    lines.append("translation: off")
            except Exception as exc:  # noqa: BLE001 - status extras are best-effort
                record_failure("runtime_live._control_news", exc)
            return "\n".join(lines)
        if verb == "poll":
            # No notifier on this surface (see the run path's note):
            # a public command must not push to owner channels.  The
            # poll still fetches/stores/scores; stories that clear
            # the bar are reported held, and the scheduled news-poll
            # job (which owns a notifier) is what pushes them.
            report = agent.poll()
            return (f"news poll — {report['polled']} new stories stored "
                    f"({report['held']} undelivered, "
                    f"{report['archived']} archived low-interest); "
                    f"interest: {report['interest']}; "
                    f"sources: {len(report.get('sources_ok') or [])}/"
                    f"{report.get('sources_tried', 0)} feeds answered")
        if verb == "brief":
            report = agent.brief()
            if not report["ok"]:
                return "nothing new — no stories held right now."
            return (f"news — latest {report['items']} stories\n\n"
                    f"{report['digest']}")
        if verb in ("pin", "unpin"):
            topic = tail.split(None, 1)[1].strip() if len(parts) > 1 else ""
            if not topic:
                return f"usage: /news {verb} <topic>"
            profile = (agent.pin(topic) if verb == "pin"
                       else agent.unpin(topic))
            pins = profile["pins"]
            return (f"interest pins: {', '.join(pins) if pins else '(none)'}")
        if verb == "interest":
            profile = agent.interest_profile()
            return ("interest profile\nbeats: " + profile["beats_text"]
                    + "\npins: "
                    + (", ".join(profile["pins"]) or "(none)"))
        if verb == "original":
            # /news original on|off — the original/translated toggle.
            sub = parts[1].strip().lower() if len(parts) > 1 else ""
            if sub in ("on", "off"):
                agent.set_news_translation(
                    show_original=(sub == "on"))
                return (f"news originals: {sub} — translated stories "
                        + ("keep the original headline as a small "
                           "secondary line." if sub == "on" else
                           "show only the translation."))
            st = agent.news_translation()
            return ("news originals: "
                    f"{'on' if st['show_original'] else 'off'} — "
                    "/news original on|off toggles the original "
                    "headline under translated stories.")
        if verb == "target":
            # /news target                → inspect
            # /news target <code>         → on, translating into <code>
            # /news target <code> for <scope> → that user/group's target
            # /news target on|off         → flip, keeping stored target
            from ...llm.languages import language_name, normalize_code

            sub = parts[1].strip().lower() if len(parts) > 1 else ""
            scope = ""
            if len(parts) > 3 and parts[2].lower() == "for":
                scope = " ".join(parts[3:]).strip()
            where = f" for {scope}" if scope else ""
            if sub == "off":
                agent.set_news_translation(enabled=False, scope=scope)
                return (f"news translation{where}: off — digests "
                        "compose from the source text again.")
            if sub == "on":
                st = agent.set_news_translation(enabled=True,
                                                scope=scope)
                code = st["effective_target"]
                return (f"news translation{where}: on → "
                        f"{language_name(code)} ({code}) — stories "
                        "are translated before they're summarized; "
                        "untranslatable stories are labelled, never "
                        "silent.")
            if sub:
                code = normalize_code(sub)
                if not code:
                    return (f"unknown language: {parts[1]} — use a code "
                            "or name like yo, yoruba, fr or en.")
                agent.set_news_translation(enabled=True, target=code,
                                           scope=scope)
                return (f"news translation{where}: on → "
                        f"{language_name(code)} ({code}) — stories "
                        "are translated before they're summarized; "
                        "untranslatable stories are labelled, never "
                        "silent.")
            st = agent.news_translation(scope)
            if not st["enabled"]:
                return (f"news translation{where}: off — /news target "
                        "<code> turns it on (e.g. /news target yo; "
                        "/news target fr for <group> sets a group's).")
            code = st["effective_target"]
            return (f"news translation{where}: on → "
                    f"{language_name(code)} ({code}) — stories are "
                    "translated before they're summarized. "
                    f"Originals: {'on' if st['show_original'] else 'off'} "
                    "(/news original on|off). /news target off turns "
                    "it off.")
        # Wave-83 query verbs (plain words, read-only, no notifier):
        # /news tech | /news headlines [category] | /news search <topic>
        # /news trending [category] | /news sources [category]
        from ..news import _NEWS_ALIASES, FEED_CATEGORIES

        def _render_query(report):
            if not report.get("ok"):
                return f"news: {report.get('error') or 'no answer'}"
            if report.get("clusters") is not None:
                lines = [f"trending — {report['total']} story "
                         "cluster(s), most corroborated first:"]
                for c in report["clusters"][:10]:
                    lines.append(
                        f"  [{c['corroboration']} outlet(s): "
                        f"{', '.join(c['publishers'][:4])}] "
                        f"{c['title'][:90]}\n  {c['url']}")
                return "\n".join(lines)
            if report.get("categories") is not None:
                lines = [f"news sources — {report['feed_count']} "
                         f"feeds in {report['category_count']} "
                         "categories:"]
                for row in report["categories"]:
                    lines.append(
                        f"  {row['category']} ({row['region']}): "
                        + ", ".join(f["name"] for f in row["feeds"]))
                lines.append("try: /news tech · /news nigeria · "
                             "/news search <topic> · /news trending")
                return "\n".join(lines)
            lines = [report.get("text") or "news:"]
            for it in report.get("items") or []:
                corr = (f" · {it['corroboration']} outlets"
                        if it.get("corroboration", 1) > 1 else "")
                lines.append(
                    f"  [{it['publisher'] or it['feed']}] "
                    f"{it['title'][:90]}{corr}\n  {it['url']}")
            if report.get("has_more"):
                lines.append(f"  …{report['total'] - report['count']} "
                             "more held — ask for a bigger page")
            return "\n".join(lines)

        if verb in FEED_CATEGORIES or verb in _NEWS_ALIASES:
            return _render_query(agent.query("headlines",
                                             category=verb))
        if verb in ("headlines", "top", "latest"):
            cat = parts[1] if len(parts) > 1 else ""
            return _render_query(agent.query("headlines",
                                             category=cat))
        if verb == "search":
            topic = tail.split(None, 1)[1].strip() \
                if len(parts) > 1 else ""
            if not topic:
                return "usage: /news search <topic>"
            return _render_query(agent.query("search", query=topic))
        if verb == "trending":
            cat = parts[1] if len(parts) > 1 else ""
            return _render_query(agent.query("trending",
                                             category=cat))
        if verb in ("sources", "categories"):
            cat = parts[1] if len(parts) > 1 else ""
            return _render_query(agent.query(verb, category=cat))
        if verb == "run" or verb == "briefing":
            cap = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
            report = agent.run(cap)
            if not report["ok"]:
                errs = "; ".join(report["errors"][:3])
                return f"news run got nothing readable ({report['items']} items)" + (f" — {errs}" if errs else "")
            # No seen-marking here (F6): agent.run() digests through
            # brief(), which already records these stories as
            # delivered in the news ledger — and the briefing slots
            # read that same ledger, so this run's stories can't
            # repeat as "fresh news" in the next slot.  (The retired
            # pulse seen-marker used to need a manual sync here.)
            tried = report.get("sources_tried", 0)
            ok_srcs = report.get("sources_ok") or []
            src_line = (f"sources: {len(ok_srcs)}/{tried} feeds answered "
                        f"({', '.join(ok_srcs[:12])}"
                        f"{'…' if len(ok_srcs) > 12 else ''})")
            stood = report.get("stood_down") or []
            stood_line = ("\n(standing down unhealthy feeds, skipped this "
                          f"run: {', '.join(stood)})" if stood else "")
            # FULL digest — no [:3000] cut; the gateway chunks it losslessly.
            return (f"news digest — {report['items']} new items (of {report['fresh']} fresh)\n{src_line}{stood_line}\n\n{report['digest']}")
        return ("usage: /news [run [n]|briefing|poll|brief|status|"
                "<category> (tech, nigeria, world…)|"
                "search <topic>|trending [category]|"
                "sources [category]|"
                "interest|pin <topic>|unpin <topic>|"
                "target [<code>|on|off] [for <scope>]|"
                "original [on|off]]")

    # ── pulse / briefings ──────────────────────────────────────────────
    def _control_pulse(self, tail: str, chat_key: str = "", message=None) -> str:
        """Briefing slots: health, editable config, runs. Never raises.

        /pulse                → status (HEALTH: last/next/stale/model)
        /pulse status [slot]  → health render + run/catch-up buttons
        /pulse config [slot]  → EDITABLE settings + edit buttons
                                (steppers/toggles that actually edit)
        /pulse set <slot> time 07:00 [timezone]
        /pulse set <slot> timezone Africa/Lagos
        /pulse set owner timezone Africa/Lagos
        /pulse voice <slot> on|off · /pulse on|off <slot>
        /pulse add <name> <time> [timezone] [voice]
        /pulse remove <slot> · /pulse rename <slot> <name>
        /pulse policy skip|catchup|window:6
        /pulse run [slot|all] · /pulse catchup [slot|all]
        /pulse ensure · /pulse stories [batch] [page]
        Anchor verbs (the timezone anchor behind the slots, via the
        ``pulses`` brain tool): /pulse anchor|confirm|drift|adopt.

        Status and config are different renders from different
        functions (wave-14 root-cause fix: they used to share one
        renderer, so both buttons answered identically).  The
        command truth lives in ``morning_pulse.handle_pulse_command``
        so chat, CLI and buttons can never drift apart.
        """
        try:
            parts = (tail or "").split()
            verb = parts[0].lower() if parts else "status"

            if verb in ("anchor", "confirm", "drift", "adopt"):
                action = "status" if verb == "anchor" else verb
                try:
                    outcome = self.context.tools.call(
                        "pulses", action=action, target="")
                except Exception as exc:  # noqa: BLE001
                    return f"pulses {action} failed: {type(exc).__name__}: {exc}"
                if not getattr(outcome, "ok", False):
                    error = getattr(outcome, "error", None)
                    text = getattr(error, "message", None) or str(error)
                    return f"pulses {action} failed: {text}"
                value = getattr(outcome, "value", None)
                if isinstance(value, str):
                    return value or "pulses returned nothing."
                return str(value) if value is not None else (
                    "pulses returned nothing.")

            if verb == "stories":
                from ...social.chat.tgbot_buttons import actionable
                from ..morning_pulse import story_page_render

                batch = "latest"
                page = 1
                for tok in parts[1:]:
                    if tok.isdigit():
                        page = int(tok)
                    elif tok != "stories":
                        batch = tok
                render = story_page_render(self.context, batch, page)
                if render is None:
                    return ("no pageable story list — either none was "
                            "delivered in the last week, or that list "
                            "has expired. The next briefing brings a "
                            "fresh one.")
                return actionable(render["text"], render["buttons"],
                                  session="pulse-stories",
                                  session_edit=True)

            from ..morning_pulse import handle_pulse_command

            _is_owner = True if message is None else self._is_operator(message)
            _is_admin = bool(message is not None and self._group_key_or_none(message) and self._group_admin_ok(message))
            result = handle_pulse_command(
                self.context, tail or "", chat_key=chat_key or "",
                actor_id=str(getattr(message, "sender_id", "") or ""),
                is_owner=bool(_is_owner), is_group_admin=_is_admin)
            if result.get("buttons"):
                from ...social.chat.tgbot_buttons import actionable

                return actionable(result["text"], result["buttons"],
                                  session=result.get("session", ""),
                                  session_edit=bool(
                                      result.get("session")))
            return result["text"]
        except Exception as exc:  # noqa: BLE001 — command never raises
            return f"pulse error: {exc}"

    # ── always-on research ───────────────────────────────────────────────────
    def _control_research(self, tail: str, chat_key: str = "",
                          message: Any = None) -> str:
        from ..features import feature_enabled
        from ..news import NewsAgent  # noqa: F401 - keeps imports local & symmetric
        from ..notifier import Notifier
        from ..researcher import DOMAINS, ResearchAgent

        if not feature_enabled(self.context, "research"):
            return "research is off. /features research on"
        parts = (tail or "").split()
        verb = parts[0].lower() if parts else "status"
        if verb in {"from", "ask", "docs", "done", "clear"}:
            return self._research_grounded(verb, parts[1:], chat_key, message)
        agent = ResearchAgent(self.context, notifier=Notifier(self.context, self.gateway))
        if verb == "status":
            counts: dict[str, int] = {}
            try:
                from ...storage.rowstore import attached_rows
                log = attached_rows(self.context.db, "research_log")
                if log is not None:
                    for r in log.all():
                        key = str(r.get("domain"))
                        counts[key] = counts.get(key, 0) + 1
                else:
                    for row in self.context.db.query("SELECT domain, COUNT(*) AS n FROM research_log GROUP BY domain"):
                        counts[str(row.get("domain"))] = int(row.get("n", 0))
            except Exception as exc:  # noqa: BLE001
                record_failure("runtime_live._control_research", exc)
            lines = [f"research feature: on — domains: {', '.join(sorted(DOMAINS))}"]
            lines.append(f"stored digests: {sum(counts.values())}" +
                         (f" ({', '.join(f'{d} {n}' for d, n in sorted(counts.items()))})" if counts else ""))
            lines.append(f"background loop: {'running' if agent.loop_running() else 'idle'}")
            return "\n".join(lines)
        if verb == "run":
            domain = parts[1] if len(parts) > 1 and parts[1] in DOMAINS else None
            # (slice 37) a research cycle runs as a background chat job;
            # the job sees the stage and stops before the cycle.
            from ...core.jobs import job_hooks

            report, cancelled = job_hooks()
            if cancelled():
                return "🛑 stopped — research cycle not started."
            report(f"research: running a cycle"
                   f"{f' on {domain}' if domain else ''}…")
            result = agent.run_cycle(domain)
            if not result.get("ok"):
                return f"research failed: {result.get('error')}"
            return (
                f"researched ({result['domain']} / {result.get('researcher', '?')}): {result['topic']}\n"
                f"suggestion: {result['suggestion']}\n"
                f"score: {result.get('score', 0):.2f} → {result.get('status', '?')}\n"
                f"({result.get('seconds', 0)}s — {self._status_note(result.get('status'))})"
            )
        if verb in {"ideas", "queue", "pending"}:
            n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 5
            rows = agent.list_proposals(limit=n)
            from ...social.chat.tgbot_buttons import actionable

            if not rows:
                return actionable(
                    "no proposals yet.",
                    [[("🔬 Run research", "research run")]],
                    session="research")
            lines = [f"top proposals ({len(rows)}):"]
            for row in rows:
                lines.append(
                    f"· {row['id'][:8]}  {row['score']:.2f}  [{row['status']}] "
                    f"{row['domain']} — {str(row['topic'])[:52]}\n"
                    f"  {str(row['suggestion'])[:120]}"
                )
            # Approve/deny ride as DECLARED buttons (presentation
            # architecture) — the latest proposal is the buttons'
            # target; a specific one still takes its printed id
            # typed, exactly as the rows show it.
            return actionable(
                "\n".join(lines),
                [[("✅ Approve latest", "research approve latest"),
                  ("❌ Deny latest", "research deny latest")]])
        if verb == "approve" and len(parts) > 1:
            return agent.approve(parts[1])
        if verb == "deny" and len(parts) > 1:
            return agent.deny(parts[1])
        if verb == "history":
            n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 5
            if self.context.db is None:
                return "no database attached — research history only lives in the full runtime"
            from ...storage.rowstore import attached_rows
            log = attached_rows(self.context.db, "research_log")
            if log is not None:
                all_rows = log.all()
                all_rows.sort(key=lambda r: r.get("created_at") or 0,
                              reverse=True)
                cols = ("id", "domain", "topic", "score", "status",
                        "created_at")
                rows = [{k: r.get(k) for k in cols}
                        for r in all_rows[:max(1, min(n, 20))]]
            else:
                rows = self.context.db.query(
                    "SELECT id, domain, topic, score, status, created_at FROM research_log "
                    "ORDER BY created_at DESC LIMIT ?", (max(1, min(n, 20)),))
            if not rows:
                return "no research history yet"
            lines = ["recent research:"]
            for row in rows:
                lines.append(
                    f"· {row['id'][:8]}  {float(row.get('score') or 0):.2f}  "
                    f"[{row.get('status', 'pending')}] {row['domain']} — "
                    f"{str(row.get('topic'))[:56]}"
                )
            return "\n".join(lines)
        return ("usage: /research [run [lifestyle|tech|cyber]|status|ideas [n]|approve <id|latest>|deny <id|latest>|history [n]]\n"
                "grounded: /research from [paths] | /research ask <question> | /research docs | /research done")

    def _control_web_research(self, tail: str, *, chat_key: str = "",
                              chat: Any = None) -> str:
        """``/research`` — ad-hoc web research + loop management.

        Bare topic (or ``run <topic>``) → one-shot swarm research on the
        topic, brief back in chat. Loop-management verbs (status, ideas,
        run <domain>, approve, …) delegate to the research loop handler.
        """
        from ..features import feature_enabled
        if not feature_enabled(self.context, "research"):
            return "research is off. /features research on"
        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        loop_verbs = {"status", "ideas", "queue", "pending", "approve",
                      "deny", "history", "from", "ask", "docs", "done",
                      "clear"}
        if verb in loop_verbs:
            return self._control_research(tail, chat_key=chat_key)
        if verb == "run":
            # "run <domain>" → loop cycle; "run <free topic>" → ad-hoc.
            from ..researcher import DOMAINS
            if not rest or rest.lower() in DOMAINS:
                return self._control_research(tail, chat_key=chat_key)
            topic = rest
        elif verb:
            topic = (tail or "").strip()
        else:
            return ("research what? /research <topic> — e.g. "
                    "/research agent coding")
        try:
            from ..research_digest import ResearchPipeline
            result = ResearchPipeline.run(topic, self.context)
        except Exception as exc:  # noqa: BLE001 - honest failure, not silence
            return f"research failed: {type(exc).__name__}: {exc}"
        brief = (result.get("brief") or "").strip()
        if brief:
            # Format sweep phase 3: the research brief bypasses the
            # funnel, so it wears the frame here ("research" — the
            # same head the funnel uses for the short path).
            return self._send_long_checked(
                chat.platform, chat, brief[:6000],
                title="research",
                frame_title="research") if chat is not None else brief
        n_find = len((result.get("report") or {}).get("findings") or [])
        if n_find:
            return f"researched {topic!r}: {n_find} findings, brief empty."
        return (f"no solid findings on {topic!r} — the swarm came back "
                f"empty. Try rephrasing or a narrower topic.")

    # ── source-grounded research (per-chat document sessions) ──────────────

    #: mime types treated as groundable documents (besides kind == "document"
    #: attachments and text/*)
    _GROUNDED_DOC_MIMES = frozenset({
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.oasis.opendocument.text",
        "application/epub+zip",
        "application/json",
        "application/rtf",
        "text/csv",
    })

    #: extensions treated as groundable documents when the mime is missing
    _GROUNDED_DOC_EXTS = frozenset({
        ".pdf", ".txt", ".md", ".markdown", ".rst", ".rtf",
        ".doc", ".docx", ".odt", ".epub",
        ".html", ".htm", ".csv", ".tsv", ".json",
    })

    def _grounded_store(self):
        """Chat-bound grounded session store, created lazily per runtime."""
        store = getattr(self, "_grounded_sessions", None)
        if store is None:
            from pathlib import Path

            from ...research.grounded_store import GroundedSessionStore

            settings = getattr(self.context, "settings", None)
            resolve = getattr(settings, "resolve", None)
            root = resolve("grounded") if callable(resolve) else Path("data/grounded")
            store = GroundedSessionStore(root)
            self._grounded_sessions = store
        return store

    @staticmethod
    def _is_groundable_media(m: Any) -> bool:
        path = getattr(m, "path", None)
        if not path:
            return False
        if getattr(m, "kind", "") == "document":
            return True
        mime = (getattr(m, "mime", "") or "").lower()
        if mime.startswith("text/") or mime in RuntimeLiveMixin._GROUNDED_DOC_MIMES:
            return True
        from pathlib import Path

        return Path(str(path)).suffix.lower() in RuntimeLiveMixin._GROUNDED_DOC_EXTS

    def _research_grounded(self, verb: str, args: list[str],
                           chat_key: str, message: Any) -> str:
        """/research from|ask|docs|done — source-grounded Q&A over chat documents."""
        from ...research.grounded import GroundedError

        store = self._grounded_store()
        if verb == "from":
            return self._grounded_from(store, args, chat_key, message)
        if verb in ("done", "clear"):
            store.drop(chat_key)
            return "grounded session cleared — documents removed."
        session = store.get(chat_key)
        if session is None:
            return ("no grounded session for this chat yet — "
                    "attach documents with /research from first.")
        if verb == "docs":
            docs = store.list_docs(chat_key)
            if not docs:
                return "grounded session is empty — /research from to add documents."
            lines = [f"grounded documents ({len(docs)}):"]
            lines.extend(f"· {d['doc_id']} — {d['title']}" for d in docs)
            return "\n".join(lines)
        # ask
        question = " ".join(args).strip()
        if not question:
            return "usage: /research ask <question>"
        try:
            answer = session.ask(question, context=self.context)
        except GroundedError as exc:
            return f"grounded research failed: {exc}"
        return answer.render()

    def _grounded_from(self, store: Any, args: list[str],
                       chat_key: str, message: Any) -> str:
        """Ingest the triggering message's document attachments and/or tail
        file paths into the chat-bound grounded session."""
        from pathlib import Path

        from ...research.grounded import GroundedError

        media_docs = []
        if message is not None:
            for m in (getattr(message, "media", None) or []):
                if self._is_groundable_media(m):
                    media_docs.append(m)
        path_args = [a for a in args if Path(a).is_file()]
        if not media_docs and not path_args:
            return ("nothing to ground on — attach a document to the message "
                    "or pass file paths: /research from <path> ...")

        titles: list[str] = []
        errors: list[str] = []
        jobs: list[tuple[str, str, str]] = []  # (filename, source path, mime)
        for m in media_docs:
            jobs.append((getattr(m, "name", "") or Path(str(m.path)).name,
                         str(m.path), getattr(m, "mime", "") or ""))
        for p in path_args:
            jobs.append((Path(p).name, p, ""))

        for filename, source, mime in jobs:
            try:
                data = Path(source).read_bytes()
            except OSError as exc:
                errors.append(f"{filename}: unreadable ({exc})")
                continue
            try:
                store.add_upload(chat_key, data, filename, mime=mime)
            except (GroundedError, ValueError) as exc:
                errors.append(f"{filename}: {exc}")
                continue
            titles.append(filename)

        if not titles:
            detail = "; ".join(errors[:3])
            return "couldn't ingest any documents" + (f": {detail}" if detail else ".")
        reply = (f"grounded on {len(titles)} document(s): {', '.join(titles)}. "
                 f"Ask with /research ask <question>")
        if errors:
            reply += f" ({len(errors)} failed: " + "; ".join(errors[:2]) + ")"
        return reply

    # ── finance: the native-TA FinancialExpert ─────────────────────────────
    def _control_finance(self, tail: str, chat_key: str) -> str:
        """Conversational finance over free market data.

        /finance quote <symbol> [market]
        /finance analyze <symbol> [market] [timeframe]
        /finance signal <symbol> [market]
        /finance idea <symbol> [market] [--profile default|aggressive|conservative]
        /finance backtest <symbol> [market] [--profile P] [--strategy NAME]
        /finance strategies — the native strategy zoo
        /finance compare <sym1,sym2,..> [market]
        /finance watch <symbol> <above|below> <price> [market]
        /finance doctor
        /finance macro — live DXY / US10Y wind + desk equity
        """
        from ...integrations import sentinel_bridge as bridge
        from ..financial_expert import FinancialExpert

        parts = (tail or "").strip().split(None, 1)
        verb = parts[0].lower() if parts else ""
        rest = parts[1] if len(parts) > 1 else ""

        def _usage() -> str:
            return (
                "/finance quote <symbol> [market] — spot price, no engine\n"
                "/finance analyze <symbol> [market] [timeframe] — regime + bias\n"
                "/finance signal <symbol> [market] — directional call\n"
                "/finance idea <symbol> [market] [--profile P] — full trade plan\n"
                "/finance backtest <symbol> [market] [--profile P] [--strategy NAME]\n"
                "/finance strategies — list the strategy zoo\n"
                "/finance compare <s1,s2,..> [market]\n"
                "/finance watch <symbol> <above|below> <price> [market] — price alert\n"
                "/finance doctor — integration health\n"
                "/finance macro — live DXY / US10Y wind + desk equity\n"
                "markets: crypto (default) | forex | stocks")

        if verb in ("", "help"):
            return _usage()

        def _market(args: list[str], default: str = "crypto") -> tuple[str, list[str]]:
            if args and args[-1].lower() in ("crypto", "forex", "stocks"):
                return args[-1].lower(), args[:-1]
            return default, args

        try:
            if verb == "doctor":
                return bridge.doctor().summary_text()

            if verb == "macro":
                return FinancialExpert(self.context).macro_report().summary_text()

            if verb == "strategies":
                rows = FinancialExpert(self.context).strategies()
                lines = ["strategy zoo (native, no submodule needed):"]
                for r in rows:
                    params = ", ".join(f"{k}={v}"
                                       for k, v in r["params"].items())
                    lines.append(f"  {r['name']:15s} [{r['kind']:9s}] "
                                 f"{r['blurb']} ({params})")
                return "\n".join(lines)

            if verb == "quote":
                toks = rest.split()
                if not toks:
                    return "usage: /finance quote <symbol> [market]"
                market, toks = _market(toks)
                q = FinancialExpert(self.context).quote(toks[0], market)
                if not q:
                    return f"no quote for {toks[0]} [{market}]"
                chg = q.get("change_pct_24h")
                chg_s = f" ({chg:+.2f}% 24h)" if isinstance(chg, (int, float)) else ""
                return (f"{q['symbol']} {q['price']:,.2f} "
                        f"{q.get('currency', '')}{chg_s} — via {q['source']}")

            if verb in ("analyze", "signal", "backtest"):
                toks = rest.split()
                if not toks:
                    return f"usage: /finance {verb} <symbol> [market] [timeframe]"
                market, toks = _market(toks)
                symbol = toks[0]
                expert = FinancialExpert(self.context)
                if verb == "analyze":
                    tf = toks[1] if len(toks) > 1 else "1h"
                    return expert.analyze(symbol, market, timeframe=tf).summary_text()
                if verb == "signal":
                    return expert.signal(symbol, market).summary_text()
                profile = "default"
                strategy = None
                for flag, slot in (("--profile", "profile"),
                                   ("--strategy", "strategy")):
                    if flag in toks:
                        try:
                            val = toks[toks.index(flag) + 1]
                        except IndexError:
                            val = None
                        if slot == "profile":
                            profile = val or profile
                        else:
                            strategy = val
                return expert.backtest(symbol, market, strategy=strategy,
                                       profile=profile).summary_text()

            if verb == "idea":
                toks = rest.split()
                if not toks:
                    return "usage: /finance idea <symbol> [market] [--profile P]"
                profile = "default"
                if "--profile" in toks:
                    i = toks.index("--profile")
                    try:
                        profile = toks[i + 1]
                    except IndexError:  # noqa: E103 - missing --profile value keeps default
                        pass
                    toks = toks[:i] + toks[i + 2:]
                market, toks = _market(toks)
                if not toks:
                    return "usage: /finance idea <symbol> [market] [--profile P]"
                return FinancialExpert(self.context).trade_idea(
                    toks[0], market, profile=profile).summary_text()

            if verb == "compare":
                toks = rest.split()
                if not toks:
                    return "usage: /finance compare <s1,s2,..> [market]"
                market, toks = _market(toks)
                symbols = [s.strip() for s in " ".join(toks).split(",") if s.strip()]
                if not symbols:
                    return "usage: /finance compare <s1,s2,..> [market]"
                return FinancialExpert(self.context).compare(symbols, market).summary_text()

            if verb == "watch":
                toks = rest.split()
                # /finance watch BTC below 60000 [crypto]
                if len(toks) < 3:
                    return "usage: /finance watch <symbol> <above|below> <price> [market]"
                market, toks = _market(toks)
                symbol, direction, price_s = toks[0], toks[1].lower(), toks[2]
                if direction not in ("above", "below"):
                    return "usage: /finance watch <symbol> <above|below> <price> [market]"
                try:
                    price = float(price_s.replace(",", ""))
                except ValueError:
                    return f"not a price: {price_s!r}"
                op = "gt" if direction == "above" else "lt"
                res = FinancialExpert(self.context).watch_price(
                    symbol, market,
                    condition={"op": op, "field": "value", "value": price},
                    name=f"{symbol.upper()} {direction} {price:,.4g}")
                if not res.get("ok"):
                    return f"couldn't create the alert: {res}"
                w = res["watcher"]
                return (f"watching {symbol.upper()} [{market}] — alert when "
                        f"price goes {direction} {price:,.4g} "
                        f"(watcher {w.get('id')}). {res.get('echo', '')}".strip())
        except bridge.SentinelUnavailable as exc:
            return str(exc)
        except bridge.SentinelError as exc:
            return f"finance error: {exc}"
        except Exception as exc:  # noqa: BLE001 - chat must never traceback
            return f"finance error: {exc}"
        return f"unknown /finance verb {verb!r}\n{_usage()}"

    @staticmethod
    def _status_note(status: str) -> str:
        return {
            "notified": "delivered",
            "notified-unlogged": "delivered but not journaled — /research ideas will not show it",
            "pending": "valuable but over the daily cap — queued (see /research ideas)",
            "skipped": "below the quality bar — logged, not delivered",
        }.get(status, "stored")
