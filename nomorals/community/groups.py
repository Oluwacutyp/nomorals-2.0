"""Themed community groups: chat rooms with topics, posts, and membership.

#84 — the Bumble BFF → Geneva pivot signal: 1:1 matching didn't
retain; groups and events do. A themed group is a named room
("Lagos Devs", "Weekend Hikers") with a topic, a member roster, and a
post feed. Groups are community-scoped (not chat-scoped): the same
"Lagos Devs" group is visible from any chat.

Geneva-grade upgrades (mined 2026-10-10):
* **Roles** — owner / admin / member. The creator is owner; roles gate
  announcements, pins, promotions. (Discord/Geneva pattern.)
* **Announcements** — owner/admin posts rendered first, always visible.
* **Pinned posts** — pin/unpin any post; pins render in the show card.
* **Search** — full-text over name/topic, so groups are discoverable.
* **Welcome message + join gate** — a welcome shown on join; an optional
  join question whose answer is recorded (Meetup screening-question pattern).
* **Event linkage** — ``show`` surfaces the group's upcoming events
  (lazy import of events.py: no cycles, no import at module level).
* **Reputation** — per-member reliability from event history (+1 showed,
  −1 no-showed; the real Meetup attendance-guideline pattern).
* **Icebreakers** — quiet-group nudges suggest a random icebreaker prompt.
* **Visibility + directory** — public / unlisted / private. Only
  public groups appear in the directory listing; existing groups
  default to unlisted so nobody is published by surprise.

Isolation: this module imports stdlib + ``nomorals.core`` only —
plus ``nomorals.i18n`` (Wave 7), whose catalogs are static string
data, plus the in-package ``.digest`` organ (itself stdlib + core
only): no owner data crosses that seam in either direction.
No memory, no accounts, no vaults, no connectors — the package
docstring is the law, ``tests/test_community_isolation.py`` the gate.

Chat: ``/cgroup new <name> | <topic>``, ``/cgroup join <group_id>``,
``/cgroup list``, ``/cgroup post <group_id> <text>``,
``/cgroup show <group_id>``, plus ``announce``, ``pin``, ``role``,
``search``, ``events``, ``rep``.
"""

from __future__ import annotations

import json
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from ..core.ids import new_short_id
from ..core.logging_setup import get_logger
from .digest import (
    DEFAULT_RITUALS,
    Ritual,
    RitualScheduler,
    build_digest,
    next_occurrences,
    render_digest,
    render_ritual,
)

_log = get_logger("nomorals.community.groups")

_DATA_DIR = Path.home() / ".devon" / "community" / "themed_groups"
_POSTS_PER_GROUP = 200
_QUIET_DAYS = 7.0

ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_MEMBER = "member"
_ROLES = (ROLE_OWNER, ROLE_ADMIN, ROLE_MEMBER)

#: Directory visibility (group_growth owns the same vocabulary for
#: chat groups; kept as literals here so this module's isolation
#: seam stays exactly as documented above).
VISIBILITY_PUBLIC = "public"
VISIBILITY_UNLISTED = "unlisted"
VISIBILITY_PRIVATE = "private"
VISIBILITIES = (VISIBILITY_PUBLIC, VISIBILITY_UNLISTED,
                VISIBILITY_PRIVATE)
DEFAULT_VISIBILITY = VISIBILITY_UNLISTED


def normalize_visibility(value: Any) -> str:
    """A visibility string, or the unlisted default for junk."""
    v = str(value or "").strip().lower()
    return v if v in VISIBILITIES else DEFAULT_VISIBILITY

_ICEBREAKERS = (
    "What's everyone working on this week? 🚀",
    "Drop one song that's been on repeat for you 🎧",
    "What's the best thing you ate this week? 🍲",
    "Share a photo of your view right now 📸",
    "What's one thing you're looking forward to this month?",
    "Recommend something — book, show, tool, anything 📚",
    "What did you learn this week that surprised you?",
    "Weekend plans? Anyone doing something fun?",
    "Hot take time: what's an unpopular opinion you stand by? 🌶️",
    "What's a small win you had recently? Let's celebrate 🎉",
)


def _sanitize(value: str) -> str:
    # Collision-proof stem: the lossy original merged distinct
    # group ids into one posts/rituals file.  Loaders fall back
    # to the legacy stem; records are group-filtered on load.
    from .department import safe_group_stem

    return safe_group_stem(str(value))


