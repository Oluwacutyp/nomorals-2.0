"""Party themes — what a theme means for the DJ.

A party theme is free text (voted in the ballot, or named by the
host), and the DJ has to turn it into music: which genres, which
moods, which artists, which variants fit.  This module is the one
place that mapping lives, so the radio, the party, and the
suggestions all steer by the same map and never drift apart.

A theme resolves in three steps, most specific first:

* the canonical key or an alias (``"naija"`` → afrobeats);
* a keyword as a whole word (``"80s night"`` → throwback);
* nothing matches → :func:`resolve_theme` returns ``None``, and
  the caller falls back to the unthemed behaviour and says so —
  a bad match is never forced.

Matching is on the :class:`~nomorals.music.track.Track` the system
already has: artist first (strongest), then genre, then mood (from
``track.extra["mood"]`` when a source carries one).  Presentation
goes through the shared style layer
(:mod:`nomorals.social.chat.design`): each theme gets its own
derived font treatment — ``surface_name("party-<key>", name)`` —
so the theme is visible in the party's announcements, DJ opener,
and queue display, not just a record field.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .track import Track, normalize_text

__all__ = [
    "ThemeProfile", "THEMES", "resolve_theme", "theme_score",
    "theme_queries", "theme_emoji", "theme_banner", "theme_variants",
    "theme_seed",
]


@dataclass(frozen=True)
class ThemeProfile:
    """One theme the DJ understands: what it sounds like."""

    key: str
    name: str
    aliases: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    moods: tuple[str, ...] = ()
    artists: tuple[str, ...] = ()
    emoji: str = "🎵"
    variants: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()

    def matches_text(self, text: str) -> bool:
        """True when ``text`` names this theme — an alias or a
        keyword as a whole word (or whole phrase, for ``"old
        school"`` / ``"date night"``)."""
        norm = normalize_text(text)
        if not norm:
            return False
        padded = f" {norm} "
        for phrase in (self.key, *self.aliases, *self.keywords):
            want = normalize_text(phrase)
            if want and f" {want} " in padded:
                return True
        return False


def _t(key: str, name: str, emoji: str, *, aliases: tuple[str, ...] = (),
       genres: tuple[str, ...] = (), moods: tuple[str, ...] = (),
       artists: tuple[str, ...] = (), variants: tuple[str, ...] = (),
       keywords: tuple[str, ...] = ()) -> ThemeProfile:
    return ThemeProfile(key=key, name=name, aliases=aliases, genres=genres,
                        moods=moods, artists=artists, emoji=emoji,
                        variants=variants, keywords=keywords)


#: The catalogue the DJ knows.  Genres are the match surface for
#: the radio's search results; artists are the seeds the radio
#: opens from; variants are the re-renders that fit the style
#: (suggestions only — never forced).
THEMES: tuple[ThemeProfile, ...] = (
    _t("afrobeats", "Afrobeats", "🪘",
       aliases=("afrobeat", "afropop", "afrofusion", "naija"),
       genres=("afrobeats", "afrobeat", "afropop", "afrofusion"),
       moods=("happy", "excited", "playful"),
       artists=("TI Blaze", "Rema", "Wizkid", "Burna Boy", "Davido",
                "Asake", "Tems", "Ayra Starr", "Omah Lay",
                "Kizz Daniel"),
       variants=("slowed", "reverb", "slowed + reverb"),
       keywords=("afro", "naija", "lagos", "naija night")),
    _t("amapiano", "Amapiano", "🎹",
       aliases=("piano", "yano"),
       genres=("amapiano",),
       moods=("happy", "excited"),
       artists=("Kabza De Small", "DJ Maphorisa", "Focalistic",
                "Major League DJz", "Uncle Waffles"),
       variants=("slowed", "reverb"),
       keywords=("amapiano", "yano")),
    _t("hip-hop", "Hip-Hop", "🎤",
       aliases=("hiphop", "hip hop", "rap"),
       genres=("hip-hop", "hip hop", "rap", "trap", "drill"),
       moods=("excited", "proud"),
       artists=("Kendrick Lamar", "Drake", "J. Cole", "Travis Scott",
                "Central Cee"),
       variants=("slowed", "reverb", "bassboost"),
       keywords=("hiphop", "hip hop", "rap", "trap", "drill",
                 "bars")),
    _t("r&b", "R&B", "💜",
       aliases=("rnb", "r n b", "soul"),
       genres=("r&b", "rnb", "soul", "neo-soul", "neo soul"),
       moods=("affectionate", "calm", "sad"),
       artists=("SZA", "The Weeknd", "Chris Brown", "H.E.R.",
                "Summer Walker"),
       variants=("slowed", "reverb", "slowed + reverb"),
       keywords=("rnb", "soul", "slow jam")),
    _t("pop", "Pop", "✨",
       aliases=("pop music",),
       genres=("pop", "dance-pop", "dance pop", "pop rock"),
       moods=("happy", "excited"),
       artists=("Taylor Swift", "Dua Lipa", "Ed Sheeran",
                "Ariana Grande", "Billie Eilish"),
       variants=("nightcore", "sped up", "8d"),
       keywords=("pop", "top 40", "charts")),
    _t("gospel", "Gospel", "🙏",
       aliases=("worship", "christian", "praise"),
       genres=("gospel", "christian", "worship"),
       moods=("calm", "proud"),
       artists=("Nathaniel Bassey", "Mercy Chinwo", "Sinach",
                "Kirk Franklin"),
       variants=("reverb", "echo"),
       keywords=("gospel", "worship", "praise", "sunday")),
    _t("highlife", "Highlife", "🎺",
       aliases=("high life",),
       genres=("highlife",),
       moods=("happy",),
       artists=("Flavour", "The Cavemen", "Osadebe",
                "Bright Chimezie"),
       variants=("reverb", "slowed"),
       keywords=("highlife",)),
    _t("dancehall", "Dancehall", "🔥",
       aliases=("reggae", "reggaeton"),
       genres=("dancehall", "reggae", "reggaeton"),
       moods=("excited", "playful"),
       artists=("Vybz Kartel", "Shenseea", "Sean Paul", "Bad Bunny"),
       variants=("bassboost", "sped up"),
       keywords=("dancehall", "reggae", "reggaeton", "bashment")),
    _t("edm", "EDM", "🪩",
       aliases=("dance", "house", "techno", "electronic"),
       genres=("edm", "house", "techno", "electronic", "dance",
               "afro-house", "afro house"),
       moods=("excited",),
       artists=("Calvin Harris", "David Guetta", "Black Coffee",
                "Keinemusik"),
       variants=("nightcore", "sped up", "8d", "bassboost"),
       keywords=("edm", "house", "techno", "rave", "club")),
    _t("chill", "Chill", "😌",
       aliases=("lofi", "lo-fi", "ambient", "acoustic", "mellow"),
       genres=("chill", "lofi", "lo-fi", "ambient", "acoustic"),
       moods=("calm", "tired"),
       artists=(),
       variants=("slowed", "reverb", "daycore", "vaporwave"),
       keywords=("chill", "lofi", "ambient", "mellow", "wind down",
                 "study")),
    _t("romantic", "Romantic", "💕",
       aliases=("love", "romance", "slow jam", "valentine"),
       genres=("r&b", "rnb", "soul", "afrobeats"),
       moods=("affectionate",),
       artists=("Tems", "SZA", "Wizkid", "The Weeknd"),
       variants=("slowed", "reverb", "slowed + reverb"),
       keywords=("love", "romantic", "romance", "date night",
                 "valentine")),
    _t("throwback", "Throwback", "📼",
       aliases=("old school", "old-school", "retro", "classic",
                "80s", "90s"),
       genres=("disco", "funk", "classic rock", "old school",
               "old-school"),
       moods=("happy", "proud"),
       artists=("Michael Jackson", "Whitney Houston", "2Pac",
                "Fela Kuti", "Bob Marley"),
       variants=("vaporwave", "daycore", "reverb"),
       keywords=("throwback", "old school", "retro", "classic",
                 "80s", "90s", "nostalgia")),
    _t("party", "Party", "🎉",
       aliases=("turn up", "turnup", "lit"),
       genres=("pop", "afrobeats", "dance", "edm", "hip-hop"),
       moods=("excited", "happy"),
       artists=("Asake", "Dua Lipa", "Burna Boy"),
       variants=("nightcore", "sped up", "bassboost", "8d"),
       keywords=("party", "turn up", "lit", "celebration")),
    _t("workout", "Workout", "💪",
       aliases=("gym", "training", "run"),
       genres=("hip-hop", "edm", "trap", "drill", "dance"),
       moods=("excited",),
       artists=("Travis Scott", "Central Cee", "Calvin Harris"),
       variants=("sped up", "bassboost", "nightcore"),
       keywords=("workout", "gym", "training", "run")),
    _t("focus", "Focus", "🎧",
       aliases=("study", "concentration", "deep work"),
       genres=("lofi", "lo-fi", "ambient", "classical",
               "instrumental"),
       moods=("calm",),
       artists=(),
       variants=("slowed", "reverb"),
       keywords=("focus", "study", "concentration", "deep work")),
)

_BY_KEY: dict[str, ThemeProfile] = {t.key: t for t in THEMES}


def resolve_theme(text: str) -> ThemeProfile | None:
    """The profile for a free-text theme, or None when no theme
    in the catalogue matches it well enough to steer by.

    Exact key/alias first, then a keyword as a whole word.
    ``"Afrobeats night"`` resolves; ``"underwater basket
    weaving"`` does not — and must not be forced into one.
    """
    norm = normalize_text(text)
    if not norm:
        return None
    if norm in _BY_KEY:
        return _BY_KEY[norm]
    for profile in THEMES:
        if profile.matches_text(norm):
            return profile
    return None


def theme_score(track: Track, profile: ThemeProfile) -> float:
    """How well ``track`` fits ``profile``: artist +3, genre +2
    (a genre word inside a longer genre label +1), mood +1.5.
    Zero means nothing about the track matches the theme."""
    score = 0.0
    artist = normalize_text(track.artist)
    for name in profile.artists:
        want = normalize_text(name)
        if want and (want in artist or artist in want):
            score += 3.0
            break
    genre = normalize_text(track.genre)
    if genre:
        if genre in {normalize_text(g) for g in profile.genres}:
            score += 2.0
        else:
            for g in profile.genres:
                want = normalize_text(g)
                if want and (want in genre or genre in want):
                    score += 1.0
                    break
    mood = normalize_text(str((track.extra or {}).get("mood", "")))
    if mood and mood in {normalize_text(m) for m in profile.moods}:
        score += 1.5
    return score


def theme_queries(profile: ThemeProfile) -> list[str]:
    """Search queries that pull the theme's neighbourhood: its
    artists first, then its genres."""
    queries: list[str] = [a for a in profile.artists[:4]]
    queries.extend(g for g in profile.genres[:3])
    return queries


def theme_seed(profile: ThemeProfile) -> str:
    """The one query the radio opens the theme's set from: the
    first named artist, else the first genre."""
    if profile.artists:
        return profile.artists[0]
    if profile.genres:
        return profile.genres[0]
    return profile.name


def theme_emoji(theme: str) -> str:
    """The theme's emoji, or ``""`` when the theme is unknown —
    an unknown theme never gets a guessed mark."""
    profile = resolve_theme(theme)
    return profile.emoji if profile else ""


def theme_banner(theme: str) -> str:
    """The theme as the group sees it: emoji + the name in the
    theme's own font treatment from the shared style layer
    (``surface_name("party-<key>", …)`` — each theme wears its
    own treatment, derived, never the games/settled map).  An
    unknown theme renders plain, never styled as a guess."""
    profile = resolve_theme(theme)
    if profile is None:
        return (theme or "").strip()
    try:
        from ..social.chat import design as _design

        styled = _design.surface_name(f"party-{profile.key}",
                                      profile.name)
    except Exception:  # noqa: BLE001 - styling never eats a message
        styled = profile.name
    return f"{profile.emoji} {styled}"


def theme_variants(theme: str) -> list[str]:
    """Variant keys that fit the theme's style, in fit order —
    suggestions only, never forced.  Only variants the system
    actually has are returned."""
    profile = resolve_theme(theme)
    if profile is None:
        return []
    try:
        from .variants import get_variant
    except Exception:  # noqa: BLE001 - no variants, no suggestions
        return []
    return [key for key in profile.variants
            if get_variant(key) is not None]
