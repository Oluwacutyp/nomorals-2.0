"""Devon floor organ, composed. Benchmark credit: docs/ARENA_BENCHMARK_CREDIT.md.

Owner law (2026-12-26): beating the benchmark in every way is a
floor, not a ceiling.  Audit against the live benchmark Season 3
surface found Devon already strong in simulated markets,
combat contracts, bunker/Personal Vault, land, rent and support
tickets — but missing the composed benchmark shape:

* live real-world exchange (crypto/forex/stocks) synced to
  global markets, NGN conversion, spot + leveraged long/short
  to 5x (Devon markets were seeded simulation, no live feed,
  no NGN, no leverage/shorts);
* nuke -> 50% wallet loss -> ICU lock, 80% insurance
  reimbursement, bunker shelter, launcher bounty + burn
  accounting (bunker existed, the blast economy did not);
* shop with live inflation surge + native quick-buy menus
  (WhatsApp list / Telegram inline / numbered text from one
  model);
* state-aware support: the reply carries the player's real
  wallet/Personal Vault/land/insurance/ICU state, wipe/reset
  requests answered from that state, never canned;
* land by country (``buyland monaco all``), rent estates,
  rob/shoot with vest/drone/bodyguard defence, mine/fish
  tools, wallet/Personal Vault — one ledger, one state file.
  The old Ìpamọ Safe was a duplicate locked balance beside
  the bank: legacy safe money lazy-folds into the bank
  Personal Vault exactly once on first touch, .safe is an
  alias for the vault, and the vault carries the safe's
  hostile protection (only disclosed safecrackers crack it).

Money is integer coins in this organ's ledger, persisted per
tenant beside arena state (``floor.json``).  Prices come from
an injectable live feed; the default feed reads CoinGecko
(crypto) + Frankfurter (FX/NGN) over HTTPS with a short cache.
A dead feed is a named refusal — prices are never invented.
Every mutation is op_id idempotent.  NL and dot-commands both
reach the same dispatch (``parse_floor_text``).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

__all__ = ["Floor", "parse_floor_text", "FLOOR_COMMANDS",
           "FLOOR_ALIASES", "WAVE6_COMMANDS", "WAVE7_COMMANDS",
           "WAVE10_COMMANDS", "WAVE12_COMMANDS",
           "SHOP", "COUNTRIES", "ASSETS", "UNITS", "ARSENAL",
           "STRUCTURES", "DISTRICTS", "CATALOG_COUNTS",
           "catalog_rows", "catalog_census", "dynamic_help",
           "SAFE_LABEL", "PURSE_LABEL", "SAFE_PROTECTION",
           "VAULT_LABEL", "VAULT_PROTECTION"]

ASSETS: dict[str, dict[str, Any]] = {
    "BTC": {"name": "Bitcoin", "market": "crypto", "icon": "₿"},
    "ETH": {"name": "Ethereum", "market": "crypto", "icon": "💠"},
    "SOL": {"name": "Solana", "market": "crypto", "icon": "☀️"},
    "BNB": {"name": "BNB", "market": "crypto", "icon": "🟡"},
    "DOGE": {"name": "Dogecoin", "market": "crypto", "icon": "🐕"},
    "EURUSD": {"name": "Euro / Dollar", "market": "forex",
               "icon": "💶"},
    "GBPUSD": {"name": "Pound / Dollar", "market": "forex",
               "icon": "💷"},
    "USDJPY": {"name": "Dollar / Yen", "market": "forex",
               "icon": "💴"},
    "AAPL": {"name": "Apple", "market": "stocks", "icon": "🍎"},
    "TSLA": {"name": "Tesla", "market": "stocks", "icon": "🚗"},
    "NVDA": {"name": "Nvidia", "market": "stocks", "icon": "🟩"},
    "SPX": {"name": "S&P 500", "market": "stocks", "icon": "📊"},
    "MSFT": {"name": "Microsoft", "market": "stocks", "icon": "🪟"},
    "AMZN": {"name": "Amazon", "market": "stocks", "icon": "📦"},
    "NGX": {"name": "NGX All-Share Index", "market": "ngx",
            "icon": "🇳🇬", "ngn_priced": True},
    "MTNN": {"name": "MTN Nigeria", "market": "ngx", "icon": "📱",
             "ngn_priced": True},
    "GTCO": {"name": "GTCO", "market": "ngx", "icon": "🏦",
             "ngn_priced": True},
    "ZENITH": {"name": "Zenith Bank", "market": "ngx", "icon": "🏦",
               "ngn_priced": True},
    "DANGCEM": {"name": "Dangote Cement", "market": "ngx",
                "icon": "🏭", "ngn_priced": True},
}
_ALIASES = {"bitcoin": "BTC", "ethereum": "ETH", "ether": "ETH",
            "solana": "SOL", "dogecoin": "DOGE", "apple": "AAPL",
            "tesla": "TSLA", "nvidia": "NVDA", "microsoft": "MSFT",
            "amazon": "AMZN", "mtn": "MTNN", "zenith": "ZENITH",
            "dangote": "DANGCEM"}

#: Devon names: pocket money vs the bank Personal Vault.
#: The Ìpamọ Safe duplicate folded into the vault; SAFE_* stay
#: as compat aliases for the one vault balance.
VAULT_LABEL = "Personal Vault"
SAFE_LABEL = VAULT_LABEL
PURSE_LABEL = "Àpò Purse"
#: Honest protection line.  Vault money carries the old
#: safe's hostile protection: ordinary rob, clash loot, hack
#: and inflation surges cannot touch it; hired safecrackers
#: (rob vault / clash) are the disclosed military
#: counterplay — never claim absolute immunity.  Your own
#: withdraw/spend and an FBI bust after your own bank heist
#: still draw the vault, named in those receipts.
VAULT_PROTECTION = (
    "Ordinary rob, clash loot, hack and inflation surges "
    "cannot touch Personal Vault money. Counterplay, "
    "disclosed: hired safecrackers can attempt a vault "
    "crack (rob vault / clash) — that, your own "
    "withdraw/spend, or FBI bust forfeiture after your own "
    "bank heist, is the only way in.")
SAFE_PROTECTION = VAULT_PROTECTION

# base prices in coins; inflation surge multiplies live
SHOP: dict[str, dict[str, Any]] = {
    "gun": {"name": "Heist Pistol", "icon": "🔫", "price": 15000,
            "blurb": "3 ammo. Required to rob/shoot."},
    "vest": {"name": "Bulletproof Vest", "icon": "🛡️",
             "price": 12000,
             "blurb": "Blocks 10 hits / 3 days."},
    "drone": {"name": "Guard Drone / Taser", "icon": "🚨",
              "price": 20000,
              "blurb": "Counter-shocks robber, jails them."},
    "bodyguard": {"name": "Mercenary Bodyguard", "icon": "🕴️",
                  "price": 85000,
                  "blurb": "Absorbs 5 hits / 5 days."},
    "nuke": {"name": "Tactical Nuclear Warhead", "icon": "☢️",
             "price": 1_000_000_000,
             "blurb": "Group blast: unsheltered lose 50% + ICU."},
    "bunker": {"name": "Subterranean Fallout Shelter",
               "icon": "🛡️", "price": 250_000_000,
               "blurb": "3 blasts. Enter to survive."},
    "insurance": {"name": "Vault Fallout Insurance", "icon": "📑",
                  "price": 35000,
                  "blurb": "80% nuke reimbursement, 3 claims."},
    "penthouse": {"name": "Syndicate Penthouse", "icon": "🏙️",
                  "price": 450000, "rent_day": 18000,
                  "blurb": "+₦18,000/day rent."},
    "mansion": {"name": "Beverly Hills Mansion", "icon": "🏰",
                "price": 1_200_000, "rent_day": 48000,
                "blurb": "+₦48,000/day rent."},
    "rod": {"name": "Fishing Rod", "icon": "🎣", "price": 1500,
            "blurb": "Unlock .fish."},
    "pickaxe": {"name": "Mining Pickaxe", "icon": "⛏️",
                "price": 2000, "blurb": "Unlock .mine."},
}

COUNTRIES: dict[str, dict[str, Any]] = {
    "nigeria": {"name": "Nigeria", "plot": 50000},
    "ghana": {"name": "Ghana", "plot": 60000},
    "southafrica": {"name": "South Africa", "plot": 90000},
    "kenya": {"name": "Kenya", "plot": 70000},
    "egypt": {"name": "Egypt", "plot": 80000},
    "morocco": {"name": "Morocco", "plot": 85000},
    "uae": {"name": "UAE", "plot": 400000},
    "monaco": {"name": "Monaco", "plot": 500000},
    "usa": {"name": "USA", "plot": 350000},
    "uk": {"name": "United Kingdom", "plot": 320000},
    "canada": {"name": "Canada", "plot": 300000},
    "japan": {"name": "Japan", "plot": 380000},
    "benin": {"name": "Benin", "plot": 45000},
    "togo": {"name": "Togo", "plot": 45000},
    "gambia": {"name": "Gambia", "plot": 55000},
    "rwanda": {"name": "Rwanda", "plot": 65000},
}

DISTRICTS: dict[str, tuple[str, ...]] = {
    "nigeria": ("VI", "IK", "LE", "AB", "PH"),
    "ghana": ("AC", "KU", "TA"), "southafrica": ("CT", "JB", "DB"),
    "kenya": ("NB", "MB", "KS"), "egypt": ("CA", "AL", "GZ"),
    "morocco": ("CB", "RB", "MA"), "uae": ("DX", "AD", "SH"),
    "monaco": ("MC", "MV", "FN"), "usa": ("NY", "LA", "TX"),
    "uk": ("LD", "MN", "ED"), "canada": ("TO", "VN", "MT"),
    "japan": ("TK", "OS", "KY"),
    "benin": ("CO",), "togo": ("LO",), "gambia": ("BA",),
    "rwanda": ("KI",),
}
# Structures: cost coins, rent multiplier on the plot's base
# daily rent (2% of plot price/day). Bungalow matches the
# Septorch screenshot (161k, 1.5x); the rest scale Devon-side.
STRUCTURES: dict[str, dict[str, Any]] = {
    "kiosk": {"name": "Market Kiosk", "icon": "🏪",
              "price": 40000, "mult": 1.2},
    "bungalow": {"name": "Cozy Bungalow", "icon": "🏠",
                 "price": 161000, "mult": 1.5},
    "duplex": {"name": "Luxury Duplex", "icon": "🏡",
               "price": 350000, "mult": 2.2},
    "apartment": {"name": "Apartment Block", "icon": "🏢",
                  "price": 900000, "mult": 3.5},
    "gemmine": {"name": "Gem Mining Company", "icon": "💎",
                "price": 2_000_000, "mult": 5.0},
}
_STRUCT_ALIASES = {"gem": "gemmine", "mine-company": "gemmine",
                   "mining": "gemmine", "house": "bungalow"}
_CITIZEN_TAX = 0.10        # of gross rent -> council pool
_PROPERTY_TAX = 0.075      # of gross rent, accrued liability
_TAX_GRACE_DAYS = 7        # then 2%/day penalty, cap 50%
_MONOPOLY_SET = 3          # plots in one district
_MONOPOLY_MULT = 1.8

FLOOR_COMMANDS = (
    "crypto", "forex", "stocks", "buycrypto", "sellcrypto",
    "trade", "portfolio", "shop", "buy", "buyland", "land",
    "rent", "nuke", "bunker", "heal", "treatment", "discharge",
    "support", "tickets", "wallet", "deposit", "withdraw",
    "safe", "rob", "shoot", "fish", "mine", "grant",
    "military", "hire", "armoury", "clash", "bankheist",
    "bail", "lockdown", "patrol", "ngx", "build",
    "paytax", "lands",
    "help", "menu", "register", "daily", "weekly", "claim",
    "checkin", "quest", "work", "jobs", "apply", "loan",
    "repay", "crash", "rain", "grab", "odds", "matchbet",
    "family", "marry", "acceptmarry", "date", "adopt",
    "divorce", "states", "gov", "passport", "visa", "fly",
    "vote", "council", "warden", "nightshield",
    "activeworks", "postwork", "dowork", "cancelwork",
    "hangar", "buyjet", "buyyacht", "buyisland", "crate",
    "opencrate", "lore", "map", "shards",
)

# ── wave6 census closure ─────────────────────────────────────
# Games/utilities/admin/media/owner verbs from the full Septorch
# menu.  Their 💎 premium / 🏢 business gates are NOT copied:
# Devon serves every verb ungated.  External-source verbs use
# injectable seams (feed_fn/score_fn) and refuse by name when
# the source is dead — never a fake file/score/definition.
WAVE6_COMMANDS = (
    # original wave6 ranked
    "notes", "antibadword", "addbadword", "delbadword",
    "listbannedwords", "threads", "docai", "emojimix", "logo",
    "define", "country", "movieinfo", "asawo", "club", "beg",
    "clanshield", "clanheat", "rr", "scamraid", "rumour",
    "lowkey",
    # games missing
    "bank", "cars", "cashout", "cf", "cityheist", "dare",
    "devjoke", "dice", "eightball", "exit", "flip",
    "forcesurrender", "gameshop", "guess", "hack", "hospital",
    "img", "insurance", "jail", "leaderboard", "livescore",
    "loveserver", "mathgame", "move", "nextmatch", "pardon",
    "quoteofday", "rank", "roll", "roseday", "run", "scamhunt",
    "secrets", "sell", "shayari", "ship", "spray", "surrender",
    "tictactoe", "topgamers", "transfer", "truth", "tweet",
    "urban", "settlematch",
    # reactions / fun (composed: bond + xp, target-aware)
    "hug", "kiss", "slap", "bite", "pat", "poke", "cuddle",
    "dance", "wave", "wink", "blush", "cry", "happy", "sleep",
    "smile", "smug", "stare", "tickle", "punch", "smack",
    "compliment", "flirt", "glance", "goodnight", "insult",
    "roast", "simp", "stupid", "cheers", "bonk", "bully",
    "cringe", "facepalm", "feed", "handhold", "highfive",
    "kill", "lick", "nom", "pout", "yeet", "awoo", "baka",
    "wasted", "animechar",
    # utilities
    "youtubemedia", "acertijo", "addcash", "givecash", "adv",
    "alive", "animuquote", "answer", "antidisrespect",
    "antigames", "blur", "boooooooot", "bountydrop",
    "claimbounty", "buyvip", "cap", "claimjackpot",
    "megajackpot", "clean", "coffee", "confirm", "cancel",
    "dailycap", "del", "delvoice", "forbeslist", "globallb",
    "groupstatus", "invitebonus", "iplookup", "kingmaker",
    "kingmakers", "livematch", "mathfact", "sciencefact",
    "pelicula", "ref", "remove", "respectwatch", "reward",
    "rvo", "savestatus", "score", "scores", "speed",
    "stackoverflow", "stsexclude", "stsinclude", "switchfake",
    "tier", "vo", "waste",
    # owner / system / admin / ai / media
    "fakemode", "myschedules", "schedule", "unschedule",
    "setchannel", "sniff", "stealthsend", "targetregion",
    "torchvoice", "sora", "purge4h", "tagnotadmin", "warnings",
    "devonai", "play", "leave", "season",
)
#: Septorch verb -> Devon floor primary (alias surface; where a
#: stronger Devon organ already owns the verb elsewhere, the
#: floor primary is the composed in-economy version and the
#: bare verb still reaches the stronger organ first live).
FLOOR_ALIASES = {
    "acert": "acertijo", "s3bank": "bank",
    "dictionary": "define", "movie": "movieinfo",
    "8ball": "eightball", "coinflip": "cf",
    "roulette": "rr", "megumin": "animechar",
    "shinobu": "animechar", "loli": "animechar",
    "neko": "animechar", "waifu": "animechar",
    "character": "animechar", "kingmakerlist": "kingmakers",
    "vo2": "vo", "rvo2": "rvo", "viewonce": "vo",
    "viewonce2": "vo", "qvideo": "vo", "q": "quoteofday",
    "video2": "youtubemedia", "_youtubemedia": "youtubemedia",
    "simage": "img", "sticker": "img", "arena": "logo",
    "textmaker": "logo", "pay": "transfer",
    "septorch": "devonai", "septorchai": "devonai",
    "astra": "devonai",
    "p": "pat", "sham": "scamhunt", "scam": "scamhunt",
    "games": "help", "fun": "help", "world": "map",
    "inventory": "wallet", "paytax2": "paytax",
    "forge": "modmake", "fines": "taxes",
    "sellland": "sellplot", "transferplot": "giftplot",
    "buypass": "buypassport", "president": "pres",
    "election": "pres", "elections": "pres",
    "governor": "gov", "governors": "gov",
    "recall": "impeach", "vault": "safe",
}
LOGO_STYLES = ("blackpink", "devil", "fire", "glitch", "hacker",
               "ice", "impressive", "leaves", "light", "matrix",
               "metallic", "neon", "purple", "sand", "snow",
               "textmaker", "thunder", "arena")
_LOGO_DECOR = {
    "neon": "✨💜 {} 💜✨", "fire": "🔥🔥 {} 🔥🔥",
    "ice": "❄️🧊 {} 🧊❄️", "matrix": "🟩⬛ {} ⬛🟩",
    "hacker": "💻⌨️ {} ⌨️💻", "devil": "😈🔥 {} 🔥😈",
    "blackpink": "🖤💗 {} 💗🖤", "glitch": "▓▒░ {} ░▒▓",
    "gold": "👑✨ {} ✨👑", "thunder": "⚡🌩️ {} 🌩️⚡",
    "snow": "☃️❄️ {} ❄️☃️", "sand": "🏜️⏳ {} ⏳🏜️",
    "leaves": "🍃🌿 {} 🌿🍃", "purple": "💜🔮 {} 🔮💜",
    "metallic": "⚙️🔩 {} 🔩⚙️", "light": "💡🌟 {} 🌟💡",
    "impressive": "🏆🌟 {} 🌟🏆", "textmaker": "✒️📝 {} 📝✒️",
    "arena": "🏟️⚔️ {} ⚔️🏟️",
}
REACTIONS = {
    "hug": ("🤗", "hugs"), "kiss": ("😘", "kisses"),
    "slap": ("👋", "slaps"), "bite": ("🦷", "bites"),
    "pat": ("🫳", "pats"), "poke": ("👉", "pokes"),
    "cuddle": ("🥰", "cuddles"), "dance": ("💃", "dances with"),
    "wave": ("👋", "waves at"), "wink": ("😉", "winks at"),
    "blush": ("😳", "blushes at"), "cry": ("😭", "cries with"),
    "happy": ("😄", "is happy with"), "sleep": ("😴", "sleeps by"),
    "smile": ("😊", "smiles at"), "smug": ("😏", "is smug at"),
    "stare": ("👀", "stares at"), "tickle": ("🤭", "tickles"),
    "punch": ("👊", "punches"), "smack": ("💥", "smacks"),
    "compliment": ("🌹", "compliments"),
    "flirt": ("😍", "flirts with"), "glance": ("👀", "glances at"),
    "goodnight": ("🌙", "says goodnight to"),
    "insult": ("🗯️", "insults"), "roast": ("🔥", "roasts"),
    "simp": ("🥺", "simps for"), "stupid": ("🤪", "calls stupid"),
    "cheers": ("🥂", "cheers with"), "bonk": ("🔨", "bonks"),
    "bully": ("😤", "bullies"), "cringe": ("😬", "cringes at"),
    "facepalm": ("🤦", "facepalms at"), "feed": ("🍰", "feeds"),
    "handhold": ("🤝", "holds hands with"),
    "highfive": ("🙌", "high-fives"), "kill": ("💀", "kills"),
    "lick": ("👅", "licks"), "nom": ("😋", "noms"),
    "pout": ("🥺", "pouts at"), "yeet": ("🚀", "yeets"),
    "awoo": ("🐺", "awoos at"), "baka": ("😤", "calls baka"),
    "wasted": ("🍾", "wastes"),
}
LEXICON = {
    "ledger": "a record book of financial transactions",
    "economy": "the system of production, trade and money",
    "wahala": "trouble or problem (Nigerian Pidgin)",
    "sapa": "being broke (Nigerian slang)",
    "japa": "to emigrate for a better life (Nigerian slang)",
    "owambe": "a lavish Yoruba party celebration",
    "ubuntu": "I am because we are — shared humanity",
    "serendipity": "finding something good by chance",
    "ephemeral": "lasting a very short time",
    "resilience": "recovering quickly from difficulty",
}
URBAN = {
    "wahala": "trouble, drama, problem — 'no wahala' = no problem",
    "sapa": "the broke season; wallet on life support",
    "japa": "leaving the country for greener pastures",
    "no cap": "for real, no lie",
    "cap": "a lie or exaggeration",
    "gbas gbos": "back-and-forth exchange of blows or words",
    "as e dey hot": "fresh, just landed, still trending",
}
COUNTRY_FACTS = {
    "nigeria": {"capital": "Abuja", "currency": "NGN ₦",
                "language": "English"},
    "ghana": {"capital": "Accra", "currency": "GHS ₵",
              "language": "English"},
    "kenya": {"capital": "Nairobi", "currency": "KES",
              "language": "Swahili/English"},
    "southafrica": {"capital": "Pretoria", "currency": "ZAR",
                    "language": "11 official"},
    "uk": {"capital": "London", "currency": "GBP £",
           "language": "English"},
    "usa": {"capital": "Washington DC", "currency": "USD $",
            "language": "English"},
    "uae": {"capital": "Abu Dhabi", "currency": "AED",
            "language": "Arabic"},
    "japan": {"capital": "Tokyo", "currency": "JPY ¥",
              "language": "Japanese"},
    "monaco": {"capital": "Monaco", "currency": "EUR €",
               "language": "French"},
    "canada": {"capital": "Ottawa", "currency": "CAD $",
               "language": "English/French"},
}
MOVIES = {
    "inception": {"year": 2010, "genre": "sci-fi heist",
                  "director": "Christopher Nolan"},
    "interstellar": {"year": 2014, "genre": "sci-fi",
                     "director": "Christopher Nolan"},
    "black panther": {"year": 2018, "genre": "superhero",
                      "director": "Ryan Coogler"},
    "the godfather": {"year": 1972, "genre": "crime",
                      "director": "Francis Ford Coppola"},
    "parasite": {"year": 2019, "genre": "thriller",
                 "director": "Bong Joon Ho"},
    "king of boys": {"year": 2018, "genre": "Nigerian crime",
                     "director": "Kemi Adetiba"},
}
CARS = {
    "keke": {"name": "Keke Napep", "price": 250_000, "speed": 40},
    "corolla": {"name": "Toyota Corolla", "price": 3_500_000,
                "speed": 90},
    "benz": {"name": "Mercedes-Benz", "price": 25_000_000,
             "speed": 150},
    "lambo": {"name": "Lamborghini", "price": 180_000_000,
              "speed": 220},
    "bugatti": {"name": "Bugatti Chiron", "price": 900_000_000,
                "speed": 300},
}
QUOTES = [
    "Small small, na im dey full basket.",
    "No condition is permanent.",
    "Who no go, no go know.",
    "The market rewards patience with receipts.",
    "Build in silence, let the ledger talk.",
    "Every empire started as one plot of land.",
]
DEVJOKES = [
    "Why do programmers prefer dark mode? Light attracts bugs.",
    "There are 10 types of people: binary and not.",
    "A SQL query walks into a bar, sees two tables, asks: "
    "mind if I join you?",
    "It works on my machine — then we ship the machine.",
]
MATHFACTS = [
    "Zero is the only number that cannot be represented in "
    "Roman numerals.",
    "A googol is 1 followed by 100 zeros.",
    "111,111,111 × 111,111,111 = 12,345,678,987,654,321.",
]
SCIENCEFACTS = [
    "Hot water can freeze faster than cold — the Mpemba effect.",
    "Bananas are slightly radioactive (potassium-40).",
    "Octopuses have three hearts and blue blood.",
]
ANIMUQUOTES = [
    "Hard work is worthless for those that don't believe in "
    "themselves. — Naruto",
    "Whatever you lose, you'll find it again. — Kenshin",
    "A lesson without pain is meaningless. — FMA Brotherhood",
]
SHAYARI = [
    "Dil ki baat labon par aayi, ishq ne apni dastaan sunayi.",
    "Chandni raat mein tera chehra, jaise khuda ki rehmat ho.",
]
RIDDLES_ES = [
    ("Tengo agujas pero no coso, tengo números pero no cuento. "
     "¿Qué soy?", "reloj"),
    ("Blanca por dentro, verde por fuera. Si quieres que te "
     "lo diga, espera. ¿Qué es?", "pera"),
]
_GAME_COMMANDS = frozenset({
    "rr", "cf", "crash", "cityheist", "bankheist", "clash",
    "rob", "shoot", "nuke", "matchbet", "scamraid", "hack",
    "tictactoe", "mathgame", "mathboard", "guess", "dice", "flip", "roll",
    "asawo", "club", "beg", "spray", "surrender",
    "forcesurrender", "slots",
})

WAVE7_COMMANDS = (
    "heist", "taxes", "apk", "modmake", "travel",
    "buypassport", "torchpass", "anticall", "antichannel",
    "antigroupstatus", "antiviewchannel", "sellplot",
    "giftplot", "upgrade", "bridgequeue", "councilspend",
)
WAVE8_COMMANDS = (
    "dashboard", "landmap", "bridgedrain", "provision",
)
WAVE9_COMMANDS = ("buybot", "redeem", "webdashboard")
WAVE10_COMMANDS = ("slots", "slotodds")
WAVE11_COMMANDS = ("embassy", "appeal", "stamps",
                   "travelhistory")
WAVE13_COMMANDS = ("mathboard",)
# Wave12 elections: Septorch voting centre beaten — all
# 36+FCT governors, live tally bars, debates/polls,
# campaign actions, manifesto tax enacted, referendum
# laws, impeachment recall, term limits, history.
WAVE12_COMMANDS = ("pres", "referendum", "impeach", "debate")
FLOOR_COMMANDS = (FLOOR_COMMANDS + WAVE6_COMMANDS
                  + WAVE7_COMMANDS + WAVE8_COMMANDS
                  + WAVE9_COMMANDS + WAVE10_COMMANDS
                  + WAVE11_COMMANDS + WAVE12_COMMANDS
                  + WAVE13_COMMANDS)
BOT_PLANS = {
    "starter": {"price": 500_000, "days": 30, "vip": False,
                "blurb": "Arena bot for your group, 30 days"},
    "pro": {"price": 2_000_000, "days": 30, "vip": True,
            "blurb": "Arena bot + VIP benefits, 30 days"},
    "omega": {"price": 5_000_000, "days": 90, "vip": True,
              "blurb": "Arena bot + VIP benefits, 90 days"},
}


# ── wave5 census data ────────────────────────────────────────
JOBS: dict[str, dict[str, Any]] = {
    "hustler": {"name": "Street Hustler", "tier": 1, "pay": 3000},
    "driver": {"name": "Driver", "tier": 1, "pay": 6000},
    "trader": {"name": "Market Trader", "tier": 2, "pay": 12000},
    "developer": {"name": "Developer", "tier": 3, "pay": 30000},
    "banker": {"name": "Banker", "tier": 3, "pay": 40000},
    "executive": {"name": "Executive", "tier": 4, "pay": 90000},
}
# 36 states + FCT (Septorch has 6).  Each state economy differs:
# sector + work/land/heist multipliers compose with .work,
# plot rent and .heist.  Capital = heist/travel hub city.
_STATE_ROWS = (
    ("abia", "Abia", "Umuahia", "trade", 1.05, 1.0, 1.0),
    ("adamawa", "Adamawa", "Yola", "agri", 0.95, 0.9, 0.9),
    ("akwaibom", "Akwa Ibom", "Uyo", "oil", 1.25, 1.2, 1.3),
    ("anambra", "Anambra", "Awka", "trade", 1.15, 1.1, 1.1),
    ("bauchi", "Bauchi", "Bauchi", "agri", 0.9, 0.85, 0.85),
    ("bayelsa", "Bayelsa", "Yenagoa", "oil", 1.3, 1.15, 1.35),
    ("benue", "Benue", "Makurdi", "agri", 0.95, 0.95, 0.9),
    ("borno", "Borno", "Maiduguri", "trade", 0.9, 0.8, 0.95),
    ("crossriver", "Cross River", "Calabar", "tourism", 1.05, 1.1, 1.0),
    ("delta", "Delta", "Asaba", "oil", 1.3, 1.25, 1.4),
    ("ebonyi", "Ebonyi", "Abakaliki", "mining", 1.0, 0.9, 0.95),
    ("edo", "Edo", "Benin City", "trade", 1.05, 1.05, 1.05),
    ("ekiti", "Ekiti", "Ado Ekiti", "agri", 0.95, 0.9, 0.85),
    ("enugu", "Enugu", "Enugu", "trade", 1.1, 1.05, 1.05),
    ("gombe", "Gombe", "Gombe", "agri", 0.9, 0.85, 0.85),
    ("imo", "Imo", "Owerri", "oil", 1.15, 1.05, 1.15),
    ("jigawa", "Jigawa", "Dutse", "agri", 0.85, 0.8, 0.8),
    ("kaduna", "Kaduna", "Kaduna", "industry", 1.1, 1.0, 1.1),
    ("kano", "Kano", "Kano", "trade", 1.2, 1.05, 1.2),
    ("katsina", "Katsina", "Katsina", "agri", 0.9, 0.85, 0.9),
    ("kebbi", "Kebbi", "Birnin Kebbi", "agri", 0.85, 0.8, 0.8),
    ("kogi", "Kogi", "Lokoja", "mining", 1.05, 0.95, 1.0),
    ("kwara", "Kwara", "Ilorin", "trade", 1.0, 0.95, 0.95),
    ("lagos", "Lagos", "Ikeja", "finance", 1.5, 1.6, 1.6),
    ("nasarawa", "Nasarawa", "Lafia", "mining", 1.0, 0.95, 0.95),
    ("niger", "Niger", "Minna", "agri", 0.95, 0.9, 0.9),
    ("ogun", "Ogun", "Abeokuta", "industry", 1.2, 1.15, 1.15),
    ("ondo", "Ondo", "Akure", "oil", 1.15, 1.05, 1.1),
    ("osun", "Osun", "Osogbo", "agri", 0.95, 0.9, 0.9),
    ("oyo", "Oyo", "Ibadan", "trade", 1.15, 1.1, 1.15),
    ("plateau", "Plateau", "Jos", "mining", 1.05, 1.0, 1.0),
    ("rivers", "Rivers", "Port Harcourt", "oil", 1.4, 1.35, 1.5),
    ("sokoto", "Sokoto", "Sokoto", "trade", 0.95, 0.85, 0.95),
    ("taraba", "Taraba", "Jalingo", "agri", 0.9, 0.85, 0.85),
    ("yobe", "Yobe", "Damaturu", "agri", 0.85, 0.8, 0.8),
    ("zamfara", "Zamfara", "Gusau", "mining", 1.0, 0.85, 0.95),
    ("fct", "FCT Abuja", "Abuja", "finance", 1.35, 1.4, 1.3),
)
STATES: dict[str, dict[str, Any]] = {
    sid: {"name": name, "capital": capital, "sector": sector,
          "work_mult": wm, "land_mult": lm, "heist_mult": hm,
          "governor": "elected via .vote",
          "hub": f"{capital} {sector} hub"}
    for sid, name, capital, sector, wm, lm, hm in _STATE_ROWS
}
# Heist cities: state capitals + Septorch's named three.
HEIST_CITIES: dict[str, str] = {}
for _sid, _st in STATES.items():
    HEIST_CITIES[_st["capital"].lower().replace(" ", "")] = _sid
    HEIST_CITIES[_sid] = _sid
HEIST_CITIES.update({"lagos": "lagos", "ibadan": "oyo",
                     "ph": "rivers", "portharcourt": "rivers",
                     "abuja": "fct", "benin": "edo",
                     "uyo": "akwaibom", "calabar": "crossriver"})
_COOL_COUNTRIES = {"monaco", "uae", "usa", "uk", "japan",
                   "canada", "southafrica"}
# ── wave11 embassy ───────────────────────────────────────────
# Septorch: Lvl10+ passport, officers judge bank proof / taxes /
# heat AFTER a non-refundable fee, odds revealed post-payment,
# 12h decline cooldown, Torch gates UK L11 / AE L12 / US L14.
# Devon: ungated, fee 80% of Septorch, odds + exact shortfall
# BEFORE any fee, confirm tap, 2h cooldown, appeal at 25% fee
# with new proof, more countries.
# dest: (code, flag, reference_fee, proof_target, visa_days, base)
_EMBASSY_ROWS = (
    ("benin", "BJ", "🇧🇯", 6000, 20000, 30, 88),
    ("togo", "TG", "🇹🇬", 7500, 25000, 30, 86),
    ("gambia", "GM", "🇬🇲", 9000, 30000, 30, 85),
    ("rwanda", "RW", "🇷🇼", 11000, 40000, 30, 84),
    ("ghana", "GH", "🇬🇭", 15000, 50000, 60, 86),
    ("kenya", "KE", "🇰🇪", 25000, 80000, 60, 82),
    ("egypt", "EG", "🇪🇬", 30000, 100000, 30, 80),
    ("morocco", "MA", "🇲🇦", 32000, 100000, 30, 80),
    ("southafrica", "ZA", "🇿🇦", 35000, 120000, 60, 78),
    ("uk", "UK", "🇬🇧", 120000, 500000, 90, 68),
    ("uae", "AE", "🇦🇪", 150000, 600000, 60, 70),
    ("usa", "US", "🇺🇸", 185000, 800000, 90, 62),
    ("france", "FR", "🇫🇷", 110000, 450000, 60, 70),
    ("germany", "DE", "🇩🇪", 110000, 450000, 60, 70),
    ("china", "CN", "🇨🇳", 90000, 350000, 60, 72),
    ("india", "IN", "🇮🇳", 60000, 200000, 60, 76),
    ("australia", "AU", "🇦🇺", 140000, 600000, 90, 66),
    ("brazil", "BR", "🇧🇷", 80000, 300000, 60, 74),
    ("canada", "CA", "🇨🇦", 130000, 550000, 90, 67),
    ("japan", "JP", "🇯🇵", 100000, 400000, 60, 71),
    ("monaco", "MC", "🇲🇨", 160000, 700000, 60, 65),
    ("ethiopia", "ET", "🇪🇹", 20000, 60000, 30, 83),
    ("tanzania", "TZ", "🇹🇿", 22000, 70000, 30, 82),
    ("uganda", "UG", "🇺🇬", 18000, 60000, 30, 83),
    ("senegal", "SN", "🇸🇳", 16000, 50000, 30, 84),
    ("spain", "ES", "🇪🇸", 105000, 450000, 60, 70),
    ("italy", "IT", "🇮🇹", 105000, 450000, 60, 70),
    ("netherlands", "NL", "🇳🇱", 110000, 450000, 60, 70),
    ("singapore", "SG", "🇸🇬", 95000, 400000, 30, 72),
    ("turkey", "TR", "🇹🇷", 70000, 250000, 60, 75),
)
EMBASSY: dict[str, dict[str, Any]] = {
    dest: {"code": code, "flag": flag,
           "reference_fee": sfee, "septorch_fee": sfee,
            "fee": int(sfee * 0.8),
           "proof_target": proof, "visa_days": days,
           "base_odds": base}
    for dest, code, flag, sfee, proof, days, base
    in _EMBASSY_ROWS}
_EMBASSY_ALIASES = {"south": "southafrica", "america": "usa",
                    "us": "usa", "britain": "uk",
                    "england": "uk", "dubai": "uae",
                    "emirates": "uae"}
_PASSPORT_FEE = 50000
_PASSPORT_DAYS = 180
_RENEW_FEE = 20000
_LOST_FEE = 30000
_DUAL_FEE = 100000
_DECLINE_COOLDOWN = 2 * 3600  # Septorch 12h
_CIVIC_TITLES = ((0, "Resident"), (10, "Citizen"),
                 (50, "Chief"), (150, "High Chief"),
                 (400, "Elder"), (1000, "Paramount Ruler"))

FLEET: dict[str, dict[str, Any]] = {
    "gulfstream": {"name": "Gulfstream Jet", "price": 50_000_000},
    "yacht": {"name": "Mega Yacht", "price": 80_000_000},
    "island": {"name": "Private Island", "price": 200_000_000},
}
CRATES: dict[str, dict[str, Any]] = {
    "bronze": {"price": 5000, "max": 20000},
    "silver": {"price": 25000, "max": 120000},
    "diamond": {"price": 100000, "max": 600000},
}
MATCHES = [
    {"id": "EPL1", "home": "Arsenal", "away": "Chelsea",
     "odds": {"1": 2.10, "X": 3.30, "2": 3.40}},
    {"id": "EPL2", "home": "Liverpool", "away": "Man City",
     "odds": {"1": 2.60, "X": 3.40, "2": 2.55}},
    {"id": "UCL1", "home": "Real Madrid", "away": "Bayern",
     "odds": {"1": 2.35, "X": 3.50, "2": 2.90}},
]
LORE = [
    "Chapter 1: Six Flames ignite over Lagos — shards scatter.",
    "Chapter 2: The Owambe war — councils, wardens, lockdowns.",
    "Chapter 3: Ireti's side — choose loyalty, earn the Torch Pass.",
    "Chapter 4: Rumours in the market — inflation is a weapon.",
]

# Clean dynamic catalog: every floor command has a category,
# one-line description and usage.  Septorch help ships broken
# ${prefix} / * entries and generic descriptions, and sends
# 3 messages per .help; Devon sends ONE edited/paginated
# message, buttons + numbered fallback from the same model.
_HELP_CATS = {
    "markets": ("📈 Markets", ("crypto", "forex", "stocks", "ngx",
                "buycrypto", "sellcrypto", "trade", "portfolio")),
    "economy": ("🪙 Economy", ("wallet", "deposit", "withdraw",
                "safe", "shop", "buy", "register", "daily",
                "weekly", "claim", "checkin", "quest", "work",
                "jobs", "apply", "loan", "repay", "crash",
                "rain", "grab", "odds", "matchbet")),
    "land": ("🌍 Land & Tax", ("buyland", "land", "lands",
             "build", "rent", "paytax", "hangar", "buyjet",
             "buyyacht", "buyisland", "crate", "opencrate")),
    "combat": ("⚔️ Combat", ("nuke", "bunker", "heal",
               "treatment", "discharge", "rob", "shoot",
               "military", "hire", "armoury", "clash",
               "bankheist", "bail", "lockdown", "patrol",
               "fish", "mine")),
    "games": ("🎮 Games & Family", ("family", "marry",
              "acceptmarry", "date", "adopt", "divorce",
              "activeworks", "postwork", "dowork",
              "cancelwork", "lore", "map", "shards")),
    "federation": ("🏛️ Federation", ("states", "gov",
                   "passport", "visa", "fly", "vote",
                   "council", "warden", "nightshield")),
    "support": ("🎫 Support & Help", ("support", "tickets",
                "help", "menu", "grant")),
}
_HELP_DESC = {
    "crypto": "Live crypto board (NGN, leverage)",
    "crash": "Crash betting, 3% house edge named",
    "help": "This help centre — one message, paginated",
    "menu": "Category browse, buttons + numbered",
    "register": "Citizen profile + ₦2,500 welcome",
    "daily": "Daily reward", "weekly": "Weekly reward",
    "work": "Work shifts for pay", "jobs": "Career ladder",
    "loan": "Bank loan, 10% interest named",
    "rain": "Cash rain for the group", "grab": "Grab rain share",
    "odds": "Devon book odds (house, labelled)",
    "matchbet": "Bet a match pick",
    "marry": "Propose marriage", "family": "Family status",
    "states": "Federation states", "gov": "Government + pool",
    "passport": "E-passport levels", "visa": "Embassy visa",
    "fly": "Travel with visa", "vote": "Vote president",
    "council": "Council of Six Flames + pool",
    "warden": "Warden lockdown/raid/pardon",
    "nightshield": "Overnight anti-link/raid/call shield",
    "activeworks": "Player-to-player gig board",
    "hangar": "Jets/yachts/islands", "crate": "Mystery crates",
    "lore": "Six Flames storyline", "map": "City map",
    "shards": "Torch shards",
    "safe": "Personal Vault (alias .vault): locked vs Àpò "
            "Purse pocket, statement/deposit/withdraw "
            "amount|all|half|percent",
    "deposit": "Àpò Purse pocket -> Personal Vault, "
               "amount|all|half|percent",
    "withdraw": "Personal Vault -> Àpò Purse pocket, "
                "amount|all|half|percent",
    "wallet": "Àpò Purse pocket + Personal Vault locked",
}

_HELP_CATS["fun"] = ("🎭 Fun & Reactions", tuple(
    c for c in WAVE6_COMMANDS if c in REACTIONS
    or c in ("truth", "dare", "ship", "tweet", "animechar",
             "quoteofday", "devjoke", "mathfact", "sciencefact",
             "animuquote", "shayari", "roseday", "coffee",
             "eightball", "dice", "roll", "flip", "guess",
             "mathgame", "acertijo", "answer", "tictactoe")))
_HELP_CATS["tools"] = ("🧰 Tools", (
    "notes", "define", "urban", "country", "movieinfo",
    "pelicula", "iplookup", "stackoverflow", "docai", "logo",
    "emojimix", "blur", "img", "threads", "youtubemedia",
    "play", "sora", "devonai", "alive", "speed",
    "boooooooot", "adv", "sniff", "groupstatus", "savestatus"))
_HELP_CATS["admin"] = ("🛡️ Admin & Owner", (
    "antibadword", "addbadword", "delbadword",
    "listbannedwords", "warnings", "antigames",
    "antidisrespect", "respectwatch", "purge4h",
    "tagnotadmin", "clean", "del", "remove", "fakemode",
    "switchfake", "stealthsend", "setchannel",
    "targetregion", "stsexclude", "stsinclude", "schedule",
    "myschedules", "unschedule", "torchvoice", "delvoice",
    "vo", "rvo", "confirm", "cancel", "season", "leave"))
_HELP_CATS["games"] = _HELP_CATS["games"][0], (
    _HELP_CATS["games"][1] + (
        "asawo", "club", "beg", "clanshield", "clanheat",
        "rr", "scamraid", "scamhunt", "rumour", "lowkey",
        "cityheist", "cars", "cf", "hack", "loveserver",
        "spray", "surrender", "forcesurrender", "run", "exit",
        "hospital", "jail", "pardon", "secrets", "move"))
_HELP_CATS["tools"] = _HELP_CATS["tools"][0], (
    _HELP_CATS["tools"][1] + ("apk", "modmake"))
_HELP_CATS["admin"] = _HELP_CATS["admin"][0], (
    _HELP_CATS["admin"][1] + (
        "anticall", "antichannel", "antigroupstatus",
        "antiviewchannel", "bridgequeue"))
_HELP_CATS["federation"] = _HELP_CATS["federation"][0], (
    _HELP_CATS["federation"][1] + (
        "travel", "buypassport", "torchpass", "councilspend") + WAVE11_COMMANDS)
_HELP_CATS["land"] = _HELP_CATS["land"][0], (
    _HELP_CATS["land"][1] + (
        "sellplot", "giftplot", "upgrade", "taxes"))
_HELP_CATS["combat"] = _HELP_CATS["combat"][0], (
    _HELP_CATS["combat"][1] + ("heist",))
_HELP_CATS["economy"] = _HELP_CATS["economy"][0], (
    _HELP_CATS["economy"][1] + ("dashboard",))
_HELP_CATS["land"] = _HELP_CATS["land"][0], (
    _HELP_CATS["land"][1] + ("landmap",))
_HELP_CATS["admin"] = _HELP_CATS["admin"][0], (
    _HELP_CATS["admin"][1] + ("bridgedrain", "provision"))
_HELP_CATS["economy"] = _HELP_CATS["economy"][0], (
    _HELP_CATS["economy"][1] + (
        "buybot", "redeem", "webdashboard"))
_HELP_DESC.update({
    "buybot": "Buy a bot plan, get a redeem code",
    "redeem": "Redeem a bot plan code in this group",
    "webdashboard": "Web dashboard page (real state)",
    "dashboard": "Citizen dashboard: money/land/tier/benefits",
    "landmap": "Land map by district + country",
    "bridgedrain": "Execute bridge queue via bridge (admin)",
    "provision": "Provision free tools: yt-dlp/apktool"})
_HELP_DESC.update({
    "heist": "City heist, odds/heat before commit",
    "taxes": "Taxes + fines cleared, split receipt",
    "apk": "APK / mod search, version+size+hash",
    "modmake": "Forge a mod from an APK",
    "travel": "Travel terminal, 36 states + FCT",
    "buypassport": "E-passport Lvl10+ ₦50,000",
    "torchpass": "Torch Pass Lvl11+, cool countries",
    "anticall": "Reject group calls (bridge shape)",
    "antichannel": "Block channel forwards",
    "antigroupstatus": "Block group-status posts",
    "antiviewchannel": "Block view-channel promos",
    "sellplot": "Resell a plot to the market",
    "giftplot": "Transfer a plot to a member",
    "upgrade": "Upgrade plot structure",
    "bridgequeue": "Bridge execution queue receipts",
    "councilspend": "Council pool spend governance"})
_HELP_CATS["economy"] = _HELP_CATS["economy"][0], (
    _HELP_CATS["economy"][1] + (
        "bank", "cashout", "transfer", "givecash", "addcash",
        "reward", "sell", "gameshop", "insurance",
        "leaderboard", "topgamers", "rank", "forbeslist",
        "globallb", "bountydrop", "claimbounty",
        "megajackpot", "claimjackpot", "buyvip", "tier",
        "cap", "dailycap", "ref", "invitebonus", "kingmaker",
        "kingmakers", "waste", "livescore", "livematch",
        "score", "scores", "nextmatch", "settlematch"))
_HELP_CATS["games"] = (_HELP_CATS["games"][0],
    _HELP_CATS["games"][1] + WAVE10_COMMANDS + WAVE13_COMMANDS)
_HELP_DESC.update({
    'embassy': 'Embassy fees + odds before you pay',
    'appeal': 'Appeal a visa decline with new proof',
    'stamps': 'Visa stamp collection',
    'travelhistory': 'Your travel history',
    'passport': 'E-passport dossier card, renew/lost/dual',
    'visa': 'Visa quote: odds + shortfall before fee'})
_HELP_DESC.update({'slots': 'Slots, one edited message, jackpot pool',
    'slotodds': 'Slots odds + payout table disclosed'})
_HELP_DESC.update({'notes': 'Personal notes vault', 'antibadword': 'Bad-word sensor + scan', 'addbadword': 'Ban a word (admin)', 'delbadword': 'Unban a word (admin)', 'listbannedwords': 'List banned words', 'threads': 'Threads post download', 'docai': 'Summarize a document', 'emojimix': 'Mix two emoji', 'logo': 'Logo maker, 18 styles', 'define': 'Dictionary definition', 'country': 'Country facts + plot price', 'movieinfo': 'Movie info lookup', 'asawo': 'Nightlife club tiers', 'club': 'Nightlife club tiers', 'beg': 'Beg the group for cash', 'clanshield': 'Clan shield vs clash', 'clanheat': 'Clan heat / EFCC watch', 'rr': 'Russian roulette bet', 'scamraid': 'Raid a scammer', 'rumour': 'Plant a market rumour', 'lowkey': 'Hide from leaderboards', 'bank': 'Bank statement', 'cars': 'Garage, buy + race cars', 'cashout': 'Cash out bank to wallet', 'cf': 'Coinflip bet, 5% edge named', 'cityheist': 'Heist the city vault', 'dare': 'Truth-or-dare: dare', 'devjoke': 'Developer joke', 'dice': 'Roll a die', 'eightball': 'Magic 8-ball', 'exit': 'Leave Fallout Shelter', 'flip': 'Coin flip', 'forcesurrender': 'Force surrender (admin)', 'gameshop': 'Game shop menu', 'guess': 'Guess the number 1-100', 'hack': "Hack a rival's bank", 'hospital': 'ICU status', 'img': 'Image search', 'insurance': 'Insurance status/buy', 'jail': 'Jail status', 'leaderboard': 'Net-worth leaderboard', 'livescore': 'Live score (feed seam)', 'loveserver': 'Love match, ungated', 'mathgame': 'Math challenge, instant-close table', 'mathboard': 'Math leaderboard + streaks', 'move': 'Move city/country', 'nextmatch': 'Next fixture', 'pardon': 'Pardon a member (admin)', 'quoteofday': 'Quote of the day', 'rank': 'Your rank + title', 'roll': 'Roll dice', 'roseday': 'Send a rose', 'run': 'Escape jail', 'scamhunt': 'Hunt scammers, ₦1,000 bait', 'secrets': 'Secret vault', 'sell': 'Sell an item back', 'shayari': 'Shayari verse', 'ship': 'Ship two members %', 'spray': 'Spray cash on the group', 'surrender': 'Surrender, tribute + heat down', 'tictactoe': 'Tic-tac-toe vs Devon', 'topgamers': 'Top gamers by XP', 'transfer': 'Send cash to a member', 'truth': 'Truth-or-dare: truth', 'tweet': 'Tweet card', 'urban': 'Urban slang definition', 'settlematch': 'Settle match bets on real result', 'animechar': 'Anime character card', 'youtubemedia': 'YouTube media', 'acertijo': 'Spanish riddle', 'addcash': 'Admin cash grant', 'givecash': 'Give cash to a member', 'adv': 'Money advice', 'alive': 'Devon alive + census', 'animuquote': 'Anime quote', 'answer': 'Answer pending game', 'antidisrespect': 'Respect guard', 'antigames': 'Lock games (admin)', 'blur': 'Blur text', 'boooooooot': 'Bot alive check', 'bountydrop': 'Drop a bounty pool', 'claimbounty': 'Claim bounty pool', 'buyvip': 'Buy VIP with coins', 'cap': 'Daily earn cap status', 'claimjackpot': 'Enter mega jackpot', 'megajackpot': 'Mega jackpot pool', 'clean': 'Clean bot messages', 'coffee': 'Brew coffee', 'confirm': 'Confirm pending action', 'cancel': 'Cancel pending action', 'dailycap': 'Set daily cap (admin)', 'del': 'Delete quoted message', 'delvoice': 'Delete voice profile', 'forbeslist': 'Richest citizens', 'globallb': 'Global leaderboard', 'groupstatus': 'Group status line', 'invitebonus': 'Claim invite bonus', 'iplookup': 'IP lookup', 'kingmaker': 'Back a kingmaker candidate', 'kingmakers': 'Kingmaker standings', 'livematch': 'Live match score', 'mathfact': 'Maths fact', 'sciencefact': 'Science fact', 'pelicula': 'Movie info (ES)', 'ref': 'Your invite code', 'remove': 'Remove member (admin)', 'respectwatch': 'Respect watch', 'reward': 'Admin reward', 'rvo': 'Reveal view-once, then burn', 'savestatus': 'Save a status', 'score': 'Match score', 'scores': 'All live scores', 'speed': 'Dispatch speed', 'stackoverflow': 'StackOverflow search', 'stsexclude': 'Exclude from STS (admin)', 'stsinclude': 'Re-include in STS (admin)', 'switchfake': 'Toggle fake mode', 'tier': 'Your tier by net worth', 'vo': 'Seal view-once secret', 'waste': 'Waste cash to council', 'fakemode': 'Fake mode toggle (owner)', 'myschedules': 'Your schedules', 'schedule': 'Schedule a reminder', 'unschedule': 'Remove a schedule', 'setchannel': 'Set channel (owner)', 'sniff': 'Group activity sniff', 'stealthsend': 'Stealth send (owner)', 'targetregion': 'Target region (owner)', 'torchvoice': 'Voice profiles', 'sora': 'Video generation seam', 'purge4h': 'Purge last 4 hours (admin)', 'tagnotadmin': 'Tag non-admin members', 'warnings': 'Warning count', 'devonai': 'Devon brain, ungated', 'play': 'Play a song (MP3 doc)', 'leave': 'Go dormant — data persists', 'season': 'Season status / archive restart', 'hug': 'Hug reaction (+bond/xp)', 'kiss': 'Kiss reaction (+bond/xp)', 'slap': 'Slap reaction (+bond/xp)', 'bite': 'Bite reaction (+bond/xp)', 'pat': 'Pat reaction (+bond/xp)', 'poke': 'Poke reaction (+bond/xp)', 'cuddle': 'Cuddle reaction (+bond/xp)', 'dance': 'Dance reaction (+bond/xp)', 'wave': 'Wave reaction (+bond/xp)', 'wink': 'Wink reaction (+bond/xp)', 'blush': 'Blush reaction (+bond/xp)', 'cry': 'Cry reaction (+bond/xp)', 'happy': 'Happy reaction (+bond/xp)', 'sleep': 'Sleep reaction (+bond/xp)', 'smile': 'Smile reaction (+bond/xp)', 'smug': 'Smug reaction (+bond/xp)', 'stare': 'Stare reaction (+bond/xp)', 'tickle': 'Tickle reaction (+bond/xp)', 'punch': 'Punch reaction (+bond/xp)', 'smack': 'Smack reaction (+bond/xp)', 'compliment': 'Compliment reaction (+bond/xp)', 'flirt': 'Flirt reaction (+bond/xp)', 'glance': 'Glance reaction (+bond/xp)', 'goodnight': 'Goodnight reaction (+bond/xp)', 'insult': 'Insult reaction (+bond/xp)', 'roast': 'Roast reaction (+bond/xp)', 'simp': 'Simp reaction (+bond/xp)', 'stupid': 'Stupid reaction (+bond/xp)', 'cheers': 'Cheers reaction (+bond/xp)', 'bonk': 'Bonk reaction (+bond/xp)', 'bully': 'Bully reaction (+bond/xp)', 'cringe': 'Cringe reaction (+bond/xp)', 'facepalm': 'Facepalm reaction (+bond/xp)', 'feed': 'Feed reaction (+bond/xp)', 'handhold': 'Handhold reaction (+bond/xp)', 'highfive': 'Highfive reaction (+bond/xp)', 'kill': 'Kill reaction (+bond/xp)', 'lick': 'Lick reaction (+bond/xp)', 'nom': 'Nom reaction (+bond/xp)', 'pout': 'Pout reaction (+bond/xp)', 'yeet': 'Yeet reaction (+bond/xp)', 'awoo': 'Awoo reaction (+bond/xp)', 'baka': 'Baka reaction (+bond/xp)', 'wasted': 'Wasted reaction (+bond/xp)'})
_HELP_CATS["federation"] = (_HELP_CATS["federation"][0],
    _HELP_CATS["federation"][1] + WAVE12_COMMANDS)
_HELP_DESC.update({
    "pres": "Presidential election centre, live tally",
    "referendum": "Referendum law poll, enacted on pass",
    "impeach": "Impeachment signatures + recall vote",
    "debate": "Candidate debate statements + poll",
    "gov": "Governors all 36+FCT + federal government",
    "vote": "One ballot: president / governor / tax"})
_HELP_USAGE = {
    "crash": ".crash 5000 2.5x", "help": ".help [category|cmd|page]",
    "marry": ".marry @user", "loan": ".loan 20000",
    "rain": ".rain 5000000 10", "matchbet": ".matchbet EPL1 1 5000",
    "visa": ".visa togo [confirm]", "fly": ".fly uk",
    "mathgame": ".mathgame [easy|medium|hard|impossible]",
    "mathboard": ".mathboard", "answer": ".answer <number>",
    "embassy": ".embassy [country]", "appeal": ".appeal togo",
    "passport": ".passport [home <state>|renew|lost|dual <c>]", "vote": ".vote @user",
    "postwork": ".postwork build 50000 details",
    "nightshield": ".nightshield on 22:00 06:00",
    "safe": ".safe [statement|deposit <amount|all|half|percent>"
            "|withdraw <amount|all|half|percent>]",
    "deposit": ".deposit <amount|all|half|percent>",
    "withdraw": ".withdraw <amount|all|half|percent>",
}
_HELP_USAGE.update({
    "pres": ".pres [run <tax%> <slogan>|endorse <n|@user>|"
            "campaign rally|ad|townhall|history|close]",
    "gov": ".gov [states|<state>|run <state> <tax%> <slogan>|"
           "endorse <state> <n>|campaign <state> rally|close <state>]",
    "vote": ".vote @user | .vote pres <n|@user> | "
            ".vote gov <state> <n|@user> | .vote tax <pct>",
    "referendum": ".referendum [propose tax <pct> <question>|"
                  "yes|no|close]",
    "impeach": ".impeach pres|gov <state> | .impeach vote yes|no",
    "debate": ".debate [pres|gov <state>] say <statement> | "
              ".debate poll [pres|gov <state>] <candidate>"})
_HELP_DESC.update({'slots': 'Slots, one edited message, jackpot pool',
    'slotodds': 'Slots odds + payout table disclosed'})
_HELP_DESC.update({'notes': 'Personal notes vault', 'antibadword': 'Bad-word sensor + scan', 'addbadword': 'Ban a word (admin)', 'delbadword': 'Unban a word (admin)', 'listbannedwords': 'List banned words', 'threads': 'Threads post download', 'docai': 'Summarize a document', 'emojimix': 'Mix two emoji', 'logo': 'Logo maker, 18 styles', 'define': 'Dictionary definition', 'country': 'Country facts + plot price', 'movieinfo': 'Movie info lookup', 'asawo': 'Nightlife club tiers', 'club': 'Nightlife club tiers', 'beg': 'Beg the group for cash', 'clanshield': 'Clan shield vs clash', 'clanheat': 'Clan heat / EFCC watch', 'rr': 'Russian roulette bet', 'scamraid': 'Raid a scammer', 'rumour': 'Plant a market rumour', 'lowkey': 'Hide from leaderboards', 'bank': 'Bank statement', 'cars': 'Garage, buy + race cars', 'cashout': 'Cash out bank to wallet', 'cf': 'Coinflip bet, 5% edge named', 'cityheist': 'Heist the city vault', 'dare': 'Truth-or-dare: dare', 'devjoke': 'Developer joke', 'dice': 'Roll a die', 'eightball': 'Magic 8-ball', 'exit': 'Leave Fallout Shelter', 'flip': 'Coin flip', 'forcesurrender': 'Force surrender (admin)', 'gameshop': 'Game shop menu', 'guess': 'Guess the number 1-100', 'hack': "Hack a rival's bank", 'hospital': 'ICU status', 'img': 'Image search', 'insurance': 'Insurance status/buy', 'jail': 'Jail status', 'leaderboard': 'Net-worth leaderboard', 'livescore': 'Live score (feed seam)', 'loveserver': 'Love match, ungated', 'mathgame': 'Math challenge, instant-close table', 'mathboard': 'Math leaderboard + streaks', 'move': 'Move city/country', 'nextmatch': 'Next fixture', 'pardon': 'Pardon a member (admin)', 'quoteofday': 'Quote of the day', 'rank': 'Your rank + title', 'roll': 'Roll dice', 'roseday': 'Send a rose', 'run': 'Escape jail', 'scamhunt': 'Hunt scammers, ₦1,000 bait', 'secrets': 'Secret vault', 'sell': 'Sell an item back', 'shayari': 'Shayari verse', 'ship': 'Ship two members %', 'spray': 'Spray cash on the group', 'surrender': 'Surrender, tribute + heat down', 'tictactoe': 'Tic-tac-toe vs Devon', 'topgamers': 'Top gamers by XP', 'transfer': 'Send cash to a member', 'truth': 'Truth-or-dare: truth', 'tweet': 'Tweet card', 'urban': 'Urban slang definition', 'settlematch': 'Settle match bets on real result', 'animechar': 'Anime character card', 'youtubemedia': 'YouTube media', 'acertijo': 'Spanish riddle', 'addcash': 'Admin cash grant', 'givecash': 'Give cash to a member', 'adv': 'Money advice', 'alive': 'Devon alive + census', 'animuquote': 'Anime quote', 'answer': 'Answer pending game', 'antidisrespect': 'Respect guard', 'antigames': 'Lock games (admin)', 'blur': 'Blur text', 'boooooooot': 'Bot alive check', 'bountydrop': 'Drop a bounty pool', 'claimbounty': 'Claim bounty pool', 'buyvip': 'Buy VIP with coins', 'cap': 'Daily earn cap status', 'claimjackpot': 'Enter mega jackpot', 'megajackpot': 'Mega jackpot pool', 'clean': 'Clean bot messages', 'coffee': 'Brew coffee', 'confirm': 'Confirm pending action', 'cancel': 'Cancel pending action', 'dailycap': 'Set daily cap (admin)', 'del': 'Delete quoted message', 'delvoice': 'Delete voice profile', 'forbeslist': 'Richest citizens', 'globallb': 'Global leaderboard', 'groupstatus': 'Group status line', 'invitebonus': 'Claim invite bonus', 'iplookup': 'IP lookup', 'kingmaker': 'Back a kingmaker candidate', 'kingmakers': 'Kingmaker standings', 'livematch': 'Live match score', 'mathfact': 'Maths fact', 'sciencefact': 'Science fact', 'pelicula': 'Movie info (ES)', 'ref': 'Your invite code', 'remove': 'Remove member (admin)', 'respectwatch': 'Respect watch', 'reward': 'Admin reward', 'rvo': 'Reveal view-once, then burn', 'savestatus': 'Save a status', 'score': 'Match score', 'scores': 'All live scores', 'speed': 'Dispatch speed', 'stackoverflow': 'StackOverflow search', 'stsexclude': 'Exclude from STS (admin)', 'stsinclude': 'Re-include in STS (admin)', 'switchfake': 'Toggle fake mode', 'tier': 'Your tier by net worth', 'vo': 'Seal view-once secret', 'waste': 'Waste cash to council', 'fakemode': 'Fake mode toggle (owner)', 'myschedules': 'Your schedules', 'schedule': 'Schedule a reminder', 'unschedule': 'Remove a schedule', 'setchannel': 'Set channel (owner)', 'sniff': 'Group activity sniff', 'stealthsend': 'Stealth send (owner)', 'targetregion': 'Target region (owner)', 'torchvoice': 'Voice profiles', 'sora': 'Video generation seam', 'purge4h': 'Purge last 4 hours (admin)', 'tagnotadmin': 'Tag non-admin members', 'warnings': 'Warning count', 'devonai': 'Devon brain, ungated', 'play': 'Play a song (MP3 doc)', 'leave': 'Go dormant — data persists', 'season': 'Season status / archive restart', 'hug': 'Hug reaction (+bond/xp)', 'kiss': 'Kiss reaction (+bond/xp)', 'slap': 'Slap reaction (+bond/xp)', 'bite': 'Bite reaction (+bond/xp)', 'pat': 'Pat reaction (+bond/xp)', 'poke': 'Poke reaction (+bond/xp)', 'cuddle': 'Cuddle reaction (+bond/xp)', 'dance': 'Dance reaction (+bond/xp)', 'wave': 'Wave reaction (+bond/xp)', 'wink': 'Wink reaction (+bond/xp)', 'blush': 'Blush reaction (+bond/xp)', 'cry': 'Cry reaction (+bond/xp)', 'happy': 'Happy reaction (+bond/xp)', 'sleep': 'Sleep reaction (+bond/xp)', 'smile': 'Smile reaction (+bond/xp)', 'smug': 'Smug reaction (+bond/xp)', 'stare': 'Stare reaction (+bond/xp)', 'tickle': 'Tickle reaction (+bond/xp)', 'punch': 'Punch reaction (+bond/xp)', 'smack': 'Smack reaction (+bond/xp)', 'compliment': 'Compliment reaction (+bond/xp)', 'flirt': 'Flirt reaction (+bond/xp)', 'glance': 'Glance reaction (+bond/xp)', 'goodnight': 'Goodnight reaction (+bond/xp)', 'insult': 'Insult reaction (+bond/xp)', 'roast': 'Roast reaction (+bond/xp)', 'simp': 'Simp reaction (+bond/xp)', 'stupid': 'Stupid reaction (+bond/xp)', 'cheers': 'Cheers reaction (+bond/xp)', 'bonk': 'Bonk reaction (+bond/xp)', 'bully': 'Bully reaction (+bond/xp)', 'cringe': 'Cringe reaction (+bond/xp)', 'facepalm': 'Facepalm reaction (+bond/xp)', 'feed': 'Feed reaction (+bond/xp)', 'handhold': 'Handhold reaction (+bond/xp)', 'highfive': 'Highfive reaction (+bond/xp)', 'kill': 'Kill reaction (+bond/xp)', 'lick': 'Lick reaction (+bond/xp)', 'nom': 'Nom reaction (+bond/xp)', 'pout': 'Pout reaction (+bond/xp)', 'yeet': 'Yeet reaction (+bond/xp)', 'awoo': 'Awoo reaction (+bond/xp)', 'baka': 'Baka reaction (+bond/xp)', 'wasted': 'Wasted reaction (+bond/xp)'})
_HELP_DESC.update({
    "bank": "Personal Vault statement",
    "cashout": "Cash out Personal Vault to wallet",
    "hack": "Hack a rival's Àpò Purse pocket "
            "(Personal Vault protected)"})
_HELP_USAGE.update({
    "bank": ".bank (Personal Vault statement)",
    "vault": ".vault [statement|deposit "
             "<amount|all|half|percent>|withdraw "
             "<amount|all|half|percent>]"})
_HELP_PAGE = 8


def _help_entries():
    entries = []
    for cat, (title, cmds) in _HELP_CATS.items():
        for cmd in cmds:
            entries.append({
                "command": cmd, "category": cat, "title": title,
                "desc": _HELP_DESC.get(
                    cmd, cmd.replace("_", " ").title() + " command"),
                "usage": _HELP_USAGE.get(cmd, f".{cmd}")})
    return entries


def _help_reply(args):
    entries = _help_entries()
    arg = (args[0].lower().lstrip(".") if args else "")
    # direct command
    hit = next((e for e in entries if e["command"] == arg), None)
    if hit:
        reply = (f"📖 .{hit['command']} — {hit['desc']}\n"
                 f"Usage: {hit['usage']}\nCategory: {hit['title']}")
        return Floor._ok("help", reply,
                         {"messages": 1, "edit_in_place": True,
                          "command": hit["command"], "page": 1,
                          "pages": 1},
                         menu=_menu("Help", [
                             {"id": f"floor:{hit['command']}",
                              "label": f"▶ .{hit['command']}"},
                             {"id": "floor:help", "label": "📚 All categories"}]))
    # category browse
    if arg in _HELP_CATS:
        rows_e = [e for e in entries if e["category"] == arg]
        title = _HELP_CATS[arg][0]
        page, pages, category = 1, 1, arg
    else:
        rows_e = entries
        title = "📚 Devon Help Centre"
        pages = (len(entries) + _HELP_PAGE - 1) // _HELP_PAGE
        page = int(arg) if arg.isdigit() else 1
        page = max(1, min(page, pages))
        rows_e = entries[(page - 1) * _HELP_PAGE: page * _HELP_PAGE]
        category = None
    lines = [f"{title} · page {page}/{pages} · one message, "
             "tap a button or reply with a number"]
    for i, e in enumerate(rows_e, 1):
        lines.append(f"{i}. .{e['command']} — {e['desc']}")
    if category is None and page == 1:
        lines.append("Categories: " + " · ".join(
            f".help {c}" for c in _HELP_CATS))
    if pages > 1:
        lines.append(f"Next: .help {page + 1 if page < pages else 1}")
    rows = [{"id": f"floor:{e['command']}",
             "label": f".{e['command']}", "blurb": e["desc"]}
            for e in rows_e]
    return Floor._ok("help", "\n".join(lines),
                     {"messages": 1, "edit_in_place": True,
                      "page": page, "pages": pages,
                      "category": category,
                      "commands": [e["command"] for e in rows_e]},
                     menu=_menu(title, rows))


# Recruitment balanced to Devon economy (gun 15k, vest 12k,
# penthouse 450k): Septorch stats kept, prices scaled so a
# full HQ is a season goal, not a wallet rounding error.
# safecracker Septorch 25m -> 2.5m here (still elite).
UNITS: dict[str, dict[str, Any]] = {
    "bodyguard": {"name": "Bodyguards", "icon": "🕴️", "price": 12000,
                  "atk": 8, "def": 24, "cap": 50, "upkeep": 300,
                  "loot_cap": 0},
    "militant": {"name": "Militants", "icon": "🪖", "price": 24000,
                 "atk": 26, "def": 16, "cap": 50, "upkeep": 600,
                 "loot_cap": 2000},
    "pmc": {"name": "Private Military", "icon": "🎖️", "price": 68000,
            "atk": 68, "def": 58, "cap": 30, "upkeep": 1700,
            "loot_cap": 6000},
    "safecracker": {"name": "Safe Crackers", "icon": "🔓",
                    "price": 2_500_000, "atk": 120, "def": 40,
                    "cap": 15, "upkeep": 25000, "loot_cap": 0},
}
_UNIT_ALIASES = {"bodyguards": "bodyguard", "militants": "militant",
                 "private": "pmc", "mercenary": "pmc",
                 "mercenaries": "pmc", "safecrackers": "safecracker",
                 "cracker": "safecracker", "crackers": "safecracker"}

ARSENAL: dict[str, dict[str, Any]] = {
    "railgun": {"name": "Plasma Railgun", "icon": "⚡", "price": 5_000_000,
                "atk": 4000, "def": 1000, "cap": 5},
    "emp": {"name": "Orbital EMP Cannon", "icon": "🔋", "price": 8_000_000,
            "atk": 3000, "def": 3000, "cap": 3},
    "mech": {"name": "Quantum Exo-Mech Suit", "icon": "🦾",
             "price": 15_000_000, "atk": 6000, "def": 6000, "cap": 2},
    "apc": {"name": "Armored Tactical APC", "icon": "🚙",
            "price": 3_000_000, "atk": 1500, "def": 3500, "cap": 5},
    "gunship": {"name": "Stealth Attack Gunship", "icon": "🚁",
                "price": 12_000_000, "atk": 7000, "def": 3000, "cap": 3},
    "hovertank": {"name": "Titan Siege Hover-Tank", "icon": "🤖",
                  "price": 20_000_000, "atk": 9000, "def": 9000, "cap": 2},
    "antimatter": {"name": "Singularity Antimatter Cannon", "icon": "🕳️",
                   "price": 50_000_000, "atk": 20000, "def": 5000, "cap": 2},
    "satellite": {"name": "Kinetic Orbital Strike Satellite", "icon": "🛰️",
                  "price": 100_000_000, "atk": 30000, "def": 10000, "cap": 1},
    "dreadnought": {"name": "Quantum Stealth Dreadnought", "icon": "🚀",
                    "price": 250_000_000, "atk": 60000, "def": 40000,
                    "cap": 1},
}
# V4 catalog hundreds (floor): generated rows, prices only from
# live feed for core; catalog search never invents a price.
for _s in ("XRP ADA TRX LINK AVAX DOT LTC BCH NEAR UNI ATOM XLM ETC "
 "FIL HBAR APT ARB OP INJ SUI SEI TIA PEPE SHIB WIF BONK FLOKI POL "
 "ICP VET ALGO SAND MANA AXS GALA THETA AAVE CRV LDO FET RENDER TAO "
 "ONDO PENDLE ORDI RUNE STX").split():
    ASSETS.setdefault(_s, {"name": _s, "market": "crypto", "icon": "🪙"})
for _s in ("USDCHF AUDUSD NZDUSD USDCAD EURGBP EURJPY GBPJPY EURCHF "
 "AUDJPY CADJPY CHFJPY NZDJPY EURAUD GBPAUD EURCAD GBPCAD AUDNZD "
 "USDSEK USDNOK USDDKK USDPLN USDMXN USDZAR USDTRY USDCNY USDINR "
 "USDNGN EURNGN GBPNGN").split():
    ASSETS.setdefault(_s, {"name": _s, "market": "forex", "icon": "💱"})
for _s in ("GOOGL META AMZN NFLX AVGO ORCL CRM ADBE AMD INTC JPM BAC "
 "WFC GS MS V MA UNH JNJ LLY WMT COST HD MCD SBUX NKE PG KO PEP XOM "
 "CVX CAT DE GE HON UNP UPS BA SPY QQQ DIA IWM GLD SLV").split():
    ASSETS.setdefault(_s, {"name": _s, "market": "stocks", "icon": "📈"})
for _c in ("ethiopia tanzania uganda angola cameroon senegal zambia "
 "france spain italy netherlands switzerland sweden norway denmark "
 "ireland portugal poland greece germany china india southkorea "
 "singapore thailand vietnam indonesia malaysia philippines pakistan "
 "mexico argentina chile colombia peru brazil saudiarabia qatar "
 "kuwait israel turkey australia newzealand").split():
    COUNTRIES.setdefault(_c, {"name": _c.title(), "plot": 150000})
    DISTRICTS.setdefault(_c, (_c[:2].upper(),))
for _i,_s in enumerate(("sandbags watchtower vault medkit ambulance "
 "ricebag borehole inverter battery motorcycle keke car truck boat "
 "helicopter shopstall supermarket warehouse farm hotel phone laptop "
 "server drone cctv wristwatch goldchain yacht mansion toolbox drill "
 "tractor missile emp mercenary tank lawyer bodyguard driver chef "
 "footballcard vinylrecord rarecoin trophy gemstone").split()):
    SHOP.setdefault(_s, {"name": _s.title(), "icon": "🛒",
        "price": 5000*(1+_i%10), "blurb": "Catalog item."})
for _i,_s in enumerate(("warehouse tower hotel mall stadium airport "
 "port refinery datacenter resort").split()):
    STRUCTURES.setdefault(_s, {"name": _s.title(), "icon": "🏗️",
        "price": 500000*(1+_i), "mult": 2.0+_i*0.5})
for _i,_s in enumerate(("scout sniper engineer medic pilot hacker "
 "spy guarddog").split()):
    UNITS.setdefault(_s, {"name": _s.title(), "icon": "🎖️",
        "price": 20000*(1+_i), "atk": 20+_i*10, "def": 20+_i*8,
        "cap": 20, "upkeep": 500, "loot_cap": 1000})
for _i,_s in enumerate(("mortar artillery submarine bomber shieldwall "
 "laserturret").split()):
    ARSENAL.setdefault(_s, {"name": _s.title(), "icon": "⚔️",
        "price": 2000000*(1+_i), "atk": 2000*(1+_i),
        "def": 1000*(1+_i), "cap": 3})
CATALOG_COUNTS = {"assets": len(ASSETS), "shop": len(SHOP),
 "countries": len(COUNTRIES), "structures": len(STRUCTURES),
 "units": len(UNITS), "arsenal": len(ARSENAL),
 "total": len(ASSETS)+len(SHOP)+len(COUNTRIES)
 + len(STRUCTURES)+len(UNITS)+len(ARSENAL)}


_CATALOG_SECRET = re.compile(
    r"(api[_-]?key|secret|token|password|passwd|bearer)"
    r"\s*[:=]", re.I)


def _catalog_all_rows():
    groups = (
        [(v["market"], k) for k, v in sorted(ASSETS.items())]
        + [("shop", k) for k in sorted(SHOP)]
        + [("land", k) for k in sorted(COUNTRIES)]
        + [("structure", k) for k in sorted(STRUCTURES)]
        + [("unit", k) for k in sorted(UNITS)]
        + [("arsenal", k) for k in sorted(ARSENAL)])
    return [{"kind": kind, "symbol": symbol,
             "id": f"{kind}:{symbol}"}
            for kind, symbol in groups]


def catalog_census() -> dict[str, Any]:
    """Reconcile floor catalog + command/help census.

    Canonical ids are kind:symbol, so a display symbol reused
    across kinds (warehouse shop/structure) is named, never
    silently merged or double-counted as one entry.
    """
    rows = _catalog_all_rows()
    by_symbol: dict[str, list[str]] = {}
    for row in rows:
        by_symbol.setdefault(row["symbol"], []).append(row["id"])
    help_commands = [e["command"] for e in _help_entries()]
    problems = []
    if len(rows) != CATALOG_COUNTS["total"]:
        problems.append("catalog total does not reconcile")
    if len({r["id"] for r in rows}) != len(rows):
        problems.append("canonical catalog ids are not unique")
    if sorted(help_commands) != sorted(FLOOR_COMMANDS):
        problems.append("help census does not reconcile "
                        "with floor commands")
    return {"counts": dict(CATALOG_COUNTS),
            "total": len(rows),
            "unique_canonical_ids":
                len({r["id"] for r in rows}),
            "duplicate_symbols": [
                {"symbol": symbol, "canonical_ids": ids}
                for symbol, ids in sorted(by_symbol.items())
                if len(ids) > 1],
            "commands": len(FLOOR_COMMANDS),
            "help_entries": len(help_commands),
            "problems": problems,
            "complete": not problems, "silent_drops": 0}


def catalog_rows(query: str = "", page: int = 1, limit: int = 20):
    """Strict catalog page; garbage raises bad_input by field.

    No clamping and no echo of the offending value.  Internal
    shop/support callers pass only a text query and defaults.
    """
    if not isinstance(query, str) or len(query) > 64 or any(
            ord(c) < 32 for c in query):
        raise ValueError(
            "bad_input: query must be <=64 printable chars")
    if _CATALOG_SECRET.search(query):
        raise ValueError(
            "bad_input: secret-shaped query refused, "
            "not echoed")
    for label, raw, cap in (("page", page, 10000),
                            ("limit", limit, 50)):
        if isinstance(raw, bool) or not isinstance(
                raw, (int, float)) or (
                isinstance(raw, float)
                and (raw != raw or raw in (
                    float("inf"), float("-inf"))
                     or raw != int(raw))):
            raise ValueError(
                f"bad_input: {label} must be a whole number")
        if int(raw) < 1 or int(raw) > cap:
            raise ValueError(
                f"bad_input: {label} must be 1..{cap} — "
                "refused, not clamped")
    page, limit = int(page), int(limit)
    rows = _catalog_all_rows()
    q = query.strip().lower()
    if q:
        rows = [r for r in rows
                if q in r["id"].lower()
                or q in r["symbol"].lower()]
    total = len(rows); start = (page-1)*limit
    return rows[start:start+limit], total


def dynamic_help() -> str:
    return ("🆘 Devon help\nCommands: "
            + ", ".join("."+c for c in FLOOR_COMMANDS)
            + f"\nCatalog: {CATALOG_COUNTS}"
            + "\n.shop catalog <search> · .crypto catalog · "
              ".support help")

_ARMOURY_NAMES = ["Street Kit", "Omega Singularity Command Arsenal"]
_BAIL = 500_000  # 5000 diamonds in Septorch; coins here, named
_COOLDOWNS = {"rob": 60, "clash": 1800, "bankheist": 3600,
              "shoot": 60}
_LOCKDOWN_BLOCKED = ("rob", "clash", "bankheist", "shoot", "nuke")


_ICU_SECONDS = 20 * 60
_ICU_BILL = 4  # diamonds in Septorch; coins here, named
_MAX_LEVERAGE = 5


def _live_prices() -> dict[str, float]:
    ids = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana",
           "BNB": "binancecoin", "DOGE": "dogecoin"}
    url = ("https://api.coingecko.com/api/v3/simple/price?ids="
           + ",".join(ids.values()) + "&vs_currencies=usd")
    req = urllib.request.Request(
        url, headers={"User-Agent": "devon-arena/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode())
    out = {sym: float(data[cid]["usd"])
           for sym, cid in ids.items() if cid in data}
    fx_url = ("https://api.frankfurter.app/latest?from=USD"
              "&to=EUR,GBP,JPY,NGN")
    req = urllib.request.Request(
        fx_url, headers={"User-Agent": "devon-arena/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        fx = json.loads(resp.read().decode())["rates"]
    out["EURUSD"] = 1.0 / float(fx["EUR"])
    out["GBPUSD"] = 1.0 / float(fx["GBP"])
    out["USDJPY"] = float(fx["JPY"])
    out["_NGN"] = float(fx["NGN"])
    # Equities via Stooq free CSV (no key): LIVE when it answers.
    try:
        syms = {"AAPL": "aapl.us", "MSFT": "msft.us",
                "AMZN": "amzn.us", "NVDA": "nvda.us",
                "TSLA": "tsla.us", "SPX": "^spx"}
        url = ("https://stooq.com/q/l/?s="
               + ",".join(syms.values())
               + "&f=sd2t2ohlcv&h&e=csv")
        req = urllib.request.Request(
            url, headers={"User-Agent": "devon-arena/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            rows = resp.read().decode().strip().splitlines()[1:]
        by_code = {v.upper(): k for k, v in syms.items()}
        for row in rows:
            parts = row.split(",")
            if len(parts) >= 7 and parts[0].upper() in by_code:
                try:
                    close = float(parts[6])
                except ValueError:
                    continue
                if close > 0:
                    out[by_code[parts[0].upper()]] = close
    except Exception:  # noqa: BLE001 - board labels cached/dead
        pass
    # NGX: Stooq Nigerian listings when available; absence is
    # honest CACHED/unavailable at the board, never invented.
    try:
        syms = {"MTNN": "mtnn.ng", "GTCO": "gtco.ng",
                "ZENITH": "zenithbank.ng", "DANGCEM": "dangcem.ng"}
        url = ("https://stooq.com/q/l/?s="
               + ",".join(syms.values())
               + "&f=sd2t2ohlcv&h&e=csv")
        req = urllib.request.Request(
            url, headers={"User-Agent": "devon-arena/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            rows = resp.read().decode().strip().splitlines()[1:]
        by_code = {v.upper(): k for k, v in syms.items()}
        for row in rows:
            parts = row.split(",")
            if len(parts) >= 7 and parts[0].upper() in by_code:
                try:
                    close = float(parts[6])
                except ValueError:
                    continue
                if close > 0:
                    out[by_code[parts[0].upper()]] = close
    except Exception:  # noqa: BLE001
        pass
    return out


MATH_LADDER = {
    "easy": {"seconds": 30, "reward": 1000, "xp": 50,
             "attempts": 3},
    "medium": {"seconds": 45, "reward": 5000, "xp": 150,
               "attempts": 3},
    "hard": {"seconds": 60, "reward": 25000, "xp": 600,
             "attempts": 3},
    "impossible": {"seconds": 90, "reward": 100000, "xp": 2500,
                   "attempts": 3},
}


def _math_roll(*parts) -> float:
    digest = hashlib.sha256(
        ":".join(str(x) for x in parts).encode()).hexdigest()
    return int(digest[:12], 16) / float(16 ** 12)


def math_question(difficulty: str, member: str,
                  now: float) -> dict[str, Any]:
    """Deterministic challenge: category, question, answer,
    worked explanation (shown only after the table closes)."""
    diff = difficulty if difficulty in MATH_LADDER else "medium"
    r = lambda tag, lo, hi: lo + int(  # noqa: E731
        _math_roll(diff, member, now, tag) * (hi - lo + 1))
    cats = {
        "easy": ["arithmetic", "percentage"],
        "medium": ["arithmetic", "percentage", "geometric"],
        "hard": ["quadratic sequence", "modular arithmetic",
                 "algebra", "geometric"],
        "impossible": ["Olympiad Quadratic Sequence",
                       "Olympiad Modular Arithmetic",
                       "Olympiad Geometric Sequence",
                       "Olympiad Algebra"],
    }[diff]
    cat = cats[r("cat", 0, len(cats) - 1)]
    if "Quadratic" in cat or cat == "quadratic sequence":
        a, d1, step = r("a", 3, 20), r("d", 4, 14), r("s", 2, 6)
        terms, cur, d = [], a, d1
        for _ in range(5):
            terms.append(cur)
            cur += d
            d += step
        return {"category": cat, "answer": cur,
                "question": ("Find the 6th term (?) in the "
                             "sequence: " + ", ".join(
                                 map(str, terms)) + ", ?"),
                "explanation": (
                    f"Differences rise by {step} each time; "
                    f"next difference is {d}, so "
                    f"{terms[-1]} + {d} = {cur}.")}
    if "Modular" in cat or cat == "modular arithmetic":
        a, b, c, m = r("a", 12, 29), r("b", 40, 89), \
            r("c", 18, 59), r("m", 13, 29)
        ans = (a ** 3 + b * c) % m
        return {"category": cat, "answer": ans,
                "question": (f"Compute the exact remainder: "
                             f"({a}³ + {b} × {c}) mod {m} = ?"),
                "explanation": (
                    f"{a}³ + {b}×{c} = {a ** 3 + b * c}; "
                    f"mod {m} leaves {ans}.")}
    if "Geometric" in cat or cat == "geometric":
        a, ratio = r("a", 2, 9), r("r", 2, 4)
        terms = [a * ratio ** i for i in range(5)]
        ans = a * ratio ** 5
        return {"category": cat, "answer": ans,
                "question": ("Find the 6th term (?) in the "
                             "sequence: " + ", ".join(
                                 map(str, terms)) + ", ?"),
                "explanation": (
                    f"Each term multiplies by {ratio}; "
                    f"{terms[-1]} × {ratio} = {ans}.")}
    if "Algebra" in cat or cat == "algebra":
        x, a, b = r("x", 4, 30), r("a", 3, 12), r("b", 5, 60)
        return {"category": cat, "answer": x,
                "question": f"Solve for x: {a}x + {b} = {a * x + b}",
                "explanation": (
                    f"{a}x = {a * x + b} − {b} = {a * x}, "
                    f"so x = {x}.")}
    if cat == "percentage":
        base, pct = r("a", 4, 40) * 100, r("p", 1, 9) * 5
        ans = base * pct // 100
        return {"category": cat, "answer": ans,
                "question": f"What is {pct}% of {base:,}?",
                "explanation": f"{pct}/100 × {base:,} = {ans:,}."}
    a, b = r("a", 12, 99), r("b", 3, 29)
    op = ["+", "−", "×"][r("op", 0, 2)]
    ans = a + b if op == "+" else a - b if op == "−" else a * b
    return {"category": cat, "answer": ans,
            "question": f"{a} {op} {b} = ?",
            "explanation": f"{a} {op} {b} = {ans}."}



def parse_floor_text(text: Any) -> tuple[str, list[str]] | None:
    """Dot-command or NL -> (command, args), or None."""
    raw = str(text or "").strip()
    if not raw:
        return None
    if raw.lower() in ("help", ".help", "catalog", ".catalog"):
        return "support", ["help"]
    if raw.lower().startswith("floor:slots"):
        parts = raw.split(":")[2:]
        return "slots", [p for p in parts if p]
    if raw.lower().startswith("floor:visa"):
        parts = raw.split(":")[2:]
        return "visa", [p for p in parts if p]
    if raw.lower().startswith("floor:mathgame"):
        parts = raw.split(":")[2:]
        return "mathgame", [x for x in parts if x]
    if raw.lower().startswith("floor:appeal"):
        parts = raw.split(":")[2:]
        return "appeal", [p for p in parts if p]
    if raw.lower().startswith("floor:vote:"):
        parts = raw.split(":")[2:]
        return "vote", [p for p in parts if p]
    if raw.lower().startswith(("floor:safe", "floor:vault")):
        parts = raw.split(":")[2:]
        return "safe", [p for p in parts if p]
    if raw.startswith("."):
        parts = raw[1:].split()
        if parts:
            if parts[0].lower() == "mod":
                return "apk", parts[1:] + ["mod"]
            verb = FLOOR_ALIASES.get(parts[0].lower(),
                                     parts[0].lower())
            if verb in ("campaign", "endorse"):
                return "pres", [verb] + parts[1:]
            if verb in FLOOR_COMMANDS:
                return verb, parts[1:]
        return None
    low = raw.lower()
    if re.fullmatch(r"-?\d+", low):
        return "answer", [low]
    m = re.search(r"\bmath(?:s)?\s+challenge\s*"
                  r"(easy|medium|hard|impossible)?", low)
    if m:
        return "mathgame", [m.group(1)] if m.group(1) else []
    if low in ("math leaderboard", "mathboard"):
        return "mathboard", []
    m = re.search(
        r"\b(buy|long)\s+(\w+)(?:\s+with)?\s+([\d,]+[km]?)"
        r"(?:\s+at)?\s*(\d+(?:\.\d+)?x)?", low)
    if m and (m.group(2) in _ALIASES
              or m.group(2).upper() in ASSETS):
        sym = _ALIASES.get(m.group(2), m.group(2).upper())
        args = [sym, m.group(3).replace(",", "")]
        if m.group(4):
            args.append(m.group(4))
        return "buycrypto", args
    m = re.search(r"\bshort\s+(\w+)\s+([\d,]+[km]?)"
                  r"\s*(\d+(?:\.\d+)?x)?", low)
    if m and (m.group(1) in _ALIASES
              or m.group(1).upper() in ASSETS):
        sym = _ALIASES.get(m.group(1), m.group(1).upper())
        args = ["short", sym, m.group(2).replace(",", "")]
        if m.group(3):
            args.append(m.group(3))
        return "trade", args
    if re.search(r"\bnuke\b.*\b(group|chat|everyone|them)\b", low) \
            or low in ("nuke", "launch the nuke", "detonate"):
        return "nuke", []
    m = re.search(r"\bhire\s+(\d+)\s+(\w+)", low)
    if m:
        unit = _UNIT_ALIASES.get(m.group(2), m.group(2))
        if unit in UNITS:
            return "hire", [unit, m.group(1)]
    m = re.search(r"\bclash\s+(?:with\s+)?(@\S+)", raw)
    if m:
        return "clash", [m.group(1)]
    if re.search(r"\b(bank\s*heist|rob\s+the\s+bank)\b", low):
        return "bankheist", []
    if re.search(r"\b(military|army|forces)\b.*\b(hq|status|show)?\b",
                 low) and low.split()[0] in (
            "military", "army", "show", "open", "check"):
        return "military", []
    m = re.search(r"\bbuild\s+(?:a\s+|an\s+)?(\w+)"
                  r"(?:\s+on)?\s+([A-Za-z]{2}-\d+|all|\d+)?", raw)
    if m and (_STRUCT_ALIASES.get(m.group(1).lower(),
                                  m.group(1).lower())
              in STRUCTURES):
        struct = _STRUCT_ALIASES.get(m.group(1).lower(),
                                     m.group(1).lower())
        target = (m.group(2).upper() if m.group(2)
                  and "-" in m.group(2) else m.group(2))
        return "build", [struct] + ([target] if target else [])
    if re.search(r"\bpay\s+(my\s+)?(property\s+)?tax\b", low):
        return "paytax", ["all"]
    if re.search(r"\b(show|view|open|check)\b.*\b(lands|plots|"
                 r"properties)\b", low) or low in (
            "my lands", "my plots"):
        return "lands", []
    if re.search(r"\bcollect\s+(rent|proceeds)\b", low):
        return "rent", []
    m = re.search(r"\b(?:spin\s+)?slots?\s+([\d,]+[km]?)\b", low)
    if m:
        return "slots", [m.group(1).replace(",", "")]
    if low in ("slots odds", "slot odds", "slots payout"):
        return "slotodds", []
    if re.search(r"\b(show|open|check|my)\b.*\bpassport\b",
                 low) or low == "passport":
        return "passport", []
    m = re.search(r"\b(?:apply\s+(?:for\s+)?)?visa\s+"
                  r"(?:for\s+)?(\w+)(\s+confirm)?", low)
    if m and (_EMBASSY_ALIASES.get(m.group(1), m.group(1))
              in EMBASSY):
        dest = _EMBASSY_ALIASES.get(m.group(1), m.group(1))
        return "visa", [dest] + (["confirm"] if m.group(2)
                                 else [])
    m = re.search(r"\bappeal\s+(\w+)", low)
    if m and (_EMBASSY_ALIASES.get(m.group(1), m.group(1))
              in EMBASSY):
        return "appeal", [_EMBASSY_ALIASES.get(m.group(1),
                                               m.group(1))]
    if re.search(r"\bembassy\b", low):
        m = re.search(r"embassy\s+(\w+)", low)
        if m and (_EMBASSY_ALIASES.get(m.group(1), m.group(1))
                  in EMBASSY):
            return "embassy", [_EMBASSY_ALIASES.get(
                m.group(1), m.group(1))]
        return "embassy", []
    m = re.search(r"\brun for president\b\s*(.*)", raw, re.I)
    if m:
        return "pres", ["run"] + m.group(1).split()
    m = re.search(r"\brun for governor(?: of)?\s+(\w+)\b\s*(.*)",
                  raw, re.I)
    if m and m.group(1).lower() in STATES:
        return "gov", (["run", m.group(1).lower()]
                       + m.group(2).split())
    m = re.search(r"\bvote for\s+(@?\S+)(?:\s+for president)?\b",
                  raw, re.I)
    if m:
        return "vote", ["pres", m.group(1).lstrip("@")]
    m = re.search(r"\bendorse\s+(@?\S+)", raw, re.I)
    if m:
        return "pres", ["endorse", m.group(1).lstrip("@")]
    m = re.search(r"\bcampaign\s+(rally|ad|townhall)\b", low)
    if m:
        return "pres", ["campaign", m.group(1)]
    if re.search(r"\bimpeach\b.*\bpresident\b", low):
        return "impeach", ["pres"]
    m = re.search(r"\breferendum\s+(yes|no)\b", low)
    if m:
        return "referendum", [m.group(1)]
    if low in ("election results", "voting centre",
               "voting center", "elections"):
        return "pres", []
    if low in ("beg for money", "beg"):
        return "beg", []
    if low in ("claim daily", "daily reward"):
        return "daily", []
    if low in ("show help", "help menu", "commands"):
        return "help", []
    if re.search(r"\b(web|online)\s+dashboard\b", low):
        return "webdashboard", []
    if re.search(r"\b(my\s+)?dashboard\b", low):
        return "dashboard", []
    m = re.search(r"\bbuy\s+(?:a\s+)?bot\s*(\w+)?", low)
    if m:
        return "buybot", [m.group(1)] if m.group(1) else []
    m = re.search(r"\bredeem\s+(\S+)", raw)
    if m:
        return "redeem", [m.group(1)]
    if re.search(r"\bland\s*map\b|\bmap\s+my\s+land\b", low):
        return "landmap", []
    m = re.search(r"\bprovision\s+(yt-?dlp|apktool)\b", low)
    if m:
        return "provision", [m.group(1).replace("ytdlp", "yt-dlp")]
    if re.search(r"\b(make|forge|create)\b.*\bmod\b", low) \
            or low in ("modmake", "forge"):
        parts = raw.split()
        return "modmake", [p for p in parts
                           if p.lower().endswith(".apk")]
    m = re.search(r"\bmod\s+(?:apk\s+)?([\w .+-]+)", low)
    if low.startswith("mod ") and m:
        return "apk", m.group(1).split() + ["mod"]
    m = re.search(r"\bheist\s+(?:in\s+)?(\w+)", low)
    if m and m.group(1) in HEIST_CITIES:
        return "heist", [m.group(1)]
    if re.search(r"\b(pay|clear)\b.*\b(taxes|fines)\b", low):
        return "taxes", []
    m = re.search(r"\btravel\s+(?:to\s+)?(\w+)", low)
    if m and m.group(1) in STATES:
        return "travel", [m.group(1)]
    if low.startswith("support "):
        return "support", raw.split()[1:]
    if low in ("my tickets", "tickets", "show my tickets",
               "floor:tickets"):
        return "tickets", []
    m = re.search(r"\brate\s+(?:ticket\s+)?(sup-\w+)\s+([1-5])\b",
                  low)
    if m:
        return "support", ["rate", m.group(1).upper(),
                           m.group(2)]
    if re.search(r"\b(show|open|check)\b.*\b(shop|market|"
                 r"crypto|portfolio|wallet)\b", low):
        for word in ("shop", "crypto", "portfolio", "wallet"):
            if word in low:
                return word, []
    return None


def _amount(raw: Any, all_value: int | None = None) -> int | None:
    """Amount spec: number (k/m ok), or against ``all_value``
    ``all|half|percent`` (``25%`` / ``25 percent``, floored).
    Zero/negative results return as-is so callers refuse them
    loudly instead of silently succeeding."""
    text = str(raw or "").strip().lower().replace(",", "") \
        .replace("₦", "")
    if all_value is not None:
        if text == "all":
            return int(all_value)
        if text == "half":
            return int(all_value) // 2
        pct = None
        if text.endswith("%"):
            pct = text[:-1].strip()
        elif text.endswith("percent"):
            pct = text[:-len("percent")].strip()
        if pct is not None:
            try:
                value = float(pct)
            except ValueError:
                return None
            if value <= 0 or value > 100:
                return None
            return int(int(all_value) * value // 100)
    mult = 1
    if text.endswith("k"):
        mult, text = 1_000, text[:-1]
    elif text.endswith("m"):
        mult, text = 1_000_000, text[:-1]
    try:
        return int(float(text) * mult)
    except ValueError:
        return None


def _menu(title: str, rows: list[dict[str, str]]) -> dict[str, Any]:
    """One model -> WhatsApp list + Telegram inline + numbered."""
    return {
        "whatsapp": {"type": "list", "title": title,
                     "button": "Quick Buy",
                     "sections": [{"title": title, "rows": [
                         {"id": r["id"], "title": r["label"],
                          "description": r.get("blurb", "")}
                         for r in rows]}]},
        "telegram": {"inline_keyboard": [[
            {"text": r["label"], "callback_data": r["id"]}]
            for r in rows]},
        "numbered": [f"{i + 1}. {r['label']}"
                     for i, r in enumerate(rows)],
    }


class Floor:
    """Per-tenant Devon floor state + dispatch."""

    def __init__(self, data_dir: Path | str, *,
                 price_fn: Callable[[], dict[str, float]] | None
                 = None,
                 ngn_fn: Callable[[], float] | None = None,
                 cache_ttl: float = 60.0,
                 score_fn: Callable[[str], Any] | None = None,
                 feed_fn: Callable[[str, str], Any] | None
                 = None,
                 economy: Any = None,
                 bank_gate: Any = None,
                 bridge_executor: Callable | None = None) -> None:
        self.data_dir = Path(data_dir)
        self._price_fn = price_fn or _live_prices
        self._cacheable = price_fn is None
        self._ngn_fn = ngn_fn
        self._cache_ttl = cache_ttl
        self._cache: tuple[float, dict[str, float]] | None = None
        self._last_good: tuple[float, dict[str, float]] | None = None
        self._lock = threading.RLock()
        self._score_fn = score_fn
        self._feed_fn = feed_fn
        self._economy = economy
        # One-bank-rule gate (clean-money deposit / frozen
        # withdraw), hub/binding-wired like empire's.
        self.bank_gate = bank_gate
        self._bridge_executor = bridge_executor

    def bind_economy(self, economy: Any,
                     bank_gate: Any = None) -> None:
        """Unify floor pocket AND Personal Vault bank onto
        the canonical GroupEconomy ledger: bound dispatch
        migrates legacy floor balances exactly once, syncs
        every player's wallet+bank mirrors from the ledger,
        and journals exact account deltas back through the
        one bank door.  No second floor money supply."""
        if self._economy is not None and economy is not None \
                and self._economy is not economy:
            raise ValueError("floor already bound to another "
                             "economy")
        self._economy = economy
        if bank_gate is not None:
            self.bank_gate = bank_gate

    @property
    def bound(self) -> bool:
        return self._economy is not None

    def _canonical_sync(self, tenant: str, state: dict,
                        member: str) -> dict[str, int]:
        """Migrate legacy floor balances once, release held
        vault claims, sync all mirrors; return baseline."""
        from ..community.group_economy import (
            canonical_member_key)
        eco = self._economy
        th = hashlib.sha256(
            str(tenant).encode()).hexdigest()[:16]
        if not state.get("canonical_migrated"):
            shortfall = {}
            for name, pl in sorted(
                    state["players"].items()):
                self._fold_safe(pl)
                key = canonical_member_key(name)
                for label, account, amount in (
                        (f"wallet:{key}", key,
                         int(pl.get("wallet") or 0)),
                        (f"bank:{key}", f"bank:{key}",
                         int(pl.get("bank") or 0))):
                    if amount > 0:
                        if label.startswith("bank:") and \
                                eco.bank_blacklist(
                                    tenant, key) is not None:
                            op = (f"floor:migrate:{th}:"
                                  f"held:{key}")
                            if not eco.receipt_exists(
                                    tenant, op, 1):
                                eco.convert_credit(
                                    tenant, "", amount,
                                    "floor legacy vault "
                                    "migration (held)",
                                    ref="arena:floor:migrate",
                                    op_id=op)
                            pl["vault_held"] = int(
                                pl.get("vault_held") or 0) \
                                + amount
                        else:
                            op = f"floor:migrate:{th}:{label}"
                            if not eco.receipt_exists(
                                    tenant, op, 1):
                                eco.convert_credit(
                                    tenant, account, amount,
                                    "floor legacy balance "
                                    "migration",
                                    ref="arena:floor:migrate",
                                    op_id=op)
                    elif amount < 0:
                        shortfall[label] = amount
            if shortfall:
                state["canonical_shortfall"] = shortfall
            state["canonical_migrated"] = True
        # Release held vault claims when blacklist lifts.
        for name, pl in state["players"].items():
            held = int(pl.get("vault_held") or 0)
            if held > 0:
                key = canonical_member_key(name)
                try:
                    moved = eco.treasury_to_bank_vault(
                        tenant, key, held,
                        op_id=f"floor:held-release:{th}:"
                              f"{key}:{held}")
                except Exception:  # noqa: BLE001 - held
                    moved = False
                if moved:
                    pl["vault_held"] = 0
        balances = {str(k): int(v) for k, v in
                    eco.balances(tenant).items()}
        baseline: dict[str, int] = {}
        for name, pl in state["players"].items():
            self._fold_safe(pl)
            key = canonical_member_key(name)
            pl["wallet"] = balances.get(key, 0)
            pl["bank"] = balances.get(f"bank:{key}", 0)
            baseline[key] = pl["wallet"]
            baseline[f"bank:{key}"] = pl["bank"]
        return baseline

    def _canonical_journal(self, tenant: str, state: dict,
                           baseline: dict[str, int],
                           command: str, op_id: Any,
                           now: float, actor: str) -> None:
        from ..community.group_economy import (
            canonical_member_key)
        from .empire import journal_account_deltas
        deltas: dict[str, int] = {}
        for name, pl in state["players"].items():
            key = canonical_member_key(name)
            deltas[key] = int(pl.get("wallet") or 0) \
                - baseline.get(key, 0)
            deltas[f"bank:{key}"] = int(pl.get("bank") or 0) \
                - baseline.get(f"bank:{key}", 0)
        journal_account_deltas(
            self._economy, tenant, deltas,
            op_id=f"floor:{op_id or now}:{command}",
            reason=f"floor {command}",
            actor=canonical_member_key(actor))
        self._canonical_sync(tenant, state, actor)

    def _bank_refusal(self, tenant: str, member: str,
                      verb: str, amount: int,
                      now: float) -> str:
        """One bank rule at the floor door: canonical deposit
        blacklist + wired clean/frozen gate.  '' = allowed."""
        from ..community.group_economy import (
            canonical_member_key)
        key = canonical_member_key(member)
        if verb == "deposit" and self._economy is not None:
            active = self._economy.bank_blacklist(
                tenant, key, now=now)
            if active is not None:
                return ("🚫 Personal Vault deposit blacklist "
                        f"under case {active['case_id']} "
                        f"until {active['until']}; nothing "
                        "moved.")
        if self.bank_gate is not None:
            refusal = self.bank_gate(tenant, key, verb, amount)
            if refusal:
                return str(refusal.get("reply")
                           or refusal.get("reason")
                           or "bank refusal")
        return ""

    # ── state ────────────────────────────────────────────────
    def _path(self, tenant: str) -> Path:
        stem = hashlib.sha256(
            str(tenant).encode()).hexdigest()[:24]
        return self.data_dir / stem / "floor.json"

    def _load(self, tenant: str) -> dict[str, Any]:
        path = self._path(tenant)
        if path.exists():
            try:
                data = json.loads(path.read_text("utf-8"))
                if isinstance(data, dict):
                    data.setdefault("players", {})
                    data.setdefault("tickets", [])
                    data.setdefault("receipts", {})
                    data.setdefault("demand", {})
                    data.setdefault("lockdown", {})
                    data.setdefault("council_pool", 0)
                    data.setdefault("plot_seq", {})
                    data.setdefault("rain", {})
                    data.setdefault("works", [])
                    data.setdefault("votes", {})
                    data.setdefault("nightshield", {})
                    data.setdefault("council", {"seats": 6})
                    data.setdefault("season", 3)
                    data.setdefault("badwords", [])
                    data.setdefault("antibadword", False)
                    data.setdefault("antigames", False)
                    data.setdefault("clan", {"shield": False,
                                             "heat": 0})
                    data.setdefault("bounty_pool", 0)
                    data.setdefault("jackpot_pool", 1000000)
                    data.setdefault("kingmaker", {})
                    data.setdefault("view_once", {})
                    data.setdefault("bridge_queue", [])
                    data.setdefault("anti", {})
                    data.setdefault("council_ledger", [])
                    data.setdefault("council_proposals", [])
                    data.setdefault("federal_tax_rate", 0.05)
                    data.setdefault("tax_votes", {})
                    data.setdefault("president", None)
                    data.setdefault("bot_entitlement", {})
                    data.setdefault("elections", {})
                    data.setdefault("governors", {})
                    data.setdefault("state_tax_rates", {})
                    return data
            except (OSError, ValueError):
                pass
        return {"players": {}, "tickets": [], "receipts": {},
                "demand": {}, "lockdown": {},
                "council_pool": 0, "plot_seq": {}, "rain": {},
                "works": [], "votes": {}, "nightshield": {},
                "council": {"seats": 6}, "season": 3,
                "badwords": [], "antibadword": False,
                "antigames": False,
                "clan": {"shield": False, "heat": 0},
                "bounty_pool": 0, "jackpot_pool": 1000000,
                "kingmaker": {}, "view_once": {},
                "bridge_queue": [], "anti": {},
                "council_ledger": [], "council_proposals": [],
                "federal_tax_rate": 0.05, "tax_votes": {},
                "president": None, "bot_entitlement": {},
                "elections": {}, "governors": {},
                "state_tax_rates": {}}

    def _save(self, tenant: str, state: dict[str, Any]) -> None:
        path = self._path(tenant)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)

    @staticmethod
    def _player(state: dict[str, Any], member: str) -> dict:
        player = state["players"].setdefault(str(member), {
            "wallet": 0, "bank": 0, "safe": 0, "items": {},
            "positions": [], "land": {}, "estates": [],
            "insurance_claims": 0, "bunker_hp": 0,
            "in_bunker": False, "icu_until": 0.0,
            "rent_last": 0.0, "vest_hits": 0,
            "bodyguard_hits": 0, "ammo": 0, "jailed_until": 0.0,
            "forces": {}, "arsenal": {}, "armoury_level": 0,
            "upkeep_last": 0.0,
            "clash": {"wins": 0, "losses": 0, "looted": 0,
                      "lost": 0},
            "cooldowns": {}, "watchlist_until": 0.0,
            "deposit_blacklist_until": 0.0, "busts": 0,
            "frozen": False, "plots": [],
            "property_tax_due": 0, "tax_due_since": 0.0,
        })
        for key, default in (
                ("forces", {}), ("arsenal", {}),
                ("armoury_level", 0), ("upkeep_last", 0.0),
                ("clash", {"wins": 0, "losses": 0, "looted": 0,
                           "lost": 0}),
                ("cooldowns", {}), ("watchlist_until", 0.0),
                ("deposit_blacklist_until", 0.0), ("busts", 0),
                ("frozen", False), ("plots", []),
                ("property_tax_due", 0),
                ("tax_due_since", 0.0), ("registered", False),
                ("last_daily", 0.0), ("last_weekly", 0.0),
                ("checkin_day", -1), ("streak", 0),
                ("job", None), ("job_level", 1), ("debt", 0),
                ("spouse", None), ("proposal_from", None),
                ("children", []), ("bond", 0),
                ("passport_level", 0), ("visas", []),
                ("location", "nigeria"), ("fleet", []),
                ("home_state", None), ("location_state", None),
                ("torch_pass", False), ("fbi_fines", 0),
                ("heat", 0),
                ("shards", 0), ("xp", 0),
                ("slot_streak", 0), ("slot_spins", 0),
                ("passport_doc", None), ("visa_records", {}),
                ("stamps", []), ("travel_history", []),
                ("dual_citizenship", [])):
            player.setdefault(key, default)
        for key in ("wallet", "bank", "safe"):
            player.setdefault(key, 0)
        player.setdefault("items", {})
        Floor._fold_safe(player)
        return player

    @staticmethod
    def _fold_safe(player: dict) -> int:
        """Lazy-fold the legacy Ìpamọ Safe duplicate into the
        bank Personal Vault, exactly once per naira: the safe
        bucket is zeroed as it credits the vault, the bought
        safe item leaves inventory, and a one-time notice is
        queued for the owner's next wallet/vault view.  Runs
        on every _player touch (actor and targets alike), so
        no hostile path ever sees an unfolded duplicate."""
        amount = int(player.get("safe") or 0)
        if amount:
            player["bank"] = int(player.get("bank") or 0) + amount
            player["safe"] = 0
            player["safe_folded"] = int(
                player.get("safe_folded") or 0) + amount
            player["safe_fold_notice"] = int(
                player.get("safe_fold_notice") or 0) + amount
        if isinstance(player.get("items"), dict):
            player["items"].pop("safe", None)
        return amount

    @staticmethod
    def _fold_notice(player: dict) -> str:
        amount = int(player.get("safe_fold_notice") or 0)
        if not amount:
            return ""
        player["safe_fold_notice"] = 0
        return (f"\n🔐 Legacy Ìpamọ Safe ₦{amount:,} folded "
                "into your Personal Vault (exactly once) — "
                ".safe now opens the vault.")

    def _prices(self, now: float) -> tuple[dict[str, float],
                                            float]:
        prices, ngn, _fresh = self._prices_fresh(now)
        return prices, ngn

    def _prices_fresh(self, now: float):
        """(prices, ngn, freshness) — live, or cached with age
        in freshness tuple, or raise when never fetched."""
        if self._cacheable and self._cache and now - self._cache[0] < self._cache_ttl:
            prices = self._cache[1]
            fresh = ("live", 0.0)
        else:
            try:
                prices = self._price_fn()
            except Exception:
                if self._last_good is None:
                    raise
                ts, prices = self._last_good
                fresh = ("cached", now - ts)
            else:
                self._cache = (now, prices)
                self._last_good = (now, prices)
                fresh = ("live", 0.0)
        ngn = self._ngn_fn() if self._ngn_fn else \
            float(prices.get("_NGN") or 0)
        if ngn <= 0:
            raise RuntimeError("NGN rate unavailable")
        return prices, ngn, fresh

    @staticmethod
    def _ok(command: str, reply: str, result: dict | None = None,
            menu: dict | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": True, "command": command,
                               "reply": reply,
                               "result": result or {}}
        if menu:
            out["menu"] = menu
        return out

    @staticmethod
    def _no(command: str, reply: str,
            menu: dict | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False, "command": command,
                               "reply": reply, "result": {}}
        if menu:
            out["menu"] = menu
        return out

    @staticmethod
    def _vault_menu() -> dict[str, Any]:
        """Personal Vault tap menu; ids dispatch into _cmd_safe
        (the .safe/.vault alias).  Legacy floor:safe:* button
        ids in old chats still dispatch the same verbs."""
        return _menu(f"🔐 {VAULT_LABEL}", [
            {"id": "floor:vault:deposit:all",
             "label": "Deposit All"},
            {"id": "floor:vault:deposit:half",
             "label": "Deposit Half"},
            {"id": "floor:vault:withdraw:all",
             "label": "Withdraw All"},
            {"id": "floor:vault:withdraw:half",
             "label": "Withdraw Half"},
            {"id": "floor:vault:statement",
             "label": "Statement"}])

    _safe_menu = _vault_menu

    @staticmethod
    def _vault_reply(player, moved: int = 0,
                     verb: str = "statement") -> str:
        head = (f"🔐 {VAULT_LABEL} statement"
                if verb == "statement" else
                f"🔐 {'Locked' if verb == 'deposit' else 'Withdrew'}"
                f" ₦{moved:,}"
                + (" in " + VAULT_LABEL if verb == "deposit"
                   else f" from {VAULT_LABEL} to your "
                        f"{PURSE_LABEL} pocket"))
        return ("\n".join([
            head,
            f"👛 {PURSE_LABEL} pocket: ₦{player['wallet']:,}",
            f"🔐 Locked in {VAULT_LABEL}: ₦{player['bank']:,}",
            f"🛡️ {VAULT_PROTECTION}",
            "Move money: .vault deposit "
            "<amount|all|half|percent> · .vault withdraw "
            "<amount|all|half|percent> (.safe works too)"])
            + Floor._fold_notice(player))

    _safe_reply = _vault_reply

    # ── dispatch ─────────────────────────────────────────────
    def dispatch(self, tenant: str, member: str, command: str,
                 args: list[str] | None = None, *,
                 role: str = "member", now: float | None = None,
                 op_id: str | None = None) -> dict[str, Any]:
        now = time.time() if now is None else float(now)
        args = list(args or [])
        command = str(command or "").strip().lower().lstrip(".")
        if command.startswith("floor:slots"):
            if not args:
                args = [p for p in command.split(":")[2:] if p]
            command = "slots"
        if command.startswith("floor:mathgame"):
            if not args:
                args = [x for x in command.split(":")[2:] if x]
            command = "mathgame"
        if command.startswith("floor:visa") or \
                command.startswith("floor:appeal"):
            if not args:
                args = [p for p in command.split(":")[2:] if p]
            command = command.split(":")[1]
        if command.startswith("floor:vote"):
            if not args:
                args = [p for p in command.split(":")[2:] if p]
            command = "vote"
        if command in ("campaign", "endorse"):
            command, args = "pres", [command] + args
        if command in ("floor:safe", "floor:vault") or \
                command.startswith(("floor:safe:", "floor:vault:")):
            # Vault button taps (new floor:vault:* and legacy
            # floor:safe:*) dispatch into _cmd_safe with the
            # verb/spec carried by the id itself.
            if not args:
                args = [p for p in command.split(":")[2:] if p]
            command = "safe"
        if command.startswith("floor:") and \
                command.split(":")[1] in FLOOR_COMMANDS:
            if not args:
                args = [p for p in command.split(":")[2:] if p]
            command = command.split(":")[1]
        if command == "mod":
            command, args = "apk", args + ["mod"]
        command = FLOOR_ALIASES.get(command, command)
        with self._lock:
            state = self._load(tenant)
            if op_id and op_id in state["receipts"]:
                out = dict(state["receipts"][op_id])
                out["duplicate"] = True
                return out
            player = self._player(state, member)
            handler = getattr(self, f"_cmd_{command}", None)
            if handler is None:
                return self._no(command,
                                f"unknown floor command {command}")
            if player["icu_until"] > now and command not in (
                    "heal", "treatment", "discharge", "wallet",
                    "support", "tickets", "shop", "crypto",
                    "forex", "stocks", "portfolio", "military",
                    "bail", "lockdown", "patrol", "ngx", "lands",
                    "paytax", "help", "menu", "states", "gov",
                    "lore", "map", "shards", "council",
                    "family", "jobs", "odds", "pres", "vote",
                    "referendum", "impeach", "debate"):
                return self._no(
                    command,
                    "🏥 You are in the ICU — games, trading, "
                    "heists, mining and work are locked while "
                    f"recovering ({int(player['icu_until'] - now)}s "
                    "left). Type .treatment to discharge.")
            if state.get("antigames") and \
                    command in _GAME_COMMANDS:
                return self._no(
                    command, "🎮 antigames is ON — games "
                    "locked by admin (.antigames off)")
            gate = self._gates(state, player, command, now)
            if gate is not None:
                self._save(tenant, state)
                return gate
            _eco_before = None
            if self._economy is not None:
                _eco_before = self._canonical_sync(
                    tenant, state, member)
                player = self._player(state, member)
            self._dispatch_tenant = tenant
            out = handler(state, player, member, args, role=role,
                          now=now)
            if self._economy is not None:
                # Journal even on refusal: a handler that moved
                # money then refused must not fork mirrors from
                # the ledger.  Zero deltas journal nothing.
                self._canonical_journal(
                    tenant, state, _eco_before or {}, command,
                    op_id, now, member)
                player = self._player(state, member)
            if out.get("ok") and command in _COOLDOWNS:
                player["cooldowns"][command] = \
                    now + _COOLDOWNS[command]
            if op_id and out.get("ok"):
                state["receipts"][op_id] = {
                    k: out[k] for k in ("ok", "command", "reply",
                                        "result", "menu")
                    if k in out}
                if len(state["receipts"]) > 2000:
                    state["receipts"] = dict(
                        list(state["receipts"].items())[-1000:])
            self._save(tenant, state)
            return out

    # ── admin / wallet ───────────────────────────────────────
    def _cmd_grant(self, state, player, member, args, *, role,
                   now):
        if role not in ("group_owner", "group_admin",
                        "admin", "owner"):
            return self._no("grant", "admin only")
        amount = _amount(args[0]) if args else None
        if not amount or amount <= 0:
            return self._no("grant", "usage: grant <amount>")
        player["wallet"] += amount
        return self._ok("grant", f"🪙 +₦{amount:,} wallet "
                        f"₦{player['wallet']:,}",
                        {"wallet": player["wallet"]})

    def _cmd_wallet(self, state, player, member, args, *, role,
                    now):
        result = {"wallet": player["wallet"],
                  "pocket": player["wallet"],
                  "purse": player["wallet"],
                  "bank": player["bank"],
                  "vault": player["bank"],
                  "safe": player["bank"],
                  "locked": player["bank"],
                  "safe_folded": int(
                      player.get("safe_folded") or 0),
                  "personal_vault": player["bank"],
                  "canonical": self._economy is not None,
                  "vault_held": int(
                      player.get("vault_held") or 0),
                  "total": player["wallet"] + player["bank"],
                  "land_plots": sum(player["land"].values()),
                  "insurance_claims":
                      player["insurance_claims"],
                  "icu_until": player["icu_until"]}
        return self._ok(
            "wallet",
            f"👛 {PURSE_LABEL} pocket (wallet) "
            f"₦{player['wallet']:,} · 🔐 {VAULT_LABEL} locked "
            f"₦{player['bank']:,} · "
            f"🌍 Land {result['land_plots']} plots"
            + self._fold_notice(player),
            result, menu=_menu("Wallet", [
                {"id": "floor:vault:deposit:all",
                 "label": "🏦 Deposit All"},
                {"id": "floor:vault:withdraw:all",
                 "label": "💸 Withdraw All"},
                {"id": "floor:vault:statement",
                 "label": f"🔐 {VAULT_LABEL}"},
                {"id": "floor:shop", "label": "🛒 Shop"},
                {"id": "floor:crypto", "label": "🪙 Crypto"}]))

    def _cmd_deposit(self, state, player, member, args, *, role,
                     now):
        amount = _amount(" ".join(args), player["wallet"]) \
            if args else None
        if not amount or amount <= 0 \
                or amount > player["wallet"]:
            return self._no(
                "deposit",
                "deposit <amount|all|half|percent> within "
                f"{PURSE_LABEL} pocket ₦{player['wallet']:,} "
                "(zero/unknown amounts move nothing)",
                menu=self._vault_menu())
        refusal = self._bank_refusal(
            getattr(self, "_dispatch_tenant", ""), member,
            "deposit", amount, now)
        if refusal:
            return self._no("deposit", refusal,
                            menu=self._vault_menu())
        player["wallet"] -= amount
        player["bank"] += amount
        return self._ok(
            "deposit",
            f"🏦 Deposited ₦{amount:,} · {PURSE_LABEL} pocket "
            f"₦{player['wallet']:,} · 🔐 {VAULT_LABEL} locked "
            f"₦{player['bank']:,}"
            + self._fold_notice(player),
            {"bank": player["bank"], "vault": player["bank"],
             "amount": amount, "moved": amount,
             "wallet": player["wallet"],
             "pocket": player["wallet"],
             "safe": player["bank"],
             "locked": player["bank"]},
            menu=self._vault_menu())

    def _cmd_withdraw(self, state, player, member, args, *,
                      role, now):
        amount = _amount(" ".join(args), player["bank"]) \
            if args else None
        if amount is None or amount <= 0 \
                or amount > player["bank"]:
            return self._no(
                "withdraw",
                "withdraw <amount|all|half|percent> within "
                f"{VAULT_LABEL} ₦{player['bank']:,} "
                "(zero/unknown amounts move nothing)",
                menu=self._vault_menu())
        refusal = self._bank_refusal(
            getattr(self, "_dispatch_tenant", ""), member,
            "withdraw", amount, now)
        if refusal:
            return self._no("withdraw", refusal,
                            menu=self._vault_menu())
        player["bank"] -= amount
        player["wallet"] += amount
        return self._ok(
            "withdraw",
            f"💸 Withdrew ₦{amount:,} · {PURSE_LABEL} pocket "
            f"₦{player['wallet']:,} · 🔐 {VAULT_LABEL} locked "
            f"₦{player['bank']:,}"
            + self._fold_notice(player),
            {"bank": player["bank"], "vault": player["bank"],
             "amount": amount, "moved": amount,
             "wallet": player["wallet"],
             "pocket": player["wallet"],
             "safe": player["bank"],
             "locked": player["bank"]},
            menu=self._vault_menu())

    def _cmd_safe(self, state, player, member, args, *, role,
                  now):
        """Personal Vault alias (.safe/.vault/buttons): one
        locked balance, no buy-a-safe gate.  statement
        (default), deposit/withdraw <amount|all|half|percent>
        move pocket <-> vault exactly like .deposit/.withdraw
        (deposit blacklist included).  Unknown verbs and
        zero/unknown/overdraw amounts refuse by name and move
        nothing; every reply carries pocket + vault, the
        honest protection line and the tap menu.  Exactly-once
        rides dispatch op_id receipts; the legacy safe balance
        already folded into the vault in _player."""
        menu = self._vault_menu()
        verb = args[0].lower() if args else "statement"
        result = {"vault": player["bank"],
                  "bank": player["bank"],
                  "safe": player["bank"],
                  "locked": player["bank"],
                  "wallet": player["wallet"],
                  "pocket": player["wallet"],
                  "purse": player["wallet"],
                  "verb": verb,
                  "safe_folded": int(
                      player.get("safe_folded") or 0),
                  "protection": VAULT_PROTECTION}
        if verb in ("statement", "status", "balance"):
            return self._ok("safe",
                            self._vault_reply(player), result,
                            menu=menu)
        if verb not in ("deposit", "withdraw"):
            return self._no(
                "safe",
                f"🔐 Unknown {VAULT_LABEL} verb {verb!r}. "
                "Usage: .vault [statement|deposit "
                "<amount|all|half|percent>|withdraw "
                "<amount|all|half|percent>] (.safe works too) · "
                f"{PURSE_LABEL} pocket ₦{player['wallet']:,} "
                f"· locked ₦{player['bank']:,} — nothing moved.",
                menu=menu)
        if verb == "deposit" and \
                player["deposit_blacklist_until"] > now:
            return self._no(
                "safe",
                "🚫 Personal Vault deposit blacklist — FBI "
                "sanction, "
                f"{self._fmt_left(player['deposit_blacklist_until'] - now)}"
                " left. Nothing moved.",
                menu=menu)
        available = player["wallet"] if verb == "deposit" \
            else player["bank"]
        amount = _amount(" ".join(args[1:]), available) \
            if len(args) > 1 else None
        if amount is None or amount <= 0 or amount > available:
            where = (f"{PURSE_LABEL} pocket" if verb == "deposit"
                     else f"{VAULT_LABEL} locked")
            return self._no(
                "safe",
                f"🔐 .vault {verb} <amount|all|half|percent> "
                f"within {where} ₦{available:,} "
                "(zero/unknown/overdraw amounts move nothing) "
                f"· pocket ₦{player['wallet']:,} · locked "
                f"₦{player['bank']:,}.",
                menu=menu)
        refusal = self._bank_refusal(
            getattr(self, "_dispatch_tenant", ""), member,
            verb, amount, now)
        if refusal:
            return self._no("safe", refusal, menu=menu)
        if verb == "deposit":
            player["wallet"] -= amount
            player["bank"] += amount
        else:
            player["bank"] -= amount
            player["wallet"] += amount
        result.update({"vault": player["bank"],
                       "bank": player["bank"],
                       "safe": player["bank"],
                       "locked": player["bank"],
                       "wallet": player["wallet"],
                       "pocket": player["wallet"],
                       "purse": player["wallet"],
                       "amount": amount, "moved": amount})
        return self._ok(
            "safe", self._vault_reply(player, amount, verb),
            result, menu=menu)

    # ── exchange ─────────────────────────────────────────────
    def _board(self, market: str, now: float):
        try:
            prices, ngn, (freshness, age) = \
                self._prices_fresh(now)
        except Exception as exc:  # noqa: BLE001 - named refusal
            return self._no(
                market, "📡 Live prices unavailable right now "
                f"({type(exc).__name__}) — not faking a board. "
                "Try again shortly.")
        label = "🟢 LIVE" if freshness == "live" else \
            f"🟡 CACHED ({int(age)}s old — feed down, last " \
            "real prices, not invented)"
        title = "NGX 🇳🇬" if market == "ngx" else market.upper()
        lines = [f"🪙 {title} EXCHANGE — {label}",
                 f"💱 1 USD = ₦{ngn:,.1f} · spot or leveraged "
                 f"long/short up to {_MAX_LEVERAGE}x"]
        rows = []
        shown = 0
        for sym, meta in list(ASSETS.items())[:200]:
            if meta["market"] != market or sym not in prices:
                continue
            shown += 1
            price = prices[sym]
            if meta.get("ngn_priced"):
                lines.append(
                    f"{meta['icon']} {meta['name']} ({sym}) — "
                    f"₦{price:,.2f} · {label}")
                blurb = f"₦{price:,.2f}"
            else:
                lines.append(
                    f"{meta['icon']} {meta['name']} ({sym}) — "
                    f"${price:,.2f} ≈ ₦{price * ngn:,.0f} · "
                    f"{label}")
                blurb = f"${price:,.2f}"
            rows.append({"id": f"floor:buy:{sym}",
                         "label": f"{meta['icon']} Long {sym}",
                         "blurb": blurb})
        if not shown:
            return self._no(
                market, f"📡 {title} prices unavailable — feed "
                "carries none right now, not faking a board.")
        rows += [{"id": "floor:portfolio",
                  "label": "📊 Portfolio"},
                 {"id": "floor:sell:all",
                  "label": "💸 Close all positions"},
                 {"id": "floor:trade",
                  "label": "⚡ Quick Trade"}]
        lines.append("💡 .buycrypto BTC 5000 2x · "
                     ".trade short BTC 5000 2x · .portfolio · "
                     ".sellcrypto all")
        return self._ok(market, "\n".join(lines),
                        {"prices": {k: prices[k] for k in prices
                                    if not k.startswith("_")},
                         "ngn_rate": ngn, "market": market,
                         "freshness": freshness,
                         "cache_age_seconds": age},
                        menu=_menu(f"Quick Trade {market}", rows))

    def _cmd_crypto(self, state, player, member, args, *, role,
                    now):
        return self._board("crypto", now)

    def _cmd_forex(self, state, player, member, args, *, role,
                   now):
        return self._board("forex", now)

    def _cmd_stocks(self, state, player, member, args, *, role,
                    now):
        return self._board("stocks", now)

    def _cmd_ngx(self, state, player, member, args, *, role, now):
        return self._board("ngx", now)

    def _open_position(self, player, side, sym, stake, lev, now):
        sym = _ALIASES.get(str(sym).lower(), str(sym).upper())
        if sym not in ASSETS:
            return self._no("trade", "unknown asset {sym}")
        if lev > _MAX_LEVERAGE or lev < 1:
            return self._no(
                "trade", f"leverage 1x–{_MAX_LEVERAGE}x only")
        if not stake or stake <= 0 or stake > player["wallet"]:
            return self._no("trade",
                            "stake must fit your wallet")
        try:
            prices, _ngn = self._prices(now)
        except Exception:  # noqa: BLE001
            return self._no("trade",
                            "live prices unavailable — refused")
        if sym not in prices:
            return self._no("trade",
                            f"no live price for {sym} — refused")
        player["wallet"] -= stake
        pos = {"id": hashlib.sha256(
                   f"{now}:{sym}:{stake}:{len(player['positions'])}"
                   .encode()).hexdigest()[:10],
               "side": side, "symbol": sym, "stake": stake,
               "leverage": lev, "entry": prices[sym],
               "opened": now}
        player["positions"].append(pos)
        return self._ok(
            "trade",
            f"{'📈 LONG' if side == 'long' else '📉 SHORT'} "
            f"{sym} ₦{stake:,} at {lev:g}x · entry "
            f"${prices[sym]:,.2f} · liquidation "
            f"${prices[sym] * (1 - (1 / lev) * (1 if side == 'long' else -1)):,.4g}",
            {"position": pos, "wallet": player["wallet"]})

    @staticmethod
    def _lev(args: list[str], idx: int) -> float:
        if idx < len(args):
            text = args[idx].lower().rstrip("x")
            try:
                return float(text)
            except ValueError:
                return 1.0
        return 1.0

    def _cmd_buycrypto(self, state, player, member, args, *,
                       role, now):
        if len(args) < 2:
            return self._no("buycrypto",
                            ".buycrypto BTC 5000 2x")
        return self._open_position(
            player, "long", args[0],
            _amount(args[1], player["wallet"]),
            self._lev(args, 2), now)

    def _cmd_trade(self, state, player, member, args, *, role,
                   now):
        if len(args) < 3 or args[0].lower() not in (
                "long", "short"):
            return self._no("trade",
                            ".trade short BTC 5000 2x")
        return self._open_position(
            player, args[0].lower(), args[1],
            _amount(args[2], player["wallet"]),
            self._lev(args, 3), now)

    def _pnl(self, pos: dict, prices: dict) -> int:
        cur = prices.get(pos["symbol"])
        if not cur or not pos["entry"]:
            return 0
        move = (cur - pos["entry"]) / pos["entry"]
        if pos["side"] == "short":
            move = -move
        pnl = int(pos["stake"] * pos["leverage"] * move)
        return max(pnl, -pos["stake"])  # liquidation floor

    def _cmd_portfolio(self, state, player, member, args, *,
                       role, now):
        try:
            prices, _ = self._prices(now)
        except Exception:  # noqa: BLE001
            prices = {}
        rows = [{**p, "pnl": self._pnl(p, prices)}
                for p in player["positions"]]
        unrealised = sum(r["pnl"] for r in rows)
        lines = [f"📊 Portfolio · wallet ₦{player['wallet']:,} · "
                 f"unrealised {'+' if unrealised >= 0 else ''}"
                 f"₦{unrealised:,}"]
        for r in rows:
            lines.append(
                f"{'📈' if r['side'] == 'long' else '📉'} "
                f"{r['symbol']} {r['leverage']:g}x "
                f"₦{r['stake']:,} → PnL ₦{r['pnl']:,}")
        return self._ok("portfolio", "\n".join(lines),
                        {"positions": rows,
                         "unrealised_pnl": unrealised,
                         "wallet": player["wallet"]},
                        menu=_menu("Portfolio", [
                            {"id": "floor:sell:all",
                             "label": "💸 Sell all"},
                            {"id": "floor:crypto",
                             "label": "🪙 Crypto desk"}]))

    def _cmd_sellcrypto(self, state, player, member, args, *,
                        role, now):
        if not player["positions"]:
            return self._no("sellcrypto", "no open positions")
        try:
            prices, _ = self._prices(now)
        except Exception:  # noqa: BLE001
            return self._no("sellcrypto",
                            "live prices unavailable — refused")
        want = (args[0].upper() if args else "ALL")
        closing = [p for p in player["positions"]
                   if want == "ALL" or p["symbol"] == want]
        if not closing:
            return self._no("sellcrypto", f"no {want} position")
        pnl = sum(self._pnl(p, prices) for p in closing)
        payout = sum(p["stake"] for p in closing) + pnl
        player["wallet"] += max(0, payout)
        player["positions"] = [p for p in player["positions"]
                               if p not in closing]
        return self._ok(
            "sellcrypto",
            f"💸 Closed {len(closing)} position(s) · PnL "
            f"₦{pnl:,} · wallet ₦{player['wallet']:,}",
            {"pnl": pnl, "payout": payout,
             "wallet": player["wallet"]})

    # ── shop / inflation ─────────────────────────────────────
    def _inflation(self, state, now: float) -> float:
        """Surge from real demand: recent buys bend prices."""
        recent = sum(1 for ts in state["demand"].values()
                     if now - float(ts) < 3600)
        return min(0.50, 0.15 + 0.01 * recent)

    def _price(self, state, item: str, now: float) -> int:
        return int(SHOP[item]["price"]
                   * (1 + self._inflation(state, now)))

    def _cmd_shop(self, state, player, member, args, *, role,
                  now):
        if args and args[0].lower() == "catalog":
            q = " ".join(args[1:])
            rows, total = catalog_rows(q)
            return self._ok("shop", dynamic_help() + "\n"
                + "\n".join(f"• {r['kind']}: {r['symbol']}"
                            for r in rows) + f"\n{total} matches",
                {"rows": rows, "total": total,
                 "catalog_counts": CATALOG_COUNTS,
                 "catalog_census": catalog_census()})
        surge = self._inflation(state, now)
        lines = ["🛒 DEVON ARENA SHOP",
                 f"👛 {PURSE_LABEL} pocket (wallet) "
                 f"₦{player['wallet']:,}",
                 f"🔐 {VAULT_LABEL} locked ₦{player['bank']:,} "
                 "— surges raise prices, they never debit "
                 "locked money",
                 f"🔥 INFLATION SURGE +{surge * 100:.0f}% prices"]
        rows = []
        for item, meta in SHOP.items():
            price = self._price(state, item, now)
            lines.append(f"{meta['icon']} {meta['name']} — "
                         f"₦{price:,} (.buy {item}) "
                         f"{meta['blurb']}")
            rows.append({"id": f"floor:buy:{item}",
                         "label": f"{meta['icon']} Buy "
                                  f"{meta['name']}",
                         "blurb": f"₦{price:,} · {meta['blurb']}"})
        return self._ok("shop", "\n".join(lines),
                        {"inflation": surge,
                         "wallet": player["wallet"],
                         "pocket": player["wallet"],
                         "vault": player["bank"],
                         "bank": player["bank"],
                         "safe": player["bank"],
                         "locked": player["bank"]},
                        menu=_menu("Quick Buy Gear", rows))

    def _cmd_buy(self, state, player, member, args, *, role,
                 now):
        item = (args[0].lower() if args else "")
        if item not in SHOP:
            return self._no("buy", ".buy gun|vest|drone|"
                            "bodyguard|nuke|bunker|insurance|"
                            "penthouse|mansion|rod|pickaxe"
                            + (" — no safe to buy: .vault is "
                               "your Personal Vault, ungated"
                               if item in ("safe", "vault")
                               else ""))
        list_price = self._price(state, item, now)
        benefit_discount = int(
            list_price * self._benefits(player)
            ["shop_discount_pct"] / 100)
        price = list_price - benefit_discount
        if price > player["wallet"]:
            locked_note = (
                f" 🔐 {VAULT_LABEL} locked ₦{player['bank']:,} "
                "is never spent for you by .buy — .vault "
                "withdraw <amount|all> first if you mean it."
                if player["bank"] > 0 else "")
            return self._no(
                "buy", f"₦{price:,} needed, {PURSE_LABEL} "
                f"pocket ₦{player['wallet']:,}.{locked_note}")
        player["wallet"] -= price
        state["demand"][f"{member}:{item}:{now}"] = now
        player["items"][item] = \
            int(player["items"].get(item) or 0) + 1
        if item == "gun":
            player["ammo"] += 3
        elif item == "vest":
            player["vest_hits"] += 10
        elif item == "bodyguard":
            player["bodyguard_hits"] += 5
        elif item == "insurance":
            player["insurance_claims"] += 3
        elif item == "bunker":
            player["bunker_hp"] += 3
        elif item in ("penthouse", "mansion"):
            player["estates"].append(
                {"kind": item, "bought": now})
            if not player["rent_last"]:
                player["rent_last"] = now
        return self._ok(
            "buy", f"{SHOP[item]['icon']} Bought "
            f"{SHOP[item]['name']} ₦{price:,} · wallet "
            f"₦{player['wallet']:,}",
            {"item": item, "price": price,
             "list_price": list_price,
             "benefit_discount": benefit_discount,
             "wallet": player["wallet"],
             "pocket": player["wallet"],
             "vault": player["bank"],
             "bank": player["bank"],
             "safe": player["bank"],
             "locked": player["bank"]})

    # ── land / build / rent / tax ────────────────────────────
    def _mint_plot(self, state, player, country, now):
        districts = DISTRICTS[country]
        owned_here = sum(1 for pl in player["plots"]
                         if pl["country"] == country)
        district = districts[(owned_here // _MONOPOLY_SET)
                             % len(districts)]
        seq = int(state["plot_seq"].get(district) or 0) + 1
        state["plot_seq"][district] = seq
        plot = {"id": f"{district}-{seq}", "country": country,
                "district": district, "structure": None,
                "bought": now,
                "state": (player.get("location_state")
                          or player.get("home_state"))
                if country == "nigeria" else None}
        player["plots"].append(plot)
        return plot

    def _ensure_plots(self, state, player, now):
        """Legacy land counts become real plot records."""
        total = sum(player["land"].values())
        if len(player["plots"]) >= total:
            return
        have = {}
        for pl in player["plots"]:
            have[pl["country"]] = have.get(pl["country"], 0) + 1
        for country, count in list(player["land"].items()):
            for _ in range(int(count) - have.get(country, 0)):
                self._mint_plot(state, player, country, now)

    @staticmethod
    def _plot_daily(player):
        """(gross/day, monopoly_sets) with transparent terms."""
        by_district = {}
        for pl in player["plots"]:
            by_district[pl["district"]] = \
                by_district.get(pl["district"], 0) + 1
        monopoly = {d for d, n in by_district.items()
                    if n >= _MONOPOLY_SET}
        gross = 0.0
        for pl in player["plots"]:
            base = COUNTRIES[pl["country"]]["plot"] * 0.02
            if pl.get("state") in STATES:
                base *= STATES[pl["state"]]["land_mult"]
            struct = STRUCTURES.get(pl.get("structure") or "")
            mult = struct["mult"] if struct else 1.0
            if pl["district"] in monopoly:
                mult *= _MONOPOLY_MULT
            gross += base * mult
        gross += sum(SHOP[e["kind"]]["rent_day"]
                     for e in player["estates"])
        return gross, len(monopoly)

    def _cmd_buyland(self, state, player, member, args, *, role,
                     now):
        if not args:
            return self._no("buyland",
                            ".buyland monaco all|<plots>")
        country = args[0].lower().replace("-", "") \
            .replace("_", "")
        if country not in COUNTRIES:
            return self._no(
                "buyland", "countries: "
                + ", ".join(COUNTRIES))
        self._ensure_plots(state, player, now)
        plot_price = COUNTRIES[country]["plot"]
        if len(args) > 1 and args[1].lower() == "all":
            plots = player["wallet"] // plot_price
        else:
            plots = _amount(args[1]) if len(args) > 1 else 1
        if not plots or plots <= 0:
            return self._no("buyland",
                            "not enough wallet for one plot")
        cost = plots * plot_price
        if cost > player["wallet"]:
            return self._no("buyland",
                            f"{plots} plots = ₦{cost:,}, wallet "
                            f"₦{player['wallet']:,}")
        player["wallet"] -= cost
        player["land"][country] = \
            int(player["land"].get(country) or 0) + plots
        minted = [self._mint_plot(state, player, country, now)
                  for _ in range(plots)]
        if not player["rent_last"]:
            player["rent_last"] = now
        ids = [pl["id"] for pl in minted]
        return self._ok(
            "buyland",
            f"🌍 Bought {plots} plot(s) in "
            f"{COUNTRIES[country]['name']} ₦{cost:,} · "
            + ", ".join(ids[:8])
            + (f" +{len(ids) - 8} more" if len(ids) > 8 else "")
            + f" · total {sum(player['land'].values())} plots",
            {"country": country, "plots": plots, "cost": cost,
             "plot_ids": ids, "land": dict(player["land"])})

    def _cmd_land(self, state, player, member, args, *, role,
                  now):
        return self._cmd_lands(state, player, member, args,
                               role=role, now=now)

    def _cmd_lands(self, state, player, member, args, *, role,
                   now):
        self._ensure_plots(state, player, now)
        daily, monopoly = self._plot_daily(player)
        lines = [f"🌍 Your lands: {len(player['plots'])} plot(s) "
                 f"· rent ₦{int(daily):,}/day gross"
                 + (f" · {monopoly} Monopoly set(s) 1.8x"
                    if monopoly else "")]
        for pl in player["plots"][:20]:
            struct = STRUCTURES.get(pl.get("structure") or "")
            lines.append(
                f"📍 {pl['id']} · "
                f"{COUNTRIES[pl['country']]['name']}"
                + (f" · {struct['icon']} {struct['name']} "
                   f"{struct['mult']}x" if struct
                   else " · empty"))
        if len(player["plots"]) > 20:
            lines.append(f"… +{len(player['plots']) - 20} more")
        if player["property_tax_due"]:
            lines.append(
                f"🏛️ Property tax due "
                f"₦{player['property_tax_due']:,} (.paytax)")
        rows = [
            {"id": "floor:build:bungalow",
             "label": "🏠 Build Bungalow",
             "blurb": "₦161,000 · 1.5x rent"},
            {"id": "floor:build:gemmine",
             "label": "💎 Build Gem Mining Company",
             "blurb": "bulk on empty plots"},
            {"id": "floor:rent", "label": "💰 Collect Rent",
             "blurb": "gross − citizen tax = net"},
            {"id": "floor:paytax", "label": "🏛️ Pay Property Tax",
             "blurb": f"due ₦{player['property_tax_due']:,}"},
        ] + [{"id": f"floor:land:{c}",
              "label": f"🌍 {m['name']} ₦{m['plot']:,}/plot"}
             for c, m in COUNTRIES.items()]
        return self._ok(
            "lands", "\n".join(lines),
            {"land": dict(player["land"]),
             "plots": [dict(pl) for pl in player["plots"]],
             "daily_gross": int(daily),
             "monopoly_sets": monopoly,
             "property_tax_due": player["property_tax_due"]},
            menu=_menu("View Lands", rows))

    def _cmd_build(self, state, player, member, args, *, role,
                   now):
        self._ensure_plots(state, player, now)
        raw = (args[0].lower() if args else "")
        struct_key = _STRUCT_ALIASES.get(raw, raw)
        if struct_key not in STRUCTURES:
            return self._no(
                "build", ".build " + "|".join(STRUCTURES)
                + " <plot-id|all|qty>")
        struct = STRUCTURES[struct_key]
        target = args[1] if len(args) > 1 else "all"
        empty = [pl for pl in player["plots"]
                 if not pl.get("structure")]
        if "-" in target:
            chosen = [pl for pl in player["plots"]
                      if pl["id"] == target.upper()]
            if not chosen:
                return self._no("build",
                                f"plot {target.upper()} not yours")
            if chosen[0].get("structure"):
                return self._no(
                    "build", f"{target.upper()} already has "
                    f"{chosen[0]['structure']}")
        elif target.lower() == "all":
            chosen = empty
        else:
            qty = _amount(target)
            if not qty or qty <= 0:
                return self._no("build",
                                "qty, all, or a plot id")
            chosen = empty[:qty]
        if not chosen:
            return self._no("build", "no empty plots — .buyland")
        # bulk: build as many as bank vault + wallet covers,
        # named honestly when funds run out mid-bulk
        affordable = (player["bank"] + player["wallet"]) \
            // struct["price"]
        if affordable <= 0:
            return self._no(
                "build", f"{struct['name']} ₦{struct['price']:,}, "
                f"vault+wallet ₦{player['bank'] + player['wallet']:,}")
        chosen = chosen[:affordable]
        cost = struct["price"] * len(chosen)
        paid_bank = min(player["bank"], cost)
        paid_wallet = cost - paid_bank
        player["bank"] -= paid_bank
        player["wallet"] -= paid_wallet
        for pl in chosen:
            pl["structure"] = struct_key
        ids = [pl["id"] for pl in chosen]
        return self._ok(
            "build",
            f"🏗️ {'BULK ' if len(chosen) > 1 else ''}"
            f"CONSTRUCTION COMPLETE! {struct['icon']} "
            f"{struct['name']} on {', '.join(ids[:8])}"
            + (f" +{len(ids) - 8} more" if len(ids) > 8 else "")
            + f" · cost ₦{cost:,} (Personal Vault ₦{paid_bank:,}"
            + (f" + Wallet ₦{paid_wallet:,}" if paid_wallet
               else "")
            + f") · rent multiplier {struct['mult']}x",
            {"structure": struct_key, "built": len(chosen),
             "plot_ids": ids, "cost": cost,
             "paid_bank": paid_bank, "paid_wallet": paid_wallet,
             "rent_multiplier": struct["mult"]})

    def _cmd_rent(self, state, player, member, args, *, role,
                  now):
        self._ensure_plots(state, player, now)
        if not player["plots"] and not player["estates"]:
            return self._no("rent", "no land/estates — "
                            ".buyland nigeria 3 or .buy penthouse")
        if not player["rent_last"]:
            player["rent_last"] = now
        days = int(max(0.0, now - player["rent_last"]) // 86400)
        daily, monopoly = self._plot_daily(player)
        if days <= 0:
            return self._ok(
                "rent",
                "💰 Rent already collected today — next daily "
                f"proceeds ₦{int(daily):,} gross tomorrow.",
                {"collected": 0, "gross": 0, "citizen_tax": 0,
                 "net": 0, "daily": int(daily), "days": 0,
                 "monopoly_sets": monopoly,
                 "wallet": player["wallet"],
                 "property_tax_due": player["property_tax_due"],
                 "council_pool": state["council_pool"]})
        gross = int(daily * days)
        rent_bonus = int(gross * self._benefits(player)
                         ["rent_bonus_pct"] / 100)
        gross += rent_bonus
        citizen_tax = round(gross * _CITIZEN_TAX)
        net = gross - citizen_tax
        accrued = round(gross * _PROPERTY_TAX)
        player["wallet"] += net
        state["council_pool"] += citizen_tax
        if accrued:
            if not player["property_tax_due"]:
                player["tax_due_since"] = now
            player["property_tax_due"] += accrued
        player["rent_last"] += days * 86400
        return self._ok(
            "rent",
            f"💰🏙️ DAILY RENT & BUSINESS PROCEEDS COLLECTED!\n"
            f"🏘️ Property rent ({len(player['plots'])} plots"
            + (f", {monopoly} Monopoly 1.8x" if monopoly else "")
            + f", {days} day(s)): +₦{gross:,} gross\n"
            f"🧾 Citizen Tax (10% → Council Pool): "
            f"-₦{citizen_tax:,}\n"
            f"💵 Total credited to wallet: +₦{net:,} "
            f"(gross − tax = net)\n"
            f"🏛️ Property tax accrued: +₦{accrued:,} · due "
            f"₦{player['property_tax_due']:,} (.paytax, "
            f"{_TAX_GRACE_DAYS}-day grace then penalties)",
            {"collected": net, "gross": gross,
             "benefit_bonus": rent_bonus,
             "citizen_tax": citizen_tax, "net": net,
             "daily": int(daily), "days": days,
             "monopoly_sets": monopoly,
             "plots": len(player["plots"]),
             "property_tax_accrued": accrued,
             "property_tax_due": player["property_tax_due"],
             "council_pool": state["council_pool"],
             "wallet": player["wallet"]})

    def _cmd_paytax(self, state, player, member, args, *, role,
                    now):
        due = int(player["property_tax_due"])
        if due <= 0:
            return self._no("paytax",
                            "no property tax due — clean slate")
        overdue_days = max(
            0.0, (now - (player["tax_due_since"] or now)) / 86400
            - _TAX_GRACE_DAYS)
        penalty = int(due * min(0.50, 0.02 * int(overdue_days)))
        total = due + penalty
        if total > player["wallet"] + player["bank"]:
            return self._no(
                "paytax", f"tax ₦{due:,} + penalty ₦{penalty:,}"
                f" = ₦{total:,}, vault+wallet "
                f"₦{player['wallet'] + player['bank']:,}")
        paid_wallet = min(player["wallet"], total)
        paid_bank = total - paid_wallet
        player["wallet"] -= paid_wallet
        player["bank"] -= paid_bank
        state["council_pool"] += total
        player["property_tax_due"] = 0
        player["tax_due_since"] = 0.0
        return self._ok(
            "paytax",
            f"🏛️ Property tax paid: principal ₦{due:,}"
            + (f" + late penalty ₦{penalty:,}" if penalty else "")
            + f" = ₦{total:,} → Council Pool · due ₦0",
            {"principal": due, "penalty": penalty, "paid": total,
             "paid_wallet": paid_wallet, "paid_bank": paid_bank,
             "property_tax_due": 0,
             "council_pool": state["council_pool"],
             "wallet": player["wallet"]})

    # ── nuke / bunker / ICU ──────────────────────────────────
    def _cmd_bunker(self, state, player, member, args, *, role,
                    now):
        verb = args[0].lower() if args else "status"
        if verb == "enter":
            if player["bunker_hp"] <= 0:
                return self._no("bunker",
                                "no Fallout Shelter — .buy bunker")
            player["in_bunker"] = True
            return self._ok("bunker",
                            "🛡️ Fallout Shelter sealed. You are "
                            "sheltered. (Shelter Bunker is the "
                            "airlock shelter; Diamond Strongroom "
                            "holds diamonds.)",
                            {"in_bunker": True,
                             "bunker_hp": player["bunker_hp"]})
        if verb == "exit":
            player["in_bunker"] = False
            return self._ok(
                "bunker", "🚪 Bunker airlocks unsealed — work, "
                "heists and trading unlocked.",
                {"in_bunker": False})
        return self._ok(
            "bunker",
            f"🛡️ Fallout Shelter HP {player['bunker_hp']} · "
            f"{'inside' if player['in_bunker'] else 'outside'}",
            {"in_bunker": player["in_bunker"],
             "bunker_hp": player["bunker_hp"]})

    def _cmd_nuke(self, state, player, member, args, *, role,
                  now):
        if int(player["items"].get("nuke") or 0) <= 0:
            return self._no("nuke",
                            "no warhead — .buy nuke first")
        player["items"]["nuke"] -= 1
        casualties, total_lost, total_net = [], 0, 0
        for name, other in state["players"].items():
            if name == member:
                continue
            if other["in_bunker"] and other["bunker_hp"] > 0:
                other["bunker_hp"] -= 1
                continue
            lost = other["wallet"] // 2
            reimbursed = 0
            if lost and other["insurance_claims"] > 0:
                reimbursed = int(lost * 0.8)
                other["insurance_claims"] -= 1
            other["wallet"] -= lost - reimbursed
            other["icu_until"] = now + _ICU_SECONDS
            total_lost += lost
            total_net += lost - reimbursed
            casualties.append({
                "member": name, "lost": lost,
                "reimbursed": reimbursed,
                "net_lost": lost - reimbursed})
        bounty = total_net // 2
        burned = total_net - bounty
        player["wallet"] += bounty
        lines = ["☢️ GROUND ZERO: NUCLEAR DETONATION!"]
        for row in casualties:
            lines.append(
                f"💀 @{row['member']} -₦{row['net_lost']:,} "
                f"(lost ₦{row['lost']:,}, reimbursed "
                f"₦{row['reimbursed']:,}) → ICU")
        lines.append(f"💰 Launcher bounty +₦{bounty:,} · "
                     f"vaporized ₦{burned:,}")
        return self._ok(
            "nuke", "\n".join(lines),
            {"casualties": casualties, "total_lost": total_net,
             "bounty": bounty, "burned": burned})

    def _discharge(self, state, player, member, args, now,
                   command):
        target_name = (args[0].lstrip("@") if args else member)
        target = self._player(state, target_name)
        if target["icu_until"] <= now:
            return self._ok(command, "🏥 Not in ICU.",
                            {"discharged": target_name})
        bill = _ICU_BILL * 1000
        if target["insurance_claims"] > 0:
            bill = 0
        if bill > player["wallet"]:
            return self._no(command,
                            f"medical bill ₦{bill:,} — wallet "
                            f"₦{player['wallet']:,}")
        player["wallet"] -= bill
        target["icu_until"] = 0.0
        ally = target_name != member
        return self._ok(
            command,
            f"💊 @{target_name} discharged from ICU · bill "
            f"{_ICU_BILL} 💎 diamonds (₦{bill:,}) paid by "
            f"@{member}{' (ally)' if ally else ''} · payer "
            f"balance ₦{player['wallet']:,}",
            {"discharged": target_name, "bill": bill,
             "bill_diamonds": _ICU_BILL, "payer": member,
             "ally": ally, "payer_wallet": player["wallet"],
             "payer_balance": player["wallet"]})

    def _cmd_heal(self, state, player, member, args, *, role,
                  now):
        return self._discharge(state, player, member, args, now,
                               "heal")

    def _cmd_treatment(self, state, player, member, args, *,
                       role, now):
        return self._discharge(state, player, member, args, now,
                               "treatment")

    def _cmd_discharge(self, state, player, member, args, *,
                       role, now):
        return self._discharge(state, player, member, args, now,
                               "discharge")

    # ── combat / tools ───────────────────────────────────────
    def _target(self, state, args):
        if not args:
            return None, None
        name = args[0].lstrip("@")
        return name, self._player(state, name)

    def _cmd_shoot(self, state, player, member, args, *, role,
                   now):
        name, target = self._target(state, args)
        if target is None:
            return self._no("shoot", ".shoot @member")
        if player["ammo"] <= 0:
            return self._no("shoot", "no ammo — .buy gun")
        player["ammo"] -= 1
        blocked = ""
        if target["vest_hits"] > 0:
            target["vest_hits"] -= 1
            blocked = "vest"
        elif target["bodyguard_hits"] > 0:
            target["bodyguard_hits"] -= 1
            blocked = "bodyguard"
        if blocked:
            return self._ok(
                "shoot", f"🛡️ @{name}'s {blocked} blocked the "
                "shot.", {"blocked_by": blocked})
        fine = min(target["wallet"], 50_000)
        target["wallet"] -= fine
        target["icu_until"] = now + _ICU_SECONDS
        player["wallet"] += fine // 2
        return self._ok(
            "shoot", f"🔫 @{name} hit → ICU, lost ₦{fine:,}",
            {"blocked_by": "", "fine": fine})

    def _cmd_rob(self, state, player, member, args, *, role,
                 now):
        name, target = self._target(state, args)
        if target is None:
            return self._no("rob", ".rob @member")
        if player["ammo"] <= 0:
            return self._no("rob", "need a gun — .buy gun")
        if int(target["items"].get("drone") or 0) > 0:
            target["items"]["drone"] -= 1
            fine = min(player["wallet"], 50_000)
            player["wallet"] -= fine
            target["wallet"] += fine
            player["jailed_until"] = now + 600
            return self._ok(
                "rob", "🚨 Guard drone counter-shocked you — "
                f"fine ₦{fine:,} and jail.",
                {"blocked_by": "drone", "fine": fine})
        if target["vest_hits"] > 0:
            target["vest_hits"] -= 1
            return self._ok("rob", f"🛡️ @{name}'s vest stopped "
                            "the robbery.",
                            {"blocked_by": "vest"})
        loot = target["wallet"] // 10
        target["wallet"] -= loot
        vault = {}
        if len(args) > 1 and args[1].lower() == "vault":
            crackers = int(player["forces"].get("safecracker") or 0)
            if not crackers:
                vault = {"attempted": False,
                         "reason": "no safecrackers hired"}
            elif target["bank"] <= 0:
                vault = {"attempted": True, "cracked": False,
                         "taken": 0}
            else:
                chance = min(0.90, crackers * 0.08 + min(
                    0.30, (target["wallet"] + target["bank"])
                    / 1e9))
                cracked = self._roll("vault", member, name, now) \
                    < chance
                taken = min(target["bank"],
                            crackers * 100_000) if cracked else 0
                target["bank"] -= taken
                loot += taken
                vault = {"attempted": True, "chance": chance,
                         "cracked": cracked, "taken": taken}
        player["wallet"] += loot
        taken = int(vault.get("taken") or 0)
        if vault.get("cracked"):
            reply = (f"💸 Robbed @{name} ₦{loot:,} — "
                     f"{PURSE_LABEL} pocket loot plus a "
                     f"safecracker vault crack of ₦{taken:,} "
                     f"from {VAULT_LABEL} (disclosed "
                     "counterplay).")
        else:
            reply = (f"💸 Robbed @{name} ₦{loot:,} from "
                     f"{PURSE_LABEL} pocket (🔐 {VAULT_LABEL} "
                     "locked untouched — only hired "
                     "safecrackers can crack it, disclosed "
                     "counterplay).")
        return self._ok("rob", reply,
                        {"loot": loot, "vault": vault,
                         "pocket_loot": loot - taken,
                         "safe_taken": taken,
                         "vault_taken": taken,
                         "locked_untouched": not taken})

    def _gather(self, player, item, base, now, command):
        if not player["items"].get(item):
            return self._no(command, f"need .buy {item} first")
        seed = int(hashlib.sha256(
            f"{command}:{now}:{player['wallet']}".encode()
        ).hexdigest()[:8], 16)
        earned = base + seed % base
        player["wallet"] += earned
        return self._ok(command, f"🎣 +₦{earned:,} · wallet "
                        f"₦{player['wallet']:,}",
                        {"earned": earned,
                         "wallet": player["wallet"]})

    def _cmd_fish(self, state, player, member, args, *, role,
                  now):
        return self._gather(player, "rod", 2000, now, "fish")

    def _cmd_mine(self, state, player, member, args, *, role,
                  now):
        return self._gather(player, "pickaxe", 3000, now, "mine")

    # ── military / lockdown / heist (wave2) ──────────────────
    @staticmethod
    def _fmt_left(seconds: float) -> str:
        seconds = max(0, int(seconds))
        if seconds >= 86400:
            return f"{seconds // 86400}d {(seconds % 86400) // 3600}h"
        if seconds >= 3600:
            return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
        if seconds >= 60:
            return f"{seconds // 60}m {seconds % 60}s"
        return f"{seconds}s"

    def _gates(self, state, player, command, now):
        if command == "deposit" and \
                player["deposit_blacklist_until"] > now:
            return self._no(
                command, "🚫 Personal Vault deposit blacklist "
                "— FBI sanction, "
                f"{self._fmt_left(player['deposit_blacklist_until'] - now)}"
                " left.")
        if player["jailed_until"] > now and command not in (
                "bail", "support", "tickets", "wallet", "military",
                "lockdown", "patrol", "heal", "treatment",
                "discharge"):
            return self._no(
                command, "🔒 Cyber-jail — "
                f"{self._fmt_left(player['jailed_until'] - now)} left. "
                f".bail costs ₦{_BAIL:,} (ally can pay).")
        lockdown = state.get("lockdown") or {}
        if command in _LOCKDOWN_BLOCKED and \
                float(lockdown.get("until") or 0) > now:
            return self._no(
                command, "🚨 Warden Martial Law lockdown — "
                f"{self._fmt_left(float(lockdown['until']) - now)} "
                "left. Rob/clash/heist/shoot/nuke barred.")
        until = float(player["cooldowns"].get(command) or 0)
        if command in _COOLDOWNS and until > now:
            patrol = " Cyber Police patrolling." \
                if self._patrolling(now) else ""
            return self._no(
                command, f"⏳ {command} cooldown — "
                f"{self._fmt_left(until - now)} left.{patrol}")
        return None

    @staticmethod
    def _patrolling(now: float) -> bool:
        """Cyber Police patrol window: 10m every hour, public."""
        return int(now) % 3600 < 600

    def _strength(self, player) -> dict[str, Any]:
        mult = 1.0 + 0.15 * int(player["armoury_level"])
        breakdown, atk, dfn = {}, 0, 0
        for unit, meta in UNITS.items():
            n = int(player["forces"].get(unit) or 0)
            if n:
                breakdown[unit] = {"count": n,
                                   "atk": n * meta["atk"],
                                   "def": n * meta["def"]}
                atk += n * meta["atk"]
                dfn += n * meta["def"]
        for item, meta in ARSENAL.items():
            n = int(player["arsenal"].get(item) or 0)
            if n:
                breakdown[item] = {"count": n,
                                   "atk": n * meta["atk"],
                                   "def": n * meta["def"]}
                atk += n * meta["atk"]
                dfn += n * meta["def"]
        gear_atk = int(player["items"].get("gun") or 0) * 50
        gear_def = player["vest_hits"] * 20 \
            + player["bodyguard_hits"] * 30
        if gear_atk or gear_def:
            breakdown["gear"] = {"atk": gear_atk, "def": gear_def}
        attack = int((atk + gear_atk) * mult)
        defense = int((dfn + gear_def) * mult)
        return {"attack": attack, "defense": defense,
                "total": attack + defense, "breakdown": breakdown,
                "armoury_multiplier": mult,
                "formula": "(units+arsenal+gear) x "
                           f"{mult:.2f} armoury"}

    def _upkeep_day(self, player) -> int:
        return sum(int(player["forces"].get(u) or 0) * m["upkeep"]
                   for u, m in UNITS.items())

    def _collect_upkeep(self, player, now) -> dict[str, Any]:
        """Daily upkeep wallet->bank; unpaid units desert, named."""
        if not player["upkeep_last"]:
            player["upkeep_last"] = now
            return {"upkeep_paid": 0, "deserted": {}}
        days = int((now - player["upkeep_last"]) // 86400)
        if days <= 0:
            return {"upkeep_paid": 0, "deserted": {}}
        due = self._upkeep_day(player) * days
        paid = min(due, player["wallet"] + player["bank"])
        from_wallet = min(paid, player["wallet"])
        player["wallet"] -= from_wallet
        player["bank"] -= paid - from_wallet
        deserted = {}
        if paid < due and due:
            ratio = paid / due
            for unit in list(player["forces"]):
                n = int(player["forces"][unit])
                keep = int(n * ratio)
                if keep < n:
                    deserted[unit] = n - keep
                    player["forces"][unit] = keep
        player["upkeep_last"] += days * 86400
        return {"upkeep_paid": paid, "upkeep_due": due,
                "deserted": deserted}

    def _cmd_military(self, state, player, member, args, *, role,
                      now):
        upkeep = self._collect_upkeep(player, now)
        s = self._strength(player)
        cash = player["wallet"] + player["bank"]
        lines = ["🎖️ CITIZEN MILITARY HQ",
                 f"💰 Available Cash (Wallet + Personal Vault): ₦{cash:,}",
                 "📊 DEPLOYED FORCES"]
        for unit, meta in UNITS.items():
            n = int(player["forces"].get(unit) or 0)
            lines.append(f"{meta['icon']} {meta['name']}: "
                         f"{n}/{meta['cap']} · ATK {meta['atk']} "
                         f"DEF {meta['def']} · hire "
                         f"₦{meta['price']:,} · upkeep "
                         f"₦{meta['upkeep']:,}/day")
        lvl = int(player["armoury_level"])
        lines.append(f"🔫 Armoury: Level {lvl}/20 "
                     f"({s['armoury_multiplier']:.2f}x)")
        arsenal = " | ".join(
            f"{m['icon']} {m['name']}: "
            f"{int(player['arsenal'].get(k) or 0)}/{m['cap']}"
            for k, m in ARSENAL.items())
        lines.append(f"⚡ Sci-Fi Arsenal: {arsenal}")
        lines.append(f"⚔️ Attack {s['attack']:,} · 🛡️ Defense "
                     f"{s['defense']:,} · 🔥 Total {s['total']:,}")
        lines.append(f"🧮 {s['formula']}")
        rec = player["clash"]
        lines.append(f"🏆 Clash W{rec['wins']} L{rec['losses']} · "
                     f"looted ₦{rec['looted']:,} · lost "
                     f"₦{rec['lost']:,}")
        lines.append(f"💸 Upkeep ₦{self._upkeep_day(player):,}/day"
                     + (f" · paid ₦{upkeep['upkeep_paid']:,}"
                        if upkeep["upkeep_paid"] else ""))
        if upkeep["deserted"]:
            lines.append(f"🏃 Deserted (unpaid upkeep): "
                         f"{upkeep['deserted']}")
        lines.append("📌 .hire pmc 5 · .armoury upgrade · "
                     ".clash @user · .rob @user vault · .bankheist")
        rows = [{"id": f"floor:hire:{u}",
                 "label": f"{m['icon']} Hire {m['name']}",
                 "blurb": f"₦{m['price']:,} ATK{m['atk']} "
                          f"DEF{m['def']} cap{m['cap']}"}
                for u, m in UNITS.items()]
        rows += [{"id": "floor:armoury", "label": "🔫 Armoury"},
                 {"id": "floor:clash", "label": "⚔️ Clash"},
                 {"id": "floor:bankheist", "label": "🏦 Bank Heist"}]
        result = {"cash": cash, "forces": dict(player["forces"]),
                  "arsenal": dict(player["arsenal"]),
                  "armoury_level": lvl,
                  "armoury_multiplier": s["armoury_multiplier"],
                  "strength": s, "record": dict(rec),
                  "upkeep_day": self._upkeep_day(player), **upkeep}
        return self._ok("military", "\n".join(lines), result,
                        menu=_menu("Military HQ", rows))

    def _cmd_hire(self, state, player, member, args, *, role, now):
        if not args:
            return self._no("hire", ".hire bodyguard|militant|pmc|"
                            "safecracker <count>")
        unit = _UNIT_ALIASES.get(args[0].lower(), args[0].lower())
        if unit not in UNITS:
            return self._no("hire", f"unknown unit {args[0]} — "
                            + ", ".join(UNITS))
        count = _amount(args[1]) if len(args) > 1 else 1
        meta = UNITS[unit]
        have = int(player["forces"].get(unit) or 0)
        if not count or count <= 0:
            return self._no("hire", "count must be positive")
        if have + count > meta["cap"]:
            return self._no(
                "hire", f"{meta['name']} cap {meta['cap']} — "
                f"you hold {have}, can hire {meta['cap'] - have}")
        cost = count * meta["price"]
        if cost > player["wallet"] + player["bank"]:
            return self._no("hire", f"₦{cost:,} needed, cash "
                            f"₦{player['wallet'] + player['bank']:,}")
        from_wallet = min(cost, player["wallet"])
        player["wallet"] -= from_wallet
        player["bank"] -= cost - from_wallet
        player["forces"][unit] = have + count
        if not player["upkeep_last"]:
            player["upkeep_last"] = now
        return self._ok(
            "hire", f"{meta['icon']} Hired {count} {meta['name']} "
            f"₦{cost:,} · {have + count}/{meta['cap']} · upkeep "
            f"+₦{count * meta['upkeep']:,}/day",
            {"unit": unit, "count": count, "cost": cost,
             "forces": dict(player["forces"]),
             "upkeep_day": self._upkeep_day(player)})

    def _cmd_armoury(self, state, player, member, args, *, role,
                     now):
        verb = args[0].lower() if args else "status"
        if verb == "upgrade":
            lvl = int(player["armoury_level"])
            if lvl >= 20:
                return self._no("armoury",
                                "armoury max Level 20/20 (4.00x)")
            cost = int(50_000 * (1.35 ** lvl))
            if cost > player["wallet"] + player["bank"]:
                return self._no("armoury", f"upgrade ₦{cost:,}, "
                                "cash short")
            from_wallet = min(cost, player["wallet"])
            player["wallet"] -= from_wallet
            player["bank"] -= cost - from_wallet
            player["armoury_level"] = lvl + 1
            mult = 1.0 + 0.15 * (lvl + 1)
            return self._ok(
                "armoury", f"🔫 Armoury Level {lvl + 1}/20 "
                f"({mult:.2f}x) · ₦{cost:,}",
                {"armoury_level": lvl + 1,
                 "armoury_multiplier": mult, "cost": cost})
        if verb == "buy":
            item = args[1].lower() if len(args) > 1 else ""
            if item not in ARSENAL:
                return self._no("armoury", "arsenal: "
                                + ", ".join(ARSENAL))
            count = _amount(args[2]) if len(args) > 2 else 1
            meta = ARSENAL[item]
            have = int(player["arsenal"].get(item) or 0)
            if not count or count <= 0:
                return self._no("armoury", "count positive")
            if have + count > meta["cap"]:
                return self._no(
                    "armoury", f"{meta['name']} cap {meta['cap']} "
                    f"— you hold {have}")
            cost = count * meta["price"]
            if cost > player["wallet"] + player["bank"]:
                return self._no("armoury", f"₦{cost:,} needed")
            from_wallet = min(cost, player["wallet"])
            player["wallet"] -= from_wallet
            player["bank"] -= cost - from_wallet
            player["arsenal"][item] = have + count
            return self._ok(
                "armoury", f"{meta['icon']} {meta['name']} "
                f"{have + count}/{meta['cap']} · ₦{cost:,}",
                {"item": item, "count": count, "cost": cost,
                 "arsenal": dict(player["arsenal"])})
        return self._cmd_military(state, player, member, [],
                                  role=role, now=now)

    @staticmethod
    def _roll(*parts) -> float:
        digest = hashlib.sha256(
            ":".join(str(p) for p in parts).encode()).hexdigest()
        return int(digest[:12], 16) / float(16 ** 12)

    def _casualties(self, player, rate: float) -> dict:
        lost = {}
        for unit in list(player["forces"]):
            n = int(player["forces"][unit])
            dead = int(n * rate)
            if dead:
                lost[unit] = dead
                player["forces"][unit] = n - dead
        return lost

    def _cmd_clash(self, state, player, member, args, *, role, now):
        name, target = self._target(state, args)
        if target is None or name == member:
            return self._no("clash", ".clash @member")
        self._collect_upkeep(player, now)
        self._collect_upkeep(target, now)
        if target["in_bunker"] and target["bunker_hp"] > 0:
            target["bunker_hp"] -= 1
            return self._ok(
                "clash", f"🛡️ @{name} sheltered in Fallout Shelter — clash "
                "blocked, bunker HP spent.",
                {"blocked_by": "bunker", "won": False,
                 "win_probability": 0.0, "loot": 0,
                 "loot_cap": 0, "safecrack": {},
                 "record": dict(player["clash"])})
        atk = self._strength(player)
        dfn = self._strength(target)
        # bodyguards/vest already in defense breakdown; sequence:
        # strength ratio -> transparent odds -> seeded roll.
        a, d = atk["attack"], max(1, dfn["defense"])
        prob = min(0.97, max(0.03, a / (a + d)))
        roll = self._roll("clash", member, name, now)
        won = roll < prob
        loot_cap = 50_000 + sum(
            int(player["forces"].get(u) or 0) * m["loot_cap"]
            for u, m in UNITS.items())
        loot = reimbursed = 0
        safecrack: dict[str, Any] = {"attempted": False}
        if won:
            # Ordinary clash loot is pocket-only: the Personal
            # Vault carries the old safe's protection, so only
            # the disclosed safecracker crack below can touch
            # it — folding safe->bank never downgrades it.
            pool = target["wallet"]
            loot = min(loot_cap, pool // 4)
            target["wallet"] -= loot
            crackers = int(player["forces"].get("safecracker") or 0)
            if crackers and target["bank"] > 0:
                net_worth = pool + target["bank"]
                chance = min(0.90, crackers * 0.08
                             + min(0.30, net_worth / 1e9))
                cracked = self._roll("crack", member, name, now) \
                    < chance
                safecrack = {"attempted": True, "chance": chance,
                             "cracked": cracked, "taken": 0}
                if cracked:
                    taken = min(target["bank"],
                                loot_cap + crackers * 100_000)
                    target["bank"] -= taken
                    loot += taken
                    safecrack["taken"] = taken
            elif target["bank"] > 0:
                safecrack = {"attempted": False,
                             "reason": "no safecrackers hired",
                             "vault_protected": True}
            if loot and target["insurance_claims"] > 0:
                reimbursed = int(loot * 0.8)
                target["insurance_claims"] -= 1
                target["wallet"] += reimbursed
            player["wallet"] += loot
            player["clash"]["wins"] += 1
            player["clash"]["looted"] += loot
            target["clash"]["losses"] += 1
            target["clash"]["lost"] += loot - reimbursed
            if d < a * 0.25:
                target["icu_until"] = now + _ICU_SECONDS
            casualties = {"attacker": self._casualties(player, 0.02),
                          "defender": self._casualties(target, 0.10)}
        else:
            player["clash"]["losses"] += 1
            target["clash"]["wins"] += 1
            casualties = {"attacker": self._casualties(player, 0.10),
                          "defender": self._casualties(target, 0.02)}
        reply = (f"⚔️ CLASH @{name}: {'VICTORY' if won else 'DEFEAT'}"
                 f" · ATK {a:,} vs DEF {d:,} · win odds "
                 f"{prob * 100:.0f}% (roll {roll:.2f}) · loot "
                 f"₦{loot:,} (cap ₦{loot_cap:,})"
                 + (f" · insurance reimbursed ₦{reimbursed:,}"
                    if reimbursed else "")
                 + (f" · safecracker cracked {VAULT_LABEL} "
                    f"+₦{safecrack.get('taken', 0):,} "
                    "(disclosed counterplay)"
                    if safecrack.get("cracked")
                    else f" · 🔐 {VAULT_LABEL} untouched "
                         "(only hired safecrackers can crack "
                         "it, disclosed counterplay)"
                    if won and safecrack.get("vault_protected")
                    or won and safecrack.get("attempted")
                    else ""))
        return self._ok("clash", reply, {
            "won": won, "win_probability": prob, "roll": roll,
            "attack": a, "defense": d, "loot": loot,
            "loot_cap": loot_cap,
            "insurance_reimbursed": reimbursed,
            "safecrack": safecrack, "casualties": casualties,
            "record": dict(player["clash"])})

    def _cmd_bankheist(self, state, player, member, args, *, role,
                       now):
        if player["watchlist_until"] > now:
            return self._no(
                "bankheist", "👁️ FBI watchlist — heists barred, "
                f"{self._fmt_left(player['watchlist_until'] - now)}"
                " left.")
        if player["ammo"] <= 0:
            return self._no("bankheist",
                            "need a gun — .buy gun first")
        s = self._strength(player)
        crackers = int(player["forces"].get("safecracker") or 0)
        # Transparent fairness: every term named in the receipt.
        bust = 0.35
        terms = {"base": 0.35}
        gear = -0.05 if player["vest_hits"] else 0.0
        forces = -min(0.15, s["attack"] / 200_000)
        crack = -min(0.10, crackers * 0.01)
        patrol = 0.15 if self._patrolling(now) else 0.0
        watch = 0.10 if player["busts"] else 0.0
        terms.update({"vest": gear, "forces": forces,
                      "safecrackers": crack, "patrol": patrol,
                      "prior_busts": watch})
        bust = min(0.80, max(0.05, bust + gear + forces + crack
                             + patrol + watch))
        roll = self._roll("heist", member, now,
                          player["wallet"], player["busts"])
        if roll >= bust:
            loot = 200_000 + min(5_000_000, s["attack"] * 10) \
                + crackers * 100_000
            player["wallet"] += loot
            return self._ok(
                "bankheist",
                f"🏦 BANK HEIST SUCCESS +₦{loot:,} · bust odds "
                f"were {bust * 100:.0f}% (roll {roll:.2f})",
                {"busted": False, "loot": loot,
                 "bust_probability": bust, "roll": roll,
                 "terms": terms})
        # FBI bust sequence, graded fairness: first bust strips
        # cash+weapons and freezes property; repeat bust while
        # sanctioned strips property too. Every leg receipted.
        player["busts"] += 1
        repeat = player["busts"] > 1
        forfeited = {"wallet": player["wallet"],
                     "bank": player["bank"],
                     "vault": player["bank"],
                     "weapons": int(player["items"].get("gun") or 0),
                     "ammo": player["ammo"],
                     "land_plots": 0, "estates": 0,
                     "property_frozen": not repeat}
        player["wallet"] = 0
        player["bank"] = 0
        player["items"]["gun"] = 0
        player["ammo"] = 0
        if repeat:
            forfeited["land_plots"] = sum(player["land"].values())
            forfeited["estates"] = len(player["estates"])
            player["land"] = {}
            player["plots"] = []
            player["estates"] = []
        player["frozen"] = not repeat
        player["watchlist_until"] = now + 7 * 86400
        player["deposit_blacklist_until"] = now + 86400
        player["jailed_until"] = now + 1800
        player["icu_until"] = now + _ICU_SECONDS
        reply = ("🚨 FBI BUST — laser grid ambush at the vault!\n"
                 f"💸 Forfeited wallet ₦{forfeited['wallet']:,} + "
                 f"{VAULT_LABEL} ₦{forfeited['bank']:,} + weapons "
                 f"{forfeited['weapons']}"
                 + (" + all properties stripped (repeat bust)"
                    if repeat else
                    " · properties frozen, not deleted (first bust)")
                 + f"\n👁️ FBI watchlist 7d · 🚫 deposit blacklist "
                 f"24h · 🔒 cyber-jail 30m (bail ₦{_BAIL:,}) · "
                 f"🏥 ICU 20m · bust odds were {bust * 100:.0f}% "
                 f"(roll {roll:.2f})")
        return self._ok("bankheist", reply, {
            "busted": True, "bust_probability": bust, "roll": roll,
            "terms": terms, "forfeited": forfeited,
            "watchlist_until": player["watchlist_until"],
            "deposit_blacklist_until":
                player["deposit_blacklist_until"],
            "jailed_until": player["jailed_until"],
            "icu_until": player["icu_until"], "bail": _BAIL})

    def _cmd_bail(self, state, player, member, args, *, role, now):
        target_name = args[0].lstrip("@") if args else member
        target = self._player(state, target_name)
        if target["jailed_until"] <= now:
            return self._ok("bail", f"🔓 @{target_name} not jailed.",
                            {"bailed": target_name, "bail": 0})
        if player["wallet"] + player["bank"] < _BAIL:
            return self._no("bail", f"bail ₦{_BAIL:,} — cash "
                            f"₦{player['wallet'] + player['bank']:,}")
        from_wallet = min(_BAIL, player["wallet"])
        player["wallet"] -= from_wallet
        player["bank"] -= _BAIL - from_wallet
        target["jailed_until"] = 0.0
        return self._ok(
            "bail", f"🔓 @{target_name} bailed out · ₦{_BAIL:,} "
            "(watchlist/blacklist/ICU still run their timers)",
            {"bailed": target_name, "bail": _BAIL})

    def _cmd_lockdown(self, state, player, member, args, *, role,
                      now):
        verb = args[0].lower() if args else "status"
        lockdown = state.setdefault("lockdown", {})
        until = float(lockdown.get("until") or 0)
        if verb in ("on", "start", "declare"):
            if role not in ("group_owner", "admin", "owner",
                            "warden"):
                return self._no(
                    "lockdown", "🛡️ Warden authority required — "
                    "group owner/admin declares Martial Law.")
            minutes = _amount(args[1]) if len(args) > 1 else 60
            if not minutes or minutes <= 0 or minutes > 1440:
                return self._no("lockdown",
                                ".lockdown on <minutes 1-1440>")
            lockdown.update({"until": now + minutes * 60,
                             "by": member, "declared": now})
            return self._ok(
                "lockdown", f"🚨 WARDEN MARTIAL LAW — lockdown "
                f"{minutes}m. Rob/clash/heist/shoot/nuke barred.",
                {"active": True, "remaining": minutes * 60,
                 "until": lockdown["until"], "by": member})
        if verb in ("off", "lift", "end"):
            if role not in ("group_owner", "admin", "owner",
                            "warden"):
                return self._no("lockdown",
                                "🛡️ Warden authority required.")
            lockdown.update({"until": 0.0, "by": member})
            return self._ok("lockdown",
                            "✅ Martial Law lifted by Warden.",
                            {"active": False, "remaining": 0})
        active = until > now
        return self._ok(
            "lockdown",
            ("🚨 Martial Law lockdown — "
             f"{self._fmt_left(until - now)} left, declared by "
             f"@{lockdown.get('by')}" if active
             else "✅ No lockdown. Streets open."),
            {"active": active,
             "remaining": max(0.0, until - now),
             "by": lockdown.get("by")})

    def _cmd_patrol(self, state, player, member, args, *, role,
                    now):
        patrolling = self._patrolling(now)
        into = int(now) % 3600
        if patrolling:
            left = 600 - into
            reply = ("🚔 Cyber Police patrolling now — rob "
                     f"cooldown 1m, heist bust odds +15%, "
                     f"{self._fmt_left(left)} of patrol left.")
        else:
            left = 3600 - into
            reply = ("🚔 Cyber Police off patrol — next window in "
                     f"{self._fmt_left(left)} (10m every hour). "
                     "Rob cooldown 1m still applies.")
        return self._ok("patrol", reply,
                        {"patrolling": patrolling,
                         "seconds_left": left,
                         "rob_cooldown": _COOLDOWNS["rob"]})

    # ── state-aware support ──────────────────────────────────
    def _state_snapshot(self, player) -> dict[str, Any]:
        return {"wallet": player["wallet"], "bank": player["bank"],
                "vault": player["bank"],
                "safe": player["bank"],
                "land_plots": sum(player["land"].values()),
                "land": dict(player["land"]),
                "insurance_claims": player["insurance_claims"],
                "icu": player["icu_until"] > 0,
                "positions": len(player["positions"])}

    # ── wave14 support: diagnosis, compensation, thread ─────
    @staticmethod
    def _issue_amount(low: str) -> int:
        best = 0
        for num, unit in re.findall(
                r"([\d][\d,]*\.?\d*)\s*(billion|million|bn|m|k)?\b",
                low):
            try:
                value = float(num.replace(",", ""))
            except ValueError:
                continue
            mult = {"billion": 10**9, "bn": 10**9,
                    "million": 10**6, "m": 10**6,
                    "k": 10**3}.get(unit or "", 1)
            if mult == 1 and value < 1000:
                continue
            best = max(best, int(value * mult))
        return best

    def _support_diagnose(self, state, player, member, issue,
                          now):
        """Instant state-aware diagnosis. Proven bug only when
        live state itself proves it — then compensation is
        owed, never on a bare claim."""
        low = issue.lower()
        snap = self._state_snapshot(player)
        evidence = [
            f"wallet ₦{snap['wallet']:,} · Personal Vault "
            f"₦{snap['bank']:,} · "
            f"land {snap['land_plots']} plots"]
        verdict, comp = "unproven", None
        pending = player.get("pending_game") or {}
        game_words = re.search(
            r"math|challenge|game|answer|solved|register|table|"
            r"quiz|riddle", low)
        if game_words and pending:
            kind = str(pending.get("kind") or "game")
            secret = pending.get("secret")
            given = pending.get("answer_given")
            solved = bool(pending.get("solved")) or (
                given is not None and secret is not None
                and str(given).lower() == str(secret).lower())
            paid = bool(pending.get("paid")
                        or pending.get("reward_paid"))
            expires = float(pending.get("expires_at")
                            or pending.get("deadline") or 0)
            status = str(pending.get("status") or "open")
            evidence.append(
                f"pending {kind}: status {status}, solved "
                f"{solved}, paid {paid}"
                + (f", expired {int(now - expires)}s ago"
                   if expires and expires < now else ""))
            if solved and not paid:
                cash = int(pending.get("reward")
                           or pending.get("prize") or 0)
                xp = int(pending.get("xp_reward")
                         or pending.get("xp") or 0)
                if not cash:
                    cash = 100000 if re.search(
                        r"impossible|challenge", low) else 5000
                if not xp:
                    xp = 2500 if cash >= 100000 else 5
                verdict = "proven_bug"
                comp = {"cash": cash, "xp": xp,
                        "reason": f"solved {kind} challenge "
                                  "never registered/paid; "
                                  "table left open"}
                evidence.append(
                    f"correct answer on record, reward "
                    f"₦{cash:,} + {xp} XP unpaid — bug proven "
                    "by live state")
            elif paid:
                verdict = "no_bug_found"
                evidence.append("reward already paid")
        locks = []
        if player.get("icu_until", 0) > now:
            locks.append("ICU")
        if player.get("jailed_until", 0) > now:
            locks.append("jail")
        if player.get("watchlist_until", 0) > now:
            locks.append("watchlist")
        if player.get("frozen"):
            locks.append("frozen")
        if locks:
            evidence.append("active locks: " + ", ".join(locks))
        if player.get("property_tax_due"):
            evidence.append(
                f"property tax due "
                f"₦{int(player['property_tax_due']):,}")
        if player.get("fbi_fines"):
            evidence.append(
                f"FBI fines ₦{int(player['fbi_fines']):,}")
        return {"verdict": verdict, "evidence": evidence,
                "compensation": comp, "state": snap,
                "locks": locks}

    @staticmethod
    def _ticket_tokens(text: str) -> set:
        stop = {"the", "a", "an", "my", "is", "it", "to",
                "and", "not", "did", "does", "that", "this",
                "was", "are", "on", "in", "of", "i"}
        return {w for w in re.findall(r"[a-z]+", text.lower())
                if w not in stop and len(w) > 2}

    def _support_duplicate(self, state, member, issue):
        tokens = self._ticket_tokens(issue)
        for t in state["tickets"]:
            if t["member"] != member:
                continue
            if t.get("status") not in ("open", "resolved",
                                       "closed"):
                continue
            other = self._ticket_tokens(t.get("issue", ""))
            if not tokens or not other:
                continue
            overlap = len(tokens & other)
            if overlap >= 3 and overlap / min(
                    len(tokens), len(other)) >= 0.6:
                return t
        return None

    @staticmethod
    def _sla_left(ticket, now) -> float:
        return float(ticket.get("sla_due") or 0) - now

    def _ticket_view(self, ticket, now):
        view = dict(ticket)
        view["sla_remaining"] = self._sla_left(ticket, now)
        view["sla_breached"] = bool(
            ticket.get("status") == "open"
            and view["sla_remaining"] < 0)
        return view

    def _cmd_support(self, state, player, member, args, *, role,
                     now):
        issue = " ".join(args).strip()
        low_issue = issue.lower()
        admin = role in ("admin", "group_owner", "owner",
                         "warden")
        if issue.lower() in ("help", "catalog") or \
                issue.lower().startswith("catalog "):
            q = issue[8:].strip() if issue.lower().startswith(
                "catalog ") else ""
            rows, total = catalog_rows(q)
            return self._ok("support", dynamic_help() + "\n"
                + "\n".join(f"• {r['kind']}: {r['symbol']}"
                            for r in rows)
                + f"\n{total} matches",
                {"catalog_counts": CATALOG_COUNTS, "rows": rows,
                 "catalog_census": catalog_census(),
                 "total": total})
        if low_issue in ("triage", "queue"):
            queue = [t for t in state["tickets"]
                     if t.get("status") == "open"]
            queue.sort(key=lambda t: (
                t.get("priority", "P3"),
                -int(t.get("impact") or 0), t.get("at", 0)))
            lines = ["🎫 Triage queue (priority, impact, oldest)"]
            lines += [
                f"• {t['id']} {t.get('priority', 'P3')} "
                f"impact ₦{int(t.get('impact') or 0):,} "
                f"{t.get('category', 'general')} @{t['member']} "
                f"SLA {self._fmt_left(self._sla_left(t, now))} "
                f"left: {t['issue']}"
                for t in queue] or ["• empty"]
            return self._ok("support", "\n".join(lines),
                            {"queue": [self._ticket_view(t, now)
                                       for t in queue]})
        if low_issue == "sla":
            open_t = [t for t in state["tickets"]
                      if t.get("status") == "open"]
            breached = [t for t in open_t
                        if self._sla_left(t, now) < 0]
            return self._ok(
                "support",
                f"⏱️ SLA: {len(open_t)} open, "
                f"{len(breached)} breached"
                + (": " + ", ".join(t["id"] for t in breached)
                   if breached else " — all within SLA"),
                {"open": len(open_t),
                 "breached": [self._ticket_view(t, now)
                              for t in breached]})
        parts = issue.split()
        verb = parts[0].lower() if parts else ""

        def _find(tid):
            return next((t for t in state["tickets"]
                         if t["id"] == tid.upper()), None)

        if verb == "reply" and len(parts) >= 3:
            ticket = _find(parts[1])
            if ticket is None:
                return self._no("support", f"no ticket {parts[1]}")
            if ticket["member"] != member and not admin:
                return self._no(
                    "support", "only the ticket owner or admin "
                    "can reply on this thread")
            if ticket.get("status") == "merged":
                return self._no(
                    "support", f"{ticket['id']} merged into "
                    f"{ticket.get('merged_into')}")
            text = " ".join(parts[2:])
            ticket.setdefault("thread", []).append(
                {"by": member, "at": now, "text": text,
                 "admin": admin and ticket["member"] != member})
            ticket["awaiting"] = "user" if (
                admin and ticket["member"] != member) else "dev"
            return self._ok(
                "support",
                f"💬 {ticket['id']} thread updated — awaiting "
                f"{ticket['awaiting']}",
                {"ticket": ticket["id"],
                 "thread": ticket["thread"],
                 "awaiting": ticket["awaiting"],
                 "status": ticket.get("status")})
        if verb == "rate" and len(parts) >= 3:
            ticket = _find(parts[1])
            if ticket is None:
                return self._no("support", f"no ticket {parts[1]}")
            if ticket["member"] != member:
                return self._no("support",
                                "only the ticket owner can rate")
            if ticket.get("status") not in ("resolved", "closed"):
                return self._no(
                    "support", "rate after resolution — ticket "
                    f"is {ticket.get('status')}")
            if ticket.get("rating"):
                return self._no(
                    "support", f"already rated "
                    f"{ticket['rating']}/5")
            try:
                rating = int(parts[2])
            except ValueError:
                rating = 0
            if not 1 <= rating <= 5:
                return self._no("support", "rate 1-5")
            ticket["rating"] = rating
            ticket["rated_at"] = now
            return self._ok(
                "support",
                f"⭐ {ticket['id']} rated {rating}/5 — thank you",
                {"ticket": ticket["id"], "rating": rating})
        if verb == "merge" and len(parts) >= 3:
            if not admin:
                return self._no("support", "merge is admin")
            src, dst = _find(parts[1]), _find(parts[2])
            if src is None or dst is None:
                return self._no("support", "no such ticket")
            if src["id"] == dst["id"]:
                return self._no("support", "same ticket")
            dst.setdefault("thread", []).append(
                {"by": member, "at": now, "admin": True,
                 "text": f"merged {src['id']} "
                         f"(@{src['member']}): {src['issue']}"})
            dst["merged_count"] = int(
                dst.get("merged_count") or 0) + 1
            dst["impact"] = int(dst.get("impact") or 0) + int(
                src.get("impact") or 0)
            src["status"] = "merged"
            src["merged_into"] = dst["id"]
            return self._ok(
                "support",
                f"🧩 {src['id']} merged into {dst['id']} "
                f"(@{dst['member']})",
                {"ticket": src["id"], "merged_into": dst["id"],
                 "status": "merged"})
        if verb == "resolve" and len(parts) >= 2:
            if not admin:
                return self._no("support", "resolve is admin")
            ticket = _find(parts[1])
            if ticket is None:
                return self._no("support", f"no ticket {parts[1]}")
            note = " ".join(parts[2:]).strip()
            if not note:
                return self._no(
                    "support", "resolve needs a proof note: "
                    ".support resolve <id> <what was done>")
            owner = self._player(state, ticket["member"])
            ticket["status"] = "resolved"
            ticket["resolution"] = note
            ticket["resolved_at"] = now
            ticket["awaiting"] = "user"
            ticket["proof"] = {
                "note": note, "by": member, "at": now,
                "state_after": self._state_snapshot(owner),
                "compensation": ticket.get("compensation")}
            notify = {"tag": ticket["member"],
                      "channel": "here",
                      "message": f"@{ticket['member']} ✅ "
                                 f"{ticket['id']} resolved: "
                                 f"{note}"}
            ticket["notify"] = notify
            return self._ok(
                "support",
                f"@{ticket['member']} ✅ {ticket['id']} "
                f"resolved: {note}\n🔎 Proof: wallet "
                f"₦{owner['wallet']:,} · Personal Vault "
                f"₦{owner['bank']:,}\n⭐ Rate: "
                f".support rate {ticket['id']} <1-5>",
                {"ticket": ticket["id"], "status": "resolved",
                 "proof": ticket["proof"], "notify": notify},
                menu=_menu("Support", [
                    {"id": f"floor:support:rate:{ticket['id']}:5",
                     "label": "⭐⭐⭐⭐⭐"},
                    {"id": "floor:tickets",
                     "label": "📋 My Tickets"}]))
        if not issue:
            return self._no(
                "support", ".support <issue> | reply <id> <msg> "
                "| rate <id> <1-5> | triage | sla | "
                "resolve <id> <proof> | merge <id> <id>")
        # duplicate report merges into the live ticket — no
        # second queue entry, no double compensation
        dup = self._support_duplicate(state, member, issue)
        if dup is not None:
            dup.setdefault("thread", []).append(
                {"by": member, "at": now,
                 "text": f"duplicate report merged: {issue}"})
            dup["merged_count"] = int(
                dup.get("merged_count") or 0) + 1
            return self._ok(
                "support",
                f"🧩 Already on it — merged into {dup['id']} "
                f"({dup.get('status')}). No double ticket, "
                "no double payout.",
                {"ticket": dup["id"], "merged_into": dup["id"],
                 "status": dup.get("status"),
                 "wallet": player["wallet"],
                 "compensation": dup.get("compensation")},
                menu=_menu("Support", [
                    {"id": "floor:tickets",
                     "label": "📋 My Tickets"},
                    {"id": "floor:shop",
                     "label": "🛒 Games Hub"}]))
        snap = self._state_snapshot(player)
        diag = self._support_diagnose(state, player, member,
                                      issue, now)
        ticket_id = "SUP-" + hashlib.sha256(
            f"{member}:{now}:{issue}".encode()
        ).hexdigest()[:4].upper()
        low = issue.lower()
        decision, reason = "open", (
            "Logged in the live queue — we will tag you here "
            "when reviewed.")
        if re.search(r"delete|wipe|remove", low) and re.search(
                r"1m|million|billion|rich|balance", low):
            decision = "declined"
            reason = ("We cannot delete or wipe players or their "
                      "balances for being wealthy. Progress is "
                      "protected — yours included: wallet "
                      f"₦{snap['wallet']:,}, Personal Vault "
                      f"₦{snap['bank']:,}, {snap['land_plots']} "
                      "land plots, all safe.")
        elif re.search(r"restart|reset|season", low):
            decision = "declined"
            reason = ("No game or season reset happened — only a "
                      "routine restart. Your progress is safe "
                      f"and intact: wallet ₦{snap['wallet']:,}, "
                      f"Personal Vault ₦{snap['bank']:,}, "
                      f"{snap['land_plots']} land plots.")
        elif re.search(r"balance|money|wallet|disappeared|gone",
                       low):
            reason = ("Checked your live state: wallet "
                      f"₦{snap['wallet']:,}, Personal Vault "
                      f"₦{snap['bank']:,}, {snap['land_plots']} "
                      "land plots. If a leg still looks wrong, "
                      "reply with the command and time.")
        # priority by impact: amount at stake first, then
        # lockout/security, then category
        impact = self._issue_amount(low)
        if diag["compensation"]:
            impact = max(impact, diag["compensation"]["cash"])
        if impact >= 1_000_000 or re.search(
                r"hacked|stolen|banned|locked|urgent", low):
            priority, sla_hours = "P1", 1
        elif impact >= 50_000 or re.search(
                r"disappeared|gone|balance|money|wallet|tax|"
                r"fine|heist|land|rent", low):
            priority, sla_hours = "P2", 8
        else:
            priority, sla_hours = "P3", 24
        category = ("money" if re.search(
            r"balance|money|wallet|tax|fine|rent", low) else
            "security" if re.search(r"hacked|stolen|banned", low)
            else "gameplay" if re.search(
                r"heist|land|quest|work|math|game|challenge|"
                r"slots", low) else "general")
        ticket = {"id": ticket_id, "member": member,
                  "issue": issue, "decision": decision,
                  "reason": reason, "state": snap, "at": now,
                  "priority": priority, "category": category,
                  "impact": impact,
                  "sla_hours": sla_hours,
                  "sla_due": now + sla_hours * 3600,
                  "diagnosis": {"verdict": diag["verdict"],
                                "evidence": diag["evidence"]},
                  "thread": [{"by": member, "at": now,
                              "text": issue}],
                  "awaiting": "dev", "rating": None,
                  "compensation": None,
                  "status": "closed" if decision == "declined"
                  else "open"}
        notify = None
        if diag["verdict"] == "proven_bug" and \
                diag["compensation"]:
            comp = dict(diag["compensation"])
            player["wallet"] += comp["cash"]
            player["xp"] = int(player.get("xp") or 0) \
                + comp["xp"]
            pending = player.get("pending_game") or {}
            pending["paid"] = True
            pending["status"] = "closed"
            pending["compensated_ticket"] = ticket_id
            player["pending_game"] = pending
            comp["paid_at"] = now
            ticket["compensation"] = comp
            ticket["status"] = "resolved"
            ticket["decision"] = "auto-compensated"
            ticket["resolved_at"] = now
            ticket["awaiting"] = "user"
            ticket["resolution"] = (
                f"bug proven by live state; compensated "
                f"₦{comp['cash']:,} + {comp['xp']} XP, "
                "table closed")
            ticket["proof"] = {
                "note": ticket["resolution"], "by": "devon",
                "at": now,
                "state_after": self._state_snapshot(player),
                "compensation": comp}
            notify = {"tag": member, "channel": "here",
                      "message": f"@{member} ✅ {ticket_id} "
                                 "resolved with compensation"}
            ticket["notify"] = notify
            reason = (f"Bug proven — compensated "
                      f"₦{comp['cash']:,} + {comp['xp']} XP "
                      f"now. Wallet ₦{player['wallet']:,}. "
                      "Table closed; no waiting on devs.")
        state["tickets"].append(ticket)
        reply = (f"🎫 SUPPORT TICKET {ticket_id} "
                 f"{'SUBMITTED' if ticket['status'] == 'open' else ticket['status'].upper()}\n"
                 f"👤 @{member} · {ticket['status'].upper()}\n"
                 f"📝 \"{issue}\"\n"
                 f"🔍 Instant diagnosis: {diag['verdict']}\n"
                 + "\n".join(f"• {e}" for e in diag["evidence"])
                 + f"\n💬 {reason}\n"
                 f"📊 State: wallet ₦{player['wallet']:,} · "
                 f"Personal Vault ₦{snap['bank']:,} · land "
                 f"{snap['land_plots']} plots · insurance "
                 f"{snap['insurance_claims']} claims\n"
                 f"⏱️ {priority} · {category} · impact "
                 f"₦{impact:,} · SLA {sla_hours}h "
                 f"({self._fmt_left(sla_hours * 3600)} left)\n"
                 f"🧵 Reply: .support reply {ticket_id} <msg>")
        return self._ok(
            "support", reply,
            {"ticket": ticket_id, "decision": ticket["decision"],
             "status": ticket["status"],
             "priority": priority, "category": category,
             "impact": impact, "sla_hours": sla_hours,
             "sla_due": ticket["sla_due"],
             "sla_remaining": ticket["sla_due"] - now,
             "diagnosis": ticket["diagnosis"],
             "compensation": ticket["compensation"],
             "wallet": player["wallet"],
             "notify": notify, "state": snap},
            menu=_menu("Support", [
                {"id": "floor:tickets",
                 "label": "📋 My Tickets"},
                {"id": "floor:shop", "label": "🛒 Games Hub"}]))

    def _cmd_tickets(self, state, player, member, args, *, role,
                     now):
        admin = role in ("admin", "group_owner", "owner",
                         "warden")
        if args:
            tid = args[0].upper()
            ticket = next((t for t in state["tickets"]
                           if t["id"] == tid), None)
            if ticket is None:
                return self._no("tickets", f"no ticket {tid}")
            if ticket["member"] != member and not admin:
                return self._no("tickets",
                                "not your ticket")
            view = self._ticket_view(ticket, now)
            thread = "\n".join(
                f"• @{m['by']}: {m['text']}"
                for m in ticket.get("thread", []))
            return self._ok(
                "tickets",
                f"🎫 {tid} {ticket.get('status')} · "
                f"{ticket.get('priority', 'P3')} · SLA "
                f"{self._fmt_left(view['sla_remaining'])} left"
                + (" (BREACHED)" if view["sla_breached"]
                   else "")
                + f"\n📝 {ticket['issue']}\n🧵\n{thread}",
                {"ticket": view,
                 "sla_remaining": view["sla_remaining"]})
        mine = [self._ticket_view(t, now)
                for t in state["tickets"]
                if t["member"] == member]
        lines = [
            f"🎫 {t['id']} {t['status']} "
            f"{t.get('priority', 'P3')} SLA "
            f"{self._fmt_left(t['sla_remaining'])} left: "
            f"{t['issue']}"
            for t in mine] or ["🎫 No tickets yet."]
        return self._ok("tickets", "\n".join(lines),
                        {"tickets": mine},
                        menu=_menu("Support", [
                            {"id": "floor:tickets",
                             "label": "📋 My Tickets"},
                            {"id": "floor:shop",
                             "label": "🛒 Games Hub"}]))

    # ── wave5 census: help/economy/family/federation ────────
    def _cmd_help(self, state, player, member, args, *, role, now):
        return _help_reply(args)

    def _cmd_menu(self, state, player, member, args, *, role, now):
        return _help_reply(args)

    def _cmd_register(self, state, player, member, args, *, role, now):
        if player.get("registered") and player.get("dormant"):
            player["dormant"] = False
            return self._ok(
                "register",
                "🌅 Welcome back — dormant profile resumed, "
                f"nothing was deleted. Wallet "
                f"₦{player['wallet']:,}, state "
                f"{player.get('home_state') or 'lagos'}",
                {"welcome_bonus": 0, "resumed": True,
                 "wallet": player["wallet"],
                 "home_state": player.get("home_state")})
        if player.get("registered"):
            return self._no("register", "already registered — citizen profile live")
        player["registered"] = True
        player["wallet"] += 2500
        player["xp"] = player.get("xp", 0) + 10
        home = list(STATES)[int(hashlib.sha256(
            str(member).encode()).hexdigest()[:4], 16)
            % len(STATES)]
        player["home_state"] = home
        player["location_state"] = home
        return self._ok("register",
                        "🇳🇬 Citizen registered — welcome bonus ₦2,500. "
                        f"Placed in {STATES[home]['name']} (1 of 37 "
                        "states+FCT). Unlocks work, Monopoly, "
                        "stocks, crypto, clubs, elections. "
                        f"Wallet ₦{player['wallet']:,}. Try .quest, .daily, .jobs",
                        {"welcome_bonus": 2500, "wallet": player["wallet"],
                         "home_state": home,
                         "unlocks": ["work", "monopoly", "stocks",
                                     "crypto", "clubs",
                                     "elections"]},
                        menu=_menu("Start", [
                            {"id": "floor:quest", "label": "🧭 Quest"},
                            {"id": "floor:daily", "label": "🎁 Daily"},
                            {"id": "floor:jobs", "label": "💼 Jobs"}]))

    def _claim(self, player, kind, amount, period, now):
        key = f"last_{kind}"
        last = float(player.get(key) or 0)
        if last and now - last < period:
            return None, self._fmt_left(period - (now - last))
        player[key] = now
        player["wallet"] += amount
        return amount, None

    def _cmd_daily(self, state, player, member, args, *, role, now):
        bonus = int(5000 * self._benefits(player)
                    ["daily_bonus_pct"] / 100)
        amount, left = self._claim(
            player, "daily", 5000 + bonus, 86400, now)
        if amount is None:
            return self._no("daily", f"🎁 Daily already claimed — {left} left")
        return self._ok(
            "daily",
            f"🎁 Daily +₦{amount:,} · wallet ₦{player['wallet']:,}"
            + (f" (tier/VIP bonus +₦{bonus:,})" if bonus else ""),
            {"amount": amount, "benefit_bonus": bonus,
             "wallet": player["wallet"]})

    def _cmd_claim(self, state, player, member, args, *, role, now):
        return self._cmd_daily(state, player, member, args, role=role, now=now)

    def _cmd_weekly(self, state, player, member, args, *, role, now):
        bonus = int(40000 * self._benefits(player)
                    ["daily_bonus_pct"] / 100)
        amount, left = self._claim(
            player, "weekly", 40000 + bonus, 7 * 86400, now)
        if amount is None:
            return self._no("weekly", f"🎁 Weekly already claimed — {left} left")
        return self._ok(
            "weekly",
            f"🎁 Weekly +₦{amount:,} · wallet ₦{player['wallet']:,}"
            + (f" (tier/VIP bonus +₦{bonus:,})" if bonus else ""),
            {"amount": amount, "benefit_bonus": bonus,
             "wallet": player["wallet"]})

    def _cmd_checkin(self, state, player, member, args, *, role, now):
        day = int(now // 86400)
        if player.get("checkin_day") == day:
            return self._no("checkin", "✅ already checked in today")
        player["streak"] = int(player.get("streak") or 0) + 1 \
            if player.get("checkin_day") == day - 1 else 1
        player["checkin_day"] = day
        amount = 1000 * min(player["streak"], 7)
        player["wallet"] += amount
        return self._ok("checkin",
                        f"✅ Check-in streak {player['streak']}d +₦{amount:,}",
                        {"streak": player["streak"], "amount": amount})

    def _cmd_quest(self, state, player, member, args, *, role, now):
        steps = [
            ("register", bool(player.get("registered"))),
            ("claim daily", bool(player.get("last_daily"))),
            ("get a job (.jobs/.apply)", bool(player.get("job"))),
            ("own land (.buyland)", sum(player["land"].values()) > 0),
            ("join family or gang life (.family)", bool(player.get("spouse"))),
        ]
        done = sum(1 for _, ok in steps if ok)
        lines = [f"🧭 Starter quest {done}/{len(steps)}"] + [
            f"{'✅' if ok else '⬜'} {name}" for name, ok in steps]
        return self._ok("quest", "\n".join(lines),
                        {"steps": [n for n, _ in steps], "done": done})

    def _cmd_jobs(self, state, player, member, args, *, role, now):
        lines = ["💼 Career ladder — .apply <job>, then .work"]
        for jid, j in JOBS.items():
            lines.append(f"• {jid}: {j['name']} tier{j['tier']} "
                         f"₦{j['pay']:,}/shift")
        return self._ok("jobs", "\n".join(lines),
                        {"jobs": list(JOBS)},
                        menu=_menu("Jobs", [
                            {"id": f"floor:apply {j}", "label": f"💼 {JOBS[j]['name']}"}
                            for j in JOBS]))

    def _cmd_apply(self, state, player, member, args, *, role, now):
        jid = (args[0].lower() if args else "")
        if jid not in JOBS:
            return self._no("apply", f"unknown job — .jobs lists {', '.join(JOBS)}")
        player["job"] = jid
        return self._ok("apply", f"💼 Hired: {JOBS[jid]['name']} — .work to earn",
                        {"job": jid})

    def _cmd_work(self, state, player, member, args, *, role, now):
        jid = player.get("job") or "hustler"
        job = JOBS[jid]
        count = 1
        if args and args[0].lower() != "all":
            count = max(1, min(10, _amount(args[0]) or 1))
        elif args:
            count = 5
        state_econ = STATES.get(
            player.get("location_state")
            or player.get("home_state") or "lagos", STATES["lagos"])
        gross = int(job["pay"] * count
                    * int(player.get("job_level") or 1)
                    * state_econ["work_mult"])
        tax_rate = float(state["federal_tax_rate"]
                         if state.get("federal_tax_rate")
                         is not None else 0.05)
        fed_tax = int(gross * tax_rate)
        benefit_bonus = int(gross * self._benefits(player)
                            ["work_bonus_pct"] / 100)
        pay = gross - fed_tax + benefit_bonus
        state["council_pool"] = int(
            state.get("council_pool") or 0) + fed_tax
        player["wallet"] += pay
        player["xp"] = player.get("xp", 0) + count
        if player["xp"] >= 20 * int(player.get("job_level") or 1):
            player["job_level"] = int(player.get("job_level") or 1) + 1
        return self._ok("work",
                        f"🛠️ {job['name']} x{count} +₦{pay:,} · wallet "
                        f"₦{player['wallet']:,} · level {player['job_level']}",
                        {"pay": pay, "gross": gross,
                         "benefit_bonus": benefit_bonus,
                         "federal_tax": fed_tax,
                         "state": state_econ["name"],
                         "work_mult": state_econ["work_mult"],
                         "job": jid, "wallet": player["wallet"]})

    def _cmd_loan(self, state, player, member, args, *, role, now):
        amount = _amount(args[0]) if args else None
        if not amount or amount <= 0:
            return self._no("loan", "usage: .loan <amount>")
        limit = 100000 + player["bank"] + sum(player["land"].values()) * 20000
        if int(player.get("debt") or 0) + amount > limit:
            return self._no("loan", f"🏦 credit limit ₦{limit:,} — grow bank/land")
        debt = int(amount * 1.10)
        player["debt"] = int(player.get("debt") or 0) + debt
        player["wallet"] += amount
        return self._ok("loan",
                        f"🏦 Loan +₦{amount:,} · debt ₦{player['debt']:,} "
                        "(10% interest, .repay all)",
                        {"amount": amount, "debt": player["debt"]})

    def _cmd_repay(self, state, player, member, args, *, role, now):
        debt = int(player.get("debt") or 0)
        if debt <= 0:
            return self._no("repay", "no debt — clean")
        amount = _amount(args[0], debt) if args else debt
        amount = min(debt, amount or debt, player["wallet"] + player["bank"])
        if amount <= 0:
            return self._no("repay", "no funds to repay")
        from_wallet = min(player["wallet"], amount)
        player["wallet"] -= from_wallet
        player["bank"] -= amount - from_wallet
        player["debt"] = debt - amount
        return self._ok("repay", f"🏦 Repaid ₦{amount:,} · debt ₦{player['debt']:,}",
                        {"paid": amount, "debt": player["debt"]})

    def _cmd_crash(self, state, player, member, args, *, role, now):
        stake = _amount(args[0]) if args else None
        target = 2.0
        if len(args) > 1:
            try:
                target = float(args[1].lower().rstrip("x"))
            except ValueError:
                target = 2.0
        if not stake or stake <= 0 or target <= 1.0:
            return self._no("crash", "usage: .crash 5000 2.5x")
        if player["wallet"] < stake:
            return self._no("crash", "insufficient wallet")
        roll = self._roll(member, now, stake, target)
        edge = 0.03
        crash_point = max(1.0, round((1 - edge) / max(roll, 0.01), 2))
        crash_point = min(crash_point, 100.0)
        if crash_point >= target:
            profit = int(stake * (target - 1))
            player["wallet"] += profit
            reply = (f"🚀 Crash {crash_point}x — cashed {target}x "
                     f"+₦{profit:,} (house edge 3%)")
            payout = stake + profit
        else:
            player["wallet"] -= stake
            reply = f"💥 Crashed {crash_point}x before {target}x — -₦{stake:,}"
            payout = 0
        return self._ok("crash", reply,
                        {"crash_point": crash_point, "target": target,
                         "stake": stake, "payout": payout,
                         "house_edge": edge, "wallet": player["wallet"]})

    def _cmd_rain(self, state, player, member, args, *, role, now):
        total = _amount(args[0]) if args else None
        shares = _amount(args[1]) if len(args) > 1 else 10
        if not total or total <= 0 or not shares or shares <= 0:
            return self._no("rain", "usage: .rain 5000000 10")
        if player["wallet"] < total:
            return self._no("rain", "insufficient wallet for rain")
        player["wallet"] -= total
        state["rain"] = {"total": total, "shares": shares,
                         "left": shares, "each": total // shares,
                         "grabbed": [], "by": member, "at": now}
        return self._ok("rain",
                        f"🌧️ Cash rain ₦{total:,} · {shares} shares of "
                        f"₦{total // shares:,} — .grab fast!",
                        {"total": total, "shares": shares,
                         "each": total // shares})

    def _cmd_grab(self, state, player, member, args, *, role, now):
        rain = state.get("rain") or {}
        if not rain or int(rain.get("left") or 0) <= 0:
            return self._no("grab", "no cash rain active")
        if member in rain.get("grabbed", []):
            return self._no("grab", "already grabbed this rain")
        amount = int(rain["each"])
        rain["left"] -= 1
        rain.setdefault("grabbed", []).append(member)
        player["wallet"] += amount
        return self._ok("grab", f"🌧️ Grabbed ₦{amount:,} · wallet ₦{player['wallet']:,}",
                        {"amount": amount, "left": rain["left"]})

    def _cmd_odds(self, state, player, member, args, *, role, now):
        lines = ["⚽ Devon book odds (house book, not a live feed) — "
                 ".matchbet <id> <1|X|2> <stake>"]
        for m in MATCHES:
            lines.append(f"• {m['id']} {m['home']} vs {m['away']}: "
                         f"1={m['odds']['1']} X={m['odds']['X']} 2={m['odds']['2']}")
        return self._ok("odds", "\n".join(lines), {"matches": MATCHES})

    def _cmd_matchbet(self, state, player, member, args, *, role, now):
        if len(args) < 3:
            return self._no("matchbet", "usage: .matchbet EPL1 1 5000")
        match = next((m for m in MATCHES if m["id"] == args[0].upper()), None)
        pick = args[1].upper()
        stake = _amount(args[2])
        if not match or pick not in match["odds"] or not stake:
            return self._no("matchbet", "unknown match/pick/stake — .odds")
        if player["wallet"] < stake:
            return self._no("matchbet", "insufficient wallet")
        player["wallet"] -= stake
        potential = int(stake * match["odds"][pick])
        player.setdefault("bets", []).append(
            {"match": match["id"], "pick": pick, "stake": stake,
             "potential": potential, "at": now, "status": "open"})
        return self._ok("matchbet",
                        f"⚽ {match['id']} pick {pick} ₦{stake:,} @ "
                        f"{match['odds'][pick]} → potential ₦{potential:,}",
                        {"potential": potential, "stake": stake})

    def _cmd_family(self, state, player, member, args, *, role, now):
        return self._ok("family",
                        f"👨‍👩‍👧 Spouse: {player.get('spouse') or 'none'} · "
                        f"children: {', '.join(player.get('children') or []) or 'none'} · "
                        f"bond {player.get('bond') or 0}",
                        {"spouse": player.get("spouse"),
                         "children": list(player.get("children") or []),
                         "bond": player.get("bond") or 0},
                        menu=_menu("Family", [
                            {"id": "floor:date", "label": "💘 Date"},
                            {"id": "floor:adopt", "label": "👶 Adopt"}]))

    def _cmd_marry(self, state, player, member, args, *, role, now):
        if player.get("spouse"):
            return self._no("marry", "already married — .divorce first")
        if not args:
            return self._no("marry", "usage: .marry @user")
        target = args[0].lstrip("@")
        other = self._player(state, target)
        if other.get("spouse"):
            return self._no("marry", f"@{target} already married")
        other["proposal_from"] = member
        return self._ok("marry",
                        f"💍 Proposal sent to @{target} — they type .acceptmarry",
                        {"proposal": target})

    def _cmd_acceptmarry(self, state, player, member, args, *, role, now):
        proposer = player.get("proposal_from")
        if not proposer:
            return self._no("acceptmarry", "no proposal waiting")
        other = self._player(state, proposer)
        player["spouse"] = proposer
        other["spouse"] = member
        player["proposal_from"] = None
        player["bond"] = other["bond"] = 1
        return self._ok("acceptmarry", f"💒 Married @{proposer}!",
                        {"spouse": proposer})

    def _cmd_date(self, state, player, member, args, *, role, now):
        if not player.get("spouse"):
            return self._no("date", "no spouse — .marry @user first")
        cost = 5000
        if player["wallet"] < cost:
            return self._no("date", f"date costs ₦{cost:,}")
        player["wallet"] -= cost
        player["bond"] = int(player.get("bond") or 0) + 1
        allowance = 1000 * player["bond"]
        player["wallet"] += allowance
        return self._ok("date",
                        f"💘 Date with @{player['spouse']} bond {player['bond']} "
                        f"· family allowance +₦{allowance:,}",
                        {"bond": player["bond"], "allowance": allowance})

    def _cmd_adopt(self, state, player, member, args, *, role, now):
        if not args:
            return self._no("adopt", "usage: .adopt <name>")
        name = " ".join(args)
        player.setdefault("children", []).append(name)
        return self._ok("adopt", f"👶 Adopted {name} into the family",
                        {"children": list(player["children"])})

    def _cmd_divorce(self, state, player, member, args, *, role, now):
        spouse = player.get("spouse")
        if not spouse:
            return self._no("divorce", "not married")
        other = self._player(state, spouse)
        other["spouse"] = None
        player["spouse"] = None
        player["bond"] = 0
        return self._ok("divorce", f"💔 Divorced @{spouse} — children stay listed",
                        {"spouse": None})

    def _cmd_states(self, state, player, member, args, *, role, now):
        lines = ["🇳🇬 Federation — 36 states + FCT"]
        for sid, st in STATES.items():
            lines.append(
                f"• {st['name']} ({sid}) · {st['capital']} · "
                f"{st['sector']} work x{st['work_mult']} "
                f"land x{st['land_mult']} heist "
                f"x{st['heist_mult']}")
        return self._ok("states", "\n".join(lines),
                        {"states": list(STATES),
                         "economies": {k: dict(v) for k, v
                                       in STATES.items()}},
                        menu=_menu("States", [
                            {"id": f"floor:travel:{sid}",
                             "label": f"✈️ {st['name']}",
                             "blurb": st["hub"]}
                            for sid, st in list(STATES.items())[:10]]))

    # ── wave12 elections ────────────────────────────────────
    _CAMPAIGN = {
        "rally": {"cost": 50000, "clout": 10, "pop": 2,
                  "cooldown": 7200, "cap": 3},
        "ad": {"cost": 150000, "clout": 25, "pop": 5,
               "cooldown": 21600, "cap": 3},
        "townhall": {"cost": 20000, "clout": 6, "pop": 3,
                     "cooldown": 3600, "cap": 3},
    }
    _TERM_LIMIT = 2

    def _elections(self, state):
        el = state.setdefault("elections", {})
        el.setdefault("races", {})
        el.setdefault("history", [])
        el.setdefault("terms", {})
        el.setdefault("referendum", None)
        el.setdefault("impeach", None)
        el.setdefault("laws", [])
        return el

    def _race(self, state, office, sid, now):
        el = self._elections(state)
        key = "pres" if office == "pres" else f"gov:{sid}"
        race = el["races"].get(key)
        if race is None:
            incumbent = (state.get("president") if office == "pres"
                         else (state.get("governors") or {}).get(sid))
            race = {"office": office, "state": sid, "cycle": 1,
                    "candidates": {}, "ballots": {},
                    "debate_poll": {}, "phase": "nomination",
                    "nomination_ends": now + 12 * 3600,
                    "voting_ends": now + 24 * 3600,
                    "incumbent": incumbent, "term_ends": 0,
                    "seq": 0}
            el["races"][key] = race
        self._advance_race(state, race, now)
        return race

    def _advance_race(self, state, race, now):
        if race["phase"] == "nomination" \
                and now > race["nomination_ends"]:
            race["phase"] = "voting"
        if race["phase"] == "voting" and now > race["voting_ends"] \
                and race["candidates"]:
            self._close_race(state, race, now)

    @staticmethod
    def _cand_rows(race):
        votes: dict[str, int] = {}
        for target in race["ballots"].values():
            votes[target] = votes.get(target, 0) + 1
        rows = []
        for member, cand in race["candidates"].items():
            pop = len(cand.get("endorsements") or []) \
                + int(cand.get("pop") or 0)
            rows.append({
                "member": member, "slogan": cand["slogan"],
                "tax_pct": cand["tax_pct"],
                "votes": votes.get(member, 0),
                "endorsements": len(cand.get("endorsements") or []),
                "pop_bonus": pop,
                "clout": int(cand.get("clout") or 0),
                "score": votes.get(member, 0) + pop,
                "seq": cand.get("seq", 0),
                "campaigns": dict(cand.get("campaigns") or {}),
                "debate": cand.get("debate", "")})
        rows.sort(key=lambda r: (-r["score"], -r["votes"],
                                 r["seq"]))
        return rows

    def _resolve_cand(self, race, arg):
        cands = sorted(race["candidates"].items(),
                       key=lambda kv: kv[1].get("seq", 0))
        if str(arg).isdigit():
            idx = int(arg) - 1
            return cands[idx][0] if 0 <= idx < len(cands) else None
        name = str(arg).lstrip("@")
        return name if name in race["candidates"] else None

    def _race_title(self, race):
        if race["office"] == "pres":
            return "👑 Federal President"
        st = STATES[race["state"]]
        return f"🏛️ {st['name']} Governor"

    def _race_centre(self, state, race, now, command):
        rows = self._cand_rows(race)
        top = max([r["score"] for r in rows], default=0)
        ordered = sorted(rows, key=lambda r: r["seq"])
        numbers = {r["member"]: i + 1
                   for i, r in enumerate(ordered)}
        if race["phase"] == "nomination":
            left = race["nomination_ends"] - now
            phase = f"NOMINATION · {self._fmt_left(left)} left"
        else:
            left = race["voting_ends"] - now
            phase = f"VOTING · {self._fmt_left(left)} left"
        lines = [f"🗳️ {self._race_title(race)} election "
                 f"({phase}) · cycle {race['cycle']}"]
        if race.get("incumbent"):
            lines.append(f"Incumbent: @{race['incumbent']}")
        if not rows:
            lines.append("No candidates yet — "
                         + (".pres run <tax%> <slogan>"
                            if race["office"] == "pres" else
                            f".gov run {race['state']} <tax%> "
                            "<slogan>"))
        for r in rows:
            filled = round(10 * r["score"] / top) if top else 0
            bar = "█" * filled + "░" * (10 - filled)
            lines.append(
                f"{numbers[r['member']]}. @{r['member']} "
                f"“{r['slogan']}” tax {r['tax_pct']}% · "
                f"{bar} {r['score']} "
                f"({r['votes']} votes + {r['pop_bonus']} pop · "
                f"{r['endorsements']} endorsements · "
                f"{r['clout']} clout)")
        lines.append("Citizens vote — council votes too, "
                     "one ballot each, movable until close.")
        menu_rows = []
        for r in ordered[:8]:
            if race["office"] == "pres":
                tid = f"floor:vote:pres:{r['member']}"
            else:
                tid = (f"floor:vote:gov:{race['state']}:"
                       f"{r['member']}")
            menu_rows.append({
                "id": tid,
                "label": f"🗳️ Vote @{r['member']}",
                "blurb": f"{r['slogan']} · tax {r['tax_pct']}%"})
        menu_rows += [
            {"id": "floor:pres", "label": "👑 President"},
            {"id": "floor:gov", "label": "🏛️ Governors 36+FCT"},
            {"id": "floor:referendum",
             "label": "📜 Referendum"},
            {"id": "floor:debate", "label": "🎙️ Debate"}]
        return self._ok(
            command, "\n".join(lines),
            {"office": race["office"], "state": race["state"],
             "phase": race["phase"], "cycle": race["cycle"],
             "candidates": rows,
             "incumbent": race.get("incumbent"),
             "nomination_ends": race["nomination_ends"],
             "voting_ends": race["voting_ends"]},
            menu=_menu("Voting Centre", menu_rows))

    def _close_race(self, state, race, now):
        el = self._elections(state)
        rows = self._cand_rows(race)
        key = ("pres" if race["office"] == "pres"
               else f"gov:{race['state']}")
        winner = rows[0]["member"] if rows else None
        tax_pct = rows[0]["tax_pct"] if rows else None
        if winner:
            race["incumbent"] = winner
            race["term_ends"] = now + 7 * 86400
            terms = el["terms"].setdefault(key, {})
            terms[winner] = int(terms.get(winner) or 0) + 1
            if race["office"] == "pres":
                state["president"] = winner
                state["federal_tax_rate"] = tax_pct / 100.0
                state["votes"] = {r["member"]: r["votes"]
                                   for r in rows}
            else:
                state.setdefault("governors", {})[race["state"]] \
                    = winner
                state.setdefault("state_tax_rates", {})[
                    race["state"]] = tax_pct / 100.0
            el["history"].append({
                "office": race["office"], "state": race["state"],
                "cycle": race["cycle"], "winner": winner,
                "tax_pct": tax_pct,
                "score": rows[0]["score"],
                "votes": rows[0]["votes"],
                "slogan": rows[0]["slogan"], "at": now})
        race["candidates"] = {}
        race["ballots"] = {}
        race["debate_poll"] = {}
        race["cycle"] = int(race.get("cycle") or 1) + 1
        race["phase"] = "nomination"
        race["nomination_ends"] = now + 12 * 3600
        race["voting_ends"] = now + 24 * 3600
        return winner, tax_pct

    def _running_elsewhere(self, state, member, office, sid, now):
        el = self._elections(state)
        for race in el["races"].values():
            if member in race["candidates"] and not (
                    race["office"] == office
                    and race.get("state") == sid):
                return self._race_title(race)
        return None

    def _election_run(self, state, player, member, office, sid,
                      rest, *, role, now, command):
        race = self._race(state, office, sid, now)
        if role == "council":
            return self._no(
                command, "🏛️ Council members vote but cannot "
                "run while seated (separation of powers)")
        elsewhere = self._running_elsewhere(
            state, member, office, sid, now)
        if elsewhere:
            return self._no(
                command, f"⛔ ONE POSITION ONLY! You are already "
                f"running for {elsewhere} — citizens can only "
                "run for ONE position!")
        el = self._elections(state)
        key = "pres" if office == "pres" else f"gov:{sid}"
        terms = int((el["terms"].get(key) or {}).get(member) or 0)
        if terms >= self._TERM_LIMIT:
            return self._no(
                command, f"⛔ term limit: @{member} already "
                f"served {terms} terms as "
                f"{self._race_title(race)} (max "
                f"{self._TERM_LIMIT})")
        tax_pct = None
        words = list(rest)
        if words:
            raw = words[0].rstrip("%")
            try:
                val = float(raw)
            except ValueError:
                val = None
            if val is not None and 0 <= val <= 15:
                tax_pct = int(val) if val == int(val) else val
                words = words[1:]
        if tax_pct is None:
            cur = state.get("federal_tax_rate")
            tax_pct = int(round((0.05 if cur is None else cur)
                                * 100))
        slogan = " ".join(words) or "Lower Taxes & Strong Naira"
        existing = race["candidates"].get(member)
        if existing:
            existing["slogan"] = slogan
            existing["tax_pct"] = tax_pct
            cand = existing
            verb = "Manifesto updated"
        else:
            race["seq"] = int(race.get("seq") or 0) + 1
            cand = {"slogan": slogan, "tax_pct": tax_pct,
                    "endorsements": [], "pop": 0, "clout": 0,
                    "campaigns": {}, "cooldowns": {},
                    "debate": "", "seq": race["seq"],
                    "nominated_at": now}
            race["candidates"][member] = cand
            verb = "Nomination filed"
        return self._ok(
            command,
            f"🗳️ {verb}: @{member} for "
            f"{self._race_title(race)} — “{slogan}” · manifesto "
            f"tax {tax_pct}% (enacted if you win) · campaign: "
            ".pres campaign rally|ad|townhall",
            {"candidate": {"member": member, **cand},
             "office": office, "state": sid})

    def _election_endorse(self, state, member, office, sid, arg,
                          *, now, command):
        race = self._race(state, office, sid, now)
        target = self._resolve_cand(race, arg) if arg else None
        if target is None:
            names = ", ".join(
                f"{i + 1}. @{m}" for i, m in enumerate(sorted(
                    race["candidates"],
                    key=lambda m: race["candidates"][m]["seq"])))
            return self._no(
                command, f"❌ Invalid candidate. Usage: "
                f".{command} endorse <number|@user> — "
                f"candidates: {names or 'none yet'}")
        if target == member:
            return self._no(
                command, "😅 You cannot endorse yourself — run "
                ".pres campaign <rally|ad|townhall> instead!")
        cand = race["candidates"][target]
        if member not in cand["endorsements"]:
            cand["endorsements"].append(member)
        pop = len(cand["endorsements"]) + int(cand.get("pop") or 0)
        return self._ok(
            command,
            f"🤝 @{member} endorses @{target} — pop bonus "
            f"+{pop} ({len(cand['endorsements'])} endorsements)",
            {"candidate": target, "pop_bonus": pop,
             "endorsements": len(cand["endorsements"])})

    def _election_campaign(self, state, player, member, office,
                           sid, action, pitch, *, now, command):
        race = self._race(state, office, sid, now)
        cand = race["candidates"].get(member)
        if cand is None and office == "pres":
            # NL "campaign rally" finds your governor race too
            for other in self._elections(state)["races"].values():
                if member in other["candidates"]:
                    race, cand = other, other["candidates"][member]
                    office, sid = other["office"], other["state"]
                    break
        if cand is None:
            return self._no(
                command, "🎙️ Campaign needs a candidacy — "
                ".pres run <tax%> <slogan> first")
        action = (action or "rally").lower()
        spec = self._CAMPAIGN.get(action)
        if spec is None:
            return self._no(
                command, "campaign actions: rally ₦50,000 · "
                "ad ₦150,000 · townhall ₦20,000")
        done = int((cand.get("campaigns") or {}).get(action) or 0)
        if done >= spec["cap"]:
            return self._no(
                command, f"🎙️ {action} cap reached "
                f"({done}/{spec['cap']} this cycle)")
        ready = float((cand.get("cooldowns") or {}).get(action)
                      or 0)
        if ready > now:
            return self._no(
                command, f"⏳ Campaign {action} on cooldown! "
                f"Wait {self._fmt_left(ready - now)} before "
                "your next one.")
        if player["wallet"] < spec["cost"]:
            return self._no(
                command, f"🎙️ {action} costs ₦{spec['cost']:,}, "
                f"wallet ₦{player['wallet']:,}")
        player["wallet"] -= spec["cost"]
        cand.setdefault("campaigns", {})[action] = done + 1
        cand.setdefault("cooldowns", {})[action] = \
            now + spec["cooldown"]
        cand["clout"] = int(cand.get("clout") or 0) + spec["clout"]
        cand["pop"] = int(cand.get("pop") or 0) + spec["pop"]
        pop = len(cand["endorsements"]) + cand["pop"]
        return self._ok(
            command,
            f"📣 {self._race_title(race)} CAMPAIGN "
            f"{action.upper()} ({done + 1}/{spec['cap']})\n"
            f"• Candidate: @{member}\n"
            f"• Manifesto: “{cand['slogan']}”\n"
            f"• Cost: -₦{spec['cost']:,}\n"
            f"• Boost: +{spec['pop']} pop (total {pop}) · "
            f"+{spec['clout']} Clout (total {cand['clout']})",
            {"action": action, "cost": spec["cost"],
             "clout": cand["clout"], "pop_bonus": pop,
             "count": done + 1, "cap": spec["cap"],
             "wallet": player["wallet"]})

    def _cmd_pres(self, state, player, member, args, *, role, now):
        sub = args[0].lower() if args else ""
        race = self._race(state, "pres", None, now)
        if sub == "run":
            return self._election_run(
                state, player, member, "pres", None, args[1:],
                role=role, now=now, command="pres")
        if sub == "endorse":
            return self._election_endorse(
                state, member, "pres", None,
                args[1] if len(args) > 1 else "",
                now=now, command="pres")
        if sub == "campaign":
            return self._election_campaign(
                state, player, member, "pres", None,
                args[1] if len(args) > 1 else "rally",
                args[2:], now=now, command="pres")
        if sub == "close":
            if role not in ("group_owner", "admin", "owner",
                            "warden"):
                return self._no(
                    "pres", "election close is admin/warden — "
                    "or wait for the voting deadline")
            winner, tax_pct = self._close_race(state, race, now)
            if not winner:
                return self._no("pres", "no candidates to declare")
            return self._ok(
                "pres",
                f"👑 Federal President declared: @{winner} — "
                f"manifesto tax {tax_pct}% ENACTED (federal tax "
                f"now {tax_pct}%, hits work/heist pay)",
                {"winner": winner, "tax_pct": tax_pct,
                 "federal_tax_rate": state["federal_tax_rate"]})
        if sub == "history":
            hist = [h for h in self._elections(state)["history"]
                    if h["office"] == "pres"]
            lines = ["📜 Presidential election history"] + [
                f"• Cycle {h['cycle']}: @{h['winner']} "
                f"“{h['slogan']}” tax {h['tax_pct']}% · "
                f"{h['votes']} votes" for h in hist]
            return self._ok("pres", "\n".join(lines),
                            {"history": hist})
        out = self._race_centre(state, race, now, "pres")
        govs = state.get("governors") or {}
        out["reply"] += (
            f"\n🏛️ Governors seated: {len(govs)}/37 · "
            "run: .pres run <tax%> <slogan> · "
            ".gov run <state> <tax%> <slogan> · "
            "endorse: .pres endorse <number|@user>")
        out["result"]["governors"] = dict(govs)
        return out

    def _cmd_gov(self, state, player, member, args, *, role, now):
        sub = args[0].lower() if args else ""
        if sub == "states":
            lines = ["🇳🇬 Federation — 36 states + FCT "
                     "— every one elects a governor"]
            govs = state.get("governors") or {}
            for sid, st in STATES.items():
                lines.append(
                    f"• {st['name']} ({sid}) · {st['capital']} · "
                    f"{st['sector']} · governor: "
                    f"{'@' + govs[sid] if sid in govs else 'vacant'}")
            return self._ok(
                "gov", "\n".join(lines),
                {"states": list(STATES),
                 "governors": dict(govs),
                 "economies": {k: dict(v)
                               for k, v in STATES.items()}},
                menu=_menu("Governors", [
                    {"id": f"floor:gov:{sid}",
                     "label": f"🏛️ {st['name']}",
                     "blurb": st["hub"]}
                    for sid, st in list(STATES.items())[:10]]))
        if sub == "run":
            sid = args[1].lower() if len(args) > 1 else ""
            if sid not in STATES:
                return self._no(
                    "gov", "❌ Unknown state. Usage: .gov run "
                    "<state> <tax%> <slogan> — states: "
                    + ", ".join(STATES))
            return self._election_run(
                state, player, member, "gov", sid, args[2:],
                role=role, now=now, command="gov")
        if sub in ("endorse", "campaign", "close"):
            sid = args[1].lower() if len(args) > 1 else ""
            if sid not in STATES:
                return self._no(
                    "gov", f"usage: .gov {sub} <state> ... — "
                    "states: " + ", ".join(STATES))
            if sub == "endorse":
                return self._election_endorse(
                    state, member, "gov", sid,
                    args[2] if len(args) > 2 else "",
                    now=now, command="gov")
            if sub == "campaign":
                return self._election_campaign(
                    state, player, member, "gov", sid,
                    args[2] if len(args) > 2 else "rally",
                    args[3:], now=now, command="gov")
            if role not in ("group_owner", "admin", "owner",
                            "warden"):
                return self._no(
                    "gov", "election close is admin/warden")
            race = self._race(state, "gov", sid, now)
            winner, tax_pct = self._close_race(state, race, now)
            if not winner:
                return self._no("gov", "no candidates to declare")
            return self._ok(
                "gov",
                f"🏛️ {STATES[sid]['name']} Governor declared: "
                f"@{winner} — state tax {tax_pct}% ENACTED",
                {"winner": winner, "state": sid,
                 "tax_pct": tax_pct,
                 "state_tax_rate": tax_pct / 100.0})
        if sub == "history":
            hist = [h for h in self._elections(state)["history"]
                    if h["office"] == "gov"]
            lines = ["📜 Governor election history"] + [
                f"• {STATES[h['state']]['name']} cycle "
                f"{h['cycle']}: @{h['winner']} tax {h['tax_pct']}%"
                for h in hist]
            return self._ok("gov", "\n".join(lines),
                            {"history": hist})
        if sub in STATES:
            race = self._race(state, "gov", sub, now)
            return self._race_centre(state, race, now, "gov")
        # federal overview (legacy shape kept)
        race = self._race(state, "pres", None, now)
        rows = self._cand_rows(race)
        president = race.get("incumbent") or state.get("president") \
            or (rows[0]["member"] if rows
                else "vacant — .vote @user")
        cur = state.get("federal_tax_rate")
        rate = 0.05 if cur is None else float(cur)
        govs = state.get("governors") or {}
        return self._ok(
            "gov",
            f"🏛️ Federal President: {president} · federal tax "
            f"{rate * 100:.0f}% (manifesto/referendum enacted) · "
            f"council pool ₦{state.get('council_pool', 0):,} · "
            f"governors seated {len(govs)}/37 · "
            f"presidential race: {len(rows)} candidates "
            f"({race['phase']})",
            {"president": president,
             "votes": {r["member"]: r["votes"] for r in rows},
             "federal_tax_rate": rate,
             "tax_votes": dict(state.get("tax_votes") or {}),
             "council_pool": state.get("council_pool", 0),
             "governors": dict(govs),
             "state_tax_rates": dict(
                 state.get("state_tax_rates") or {}),
             "candidates": rows},
            menu=_menu("Government", [
                {"id": "floor:pres",
                 "label": "👑 Presidential election"},
                {"id": "floor:gov:states",
                 "label": "🏛️ Governors 36+FCT"},
                {"id": "floor:referendum",
                 "label": "📜 Referendum"},
                {"id": "floor:councilspend",
                 "label": "🏛️ Council pool spend"}]))


    @staticmethod
    def _citizen_level(player) -> int:
        return 1 + int(player.get("xp") or 0) // 10

    # ── wave11 passport / embassy ────────────────────────────
    def _passport_doc(self, player, member, now):
        doc = player.get("passport_doc")
        if doc:
            return doc
        if int(player.get("passport_level") or 0):
            # legacy issued passport migrates with a document
            doc = self._issue_doc(player, member, now,
                                  fee=0)
            return doc
        return None

    def _issue_doc(self, player, member, now, *, fee):
        seq = int(player.get("passport_seq") or 0) + 1
        player["passport_seq"] = seq
        digest = hashlib.sha256(
            f"{member}:{seq}:{now}".encode()).hexdigest()
        number = (f"NG-{int(digest[:6], 16) % 9000000 + 1000000}"
                  f"-{seq:02d}")
        doc = {"number": number, "issued_at": now,
               "expires_at": now + _PASSPORT_DAYS * 86400,
               "fee": fee, "lost": False, "renewals": 0}
        player["passport_doc"] = doc
        if not any(s.get("code") == "NG"
                   for s in player.setdefault("stamps", [])):
            player["stamps"].append(
                {"code": "NG", "flag": "🇳🇬", "dest": "nigeria",
                 "at": now, "kind": "citizen"})
        return doc

    @staticmethod
    def _civic_title(player) -> str:
        xp = int(player.get("xp") or 0)
        title = _CIVIC_TITLES[0][1]
        for need, name in _CIVIC_TITLES:
            if xp >= need:
                title = name
        return title

    def _legal_record(self, player, now) -> tuple[str, list]:
        issues = []
        heat = int(player.get("heat") or 0)
        if heat:
            issues.append(f"heat {heat}")
        if float(player.get("watchlist_until") or 0) > now:
            issues.append("watchlisted")
        if float(player.get("jailed_until") or 0) > now:
            issues.append("in jail")
        fines = int(player.get("fbi_fines") or 0)
        if fines:
            issues.append(f"FBI fines ₦{fines:,}")
        tax = int(player.get("property_tax_due") or 0)
        if tax:
            issues.append(f"property tax ₦{tax:,}")
        return ("🟢 Clean Record" if not issues
                else "🟠 " + ", ".join(issues)), issues

    def _passport_card(self, player, member, now) -> dict:
        doc = self._passport_doc(player, member, now)
        home = player.get("home_state") or "fct"
        current_state = player.get("location_state") or home
        location = player.get("location") or "nigeria"
        legal, issues = self._legal_record(player, now)
        stamps = list(player.get("stamps") or [])
        status = "not_acquired"
        if doc:
            status = ("lost" if doc.get("lost") else
                      "expired" if doc["expires_at"] <= now
                      else "valid")
        return {
            "messages": 1, "edit_in_place": True,
            "citizen": member, "home_state": home,
            "home_name": STATES.get(home, {}).get(
                "name", home),
            "current_state": current_state,
            "current_location": location,
            "passport_no": doc["number"] if doc else None,
            "issued_at": doc["issued_at"] if doc else None,
            "expires_at": doc["expires_at"] if doc else None,
            "status": status,
            "level": int(player.get("passport_level") or 0),
            "citizen_level": self._citizen_level(player),
            "civic_title": self._civic_title(player),
            "legal_record": legal, "legal_issues": issues,
            "heat": int(player.get("heat") or 0),
            "stamps": stamps, "stamp_count": len(stamps),
            "stamp_total": len(EMBASSY) + 1,
            "dual": list(player.get("dual_citizenship") or []),
            "torch_pass": bool(player.get("torch_pass")),
            "wallet": int(player.get("wallet") or 0),
            "bank": int(player.get("bank") or 0),
        }

    @staticmethod
    def _passport_menu():
        return _menu("Passport", [
            {"id": "floor:embassy", "label": "🏛️ Embassy"},
            {"id": "floor:stamps", "label": "🗺️ Stamps"},
            {"id": "floor:travelhistory",
             "label": "🧳 Travel history"},
            {"id": "floor:visa:ghana", "label": "🇬🇭 Visa Ghana"},
            {"id": "floor:visa:uk", "label": "🇬🇧 Visa UK"},
            {"id": "floor:travel", "label": "✈️ 36 states+FCT"}])

    def _passport_reply(self, card) -> str:
        stamp_line = " ".join(
            f"{s['flag']} {s['code']}" for s in card["stamps"]
        ) or "none yet"
        lines = [
            "🛂✨ NIGERIAN FEDERAL E-PASSPORT & CIVIC DOSSIER",
            f"👤 Citizen: @{card['citizen']}",
            f"🏠 Home State: 🏛️ {card['home_name']} "
            f"(36 states + FCT)",
            f"📍 Current: {card['current_location']} · "
            f"{STATES.get(card['current_state'], {}).get('name', card['current_state'])}",
        ]
        if card["status"] == "not_acquired":
            lines.append(
                "🛂 International E-Passport: 🔒 NOT ACQUIRED "
                f"— ₦{_PASSPORT_FEE:,} via .buypassport "
                "(Lvl10+)")
        else:
            lines += [
                f"🛂 Passport No: {card['passport_no']} · "
                f"{card['status'].upper()} · level "
                f"{card['level']}",
                f"📅 Expires in "
                f"{max(0, int((card['expires_at'] - card['issued_at']) // 86400))}d "
                f"validity · renew ₦{_RENEW_FEE:,} "
                "(.passport renew) · lost "
                f"₦{_LOST_FEE:,} (.passport lost)",
            ]
        lines += [
            f"🎖️ Civic Title: {card['civic_title']} "
            f"(citizen Lvl{card['citizen_level']})",
            f"⚖️ Legal Record: {card['legal_record']}",
            f"🗺️ Visa Stamps ({card['stamp_count']}/"
            f"{card['stamp_total']}): {stamp_line}",
        ]
        if card["dual"]:
            lines.append("🌍 Dual citizenship: "
                         + ", ".join(card["dual"]))
        lines.append("🏛️ Embassy odds BEFORE fee: .embassy · "
                     ".visa togo")
        return "\n".join(lines)

    def _cmd_passport(self, state, player, member, args, *,
                      role, now):
        sub = args[0].lower() if args else ""
        if sub == "home" and len(args) > 1:
            home = args[1].lower().replace("-", "").replace(
                "_", "")
            home = {"abuja": "fct"}.get(home, home)
            if home not in STATES:
                return self._no(
                    "passport",
                    f"unknown state '{args[1]}' — .states "
                    "lists all 36 + FCT")
            player["home_state"] = home
            if not player.get("location_state"):
                player["location_state"] = home
        elif sub in ("upgrade", "buy"):
            level = int(player.get("passport_level") or 0)
            if not level:
                return self._no(
                    "passport",
                    "e-passport first — .buypassport")
            if level >= 10:
                return self._ok("passport",
                                "🛂 E-Passport level 10 (max)",
                                {"level": 10,
                                 "card": self._passport_card(
                                     player, member, now)},
                                menu=self._passport_menu())
            cost = 20000 * level
            if player["wallet"] < cost:
                return self._no(
                    "passport",
                    f"passport upgrade ₦{cost:,}, wallet "
                    f"₦{player['wallet']:,}")
            player["wallet"] -= cost
            player["passport_level"] = level + 1
            card = self._passport_card(player, member, now)
            return self._ok(
                "passport",
                f"🛂 E-Passport level {player['passport_level']}"
                f"\n{self._passport_reply(card)}",
                {"level": player["passport_level"],
                 "cost": cost, "card": card},
                menu=self._passport_menu())
        elif sub == "renew":
            doc = self._passport_doc(player, member, now)
            if not doc:
                return self._no(
                    "passport",
                    "no passport to renew — .buypassport")
            if player["wallet"] < _RENEW_FEE:
                return self._no(
                    "passport",
                    f"renewal ₦{_RENEW_FEE:,}, wallet "
                    f"₦{player['wallet']:,}")
            player["wallet"] -= _RENEW_FEE
            state["council_pool"] = int(
                state.get("council_pool") or 0) + _RENEW_FEE
            doc["expires_at"] = (
                max(now, doc["expires_at"])
                + _PASSPORT_DAYS * 86400)
            doc["lost"] = False
            doc["renewals"] = int(doc.get("renewals") or 0) + 1
        elif sub == "lost":
            doc = self._passport_doc(player, member, now)
            if not doc:
                return self._no(
                    "passport",
                    "no passport on record — .buypassport")
            if player["wallet"] < _LOST_FEE:
                return self._no(
                    "passport",
                    f"lost-passport replacement ₦{_LOST_FEE:,}"
                    f", wallet ₦{player['wallet']:,}")
            old = doc["number"]
            player["wallet"] -= _LOST_FEE
            state["council_pool"] = int(
                state.get("council_pool") or 0) + _LOST_FEE
            doc = self._issue_doc(player, member, now,
                                  fee=_LOST_FEE)
            card = self._passport_card(player, member, now)
            return self._ok(
                "passport",
                f"🛂 Lost passport {old} invalidated — "
                f"replacement {doc['number']} issued "
                f"(₦{_LOST_FEE:,} to Federal Treasury)\n"
                f"{self._passport_reply(card)}",
                {"card": card, "passport_no": doc["number"],
                 "invalidated": old, "fee": _LOST_FEE},
                menu=self._passport_menu())
        elif sub == "dual" and len(args) > 1:
            dest = self._embassy_dest(args[1])
            if dest is None:
                return self._no(
                    "passport",
                    f"dual citizenship where? .embassy lists "
                    f"{len(EMBASSY)} countries")
            if dest in (player.get("dual_citizenship") or []):
                return self._no(
                    "passport",
                    f"already a dual citizen of {dest}")
            record = (player.get("visa_records") or {}).get(
                dest) or {}
            if dest not in (player.get("visas") or []) \
                    and record.get("status") != "approved":
                return self._no(
                    "passport",
                    f"dual citizenship needs an approved "
                    f"{dest} visa first — .visa {dest}")
            if player["wallet"] < _DUAL_FEE:
                return self._no(
                    "passport",
                    f"dual citizenship ₦{_DUAL_FEE:,}, wallet "
                    f"₦{player['wallet']:,}")
            player["wallet"] -= _DUAL_FEE
            state["council_pool"] = int(
                state.get("council_pool") or 0) + _DUAL_FEE
            player.setdefault("dual_citizenship", []).append(
                dest)
            self._add_stamp(player, dest, now, "dual")
        card = self._passport_card(player, member, now)
        if card["status"] == "not_acquired":
            return self._ok(
                "passport", self._passport_reply(card),
                {"card": card, "level": 0,
                 "citizen_level": card["citizen_level"]},
                menu=_menu("Passport", [
                    {"id": "floor:buypassport",
                     "label": "🛂 Buy E-Passport ₦50,000"},
                    {"id": "floor:embassy",
                     "label": "🏛️ Embassy"},
                    {"id": "floor:travel",
                     "label": "🇳🇬 36 states+FCT"}]))
        return self._ok(
            "passport", self._passport_reply(card),
            {"card": card, "level": card["level"],
             "citizen_level": card["citizen_level"],
             "torch_pass": card["torch_pass"],
             "passport_no": card["passport_no"],
             "dual": card["dual"]},
            menu=self._passport_menu())

    def _cmd_buypassport(self, state, player, member, args, *,
                         role, now):
        if int(player.get("passport_level") or 0):
            card = self._passport_card(player, member, now)
            return self._no(
                "buypassport",
                "e-passport already issued — .passport\n"
                + self._passport_reply(card),
                menu=self._passport_menu())
        citizen = self._citizen_level(player)
        if citizen < 10:
            return self._no(
                "buypassport",
                f"🛂 E-passport locked Lvl10+ — you are "
                f"Lvl{citizen}, earn XP (.work/.quest)")
        if player["wallet"] < _PASSPORT_FEE:
            return self._no(
                "buypassport",
                f"e-passport ₦{_PASSPORT_FEE:,}, wallet "
                f"₦{player['wallet']:,}, shortfall "
                f"₦{_PASSPORT_FEE - player['wallet']:,}")
        player["wallet"] -= _PASSPORT_FEE
        state["council_pool"] = int(
            state.get("council_pool") or 0) + _PASSPORT_FEE
        player["passport_level"] = 1
        doc = self._issue_doc(player, member, now,
                              fee=_PASSPORT_FEE)
        card = self._passport_card(player, member, now)
        return self._ok(
            "buypassport",
            "🛂🇳🇬 NIGERIAN INTERNATIONAL E-PASSPORT ISSUED! ✅\n"
            f"🪪 Passport No: {doc['number']}\n"
            f"💸 Fee Paid → Federal Treasury: "
            f"-₦{_PASSPORT_FEE:,}\n"
            "🏛️ Next: embassy odds BEFORE fee — .embassy · "
            ".visa ghana · .visa uk (ungated)\n"
            + self._passport_reply(card),
            {"level": 1, "cost": _PASSPORT_FEE,
             "fee": _PASSPORT_FEE, "treasury": _PASSPORT_FEE,
             "passport_no": doc["number"], "card": card,
             "citizen_level": citizen},
            menu=self._passport_menu())

    def _cmd_torchpass(self, state, player, member, args, *,
                       role, now):
        if player.get("torch_pass"):
            return self._ok(
                "torchpass",
                "🔥 Torch Pass held — embassy odds bonus, "
                "no country is gated behind it",
                {"torch_pass": True})
        citizen = self._citizen_level(player)
        if citizen < 11:
            return self._no(
                "torchpass",
                f"🔥 Torch Pass locked Lvl11+ — you are "
                f"Lvl{citizen} (embassy itself is ungated)")
        if not player.get("passport_level"):
            return self._no("torchpass",
                            "e-passport first — .buypassport")
        cost = 150000
        if player["wallet"] < cost:
            return self._no("torchpass", f"Torch Pass ₦{cost:,}")
        player["wallet"] -= cost
        player["torch_pass"] = True
        return self._ok(
            "torchpass",
            "🔥 Torch Pass issued — +5 embassy odds "
            "everywhere (countries ungated either way)",
            {"torch_pass": True, "cost": cost})

    @staticmethod
    def _embassy_dest(raw) -> str | None:
        dest = str(raw or "").lower().replace("-", "").replace(
            "_", "").replace(" ", "")
        dest = _EMBASSY_ALIASES.get(dest, dest)
        return dest if dest in EMBASSY else None

    def _visa_quote(self, player, dest, now) -> dict:
        emb = EMBASSY[dest]
        bank = int(player.get("bank") or 0)
        proof = bank + int(player.get("safe") or 0)
        target = emb["proof_target"]
        ratio = min(1.5, proof / target) if target else 1.5
        factors = []
        odds = float(emb["base_odds"])
        factors.append(f"base {emb['base_odds']}%")
        bank_adj = round((ratio - 0.5) * 30)
        odds += bank_adj
        factors.append(
            f"Personal Vault proof ₦{proof:,}/₦{target:,} "
            f"{bank_adj:+d}%")
        tax = int(player.get("property_tax_due") or 0)
        if tax:
            odds -= 12
            factors.append(f"tax due ₦{tax:,} -12%")
        else:
            odds += 4
            factors.append("taxes clear +4%")
        heat = int(player.get("heat") or 0)
        if heat:
            adj = -min(25, heat * 2)
            odds += adj
            factors.append(f"heat {heat} {adj}%")
        else:
            odds += 4
            factors.append("heat 0 +4%")
        if float(player.get("watchlist_until") or 0) > now:
            odds -= 20
            factors.append("watchlisted -20%")
        if float(player.get("jailed_until") or 0) > now:
            odds -= 20
            factors.append("in jail -20%")
        fines = int(player.get("fbi_fines") or 0)
        if fines:
            odds -= 10
            factors.append(f"FBI fines ₦{fines:,} -10%")
        level = int(player.get("passport_level") or 0)
        if level > 1:
            adj = min(8, (level - 1) * 2)
            odds += adj
            factors.append(f"passport lvl{level} +{adj}%")
        if player.get("torch_pass"):
            odds += 5
            factors.append("Torch Pass +5%")
        stamps = len(player.get("stamps") or [])
        if stamps > 1:
            adj = min(6, stamps - 1)
            odds += adj
            factors.append(f"{stamps} stamps +{adj}%")
        odds = max(5, min(98, round(odds)))
        reasons = []
        if proof < target:
            reasons.append(
                f"Personal Vault proof low: ₦{proof:,} of "
                f"₦{target:,} target")
        if tax:
            reasons.append(f"property tax due ₦{tax:,}")
        if heat:
            reasons.append(f"heat {heat} — cool to 0")
        if float(player.get("watchlist_until") or 0) > now:
            reasons.append("watchlisted")
        return {
            "dest": dest, "name": COUNTRIES.get(
                dest, {}).get("name", dest.title()),
            "code": emb["code"], "flag": emb["flag"],
            "fee": emb["fee"],
            "reference_fee": emb["reference_fee"],
            "septorch_fee": emb["septorch_fee"],
            "proof_target": target, "bank_proof": proof,
            "bank_shortfall": max(0, target - proof),
            "odds_pct": odds, "factors": factors,
            "risks": reasons, "visa_days": emb["visa_days"],
            "cooldown_hours": _DECLINE_COOLDOWN // 3600,
            "appeal_fee": max(1000, emb["fee"] // 4),
        }

    def _add_stamp(self, player, dest, now, kind):
        emb = EMBASSY[dest]
        stamps = player.setdefault("stamps", [])
        if not any(s.get("code") == emb["code"]
                   for s in stamps):
            stamps.append({"code": emb["code"],
                           "flag": emb["flag"], "dest": dest,
                           "at": now, "kind": kind})
        return {"code": emb["code"], "flag": emb["flag"],
                "dest": dest, "at": now, "kind": kind}

    @staticmethod
    def _stamp_frames(stamp, decision):
        return [
            {"frame": 1, "text": "🏛️ Officer reviewing…"},
            {"frame": 2, "text": f"{stamp['flag']} "
                                 f"{stamp['code']} stamp "
                                 "raised…"},
            {"frame": 3, "text": f"{stamp['flag']} "
                                 f"{stamp['code']} "
                                 f"{decision.upper()} 🛂"},
        ]

    def _visa_decide(self, state, player, member, dest, now,
                     *, fee, appeal=False):
        quote = self._visa_quote(player, dest, now)
        odds = quote["odds_pct"] + (10 if appeal else 0)
        odds = min(98, odds)
        records = player.setdefault("visa_records", {})
        record = records.get(dest) or {}
        attempt = int(record.get("attempts") or 0) + 1
        roll = int(hashlib.sha256(
            f"{member}:{dest}:{attempt}:{appeal}".encode()
        ).hexdigest()[:8], 16) % 100
        approved = roll < odds
        player["wallet"] -= fee
        state["council_pool"] = int(
            state.get("council_pool") or 0) + fee
        base = {
            "stage": "decision", "dest": dest,
            "name": quote["name"], "odds_pct": odds,
            "roll": roll, "fee": fee, "fee_taken": fee,
            "wallet": int(player["wallet"]),
            "bank_shortfall": quote["bank_shortfall"],
            "factors": quote["factors"],
            "messages": 1, "edit_in_place": True,
            "attempt": attempt, "appeal": appeal,
        }
        if approved:
            expires = now + quote["visa_days"] * 86400
            records[dest] = {
                "status": "approved", "issued_at": now,
                "expires_at": expires, "fee": fee,
                "odds_pct": odds, "attempts": attempt}
            if dest not in player.setdefault("visas", []):
                player["visas"].append(dest)
            stamp = self._add_stamp(player, dest, now, "visa")
            base.update({
                "decision": "approved", "expires_at": expires,
                "visa_days": quote["visa_days"],
                "stamp": stamp,
                "frames": self._stamp_frames(stamp,
                                             "approved"),
                "visas": list(player["visas"])})
            reply = (
                f"✅ {quote['flag']} {quote['name']} visa "
                f"APPROVED — odds were {odds}% before fee, "
                f"fee ₦{fee:,}, valid "
                f"{quote['visa_days']} days · stamp "
                f"{stamp['code']} collected · .fly {dest}")
            menu = _menu("Embassy", [
                {"id": f"floor:fly:{dest}",
                 "label": f"✈️ Fly {quote['name']}"},
                {"id": "floor:stamps", "label": "🗺️ Stamps"},
                {"id": "floor:embassy",
                 "label": "🏛️ Embassy"}])
        else:
            cooldown_until = now + _DECLINE_COOLDOWN
            records[dest] = {
                "status": "declined", "declined_at": now,
                "cooldown_until": cooldown_until, "fee": fee,
                "odds_pct": odds, "attempts": attempt,
                "bank_proof": quote["bank_proof"],
                "tax_due": int(
                    player.get("property_tax_due") or 0),
                "heat": int(player.get("heat") or 0),
                "reasons": quote["risks"] or [
                    "officer discretion at quoted odds"]}
            base.update({
                "decision": "declined",
                "reasons": records[dest]["reasons"],
                "cooldown_hours": _DECLINE_COOLDOWN // 3600,
                "cooldown_until": cooldown_until,
                "appeal_fee": quote["appeal_fee"],
                "frames": self._stamp_frames(
                    {"flag": quote["flag"],
                     "code": quote["code"]}, "declined")})
            reply = (
                f"❌ {quote['flag']} {quote['name']} visa "
                f"DECLINED — odds were {odds}% before fee, "
                f"fee ₦{fee:,} non-refundable (disclosed "
                "before confirm)\nReasons: "
                + "; ".join(base["reasons"])
                + f"\nCooldown {_DECLINE_COOLDOWN // 3600}h "
                "· appeal with NEW proof "
                f"₦{quote['appeal_fee']:,} (.appeal {dest}) "
                "— deposit to Personal Vault / .paytax / cool heat")
            menu = _menu("Embassy", [
                {"id": f"floor:appeal:{dest}",
                 "label": f"⚖️ Appeal {quote['name']} "
                          f"₦{quote['appeal_fee']:,}"},
                {"id": "floor:embassy",
                 "label": "🏛️ Embassy"}])
        return reply, base, menu

    def _cmd_embassy(self, state, player, member, args, *,
                     role, now):
        if args:
            dest = self._embassy_dest(args[0])
            if dest is None:
                return self._no(
                    "embassy",
                    f"unknown country '{args[0]}' — .embassy "
                    "lists all")
            return self._cmd_visa(state, player, member,
                                  [dest], role=role, now=now)
        lines = [f"🏛️ EMBASSY — {len(EMBASSY)} countries, "
                 "ungated, odds BEFORE fee, Devon fee named "
                 "before confirm"]
        rows = []
        for dest, emb in EMBASSY.items():
            q = self._visa_quote(player, dest, now)
            lines.append(
                f"{emb['flag']} {q['name']} ({emb['code']}) "
                f"· fee ₦{emb['fee']:,} · odds "
                f"{q['odds_pct']}% · proof "
                f"₦{emb['proof_target']:,} · "
                f"{emb['visa_days']}d")
            rows.append({"id": f"floor:visa:{dest}",
                         "label": f"{emb['flag']} {q['name']} "
                                  f"{q['odds_pct']}%",
                         "blurb": f"fee ₦{emb['fee']:,}"})
        return self._ok(
            "embassy", "\n".join(lines),
            {"countries": len(EMBASSY),
             "embassy": {d: dict(e) for d, e in EMBASSY.items()},
             "messages": 1, "edit_in_place": True},
            menu=_menu("Embassy", rows[:10]))

    def _cmd_visa(self, state, player, member, args, *,
                  role, now):
        if not args:
            return self._cmd_embassy(state, player, member,
                                     [], role=role, now=now)
        dest = self._embassy_dest(args[0])
        if dest is None:
            return self._no(
                "visa",
                f"visa where? .embassy lists {len(EMBASSY)} "
                "countries with fees + odds")
        if not player.get("passport_level"):
            return self._no(
                "visa",
                "passport first — .buypassport (Lvl10+, "
                f"₦{_PASSPORT_FEE:,})")
        card = self._passport_card(player, member, now)
        if card["status"] in ("expired", "lost"):
            return self._no(
                "visa",
                f"passport {card['status']} — "
                ".passport renew / .passport lost first")
        quote = self._visa_quote(player, dest, now)
        record = (player.get("visa_records") or {}).get(
            dest) or {}
        confirm = len(args) > 1 and args[1].lower() in (
            "confirm", "yes", "apply")
        if record.get("status") == "approved" and \
                float(record.get("expires_at") or 0) > now \
                and not confirm:
            return self._ok(
                "visa",
                f"✅ {quote['flag']} {quote['name']} visa "
                "already approved and valid · "
                f".fly {dest}",
                {"stage": "approved", "decision": "approved",
                 "dest": dest, "visas": list(
                     player.get("visas") or []),
                 "fee_taken": 0, "wallet": player["wallet"]},
                menu=_menu("Embassy", [
                    {"id": f"floor:fly:{dest}",
                     "label": f"✈️ Fly {quote['name']}"}]))
        if not confirm:
            reply = (
                f"🏛️ {quote['flag']} {quote['name']} embassy "
                f"quote — BEFORE any fee\n"
                f"🎲 Approval odds: {quote['odds_pct']}% "
                f"({'; '.join(quote['factors'])})\n"
                f"💸 Fee on confirm: ₦{quote['fee']:,} "
                "non-refundable, disclosed before "
                "confirm\n"
                f"🏦 Bank proof: ₦{quote['bank_proof']:,} / "
                f"₦{quote['proof_target']:,} target · exact "
                f"shortfall ₦{quote['bank_shortfall']:,}\n"
                f"📅 Visa {quote['visa_days']} days · decline "
                f"cooldown {quote['cooldown_hours']}h · "
                f"appeal ₦{quote['appeal_fee']:,} with new "
                "proof\n"
                + ("⚠️ Risks: " + "; ".join(quote["risks"])
                   + "\n" if quote["risks"] else
                   "✅ No risk flags\n")
                + f"Tap Confirm or .visa {dest} confirm — "
                "no fee taken yet")
            return self._ok(
                "visa", reply,
                {"stage": "quote", "fee_taken": 0,
                 "wallet": int(player["wallet"]), **quote},
                menu=_menu("Embassy", [
                    {"id": f"floor:visa:{dest}:confirm",
                     "label": f"✅ Confirm {quote['name']} "
                              f"₦{quote['fee']:,}"},
                    {"id": "floor:embassy",
                     "label": "🏛️ All embassies"}]))
        cooldown = float(record.get("cooldown_until") or 0)
        if record.get("status") == "declined" \
                and cooldown > now:
            return self._no(
                "visa",
                f"{quote['name']} decline cooldown "
                f"{int(cooldown - now)}s left — or appeal "
                f"with new proof: .appeal {dest} "
                f"(₦{quote['appeal_fee']:,})")
        if player["wallet"] < quote["fee"]:
            return self._no(
                "visa",
                f"visa fee ₦{quote['fee']:,}, wallet "
                f"₦{player['wallet']:,}, shortfall "
                f"₦{quote['fee'] - player['wallet']:,} — "
                "no fee taken")
        reply, result, menu = self._visa_decide(
            state, player, member, dest, now,
            fee=quote["fee"])
        return self._ok("visa", reply, result, menu=menu)

    def _cmd_appeal(self, state, player, member, args, *,
                    role, now):
        if not args:
            return self._no("appeal", "usage: .appeal <country>")
        dest = self._embassy_dest(args[0])
        if dest is None:
            return self._no("appeal",
                            f"unknown country '{args[0]}'")
        record = (player.get("visa_records") or {}).get(
            dest) or {}
        if record.get("status") != "declined":
            return self._no(
                "appeal",
                f"no {dest} decline to appeal — .visa {dest} "
                "quotes odds before fee")
        quote = self._visa_quote(player, dest, now)
        new_proof = (
            quote["bank_proof"] > int(
                record.get("bank_proof") or 0)
            or int(player.get("property_tax_due") or 0)
            < int(record.get("tax_due") or 0)
            or int(player.get("heat") or 0)
            < int(record.get("heat") or 0))
        if not new_proof:
            return self._no(
                "appeal",
                "appeal needs NEW proof since decline — "
                f"bank proof was ₦{int(record.get('bank_proof') or 0):,}, "
                f"now ₦{quote['bank_proof']:,} (target "
                f"₦{quote['proof_target']:,}, shortfall "
                f"₦{quote['bank_shortfall']:,}); deposit to "
                "Personal Vault / .paytax / cool heat to 0 — no fee "
                "taken")
        fee = quote["appeal_fee"]
        if player["wallet"] < fee:
            return self._no(
                "appeal",
                f"appeal fee ₦{fee:,}, wallet "
                f"₦{player['wallet']:,}, shortfall "
                f"₦{fee - player['wallet']:,} — no fee taken")
        reply, result, menu = self._visa_decide(
            state, player, member, dest, now, fee=fee,
            appeal=True)
        return self._ok("appeal", "⚖️ Appeal heard (+10% "
                        "odds, new proof). " + reply,
                        result, menu=menu)

    def _cmd_stamps(self, state, player, member, args, *,
                    role, now):
        card = self._passport_card(player, member, now)
        lines = [f"🗺️ Stamp collection "
                 f"{card['stamp_count']}/{card['stamp_total']}"]
        for emb_dest, emb in EMBASSY.items():
            got = any(s.get("code") == emb["code"]
                      for s in card["stamps"])
            lines.append(
                f"{'✅' if got else '⬜'} {emb['flag']} "
                f"{emb['code']} "
                f"{COUNTRIES.get(emb_dest, {}).get('name', emb_dest.title())}")
        return self._ok(
            "stamps", "\n".join(lines),
            {"stamps": card["stamps"],
             "stamp_count": card["stamp_count"],
             "stamp_total": card["stamp_total"],
             "messages": 1, "edit_in_place": True},
            menu=self._passport_menu())

    def _cmd_travelhistory(self, state, player, member, args,
                           *, role, now):
        trips = list(player.get("travel_history") or [])
        lines = ["🧳 Travel history"]
        lines += [f"• {t.get('flag', '✈️')} {t['dest']} "
                  f"fare ₦{int(t.get('fare') or 0):,}"
                  for t in trips] or ["• no trips yet — "
                                       ".embassy"]
        return self._ok(
            "travelhistory", "\n".join(lines),
            {"trips": trips, "messages": 1,
             "edit_in_place": True},
            menu=self._passport_menu())

    def _cmd_fly(self, state, player, member, args, *,
                 role, now):
        if not args:
            return self._cmd_embassy(state, player, member,
                                     [], role=role, now=now)
        dest = self._embassy_dest(args[0]) or args[0].lower()
        if dest != "nigeria" and dest not in EMBASSY \
                and dest not in COUNTRIES:
            return self._no(
                "fly",
                f"fly where? .embassy lists {len(EMBASSY)} "
                "countries")
        if dest != "nigeria":
            card = self._passport_card(player, member, now)
            if card["status"] in ("expired", "lost",
                                  "not_acquired"):
                return self._no(
                    "fly",
                    f"passport {card['status']} — "
                    ".buypassport / .passport renew first")
            record = (player.get("visa_records") or {}).get(
                dest) or {}
            visa_ok = (
                dest in (player.get("dual_citizenship") or [])
                or (record.get("status") == "approved"
                    and float(record.get("expires_at") or 0)
                    > now)
                or (dest in (player.get("visas") or [])
                    and not record))
            if not visa_ok:
                return self._no(
                    "fly",
                    f"no valid visa for {dest} — .visa {dest} "
                    "quotes odds before fee")
        fare = 30000 if dest != "nigeria" else 0
        if player["wallet"] < fare:
            return self._no(
                "fly",
                f"fare ₦{fare:,}, wallet "
                f"₦{player['wallet']:,}, shortfall "
                f"₦{fare - player['wallet']:,}")
        player["wallet"] -= fare
        player["location"] = dest
        name = COUNTRIES.get(dest, {}).get(
            "name", dest.title())
        stamp = (self._add_stamp(player, dest, now, "entry")
                 if dest in EMBASSY else
                 {"code": "NG", "flag": "🇳🇬", "dest": dest,
                  "at": now, "kind": "entry"})
        trip = {"dest": dest, "name": name, "fare": fare,
                "at": now, "flag": stamp["flag"]}
        player.setdefault("travel_history", []).append(trip)
        return self._ok(
            "fly",
            f"✈️ Landed {stamp['flag']} {name} · stamp "
            f"{stamp['code']} · fare ₦{fare:,}",
            {"location": dest, "fare": fare, "stamp": stamp,
             "frames": self._stamp_frames(stamp, "entry"),
             "messages": 1, "edit_in_place": True},
            menu=_menu("Travel", [
                {"id": "floor:stamps", "label": "🗺️ Stamps"},
                {"id": "floor:travelhistory",
                 "label": "🧳 History"},
                {"id": "floor:embassy",
                 "label": "🏛️ Embassy"}]))


    def _cast_ballot(self, state, member, office, sid, arg, *,
                     now, command="vote"):
        race = self._race(state, office, sid, now)
        target = self._resolve_cand(race, arg)
        if target is None:
            name = str(arg).lstrip("@")
            if name and not name.isdigit() \
                    and race["phase"] == "nomination":
                # legacy .vote @user nominates + ballots
                race["seq"] = int(race.get("seq") or 0) + 1
                cur = state.get("federal_tax_rate")
                race["candidates"][name] = {
                    "slogan": "Lower Taxes & Strong Naira",
                    "tax_pct": int(round(
                        (0.05 if cur is None else cur) * 100)),
                    "endorsements": [], "pop": 0, "clout": 0,
                    "campaigns": {}, "cooldowns": {},
                    "debate": "", "seq": race["seq"],
                    "nominated_at": now}
                target = name
            else:
                names = ", ".join(
                    f"{i + 1}. @{m}" for i, m in enumerate(sorted(
                        race["candidates"],
                        key=lambda m:
                        race["candidates"][m]["seq"])))
                return self._no(
                    command, "❌ Invalid candidate. Candidates: "
                    + (names or "none yet — .pres run <tax%> "
                       "<slogan>"))
        race["ballots"][member] = target
        rows = self._cand_rows(race)
        leader = rows[0]["member"] if rows else None
        if office == "pres":
            state["votes"] = {r["member"]: r["votes"]
                               for r in rows}
            state["president_ballots"] = dict(race["ballots"])
            if not race.get("incumbent"):
                state["president"] = leader
        mine = next(r for r in rows if r["member"] == target)
        return self._ok(
            command,
            f"🗳️ Ballot cast for @{target} "
            f"({mine['votes']} votes, score {mine['score']}) · "
            f"{self._race_title(race)} leader: @{leader} · "
            "one ballot, movable until close",
            {"votes": {r["member"]: r["votes"] for r in rows},
             "candidates": rows, "ballot": target,
             "office": office, "state": sid,
             "president": state.get("president")})

    def _cmd_vote(self, state, player, member, args, *, role, now):
        if not args:
            return self._cmd_pres(state, player, member, [],
                                  role=role, now=now)
        head = args[0].lower()
        if head == "tax":
            pct = _amount(args[1]) if len(args) > 1 else None
            if pct is None or not 0 <= pct <= 15:
                return self._no("vote", ".vote tax <pct 0-15>")
            ballots = state.setdefault("tax_votes", {})
            ballots[member] = pct
            tally: dict[int, int] = {}
            for v in ballots.values():
                tally[int(v)] = tally.get(int(v), 0) + 1
            winner = max(tally, key=tally.get)
            state["federal_tax_rate"] = winner / 100.0
            return self._ok(
                "vote",
                f"🗳️ Tax ballot {pct}% cast — federal tax now "
                f"{winner}% (tally {tally})",
                {"tax_votes": dict(ballots),
                 "federal_tax_rate": state["federal_tax_rate"]})
        if head == "pres":
            if len(args) < 2:
                return self._cmd_pres(state, player, member, [],
                                      role=role, now=now)
            return self._cast_ballot(
                state, member, "pres", None, args[1], now=now)
        if head == "gov":
            sid = args[1].lower() if len(args) > 1 else ""
            if sid not in STATES or len(args) < 3:
                return self._no(
                    "vote", "usage: .vote gov <state> "
                    "<number|@user> — states: "
                    + ", ".join(STATES))
            return self._cast_ballot(
                state, member, "gov", sid, args[2], now=now)
        return self._cast_ballot(
            state, member, "pres", None, args[0], now=now)

    def _cmd_referendum(self, state, player, member, args, *,
                        role, now):
        el = self._elections(state)
        ref = el.get("referendum")
        sub = args[0].lower() if args else ""
        if sub == "propose":
            if ref and ref.get("open"):
                return self._no(
                    "referendum", "📜 A referendum is already "
                    f"open: “{ref['question']}” — vote yes/no")
            kind = args[1].lower() if len(args) > 1 else ""
            if kind == "tax":
                pct = _amount(args[2]) if len(args) > 2 else None
                if pct is None or not 0 <= pct <= 15:
                    return self._no(
                        "referendum", "usage: .referendum propose "
                        "tax <pct 0-15> <question>")
                question = " ".join(args[3:]) or \
                    f"Set federal tax to {pct}%?"
                ref = {"kind": "tax", "value": pct,
                       "question": question}
            elif kind == "law":
                question = " ".join(args[2:])
                if not question:
                    return self._no(
                        "referendum", "usage: .referendum propose "
                        "law <text>")
                ref = {"kind": "law", "value": question,
                       "question": question}
            else:
                return self._no(
                    "referendum", "usage: .referendum propose "
                    "tax <pct> <question> | propose law <text>")
            ref.update({"proposer": member, "ballots": {},
                        "open": True, "ends": now + 24 * 3600})
            el["referendum"] = ref
            return self._ok(
                "referendum",
                f"📜 Referendum open (24h): “{ref['question']}”\n"
                "Vote: .referendum yes | .referendum no — "
                "passes on majority, enacted immediately",
                {"referendum": dict(ref)},
                menu=_menu("Referendum", [
                    {"id": "floor:referendum:yes",
                     "label": "✅ Yes"},
                    {"id": "floor:referendum:no",
                     "label": "❌ No"}]))
        if sub in ("yes", "no"):
            if not ref or not ref.get("open"):
                return self._no(
                    "referendum", "📜 No referendum open — "
                    ".referendum propose tax <pct> <question>")
            ref["ballots"][member] = sub
            yes = sum(1 for v in ref["ballots"].values()
                      if v == "yes")
            no = len(ref["ballots"]) - yes
            return self._ok(
                "referendum",
                f"📜 Ballot {sub} cast — yes {yes} · no {no} "
                f"on “{ref['question']}”",
                {"yes": yes, "no": no,
                 "question": ref["question"]})
        if sub == "close":
            if role not in ("group_owner", "admin", "owner",
                            "warden"):
                return self._no(
                    "referendum", "referendum close is "
                    "admin/warden — or wait for the deadline")
            if not ref or not ref.get("open"):
                return self._no("referendum",
                                "no open referendum to close")
            yes = sum(1 for v in ref["ballots"].values()
                      if v == "yes")
            no = len(ref["ballots"]) - yes
            passed = yes > no
            ref["open"] = False
            ref["passed"] = passed
            el["history"].append({
                "office": "referendum", "state": None,
                "cycle": len(el["history"]) + 1,
                "winner": "yes" if passed else "no",
                "tax_pct": ref["value"] if ref["kind"] == "tax"
                else None,
                "score": yes, "votes": yes + no,
                "slogan": ref["question"], "at": now})
            if passed and ref["kind"] == "tax":
                state["federal_tax_rate"] = ref["value"] / 100.0
            if passed and ref["kind"] == "law":
                el["laws"].append(ref["value"])
            cur = state.get("federal_tax_rate")
            return self._ok(
                "referendum",
                f"📜 Referendum {'PASSED ✅' if passed else 'FAILED ❌'}"
                f": “{ref['question']}” yes {yes} · no {no}"
                + (f" — federal tax ENACTED at {ref['value']}%"
                   if passed and ref["kind"] == "tax" else ""),
                {"passed": passed, "yes": yes, "no": no,
                 "federal_tax_rate":
                     0.05 if cur is None else cur,
                 "laws": list(el["laws"])})
        if ref and ref.get("open"):
            yes = sum(1 for v in ref["ballots"].values()
                      if v == "yes")
            no = len(ref["ballots"]) - yes
            filled = round(10 * yes / max(1, yes + no))
            bar = "█" * filled + "░" * (10 - filled)
            return self._ok(
                "referendum",
                f"📜 Referendum: “{ref['question']}”\n"
                f"Yes {bar} {yes} · No {no} · closes in "
                f"{self._fmt_left(ref['ends'] - now)}",
                {"referendum": dict(ref), "yes": yes, "no": no},
                menu=_menu("Referendum", [
                    {"id": "floor:referendum:yes",
                     "label": "✅ Yes"},
                    {"id": "floor:referendum:no",
                     "label": "❌ No"}]))
        return self._ok(
            "referendum",
            "📜 No referendum open. Weekly law poll — or "
            "propose now: .referendum propose tax <pct> "
            "<question> · enacted laws: "
            + ("; ".join(el["laws"]) or "none yet"),
            {"referendum": None, "laws": list(el["laws"])})

    def _cmd_impeach(self, state, player, member, args, *,
                     role, now):
        el = self._elections(state)
        imp = el.get("impeach")
        sub = args[0].lower() if args else ""
        if sub == "vote":
            if not imp or not imp.get("recall_open"):
                return self._no(
                    "impeach", "⚖️ No recall vote open — "
                    "collect signatures first: .impeach pres")
            choice = args[1].lower() if len(args) > 1 else ""
            if choice not in ("yes", "no"):
                return self._no("impeach",
                                "usage: .impeach vote yes|no")
            imp.setdefault("ballots", {})[member] = choice
            yes = sum(1 for v in imp["ballots"].values()
                      if v == "yes")
            no = len(imp["ballots"]) - yes
            return self._ok(
                "impeach",
                f"⚖️ Recall ballot {choice} — remove "
                f"@{imp['target']}: yes {yes} · no {no}",
                {"yes": yes, "no": no,
                 "recall_open": True,
                 "threshold": imp["threshold"]})
        if sub == "close":
            if role not in ("group_owner", "admin", "owner",
                            "warden"):
                return self._no("impeach",
                                "recall close is admin/warden")
            if not imp or not imp.get("recall_open"):
                return self._no("impeach",
                                "no recall vote to close")
            yes = sum(1 for v in imp.get("ballots", {}).values()
                      if v == "yes")
            no = len(imp.get("ballots", {})) - yes
            removed = yes > no
            target, office, sid = (imp["target"], imp["office"],
                                   imp.get("state"))
            if removed:
                race = self._race(state, office, sid, now)
                race["incumbent"] = None
                if office == "pres":
                    state["president"] = None
                else:
                    (state.get("governors") or {}).pop(sid, None)
                el["history"].append({
                    "office": office, "state": sid,
                    "cycle": race["cycle"], "winner": None,
                    "tax_pct": None, "score": yes,
                    "votes": yes + no,
                    "slogan": f"@{target} impeached",
                    "at": now})
            el["impeach"] = None
            return self._ok(
                "impeach",
                f"⚖️ Recall {'PASSED — @' + target + ' REMOVED' if removed else 'FAILED — @' + target + ' stays'}"
                f" (yes {yes} · no {no})",
                {"removed": removed, "yes": yes, "no": no,
                 "target": target})
        # sign: .impeach pres | .impeach gov <state>
        office = "pres"
        sid = None
        if sub == "gov":
            office = "gov"
            sid = args[1].lower() if len(args) > 1 else ""
            if sid not in STATES:
                return self._no(
                    "impeach", "usage: .impeach gov <state> — "
                    "states: " + ", ".join(STATES))
        elif sub not in ("pres", ""):
            return self._no(
                "impeach", "usage: .impeach pres | .impeach gov "
                "<state> | .impeach vote yes|no")
        race = self._race(state, office, sid, now)
        target = race.get("incumbent") or (
            state.get("president") if office == "pres"
            else (state.get("governors") or {}).get(sid))
        if not target:
            return self._no(
                "impeach", f"⚖️ {self._race_title(race)} seat "
                "is vacant — nobody to impeach")
        if member == target:
            return self._no(
                "impeach", "⚖️ You cannot sign your own "
                "impeachment")
        citizens = max(1, len(state.get("players") or {}))
        threshold = max(3, min(10, -(-citizens // 2)))
        if not imp or imp.get("target") != target \
                or imp.get("office") != office:
            imp = {"office": office, "state": sid,
                   "target": target, "signatures": [],
                   "ballots": {}, "recall_open": False,
                   "threshold": threshold}
            el["impeach"] = imp
        imp["threshold"] = threshold
        if member not in imp["signatures"]:
            imp["signatures"].append(member)
        if len(imp["signatures"]) >= threshold:
            imp["recall_open"] = True
        return self._ok(
            "impeach",
            f"⚖️ Impeachment of @{target} "
            f"({self._race_title(race)}): "
            f"{len(imp['signatures'])}/{threshold} signatures"
            + (" — RECALL VOTE OPEN: .impeach vote yes|no"
               if imp["recall_open"] else ""),
            {"target": target, "office": office, "state": sid,
             "signatures": len(imp["signatures"]),
             "threshold": threshold,
             "recall_open": imp["recall_open"]})

    def _cmd_debate(self, state, player, member, args, *,
                    role, now):
        # parse office prefix: [pres] | gov <state>
        office, sid, rest = "pres", None, list(args)
        if rest and rest[0].lower() == "gov":
            sid = rest[1].lower() if len(rest) > 1 else ""
            if sid not in STATES:
                return self._no(
                    "debate", "usage: .debate gov <state> ...")
            office, rest = "gov", rest[2:]
        elif rest and rest[0].lower() == "pres":
            rest = rest[1:]
        race = self._race(state, office, sid, now)
        sub = rest[0].lower() if rest else ""
        if sub == "say":
            cand = race["candidates"].get(member)
            if cand is None:
                return self._no(
                    "debate", "🎙️ Only candidates debate — "
                    ".pres run <tax%> <slogan> first")
            statement = " ".join(rest[1:])
            if not statement:
                return self._no(
                    "debate", "usage: .debate say <statement>")
            cand["debate"] = statement
            return self._ok(
                "debate",
                f"🎙️ @{member} ({self._race_title(race)} "
                f"debate): “{statement}”\n"
                "Citizens: .debate poll <candidate> — who won?",
                {"statement": statement, "candidate": member})
        if sub == "poll":
            # .debate poll [gov <state>] <candidate>
            pargs = rest[1:]
            if pargs and pargs[0].lower() == "gov":
                sid2 = pargs[1].lower() if len(pargs) > 1 else ""
                if sid2 not in STATES:
                    return self._no(
                        "debate", "usage: .debate poll gov "
                        "<state> <candidate>")
                office, sid, pargs = "gov", sid2, pargs[2:]
                race = self._race(state, office, sid, now)
            elif pargs and pargs[0].lower() == "pres":
                pargs = pargs[1:]
            if not pargs:
                return self._no(
                    "debate", "usage: .debate poll <candidate>")
            target = self._resolve_cand(race, pargs[0])
            if target is None:
                return self._no(
                    "debate", "❌ Invalid candidate for the "
                    "debate poll")
            race.setdefault("debate_poll", {})[member] = target
            poll: dict[str, int] = {}
            for v in race["debate_poll"].values():
                poll[v] = poll.get(v, 0) + 1
            return self._ok(
                "debate",
                f"🎙️ Debate poll: @{target} won your vote — "
                f"tally {poll}",
                {"poll": poll, "office": office, "state": sid})
        rows = self._cand_rows(race)
        poll = {}
        for v in race.get("debate_poll", {}).values():
            poll[v] = poll.get(v, 0) + 1
        top = max(poll.values(), default=0)
        lines = [f"🎙️ {self._race_title(race)} debate"]
        for r in rows:
            filled = round(10 * poll.get(r["member"], 0) / top) \
                if top else 0
            bar = "█" * filled + "░" * (10 - filled)
            lines.append(
                f"@{r['member']}: “{r['debate'] or 'no statement yet'}”"
                f" · poll {bar} {poll.get(r['member'], 0)}")
        if not rows:
            lines.append("No candidates yet.")
        lines.append("Speak: .debate say <statement> · "
                     "Poll: .debate poll <candidate>")
        return self._ok("debate", "\n".join(lines),
                        {"poll": poll, "candidates": rows,
                         "office": office, "state": sid})


    def _cmd_council(self, state, player, member, args, *, role, now):
        sub = args[0].lower() if args else "seats"
        pool = int(state.get("council_pool") or 0)
        if sub == "salary":
            if role not in ("group_owner", "admin", "owner", "warden"):
                return self._no("council", "council salary is admin/warden")
            pay = min(pool, 100000)
            state["council_pool"] = pool - pay
            player["wallet"] += pay
            return self._ok("council", f"🏛️ Council salary +₦{pay:,}",
                            {"seats": 6, "paid": pay,
                             "council_pool": state["council_pool"]})
        return self._ok("council",
                        f"🔥 Council of Six Flames — 6 seats · pool ₦{pool:,} "
                        "from citizen/property tax · .council salary (admin)",
                        {"seats": 6, "council_pool": pool})

    def _cmd_warden(self, state, player, member, args, *, role, now):
        sub = args[0].lower() if args else "status"
        if sub == "lockdown":
            return self._cmd_lockdown(state, player, member, args[1:],
                                       role=role, now=now)
        if sub in ("raid", "seize", "pardon"):
            if role not in ("group_owner", "admin", "owner", "warden"):
                return self._no("warden", "warden/admin only")
            if sub == "pardon" and len(args) > 1:
                other = self._player(state, args[1].lstrip("@"))
                other["watchlist_until"] = 0.0
                other["deposit_blacklist_until"] = 0.0
                other["jailed_until"] = 0.0
                return self._ok("warden", f"⚖️ Pardoned @{args[1].lstrip('@')}",
                                {"pardoned": args[1].lstrip("@")})
            return self._ok("warden", f"🛡️ Warden {sub} logged — use .clash/.lockdown",
                            {"action": sub})
        lockdown = state.get("lockdown") or {}
        return self._ok("warden",
                        f"🛡️ Warden status · lockdown until "
                        f"{lockdown.get('until', 0)} · pool "
                        f"₦{state.get('council_pool', 0):,}",
                        {"lockdown": lockdown})

    def _cmd_nightshield(self, state, player, member, args, *, role, now):
        sub = args[0].lower() if args else "status"
        shield = state.setdefault("nightshield", {})
        if sub in ("on", "off", "now"):
            if role not in ("group_owner", "admin", "owner", "warden"):
                return self._no("nightshield", "admin/warden only")
            shield["on"] = sub != "off"
            shield["window"] = args[1:3] or shield.get("window") or ["22:00", "06:00"]
            shield["anti_link"] = True
            shield["anti_raid"] = True
            shield["anti_call"] = True
        return self._ok("nightshield",
                        f"🌙 Nightshield {'ON' if shield.get('on') else 'off'} "
                        f"{shield.get('window', ['22:00', '06:00'])} — anti-link, "
                        "anti-raid, silent anti-call, morning debrief",
                        {"nightshield": dict(shield)})

    def _cmd_activeworks(self, state, player, member, args, *, role, now):
        works = [w for w in state.get("works", []) if w["status"] == "open"]
        lines = ["🛠️ Active Works — .postwork <kind> <price> <details>, .dowork <id>"]
        lines += [f"• {w['id']} {w['kind']} ₦{w['price']:,} {w['details']} by @{w['by']}"
                  for w in works] or ["• none open"]
        return self._ok("activeworks", "\n".join(lines), {"works": works})

    def _cmd_postwork(self, state, player, member, args, *, role, now):
        if len(args) < 2:
            return self._no("postwork", "usage: .postwork build 50000 details")
        kind, price = args[0].lower(), _amount(args[1])
        if not price or price <= 0:
            return self._no("postwork", "price must be positive")
        if player["wallet"] < price:
            return self._no("postwork", "escrow needs wallet cover")
        player["wallet"] -= price
        wid = "W" + hashlib.sha256(f"{member}:{now}:{price}".encode()).hexdigest()[:6].upper()
        state.setdefault("works", []).append(
            {"id": wid, "kind": kind, "price": price,
             "details": " ".join(args[2:]), "by": member,
             "status": "open", "at": now})
        return self._ok("postwork",
                        f"🛠️ Work {wid} posted, ₦{price:,} escrowed — .dowork {wid}",
                        {"work_id": wid, "price": price})

    def _cmd_dowork(self, state, player, member, args, *, role, now):
        wid = args[0].upper() if args else ""
        work = next((w for w in state.get("works", [])
                     if w["id"] == wid and w["status"] == "open"), None)
        if not work:
            return self._no("dowork", "work not open")
        if work["by"] == member:
            return self._no("dowork", "cannot do your own work")
        work["status"] = "done"
        work["worker"] = member
        player["wallet"] += work["price"]
        return self._ok("dowork",
                        f"✅ Work {wid} done +₦{work['price']:,} escrow released",
                        {"paid": work["price"], "work_id": wid})

    def _cmd_cancelwork(self, state, player, member, args, *, role, now):
        wid = args[0].upper() if args else ""
        work = next((w for w in state.get("works", [])
                     if w["id"] == wid and w["status"] == "open"), None)
        if not work or work["by"] != member:
            return self._no("cancelwork", "only poster cancels open work")
        work["status"] = "cancelled"
        player["wallet"] += work["price"]
        return self._ok("cancelwork", f"↩️ {wid} cancelled, escrow refunded",
                        {"refunded": work["price"]})

    def _cmd_hangar(self, state, player, member, args, *, role, now):
        lines = ["🛩️ Hangar — mega-luxury fleet + crates"]
        for aid, a in FLEET.items():
            lines.append(f"• {aid}: {a['name']} ₦{a['price']:,}")
        lines.append(f"Owned: {', '.join(player.get('fleet') or []) or 'none'}")
        return self._ok("hangar", "\n".join(lines),
                        {"fleet": list(FLEET),
                         "owned": list(player.get("fleet") or [])})

    def _buy_fleet(self, player, kind, args, command):
        aid = (args[0].lower() if args else kind)
        asset = FLEET.get(aid) or FLEET.get(kind)
        if not asset:
            return self._no(command, "unknown asset — .hangar")
        if player["wallet"] < asset["price"]:
            return self._no(command, f"{asset['name']} ₦{asset['price']:,}")
        player["wallet"] -= asset["price"]
        player.setdefault("fleet", []).append(asset["name"])
        return self._ok(command, f"🛩️ Bought {asset['name']}",
                        {"asset": asset["name"], "price": asset["price"]})

    def _cmd_buyjet(self, state, player, member, args, *, role, now):
        return self._buy_fleet(player, "gulfstream", args, "buyjet")

    def _cmd_buyyacht(self, state, player, member, args, *, role, now):
        return self._buy_fleet(player, "yacht", args, "buyyacht")

    def _cmd_buyisland(self, state, player, member, args, *, role, now):
        return self._buy_fleet(player, "island", args, "buyisland")

    def _cmd_crate(self, state, player, member, args, *, role, now):
        lines = ["📦 Black-market crates — .opencrate <tier>"]
        for tier, c in CRATES.items():
            lines.append(f"• {tier}: ₦{c['price']:,} prize up to ₦{c['max']:,}")
        return self._ok("crate", "\n".join(lines), {"crates": list(CRATES)})

    def _cmd_opencrate(self, state, player, member, args, *, role, now):
        tier = args[0].lower() if args else "bronze"
        crate = CRATES.get(tier)
        if not crate:
            return self._no("opencrate", f"tiers: {', '.join(CRATES)}")
        if player["wallet"] < crate["price"]:
            return self._no("opencrate", f"{tier} crate ₦{crate['price']:,}")
        player["wallet"] -= crate["price"]
        roll = self._roll(member, now, tier)
        prize = int(crate["max"] * roll * roll)
        player["wallet"] += prize
        if prize > crate["price"]:
            player["shards"] = int(player.get("shards") or 0) + 1
        return self._ok("opencrate",
                        f"📦 {tier} crate prize ₦{prize:,} (cost ₦{crate['price']:,})",
                        {"prize": prize, "tier": tier})

    def _cmd_lore(self, state, player, member, args, *, role, now):
        chapter = LORE[int(player.get("xp") or 0) % len(LORE)]
        return self._ok("lore", f"🔥 Six Flames — {chapter}",
                        {"chapter": chapter})

    def _cmd_map(self, state, player, member, args, *, role, now):
        cities = ["Lagos", "Abuja", "Ibadan", "Kano", "Port Harcourt",
                  "Enugu", "Benin", "Jos"]
        return self._ok("map",
                        "🗺️ Nigerian city map: " + " · ".join(cities) +
                        f" · you: {player.get('location', 'nigeria')}",
                        {"cities": cities,
                         "location": player.get("location")})

    def _cmd_shards(self, state, player, member, args, *, role, now):
        return self._ok("shards",
                        f"💠 Torch shards: {player.get('shards') or 0} — "
                        "earn via crates, quests, clash",
                        {"shards": int(player.get("shards") or 0)})

    # ── wave6 helpers ────────────────────────────────────────
    def _networth(self, player):
        plots = sum(int(p.get("price") or 0)
                    for p in player.get("plots") or [])
        return (int(player["wallet"]) + int(player["bank"])
                + int(player["safe"]) + plots)

    def _tier_name(self, player):
        worth = self._networth(player)
        return ("Omega" if worth >= 100_000_000 else "Diamond"
                if worth >= 10_000_000 else "Gold"
                if worth >= 1_000_000 else "Silver"
                if worth >= 100_000 else "Bronze")

    def _benefits(self, player):
        """VIP/tier benefits composed into the economy (wave8):
        tier by net worth earns, VIP stacks — nothing gated,
        every citizen can climb."""
        tier_pct = {"Bronze": 0, "Silver": 2, "Gold": 5,
                    "Diamond": 10, "Omega": 15}[
                        self._tier_name(player)]
        vip = bool(player.get("vip"))
        return {
            "tier": self._tier_name(player), "vip": vip,
            "daily_bonus_pct": tier_pct + (25 if vip else 0),
            "work_bonus_pct": tier_pct + (15 if vip else 0),
            "shop_discount_pct": 10 if vip else 0,
            "rent_bonus_pct": tier_pct + (10 if vip else 0),
            "heist_loot_pct": tier_pct + (10 if vip else 0),
        }

    def _board_rows(self, state, key="networth"):
        rows = []
        for name, p in state["players"].items():
            if p.get("lowkey"):
                continue
            rows.append({"member": name,
                         "networth": self._networth(p),
                         "wallet": int(p["wallet"]),
                         "xp": int(p.get("xp") or 0)})
        rows.sort(key=lambda r: -r[key])
        return rows

    def _feed(self, kind, query):
        """External seam: feed_fn(kind, query) -> dict|None."""
        if self._feed_fn is None:
            return None
        try:
            out = self._feed_fn(kind, query)
        except Exception:  # noqa: BLE001 - named refusal path
            return None
        return out if isinstance(out, dict) else None

    def _dead(self, command, what):
        return self._no(
            command, f"📡 {what} unavailable — source not "
            "connected/dead, not faking it. Try again shortly.")

    @staticmethod
    def _target_name(args, default="the group"):
        return args[0].lstrip("@") if args else default

    # ── notes / moderation ───────────────────────────────────
    def _cmd_notes(self, state, player, member, args, *, role,
                   now):
        notes = player.setdefault("notes", {})
        verb = args[0].lower() if args else "list"
        if verb == "add" and len(args) >= 3:
            notes[args[1].lower()] = " ".join(args[2:])
            return self._ok("notes", f"📝 Saved note '{args[1]}'",
                            {"notes": len(notes),
                             "name": args[1].lower()})
        if verb in ("del", "delete", "remove") and len(args) > 1:
            notes.pop(args[1].lower(), None)
            return self._ok("notes", f"🗑️ Deleted '{args[1]}'",
                            {"notes": len(notes)})
        if verb != "list" and verb in notes:
            return self._ok("notes", f"📝 {verb}: {notes[verb]}",
                            {"name": verb, "text": notes[verb]})
        names = sorted(notes)
        return self._ok(
            "notes", "📝 Notes: " + (", ".join(names) or "none")
            + " · .notes add <name> <text>",
            {"notes": names},
            menu=_menu("Notes", [
                {"id": f"floor:notes:{n}", "label": f"📝 {n}"}
                for n in names[:10]] or
                [{"id": "floor:notes", "label": "📝 Add a note"}]))

    def _admin_only(self, command, role):
        # binding role vocabulary: group_admin is an admin
        if role not in ("admin", "group_admin",
                        "group_owner", "owner"):
            return self._no(command, "admin only")
        return None

    def _cmd_addbadword(self, state, player, member, args, *,
                        role, now):
        denied = self._admin_only("addbadword", role)
        if denied:
            return denied
        words = state.setdefault("badwords", [])
        for w in args:
            if w.lower() not in words:
                words.append(w.lower())
        return self._ok("addbadword",
                        f"🚫 Banned words: {', '.join(words)}",
                        {"words": list(words)})

    def _cmd_delbadword(self, state, player, member, args, *,
                        role, now):
        denied = self._admin_only("delbadword", role)
        if denied:
            return denied
        words = state.setdefault("badwords", [])
        for w in args:
            if w.lower() in words:
                words.remove(w.lower())
        return self._ok("delbadword",
                        f"✅ Banned words: {', '.join(words) or 'none'}",
                        {"words": list(words)})

    def _cmd_listbannedwords(self, state, player, member, args,
                             *, role, now):
        words = list(state.get("badwords") or [])
        return self._ok("listbannedwords",
                        "🚫 Banned: " + (", ".join(words) or "none"),
                        {"words": words})

    def _cmd_antibadword(self, state, player, member, args, *,
                         role, now):
        verb = args[0].lower() if args else "status"
        if verb in ("on", "off"):
            denied = self._admin_only("antibadword", role)
            if denied:
                return denied
            state["antibadword"] = verb == "on"
            return self._ok(
                "antibadword",
                f"🛡️ Antibadword {'ON' if verb == 'on' else 'OFF'}"
                f" · {len(state.get('badwords') or [])} words",
                {"enabled": state["antibadword"]})
        if verb == "scan":
            text = " ".join(args[1:]).lower()
            flagged = [w for w in state.get("badwords") or []
                       if state.get("antibadword") and w in text]
            if flagged:
                player["warnings"] = int(
                    player.get("warnings") or 0) + 1
            return self._ok(
                "antibadword",
                ("🚫 Flagged: " + ", ".join(flagged)
                 + f" · warning {player.get('warnings') or 0}")
                if flagged else "✅ Clean",
                {"flagged": flagged,
                 "warnings": int(player.get("warnings") or 0)})
        return self._ok(
            "antibadword",
            f"🛡️ Antibadword "
            f"{'ON' if state.get('antibadword') else 'OFF'} · "
            f"{len(state.get('badwords') or [])} banned words",
            {"enabled": bool(state.get("antibadword"))})

    def _cmd_warnings(self, state, player, member, args, *,
                      role, now):
        target = self._target_name(args, member)
        other = self._player(state, target)
        count = int(other.get("warnings") or 0)
        return self._ok("warnings",
                        f"⚠️ @{target} warnings: {count}",
                        {"member": target, "warnings": count})

    def _cmd_antigames(self, state, player, member, args, *,
                       role, now):
        verb = args[0].lower() if args else "status"
        if verb in ("on", "off"):
            denied = self._admin_only("antigames", role)
            if denied:
                return denied
            state["antigames"] = verb == "on"
        return self._ok(
            "antigames",
            f"🎮 Antigames {'ON — games locked' if state.get('antigames') else 'OFF'}",
            {"enabled": bool(state.get("antigames"))})

    def _cmd_antidisrespect(self, state, player, member, args,
                            *, role, now):
        verb = args[0].lower() if args else "status"
        if verb in ("on", "off"):
            denied = self._admin_only("antidisrespect", role)
            if denied:
                return denied
            state["antidisrespect"] = verb == "on"
            state["respectwatch"] = verb == "on"
        return self._ok(
            "antidisrespect",
            f"🕊️ Antidisrespect "
            f"{'ON' if state.get('antidisrespect') else 'OFF'}",
            {"enabled": bool(state.get("antidisrespect"))})

    def _cmd_respectwatch(self, state, player, member, args, *,
                          role, now):
        out = self._cmd_antidisrespect(state, player, member,
                                       args, role=role, now=now)
        out["command"] = "respectwatch"
        return out

    def _cmd_purge4h(self, state, player, member, args, *,
                     role, now):
        denied = self._admin_only("purge4h", role)
        if denied:
            return denied
        qid = self._bridge_enqueue(
            state, "purge", {"window_hours": 4}, member, now)
        return self._ok(
            "purge4h",
            "🧹 Purge window: last 4 hours queued for the "
            f"bridge deleter (receipt {qid}, audit-logged)",
            {"window_hours": 4, "queued": True,
             "queue_id": qid})

    def _cmd_tagnotadmin(self, state, player, member, args, *,
                         role, now):
        names = [n for n in state["players"]
                 if not state["players"][n].get("is_admin")]
        return self._ok(
            "tagnotadmin",
            "📣 " + " ".join(f"@{n}" for n in names[:50])
            or "📣 no members yet",
            {"tagged": names})

    def _cmd_clean(self, state, player, member, args, *, role,
                   now):
        denied = self._admin_only("clean", role)
        if denied:
            return denied
        n = _amount(args[0]) if args else 10
        qid = self._bridge_enqueue(
            state, "clean", {"count": n}, member, now)
        return self._ok("clean",
                        f"🧹 Clean queued: last {n} bot "
                        f"messages (receipt {qid})",
                        {"count": n, "queued": True,
                         "queue_id": qid})

    def _cmd_del(self, state, player, member, args, *, role,
                 now):
        denied = self._admin_only("del", role)
        if denied:
            return denied
        qid = self._bridge_enqueue(
            state, "delete", {"target": "quoted"}, member, now)
        return self._ok("del", "🗑️ Delete queued for quoted "
                        f"message (receipt {qid})",
                        {"queued": True, "queue_id": qid})

    def _cmd_remove(self, state, player, member, args, *, role,
                    now):
        denied = self._admin_only("remove", role)
        if denied:
            return denied
        target = self._target_name(args)
        qid = self._bridge_enqueue(
            state, "remove", {"member": target}, member, now)
        return self._ok("remove",
                        f"🚪 Removal of @{target} queued "
                        f"(receipt {qid}, bridge executes, "
                        "audit-logged)",
                        {"member": target, "queued": True,
                         "queue_id": qid})

    # ── media / tools ────────────────────────────────────────
    def _cmd_logo(self, state, player, member, args, *, role,
                  now):
        if not args:
            return self._ok(
                "logo", "🎨 Logo styles: "
                + " · ".join(LOGO_STYLES)
                + "\n.logo <style> <text>",
                {"styles": list(LOGO_STYLES)},
                menu=_menu("Logo styles", [
                    {"id": f"floor:logo:{s}", "label": f"🎨 {s}"}
                    for s in LOGO_STYLES[:10]]))
        style = args[0].lower()
        if style not in LOGO_STYLES and style not in _LOGO_DECOR:
            text, style = " ".join(args), "neon"
        else:
            text = " ".join(args[1:]) or member
        decor = _LOGO_DECOR.get(style, "✨ {} ✨")
        art = decor.format(text)
        return self._ok("logo", f"🎨 {style} logo\n{art}",
                        {"style": style, "text": text,
                         "art": art})

    def _cmd_emojimix(self, state, player, member, args, *,
                      role, now):
        if len(args) < 2:
            return self._no("emojimix",
                            "usage: .emojimix 😀 🔥")
        a, b = args[0], args[1]
        mix = f"{a}‍{b}"
        return self._ok(
            "emojimix", f"🧬 {a} + {b} = {mix} "
            f"(U+{ord(a[0]):04X} × U+{ord(b[0]):04X})",
            {"mix": mix, "a": a, "b": b})

    def _cmd_docai(self, state, player, member, args, *, role,
                   now):
        text = " ".join(args).strip()
        if len(text) < 10:
            return self._no("docai",
                            "usage: .docai <document text>")
        sentences = [s.strip() for s in
                     re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        words = re.findall(r"[a-z]{3,}", text.lower())
        freq: dict[str, int] = {}
        for w in words:
            freq[w] = freq.get(w, 0) + 1
        scored = sorted(
            sentences,
            key=lambda s: -sum(freq.get(w, 0) for w in
                               re.findall(r"[a-z]{3,}",
                                          s.lower())))
        top = scored[:3]
        keys = [w for w, _ in sorted(freq.items(),
                                     key=lambda kv: -kv[1])[:5]]
        return self._ok(
            "docai",
            "📄 DocAI summary:\n• " + "\n• ".join(top)
            + f"\n🔑 Keywords: {', '.join(keys)}",
            {"sentences": len(top), "keywords": keys,
             "summary": top})

    def _cmd_define(self, state, player, member, args, *, role,
                    now):
        word = " ".join(args).lower().strip()
        if not word:
            return self._no("define", "usage: .define <word>")
        meaning = LEXICON.get(word) or URBAN.get(word)
        if meaning is None:
            got = self._feed("define", word)
            meaning = (got or {}).get("meaning")
        if not meaning:
            return self._no(
                "define", f"📖 no definition found for '{word}' "
                "in Devon lexicon or connected source")
        return self._ok("define", f"📖 {word} — {meaning}",
                        {"word": word, "meaning": meaning})

    def _cmd_urban(self, state, player, member, args, *, role,
                   now):
        term = " ".join(args).lower().strip()
        meaning = URBAN.get(term) or LEXICON.get(term)
        if meaning is None:
            got = self._feed("urban", term)
            meaning = (got or {}).get("meaning")
        if not meaning:
            return self._no(
                "urban", f"🌆 no urban definition for '{term}' "
                "yet — .urban wahala")
        return self._ok("urban", f"🌆 {term} — {meaning}",
                        {"term": term, "meaning": meaning})

    def _cmd_country(self, state, player, member, args, *,
                     role, now):
        key = "".join(args).lower().replace(" ", "")
        facts = COUNTRY_FACTS.get(key)
        land = COUNTRIES.get(key)
        if not facts and not land:
            return self._no(
                "country", f"🌍 unknown country '{key}' — "
                ".country nigeria")
        facts = facts or {}
        name = (land or {}).get("name", key.title())
        return self._ok(
            "country",
            f"🌍 {name} · capital {facts.get('capital', '—')} · "
            f"currency {facts.get('currency', '—')} · "
            f"language {facts.get('language', '—')}"
            + (f" · plot ₦{land['plot']:,}" if land else ""),
            {"country": key, "name": name,
             "capital": facts.get("capital"),
             "currency": facts.get("currency"),
             "plot_price": (land or {}).get("plot")})

    def _cmd_movieinfo(self, state, player, member, args, *,
                       role, now):
        title = " ".join(args).lower().strip()
        info = MOVIES.get(title)
        if info is None:
            got = self._feed("movie", title)
            info = got if got and got.get("year") else None
        if not info:
            return self._no(
                "movieinfo", f"🎬 no movie info for '{title}' "
                "in Devon catalog or connected source")
        return self._ok(
            "movieinfo",
            f"🎬 {title.title()} ({info['year']}) · "
            f"{info.get('genre', '')} · dir. "
            f"{info.get('director', '—')}",
            {"title": title, **info})

    def _cmd_pelicula(self, state, player, member, args, *,
                      role, now):
        out = self._cmd_movieinfo(state, player, member, args,
                                  role=role, now=now)
        out["command"] = "pelicula"
        return out

    def _cmd_threads(self, state, player, member, args, *,
                     role, now):
        url = args[0] if args else ""
        m = re.search(r"threads\.(?:net|com)/(@[\w.]+)/post/"
                      r"([\w-]+)", url)
        if not m:
            return self._no(
                "threads", "🧵 usage: .threads "
                "https://www.threads.net/@user/post/ID")
        got = self._feed("threads", url)
        if not got:
            return self._dead(
                "threads", f"Threads download for {m.group(1)}"
                f"/{m.group(2)}")
        return self._ok("threads", f"🧵 {got.get('title', url)}",
                        {"url": url, **got})

    def _cmd_youtubemedia(self, state, player, member, args, *,
                          role, now):
        url = args[0] if args else ""
        m = re.search(r"(?:youtu\.be/|youtube\.com/watch\?v=)"
                      r"([\w-]{6,})", url)
        if not m:
            return self._no(
                "youtubemedia", "▶️ usage: .youtubemedia "
                "https://youtu.be/VIDEOID")
        got = self._feed("youtube", url)
        if not got:
            return self._dead("youtubemedia",
                              f"YouTube media {m.group(1)}")
        return self._ok("youtubemedia",
                        f"▶️ {got.get('title', url)}",
                        {"video_id": m.group(1), **got})

    def _cmd_img(self, state, player, member, args, *, role,
                 now):
        query = " ".join(args).strip()
        if not query:
            return self._no("img", "usage: .img <search>")
        got = self._feed("image", query)
        if not got:
            return self._dead("img", f"Image search '{query}'")
        return self._ok("img", f"🖼️ {query}: {got.get('url')}",
                        {"query": query, **got})

    def _cmd_blur(self, state, player, member, args, *, role,
                  now):
        text = " ".join(args).strip()
        if not text:
            return self._no("blur", "usage: .blur <text>")
        blurred = "".join("▓" if c.isalnum() else c
                          for c in text)
        return self._ok("blur", f"🌫️ {blurred}",
                        {"blurred": blurred, "length": len(text)})

    def _cmd_iplookup(self, state, player, member, args, *,
                      role, now):
        ip = args[0] if args else ""
        parts = ip.split(".")
        if len(parts) != 4 or not all(
                p.isdigit() and 0 <= int(p) <= 255
                for p in parts):
            return self._no("iplookup",
                            "usage: .iplookup 8.8.8.8")
        first = int(parts[0])
        scope = ("private" if first in (10, 127)
                 or ip.startswith("192.168.")
                 or (first == 172
                     and 16 <= int(parts[1]) <= 31)
                 else "public")
        got = self._feed("ip", ip) or {}
        return self._ok(
            "iplookup",
            f"🌐 {ip} · {scope}"
            + (f" · {got['geo']}" if got.get("geo") else
               " · geo needs connected source"),
            {"ip": ip, "scope": scope, **got})

    def _cmd_stackoverflow(self, state, player, member, args,
                           *, role, now):
        query = " ".join(args).strip()
        if not query:
            return self._no("stackoverflow",
                            "usage: .stackoverflow <question>")
        got = self._feed("stackoverflow", query)
        if not got:
            return self._dead("stackoverflow",
                              f"StackOverflow search '{query}'")
        return self._ok("stackoverflow",
                        f"💻 {got.get('title', query)}\n"
                        f"{got.get('url', '')}",
                        {"query": query, **got})

    def _cmd_sora(self, state, player, member, args, *, role,
                  now):
        prompt = " ".join(args).strip()
        if not prompt:
            return self._no("sora", "usage: .sora <video prompt>")
        got = self._feed("video", prompt)
        if not got:
            return self._dead(
                "sora", "Video generation (no free rung "
                "connected — Devon wan rung unconfigured)")
        return self._ok("sora", f"🎥 {got.get('url', prompt)}",
                        {"prompt": prompt, **got})

    def _cmd_devonai(self, state, player, member, args, *,
                        role, now):
        return self._ok(
            "devonai",
            "🧠 Devon brain here — ask in plain words, no "
            "brand alias needed. .help for the catalog.",
            {"brain": "devon", "ungated": True},
            menu=_menu("Devon", [
                {"id": "floor:help", "label": "📚 Help centre"},
                {"id": "floor:wallet", "label": "💼 Wallet"}]))

    # ── games composed ───────────────────────────────────────
    def _cmd_asawo(self, state, player, member, args, *, role,
                   now):
        return self._club(state, player, member, args, now,
                          "asawo")

    def _cmd_club(self, state, player, member, args, *, role,
                  now):
        return self._club(state, player, member, args, now,
                          "club")

    def _club(self, state, player, member, args, now, command):
        tiers = {"regular": 5000, "vip": 50000,
                 "baller": 250000}
        tier = args[0].lower() if args else "regular"
        cost = tiers.get(tier)
        if cost is None:
            return self._no(command, "tiers: regular/vip/baller")
        if player["wallet"] < cost:
            return self._no(
                command, f"🍾 {tier} entry ₦{cost:,} — wallet "
                f"₦{player['wallet']:,}")
        player["wallet"] -= cost
        player["bond"] = int(player.get("bond") or 0) + cost // 5000
        player["xp"] = int(player.get("xp") or 0) + cost // 1000
        state["council_pool"] = int(
            state.get("council_pool") or 0) + cost // 10
        return self._ok(
            command,
            f"🍾 {tier.title()} night — spent ₦{cost:,}, bond "
            f"+{cost // 5000}, 10% to council pool",
            {"spent": cost, "tier": tier,
             "wallet": player["wallet"]})

    def _cmd_beg(self, state, player, member, args, *, role,
                 now):
        last = float(player.get("last_beg") or 0)
        if last and now - last < 3600:
            return self._no(
                "beg", "🥺 Beg cooldown — "
                f"{self._fmt_left(3600 - (now - last))} left")
        player["last_beg"] = now
        donors = [n for n, p in state["players"].items()
                  if n != member and int(p["wallet"]) > 10000]
        amount = 500 + int(self._roll(member, now, "beg")
                           * 4500)
        if donors:
            donor = donors[int(self._roll(now, member)
                               * len(donors)) % len(donors)]
            gift = min(amount, int(
                state["players"][donor]["wallet"]) // 20)
            state["players"][donor]["wallet"] -= gift
            amount = gift
            source = f"@{donor}"
        else:
            source = "the street"
        player["wallet"] += amount
        return self._ok(
            "beg", f"🥺 {source} gave ₦{amount:,} · wallet "
            f"₦{player['wallet']:,}",
            {"amount": amount, "source": source,
             "wallet": player["wallet"]})

    def _cmd_clanshield(self, state, player, member, args, *,
                        role, now):
        clan = state.setdefault("clan", {"shield": False,
                                         "heat": 0})
        verb = args[0].lower() if args else "status"
        if verb == "on":
            cost = 100000
            if player["wallet"] < cost:
                return self._no(
                    "clanshield", f"🛡️ Shield ₦{cost:,} — "
                    f"wallet ₦{player['wallet']:,}")
            player["wallet"] -= cost
            clan["shield"] = True
            clan["shield_until"] = now + 86400
        elif verb == "off":
            clan["shield"] = False
        active = bool(clan.get("shield")) and float(
            clan.get("shield_until") or 0) > now
        return self._ok(
            "clanshield",
            f"🛡️ Clan shield {'ACTIVE' if active else 'down'}"
            " — blocks clash loot while up",
            {"shield": active,
             "until": clan.get("shield_until")})

    def _cmd_clanheat(self, state, player, member, args, *,
                      role, now):
        clan = state.setdefault("clan", {"shield": False,
                                         "heat": 0})
        heat = int(clan.get("heat") or 0)
        level = ("cold" if heat < 25 else "warm" if heat < 60
                 else "hot — EFCC watching")
        return self._ok("clanheat",
                        f"🌡️ Clan heat {heat}/100 · {level}",
                        {"heat": heat, "level": level})

    def _cmd_rr(self, state, player, member, args, *, role,
                now):
        stake = _amount(args[0]) if args else None
        if not stake or stake <= 0:
            return self._no("rr", "usage: .rr 5000")
        if player["wallet"] < stake:
            return self._no("rr", "insufficient wallet")
        chamber = 1 + int(self._roll(member, now, stake) * 6)
        bullet = 1 + int(self._roll(now, member, "bullet") * 6)
        if chamber == bullet:
            player["wallet"] -= stake
            player["icu_until"] = now + 600
            reply = (f"💥 BANG chamber {chamber} — -₦{stake:,}, "
                     "ICU 10m")
            payout = 0
        else:
            profit = int(stake * 0.8)
            player["wallet"] += profit
            reply = (f"😮‍💨 Click chamber {chamber} — survived, "
                     f"+₦{profit:,}")
            payout = stake + profit
        return self._ok("rr", reply,
                        {"chambers": 6, "chamber": chamber,
                         "stake": stake, "payout": payout,
                         "wallet": player["wallet"]})

    def _cmd_scamraid(self, state, player, member, args, *,
                      role, now):
        target = self._target_name(args, "")
        if not target or target == member:
            return self._no("scamraid", "usage: .scamraid @user")
        other = self._player(state, target)
        chance = 0.45 + min(0.3, int(
            player.get("xp") or 0) / 10000)
        won = self._roll(member, target, now) < chance
        seized = 0
        if won:
            seized = min(int(other["wallet"]) // 10, 500000)
            other["wallet"] -= seized
            player["wallet"] += seized
            other["warnings"] = int(
                other.get("warnings") or 0) + 1
        clan = state.setdefault("clan", {"heat": 0})
        clan["heat"] = min(100, int(clan.get("heat") or 0) + 5)
        return self._ok(
            "scamraid",
            (f"🚔 Scam raid on @{target} — seized ₦{seized:,}"
             if won else
             f"🚔 Scam raid on @{target} failed — they slipped"),
            {"seized": seized, "won": won, "target": target})

    def _cmd_scamhunt(self, state, player, member, args, *,
                      role, now):
        bait = 1000
        if player["wallet"] < bait:
            return self._no(
                "scamhunt",
                f"🕵️ Scamhunt needs ₦{bait:,} pocket bait — "
                f"your wallet is ₦{player['wallet']:,}. "
                "Withdraw from .vault or earn via .work, "
                "then hunt.")
        player["wallet"] -= bait
        won = self._roll(member, now, "scamhunt") < 0.55
        prize = int(bait * (2 + self._roll(now, member) * 6)) \
            if won else 0
        player["wallet"] += prize
        return self._ok(
            "scamhunt",
            (f"🕵️ Scammer caught — bait ₦{bait:,} returned "
             f"with ₦{prize - bait:,} seized"
             if won else
             f"🕵️ Scammer vanished with your ₦{bait:,} bait"),
            {"bait": bait, "prize": prize,
             "wallet": player["wallet"]})

    def _cmd_rumour(self, state, player, member, args, *, role,
                    now):
        item = (args[0].lower() if args else "gun")
        if item not in SHOP:
            return self._no(
                "rumour", f"🗞️ rumour about what? "
                f"{', '.join(list(SHOP)[:8])}…")
        cost = 10000
        if player["wallet"] < cost:
            return self._no("rumour",
                            f"🗞️ Planting a rumour ₦{cost:,}")
        player["wallet"] -= cost
        demand = state.setdefault("demand", {})
        demand[item] = int(demand.get(item) or 0) + 5
        return self._ok(
            "rumour",
            f"🗞️ Rumour planted: {item} scarcity — demand "
            f"{demand[item]}, shop price surging",
            {"item": item, "demand": demand[item]})

    def _cmd_lowkey(self, state, player, member, args, *, role,
                    now):
        verb = args[0].lower() if args else "toggle"
        player["lowkey"] = (verb == "on" if verb in ("on", "off")
                            else not player.get("lowkey"))
        return self._ok(
            "lowkey",
            f"🤫 Lowkey {'ON — hidden from boards' if player['lowkey'] else 'OFF'}",
            {"lowkey": bool(player["lowkey"])})

    def _cmd_bank(self, state, player, member, args, *, role,
                  now):
        return self._ok(
            "bank",
            self._vault_reply(player)
            + ("\n🚫 Personal Vault deposit blacklist"
               if float(player.get("deposit_blacklist_until")
                        or 0) > now else ""),
            {"bank": player["bank"], "vault": player["bank"],
             "wallet": player["wallet"],
             "pocket": player["wallet"],
             "safe": player["bank"],
             "locked": player["bank"],
             "safe_folded": int(player.get("safe_folded") or 0),
             "protection": VAULT_PROTECTION},
            menu=_menu(f"🔐 {VAULT_LABEL}", [
                {"id": "floor:vault:deposit:all",
                 "label": "🏦 Deposit All"},
                {"id": "floor:vault:withdraw:all",
                 "label": "💸 Withdraw All"},
                {"id": "floor:vault:statement",
                 "label": "🔐 Statement"},
                {"id": "floor:loan", "label": "💳 Loan"}]))

    def _cmd_cashout(self, state, player, member, args, *,
                     role, now):
        amount = _amount(args[0], player["bank"]) if args \
            else player["bank"]
        if not amount or amount > player["bank"]:
            return self._no(
                "cashout", f"💸 cashout <amount|all> — "
                f"{VAULT_LABEL} ₦{player['bank']:,}")
        player["bank"] -= amount
        player["wallet"] += amount
        return self._ok("cashout",
                        f"💸 Cashed out ₦{amount:,} · wallet "
                        f"₦{player['wallet']:,}",
                        {"amount": amount,
                         "bank": player["bank"],
                         "vault": player["bank"],
                         "wallet": player["wallet"]})

    def _cmd_cf(self, state, player, member, args, *, role,
                now):
        pick = args[0].lower() if args else ""
        stake = _amount(args[1]) if len(args) > 1 else None
        if pick not in ("heads", "tails") or not stake:
            return self._no("cf", "usage: .cf heads 5000")
        if player["wallet"] < stake:
            return self._no("cf", "insufficient wallet")
        side = ("heads" if self._roll(member, now, stake) < 0.485
                else "tails")
        if side == pick:
            profit = int(stake * 0.95)
            player["wallet"] += profit
            reply = f"🪙 {side} — won +₦{profit:,} (5% edge)"
            payout = stake + profit
        else:
            player["wallet"] -= stake
            reply = f"🪙 {side} — lost -₦{stake:,}"
            payout = 0
        return self._ok("cf", reply,
                        {"side": side, "pick": pick,
                         "stake": stake, "payout": payout,
                         "wallet": player["wallet"]})

    def _cmd_dice(self, state, player, member, args, *, role,
                  now):
        return self._roll_cmd(player, member, args, now, "dice")

    def _cmd_roll(self, state, player, member, args, *, role,
                  now):
        return self._roll_cmd(player, member, args, now, "roll")

    def _roll_cmd(self, player, member, args, now, command):
        sides = _amount(args[0]) if args else 6
        sides = max(2, min(100, sides or 6))
        value = 1 + int(self._roll(member, now, command)
                        * sides)
        return self._ok(command, f"🎲 Rolled {value}/{sides}",
                        {"value": value, "sides": sides})

    def _cmd_flip(self, state, player, member, args, *, role,
                  now):
        side = ("heads" if self._roll(member, now, "flip") < 0.5
                else "tails")
        return self._ok("flip", f"🪙 {side}", {"side": side})

    def _cmd_eightball(self, state, player, member, args, *,
                       role, now):
        answers = ["Yes, definitely", "No way", "Ask again",
                   "Signs point yes", "Doubtful", "Absolutely",
                   "Not today", "The ledger says yes"]
        pick = answers[int(self._roll(member, now,
                                      " ".join(args))
                           * len(answers)) % len(answers)]
        return self._ok("eightball", f"🎱 {pick}",
                        {"answer": pick})

    def _cmd_cityheist(self, state, player, member, args, *,
                       role, now):
        stake = _amount(args[0]) if args else None
        if not stake or stake <= 0:
            return self._no("cityheist",
                            "usage: .cityheist 50000")
        if player["wallet"] < stake:
            return self._no("cityheist", "insufficient wallet")
        crew = sum(1 for p in state["players"].values()
                   if int(p.get("xp") or 0) > 0)
        chance = min(0.75, 0.35 + crew * 0.05)
        won = self._roll(member, now, stake) < chance
        clan = state.setdefault("clan", {"heat": 0})
        clan["heat"] = min(100, int(clan.get("heat") or 0) + 10)
        if won:
            loot = int(stake * (1.5 + self._roll(now, member)))
            player["wallet"] += loot - stake
            reply = (f"🏙️ City heist pulled — loot ₦{loot:,} "
                     f"(stake ₦{stake:,}, heat +10)")
        else:
            player["wallet"] -= stake
            player["jailed_until"] = now + 900
            loot = 0
            reply = (f"🚨 City heist busted — -₦{stake:,}, "
                     "jail 15m (.bail / .run)")
        return self._ok("cityheist", reply,
                        {"loot": loot, "won": won,
                         "stake": stake,
                         "wallet": player["wallet"]})

    def _cmd_cars(self, state, player, member, args, *, role,
                  now):
        garage = player.setdefault("garage", [])
        verb = args[0].lower() if args else "list"
        if verb == "buy" and len(args) > 1:
            car = CARS.get(args[1].lower())
            if not car:
                return self._no("cars", "cars: "
                                + ", ".join(CARS))
            if player["wallet"] < car["price"]:
                return self._no(
                    "cars", f"🚗 {car['name']} "
                    f"₦{car['price']:,} — wallet "
                    f"₦{player['wallet']:,}")
            player["wallet"] -= car["price"]
            garage.append(args[1].lower())
            return self._ok("cars",
                            f"🚗 Bought {car['name']} "
                            f"(speed {car['speed']})",
                            {"garage": list(garage),
                             "car": args[1].lower()})
        if verb == "race":
            if not garage:
                return self._no("cars", "buy a car first")
            speed = max(CARS[c]["speed"] for c in garage)
            won = self._roll(member, now, "race") < speed / 400
            prize = speed * 100 if won else 0
            player["wallet"] += prize
            return self._ok(
                "cars",
                f"🏁 Race {'won +₦' + format(prize, ',') if won else 'lost'}"
                f" (top speed {speed})",
                {"won": won, "prize": prize,
                 "garage": list(garage)})
        lines = [f"• {k}: {v['name']} ₦{v['price']:,} "
                 f"speed {v['speed']}" for k, v in CARS.items()]
        return self._ok(
            "cars", "🚗 Garage: "
            + (", ".join(garage) or "empty") + "\n"
            + "\n".join(lines) + "\n.cars buy <car> · .cars race",
            {"garage": list(garage), "catalog": list(CARS)},
            menu=_menu("Cars", [
                {"id": f"floor:cars:buy:{k}",
                 "label": f"🚗 {v['name']}",
                 "blurb": f"₦{v['price']:,}"}
                for k, v in CARS.items()]))

    def _cmd_hack(self, state, player, member, args, *, role,
                  now):
        target = self._target_name(args, "")
        if not target:
            return self._no("hack", "usage: .hack @user")
        other = self._player(state, target)
        firewall = 1 + int(other.get("xp") or 0) // 500
        roll = self._roll(member, target, now)
        won = roll < 0.5
        loot = 0
        if won:
            # Pocket only: the Personal Vault carries the old
            # safe's protection — hack can never siphon it,
            # folded legacy safe money included.
            loot = min(int(other["wallet"]) // 20, 200000)
            other["wallet"] -= loot
            player["wallet"] += loot
        return self._ok(
            "hack",
            (f"💻 Hacked @{target} (firewall {firewall}) — "
             f"siphoned ₦{loot:,} from their {PURSE_LABEL} "
             f"pocket (🔐 {VAULT_LABEL} protected, untouched)"
             if won else
             f"💻 @{target} firewall {firewall} held — traced, "
             f"heat +5 (🔐 {VAULT_LABEL} protected)"),
            {"won": won, "loot": loot, "firewall": firewall,
             "vault_untouched": True,
             "vault": other["bank"]})

    def _cmd_guess(self, state, player, member, args, *, role,
                   now):
        pending = player.setdefault("pending_game", {})
        if not args or args[0].lower() == "start":
            pending.update({"kind": "guess",
                            "secret": 1 + int(self._roll(
                                member, now, "guess") * 100),
                            "tries": 0})
            return self._ok("guess",
                            "🔢 Guess 1-100: .guess <number>",
                            {"range": [1, 100]})
        if pending.get("kind") != "guess":
            return self._no("guess", "start first: .guess")
        value = _amount(args[0])
        pending["tries"] = int(pending.get("tries") or 0) + 1
        secret = int(pending["secret"])
        if value == secret:
            prize = max(1000, 20000 - pending["tries"] * 2000)
            player["wallet"] += prize
            player["pending_game"] = {}
            return self._ok("guess",
                            f"🎯 {secret} — won ₦{prize:,} in "
                            f"{pending['tries']} tries",
                            {"won": True, "prize": prize})
        hint = "higher" if (value or 0) < secret else "lower"
        return self._ok("guess", f"🔢 {hint}…",
                        {"won": False, "hint": hint,
                         "tries": pending["tries"]})

    def _math_stats(self, player):
        return player.setdefault("math_stats", {
            "wins": 0, "streak": 0, "best_streak": 0,
            "earned": 0, "xp": 0, "played": 0})

    def _cmd_mathgame(self, state, player, member, args, *,
                      role, now):
        diff = (args[0].lower() if args else "medium")
        if diff not in MATH_LADDER:
            return self._no(
                "mathgame",
                "🧠 .mathgame [easy|medium|hard|impossible] — "
                "impossible: 90s · +₦100,000 · +2500 XP")
        table = state.get("math_table") or {}
        if table.get("status") == "open" and \
                now <= table.get("deadline", 0):
            left = int(table["deadline"] - now)
            return self._ok(
                "mathgame",
                f"🧠 Table already OPEN ({table['difficulty']}"
                f" · {table['category']}) — {left}s left.\n"
                f"{table['question']}\n"
                "Reply with your answer number — first correct "
                "answer closes the table instantly.",
                {"table": "open", "difficulty":
                 table["difficulty"], "category":
                 table["category"], "question":
                 table["question"], "seconds_left": left,
                 "reward": table["reward"], "xp": table["xp"],
                 "messages": 1, "edit_in_place": True})
        spec = MATH_LADDER[diff]
        q = math_question(diff, member, now)
        state["math_table"] = {
            "status": "open", "difficulty": diff,
            "category": q["category"], "question": q["question"],
            "answer": q["answer"],
            "explanation": q["explanation"],
            "reward": spec["reward"], "xp": spec["xp"],
            "opened_by": member, "opened_at": now,
            "deadline": now + spec["seconds"],
            "attempts_left": spec["attempts"], "attempts": {}}
        frames = [f"⏳ {t}s" for t in
                  (spec["seconds"], spec["seconds"] * 2 // 3,
                   spec["seconds"] // 3, 10, 0)]
        reply = (
            f"🧠 MATH CHALLENGE: {diff.upper()}\n"
            f"Category: {q['category']}\n{q['question']}\n"
            f"🧭 Time Limit: {spec['seconds']} seconds · "
            f"⚡ Reward: +₦{spec['reward']:,} | "
            f"+{spec['xp']} XP · {spec['attempts']} wrong "
            "attempts close the table\n"
            "💡 Reply with your answer number — a correct "
            "answer registers instantly and closes the table.")
        return self._ok(
            "mathgame", reply,
            {"table": "open", "difficulty": diff,
             "category": q["category"], "question": q["question"],
             "seconds": spec["seconds"],
             "reward": spec["reward"], "xp": spec["xp"],
             "attempts": spec["attempts"],
             "deadline": now + spec["seconds"],
             "timer_frames": frames, "messages": 1,
             "edit_in_place": True},
            menu=_menu("Math Challenge", [
                {"id": "floor:mathboard",
                 "label": "🏆 Math Leaderboard"},
                {"id": "floor:mathgame:impossible",
                 "label": "🧠 Impossible · ₦100,000"}]))

    def _close_math_table(self, state, table, *, winner=None):
        table["status"] = "closed"
        table["winner"] = winner
        state["math_table"] = table
        state.setdefault("math_history", []).append({
            "difficulty": table["difficulty"],
            "category": table["category"], "winner": winner,
            "reward": table["reward"] if winner else 0})

    def _cmd_answer(self, state, player, member, args, *, role,
                    now):
        table = state.get("math_table") or {}
        if table.get("status") == "open":
            stats = self._math_stats(player)
            given = " ".join(args).replace(",", "").strip()
            if now > table.get("deadline", 0):
                self._close_math_table(state, table)
                stats["streak"] = 0
                return self._ok(
                    "answer",
                    "⏳ Time's up — table closed. Answer: "
                    f"{table['answer']}. {table['explanation']}",
                    {"correct": False, "table": "closed",
                     "timed_out": True, "prize": 0,
                     "explanation": table["explanation"],
                     "streak": 0, "messages": 1,
                     "edit_in_place": True})
            try:
                value = int(float(given))
            except ValueError:
                return self._no(
                    "answer",
                    "🧠 Reply with your answer number.")
            if value == int(table["answer"]):
                # THE Septorch bug fix: register instantly,
                # close now, pay once (op_id receipt guards
                # duplicates; closed table refuses late pays).
                self._close_math_table(state, table,
                                       winner=member)
                player["wallet"] += table["reward"]
                player["xp"] = int(player.get("xp") or 0) \
                    + table["xp"]
                stats["wins"] += 1
                stats["played"] += 1
                stats["streak"] += 1
                stats["best_streak"] = max(
                    stats["best_streak"], stats["streak"])
                stats["earned"] += table["reward"]
                stats["xp"] += table["xp"]
                secs = round(now - table["opened_at"], 1)
                return self._ok(
                    "answer",
                    f"✅ {member} solved it in {secs}s — "
                    f"+₦{table['reward']:,} · +{table['xp']} XP"
                    f" · 🔥 streak {stats['streak']}\n"
                    f"Table closed instantly. "
                    f"{table['explanation']}",
                    {"correct": True, "table": "closed",
                     "closed_instantly": True,
                     "prize": table["reward"],
                     "xp_gained": table["xp"],
                     "wallet": player["wallet"],
                     "streak": stats["streak"],
                     "explanation": table["explanation"],
                     "solve_seconds": secs, "messages": 1,
                     "edit_in_place": True},
                    menu=_menu("Math Challenge", [
                        {"id": "floor:mathgame:impossible",
                         "label": "🧠 Next Impossible"},
                        {"id": "floor:mathboard",
                         "label": "🏆 Math Leaderboard"}]))
            table["attempts"][member] = \
                int(table["attempts"].get(member) or 0) + 1
            table["attempts_left"] -= 1
            if table["attempts_left"] <= 0:
                self._close_math_table(state, table)
                stats["streak"] = 0
                stats["played"] += 1
                return self._ok(
                    "answer",
                    "❌ Wrong — attempts exhausted, table "
                    f"closed. Answer: {table['answer']}. "
                    f"{table['explanation']}",
                    {"correct": False, "table": "closed",
                     "attempts_left": 0, "prize": 0,
                     "explanation": table["explanation"],
                     "streak": 0, "messages": 1,
                     "edit_in_place": True})
            return self._ok(
                "answer",
                f"❌ Wrong — {table['attempts_left']} "
                "attempt(s) left, table still open.",
                {"correct": False, "table": "open",
                 "attempts_left": table["attempts_left"],
                 "messages": 1, "edit_in_place": True})
        pending = player.get("pending_game") or {}
        if not pending:
            return self._no(
                "answer",
                "no table open — .mathgame impossible")
        given = " ".join(args).lower().strip()
        secret = pending.get("secret")
        ok = (given == str(secret).lower())
        if ok:
            prize = 5000
            player["wallet"] += prize
            player["xp"] = int(player.get("xp") or 0) + 5
            player["pending_game"] = {}
            return self._ok("answer",
                            f"✅ Correct — +₦{prize:,}",
                            {"correct": True, "prize": prize})
        pending["tries"] = int(pending.get("tries") or 0) + 1
        return self._ok("answer", "❌ Try again",
                        {"correct": False,
                         "tries": pending["tries"]})

    def _cmd_mathboard(self, state, player, member, args, *,
                       role, now):
        leaders = []
        for name, p in state["players"].items():
            st = p.get("math_stats") or {}
            if st.get("wins") or st.get("played"):
                leaders.append({
                    "member": name, "wins": int(st.get("wins") or 0),
                    "streak": int(st.get("streak") or 0),
                    "best_streak": int(st.get("best_streak") or 0),
                    "earned": int(st.get("earned") or 0),
                    "xp": int(st.get("xp") or 0)})
        leaders.sort(key=lambda x: (-x["wins"], -x["earned"]))
        lines = ["🏆 Math Leaderboard"]
        for i, row in enumerate(leaders[:10], 1):
            lines.append(
                f"{i}. {row['member']} — {row['wins']} wins · "
                f"🔥 {row['streak']} (best {row['best_streak']})"
                f" · ₦{row['earned']:,} earned")
        if not leaders:
            lines.append("No solves yet — .mathgame impossible")
        lines.append("Ladder: " + " · ".join(
            f"{d} {v['seconds']}s ₦{v['reward']:,}/{v['xp']}XP"
            for d, v in MATH_LADDER.items()))
        return self._ok(
            "mathboard", "\n".join(lines),
            {"leaders": leaders[:10],
             "ladder": MATH_LADDER, "messages": 1,
             "edit_in_place": True},
            menu=_menu("Math", [
                {"id": "floor:mathgame:impossible",
                 "label": "🧠 Impossible · ₦100,000"},
                {"id": "floor:mathgame:hard",
                 "label": "🧠 Hard · ₦25,000"}]))

    def _cmd_tictactoe(self, state, player, member, args, *,
                       role, now):
        game = player.setdefault("ttt", {"board": [""] * 9})
        board = game["board"]
        if not args or args[0].lower() == "reset":
            game["board"] = [""] * 9
            return self._ok("tictactoe",
                            "❌⭕ .tictactoe <1-9>",
                            {"board": list(game["board"])})
        pos = _amount(args[0])
        if not pos or not 1 <= pos <= 9 or board[pos - 1]:
            return self._no("tictactoe", "pick a free cell 1-9")
        board[pos - 1] = "X"
        winner = self._ttt_winner(board)
        if not winner and "" in board:
            free = [i for i, c in enumerate(board) if not c]
            bot = free[int(self._roll(member, now, "ttt")
                           * len(free)) % len(free)]
            board[bot] = "O"
            winner = self._ttt_winner(board)
        prize = 0
        if winner == "X":
            prize = 10000
            player["wallet"] += prize
            game["board"] = [""] * 9
        elif winner or "" not in board:
            game["board"] = [""] * 9
            winner = winner or "draw"
        grid = "\n".join(
            " | ".join(board[r * 3 + c] or str(r * 3 + c + 1)
                       for c in range(3)) for r in range(3))
        return self._ok(
            "tictactoe", f"❌⭕\n{grid}"
            + (f"\n🏆 {winner}" if winner else ""),
            {"board": list(board), "winner": winner,
             "prize": prize})

    @staticmethod
    def _ttt_winner(board):
        lines = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6),
                 (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
        for a, b, c in lines:
            if board[a] and board[a] == board[b] == board[c]:
                return board[a]
        return None

    def _cmd_truth(self, state, player, member, args, *, role,
                   now):
        prompts = ["Worst money mistake?",
                   "Who in this group would you trust with "
                   "your safe code?",
                   "Biggest flex you never posted?"]
        pick = prompts[int(self._roll(member, now, "truth")
                           * len(prompts)) % len(prompts)]
        return self._ok("truth", f"🤔 Truth: {pick}",
                        {"prompt": pick})

    def _cmd_dare(self, state, player, member, args, *, role,
                  now):
        prompts = ["Spray ₦1,000 in the group (.spray 1000)",
                   "Gift a land plot (.giftland)",
                   "Rain ₦5,000 (.rain 5000 5)"]
        pick = prompts[int(self._roll(member, now, "dare")
                           * len(prompts)) % len(prompts)]
        return self._ok("dare", f"😈 Dare: {pick}",
                        {"prompt": pick})

    def _cmd_ship(self, state, player, member, args, *, role,
                  now):
        a = self._target_name(args, member)
        b = args[1].lstrip("@") if len(args) > 1 else "the group"
        pct = int(self._roll(a, b, "ship") * 101)
        return self._ok("ship",
                        f"💘 @{a} × @{b}: {pct}% compatible",
                        {"a": a, "b": b, "percent": pct})

    def _cmd_spray(self, state, player, member, args, *, role,
                    now):
        amount = _amount(args[0]) if args else None
        if not amount or amount <= 0:
            return self._no("spray", "usage: .spray 100000")
        if player["wallet"] < amount:
            return self._no("spray", "insufficient wallet")
        others = [n for n in state["players"] if n != member]
        if not others:
            return self._no("spray", "nobody to spray yet")
        player["wallet"] -= amount
        each = amount // len(others)
        for name in others:
            state["players"][name]["wallet"] += each
        return self._ok(
            "spray", f"💸 Sprayed ₦{amount:,} — ₦{each:,} "
            f"each to {len(others)} members",
            {"amount": amount, "each": each,
             "recipients": len(others)})

    def _cmd_surrender(self, state, player, member, args, *,
                       role, now):
        return self._surrender(state, player, member, now,
                               "surrender", forced=False)

    def _cmd_forcesurrender(self, state, player, member, args,
                            *, role, now):
        denied = self._admin_only("forcesurrender", role)
        if denied:
            return denied
        target = self._target_name(args, "")
        if not target:
            return self._no("forcesurrender",
                            "usage: .forcesurrender @user")
        other = self._player(state, target)
        return self._surrender(state, other, target, now,
                               "forcesurrender", forced=True)

    def _surrender(self, state, player, member, now, command,
                   forced):
        tribute = min(int(player["wallet"]) // 10, 250000)
        player["wallet"] -= tribute
        state["council_pool"] = int(
            state.get("council_pool") or 0) + tribute
        player["jailed_until"] = 0.0
        clan = state.setdefault("clan", {"heat": 0})
        clan["heat"] = max(0, int(clan.get("heat") or 0) - 20)
        return self._ok(
            command,
            f"🏳️ @{member} {'forced to surrender' if forced else 'surrenders'}"
            f" — tribute ₦{tribute:,} to council pool, "
            "heat -20, jail cleared",
            {"tribute": tribute, "member": member})

    def _cmd_run(self, state, player, member, args, *, role,
                 now):
        if float(player.get("jailed_until") or 0) <= now:
            return self._ok("run", "🏃 Nothing to run from",
                            {"escaped": False})
        won = self._roll(member, now, "run") < 0.4
        if won:
            player["jailed_until"] = 0.0
        else:
            player["jailed_until"] = float(
                player["jailed_until"]) + 600
        return self._ok(
            "run",
            "🏃 Escaped!" if won else
            "🚨 Caught — jail +10m",
            {"escaped": won})

    def _cmd_exit(self, state, player, member, args, *, role,
                  now):
        was = bool(player.get("in_bunker"))
        player["in_bunker"] = False
        return self._ok(
            "exit",
            "🚪 Left the Fallout Shelter" if was else
            "🚪 You were not sheltered",
            {"was_sheltered": was})

    def _cmd_hospital(self, state, player, member, args, *,
                      role, now):
        icu = float(player.get("icu_until") or 0)
        if icu > now:
            return self._ok(
                "hospital",
                f"🏥 ICU — {int(icu - now)}s left, bill "
                f"{_ICU_BILL}💎 · .treatment",
                {"icu": True, "left": int(icu - now)})
        return self._ok("hospital", "🏥 Healthy — no ICU stay",
                        {"icu": False})

    def _cmd_insurance(self, state, player, member, args, *,
                       role, now):
        claims = int(player.get("insurance_claims") or 0)
        if args and args[0].lower() == "buy":
            return self._cmd_buy(state, player, member,
                                 ["insurance"], role=role,
                                 now=now)
        return self._ok(
            "insurance",
            f"📑 Insurance claims left: {claims} "
            "(80% nuke reimbursement) · .insurance buy",
            {"claims": claims})

    def _cmd_jail(self, state, player, member, args, *, role,
                  now):
        until = float(player.get("jailed_until") or 0)
        if until > now:
            return self._ok(
                "jail", f"🔒 Jailed — "
                f"{self._fmt_left(until - now)} left · "
                f".bail ₦{_BAIL:,} · .run to escape",
                {"jailed": True, "left": int(until - now)})
        return self._ok("jail", "🔓 Not jailed",
                        {"jailed": False})

    def _cmd_pardon(self, state, player, member, args, *, role,
                    now):
        denied = self._admin_only("pardon", role)
        if denied:
            return denied
        target = self._target_name(args, member)
        other = self._player(state, target)
        other["jailed_until"] = 0.0
        other["watchlist_until"] = 0.0
        other["warnings"] = 0
        return self._ok("pardon",
                        f"🕊️ @{target} pardoned — jail, "
                        "watchlist, warnings cleared",
                        {"member": target})

    def _cmd_sell(self, state, player, member, args, *, role,
                  now):
        item = args[0].lower() if args else ""
        owned = int(player["items"].get(item) or 0)
        if item not in SHOP or owned <= 0:
            return self._no("sell",
                            f"you own no '{item}' to sell")
        price = int(SHOP[item]["price"] * 0.6)
        player["items"][item] = owned - 1
        player["wallet"] += price
        return self._ok("sell",
                        f"💰 Sold {item} for ₦{price:,} "
                        "(60% of shop)",
                        {"item": item, "price": price,
                         "wallet": player["wallet"]})

    def _cmd_transfer(self, state, player, member, args, *,
                      role, now):
        target = self._target_name(args, "")
        amount = _amount(args[1], player["wallet"]) \
            if len(args) > 1 else None
        if not target or target == member or not amount \
                or amount <= 0:
            return self._no("transfer",
                            "usage: .transfer @user 5000")
        if player["wallet"] < amount:
            return self._no("transfer", "insufficient wallet")
        other = self._player(state, target)
        player["wallet"] -= amount
        other["wallet"] += amount
        return self._ok(
            "transfer", f"💸 Sent ₦{amount:,} to @{target}",
            {"amount": amount, "to": target,
             "wallet": player["wallet"],
             "to_wallet": other["wallet"]})

    def _cmd_gameshop(self, state, player, member, args, *,
                      role, now):
        rows = [{"id": f"floor:buy:{k}",
                 "label": f"{v['icon']} {v['name']}",
                 "blurb": f"₦{v['price']:,}"}
                for k, v in list(SHOP.items())[:12]]
        return self._ok(
            "gameshop", "🎮 Game shop — .buy <item>\n"
            + "\n".join(f"• {r['label']} {r['blurb']}"
                        for r in rows),
            {"items": [r["id"].split(":")[-1] for r in rows]},
            menu=_menu("Game Shop", rows))

    def _cmd_leaderboard(self, state, player, member, args, *,
                         role, now):
        rows = self._board_rows(state)[:10]
        return self._ok(
            "leaderboard", "🏆 Leaderboard\n" + "\n".join(
                f"{i}. @{r['member']} ₦{r['networth']:,}"
                for i, r in enumerate(rows, 1)),
            {"board": rows})

    def _cmd_topgamers(self, state, player, member, args, *,
                       role, now):
        rows = self._board_rows(state, key="xp")[:10]
        return self._ok(
            "topgamers", "🎮 Top gamers (XP)\n" + "\n".join(
                f"{i}. @{r['member']} {r['xp']} XP"
                for i, r in enumerate(rows, 1)),
            {"board": rows})

    def _cmd_rank(self, state, player, member, args, *, role,
                  now):
        rows = self._board_rows(state)
        pos = next((i + 1 for i, r in enumerate(rows)
                    if r["member"] == member), None)
        xp = int(player.get("xp") or 0)
        title = ("Legend" if xp >= 5000 else "Baller"
                 if xp >= 1000 else "Hustler" if xp >= 100
                 else "Newcomer")
        return self._ok(
            "rank", f"🎖️ @{member} rank "
            f"#{pos or '—'} · {title} · {xp} XP · net worth "
            f"₦{self._networth(player):,}",
            {"position": pos, "title": title, "xp": xp,
             "networth": self._networth(player)})

    def _cmd_secrets(self, state, player, member, args, *,
                     role, now):
        vault = player.setdefault("secrets", [])
        if args and args[0].lower() == "add" and len(args) > 1:
            vault.append(" ".join(args[1:]))
            return self._ok("secrets",
                            f"🤐 Secret stored ({len(vault)})",
                            {"count": len(vault)})
        return self._ok(
            "secrets", f"🤐 {len(vault)} secrets vaulted · "
            ".secrets add <text> (yours only)",
            {"count": len(vault)})

    def _cmd_loveserver(self, state, player, member, args, *,
                        role, now):
        others = [n for n in state["players"] if n != member]
        if not others:
            return self._no("loveserver",
                            "💘 nobody else here yet")
        match = others[int(self._roll(member, now, "love")
                           * len(others)) % len(others)]
        pct = 50 + int(self._roll(member, match) * 51)
        return self._ok(
            "loveserver",
            f"💘 Love server matched @{match} — {pct}% "
            "(ungated, no 💎 wall)",
            {"match": match, "percent": pct})

    def _cmd_move(self, state, player, member, args, *, role,
                  now):
        dest = "".join(args).lower()
        if dest not in COUNTRIES and dest not in STATES:
            return self._no("move",
                            "usage: .move lagos / .move uk")
        player["location"] = dest
        return self._ok("move", f"🧭 Moved to {dest.title()}",
                        {"location": dest})

    def _cmd_tweet(self, state, player, member, args, *, role,
                   now):
        text = " ".join(args).strip()
        if not text:
            return self._no("tweet", "usage: .tweet <text>")
        card = (f"🐦 @{member}\n{text[:280]}\n"
                f"❤️ {int(self._roll(member, text) * 10000):,} "
                "· 🔁 Devon")
        return self._ok("tweet", card,
                        {"text": text[:280], "card": card})

    def _cmd_animechar(self, state, player, member, args, *,
                       role, now):
        chars = [("Megumin", "Explosion mage, Konosuba"),
                 ("Shinobu", "Insect Hashira, Demon Slayer"),
                 ("Neko", "cat-girl mascot"),
                 ("Waifu", "your anime companion")]
        name, blurb = chars[int(self._roll(
            member, now, "anime") * len(chars)) % len(chars)]
        return self._ok("animechar", f"🌸 {name} — {blurb}",
                        {"character": name, "blurb": blurb})

    # ── reactions / fun ──────────────────────────────────────
    def _reaction(self, state, player, member, args, now,
                  command):
        icon, verb = REACTIONS[command]
        target = self._target_name(args)
        player["xp"] = int(player.get("xp") or 0) + 1
        if target != "the group" and target != member:
            other = self._player(state, target)
            other["bond"] = int(other.get("bond") or 0) + 1
        return self._ok(
            command, f"{icon} @{member} {verb} @{target}",
            {"reaction": command, "target": target,
             "xp": player["xp"]})

    # ── facts / quotes ───────────────────────────────────────
    def _pool(self, command, pool, member, now, icon):
        pick = pool[int(now // 86400 + self._roll(member, command)
                        * len(pool)) % len(pool)]
        return self._ok(command, f"{icon} {pick}",
                        {"text": pick})

    def _cmd_quoteofday(self, state, player, member, args, *,
                        role, now):
        return self._pool("quoteofday", QUOTES, member, now,
                          "📜")

    def _cmd_devjoke(self, state, player, member, args, *,
                     role, now):
        return self._pool("devjoke", DEVJOKES, member, now,
                          "🤣")

    def _cmd_mathfact(self, state, player, member, args, *,
                      role, now):
        return self._pool("mathfact", MATHFACTS, member, now,
                          "🧮")

    def _cmd_sciencefact(self, state, player, member, args, *,
                         role, now):
        return self._pool("sciencefact", SCIENCEFACTS, member,
                          now, "🔬")

    def _cmd_animuquote(self, state, player, member, args, *,
                        role, now):
        return self._pool("animuquote", ANIMUQUOTES, member,
                          now, "🌸")

    def _cmd_shayari(self, state, player, member, args, *,
                     role, now):
        return self._pool("shayari", SHAYARI, member, now, "🌹")

    def _cmd_roseday(self, state, player, member, args, *,
                     role, now):
        target = self._target_name(args)
        return self._ok(
            "roseday", f"🌹 Rose Day — @{member} sends a rose "
            f"to @{target}",
            {"target": target})

    def _cmd_coffee(self, state, player, member, args, *,
                    role, now):
        target = self._target_name(args)
        return self._ok("coffee",
                        f"☕ @{member} brews coffee for @{target}",
                        {"target": target})

    def _cmd_adv(self, state, player, member, args, *, role,
                 now):
        tips = ["Diversify: land + stocks + a job beats one "
                "bet.", "Keep bait money in wallet, wealth in "
                "bank/safe.", "Rumours move shop prices — "
                "buy before the surge."]
        pick = tips[int(self._roll(member, now, "adv")
                        * len(tips)) % len(tips)]
        return self._ok("adv", f"💡 {pick}", {"advice": pick})

    def _cmd_boooooooot(self, state, player, member, args, *,
                        role, now):
        return self._ok(
            "boooooooot", "🤖 Devon alive, ungated, "
            f"{len(FLOOR_COMMANDS)} floor commands · .help",
            {"alive": True, "commands": len(FLOOR_COMMANDS)})

    def _cmd_alive(self, state, player, member, args, *, role,
                   now):
        return self._ok(
            "alive", "✅ Devon alive — season "
            f"{state.get('season', 3)}, "
            f"{len(state['players'])} citizens, "
            f"{len(FLOOR_COMMANDS)} floor commands",
            {"alive": True, "commands": len(FLOOR_COMMANDS),
             "citizens": len(state["players"]),
             "season": state.get("season", 3)})

    def _cmd_speed(self, state, player, member, args, *, role,
                   now):
        return self._ok(
            "speed", "⚡ Floor dispatch local — sub-second, "
            "state file per tenant",
            {"commands": len(FLOOR_COMMANDS)})

    def _cmd_waste(self, state, player, member, args, *, role,
                   now):
        amount = _amount(args[0]) if args else None
        if not amount or amount <= 0:
            return self._no("waste", "usage: .waste 5000")
        if player["wallet"] < amount:
            return self._no("waste", "insufficient wallet")
        player["wallet"] -= amount
        state["council_pool"] = int(
            state.get("council_pool") or 0) + amount
        return self._ok(
            "waste", f"🗑️ Wasted ₦{amount:,} — council pool "
            "thanks you",
            {"amount": amount, "wallet": player["wallet"]})

    # ── utilities economy ────────────────────────────────────
    def _cmd_addcash(self, state, player, member, args, *,
                     role, now):
        denied = self._admin_only("addcash", role)
        if denied:
            return denied
        target = self._target_name(args, member)
        amount = _amount(args[1]) if len(args) > 1 else \
            _amount(args[0]) if args else None
        if len(args) == 1:
            target = member
        if not amount or amount <= 0:
            return self._no("addcash",
                            "usage: .addcash @user 5000")
        other = self._player(state, target)
        other["wallet"] += amount
        return self._ok("addcash",
                        f"🪙 +₦{amount:,} to @{target}",
                        {"amount": amount, "member": target,
                         "wallet": other["wallet"]})

    def _cmd_givecash(self, state, player, member, args, *,
                      role, now):
        out = self._cmd_transfer(state, player, member, args,
                                 role=role, now=now)
        out["command"] = "givecash"
        return out

    def _cmd_reward(self, state, player, member, args, *,
                    role, now):
        denied = self._admin_only("reward", role)
        if denied:
            return denied
        return self._cmd_addcash(state, player, member, args,
                                 role=role, now=now) | {
                                     "command": "reward"}

    def _cmd_bountydrop(self, state, player, member, args, *,
                        role, now):
        amount = _amount(args[0]) if args else None
        if not amount or amount <= 0:
            return self._no("bountydrop",
                            "usage: .bountydrop 20000")
        if player["wallet"] < amount:
            return self._no("bountydrop", "insufficient wallet")
        player["wallet"] -= amount
        state["bounty_pool"] = int(
            state.get("bounty_pool") or 0) + amount
        return self._ok(
            "bountydrop", f"🎯 Bounty dropped ₦{amount:,} — "
            f"pool ₦{state['bounty_pool']:,} · .claimbounty",
            {"pool": state["bounty_pool"], "amount": amount})

    def _cmd_claimbounty(self, state, player, member, args, *,
                         role, now):
        pool = int(state.get("bounty_pool") or 0)
        if pool <= 0:
            return self._no("claimbounty", "no bounty active")
        state["bounty_pool"] = 0
        player["wallet"] += pool
        return self._ok("claimbounty",
                        f"🎯 Claimed bounty ₦{pool:,} · wallet "
                        f"₦{player['wallet']:,}",
                        {"amount": pool,
                         "wallet": player["wallet"]})

    def _jackpot_pool(self, state):
        return int(state.get("jackpot_pool") or 1_000_000)

    def _cmd_megajackpot(self, state, player, member, args, *,
                         role, now):
        pool = self._jackpot_pool(state)
        return self._ok(
            "megajackpot", f"🎰 Mega jackpot ₦{pool:,} — "
            ".claimjackpot 10000 to enter (ungated)",
            {"pool": pool})

    def _cmd_claimjackpot(self, state, player, member, args, *,
                          role, now):
        entry = _amount(args[0]) if args else 10000
        if not entry or entry <= 0:
            return self._no("claimjackpot",
                            "usage: .claimjackpot 10000")
        if player["wallet"] < entry:
            return self._no("claimjackpot",
                            "insufficient wallet")
        player["wallet"] -= entry
        pool = self._jackpot_pool(state) + entry
        won = self._roll(member, now, entry) < entry / pool * 5
        prize = pool if won else 0
        state["jackpot_pool"] = 1_000_000 if won else pool
        player["wallet"] += prize
        return self._ok(
            "claimjackpot",
            (f"🎰 JACKPOT ₦{prize:,}!" if won else
             f"🎰 No jackpot — pool now ₦{pool:,}"),
            {"won": won, "prize": prize,
             "pool": state["jackpot_pool"],
             "wallet": player["wallet"]})

    # ── wave10 slots (beat Septorch 3-message flow) ──────────
    _SLOT_MIN, _SLOT_MAX = 100, 1_000_000

    def _slots_menu(self, bet):
        return _menu("🎰 Devon Slots", [
            {"id": f"floor:slots:{bet}",
             "label": f"🎰 Spin Again ₦{bet:,}",
             "blurb": "Same bet, one edited message"},
            {"id": "floor:forbeslist", "label": "🏆 Forbes",
             "blurb": "Richest citizens"},
            {"id": "floor:slotodds", "label": "📊 Odds",
             "blurb": "Payout table + RTP disclosed"}])

    def _cmd_slotodds(self, state, player, member, args, *,
                      role, now):
        from .casino import SLOT_SYMBOLS, slot_rtp
        rtp = slot_rtp()
        pool = self._jackpot_pool(state)
        lines = ["🎰 DEVON SLOTS — odds disclosed, no hidden edge",
                 f"Bet ₦{self._SLOT_MIN:,}–₦{self._SLOT_MAX:,}"]
        total = sum(w for _, w, _ in SLOT_SYMBOLS)
        for sym, weight, pay in SLOT_SYMBOLS:
            lines.append(
                f"{sym}{sym}{sym} pays {pay}x · "
                f"chance {(weight / total) ** 3 * 100:.3f}%")
        lines += [
            "Premium pair (🔔🍫💎👑) returns stake",
            f"👑👑👑 also wins progressive jackpot ₦{pool:,} "
            "(2% of every stake feeds it)",
            "Win streak 3+ adds +10% payout, disclosed",
            f"RTP {rtp['total_rtp_pct']}% (base "
            f"{rtp['base_rtp_pct']}% + jackpot "
            f"{rtp['jackpot_contribution_pct']}%) · house edge "
            f"{rtp['house_edge_pct']}%",
            "Spin: .slots 10000 · tap Spin Again below"]
        return self._ok("slotodds", "\n".join(lines),
                        {"rtp": rtp, "jackpot_pool": pool,
                         "min_bet": self._SLOT_MIN,
                         "max_bet": self._SLOT_MAX},
                        menu=self._slots_menu(10000))

    def _cmd_slots(self, state, player, member, args, *, role,
                   now):
        from .casino import SLOT_SYMBOLS
        bet = _amount(args[0]) if args else None
        if not bet or not (self._SLOT_MIN <= bet
                           <= self._SLOT_MAX):
            return self._no(
                "slots",
                f"🎰 Usage: .slots <{self._SLOT_MIN:,}-"
                f"{self._SLOT_MAX:,}> · Min Bet: "
                f"₦{self._SLOT_MIN:,} · Max Bet: "
                f"₦{self._SLOT_MAX:,}\n"
                "Example: .slots 10000 · odds: .slotodds",
                menu=self._slots_menu(10000))
        if player["wallet"] < bet:
            return self._no(
                "slots",
                f"🎰 Insufficient wallet ₦{player['wallet']:,} "
                f"for ₦{bet:,} spin — .daily / .work / .beg",
                menu=self._slots_menu(
                    max(self._SLOT_MIN,
                        min(bet, player["wallet"]))))
        player["slot_spins"] = int(
            player.get("slot_spins") or 0) + 1
        seq = player["slot_spins"]
        total = sum(w for _, w, _ in SLOT_SYMBOLS)
        reels = []
        for block in range(3):
            pick = self._roll(member, "slots", seq, bet,
                              block) * total
            acc = 0
            for sym, weight, _pay in SLOT_SYMBOLS:
                acc += weight
                if pick < acc:
                    reels.append(sym)
                    break
        pool = self._jackpot_pool(state) + bet * 2 // 100
        payout, kind, jackpot_won = 0, "No Match", 0
        if reels[0] == reels[1] == reels[2]:
            pay = next(p for s, _, p in SLOT_SYMBOLS
                       if s == reels[0])
            payout, kind = bet * pay, f"Triple {reels[0]}"
            if reels[0] == "👑":
                jackpot_won, payout = pool, payout + pool
                kind = "JACKPOT 👑👑👑"
        elif len(set(reels)) == 2 and max(
                set(reels), key=reels.count) in (
                "🔔", "🍫", "💎", "👑"):
            payout, kind = bet, "Premium Pair"
        near_miss = bool(
            not payout and len(set(reels)) == 2)
        streak = int(player.get("slot_streak") or 0)
        streak = streak + 1 if payout > bet else (
            streak if payout == bet else 0)
        bonus = int(payout * 0.10) if streak >= 3 \
            and payout > bet else 0
        payout += bonus
        player["slot_streak"] = streak
        player["wallet"] += payout - bet
        state["jackpot_pool"] = 1_000_000 if jackpot_won \
            else pool
        net = payout - bet
        outcome = ("JACKPOT" if jackpot_won else
                   "WIN" if net > 0 else
                   "PUSH" if net == 0 else "SPIN LOST")
        spin_syms = [s for s, _, _ in SLOT_SYMBOLS]
        frames = []
        for step in range(3):
            shown = [reels[i] if i < step else
                     spin_syms[int(self._roll(
                         member, "slotframe", seq, step, i)
                         * len(spin_syms))]
                     for i in range(3)]
            frames.append({
                "step": step, "reels": shown,
                "text": f"🎰 {' | '.join(shown)} "
                        f"{'·' * (step + 1)} spinning"})
        card = {
            "title": "🎰 DEVON SLOTS", "outcome": outcome,
            "kind": kind, "reels": reels, "wager": bet,
            "payout": payout, "net": net,
            "balance": player["wallet"],
            "jackpot_pool": state["jackpot_pool"],
            "jackpot_won": jackpot_won,
            "near_miss": near_miss, "streak": streak,
            "streak_bonus": bonus}
        frames.append({"step": 3, "reels": reels,
                       "text": f"🎰 {' | '.join(reels)} — "
                               f"{outcome}"})
        reply = "\n".join([
            f"🎰 *DEVON SLOTS* · {outcome}",
            f"[ {' | '.join(reels)} ]",
            (f"💸 +₦{net:,} won" if net > 0 else
             "↩️ Stake returned" if net == 0 else
             f"💸 -₦{bet:,} lost"
             + (" · so close — pair, third reel away"
                if near_miss else "")),
            f"Outcome: {kind} · Wager ₦{bet:,}",
            f"Pocket Balance: ₦{player['wallet']:,}",
            f"🏆 Jackpot pool ₦{state['jackpot_pool']:,}"
            + (f" · streak {streak} (+10% bonus "
               f"₦{bonus:,})" if bonus else
               f" · win streak {streak}"),
            ".slots 10000 · .slotodds · .forbeslist"])
        return self._ok(
            "slots", reply,
            {"bet": bet, "reels": reels, "kind": kind,
             "payout": payout, "net": net,
             "wallet": player["wallet"],
             "jackpot_pool": state["jackpot_pool"],
             "jackpot_won": jackpot_won,
             "near_miss": near_miss, "streak": streak,
             "streak_bonus": bonus, "card": card,
             "frames": frames, "messages": 1,
             "edit_in_place": True,
             "animation": "edit_sequence"},
            menu=self._slots_menu(bet))

    def _cmd_buyvip(self, state, player, member, args, *,
                    role, now):
        cost = 500000
        if player.get("vip"):
            return self._ok("buyvip", "👑 Already VIP",
                            {"vip": True})
        if player["wallet"] < cost:
            return self._no(
                "buyvip", f"👑 VIP ₦{cost:,} — wallet "
                f"₦{player['wallet']:,}")
        player["wallet"] -= cost
        player["vip"] = True
        return self._ok(
            "buyvip", "👑 VIP unlocked — no 💎 gate, coins "
            "only, everything stays ungated for all · "
            "benefits: daily +25%, work +15%, shop -10%, "
            "rent/heist +10% (stacks with tier)",
            {"vip": True, "cost": cost,
             "benefits": self._benefits(player),
             "wallet": player["wallet"]})

    def _cmd_tier(self, state, player, member, args, *, role,
                  now):
        worth = self._networth(player)
        tier = self._tier_name(player)
        benefits = self._benefits(player)
        return self._ok(
            "tier", f"🏅 Tier {tier} · net worth ₦{worth:,}"
            + (" · 👑 VIP" if player.get("vip") else "")
            + f" · benefits daily +{benefits['daily_bonus_pct']}%"
              f" work +{benefits['work_bonus_pct']}%"
              f" shop -{benefits['shop_discount_pct']}%"
              f" rent +{benefits['rent_bonus_pct']}%",
            {"tier": tier, "networth": worth,
             "benefits": benefits,
             "vip": bool(player.get("vip"))})

    def _cmd_cap(self, state, player, member, args, *, role,
                 now):
        cap = int(player.get("daily_cap") or 0)
        return self._ok(
            "cap", "🧢 Daily earn cap: "
            + (f"₦{cap:,}" if cap else "unlimited (default)"),
            {"daily_cap": cap or None})

    def _cmd_dailycap(self, state, player, member, args, *,
                      role, now):
        denied = self._admin_only("dailycap", role)
        if denied:
            return denied
        amount = _amount(args[0]) if args else None
        if amount is None:
            return self._no("dailycap",
                            "usage: .dailycap 100000 (0=off)")
        player["daily_cap"] = amount
        return self._ok(
            "dailycap", "🧢 Daily cap "
            + (f"₦{amount:,}" if amount else "off — unlimited"),
            {"daily_cap": amount or None})

    def _cmd_forbeslist(self, state, player, member, args, *,
                        role, now):
        rows = self._board_rows(state)[:10]
        return self._ok(
            "forbeslist", "💰 Forbes list\n" + "\n".join(
                f"{i}. @{r['member']} ₦{r['networth']:,}"
                for i, r in enumerate(rows, 1)),
            {"board": rows})

    def _cmd_globallb(self, state, player, member, args, *,
                      role, now):
        rows = []
        for path in self.data_dir.glob("*/floor.json"):
            try:
                data = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            for name, p in (data.get("players") or {}).items():
                if p.get("lowkey"):
                    continue
                rows.append({
                    "member": name,
                    "networth": int(p.get("wallet") or 0)
                    + int(p.get("bank") or 0)
                    + int(p.get("safe") or 0)})
        if not rows:
            rows = self._board_rows(state)
        rows.sort(key=lambda r: -r["networth"])
        rows = rows[:10]
        return self._ok(
            "globallb", "🌍 Global leaderboard\n" + "\n".join(
                f"{i}. @{r['member']} ₦{r['networth']:,}"
                for i, r in enumerate(rows, 1)),
            {"board": rows})

    def _cmd_ref(self, state, player, member, args, *, role,
                 now):
        code = "REF-" + hashlib.sha256(
            member.encode()).hexdigest()[:8].upper()
        player["ref_code"] = code
        return self._ok(
            "ref", f"🔗 Your invite code {code} — friends "
            ".invitebonus <code> for ₦5,000, you earn ₦2,500",
            {"code": code})

    def _cmd_invitebonus(self, state, player, member, args, *,
                         role, now):
        code = args[0].upper() if args else ""
        owner = next((n for n, p in state["players"].items()
                      if p.get("ref_code") == code
                      or code == "REF-" + hashlib.sha256(
                          n.encode()).hexdigest()[:8].upper()),
                     None)
        if not owner or owner == member:
            return self._no("invitebonus",
                            "unknown invite code")
        if player.get("invite_claimed"):
            return self._no("invitebonus",
                            "invite bonus already claimed")
        player["invite_claimed"] = True
        player["wallet"] += 5000
        state["players"][owner]["wallet"] += 2500
        return self._ok(
            "invitebonus", f"🎁 +₦5,000 (invited by @{owner}, "
            "they earn ₦2,500)",
            {"amount": 5000, "inviter": owner,
             "wallet": player["wallet"]})

    def _cmd_kingmaker(self, state, player, member, args, *,
                       role, now):
        target = self._target_name(args, "")
        if not target:
            return self._no("kingmaker",
                            "usage: .kingmaker @user")
        votes = state.setdefault("kingmaker", {})
        backers = votes.setdefault(target, [])
        if member not in backers:
            backers.append(member)
        return self._ok(
            "kingmaker", f"👑 @{target} kingmaker votes: "
            f"{len(backers)}",
            {"candidate": target, "votes": len(backers)})

    def _cmd_kingmakers(self, state, player, member, args, *,
                        role, now):
        votes = state.get("kingmaker") or {}
        rows = sorted(
            ({"candidate": k, "votes": len(v)}
             for k, v in votes.items()),
            key=lambda r: -r["votes"])
        return self._ok(
            "kingmakers", "👑 Kingmakers\n" + ("\n".join(
                f"• @{r['candidate']} {r['votes']}"
                for r in rows) or "none yet"),
            {"board": rows})

    def _cmd_confirm(self, state, player, member, args, *,
                     role, now):
        pending = player.get("pending_action")
        if not pending:
            return self._no("confirm", "nothing to confirm")
        player["pending_action"] = None
        return self._ok(
            "confirm", f"✅ Confirmed: {pending}",
            {"confirmed": pending})

    def _cmd_cancel(self, state, player, member, args, *,
                    role, now):
        pending = player.get("pending_action")
        player["pending_action"] = None
        player["pending_game"] = {}
        return self._ok(
            "cancel", f"🚫 Cancelled: {pending or 'pending game'}",
            {"cancelled": pending})

    # ── schedules / owner ────────────────────────────────────
    def _cmd_schedule(self, state, player, member, args, *,
                      role, now):
        if len(args) < 2:
            return self._no(
                "schedule", "usage: .schedule 09:00 daily "
                "standup")
        when = args[0]
        if not re.match(r"^\d{1,2}:\d{2}$", when):
            return self._no("schedule", "time as HH:MM")
        items = player.setdefault("schedules", [])
        items.append({"time": when,
                      "text": " ".join(args[1:])})
        return self._ok(
            "schedule", f"⏰ Scheduled {when} — "
            f"{' '.join(args[1:])}",
            {"schedules": len(items)})

    def _cmd_myschedules(self, state, player, member, args, *,
                         role, now):
        items = list(player.get("schedules") or [])
        return self._ok(
            "myschedules", "⏰ Schedules\n" + ("\n".join(
                f"{i}. {s['time']} {s['text']}"
                for i, s in enumerate(items, 1)) or "none"),
            {"schedules": items})

    def _cmd_unschedule(self, state, player, member, args, *,
                        role, now):
        items = player.setdefault("schedules", [])
        idx = _amount(args[0]) if args else None
        if not idx or not 1 <= idx <= len(items):
            return self._no("unschedule",
                            "usage: .unschedule <number>")
        removed = items.pop(idx - 1)
        return self._ok(
            "unschedule", f"🗑️ Removed {removed['time']} "
            f"{removed['text']}",
            {"schedules": len(items)})

    def _owner_toggle(self, state, command, args, role, key,
                      label):
        denied = self._admin_only(command, role)
        if denied:
            return denied
        verb = args[0].lower() if args else "status"
        if verb in ("on", "off"):
            state[key] = verb == "on"
        elif verb not in ("status",):
            state[key] = " ".join(args)
        return self._ok(
            command, f"{label}: {state.get(key)}",
            {"enabled": state.get(key) is True,
             "value": state.get(key)})

    def _cmd_fakemode(self, state, player, member, args, *,
                      role, now):
        return self._owner_toggle(state, "fakemode", args,
                                  role, "fakemode",
                                  "🎭 Fake mode")

    def _cmd_switchfake(self, state, player, member, args, *,
                        role, now):
        return self._owner_toggle(state, "switchfake", args,
                                  role, "fakemode",
                                  "🎭 Fake mode")

    def _cmd_stealthsend(self, state, player, member, args, *,
                         role, now):
        denied = self._admin_only("stealthsend", role)
        if denied:
            return denied
        text = " ".join(args).strip()
        if not text:
            return self._no("stealthsend",
                            "usage: .stealthsend <text>")
        qid = self._bridge_enqueue(
            state, "stealthsend", {"text": text}, member, now)
        return self._ok(
            "stealthsend", "🥷 Stealth send queued "
            f"(receipt {qid}, audit-logged)",
            {"queued": True, "chars": len(text),
             "queue_id": qid})

    def _cmd_setchannel(self, state, player, member, args, *,
                        role, now):
        return self._owner_toggle(state, "setchannel", args,
                                  role, "channel",
                                  "📢 Channel")

    def _cmd_targetregion(self, state, player, member, args, *,
                          role, now):
        return self._owner_toggle(state, "targetregion", args,
                                  role, "target_region",
                                  "🎯 Target region")

    def _cmd_stsexclude(self, state, player, member, args, *,
                        role, now):
        denied = self._admin_only("stsexclude", role)
        if denied:
            return denied
        excluded = state.setdefault("sts_excluded", [])
        for name in args:
            if name.lstrip("@") not in excluded:
                excluded.append(name.lstrip("@"))
        return self._ok("stsexclude",
                        f"🚫 STS excluded: {', '.join(excluded)}",
                        {"excluded": list(excluded)})

    def _cmd_stsinclude(self, state, player, member, args, *,
                        role, now):
        denied = self._admin_only("stsinclude", role)
        if denied:
            return denied
        excluded = state.setdefault("sts_excluded", [])
        for name in args:
            if name.lstrip("@") in excluded:
                excluded.remove(name.lstrip("@"))
        return self._ok("stsinclude",
                        f"✅ STS excluded: "
                        f"{', '.join(excluded) or 'none'}",
                        {"excluded": list(excluded)})

    def _cmd_groupstatus(self, state, player, member, args, *,
                         role, now):
        if args:
            denied = self._admin_only("groupstatus", role)
            if denied:
                return denied
            state["group_status"] = " ".join(args)
        return self._ok(
            "groupstatus", "📌 Group status: "
            f"{state.get('group_status') or 'not set'}",
            {"status": state.get("group_status")})

    def _cmd_savestatus(self, state, player, member, args, *,
                        role, now):
        saved = player.setdefault("saved_status", [])
        text = " ".join(args).strip()
        if text:
            saved.append(text)
        return self._ok(
            "savestatus", f"💾 Saved statuses: {len(saved)}"
            + (f" · latest: {saved[-1]}" if saved else ""),
            {"count": len(saved)})

    def _cmd_sniff(self, state, player, member, args, *, role,
                   now):
        players = state["players"]
        richest = max(players.items(),
                      key=lambda kv: self._networth(kv[1]),
                      default=(None, {}))
        return self._ok(
            "sniff", f"👃 Group sniff: {len(players)} citizens"
            f" · council pool ₦{int(state.get('council_pool') or 0):,}"
            f" · richest @{richest[0]}"
            f" · antigames {bool(state.get('antigames'))}"
            f" · antibadword {bool(state.get('antibadword'))}",
            {"citizens": len(players),
             "council_pool": int(state.get("council_pool")
                                 or 0),
             "richest": richest[0]})

    def _cmd_torchvoice(self, state, player, member, args, *,
                        role, now):
        voices = player.setdefault("voices", [])
        if args and args[0].lower() == "add" and len(args) > 1:
            voices.append(" ".join(args[1:]))
            return self._ok("torchvoice",
                            f"🎙️ Voice profile saved "
                            f"({len(voices)})",
                            {"voices": list(voices)})
        return self._ok(
            "torchvoice", "🎙️ Torch voices: "
            + (", ".join(voices) or "none")
            + " · .torchvoice add <name>",
            {"voices": list(voices)})

    def _cmd_delvoice(self, state, player, member, args, *,
                      role, now):
        voices = player.setdefault("voices", [])
        name = " ".join(args)
        if name in voices:
            voices.remove(name)
        elif voices:
            voices.pop()
        return self._ok("delvoice",
                        f"🗑️ Voices left: {len(voices)}",
                        {"voices": list(voices)})

    def _cmd_vo(self, state, player, member, args, *, role,
                now):
        text = " ".join(args).strip()
        if not text:
            return self._no("vo", "usage: .vo <secret text>")
        code = hashlib.sha256(
            f"{member}:{now}:{text}".encode()
        ).hexdigest()[:10]
        state.setdefault("view_once", {})[code] = {
            "text": text, "by": member, "at": now}
        return self._ok(
            "vo", f"👁️ View-once sealed — share code {code}, "
            ".rvo <code> reveals once then burns",
            {"code": code})

    def _cmd_rvo(self, state, player, member, args, *, role,
                 now):
        code = args[0] if args else ""
        vault = state.setdefault("view_once", {})
        entry = vault.pop(code, None)
        if not entry:
            return self._no(
                "rvo", "👁️ Gone — already viewed or unknown "
                "code")
        return self._ok(
            "rvo", f"👁️ {entry['text']}\n(burned after view)",
            {"by": entry["by"], "burned": True})

    # ── scores / settlement ──────────────────────────────────
    def _score(self, match_id):
        if self._score_fn is None:
            match = next((m for m in MATCHES
                          if m["id"] == str(match_id).upper()),
                         None)
            query = match["home"] if match else str(match_id)
            got = self._feed("livescore", query)
            if got and got.get("home") is not None:
                return got
            return None
        try:
            out = self._score_fn(match_id)
        except Exception:  # noqa: BLE001
            return None
        return out if isinstance(out, dict) else None

    def _cmd_livescore(self, state, player, member, args, *,
                       role, now):
        mid = args[0].upper() if args else ""
        match = next((m for m in MATCHES if m["id"] == mid),
                     None)
        score = self._score(mid) if mid else None
        if score is None and args and not match:
            got = self._feed("livescore", " ".join(args))
            if got and got.get("home") is not None:
                score, mid = got, " ".join(args)
        if score is None:
            return self._dead(
                "livescore", f"Live score {mid or ''} "
                "(no 💎 gate — feed just not connected)")
        label = (f"{match['home']} vs {match['away']}"
                 if match else mid)
        return self._ok(
            "livescore", f"⚽ {label}: {score.get('home')}-"
            f"{score.get('away')} ({score.get('status', '')})",
            {"match": mid, **score})

    def _cmd_livematch(self, state, player, member, args, *,
                       role, now):
        out = self._cmd_livescore(state, player, member, args,
                                  role=role, now=now)
        out["command"] = "livematch"
        return out

    def _cmd_score(self, state, player, member, args, *, role,
                   now):
        out = self._cmd_livescore(state, player, member, args,
                                  role=role, now=now)
        out["command"] = "score"
        return out

    def _cmd_scores(self, state, player, member, args, *,
                    role, now):
        lines, got = [], {}
        for m in MATCHES:
            score = self._score(m["id"])
            if score:
                got[m["id"]] = score
                lines.append(f"• {m['id']} {m['home']} "
                             f"{score.get('home')}-"
                             f"{score.get('away')} "
                             f"{m['away']}")
        if not got:
            return self._dead("scores", "Live scores")
        return self._ok("scores", "⚽ Scores\n"
                        + "\n".join(lines), {"scores": got})

    def _cmd_nextmatch(self, state, player, member, args, *,
                       role, now):
        match = MATCHES[int(now // 86400) % len(MATCHES)]
        return self._ok(
            "nextmatch", f"⚽ Next: {match['id']} "
            f"{match['home']} vs {match['away']} — .odds / "
            ".matchbet (fixture from Devon book, labelled)",
            {"match": match})

    def _cmd_settlematch(self, state, player, member, args, *,
                         role, now):
        mid = args[0].upper() if args else ""
        score = self._score(mid) if mid else None
        if score is None:
            return self._dead(
                "settlematch", f"Result for {mid} — bets stay "
                "open, nothing invented")
        if str(score.get("status", "")).upper() not in (
                "FT", "FULLTIME", "FINISHED"):
            return self._no(
                "settlematch", f"⏳ {mid} not finished "
                f"({score.get('status')}) — bets stay open")
        home, away = int(score["home"]), int(score["away"])
        result = "1" if home > away else "2" if away > home \
            else "X"
        paid = settled = 0
        for _name, p in state["players"].items():
            for bet in p.get("bets") or []:
                if bet.get("match") == mid and \
                        bet.get("status") == "open":
                    bet["status"] = "settled"
                    bet["result"] = result
                    settled += 1
                    if bet.get("pick") == result:
                        p["wallet"] += int(bet["potential"])
                        paid += int(bet["potential"])
        return self._ok(
            "settlematch",
            f"⚽ {mid} {home}-{away} result {result} — "
            f"{settled} bets settled, ₦{paid:,} paid",
            {"match": mid, "result": result, "paid": paid,
             "settled": settled})

    # ── season / leave / play ────────────────────────────────
    def _cmd_leave(self, state, player, member, args, *, role,
                   now):
        # Devon anti-pattern fix: leaving never deletes data.
        player["dormant"] = True
        player["dormant_since"] = now
        return self._ok(
            "leave", "🌙 Dormant, not deleted — wallet, land, "
            "family and history persist. Rejoin any time and "
            "resume exactly here. (Council of Six Flames "
            "Elders exempt from dormancy.)",
            {"dormant": True,
             "networth": self._networth(player)})

    def _cmd_season(self, state, player, member, args, *,
                    role, now):
        verb = args[0].lower() if args else "status"
        season = int(state.get("season") or 3)
        if verb == "restart":
            denied = self._admin_only("season", role)
            if denied:
                return denied
            archive = state.setdefault("season_archive", [])
            archive.append({
                "season": season, "at": now,
                "citizens": len(state["players"]),
                "council_pool": int(
                    state.get("council_pool") or 0),
                "board": self._board_rows(state)[:10]})
            state["season"] = season + 1
            return self._ok(
                "season", f"🔥 Season {season} archived "
                f"(not wiped) — Season {season + 1} begins, "
                "every citizen keeps their data",
                {"season": season + 1, "archived": season})
        return self._ok(
            "season", f"🔥 Season {season} — register ₦2,500, "
            "placed in 1 of 6 Nigerian States, unlocks work/"
            "Monopoly/stocks/crypto/clubs/elections",
            {"season": season,
             "citizens": len(state["players"])})

    def _cmd_play(self, state, player, member, args, *, role,
                  now):
        query = " ".join(args).strip()
        if not query:
            return self._no("play", "usage: .play <song>")
        got = self._feed("music", query)
        if not got:
            return self._dead(
                "play", f"Music source for '{query}'")
        return self._ok(
            "play", f"🎵 {got.get('title', query)} — MP3 doc "
            f"{got.get('size_mb', '?')}MB",
            {"query": query, **got})

    def _cmd_hug(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "hug")

    def _cmd_kiss(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "kiss")

    def _cmd_slap(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "slap")

    def _cmd_bite(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "bite")

    def _cmd_pat(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "pat")

    def _cmd_poke(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "poke")

    def _cmd_cuddle(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "cuddle")

    def _cmd_dance(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "dance")

    def _cmd_wave(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "wave")

    def _cmd_wink(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "wink")

    def _cmd_blush(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "blush")

    def _cmd_cry(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "cry")

    def _cmd_happy(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "happy")

    def _cmd_sleep(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "sleep")

    def _cmd_smile(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "smile")

    def _cmd_smug(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "smug")

    def _cmd_stare(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "stare")

    def _cmd_tickle(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "tickle")

    def _cmd_punch(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "punch")

    def _cmd_smack(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "smack")

    def _cmd_compliment(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "compliment")

    def _cmd_flirt(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "flirt")

    def _cmd_glance(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "glance")

    def _cmd_goodnight(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "goodnight")

    def _cmd_insult(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "insult")

    def _cmd_roast(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "roast")

    def _cmd_simp(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "simp")

    def _cmd_stupid(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "stupid")

    def _cmd_cheers(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "cheers")

    def _cmd_bonk(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "bonk")

    def _cmd_bully(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "bully")

    def _cmd_cringe(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "cringe")

    def _cmd_facepalm(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "facepalm")

    def _cmd_feed(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "feed")

    def _cmd_handhold(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "handhold")

    def _cmd_highfive(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "highfive")

    def _cmd_kill(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "kill")

    def _cmd_lick(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "lick")

    def _cmd_nom(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "nom")

    def _cmd_pout(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "pout")

    def _cmd_yeet(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "yeet")

    def _cmd_awoo(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "awoo")

    def _cmd_baka(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "baka")

    def _cmd_wasted(self, state, player, member, args, *, role,
                 now):
        return self._reaction(state, player, member, args, now,
                              "wasted")

    # ── wave7: bridge queue / anti shapes ────────────────────
    def _bridge_enqueue(self, state, action, payload, member,
                        now):
        queue = state.setdefault("bridge_queue", [])
        qid = "BQ-" + hashlib.sha256(
            f"{action}:{member}:{now}:{len(queue)}".encode()
        ).hexdigest()[:6].upper()
        queue.append({"id": qid, "action": action,
                      "payload": payload, "by": member,
                      "at": now, "status": "queued"})
        return qid

    def _cmd_bridgequeue(self, state, player, member, args, *,
                         role, now):
        queue = state.setdefault("bridge_queue", [])
        verb = args[0].lower() if args else "list"
        if verb in ("ack", "done", "fail") and len(args) > 1:
            denied = self._admin_only("bridgequeue", role)
            if denied:
                return denied
            row = next((r for r in queue
                        if r["id"] == args[1].upper()), None)
            if row is None:
                return self._no("bridgequeue",
                                f"no receipt {args[1]}")
            row["status"] = "done" if verb != "fail" else "failed"
            row["acked_at"] = now
            row["acked_by"] = member
            return self._ok(
                "bridgequeue",
                f"🧾 {row['id']} {row['action']} → "
                f"{row['status']}",
                {"queue_id": row["id"], "status": row["status"]})
        pending = [r for r in queue if r["status"] == "queued"]
        lines = ["🧾 Bridge execution queue "
                 "(purge/clean/del/stealthsend/remove)"]
        lines += [f"• {r['id']} {r['action']} by @{r['by']} "
                  f"{r['status']}" for r in pending] \
            or ["• empty — bridge caught up"]
        return self._ok("bridgequeue", "\n".join(lines),
                        {"queue": pending,
                         "all": list(queue)})

    _ANTI_SHAPES = {
        "anticall": "bridge call_offer event "
                    "{type:call_offer,id,from} -> reject_call "
                    "{cmd:reject_call,call_id,from}",
        "antichannel": "chat id *@newsletter (kind=channel) "
                       "forwards into group deleted + warned",
        "antigroupstatus": "status@broadcast / group-status "
                           "posts from members blocked",
        "antiviewchannel": "view-channel promo links "
                           "(whatsapp.com/channel/*) deleted",
    }

    def _anti(self, state, command, args, role):
        verb = args[0].lower() if args else "status"
        anti = state.setdefault("anti", {})
        if verb in ("on", "off"):
            denied = self._admin_only(command, role)
            if denied:
                return denied
            anti[command] = verb == "on"
        enabled = bool(anti.get(command))
        return self._ok(
            command,
            f"🛡️ {command} {'ON' if enabled else 'OFF'} — "
            f"{self._ANTI_SHAPES[command]}",
            {"enabled": enabled,
             "shape": self._ANTI_SHAPES[command]})

    def _cmd_anticall(self, state, player, member, args, *,
                      role, now):
        return self._anti(state, "anticall", args, role)

    def _cmd_antichannel(self, state, player, member, args, *,
                         role, now):
        return self._anti(state, "antichannel", args, role)

    def _cmd_antigroupstatus(self, state, player, member, args,
                             *, role, now):
        return self._anti(state, "antigroupstatus", args, role)

    def _cmd_antiviewchannel(self, state, player, member, args,
                             *, role, now):
        return self._anti(state, "antiviewchannel", args, role)

    # ── wave7: heist cities / taxes+fines ────────────────────
    def _heist_terms(self, state, player, sid):
        econ = STATES[sid]
        heat = int(player.get("heat") or 0) + int(
            (state.get("clan") or {}).get("heat") or 0)
        bust = 0.30 + heat / 500.0
        if self._patrolling(0) and False:
            bust += 0.15
        bust = min(0.85, max(0.05, bust))
        loot_base = int(250_000 * econ["heist_mult"])
        return {"state": sid, "city": econ["capital"],
                "sector": econ["sector"],
                "heist_mult": econ["heist_mult"],
                "bust_probability": round(bust, 3),
                "heat": heat, "loot_base": loot_base}

    def _cmd_heist(self, state, player, member, args, *, role,
                   now):
        if not args:
            rows = [{"id": f"floor:heist:{c}",
                     "label": f"🏙️ {c.title()}",
                     "blurb": STATES[sid]["hub"]}
                    for c, sid in (("lagos", "lagos"),
                                   ("ibadan", "oyo"),
                                   ("ph", "rivers"),
                                   ("abuja", "fct"),
                                   ("kano", "kano"),
                                   ("enugu", "enugu"))]
            return self._ok(
                "heist",
                "🏙️ Heist terminal — pick a city (36 state "
                "capitals + Lagos/Ibadan/PH): .heist lagos\n"
                "Odds + heat are named before you commit.",
                {"cities": sorted(HEIST_CITIES)},
                menu=_menu("Heist cities", rows))
        city = args[0].lower().replace("-", "").replace("_", "")
        sid = HEIST_CITIES.get(city)
        if sid is None:
            return self._no(
                "heist",
                f"unknown city '{args[0]}' — tap one: lagos, "
                "ibadan, ph, abuja, kano, enugu, or any of the "
                "36 state capitals (.states)")
        terms = self._heist_terms(state, player, sid)
        if self._patrolling(now):
            terms["bust_probability"] = min(
                0.85, terms["bust_probability"] + 0.15)
            terms["patrol"] = True
        commit = len(args) > 1 and args[1].lower() in (
            "go", "confirm", "yes", "start")
        if not commit:
            return self._ok(
                "heist",
                f"🏙️ {terms['city']} ({STATES[sid]['name']}, "
                f"{terms['sector']} x{terms['heist_mult']}) "
                f"heist quote — bust odds "
                f"{terms['bust_probability'] * 100:.0f}%, "
                f"heat {terms['heat']}, loot base "
                f"₦{terms['loot_base']:,}. Nothing committed "
                f"yet — .heist {city} go to run it.",
                {"quote": True, **terms},
                menu=_menu("Heist", [
                    {"id": f"floor:heist:{city}:go",
                     "label": f"💥 Run {terms['city']} heist"},
                    {"id": "floor:heist",
                     "label": "🏙️ Other cities"}]))
        if player["watchlist_until"] > now:
            return self._no(
                "heist", "👁️ FBI watchlist — heists barred, "
                f"{self._fmt_left(player['watchlist_until'] - now)}"
                " left")
        if player["ammo"] <= 0:
            return self._no("heist",
                            "need a gun — .buy gun first")
        player["ammo"] -= 1
        roll = self._roll("cityheist", member, now, sid,
                          player["wallet"])
        clan = state.setdefault("clan", {"heat": 0})
        if roll >= terms["bust_probability"]:
            loot = int(terms["loot_base"]
                       * (1 + self._roll(now, member, sid)))
            _ftr = state.get("federal_tax_rate")
            fed_tax = int(loot * float(
                0.05 if _ftr is None else _ftr))
            player["wallet"] += loot - fed_tax
            state["council_pool"] = int(
                state.get("council_pool") or 0) + fed_tax
            player["heat"] = min(
                100, int(player.get("heat") or 0) + 8)
            clan["heat"] = min(
                100, int(clan.get("heat") or 0) + 5)
            return self._ok(
                "heist",
                f"🏙️ {terms['city']} heist pulled +₦{loot:,} "
                f"(federal tax -₦{fed_tax:,}, bust odds were "
                f"{terms['bust_probability'] * 100:.0f}%, "
                f"heat now {player['heat']})",
                {"busted": False, "loot": loot,
                 "federal_tax": fed_tax, **terms})
        fine = int(terms["loot_base"] * 0.4)
        player["fbi_fines"] = int(
            player.get("fbi_fines") or 0) + fine
        player["heat"] = min(100, int(player.get("heat") or 0)
                             + 20)
        clan["heat"] = min(100, int(clan.get("heat") or 0) + 10)
        player["jailed_until"] = now + 1800
        player["watchlist_until"] = now + 7 * 86400
        return self._ok(
            "heist",
            f"🚨 {terms['city']} heist busted — FBI fine "
            f"₦{fine:,} owed (.taxes clears it, heat drops), "
            f"jail 30m, watchlist 7d, bust odds were "
            f"{terms['bust_probability'] * 100:.0f}%",
            {"busted": True, "fine": fine, **terms})

    def _cmd_taxes(self, state, player, member, args, *, role,
                   now):
        due = int(player["property_tax_due"])
        overdue_days = max(
            0.0, (now - (player["tax_due_since"] or now)) / 86400
            - _TAX_GRACE_DAYS) if due else 0.0
        penalty = int(due * min(0.50, 0.02 * int(overdue_days)))
        fines = int(player.get("fbi_fines") or 0)
        total = due + penalty + fines
        if total <= 0:
            return self._ok(
                "taxes",
                "🧾 Taxes + fines: all clear, nothing owed.",
                {"property_tax": 0, "penalty": 0, "fbi_fines": 0,
                 "total": 0, "paid_wallet": 0, "paid_bank": 0,
                 "heat": int(player.get("heat") or 0)})
        if total > player["wallet"] + player["bank"]:
            return self._no(
                "taxes",
                f"🧾 owed ₦{total:,} (property tax ₦{due:,}"
                + (f" + penalty ₦{penalty:,}" if penalty else "")
                + (f" + FBI fines ₦{fines:,}" if fines else "")
                + f"), wallet+vault "
                f"₦{player['wallet'] + player['bank']:,}")
        paid_wallet = min(player["wallet"], total)
        paid_bank = total - paid_wallet
        player["wallet"] -= paid_wallet
        player["bank"] -= paid_bank
        state["council_pool"] = int(
            state.get("council_pool") or 0) + total
        heat_before = int(player.get("heat") or 0)
        heat_drop = 0
        if fines:
            # paying FBI fines really cools heat: -1 per ₦10k,
            # capped, never below zero
            heat_drop = min(heat_before,
                            max(1, fines // 10000))
            player["heat"] = heat_before - heat_drop
            clan = state.setdefault("clan", {"heat": 0})
            clan["heat"] = max(
                0, int(clan.get("heat") or 0) - heat_drop // 2)
        player["property_tax_due"] = 0
        player["tax_due_since"] = 0.0
        player["fbi_fines"] = 0
        lines = ["🧾 Taxes + fines cleared"]
        if due:
            lines.append(f"🏛️ Property tax ₦{due:,}")
        if penalty:
            lines.append(f"⏰ Late penalty ₦{penalty:,}")
        if fines:
            lines.append(f"🚨 FBI fines ₦{fines:,}")
        if paid_wallet:
            lines.append(f"👛 Wallet -₦{paid_wallet:,}")
        if paid_bank:
            lines.append(f"🏦 Bank vault -₦{paid_bank:,}")
        lines.append(f"💵 Total ₦{total:,} → Council Pool")
        if heat_drop:
            lines.append(f"🌡️ Heat -{heat_drop} "
                         f"(now {player['heat']})")
        return self._ok(
            "taxes", "\n".join(lines),
            {"property_tax": due, "penalty": penalty,
             "fbi_fines": fines, "total": total,
             "paid_wallet": paid_wallet, "paid_bank": paid_bank,
             "heat_drop": heat_drop,
             "heat": int(player.get("heat") or 0),
             "council_pool": state["council_pool"]})

    # ── wave7: apk/mod search + mod-forge ────────────────────
    def _cmd_apk(self, state, player, member, args, *, role,
                 now):
        mod = bool(args and args[-1].lower() == "mod")
        query = " ".join(args[:-1] if mod else args).strip()
        if not query:
            return self._no(
                "apk", "usage: .apk <name> [mod] · .mod <name> "
                "— e.g. .mod spotify")
        got = self._feed("mod" if mod else "apk", query)
        if not got:
            return self._dead(
                "apk", f"{'Mod APK' if mod else 'APK'} source "
                f"for '{query}' — dead/unreachable, not faking "
                "a link")
        lines = [f"📦 {got.get('name', query)}"
                 + (" (MOD)" if got.get("mod") or mod else "")]
        if got.get("version"):
            lines.append(f"🔢 Version {got['version']}")
        if got.get("size"):
            lines.append(f"💾 Size {got['size']}")
        lines.append(f"🌐 Source {got.get('source', 'feed')}")
        if got.get("sha256"):
            lines.append(f"🔐 sha256 {got['sha256'][:32]}…")
        elif got.get("hash_note"):
            lines.append(f"🔐 {got['hash_note']}")
        if got.get("features"):
            lines.append("✨ " + ", ".join(got["features"]))
        if got.get("url"):
            lines.append(f"⬇️ {got['url']}")
        lines.append("Or Devon makes the mod: .modmake <apk>")
        return self._ok("apk", "\n".join(lines),
                        {"query": query, **got},
                        menu=_menu("APK", [
                            {"id": "floor:modmake",
                             "label": "🛠️ Forge mod instead"}]))

    def _cmd_modmake(self, state, player, member, args, *, role,
                     now):
        from .mod_forge import forge_mod
        if not args:
            return self._no(
                "modmake",
                "usage: .modmake <path-or-url.apk> — Devon "
                "inspects, patches premium/ads/licence/"
                "currency where locatable, rebuilds + resigns "
                "with a generated debug keystore, and names "
                "what it could not patch")
        target = args[0]
        src = Path(target)
        if target.startswith(("http://", "https://")):
            import urllib.request
            dest_dir = self.data_dir / "modforge"
            dest_dir.mkdir(parents=True, exist_ok=True)
            src = dest_dir / (hashlib.sha256(
                target.encode()).hexdigest()[:12] + ".apk")
            try:
                req = urllib.request.Request(
                    target, headers={"User-Agent":
                                     "devon-arena/1.0"})
                with urllib.request.urlopen(
                        req, timeout=60) as resp, \
                        open(src, "wb") as fh:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
            except Exception as exc:  # noqa: BLE001
                return self._no(
                    "modmake",
                    f"📡 APK fetch failed ({exc}) — named, "
                    "not faking a mod")
        if not src.exists():
            return self._no(
                "modmake",
                f"APK not found: {target} — upload it, pass a "
                "URL, or .mod <name> to fetch a build first")
        out = src.with_name(src.stem + "-devon-mod.apk")
        receipt = forge_mod(src, out)
        if not receipt.get("ok"):
            return self._no("modmake",
                            f"🛠️ {receipt.get('error')}")
        lines = [f"🛠️ Mod forged: {receipt.get('package') or src.name}"
                 f" v{receipt.get('version_name') or '?'}",
                 f"💾 {receipt['size']:,} bytes · "
                 f"sha256 {receipt['sha256'][:32]}…",
                 f"🔐 Resigned: {receipt['signer']}"]
        lines += [f"✅ {p}" for p in receipt["patched"]]
        lines += [f"⚠️ Unpatchable: {u}"
                  for u in receipt["unpatchable"]]
        lines.append(f"⬇️ {receipt['path']}")
        return self._ok("modmake", "\n".join(lines), receipt)

    # ── wave7: travel terminal ───────────────────────────────
    def _cmd_travel(self, state, player, member, args, *, role,
                    now):
        home = player.get("home_state")
        current = player.get("location_state") or home
        if not args:
            rows = [{"id": f"floor:travel:{sid}",
                     "label": f"✈️ {st['name']}",
                     "blurb": f"{st['hub']} · "
                              + ("free (home)" if sid == home
                                 else "₦2,500")}
                    for sid, st in list(STATES.items())[:10]]
            return self._ok(
                "travel",
                f"🛫 Travel terminal — you are in "
                f"{STATES.get(current, {}).get('name', current)}"
                f" · home {STATES.get(home, {}).get('name', home)}"
                " · domestic ₦2,500, home free · 36 states+FCT\n"
                + " · ".join(
                    f"{sid} ({st['sector']} x{st['work_mult']})"
                    for sid, st in STATES.items()),
                {"location_state": current, "home_state": home,
                 "states": list(STATES)},
                menu=_menu("Travel", rows))
        dest = args[0].lower().replace("-", "").replace("_", "")
        dest = {"abuja": "fct"}.get(dest, dest)
        if dest not in STATES:
            return self._no(
                "travel",
                f"unknown state '{args[0]}' — .travel lists "
                "all 36 + FCT")
        fare = 0 if dest == home else 2500
        if player["wallet"] < fare:
            return self._no("travel",
                            f"domestic fare ₦{fare:,}, wallet "
                            f"₦{player['wallet']:,}")
        player["wallet"] -= fare
        player["location_state"] = dest
        player["location"] = "nigeria"
        econ = STATES[dest]
        return self._ok(
            "travel",
            f"🛬 Landed {econ['capital']}, {econ['name']} — "
            f"{econ['hub']} · work x{econ['work_mult']} land "
            f"x{econ['land_mult']} heist x{econ['heist_mult']}"
            + (" · free (home)" if not fare
               else f" · fare ₦{fare:,}"),
            {"location_state": dest, "fare": fare,
             "state_economy": dict(econ)},
            menu=_menu("Travel", [
                {"id": "floor:work", "label": "🛠️ Work here"},
                {"id": f"floor:heist:{dest}",
                 "label": f"🏙️ Heist {econ['capital']}"},
                {"id": "floor:visa:ghana",
                 "label": "🛂 Visa Ghana"}]))

    # ── wave7: council pool spend governance ─────────────────
    def _cmd_councilspend(self, state, player, member, args, *,
                          role, now):
        verb = args[0].lower() if args else "ledger"
        pool = int(state.get("council_pool") or 0)
        proposals = state.setdefault("council_proposals", [])
        ledger = state.setdefault("council_ledger", [])
        if verb == "propose":
            amount = _amount(args[1]) if len(args) > 1 else None
            purpose = " ".join(args[2:]).strip()
            if not amount or amount <= 0 or not purpose:
                return self._no(
                    "councilspend",
                    ".councilspend propose <amount> <purpose>")
            if amount > pool:
                return self._no(
                    "councilspend",
                    f"pool ₦{pool:,} cannot cover ₦{amount:,}")
            pid = "CSP-" + hashlib.sha256(
                f"{member}:{now}:{amount}:{purpose}".encode()
            ).hexdigest()[:6].upper()
            proposals.append({
                "id": pid, "amount": amount, "purpose": purpose,
                "by": member, "at": now, "status": "open",
                "approvals": []})
            return self._ok(
                "councilspend",
                f"🏛️ Proposal {pid}: ₦{amount:,} for {purpose} "
                f"— needs another citizen: .councilspend "
                f"approve {pid}",
                {"proposal": pid, "amount": amount,
                 "council_pool": pool})
        if verb == "approve" and len(args) > 1:
            pid = args[1].upper()
            prop = next((x for x in proposals
                         if x["id"] == pid), None)
            if prop is None or prop["status"] != "open":
                return self._no("councilspend",
                                f"no open proposal {pid}")
            if prop["by"] == member:
                return self._no(
                    "councilspend",
                    "proposer cannot self-approve — another "
                    "citizen must approve pool spend")
            if prop["amount"] > pool:
                return self._no(
                    "councilspend",
                    f"pool ₦{pool:,} no longer covers "
                    f"₦{prop['amount']:,}")
            prop["approvals"].append(member)
            prop["status"] = "approved"
            state["council_pool"] = pool - prop["amount"]
            ledger.append({
                "id": pid, "amount": prop["amount"],
                "purpose": prop["purpose"], "by": prop["by"],
                "approved_by": member, "at": now,
                "pool_after": state["council_pool"]})
            return self._ok(
                "councilspend",
                f"🏛️ {pid} approved by @{member}: "
                f"₦{prop['amount']:,} for {prop['purpose']} · "
                f"pool ₦{state['council_pool']:,}",
                {"proposal": pid, "spent": prop["amount"],
                 "council_pool": state["council_pool"]})
        if verb == "reject" and len(args) > 1:
            pid = args[1].upper()
            prop = next((x for x in proposals
                         if x["id"] == pid), None)
            if prop is None or prop["status"] != "open":
                return self._no("councilspend",
                                f"no open proposal {pid}")
            prop["status"] = "rejected"
            return self._ok("councilspend",
                            f"🏛️ {pid} rejected",
                            {"proposal": pid,
                             "status": "rejected"})
        open_p = [x for x in proposals if x["status"] == "open"]
        lines = [f"🏛️ Council pool ₦{pool:,} · spend ledger"]
        lines += [f"• {e['id']} ₦{e['amount']:,} {e['purpose']} "
                  f"by @{e['by']} approved @{e['approved_by']}"
                  for e in ledger[-10:]] or ["• no spends yet"]
        lines += [f"🗳️ open {x['id']} ₦{x['amount']:,} "
                  f"{x['purpose']} by @{x['by']}"
                  for x in open_p]
        return self._ok("councilspend", "\n".join(lines),
                        {"council_pool": pool, "ledger": ledger,
                         "open": open_p})

    # ── wave7: plot resale / transfer / upgrade ──────────────
    def _find_plot(self, player, plot_id):
        return next((pl for pl in player["plots"]
                     if pl["id"] == str(plot_id).upper()), None)

    def _plot_value(self, plot):
        base = COUNTRIES[plot["country"]]["plot"]
        struct = STRUCTURES.get(plot.get("structure") or "")
        value = base + (struct["price"] if struct else 0)
        if plot.get("state") in STATES:
            value = int(value * STATES[plot["state"]]
                        ["land_mult"])
        return value

    def _cmd_sellplot(self, state, player, member, args, *,
                      role, now):
        self._ensure_plots(state, player, now)
        if not args:
            return self._no("sellplot", ".sellplot <plot-id>")
        plot = self._find_plot(player, args[0])
        if plot is None:
            return self._no("sellplot",
                            f"plot {args[0].upper()} not yours")
        price = int(self._plot_value(plot) * 0.85)
        player["plots"].remove(plot)
        player["land"][plot["country"]] = max(
            0, int(player["land"].get(plot["country"]) or 0) - 1)
        player["wallet"] += price
        return self._ok(
            "sellplot",
            f"🌍 Sold {plot['id']} to the market for "
            f"₦{price:,} (85% of ₦{self._plot_value(plot):,} "
            "value, structure included)",
            {"plot": plot["id"], "price": price,
             "wallet": player["wallet"]})

    def _cmd_giftplot(self, state, player, member, args, *,
                      role, now):
        self._ensure_plots(state, player, now)
        if len(args) < 2:
            return self._no("giftplot",
                            ".giftplot <plot-id> @user")
        plot = self._find_plot(player, args[0])
        if plot is None:
            return self._no("giftplot",
                            f"plot {args[0].upper()} not yours")
        target_name = args[1].lstrip("@")
        if target_name == member:
            return self._no("giftplot", "that is already yours")
        target = self._player(state, target_name)
        player["plots"].remove(plot)
        player["land"][plot["country"]] = max(
            0, int(player["land"].get(plot["country"]) or 0) - 1)
        target["plots"].append(plot)
        target["land"][plot["country"]] = int(
            target["land"].get(plot["country"]) or 0) + 1
        return self._ok(
            "giftplot",
            f"🎁 Plot {plot['id']} transferred to "
            f"@{target_name} (structure + rent rights move "
            "with it)",
            {"plot": plot["id"], "to": target_name})

    _STRUCT_LADDER = ("kiosk", "bungalow", "duplex",
                      "apartment", "gemmine")

    def _cmd_upgrade(self, state, player, member, args, *, role,
                     now):
        self._ensure_plots(state, player, now)
        if not args:
            return self._no("upgrade", ".upgrade <plot-id>")
        plot = self._find_plot(player, args[0])
        if plot is None:
            return self._no("upgrade",
                            f"plot {args[0].upper()} not yours")
        current = plot.get("structure")
        if not current:
            return self._no(
                "upgrade",
                f"{plot['id']} is empty — .build bungalow "
                f"{plot['id']} first")
        if current not in self._STRUCT_LADDER or \
                current == self._STRUCT_LADDER[-1]:
            return self._no(
                "upgrade",
                f"{plot['id']} {current} is top of the ladder")
        nxt = self._STRUCT_LADDER[
            self._STRUCT_LADDER.index(current) + 1]
        cost = STRUCTURES[nxt]["price"] - \
            STRUCTURES[current]["price"]
        if cost > player["bank"] + player["wallet"]:
            return self._no(
                "upgrade",
                f"upgrade to {STRUCTURES[nxt]['name']} "
                f"₦{cost:,}, vault+wallet "
                f"₦{player['bank'] + player['wallet']:,}")
        paid_bank = min(player["bank"], cost)
        player["bank"] -= paid_bank
        player["wallet"] -= cost - paid_bank
        plot["structure"] = nxt
        return self._ok(
            "upgrade",
            f"🏗️ {plot['id']} upgraded {current} → {nxt} "
            f"({STRUCTURES[nxt]['mult']}x rent) · cost "
            f"₦{cost:,}",
            {"plot": plot["id"], "structure": nxt,
             "cost": cost, "paid_bank": paid_bank,
             "paid_wallet": cost - paid_bank,
             "rent_multiplier": STRUCTURES[nxt]["mult"]})

    # ── wave8: bridge consumer / anti live wiring ────────────
    def bind_bridge(self, executor) -> None:
        """Bind the live bridge executor: callable(action dict)
        -> {"ok": bool, "error": str} (whatsapp adapter verbs:
        message_delete/message_purge/message_clean/send_message/
        reject_call/member_remove)."""
        self._bridge_executor = executor

    _BRIDGE_CMDS = {
        "purge": "message_purge", "clean": "message_clean",
        "delete": "message_delete", "del": "message_delete",
        "stealthsend": "send_message",
        "remove": "member_remove",
    }

    def consume_bridge_queue(self, tenant, executor=None, *,
                             now=None, limit=50):
        """Execute queued purge/clean/del/stealthsend/remove via
        the bridge and ack each receipt done/failed with the
        bridge's own error named.  Failed rows stay retryable
        (attempts counted, dead after 5).  No executor = named
        failure, nothing silently dropped."""
        now = time.time() if now is None else float(now)
        executor = executor or self._bridge_executor
        with self._lock:
            state = self._load(tenant)
            queue = state.setdefault("bridge_queue", [])
            pending = [r for r in queue
                       if r["status"] in ("queued", "failed")
                       and int(r.get("attempts") or 0) < 5]
            if executor is None:
                return {"ok": False, "done": 0, "failed": 0,
                        "pending": len(pending),
                        "error": "no bridge executor bound — "
                                 f"{len(pending)} receipt(s) "
                                 "stay queued, named not dropped"}
            done = failed = 0
            results = []
            for row in pending[:limit]:
                action = {"cmd": self._BRIDGE_CMDS.get(
                              row["action"], row["action"]),
                          "action": row["action"],
                          "chat": tenant,
                          "queue_id": row["id"],
                          **(row.get("payload") or {})}
                row["attempts"] = int(row.get("attempts") or 0) + 1
                try:
                    res = executor(action)
                except Exception as exc:  # noqa: BLE001
                    res = {"ok": False,
                           "error": f"{type(exc).__name__}: {exc}"}
                if isinstance(res, bool):
                    res = {"ok": res}
                if res and res.get("ok"):
                    row["status"] = "done"
                    row["acked_at"] = now
                    row.pop("error", None)
                    if res.get("message_id"):
                        row["message_id"] = res["message_id"]
                    done += 1
                else:
                    row["status"] = "failed"
                    row["error"] = str(
                        (res or {}).get("error")
                        or "bridge refused without a reason")
                    row["acked_at"] = now
                    failed += 1
                results.append({"id": row["id"],
                                "action": row["action"],
                                "status": row["status"],
                                "error": row.get("error")})
            self._save(tenant, state)
            return {"ok": failed == 0, "done": done,
                    "failed": failed, "results": results,
                    "pending": len([r for r in queue
                                    if r["status"] == "queued"])}

    def _cmd_bridgedrain(self, state, player, member, args, *,
                         role, now):
        denied = self._admin_only("bridgedrain", role)
        if denied:
            return denied
        # dispatch already holds state; drain through the same
        # rows so the ack lands in this save
        queue = state.setdefault("bridge_queue", [])
        if self._bridge_executor is None:
            pending = len([r for r in queue
                           if r["status"] == "queued"])
            return self._no(
                "bridgedrain",
                "📡 no bridge executor bound — "
                f"{pending} receipt(s) stay queued, named "
                "not dropped (.bridgequeue lists them)")
        done = failed = 0
        for row in [r for r in queue
                    if r["status"] in ("queued", "failed")
                    and int(r.get("attempts") or 0) < 5]:
            action = {"cmd": self._BRIDGE_CMDS.get(
                          row["action"], row["action"]),
                      "action": row["action"],
                      "chat": row.get("chat"),
                      "queue_id": row["id"],
                      **(row.get("payload") or {})}
            row["attempts"] = int(row.get("attempts") or 0) + 1
            try:
                res = self._bridge_executor(action)
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False,
                       "error": f"{type(exc).__name__}: {exc}"}
            if isinstance(res, bool):
                res = {"ok": res}
            if res and res.get("ok"):
                row["status"] = "done"
                row["acked_at"] = now
                row.pop("error", None)
                done += 1
            else:
                row["status"] = "failed"
                row["error"] = str((res or {}).get("error")
                                   or "bridge refused")
                failed += 1
        return self._ok(
            "bridgedrain",
            f"🧾 Bridge drain: {done} done, {failed} failed "
            "(errors named on receipts, .bridgequeue)",
            {"done": done, "failed": failed})

    def handle_bridge_event(self, tenant, event, *, now=None):
        """Live anti wiring on real bridge shapes (wave8).

        call_offer + anticall -> reject_call via bound executor;
        *@newsletter forward + antichannel, view-channel link +
        antiviewchannel, status@broadcast + antigroupstatus ->
        delete queued (bridge consumer executes) + warn action.
        Ordinary events return None untouched.  Executor refusal
        is named, never a fake reject."""
        now = time.time() if now is None else float(now)
        if not isinstance(event, dict):
            return None
        with self._lock:
            state = self._load(tenant)
            anti = state.setdefault("anti", {})
            etype = str(event.get("type") or "")
            chat = str((event.get("chat") or {}).get("id")
                       or (event.get("key") or {})
                       .get("remoteJid") or tenant)
            sender = str((event.get("from") or {}).get("id")
                         or (event.get("key") or {})
                         .get("participant") or "")
            if etype == "call_offer":
                if not anti.get("anticall"):
                    return None
                action = {"cmd": "reject_call",
                          "call_id": str(event.get("id") or ""),
                          "from": sender, "chat": chat}
                if self._bridge_executor is None:
                    return {"ok": False, "action": "reject_call",
                            "error": "anticall ON but no bridge "
                                     "executor bound — call not "
                                     "rejected, named"}
                try:
                    res = self._bridge_executor(action)
                except Exception as exc:  # noqa: BLE001
                    res = {"ok": False,
                           "error": f"{type(exc).__name__}: {exc}"}
                if isinstance(res, bool):
                    res = {"ok": res}
                if res and res.get("ok"):
                    return {"ok": True, "action": "reject_call",
                            **action}
                return {"ok": False, "action": "reject_call",
                        "error": str((res or {}).get("error")
                                     or "bridge refused "
                                        "reject_call")}
            text = str(event.get("text") or "")
            reason = None
            if sender.endswith("@newsletter") and \
                    anti.get("antichannel"):
                reason = "antichannel: channel forward"
            elif "whatsapp.com/channel/" in text and \
                    anti.get("antiviewchannel"):
                reason = "antiviewchannel: view-channel promo"
            elif (chat == "status@broadcast"
                    or sender == "status@broadcast") and \
                    anti.get("antigroupstatus"):
                reason = "antigroupstatus: status post"
            if reason is None:
                return None
            qid = self._bridge_enqueue(
                state, "delete",
                {"message_id": str(event.get("id") or ""),
                 "chat": chat, "reason": reason},
                sender or "bridge", now)
            self._save(tenant, state)
            return {"ok": True, "action": "delete_warn",
                    "queue_id": qid, "reason": reason,
                    "chat": chat, "from": sender,
                    "warn": f"🛡️ {reason} — message queued "
                            f"for deletion ({qid})"}

    # ── wave8: dashboard + land map ──────────────────────────
    def _cmd_dashboard(self, state, player, member, args, *,
                       role, now):
        self._ensure_plots(state, player, now)
        daily, monopoly = self._plot_daily(player)
        benefits = self._benefits(player)
        worth = self._networth(player)
        pending_bq = len([r for r in
                          state.get("bridge_queue", [])
                          if r["status"] == "queued"])
        result = {
            "wallet": player["wallet"], "bank": player["bank"],
            "vault": player["bank"],
            "safe": player["bank"], "networth": worth,
            "tier": benefits["tier"], "vip": benefits["vip"],
            "benefits": benefits,
            "plots": len(player["plots"]),
            "daily_rent_gross": int(daily),
            "monopoly_sets": monopoly,
            "property_tax_due": player["property_tax_due"],
            "fbi_fines": int(player.get("fbi_fines") or 0),
            "heat": int(player.get("heat") or 0),
            "job": player.get("job"),
            "location_state": player.get("location_state"),
            "home_state": player.get("home_state"),
            "council_pool": int(state.get("council_pool") or 0),
            "bridge_pending": pending_bq,
            "season": state.get("season", 3),
        }
        lines = [
            f"📊 @{member} dashboard — Season "
            f"{result['season']}",
            f"💼 Wallet ₦{player['wallet']:,} · 🔐 "
            f"{VAULT_LABEL} ₦{player['bank']:,}",
            f"🏅 {benefits['tier']} · net worth ₦{worth:,}"
            + (" · 👑 VIP" if benefits["vip"] else ""),
            f"✨ Benefits daily +{benefits['daily_bonus_pct']}%"
            f" · work +{benefits['work_bonus_pct']}% · shop "
            f"-{benefits['shop_discount_pct']}% · rent "
            f"+{benefits['rent_bonus_pct']}%",
            f"🌍 {len(player['plots'])} plot(s) · rent "
            f"₦{int(daily):,}/day gross"
            + (f" · {monopoly} Monopoly 1.8x" if monopoly
               else ""),
        ]
        if result["property_tax_due"] or result["fbi_fines"]:
            lines.append(
                f"🧾 Owed: tax ₦{result['property_tax_due']:,}"
                f" · FBI fines ₦{result['fbi_fines']:,} "
                "(.taxes clears both)")
        if pending_bq:
            lines.append(f"🧾 Bridge queue: {pending_bq} "
                         "pending (.bridgedrain)")
        return self._ok(
            "dashboard", "\n".join(lines), result,
            menu=_menu("Dashboard", [
                {"id": "floor:landmap", "label": "🗺️ Land map"},
                {"id": "floor:wallet", "label": "💼 Wallet"},
                {"id": "floor:rent", "label": "💰 Collect rent"},
                {"id": "floor:tier", "label": "🏅 Tier/VIP"},
                {"id": "floor:travel", "label": "🛫 Travel"}]))

    def _cmd_landmap(self, state, player, member, args, *,
                     role, now):
        self._ensure_plots(state, player, now)
        districts: dict[str, dict[str, Any]] = {}
        countries: dict[str, int] = {}
        for pl in player["plots"]:
            d = districts.setdefault(
                pl["district"],
                {"district": pl["district"],
                 "country": pl["country"], "plots": 0,
                 "structures": {}, "ids": []})
            d["plots"] += 1
            d["ids"].append(pl["id"])
            if pl.get("structure"):
                d["structures"][pl["structure"]] = \
                    d["structures"].get(pl["structure"], 0) + 1
            countries[pl["country"]] = \
                countries.get(pl["country"], 0) + 1
        daily, monopoly = self._plot_daily(player)
        lines = [f"🗺️ Land map — {len(player['plots'])} plot(s)"
                 f" · rent ₦{int(daily):,}/day gross"]
        for d in sorted(districts.values(),
                        key=lambda x: -x["plots"]):
            mono = " · 🏆 Monopoly 1.8x" \
                if d["plots"] >= _MONOPOLY_SET else ""
            structs = ", ".join(
                f"{k}x{v}" for k, v in
                sorted(d["structures"].items())) or "empty"
            lines.append(
                f"📍 {d['district']} district "
                f"({COUNTRIES[d['country']]['name']}): "
                f"{d['plots']} plot(s) [{structs}] "
                f"{', '.join(d['ids'][:6])}{mono}")
        if not districts:
            lines.append("No land yet — .buyland nigeria 3 "
                         "starts a district (3 = Monopoly)")
        return self._ok(
            "landmap", "\n".join(lines),
            {"plots": len(player["plots"]),
             "districts": sorted(districts.values(),
                                 key=lambda x: -x["plots"]),
             "countries": countries,
             "daily_rent_gross": int(daily),
             "monopoly_sets": monopoly},
            menu=_menu("Land map", [
                {"id": "floor:lands", "label": "🌍 View lands"},
                {"id": "floor:buyland:nigeria",
                 "label": "🇳🇬 Buy Nigeria plot"},
                {"id": "floor:rent", "label": "💰 Collect rent"},
                {"id": "floor:dashboard",
                 "label": "📊 Dashboard"}]))

    # ── wave8: provisioning surface ──────────────────────────
    def _cmd_provision(self, state, player, member, args, *,
                       role, now):
        from .floor_feeds import provision_rehearsal, provision_status, provision_tool
        verb = args[0].lower() if args else "status"
        if verb == "rehearsal":
            denied = self._admin_only("provision", role)
            if denied:
                return denied
            out = provision_rehearsal(self.data_dir / "tools")
            lines = ["🧰 First-download rehearsal"]
            for step in out["steps"]:
                lines.append(
                    f"• {step['tool']}: "
                    + ("✅ " + str(step.get("version")
                                   or "installed")
                       if step["ok"] else
                       "❌ " + str(step.get("error"))))
            return (self._ok if out["ok"] else self._no)(
                "provision", "\n".join(lines), out) \
                if out["ok"] else self._no(
                    "provision", "\n".join(lines))
        if verb == "status":
            status = provision_status(
                self.data_dir / "tools")
            lines = ["🧰 Tool provisioning (free, profile "
                     "runtime)"]
            for name, row in status.items():
                lines.append(
                    f"• {name}: "
                    + ("✅ present" if row["present"]
                       else "⬜ absent")
                    + f" · needs {row['needs']}"
                    + ("" if row["needs_present"]
                       else " (missing — named unavailable)"))
            lines.append(".provision yt-dlp · .provision "
                         "apktool (admin)")
            return self._ok("provision", "\n".join(lines),
                            {"tools": status})
        denied = self._admin_only("provision", role)
        if denied:
            return denied
        out = provision_tool(verb, self.data_dir / "tools")
        if not out.get("ok"):
            return self._no("provision",
                            f"🧰 {out.get('error')}")
        return self._ok(
            "provision",
            f"🧰 {verb} provisioned: {out['size']:,} bytes · "
            f"sha256 {out['sha256'][:16]}… · "
            + ("checksum verified" if out["verified"]
               else "source publishes no checksum — hash "
                    "recorded"),
            out)

    # ── wave9: buybot/redeem commerce + web dashboard ───────
    def _redeem_store(self) -> dict[str, Any]:
        path = self.data_dir / "redeem_codes.json"
        try:
            data = json.loads(path.read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _redeem_save(self, store: dict[str, Any]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = self.data_dir / "redeem_codes.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(store), encoding="utf-8")
        os.replace(tmp, path)

    def _cmd_buybot(self, state, player, member, args, *,
                    role, now):
        """Owner commerce composed: buy a bot plan with arena
        coins -> one-shot redeem code (hash stored, code shown
        once) -> .redeem activates it in any group.  Nothing
        gated: every citizen can buy, plans stack VIP."""
        verb = args[0].lower() if args else ""
        if verb == "status":
            ent = state.get("bot_entitlement") or {}
            active = float(ent.get("expires_at") or 0) > now
            return self._ok(
                "buybot",
                "🤖 Bot plan: "
                + (f"{ent.get('plan')} active, "
                   f"{int((ent['expires_at'] - now) // 86400)}"
                   " day(s) left" if active else
                   "none active (.buybot pro)"),
                {"active": active,
                 "plan": ent.get("plan") if active else None,
                 "expires_at": ent.get("expires_at")})
        if verb not in BOT_PLANS:
            lines = ["🤖 Buy Devon Arena bot for your group"]
            for name, plan in BOT_PLANS.items():
                lines.append(
                    f"• {name}: ₦{plan['price']:,} · "
                    f"{plan['days']} days · {plan['blurb']}")
            lines.append(".buybot <plan> pays from wallet+vault "
                         "and issues a redeem code")
            return self._ok(
                "buybot", "\n".join(lines),
                {"plans": {k: dict(v)
                           for k, v in BOT_PLANS.items()}},
                menu=_menu("Buy bot", [
                    {"id": f"floor:buybot:{name}",
                     "label": f"🤖 {name.title()} "
                              f"₦{plan['price']:,}"}
                    for name, plan in BOT_PLANS.items()]))
        plan = BOT_PLANS[verb]
        price = int(plan["price"])
        if player["wallet"] + player["bank"] < price:
            return self._no(
                "buybot",
                f"🤖 {verb} is ₦{price:,}; wallet+vault "
                f"₦{player['wallet'] + player['bank']:,} — "
                "short by "
                f"₦{price - player['wallet'] - player['bank']:,}")
        paid_wallet = min(player["wallet"], price)
        player["wallet"] -= paid_wallet
        player["bank"] -= price - paid_wallet
        code = "DEVON-" + "-".join(
            "".join(secrets.choice(
                "ABCDEFGHJKMNPQRSTUVWXYZ23456789")
                for _ in range(4)) for _ in range(2))
        store = self._redeem_store()
        store[hashlib.sha256(code.encode()).hexdigest()] = {
            "plan": verb, "buyer": member,
            "issued_at": now,
            "expires_at": now + int(plan["days"]) * 86400,
            "redeemed_at": None, "redeemed_in": None}
        self._redeem_save(store)
        return self._ok(
            "buybot",
            f"🤖 {verb.title()} bot plan bought for "
            f"₦{price:,}\n🎟️ Redeem code (shown once): "
            f"{code}\nRun .redeem {code} in the group to "
            f"activate {plan['days']} days.",
            {"plan": verb, "price": price, "code": code,
             "wallet": player["wallet"],
             "bank": player["bank"],
             "expires_at": now + int(plan["days"]) * 86400})

    def _cmd_redeem(self, state, player, member, args, *,
                    role, now):
        if not args:
            return self._no("redeem",
                            "usage: .redeem DEVON-XXXX-XXXX")
        code = args[0].strip().upper()
        store = self._redeem_store()
        row = store.get(
            hashlib.sha256(code.encode()).hexdigest())
        if row is None:
            return self._no(
                "redeem",
                "🎟️ Unknown redeem code — check the code "
                "from .buybot (codes are shown once)")
        if row.get("redeemed_at"):
            return self._no(
                "redeem",
                "🎟️ That code was already redeemed"
                + (f" in {row['redeemed_in']}"
                   if row.get("redeemed_in") else "")
                + " — codes are one-shot")
        if float(row.get("expires_at") or 0) <= now:
            return self._no(
                "redeem",
                "🎟️ That code expired before redemption — "
                ".buybot issues a fresh plan")
        plan = BOT_PLANS[row["plan"]]
        row["redeemed_at"] = now
        row["redeemed_in"] = member
        self._redeem_save(store)
        state["bot_entitlement"] = {
            "plan": row["plan"], "buyer": row["buyer"],
            "activated_by": member, "activated_at": now,
            "expires_at": now + int(plan["days"]) * 86400}
        if plan["vip"]:
            player["vip"] = True
        return self._ok(
            "redeem",
            f"🤖 {row['plan'].title()} bot plan active in "
            f"this group for {plan['days']} days"
            + (" · 👑 VIP benefits on" if plan["vip"] else ""),
            {"plan": row["plan"], "active": True,
             "expires_at": state["bot_entitlement"]
             ["expires_at"]})

    def _cmd_webdashboard(self, state, player, member, args, *,
                          role, now):
        from .floor_dashboard import dashboard_data, render_dashboard_html
        self._ensure_plots(state, player, now)
        data = dashboard_data(self, "", member, now=now,
                              state=state)
        page = render_dashboard_html(data)
        out_dir = self.data_dir / "dashboard"
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = hashlib.sha256(
            f"{member}:{now}".encode()).hexdigest()[:16]
        path = out_dir / f"{stem}.html"
        path.write_text(page, encoding="utf-8")
        return self._ok(
            "webdashboard",
            f"📊 Web dashboard ready: {path} "
            f"({len(page):,} bytes, real state — wallet "
            f"₦{data['wallet']:,}, {data['plots']} plot(s), "
            f"{data['tier']})",
            {"path": str(path), "bytes": len(page),
             "wallet": data["wallet"], "plots": data["plots"],
             "tier": data["tier"]},
            menu=_menu("Dashboard", [
                {"id": "floor:dashboard",
                 "label": "📊 Chat dashboard"},
                {"id": "floor:landmap",
                 "label": "🗺️ Land map"}]))