def _legacy_sanitize(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("_") or "group"


# Process-wide locks: the groups registry file is one shared
# document (its mutations serialise briefly — no I/O beyond the
# file itself), while posts/rituals lock per group so parallel
# groups never wait on each other and same-group writers cannot
# lose each other's posts.
_STORE_LOCKS: dict[tuple[str, str], threading.RLock] = {}
_STORE_LOCKS_GUARD = threading.Lock()


def _store_lock(data_dir: Path, key: str) -> threading.RLock:
    ident = (str(data_dir), str(key))
    with _STORE_LOCKS_GUARD:
        lock = _STORE_LOCKS.get(ident)
        if lock is None:
            lock = _STORE_LOCKS[ident] = threading.RLock()
        return lock


def _now() -> float:
    return time.time()


def _default_rituals(group_id: str) -> list[Ritual]:
    """The five default rituals, stamped with the group's id."""
    return [replace(r, group_id=group_id) for r in DEFAULT_RITUALS]


# ── data model ─────────────────────────────────────────────────────────────


@dataclass
class GroupPost:
    """One post in a themed group's feed."""

    id: str
    group_id: str
    author: str
    text: str
    created_at: float = 0.0
    announcement: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GroupPost:
        return cls(
            id=str(data.get("id", "")),
            group_id=str(data.get("group_id", "")),
            author=str(data.get("author", "")),
            text=str(data.get("text", "")),
            created_at=float(data.get("created_at") or 0.0),
            announcement=bool(data.get("announcement", False)),
        )


@dataclass
class ThemedGroup:
    """A themed room: name, topic, members, roles, and a post feed."""

    id: str
    name: str
    topic: str
    members: list[str] = field(default_factory=list)
    created_by: str = ""
    created_at: float = 0.0
    # Geneva-grade fields — all defaulted, old JSON keeps loading fine.
    roles: dict[str, str] = field(default_factory=dict)  # member → owner/admin/member
    welcome: str = ""  # shown to new joiners
    language: str = ""  # i18n locale for membership messages; "" = default
    join_question: str = ""  # optional gate question; answer recorded
    join_answers: dict[str, str] = field(default_factory=dict)
    # Members who joined while a gate question stood and have
    # not answered yet: they are on the roster but cannot post
    # until they answer (the gate gates, it does not decorate).
    # Members who predated the question are never listed here.
    pending_gate: list[str] = field(default_factory=list)
    pinned: list[str] = field(default_factory=list)  # post ids
    joined_at: dict[str, float] = field(default_factory=dict)  # member → join ts
    # Directory visibility: public (listed) / unlisted (reachable
    # by id, never listed — the default, incl. every group stored
    # before this field existed) / private (never listed).
    visibility: str = DEFAULT_VISIBILITY
    blurb: str = ""  # directory blurb, shown when public
    tags: list[str] = field(default_factory=list)  # directory tags

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ThemedGroup:
        roles = {str(k): str(v) for k, v in (data.get("roles") or {}).items()
                 if str(v) in _ROLES}
        return cls(
            id=str(data.get("id", "")),
            name=str(data.get("name", "")),
            topic=str(data.get("topic", "")),
            members=[str(m) for m in (data.get("members") or [])],
            created_by=str(data.get("created_by", "")),
            created_at=float(data.get("created_at") or 0.0),
            roles=roles,
            welcome=str(data.get("welcome", "")),
            language=str(data.get("language", "")),
            join_question=str(data.get("join_question", "")),
            join_answers={str(k): str(v) for k, v in (data.get("join_answers") or {}).items()},
            pending_gate=[str(m) for m in (data.get("pending_gate") or [])],
            pinned=[str(p) for p in (data.get("pinned") or [])],
            joined_at={str(k): float(v) for k, v in (data.get("joined_at") or {}).items()
                       if isinstance(v, (int, float))},
            visibility=normalize_visibility(data.get("visibility")),
            blurb=str(data.get("blurb", ""))[:500],
            tags=[str(t).strip().lower().lstrip("#")[:32]
                  for t in (data.get("tags") or [])
                  if str(t).strip()],
        )

    def role_of(self, member: str) -> str:
        """Effective role; the creator is owner even if roles weren't stored."""
        if member in self.roles:
            return self.roles[member]
        if member and member == self.created_by:
            return ROLE_OWNER
        return ROLE_MEMBER if member in self.members else ""


class GroupStore:
    """Community-wide themed-group registry. JSON files, never raises."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir else _DATA_DIR

    def _groups_path(self) -> Path:
        return self.data_dir / "groups.json"

    def _posts_path(self, group_id: str) -> Path:
        return self.data_dir / f"posts_{_sanitize(group_id)}.json"

    def group_lock(self, group_id: str) -> threading.RLock:
        """The per-group writer lock (ticks hold it across a
        load→post→save sequence for one group)."""
        return _store_lock(self.data_dir, f"group:{group_id}")

    def _read_json(self, path: Path, legacy: Path) -> Any:
        if not path.exists() and legacy != path and legacy.exists():
            path = legacy
        return json.loads(path.read_text(encoding="utf-8"))

    def _load_groups(self) -> list[ThemedGroup]:
        try:
            raw = json.loads(self._groups_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        groups: list[ThemedGroup] = []
        for item in raw if isinstance(raw, list) else []:
            try:
                g = ThemedGroup.from_dict(item)
                if g.id and g.name:
                    groups.append(g)
            except (TypeError, ValueError, AttributeError):
                continue
        return groups

    def _save_groups(self, groups: list[ThemedGroup]) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._groups_path().with_suffix(".tmp")
            tmp.write_text(
                json.dumps([g.to_dict() for g in groups],
                           ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            tmp.replace(self._groups_path())
        except OSError as exc:
            _log.warning("themed-group save failed: %s", exc)

    def _load_posts(self, group_id: str) -> list[GroupPost]:
        try:
            raw = self._read_json(
                self._posts_path(group_id),
                self.data_dir / f"posts_{_legacy_sanitize(group_id)}.json")
        except (OSError, ValueError):
            return []
        posts: list[GroupPost] = []
        for item in raw if isinstance(raw, list) else []:
            try:
                p = GroupPost.from_dict(item)
                # Group filter: legacy shared files never leak.
                if p.id and p.group_id == group_id:
                    posts.append(p)
            except (TypeError, ValueError, AttributeError):
                continue
        return posts

    def _save_posts(self, group_id: str, posts: list[GroupPost]) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._posts_path(group_id).with_suffix(".tmp")
            tmp.write_text(
                json.dumps([p.to_dict() for p in posts],
                           ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            tmp.replace(self._posts_path(group_id))
        except OSError as exc:
            _log.warning("group-posts save failed: %s", exc)

    def _rituals_path(self, group_id: str) -> Path:
        return self.data_dir / f"rituals_{_sanitize(group_id)}.json"

    def load_rituals(self, group_id: str) -> list[Ritual]:
        """Rituals for a group — the saved set, or the defaults when
        none was saved yet. A corrupt file (or all-bad rows) degrades
        to the defaults; never raises."""
        try:
            raw = self._read_json(
                self._rituals_path(group_id),
                self.data_dir
                / f"rituals_{_legacy_sanitize(group_id)}.json")
        except (OSError, ValueError):
            return _default_rituals(group_id)
        rituals: list[Ritual] = []
        for item in raw if isinstance(raw, list) else []:
            try:
                r = Ritual.from_dict(item)
                if r.name and r.group_id in ("", group_id):
                    rituals.append(r)
            except (TypeError, ValueError, AttributeError):
                continue
        return rituals or _default_rituals(group_id)

    def save_rituals(self, group_id: str, rituals: list[Ritual]) -> None:
        """Atomic save (tmp+replace, same shape as _save_posts).
        Never raises."""
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._rituals_path(group_id).with_suffix(".tmp")
            tmp.write_text(
                json.dumps([r.to_dict() for r in rituals],
                           ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            tmp.replace(self._rituals_path(group_id))
        except OSError as exc:
            _log.warning("group-rituals save failed: %s", exc)

    def system_post(self, group_id: str, text: str) -> GroupPost | None:
        with self.group_lock(group_id):
            """Post as Devon herself — the ritual delivery path. Bypasses
            the membership check (Devon is not a member of themed groups);
            same atomic save and 200-post cap as post(). The member-post
            guard is untouched. Never raises."""
            text = (text or "").strip()
            if not text:
                return None
            group = self.get(group_id)
            if group is None:
                return None
            p = GroupPost(
                id="post_" + new_short_id(),
                group_id=group_id,
                author="Devon",
                text=text[:2000],
                created_at=_now(),
            )
            posts = self._load_posts(group_id)
            posts.append(p)
            self._save_posts(group_id, posts[-_POSTS_PER_GROUP:])
            return p

    def _mutate(self, group_id: str, fn) -> ThemedGroup | None:
        with _store_lock(self.data_dir, "__groups__"):
            """Load → apply fn(group) → save → return group, or None."""
            groups = self._load_groups()
            for g in groups:
                if g.id == group_id:
                    try:
                        fn(g)
                    except Exception as exc:  # noqa: BLE001 — mutation must not blow up
                        _log.warning("group mutation failed: %s", exc)
                        return None
                    self._save_groups(groups)
                    return g
            return None

    # ── groups ─────────────────────────────────────────────────────────

    def create_group(self, name: str, topic: str, created_by: str = "",
                     visibility: str = DEFAULT_VISIBILITY) -> ThemedGroup | None:
        with _store_lock(self.data_dir, "__groups__"):
            """Create a themed room. Returns None when the name is empty."""
            name = (name or "").strip()
            if not name:
                return None
            now = _now()
            group = ThemedGroup(
                id="grp_" + new_short_id(),
                name=name[:80],
                topic=(topic or "").strip()[:200],
                members=[created_by] if created_by else [],
                created_by=created_by,
                created_at=now,
                roles={created_by: ROLE_OWNER} if created_by else {},
                joined_at={created_by: now} if created_by else {},
                visibility=normalize_visibility(visibility),
            )
            groups = self._load_groups()
            groups.append(group)
            self._save_groups(groups)
            return group

    def get(self, group_id: str) -> ThemedGroup | None:
        for g in self._load_groups():
            if g.id == group_id:
                return g
        return None

    def list_groups(self) -> list[ThemedGroup]:
        return sorted(self._load_groups(), key=lambda g: g.created_at)

    def search(self, query: str) -> list[ThemedGroup]:
        """Full-text search over group names and topics.

        This is the members' own discovery (it finds unlisted
        groups you were told about); the public directory is
        :meth:`directory_groups`, which respects visibility."""
        q = (query or "").strip().lower()
        if not q:
            return self.list_groups()
        return [g for g in self._load_groups()
                if q in g.name.lower() or q in g.topic.lower()]

    def directory_groups(self, query: str = "",
                         tag: str = "") -> list[ThemedGroup]:
        """The public directory: ONLY public groups, optionally
        filtered by a name/topic/blurb query and/or a tag.
        Unlisted and private groups never appear here."""
        q = (query or "").strip().lower()
        want_tag = (tag or "").strip().lower().lstrip("#")
        out = []
        for g in self._load_groups():
            if normalize_visibility(g.visibility) != VISIBILITY_PUBLIC:
                continue
            if want_tag and want_tag not in g.tags:
                continue
            if q and q not in g.name.lower() \
                    and q not in g.topic.lower() \
                    and q not in g.blurb.lower() \
                    and not any(q in t for t in g.tags):
                continue
            out.append(g)
        return sorted(out, key=lambda g: (-len(g.members),
                                          g.name.lower()))

    def set_visibility(self, group_id: str, actor: str,
                       visibility: str) -> bool:
        """Set directory visibility. Owner/admin only; an invalid
        value refuses (returns False) rather than silently
        unlisting a public group."""
        vis = str(visibility or "").strip().lower()
        if vis not in VISIBILITIES:
            return False
        outcome = {"ok": False}

        def _set(g: ThemedGroup) -> None:
            if g.role_of(actor) in (ROLE_OWNER, ROLE_ADMIN):
                g.visibility = vis
                outcome["ok"] = True

        return self._mutate(group_id, _set) is not None and outcome["ok"]

    def set_directory_listing(self, group_id: str, actor: str, *,
                              blurb: str | None = None,
                              tags: list[str] | None = None) -> bool:
        """Set the directory blurb/tags. Owner/admin only."""
        outcome = {"ok": False}

        def _set(g: ThemedGroup) -> None:
            if g.role_of(actor) in (ROLE_OWNER, ROLE_ADMIN):
                if blurb is not None:
                    g.blurb = str(blurb).strip()[:500]
                if tags is not None:
                    g.tags = [str(t).strip().lower().lstrip("#")[:32]
                              for t in tags if str(t).strip()]
                outcome["ok"] = True

        return self._mutate(group_id, _set) is not None and outcome["ok"]

    def join_group(self, group_id: str, member: str, answer: str = "") -> str | None:
        """Add a member. Returns the welcome text (or gate question), or None.

        Returning None means the group doesn't exist / member empty /
        the group is private and the member is not already in it
        (private means invite-only: an owner/admin adds people with
        :meth:`add_member`; knowing the id is not an invitation).
        When the group has a join question, the member is added and
        the question is returned so the chat layer can ask it; until
        they answer via :meth:`answer_join_question` they sit in
        ``pending_gate`` and :meth:`post` refuses them.
        """
        if not member:
            return None
        result: dict[str, Any] = {}

        def _add(g: ThemedGroup) -> None:
            if (normalize_visibility(g.visibility)
                    == VISIBILITY_PRIVATE
                    and member not in g.members):
                result["refused_private"] = True
                return
            is_new = member not in g.members
            if is_new:
                g.members.append(member)
                if g.join_question and member not in g.pending_gate:
                    g.pending_gate.append(member)
            if member not in g.roles:
                g.roles[member] = ROLE_MEMBER
            # Onboarding drip anchor: the day-1 message rides the
            # welcome (see _control_cgroup "join"), and later steps
            # are due off this timestamp (/cgroup drip).
            if member not in g.joined_at:
                g.joined_at[member] = _now()
            if answer and g.join_question:
                g.join_answers[member] = answer[:500]
                if member in g.pending_gate:
                    g.pending_gate.remove(member)
            result["welcome"] = g.welcome
            result["question"] = g.join_question
            result["pending"] = member in g.pending_gate
            result["joined_at"] = g.joined_at.get(member, 0.0)

        g = self._mutate(group_id, _add)
        if g is None or result.get("refused_private"):
            return None
        welcome = result.get("welcome") or ""
        question = result.get("question") or ""
        if question and result.get("pending"):
            return f"Welcome! 🎉\n{question}\n(answer with: /cgroup answer {group_id} <your answer>)"
        return f"Welcome! 🎉\n{welcome}" if welcome else "Welcome! 🎉"

    def answer_join_question(self, group_id: str, member: str, answer: str) -> bool:
        """Record a gate answer and lift the posting hold.

        Honest False when nothing was recorded (not a member, no
        gate question, no such group) — this used to return True
        for any existing group, so the chat layer told strangers
        "Answer recorded" for answers it had thrown away."""
        if not member or not (answer or "").strip():
            return False
        outcome = {"ok": False}

        def _ans(g: ThemedGroup) -> None:
            if member in g.members and g.join_question:
                g.join_answers[member] = answer.strip()[:500]
                if member in g.pending_gate:
                    g.pending_gate.remove(member)
                outcome["ok"] = True

        return self._mutate(group_id, _ans) is not None and outcome["ok"]

    def add_member(self, group_id: str, actor: str,
                   member: str) -> bool:
        """Owner/admin adds a member directly — the way into a
        private group.  The added member still faces the join
        gate question before posting, like any joiner."""
        if not member:
            return False
        outcome = {"ok": False}

        def _add(g: ThemedGroup) -> None:
            if g.role_of(actor) not in (ROLE_OWNER, ROLE_ADMIN):
                return
            if member not in g.members:
                g.members.append(member)
                if g.join_question and member not in g.pending_gate:
                    g.pending_gate.append(member)
            g.roles.setdefault(member, ROLE_MEMBER)
            g.joined_at.setdefault(member, _now())
            outcome["ok"] = True

        return self._mutate(group_id, _add) is not None and outcome["ok"]

    def leave_group(self, group_id: str, member: str) -> bool:
        outcome = {"left": False}

        def _leave(g: ThemedGroup) -> None:
            if member in g.members:
                g.members.remove(member)
                g.roles.pop(member, None)
                g.join_answers.pop(member, None)
                g.joined_at.pop(member, None)
                if member in g.pending_gate:
                    g.pending_gate.remove(member)
                outcome["left"] = True

        g = self._mutate(group_id, _leave)
        return g is not None and outcome["left"]

    def set_language(self, group_id: str, language: str,
                     actor: str = "") -> bool:
        """Set the group's i18n locale for membership messages.

        The tag is stored normalized (``pt_br`` → ``pt-BR``); an
        unusable tag clears the setting back to the default.
        Returns False when the group does not exist.  When an
        ``actor`` is named (the chat layer always names one) only
        the group's owner/admins may change it — this used to be
        open to anyone who knew the group id, member or not.
        """
        from ..i18n.locale import normalize_locale

        outcome = {"ok": False}

        def _lang(g: ThemedGroup) -> None:
            if actor and g.role_of(actor) not in (
                    ROLE_OWNER, ROLE_ADMIN):
                return
            g.language = normalize_locale(language)
            outcome["ok"] = True

        return self._mutate(group_id, _lang) is not None \
            and outcome["ok"]

    def member_groups(self, member: str) -> list[ThemedGroup]:
        """All groups a member belongs to — the warm pool for discovery."""
        return [g for g in self._load_groups() if member in g.members]

    # ── roles ──────────────────────────────────────────────────────────

    def set_role(self, group_id: str, actor: str, member: str,
                 role: str) -> tuple[bool, str]:
        """Promote/demote. Owner-only; the owner can't be demoted."""
        role = (role or "").lower()
        if role not in _ROLES:
            return False, f"role must be one of: {', '.join(_ROLES)}"

        outcome: dict[str, Any] = {"ok": False, "msg": ""}

        def _set(g: ThemedGroup) -> None:
            if g.role_of(actor) != ROLE_OWNER:
                outcome["msg"] = "only the group owner can change roles"
                return
            if member not in g.members:
                outcome["msg"] = f"{member} isn't in this group"
                return
            if member == g.created_by and role != ROLE_OWNER:
                outcome["msg"] = "the founder keeps the owner role"
                return
            g.roles[member] = role
            outcome["ok"] = True
            outcome["msg"] = f"{member} is now {role}"

        if self._mutate(group_id, _set) is None:
            return False, "no such group"
        return outcome["ok"], outcome["msg"] or "role updated"

    def set_welcome(self, group_id: str, actor: str, text: str) -> bool:
        def _w(g: ThemedGroup) -> None:
            if g.role_of(actor) in (ROLE_OWNER, ROLE_ADMIN):
                g.welcome = (text or "").strip()[:500]

        g = self._mutate(group_id, _w)
        return g is not None and g.role_of(actor) in (ROLE_OWNER, ROLE_ADMIN)

    def set_join_question(self, group_id: str, actor: str, text: str) -> bool:
        def _q(g: ThemedGroup) -> None:
            if g.role_of(actor) in (ROLE_OWNER, ROLE_ADMIN):
                g.join_question = (text or "").strip()[:300]
                if not g.join_question:
                    # Gate lifted: nobody stays held by a
                    # question that no longer exists.
                    g.pending_gate = []

        g = self._mutate(group_id, _q)
        return g is not None and g.role_of(actor) in (ROLE_OWNER, ROLE_ADMIN)

    # ── posts ──────────────────────────────────────────────────────────

    def post(self, group_id: str, author: str, text: str,
             announcement: bool = False) -> GroupPost | None:
        with self.group_lock(group_id):
            """Post to a group feed. Author must be a member. Never raises."""
            text = (text or "").strip()
            if not text or not author:
                return None
            group = self.get(group_id)
            if group is None or author not in group.members:
                return None
            if author in group.pending_gate:
                return None  # join gate unanswered — read, don't post
            if announcement and group.role_of(author) not in (ROLE_OWNER, ROLE_ADMIN):
                return None  # announcements are role-gated
            if announcement:
                # Announcements carry the group's semantic marker + lead
                # emoji (group_extras, AA-40): the stored post renders
                # marked in every feed.  Lazy import, same pattern as the
                # events linkage below — no module-level cycle.
                from .group_extras import mark_semantics

                text = mark_semantics(text, "announcement")
            p = GroupPost(
                id="post_" + new_short_id(),
                group_id=group_id,
                author=author,
                text=text[:2000],
                created_at=_now(),
                announcement=announcement,
            )
            posts = self._load_posts(group_id)
            posts.append(p)
            self._save_posts(group_id, posts[-_POSTS_PER_GROUP:])
            return p

    def announce(self, group_id: str, author: str, text: str) -> GroupPost | None:
        """Owner/admin announcement — rendered first in the feed."""
        return self.post(group_id, author, text, announcement=True)

    def pin(self, group_id: str, actor: str, post_id: str) -> bool:
        def _pin(g: ThemedGroup) -> None:
            if g.role_of(actor) not in (ROLE_OWNER, ROLE_ADMIN):
                raise PermissionError("role-gated")
            posts = {p.id for p in self._load_posts(group_id)}
            if post_id in posts and post_id not in g.pinned:
                g.pinned.append(post_id)

        try:
            return self._mutate(group_id, _pin) is not None
        except PermissionError:
            return False

    def unpin(self, group_id: str, actor: str, post_id: str) -> bool:
        def _unpin(g: ThemedGroup) -> None:
            if g.role_of(actor) not in (ROLE_OWNER, ROLE_ADMIN):
                raise PermissionError("role-gated")
            if post_id in g.pinned:
                g.pinned.remove(post_id)

        try:
            return self._mutate(group_id, _unpin) is not None
        except PermissionError:
            return False

    def pinned_posts(self, group_id: str) -> list[GroupPost]:
        group = self.get(group_id)
        if group is None:
            return []
        by_id = {p.id: p for p in self._load_posts(group_id)}
        return [by_id[pid] for pid in group.pinned if pid in by_id]

    def feed(self, group_id: str, limit: int = 20) -> list[GroupPost]:
        return self._load_posts(group_id)[-max(1, limit):]

    def last_post_at(self, group_id: str) -> float:
        posts = self._load_posts(group_id)
        return max((p.created_at for p in posts), default=0.0)

    def quiet_groups(self, days: float = _QUIET_DAYS,
                     now: float | None = None) -> list[ThemedGroup]:
        """Groups with no posts in ``days`` — candidates for a nudge."""
        now = now if now is not None else _now()
        cutoff = now - days * 86400.0
        return [g for g in self._load_groups()
                if g.members and self.last_post_at(g.id) < cutoff]

    def member_activity(self, group_id: str) -> list[tuple[str, int]]:
        """Post counts per member, descending — the group's loudest voices."""
        counts: dict[str, int] = {}
        for p in self._load_posts(group_id):
            counts[p.author] = counts.get(p.author, 0) + 1
        return sorted(counts.items(), key=lambda kv: -kv[1])

    # ── cross-module (lazy, no import cycles) ──────────────────────────

    def upcoming_events(self, group_id: str, limit: int = 5,
                        events_store=None, now: float | None = None) -> list:
        """This group's upcoming events (events.py is the source of truth)."""
        try:
            if events_store is None:
                from .events import EventStore
                events_store = EventStore()
            return events_store.list_events(group_id, upcoming_only=True,
                                            now=now)[:max(1, limit)]
        except Exception:  # noqa: BLE001 — cross-module, never breaks groups
            return []

    def member_reputation(self, member: str, events_store=None,
                          meetups_store=None) -> dict[str, Any]:
        """Reliability score from event history: +1 showed, −1 no-showed.

        The real Meetup attendance-guideline pattern, computed from this
        module's own stores (never owner data).
        """
        shows = 0
        no_shows = 0
        try:
            if events_store is None:
                from .events import EventStore
                events_store = EventStore()
            for ev in events_store._load():
                if ev.rsvps.get(member) != "yes":
                    continue
                if meetups_store is None:
                    from .meetups import MeetupStore
                    meetups_store = MeetupStore()
                arrived = meetups_store.checked_in(ev.id)
                if member in arrived:
                    shows += 1
                elif ev.is_past():
                    no_shows += 1
        except Exception:  # noqa: BLE001
            pass
        score = shows - no_shows
        label = ("🌟 reliable" if score >= 3 else "✅ solid" if score >= 1
                 else "⚠️ flaky" if score <= -1 else "🆕 new")
        return {"member": member, "score": score, "shows": shows,
                "no_shows": no_shows, "label": label}


