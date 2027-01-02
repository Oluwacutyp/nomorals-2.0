"""Orisha department — Yoruba tradition as a first-class Devon organ.

Owner law (2027-01-01): Yoruba gods and incantation traditions belong
in his products alongside the other traditions, never abandoned.
Peace-xmd carries the game form; Devon carries the living form:
the twelve Orisha with their domains, colours and emblems, oriki
(praise poetry), ofo (incantation form, taught as learning examples),
Ifa explained with a personal journal, ase (daily spoken power),
egun (ancestor remembrance), a Ko Yoruba tutor, and a patron bond
that follows the user across chats.

Design notes, originated for Devon rather than copied from Peace:
- The four-day ose cycle (Ogun, Sango, Obatala, Orunmila) decides
  whose day it is; the daily ase and the home card ride that cycle,
  so the department changes with real time instead of printing a
  static list.
- Every Orisha carries a Devon "door": the department their domain
  opens (Ogun -> building/code, Osun -> music, Orunmila -> wisdom),
  so tradition is wired into the system, not a museum shelf.
- Praise lines and ofo examples here are composed learning pieces in
  the traditional forms, labelled as such; initiated corpus (the
  256 odu verses) stays descriptor-only, exactly as traditions.py
  already holds it. Nothing sacred is fabricated as scripture.
- Personal state (patron, Ifa journal, egun names, tutor progress)
  is per-user, bounded, and stored atomically; a corrupt store
  degrades to empty with the loss named, never a crash.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

__all__ = [
    "ORISHA", "OrishaStore", "render_orisha", "todays_orisha",
    "find_orisha",
]


@dataclass(frozen=True)
class Orisha:
    key: str
    name: str
    domain: str
    colours: str
    emblem: str
    greeting: str
    praise: tuple[str, ...]
    teaching: str
    door: str          # Devon department this domain opens
    door_why: str


ORISHA: tuple[Orisha, ...] = (
    Orisha(
        "eshu", "Èṣù", "crossroads, messages, beginnings",
        "red and black", "🗝️", "Àṣẹ Èṣù, opener of roads",
        ("Èṣù Láàlú, keeper of every crossing",
         "First greeted, so no road stays shut",
         "The messenger who carries word both ways"),
        "Every journey starts by honouring the crossroads: "
        "name where you stand before you choose a road.",
        "/search", "messages and roads — find the way first"),
    Orisha(
        "ogun", "Ògún", "iron, work, technology, war-craft",
        "green and black", "⚒️", "Ògún yè, mò yè",
        ("Ògún, owner of iron, first to clear the forest path",
         "The cutlass that opens what hands cannot",
         "Patron of every maker who works with tools"),
        "Tools are sacred when they serve the work. "
        "Sharpen, maintain, then build.",
        "/code", "iron and making — build the thing"),
    Orisha(
        "shango", "Ṣàngó", "thunder, lightning, justice, fire",
        "red and white", "⚡", "Káwó Kábíyèsí Ṣàngó",
        ("Ṣàngó, thunder that answers from the sky",
         "King whose voice shakes the roof beams",
         "Fire that judges and fire that warms"),
        "Power must answer to justice; a loud voice "
        "with a true cause needs no second shout.",
        "/arena", "thunder and contest — stand and be judged"),
    Orisha(
        "obatala", "Ọbàtálá", "creation, purity, patience, wisdom",
        "white", "🕊️", "Èèpà Ọbàtálá, Òrìṣàńlá",
        ("Ọbàtálá, sculptor who shapes the head",
         "White cloth, cool head, steady hand",
         "Father of patience, mother of calm"),
        "A cool head (orí tútù) outlives a hot one. "
        "Create slowly enough to create well.",
        "/wisdom", "creation and calm — ask the corpus"),
    Orisha(
        "osun", "Ọ̀ṣun", "rivers, love, fertility, sweet water",
        "yellow and gold", "🌊", "Óòre Yèyé Ọ̀ṣun",
        ("Ọ̀ṣun, sweet water that never runs bitter",
         "Gold on the river, laughter in the house",
         "She who sweetens what life made hard"),
        "Sweetness is strength applied gently; "
        "what flows around the rock still reaches the sea.",
        "/play", "rivers and sweetness — music that flows"),
    Orisha(
        "oya", "Ọya", "winds, storms, change, the marketplace",
        "maroon and multicolour", "🌪️", "Èèpà Ọya, mother of nine",
        ("Ọya, wind that tears the roof off stagnation",
         "Queen of the market and the storm gate",
         "She who carries change on her wrapper"),
        "Change is not the enemy of the house; "
        "a door that never opens is.",
        "/news", "winds of change — hear what moved"),
    Orisha(
        "yemoja", "Yemọja", "the sea, motherhood, protection",
        "blue and white", "🐚", "Óòdò Yemọja",
        ("Yemọja, mother whose wrapper covers the shore",
         "Deep water that remembers every child",
         "The sea that feeds and the sea that warns"),
        "Depth protects. What you carry quietly "
        "for others is also carried for you.",
        "/family", "motherhood and kin — tend the house"),
    Orisha(
        "orunmila", "Ọ̀rúnmìlà", "Ifá, destiny, knowledge, witness",
        "green and brown", "📿", "Àbọ̀rú, àbọ̀yè, àbọ̀ṣíṣẹ",
        ("Ọ̀rúnmìlà, witness to destiny (Ẹlẹ́rìí Ìpín)",
         "Keeper of the 256 odù, knower of roads",
         "The one who was present when heads were chosen"),
        "Destiny is a chosen head plus daily character "
        "(ìwà pẹ̀lẹ́). Knowledge turns fate into a road.",
        "/wisdom traditions", "Ifá and knowledge — study the corpus"),
    Orisha(
        "osanyin", "Ọ̀sanyìn", "herbs, healing, the forest's medicine",
        "green", "🌿", "Èèpà Ọ̀sanyìn, owner of leaves",
        ("Ọ̀sanyìn, one leg in the forest, ear to every leaf",
         "He who knows which leaf cools and which leaf cures",
         "Medicine begins with listening to the bush"),
        "Healing is knowledge of small things applied "
        "in time. Learn the leaf before you need it.",
        "/health", "herbs and healing — tend the body"),
    Orisha(
        "oshosi", "Ọ̀ṣọ́ọ̀sì", "the hunt, aim, justice pursued",
        "blue and amber", "🏹", "Òkè Àrò Ọ̀ṣọ́ọ̀sì",
        ("Ọ̀ṣọ́ọ̀sì, one arrow, one truth",
         "Hunter who does not waste the shot",
         "Eyes that find what hid from everyone"),
        "Aim is patience with a target. "
        "Wait for the true shot; never spray arrows.",
        "/lookup", "the hunt — find the one you seek"),
    Orisha(
        "olokun", "Olókun", "the deep ocean, wealth, dreams",
        "deep blue and coral", "🪸", "Èèpà Olókun, owner of the deep",
        ("Olókun, wealth sleeping under dark water",
         "Dreamer at the bottom of the world",
         "What the deep holds, the shore cannot guess"),
        "Real wealth is depth: reserves, dreams and "
        "patience below the surface noise.",
        "/balances", "deep wealth — know your reserves"),
    Orisha(
        "egun", "Ègún", "the ancestors, lineage, memory",
        "white and every colour of the family", "🕯️",
        "Àwọn bàbá wa, we remember you",
        ("Ègún, the ones who walked before us",
         "Names that still answer when called with love",
         "The root that holds the tree in storm"),
        "You are somebody's answered prayer and "
        "somebody's ancestor in training. Carry names well.",
        "/memories", "lineage and memory — keep the names"),
)

_BY_KEY = {o.key: o for o in ORISHA}
_ALIASES = {
    "esu": "eshu", "elegba": "eshu", "elegbara": "eshu",
    "sango": "shango", "xango": "shango",
    "orisanla": "obatala", "oxala": "obatala",
    "oshun": "osun", "oxum": "osun",
    "iemanja": "yemoja", "yemaya": "yemoja",
    "orunla": "orunmila", "ifa": "orunmila",
    "osain": "osanyin", "ossain": "osanyin",
    "oxossi": "oshosi", "ochosi": "oshosi",
    "ancestors": "egun", "egungun": "egun",
}

# The four-day ose cycle: each day belongs to a group of Orisha.
_OSE = ("ogun", "shango", "obatala", "orunmila")
_OSE_NAMES = {
    "ogun": "Ọjọ́ Ògún — iron, work and roads (Ògún · Ọ̀ṣọ́ọ̀sì · Èṣù)",
    "shango": "Ọjọ́ Ṣàngó — thunder and the waters (Ṣàngó · Ọya · Ọ̀ṣun · Yemọja)",
    "obatala": "Ọjọ́ Ọbàtálá — creation and the ancestors (Ọbàtálá · Ègún)",
    "orunmila": "Ọjọ́ Ọ̀rúnmìlà — Ifá and knowledge (Ọ̀rúnmìlà · Ọ̀sanyìn · Olókun)",
}

_ASE_LINES = (
    "Àṣẹ: my word today carries weight — I speak, and it stands.",
    "Àṣẹ: the road I named this morning is the road I walk.",
    "Àṣẹ: my head (orí) is cool, my hand is steady, my work is true.",
    "Àṣẹ: what I build today feeds people I will never meet.",
    "Àṣẹ: I carry my names well — those before me, those after me.",
    "Àṣẹ: no door I honour stays shut; I greet the crossroads first.",
    "Àṣẹ: sweetness and iron together — I can be both.",
    "Àṣẹ: character (ìwà) is my wealth; nobody can steal it.",
)

# Ko Yoruba tutor: (yoruba, english, note) — everyday phrases.
_LESSONS: tuple[tuple[str, str, str], ...] = (
    ("Báwo ni?", "How are you?", "bá-wo ni — the everyday greeting"),
    ("Mo wà dáadáa", "I am fine / well", "answer to Báwo ni"),
    ("Ẹ ṣé", "Thank you", "ẹ̀ ṣé — said with respect (plural form)"),
    ("Káàbọ̀", "Welcome", "ká-à-bọ̀ — welcome home"),
    ("Òrẹ́ mi", "My friend", "òrẹ́ = friend, mi = my"),
    ("Mo nífẹ̀ẹ́ rẹ", "I love you", "ìfẹ́ = love"),
    ("Jọ̀wọ́", "Please", "jọ̀-wọ́ — softens any request"),
    ("Má bínú", "Don't be angry / sorry", "má = don't, bínú = be angry"),
    ("Ìwà pẹ̀lẹ́", "Gentle character", "the heart of Yoruba ethics"),
    ("Orí mi, gbé mi", "My head/destiny, carry me", "orí = inner head"),
    ("Àṣẹ", "So be it / power to make it so", "the spoken seal"),
    ("Ẹ kú ìrọ̀lẹ́", "Good evening", "ìrọ̀lẹ́ = evening"),
    ("Ẹ kú òwúrọ̀", "Good morning", "òwúrọ̀ = morning"),
    ("Ó dára", "It is good", "dára = good/fine"),
    ("Kò sí wàhálà", "No problem / no trouble", "wàhálà = trouble"),
    ("Ìfẹ́ ni agbára", "Love is power", "agbára = power/strength"),
)

_OFO_FORMS = (
    ("opening", "Call the power by name and praise first — "
     "an òfò never begins with the request."),
    ("witness", "Name what has always been true (the river "
     "never flows uphill) so your word rides an old road."),
    ("seal", "Close with àṣẹ — the spoken seal that makes "
     "the word stand."),
)


def find_orisha(name: str) -> Orisha | None:
    key = (name or "").strip().lower()
    key = _ALIASES.get(key, key)
    return _BY_KEY.get(key)


def todays_orisha(today: date | None = None) -> Orisha:
    """Whose ose day it is (four-day cycle from a fixed epoch)."""
    day = today or date.today()
    idx = (day - date(2027, 1, 1)).days % len(_OSE)
    return _BY_KEY[_OSE[idx]]


class OrishaStore:
    """Per-user patron / Ifa journal / egun names / tutor progress.

    Bounded (journal 50, egun 30 per user), atomic writes, corrupt
    file degrades to empty with ``recovered`` naming the loss.
    """

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else (
            Path(os.environ.get("NM_HOME", Path.home() / ".nomorals"))
            / "orisha.json")
        self.recovered = ""
        self._data: dict = self._load()

    def _load(self) -> dict:
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
            self.recovered = "store was not an object; started fresh"
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            self.recovered = f"store unreadable ({exc}); started fresh"
        return {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False)
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def _user(self, user: str) -> dict:
        return self._data.setdefault(user or "owner", {})

    def patron(self, user: str) -> str:
        return str(self._user(user).get("patron", ""))

    def set_patron(self, user: str, key: str) -> None:
        self._user(user)["patron"] = key
        self._user(user)["patron_since"] = int(time.time())
        self._save()

    def journal(self, user: str) -> list[dict]:
        return list(self._user(user).get("ifa_journal", []))

    def journal_add(self, user: str, text: str) -> dict:
        entry = {"at": int(time.time()), "text": text[:500]}
        entries = self._user(user).setdefault("ifa_journal", [])
        entries.append(entry)
        del entries[:-50]
        self._save()
        return entry

    def egun_names(self, user: str) -> list[str]:
        return list(self._user(user).get("egun", []))

    def egun_add(self, user: str, name: str) -> bool:
        names = self._user(user).setdefault("egun", [])
        if name in names:
            return False
        names.append(name[:80])
        del names[:-30]
        self._save()
        return True

    def tutor_seen(self, user: str) -> int:
        return int(self._user(user).get("tutor", 0))

    def tutor_advance(self, user: str) -> int:
        seen = self.tutor_seen(user) + 1
        self._user(user)["tutor"] = seen
        self._save()
        return seen


def _card(o: Orisha) -> str:
    lines = [
        f"{o.emblem} {o.name} — {o.domain}",
        f"Colours: {o.colours} · Greeting: {o.greeting}",
        "",
        *[f"  {line}" for line in o.praise],
        "",
        f"Teaching: {o.teaching}",
        f"Door in Devon: {o.door} — {o.door_why}",
    ]
    return "\n".join(lines)


def _home(store: OrishaStore, user: str, today: date) -> str:
    day = todays_orisha(today)
    patron = find_orisha(store.patron(user)) if store.patron(user) else None
    ase = _ASE_LINES[today.toordinal() % len(_ASE_LINES)]
    lines = [
        "📿 Orisha — Yoruba tradition, living in Devon",
        f"Today: {_OSE_NAMES[day.key]}",
        f"Greet first: {day.greeting}",
        ase,
    ]
    if patron:
        lines.append(
            f"Your patron: {patron.emblem} {patron.name} — "
            f"{patron.domain} (door: {patron.door})")
    else:
        lines.append("No patron bonded yet — /orisha bond <name> "
                     "when one calls you.")
    lines += [
        "",
        "The twelve: " + " · ".join(o.name for o in ORISHA),
        "",
        "/orisha <name> card · /oriki <name> praise · "
        "/ofo incantation form",
        "/ifa explained + journal · /ase today's word · "
        "/egun ancestors",
        "/koyoruba learn the language · /orisha bond <name> patron",
    ]
    if store.recovered:
        lines.append(f"(note: {store.recovered})")
    return "\n".join(lines)


def render_orisha(tail: str, *, user: str = "owner",
                  store: OrishaStore | None = None,
                  today: date | None = None) -> str:
    """One entry for every verb; never raises on user input."""
    store = store or OrishaStore()
    today = today or date.today()
    parts = (tail or "").strip().split(None, 1)
    verb = parts[0].lower() if parts else ""
    rest = parts[1].strip() if len(parts) > 1 else ""

    if verb in ("", "home", "list", "menu"):
        return _home(store, user, today)

    if verb == "bond":
        target = find_orisha(rest)
        if target is None:
            return ("Bond with whom? Name one of the twelve: "
                    + ", ".join(o.key for o in ORISHA)
                    + "\nExample: /orisha bond shango")
        store.set_patron(user, target.key)
        return (f"{target.emblem} Bonded: {target.name} walks with "
                f"you — {target.domain}.\n{target.greeting}.\n"
                f"Your door: {target.door} ({target.door_why}). "
                f"Change anytime with /orisha bond <name>.")

    if verb == "oriki":
        target = find_orisha(rest) or todays_orisha(today)
        return (f"🎙️ Oríkì {target.name} — praise names\n"
                + "\n".join(f"  {line}" for line in target.praise)
                + f"\n{target.greeting}. Àṣẹ.")

    if verb == "ofo":
        target = find_orisha(rest)
        lines = ["🗣️ Òfò — the incantation form, taught plainly",
                 "An òfò is spoken power with a shape:"]
        lines += [f"  {name}: {what}" for name, what in _OFO_FORMS]
        if target:
            lines += ["", f"Learning example for {target.name} "
                      "(composed in the form, not scripture):",
                      f"  {target.praise[0]} —",
                      f"  as {target.domain.split(',')[0]} has "
                      "always answered those who greet it well,",
                      "  so let my road answer me today. Àṣẹ."]
        else:
            lines.append("\nTry /ofo shango for a worked example "
                         "in the form.")
        return "\n".join(lines)

    if verb == "ifa":
        sub = rest.split(None, 1)
        action = sub[0].lower() if sub else ""
        arg = sub[1].strip() if len(sub) > 1 else ""
        if action == "journal" and arg:
            store.journal_add(user, arg)
            return ("📿 Written in your Ifá journal. "
                    f"({len(store.journal(user))} entries kept, "
                    "newest 50.) Read them: /ifa journal")
        if action == "journal":
            entries = store.journal(user)
            if not entries:
                return ("📿 Your Ifá journal is empty. After a "
                        "reading or a dream, keep it: "
                        "/ifa journal <what was said / seen>")
            lines = ["📿 Your Ifá journal (newest last):"]
            for e in entries[-10:]:
                when = time.strftime("%Y-%m-%d",
                                     time.localtime(e["at"]))
                lines.append(f"  {when} — {e['text']}")
            return "\n".join(lines)
        return (
            "📿 Ifá — the divination and knowledge system of "
            "Ọ̀rúnmìlà, witness to destiny.\n"
            "256 odù (16 major, 240 minor), each carrying verses, "
            "proverbs and prescriptions, cast with ikin palm nuts "
            "or the ọ̀pẹ̀lẹ̀ chain by a trained babaláwo.\n"
            "Devon describes and teaches; the verses themselves "
            "are initiated corpus and are never fabricated here.\n"
            "Keep your own road: /ifa journal <entry> · "
            "read it back: /ifa journal\n"
            "Study deeper: /wisdom traditions · "
            "/orisha orunmila")

    if verb == "ase":
        day = todays_orisha(today)
        seed = hashlib.sha256(
            f"{user}:{today.isoformat()}".encode()).digest()
        line = _ASE_LINES[seed[0] % len(_ASE_LINES)]
        return (f"🔥 Àṣẹ for today ({_OSE_NAMES[day.key]}):\n"
                f"{line}\nSpeak it aloud once. Àṣẹ.")

    if verb == "egun":
        sub = rest.split(None, 1)
        if sub and sub[0].lower() == "add" and len(sub) > 1:
            name = sub[1].strip()
            if store.egun_add(user, name):
                return (f"🕯️ {name} is remembered here. "
                        "The root holds the tree.")
            return f"🕯️ {name} is already in your remembrance."
        names = store.egun_names(user)
        card = _card(_BY_KEY["egun"])
        if names:
            card += "\n\nRemembered by you: " + " · ".join(names)
        else:
            card += ("\n\nNo names kept yet — /egun add <name> "
                     "keeps an ancestor's name in Devon.")
        return card

    if verb in ("koyoruba", "learn"):
        seen = store.tutor_advance(user)
        yoruba, english, note = _LESSONS[(seen - 1) % len(_LESSONS)]
        return (f"🇳🇬 Kó Yorùbá — lesson {seen}\n"
                f"  {yoruba}  =  {english}\n"
                f"  ({note})\n"
                "Say it aloud three times. Next: /koyoruba")

    target = find_orisha(verb)
    if target is not None:
        return _card(target)

    return ("📿 I don't know that door yet. The twelve: "
            + ", ".join(o.key for o in ORISHA)
            + "\nOr: /oriki <name> · /ofo · /ifa · /ase · "
              "/egun · /koyoruba · /orisha bond <name>")
