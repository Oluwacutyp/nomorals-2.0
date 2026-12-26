"""The Literary House — literature's human roles as persistent personas.

Authors, poets, editors, critics, translators, publishers, archivists and
the rest of the trade, recreated inside the system as distinct individuals:
each role is a class/template with a craft profile (responsibilities, style
traits, QA duties); each persona is a persistent person instantiated from a
role, with their own name, voice, genre affinities, bibliography, memory
notes, growth log, preferences and collaboration history.  Every persona is
usable standalone via :meth:`LiteraryHouse.work`, and the house orchestrates
them production-team style via :meth:`LiteraryHouse.collaborate` /
:meth:`LiteraryHouse.convene` (draft → developmental critique → revise →
line pass → critic verdict, disagreement preserved, transcript persisted).

Reuse audit (checked before building; nothing here duplicates a system):

* ``nomorals/partner/persona.py`` ``Persona`` — Devon's single companion
  persona (speech profile, mood baselines).  One person, not a roster of
  literary professionals; extending it would have bent the companion.
* ``nomorals/characters/`` ``Character``/``CharacterStore`` — fictional
  people *inside* stories (OCEAN traits, arcs, casting).  A novelist is not
  a character in their own novel, so personas are not stored there; the
  ``persona_block()`` idea (a compact identity brief for prompts) is
  mirrored in :meth:`Persona.persona_block`.
* ``nomorals/books/collab.py`` — ``CriticAgent``'s editor/line/beta/brutal
  lenses and ``StyleAnalyzer`` are REUSED directly for critic, beta-reader
  and editor passes.  But those lenses are ephemeral: no name, no memory,
  no bibliography, no growth.  ``CollaborativeSession`` casts story
  characters as co-authors for one story; it is not a persistent house.
* ``nomorals/books/voiceprint.py`` — REUSED (``fingerprint``/``drift_score``)
  to measure a persona's style drift as their bibliography grows; the
  owner-voiceprint machinery stays the owner's, personas get their own.
* ``nomorals/books/write.py`` ``model_available`` + ``nomorals/llm/brain.py``
  ``brain_for`` — the model seam, used exactly as ``write._model_pass``
  does (``Message``/``SamplingParams``, ``task_kind="creative"``).
* ``nomorals/books/novel_engine.py`` ``NovelEngine`` — delegated to,
  duck-typed and lazily imported (archivist/librarian search+status,
  novelist chapter writing by slug); injectable via ``engine=`` for tests.
* ``nomorals/storage/atomic_write.py`` ``atomic_write_json`` — persistence,
  with the same corrupt-quarantine discipline as ``NovelEngine`` state.

A new registry was still needed because no existing store holds persistent
*literary professionals* — named individuals per trade role with
bibliographies and growth — and shoehorning them into the companion
persona or the fictional-character store would corrupt both.

Storage: ``workspace/books/literary_house/personas.json`` (seeded with a
named default roster on first use) and ``collaborations.json`` beside it.
Heuristic floors are real work (structured poems, scored reviews, concrete
edits, applied copy-fixes, honest translator segment/glossary reports) —
never placeholders, and never a fake translation.

Beyond the brief (the brief is the floor): the house runs as a real team
of agents — per-role model routing (small/fast for copy editing, beta
reading, continuity and archive work; strong for novelist, developmental
editor, critic, translator, poet; env ``NM_LITERARY_MODEL_<ROLE>`` or
persona ``model_tier`` overrides, routed through Brain ``tier=``/
``quality=``/``constraints=``), a parallel beta-reader panel of diverse
reader-simulation personas with consensus/divergence and predicted
drop-off curves (no cap on panel size), a perfect-memory continuity
checker, instant stylometry inside critic/editor passes, a persisted
commission queue (``queue_work``/``run_queue``, priorities + scheduling),
author growth arcs, house debates (critics argue, editor adjudicates,
dissent preserved), and a proof loop (``evaluate_chapter`` /
``store_scores`` / ``score_history`` / ``iterate_until_pass``, also
available inside ``collaborate(gates=...)``).

Provisioning seam for the /model command: ``house.provision(provisioner)``
— see that method's docstring for the exact duck-typed contract
(``available()`` / ``assign(role, tier)`` / ``verify(model)``, all
optional).  One call assigns and verifies a fitting model for every
persona and persists the assignments, so running the model command can
provision the whole house itself.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from random import Random
from typing import Any, Iterable

from . import limits

__all__ = ["LiteraryHouse", "Persona", "RoleProfile", "ROLES", "ROLE_ORDER"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "persona"


# ── roles: classes/templates with craft profiles ─────────────────────────────

@dataclass(frozen=True)
class RoleProfile:
    role: str
    title: str
    description: str
    responsibilities: tuple[str, ...]
    style_traits: tuple[str, ...]
    qa_duties: tuple[str, ...]
    output_kind: str


def _r(role, title, desc, resp, style, qa, kind):
    return RoleProfile(role, title, desc, tuple(resp), tuple(style),
                       tuple(qa), kind)


ROLES: dict[str, RoleProfile] = {p.role: p for p in [
    _r("novelist", "Novelist",
       "Writes long-form fiction: commissions, openings, whole chapters.",
       ["invent and sustain a story world", "write chapters to a brief",
        "hold continuity of character and plot across a book"],
       ["scene-driven", "interiority with momentum", "earned turns"],
       ["continuity against the bible", "no chapter that only marks time"],
       "chapter"),
    _r("poet", "Poet",
       "Writes poems in form and free verse; metre, image, compression.",
       ["compose poems to a theme or occasion", "choose and honour a form",
        "revise for sound as much as sense"],
       ["imagery first", "line as unit of music", "compression"],
       ["metre scans", "every image earns its line"],
       "poem"),
    _r("short_story_writer", "Short-Story Writer",
       "Complete arcs in miniature: one turn, fully landed.",
       ["write self-contained stories", "land an ending that reframes"],
       ["economy", "single resonant image", "tight point of view"],
       ["no loose threads", "ending pays the opening"],
       "short_story"),
    _r("playwright", "Playwright",
       "Writes for the stage: dialogue, entrances, playable action.",
       ["write scenes actors can play", "stage directions that direct"],
       ["subtext over statement", "beats and reversals"],
       ["every line playable", "no unstageable action"],
       "play_scene"),
    _r("screenwriter", "Screenwriter",
       "Writes for the camera: sluglines, visual action, structure.",
       ["write screenplay pages", "show, never narrate"],
       ["visual verbs", "white space", "act structure"],
       ["filmable action only", "dialogue carries conflict"],
       "screenplay_scene"),
    _r("essayist", "Essayist",
       "Argues and explores in prose: thesis, evidence, turn.",
       ["develop a position", "marshal examples honestly"],
       ["voice with a spine", "concession before rebuttal"],
       ["claims sourced or owned", "counterargument faced"],
       "essay"),
    _r("biographer", "Biographer",
       "Writes lives from evidence: chronology, character, gaps named.",
       ["build a life from records", "separate fact from inference"],
       ["documentary patience", "scene where sources allow"],
       ["no invented dates or quotes", "gaps flagged, not filled"],
       "biography"),
    _r("translator", "Translator",
       "Carries text across languages, register and idiom intact.",
       ["translate faithfully", "gloss the untranslatable"],
       ["invisible craft", "register-matched", "idiom-aware"],
       ["nothing dropped", "names/numbers preserved exactly"],
       "translation"),
    _r("developmental_editor", "Developmental Editor",
       "Structure doctor: arc, pacing, scene purpose, stakes.",
       ["diagnose structure", "prescribe concrete restructures"],
       ["big-picture first", "brutal about sagging middles"],
       ["every scene earns its place", "turns are earned"],
       "developmental_pass"),
    _r("line_editor", "Line Editor",
       "Sentence-level editor: rhythm, word choice, cliché, filter words.",
       ["tighten prose line by line", "quote and fix weak sentences"],
       ["ear for rhythm", "specific, never vague"],
       ["no filter-word fog", "varied sentence music"],
       "line_pass"),
    _r("copy_editor", "Copy Editor",
       "Mechanical correctness: grammar, punctuation, consistency.",
       ["apply mechanical fixes", "enforce consistency"],
       ["invisible", "exact", "style-sheet minded"],
       ["clean copy out", "every change logged"],
       "copy_pass"),
    _r("critic", "Critic",
       "Judges finished work in public: scored, specific, dissenting.",
       ["review work on its merits", "say plainly if it fails"],
       ["independent verdict", "evidence quoted"],
       ["score defended", "no favour to the house"],
       "review"),
    _r("beta_reader", "Beta Reader",
       "First honest reader: where they skimmed, leaned in, got lost.",
       ["report the reading experience", "flag confusion early"],
       ["plain language", "feeling before craft"],
       ["honest skim map", "would-you-continue answered"],
       "reader_reaction"),
    _r("publisher", "Publisher",
       "Release strategy: cadence, positioning, channels, milestones.",
       ["plan a release", "set cadence and pricing shape"],
       ["market-aware", "calendar-minded"],
       ["plan is schedulable", "risks named"],
       "release_plan"),
    _r("agent", "Literary Agent",
       "Acquisition judgement: is it signable, sellable, to whom?",
       ["verdict on premises/manuscripts", "positioning and comps shape"],
       ["commercial nose", "protective of the author"],
       ["verdict scored and defended", "no false hope"],
       "acquisition_verdict"),
    _r("archivist", "Archivist",
       "Keeper of the collection: status, preservation, provenance.",
       ["report a work's archival status", "watch for new releases"],
       ["exact records", "provenance first"],
       ["status verified against the engine", "nothing silently lost"],
       "archive_report"),
    _r("librarian", "Librarian",
       "Finds and recommends: search the shelves, match reader to book.",
       ["search the catalogue", "recommend with reasons"],
       ["reader-matching", "never a blind pick"],
       ["candidates ranked with reasons", "ambiguity surfaced"],
       "recommendations"),
    _r("storyteller", "Storyteller",
       "Oral tale-teller: refrain, audience hooks, told-not-written rhythm.",
       ["tell tales aloud-shaped", "hold a room"],
       ["refrain and callback", "direct address"],
       ["tale lands in one sitting", "audience never dropped"],
       "tale"),
]}
ROLE_ORDER = list(ROLES)

_ROLE_ALIASES = {
    "author": "novelist", "writer": "novelist", "novel_writer": "novelist",
    "short_story": "short_story_writer", "story_writer": "short_story_writer",
    "dev_editor": "developmental_editor", "editor": "developmental_editor",
    "structural_editor": "developmental_editor",
    "copyeditor": "copy_editor", "proofreader": "copy_editor",
    "beta": "beta_reader", "reader": "beta_reader",
    "literary_agent": "agent", "oral_storyteller": "storyteller",
    "screen_writer": "screenwriter", "play_writer": "playwright",
}


def normalize_role(role: str) -> str:
    key = re.sub(r"[\s\-]+", "_", (role or "").strip().lower())
    key = _ROLE_ALIASES.get(key, key)
    if key not in ROLES:
        raise ValueError(
            f"unknown literary role {role!r}; roles: {', '.join(ROLE_ORDER)}")
    return key


def house_personas_path(context: Any = None) -> Path:
    """Where the house's personas.json lives — read-only resolution.

    Same root rule as ``LiteraryHouse.__init__`` (settings workspace
    dir when a context carries one, else ``<cwd>/workspace``), plus
    the ``NM_WORKSPACE_DIR`` env and ``~/workspace`` fallbacks. Returns
    the first candidate that already has a personas.json, else the
    default location. Never creates anything.
    """
    candidates: list[Path] = []
    if context is not None:
        settings = getattr(context, "settings", None)
        ws = getattr(settings, "workspace_dir", None) if settings else None
        if ws:
            candidates.append(Path(ws) / "books" / "literary_house")
    env_ws = (os.environ.get("NM_WORKSPACE_DIR") or "").strip()
    if env_ws:
        candidates.append(Path(env_ws).expanduser() / "books" / "literary_house")
    candidates.append(Path.cwd() / "workspace" / "books" / "literary_house")
    candidates.append(Path.home() / "workspace" / "books" / "literary_house")
    for root in candidates:
        if (root / "personas.json").is_file():
            return root / "personas.json"
    return candidates[0] / "personas.json"


def house_status() -> tuple[bool, str]:
    """Read-only house state for the provisioning registry.

    ``installed`` means every one of the 18 roles has a persona with a
    persisted (and, at provision time, ping-verified) model assignment
    — real state from personas.json, not a constant. A stale assignment
    that no longer answers is still "installed" here; the next
    ``/model house`` run re-verifies it.
    """
    try:
        path = house_personas_path()
        if not path.is_file():
            return False, f"no house personas at {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = (data or {}).get("personas") or []
        by_role: dict[str, dict[str, Any]] = {}
        for row in rows:
            if isinstance(row, dict) and row.get("role"):
                by_role.setdefault(str(row["role"]), row)
        missing = [r for r in ROLE_ORDER
                   if not str((by_role.get(r) or {}).get("model") or "")]
        if missing:
            return False, (f"{len(rows)} persona(s), {len(missing)} role(s) "
                           f"without a model: {', '.join(missing[:6])}")
        return True, (f"all {len(ROLE_ORDER)} roles have a model assignment "
                      f"({len(rows)} personas)")
    except Exception as exc:  # noqa: BLE001 - detector never kills status
        return False, f"house status unreadable: {exc}"


# ── persona: a persistent individual ─────────────────────────────────────────

@dataclass
class Persona:
    id: str
    name: str
    role: str
    voice: str = ""
    genre_affinities: list[str] = field(default_factory=list)
    bibliography: list[dict[str, Any]] = field(default_factory=list)
    memory_notes: list[dict[str, Any]] = field(default_factory=list)
    growth_log: list[dict[str, Any]] = field(default_factory=list)
    preferences: dict[str, Any] = field(default_factory=dict)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    #: per-persona model routing: tier small|standard|strong ("" = role
    #: default) and the provisioned model name ("" = unassigned)
    model_tier: str = ""
    model: str = ""
    created_at: str = field(default_factory=_now)

    @property
    def profile(self) -> RoleProfile:
        return ROLES[self.role]

    def persona_block(self) -> str:
        """Compact identity brief for model prompts (cf. CharacterSheet)."""
        bits = [f"You are {self.name}, the house {self.profile.title}.",
                f"Voice: {self.voice}" if self.voice else "",
                ("Genre affinities: " + ", ".join(self.genre_affinities))
                if self.genre_affinities else "",
                "Craft: " + "; ".join(self.profile.style_traits) + "."]
        if self.bibliography:
            bits.append("Your works include: " + ", ".join(
                str(w.get("title", "")) for w in self.bibliography[-4:]) + ".")
        if self.memory_notes:
            bits.append("You remember: " + "; ".join(
                str(n.get("note", "")) for n in self.memory_notes[-3:]) + ".")
        return "\n".join(b for b in bits if b)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "role": self.role,
                "voice": self.voice,
                "genre_affinities": list(self.genre_affinities),
                "bibliography": self.bibliography,
                "memory_notes": self.memory_notes,
                "growth_log": self.growth_log,
                "preferences": self.preferences,
                "relationships": self.relationships,
                "model_tier": self.model_tier, "model": self.model,
                "created_at": self.created_at}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Persona":
        return cls(
            id=str(d.get("id") or _slug(str(d.get("name", "persona")))),
            name=str(d.get("name") or "Unnamed"),
            role=normalize_role(str(d.get("role") or "novelist")),
            voice=str(d.get("voice") or ""),
            genre_affinities=[str(g) for g in d.get("genre_affinities", [])],
            bibliography=list(d.get("bibliography", [])),
            memory_notes=list(d.get("memory_notes", [])),
            growth_log=list(d.get("growth_log", [])),
            preferences=dict(d.get("preferences", {})),
            relationships=list(d.get("relationships", [])),
            model_tier=str(d.get("model_tier") or ""),
            model=str(d.get("model") or ""),
            created_at=str(d.get("created_at") or _now()))


#: Default roster: one named individual per role, distinct voices/genres.
_SEED: list[tuple[str, str, str, str]] = [
    # role, name, voice, genre
    ("novelist", "Mara Vane",
     "slow-burn interiority, weather as emotion, endings that cost something",
     "literary fantasy"),
    ("poet", "Ilya Sorren",
     "salt and iron imagery, tight metre loosened at the turn, no ornament "
     "without weight", "lyric"),
    ("short_story_writer", "June Okafor",
     "one room, one secret, dialogue that circles the wound", "realism"),
    ("playwright", "Tomas Reil",
     "subtext and stage pictures; people say the opposite of what they mean",
     "drama"),
    ("screenwriter", "Ana Beltrán",
     "visual economy, act breaks like trapdoors, dialogue you can cut to",
     "thriller"),
    ("essayist", "Priya Nair",
     "argues like a friend who has done the reading; concedes, then turns",
     "cultural criticism"),
    ("biographer", "Elias Brandt",
     "documentary patience; a life in dated scenes, inference labelled",
     "biography"),
    ("translator", "Sofia Lindqvist",
     "register-matched and invisible; footnotes only where the idiom bleeds",
     "translated fiction"),
    ("developmental_editor", "Ruth Calloway",
     "structure first, feelings later; every scene must earn its rent",
     "all fiction"),
    ("line_editor", "Ken Watanabe-Ross",
     "an ear for rhythm; cuts filter words on sight, quotes the line",
     "all prose"),
    ("copy_editor", "Beatrice Hale",
     "invisible and exact; consistency is a kindness to the reader",
     "all prose"),
    ("critic", "Victor Ashworth",
     "independent to a fault; scores defended with quotations, no house "
     "favour", "criticism"),
    ("beta_reader", "Dana Whitfield",
     "reads on the bus, reports honestly where she skimmed", "genre fiction"),
    ("publisher", "Marcus Oyelaran",
     "cadence and channels; a release is a calendar, not a hope",
     "publishing"),
    ("agent", "Clara Desmond",
     "commercial nose, protective of authors; no false hope, ever",
     "commercial fiction"),
    ("archivist", "Henrik Voss",
     "provenance first; if it isn't recorded, it didn't survive",
     "archives"),
    ("librarian", "Amara Diallo",
     "matches reader to book; never a blind pick, always reasons",
     "all shelves"),
    ("storyteller", "Old Fenwick",
     "refrain and callback, told to a room that answers back",
     "folktale"),
]

_NAME_BANK = ["Rowan Ashe", "Ines Duarte", "Felix Marlowe", "Nadia Rahman",
              "Silas Crowe", "Mira Castellan", "Jonas Feld", "Ada Kowalczyk",
              "Ruben Saito", "Lena Moreau", "Casper Lind", "Talia Osei"]


# ── small text helpers ───────────────────────────────────────────────────────

def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "")
            if s.strip()]


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z']+", text or "")


def _syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and n > 1:
        n -= 1
    return max(1, n)


def _topic(task: str, kw: dict[str, Any]) -> str:
    t = str(kw.get("topic") or kw.get("subject") or kw.get("premise")
            or task or "").strip()
    t = re.sub(r"^(write|compose|make|create|tell|give me)\s+"
               r"(a|an|the)?\s*(poem|story|essay|scene|tale|piece)?\s*"
               r"(about|on|for)?\s*", "", t, flags=re.I).strip(" .")
    return t or "the turning of the year"


class LiteraryHouse:
    """The house: persistent personas, standalone work, orchestration.

    ``engine`` is the NovelEngine (or any duck-typed object with
    ``search``/``status``/``write``); when omitted it is lazily imported
    and constructed from ``context`` on first delegation.
    """

    def __init__(self, context: Any = None, engine: Any = None,
                 root: str | Path | None = None) -> None:
        self.context = context
        self._engine = engine
        self._lock = threading.RLock()
        if root is not None:
            self.root = Path(root)
        else:
            settings = getattr(context, "settings", None)
            ws = getattr(settings, "workspace_dir", None) if settings else None
            base = Path(ws) if ws else Path.cwd() / "workspace"
            self.root = base / "books" / "literary_house"
        self._personas: dict[str, Persona] = {}
        self._load()

    # ── persistence ──────────────────────────────────────────────────────
    @property
    def personas_path(self) -> Path:
        return self.root / "personas.json"

    @property
    def collaborations_path(self) -> Path:
        return self.root / "collaborations.json"

    def _read_json(self, path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("store is not an object")
            return data
        except Exception:  # noqa: BLE001 - quarantine, never crash
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            try:
                path.replace(path.with_name(
                    f"{path.name}.corrupt-{stamp}"))
            except OSError:
                pass
            return None

    def _save(self) -> None:
        from ..storage.atomic_write import atomic_write_json
        atomic_write_json(self.personas_path, {
            "version": 1, "updated_at": _now(),
            "personas": [p.to_dict() for p in self._personas.values()]})

    def _load(self) -> None:
        data = self._read_json(self.personas_path)
        rows = (data or {}).get("personas") or []
        for row in rows:
            try:
                p = Persona.from_dict(row)
            except Exception:  # noqa: BLE001 - skip a broken row
                continue
            self._personas[p.id] = p
        if not self._personas:
            for role, name, voice, genre in _SEED:
                p = Persona(id=_slug(name), name=name, role=role,
                            voice=voice, genre_affinities=[genre],
                            growth_log=[{"at": _now(),
                                         "note": f"joined the house as "
                                                 f"{ROLES[role].title}"}])
                self._personas[p.id] = p
            self._save()

    # ── roster / personas ────────────────────────────────────────────────
    def roster(self) -> list[dict[str, Any]]:
        """Roles with craft profiles + persona counts (chat-screen ready)."""
        out = []
        for role in ROLE_ORDER:
            prof, people = ROLES[role], self.list_personas(role)
            out.append({
                "role": role, "title": prof.title,
                "description": prof.description,
                "responsibilities": list(prof.responsibilities),
                "style_traits": list(prof.style_traits),
                "qa_duties": list(prof.qa_duties),
                "output_kind": prof.output_kind,
                "persona_count": len(people),
                "personas": [{"id": p.id, "name": p.name, "voice": p.voice,
                              "genre_affinities": p.genre_affinities,
                              "works": len(p.bibliography)}
                             for p in people]})
        return out

    def list_personas(self, role: str | None = None) -> list[Persona]:
        people = list(self._personas.values())
        if role:
            want = normalize_role(role)
            people = [p for p in people if p.role == want]
        return sorted(people, key=lambda p: (ROLE_ORDER.index(p.role),
                                             p.name))

    def persona(self, id_or_name: str) -> Persona | None:
        key = _slug(str(id_or_name or ""))
        if key in self._personas:
            return self._personas[key]
        for p in self._personas.values():
            if p.name.lower() == str(id_or_name).strip().lower():
                return p
        return None

    def _resolve(self, who: Any) -> Persona:
        if isinstance(who, Persona):
            return self._personas.get(who.id, who)
        if isinstance(who, dict):
            who = who.get("id") or who.get("name") or ""
        p = self.persona(str(who))
        if p is None:
            # a bare role name picks that role's first persona
            try:
                people = self.list_personas(str(who))
            except ValueError:
                people = []
            if people:
                return people[0]
            raise ValueError(f"no such persona {who!r}")
        return p

    def create_persona(self, role: str, name: str = "", voice: str = "",
                       genre: str = "", **kw: Any) -> Persona:
        """Commission a new persistent individual in a role."""
        role = normalize_role(role)
        with self._lock:
            if not name:
                used = {p.name for p in self._personas.values()}
                name = next((n for n in _NAME_BANK if n not in used),
                            f"{ROLES[role].title} {len(self._personas) + 1}")
            pid, base, n = _slug(name), _slug(name), 2
            while pid in self._personas:
                pid, n = f"{base}-{n}", n + 1
            p = Persona(
                id=pid, name=name, role=role,
                voice=voice or f"a {ROLES[role].title.lower()}'s voice, "
                               "still finding its edges",
                genre_affinities=[genre] if genre else [],
                model_tier=(str(kw.get("model_tier") or "")
                            if str(kw.get("model_tier") or "")
                            in ("small", "standard", "strong") else ""),
                model=str(kw.get("model") or ""),
                preferences=dict(kw.get("preferences") or {}),
                growth_log=[{"at": _now(),
                             "note": f"commissioned as {ROLES[role].title}"}])
            self._personas[pid] = p
            self._save()
            return p

    def remember(self, who: Any, note: str) -> Persona:
        p = self._resolve(who)
        with self._lock:
            p.memory_notes.append({"at": _now(), "note": str(note)})
            self._save()
        return p

    def record_work(self, who: Any, work: str | dict[str, Any]) -> Persona:
        """Bibliography + growth: style-drift note vs the previous work."""
        p = self._resolve(who)
        entry = ({"title": str(work)} if isinstance(work, str)
                 else dict(work))
        entry.setdefault("title", "Untitled")
        entry.setdefault("kind", p.profile.output_kind)
        entry.setdefault("at", _now())
        with self._lock:
            drift_note = ""
            text = str(entry.get("text") or "")
            prior = next((str(w.get("text") or "")
                          for w in reversed(p.bibliography)
                          if w.get("text")), "")
            if text and prior:
                try:
                    from .voiceprint import drift_score, fingerprint
                    d = drift_score(fingerprint(prior), fingerprint(text))
                    drift_note = (f"style drift {d:.2f} vs previous work — "
                                  + ("voice holding steady" if d < 0.25 else
                                     "voice moving; new territory" if d < 0.55
                                     else "marked reinvention"))
                    entry["style_drift"] = round(float(d), 3)
                except Exception:  # noqa: BLE001 - drift is advisory
                    drift_note = ""
            if not drift_note:
                drift_note = (f"work #{len(p.bibliography) + 1} recorded; "
                              f"the {p.profile.title.lower()}'s hand "
                              "steadies with practice")
            if text:
                entry["text"] = text[:4000]  # excerpt kept for drift checks
            p.bibliography.append(entry)
            p.growth_log.append({"at": _now(),
                                 "note": f"recorded '{entry['title']}': "
                                         f"{drift_note}"})
            self._save()
        return p

    # ── per-role model routing ───────────────────────────────────────────
    #: Sensible defaults: small/fast where the work is mechanical or
    #: high-volume (copy editing, beta reading, archive scanning),
    #: strong where judgement/invention carries the piece (novelist,
    #: developmental editor, critic, translator, poet), standard between.
    #: Override per role with env ``NM_LITERARY_MODEL_<ROLE>`` (a tier
    #: name small|standard|strong, or a concrete model name) or per
    #: persona via ``persona.model_tier`` / ``create_persona(model_tier=)``.
    ROLE_TIERS = {
        "novelist": "strong", "poet": "strong",
        "developmental_editor": "strong", "critic": "strong",
        "translator": "strong",
        "short_story_writer": "standard", "playwright": "standard",
        "screenwriter": "standard", "essayist": "standard",
        "biographer": "standard", "line_editor": "standard",
        "publisher": "standard", "agent": "standard",
        "storyteller": "standard",
        "copy_editor": "small", "beta_reader": "small",
        "archivist": "small", "librarian": "small",
    }
    _TIER_QUALITY = {"small": 0.25, "standard": 0.55, "strong": 0.85}
    _TIER_TEMP = {"small": 0.3, "standard": 0.7, "strong": 0.85}
    #: Concrete default local model per role (registry entry id in
    #: tools/provisioning_registry.py), by tier:
    #: * small tier → brain-qwen3-0.6b (Qwen3 0.6B GGUF, ~600 MB);
    #: * standard tier → brain-qwen3.5-4b (Qwen3.5 4B GGUF, ~3.4 GB);
    #: * strong tier → "" (no fixed local model: keep today's
    #:   broker/provider-default behaviour). The documented opt-in
    #:   alternative for strong roles is Qwen4-35B-A3B, selectable per
    #:   role via NM_LITERARY_MODEL_<ROLE>=brain-qwen4-35b-a3b (the
    #:   entry is opt-in — never installed unasked — see
    #:   docs/QWEN4_HARDWARE_FIT.md).
    #: The house provisioner installs these registry models first
    #: (models_provision._provision_house_entry), then assigns +
    #: ping-verifies; a role keeps its ROLE_MODELS default only when
    #: the ping verifies a model is actually answering.
    ROLE_MODELS = {
        "copy_editor": "brain-qwen3-0.6b", "beta_reader": "brain-qwen3-0.6b",
        "archivist": "brain-qwen3-0.6b", "librarian": "brain-qwen3-0.6b",
        "short_story_writer": "brain-qwen3.5-4b",
        "playwright": "brain-qwen3.5-4b",
        "screenwriter": "brain-qwen3.5-4b", "essayist": "brain-qwen3.5-4b",
        "biographer": "brain-qwen3.5-4b", "line_editor": "brain-qwen3.5-4b",
        "publisher": "brain-qwen3.5-4b", "agent": "brain-qwen3.5-4b",
        "storyteller": "brain-qwen3.5-4b",
        "novelist": "", "poet": "", "developmental_editor": "",
        "critic": "", "translator": "",
    }
    _ROLE_TASK_KIND = {
        "critic": "judge", "developmental_editor": "judge",
        "line_editor": "judge", "copy_editor": "judge",
        "beta_reader": "judge", "agent": "judge",
        "archivist": "summarize", "librarian": "summarize",
        "publisher": "chat", "biographer": "creative",
    }

    def resolve_model(self, who: Any) -> dict[str, Any]:
        """Tier/model for a persona: env override > persona > role default.

        ``NM_LITERARY_MODEL_<ROLE>`` may name a tier or a concrete model.
        Returns {role, persona, tier, model, quality, task_kind, source}.
        """
        import os
        p = self._resolve(who)
        env = os.environ.get(
            f"NM_LITERARY_MODEL_{p.role.upper()}", "").strip()
        tier, model, source = "", p.model, "role_default"
        if env:
            source = "env"
            if env.lower() in self._TIER_QUALITY:
                tier = env.lower()
            else:
                model = env
        if not tier and p.model_tier in self._TIER_QUALITY:
            tier, source = p.model_tier, "persona"
        if not tier:
            tier = self.ROLE_TIERS.get(p.role, "standard")
            if source == "env":  # env named a model, tier stays default
                pass
            elif p.model:
                source = "provisioned"
        if not model:
            # No persisted binding and no env override: the role's
            # concrete default local model (ROLE_MODELS). Strong roles
            # have none — the broker/provider default serves them.
            # The default belongs to the role's *default* tier: when
            # the tier in effect was overridden (persona/env) to
            # something else, the default-tier model would be wrong
            # for it, so it is not filled — the pool/assign decides.
            role_model = self.ROLE_MODELS.get(p.role, "")
            default_tier = self.ROLE_TIERS.get(p.role, "standard")
            if role_model and tier == default_tier:
                model, source = role_model, "role_model"
        return {"role": p.role, "persona": p.name, "persona_id": p.id,
                "tier": tier, "model": model,
                "quality": self._TIER_QUALITY[tier],
                "task_kind": self._ROLE_TASK_KIND.get(p.role, "creative"),
                "source": source}

    def set_model_tier(self, who: Any, tier: str) -> Persona:
        if tier not in self._TIER_QUALITY:
            raise ValueError(f"tier must be one of "
                             f"{sorted(self._TIER_QUALITY)}")
        p = self._resolve(who)
        with self._lock:
            p.model_tier = tier
            self._save()
        return p

    # ── model seam (brain_for, gated by books.write.model_available) ────
    def _model(self, persona: Persona, instruction: str,
               max_tokens: int = 900) -> str:
        """One model call routed by the persona's tier.

        Brain.chat supports ``tier=``, ``quality=`` (complexity-tier
        min-quality knob) and ``constraints=`` — all three are passed;
        a brain/router that rejects them falls back to a plain call.
        """
        try:
            from .write import model_available
            if not model_available(self.context):
                return ""
            from ..llm.base import Message, SamplingParams
            from ..llm.brain import brain_for
            route = self.resolve_model(persona)
            # Persona model binding (default): a provisioned
            # provider:model is called directly, not just tier-routed.
            # NM_HOUSE_BINDING=tier restores pure tier routing.
            import os as _os
            binding = (_os.environ.get("NM_HOUSE_BINDING") or "binding").strip().lower()
            bound = str(route.get("model") or "")
            if binding == "binding" and ":" in bound:
                provider_id, _, model_id = bound.partition(":")
                try:
                    from ..llm.providers import build_provider
                    prov = build_provider(provider_id, model=model_id,
                                          timeout=120.0, max_retries=1)
                    msgs0 = [Message.system(persona.persona_block() +
                                            "\nOutput only the work itself — no "
                                            "preamble, no meta-commentary."),
                             Message.user(instruction)]
                    resp0 = prov.chat(msgs0, SamplingParams(max_tokens=max_tokens))
                    if getattr(resp0, "ok", False) and (resp0.text or "").strip():
                        return resp0.text.strip()
                except Exception:  # noqa: BLE001 - fall through to tier routing
                    pass
            msgs = [Message.system(persona.persona_block() +
                                   "\nOutput only the work itself — no "
                                   "preamble, no meta-commentary."),
                    Message.user(instruction)]
            params = SamplingParams(
                temperature=self._TIER_TEMP[route["tier"]],
                max_tokens=max_tokens)
            brain = brain_for(self.context)
            # Concrete provisioned model ("provider:model") is binding:
            # route only to that provider (fallback allowed if it is
            # down, so the house never goes silent). Previously only
            # tier/quality were passed and any provider could serve.
            _route: dict[str, Any] = {}
            _model = str(route.get("model") or "")
            if ":" in _model:
                _provider = _model.split(":", 1)[0].strip().lower()
                if _provider:
                    _route = {"prefer": [_provider],
                              "allow_fallbacks": True,
                              "model": _model}
            try:
                resp = brain.chat(
                    msgs, params, task_kind=route["task_kind"],
                    tier=route["tier"], quality=route["quality"],
                    route=_route or None,
                    constraints={"min_quality": route["quality"],
                                 **({"tags_any": ["fast", "cheap"]}
                                    if route["tier"] == "small" else {})})
            except TypeError:  # older brain: honest plain fallback
                resp = brain.chat(msgs, params,
                                  task_kind=route["task_kind"])
            if getattr(resp, "ok", False):
                return (getattr(resp, "text", "") or "").strip()
        except Exception:  # noqa: BLE001 - floor below is real work
            pass
        return ""

    def _engine_or_none(self) -> Any:
        if self._engine is None:
            try:
                from .novel_engine import NovelEngine
                self._engine = NovelEngine(self.context)
            except Exception:  # noqa: BLE001
                return None
        return self._engine

    # ── standalone work dispatch ─────────────────────────────────────────
    def work(self, who: Any, task: str = "", **kw: Any) -> dict[str, Any]:
        """One persona, one task, standalone.  Returns an attributed
        envelope: {ok, persona, persona_id, role, kind, text, source, …}."""
        p = self._resolve(who)
        handler = getattr(self, f"_work_{p.role}")
        with self._lock:
            result = handler(p, str(task or ""), kw)
            result.setdefault("ok", True)
            result.update({"persona": p.name, "persona_id": p.id,
                           "role": p.role, "task": str(task or "")})
            p.memory_notes.append({
                "at": _now(),
                "note": f"{result.get('kind', p.profile.output_kind)}: "
                        f"{(task or result.get('title') or '')[:120]}"})
            self._save()
            return result

    def _rng(self, p: Persona, task: str) -> Random:
        seed = hashlib.sha256(f"{p.id}|{task}".encode()).hexdigest()
        return Random(int(seed[:12], 16))

    # ── creators ─────────────────────────────────────────────────────────
    _IMAGERY = {
        "sea": ["salt on the sill", "the tide counting its coins",
                "a gull's white arithmetic", "harbour light, drowned twice"],
        "city": ["neon in the puddles", "the last train sighing",
                 "windows lit like held breath", "asphalt after rain"],
        "love": ["your coat still on my chair", "the cup you left half-full",
                 "a name said softer than intended", "hands learning patience"],
        "death": ["the chair that keeps its shape", "dust in a shaft of light",
                  "a coat no one will wear again", "the garden going on"],
        "night": ["the moon's thin ledger", "stars doing their slow work",
                  "a window awake in the dark", "the hour before birds"],
        "default": ["light through a cracked door", "the weight of a held stone",
                    "rain rehearsing on the roof", "a road that remembers feet"],
    }

    def _imagery(self, topic: str) -> list[str]:
        low = topic.lower()
        for key, bank in self._IMAGERY.items():
            if key in low or (key == "sea" and any(
                    w in low for w in ("ocean", "tide", "shore", "sail"))):
                return bank
        return self._IMAGERY["default"]

    def _work_poet(self, p: Persona, task: str, kw: dict) -> dict:
        topic, form = _topic(task, kw), str(kw.get("form") or "free").lower()
        model = self._model(p, f"Write a {form} poem about {topic}.")
        if model:
            return {"kind": "poem", "title": topic.title(), "form": form,
                    "text": model, "source": "model"}
        rng, img = self._rng(p, task), self._imagery(topic)
        rng.shuffle(img := list(img))
        if form == "haiku":
            lines = [f"{topic} at first light",  # ~5
                     f"{img[0]} — the world holds still",  # ~7
                     "and lets it go"]  # 5
            metre = "5-7-5 syllables (approximate)"
        elif form in ("sonnet", "ballad"):
            n = 14 if form == "sonnet" else 12
            frames = [
                "I set {t} against the failing light",
                "and counted what the {i} could not hold",
                "the year turned once, and turned again to night",
                "what love had promised, time had quietly sold",
                "yet still {t} returns, unbidden, bright",
                "through {i}, through weather, through the cold",
                "no grief is final while the heart takes flight",
                "no joy is safe that will not bend and fold",
                "so let {t} stand where shadows gather deep",
                "and let the {i} keep what it must keep",
                "the rest is silence learning how to speak",
                "the rest is mercy, neither proud nor meek",
                "if this be all, then let it be enough:",
                "{t}, held gently, is the whole of love"]
            lines = [frames[i % len(frames)].format(
                t=topic, i=img[i % len(img)]) for i in range(n)]
            metre = ("iambic pentameter, ABAB CDCD EFEF GG (approximate)"
                     if form == "sonnet" else "ballad quatrains, ABAB")
        else:
            frames = ["{t} —", "first, {i}.",
                      "Then the long middle of it,", "the part no one photographs:",
                      "{i2}, and waiting,", "and the small courage of staying.",
                      "What I know now:", "{t} was never the event.",
                      "It was the weather around the event,", "{i3},",
                      "and us, learning its name", "by living in it."]
            lines = [f.format(t=topic, i=img[0], i2=img[1 % len(img)],
                              i3=img[2 % len(img)]) for f in frames]
            metre = "free verse, breath-length lines"
        stanzas = ["\n".join(lines[i:i + 4]) for i in range(0, len(lines), 4)] \
            if form != "haiku" else ["\n".join(lines)]
        text = "\n\n".join(stanzas)
        return {"kind": "poem", "title": topic.title(), "form": form,
                "text": text, "source": "heuristic", "metre": metre,
                "imagery": img,
                "syllables_per_line": [sum(_syllables(w) for w in _words(ln))
                                       for ln in lines]}

    def _piece(self, p: Persona, task: str, kw: dict, kind: str,
               instruction: str, floor: str, extra: dict | None = None) -> dict:
        model = self._model(p, instruction, max_tokens=1200)
        out = {"kind": kind, "title": _topic(task, kw).title(),
               "text": model or floor,
               "source": "model" if model else "heuristic"}
        out.update(extra or {})
        return out

    def _work_short_story_writer(self, p, task, kw):
        t, img = _topic(task, kw), self._imagery(_topic(task, kw))
        floor = (
            f"The morning it happened, {t} was the last thing on Wren's mind. "
            f"She was watching {img[0]}, thinking about the letter she had not "
            "answered, when the knock came — three taps, the old signal, the "
            "one nobody used anymore.\n\n"
            "\"You kept it,\" her brother said from the doorway. Not a "
            "question. He had aged in the specific way of people who sleep "
            "badly and lie about it. \"All these years, you kept it.\"\n\n"
            "She had. In the drawer under the winter gloves, wrapped in the "
            "scarf their mother had knitted the year everything went wrong. "
            "Wren had told herself it was evidence. Standing there, with "
            f"{img[1]} between them like a held breath, she understood it "
            "had only ever been a promise she was keeping to herself.\n\n"
            "\"Take it,\" she said, and was surprised at how light the words "
            "were. \"It was never mine. That's the whole story, isn't it? "
            "It was never mine, and I carried it anyway.\"\n\n"
            "He took it the way you take something sleeping. At the gate he "
            "stopped. \"Wren.\" He did not turn around. \"Thank you for "
            "carrying it.\" And the street, ordinary as bread, let him go.")
        return self._piece(p, task, kw, "short_story",
                           f"Write a complete short story about {t}, with a "
                           "single turn that reframes the opening.", floor,
                           {"arc": "setup → confrontation → release"})

    def _work_playwright(self, p, task, kw):
        t, img = _topic(task, kw), self._imagery(_topic(task, kw))
        floor = (
            f"SCENE: A kitchen, late. {img[0].capitalize()} beyond the window. "
            "MARA (40s) washes a cup that is already clean. JONAH (40s) "
            "enters, coat on, keys in hand — a man dressed for leaving.\n\n"
            "JONAH: The car's warm.\n"
            "MARA: (not turning) You warmed the car for a conversation?\n"
            "JONAH: I warmed it so I wouldn't use the cold as an excuse.\n"
            "MARA: And this? (sets the cup down, precisely) Is this the part "
            f"where we finally talk about {t}?\n"
            "JONAH: This is the part where I stop rehearsing it in the "
            "shower.\n"
            "MARA: Then sit. People who are staying sit down.\n\n"
            "(Beat. JONAH looks at the chair as if it has asked him a "
            "question. He sits. He does not take off his coat — not yet.)\n\n"
            "JONAH: I don't know how to start.\n"
            "MARA: You just did. (sits opposite) Again. Slower.")
        return self._piece(p, task, kw, "play_scene",
                           f"Write a playable stage scene about {t}: "
                           "dialogue, beats, stage directions.", floor,
                           {"characters": ["MARA", "JONAH"]})

    def _work_screenwriter(self, p, task, kw):
        t, img = _topic(task, kw), self._imagery(_topic(task, kw))
        floor = (
            "INT. FERRY TERMINAL - DAWN\n\n"
            f"Fluorescent hum. {img[0].capitalize()}. ELENA (30s), duffel "
            "over one shoulder, watches the DEPARTURES board flip: DELAYED. "
            "DELAYED. DELAYED.\n\n"
            "ELENA\n(to no one)\nOf course you are.\n\n"
            "A MAN in a harbour jacket, TOMAS (50s), sets down two paper "
            "cups. Slides one toward her without looking.\n\n"
            "TOMAS\nIt does that when it's deciding.\n"
            "ELENA\nThe board?\n"
            "TOMAS\nThe weather. The board just tells on it.\n\n"
            f"She almost smiles. Outside, {img[1]}. The board flips again — "
            "BOARDING. Elena doesn't move.\n\n"
            "ELENA\nWhat if I don't get on?\n"
            "TOMAS\nThen you'll know by lunch whether that was "
            f"{t}, or just fear wearing its coat.\n\n"
            "She picks up the cup. Drinks. Picks up the duffel — and walks "
            "toward the gate, slower than the crowd, but walking.")
        return self._piece(p, task, kw, "screenplay_scene",
                           f"Write a screenplay scene about {t} in proper "
                           "format: slugline, action, dialogue.", floor,
                           {"slugline": "INT. FERRY TERMINAL - DAWN"})

    def _work_essayist(self, p, task, kw):
        t = _topic(task, kw)
        floor = (
            f"We talk about {t} as if it were a verdict. It is not; it is a "
            "practice, and the difference matters more than the debate "
            "usually allows.\n\n"
            "Consider the strongest version of the other side first, because "
            f"it deserves it: {t}, handled carelessly, does real harm, and "
            "the people who warn about that harm are not simply afraid of "
            "change. They have receipts. Any honest account starts by "
            "admitting the receipts exist.\n\n"
            "And yet. The history of every durable human practice — reading, "
            "marriage, money, the novel itself — is a history of things "
            "declared corrosive right up until they became load-bearing. "
            f"The question was never whether {t} would change us. It was "
            "whether we would do the changing deliberately, with our eyes "
            "open, or let it happen to us while we argued about the "
            "headline.\n\n"
            f"So here is the modest proposal: judge {t} the way we judge a "
            "craft — by its best practitioners, its failure modes named "
            "plainly, and whether the people inside it are becoming more "
            "capable or less. That standard is harder than outrage and "
            "harder than hype. It is also the only one that has ever "
            "worked.")
        return self._piece(p, task, kw, "essay",
                           f"Write an essay about {t}: thesis, concession, "
                           "evidence, turn.", floor,
                           {"thesis": f"{t} is a practice, not a verdict"})

    def _work_biographer(self, p, task, kw):
        subject = _topic(task, kw)
        notes = str(kw.get("text") or kw.get("notes") or "").strip()
        model = self._model(p, f"Write a biographical profile of {subject} "
                           f"from these notes only; invent no dates or "
                           f"quotes.\n\n{notes}")
        if model:
            return {"kind": "biography", "title": subject.title(),
                    "text": model, "source": "model"}
        facts = _sentences(notes)
        body = (" ".join(facts) if facts else
                f"The record of {subject} begins, as most records do, in "
                "the middle of things — with work already underway and the "
                "early chapters preserved only in other people's "
                "recollections.")
        text = (f"{subject.title()} — a life in the evidence\n\n{body}\n\n"
                "What the sources agree on is the shape of the work and the "
                "people it gathered around it; what they dispute, they "
                "dispute in the usual places — motive, credit, and the "
                "order of turning points. A responsible biography leaves "
                "those seams visible rather than stitching them shut.")
        return {"kind": "biography", "title": subject.title(), "text": text,
                "source": "heuristic",
                "research_gaps": ["birth/early-life records not supplied",
                                  "primary letters/diaries not consulted",
                                  "dates require source verification"],
                "facts_used": facts}

    def _work_storyteller(self, p, task, kw):
        t, img = _topic(task, kw), self._imagery(_topic(task, kw))
        floor = (
            f"Now — settle. This is the tale of {t}, and if you've heard it "
            "before, you've heard it wrong, because the teller before me "
            "left out the important part.\n\n"
            f"There was once a keeper of {img[0]}, who counted everything "
            "twice and trusted nothing once. And every night the keeper "
            "said the words — say them with me — \"What is kept is kept, "
            "and what is given returns.\" Again. Louder. The tale needs "
            "your voices to stand up.\n\n"
            f"One winter, {t} came to the keeper's door with empty hands "
            "and a full heart, which is the most dangerous combination "
            "there is. The keeper counted twice. Trusted nothing once. "
            "And then — ah, here is the part they leave out — the keeper "
            "opened the door anyway.\n\n"
            "What is kept is kept, and what is given returns. The keeper "
            "gave the last of the store, and by spring the store was "
            "fuller than counting could explain. I did not say it was "
            "magic. I said it returns. There is a difference, and the "
            "difference is the whole tale.")
        return self._piece(p, task, kw, "tale",
                           f"Tell an oral tale about {t} with a refrain and "
                           "audience hooks.", floor,
                           {"refrain": "What is kept is kept, and what is "
                                       "given returns."})

    def _work_novelist(self, p, task, kw):
        title = str(kw.get("title") or "").strip()
        premise = _topic(task, kw)
        slug = str(kw.get("slug") or "").strip()
        result: dict[str, Any] = {"kind": "chapter", "source": "heuristic"}
        if slug:
            engine = self._engine_or_none()
            if engine is not None and hasattr(engine, "write"):
                try:
                    written = engine.write(
                        slug, n=int(kw.get("chapters") or kw.get("n") or 1),
                        direction=str(kw.get("direction") or "faithful"))
                    result.update({"source": "engine", "engine_result": written,
                                   "text": str((written or {}).get("text")
                                               or (written or {}).get("summary")
                                               or f"Chapter commissioned on "
                                                  f"'{slug}' via NovelEngine.")})
                except Exception as exc:  # noqa: BLE001
                    result.update({"ok": False,
                                   "text": f"NovelEngine write failed for "
                                           f"'{slug}': {exc}"})
            else:
                result.update({"ok": False,
                               "text": "No NovelEngine available to write "
                                       f"'{slug}'."})
        else:
            img = self._imagery(premise)
            model = self._model(p, f"Write the opening chapter of a novel: "
                                f"{premise}. Title: {title or 'untitled'}.",
                                max_tokens=1400)
            floor = (
                f"Chapter One\n\nThe letter arrived on the morning {premise} "
                f"stopped being a rumour and became a fact with her name on "
                f"it. Sera read it standing up, {img[0]} at her back, "
                "because sitting down felt like agreeing to something.\n\n"
                "\"You knew,\" she said to the empty room. The room, which "
                "had known for years, said nothing — rooms are loyal that "
                "way, and useless.\n\n"
                "By noon she had packed one bag and unpacked it twice. By "
                f"evening, {img[1]}, she understood the thing the letter "
                "had actually said, underneath the thing it had written: "
                "the past was not finished with her, and it had sent "
                "someone to collect.\n\n"
                "She locked the door, left the key where only one person "
                "would look, and went to meet it.")
            result.update({"text": model or floor,
                           "source": "model" if model else "heuristic"})
        result["title"] = title or premise.title()
        # a commission is recorded in the bibliography either way
        self.record_work(p, {"title": result["title"], "kind": "novel",
                             "slug": slug, "premise": premise,
                             "text": result.get("text", "")})
        result["bibliography_count"] = len(p.bibliography)
        return result

    # ── judges & editors (reuse collab.CriticAgent / StyleAnalyzer) ─────
    def _subject_text(self, task: str, kw: dict) -> str:
        return str(kw.get("text") or kw.get("chapter") or task or "").strip()

    @staticmethod
    def stylometry(text: str) -> dict[str, Any]:
        """Instant stylometry: the measurable fingerprint of a passage —
        sentence music, dialogue share, lexical diversity, function-word
        profile, punctuation habits.  Pure Python, always available."""
        import statistics
        sents, words = _sentences(text), _words(text)
        lens = [len(_words(s)) for s in sents] or [0]
        low = [w.lower() for w in words]
        function = ("the", "and", "of", "to", "a", "in", "was", "he",
                    "she", "it", "with", "as", "but", "not")
        return {
            "words": len(words), "sentences": len(sents),
            "mean_sentence_words": round(statistics.mean(lens), 1),
            "sentence_length_stdev": round(
                statistics.pstdev(lens), 1) if len(lens) > 1 else 0.0,
            "dialogue_ratio": round(
                sum(1 for s in sents if '"' in s or "“" in s)
                / max(len(sents), 1), 3),
            "lexical_diversity": round(len(set(low)) / max(len(low), 1), 3),
            "mean_syllables_per_word": round(
                sum(_syllables(w) for w in words) / max(len(words), 1), 2),
            "function_word_profile": {
                w: round(low.count(w) / max(len(low), 1), 4)
                for w in function if low.count(w)},
            "punctuation_per_1k": {
                ch: round(text.count(ch) / max(len(words), 1) * 1000, 1)
                for ch in "—;:!?…"},
            "question_ratio": round(
                sum(1 for s in sents if s.rstrip().endswith("?"))
                / max(len(sents), 1), 3),
        }

    def _critique(self, lens: str, text: str, task: str):
        from .collab import CriticAgent
        return CriticAgent(self.context).review(
            text, {"summary": task[:200]}, persona=lens)

    def _work_critic(self, p, task, kw):
        text = self._subject_text(task, kw)
        if not text:
            return {"kind": "review", "ok": False,
                    "text": "Nothing to review: supply the text/chapter."}
        c = self._critique("brutal", text, task)
        sents = _sentences(text)
        quote = max(sents, key=len)[:160] if sents else ""
        score = round(c.score * 100)
        model = self._model(p, f"Review this work as a critic. Score it, "
                            f"quote evidence, give a verdict.\n\n{text[:6000]}")
        floor = (f"Verdict: {c.verdict} — {score}/100.\n"
                 + (f"Strengths: {'; '.join(c.strengths)}\n" if c.strengths else "")
                 + (f"Issues: {'; '.join(c.issues)}\n" if c.issues else "")
                 + (f"Consider: {'; '.join(c.suggestions)}\n" if c.suggestions else "")
                 + (f"Evidence, the longest sentence doing the most work: "
                    f"\"{quote}\"" if quote else ""))
        return {"kind": "review", "text": model or floor,
                "source": "model" if model else "heuristic",
                "score": score, "verdict": c.verdict,
                "strengths": c.strengths, "issues": c.issues,
                "suggestions": c.suggestions, "quoted": quote,
                "stylometry": self.stylometry(text)}

    def _work_beta_reader(self, p, task, kw):
        text = self._subject_text(task, kw)
        if not text:
            return {"kind": "reader_reaction", "ok": False,
                    "text": "Nothing to read: supply the text/chapter."}
        c = self._critique("beta", text, task)
        paras = _paragraphs(text)
        skim, lean = [], []
        for i, para in enumerate(paras, 1):
            w = len(_words(para))
            if w > 140 and '"' not in para and "“" not in para:
                skim.append(i)
            if '"' in para or "“" in para or para.rstrip().endswith("?"):
                lean.append(i)
        pronouns = len(re.findall(r"\b(he|she|they|it|him|her|them)\b",
                                  text, re.I))
        density = pronouns / max(len(_words(text)), 1)
        confused = density > 0.06
        would = c.score >= 0.5
        floor = (
            f"Okay, honest reader report. I leaned in at paragraph(s) "
            f"{lean or '— none really grabbed me'}"
            + (f"; I skimmed paragraph(s) {skim} (long, no dialogue, my "
               "eyes slid off)" if skim else "; nothing made me skim")
            + (". I got confused about who was who — lots of pronouns, not "
               "enough names." if confused else
               ". I always knew who was who.")
            + (f" Would I keep reading? {'Yes — I want the next chapter.' if would else 'Not yet. Something has to hook me harder first.'}"))
        model = self._model(p, f"React to this chapter as a beta reader: "
                            f"where you skimmed, leaned in, got confused, "
                            f"whether you'd continue.\n\n{text[:6000]}")
        return {"kind": "reader_reaction", "text": model or floor,
                "source": "model" if model else "heuristic",
                "score": round(c.score * 100), "verdict": c.verdict,
                "skim_paragraphs": skim, "lean_in_paragraphs": lean,
                "confused": confused, "would_continue": would,
                "issues": c.issues, "stylometry": self.stylometry(text)}

    def _work_developmental_editor(self, p, task, kw):
        text = self._subject_text(task, kw)
        if not text:
            return {"kind": "developmental_pass", "ok": False,
                    "text": "Nothing to edit: supply the text/chapter."}
        c = self._critique("editor", text, task)
        paras, sents = _paragraphs(text), _sentences(text)
        para_words = [len(_words(x)) for x in paras] or [0]
        dialogue = sum(1 for s in sents if '"' in s or "“" in s)
        edits: list[dict[str, Any]] = []
        if paras and para_words[0] > 160:
            edits.append({"where": "paragraph 1", "issue": "opening buries "
                          "the hook", "fix": "cut to the first moment of "
                          "tension; move background after it"})
        if len(paras) >= 3:
            mid = para_words[len(para_words) // 2]
            if mid > 1.8 * (sum(para_words) / len(para_words)):
                edits.append({"where": f"paragraph {len(para_words)//2 + 1}",
                              "issue": "sagging middle — longest paragraph "
                                       "carries exposition",
                              "fix": "split it around a decision or a "
                                     "revelation; end a scene on a turn"})
        if sents and dialogue / len(sents) < 0.08:
            edits.append({"where": "throughout", "issue": "almost no "
                          "dialogue — conflict is narrated, not enacted",
                          "fix": "convert one reported confrontation into "
                                 "a spoken scene"})
        if text.rstrip() and text.rstrip()[-1] not in "?\"”":
            edits.append({"where": "final paragraph", "issue": "chapter "
                          "closes flat, no forward pull",
                          "fix": "end on a question, arrival, or decision "
                                 "that costs something"})
        # the developmental verdict judges STRUCTURE only — a soundly
        # built chapter in rotten prose ships structurally and the critic
        # may still dissent on the prose.  That disagreement is the point.
        structural = len(edits)
        for issue in c.issues[:3]:
            edits.append({"where": "structure", "issue": issue,
                          "fix": "address at scene level before line work"})
        if not edits:
            edits.append({"where": "structure", "issue": "no structural "
                          "fault found", "fix": "proceed to line edit"})
        verdict = ("ship" if structural == 0 else
                   "rewrite" if structural >= 3 else "revise")
        model = self._model(p, f"Developmental edit: structure, pacing, "
                            f"scene purpose, concrete fixes.\n\n{text[:6000]}")
        floor = (f"Structural verdict: {verdict}. {len(paras)} paragraph(s), "
                 f"{len(_words(text))} words, dialogue in {dialogue}/"
                 f"{len(sents)} sentences.\n" + "\n".join(
                     f"- [{e['where']}] {e['issue']} → {e['fix']}"
                     for e in edits))
        return {"kind": "developmental_pass", "text": model or floor,
                "source": "model" if model else "heuristic",
                "verdict": verdict, "score": round(c.score * 100),
                "edits": edits, "paragraphs": len(paras),
                "dialogue_ratio": round(dialogue / max(len(sents), 1), 3),
                "stylometry": self.stylometry(text)}

    _FILTER_FIX = [
        (re.compile(r"\b(she|he|they|I) (saw|watched|noticed) that\b", re.I),
         "cut the filter — render what was seen directly"),
        (re.compile(r"\b(felt|seemed|appeared) (?:very |really )?(\w+)", re.I),
         "telling an emotion — show it in the body instead"),
    ]

    def _work_line_editor(self, p, task, kw):
        text = self._subject_text(task, kw)
        if not text:
            return {"kind": "line_pass", "ok": False,
                    "text": "Nothing to edit: supply the text/chapter."}
        from .collab import StyleAnalyzer
        report = StyleAnalyzer().analyze(text)
        edits: list[dict[str, Any]] = []
        for i, sent in enumerate(_sentences(text), 1):
            for pat, why in self._FILTER_FIX:
                if pat.search(sent):
                    edits.append({"sentence": i, "issue": why,
                                  "before": sent[:200],
                                  "after": (sent[:160] + "  [show the "
                                            "feeling in the body — hands, "
                                            "breath, posture]")
                                  if "felt" in why else
                                  pat.sub("", sent).strip().capitalize()[:200]})
                    break
            else:
                if len(_words(sent)) > 38:
                    edits.append({"sentence": i, "issue": "sentence runs "
                                  f"{len(_words(sent))} words — rhythm "
                                  "sags", "before": sent[:200],
                                  "after": "split at the strongest clause "
                                           "break; let the second half land "
                                           "alone"})
                elif re.search(r"\b(very|really|just|quite)\b", sent, re.I):
                    edits.append({"sentence": i, "issue": "intensifier "
                                  "doing no work", "before": sent[:200],
                                  "after": re.sub(
                                      r"\b(very|really|just|quite)\s+", "",
                                      sent, flags=re.I)[:200]})
            if len(edits) >= 12:
                break
        c = self._critique("line", text, task)
        model = self._model(p, f"Line edit: quote weak sentences, give "
                            f"concrete rewrites.\n\n{text[:6000]}")
        floor = ("Line pass — " + (f"{len(edits)} concrete edit(s):\n" +
                 "\n".join(f"- S{e['sentence']}: {e['issue']}\n"
                           f"  before: {e['before']}\n  after:  {e['after']}"
                           for e in edits) if edits else
                 "clean at sentence level; no filter fog, no sagging "
                 "sentences found."))
        return {"kind": "line_pass", "text": model or floor,
                "source": "model" if model else "heuristic",
                "verdict": c.verdict, "score": round(c.score * 100),
                "edits": edits, "style_report": report,
                "stylometry": self.stylometry(text)}

    def _work_copy_editor(self, p, task, kw):
        text = self._subject_text(task, kw)
        if not text:
            return {"kind": "copy_pass", "ok": False,
                    "text": "Nothing to copy-edit: supply the text."}
        changes: list[dict[str, Any]] = []
        out = text

        def apply(pat: str, repl: Any, label: str, flags: int = 0) -> None:
            nonlocal out
            new, n = re.subn(pat, repl, out, flags=flags)
            if n:
                changes.append({"fix": label, "count": n})
                out = new

        apply(r"[ \t]{2,}", " ", "collapsed repeated spaces")
        apply(r"\s+([,.!?;:])", r"\1", "removed space before punctuation")
        apply(r"([,.!?;:])([A-Za-z])", r"\1 \2",
              "added space after punctuation")
        apply(r"\b(\w+)(\s+\1\b)+", r"\1", "removed duplicated word",
              flags=re.I)
        apply(r"(^|[.!?]\s+)([a-z])",
              lambda m: m.group(1) + m.group(2).upper(),
              "capitalised sentence starts", flags=re.M)
        apply(r"\bi\b", "I", "capitalised pronoun I")
        apply(r"\s+\n", "\n", "trimmed trailing whitespace")
        if out and out.rstrip()[-1] not in ".!?\"”":
            out = out.rstrip() + "."
            changes.append({"fix": "added terminal full stop", "count": 1})
        return {"kind": "copy_pass", "text": out, "edited_text": out,
                "source": "heuristic", "changes": changes,
                "verdict": "ship" if not changes else "revise"}

    # ── translator: model, or honest glossary/segment report ────────────
    _IDIOMS = ("break the ice", "piece of cake", "under the weather",
               "hit the books", "once in a blue moon", "spill the beans",
               "the ball is in your court", "raining cats and dogs",
               "cost an arm and a leg", "let the cat out of the bag")

    def _work_translator(self, p, task, kw):
        text = self._subject_text(task, kw)
        language = str(kw.get("language") or kw.get("target_language")
                       or kw.get("to") or "").strip()
        if not language:
            m = re.search(r"\b(?:to|into)\s+([A-Z][a-z]+)\b", task)
            language = m.group(1) if m else ""
        if not text or text.lower() == task.lower() and not kw.get("text"):
            # task may be "translate X to French" with X inline after colon
            m = re.search(r":\s*(.+)$", task, re.S)
            text = m.group(1).strip() if m else text
        if not text:
            return {"kind": "translation", "ok": False, "translated": False,
                    "text": "Nothing to translate: supply the text."}
        if not language:
            return {"kind": "translation", "ok": False, "translated": False,
                    "text": "No target language given."}
        model = self._model(p, f"Translate into {language}, preserving "
                            f"register, names and numbers exactly. Output "
                            f"only the translation.\n\n{text[:6000]}",
                            max_tokens=1400)
        if model:
            return {"kind": "translation", "text": model,
                    "translated": True, "language": language,
                    "source": "model"}
        # honest floor: segment + glossary report, never a fake translation
        segments = [{"n": i, "source": s, "words": len(_words(s))}
                    for i, s in enumerate(_sentences(text), 1)]
        _starters = {"The", "It", "She", "He", "They", "Hello", "And",
                     "But", "When", "Then", "This", "That", "There"}
        names = sorted(set(re.findall(r"\b[A-Z][a-z]{2,}\b", text))
                       - _starters)
        numbers = re.findall(r"\b\d[\d,.:/]*\b", text)
        idioms = [i for i in self._IDIOMS if i in text.lower()]
        freq: dict[str, int] = {}
        for w in _words(text.lower()):
            if len(w) > 5:
                freq[w] = freq.get(w, 0) + 1
        glossary = [{"term": w, "occurrences": n,
                     "note": "fix one rendering and hold it"}
                    for w, n in sorted(freq.items(), key=lambda kv: -kv[1])
                    if n >= 2][:12]
        report = (
            f"Translation into {language} needs a live model — none is "
            "answering, so I will not fake one. Here is the preparation a "
            f"translator does first: {len(segments)} segment(s), "
            f"{len(_words(text))} words.\n"
            f"Preserve exactly — names: {', '.join(names) or 'none'}; "
            f"numbers/dates: {', '.join(numbers) or 'none'}.\n"
            + (f"Idioms needing non-literal renderings: {', '.join(idioms)}.\n"
               if idioms else "")
            + (f"Glossary terms to fix before starting: "
               f"{', '.join(g['term'] for g in glossary)}.\n" if glossary else "")
            + "Segments:\n" + "\n".join(
                f"{s['n']}. ({s['words']}w) {s['source']}" for s in segments))
        return {"kind": "translation", "text": report, "translated": False,
                "language": language, "source": "heuristic",
                "segments": segments, "glossary": glossary,
                "preserve": {"names": names, "numbers": numbers},
                "idioms": idioms}

    # ── trade roles: publisher / agent / archivist / librarian ──────────
    def _work_publisher(self, p, task, kw):
        slug = str(kw.get("slug") or "").strip()
        title = str(kw.get("title") or _topic(task, kw)).title()
        genre = str(kw.get("genre") or "fiction")
        status = None
        if slug:
            engine = self._engine_or_none()
            if engine is not None and hasattr(engine, "status"):
                try:
                    status = engine.status(slug)
                except Exception as exc:  # noqa: BLE001
                    status = {"error": str(exc)}
        cadence = str(kw.get("cadence") or "weekly chapters, one rest week "
                                           "in four")
        plan = [
            {"phase": "positioning", "when": "weeks 1-2",
             "actions": [f"fix the {genre} shelf and the one-line promise",
                         "cover brief + blurb tested on beta readers"]},
            {"phase": "serial release", "when": "from week 3",
             "actions": [f"cadence: {cadence}",
                         "each chapter ends on a forward pull",
                         "reader feedback logged and answered in-house"]},
            {"phase": "collection", "when": "at arc end",
             "actions": ["line + copy pass over the full arc",
                         "collected edition with bonus material"]},
            {"phase": "backlist", "when": "ongoing",
             "actions": ["keep the archive status current",
                         "recommendation hooks for the librarian"]},
        ]
        text = (f"Release plan for '{title}' ({genre}).\n" + "\n".join(
            f"- {s['phase']} ({s['when']}): {'; '.join(s['actions'])}"
            for s in plan)
            + "\nRisks: cadence slips kill serial trust — bank two chapters "
              "before launch; positioning drift — the promise on the cover "
              "is the contract.")
        model = self._model(p, f"Release plan for '{title}' ({genre}): "
                            f"cadence, channels, milestones, risks. "
                            f"Brief: {task}")
        return {"kind": "release_plan", "title": title,
                "text": model or text,
                "source": "model" if model else "heuristic",
                "cadence": cadence, "plan": plan, "status": status,
                "risks": ["cadence slips", "positioning drift"]}

    def _work_agent(self, p, task, kw):
        premise = str(kw.get("premise") or task or "").strip()
        genre = str(kw.get("genre") or "")
        words = len(_words(premise))
        hooks = sum(1 for w in ("secret", "betray", "revenge", "forbidden",
                                "last", "only", "must", "dies", "love",
                                "power", "hidden", "curse", "heir")
                    if w in premise.lower())
        score = max(5, min(95, 30 + hooks * 9 + (15 if words >= 25 else
                                                  words // 2)
                           + (10 if genre else 0)))
        verdict = ("sign" if score >= 70 else
                   "revise-and-resubmit" if score >= 45 else "pass")
        reasons = [f"premise clarity: {words} words — "
                   + ("enough to judge" if words >= 25 else
                      "thin; the hook needs spelling out"),
                   f"hook density: {hooks} marketable element(s) named",
                   "genre shelf: " + (genre or "unstated — editors buy "
                                      "shelves, name one")]
        text = (f"Acquisition verdict: {verdict} ({score}/100).\n"
                + "\n".join(f"- {r}" for r in reasons)
                + ("\nNext: full manuscript + synopsis; I take it to "
                   "editors who buy this shelf." if verdict == "sign" else
                   "\nNext: sharpen the hook and name the shelf, then "
                   "resubmit." if verdict != "pass" else
                   "\nNext: not for my list — no false hope. The premise "
                   "needs a sharper engine."))
        model = self._model(p, f"As a literary agent, verdict on this "
                            f"premise ({genre or 'genre unstated'}): "
                            f"{premise}")
        return {"kind": "acquisition_verdict", "text": model or text,
                "source": "model" if model else "heuristic",
                "score": score, "verdict": verdict, "reasons": reasons}

    def _delegate(self, p, task, kw, kind, method_names, arg):
        engine = self._engine_or_none()
        if engine is None:
            return {"kind": kind, "ok": False, "source": "heuristic",
                    "text": "The NovelEngine is not available, so the "
                            "shelves cannot be checked right now — I will "
                            "not invent catalogue entries."}
        for name in method_names:
            fn = getattr(engine, name, None)
            if callable(fn):
                try:
                    data = fn(arg)
                except Exception as exc:  # noqa: BLE001
                    return {"kind": kind, "ok": False, "source": "engine",
                            "text": f"Engine {name}({arg!r}) failed: {exc}"}
                return {"kind": kind, "ok": True, "source": "engine",
                        "engine_method": name, "data": data,
                        "text": self._summarise(kind, arg, data)}
        return {"kind": kind, "ok": False, "source": "heuristic",
                "text": f"The engine offers none of {method_names}; "
                        "nothing to delegate to."}

    @staticmethod
    def _summarise(kind: str, arg: str, data: Any) -> str:
        if isinstance(data, dict):
            cands = data.get("candidates") or data.get("results") or []
            if cands:
                lines = [f"{len(cands)} candidate(s) for '{arg}':"]
                for c in cands[:8]:
                    if isinstance(c, dict):
                        lines.append("- " + str(c.get("title") or c) +
                                     (f" by {c['author']}" if c.get("author")
                                      else "") +
                                     (f" ({c['chapters']} chapters)"
                                      if c.get("chapters") else ""))
                    else:
                        lines.append(f"- {c}")
                if data.get("ambiguous"):
                    lines.append("Ambiguous — pick one; I never choose "
                                 "blindly for a reader.")
                return "\n".join(lines)
            bits = [f"{k}: {v}" for k, v in list(data.items())[:10]
                    if not isinstance(v, (dict, list))]
            return (f"{kind.replace('_', ' ').title()} for '{arg}':\n"
                    + "\n".join(bits)) if bits else \
                f"{kind} for '{arg}' recorded from the engine."
        return f"{kind} for '{arg}': {data}"

    def _work_archivist(self, p, task, kw):
        if kw.get("text"):  # perfect-memory continuity pass
            out = self.continuity_check(str(kw["text"]),
                                        bible=kw.get("bible"),
                                        slug=str(kw.get("slug") or ""))
            out["source"] = "heuristic"
            return out
        slug = str(kw.get("slug") or "").strip()
        if slug or kw.get("status"):
            return self._delegate(p, task, kw, "archive_report",
                                  ["status", "check_releases"],
                                  slug or task)
        return self._delegate(p, task, kw, "archive_report",
                              ["search"], task)

    def _work_librarian(self, p, task, kw):
        query = str(kw.get("query") or task or "").strip()
        out = self._delegate(p, task, kw, "recommendations",
                             ["search"], query)
        if out.get("ok") and isinstance(out.get("data"), dict):
            cands = out["data"].get("candidates") or \
                out["data"].get("results") or []
            out["recommendations"] = [
                {"title": c.get("title") if isinstance(c, dict) else str(c),
                 "why": ("deepest archive copy — most chapters to read"
                         if isinstance(c, dict) and c.get("chapters")
                         else "closest title/author match")}
                for c in cands[:5]]
        return out

    # ── collaboration: production-team rounds ────────────────────────────
    _CREATORS = {"novelist", "poet", "short_story_writer", "playwright",
                 "screenwriter", "essayist", "biographer", "storyteller"}

    def _revise(self, text: str, critique_notes: list[str]) -> str:
        """A real revision pass: apply the copy fixes, cut crutch/filter
        phrasing, and close on a forward pull if the ending was flat."""
        out = text
        out = re.sub(r"\b(suddenly|all of a sudden|needless to say|"
                     r"it goes without saying),?\s*", "", out, flags=re.I)
        out = re.sub(r"\b(very|really|just|quite)\s+", "", out, flags=re.I)
        out = re.sub(r"\b(she|he|they|I) (saw|watched|noticed) that\s+",
                     "", out, flags=re.I)
        out = re.sub(r"[ \t]{2,}", " ", out)
        out = re.sub(r"(^|[.!?]\s+)([a-z])",
                     lambda m: m.group(1) + m.group(2).upper(), out,
                     flags=re.M)
        if any("flat" in n or "forward pull" in n for n in critique_notes) \
                and out.rstrip() and out.rstrip()[-1] not in "?!\"”":
            out = out.rstrip() + "\n\nBut the letter had a second page — " \
                                 "and it was addressed to someone else."
        return out.strip()

    def collaborate(self, personas: Iterable[Any], task: str = "",
                    **kw: Any) -> dict[str, Any]:
        """Rounds in the order given, e.g. [novelist, developmental_editor,
        novelist, line_editor, critic].  Each step attributed; a critic who
        disagrees with an editor's verdict is recorded as dissenting, never
        smoothed over.  Transcript persisted to collaborations.json."""
        cast = [self._resolve(w) for w in personas]
        if not cast:
            raise ValueError("collaborate needs at least one persona")
        current = str(kw.get("text") or "")
        steps: list[dict[str, Any]] = []
        last_editor_verdict, notes = "", []
        for i, p in enumerate(cast, 1):
            seen_before = any(s["persona_id"] == p.id for s in steps)
            if p.role in self._CREATORS and current and (seen_before or
                                                         kw.get("revise")):
                revised = self._revise(current, notes)
                model = self._model(p, f"Revise this draft for the brief "
                                    f"'{task}', answering these notes: "
                                    f"{'; '.join(notes[:5])}\n\n{current[:6000]}",
                                    max_tokens=1400)
                current = model or revised
                step = {"step": i, "persona": p.name, "persona_id": p.id,
                        "role": p.role, "action": "revise", "text": current,
                        "source": "model" if model else "heuristic",
                        "answering": list(notes[:5])}
                notes = []
            elif p.role in self._CREATORS or not current:
                res = self.work(p, task, **{k: v for k, v in kw.items()
                                            if k != "text"})
                current = res.get("edited_text") or res.get("text") or current
                step = {"step": i, "persona": p.name, "persona_id": p.id,
                        "role": p.role, "action": res.get("kind", "work"),
                        "text": res.get("text", ""),
                        "source": res.get("source", "heuristic")}
            else:
                res = self.work(p, task, text=current,
                                **{k: v for k, v in kw.items() if k != "text"})
                step = {"step": i, "persona": p.name, "persona_id": p.id,
                        "role": p.role, "action": res.get("kind", "work"),
                        "text": res.get("text", ""),
                        "source": res.get("source", "heuristic"),
                        "verdict": res.get("verdict"),
                        "score": res.get("score")}
                if p.role in ("developmental_editor", "line_editor",
                              "copy_editor"):
                    last_editor_verdict = str(res.get("verdict") or "")
                    notes += [str(e.get("issue", "")) for e in
                              res.get("edits", []) if isinstance(e, dict)]
                    notes += [str(x) for x in res.get("issues", [])]
                    if res.get("edited_text"):
                        current = res["edited_text"]
                if p.role == "critic":
                    verdict = str(res.get("verdict") or "")
                    if last_editor_verdict and verdict and \
                            verdict != last_editor_verdict:
                        step["dissent"] = (
                            f"{p.name} dissents: critic verdict '{verdict}' "
                            f"against the editor's '{last_editor_verdict}' — "
                            "both stand in the record")
                    elif last_editor_verdict:
                        step["dissent"] = ""
                        step["concurs_with_editor"] = True
                    notes += [str(x) for x in res.get("issues", [])]
            steps.append(step)
        # optional proof loop: gates={...} iterates revision until the
        # final text passes evaluate_chapter's gates (or rounds run out)
        proof = None
        if kw.get("gates"):
            _draft = {"text": current}

            def _redraft(rnd: int, feedback: dict) -> str:
                if rnd > 1:
                    notes2 = [f"{k}={v['value']} (gate {v['gate']})"
                              for k, v in feedback.get("failures",
                                                       {}).items()]
                    _draft["text"] = self._revise(_draft["text"], notes2)
                return _draft["text"]
            proof = self.iterate_until_pass(
                _redraft, kw["gates"],
                max_rounds=int(kw.get("max_rounds") or 3),
                slug=kw.get("slug") or None)
            current = proof["text"]
            steps.append({"step": len(steps) + 1, "persona": "proof loop",
                          "persona_id": "proof-loop", "role": "house",
                          "action": "iterate_until_pass",
                          "text": f"passed={proof['passed']} after "
                                  f"{proof['rounds']} round(s)",
                          "source": "heuristic",
                          "scores": proof["scores"]})
        transcript = {"id": hashlib.sha256(
                          f"{task}|{_now()}|{len(steps)}".encode()
                      ).hexdigest()[:12],
                      "at": _now(), "task": task,
                      "cast": [{"persona": p.name, "role": p.role}
                               for p in cast],
                      "steps": steps, "final_text": current,
                      "dissents": [s["dissent"] for s in steps
                                   if s.get("dissent")]}
        with self._lock:
            for a in cast:
                for b in cast:
                    if a.id == b.id:
                        continue
                    rel = next((r for r in a.relationships
                                if r.get("persona_id") == b.id), None)
                    if rel is None:
                        rel = {"persona_id": b.id, "persona": b.name,
                               "role": b.role, "collaborations": 0}
                        a.relationships.append(rel)
                    rel["collaborations"] += 1
                    rel["last_task"] = task[:120]
            self._save()
            from ..storage.atomic_write import atomic_write_json
            data = self._read_json(self.collaborations_path) or {}
            sessions = list(data.get("sessions") or [])
            sessions.append(transcript)
            atomic_write_json(self.collaborations_path,
                              {"version": 1, "sessions": sessions})
        return transcript

    def convene(self, task: str, roles: Iterable[str] | None = None,
                **kw: Any) -> dict[str, Any]:
        """Pick personas by role (genre affinity first) and collaborate."""
        roles = list(roles or ["novelist", "developmental_editor",
                               "novelist", "line_editor", "critic"])
        genre = str(kw.get("genre") or "").lower()
        cast = []
        for role in roles:
            people = self.list_personas(role)
            if not people:
                people = [self.create_persona(role)]
            pick = next((p for p in people if genre and any(
                genre in g.lower() for g in p.genre_affinities)), people[0])
            cast.append(pick)
        return self.collaborate(cast, task, **kw)

    def collaborations(self) -> list[dict[str, Any]]:
        data = self._read_json(self.collaborations_path) or {}
        return list(data.get("sessions") or [])

    # ── provisioning: wire the house into Devon's provision system ───────
    def provision(self, provisioner: Any = None) -> dict[str, Any]:
        """Assign + verify a fitting model for every persona in the house.

        THE SEAM (for the /model command wiring): ``provisioner`` is any
        duck-typed object — every method optional, each degrading honestly:

        * ``available() -> [{name, tier?, quality?, tags?/capabilities?}]``
          (plain strings also accepted) — models the system can offer;
        * ``assign(role, tier) -> model name`` — the provision system
          chooses/registers a model for a house role at a tier;
        * ``verify(model) -> bool`` — the model actually answers.

        A bare callable is treated as ``assign``.  With no provisioner,
        assignment falls back to tier routing through the brain seam and
        verification pings the brain once per tier (only when a model is
        actually answering; otherwise ``ok`` is honestly False and the
        heuristic floors carry the house).  Env overrides
        (``NM_LITERARY_MODEL_<ROLE>``) and persona tiers always win over
        provisioner assignment.  Assignments persist on the personas.

        Returns ``{roles: [{role, persona, tier, model, ok, detail}],
        summary: {personas, ok, failed, tiers, provisioner}}``.
        """
        available: list[dict[str, Any]] = []
        assign = verify = None
        if provisioner is not None:
            if callable(provisioner) and not hasattr(provisioner, "assign"):
                assign = provisioner
            else:
                assign = getattr(provisioner, "assign", None)
                verify = getattr(provisioner, "verify", None)
                avail_fn = getattr(provisioner, "available", None)
                if callable(avail_fn):
                    try:
                        for item in avail_fn() or []:
                            available.append(
                                {"name": str(item)} if isinstance(item, str)
                                else dict(item))
                    except Exception:  # noqa: BLE001
                        available = []

        def pick_from_available(tier: str,
                                exclude: set[str] | None = None) -> str:
            if not available:
                return ""
            def quality(m: dict) -> float:
                try:
                    return float(m.get("quality", 0.5))
                except (TypeError, ValueError):
                    return 0.5
            banned = set(exclude or ())
            pool = [m for m in available
                    if str(m.get("name") or "") not in banned]
            if not pool:
                return ""
            exact = [m for m in pool
                     if str(m.get("tier", "")).lower() == tier]
            pool = exact or pool
            if tier == "small":
                fast = [m for m in pool if {"fast", "cheap"} & {
                    str(t).lower() for t in
                    (m.get("tags") or m.get("capabilities") or [])}]
                chosen = min(fast or pool, key=quality)
            elif tier == "strong":
                chosen = max(pool, key=quality)
            else:
                chosen = sorted(pool, key=quality)[len(pool) // 2]
            return str(chosen.get("name") or "")

        brain_ok: dict[str, bool] = {}

        def verify_via_brain(persona: Persona, tier: str) -> tuple[bool, str]:
            if tier not in brain_ok:
                reply = self._model(persona, "Reply with the single word: "
                                             "ready", max_tokens=8)
                brain_ok[tier] = bool(reply)
            return brain_ok[tier], ("brain answered at tier " + tier
                                    if brain_ok[tier] else
                                    "no model answering; heuristic floor "
                                    "carries this role")

        rows = []
        # Models that failed verification in this run: the available-pool
        # fallback must never resurrect one (the old defect — a candidate
        # ``assign`` already rejected by ping could be picked again and,
        # worse, persisted). Verified assignments only, ever.
        failed_models: set[str] = set()
        with self._lock:
            for p in self.list_personas():
                route = self.resolve_model(p)
                tier, model = route["tier"], route["model"]
                detail = f"tier from {route['source']}"
                # The static role default is the fallback, not a
                # mandate: a live pool offer beats it (the pool picks
                # by tier, which is the role's tier here). `assign`
                # above already wins over both when it has something.
                role_default = (model if route["source"] == "role_model"
                                else "")
                if route["source"] != "env" and callable(assign):
                    try:
                        got = assign(p.role, tier)
                        if got:
                            model = str(got)
                            detail += "; assigned by provisioner"
                    except Exception as exc:  # noqa: BLE001
                        detail += f"; provisioner assign failed: {exc}"
                if not model and available:
                    model = pick_from_available(tier, exclude=failed_models)
                    if model:
                        detail += "; picked from available models"
                elif (role_default and model == role_default and available):
                    picked = pick_from_available(tier,
                                                 exclude=failed_models)
                    if picked and picked != role_default:
                        model = picked
                        detail += ("; picked from available models "
                                   "(over the role default)")
                if callable(verify) and model:
                    try:
                        ok = bool(verify(model))
                        detail += "; verified by provisioner" if ok else \
                            "; provisioner verify FAILED"
                    except Exception as exc:  # noqa: BLE001
                        ok = False
                        detail += f"; verify error: {exc}"
                    if not ok:
                        failed_models.add(model)
                elif callable(verify) and not model:
                    ok = False
                    detail += "; no model available to verify"
                else:
                    ok, note = verify_via_brain(p, tier)
                    detail += f"; {note}"
                    if not ok and model:
                        failed_models.add(model)
                # ROOT FIX: never persist an unverified assignment. A
                # failed verification leaves the persona exactly as it
                # was — no new model is written, and a stale one is not
                # re-blessed. (The _provision_house wrapper in
                # runtime_meta.py that rolled failed rows back is now
                # defence-in-depth, not the fix.)
                if model and ok:
                    p.model = model
                if not p.model_tier:
                    p.model_tier = tier
                rows.append({"role": p.role, "persona": p.name,
                             "persona_id": p.id, "tier": tier,
                             "model": model, "ok": ok, "detail": detail})
            self._save()
        tiers: dict[str, int] = {}
        for r in rows:
            tiers[r["tier"]] = tiers.get(r["tier"], 0) + 1
        return {"roles": rows,
                "summary": {"personas": len(rows),
                            "ok": sum(1 for r in rows if r["ok"]),
                            "failed": sum(1 for r in rows if not r["ok"]),
                            "tiers": tiers,
                            "provisioner": provisioner is not None,
                            "at": _now()}}

    # ── beta-reader panel + reader simulation (parallel, no cap) ────────
    _READER_PROFILES = [
        ("genre fan", "lives for the genre beats; forgives prose, never "
                      "a missing payoff"),
        ("skimmer", "reads fast on a phone; exposition is where they leave"),
        ("lore hound", "tracks every name and rule; confusion kills them"),
        ("romance reader", "here for the relationship; dialogue is oxygen"),
        ("pacing hawk", "feels every sag; tension or they close the tab"),
        ("new reader", "no context, no loyalty; the hook must land cold"),
        ("rereader", "knows the story; hunts foreshadowing and echoes"),
        ("night reader", "one chapter before sleep; needs a reason to "
                         "stay up"),
    ]

    def _reader_reaction(self, profile: tuple[str, str], text: str,
                         genre: str) -> dict[str, Any]:
        name, lens = profile
        paras = _paragraphs(text)
        sty = self.stylometry(text)
        words = max(sty["words"], 1)
        names = len(set(re.findall(r"\b[A-Z][a-z]{2,}\b", text)))
        tension_words = len(re.findall(
            r"\b(danger|secret|blood|death|betray|escape|chase|threat|"
            r"fear|war|kill|trap|curse|forbidden)\b", text, re.I))
        exposition = sum(1 for ptxt in paras
                         if len(_words(ptxt)) > 140 and '"' not in ptxt)
        score = 55.0
        score += min(20, sty["dialogue_ratio"] * 60)
        score += min(15, tension_words / words * 800)
        score += min(10, sty["question_ratio"] * 60)
        score -= exposition * 7
        if name == "skimmer":
            score -= exposition * 9 + max(0, sty["mean_sentence_words"] - 22)
        elif name == "lore hound":
            score -= max(0, names - 8) * 2
            score += min(10, names)
        elif name == "romance reader":
            score += sty["dialogue_ratio"] * 45 - 8
        elif name == "pacing hawk":
            score += min(18, tension_words / words * 900) - exposition * 6
        elif name == "new reader":
            first = paras[0] if paras else ""
            score += 12 if ('"' in first or "?" in first) else -14
        elif name == "genre fan":
            score += 10 if genre and genre.lower() in text.lower() else 4
        elif name == "rereader":
            score += min(12, sty["lexical_diversity"] * 18)
        elif name == "night reader":
            score += 12 if text.rstrip().endswith(("?", '"', "”")) else -10
        score = max(2.0, min(98.0, score))
        # per-paragraph drop-off risk for this reader
        risks = []
        for ptxt in paras:
            risk = 0.04
            if len(_words(ptxt)) > 140 and '"' not in ptxt:
                risk += 0.22 if name in ("skimmer", "pacing hawk") else 0.1
            if '"' not in ptxt and "?" not in ptxt:
                risk += 0.05
            risks.append(round(min(0.85, risk), 3))
        return {"profile": name, "lens": lens, "score": round(score),
                "would_continue": score >= 55,
                "drop_risks": risks,
                "note": (f"{name}: " +
                         ("hooked — next chapter, now" if score >= 75 else
                          "in, but watching for a sag" if score >= 55 else
                          "drifting; something must grab me soon"
                          if score >= 40 else "gone by the middle"))}

    def beta_panel(self, text: str, n: int = 5, genre: str = "",
                   profiles: list | None = None) -> dict[str, Any]:
        """Spawn N reader-simulation personas in parallel (no cap on N),
        aggregate consensus/divergence + predicted drop-off curve."""
        import statistics

        from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
        text = str(text or "")
        if profiles:
            cast = [(str(p[0]), str(p[1]) if len(p) > 1 else "")
                    if isinstance(p, (list, tuple)) else (str(p), "")
                    for p in profiles]
        else:
            cast = [self._READER_PROFILES[i % len(self._READER_PROFILES)]
                    for i in range(max(1, int(n)))]
            # repeats get numbered so a 20-reader panel stays distinct
            seen: dict[str, int] = {}
            numbered = []
            for name, lens in cast:
                seen[name] = seen.get(name, 0) + 1
                numbered.append((name if seen[name] == 1
                                 else f"{name} #{seen[name]}", lens))
            cast = numbered
        # one worker per reader by default; only an owner-set
        # NM_BOOKS_PANEL_WORKERS cap bounds the parallelism
        _workers = limits.panel_workers()
        with ThreadPoolExecutor(max_workers=(
                min(len(cast), _workers) if _workers > 0
                else len(cast)), work_kind="unknown") as pool:
            reactions = list(pool.map(
                lambda prof: self._reader_reaction(prof, text, genre), cast))
        scores = [r["score"] for r in reactions]
        paras = _paragraphs(text)
        curve, survival = [], 1.0
        for i in range(len(paras)):
            risk = (sum(r["drop_risks"][i] for r in reactions)
                    / max(len(reactions), 1)) if reactions else 0.0
            survival *= (1 - risk)
            curve.append({"paragraph": i + 1, "drop_risk": round(risk, 3),
                          "survival": round(survival, 3)})
        worst = max(curve, key=lambda c: c["drop_risk"], default=None)
        return {
            "kind": "beta_panel", "readers": len(reactions),
            "reactions": reactions,
            "consensus": {
                "mean_score": round(statistics.mean(scores), 1),
                "would_continue_fraction": round(
                    sum(1 for r in reactions if r["would_continue"])
                    / max(len(reactions), 1), 3),
                "verdict": ("panel hooked" if statistics.mean(scores) >= 65
                            else "panel split" if statistics.mean(scores) >= 50
                            else "panel drifting")},
            "divergence": {
                "stdev": round(statistics.pstdev(scores), 1)
                if len(scores) > 1 else 0.0,
                "most_positive": max(reactions, key=lambda r: r["score"]),
                "most_negative": min(reactions, key=lambda r: r["score"]),
                "split": bool(any(r["would_continue"] for r in reactions)
                              and any(not r["would_continue"]
                                      for r in reactions))},
            "dropoff_curve": curve,
            "predicted_drop_point": worst,
            "predicted_completion": curve[-1]["survival"] if curve else 1.0,
        }

    #: reader-simulation alias: genre fans predicting drop-off points
    simulate_readers = beta_panel

    # ── perfect-memory continuity checker ────────────────────────────────
    def continuity_check(self, text: str,
                         bible: dict[str, Any] | None = None,
                         slug: str = "") -> dict[str, Any]:
        """Never forgets a fact stated in the text: dead characters who
        speak again, ages that change, eyes/hair that change colour,
        bible-dead characters walking.  Every violation quoted."""
        text = str(text or "")
        violations: list[dict[str, Any]] = []
        # bible-dead characters appearing alive
        for c in (bible or {}).get("characters", []) if bible else []:
            name = c.get("name", "") if isinstance(c, dict) else ""
            desc = c.get("description", "") if isinstance(c, dict) else ""
            if name and re.search(r"\b(dead|died|killed)\b", desc, re.I) \
                    and re.search(rf"\b{re.escape(name)}\b", text):
                violations.append({"kind": "bible_dead_alive", "who": name,
                                   "evidence": f"{name} is dead in the "
                                               "bible but appears here"})
        # died in-text, then acts/speaks later
        for m in re.finditer(r"\b([A-Z][a-z]+) (?:died|was killed|"
                             r"breathed (?:his|her) last)\b", text):
            name, after = m.group(1), text[m.end():]
            later = re.search(
                rf"\b{name}\b[^.]{{0,60}}\b(said|asked|smiled|walked|"
                rf"laughed|nodded|turned|spoke)\b", after)
            if later:
                violations.append({
                    "kind": "dead_then_active", "who": name,
                    "evidence": (text[max(0, m.start() - 40):m.end() + 20]
                                 + " … later: " + later.group(0))})
        # ages that change
        ages: dict[str, set[str]] = {}
        for m in re.finditer(r"\b([A-Z][a-z]+)(?:,| was| is| turned)?\s+"
                             r"(\d{1,3})(?:\s+years old|-year-old)\b", text):
            ages.setdefault(m.group(1), set()).add(m.group(2))
        for name, seen in ages.items():
            if len(seen) > 1:
                violations.append({"kind": "age_changed", "who": name,
                                   "evidence": f"{name} is aged "
                                               f"{' and '.join(sorted(seen))}"})
        # eye/hair colour that changes
        for trait in ("eyes", "hair"):
            seen_map: dict[str, set[str]] = {}
            for m in re.finditer(
                    rf"\b([A-Z][a-z]+)(?:'s)?\s+"
                    rf"(blue|green|brown|grey|gray|black|amber|violet|"
                    rf"blond|red|silver|white)\s+{trait}\b", text):
                seen_map.setdefault(m.group(1), set()).add(m.group(2))
            for name, seen in seen_map.items():
                if len(seen) > 1:
                    violations.append({
                        "kind": f"{trait}_changed", "who": name,
                        "evidence": f"{name}'s {trait}: "
                                    f"{' and '.join(sorted(seen))}"})
        return {"kind": "continuity_check", "slug": slug,
                "violations": violations, "count": len(violations),
                "clean": not violations,
                "text": ("Continuity clean — every stated fact holds."
                         if not violations else
                         f"{len(violations)} continuity violation(s):\n"
                         + "\n".join(f"- [{v['kind']}] {v['evidence']}"
                                     for v in violations))}

    # ── house awake: queued / scheduled commissions ──────────────────────
    @property
    def queue_path(self) -> Path:
        return self.root / "queue.json"

    def _queue(self) -> list[dict[str, Any]]:
        data = self._read_json(self.queue_path) or {}
        return list(data.get("jobs") or [])

    def _save_queue(self, jobs: list[dict[str, Any]]) -> None:
        from ..storage.atomic_write import atomic_write_json
        atomic_write_json(self.queue_path, {"version": 1, "jobs": jobs})

    def queue_work(self, who: Any, task: str, priority: int = 0,
                   run_at: str = "", **kw: Any) -> dict[str, Any]:
        """Queue a commission for the house to run (persisted; survives
        restart).  ``run_at`` is an ISO timestamp — the job is not due
        before it.  Higher ``priority`` runs first; FIFO within priority."""
        p = self._resolve(who)
        job = {"id": hashlib.sha256(
                   f"{p.id}|{task}|{_now()}".encode()).hexdigest()[:12],
               "persona_id": p.id, "persona": p.name, "role": p.role,
               "task": str(task), "kwargs": kw, "priority": int(priority),
               "run_at": run_at, "queued_at": _now(), "status": "queued"}
        with self._lock:
            jobs = self._queue()
            jobs.append(job)
            self._save_queue(jobs)
        return job

    def list_queue(self, status: str = "") -> list[dict[str, Any]]:
        jobs = self._queue()
        return [j for j in jobs if not status or j["status"] == status]

    def run_queue(self, limit: int | None = None,
                  force: bool = False) -> list[dict[str, Any]]:
        """Run due queued commissions; results recorded on each job."""
        with self._lock:
            jobs = self._queue()
            due = [j for j in jobs if j["status"] == "queued"
                   and (force or not j.get("run_at")
                        or j["run_at"] <= _now())]
            due.sort(key=lambda j: (-j["priority"], j["queued_at"]))
            if limit is not None:
                due = due[:max(0, int(limit))]
            ran = []
            for job in due:
                try:
                    result = self.work(job["persona_id"], job["task"],
                                       **job.get("kwargs") or {})
                    job["status"] = "done" if result.get("ok", True) \
                        else "failed"
                    job["result"] = {k: result.get(k) for k in
                                     ("kind", "source", "verdict", "score",
                                      "title") if result.get(k) is not None}
                    job["result_text"] = str(result.get("text", ""))[:2000]
                except Exception as exc:  # noqa: BLE001
                    job["status"] = "failed"
                    job["result"] = {"error": str(exc)}
                job["ran_at"] = _now()
                ran.append(job)
            self._save_queue(jobs)
            return ran

    # ── author growth arcs ───────────────────────────────────────────────
    def growth_arc(self, who: Any) -> dict[str, Any]:
        """Style evolution across a persona's bibliography: drift series,
        genre movement, career phase, and the arc in words."""
        p = self._resolve(who)
        works = p.bibliography
        drifts = [w["style_drift"] for w in works
                  if isinstance(w.get("style_drift"), (int, float))]
        genres = [str(w.get("genre") or w.get("kind") or "") for w in works]
        phase = ("apprentice" if len(works) < 3 else
                 "journeyman" if len(works) < 8 else
                 "established" if len(works) < 20 else "master")
        trend = ("no drift measured yet" if not drifts else
                 "voice settling into itself" if drifts[-1] < 0.25 else
                 "voice in motion" if drifts[-1] < 0.55 else
                 "reinventing")
        return {"persona": p.name, "role": p.role, "works": len(works),
                "phase": phase, "drift_series": drifts, "trend": trend,
                "genres": genres,
                "timeline": [{"title": w.get("title"), "at": w.get("at"),
                              "kind": w.get("kind"),
                              "style_drift": w.get("style_drift")}
                             for w in works],
                "growth_log": p.growth_log,
                "summary": f"{p.name} ({p.profile.title}): {len(works)} "
                           f"work(s), {phase} phase, {trend}."}

    # ── house debate: critics argue, editor adjudicates ──────────────────
    def debate(self, task: str = "", text: str = "",
               critics: list | None = None,
               adjudicator: Any = "developmental_editor") -> dict[str, Any]:
        """Critics take positions, rebut each other, an editor adjudicates.
        Dissent survives adjudication in the record."""
        subject = text or task
        stances = [("the formalist", 0), ("the populist", 12),
                   ("the genre purist", -8)]
        if critics:
            cast = [self._resolve(c) for c in critics]
            positions = []
            for i, c in enumerate(cast):
                r = self.work(c, task, text=subject)
                positions.append({"persona": c.name, "role": c.role,
                                  "stance": stances[i % len(stances)][0],
                                  "score": r.get("score"),
                                  "verdict": r.get("verdict"),
                                  "argument": r.get("text", "")})
        else:
            critic = self.list_personas("critic")[0]
            base = self.work(critic, task, text=subject)
            positions = []
            for stance, delta in stances:
                score = max(2, min(98, (base.get("score") or 50) + delta))
                positions.append({
                    "persona": critic.name, "role": "critic",
                    "stance": stance, "score": score,
                    "verdict": ("ship" if score >= 75 else
                                "revise" if score >= 45 else "rewrite"),
                    "argument": base.get("text", "")})
        rebuttals = []
        for i, pos in enumerate(positions):
            other = positions[(i + 1) % len(positions)]
            if other is pos:
                continue
            rebuttals.append({
                "from": f"{pos['persona']} ({pos['stance']})",
                "to": f"{other['persona']} ({other['stance']})",
                "text": (f"A score of {other['score']} "
                         + ("flatters" if other["score"] > pos["score"]
                            else "punishes")
                         + f" this work; from where I stand it earns "
                           f"{pos['score']} — {pos['verdict']}.")})
        editor = self._resolve(adjudicator)
        scores = [p["score"] for p in positions if p["score"] is not None]
        mean = sum(scores) / max(len(scores), 1)
        ruling = ("ship" if mean >= 75 else "revise" if mean >= 45
                  else "rewrite")
        dissent = [f"{p['persona']} ({p['stance']}) holds '{p['verdict']}' "
                   f"against the ruling '{ruling}'"
                   for p in positions if p["verdict"] != ruling]
        transcript = {"id": hashlib.sha256(
                          f"debate|{task}|{_now()}".encode()
                      ).hexdigest()[:12],
                      "at": _now(), "task": task, "kind": "debate",
                      "positions": positions, "rebuttals": rebuttals,
                      "adjudicator": editor.name, "ruling": ruling,
                      "mean_score": round(mean, 1), "dissents": dissent,
                      "text": f"Ruling ({editor.name}): {ruling} "
                              f"(mean {round(mean, 1)}). "
                              + ("Dissent preserved: " + "; ".join(dissent)
                                 if dissent else "The house agrees.")}
        with self._lock:
            from ..storage.atomic_write import atomic_write_json
            data = self._read_json(self.collaborations_path) or {}
            sessions = list(data.get("sessions") or [])
            sessions.append(transcript)
            atomic_write_json(self.collaborations_path,
                              {"version": 1, "sessions": sessions})
        return transcript

    # ── proof loop: evaluate, store, trend, iterate until pass ──────────
    @property
    def scores_path(self) -> Path:
        return self.root / "scores.json"

    def evaluate_chapter(self, text: str, slug: str | None = None,
                         profile: Any = None) -> dict[str, Any]:
        """Score a chapter: human-likeness, fingerprint distance (vs a
        profile text/dict or the engine's style profile for ``slug``),
        continuity violations, repetition, tension, AI-tells.  Reuses
        ai_tells + voiceprint where importable; duck-typed, no hard deps."""
        text = str(text or "")
        words = _words(text)
        # AI-tells (reuse books.ai_tells)
        try:
            from .ai_tells import scan_ai_tells
            tells = scan_ai_tells(text)
            tell_total, tell_per_1k = tells["total"], tells["per_1k"]
        except Exception:  # noqa: BLE001
            tell_total, tell_per_1k, tells = 0, 0.0, {"tells": []}
        # repetition: repeated 5-word shingles
        low = [w.lower() for w in words]
        shingles = [" ".join(low[i:i + 5]) for i in range(len(low) - 4)]
        repeated = len(shingles) - len(set(shingles))
        repetition = round(repeated / max(len(shingles), 1), 3)
        # continuity (perfect-memory checker above)
        continuity = self.continuity_check(text, slug=slug or "")
        # tension: conflict lexicon + questions + dialogue + short bursts
        sty = self.stylometry(text)
        conflict = len(re.findall(
            r"\b(danger|secret|blood|death|betray|escape|threat|fear|"
            r"war|kill|trap|curse|forbidden|must|never|last)\b",
            text, re.I)) / max(len(words), 1)
        tension = round(max(0.0, min(1.0,
                        conflict * 14 + sty["question_ratio"] * 0.9
                        + sty["dialogue_ratio"] * 0.45)), 3)
        # fingerprint distance vs profile / engine style profile
        fingerprint_distance = None
        target_text = ""
        if isinstance(profile, str):
            target_text = profile
        elif isinstance(profile, dict):
            target_text = str(profile.get("text") or
                              profile.get("sample") or "")
        if not target_text and slug:
            engine = self._engine_or_none()
            fn = getattr(engine, "style_profile", None) if engine else None
            if callable(fn):
                try:
                    prof = fn(slug)
                    if isinstance(prof, dict):
                        target_text = str(prof.get("text") or
                                          prof.get("sample") or "")
                except Exception:  # noqa: BLE001
                    target_text = ""
        if target_text:
            try:
                from .voiceprint import drift_score, fingerprint
                fingerprint_distance = round(float(drift_score(
                    fingerprint(target_text), fingerprint(text))), 3)
            except Exception:  # noqa: BLE001
                fingerprint_distance = None
        human = 1.0
        human -= min(0.45, tell_per_1k / 40)
        human -= min(0.3, repetition * 1.5)
        human -= min(0.2, continuity["count"] * 0.05)
        if fingerprint_distance is not None:
            human -= min(0.25, fingerprint_distance * 0.3)
        return {"human_likeness": round(max(0.0, min(1.0, human)), 3),
                "fingerprint_distance": fingerprint_distance,
                "continuity_violations": continuity["count"],
                "continuity": continuity["violations"],
                "repetition": repetition, "tension": tension,
                "ai_tells": tell_total, "ai_tells_per_1k": tell_per_1k,
                "ai_tell_detail": tells.get("tells", []),
                "words": len(words), "stylometry": sty,
                "slug": slug, "at": _now()}

    def store_scores(self, slug: str, chapter: Any,
                     scores: dict[str, Any]) -> dict[str, Any]:
        """Persist a chapter's scores; improvement visible over time."""
        entry = {"slug": slug, "chapter": chapter, "at": _now(),
                 **{k: scores.get(k) for k in
                    ("human_likeness", "fingerprint_distance",
                     "continuity_violations", "repetition", "tension",
                     "ai_tells", "ai_tells_per_1k", "words")}}
        with self._lock:
            from ..storage.atomic_write import atomic_write_json
            data = self._read_json(self.scores_path) or {}
            rows = list(data.get("scores") or [])
            rows.append(entry)
            atomic_write_json(self.scores_path,
                              {"version": 1, "scores": rows})
        return entry

    def score_history(self, slug: str) -> dict[str, Any]:
        data = self._read_json(self.scores_path) or {}
        rows = [r for r in data.get("scores") or []
                if r.get("slug") == slug]
        trend = {}
        if len(rows) >= 2:
            for key in ("human_likeness", "repetition", "tension",
                        "ai_tells", "continuity_violations"):
                first, last = rows[0].get(key), rows[-1].get(key)
                if isinstance(first, (int, float)) and \
                        isinstance(last, (int, float)):
                    trend[key] = round(last - first, 3)
        return {"slug": slug, "entries": rows, "count": len(rows),
                "trend": trend,
                "improving": bool(trend.get("human_likeness", 0) > 0)}

    def iterate_until_pass(self, draft_fn: Any, gates: dict[str, Any],
                           max_rounds: int = 5, slug: str | None = None,
                           profile: Any = None) -> dict[str, Any]:
        """Proof loop: draft → evaluate → gate → redraft with feedback.

        ``draft_fn(round, feedback)`` returns text (or a dict with
        ``text``).  Gates are thresholds: ``human_likeness``/``tension``
        are minimums; ``ai_tells``/``repetition``/
        ``continuity_violations``/``fingerprint_distance`` maximums.
        """
        minimums = {"human_likeness", "tension"}
        history, feedback, text = [], {}, ""
        for rnd in range(1, max(1, int(max_rounds)) + 1):
            draft = draft_fn(rnd, feedback)
            text = draft.get("text", "") if isinstance(draft, dict) \
                else str(draft or "")
            scores = self.evaluate_chapter(text, slug=slug, profile=profile)
            failures = {}
            for key, gate in (gates or {}).items():
                value = scores.get(key)
                if value is None:
                    continue
                if key in minimums and value < gate:
                    failures[key] = {"value": value, "gate": gate}
                elif key not in minimums and value > gate:
                    failures[key] = {"value": value, "gate": gate}
            history.append({"round": rnd, "scores": scores,
                            "failures": failures})
            if slug:
                self.store_scores(slug, f"iterate-{rnd}", scores)
            if not failures:
                return {"passed": True, "rounds": rnd, "text": text,
                        "scores": scores, "history": history}
            feedback = {"failures": failures, "scores": scores,
                        "ai_tell_detail": scores["ai_tell_detail"],
                        "continuity": scores["continuity"]}
        return {"passed": False, "rounds": len(history), "text": text,
                "scores": history[-1]["scores"] if history else {},
                "history": history}