# ── warm-start discovery ───────────────────────────────────────────────────


def warm_matches(store: GroupStore, member: str,
                 top_n: int = 5) -> list[tuple[str, int]]:
    """People sharing context with ``member`` via common groups.

    Sorted by number of shared groups, descending. The warm pool for
    introductions — meet people through groups you're already in.
    """
    mine = {g.id for g in store.member_groups(member)}
    counts: dict[str, int] = {}
    for g in store.list_groups():
        if g.id in mine:
            for m in g.members:
                if m != member:
                    counts[m] = counts.get(m, 0) + 1
    return sorted(counts.items(), key=lambda kv: -kv[1])[:max(1, top_n)]


def icebreaker(seed: int | None = None) -> str:
    """A random conversation starter for quiet groups."""
    rng = random.Random(seed)
    return rng.choice(_ICEBREAKERS)


# ── rendering ──────────────────────────────────────────────────────────────


def format_group_card(store: GroupStore, group: ThemedGroup,
                      post_limit: int = 5, events_store=None) -> str:
    """God-tier group card: header, roles, pins, announcements, events."""
    from .group_extras import emoji_palette

    g = group
    lead = emoji_palette("announcement", "open")[:1]
    head_emoji = lead[0] if lead else "🏠"
    lines = [f"{head_emoji} **{g.name}**", f"   _{g.topic or 'no topic yet'}_",
             f"   👥 {len(g.members)} members"]
    owners = [m for m in g.members if g.role_of(m) == ROLE_OWNER]
    admins = [m for m in g.members if g.role_of(m) == ROLE_ADMIN]
    if owners:
        lines.append(f"   👑 {', '.join(owners)}")
    if admins:
        lines.append(f"   🛡️ {', '.join(admins[:5])}")
    pins = store.pinned_posts(g.id)
    if pins:
        lines.append("   📌 Pinned:")
        for p in pins[:3]:
            lines.append(f"      {p.author}: {p.text[:100]}")
    events = store.upcoming_events(g.id, events_store=events_store)
    if events:
        lines.append("   📍 Upcoming:")
        for ev in events[:3]:
            when = time.strftime("%a %m-%d %H:%M", time.localtime(ev.starts_at))
            lines.append(f"      {when} — {ev.title} (`{ev.id}`)")
    lines.append("   ── recent ──")
    for p in store.feed(g.id, post_limit):
        mark = "📢" if p.announcement else "·"
        lines.append(f"   {mark} {p.author}: {p.text[:120]}")
    lines.append(f"   `{g.id}`")
    return "\n".join(lines)


# ── chat ─────────────────────────────────────────────────────────────────


def _usage() -> str:
    return (
        "/cgroup new <name> | <topic> · join <group_id> · add <group_id> <member> · list · search <q>\n"
        "/cgroup post <group_id> <text> · announce <group_id> <text>\n"
        "/cgroup show <group_id> · pin <group_id> <post_id> · unpin …\n"
        "/cgroup role <group_id> <member> <owner|admin|member>\n"
        "/cgroup welcome <group_id> <text> · lang <group_id> <locale> · events <group_id>\n"
        "/cgroup visibility <group_id> <public|unlisted|private> · directory [query]\n"
        "/cgroup rep <member> · nudge · discover <member>\n"
        "/cgroup memory <group_id> remember <key> = <value> · recall <key> · "
        "search <query> · list · forget <key> · persona\n"
        "/cgroup digest <group_id> · rituals <group_id> [list|run <name>|enable|disable|add <name> | <HH:MM|DAY HH:MM> | <message>]\n"
        "/cgroup schedule <minutes> <text> · schedule <minutes> channel <id> <text> · posts · devices (AA-18 orchestration)\n"
        "/cgroup poll <group_id> new|vote|close|list · meeting <group_id> new|rsvp|confirm|list\n"
        "/cgroup birthday <group_id> set|list|today · drip <group_id> · emergency <text>\n"
        "/cgroup health <group_id> · quiet <group_id> <text> · voice|say <group_id> <text>\n"
        "/cgroup translate <group_id> <src> <dst> <text> · explain <group_id> <topic>\n"
        "/cgroup sequence <group_id> start|list|cancel\n"
        "/cgroup league [YYYY-QN] · league history — the cross-group liveliness board\n"
        "Also: /cgroup event … · /cgroup meetup … — see events.py / meetups.py."
    )


def _group_message(key: str, grp: ThemedGroup | None, *,
                   count: float | None = None, **params: Any) -> str:
    """Render a membership message from the i18n catalogs (Wave 7).

    The locale is the group's stored ``language`` (default when
    unset).  When a fallback serves — the group's locale has no
    catalog row and a chain relative or the source string served —
    that fact is recorded in the log with both locales named; the
    chat text itself is just the message, as members should see it.
    """
    from ..i18n import translate_detailed

    locale = grp.language if grp is not None else ""
    rendered = translate_detailed(key, locale or None,
                                  count=count, **params)
    if rendered.fell_back or rendered.source != "catalog":
        _log.info("cgroup i18n: %r requested=%s served=%s source=%s",
                  key, rendered.requested_locale,
                  rendered.served_locale, rendered.source)
    return rendered.text


def control_cgroup(tail: str, context=None, chat=None,
                   sender: str = "", sender_id: str = "",
                   *, sender_is_admin: bool | None = None) -> str:
    """Chat entry point for groups + events + meetups. Never raises.

    ``sender_is_admin`` is the platform's word that the sender
    admins this chat (the runtime computes it via its adapter);
    ``/cgroup schedule`` requires it.  None = unknown: the
    schedule verb refuses rather than guessing.
    """
    try:
        return _control_cgroup(tail, context, chat, sender, sender_id,
                               sender_is_admin=sender_is_admin)
    except Exception as exc:  # noqa: BLE001 — chat must never blow up
        _log.warning("cgroup control failed: %s", exc)
        return "Community groups hit a snag — try again."


