"""Easy / high-engagement games: quick to start, quick to finish,
playable solo against the house or in a full group.

Every game here is pure state logic over ``room.state`` — no I/O, no
clocks, fixed-seed rng — so each one is unit-testable by scripting a
sequence of moves.  The house (AI) is a real opponent in every one:
word banks and bisection for the number battle, honest-but-handicapped
answers for trivia, value-tracking bids for the auction.
"""
from __future__ import annotations

import random
import re
import time
from typing import Any

from ...core.logging_setup import get_logger
from ..ai import GameMind
from ..players import Player
from .base import MultiGame, Room
from .base import spend_mirrored_item as _spend_item

_log = get_logger(__name__)

__all__ = ["EASY_GAMES"]

_WORD_RE = re.compile(r"[a-z']+")

WORD_BANK: tuple[str, ...] = (
    "apple", "elephant", "tiger", "rabbit", "train", "night", "kite",
    "echo", "orange", "ghost", "house", "engine", "piano", "owl", "wave",
    "garden", "noodle", "letter", "trail", "ink", "key", "yarn", "nest",
    "stone", "cloud", "drum", "maple", "loop", "pumpkin", "silver",
    "river", "window", "guitar", "candle", "forest", "mountain", "desert",
    "ocean", "island", "bridge", "market", "temple", "valley", "bottle",
    "lantern", "sparrow", "willow", "cobweb", "hollow", "meadow", "thunder",
    "falcon", "copper", "willow", "anchor", "breeze", "crater", "dune",
)

HANGMAN_WORDS: tuple[tuple[str, str], ...] = (
    ("elephant", "animal"), ("giraffe", "animal"), ("penguin", "animal"),
    ("caterpillar", "animal"), ("dolphin", "animal"), ("octopus", "animal"),
    ("chameleon", "animal"), ("hedgehog", "animal"), ("flamingo", "animal"),
    ("rhinoceros", "animal"), ("kangaroo", "animal"), ("porcupine", "animal"),
    ("squirrel", "animal"), ("hamster", "animal"), ("panther", "animal"),
    ("sparrow", "animal"), ("crocodyl", "animal"), ("llama", "animal"),
    ("otter", "animal"), ("walrus", "animal"), ("volcano", "nature"),
    ("glacier", "nature"), ("thunder", "weather"), ("moonlight", "nature"),
    ("earthquake", "nature"), ("tornado", "weather"), ("hurricane", "weather"),
    ("avalanche", "nature"), ("waterfall", "nature"), ("canyon", "nature"),
    ("meadow", "nature"), ("wildflower", "nature"), ("flood", "weather"),
    ("drought", "weather"), ("breeze", "weather"), ("rainbow", "nature"),
    ("sunflower", "nature"), ("seashell", "nature"), ("coral", "nature"),
    ("mushroom", "nature"), ("keyboard", "object"), ("umbrella", "object"),
    ("telescope", "object"), ("bicycle", "object"), ("microscope", "object"),
    ("stethoscope", "object"), ("typewriter", "object"), ("lighthouse", "place"),
    ("sandwich", "food"), ("chandelier", "object"), ("backpack", "object"),
    ("screwdriver", "object"), ("thermometer", "object"), ("parachute", "object"),
    ("laptop", "object"), ("calculator", "object"), ("microphone", "object"),
    ("headphones", "object"), ("kettle", "object"), ("teapot", "object"),
    ("lantern", "object"), ("suitcase", "object"), ("snowflake", "nature"),
    ("fireworks", "event"), ("chocolate", "food"), ("pancake", "food"),
    ("watermelon", "food"), ("strawberry", "food"), ("blueberry", "food"),
    ("pineapple", "food"), ("broccoli", "food"), ("avocado", "food"),
    ("cheeseburger", "food"), ("spaghetti", "food"), ("croissant", "food"),
    ("dumpling", "food"), ("popcorn", "food"), ("cinnamon", "food"),
    ("lemonade", "food"), ("cappuccino", "food"), ("macaroon", "food"),
    ("pretzel", "food"), ("icecream", "food"), ("caramel", "food"),
    ("library", "place"), ("airport", "place"), ("cemetery", "place"),
    ("greenhouse", "place"), ("playground", "place"), ("observatory", "place"),
    ("laboratory", "place"), ("pharmacy", "place"), ("kindergarten", "place"),
    ("warehouse", "place"), ("cathedral", "place"), ("amusement", "place"),
    ("submarine", "vehicle"), ("helicopter", "vehicle"), ("battleship", "vehicle"),
    ("motorcycle", "vehicle"), ("canoe", "vehicle"), ("skyscraper", "place"),
    ("windmill", "object"), ("fountain", "place"), ("drummer", "people"),
    ("astronaut", "people"), ("pharmacist", "people"), ("firefighter", "people"),
    ("plumber", "people"), ("dentist", "people"), ("surgeon", "people"),
    ("sculptor", "people"), ("cartographer", "people"), ("architect", "people"),
    ("detective", "people"), ("pilot", "people"), ("magician", "people"),
    ("photographer", "people"), ("conductor", "people"), ("veterinarian", "people"),
    ("journalist", "people"), ("mechanic", "people"), ("gardener", "people"),
    ("saxophone", "music"), ("trumpet", "music"), ("harmonica", "music"),
    ("trombone", "music"), ("xylophone", "music"), ("accordion", "music"),
    ("maracas", "music"), ("timpani", "music"), ("bagpipes", "music"),
    ("mandolin", "music"), ("clarinet", "music"), ("recorder", "object"),
    ("vampire", "fiction"), ("mermaid", "fiction"), ("labyrinth", "mystery"),
    ("treasure", "adventure"), ("skeleton", "mystery"), ("mummia", "fiction"),
    ("pharaoh", "fiction"), ("werewolf", "fiction"), ("dragon", "fiction"),
    ("ghost", "fiction"), ("unicorn", "fiction"), ("knight", "fiction"),
    ("pirate", "fiction"), ("zombie", "fiction"), ("griffin", "fiction"),
    ("centaur", "fiction"), ("fingernail", "body"), ("eyebrow", "body"),
    ("knuckle", "body"), ("fingertip", "body"), ("elbow", "body"),
    ("shoulder", "body"), ("ankle", "body"), ("kneecap", "body"),
    ("wrist", "body"), ("palm", "body"), ("throat", "body"),
    ("eyelash", "body"), ("tournament", "event"), ("carnival", "event"),
    ("birthday", "event"), ("wedding", "event"), ("graduation", "event"),
    ("competition", "event"), ("celebration", "event"), ("rehearsal", "event"),
    ("masquerade", "event"), ("adventure", "adventure"), ("journey", "adventure"),
    ("expedition", "adventure"), ("mystery", "mystery"), ("secret", "mystery"),
    ("clue", "mystery"), ("puzzle", "mystery"), ("enigma", "mystery"),
    ("riddle", "mystery"), ("horizon", "nature"), ("constellation", "nature"),
    ("meteor", "nature"), ("aurora", "nature")
)

_GLOBAL_FREQ = ("e", "t", "a", "o", "i", "n", "s", "h", "r", "d",
               "l", "c", "u", "m", "w", "f", "g", "y", "p", "b",
               "v", "k", "j", "x", "q", "z")


def hangman_daily_word(day: str | None = None) -> str:
    """The Word of the Day: the same word for every player, every chat.

    Deterministic per calendar day (date string -> sha256 -> index), so a
    3 a.m. game in Lagos and a 9 p.m. game in Denver pick the same word —
    the shared word is the point of a daily.
    """
    import hashlib
    from datetime import date

    key = day or date.today().isoformat()
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    word, _cat = HANGMAN_WORDS[int.from_bytes(digest[:4], "big") % len(HANGMAN_WORDS)]
    return word


#: word-chain theme sets, built from the hangman word list's own
#: categories — the theme is a real vocabulary, not a label.
#: keys are the variant names: "animals", "food", "places".
_THEME_WORDS: dict[str, set[str]] = {}
_THEME_CATS = {"animal": "animals", "food": "food", "place": "places"}
for _w, _c in HANGMAN_WORDS:
    _key = _THEME_CATS.get(_c)
    if _key:
        _THEME_WORDS.setdefault(_key, set()).add(_w)
del _w, _c, _THEME_CATS


def _build_letter_priority() -> dict[tuple[str, int], tuple[str, ...]]:
    """Per (category, word length) letter ordering for the house AI.

    The word list IS the deck, so optimal play for the house is to guess
    the letter that appears in the most remaining deck cards.  Computed
    once at import: count occurrences of each letter in the words of that
    category at that length, rank by (count desc, global frequency).
    """
    buckets: dict[tuple[str, int], dict[str, int]] = {}
    for word, category in HANGMAN_WORDS:
        b = buckets.setdefault((category, len(word)), {})
        for ch in set(word.lower()):
            b[ch] = b.get(ch, 0) + 1
    out: dict[tuple[str, int], tuple[str, ...]] = {}
    for key, counts in buckets.items():
        ranked = sorted(
            set("".join(counts)) | set(_GLOBAL_FREQ),
            key=lambda ch: (-counts.get(ch, 0), _GLOBAL_FREQ.index(ch)),
        )
        out[key] = tuple(ranked)
    return out


#: house letter order by (category, length) — deck-aware, beats the flat
#: frequency list when the category narrows the field.
HANGMAN_LETTER_PRIORITY: dict[tuple[str, int], tuple[str, ...]] = _build_letter_priority()

TRIVIA: tuple[tuple[str, str], ...] = (
    ("What year did the first iPhone launch?", "2007"), ("Which planet has the most moons?", "Saturn"),
    ("What does 'HTTP' stand for? (first word)", "HyperText"), ("In which country is the city of Enugu?", "Nigeria"),
    ("What gas do plants absorb from the atmosphere?", "Carbon dioxide"), ("Which language runs natively in most web browsers?", "JavaScript"),
    ("How many bits are in a byte?", "8"), ("What is the capital of Canada?", "Ottawa"),
    ("Which element has the chemical symbol 'Au'?", "Gold"), ("Who wrote '1984'?", "Orwell"),
    ("What does 'CPU' stand for? (first word)", "Central"), ("Largest ocean on Earth?", "Pacific"),
    ("What year did World War II end?", "1945"), ("Which protocol commonly uses port 443?", "HTTPS"),
    ("How many officially recognized time zones does China use?", "1"), ("The speed of light is roughly how many km/s?", "300000"),
    ("Which desert is the largest hot desert?", "Sahara"), ("How many players are on a soccer team on the pitch?", "11"),
    ("What is the tallest mountain above sea level?", "Everest"), ("Which planet is known as the Red Planet?", "Mars"),
    ("How many sides does a hexagon have?", "6"), ("The Great Wall is in which country?", "China"),
    ("What metal is liquid at room temperature?", "Mercury"), ("Which ocean is the smallest?", "Arctic"),
    ("What is the chemical symbol for iron?", "Fe"), ("How many strings does a standard guitar have?", "6"),
    ("Which country invented paper?", "China"), ("What is the largest mammal on Earth?", "Blue whale"),
    ("In which year did the Titanic sink?", "1912"), ("What is the currency of Japan?", "Yen"),
    ("Which bone is the longest in the human body?", "Femur"), ("How many continents are there on Earth?", "7"),
    ("What is the capital of Australia?", "Canberra"), ("Which gas makes up most of the atmosphere?", "Nitrogen"),
    ("What year was the World Wide Web invented?", "1989"), ("Which planet is closest to the Sun?", "Mercury"),
    ("How many colors are in a rainbow?", "7"), ("What is the smallest prime number?", "2"),
    ("Which country has the longest coastline?", "Canada"), ("What is the hardest natural substance?", "Diamond"),
    ("How many teeth does an adult human typically have?", "32"), ("Which artist painted the Mona Lisa?", "Da Vinci"),
    ("What is the boiling point of water in Celsius?", "100"), ("How many wings does a bee have?", "4"),
    ("Which element has the atomic number 1?", "Hydrogen"), ("What is the capital of Egypt?", "Cairo"),
    ("How many minutes are in a full day?", "1440"), ("Which desert is known for sand dunes and camels?", "Sahara"),
    ("How many players are on a basketball team on court?", "5"),
    ("What year did humans first land on the Moon?", "1969"), ("Which animal is known as the 'King of the Jungle'?", "Lion"),
    ("What is the national currency of Brazil?", "Real"), ("How many strings does a standard piano have?", "88"),
    ("Which planet do we call home?", "Earth"), ("What is the most spoken language in the world by total speakers?", "Mandarin"),
    ("How many bones are in the adult human body?", "206"), ("What is the speed of sound in air roughly, in m/s?", "343"),
    ("Which country is home to the kangaroo?", "Australia"), ("What is the largest planet in our solar system?", "Jupiter"),
    ("How many hours are in a week?", "168"), ("Which metal is used in pennies in the US?", "Zinc"),
    ("What is the capital of France?", "Paris"), ("How many legs does a spider have?", "8"),
    ("What year was the Berlin Wall torn down?", "1989"), ("Which element has the chemical symbol 'Ag'?", "Silver"),
    ("What is the largest land animal?", "African elephant"), ("How many periods are in the periodic table?", "7"),
    ("What is the name of the galaxy we live in?", "Milky Way"), ("Which instrument has 88 keys?", "Piano"),
    ("What is the freezing point of water in Fahrenheit?", "32"), ("How many states are in the United States?", "50"),
    ("What is the capital of Germany?", "Berlin"), ("Which planet is famous for its rings?", "Saturn"),
    ("How many sides does a triangle have?", "3"), ("What is the only metal that is liquid at room temperature?", "Mercury"),
    ("What year did the first Olympic Games take place in modern history?", "1896"), ("Which country is famous for sushi?", "Japan"),
    ("What is the largest bird that cannot fly?", "Ostrich"), ("How many hearts does an octopus have?", "3"),
    ("What is the capital of South Africa's legislative branch?", "Cape Town"), ("Which is the longest river in the world?", "Nile"),
    ("What is the chemical formula for water?", "H2O"), ("How many lines are on a standard music staff?", "5"),
    ("What year did the first Super Bowl take place?", "1967"), ("Which planet rotates on its side?", "Uranus"),
    ("What is the most abundant element in the universe?", "Hydrogen"), ("How many time zones does France span, including territories?", "12"),
    ("What is the smallest country in the world?", "Vatican City"), ("Which animal can change its color?", "Chameleon"),
    ("How many strings does a harp typically have?", "47"), ("What is the capital of New Zealand?", "Wellington"),
    ("What year did the internet become widely used by the public?", "1991"), ("Which is the largest reptile?", "Komodo dragon"),
    ("How many cubes make a 3x3x3 Rubik's cube?", "27"), ("What is the only continent that spans all four hemispheres?", "Africa"),
    ("What is the national sport of Japan?", "Sumo"), ("How many degrees are in a straight line?", "180"),
    ("Which gas do humans exhale in large quantities?", "Carbon dioxide"), ("What is the capital of Turkey?", "Ankara"),
    ("How many sides does a dodecagon have?", "12"), ("What year did the first human walk on the Moon?", "1969"),
    ("What is the fastest land animal?", "Cheetah"), ("How many continents does the polar bear live on?", "1"),
    ("What is the hardest natural substance on Earth?", "Diamond"),
    ("Which country is home to the Great Barrier Reef?", "Australia"),
    ("How many legs does an insect have?", "6"),
    ("What is the currency of South Korea?", "Won"),
    ("Which planet is known as the Morning Star?", "Venus"),
    ("What does 'www' stand for?", "World Wide Web"),
    ("How many degrees are in a full circle?", "360"),
    ("Which animal is the largest mammal?", "Blue whale"),
    ("What is the smallest two-digit prime number?", "11"),
    ("In which year did Nigeria gain independence?", "1960"),
    ("What is H2O commonly known as?", "Water"),
    ("Which continent is the Sahara Desert on?", "Africa"),
    ("How many days are in a leap year?", "366"),
    ("What is the capital of Spain?", "Madrid"),
    ("Which instrument has six strings and is strummed?", "Guitar"),
    ("What do you call a baby frog?", "Tadpole"),
    ("How many chambers does the human heart have?", "4"),
    ("Which ocean is the largest?", "Pacific"),
    ("What is the fastest bird in a dive?", "Peregrine falcon"),
    ("Which vitamin does sunlight help produce?", "D"),
    ("What is the main ingredient in guacamole?", "Avocado"),
    ("How many strings does a violin have?", "4"),
    ("Which city hosted the 2016 Olympics?", "Rio"),
    ("What is the chemical symbol for water?", "H2O"),
    ("Which planet has a famous Great Red Spot?", "Jupiter"),
    ("How many players start a basketball game per team?", "5"),
    ("What is the largest island in the world?", "Greenland"),
    ("Which gas makes up most of Earth's atmosphere?", "Nitrogen"),
    ("What year was the World Wide Web made public?", "1991"),
    ("Which chess piece moves in an L shape?", "Knight"),
    ("What is the freezing point of water in Celsius?", "0"),
    ("Which country has the most natural lakes?", "Canada"),
    ("What does a barometer measure?", "Pressure"),
    ("How many arms does an octopus have?", "8"),
    ("Which language has the most native speakers?", "Mandarin"),
    ("What is the tallest animal on Earth?", "Giraffe"),
    ("Which element's symbol is 'Fe'?", "Iron"),
    ("How many seconds are in an hour?", "3600"),
    ("Which galaxy is closest to the Milky Way?", "Andromeda"),
    ("Which sport uses a shuttlecock?", "Badminton"),
)

WYRR_PAIRS: tuple[tuple[str, str], ...] = (
    ("Never use the internet again", "Never use a phone again"),
    ("Speak your thoughts out loud always", "Only be able to whisper"),
    ("Run every errand yourself", "Someone narrates every errand they run for you"),
    ("Know when someone is lying to you", "Know when you are lying to yourself"),
    ("One perfect meal every day, same dish", "Different meals, 30% worse quality"),
    ("Answer every DM you send ever gets", "Never answer a single one again"),
    ("Always know the time without a clock", "Always know the date without a calendar"),
    ("Free flights for life, economy only", "Free food for life, fast food only"),
    ("A pet dragon", "A pet phoenix"),
    ("Live in a castle with no wifi", "Live in a loft with unlimited wifi"),
    ("Always be 10 minutes early", "Always arrive exactly on time but stressed"),
    ("Read minds but never turn it off", "Never know what anyone is thinking"),
    ("Teleport anywhere but only once a month", "Fly slowly but as often as you like"),
    ("Remember everything you've ever read", "Forget every embarrassment instantly"),
    ("A personal chef for life", "A personal driver for life"),
    ("Speak every language fluently", "Play every instrument beautifully"),
    ("Live without the internet for a year, get $1M", "Keep the internet, get nothing"),
    ("Always know the exact time", "Always know exactly where north is"),
    ("Have dinner with any historical figure", "Have dinner with any living celebrity"),
    ("Never wait in line again", "Never hit traffic again"),
    ("Photographic memory for faces", "Photographic memory for names"),
    ("Work 4 days a week forever", "Retire 5 years earlier"),
    ("A free house anywhere, small", "A free apartment anywhere, huge"),
    ("Understand babies crying", "Understand dogs barking"),
    ("Never need sleep", "Never need to eat"),
    ("Breathe underwater", "Survive any fall"),
    ("Win every argument", "Never have an argument again"),
    ("Know the exact date you'll die", "Never know, stay curious"),
    ("Replay one day of your life", "Preview one day of your future"),
    ("A pause button for life", "A rewind button, 10 seconds only"),
    ("Every song you love live once", "Every movie you love in theaters again"),
    ("Be famous for something good", "Be rich but unknown"),
    ("Teach anything instantly to others", "Learn anything instantly yourself"),
    ("No ads ever again", "No spam calls ever again"),
    ("Perfect weather always", "Perfect sleep always"),
    ("Talk to animals", "Talk to plants"),
    ("Invisible when you want", "Fly when you want"),
    ("A time machine that only goes back", "A time machine that only goes forward"),
    ("Everyone laughs at your jokes", "You laugh at everyone's jokes"),
    ("Always find parking instantly", "Always get the window seat"),
    ("Know every song's lyrics", "Know every movie's plot"),
    ("A butler who judges you silently", "A parrot that repeats your meetings"),
    ("Live in a treehouse city", "Live in an underwater city"),
    ("Eat the same perfect meal daily", "A surprise meal daily, quality varies"),
    ("Delete one memory forever", "Relive your best memory monthly"),
    ("Text at the speed of thought", "Read at the speed of thought"),
    ("Never lose your keys again", "Never lose your phone again"),
    ("A genie with 3 selfish wishes", "A genie with 10 wishes for others"),
    ("Hear colors", "See sounds"),
    ("Every door opens for you", "Every dog loves you instantly"),
    ("Master chess in a week", "Master cooking in a week"),
    ("A documentary about your life", "A biopic starring your favorite actor"),
    ("Skip Mondays forever", "Double every Friday"),
    ("Understand all math instantly", "Understand all people instantly"),
    ("A yacht you must maintain", "A jet you can never sell"),
    ("Photo-realistic dreams nightly", "Dreamless perfect rest"),
    ("Speak to your past self once", "Speak to your future self once"),
    ("Always win at board games", "Always win at sports bets, small stakes"),
    ("A library that updates itself", "A playlist that reads your mood"),
    ("A private island with no wifi", "A penthouse with gigabit fiber"),
)


def _wyrr_theme(pair: tuple[str, str]) -> str:
    """Theme tag for a dilemma pair, by keyword — moral (ethics,
    money, life choices) vs absurd (powers, impossible things);
    everything else is everyday/mixed."""
    text = " ".join(pair).lower()
    absurd = ("dragon", "phoenix", "teleport", "fly", "invisible",
              "talk to animals", "talk to plants", "time machine",
              "breathe underwater", "survive any fall", "hear colors",
              "see sounds", "treehouse city", "underwater city",
              "pause button", "rewind button", "butler who judges",
              "parrot that repeats", "every door opens", "every dog loves",
              "photo-realistic dreams", "genie")
    moral = ("lying", "lie", "die", "famous", "rich", "selfish",
             "past self", "future self", "memory", "embarrassment",
             "argument", "dinner with", "historical", "celebrity",
             "documentary", "biopic", "teach anything", "learn anything",
             "understand all people", "know when someone",
             "know when you are")
    if any(k in text for k in absurd):
        return "absurd"
    if any(k in text for k in moral):
        return "moral"
    return "mixed"