def _control_memory(store: GroupStore, rest: str, who: str,
                    context: Any) -> str:
    """Group memory + persona (audit gap R2-26): the audit's first
    option — a group-scoped command calling remember_group /
    recall_group and build_persona, inside the existing isolation
    boundary (memory lives under the group's own id, never shared
    across groups). Membership-gated; ``forget`` is owner/admin.
    Never raises."""
    from . import mirroring as _mirroring

    usage = ("Usage: /cgroup memory <group_id> "
             "remember <key> = <value> | recall <key> | "
             "search <query> | list | forget <key> | persona")
    segs = rest.split(None, 1)
    if not segs:
        return usage
    gid = segs[0]
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its memory — "
                f"join it first: /cgroup join {gid}")
    tail = segs[1] if len(segs) > 1 else ""
    parts = tail.split(None, 1)
    verb = parts[0].lower() if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    if verb == "remember":
        key, sep, value = arg.partition("=")
        if not sep or not value.strip():
            # `remember <key> <value>` without `=`.
            fields = arg.split(None, 1)
            key = fields[0] if fields else ""
            value = fields[1] if len(fields) > 1 else ""
        key = key.strip()
        value = value.strip()
        if not key or not value:
            return "Usage: /cgroup memory <group_id> remember <key> = <value>"
        _mirroring.remember_group(gid, key=key, value=value,
                                  author_id=who, author_name=who)
        return f"🧠 Remembered `{key}` for **{g.name}**."
    if verb == "recall":
        key = arg.strip()
        if not key:
            return "Usage: /cgroup memory <group_id> recall <key>"
        found = _mirroring.recall_group(gid, key=key)
        if not found:
            return f"This group never stored `{key}`."
        return f"`{key}`: {found[0]['value']}"
    if verb == "search":
        query = arg.strip()
        if not query:
            return "Usage: /cgroup memory <group_id> search <query>"
        found = _mirroring.recall_group(gid, query=query)
        if not found:
            return f"Nothing in **{g.name}** matches {query!r}."
        lines = [f"🔍 **Matches in {g.name}:**"]
        for row in found[:10]:
            lines.append(f"· `{row['key']}`: {row['value']}")
        return "\n".join(lines)
    if verb == "list":
        found = _mirroring.recall_group(gid)
        if not found:
            return f"**{g.name}** has no stored memory yet."
        lines = [f"🧠 **Memory in {g.name}:**"]
        for row in found[:20]:
            lines.append(f"· `{row['key']}`: {row['value']}")
        return "\n".join(lines)
    if verb == "forget":
        key = arg.strip()
        if not key:
            return "Usage: /cgroup memory <group_id> forget <key>"
        if g.role_of(who) not in ("owner", "admin"):
            return "forgetting a memory is for the group's owner/admin."
        from .group_memory import GroupMemoryStore

        if GroupMemoryStore().forget(gid, key):
            return f"🧠 Forgot `{key}`."
        return f"No such fact `{key}` in **{g.name}**."
    if verb == "persona":
        from .group_memory import GroupMemoryStore
        from .persona import build_persona

        persona = build_persona(GroupMemoryStore(), gid)
        if not persona.has_history:
            return ("This group has no stored history yet — "
                    "remember something first: /cgroup memory "
                    f"{gid} remember <key> = <value>")
        lines = [f"🎭 **{persona.name}** — the assistant for this group."]
        if persona.traits:
            lines.append("How it comes across: "
                         + "; ".join(persona.traits))
        if persona.greeting:
            lines.append(f"Greeting style: {persona.greeting}")
        lines.append(f"Facts ({len(persona.facts)}):")
        for fact in persona.facts[:10]:
            lines.append(f"· `{fact['key']}`: {fact['value']}")
        return "\n".join(lines)
    return usage


def _control_digest(store: GroupStore, rest: str, who: str,
                    context: Any) -> str:
    """Group digest (audit gap R2-29): build_digest over the group's
    own feed — decisions, unanswered questions, mentions of the
    caller. Membership-gated (a digest quotes other members' posts).
    Never raises."""
    usage = "Usage: /cgroup digest <group_id>"
    segs = rest.split(None, 1)
    if not segs:
        return usage
    gid = segs[0]
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can read its digest — "
                f"join it first: /cgroup join {gid}")
    posts = store.feed(gid, limit=_POSTS_PER_GROUP)
    messages = [{"id": p.id, "sender": p.author, "text": p.text,
                 "ts": p.created_at, "reply_to": ""}
                for p in posts]
    digest = build_digest(messages, group_id=gid, group_name=g.name,
                          me=who)
    return render_digest(digest, me=who)


def _control_rituals(store: GroupStore, rest: str, who: str,
                     context: Any) -> str:
    """Group rituals (audit gap R2-29): list / run / enable / disable /
    add over the group's persisted rituals. List is membership-gated;
    run / enable / disable / add post to the whole group, so they are
    owner/admin only. A manual run marks the ritual delivered, so the
    tick does not immediately re-fire it. An added ritual is saved
    through the same store the tick reads, so it fires on its own
    clock. Never raises."""
    from datetime import UTC, datetime

    usage = ("Usage: /cgroup rituals <group_id> [list | run <name> | "
             "enable <name> | disable <name> | add <name> | "
             "<HH:MM | DAY HH:MM> | <message>]")
    segs = rest.split(None, 1)
    if not segs:
        return usage
    gid = segs[0]
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can see its rituals — "
                f"join it first: /cgroup join {gid}")
    tail = segs[1] if len(segs) > 1 else ""
    parts = tail.split(None, 1)
    verb = parts[0].lower() if parts else "list"
    arg = parts[1].strip() if len(parts) > 1 else ""
    rituals = store.load_rituals(gid)
    if verb == "list":
        now = datetime.now(tz=UTC)
        lines = [f"🕯️ Rituals for **{g.name}** —"]
        for r in rituals:
            nxt = r.next_due(now)
            when = nxt.strftime("%a %H:%M UTC") if nxt else "never"
            state = "enabled" if r.enabled else "disabled"
            lines.append(f"• {r.name} ({r.kind}) — {state}, next {when}")
        return "\n".join(lines)
    if verb not in ("run", "enable", "disable", "add"):
        return usage
    if g.role_of(who) not in (ROLE_OWNER, ROLE_ADMIN):
        return (f"Only the group owner or an admin can {verb} a ritual "
                f"in **{g.name}**.")
    if verb == "add":
        return _add_ritual(store, g, arg, rituals, usage)
    match = [r for r in rituals if r.name.lower() == arg.lower()]
    if not match:
        names = ", ".join(r.name for r in rituals)
        return f"No ritual named `{arg}`. Rituals: {names}"
    ritual = match[0]
    if verb == "run":
        text = render_ritual(ritual, datetime.now(tz=UTC))
        if store.system_post(gid, text) is None:
            return f"Could not post `{ritual.name}` to **{g.name}**."
        RitualScheduler(rituals).mark_delivered(ritual)
        store.save_rituals(gid, rituals)
        return f"🕯️ Delivered `{ritual.name}` to **{g.name}**."
    if verb == "enable":
        ritual.enabled = True
        store.save_rituals(gid, rituals)
        return f"`{ritual.name}` enabled for **{g.name}**."
    ritual.enabled = False
    store.save_rituals(gid, rituals)
    return f"`{ritual.name}` disabled for **{g.name}**."


def _add_ritual(store: GroupStore, g: ThemedGroup, arg: str,
                rituals: list[Ritual], usage: str) -> str:
    """Create a custom ritual: ``add <name> | <HH:MM | DAY HH:MM> |
    <message>``. The ``|`` shape is the house style (``/cgroup new
    <name> | <topic>``). A bare time is daily; a leading weekday
    (MO..SU) makes it weekly. The schedule is validated through the
    same ``parse_rrule`` the tick uses, so an added ritual can only
    ever be one that fires. Caller is already admin-gated."""
    from datetime import UTC, datetime

    _WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
    segs = [p.strip() for p in arg.split("|")]
    if len(segs) != 3 or not all(segs):
        return usage
    name, when, template = segs
    existing = [r for r in rituals if r.name.lower() == name.lower()]
    if existing:
        return (f"There's already a ritual named `{existing[0].name}` "
                f"in **{g.name}** — pick another name, or disable the "
                f"old one first.")
    toks = when.split()
    if len(toks) == 1:
        day, clock = "", toks[0]
    elif len(toks) == 2:
        day, clock = toks[0].upper(), toks[1]
    else:
        return (f"couldn't read the time {when!r} — use HH:MM for "
                f"daily, or DAY HH:MM for weekly, e.g. 09:30 or "
                f"FR 16:00.")
    if day and day not in _WEEKDAYS:
        return (f"couldn't read the weekday {toks[0]!r} — use MO, TU, "
                f"WE, TH, FR, SA or SU, e.g. FR 16:00.")
    try:
        hour_s, _, minute_s = clock.partition(":")
        hour, minute = int(hour_s), int(minute_s)
        if not minute_s or not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("hour/minute out of range")
    except ValueError:
        return (f"couldn't read the time {clock!r} — use 24-hour "
                f"HH:MM, e.g. 09:30.")
    if day:
        rrule = (f"FREQ=WEEKLY;BYDAY={day};BYHOUR={hour};"
                 f"BYMINUTE={minute}")
        when_text = f"weekly on {day} at {hour:02d}:{minute:02d} UTC"
    else:
        rrule = f"FREQ=DAILY;BYHOUR={hour};BYMINUTE={minute}"
        when_text = f"daily at {hour:02d}:{minute:02d} UTC"
    ritual = Ritual(name=name, kind="custom", rrule=rrule,
                    template=template, group_id=g.id, enabled=True)
    now = datetime.now(tz=UTC)
    try:
        nxt = next_occurrences(ritual.recurrence, now, 1, start=now)
    except ValueError as exc:
        return f"that schedule never fires: {exc}"
    if not nxt:
        return "that schedule never fires — pick another time."
    rituals.append(ritual)
    store.save_rituals(g.id, rituals)
    when_due = nxt[0].strftime("%a %H:%M UTC")
    return (f"🕯️ Added `{name}` to **{g.name}** — {when_text}, "
            f"next {when_due}.")


# ── group_extras wiring (dead-things revival) ──────────────────────────
#
# group_extras.py shipped a full second group-feature set (polls,
# meetings, birthdays, onboarding drip, emergency broadcast, health
# report, quiet mode, voice both ways, in-group translation) with
# zero callers.  The verbs below are its live paths — each one calls
# the real class/function, persists through its real store, and
# posts results back into the group's own feed where a result
# belongs.  Nothing here re-exports: every verb does the work.

def _extras_store_for(context: Any, kind: str):
    """Poll/Meeting/Birthday store rooted in the deployment's
    community dir when the context carries one."""
    from .group_extras import BirthdayStore, MeetingStore, PollStore

    root = getattr(getattr(context, "settings", None),
                   "community_dir", None)
    cls = {"poll": PollStore, "meeting": MeetingStore,
           "birthday": BirthdayStore}[kind]
    if root:
        sub = {"poll": "polls", "meeting": "meetings",
               "birthday": "birthdays"}[kind]
        return cls(Path(root) / sub)
    return cls()