#: theme decks, split from the main pair list at import.
_WYRR_THEMES: dict[str, list[tuple[str, str]]] = {
    "moral": [p for p in WYRR_PAIRS if _wyrr_theme(p) == "moral"],
    "absurd": [p for p in WYRR_PAIRS if _wyrr_theme(p) == "absurd"],
}

AUCTION_ITEMS: tuple[tuple[str, int, int], ...] = (
    ("a 1977 vinyl of your favorite album", 120, 300),
    ("a signed jersey from a rival team", 80, 260),
    ("a vintage mechanical keyboard", 150, 420),
    ("a hand-thrown ceramic dinner set", 100, 320),
    ("a first-edition sci-fi paperback", 200, 500),
    ("a copper desk lamp from 1968", 90, 280),
    ("a framed map of a city you've never visited", 60, 240),
    ("a brass telescope (unverified)", 180, 480),
    ("a polaroid camera with undeveloped film inside", 70, 220),
    ("a first-press vinyl of a Lagos highlife classic", 150, 480),
    ("a mechanical watch that still ticks", 300, 900),
    ("a signed first-edition poetry chapbook", 90, 320),
    ("a retro handheld console, boxed", 110, 380),
    ("a handwoven aso-oke textile", 80, 300),
    ("a vintage film camera with two lenses", 200, 650),
    ("a chess set carved from a single block", 130, 420),
    ("a concert poster from 1989, framed", 60, 240),
    ("a fountain pen used by a famous author (allegedly)", 160, 520),
    ("a crate of 50 mystery vinyl records", 100, 400),
    ("a restored typewriter, fully working", 180, 600),
    ("a neon sign from a closed diner", 140, 460),
    ("a leather satchel, 40 years old, perfect patina", 120, 380),
    ("a telescope with a cracked-but-usable lens", 90, 300),
    ("a set of brass cocktail tools, art deco", 70, 260),
    ("an oil painting of a street you almost recognize", 220, 800),
    ("a jukebox that plays only B-sides", 400, 1200),
    ("a meteorite fragment with certificate", 250, 900),
    ("a vintage sewing machine in a wooden case", 110, 360),
    ("a collection of 200 postcards, 1950s-70s", 60, 240),
    ("a pinball machine, one flipper sticks", 350, 1100),
    ("a samurai sword replica, wall mount included", 130, 440),
    ("a gramophone with 20 shellac records", 190, 620),
    ("a signed football from a cup final", 170, 560),
    ("a barber's chair from the 1960s", 150, 500),
    ("a trunk full of vintage maps", 100, 380),
    ("a working arcade cabinet, one game only", 280, 950),
)

SPY_WORDS: tuple[tuple[str, str], ...] = (
    ("lighthouse", "light"), ("volcano", "fire"), ("submarine", "water"),
    ("library", "book"), ("airplane", "sky"), ("chocolate", "sweet"),
    ("desert", "sand"), ("penguin", "cold"), ("guitar", "string"),
    ("thunderstorm", "storm"), ("labyrinth", "maze"), ("treasure", "gold"),
    ("candle", "wax"), ("ocean", "salt"), ("elephant", "tusks"),
    ("pizza", "cheese"), ("snowman", "winter"), ("beach", "sand"),
    ("castle", "knight"), ("drum", "beat"), ("rainbow", "colors"),
    ("spider", "web"), ("rocket", "space"), ("cactus", "thorn"),
    ("pumpkin", "jack"), ("sailboat", "wind"), ("firefighter", "truck"),
    ("cheese", "mouse"), ("mountain", "peak"), ("piano", "keys"),
    ("pencil", "lead"), ("dolphin", "jelly"), ("knight", "armor"),
    ("cherry", "pit"), ("volleyball", "net"), ("pirate", "plank"),
    ("caterpillar", "butterfly"), ("lightning", "flash"),
    ("telescope", "stars"),
    ("microscope", "tiny"),
    ("waterfall", "cascade"),
    ("snowstorm", "blizzard"),
    ("compass", "north"),
    ("anchor", "ship"),
    ("lantern", "glow"),
    ("pyramid", "egypt"),
    ("tornado", "twister"),
    ("glacier", "ice"),
    ("meadow", "grass"),
    ("canyon", "cliff"),
    ("harbor", "boats"),
    ("bakery", "bread"),
    ("circus", "clown"),
    ("museum", "art"),
    ("stadium", "crowd"),
    ("greenhouse", "plants"),
    ("windmill", "blades"),
    ("igloo", "frozen"),
    ("oasis", "palm"),
    ("saxophone", "jazz"),
    ("trampoline", "bounce"),
    # shared-association entries: these words share their description
    # with another bank word, which is what makes the double-agent
    # variant work — the description fits two words, only the exact
    # word counts.
    ("campfire", "fire"), ("sea", "water"), ("sun", "light"),
    ("snow", "cold"), ("violin", "string"), ("honey", "sweet"),
    ("sail", "wind"), ("heart", "beat"),
)

TRUTHS: tuple[str, ...] = (
    "I once ran a marathon and stopped for a hot dog.", "I can name every prime number under 30.",
    "I have never broken a phone screen.", "I once paid for coffee with coins I'd saved for a year.",
    "I can whistle with my eyes closed and stay in tune.", "I have read a whole book in one sitting.",
    "I once won a local chess tournament.", "I can boil water using only a microwave.",
    "I have slept in an airport.", "I once typed with one hand for a month without noticing.",
    "I can identify a song after one bar.", "I have never been lost in a big city.",
    "I once set an alarm for 3 a.m. on purpose and actually woke up.", "I have typed the word 'the' with two fingers for years without retraining.",
    "I once won a staring contest by blinking less than once a minute.", "I can recite the alphabet backwards starting from the G.",
    "I have eaten a meal with every utensil at the same time.", "I once memorized a 10-digit number just to prove a point.",
    "I have given a full presentation in a dead serious voice at 2 a.m. to an empty room.", "I once counted every step in a building and hit exactly 300.",
    "I can whistle a melody with just my nose pressed closed.", "I once finished a crossword in under ten minutes.",
    "I have slept through a thunderstorm and not once moved.", "I once typed a whole grocery list from memory and got it all right.",
    "I can name the first seven prime numbers without pausing.", "I once held my breath for a full minute and half.",
    "I have read an entire novel in a single airport layover.", "I once won a spelling bee by luck and preparation.",
    "I can fold a fitted sheet into a neat rectangle on the first try.", "I once cycled a whole loop around a park without stopping.",
    "I have memorized the route of a bus I barely ever took.", "I once played a full round of chess in under twenty minutes.",
    "I can identify a coin by its sound from across a quiet room.", "I once kept a journal for a whole year without missing a single day.",
    "I have eaten a whole pizza by myself and felt no guilt.", "I once stayed up all night to watch a meteor shower and saw one.",
    "I can do a full push-up without touching the floor.", "I once solved a Rubik's cube in under five minutes.",
    "I have walked a full city block counting every green light.", "I once wrote a poem in ten minutes on the spot."
)

LIES: tuple[str, ...] = (
    "I once argued with a vending machine and won.", "I can juggle three tomatoes without dropping one.",
    "I once won a hot dog eating contest in Lagos.", "I have met a penguin that learned my name.",
    "I can solve a Rubik's cube in under two minutes.", "I once high-fived a robot.",
    "I have eaten a whole watermelon in one sitting.", "I can recite the alphabet backwards in my sleep.",
    "I once raced a goat and placed second.", "I have spoken to a parrot that only said yes.",
    "I once rode a horse in a parade.", "I have met a famous actor at a grocery store and they shook my hand.",
    "I once won a dance-off in a shopping mall.", "I can speak four languages fluently.",
    "I once held a live lizard as a pet for a week.", "I have seen a shooting star land in a neighbor's yard.",
    "I once performed stand-up at a local open mic and got a standing ovation.", "I can touch my nose with my tongue.",
    "I once beat a professional at chess in one game.", "I have survived a volcanic eruption as a child.",
    "I once won a national spelling bee.", "I can name all fifty US states in under a minute.",
    "I have swum across a lake in one continuous effort.", "I once taught a dog to open doors.",
    "I once built a treehouse entirely from driftwood.", "I can do a backflip without practicing.",
    "I once won a karaoke contest for 'Best Voice'.", "I have held the world record for slowest 100-meter sprint.",
    "I once wrote a novel before turning twenty.", "I can balance a spoon on my nose for a full minute.",
    "I have been on a reality TV show without anyone knowing.", "I once tamed a stray cat in under an hour."
)


def _word_of(text: str) -> str:
    m = _WORD_RE.fullmatch(text.strip().lower().strip(".!?"))
    return m.group(0) if m else ""


# ── 1. word chain ────────────────────────────────────────────────────────────