def _control_poll(store: GroupStore, rest: str, who: str,
                  context: Any) -> str:
    """``/cgroup poll <group_id> new <question> | <opt> | <opt>`` /
    ``vote <group_id> <poll_id> <option>`` / ``close <group_id>
    <poll_id>`` / ``list <group_id>``.  A closed poll posts its
    result into the group feed (the Poll consequence) and reports
    the tally.  Membership-gated; close is owner/admin.  Never
    raises."""
    from .group_extras import emoji_palette, mark_semantics

    usage = ("Usage: /cgroup poll <group_id> new <question> | <opt> | <opt> · "
             "vote <group_id> <poll_id> <option> · close <group_id> <poll_id> · "
             "list <group_id>")
    segs = rest.split(None, 2)
    if len(segs) < 2:
        return usage
    gid, verb = segs[0], segs[1].lower()
    arg = segs[2] if len(segs) > 2 else ""
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its polls — "
                f"join it first: /cgroup join {gid}")
    polls = _extras_store_for(context, "poll")
    if verb == "list":
        mine = polls.load(gid)
        if not mine:
            return f"No polls in **{g.name}** yet."
        lines = [f"🗳️ **Polls in {g.name}:**"]
        for p in mine[-8:]:
            state = "closed" if p.closed else "open"
            lines.append(f"• {p.question} ({state}) — "
                         f"{len(p.votes)} vote(s) · `{p.id}`")
        return "\n".join(lines)
    if verb == "new":
        parts = [p.strip() for p in arg.split("|")]
        if len(parts) < 3 or not all(parts):
            return ("Usage: /cgroup poll <group_id> new <question> | "
                    "<option> | <option> [| <option> …] (at least 2 options)")
        poll = polls.create(gid, parts[0], parts[1:])
        emoji = emoji_palette("announcement", "open")[:1]
        return (f"{mark_semantics('Poll open', 'poll')} "
                f"{emoji[0] if emoji else ''}\n"
                f"**{poll.question}**\n"
                + "\n".join(f"  {i + 1}. {o}" for i, o in
                            enumerate(poll.options))
                + f"\nVote: /cgroup poll vote {gid} {poll.id} <option>")
    if verb == "vote":
        fields = arg.split(None, 1)
        if len(fields) < 2:
            return "Usage: /cgroup poll vote <group_id> <poll_id> <option>"
        poll = polls.get(gid, fields[0])
        if poll is None:
            return f"No poll `{fields[0]}` in **{g.name}**."
        ok, msg = poll.vote(who, fields[1].strip())
        if ok:
            polls.put(poll)
        return ("🗳️ " if ok else "⚠️ ") + msg
    if verb == "close":
        if g.role_of(who) not in (ROLE_OWNER, ROLE_ADMIN):
            return "Only the group owner or an admin can close a poll."
        poll = polls.get(gid, arg.strip())
        if poll is None:
            return f"No poll `{arg.strip()}` in **{g.name}**."

        def _post_result(result: dict[str, Any]) -> str:
            text = (f"🗳️ Poll closed: **{result['question']}**\n"
                    f"Winner: **{result['winner']}** "
                    f"({result['total_votes']} vote(s))\n"
                    + "\n".join(f"  {k}: {v}" for k, v in
                                result["tally"].items()))
            posted = store.system_post(gid, text)
            return posted.id if posted is not None else ""

        result = poll.close(consequence=_post_result)
        polls.put(poll)
        tally = ", ".join(f"{k} {v}" for k, v in result["tally"].items())
        return (f"🗳️ Poll closed — winner: **{result['winner']}** "
                f"({tally}). The result is posted in the feed.")
    return usage


def _control_meeting(store: GroupStore, rest: str, who: str,
                     context: Any) -> str:
    """``/cgroup meeting <group_id> new <title> | <time> | <time>`` /
    ``rsvp <group_id> <meeting_id> <yes|no|maybe>`` /
    ``confirm <group_id> <meeting_id> <time>`` /
    ``list <group_id>``.  Membership-gated; confirm is owner/admin.
    Never raises."""
    usage = ("Usage: /cgroup meeting <group_id> new <title> | <time> | <time> · "
             "rsvp <group_id> <meeting_id> <yes|no|maybe> · "
             "confirm <group_id> <meeting_id> <time> · list <group_id>")
    segs = rest.split(None, 2)
    if len(segs) < 2:
        return usage
    gid, verb = segs[0], segs[1].lower()
    arg = segs[2] if len(segs) > 2 else ""
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its meetings — "
                f"join it first: /cgroup join {gid}")
    meetings = _extras_store_for(context, "meeting")
    if verb == "list":
        mine = meetings.load(gid)
        if not mine:
            return f"No meetings in **{g.name}** yet."
        lines = [f"📅 **Meetings in {g.name}:**"]
        for m in mine[-8:]:
            lines.append(f"• {m.title} — {m.chosen_time or 'TBD'} · "
                         f"`{m.id}`")
        return "\n".join(lines)
    if verb == "new":
        parts = [p.strip() for p in arg.split("|")]
        if len(parts) < 2 or not all(parts):
            return ("Usage: /cgroup meeting <group_id> new <title> | "
                    "<proposed time> [| <proposed time> …]")
        meeting = meetings.create(gid, parts[0], parts[1:])
        return (f"📅 Meeting proposed: **{meeting.title}**\n"
                f"Times: {', '.join(meeting.proposed_times)}\n"
                f"RSVP: /cgroup meeting rsvp {gid} {meeting.id} yes|no|maybe")
    if verb == "rsvp":
        fields = arg.split(None, 1)
        if len(fields) < 2:
            return ("Usage: /cgroup meeting rsvp <group_id> <meeting_id> "
                    "yes|no|maybe")
        meeting = meetings.get(gid, fields[0])
        if meeting is None:
            return f"No meeting `{fields[0]}` in **{g.name}**."
        ok, msg = meeting.rsvp(who, fields[1].strip())
        if ok:
            meetings.put(meeting)
        return ("📅 " if ok else "⚠️ ") + msg
    if verb == "confirm":
        if g.role_of(who) not in (ROLE_OWNER, ROLE_ADMIN):
            return "Only the group owner or an admin can confirm a meeting."
        fields = arg.split(None, 1)
        if len(fields) < 2:
            return ("Usage: /cgroup meeting confirm <group_id> "
                    "<meeting_id> <time>")
        meeting = meetings.get(gid, fields[0])
        if meeting is None:
            return f"No meeting `{fields[0]}` in **{g.name}**."
        ok, msg = meeting.confirm(fields[1].strip())
        if ok:
            meetings.put(meeting)
            store.system_post(gid, meeting.reminder_text())
        return ("📅 " if ok else "⚠️ ") + msg
    return usage


def _control_birthday(store: GroupStore, rest: str, who: str,
                      context: Any) -> str:
    """``/cgroup birthday <group_id> set <member> <MM-DD>`` /
    ``list <group_id>`` (upcoming, 7 days) /
    ``today <group_id>``.  Membership-gated.  Never raises."""

    usage = ("Usage: /cgroup birthday <group_id> set <member> <MM-DD> · "
             "list <group_id> · today <group_id>")
    segs = rest.split(None, 2)
    if len(segs) < 2:
        return usage
    gid, verb = segs[0], segs[1].lower()
    arg = segs[2] if len(segs) > 2 else ""
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its birthdays — "
                f"join it first: /cgroup join {gid}")
    birthdays = _extras_store_for(context, "birthday")
    if verb == "set":
        fields = arg.split()
        if len(fields) != 2:
            return "Usage: /cgroup birthday <group_id> set <member> <MM-DD>"
        try:
            birthdays.set_birthday(gid, fields[0], fields[1])
        except ValueError as exc:
            return f"⚠️ {exc}"
        return f"🎂 Birthday saved for {fields[0]} ({fields[1]})."
    if verb in ("list", "today"):
        import datetime as _dt

        today = _dt.datetime.now().strftime("%m-%d")
        within = 0 if verb == "today" else 7
        upcoming = birthdays.upcoming(gid, within_days=within, today=today)
        if not upcoming:
            return ("No birthdays today." if verb == "today"
                    else "No birthdays in the next 7 days.")
        lines = [f"🎂 **Birthdays in {g.name}:**"]
        for row in upcoming:
            when = ("today" if row["in_days"] == 0
                    else f"in {row['in_days']} day(s)")
            lines.append(f"• {row['member']} — {row['birthday']} ({when})")
        return "\n".join(lines)
    return usage


def _control_drip(store: GroupStore, rest: str, who: str,
                  context: Any) -> str:
    """``/cgroup drip <group_id>`` — the onboarding drip steps due
    for the caller, from their recorded join time.  Day-1 rides the
    welcome on join; day-3 and day-7 are claimed here (and by the
    digest tick, which posts them — see
    :func:`run_themed_group_digest_tick_once`).  Never raises."""
    from .group_extras import OnboardingDrip

    gid = (rest or "").strip().split(None, 1)[0]
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its drip — "
                f"join it first: /cgroup join {gid}")
    joined = g.joined_at.get(who)
    if not joined:
        return ("No join time recorded for you in this group — "
                "leave and rejoin to restart the drip.")
    drip = OnboardingDrip()
    due = drip.due_for(joined)
    if not due:
        return "Nothing due from the onboarding drip yet — check back soon. 👋"
    lines = [f"👋 **Onboarding drip for {who} in {g.name}:**"]
    for step in due:
        lines.append(f"Day {step['day']}: {drip.render(step['day'], who)}")
    return "\n".join(lines)


def _control_emergency(store: GroupStore, rest: str, who: str,
                       context: Any) -> str:
    """``/cgroup emergency <text>`` — one command, every group the
    caller owns or admins, priority-marked (EmergencyBroadcast).
    Owner/admin-only, and the caller must hold that role in at
    least one group.  Each delivery is a real post into that
    group's feed via system_post.  Never raises."""
    from .group_extras import EmergencyBroadcast

    text = (rest or "").strip()
    if not text:
        return "Usage: /cgroup emergency <text> — broadcasts to every group you own/admin."
    targets = [{"group_id": g.id, "platform": "group", "target": g.id}
               for g in store.list_groups()
               if g.role_of(who) in (ROLE_OWNER, ROLE_ADMIN)]
    if not targets:
        return "You don't own or admin any group — nothing to broadcast to."
    broadcast = EmergencyBroadcast(groups=targets)

    def _send(target: str, message: str) -> bool:
        return store.system_post(target, message) is not None

    results = broadcast.broadcast(text, senders={"group": _send})
    sent = sum(1 for r in results if r.get("sent"))
    failed = [r for r in results if not r.get("sent")]
    lines = [f"🚨 Emergency broadcast sent to {sent}/{len(results)} group(s)."]
    for row in failed:
        lines.append(f"  ⚠️ {row['group_id']}: {row.get('error') or 'failed'}")
    return "\n".join(lines)


def _control_health(store: GroupStore, rest: str, who: str,
                    context: Any) -> str:
    """``/cgroup health <group_id>`` — the group health report
    (group_extras): score + verdict from the group's real feed
    stats (7-day messages, active members, polls, events,
    reports).  Membership-gated.  Never raises."""
    from .group_extras import group_health_report

    gid = (rest or "").strip().split(None, 1)[0]
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can read its health — "
                f"join it first: /cgroup join {gid}")
    import time as _time

    posts = store.feed(gid, limit=_POSTS_PER_GROUP)
    week_ago = _time.time() - 7 * 86400
    recent = [p for p in posts if p.created_at >= week_ago]
    active = {p.author for p in recent}
    polls = _extras_store_for(context, "poll").load(gid)
    polls_7d = len(polls)  # polls are undated; the count is the live one
    stats = {"messages_7d": float(len(recent)),
             "active_members": float(len(active)),
             "total_members": float(len(g.members) or 1),
             "polls_7d": float(polls_7d),
             "events_7d": float(len(store.upcoming_events(gid))),
             "reports_7d": 0.0}
    report = group_health_report(stats)
    return report["report"]


def _quiet_hours_assess(message: dict[str, Any],
                        context: dict[str, Any] | None = None
                        ) -> dict[str, Any]:
    """The quiet-hours assessor for :func:`should_send_quiet`:
    overnight (23:00–07:00 local) holds routine messages; outside
    those hours everything sends; safety/urgent always interrupts.
    ``context`` may carry ``now`` (unix ts) and ``quiet_hours``
    (``"HH:MM-HH:MM"`` or None = never quiet)."""
    import datetime as _dt

    ctx = context or {}
    now = ctx.get("now")
    hour = (_dt.datetime.fromtimestamp(now).hour if now
            else _dt.datetime.now().hour)
    window = ctx.get("quiet_hours", "23:00-07:00")
    if window is None:
        quiet = False
    else:
        try:
            start_s, _, end_s = str(window).partition("-")
            start_h = int(start_s.split(":")[0])
            end_h = int(end_s.split(":")[0])
            quiet = (hour >= start_h or hour < end_h) \
                if start_h > end_h else (start_h <= hour < end_h)
        except (ValueError, IndexError):
            quiet = hour >= 23 or hour < 7
    prio = str(message.get("priority", "")).lower()
    if prio in ("safety", "owner-direct", "urgent"):
        return {"decision": "interrupt", "score": 1.0,
                "reasons": ["priority message breaks quiet hours"]}
    if quiet:
        return {"decision": "defer", "score": 0.0,
                "reasons": ["quiet hours (23:00-07:00)"]}
    return {"decision": "interrupt", "score": 1.0,
            "reasons": ["outside quiet hours"]}


def _control_quiet(store: GroupStore, rest: str, who: str,
                   context: Any) -> str:
    """``/cgroup quiet <group_id> <message>`` — the quiet-hours
    check (group_extras.should_send_quiet) on a real message:
    send now, or hold it for later.  The themed digest tick
    honours the same gate before publishing.  Never raises."""
    from .group_extras import should_send_quiet

    segs = rest.split(None, 1)
    if len(segs) < 2:
        return "Usage: /cgroup quiet <group_id> <message> — would this send now under quiet mode?"
    gid, text = segs
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its quiet check — "
                f"join it first: /cgroup join {gid}")
    decision = should_send_quiet({"text": text, "priority": "normal"},
                                 {"group_id": gid,
                                  **({"now": getattr(context, "now", None)}
                                     if getattr(context, "now", None)
                                     else {})},
                                 assess_fn=_quiet_hours_assess)
    if decision["send_now"]:
        return f"✅ Send now ({decision['decision']})."
    return (f"⏸️ Hold it — quiet mode would defer this "
            f"({decision['decision']}).")


def _control_voice(store: GroupStore, rest: str, who: str,
                   context: Any) -> str:
    """``/cgroup voice <group_id> <transcript>`` — a voice note's
    transcript answered from the group's own memory + glossary
    (handle_voice_note); ``/cgroup say <group_id> <text>`` — the
    group's text spoken through the system TTS (text_to_voice),
    the wav path named in the reply.  Membership-gated.  Never
    raises."""
    from .group_extras import handle_voice_note, text_to_voice

    segs = rest.split(None, 2)
    if len(segs) < 3:
        return ("Usage: /cgroup voice <group_id> <transcript> — answer a voice note · "
                "/cgroup say <group_id> <text> — speak text as a voice note")
    verb, gid = segs[0].lower(), segs[1]
    arg = segs[2]
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its voice — "
                f"join it first: /cgroup join {gid}")
    if verb == "voice":
        def _responder(transcript: str) -> str:
            from . import mirroring as _mirroring
            from .group_extras import explain

            found = _mirroring.recall_group(gid, query=transcript)
            if found:
                return (f"From this group's memory — "
                        f"`{found[0]['key']}`: {found[0]['value']}")
            # The transcript is a sentence, the glossary holds terms:
            # try the whole thing, then each word (last first — the
            # term is usually at the end, "what is fvg").
            answer = explain(transcript)
            if not answer.startswith("No glossary entry"):
                return answer
            for word in reversed(transcript.split()):
                hit = explain(word.strip(".,!?\"'"))
                if not hit.startswith("No glossary entry"):
                    return hit
            return answer

        try:
            return handle_voice_note(arg, responder=_responder)
        except ValueError as exc:
            return f"⚠️ {exc}"
    if verb == "say":
        def _tts(text: str) -> str:
            from ..voice.tts import UniversalTTS

            engine = UniversalTTS(backend="system", audience="private")
            res = engine.speak(text)
            path = str((res or {}).get("path") or "")
            if not path:
                raise ValueError(
                    f"TTS produced no audio file: "
                    f"{str((res or {}).get('reason') or 'unknown error')[:200]}")
            return path

        try:
            path = text_to_voice(arg, tts=_tts)
        except ValueError as exc:
            return f"⚠️ {exc}"
        except Exception as exc:  # noqa: BLE001 - TTS engines fail loudly
            return f"⚠️ couldn't speak that here: {exc}"
        return f"🔊 Voice note ready: {path}"
    return ("Usage: /cgroup voice <group_id> <transcript> · "
            "/cgroup say <group_id> <text>")


def _control_translate(store: GroupStore, rest: str, who: str,
                       context: Any) -> str:
    """``/cgroup translate <group_id> <src> <dst> <text>`` —
    in-group translation (translate_in_group) through the real
    translation ladder (llm.translate — free provider rungs first,
    local NLLB when weights exist, brain rung last).  A pair no
    rung can do is refused honestly, never guessed.  Never raises."""
    from .group_extras import translate_in_group

    segs = rest.split(None, 3)
    if len(segs) < 4:
        return ("Usage: /cgroup translate <group_id> <src> <dst> <text> "
                "— e.g. /cgroup translate <group_id> yo en ẹ n lẹ")
    gid, src, dst, text = segs
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its translator — "
                f"join it first: /cgroup join {gid}")

    def _translator(t: str, s: str, d: str) -> str:
        from ..llm.translate import translator_for

        outcome = translator_for(context).translate(
            t, target=d, source=s)
        if not outcome.translated:
            raise ValueError(
                f"translation unavailable right now ({outcome.rung}: "
                f"{outcome.note})")
        return outcome.text

    try:
        return translate_in_group(text, translator=_translator,
                                  src=src, dst=dst)
    except ValueError as exc:
        return f"⚠️ {exc}"
    except Exception as exc:  # noqa: BLE001 - ladder failure is data
        return f"⚠️ translation failed: {exc}"


def _control_explain(store: GroupStore, rest: str, who: str,
                     context: Any) -> str:
    """``/cgroup explain <group_id> <topic>`` — the group glossary
    (group_extras.explain): a definition when the topic is known,
    an honest 'not in the glossary' otherwise.  Never raises."""
    from .group_extras import explain

    segs = rest.split(None, 1)
    if len(segs) < 2:
        return "Usage: /cgroup explain <group_id> <topic>"
    gid, topic = segs
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its glossary — "
                f"join it first: /cgroup join {gid}")
    return explain(topic)


def _control_sequence(store: GroupStore, rest: str, who: str,
                      context: Any, chat: Any = None) -> str:
    """``/cgroup sequence <group_id> start <name> | <step> | <step>`` /
    ``list <group_id>`` / ``cancel <group_id> <sequence_id>`` —
    post sequences/series over the real Orchestrator
    (start_sequence).  Steps are ``<text>`` or ``<delay>s <text>``
    (e.g. ``3600s Reminder: the event starts in an hour``).  Starting
    a sequence is owner/admin; listing is membership.  The due steps
    fire through the existing orchestration tick.  Never raises."""
    from .orchestration import SequenceStep, runtime_orchestrator

    usage = ("Usage: /cgroup sequence <group_id> start <name> | <step> | <step> · "
             "list <group_id> · cancel <group_id> <sequence_id>\n"
             "A step is <text> or <delay>s <text> (e.g. 3600s Reminder: …).")
    segs = rest.split(None, 2)
    if len(segs) < 2:
        return usage
    gid, verb = segs[0], segs[1].lower()
    arg = segs[2] if len(segs) > 2 else ""
    g = store.get(gid)
    if g is None:
        return f"No group `{gid}`. /cgroup list to see them."
    if who not in g.members:
        return (f"only members of **{g.name}** can use its sequences — "
                f"join it first: /cgroup join {gid}")
    orchestrator, _device = runtime_orchestrator(context)
    if verb == "list":
        mine = [s for s in orchestrator.sequences if s.group_id == gid]
        if not mine:
            return f"No sequences in **{g.name}** yet."
        lines = [f"🔗 **Sequences in {g.name}:**"]
        for s in mine[-8:]:
            state = "done" if s.done else f"step {s.step_index + 1}/{len(s.steps)}"
            lines.append(f"• `{s.id}` — {len(s.steps)} step(s), {state}")
        return "\n".join(lines)
    if verb == "cancel":
        seq_id = arg.strip()
        for s in list(orchestrator.sequences):
            if s.group_id == gid and (s.id == seq_id
                                      or s.id.startswith(seq_id)):
                if g.role_of(who) not in (ROLE_OWNER, ROLE_ADMIN):
                    return "Only the group owner or an admin can cancel a sequence."
                s.done = True
                orchestrator.store.save(orchestrator.posts,
                                        orchestrator.sequences)
                return f"🔗 Sequence `{s.id}` cancelled."
        return f"No sequence `{seq_id}` in **{g.name}**."
    if verb == "start":
        if g.role_of(who) not in (ROLE_OWNER, ROLE_ADMIN):
            return "Only the group owner or an admin can start a sequence."
        parts = [p.strip() for p in arg.split("|")]
        if len(parts) < 2 or not all(parts):
            return usage
        name = parts[0]
        steps: list[SequenceStep] = []
        for raw in parts[1:]:
            import re as _re

            m = _re.match(r"^(\d+)\s*s\s+(.+)$", raw.strip(),
                          re.IGNORECASE)
            if m:
                steps.append(SequenceStep(text=m.group(2).strip(),
                                          delay_s=float(m.group(1))))
            else:
                steps.append(SequenceStep(text=raw, delay_s=0.0))
        if not steps:
            return usage
        platform = str(getattr(chat, "platform", "") or "")
        chat_id = str(getattr(chat, "chat_id", "") or "") \
            if chat is not None else ""
        if not platform or not chat_id:
            # The themed-group id is not a chat target: arming
            # a sequence against it would tick forever and
            # never land.  Refuse with the usage instead.
            return ("🔗 A sequence posts into a real chat — "
                    "start it from inside the group/channel it "
                    "should post to.\n" + usage)
        target = f"{platform}:{chat_id}"
        try:
            seq = orchestrator.start_sequence(gid, platform,
                                              target, steps)
        except ValueError as exc:
            return f"🔗 {exc}"
        return (f"🔗 Sequence **{name}** started (`{seq.id}`) — "
                f"{len(steps)} step(s); the orchestration tick "
                f"delivers each step when it is due.")
    return usage