class WordChainGame(MultiGame):
    name = "wordchain"
    description = "each word starts with the last letter of the last one"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 90
    rules = ("Say a word that starts with the last letter of the previous "
             "word. No repeats. Three misses and you're out — last player "
             "standing wins. Themed chains (/game wordchain "
             "animals|food|places) only take words from that theme, and "
             "on-theme words pay +5. Once per game, 'break <word>' plays "
             "any real word regardless of the letter — the chain-breaker.")
    #: themed chains: the theme word sets, drawn from the hangman
    #: categories so the theme is a real vocabulary, not a label.
    variants = {
        "animals": "animal words only — on-theme words pay +5",
        "food": "food words only — on-theme words pay +5",
        "places": "place words only — on-theme words pay +5",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        theme = (variant or "").strip().lower()
        if theme not in ("animals", "food", "places"):
            theme = "all"
        start = "city"
        if theme != "all":
            pool = sorted(_THEME_WORDS.get(theme, set()))
            if pool:
                start = rng.choice(pool)
        return {"last": start, "used": [start],
                "misses": {}, "eliminated": [], "theme": theme,
                "breakers": {}, "theme_words": {}}

    def setup(self, room, mind):
        theme = room.state.get("theme", "all")
        tag = f" — themed chain: {theme}" if theme != "all" else ""
        return (f"word chain — the table starts with **{room.state['last']}**"
                f"{tag}. your word must start with "
                f"{room.state['last'][-1].upper()}. go. "
                f"('break <word>' once per game plays any word.)")

    def _miss(self, room: Room, player: Player, why: str) -> list[str]:
        room.state["misses"][player.key] = \
            int(room.state["misses"].get(player.key, 0)) + 1
        left = 3 - room.state["misses"][player.key]
        if left <= 0:
            room.state["eliminated"].append(player.name)
            room.players = [p for p in room.players if p.key != player.key]
            room.state["misses"].pop(player.key, None)
            if not room.humans:
                room.state["done"] = True
                return [f"{player.name} got stuck three times and is "
                        "out. the house takes the chain. 🏁"]
            return [f"{player.name} is out — three misses. "
                    f"last letter: {room.state['last'][-1]}."]
        return [f"{why} ({left} misses left)."]

    def on_move(self, room, player, text, mind):
        raw = (text or "").strip().lower()
        # chain-breaker: once per player per game, 'break <word>' plays
        # any real word regardless of the letter it starts with.
        if raw.startswith("break "):
            cand = _word_of(raw[6:])
            left = room.state.setdefault("breakers", {}).get(player.key, 1)
            if left <= 0:
                return self._miss(room, player, "no chain-breaker left")
            if not cand or len(cand) < 2:
                return self._miss(room, player, "break what?")
            if cand in room.state["used"]:
                return self._miss(room, player, "already used")
            from ..lexicon import is_real_word
            if not is_real_word(cand):
                return self._miss(room, player, f"“{cand}” is not a real word")
            room.state["breakers"][player.key] = left - 1
            room.state["used"].append(cand)
            room.state["last"] = cand
            room.state.setdefault("words_by", {})[player.key] = \
                int(room.state.get("words_by", {}).get(player.key, 0)) + 1
            return [f"⛓️‍💥 {player.name} breaks the chain with **{cand}** — "
                    f"next letter: {cand[-1]}. (breaker used up)"]
        word = _word_of(text)
        if not word:
            return ["one word at a time — letters only."]
        if word in room.state["used"]:
            return [f"{word} was already said. pick a fresh one."]
        if not word.startswith(room.state["last"][-1]):
            return self._miss(
                room, player,
                f"it has to start with “{room.state['last'][-1]}”")
        if len(word) < 2:
            return self._miss(room, player, f"“{word}” is too short")
        theme = room.state.get("theme", "all")
        if theme != "all" and word not in _THEME_WORDS.get(theme, set()):
            return self._miss(room, player, f"not a {theme[:-1]} word")
        from ..lexicon import is_real_word
        if not is_real_word(word):
            return self._miss(room, player, f"“{word}” is not a real word")
        room.state["used"].append(word)
        room.state["last"] = word
        room.state.setdefault("words_by", {})[player.key] = \
            int(room.state.get("words_by", {}).get(player.key, 0)) + 1
        if theme != "all":
            tw = room.state.setdefault("theme_words", {})
            tw[player.key] = tw.get(player.key, 0) + 1
        return [f"good — **{word}**. next letter: {word[-1]}."]

    def ai_turn(self, room, mind):
        from ..lexicon import WORDSET, words_starting_with
        me = room.current
        last = room.state["last"]
        used = set(room.state["used"])
        # model first, bank second — but the model's pick must be a
        # real, fresh word or we fall back to the seeded index
        word = ""
        reply = mind.word_starting_with(last[-1], ())
        if (reply and reply not in used and reply in WORDSET()
                and reply.startswith(last[-1])):
            word = reply
        if not word:
            options = [w for w in words_starting_with(last[-1])
                       if w not in used]
            if options:
                word = mind.rng.choice(options)
        if not word:
            room.state["eliminated"].append(me.name)
            room.players = [p for p in room.players if p.key != me.key]
            if not any(not p.is_ai for p in room.players):
                room.state["done"] = True
                return ["the house is stuck — and so was everyone. "
                        "🏁 the house takes the chain."]
            return [f"the house is stuck on “{last[-1]}” and drops out."]
        room.state["used"].append(word)
        room.state["last"] = word
        room.state.setdefault("words_by", {})[me.key] = \
            int(room.state.get("words_by", {}).get(me.key, 0)) + 1
        return [f"house: **{word}** — your letter: {word[-1]}."]

    def is_over(self, room):
        return room.status == "finished" or room.state.get("done", False)

    def winner(self, room):
        if not room.state.get("done"):
            return None
        winners = [p for p in room.players if not p.is_ai]
        if len(winners) == 1:
            return winners[0]
        if len(winners) > 1:
            return "draw"
        return Player(key="ai:wordchain", platform="ai", name="The House",
                      is_ai=True)

    def score(self, room, player):
        # every valid word you chained is 10 pts — surviving long
        # chains is the skill — plus 5 per on-theme word in a
        # themed chain.
        base = int(room.state.get("words_by", {}).get(player.key, 0)) * 10
        bonus = int(room.state.get("theme_words", {}).get(player.key, 0)) * 5
        return base + bonus

    def describe_state(self, room):
        return (f"last word: {room.state['last']} · "
                f"out: {', '.join(room.state['eliminated']) or 'nobody'}")

    def describe_options(self, room) -> list[str]:
        # real moves: fresh dictionary words starting with the
        # required letter — the same index the house plays from.
        # The letter itself is the move; the suggestions just save
        # typing (the button IS the word).
        from ..lexicon import words_starting_with
        letter = (room.state.get("last") or "city")[-1]
        used = set(room.state.get("used") or [])
        return [w for w in words_starting_with(letter)
                if w not in used][:6]


# ── 2. hangman ───────────────────────────────────────────────────────────────

class HangmanGame(MultiGame):
    name = "hangman"
    description = "guess the word letter by letter — 6 wrongs ends it"
    min_players = 1
    max_players = 6
    ai_seats = 1
    move_timeout = 60
    #: the daily word: the same word for everyone, all day.
    supports_daily = True
    #: the word is the secret — views carry only the revealed board
    secret_state = {"word": "hidden"}
    #: mastery-gated word pool: long words (9+ letters) at tier 2.
    variants = {
        "long": "long words, 9+ letters (Adept mastery+)",
        "pack:…": "your own word pack — /game hangman pack:apple,banana,…",
    }
    rules = ("One letter per turn, or 'word <guess>' to try the whole word. "
             "Six wrong letters and the word is revealed — if the table "
             "cracks it first, the table wins. /game hangman long plays "
             "the 9+ letter pool (Adept mastery+); /game hangman daily "
             "is today's shared word.")

    def new_state(self, rng: random.Random, mastery: int = 0,
                  variant: str = "", **kw: Any) -> dict[str, Any]:
        daily = bool(kw.get("daily"))
        locked = ""
        pool = HANGMAN_WORDS
        # pack:<csv> — the table plays its own words, drawn from the
        # variant string itself (single token, so /game hangman
        # pack:apple,banana works as one argument).
        pack_words: list[str] = []
        if not daily and (variant or "").startswith("pack:"):
            pack_words = [w.strip().lower()
                          for w in variant[5:].split(",")
                          if w.strip().isalpha() and len(w.strip()) >= 2]
            if pack_words:
                pool = [(w, "pack") for w in pack_words]
        if not daily and variant == "long":
            if mastery >= 2:
                long_pool = [wc for wc in HANGMAN_WORDS if len(wc[0]) >= 9]
                pool = long_pool or HANGMAN_WORDS
            else:
                locked = "long"
        if daily:
            word = hangman_daily_word()
            category = next(c for w, c in HANGMAN_WORDS if w == word)
        else:
            word, category = rng.choice(pool)
        return {"word": word, "category": category, "revealed": [],
                "wrong": 0, "max_wrong": 6, "found_by": [], "daily": daily,
                "variant": variant, "locked": locked}

    def load_shared(self, db, room):
        # daily streak: the host's current streak, shown at setup so
        # the daily word carries its history.
        if not room.state.get("daily"):
            return
        try:
            from ..deepening import daily_streak
            host = room.players[0] if room.players else None
            if host is not None:
                info = daily_streak(db, host.key, "hangman")
                if info.get("streak"):
                    room.state["daily_streak"] = int(info["streak"])
        except Exception:  # noqa: BLE001
            pass

    def setup(self, room, mind):
        s = self._board(room)
        daily = " — today's word, same for everyone" if room.state.get("daily") else ""
        long = " — long-words pool" if room.state.get("variant") == "long" else ""
        pack = " — your word pack" if room.state.get("category") == "pack" else ""
        streak = room.state.get("daily_streak")
        streak_line = (f" — 🔥 daily streak: {streak}"
                       if streak else "")
        out = (f"hangman — a {len(room.state['word'])}-letter word, "
               f"category: {room.state['category']}{daily}{long}{pack}"
               f"{streak_line}.\n{s}\n"
               "letters, or 'word <guess>'. the house guesses too.")
        if room.state.get("locked"):
            out += ("\n🔒 long words need Adept mastery (tier 2) — "
                    "playing the normal pool. (/mastery)")
        return out

    @staticmethod
    def _board(room: Room) -> str:
        s = room.state
        shown = " ".join(c if c in s["revealed"] else "·"
                         for c in s["word"])
        wrongs = "✗" * s["wrong"] + " " * (s["max_wrong"] - s["wrong"])
        return f"{shown}\n[{wrongs}]  ({s['max_wrong'] - s['wrong']} left)"

    def _check_done(self, room: Room) -> str | None:
        s = room.state
        if all(c in s["revealed"] for c in s["word"]):
            return f"🏁 cracked — **{s['word']}**. the table wins."
        if s["wrong"] >= s["max_wrong"]:
            return f"the gallows is full. it was **{s['word']}**."
        return None

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        if t.startswith("word "):
            guess = _word_of(t[5:])
            if guess == s["word"]:
                room.state["done"] = "table"
                return [f"🏁 **{s['word']}** — {player.name} nailed it. "
                        "table wins."]
            s["wrong"] += 1
            out = [f"not it — that costs a letter. {self._board(room)}"]
            fin = self._check_done(room)
            if fin:
                room.state["done"] = "house"
                out.append(fin)
            return out
        letter = t if (len(t) == 1 and t.isalpha()) else ""
        if not letter:
            return ["one letter (a–z), or 'word <guess>'."]
        if letter in s["revealed"]:
            return [f"“{letter}” is already on the board."]
        s["revealed"].append(letter)
        if letter in s["word"]:
            s["found_by"].append(f"{letter}←{player.name}")
            out = [f"yes, {letter}! {self._board(room)}"]
        else:
            s["wrong"] += 1
            out = [f"no {letter}. {self._board(room)}"]
        fin = self._check_done(room)
        if fin:
            room.state["done"] = "table" if "cracked" in fin else "house"
            out.append(fin)
        return out

    def describe_options(self, room) -> list[str]:
        # real moves: the letters not yet tried (``revealed`` holds
        # every tried letter, right or wrong — the board shows the
        # hits, the wrongs are the ✗s). The whole-word guess is a
        # free-text move, so it has no button.
        tried = set(room.state.get("revealed") or [])
        return [c for c in "abcdefghijklmnopqrstuvwxyz"
                if c not in tried][:6]

    def ai_turn(self, room, mind):
        s = room.state
        letter = mind.letter_guess(
            set(s["revealed"]), len(s["word"]), s["category"],
            priority=HANGMAN_LETTER_PRIORITY.get((s["category"], len(s["word"]))))
        if letter in s["revealed"]:
            return []
        s["revealed"].append(letter)
        if letter in s["word"]:
            out = [f"house finds {letter}. {self._board(room)}"]
            fin = self._check_done(room)
            if fin:
                # the board is complete — by the rules a cracked word is
                # the table's win, even when the house's letter was the last
                room.state["done"] = "table"
                out.append(fin)
            return out
        s["wrong"] += 1
        out = [f"house misses {letter}. {self._board(room)}"]
        fin = self._check_done(room)
        if fin:
            room.state["done"] = "house"
            out.append(fin)
        return out

    def is_over(self, room):
        return "done" in room.state

    def winner(self, room):
        if room.state.get("done") == "table":
            if not room.humans:
                return None
            if len(room.humans) == 1:
                return room.humans[0]
            # group table: credit the player who cracked the most letters
            counts: dict[str, int] = {}
            for entry in room.state.get("found_by", []):
                name = entry.split("←", 1)[-1]
                counts[name] = counts.get(name, 0) + 1
            top = max(counts.items(), key=lambda kv: kv[1], default=None)
            for h in room.humans:
                if top is not None and h.name == top[0]:
                    return h
            return "draw"
        if room.state.get("done") == "house":
            return Player(key="ai:hangman", platform="ai",
                          name="The House", is_ai=True)
        return None

    def score(self, room, player):
        s = room.state
        if player.is_ai or s.get("done") != "table":
            return 0
        # longer words, fewer wrongs, no-mistake games pay; daily and
        # long-word tables carry bonuses.
        word = s.get("word", "")
        base = len(word) * 10
        accuracy = max(0, s.get("max_wrong", 6) - s.get("wrong", 0)) * 10
        perfect = 25 if s.get("wrong", 0) == 0 else 0
        daily_bonus = 25 if s.get("daily") else 0
        long_bonus = 30 if s.get("variant") == "long" else 0
        return base + accuracy + perfect + daily_bonus + long_bonus


# ── 3. number guess battle ───────────────────────────────────────────────────



class NumberGuessGame(MultiGame):
    name = "numberguess"
    description = "both of you pick a secret 1–100 — first to crack the other's wins"
    min_players = 1
    max_players = 1
    ai_seats = 1
    move_timeout = 120
    rules = ("You both secretly pick a number 1–100. Then you trade "
             "guesses: you guess mine, I guess yours, with high/low "
             "feedback. First to hit the other's exact number wins. "
             "The house plays perfect bisection — bring it. A Lucky "
             "Coin (/game shop) jinxes one killing house guess — the "
             "house loses your scent for the rest of the battle. "
             "'hint' tells you warmer/colder than your last guess for "
             "15 score points. Wide (/game numberguess wide) plays "
             "1–1000 over 12 rounds; blitz plays 1–100 in 5.")

    #: range variants — the range and the round budget both change.
    variants = {
        "wide": "1–1000, 12 rounds — a long hunt",
        "blitz": "1–100, 5 rounds — fast or dead",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        hi = 1000 if (variant or "") == "wide" else 100
        rounds = 12 if (variant or "") == "wide" else (
            5 if (variant or "") == "blitz" else 14)
        return {"phase": "pick", "p_secret": None, "a_secret": None,
                "p_lo": 1, "p_hi": hi,   # house's window on your number
                "a_lo": 1, "a_hi": hi,   # your window on the house number
                "rounds": 0, "max_rounds": rounds, "hi": hi,
                "variant": variant or "", "hint_cost": 0,
                "last_guess": None}

    def setup(self, room, mind):
        hi = room.state.get("hi", 100)
        rounds = room.state.get("max_rounds", 14)
        variant = room.state.get("variant") or ""
        tag = f" — {variant} mode, {rounds} rounds" if variant else ""
        return (f"number battle — pick your secret number, 1 to {hi}."
                f"{tag} (i'm picking mine right now.)")

    def on_move(self, room, player, text, mind):
        s = room.state
        # hint: warmer/colder than your last guess, for 15 score pts.
        if (text or "").strip().lower() == "hint" and s["phase"] == "battle":
            if s.get("last_guess") is None:
                return ["guess first — then a hint can tell you warmer "
                        "or colder. (hint costs 15 score points.)"]
            last = int(s["last_guess"])
            target = int(s["a_secret"])
            d_last = abs(last - target)
            # a hint compares the last guess to the midpoint: closer
            # than halfway across the window is "warm". The exact
            # distance stays hidden — that's what the 15 points buy:
            # a direction, not the answer.
            span = max(1, int(s["a_hi"]) - int(s["a_lo"]))
            s["hint_cost"] = int(s.get("hint_cost", 0)) + 15
            if d_last == 0:
                return ["you already hit it — the table is done."]
            warm = "warm" if d_last <= span // 2 else "cold"
            return [f"hint (−15 score): your {last} was {warm} — the "
                    f"window is {s['a_lo']}–{s['a_hi']}."]
        digits = re.sub(r"\D", "", text)
        n = int(digits) if digits else None
        if s["phase"] == "pick":
            hi = int(s.get("hi", 100))
            if n is None or not 1 <= n <= hi:
                return [f"a number from 1 to {hi} — that's the whole game."]
            s["p_secret"] = n
            s["a_secret"] = mind.rng.randint(1, hi)
            s["phase"] = "battle"
            room.state["rounds"] = 0
            return [f"locked: your {n} vs my ?? — round 1. guess my number "
                    "(i'll guess yours right after)."]
        if n is None or not 1 <= n <= int(s.get("hi", 100)):
            return [f"a number from 1 to {int(s.get('hi', 100))}."]
        s["rounds"] += 1
        s["last_guess"] = n
        out: list[str] = []
        # the player guesses the house number
        if n == s["a_secret"]:
            room.state["done"] = "player"
            out.append(f"🏁 {n} — you cracked my number in "
                       f"{s['rounds']} rounds. you win.")
            return out
        if n < s["a_secret"]:
            s["a_lo"] = max(s["a_lo"], n + 1)
            fb = "too low"
        else:
            s["a_hi"] = min(s["a_hi"], n - 1)
            fb = "too high"
        out.append(f"your {n}: {fb}.")
        # the house guesses the player's number (perfect bisection)
        guess = mind.number(s["p_lo"], s["p_hi"])
        if guess == s["p_secret"]:
            if _spend_item(room, player, "lucky_coin"):
                # the coin jinxes the killing guess: the house's
                # window narrows AWAY from the true number, so it
                # loses the scent for the rest of the battle.
                if guess < 100:
                    s["p_lo"] = guess + 1
                else:
                    s["p_hi"] = guess - 1
                out.append(f"🍀 Lucky Coin! the house had **{guess}** — "
                           "the coin jinxes it and the house loses your "
                           "scent. your move.")
                return out
            room.state["done"] = "house"
            out.append(f"house guessed **{guess}** — that's your number. "
                       "house wins.")
            return out
        if guess < s["p_secret"]:
            s["p_lo"] = max(s["p_lo"], guess + 1)
            hfb = "too low"
        else:
            s["p_hi"] = min(s["p_hi"], guess - 1)
            hfb = "too high"
        out.append(f"house guesses {guess}: {hfb}. "
                   f"window: {s['a_lo']}–{s['a_hi']}. next guess.")
        if s["rounds"] >= s["max_rounds"]:
            room.state["done"] = "draw"
            out.append("twelve rounds and nobody bled — draw.")
        return out

    def ai_turn(self, room, mind):
        return []  # the house guesses inside the player's move

    def describe_options(self, room) -> list[str]:
        # real moves: the midpoint of your current window on the
        # house number — the bisection the house itself plays — plus
        # the quartiles, so the button IS a guess.
        s = room.state
        if s.get("phase") == "pick":
            return ["50"]
        lo, hi = int(s.get("a_lo", 1)), int(s.get("a_hi", 100))
        if lo > hi:
            return []
        mid = (lo + hi) // 2
        picks = sorted({mid, lo + (hi - lo) // 4, lo + 3 * (hi - lo) // 4})
        return [str(p) for p in picks if lo <= p <= hi]

    def is_over(self, room):
        return "done" in room.state

    def winner(self, room):
        done = room.state.get("done")
        if done == "player":
            return room.humans[0] if room.humans else None
        if done == "house":
            return Player(key="ai:numberguess", platform="ai",
                          name="The House", is_ai=True)
        return "draw"

    def score(self, room, player):
        s = room.state
        if player.is_ai or s.get("done") != "player":
            return 0
        # the house bisects perfectly in ~7 rounds — cracking its
        # number faster than that is the real achievement. Hints cost
        # 15 score points each, win or lose.
        return max(0, max(10, 150 - s.get("rounds", 14) * 10)
                   - int(s.get("hint_cost", 0)))

    def describe_options(self, room) -> list[str]:
        # real moves: the midpoint of your current window on the
        # house number — the bisection the house itself plays — plus
        # the quartiles, so the button IS a guess. The hint is a real
        # move too: warmer/colder for 15 score points.
        s = room.state
        if s.get("phase") == "pick":
            return ["50"]
        lo, hi = int(s.get("a_lo", 1)), int(s.get("a_hi", 100))
        if lo > hi:
            return []
        mid = (lo + hi) // 2
        picks = sorted({mid, lo + (hi - lo) // 4, lo + 3 * (hi - lo) // 4})
        return [str(p) for p in picks if lo <= p <= hi]

    def describe_state(self, room):
        s = room.state
        if s["phase"] == "pick":
            return "waiting for your secret number."
        return (f"round {s['rounds']}/{s['max_rounds']} · your window: "
                f"{s['a_lo']}–{s['a_hi']}")


# ── 4. two truths and a lie ──────────────────────────────────────────────────

class TwoTruthsGame(MultiGame):
    name = "two_truths"
    description = "3 statements, 1 lie — the table votes which one"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 180
    rules = ("Each seat in turn posts 3 statements (one per line, or "
             "separated by ;), one of them a lie. Every other seat votes "
             "1–3 for the lie, then the poster reveals it. Voters who "
             "caught the lie +1; a lie that escapes the vote +2 to the "
             "liar. 3 rounds, most points wins. /game two_truths bank: "
             "every seat posts their own set, one seat per round, and "
             "the table's best liar is crowned liar of the week. Human "
             "sets are kept — the house posts them in later games.")

    #: bank mode: every seat posts, no fixed 3 rounds.
    variants = {
        "bank": "every seat posts their own set — best liar wins the week",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        return {"round": 1, "rounds": 3, "phase": "posting",
                "poster_idx": 0, "order": [], "posts": {}, "votes": {},
                "points": {}, "lie": None, "variant": variant or "",
                "fooled": {}, "submitted": []}

    def load_shared(self, db, room):
        # the shared lie bank: sets the table submitted in earlier
        # games — the house posts them when it is the poster.
        try:
            from ..deepening import submitted_pool
            pool = submitted_pool(db, "lie_set", room.chat_key, limit=20)
            if pool:
                room.state["bank_sets"] = pool
        except Exception:  # noqa: BLE001
            pass

    def setup(self, room, mind):
        s = room.state
        s["order"] = [p.key for p in room.players]
        if s.get("variant") == "bank":
            s["rounds"] = max(3, len(room.players))
        cur = room.players[0]
        who = "the house" if cur.is_ai else f"{cur.name}"
        bank = (f" — bank mode, {s['rounds']} rounds, one set per seat"
                if s.get("variant") == "bank" else "")
        return (f"two truths & a lie — 3 rounds{bank}. {who}, post 3 "
                "statements (one per line), one of them a lie.")

    def _poster(self, room: Room) -> Player | None:
        s = room.state
        if not s["order"]:
            return None
        return room.player(s["order"][s["poster_idx"] % len(s["order"])])

    def _start_voting(self, room: Room) -> None:
        s = room.state
        s["phase"] = "voting"
        s["votes"] = {}

    def _advance_round(self, room: Room) -> None:
        s = room.state
        s["phase"] = "posting"
        s["posts"] = {}
        s["votes"] = {}
        s["lie"] = None
        s["poster_idx"] += 1

    def _resolve(self, room: Room) -> list[str]:
        s = room.state
        poster = self._poster(room)
        post = s["posts"].get(poster.key if poster else "", {})
        items = post.get("items", [])
        lie = s.get("lie")
        votes = list(s["votes"].values())
        lines = []
        if items and lie:
            lines.append(f"reveal: statement {lie} was the lie — "
                         f"“{items[lie - 1]}”")
            # the bank submission for this set now knows its lie —
            # the hook saves the set at the finish, so the house
            # posts it later with the REAL lie, not a convention.
            if poster is not None and not poster.is_ai:
                for entry in s.get("submitted") or []:
                    payload = entry.get("payload") or {}
                    if entry.get("author_key") == poster.key \
                            and payload.get("items") == items:
                        payload["lie"] = int(lie)
                        break
            top = max(set(votes), key=votes.count) if votes else None
            if top == lie:
                for v, n in s["votes"].items():
                    if n == lie:
                        p = room.player(v)
                        if p and not p.is_ai:
                            s["points"][v] = int(s["points"].get(v, 0)) + 1
                lines.append("the table caught it — voters +1.")
            else:
                if poster is not None and not poster.is_ai:
                    s["points"][poster.key] = \
                        int(s["points"].get(poster.key, 0)) + 2
                # how many voters did the lie fool? that is the
                # liar-of-the-week score.
                fooled = sum(1 for n in votes if n != lie)
                if poster is not None:
                    fd = s.setdefault("fooled", {})
                    fd[poster.key] = int(fd.get(poster.key, 0)) + fooled
                lines.append("the lie got away — poster +2.")
        if s["round"] >= s["rounds"]:
            s["done"] = True
            best = max(s["points"].items(), key=lambda kv: kv[1],
                       default=("", 0))
            w = room.player(best[0]) if best[0] else None
            # liar of the week: the seat that fooled the most voters
            # across the game — the finish hook crowns them.
            if s.get("fooled"):
                top_key = max(s["fooled"].items(),
                              key=lambda kv: kv[1])[0]
                top_p = room.player(top_key)
                if top_p is not None and not top_p.is_ai:
                    s["liar_week_candidate"] = {
                        "key": top_p.key, "name": top_p.name,
                        "fooled": int(s["fooled"][top_key])}
                    lines.append(f"🤥 liar of the week: {top_p.name} "
                                 f"fooled the table "
                                 f"{s['fooled'][top_key]} times.")
            lines.append("🏁 final — " +
                         (f"{w.name} wins with {best[1]} pts."
                          if (w and not w.is_ai and best[1] > 0)
                          else "an even table."))
        else:
            s["round"] += 1
            self._advance_round(room)
            nxt = self._poster(room)
            if nxt is not None:
                lines.append(f"{nxt.name}, your 3 statements (one is a "
                             "lie).")
        return lines

    def on_move(self, room, player, text, mind):
        s = room.state
        poster = self._poster(room)
        if s["phase"] == "posting":
            parts = [x.strip() for x in re.split(r";|\n", text) if x.strip()]
            if len(parts) != 3:
                return ["exactly 3 statements — one per line or "
                        "separated by ;."]
            s["posts"][player.key] = {"items": parts, "name": player.name}
            # human sets join the shared lie bank: the house posts
            # them in later games, and the finish hook saves them.
            if not player.is_ai:
                s.setdefault("submitted", []).append(
                    {"kind": "lie_set",
                     "payload": {"items": parts},
                     "author_key": player.key,
                     "author_name": player.name})
            self._start_voting(room)
            return [f"{player.name} posts:\n" +
                    "\n".join(f"{i+1}. {x}" for i, x in enumerate(parts)) +
                    "\nthe table votes 1–3 for the lie, in turn."]
        if s["phase"] == "voting":
            if poster is not None and player.key == poster.key:
                return []  # the poster watches the votes
            n = re.sub(r"\D", "", text)
            if not (n and 1 <= int(n) <= 3):
                return ["vote 1, 2, or 3 — which statement is the lie?"]
            s["votes"][player.key] = int(n)
            out = [f"{player.name} votes {n}."]
            if all(p.key in s["votes"] or
                   (poster is not None and p.key == poster.key)
                   for p in room.players):
                # everyone in: resolve now if the lie is known (AI poster)
                if s.get("lie") is not None:
                    out.extend(self._resolve(room))
                else:
                    s["phase"] = "reveal"
                    out.append(f"{poster.name if poster else 'poster'} — "
                               "which one was the lie? just the number "
                               "(votes are already in).")
            return out
        if s["phase"] == "reveal":
            n = re.sub(r"\D", "", text)
            if not (n and 1 <= int(n) <= 3):
                return ["which one was the lie — 1, 2, or 3?"]
            s["lie"] = int(n)
            return self._resolve(room)
        return []

    def ai_turn(self, room, mind):
        s = room.state
        me = room.current
        poster = self._poster(room)
        if s["phase"] == "posting" and poster is not None and \
                poster.key == me.key:
            bank_sets = s.get("bank_sets") or []
            if bank_sets:
                # a set the table submitted in an earlier game — the
                # house posts it as its own, so the bank lives on.
                # the lie is the stored index (saved at reveal time);
                # sets saved before that carry no index, and for those
                # the old "lie is last" convention still applies.
                saved = bank_sets[mind.rng.randrange(len(bank_sets))]
                items = list(saved.get("items") or [])
                if len(items) == 3:
                    lie_idx = saved.get("lie")
                    if isinstance(lie_idx, int) and 1 <= lie_idx <= 3:
                        lie = items[lie_idx - 1]
                    else:
                        lie = items[-1]
                    mind.rng.shuffle(items)
                    s["posts"][me.key] = {"items": items, "name": me.name,
                                          "lie": items.index(lie) + 1}
                    s["lie"] = s["posts"][me.key]["lie"]
                    out = [f"{me.name} posts:\n" +
                           "\n".join(f"{i+1}. {x}"
                                     for i, x in enumerate(items))]
                    self._start_voting(room)
                    out.append("the table votes 1–3 for the lie, in turn.")
                    return out
            truths = mind.rng.sample(TRUTHS, 2)
            lie = mind.rng.choice(LIES)
            items = truths + [lie]
            mind.rng.shuffle(items)
            s["posts"][me.key] = {"items": items, "name": me.name,
                                  "lie": items.index(lie) + 1}
            s["lie"] = s["posts"][me.key]["lie"]
            out = [f"{me.name} posts:\n" +
                   "\n".join(f"{i+1}. {x}" for i, x in enumerate(items))]
            self._start_voting(room)
            out.append("the table votes 1–3 for the lie, in turn.")
            return out
        if s["phase"] == "voting" and me.key not in s["votes"] and \
                poster is not None and me.key != poster.key:
            post = s["posts"].get(poster.key, {})
            items = post.get("items", [])
            pick = 1
            if s.get("lie") is not None and \
                    s["posts"].get(me.key, {}).get("items"):
                pass  # the AI never votes on its own post
            elif s.get("lie") is not None:
                pick = s["lie"]  # an AI seat voting on another AI's post
            elif items and mind.model_on:
                menu = "\n".join(f"{i+1}. {x}"
                                  for i, x in enumerate(items))
                reply = mind.ask(f"Two truths and a lie — these 3 "
                                 f"statements, one is a lie:\n{menu}\n"
                                 "Which number is the lie? Reply with ONLY "
                                 "the number.")
                if reply.strip().isdigit() and 1 <= int(reply) <= 3:
                    pick = int(reply)
            s["votes"][me.key] = pick
            out = [f"{me.name} votes {pick}."]
            if all(p.key in s["votes"] or
                   (poster is not None and p.key == poster.key)
                   for p in room.players):
                if s.get("lie") is not None:
                    out.extend(self._resolve(room))
                else:
                    s["phase"] = "reveal"
                    out.append(f"{poster.name} — which one was the lie? "
                               "just the number.")
            return out
        if s["phase"] == "reveal" and s.get("lie") is not None:
            return self._resolve(room)
        return []

    def describe_options(self, room) -> list[str]:
        # voting and reveal are 1/2/3 taps; posting is free text —
        # but a sample set of 3 statements (2 truths + 1 lie from
        # the house banks) IS a legal post, so posting gets buttons
        # too instead of an empty row.
        if room.state.get("phase") in ("voting", "reveal"):
            return ["1", "2", "3"]
        if room.state.get("phase") == "posting":
            rng = room.rng()
            opts: list[str] = []
            for _ in range(2):
                items = rng.sample(TRUTHS, 2) + [rng.choice(LIES)]
                rng.shuffle(items)
                opts.append("; ".join(items))
            return opts
        return []

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        best = max(room.state.get("points", {}).items(),
                   key=lambda kv: kv[1], default=("", 0))
        w = room.player(best[0]) if best[0] else None
        return w if (w and not w.is_ai and best[1] > 0) else "draw"

    def score(self, room, player):
        return int(room.state.get("points", {}).get(player.key, 0))

    def describe_state(self, room):
        s = room.state
        return (f"round {s['round']}/{s['rounds']} · phase: {s['phase']} · "
                f"points: {s['points'] or 'none yet'}")


# ── 5. would you rather (table edition) ─────────────────────────────────────

class WyrrGame(MultiGame):
    name = "wyrr"
    description = "the house poses, the table picks, everyone sees who's who"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 60
    rules = ("Would you rather — each player in turn answers 1 or 2. "
             "When the table has all answered, the picks are revealed "
             "and the next pair lands. 5 rounds — the player who sides "
             "with the table's majority most often wins (10 pts per "
             "majority pick). Every 3rd round is a twist: the MINORITY "
             "wins. /game wyrr moral|absurd plays a themed deck; "
             "/game wyrr lore plays dilemmas the group submitted — "
             "submit your own with 'submit <a> | <b>'.")

    #: themed decks (moral/absurd) plus the group's own lore deck.
    variants = {
        "moral": "ethics, money and life-choice dilemmas",
        "absurd": "powers and impossible things",
        "lore": "dilemmas the group submitted (falls back to mixed)",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        theme = (variant or "").strip().lower()
        deck = list(WYRR_PAIRS)
        if theme in ("moral", "absurd") and _WYRR_THEMES.get(theme):
            deck = list(_WYRR_THEMES[theme])
        pairs = rng.sample(deck, min(5, len(deck)))
        return {"pairs": pairs, "idx": 0, "answers": {},
                "rounds": 5, "agree": {}, "theme": theme or "mixed",
                "submitted": []}

    def load_shared(self, db, room):
        # lore deck: dilemmas the group submitted in earlier games
        # replace the sampled pairs before setup shows them.
        if room.state.get("theme") != "lore":
            return
        try:
            from ..deepening import submitted_pool
            pool = submitted_pool(db, "wyrr_pair", room.chat_key, limit=20)
            pairs = [tuple(p.get("pair") or [])
                     for p in pool
                     if isinstance(p.get("pair"), list)
                     and len(p.get("pair")) == 2]
            if len(pairs) >= 2:
                import random as _random
                room.state["pairs"] = _random.Random(
                    hash(room.chat_key) & 0xFFFFFFFF).sample(
                    pairs, min(5, len(pairs)))
        except Exception:  # noqa: BLE001
            pass

    def describe_options(self, room) -> list[str]:
        return ["1", "2"]

    def setup(self, room, mind):
        a, b = room.state["pairs"][0]
        names = ", ".join(p.name for p in room.players)
        theme = room.state.get("theme", "mixed")
        tag = f" — {theme} deck" if theme != "mixed" else ""
        return (f"would you rather, {len(room.players)} at the table "
                f"({names}){tag}. every 3rd round the minority wins.\n"
                f"1: {a}\n2: {b}\n{room.players[0].name}, "
                "your pick?")

    def on_move(self, room, player, text, mind):
        s = room.state
        t = text.strip().lower()
        # submit a dilemma to the group's lore deck.
        if t.startswith("submit "):
            parts = [x.strip() for x in t[7:].split("|") if x.strip()]
            if len(parts) != 2:
                return ["submit needs two options: "
                        "'submit <a> | <b>'."]
            s.setdefault("submitted", []).append(
                {"kind": "wyrr_pair", "payload": {"pair": parts},
                 "author_key": player.key, "author_name": player.name})
            return [f"noted — “{parts[0]}” vs “{parts[1]}” joins the "
                    "group's lore deck for the next wyrr lore game."]
        if t not in {"1", "2", "one", "two", "a", "b"}:
            return ["1 or 2 — the whole menu."]
        s["answers"][player.key] = 1 if t in {"1", "one", "a"} else 2
        out = [f"{player.name}: {s['answers'][player.key]}"]
        pending = [p for p in room.players
                   if p.key not in s["answers"] and not p.is_ai]
        if pending:
            out.append(f"{pending[0].name}, your pick?")
        elif self._all_answered(room):
            out.extend(self._next_round(room, mind))
        return out

    def _all_answered(self, room: Room) -> bool:
        return all(p.key in room.state["answers"] for p in room.players)

    def _next_round(self, room: Room, mind: GameMind) -> list[str]:
        s = room.state
        a, b = s["pairs"][s["idx"]]
        # majority-agreement scoring: the pick most of the table made
        # is the majority; everyone on it banks +1 agreement. A tied
        # table has NO majority — nobody banks (a 1–1 split is not
        # a majority for either side, and awarding it would make a
        # two-player game unwinnable-as-a-draw). Every 3rd round is
        # the twist: the MINORITY pick banks instead.
        twist = (int(s["idx"]) + 1) % 3 == 0
        picks = [v for v in s["answers"].values() if v in (1, 2)]
        if picks.count(1) > picks.count(2):
            majority = 1
        elif picks.count(2) > picks.count(1):
            majority = 2
        else:
            majority = None
        scoring = None
        if majority is not None:
            scoring = 3 - majority if twist else majority
        agree = s.setdefault("agree", {})
        if scoring is not None:
            for p in room.players:
                if s["answers"].get(p.key) == scoring:
                    agree[p.key] = int(agree.get(p.key, 0)) + 1
        lines = ["the table says:"]
        for p in room.players:
            pick = s["answers"].get(p.key)
            if pick == 1:
                lines.append(f"  {p.name} → {a[:40]}")
            elif pick == 2:
                lines.append(f"  {p.name} → {b[:40]}")
        if twist:
            lines.append("🌀 TWIST round — the MINORITY banks this one.")
        if majority is None:
            lines.append("split — no majority this round.")
        else:
            lines.append(f"{'minority' if twist else 'majority'}: "
                         f"{scoring} "
                         f"({'· '.join(f'{room.player(k).name if room.player(k) else k} {v}' for k, v in sorted(agree.items(), key=lambda kv: -kv[1])) or '—'})")
        s["answers"] = {}
        s["idx"] += 1
        if s["idx"] >= s["rounds"]:
            room.state["done"] = True
            lines.append("five rounds of character revealed. 🏁")
            return lines
        a2, b2 = s["pairs"][s["idx"]]
        lines.append(f"\nnext — 1: {a2}\n2: {b2}\n{room.players[0].name}, "
                     "your pick?")
        return lines

    def ai_turn(self, room, mind):
        s = room.state
        if s.get("done") or s["answers"].get(room.current.key) is not None:
            return []
        a, b = s["pairs"][s["idx"]]
        pick = 1 if mind.choice([a, b], "would you rather") == a else 2
        s["answers"][room.current.key] = pick
        out = [f"house: {pick}"]
        if self._all_answered(room):
            out.extend(self._next_round(room, mind))
        return out

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        # most majority picks wins; a tie at the top is a real draw.
        agree = room.state.get("agree", {}) or {}
        if not agree:
            return "draw"
        top = max(agree.values())
        leaders = [k for k, v in agree.items() if v == top]
        if len(leaders) > 1:
            return "draw"
        return room.player(leaders[0])

    def score(self, room, player):
        return int(room.state.get("agree", {}).get(player.key, 0)) * 10


# ── 6. spy (the house holds a word you never see) ────────────────────────────

class SpyGame(MultiGame):
    name = "spy"
    description = "the house knows a word you never see — bluff your way out"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 120
    #: the word (and the unplayed rounds holding future words) is
    #: the house's secret — no view ever carries it while playing.
    #: In group mode the per-player word and role are secrets too:
    #: each player sees only their own word and role, never the
    #: spy list.
    secret_state = {"current_word": "hidden", "rounds": "hidden",
                    "secret_word": "hidden", "decoy_word": "hidden",
                    "spies": "hidden", "words": "per_player",
                    "roles": "per_player"}
    rules = ("I'm holding a word. I'll describe it in one word — you never "
             "see mine. You describe *your* guess of it in one word. If "
             "yours matches the real word (or its family), you pass as an "
             "innocent. Three rounds — two clean rounds and you walk free. "
             "/game spy double: 5 rounds, 3 to walk free, and some rounds "
             "are double-agent rounds — the description fits TWO words, "
             "so only the exact word counts (the association alone won't "
             "save you). Exact hits in those rounds pay +25. "
             "/game spy group: the table becomes a social-deduction game — "
             "one or two spies hide among the players (2 spies at 6+ "
             "seats). Everyone knows a secret word; the spies know a "
             "different, similar one. Each round: describe your word in "
             "ONE word, then vote out a suspect. Spies win by guessing "
             "the real word ('guess <word>', 2 missions a game) or by "
             "matching the innocents in number; innocents win by "
             "exposing every spy. House seats play too — they never "
             "guess the word.")

    #: double-agent variant: 5 rounds, some descriptions fit two words.
    #: group variant: multi-spy social deduction for the whole table.
    variants = {
        "double": "5 rounds — double-agent rounds need the exact word",
        "group": ("multi-spy group game — spies hide among the table, "
                  "describe then vote, missions to guess the word"),
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        if (variant or "") == "group":
            # roles are dealt in setup() — it knows the table, this
            # doesn't. The word is dealt fresh every round there too.
            return {"variant": "group", "round": 1, "phase": "describe",
                    "roles": {}, "spies": [], "alive": [], "words": {},
                    "secret_word": "", "secret_assoc": "",
                    "decoy_word": "", "described": [], "clues": {},
                    "votes": {}, "correct_votes": {},
                    "missions_left": 2, "winning_guess": None}
        if (variant or "") == "double":
            # force at least two double-agent rounds: pick two shared
            # associations and take one word from each, then fill the
            # rest from the bank and shuffle.
            groups: dict[str, list[str]] = {}
            for w, a in SPY_WORDS:
                groups.setdefault(a, []).append(w)
            shared = [(a, ws) for a, ws in groups.items() if len(ws) >= 2]
            rng.shuffle(shared)
            picks: list[tuple[str, str]] = []
            for a, ws in shared[:2]:
                picks.append((rng.choice(ws), a))
            rest = [p for p in SPY_WORDS if p not in picks]
            picks += rng.sample(rest, 3)
            rng.shuffle(picks)
            ambiguous = [i for i, (_w, a) in enumerate(picks)
                         if len(groups.get(a, [])) >= 2]
            return {"rounds": picks, "round": 0, "wins": 0, "needed": 3,
                    "variant": "double", "ambiguous": ambiguous,
                    "exact_hits": 0}
        picks = rng.sample(list(SPY_WORDS), 3)
        return {"rounds": picks, "round": 0, "wins": 0, "needed": 2,
                "variant": "", "ambiguous": [], "exact_hits": 0}

    def setup(self, room, mind):
        if room.state.get("variant") == "group":
            return self._group_setup(room, mind)
        word, assoc = room.state["rounds"][0]
        room.state["current_word"], room.state["current_assoc"] = word, assoc
        total = len(room.state["rounds"])
        amb = 0 in (room.state.get("ambiguous") or [])
        tag = (" — 🕵️ DOUBLE-AGENT round: the description fits two "
               "words; only the exact word counts."
               if amb else "")
        return (f"spy round 1/{total} — my word: **{assoc}** "
                f"(that's my one-word description of it).{tag}\n"
                f"you don't see the word itself. describe your guess in "
                f"ONE word.")

    def _round_line(self, room: Room) -> str:
        word, assoc = room.state["rounds"][room.state["round"]]
        room.state["current_word"], room.state["current_assoc"] = word, assoc
        total = len(room.state["rounds"])
        amb = room.state["round"] in (room.state.get("ambiguous") or [])
        tag = (" — 🕵️ double-agent: exact word only"
               if amb else "")
        return (f"round {room.state['round']+1}/{total} — my description: "
                f"**{assoc}** — your one word?{tag}")

    # ── group mode: multi-spy social deduction ───────────────────
    # The 1v1 game above stays untouched; everything below is the
    # group rewrite — same class, same table, a different game.

    def _group_alive(self, room: Room) -> list[Player]:
        s = room.state
        return [room.player(k) for k in s.get("alive", [])
                if room.player(k) is not None]

    def _group_deal_word(self, room: Room, mind) -> None:
        """Deal a fresh secret word for the round. The word always
        has a sibling sharing its association — the spies' decoy —
        so a spy's clue can sound right."""
        s = room.state
        groups: dict[str, list[str]] = {}
        for w, a in SPY_WORDS:
            groups.setdefault(a, []).append(w)
        shared = [(w, a) for w, a in SPY_WORDS if len(groups[a]) >= 2]
        word, assoc = mind.rng.choice(shared)
        decoy = mind.rng.choice([w for w in groups[assoc] if w != word])
        s["secret_word"], s["secret_assoc"] = word, assoc
        s["decoy_word"] = decoy
        s["words"] = {k: (decoy if k in (s.get("spies") or [])
                          else word)
                      for k in s.get("alive", [])}

    def _group_setup(self, room, mind) -> str:
        s = room.state
        # a deduction table needs at least four seats — top it up
        # with house players when the humans are few.
        i = 0
        while len(room.players) < 4:
            room.players.append(Player(
                key=f"ai:spy:group:{i}", platform="ai",
                name=f"House {i + 2}", is_ai=True))
            i += 1
        s["alive"] = [p.key for p in room.players]
        # one spy on a small table, two at six seats or more — and
        # at least one human spy whenever humans are playing, so the
        # table has a real traitor instead of a house-only plot.
        n_spies = 2 if len(room.players) >= 6 else 1
        order = list(room.players)
        mind.rng.shuffle(order)
        spies = [p.key for p in order[:n_spies]]
        humans = [p for p in room.players if not p.is_ai]
        if humans:
            spy_players = [room.player(k) for k in spies]
            if not any(p is not None and not p.is_ai
                       for p in spy_players):
                cand = [p for p in humans if p.key not in spies]
                if cand:
                    spies[-1] = mind.rng.choice(cand).key
        s["spies"] = spies
        s["roles"] = {p.key: ("spy" if p.key in spies else "innocent")
                      for p in room.players}
        self._group_deal_word(room, mind)
        first = room.players[0]
        return (f"🕵️ group spy — {len(room.players)} at the table, "
                f"{len(spies)} {'spy hides' if len(spies) == 1 else 'spies hide'} "
                f"among you. Everyone knows a secret word — check your "
                f"table view for yours; the spies know a different, "
                f"similar one.\n"
                f"round 1 — describe your word in ONE word. "
                f"{first.name}, you start. Spies: on your turn you may "
                f"play 'guess <word>' instead — name the real word and "
                f"your side wins at once (2 missions a game).")

    def _purge_ghosts(self, room: Room) -> None:
        """Seats the engine dropped (a joiner replacing a house
        seat, a reload that lost a key) stop counting as alive —
        otherwise a phase waits forever on a player who can never
        move. Ghosts keep their role record; they just leave the
        alive list."""
        s = room.state
        gone = [k for k in s.get("alive", [])
                if room.player(k) is None]
        if not gone:
            return
        s["alive"] = [k for k in s.get("alive", []) if k not in gone]

    def _group_check_end(self, room: Room) -> list[str]:
        s = room.state
        if s.get("done"):
            return []
        alive = list(s.get("alive", []))
        spies_alive = [k for k in alive if k in (s.get("spies") or [])]
        inn_alive = [k for k in alive if k not in (s.get("spies") or [])]
        if not spies_alive:
            s["done"] = "innocents"
            return ["🏁 every spy is exposed — the innocents win!"]
        if len(spies_alive) >= len(inn_alive):
            s["done"] = "spies"
            names = ", ".join((room.player(k).name if room.player(k)
                               else k) for k in spies_alive)
            return [f"🏁 the spies ({names}) now match the innocents — "
                    f"the spies win."]
        return []

    def _group_tally(self, room: Room, mind) -> list[str]:
        s = room.state
        counts: dict[str, int] = {}
        for voter, target in (s.get("votes") or {}).items():
            if target:
                counts[target] = counts.get(target, 0) + 1
        out: list[str] = []
        if not counts:
            out.append("nobody voted — no one falls.")
        else:
            top = max(counts.values())
            leaders = [k for k, v in counts.items() if v == top]
            if len(leaders) > 1:
                names = ", ".join((room.player(k).name if room.player(k)
                                   else k) for k in leaders)
                out.append(f"split vote — {names}. nobody falls.")
            else:
                exposed = leaders[0]
                role = (s.get("roles") or {}).get(exposed, "innocent")
                name = (room.player(exposed).name if room.player(exposed)
                        else exposed)
                if role == "spy":
                    # the voters who named this spy are hunters.
                    for voter, target in (s.get("votes") or {}).items():
                        if target == exposed:
                            cv = s.setdefault("correct_votes", {})
                            cv[voter] = int(cv.get(voter, 0)) + 1
                out.append(f"🗳️ {name} is exposed — they were {role}.")
                if exposed in s.get("alive", []):
                    s["alive"].remove(exposed)
                end = self._group_check_end(room)
                if end:
                    out.extend(end)
                    return out
        # the game goes on: a fresh word, a fresh round.
        s["round"] = int(s.get("round", 1)) + 1
        self._group_deal_word(room, mind)
        s["phase"] = "describe"
        s["described"] = []
        s["votes"] = {}
        s["clues"] = {}
        alive = self._group_alive(room)
        nxt = alive[0].name if alive else "?"
        out.append(f"round {s['round']} — a new word is dealt. "
                   f"{nxt}, describe your word in ONE word.")
        return out

    def _group_move(self, room, player, text, mind) -> list[str]:
        s = room.state
        self._purge_ghosts(room)
        end = self._group_check_end(room)
        if end:
            return end
        if player.key not in s.get("alive", []):
            return ["you're out of this one — watch from the sidelines."]
        t = text.strip()
        tl = t.lower()
        # ── the spy mission: name the real word on your turn ──
        if tl.startswith("guess "):
            if (s.get("roles") or {}).get(player.key) != "spy":
                return [f"{player.name} calls a guess — but only a spy "
                        f"can guess the word. noted."]
            guess = _word_of(t[6:])
            if not guess:
                return ["guess <word> — one word."]
            if guess == s.get("secret_word"):
                s["done"] = "spies"
                s["winning_guess"] = player.key
                return [f"🏁 {player.name} names the word — "
                        f"**{guess}** — and the spies win!"]
            s["missions_left"] = int(s.get("missions_left", 2)) - 1
            left = s["missions_left"]
            out = [f"❌ {player.name} guesses **{guess}** — wrong. "
                   f"the spies have {left} mission(s) left."]
            if left <= 0:
                out.append("the spies are out of missions — they can "
                           "only win by numbers now.")
            return out
        if s.get("phase") == "describe":
            word = _word_of(t)
            if not word:
                return ["one word — that's the spy's whole craft."]
            if player.key in (s.get("described") or []):
                return ["you've already described this round — "
                        "wait for the vote."]
            s.setdefault("described", []).append(player.key)
            s.setdefault("clues", {})[player.key] = word
            out = [f"{player.name}: **{word}**"]
            if len(s["described"]) >= len(self._group_alive(room)):
                s["phase"] = "vote"
                s["votes"] = {}
                out.append("everyone has described — vote: name who you "
                           "think is a spy (or 'skip').")
            return out
        if s.get("phase") == "vote":
            if tl in {"skip", "abstain", "-"}:
                s["votes"][player.key] = None
                out = [f"{player.name} abstains."]
            else:
                target = None
                for k in s.get("alive", []):
                    p = room.player(k)
                    if p is not None and (p.name.lower() in tl
                                          or tl in p.name.lower()):
                        target = k
                        break
                if target is None:
                    names = ", ".join(
                        (room.player(k).name if room.player(k) else k)
                        for k in s.get("alive", []))
                    return [f"vote a suspect: {names} (or 'skip')."]
                s["votes"][player.key] = target
                out = [f"{player.name} votes "
                       f"{room.player(target).name}."]
            if all(p.key in s["votes"]
                   for p in self._group_alive(room)):
                out.extend(self._group_tally(room, mind))
            return out
        return []

    def _group_ai_turn(self, room, mind) -> list[str]:
        s = room.state
        me = room.current
        self._purge_ghosts(room)
        if me is None or me.key not in s.get("alive", []):
            return []
        if s.get("phase") == "describe":
            if me.key in (s.get("described") or []):
                return []
            # the house plays its own word: the shared association
            # is a fair clue for either side — it never names the
            # word itself. House seats never run the guess mission.
            word = s.get("secret_assoc") or "thing"
            s.setdefault("described", []).append(me.key)
            s.setdefault("clues", {})[me.key] = word
            out = [f"{me.name}: **{word}**"]
            if len(s["described"]) >= len(self._group_alive(room)):
                s["phase"] = "vote"
                s["votes"] = {}
                out.append("everyone has described — vote: name who you "
                           "think is a spy (or 'skip').")
            return out
        if s.get("phase") == "vote":
            if me.key in (s.get("votes") or {}):
                return []
            targets = [k for k in s.get("alive", []) if k != me.key]
            if not targets:
                return []
            pick = mind.rng.choice(targets)
            s["votes"][me.key] = pick
            out = [f"{me.name} votes {room.player(pick).name}."]
            if all(p.key in s["votes"]
                   for p in self._group_alive(room)):
                out.extend(self._group_tally(room, mind))
            return out
        return []

    def on_join(self, room, player, mind):
        s = room.state
        if s.get("variant") != "group" or s.get("done"):
            return None
        # a joiner may have replaced a house seat — drop the ghost
        # first (the end check rides on the next turn, not here:
        # join does not finish tables).
        self._purge_ghosts(room)
        if player.key in (s.get("alive") or []):
            return None
        # a mid-game joiner sits as an innocent — the spies were
        # dealt at setup, and a late spy would not know their partner.
        s.setdefault("alive", []).append(player.key)
        s.setdefault("roles", {})[player.key] = "innocent"
        s.setdefault("words", {})[player.key] = s.get("secret_word", "")
        return (f"{player.name} joins the table as an innocent — "
                f"check your table view for the secret word.")

    def on_leave(self, room, player, mind):
        s = room.state
        if s.get("variant") != "group" or s.get("done"):
            return None
        if player.key not in (s.get("alive") or []):
            return None
        s["alive"].remove(player.key)
        role = (s.get("roles") or {}).get(player.key, "innocent")
        out = self._group_check_end(room)
        note = f"{player.name} leaves the table (they were {role})."
        return note + (" " + " ".join(out) if out else "")

    def on_move(self, room, player, text, mind):
        if room.state.get("variant") == "group":
            return self._group_move(room, player, text, mind)
        s = room.state
        word = s["current_word"]
        assoc = s["current_assoc"]
        guess = _word_of(text)
        if not guess:
            return ["one word — that's the spy's whole craft."]
        ambiguous = s["round"] in (s.get("ambiguous") or [])
        if ambiguous:
            # double-agent round: the description fits two words, so
            # the association is not enough — only the exact word.
            hit = guess == word
        else:
            hit = guess == word or guess == assoc or word in guess or \
                guess in word
        if mind.model_on and not ambiguous:
            reply = mind.ask(
                f"A spy game. The hidden word is '{word}' (described as "
                f"'{assoc}'). The spy said '{guess}'. Did the spy clearly "
                "know the word? Reply ONLY 'yes' or 'no'.")
            if reply.strip().lower().startswith("no"):
                hit = False
            elif reply.strip().lower().startswith("yes"):
                hit = True
        if hit:
            s["wins"] += 1
            if ambiguous:
                s["exact_hits"] = int(s.get("exact_hits", 0)) + 1
            s["round"] += 1
            out = [f"{player.name} says **{guess}** — clean. you walk "
                   f"through that door. ({s['wins']}/{s['needed']})"]
            if s["wins"] >= s["needed"]:
                s["done"] = "player"
                out.append("🏁 the house never caught you — you're not "
                           "the spy. (or you're a very good one.)")
            elif s["round"] >= len(s["rounds"]):
                s["done"] = "house"
                out.append("the rounds ran out — not enough clean "
                           "rounds. the house calls you the spy. 🏁")
            else:
                out.append(self._round_line(room))
            return out
        s["round"] += 1
        out = [f"**{guess}** — the house frowns. the real word was "
              f"**{word}**. that round is on the record."]
        if s["round"] >= len(s["rounds"]):
            s["done"] = "house"
            out.append(f"🏁 {len(s['rounds'])} rounds — the house exposes "
                       "you as the spy.")
        else:
            out.append(self._round_line(room))
        return out

    def ai_turn(self, room, mind):
        if room.state.get("variant") == "group":
            return self._group_ai_turn(room, mind)
        return []

    def score(self, room, player):
        s = room.state
        if player.is_ai:
            return 0
        if s.get("variant") == "group":
            # innocents: +50 per spy they helped expose, +100 for
            # surviving an innocent win. Spies: +100 for a side win,
            # +100 more for the winning guess, +25 per round survived.
            role = (s.get("roles") or {}).get(player.key)
            if role == "innocent":
                pts = 50 * int((s.get("correct_votes") or {}).get(
                    player.key, 0))
                if s.get("done") == "innocents" \
                        and player.key in (s.get("alive") or []):
                    pts += 100
                return pts
            if role == "spy":
                pts = 0
                if s.get("done") == "spies":
                    pts += 100
                if s.get("winning_guess") == player.key:
                    pts += 100
                if player.key in (s.get("alive") or []):
                    pts += 25 * max(0, int(s.get("round", 1)) - 1)
                return pts
            return 0
        # clean rounds pay; walking free pays a bonus on top; exact
        # hits in double-agent rounds pay +25 each.
        return int(s.get("wins", 0)) * 50 + \
            (50 if s.get("done") == "player" else 0) + \
            int(s.get("exact_hits", 0)) * 25

    def describe_state(self, room):
        s = room.state
        if s.get("variant") != "group":
            return ""
        caught = len(s.get("spies", [])) - len(
            [k for k in s.get("alive", []) if k in (s.get("spies") or [])])
        return (f"round {s.get('round', 1)} · phase: {s.get('phase')} · "
                f"{len(s.get('alive', []))} alive · "
                f"spies caught: {caught}")

    def describe_options(self, room) -> list[str]:
        s = room.state
        if s.get("variant") == "group":
            # describe phase is a free word — no button may carry
            # it. Vote phase: every living seat is a button.
            if s.get("phase") == "vote" and not s.get("done"):
                return [(room.player(k).name if room.player(k) else k)
                        for k in s.get("alive", [])]
            return []
        # the move is one free word, and no button may NAME the
        # hidden word — so the buttons are plausible guesses drawn
        # from the same word bank (a tap IS a guess, hit or miss),
        # re-drawn deterministically per round so the row is stable
        # while the round lasts.
        if s.get("done"):
            return []
        import zlib
        seed = zlib.crc32(
            f"{room.id}:{s.get('round', 0)}".encode())
        rng = random.Random(seed)
        words = [w for w, _ in SPY_WORDS
                 if w != s.get("current_word")]
        rng.shuffle(words)
        opts = words[:4]
        # double-agent round: the decoy word (the other word sharing
        # this description) belongs on the buttons — picking it is
        # the trap the round is about.
        if s.get("round") in (s.get("ambiguous") or []):
            assoc = s.get("current_assoc")
            decoys = [w for w, a in SPY_WORDS
                      if a == assoc and w != s.get("current_word")]
            if decoys and decoys[0] not in opts:
                opts = [decoys[0]] + opts[:3]
        return opts

    def is_over(self, room):
        return "done" in room.state

    def winner(self, room):
        s = room.state
        if s.get("done") == "player":
            return room.humans[0] if room.humans else None
        if s.get("done") == "house":
            return Player(key="ai:spy", platform="ai", name="The House",
                          is_ai=True)
        if s.get("done") == "spies":
            guesser = s.get("winning_guess")
            if guesser:
                p = room.player(guesser)
                if p is not None:
                    return p
            for key in s.get("spies", []):
                p = room.player(key)
                if p is not None and key in (s.get("alive") or []):
                    return p
            return Player(key="ai:spy", platform="ai", name="The House",
                          is_ai=True)
        if s.get("done") == "innocents":
            # the best hunter takes the win — most spies exposed by
            # their vote; a table where only the house voted falls
            # back to the first living innocent human.
            hunters = sorted(
                (s.get("correct_votes") or {}).items(),
                key=lambda kv: (-kv[1], kv[0]))
            for key, _ in hunters:
                p = room.player(key)
                if p is not None and not p.is_ai and \
                        (s.get("roles") or {}).get(key) == "innocent":
                    return p
            for key in s.get("alive", []):
                p = room.player(key)
                if p is not None and not p.is_ai:
                    return p
            return "draw"
        return None


# ── 7. auction ───────────────────────────────────────────────────────────────

class AuctionGame(MultiGame):
    name = "auction"
    description = "3 hidden-value lots — bid, outbid, or eat the loss"
    min_players = 1
    max_players = 6
    ai_seats = 2
    move_timeout = 90
    rules = ("Each round I auction a lot with a hidden value. Bid 'bid "
             "<coins>' or 'pass'. When everyone but the top bidder has "
             "passed, the lot is theirs — value above the bid is profit, "
             "value below is loss. Most profit after 3 lots wins. The "
             "house knows what it's buying. Lots escalate: lot 2 is "
             "worth 1.5×, lot 3 is 2×. /game auction sealed: sealed "
             "bids — nobody sees the top bid until the lot closes.")

    #: sealed bids — the leader stays hidden until the lot closes.
    variants = {
        "sealed": "sealed bids — the top bid stays hidden till the lot closes",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        lots = rng.sample(list(AUCTION_ITEMS), 3)
        # escalating lots: lot 2 is worth 1.5×, lot 3 is 2× — the
        # late lots are where the auction is won or lost.
        mults = (1.0, 1.5, 2.0)
        return {"lots": [(n, int(rng.randint(lo, hi) * mults[i]))
                         for i, (n, lo, hi) in enumerate(lots)],
                "round": 0, "bids": {}, "passes": {}, "profit": {},
                "leader_key": None, "leader": 0,
                "variant": variant or "", "sealed": (variant or "") == "sealed"}

    def setup(self, room, mind):
        name, _ = room.state["lots"][0]
        sealed = (" — 🤐 sealed bids: the top bid stays hidden until "
                  "the lot closes" if room.state.get("sealed") else "")
        return (f"auction — lot 1/3: **{name}** (lots escalate: 1.5×, "
                f"then 2×).{sealed}\n"
                f"bid 'bid <coins>' or 'pass'. the house is bidding too.")

    def _open_lot(self, room: Room) -> str:
        s = room.state
        name, _ = s["lots"][s["round"]]
        s["bids"], s["passes"] = {}, {}
        s["leader_key"], s["leader"] = None, 0
        return f"lot {s['round']+1}/{len(s['lots'])}: **{name}** — open " \
               "the bidding."

    def _all_passed(self, room: Room) -> bool:
        s = room.state
        for p in room.players:
            if s["leader_key"] is not None and p.key == s["leader_key"]:
                continue
            if p.key not in s["passes"]:
                return False
        return True

    def _resolve_lot(self, room: Room) -> list[str]:
        s = room.state
        name, value = s["lots"][s["round"]]
        out: list[str] = []
        if s["leader_key"] is None:
            out.append(f"everyone passed — {name} goes unsold.")
        else:
            leader_name = room.player(s["leader_key"])
            profit = value - s["leader"]
            s["profit"][s["leader_key"]] = \
                int(s["profit"].get(s["leader_key"], 0)) + profit
            out.append(
                f"{name} sold to {leader_name.name if leader_name else '?'} "
                f"for {s['leader']} — value was {value}. "
                f"{'profit +' if profit >= 0 else 'loss -'}{abs(profit)}.")
        s["round"] += 1
        if s["round"] >= len(s["lots"]):
            s["done"] = True
            best = max(s["profit"].items(), key=lambda kv: kv[1],
                       default=("", 0))
            w = room.player(best[0]) if best[0] else None
            out.append("🏁 final — " +
                       (f"{w.name} closes the auction with {best[1]} "
                        f"coins." if w and best[1] > 0
                        else "a quiet auction."))
        else:
            out.append(self._open_lot(room))
        return out

    def _act(self, room: Room, player: Player, text: str,
             mind: GameMind) -> list[str]:
        s = room.state
        t = text.strip().lower()
        if t == "pass":
            s["passes"][player.key] = True
            out = [f"{player.name} passes."]
            if self._all_passed(room):
                out.extend(self._resolve_lot(room))
            return out
        m = re.match(r"bid\s*(\d+)$", t)
        if not m:
            return ["'bid <coins>' or 'pass'."]
        amount = int(m.group(1))
        if amount <= s["leader"]:
            if s.get("sealed"):
                # sealed: the top bid is hidden — the bidder only
                # learns whether they cleared it, not by how much.
                return ["that doesn't clear the top bid. try higher."]
            return [f"you have to clear {s['leader']} to be in it."]
        s["bids"][player.key] = amount
        s["leader"], s["leader_key"] = amount, player.key
        out = [f"{player.name} bids {amount}."
               if not s.get("sealed") else f"{player.name} bids (sealed)."]
        if self._all_passed(room):
            out.extend(self._resolve_lot(room))
        return out

    def on_move(self, room, player, text, mind):
        return self._act(room, player, text, mind)

    def ai_turn(self, room, mind):
        s = room.state
        me = room.current
        if me.key in s["passes"] or me.key == s["leader_key"]:
            return []
        name, value = s["lots"][s["round"]]
        est = value * (0.85 + 0.2 * mind.rng.random())
        if s["leader"] >= est or mind.rng.random() < 0.25:
            s["passes"][me.key] = True
            out = [f"{me.name} passes."]
        else:
            bid = mind.bid(s["leader"] + 10, int(value * 1.15), est)
            s["bids"][me.key] = bid
            s["leader"], s["leader_key"] = bid, me.key
            # sealed: the bid stays hidden — the announcement never
            # leaks the amount (or the leader) to the table.
            out = [f"{me.name} bids (sealed)." if s.get("sealed")
                   else f"{me.name} bids {bid}."]
        if self._all_passed(room):
            out.extend(self._resolve_lot(room))
        return out

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        best = max(room.state.get("profit", {}).items(),
                   key=lambda kv: kv[1], default=("", 0))
        w = room.player(best[0]) if best[0] else None
        if w is None or best[1] <= 0:
            return "draw"
        return w

    def score(self, room, player):
        return int(room.state.get("profit", {}).get(player.key, 0))

    def describe_options(self, room) -> list[str]:
        s = room.state
        lead = int(s.get("leader") or 0)
        opts = ["pass"]
        if s.get("sealed"):
            # sealed: no leader to beat visibly — fixed bid sizes.
            return opts + ["bid 10", "bid 25", "bid 50", "bid 100",
                           "bid 250"]
        for step in (10, 25, 50, 100, 250):
            opts.append(f"bid {lead + step}")
        return opts

    def describe_state(self, room):
        s = room.state
        name, _ = s["lots"][s["round"]]
        if s.get("sealed"):
            return f"lot {s['round']+1}/{len(s['lots'])}: {name} (sealed)"
        lead = ""
        if s["leader"] and s["leader_key"]:
            lp = room.player(s["leader_key"])
            lead = f" — top bid {s['leader']}" + (
                f" by {lp.name}" if lp else "")
        return f"lot {s['round']+1}/{len(s['lots'])}: {name}{lead}"


# ── 8. trivia royale ─────────────────────────────────────────────────────────

#: trivia categories, by keyword in the question — checked in this
#: order so a question lands in its most specific category.
TRIVIA_CATEGORIES: dict[str, tuple[str, ...]] = {
    "tech": ("iphone", "http", "cpu", "protocol", "browser", "byte",
             "bit", "world wide web", "internet", "port 443", "software",
             "computer", "email", "wifi", "smartphone", "keyboard"),
    "sport": ("soccer", "basketball", "football", "tennis", "olympic",
              "marathon", "players are on", "goal", "cricket", "hockey",
              "baseball", "rugby", "golf", "athlete"),
    "music": ("guitar", "piano", "strings does", "song", "instrument",
              "artist", "album", "band", "composer", "symphony",
              "singer", "lyrics", "opera"),
    "geo": ("capital", "ocean", "desert", "mountain", "continent",
            "coastline", "river", "city of", "country", "island"),
    "science": ("planet", "moon", "gas", "element", "chemical",
                "speed of light", "metal", "mammal", "bone", "prime",
                "atom", "dna", "oxygen", "hydrogen", "carbon", "species",
                "blood", "organ", "cell", "physics", "temperature",
                "liquid", "hardest natural", "hexagon"),
    "history": ("year", "world war", "titanic", "wrote", "author",
                "invented", "century", "empire", "king", "queen", "war",
                "battle", "treaty", "ancient", "dynasty", "president",
                "revolution", "independence"),
}


def _trivia_category(question: str) -> str:
    t = question.lower()
    for cat, keys in TRIVIA_CATEGORIES.items():
        if any(k in t for k in keys):
            return cat
    return "mixed"


class TriviaRoyaleGame(MultiGame):
    name = "trivia"
    description = "8 rounds, 3 lives, streaks pay double — last brain standing"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 60
    #: mastery-gated mode: sudden death (1 life, double points) at
    #: tier 2. One wrong answer and you're out.
    variants = {
        "sudden": "sudden death — 1 life, double points (Adept mastery+)",
        "science": "science questions only",
        "history": "history questions only",
        "geo": "geography questions only",
        "sport": "sport questions only",
        "music": "music questions only",
        "tech": "tech questions only",
    }
    rules = ("8 questions, everyone in turn. Correct: 10 pts + 5×streak. "
             "Wrong: lose a life (3 total). Out of lives = eliminated. "
             "Most points at the end wins — the house answers at 80% "
             "confidence, so it bleeds sometimes. that's your window. "
             "/game trivia sudden is sudden death: 1 life, double "
             "points (Adept mastery+). Questions 4 and 8 pay double — "
             "the streak multiplier. Beat the reigning trivia champion "
             "and the crown is yours (+50).")

    def new_state(self, rng: random.Random, variant: str = "",
                  mastery: int = 0, trivia_forge: Any = None) -> dict[str, Any]:
        category = (variant or "").strip().lower()
        if category not in TRIVIA_CATEGORIES:
            category = ""
        if trivia_forge is not None:
            try:
                qs = trivia_forge.deal(count=8, difficulty="normal")
            except Exception as exc:
                _log.debug("easy.new_state failed", exc_info=True)
                qs = rng.sample(list(TRIVIA), 8)
        else:
            qs = rng.sample(list(TRIVIA), 8)
        if category:
            # keep the forged/dealt questions that match the category,
            # then top up from the bank's category pool.
            kept = [q for q in qs if _trivia_category(q[0]) == category]
            pool = [q for q in TRIVIA
                    if _trivia_category(q[0]) == category
                    and q not in kept]
            rng.shuffle(pool)
            qs = (kept + pool)[:8]
            if len(qs) < 8:
                rest = [q for q in TRIVIA if q not in qs]
                rng.shuffle(rest)
                qs = (qs + rest)[:8]
        locked = ""
        lives = 3
        if variant == "sudden":
            if mastery >= 2:
                lives = 1
            else:
                locked = "sudden"
        return {"questions": qs, "round": 0, "points": {}, "lives": {},
                "streak": {}, "q": None, "a": None, "total": 8,
                "start_lives": lives, "variant": variant,
                "locked": locked, "mult_rounds": [2, 6],
                "category": category}

    def load_shared(self, db, room):
        # the reigning trivia champion of this chat, named at setup
        # so the table knows whose crown is on the line.
        try:
            from ..deepening import trivia_champion
            holder = trivia_champion(db, room.chat_key)
            if holder:
                room.state["champion"] = holder
        except Exception:  # noqa: BLE001
            pass

    def setup(self, room, mind):
        lives = room.state.get("start_lives", 3)
        for p in room.players:
            room.state["lives"][p.key] = lives
        q, a = room.state["questions"][0]
        room.state["q"], room.state["a"] = q, a
        sudden = " — 💀 SUDDEN DEATH (1 life, double points)" \
            if room.state.get("variant") == "sudden" else ""
        category = room.state.get("category") or ""
        cat_line = f" — {category} questions" if category else ""
        champ = room.state.get("champion") or {}
        champ_line = ""
        if champ.get("name"):
            champ_line = (f"\n👑 reigning champion: {champ['name']} "
                          f"({champ.get('wins', 0)} wins) — beat them "
                          "and the crown is yours (+50).")
        out = (f"trivia royale — {len(room.players)} seated, 8 questions, "
               f"{lives} lives each{sudden}{cat_line}.{champ_line}\n"
               f"Q1: {q} (Q3 and Q7 pay double)")
        if room.state.get("locked"):
            out += ("\n🔒 sudden death needs Adept mastery (tier 2) — "
                    "playing normal. (/mastery)")
        return out

    def _pts(self, room: Room, key: str) -> int:
        # streak points, doubled on multiplier rounds (Q3 and Q7 —
        # the human's questions; the house answers the even rounds,
        # so a multiplier there would only ever pay the house).
        streak = int(room.state.get("streak", {}).get(key, 0))
        base = 10 + 5 * max(0, streak - 1)
        if int(room.state.get("round", 0)) in \
                (room.state.get("mult_rounds") or [2, 6]):
            return base * 2
        return base

    def _house_pts(self, room: Room, key: str) -> int:
        """The house's points: streak-scaled, never multiplied —
        the multiplier rounds are the player's bonus, and the house
        answering at 80% with doubles on top outscored a perfect
        player (the house takes the even rounds, which is where
        the old [3, 7] multiplier landed)."""
        streak = int(room.state.get("streak", {}).get(key, 0))
        return 10 + 5 * max(0, streak - 1)

    def _next_question(self, room: Room) -> str:
        s = room.state
        s["round"] += 1
        if s["round"] >= s["total"]:
            s["done"] = True
            return "the questions are done."
        q, a = s["questions"][s["round"]]
        s["q"], s["a"] = q, a
        mult = " 💥 DOUBLE POINTS" \
            if s["round"] in (s.get("mult_rounds") or [2, 6]) else ""
        return f"Q{s['round']+1}: {q}{mult}"

    def _check_done(self, room: Room) -> str | None:
        s = room.state
        alive = [k for k, v in s["lives"].items() if v > 0
                 and room.player(k) is not None]
        if s["round"] >= s["total"]:
            return None  # handled by _next_question
        if len([k for k in alive if not k.startswith("ai:")]) <= 1:
            s["done"] = True
            return "only one seat left at the table."
        return None

    def on_move(self, room, player, text, mind):
        s = room.state
        if s["lives"].get(player.key, 0) <= 0:
            return [f"{player.name} is already out of this one."]
        if text.strip().lower() in {"skip", "pass"}:
            # a real move: give up this question — streak resets,
            # no life lost, the next question deals.
            s["streak"][player.key] = 0
            out = [f"{player.name} skips — no life lost, streak reset."]
            line = self._next_question(room)
            if s.get("done"):
                best = max(s["points"].items(), key=lambda kv: kv[1],
                           default=("", 0))
                w = room.player(best[0]) if best[0] else None
                out.append("🏁 final scores — " +
                           (f"{w.name} wins with {best[1]} pts."
                            if w and best[1] else "an even table."))
            elif not line.startswith("the questions"):
                out.append(line)
            return out
        answer = s["a"].lower()
        guess = text.strip().lower()
        right = answer in guess or guess in answer
        out: list[str] = []
        if right:
            s["streak"][player.key] = int(s["streak"].get(player.key, 0)) + 1
            pts = self._pts(room, player.key)
            s["points"][player.key] = int(s["points"].get(player.key, 0)) + pts
            out.append(f"correct — +{pts} (streak {s['streak'][player.key]})")
        else:
            s["streak"][player.key] = 0
            s["lives"][player.key] -= 1
            left = s["lives"][player.key]
            out.append(f"nope — it was **{s['a']}**. "
                       f"{'out of lives!' if left <= 0 else f'{left} lives left.'}")
        if s["lives"][player.key] <= 0:
            out.append(f"{player.name} is eliminated.")
            fin = self._check_done(room)
            if fin:
                out.append(fin)
        line = self._next_question(room)
        if s.get("done"):
            best = max(s["points"].items(), key=lambda kv: kv[1],
                       default=("", 0))
            w = room.player(best[0]) if best[0] else None
            out.append("🏁 final scores — " +
                       (f"{w.name} wins with {best[1]} pts."
                        if w and best[1] else "an even table."))
        elif not line.startswith("the questions"):
            out.append(line)
        return out

    def ai_turn(self, room, mind):
        s = room.state
        me = room.current
        if s["lives"].get(me.key, 0) <= 0:
            return []
        # the house answers from the bank at 80% confidence — a real,
        # seeded handicap so the table has a window.
        correct = mind.rng.random() < 0.8
        if correct:
            s["streak"][me.key] = int(s["streak"].get(me.key, 0)) + 1
            pts = self._house_pts(room, me.key)
            s["points"][me.key] = int(s["points"].get(me.key, 0)) + pts
            out = [f"house: {s['a']} — +{pts}."]
        else:
            s["streak"][me.key] = 0
            s["lives"][me.key] -= 1
            out = [f"house fumbles it. {s['lives'][me.key]} lives left."]
        line = self._next_question(room)
        if s.get("done"):
            best = max(s["points"].items(), key=lambda kv: kv[1],
                       default=("", 0))
            w = room.player(best[0]) if best[0] else None
            out.append("🏁 final — " +
                       (f"{w.name} wins with {best[1]} pts."
                        if w and best[1] else "an even table."))
        elif not line.startswith("the questions"):
            out.append(line)
        return out

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        best = max(room.state.get("points", {}).items(),
                   key=lambda kv: kv[1], default=("", 0))
        w = room.player(best[0]) if best[0] else None
        if not (w and best[1] > 0):
            return "draw"
        # champion challenge: a human winner who dethroned the
        # reigning champion — the finish hook records the crown.
        # (Only once the game is done; winner() is also read mid-game.)
        if room.state.get("done"):
            champ = room.state.get("champion") or {}
            if champ.get("key") and champ["key"] != w.key \
                    and not w.is_ai:
                room.state["champion_match"] = True
        return w

    def score(self, room, player):
        pts = int(room.state.get("points", {}).get(player.key, 0))
        # sudden death pays double — one life is a real handicap.
        if room.state.get("variant") == "sudden":
            pts *= 2
        # dethroning the champion pays +50 to the new champion.
        if room.state.get("champion_match"):
            best = max(room.state.get("points", {}).items(),
                       key=lambda kv: kv[1], default=("", 0))
            if best[0] == player.key:
                pts += 50
        return pts

    def describe_state(self, room):
        s = room.state
        return (f"Q{s['round']+1}/{s['total']} · lives: " +
                " · ".join(f"{room.player(k).name if room.player(k) else k}: {v}"
                           for k, v in s["lives"].items()))

    def describe_options(self, room) -> list[str]:
        # the move is the free-text ANSWER — no button can carry it —
        # but skipping is a real move, so it gets the button.
        if room.state.get("done"):
            return []
        return ["skip"]


class TwentyQuestionsGame(MultiGame):
    """Ported from the legacy solo GamesAgent: the house thinks of
    something, the table asks yes/no questions (20 max)."""
    name = "20q"
    description = "i think of something, you ask yes/no questions (20)"
    min_players = 1
    max_players = 4
    ai_seats = 0
    move_timeout = 120
    rules = ("I'm thinking of something. Ask yes/no questions — 20 max. "
             "Guess with “guess: <thing>”. The table wins together. "
             "/game 20q reverse: YOU think of something and the house "
             "asks the questions — answer yes/no, and it narrows the "
             "field until it guesses. /game 20q animals|food|objects|"
             "nature|places|vehicles plays that category only.")

    #: reverse mode + category filters.
    variants = {
        "reverse": "you think of something — the house asks the questions",
        "animals": "animal targets only",
        "food": "food targets only",
        "objects": "object targets only",
        "nature": "nature targets only",
        "places": "place targets only",
        "vehicles": "vehicle targets only",
    }

    BANK: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("a houseplant", ("plant", "leaf", "pot", "water", "green")),
        ("a mechanical keyboard", ("key", "click", "desk", "switch", "clack")),
        ("a thunderstorm", ("rain", "lightning", "loud", "sky", "weather")),
        ("a cat", ("fur", "meow", "pet", "paw", "milk")),
        ("a submarine", ("water", "deep", "metal", "ocean", "silent")),
        ("a library", ("book", "quiet", "shelf", "read", "card")),
        ("a lighthouse", ("light", "beam", "tower", "coast", "ship")),
        ("a vending machine", ("coin", "snack", "button", "drink", "slot")),
        ("a dog", ("fur", "bark", "pet", "leash", "loyal")),
        ("a penguin", ("ice", "waddle", "bird", "cold", "fish")),
        ("a pizza", ("cheese", "slice", "oven", "pepperoni", "dough")),
        ("an apple", ("red", "fruit", "core", "orchard", "crisp")),
        ("a banana", ("yellow", "peel", "fruit", "monkey", "potassium")),
        ("a bicycle", ("wheel", "pedal", "chain", "ride", "helmet")),
        ("a volcano", ("lava", "ash", "erupt", "mountain", "magma")),
        ("a castle", ("stone", "tower", "moat", "king", "drawbridge")),
        ("a rocket", ("fuel", "launch", "space", "booster", "orbit")),
        ("a train", ("rail", "track", "carriage", "station", "whistle")),
    )

    #: which category each target belongs to.
    CATEGORY_OF: dict[str, str] = {
        "a cat": "animals", "a dog": "animals", "a penguin": "animals",
        "a pizza": "food", "an apple": "food", "a banana": "food",
        "a mechanical keyboard": "objects", "a vending machine": "objects",
        "a bicycle": "objects",
        "a houseplant": "nature", "a thunderstorm": "nature",
        "a volcano": "nature",
        "a library": "places", "a lighthouse": "places",
        "a castle": "places",
        "a submarine": "vehicles", "a rocket": "vehicles",
        "a train": "vehicles",
    }

    #: reverse-mode attributes: what each target IS, so the house's
    #: yes/no questions narrow the field.
    ATTRS: dict[str, set[str]] = {
        "a cat": {"alive", "animal"},
        "a dog": {"alive", "animal"},
        "a penguin": {"alive", "animal"},
        "a pizza": {"edible"},
        "an apple": {"edible"},
        "a banana": {"edible"},
        "a mechanical keyboard": {"manmade", "indoor"},
        "a vending machine": {"manmade", "indoor", "big"},
        "a bicycle": {"manmade", "wheels"},
        "a houseplant": {"alive", "indoor"},
        "a thunderstorm": {"big"},
        "a volcano": {"big"},
        "a library": {"place", "indoor", "big"},
        "a lighthouse": {"place", "big"},
        "a castle": {"place", "big"},
        "a submarine": {"vehicle", "big", "manmade"},
        "a rocket": {"vehicle", "big", "manmade"},
        "a train": {"vehicle", "big", "manmade", "wheels"},
    }

    #: reverse-mode question list: (question, attribute it tests).
    REVERSE_QUESTIONS: tuple[tuple[str, str], ...] = (
        ("is it alive?", "alive"),
        ("can you eat it?", "edible"),
        ("is it a place?", "place"),
        ("is it a vehicle?", "vehicle"),
        ("is it man-made?", "manmade"),
        ("is it bigger than a dog?", "big"),
        ("is it usually indoors?", "indoor"),
        ("does it have wheels?", "wheels"),
        ("is it an animal?", "animal"),
    )

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        if variant == "reverse":
            return {"mode": "reverse", "target": None, "hints": [],
                    "asked": 0, "max": 20,
                    "candidates": [t for t, _ in self.BANK],
                    "q_idx": 0, "phase": "ask", "guess": None,
                    "variant": variant}
        category = variant if variant in {
            "animals", "food", "objects", "nature", "places",
            "vehicles"} else ""
        return {"mode": "normal", "target": None, "hints": [],
                "asked": 0, "max": 20, "category": category,
                "variant": variant}

    def setup(self, room, mind):
        s = room.state
        if s.get("mode") == "reverse":
            qs = list(self.REVERSE_QUESTIONS)
            room.rng().shuffle(qs)
            s["questions"] = qs
            q, _ = qs[0]
            return (f"reverse 20 questions — YOU think of something "
                    f"(animals, food, objects, nature, places or "
                    f"vehicles) and keep it secret. I ask yes/no "
                    f"questions, {s['max']} max, narrowing the field "
                    f"until I guess it.\n{q} (yes/no)")
        pool = [t for t in self.BANK
                if not s.get("category")
                or self.CATEGORY_OF.get(t[0]) == s["category"]]
        target, hints = room.rng().choice(pool or list(self.BANK))
        s["target"] = target
        s["hints"] = list(hints)
        cat = f" — {s['category']} only" if s.get("category") else ""
        return (f"20 questions{cat} — i'm thinking of something. the "
                f"table gets {s['max']} yes/no questions. start "
                f"anywhere (“guess: …” to guess).")

    def describe_options(self, room) -> list[str]:
        if room.state.get("mode") == "reverse":
            # the move is a yes/no answer to the house's question.
            return ["yes", "no"]
        # real moves: the yes/no questions the table can open with.
        # The guess is a free-text move (``guess: …``), so it has no
        # button — and no button can name the target, which is secret.
        return ["is it alive?", "is it a thing?", "is it bigger than a dog?",
                "can you eat it?", "is it man-made?"]

    def _reverse_ask(self, room: Room) -> list[str]:
        # ask the next narrowing question, or guess when one
        # candidate is left.
        s = room.state
        cands = s.get("candidates") or []
        if len(cands) == 1:
            s["phase"] = "guess"
            s["guess"] = cands[0]
            return [f"i've narrowed it to one — is it {cands[0]}? "
                    "(yes/no)"]
        if s["q_idx"] >= len(s.get("questions") or []):
            s["done"] = "table"
            return [f"out of questions — you stumped me. "
                    f"({len(cands)} candidates left: "
                    f"{', '.join(cands[:5])})"]
        q, _ = s["questions"][s["q_idx"]]
        return [f"{q} (yes/no) — {len(cands)} candidates left."]

    def _reverse_move(self, room: Room, player: Player,
                      text: str) -> list[str]:
        s = room.state
        t = text.strip().lower()
        if t not in {"yes", "no", "y", "n", "yeah", "nah", "nope"}:
            return ["yes or no — that's the whole menu in reverse mode."]
        yes = t in {"yes", "y", "yeah"}
        s["asked"] += 1
        if s.get("phase") == "guess":
            if yes:
                s["done"] = "house"
                return [f"🏁 got it — {s['guess']} in {s['asked']} "
                        "questions. the house wins this one."]
            # wrong guess: drop that candidate and keep asking.
            s["candidates"] = [c for c in s.get("candidates") or []
                               if c != s.get("guess")]
            s["phase"] = "ask"
            if not s["candidates"]:
                s["done"] = "table"
                return ["you stumped me — no candidates left. the "
                        "table wins."]
            if s["asked"] >= s["max"]:
                s["done"] = "table"
                return ["out of questions — you stumped me. the table "
                        "wins."]
            return self._reverse_ask(room)
        # answering a narrowing question: filter the candidates.
        _q, attr = s["questions"][s["q_idx"]]
        s["q_idx"] += 1
        if yes:
            s["candidates"] = [c for c in s.get("candidates") or []
                               if attr in self.ATTRS.get(c, set())]
        else:
            s["candidates"] = [c for c in s.get("candidates") or []
                               if attr not in self.ATTRS.get(c, set())]
        if not s["candidates"]:
            s["done"] = "table"
            return ["contradiction — nothing fits those answers. you "
                    "stumped me. the table wins."]
        if s["asked"] >= s["max"]:
            s["done"] = "table"
            return [f"out of questions — you stumped me. "
                    f"({len(s['candidates'])} candidates left)"]
        return self._reverse_ask(room)

    def on_move(self, room, player, text, mind):
        s = room.state
        if s.get("mode") == "reverse":
            return self._reverse_move(room, player, text)
        word = text.strip().lower().rstrip("?")
        if "guess:" in word or word.startswith(("it's ", "its ")):
            guess = word.split(":", 1)[-1] if ":" in word else word[4:]
            s["asked"] += 1
            if s["target"] in guess:
                s["done"] = "table"
                return [f"guessed it in {s['asked']} questions — "
                        f"{s['target']}. well played."]
            left = s["max"] - s["asked"]
            if left <= 0:
                s["done"] = "house"
                return [f"out of questions. it was {s['target']}."]
            return [f"not that one. {left} questions left."]
        s["asked"] += 1
        truth = any(h in word for h in s["hints"]) or any(
            word in h for h in s["hints"])
        answer = mind.yes_no(truth, word)
        left = s["max"] - s["asked"]
        if left <= 0:
            s["done"] = "house"
            return [f"{answer}. out of questions — it was {s['target']}."]
        return [f"{answer}  ({left} left)"]

    def is_over(self, room):
        return room.status == "finished" or bool(room.state.get("done"))

    def winner(self, room):
        done = room.state.get("done")
        if done == "table":
            return room.humans[0] if room.humans else "draw"
        if done == "house":
            return Player(key="ai:20q", platform="ai", name="The House",
                          is_ai=True)
        return None

    def score(self, room, player):
        return max(0, room.state.get("max", 20) - room.state.get("asked", 0))


class RpsGame(MultiGame):
    """Ported from the legacy solo GamesAgent: rock-paper-scissors,
    first to 3 against the house."""
    name = "rps"
    description = "rock paper scissors — first to 3"
    min_players = 1
    max_players = 1
    ai_seats = 0
    move_timeout = 60
    rules = ("Type rock, paper, or scissors. First to 3 takes it. "
             "/game rps lizard: rock-paper-scissors-lizard-Spock — "
             "rock crushes scissors and lizard, paper covers rock and "
             "disproves Spock, scissors cuts paper and decapitates "
             "lizard, lizard eats paper and poisons Spock, Spock "
             "vaporizes rock and smashes scissors. /game rps bestof7: "
             "first to 4 — a belt match. Win it and the belt is yours; "
             "defend it in the next best-of-7.")

    #: lizard-spock rules + the best-of-7 belt match.
    variants = {
        "lizard": "rock-paper-scissors-lizard-Spock",
        "bestof7": "first to 4 — a belt match",
    }

    MOVES = ("rock", "paper", "scissors")
    BEATS = {"rock": "scissors", "scissors": "paper", "paper": "rock"}

    MOVES_LIZARD = ("rock", "paper", "scissors", "lizard", "spock")
    BEATS_LIZARD: dict[str, tuple[str, str]] = {
        "rock": ("scissors", "lizard"),
        "paper": ("rock", "spock"),
        "scissors": ("paper", "lizard"),
        "lizard": ("paper", "spock"),
        "spock": ("rock", "scissors"),
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        target = 4 if variant == "bestof7" else 3
        return {"me": 0, "you": 0, "variant": variant, "target": target}

    def load_shared(self, db, room):
        # the belt: who holds it in this chat, and how many defenses
        # they've survived — named at setup so the match has stakes.
        try:
            from ..deepening import belt_holder
            holder = belt_holder(db, room.chat_key, "rps")
            if holder:
                room.state["belt"] = holder
        except Exception:  # noqa: BLE001
            pass

    def setup(self, room, mind):
        target = room.state.get("target", 3)
        variant = room.state.get("variant") or ""
        moves = ("rock, paper, scissors, lizard or spock"
                 if variant == "lizard"
                 else "rock, paper or scissors")
        belt = room.state.get("belt") or {}
        belt_line = ""
        if belt.get("name"):
            belt_line = (f" 🏆 belt holder: {belt['name']} "
                         f"({belt.get('defenses', 0)} defenses)")
        tag = (" — belt match, first to 4"
               if variant == "bestof7" else "")
        return (f"rock paper scissors, first to {target}.{tag} "
                f"type {moves}.{belt_line}")

    def describe_options(self, room) -> list[str]:
        if room.state.get("variant") == "lizard":
            return list(self.MOVES_LIZARD)
        return ["rock", "paper", "scissors"]

    def _moves(self, room) -> tuple[tuple[str, ...], dict[str, Any]]:
        if room.state.get("variant") == "lizard":
            return self.MOVES_LIZARD, self.BEATS_LIZARD
        return self.MOVES, self.BEATS

    def on_move(self, room, player, text, mind):
        s = room.state
        guess = text.strip().lower()
        moves, beats = self._moves(room)
        if guess not in moves:
            return [f"{', '.join(moves)} — that's the whole menu."]
        target = int(s.get("target", 3))
        mine = room.rng().choice(moves)
        if mine == guess:
            reply = f"both {mine}. again."
        elif guess in beats[mine]:
            s["me"] += 1
            reply = (f"i throw {mine}. mine! ({s['me']}-{s['you']})"
                     if s["me"] < target else
                     f"i throw {mine}. {target} — i take it.")
        else:
            s["you"] += 1
            reply = f"i throw {mine}. yours. ({s['you']}-{s['me']})"
        if s["me"] >= target:
            s["done"] = "house"
            return [reply]
        if s["you"] >= target:
            s["done"] = "table"
            return [f"{reply} you won {target}-{s['me']} — respect."]
        return [reply]

    def is_over(self, room):
        return room.status == "finished" or bool(room.state.get("done"))

    def winner(self, room):
        done = room.state.get("done")
        if done == "table":
            w = room.humans[0] if room.humans else "draw"
            # belt match: a human win in a best-of-7 is a belt
            # take/defense — the finish hook records it.
            if room.state.get("done") and \
                    room.state.get("variant") == "bestof7" \
                    and w != "draw" and w is not None \
                    and not getattr(w, "is_ai", False):
                room.state["belt_match"] = True
            return w
        if done == "house":
            return Player(key="ai:rps", platform="ai", name="The House",
                          is_ai=True)
        return None

    def score(self, room, player):
        return int(room.state.get("you", 0))


class DigitMemoryGame(MultiGame):
    """Ported from the legacy solo GamesAgent's number-memory (named
    “digits” here — the engine already has a concentration game called
    “memory”)."""
    name = "digits"
    description = "i show digits, you repeat them — grows each round"
    min_players = 1
    max_players = 1
    ai_seats = 0
    move_timeout = 120
    #: the daily digits: the same sequence for everyone, all day.
    supports_daily = True
    rules = ("I show you digits, you type them back. Each round adds a "
             "digit. Survive 8 rounds. One wrong digit ends it — unless "
             "a Lucky Coin (/game shop) is in your pocket, which absorbs "
             "one mistake. /game digits daily is today's shared "
             "sequence — same digits for everyone, all day.")

    def new_state(self, rng: random.Random,
                  daily: bool = False) -> dict[str, Any]:
        # daily: the whole sequence is deterministic from the day, so
        # every table plays the same digits. non-daily: seeded rng.
        if daily:
            from ..deepening import daily_day
            return {"round": 0, "number": "", "best": 0, "daily": True,
                    "daily_day": daily_day()}
        return {"round": 0, "number": "", "best": 0, "daily": False}

    @staticmethod
    def _daily_number(day: str, round_no: int, length: int) -> str:
        from ..deepening import daily_seed
        seed = daily_seed("digits", f"{day}:round{round_no}")
        rng = random.Random(seed)
        return "".join(rng.choice("0123456789") for _ in range(length))

    def setup(self, room, mind):
        room.state["round"] = 1
        if room.state.get("daily"):
            room.state["number"] = self._daily_number(
                room.state["daily_day"], 1, 3)
            return (f"digits — today's shared sequence, repeat back: "
                    f"{room.state['number']} (3 digits to start, grows "
                    f"each round; the daily streak is on the line)")
        room.state["number"] = "".join(
            room.rng().choice("0123456789") for _ in range(3))
        return (f"digits — repeat back: {room.state['number']} "
                f"(3 digits to start, grows each round)")

    def on_move(self, room, player, text, mind):
        s = room.state
        guess = "".join(ch for ch in text if ch.isdigit())
        target = str(s.get("number") or "")
        if guess == target and guess:
            s["round"] += 1
            s["best"] = max(s["best"], s["round"] - 1)
            if s.get("daily"):
                s["number"] = self._daily_number(
                    s["daily_day"], s["round"], 2 + s["round"])
            else:
                s["number"] = "".join(room.rng().choice("0123456789")
                                      for _ in range(2 + s["round"]))
            if s["round"] > 8:
                s["done"] = "table"
                return [f"eight rounds?! best was {s['best']} — that's a "
                        f"brain, not a phone."]
            return [f"correct. now: {s['number']} "
                    f"({len(s['number'])} digits)"]
        if _spend_item(room, player, "lucky_coin"):
            return [f"🍀 Lucky Coin absorbs the mistake — it was "
                    f"{target}, but the coin buys you one retry. "
                    f"same number: {target}"]
        s["done"] = "house"
        return [f"that's not it — it was {target}. "
                f"best round: {s['best']}."]

    def describe_options(self, room) -> list[str]:
        # real moves: the number on the table — tap it to repeat it
        # back (the whole game is the recall). Nothing else to pick.
        number = str(room.state.get("number") or "")
        return [number] if number else []

    def is_over(self, room):
        return room.status == "finished" or bool(room.state.get("done"))

    def winner(self, room):
        if room.state.get("done") == "table":
            return room.humans[0] if room.humans else "draw"
        if room.state.get("done") == "house":
            return Player(key="ai:digits", platform="ai", name="The House",
                          is_ai=True)
        return None

    def score(self, room, player):
        return int(room.state.get("best", 0))


# ── 12. party (truth or dare / would you rather / never have I ever) ───────

PARTY_TRUTHS: tuple[str, ...] = (
    "What's the most embarrassing thing you've ever done in public?",
    "What's a secret talent nobody here knows about?",
    "What's the worst lie you've ever told — and did you get away with it?",
    "What's your most irrational fear?",
    "What's the last thing you searched for on your phone?",
    "If you could swap lives with anyone here for a day, who and why?",
    "What's the most childish thing you still do?",
    "What's a song you secretly love but pretend not to?",
    "What's the biggest risk you've ever taken?",
    "What's something you believed as a kid that turned out wrong?",
    "What's your most unpopular opinion?",
    "What's the weirdest dream you remember?",
    "What's a food combination you love that everyone judges?",
    "What's the most trouble you ever got into at school?",
    "If you had to delete one app from your phone forever, which one?",
    "What's the nicest thing a stranger ever did for you?",
    "What's a movie you can quote word for word?",
    "What's your go-to karaoke song?",
    "What's the most expensive thing you've broken?",
    "What's a habit you're trying to quit?",
    "What's the best advice anyone ever gave you?",
    "What's something you want to try before the year ends?",
    "What's the funniest misunderstanding you've ever had?",
    "What's your hidden superpower in a crisis?",
)

PARTY_DARES: tuple[str, ...] = (
    "Do your best impression of the person to your left.",
    "Send a voice note saying 'I love you' to the last person you texted.",
    "Dance for 30 seconds to a song the table picks.",
    "Speak in an accent for the next three turns.",
    "Let the table pick your profile picture for a day.",
    "Do 10 push-ups right now — on camera if you're brave.",
    "Text your best friend 'we need to talk' and screenshot the reply.",
    "Sing the chorus of the last song you heard.",
    "Let someone here write a post on your status.",
    "Do your best animal impression — the table guesses which animal.",
    "Eat something the table picks, blindfolded.",
    "Call a random contact and wish them a happy birthday.",
    "Wear your shirt backwards for the rest of the game.",
    "Do a dramatic reading of the last message you received.",
    "Let the table choose your next three words in chat.",
    "Balance a spoon on your nose for 10 seconds.",
    "Pretend to be a news anchor reporting on the table.",
    "Send a selfie with the weirdest face you can make.",
    "Speak only in questions for the next two turns.",
    "Do your best impression of a celebrity the table names.",
    "Let the table rename you for the rest of the game.",
    "Do 5 jumping jacks while saying the alphabet backwards.",
    "Draw a portrait of the person to your right in 30 seconds.",
    "Whisper a secret to the table — and let them guess whose it is.",
)

PARTY_NEVER: tuple[str, ...] = (
    "Never have I ever pretended to be sick to skip something.",
    "Never have I ever stalked an ex on social media.",
    "Never have I ever eaten an entire pizza by myself.",
    "Never have I ever fallen asleep in a public place.",
    "Never have I ever lied about my age.",
    "Never have I ever snooped through someone else's phone.",
    "Never have I ever sent a text to the wrong person.",
    "Never have I ever danced alone in my room like nobody was watching.",
    "Never have I ever Googled myself.",
    "Never have I ever been kicked out of somewhere.",
    "Never have I ever cried during a movie and denied it.",
    "Never have I ever pretended to know a song I didn't.",
    "Never have I ever re-watched the same show three times.",
    "Never have I ever eaten food that fell on the floor.",
    "Never have I ever stayed up all night for no reason.",
    "Never have I ever used someone else's toothbrush.",
    "Never have I ever talked to my pet like a person.",
    "Never have I ever laughed so hard I cried.",
    "Never have I ever forgotten someone's name right after meeting them.",
    "Never have I ever taken a nap at work or school.",
    "Never have I ever sung in the shower.",
    "Never have I ever stalked a crush's profile for an hour.",
    "Never have I ever faked being asleep to avoid talking.",
    "Never have I ever eaten dessert before dinner.",
)


class PartyGame(MultiGame):
    """Party night: truth, dare, would-you-rather and never-have-I-ever,
    one prompt per turn, the table answers in free text."""
    name = "party"
    description = "party night — truth, dare, would-you-rather, never-have-I-ever"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 120
    rules = ("One prompt per turn, in turn around the table. Answer it "
             "in free text — any honest answer (or a dare done) is +10; "
             "'skip' passes with no points. 10 prompts, most points "
             "wins. /game party truth|dare|wyr|never plays one mode; "
             "plain /game party mixes all four.")
    variants = {
        "truth": "truth questions only",
        "dare": "dares only",
        "wyr": "would-you-rather pairs only",
        "never": "never-have-I-ever only",
    }

    def new_state(self, rng: random.Random,
                  variant: str = "") -> dict[str, Any]:
        mode = (variant or "").strip().lower()
        if mode not in ("truth", "dare", "wyr", "never"):
            mode = "mixed"
        return {"mode": mode, "idx": 0, "prompts": [], "scores": {},
                "rounds": 10, "done": False}

    def _prompts(self, room, rng) -> list[tuple[str, str]]:
        mode = room.state.get("mode", "mixed")
        pool: list[tuple[str, str]] = []
        if mode in ("truth", "mixed"):
            pool += [("truth", t) for t in PARTY_TRUTHS]
        if mode in ("dare", "mixed"):
            pool += [("dare", d) for d in PARTY_DARES]
        if mode in ("never", "mixed"):
            pool += [("never", n) for n in PARTY_NEVER]
        if mode in ("wyr", "mixed"):
            pool += [("wyr", f"{a} — or — {b}") for a, b in WYRR_PAIRS]
        rng.shuffle(pool)
        return pool[:10]

    def setup(self, room, mind):
        room.state["prompts"] = self._prompts(room, room.rng())
        kind, prompt = room.state["prompts"][0]
        mode = room.state.get("mode", "mixed")
        tag = f" — {mode} mode" if mode != "mixed" else ""
        return (f"party night{tag} — 10 prompts, +10 per answer, "
                f"'skip' passes.\n{room.players[0].name}, {kind}: "
                f"{prompt}")

    def _next(self, room: Room) -> list[str]:
        s = room.state
        s["idx"] += 1
        if s["idx"] >= len(s["prompts"]):
            s["done"] = True
            return ["🏁 party's over — the table has spoken."]
        kind, prompt = s["prompts"][s["idx"]]
        nxt = room.players[s["idx"] % len(room.players)]
        return [f"{nxt.name}, {kind}: {prompt}"]

    def on_move(self, room, player, text, mind):
        s = room.state
        t = (text or "").strip().lower()
        if t in ("skip", "pass", "next"):
            out = [f"{player.name} passes on this one."]
            out.extend(self._next(room))
            return out
        if not t:
            return ["answer it, or 'skip' — the table is waiting."]
        s["scores"][player.key] = int(s["scores"].get(player.key, 0)) + 10
        out = [f"{player.name} +10 — the table notes it."]
        out.extend(self._next(room))
        return out

    def ai_turn(self, room, mind):
        s = room.state
        kind, _prompt = s["prompts"][s["idx"]]
        me = room.current
        s["scores"][me.key] = int(s["scores"].get(me.key, 0)) + 10
        out = [f"{me.name} answers the {kind} (+10)."]
        out.extend(self._next(room))
        return out

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        best = max(room.state.get("scores", {}).items(),
                   key=lambda kv: kv[1], default=("", 0))
        w = room.player(best[0]) if best[0] else None
        if w is None or best[1] <= 0:
            return "draw"
        return w

    def score(self, room, player):
        return int(room.state.get("scores", {}).get(player.key, 0))

    def describe_options(self, room) -> list[str]:
        return ["done it", "skip"]

    def describe_state(self, room):
        s = room.state
        kind, prompt = s["prompts"][s["idx"]] \
            if s.get("prompts") and s["idx"] < len(s["prompts"]) \
            else ("", "party's over")
        return f"prompt {s['idx']+1}/{len(s.get('prompts') or [1])} · {kind}: {prompt[:60]}"


# ── 13. prediction arena ─────────────────────────────────────────────────────

class PredictGame(MultiGame):
    """The prediction arena: the creator posts a question with 2–4
    options; the table stakes 10 points on an option; the creator
    resolves it and the winners split the pot."""
    name = "predict"
    description = "prediction arena — post a question, stake, resolve, split the pot"
    min_players = 1
    max_players = 8
    ai_seats = 0
    move_timeout = 0
    idle_ttl = 3 * 24 * 3600  # unresolved predictions close in 3 days
    rules = ("The creator posts the question: 'ask <question> | <opt1> "
             "| <opt2> | <opt3>'. Everyone stakes 10 points on an "
             "option (tap it, or type its number). The creator resolves "
             "with 'resolve <option>'. Winners split the pot as score. "
             "Unresolved predictions close after 3 days.")

    def new_state(self, rng: random.Random) -> dict[str, Any]:
        return {"phase": "setup", "question": None, "options": [],
                "picks": {}, "creator": None, "resolved": None,
                "winners": [], "pot": 0}

    def setup(self, room, mind):
        s = room.state
        s["creator"] = room.players[0].key if room.players else None
        creator = room.players[0] if room.players else None
        who = creator.name if creator else "the creator"
        return (f"prediction arena — {who}, post the question: "
                f"'ask <question> | <opt1> | <opt2> | <opt3>' "
                f"(2–4 options). the table stakes 10 points each.")

    def _is_creator(self, room: Room, player: Player) -> bool:
        return player.key == room.state.get("creator")

    def on_move(self, room, player, text, mind):
        s = room.state
        t = (text or "").strip()
        low = t.lower()
        if s["phase"] == "setup":
            if not self._is_creator(room, player):
                return ["only the creator posts the question — "
                        "they go first."]
            if not low.startswith("ask "):
                return ["post the question: 'ask <question> | <opt1> | "
                        "<opt2> | <opt3>'."]
            parts = [x.strip() for x in t[4:].split("|") if x.strip()]
            if len(parts) < 3 or len(parts) > 5:
                return ["a question plus 2–4 options, separated by |."]
            s["question"] = parts[0]
            s["options"] = parts[1:]
            s["phase"] = "open"
            return [f"📊 prediction: **{parts[0]}**\n" +
                    "\n".join(f"{i+1}. {o}"
                              for i, o in enumerate(parts[1:])) +
                    "\nstake 10 points — tap an option or type its "
                    "number. the creator resolves with 'resolve <option>'."]
        if s["phase"] == "open":
            if low.startswith("resolve "):
                if not self._is_creator(room, player):
                    return ["only the creator resolves the prediction."]
                target = low[8:].strip()
                return self._resolve(room, target)
            if low == "cancel" and self._is_creator(room, player):
                s["done"] = True
                return ["prediction cancelled — stakes returned."]
            # a pick: by number or by option text
            pick = None
            digits = re.sub(r"\D", "", low)
            if digits and 1 <= int(digits) <= len(s["options"]):
                pick = s["options"][int(digits) - 1]
            elif low in [o.lower() for o in s["options"]]:
                pick = s["options"][[o.lower() for o in s["options"]].index(low)]
            if pick is None:
                return ["pick an option — tap it, or type its number."]
            # a stake is charged once per player: changing your pick
            # moves the stake, it never pays twice.
            first_pick = player.key not in s["picks"]
            s["picks"][player.key] = pick
            if first_pick:
                s["pot"] = int(s.get("pot", 0)) + 10
            return [f"{player.name} stakes 10 on “{pick}”. "
                    f"pot: {s['pot']}."]
        return []

    def _resolve(self, room: Room, target: str) -> list[str]:
        s = room.state
        match = None
        for o in s["options"]:
            if o.lower() == target or target in o.lower():
                match = o
                break
        if match is None:
            return [f"“{target}” isn't an option — the options are: "
                    + ", ".join(s["options"])]
        winners = [k for k, v in s["picks"].items() if v == match]
        s["resolved"] = match
        s["winners"] = winners
        s["done"] = True
        if not winners:
            return [f"resolved: **{match}** — nobody picked it. "
                    "the house keeps the pot."]
        share = int(s["pot"]) // len(winners)
        names = ", ".join(room.player(k).name
                          for k in winners if room.player(k))
        return [f"resolved: **{match}** — {names} split the pot, "
                f"{share} points each. 🏁"]

    def is_over(self, room):
        return room.state.get("done", False)

    def winner(self, room):
        winners = room.state.get("winners") or []
        if not winners:
            return "draw"
        w = room.player(winners[0])
        return w if w is not None else "draw"

    def score(self, room, player):
        # winners split the pot; everyone else keeps their stake
        # lost (0). The winner's share is the score.
        s = room.state
        winners = s.get("winners") or []
        if player.key not in winners:
            return 0
        return int(s.get("pot", 0)) // len(winners)

    def describe_options(self, room) -> list[str]:
        s = room.state
        if s.get("phase") == "setup":
            # a real, complete example move — the button IS the ask.
            return ["ask Will it rain tomorrow? | yes | no"]
        if s.get("phase") == "open":
            # the options are the picks; cancel is the only other
            # real move (resolve needs the outcome typed in).
            return list(s.get("options") or []) + ["cancel"]
        return []

    def describe_state(self, room):
        s = room.state
        if s.get("phase") == "setup":
            return "waiting for the creator's question."
        return (f"📊 {s.get('question')} · pot {s.get('pot', 0)} · "
                f"{len(s.get('picks', {}))} stakes in")


# ── 14. guess-the-song (listening-party game) ─────────────────────────────

#: The standalone song bank: (title, artist, year, genre, clue).
#: Clues are facts about the song, never quoted lyrics.
GUESS_SONG_BANK: tuple[tuple[str, str, int, str, str], ...] = (
    ("Shape of You", "Ed Sheeran", 2017, "pop",
     "from the ÷ album; 14 weeks at No. 1 in the UK"),
    ("Blinding Lights", "The Weeknd", 2019, "synth-pop",
     "the After Hours single; its synths nod to the 80s"),
    ("Rolling in the Deep", "Adele", 2010, "soul pop",
     "the lead single of 21, the decade's best-selling UK album"),
    ("Uptown Funk", "Mark Ronson ft. Bruno Mars", 2014, "funk pop",
     "the producer's track with the 24K Magic singer"),
    ("Bohemian Rhapsody", "Queen", 1975, "rock",
     "a six-minute suite with no chorus, written at the piano"),
    ("Billie Jean", "Michael Jackson", 1982, "pop",
     "the Thriller single with the bassline everyone knows"),
    ("Hotel California", "Eagles", 1976, "rock",
     "the title track about a place you can check out of but never leave"),
    ("Smells Like Teen Spirit", "Nirvana", 1991, "grunge",
     "the Nevermind opener that carried grunge mainstream"),
    ("Hey Jude", "The Beatles", 1968, "rock",
     "a seven-minute single written for a five-year-old boy"),
    ("Lose Yourself", "Eminem", 2002, "hip-hop",
     "from the film 8 Mile; won the Oscar for Best Original Song"),
    ("Halo", "Beyoncé", 2008, "R&B pop",
     "the I Am... Sasha Fierce ballad"),
    ("Someone Like You", "Adele", 2011, "piano ballad",
     "the 21 ballad that made arenas cry"),
    ("Calm Down", "Rema ft. Selena Gomez", 2022, "Afrobeats",
     "the Afrobeats global smash; the remix added a Disney star"),
    ("Essence", "Wizkid ft. Tems", 2020, "Afrobeats",
     "the Made in Lagos track called the song of the summer"),
    ("Last Last", "Burna Boy", 2022, "Afropop",
     "samples Toni Braxton's 'He Wasn't Man Enough'"),
    ("Unavailable", "Davido ft. Musa Keys", 2023, "Amapiano",
     "the Timeless track with the South African piano sound"),
    ("Water", "Tyla", 2023, "Amapiano pop",
     "the breakout that won the first Best African Music Performance Grammy"),
    ("Ojapiano", "Kcee", 2023, "Afropop",
     "the Oja flute meets piano; a TikTok dance craze"),
    ("Dancing Queen", "ABBA", 1976, "disco pop",
     "the Arrival single; the group's only US No. 1"),
    ("Take On Me", "a-ha", 1984, "synth-pop",
     "the Norwegian trio's sketch-animation video won six VMAs"),
    ("Africa", "Toto", 1982, "soft rock",
     "the Toto IV single about the rains down in Africa"),
    ("Sweet Child O' Mine", "Guns N' Roses", 1987, "hard rock",
     "opens with one of the most famous riffs ever written"),
    ("Wonderwall", "Oasis", 1995, "Britpop",
     "the (What's the Story) Morning Glory? single"),
    ("Mr. Brightside", "The Killers", 2003, "indie rock",
     "the Hot Fuss debut that never leaves the UK charts"),
)

#: Speed bonus: a correct guess inside this window earns the full
#: bonus; it decays linearly to zero at the window's end.
GUESS_SONG_SPEED_WINDOW_S = 60.0
GUESS_SONG_SPEED_MAX = 50
#: Base points: title, artist only, title + artist in one guess.
GUESS_SONG_TITLE_POINTS = 100
GUESS_SONG_ARTIST_POINTS = 40
GUESS_SONG_BOTH_POINTS = 150
#: Streak bonus per current streak, uncapped.
GUESS_SONG_STREAK_PER = 10
#: Each hint used multiplies the round's base+speed by this.
GUESS_SONG_HINT_FACTOR = 0.75
#: Wrong guesses per player per round before they sit the round out.
GUESS_SONG_MAX_WRONG = 2
#: Battle mode: songs in the bracket (one elimination bracket of
#: this many queued songs, ``pool - 1`` head-to-head battles), and
#: the points a vote for the battle winner earns.
GUESS_SONG_BATTLE_POOL = 8
GUESS_SONG_BATTLE_VOTE_POINTS = 50
#: Clip mode: each round plays this many seconds of the song, cut
#: from one of these sections.
GUESS_SONG_CLIP_SECONDS = 15
GUESS_SONG_CLIP_SECTIONS = ("intro", "verse", "chorus", "bridge",
                            "outro")


def _normalize_guess(text: str) -> str:
    """Lowercase, letters/digits/spaces only, collapsed."""
    return " ".join(
        re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def _phrase_in(phrase: str, text: str) -> bool:
    """Is ``phrase`` in ``text`` as whole words in sequence?"""
    p = _normalize_guess(phrase).split()
    t = _normalize_guess(text).split()
    if not p:
        return False
    return any(t[i:i + len(p)] == p for i in range(len(t) - len(p) + 1))


def _initials(name: str) -> str:
    """'Ed Sheeran' → 'E.S.'; featured artists collapse to the lead."""
    lead = (name or "").split(" ft.")[0].split(" feat.")[0]
    bits = [w for w in re.split(r"[\s\-]+", lead) if w]
    return ".".join(w[0].upper() for w in bits) + "." if bits else "?"


def _title_mask(title: str) -> str:
    """'Shape of You' → '_____ __ ___' (word lengths)."""
    return " ".join("_" * len(w) for w in
                    re.sub(r"[^A-Za-z ]+", "", title).split())


class GuessSongPartyBridge:
    """What the guessing game needs from a live listening party.

    ``live_tracks``: the party's current + queued tracks, each
    ``{"title", "artist"}``, or None when no party is live.
    ``record_scores``: fold the game's final scores into the party's
    own score ledger (its trivia scores — the recap already renders
    them), so the party's recap shows the guessing game.
    ``resolve_clip_audio``: fetch the audio file for one clip's
    song (``{"path", "title", "artist", "duration", "source"}``),
    or None when it cannot be fetched. A clip round still plays
    without it — the clip is described, never faked.
    """

    def live_tracks(self, chat_key: str) -> list[dict[str, Any]] | None:
        raise NotImplementedError

    def record_scores(self, chat_key: str,
                      scores: dict[str, int]) -> None:
        raise NotImplementedError

    def resolve_clip_audio(self, chat_key: str,
                           clip: dict[str, Any]) -> dict[str, Any] | None:
        return None


class DefaultGuessSongPartyBridge(GuessSongPartyBridge):
    """The party bridge over the community party store.

    ``context`` is the runtime context when the runtime installed
    the bridge (its party store lives under the runtime's
    community dir); None falls back to the store's own default
    location. Fail-soft throughout: no party, no crash.
    """

    def __init__(self, context: Any = None) -> None:
        self.context = context

    def _live_party(self, chat_key: str) -> tuple[Any, Any]:
        try:
            from ...community.parties import live_party
            return live_party(self.context, chat_key)
        except Exception:  # noqa: BLE001 - no party, no crash
            return None, None

    def live_tracks(self, chat_key: str) -> list[dict[str, Any]] | None:
        _mgr, party = self._live_party(chat_key)
        if party is None:
            return None
        tracks: list[dict[str, Any]] = []
        cur = getattr(party, "current_track", None) or {}
        if cur.get("title"):
            tracks.append({"title": str(cur.get("title")),
                           "artist": str(cur.get("artist") or "")})
        try:
            queue = party.queue_ranked()
        except Exception:  # noqa: BLE001
            queue = list(getattr(party, "queue", None) or [])
        for t in queue:
            if t.get("title"):
                tracks.append({"title": str(t.get("title")),
                               "artist": str(t.get("artist") or "")})
        return tracks or None

    def record_scores(self, chat_key: str,
                      scores: dict[str, int]) -> None:
        if not scores:
            return
        mgr, party = self._live_party(chat_key)
        if party is None or mgr is None:
            return
        try:
            for name, pts in scores.items():
                party.trivia_scores[name] = (
                    party.trivia_scores.get(name, 0) + int(pts))
            mgr.store.put(party)
        except Exception:  # noqa: BLE001 - the fold-in never sinks
            pass

    def resolve_clip_audio(self, chat_key: str,
                           clip: dict[str, Any]) -> dict[str, Any] | None:
        """Fetch the clip's song through the party's audio resolver
        — the same unified search + downloader the party itself
        plays through. No live party is needed: the resolver works
        from the title/artist alone. None when the track cannot be
        found or fetched (offline box, dead source) — the clip
        round then describes the slice instead of claiming audio."""
        try:
            from ...community.parties import default_party_audio_resolver
            title = str((clip or {}).get("title") or "").strip()
            artist = str((clip or {}).get("artist") or "").strip()
            if not title:
                return None
            resolve = default_party_audio_resolver(self.context)
            query = f"{title} {artist}".strip()
            return resolve(query)
        except Exception:  # noqa: BLE001 - no audio, no crash
            return None


#: The installed party bridge (the runtime installs one built from
#: its own context at engine build; tests install fakes). None = the
#: default bridge, resolved lazily.
_GUESS_SONG_PARTY_BRIDGE: GuessSongPartyBridge | None = None


def install_guesssong_party_bridge(
        bridge: GuessSongPartyBridge | None) -> None:
    """Install the party bridge the guessing game reads (runtime
    install at engine build; None restores the default)."""
    global _GUESS_SONG_PARTY_BRIDGE
    _GUESS_SONG_PARTY_BRIDGE = bridge


def guesssong_party_bridge() -> GuessSongPartyBridge:
    """The active bridge: installed, else the default."""
    return _GUESS_SONG_PARTY_BRIDGE or DefaultGuessSongPartyBridge()


def _make_clip(rng: random.Random, title: str, artist: str
               ) -> dict[str, Any]:
    """One standalone audio clip: a 15-second slice of a song,
    cut from one section. The slice is the round's song — the
    title stays masked, the clip is what the table identifies."""
    section = rng.choice(GUESS_SONG_CLIP_SECTIONS)
    start = rng.randrange(0, 150)
    return {"title": title, "artist": artist, "section": section,
            "start_s": start, "end_s": start + GUESS_SONG_CLIP_SECONDS,
            "duration_s": GUESS_SONG_CLIP_SECONDS}


class GuessSongGame(MultiGame):
    """Guess the song — the listening party's game layer.

    Each round plays (or describes) a song and the table guesses the
    title and/or the artist. A title is 100, an artist 40, both in
    one guess 150, plus a speed bonus (fastest guess earns most)
    and a streak bonus; hints cost a quarter of the round's points
    each. Two wrong guesses and you sit the round out. When a
    listening party is live in this chat the rounds come from the
    party's own queue — the song is playing right now, guess it —
    and the final scores fold into the party's recap. Otherwise the
    rounds come from the house song bank, with the title masked,
    the artist initialled, and the year and genre as clues.

    Two more modes share the bank and the bridge:

    * ``battle`` — the queued songs fight head-to-head: every seat
      votes A or B, most votes wins the battle and the winner
      advances through the bracket; a vote for the winner is 50
      points. The last song standing is the champion.
    * ``clip`` — each round plays a standalone 15-second audio
      clip of a bank song (no live party needed — the bridge
      resolves the audio by title/artist, or the clip is described
      when no audio can be fetched). Identify the clip.
    """
    name = "guesssong"
    description = "guess the song — title/artist, scored by speed"
    min_players = 1
    max_players = 8
    ai_seats = 1
    move_timeout = 120
    family = "party"
    difficulties = ("easy", "normal", "hard")
    variants = {
        "quick": "3 rounds, a fast table",
        "long": "10 rounds, the full set",
        "battle": "queued songs fight head-to-head — vote the winner",
        "clip": "standalone 15s audio clips, no party needed",
    }
    rules = (
        "Each round a song plays (or is described) and the table "
        "guesses. Type the title (100), the artist (40), or both in "
        "one guess (150) — plus a speed bonus for fast answers and "
        "+10 per streak. 'hint' reveals more (first letters, then a "
        "fact) but costs a quarter of the round's points each. Two "
        "wrong guesses and you sit the round out; 'pass' sits it out "
        "deliberately. 5 rounds (quick: 3, long: 10), most points "
        "wins. During a live listening party the songs come from the "
        "party's queue and the scores land in the party recap. "
        "'battle' mode votes the queued songs head-to-head (A vs B, "
        "most votes advances, 50 points a correct vote, last song "
        "standing is the champion). 'clip' mode plays a standalone "
        "15-second clip of a bank song per round — no party needed — "
        "and the table identifies the clip.")
    howto = ("guess the song — type the title or the artist, 'hint' "
             "for more clues, 'pass' to sit a round out. Fast "
             "guesses earn more! 'battle' votes songs head-to-head; "
             "'clip' plays a 15s clip to identify.")

    def new_state(self, rng: random.Random,
                  variant: str = "",
                  difficulty: str = "normal") -> dict[str, Any]:
        variant = (variant or "").strip().lower()
        if variant == "battle":
            rounds = GUESS_SONG_BATTLE_POOL
        elif variant == "clip":
            rounds = 5
        else:
            rounds = {"quick": 3, "long": 10}.get(variant, 5)
        pool = list(GUESS_SONG_BANK)
        rng.shuffle(pool)
        songs = [{"title": t, "artist": a, "year": y, "genre": g,
                  "hint": h, "source": "bank"}
                 for t, a, y, g, h in pool[:rounds]]
        mode = variant if variant in ("battle", "clip") else ""
        if mode == "clip":
            for song in songs:
                song["clip"] = _make_clip(rng, song["title"],
                                          song["artist"])
        return {
            "variant": variant if variant in ("quick", "long",
                                              "battle", "clip") else "",
            "difficulty": difficulty,
            "mode": mode,
            "rounds": rounds, "round": 0, "songs": songs,
            "scores": {}, "streaks": {}, "attempts": {},
            "passed": [], "out": [], "hints": {},
            "round_started": 0.0, "tier": 0,
            "done": False, "party_id": None, "party_live": False,
            # battle mode: the bracket queue + the live battle
            "bracket": [], "battle": None, "battle_no": 0,
            "battles_total": 0, "champion": None,
        }

    def load_shared(self, db: Any, room: Room) -> None:
        """A live listening party in this chat seeds the rounds
        from its own queue (current track first); the bank fills
        whatever the queue doesn't cover."""
        s = room.state
        try:
            tracks = guesssong_party_bridge().live_tracks(room.chat_key)
        except Exception:  # noqa: BLE001 - no party, bank rounds stand
            tracks = None
        if not tracks:
            return
        rounds = int(s.get("rounds") or 5)
        seen: set[str] = set()
        songs: list[dict[str, Any]] = []
        for t in tracks:
            title = str(t.get("title") or "").strip()
            if not title or _normalize_guess(title) in seen:
                continue
            seen.add(_normalize_guess(title))
            songs.append({"title": title,
                          "artist": str(t.get("artist") or ""),
                          "year": 0, "genre": "party queue",
                          "hint": "playing in the party right now",
                          "source": "party"})
            if len(songs) >= rounds:
                break
        if len(songs) < rounds:
            bank = [dict(song) for song in s.get("songs") or []]
            for song in bank:
                if _normalize_guess(song["title"]) in seen:
                    continue
                seen.add(_normalize_guess(song["title"]))
                songs.append(song)
                if len(songs) >= rounds:
                    break
        s["songs"] = songs[:rounds]
        s["party_live"] = True
        if s.get("mode") == "clip":
            # party-seeded songs carry no clip yet — cut one each
            # from the room stream, like the bank songs got.
            for song in s["songs"]:
                if "clip" not in song:
                    song["clip"] = _make_clip(
                        room.rng(), song.get("title") or "",
                        song.get("artist") or "")

    def setup(self, room: Room, mind: GameMind) -> str:
        s = room.state
        if s.get("mode") == "battle":
            return self._setup_battle(room)
        tag = (" — 🎧 live listening party: the songs are tonight's "
               "queue, playing right now"
               if s.get("party_live") else
               " — guess the title, the artist, or both")
        if s.get("mode") == "clip":
            tag = (" — ▶️ standalone clips: a 15-second slice per "
                   "round, no party needed")
        intro = (f"🎵 guess the song{tag} — "
                 f"{s.get('rounds')} rounds, title 100 · artist 40 · "
                 f"both 150, plus speed + streak. 'hint' costs a "
                 f"quarter of the round.")
        return intro + "\n" + self._present_round(room)

    # ── battle mode ──────────────────────────────────────────────
    def _setup_battle(self, room: Room) -> str:
        """Seed the elimination bracket from the queued songs and
        present the first head-to-head."""
        s = room.state
        songs = [dict(song) for song in (s.get("songs") or [])]
        if len(songs) < 2:  # pragma: no cover - the bank always deals 8
            songs = [{"title": t, "artist": a, "year": y, "genre": g,
                      "hint": h, "source": "bank"}
                     for t, a, y, g, h in list(GUESS_SONG_BANK)[:2]]
        s["bracket"] = songs
        s["battles_total"] = len(songs) - 1
        s["battle_no"] = 0
        tag = (" — 🎧 live party queue" if s.get("party_live")
               else " — from the house bank")
        intro = (f"⚔️ guess-the-song battle{tag} — {len(songs)} songs, "
                 f"{s['battles_total']} head-to-head battles. Every "
                 "seat votes A or B; most votes advances, a vote for "
                 "the winner is "
                 f"{GUESS_SONG_BATTLE_VOTE_POINTS} points. Last song "
                 "standing is the champion.")
        return intro + "\n" + self._present_battle(room)

    def _present_battle(self, room: Room) -> str:
        """Pop the next two contenders into the live battle."""
        s = room.state
        bracket = s.setdefault("bracket", [])
        a = bracket.pop(0)
        b = bracket.pop(0)
        s["battle"] = {"a": a, "b": b, "votes": {}, "passed": []}
        s["battle_no"] = int(s.get("battle_no") or 0) + 1
        total = int(s.get("battles_total") or 0)
        return (f"⚔️ battle {s['battle_no']}/{total}:\n"
                f"  A: **{a.get('title')}** — {a.get('artist')}\n"
                f"  B: **{b.get('title')}** — {b.get('artist')}\n"
                "vote 'A' or 'B' (or the title) — 'pass' abstains.")

    def _on_move_battle(self, room: Room, player: Player,
                        text: str) -> list[str]:
        """One vote in the live battle (re-votes move it)."""
        s = room.state
        battle = s.get("battle") or {}
        t = " ".join((text or "").strip().lower().split())
        if t in ("pass", "skip"):
            passed = battle.setdefault("passed", [])
            if player.key not in passed:
                passed.append(player.key)
            (battle.setdefault("votes", {})).pop(player.key, None)
            out = [f"{player.name} abstains from this battle."]
            return out + self._check_battle_end(room)
        if t.startswith("vote "):
            t = t[5:].strip()
        choice = None
        if t in ("a", "1"):
            choice = "a"
        elif t in ("b", "2"):
            choice = "b"
        else:
            for side in ("a", "b"):
                song = battle.get(side) or {}
                if _phrase_in(str(song.get("title") or ""), t) \
                        or _normalize_guess(
                            str(song.get("title") or "")) \
                        == _normalize_guess(t):
                    choice = side
                    break
        if choice is None:
            a = (battle.get("a") or {}).get("title") or "A"
            b = (battle.get("b") or {}).get("title") or "B"
            return [f"vote 'A' ({a}) or 'B' ({b}) — or 'pass' to "
                    "abstain."]
        battle.setdefault("votes", {})[player.key] = choice
        out = [f"🗳️ {player.name} votes {choice.upper()}."]
        return out + self._check_battle_end(room)

    def _check_battle_end(self, room: Room) -> list[str]:
        """Every seated player has voted or abstained: resolve."""
        s = room.state
        battle = s.get("battle") or {}
        votes = battle.get("votes") or {}
        passed = set(battle.get("passed") or [])
        if any(p.key not in votes and p.key not in passed
               for p in room.players):
            return []
        return self._resolve_battle(room)

    def _resolve_battle(self, room: Room) -> list[str]:
        """Most votes wins the battle and advances; voters for the
        winner score. A tie goes to the earlier-queued song."""
        s = room.state
        battle = s.get("battle") or {}
        votes = battle.get("votes") or {}
        a_votes = sum(1 for v in votes.values() if v == "a")
        b_votes = sum(1 for v in votes.values() if v == "b")
        if a_votes == b_votes:
            winner_side, tie_note = "a", \
                " — tied, the earlier-queued song advances"
        else:
            winner_side = "a" if a_votes > b_votes else "b"
            tie_note = ""
        winner = battle[winner_side]
        loser = battle["b" if winner_side == "a" else "a"]
        scores = s.setdefault("scores", {})
        scorers: list[str] = []
        for key, v in votes.items():
            if v == winner_side:
                scores[key] = int(scores.get(key, 0)) \
                    + GUESS_SONG_BATTLE_VOTE_POINTS
                p = room.player(key)
                scorers.append(p.name if p is not None else key)
        out = [f"⚔️ **{winner.get('title')}** beats "
               f"**{loser.get('title')}** {a_votes}–{b_votes}{tie_note}."]
        if scorers:
            out.append(f"  +{GUESS_SONG_BATTLE_VOTE_POINTS} each: "
                       f"{', '.join(scorers)}.")
        bracket = s.setdefault("bracket", [])
        bracket.append(winner)
        if len(bracket) == 1:
            s["champion"] = winner
            s["done"] = True
            board = ", ".join(
                f"{p.name} {int((s.get('scores') or {}).get(p.key, 0))}"
                for p in room.players)
            out.append(f"🏆 champion: **{winner.get('title')}** — "
                       f"{winner.get('artist')}. Final votes — {board}")
            self._fold_into_party(room)
            return out
        return out + [self._present_battle(room)]

    # ── rounds ─────────────────────────────────────────────────────
    def _current_song(self, room: Room) -> dict[str, Any]:
        songs = room.state.get("songs") or []
        idx = int(room.state.get("round") or 0)
        if 0 <= idx < len(songs):
            return songs[idx]
        return {"title": "", "artist": "", "year": 0, "genre": "",
                "hint": "", "source": "bank"}

    def _clue_text(self, room: Room) -> str:
        s = room.state
        song = self._current_song(room)
        tier = int(s.get("tier") or 0)
        title = song.get("title") or ""
        artist = song.get("artist") or ""
        if song.get("source") == "party":
            base = ("🎧 now playing in the party — guess it! "
                    f"({len(title.split())} words"
                    + (f", artist: {_initials(artist)}"
                       if artist else "") + ")")
        else:
            base = (f"🎵 {_title_mask(title)} · artist: "
                    f"{_initials(artist)} · {song.get('year')} · "
                    f"{song.get('genre')}")
        if tier >= 1:
            firsts = " ".join(
                w[0].upper() for w in
                re.sub(r"[^A-Za-z ]+", "", title).split())
            base += f"\n   first letters: {firsts}"
        if tier >= 2:
            base += f"\n   fact: {song.get('hint')}"
        return base

    def _resolve_clip_audio(self, room: Room,
                            song: dict[str, Any]) -> None:
        """Resolve this round's clip audio through the bridge (once
        per song — the result, hit or miss, rides the song dict so
        a re-presentation never re-fetches)."""
        if "clip_audio" in song:
            return
        clip = song.get("clip") or {}
        audio: dict[str, Any] | None = None
        try:
            resolve = getattr(guesssong_party_bridge(),
                              "resolve_clip_audio", None)
            if callable(resolve):
                audio = resolve(room.chat_key, dict(clip))
        except Exception:  # noqa: BLE001 - no audio, no crash
            audio = None
        song["clip_audio"] = audio

    def _clip_line(self, room: Room) -> str:
        """The clip line for the current round: what slice plays,
        and whether its audio resolved (honestly named)."""
        song = self._current_song(room)
        clip = song.get("clip") or {}
        self._resolve_clip_audio(room, song)
        audio = song.get("clip_audio")
        start = int(clip.get("start_s") or 0)
        end = int(clip.get("end_s") or start + GUESS_SONG_CLIP_SECONDS)
        stamp = f"{start // 60}:{start % 60:02d}–{end // 60}:{end % 60:02d}"
        section = str(clip.get("section") or "clip")
        if isinstance(audio, dict) and audio.get("path"):
            return (f"▶️ clip playing: {section} {stamp} "
                    f"({int(clip.get('duration_s') or 0)}s) — audio: "
                    f"{audio.get('path')} "
                    f"({audio.get('source') or 'fetched'})")
        return (f"▶️ clip: {section} {stamp} "
                f"({int(clip.get('duration_s') or 0)}s) — audio not "
                "fetched on this table, the clip is described below, "
                "not faked.")

    def _present_round(self, room: Room) -> str:
        s = room.state
        s["round_started"] = time.time()
        s["tier"] = 0
        s["attempts"] = {}
        s["passed"] = []
        s["out"] = []
        s["hints"] = {}
        n = int(s.get("round") or 0) + 1
        total = int(s.get("rounds") or 5)
        if s.get("mode") == "clip":
            return (f"round {n}/{total}:\n{self._clip_line(room)}\n"
                    f"{self._clue_text(room)}")
        return f"round {n}/{total}:\n{self._clue_text(room)}"

    def _active_players(self, room: Room) -> list[Player]:
        s = room.state
        passed = set(s.get("passed") or [])
        out = set(s.get("out") or [])
        return [p for p in room.players
                if p.key not in passed and p.key not in out]

    def _check_round_end(self, room: Room) -> list[str]:
        """Nobody left to guess: reveal and move on."""
        if self._active_players(room):
            return []
        return self._end_round(room, None)

    def _end_round(self, room: Room,
                   scorer: Player | None) -> list[str]:
        s = room.state
        song = self._current_song(room)
        out = [f"🎵 it was **{song.get('title')}**"
               + (f" — {song.get('artist')}" if song.get("artist")
                  else "") + "."]
        s["round"] = int(s.get("round") or 0) + 1
        if int(s.get("round") or 0) >= int(s.get("rounds") or 5):
            s["done"] = True
            humans = [p for p in room.players if not p.is_ai]
            if len(humans) == 2:
                a, b = humans
                s["rivalry"] = {"a": a.key, "b": b.key,
                                "a_name": a.name, "b_name": b.name}
            s["ladder"] = True
            board = ", ".join(
                f"{p.name} {int((s.get('scores') or {}).get(p.key, 0))}"
                for p in room.players)
            out.append(f"🏁 final scores — {board}")
            self._fold_into_party(room)
            return out
        return out + [self._present_round(room)]

    def _fold_into_party(self, room: Room) -> None:
        """Best-effort: the game's final scores land in the live
        party's ledger so its recap shows the guessing game."""
        if not room.state.get("party_live"):
            return
        try:
            scores = {p.name: int((room.state.get("scores") or {}).get(
                p.key, 0)) for p in room.players
                if not p.is_ai
                and int((room.state.get("scores") or {}).get(p.key, 0)) > 0}
            guesssong_party_bridge().record_scores(room.chat_key, scores)
        except Exception:  # noqa: BLE001 - the fold-in never sinks
            pass

    # ── scoring ────────────────────────────────────────────────────
    def _score_guess(self, room: Room, player: Player,
                     title_hit: bool, artist_hit: bool) -> int:
        """Points for a correct guess: base + speed, hint-discounted,
        plus the streak bonus (uncapped)."""
        s = room.state
        if title_hit and artist_hit:
            base = GUESS_SONG_BOTH_POINTS
        elif title_hit:
            base = GUESS_SONG_TITLE_POINTS
        else:
            base = GUESS_SONG_ARTIST_POINTS
        elapsed = max(0.0, time.time()
                      - float(s.get("round_started") or time.time()))
        speed = int(GUESS_SONG_SPEED_MAX
                    * max(0.0, 1.0 - elapsed / GUESS_SONG_SPEED_WINDOW_S))
        hints = int((s.get("hints") or {}).get(player.key, 0))
        points = int((base + speed) * (GUESS_SONG_HINT_FACTOR ** hints))
        streaks = s.setdefault("streaks", {})
        streak = int(streaks.get(player.key, 0)) + 1
        streaks[player.key] = streak
        points += GUESS_SONG_STREAK_PER * (streak - 1)
        scores = s.setdefault("scores", {})
        scores[player.key] = int(scores.get(player.key, 0)) + points
        return points

    def _evaluate_guess(self, room: Room, text: str
                        ) -> tuple[bool, bool]:
        """(title hit, artist hit) for this guess text."""
        song = self._current_song(room)
        title = song.get("title") or ""
        artist = song.get("artist") or ""
        title_hit = bool(title) and _phrase_in(title, text)
        artist_hit = False
        if artist:
            lead = artist.split(" ft.")[0].split(" feat.")[0]
            artist_hit = _phrase_in(lead, text)
        return title_hit, artist_hit

    # ── moves ──────────────────────────────────────────────────────
    def on_move(self, room: Room, player: Player, text: str,
                mind: GameMind) -> list[str]:
        s = room.state
        if s.get("mode") == "battle":
            return self._on_move_battle(room, player, text)
        t = (text or "").strip().lower()
        if t in ("hint", "clue"):
            tier = int(s.get("tier") or 0)
            if tier >= 2:
                return ["no more hints — the fact is already out. "
                        "Guess the title or the artist."]
            s["tier"] = tier + 1
            hints = s.setdefault("hints", {})
            hints[player.key] = int(hints.get(player.key, 0)) + 1
            return [self._clue_text(room) + "\n(hint used — this "
                    "round is worth a quarter less for you.)"]
        if t in ("pass", "skip"):
            passed = s.setdefault("passed", [])
            if player.key not in passed:
                passed.append(player.key)
            streaks = s.setdefault("streaks", {})
            streaks[player.key] = 0
            out = [f"{player.name} sits this round out."]
            out.extend(self._check_round_end(room))
            return out
        title_hit, artist_hit = self._evaluate_guess(room, t)
        if not title_hit and not artist_hit:
            attempts = s.setdefault("attempts", {})
            attempts[player.key] = int(attempts.get(player.key, 0)) + 1
            streaks = s.setdefault("streaks", {})
            streaks[player.key] = 0
            if attempts[player.key] >= GUESS_SONG_MAX_WRONG:
                out_list = s.setdefault("out", [])
                if player.key not in out_list:
                    out_list.append(player.key)
                out = [f"❌ not it, {player.name} — two misses, "
                       "you sit this round out."]
            else:
                out = [f"❌ not it, {player.name} — one more miss "
                       "and you sit this round out."]
            out.extend(self._check_round_end(room))
            return out
        points = self._score_guess(room, player, title_hit, artist_hit)
        what = ("title + artist" if title_hit and artist_hit else
                "title" if title_hit else "artist")
        streak = int((s.get("streaks") or {}).get(player.key, 0))
        streak_note = (f" 🔥 {streak} streak" if streak >= 2 else "")
        out = [f"✅ {player.name} got the {what} — +{points} "
               f"pts{streak_note}."]
        out.extend(self._end_round(room, player))
        return out

    def ai_turn(self, room: Room, mind: GameMind) -> list[str]:
        me = room.current
        if me is None:
            return []
        s = room.state
        if s.get("mode") == "battle":
            battle = s.get("battle") or {}
            if me.key in (battle.get("votes") or {}) or \
                    me.key in (battle.get("passed") or []):
                return [f"{me.name} already voted this battle."]
            choice = room.rng().choice(["a", "b"])
            battle.setdefault("votes", {})[me.key] = choice
            out = [f"🗳️ {me.name} votes {choice.upper()}."]
            return out + self._check_battle_end(room)
        if me.key in (s.get("passed") or []) or \
                me.key in (s.get("out") or []):
            return [f"{me.name} sits this round out."]
        rng = room.rng()
        diff = (room.state.get("difficulty") or "normal")
        know = {"easy": 0.25, "normal": 0.45, "hard": 0.65}.get(
            str(diff).strip().lower(), 0.45)
        if rng.random() < know:
            song = self._current_song(room)
            both = rng.random() < 0.5
            guess = song.get("title") or ""
            if both and song.get("artist"):
                guess += " " + song["artist"].split(" ft.")[0]
            title_hit, artist_hit = self._evaluate_guess(room, guess)
            points = self._score_guess(room, me, title_hit, artist_hit)
            out = [f"✅ {me.name} got it — +{points} pts."]
            out.extend(self._end_round(room, me))
            return out
        # a wrong guess: some other bank title, never the answer.
        pool = [t for t, _a, _y, _g, _h in GUESS_SONG_BANK
                if _normalize_guess(t) != _normalize_guess(
                    self._current_song(room).get("title") or "")]
        wrong = rng.choice(pool) if pool else "nothing"
        attempts = s.setdefault("attempts", {})
        attempts[me.key] = int(attempts.get(me.key, 0)) + 1
        streaks = s.setdefault("streaks", {})
        streaks[me.key] = 0
        if attempts[me.key] >= GUESS_SONG_MAX_WRONG:
            out_list = s.setdefault("out", [])
            if me.key not in out_list:
                out_list.append(me.key)
            out = [f"❌ {me.name} guessed “{wrong}” — two misses, "
                   "out for the round."]
        else:
            out = [f"❌ {me.name} guessed “{wrong}” — not it."]
        out.extend(self._check_round_end(room))
        return out

    # ── outcome ────────────────────────────────────────────────────
    def is_over(self, room: Room) -> bool:
        return bool(room.state.get("done"))

    def winner(self, room: Room) -> Player | str | None:
        scores = room.state.get("scores") or {}
        if not scores:
            return "draw"
        best = max(int(v) for v in scores.values())
        if best <= 0:
            return "draw"
        leaders = [k for k, v in scores.items() if int(v) == best]
        if len(leaders) != 1:
            return "draw"
        w = room.player(leaders[0])
        return w if w is not None else "draw"

    def score(self, room: Room, player: Player) -> int:
        return int((room.state.get("scores") or {}).get(player.key, 0))

    def final_message(self, room: Room, mind: GameMind) -> str:
        if (room.state or {}).get("mode") == "battle":
            champ = (room.state or {}).get("champion") or {}
            w = self.winner(room)
            if isinstance(w, Player):
                return (f"🏁 {w.name} tops the battle votes with "
                        f"{self.score(room, w)} points — champion song: "
                        f"**{champ.get('title')}**"
                        + (f" — {champ.get('artist')}"
                           if champ.get("artist") else "") + "!")
            return (f"battle over — champion song: "
                    f"**{champ.get('title')}**.")
        w = self.winner(room)
        if isinstance(w, Player):
            return (f"🏁 {w.name} wins guess-the-song with "
                    f"{self.score(room, w)} points!")
        return "guess-the-song over — it's a draw."

    def describe_options(self, room: Room) -> list[str]:
        if (room.state or {}).get("mode") == "battle":
            return ["vote A", "vote B", "pass"]
        return ["hint", "pass"]

    def describe_state(self, room: Room) -> str:
        s = room.state
        if s.get("mode") == "battle":
            battle = s.get("battle") or {}
            board = ", ".join(
                f"{p.name} {int((s.get('scores') or {}).get(p.key, 0))}"
                for p in room.players)
            a = (battle.get("a") or {}).get("title") or "?"
            b = (battle.get("b") or {}).get("title") or "?"
            voted = len(battle.get("votes") or {})
            total = int(s.get("battles_total") or 0)
            return (f"⚔️ battle {int(s.get('battle_no') or 0)}/{total} "
                    f"· A: {a} vs B: {b} · {voted}/{len(room.players)} "
                    f"voted · votes — {board}")
        n = int(s.get("round") or 0) + 1
        total = int(s.get("rounds") or 5)
        board = ", ".join(
            f"{p.name} {int((s.get('scores') or {}).get(p.key, 0))}"
            for p in room.players)
        return (f"🎵 round {n}/{total} · scores — {board}\n"
                f"{self._clue_text(room)}")


EASY_GAMES: tuple[MultiGame, ...] = (
    WordChainGame(), HangmanGame(), NumberGuessGame(), TwoTruthsGame(),
    WyrrGame(), SpyGame(), AuctionGame(), TriviaRoyaleGame(),
    TwentyQuestionsGame(), RpsGame(), DigitMemoryGame(),
    PartyGame(), PredictGame(), GuessSongGame(),
)