# ── themed-group digest tick (dead-things revival, item 5) ───────────────
#
# The WhatsApp digest job (whatsapp_digest.ensure_group_digest_job,
# registered in runtime.py) publishes digests for busy WhatsApp
# groups only.  The themed groups' own digest (community/digest.py
# build_digest, served on demand by /cgroup digest) had NO scheduled
# publisher — the claim in control.py ("a scheduled job also
# publishes digests for busy groups every 6h") was only half true.
# This is the themed half: same 6h cadence, same idempotent ensure
# shape as ensure_group_ritual_job, publishing into the group's own
# feed via system_post (so members see it where they live), with a
# per-group watermark so a tick never re-publishes the same window,
# and the quiet-mode gate honoured before publishing.  The
# __themed_group_digest_tick__ tool itself lives in tools/autonomy.py
# (coordinator snippet below) — this module is the tick + the ensure.

THEMED_DIGEST_JOB = "themed group digest tick"
THEMED_DIGEST_TOOL = "__themed_group_digest_tick__"
THEMED_DIGEST_SPEC = "every 6h"
THEMED_DIGEST_MIN_MESSAGES = 5  # "busy" = this many posts in the window


def _digest_watermark_path(store: GroupStore) -> Path:
    return store.data_dir / "digest_watermarks.json"


def _load_digest_watermarks(store: GroupStore) -> dict[str, float]:
    try:
        raw = json.loads(
            _digest_watermark_path(store).read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in (raw or {}).items()
                if isinstance(v, (int, float))}
    except (OSError, ValueError, TypeError):
        return {}


def _save_digest_watermarks(store: GroupStore,
                            marks: dict[str, float]) -> None:
    try:
        store.data_dir.mkdir(parents=True, exist_ok=True)
        path = _digest_watermark_path(store)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(marks, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        _log.warning("digest watermark save failed: %s", exc)


def run_themed_group_digest_tick_once(
        *, store: Any = None, now: float | None = None,
        min_messages: int = THEMED_DIGEST_MIN_MESSAGES,
        pipeline: Any = None) -> dict[str, Any]:
    """One themed-digest tick over every themed group: a group with
    at least ``min_messages`` posts in the last 6h and no digest
    published in that window gets its digest rendered and posted
    into the group feed as Devon, then watermarked.  Upcoming
    birthdays ride the same post.  A group with nothing new is
    skipped silently; one bad group never kills the pass.  The
    store is injected (tests) or built lazily.  Never raises.

    Groups tick in PARALLEL on the department lanes (background,
    per-group FIFO); the shared watermark file is updated under
    its own brief lock after each publish (so a crash never
    re-publishes a group whose digest already landed), and the
    summary merges deterministically in group order."""
    from .group_extras import BirthdayStore, should_send_quiet

    started = time.perf_counter()
    tick_now = now if now is not None else time.time()
    summary: dict[str, Any] = {"ok": True, "groups": 0, "published": [],
                               "skipped": 0, "failed": []}
    try:
        store = store if store is not None else GroupStore()
        groups = store.list_groups()
    except Exception as exc:  # noqa: BLE001 - one bad tick never kills the job
        return {"ok": False, "error": f"themed digest tick failed: {exc}"}
    summary["groups"] = len(groups)
    marks = _load_digest_watermarks(store)
    marks_lock = threading.Lock()
    window_s = 6 * 3600.0

    def _tick_group(group: Any) -> dict[str, Any]:
        part: dict[str, Any] = {"published": [], "skipped": 0,
                                "failed": []}
        try:
            with marks_lock:
                last = marks.get(group.id, 0.0)
            if tick_now - last < window_s:
                part["skipped"] += 1
                return part
            posts = store.feed(group.id, limit=_POSTS_PER_GROUP)
            recent = [p for p in posts
                      if p.created_at >= tick_now - window_s]
            if len(recent) < min_messages:
                part["skipped"] += 1
                return part
            messages = [{"id": p.id, "sender": p.author, "text": p.text,
                         "ts": p.created_at, "reply_to": ""}
                        for p in posts]
            digest = build_digest(messages, group_id=group.id,
                                  group_name=group.name, me="Devon")
            text = render_digest(digest, me="Devon")
            birthdays = BirthdayStore()
            import datetime as _dt

            today = _dt.datetime.fromtimestamp(tick_now).strftime("%m-%d")
            upcoming = birthdays.upcoming(group.id, within_days=7,
                                          today=today)
            if upcoming:
                text += "\n🎂 Birthdays coming up: " + ", ".join(
                    f"{r['member']} ({r['birthday']})" for r in upcoming)
            gate = should_send_quiet(
                {"text": text, "priority": "normal"},
                {"group_id": group.id, "now": tick_now},
                assess_fn=_quiet_hours_assess)
            if not gate["send_now"]:
                # Quiet mode holds routine digests: record the hold
                # by NOT watermarking, so the next tick retries.
                part["skipped"] += 1
                return part
            posted = store.system_post(group.id, text)
            if posted is None:
                raise RuntimeError(f"digest post failed for {group.id}")
            with marks_lock:
                marks[group.id] = tick_now
                _save_digest_watermarks(store, dict(marks))
            part["published"].append(
                {"group": group.id, "group_name": group.name,
                 "post_id": posted.id,
                 "messages": len(recent)})
        except Exception as exc:  # noqa: BLE001 - one bad group never kills the pass
            part["failed"].append({"group": group.id,
                                   "error": str(exc)})
        return part

    from .department import map_parallel, record_community_outcome

    parts = map_parallel(
        list(groups), _tick_group,
        keys=[f"group:{g.id}" for g in groups],
        background=True, pipeline=pipeline)
    for part in parts:
        summary["published"].extend(part["published"])
        summary["skipped"] += part["skipped"]
        summary["failed"].extend(part["failed"])
    if groups:
        record_community_outcome(
            "themed_digest_tick", not summary["failed"],
            detail=f"groups={len(groups)} "
                   f"published={len(summary['published'])} "
                   f"skipped={summary['skipped']} "
                   f"failed={len(summary['failed'])}",
            status=None if not summary["failed"] else "errored",
            latency_ms=(time.perf_counter() - started) * 1000)
    return summary

def ensure_themed_group_digest_job(scheduler: Any, *,
                                   spec: str = THEMED_DIGEST_SPEC) -> Any:
    """Register the durable tick job via canonical ``ensure_job``
    upsert: idempotent by name, spec compared canonically (declared
    ``every 5m`` vs stored ``every 300s`` is the same job — the old
    naive ``==`` remove+re-added it every boot, destroying disable
    state and history), stale spec reconciled in place.
    Best-effort: never raises.  Returns the live job row."""
    if scheduler is None:
        return None
    try:
        from ..scheduler.ensure import ensure_job

        result = ensure_job(scheduler, THEMED_DIGEST_JOB, spec, "tool",
                            {"tool": THEMED_DIGEST_TOOL, "args": {}},
                            routine=True)
        for row in (scheduler.list_jobs() or []):
            name = (row.get("name") if isinstance(row, dict)
                    else getattr(row, "name", None))
            if name == THEMED_DIGEST_JOB:
                return row
        return result
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None


def _control_cgroup(tail: str, context, chat,
                    sender: str, sender_id: str,
                    *, sender_is_admin: bool | None = None) -> str:
    from . import events as _events
    from . import meetups as _meetups

    # Rooted in the deployment's community dir when the context
    # carries one (the _extras_store_for idiom below) — the default
    # (``~/.devon/community/themed_groups``) is what a bare
    # GroupStore() would use, so default deployments are unchanged.
    # Without this, the league (which reads community_dir) and the
    # verbs (which wrote the default) disagreed about home.
    _root = getattr(getattr(context, "settings", None),
                    "community_dir", None)
    store = GroupStore(data_dir=Path(_root) / "themed_groups") \
        if _root else GroupStore()
    who = (sender or sender_id or "anon").strip() or "anon"
    parts = (tail or "").strip().split(None, 1)
    if not parts:
        return _usage()
    cmd, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")

    if cmd in ("event", "meetup"):
        module = _events if cmd == "event" else _meetups
        return module.control(tail, context, chat, sender, sender_id)

    if cmd == "league":
        from . import liveliness as _liveliness

        return _liveliness.control(tail, context, chat, sender, sender_id)

    if cmd == "new":
        name, _, topic = rest.partition("|")
        g = store.create_group(name.strip(), topic.strip(), created_by=who)
        if g is None:
            return "Give the group a name: /cgroup new <name> | <topic>"
        return (f"🏠 Group created: **{g.name}** (`{g.id}`)\n"
                f"Topic: {g.topic or '—'}\n"
                f"You're the 👑 owner. Set a welcome: /cgroup welcome {g.id} <text>")

    if cmd == "join":
        segs = rest.split(None, 1)
        gid = segs[0] if segs else ""
        g = store.get(gid)
        if g is None:
            return f"No group `{gid}`. /cgroup list to see them."
        msg = store.join_group(gid, who)
        if msg is None:
            return (f"`{gid}` is private — an owner/admin has to "
                    f"add you (/cgroup add {gid} <member>).")
        g = store.get(gid) or g
        n = len(g.members)
        note = f"\n{msg}" if msg else ""
        welcome = _group_message("Welcome to **{group}**!", g, group=g.name)
        members = _group_message("{count} member", g, count=n)
        # Onboarding drip day 1 rides the welcome (group_extras):
        # a new member gets the intro prompt in the same breath.
        from .group_extras import OnboardingDrip

        drip = OnboardingDrip().render(1, who)
        return f"{welcome} ({members}){note}\n{drip}"

    if cmd == "lang":
        segs = rest.split(None, 1)
        gid = segs[0] if segs else ""
        g = store.get(gid)
        if g is None:
            return f"No group `{gid}`. /cgroup list to see them."
        if len(segs) < 2:
            current = g.language or "en (default)"
            return (f"Group language: {current}. "
                    f"Set it: /cgroup lang {gid} <locale, e.g. es, pt-BR, yo>")
        if store.set_language(gid, segs[1], actor=who):
            g = store.get(gid) or g
            return f"Group language set to {g.language or 'en (default)'}."
        return "Only owners/admins can set the group language."

    if cmd == "answer":
        segs = rest.split(None, 2)
        if len(segs) < 3:
            return "Usage: /cgroup answer <group_id> <your answer>"
        ok = store.answer_join_question(segs[0], who, segs[2])
        g = store.get(segs[0])
        if ok:
            return _group_message("Answer recorded. 👍", g)
        return _group_message("Couldn't record that answer.", g)

    if cmd == "leave":
        gid = rest.strip()
        g = store.get(gid)
        if store.leave_group(gid, who):
            return _group_message("Left the group.", g)
        return _group_message("Couldn't leave that group.", g)

    if cmd == "add":
        segs = rest.split(None, 1)
        if len(segs) < 2:
            return "Usage: /cgroup add <group_id> <member> (owners/admins)"
        if store.add_member(segs[0], who, segs[1].strip()):
            return f"✅ {segs[1].strip()} added to `{segs[0]}`."
        return "Couldn't add — owners/admins only, check the group id."

    if cmd == "list":
        # Private groups are invisible to non-members here too —
        # visibility used to bind only the directory, so /cgroup
        # list handed every private room's name/topic/id to
        # anyone (and the id was a working join key).
        groups = [g for g in store.list_groups()
                  if normalize_visibility(g.visibility)
                  != VISIBILITY_PRIVATE or who in g.members]
        if not groups:
            return "No groups yet. Create one: /cgroup new Lagos Devs | build things together"
        lines = ["🏠 **Community groups:**"]
        for g in groups:
            mark = "✅" if who in g.members else "·"
            role = g.role_of(who)
            rg = f" { {'owner': '👑', 'admin': '🛡️'}.get(role, '')}" if who in g.members else ""
            lines.append(f"{mark} **{g.name}** `{g.id}` — {g.topic or 'no topic'} "
                         f"({len(g.members)} members){rg}")
        return "\n".join(lines)

    if cmd == "search":
        groups = [g for g in store.search(rest)
                  if normalize_visibility(g.visibility)
                  != VISIBILITY_PRIVATE or who in g.members]
        if not groups:
            return f"No groups matching {rest!r}."
        lines = [f"🔍 **Groups matching {rest!r}:**"]
        for g in groups[:10]:
            lines.append(f"· **{g.name}** `{g.id}` — {g.topic or 'no topic'} "
                         f"({len(g.members)})")
        return "\n".join(lines)

    if cmd == "visibility":
        segs = rest.split(None, 1)
        gid = segs[0] if segs else ""
        g = store.get(gid)
        if g is None:
            return f"No group `{gid}`. /cgroup list to see them."
        if len(segs) < 2:
            return (f"Visibility: {normalize_visibility(g.visibility)}. "
                    f"Set it: /cgroup visibility {gid} "
                    "<public|unlisted|private> — only public groups "
                    "appear in /cgroup directory.")
        if store.set_visibility(gid, who, segs[1]):
            return f"Visibility set to {segs[1].strip().lower()}."
        return ("Only owners/admins can set visibility, and it must "
                "be public, unlisted, or private.")

    if cmd == "directory":
        groups = store.directory_groups(rest)
        if not groups:
            return ("No public groups in the directory yet. Owners "
                    "can list theirs: /cgroup visibility <group_id> "
                    "public")
        lines = ["📖 **Group directory:**"]
        for g in groups[:20]:
            blurb = g.blurb or g.topic or "no blurb yet"
            tags = (" · " + " ".join(f"#{t}" for t in g.tags)) if g.tags else ""
            lines.append(f"· **{g.name}** `{g.id}` — {blurb} "
                         f"({len(g.members)} members){tags}")
        return "\n".join(lines)

    if cmd == "post":
        gid, _, text = rest.partition(" ")
        p = store.post(gid.strip(), who, text)
        if p is None:
            return "Post failed — check the group id and that you've joined: /cgroup join <group_id>"
        return f"📝 Posted to `{gid.strip()}` (`{p.id}`)."

    if cmd == "announce":
        gid, _, text = rest.partition(" ")
        p = store.announce(gid.strip(), who, text)
        if p is None:
            return "Announcements are for owners/admins — and you need to be a member."
        return "📢 Announcement posted."

    if cmd in ("pin", "unpin"):
        segs = rest.split(None, 1)
        if len(segs) < 2:
            return f"Usage: /cgroup {cmd} <group_id> <post_id>"
        ok = store.pin(segs[0], who, segs[1]) if cmd == "pin" else store.unpin(segs[0], who, segs[1])
        return ("📌 Pinned." if cmd == "pin" else "📌 Unpinned.") if ok else \
            f"Couldn't {cmd} — owners/admins only, check the ids."

    if cmd == "role":
        segs = rest.split()
        if len(segs) < 3:
            return "Usage: /cgroup role <group_id> <member> <owner|admin|member>"
        ok, msg = store.set_role(segs[0], who, segs[1], segs[2])
        return ("✅ " if ok else "⚠️ ") + msg

    if cmd == "welcome":
        gid, _, text = rest.partition(" ")
        if not gid or not text.strip():
            return "Usage: /cgroup welcome <group_id> <text>"
        ok = store.set_welcome(gid.strip(), who, text)
        return "Welcome message set. 👋" if ok else "Only owners/admins can set the welcome."

    if cmd == "gate":
        gid, _, text = rest.partition(" ")
        if not gid:
            return "Usage: /cgroup gate <group_id> <question>  (empty question clears)"
        ok = store.set_join_question(gid.strip(), who, text)
        return ("Join question set. 🚪" if text.strip() else "Join question cleared.") \
            if ok else "Only owners/admins can set the join question."

    if cmd == "show":
        g = store.get(rest.strip())
        if g is None or (normalize_visibility(g.visibility)
                         == VISIBILITY_PRIVATE
                         and who not in g.members):
            return "No such group."
        return format_group_card(store, g)

    if cmd == "events":
        g = store.get(rest.strip())
        if g is None:
            return "No such group."
        evs = store.upcoming_events(g.id)
        if not evs:
            return f"No upcoming events in **{g.name}**. Create one: /cgroup event new …"
        from .events import EventStore
        lines = [f"📍 **Upcoming in {g.name}:**"]
        lines.extend(EventStore.format_event(e) for e in evs)
        return "\n".join(lines)

    if cmd == "rep":
        member = rest.strip() or who
        r = store.member_reputation(member)
        return (f"{r['label']} **{member}** — reliability {r['score']:+d} "
                f"({r['shows']} showed · {r['no_shows']} no-showed)")

    if cmd == "activity":
        g = store.get(rest.strip())
        if g is None:
            return "No such group."
        top = store.member_activity(g.id)[:10]
        if not top:
            return "No posts yet."
        lines = [f"📊 **Most active in {g.name}:**"]
        for m, c in top:
            lines.append(f"  {m} — {c} post{'s' if c != 1 else ''}")
        return "\n".join(lines)

    if cmd == "nudge":
        quiet = store.quiet_groups()
        if not quiet:
            return "Every group is active. No nudges needed. 💪"
        lines = ["😴 **Quiet groups** (no posts in 7 days) — your turn to say hi:"]
        for g in quiet[:5]:
            lines.append(f"  **{g.name}** `{g.id}`\n"
                         f"  💡 Try: “{icebreaker()}”")
        return "\n".join(lines)

    if cmd == "discover":
        member = rest.strip() or who
        top = warm_matches(store, member)
        if not top:
            return f"No shared-context matches for {member} yet."
        lines = [f"🤝 **Warm matches for {member}** (shared groups):"]
        for m, c in top:
            lines.append(f"  {m} — {c} shared group{'s' if c != 1 else ''}")
        return "\n".join(lines)

    if cmd == "memory":
        return _control_memory(store, rest, who, context)

    if cmd == "digest":
        return _control_digest(store, rest, who, context)

    if cmd == "rituals":
        return _control_rituals(store, rest, who, context)

    if cmd == "poll":
        return _control_poll(store, rest, who, context)

    if cmd == "meeting":
        return _control_meeting(store, rest, who, context)

    if cmd == "birthday":
        return _control_birthday(store, rest, who, context)

    if cmd == "drip":
        return _control_drip(store, rest, who, context)

    if cmd == "emergency":
        return _control_emergency(store, rest, who, context)

    if cmd == "health":
        return _control_health(store, rest, who, context)

    if cmd == "quiet":
        return _control_quiet(store, rest, who, context)

    if cmd in ("voice", "say"):
        return _control_voice(store, cmd + " " + rest, who, context)

    if cmd == "translate":
        return _control_translate(store, rest, who, context)

    if cmd == "explain":
        return _control_explain(store, rest, who, context)

    if cmd == "sequence":
        return _control_sequence(store, rest, who, context, chat)

    # ── AA-18: device orchestration — scheduled posts + fleet view ──
    if cmd in ("schedule", "posts", "devices"):
        from .orchestration import runtime_orchestrator

        orchestrator, device_id = runtime_orchestrator(context)
        if cmd == "devices":
            health = orchestrator.router.registry.health()
            if not health:
                return "No devices registered yet."
            lines = [f"🛰️ **Devices** (you are routed by: {device_id}):"]
            for dev, info in sorted(health.items()):
                mark = "🟢" if info["healthy"] else "🔴"
                lines.append(f"  {mark} {dev} — {info['kind']} · "
                             f"heartbeat {info['age_s']}s ago")
            recent = orchestrator.router.log.recent(3)
            for decision in recent:
                lines.append(f"  ↪ {decision.task}: → "
                             f"{decision.chosen_device or 'nobody'} "
                             f"({decision.reason})")
            return "\n".join(lines)
        if chat is None or getattr(chat, "kind", "dm") != "group":
            return "Scheduled posts belong to a group chat — run it there."
        from .miniapps import _group_key

        group_key = _group_key(chat)
        if cmd == "posts":
            if rest.strip().lower().startswith("cancel"):
                parts = rest.split(None, 1)
                post_id = parts[1].strip() if len(parts) > 1 else ""
                if not post_id:
                    return ("Cancel with: /cgroup posts cancel "
                            "<post_id> — ids ride the /cgroup "
                            "posts list.")
                if sender_is_admin is not True:
                    themed = store.get(group_key)
                    if themed is None or themed.role_of(who) not in (
                            ROLE_OWNER, ROLE_ADMIN):
                        return ("Only group admins can cancel "
                                "scheduled posts.")
                mine_first = [p for p in orchestrator.posts
                              if p.group_id == group_key
                              and (p.id == post_id
                                   or p.id.startswith(post_id))]
                gone = (orchestrator.cancel_post(mine_first[0].id)
                        if mine_first else None)
                if gone is None:
                    return (f"No cancellable scheduled post "
                            f"`{post_id}` in this group.")
                return f"🗓️ Scheduled post `{gone.id}` cancelled."
            mine = [p for p in orchestrator.posts if p.group_id == group_key]
            if not mine:
                return "No scheduled posts for this group."
            lines = ["🗓️ **Scheduled posts for this group:**"]
            for post in mine[-8:]:
                when = time.strftime("%H:%M", time.localtime(post.due_ts))
                state = "sent" if post.sent else "pending"
                dest = (f" → {post.target}" if post.target
                        and post.target != f"{getattr(chat, 'platform', '')}:{getattr(chat, 'chat_id', '')}"
                        else "")
                lines.append(f"  • `{post.id}` {when} [{state}]{dest} {post.text[:80]}")
            return "\n".join(lines)
        segs = rest.split(None, 1)
        if len(segs) < 2 or not segs[0].isdigit():
            return ("Schedule with: /cgroup schedule <minutes> <text>\n"
                    "or: /cgroup schedule <minutes> channel <channel_id> <text>")
        minutes = int(segs[0])
        body = segs[1]
        # Admin gate (B6): scheduling posts to the whole group is
        # admins-only, like /digest.  The platform's verdict arrives
        # as sender_is_admin (the runtime computes it); a themed
        # group with this chat's key would gate on its own roles.
        # Unknown admin status refuses rather than guessing.
        allowed = sender_is_admin is True
        if not allowed:
            themed = store.get(group_key)
            if themed is not None and themed.role_of(who) in (
                    ROLE_OWNER, ROLE_ADMIN):
                allowed = True
        if not allowed:
            if sender_is_admin is None:
                return ("Couldn't verify you're an admin of this group — "
                        "scheduling is admins-only, and admin status "
                        "couldn't be checked for this chat.")
            return ("Only group admins can schedule posts — "
                    "scheduling to the whole group is admins-only, "
                    "like /digest.")
        platform = str(getattr(chat, "platform", "") or "")
        target = f"{platform}:{getattr(chat, 'chat_id', '')}"
        text = body
        where = "this group"
        if body.lower().startswith("channel "):
            # Channel target: the store takes arbitrary targets, so
            # the same scheduled post fires into the channel through
            # the existing orchestration tick.
            fields = body.split(None, 2)
            if len(fields) < 3:
                return ("Schedule a channel post with: /cgroup schedule "
                        "<minutes> channel <channel_id> <text>")
            channel_id, text = fields[1], fields[2]
            target = f"{platform}:{channel_id}"
            where = f"channel {channel_id}"
        orchestrator.schedule_post(
            group_key, platform, target, text,
            time.time() + minutes * 60)
        return (f"🗓️ Scheduled for {where} in {minutes} min — "
                f"a healthy device will post it ({device_id} is on duty "
                f"if the router picks it).")

    return _usage()
