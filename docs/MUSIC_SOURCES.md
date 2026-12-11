# Music sources — verified census

Checked against `origin/main` (`7b4649f`) on 2026-12-10, then against
this branch.  Line numbers are main-branch unless marked "branch".

**The headline correction:** the earlier "4 live sources" count came
from `nomorals/music/search.py` only.  Main already wires far more.
**MP3.pm is wired on main** — the user was right.  It was only
missing from the *new* `nomorals/music/` package, which is what this
round fixed by adapting main's chain instead of re-implementing it.

Counts (honest, no registry row counts as wired):

| Bucket | Count |
|---|---|
| Already wired on main (live search and/or download) | 20 source classes + Spotify/SoundCloud/YouTube connectors + Radio Browser client |
| Already wired, lyrics-only (not song search) | 5 providers in `media/lyrics.py` |
| Catalog-only (registry rows, no integration) | 104 registry entries, minus the ones above |
| Newly wired in this round (`nomorals/music/sources.py`) | 6 keyless + 3 gated APIs + 19 media-chain adapters into UnifiedSearch |
| Not present at all (no API, or blocked) | 7 named, with reasons below |

## Already wired on main

### The download chain — `nomorals/media/sources.py` (20 classes)

Every class has `search(query, limit) -> [SourceCandidate]` and
`download_url(candidate)`.  The resolver (`nomorals/media/resolver.py`)
tries them in chain order; `MUSIC_SEARCH_SOURCES` is at
`sources.py:2063`, `SOURCE_CHAIN` at `sources.py:2025`, and the owner
pins MP3.pm first (`PINNED_CHAIN_SOURCES`, `sources.py:2095`).

| Source | Class (line) | Search | Download |
|---|---|---|---|
| MP3.pm | `MP3PMSource:688` | HTML search page `mp3.pm/search?q=` | Full direct MP3 off the row |
| MP3Juice | `MP3JuiceSource:854` | via `service-et-reception.fr` | Returns a YouTube URL (yt-dlp extracts) |
| NetNaija | `NetNaijaSource:560` | WP `?s=` scrape, multi-hop | Full direct MP3 (geo-blocked off NG networks) |
| NotJustOk | `NotJustOkSource:1964` | same framework | Full direct MP3 |
| TooXclusive | `TooXclusiveSource:1971` | same framework | Full direct MP3 |
| LoadedHitz | `LoadedHitzSource:491` | WP REST API | Full direct MP3 (verified live 2026-12-02: 149.9 s) |
| Mdundo | `MdundoSource:1786` | `play.mdundo.com` scrape | Full MP3 via `/stream/<id>` redirector |
| Audiomack | `AudiomackSource:318` | `api.audiomack.com/v1/search`, OAuth 1.0a with the site's public consumer key | Identity only in practice: streams are login/premium, yt-dlp audiomack extractor broken per main's probe |
| Bandcamp | `BandcampSource:1923` | HTML search, keyless | Page URL; full stream via yt-dlp bandcamp extractor |
| Internet Archive | `ArchiveOrgSource:1432` | `advancedsearch.php` | Full file from `archive.org/download/<id>/` |
| Jamendo | `JamendoSource:1509` | v3.0 tracks API | Full CC MP3 — **needs `NM_JAMENDO_CLIENT_ID`** (free at devportal.jamendo.com); without it search returns `[]` |
| Free Music Archive | `FMASource:1574` | HTML search | Identity only — no direct audio in the response (`downloadable=False`) |
| JioSaavn | `JioSaavnSource:1697` | `__call=search.getResults` | Identity; full audio needs the token exchange (yt-dlp has a `jiosaavn:song` extractor) |
| Boomplay | `BoomplaySource:1009` | HTML search | Refused honestly — protected streams (`download_url` returns `""`) |
| iTunes | `ITunesSource:1235` | Search API, keyless | 30 s preview only (`previewUrl`) |
| Deezer | `DeezerSource:1281` | `api.deezer.com/search`, keyless | 30 s preview only (`preview`) |
| MusicBrainz | `MusicBrainzSource:1320` | keyless JSON API | Identity only, no audio |
| Openverse | `OpenverseSource:1361` | `api.openverse.org/v1/audio/` | Full CC audio (direct file URL) |
| Wikimedia Commons | `WikimediaSource:1396` | Commons API | Full direct file URL |
| Discovered blogs | `DiscoveredBlogSource:1978` | generic WP-blog shape | Full direct MP3 (host-parameterised; not in the default fan-out) |

### Connectors

| Source | Where | What |
|---|---|---|
| Spotify | `nomorals/connectors/spotify.py:96`, `search()` at `:351` | OAuth; search + playlists. Silent when unlinked |
| SoundCloud | `nomorals/connectors/soundcloud.py:195`, `search_tracks()` at `:602` | Keyless (client_id auto-discovered from the public JS bundle); search + stream |
| AudD | `nomorals/connectors/audd.py:74` | **Identification, not search**: recognises a recording from an audio file (`AUDD_API_TOKEN`). No song search, no download |
| YouTube | `nomorals/connectors/youtube.py:83`, `search_videos()` at `:342` | Google OAuth video search (channel/library use). Playback search does NOT use this — it uses yt-dlp (below) |

### Playback / download engine

| Piece | Where | What |
|---|---|---|
| YouTube search | `nomorals/media/playback.py:118` (`_youtube_search_target`), `PlaybackEngine._youtube_search_many` | yt-dlp `ytsearch` / Music search URL |
| Extractor registry | `nomorals/media/play_service.py` (`ExtractorRegistry`) | Resolves a URL to yt-dlp extractors; licence/quality ranking |
| Album search | `nomorals/media/play_album.py` | iTunes Search/Lookup + Deezer album API (keyless) |
| Partner runtime | `nomorals/agents/partner/runtime_media.py:5430` | Bandcamp / iTunes / Deezer / Audiomack search map for the partner agent — a second caller of the same sources, not a second wiring |
| Radio Browser | `nomorals/music_sources/radio.py:628` (`RadioBrowserClient`, `search()` at `:655`) | Keyless community directory; station search by name/country/tag + stream health checks |
| Audio pipeline | `nomorals/audio/pipeline.py` | Processing engine (STT/TTS/keyterms), **not** a music source |

### Lyrics providers — `nomorals/media/lyrics.py` (lyrics only, not song search)

LRCLIB (`:73`, keyless, synced lyrics), lyrics.ovh (`:74`, keyless),
Genius (`:324`, keyed `NM_GENIUS_API_KEY`), Musixmatch (`:379`,
keyed), Vagalume (`:413`, keyed), plus a NotJustOk lyrics scrape
(`:506`).  No spotDL-style code exists anywhere in the repo
(`rg spotdl` — no hits); the spotDL shape lives in
`nomorals/music/download.py` + `match.py` on this branch.

### yt-dlp direct-URL extraction (covers these without re-implementation)

From `yt-dlp --list-extractors` (installed copy, 2026-12-10):
`archive.org`, `audiomack` (+album), `audius` (+artist/playlist/track),
`bandcamp` (+album/user/weekly), `freesound`, `hearthisat`, `hungama`
(+song/album), `hypem`, `jamendo` (+album), `jiosaavn` (song/album/
artist/playlist), `mixcloud` (+user/playlist/archive), `netease`
(song/album/playlist/singer), `nicovideo:search`, `qqmusic`
(+album/playlist/singer), `soundcloud` (+search/playlist/user/set),
`tunein` (station/podcast), `wikimedia.org`, `youtube` / YouTube
Music (via URL), `bilibili` audio, `dailymotion:search`,
`reverbnation`.  No extractor for: boomplay, deezer, spotify, tidal,
qobuz, napster, pandora, soundclick, musopen, pixabay, ccmixter,
imslp, openverse, palcomp3, mdundo, netnaija/notjustok/tooxclusive/
loadedhitz/mp3pm/mp3juice, fma, itunes, musicbrainz.  (Kuwo's
extractors are all marked CURRENTLY BROKEN.)

## Newly wired in this round — `nomorals/music/sources.py` (branch)

All 19 media-chain classes above are adapted into `UnifiedSearch`
(`media_source_fn`, candidate -> `Track` with `asset_class`
full/preview/metadata/page and `extra["direct_url"]` where a real
file exists), plus:

| Source | What | Verified |
|---|---|---|
| ccMixter | Keyless JSON search + file-page fetch for the direct MP3/FLAC | Live 2026-12-10 (site is flaky — empty answers degrade to `[]`, correctly) |
| IMSLP | Keyless MediaWiki search + work-page fetch for direct MP3s (`ks*.imslp.org/files/imglnks/…mp3`) | Live 2026-12-10 |
| Audius | Keyless discovery API search + full stream (`/v1/tracks/{id}/stream`) | Live 2026-12-10 |
| Mixcloud | Keyless search API; cloudcasts via yt-dlp mixcloud extractor | Live 2026-12-10 |
| TheAudioDB | Metadata/identity via `searchtrack.php`; public key `123` (key `2` is dead — verified: `{"Message":"Not found"}`); override `NM_THEAUDIODB_API_KEY` | Live 2026-12-10 |
| Radio Browser | `RadioBrowserClient` adapted into UnifiedSearch as `radio-browser` (stations as playable tracks) | Live 2026-12-10 |
| Freesound | Token-gated search, preview clips (`NM_FREESOUND_TOKEN`) | Stub-transport tests; live needs a token |
| Last.fm | Key-gated metadata (`NM_LASTFM_API_KEY`) | Stub-transport tests; live needs a key |
| Discogs | Token-gated release metadata (`NM_DISCOGS_TOKEN`) | Stub-transport tests; live needs a token |

`source_status()` (same module) lists every wired/gated source with
its configured state — the honest count, live in code, not just in
this doc.  `nomorals/music/search.py:default_sources()` merges all
of the above; `SOURCE_PRIORITY` puts MP3.pm first among download
sources, preview/metadata sources last.

## Catalog-only (registry rows, no integration)

`nomorals/music_sources/registry.py` lists **104** sources.  Most are
catalog entries with a per-class *plan* (`downloader.py`: purchase →
checkout steps, pool → membership, open → fetch with an injected
fetcher, metadata/preview → metadata only) and **no live code behind
them**.  The counts above are the only wired ones.  Named
catalog-only groups: purchase stores (Qobuz, 7digital, Juno Download,
HDtracks, Presto, NativeDSD, Nugs, HighResAudio, Bleep, Boomkat,
ProStudioMasters, OTOTOY, Genie, TamilFLAC), DJ pools (DJcity, BPM
Supreme, ZIPDJ, BeatSource, Digital DJ Pool, MyMP3Pool, DMS, Club
Killers, Vault, Heavy Hits, Crate Connect, Promo Only, Traxsource),
open catalogs (ccMixter — now wired; Musopen, Music For Programming,
Freesound — now gated; YouTube Audio Library, Pixabay, Audionautix,
SoundClick, Palco MP3, IMSLP — now wired), metadata services
(MusicBrainz — wired; AcoustID, AcousticBrainz, Cover Art Archive,
TheAudioDB — now wired; Last.fm — now gated; ListenBrainz, Discogs —
now gated; Spotify/JioSaavn/Musixmatch/ACRCloud/Mubert), lyrics
services (LRCLIB, lyrics.ovh, Genius, Vagalume, NotJustOk — wired in
`media/lyrics.py`, lyrics only), and ~30 datasets (MTG-Jamendo, FMA
dataset, Million Song Dataset, MAESTRO, MusicNet, MedleyDB, MUSDB18,
Slakh2100, Lakh MIDI, GiantSteps, MagnaTagATune, NSynth, IRMAS, URMP,
Disco-10M, MUSAN, GTZAN, Common Voice, VoxCeleb, LibriSpeech,
LibriTTS, Emilia, Waxal, NaijaVoices, Lacuna, Masakhane, SADiLaR,
Indic SUPERB, AISHELL, JVS, Arabic Speech, MLS, VoxPopuli) — research
corpora, not song sources.

## Gated stores/pools — deliberately NOT faked

Qobuz, Beatport, 7digital, Traxsource, Juno Download, HDtracks,
DJcity, BPM Supreme, BeatSource have **no public search API** — there
is nothing honest to register.  They stay purchase/membership plans
in the registry and are listed by `source_status()` as
`gated-store / not wired` with the reason.  If the owner later gets
partner API access, the wiring point is
`nomorals/music/sources.py:GATED_STORES`.

## Not present at all (checked, not wired, with reason)

| Source | Why not wired |
|---|---|
| Palco MP3 | No public API; ToS prohibits automated collection |
| Pixabay music | No official music search endpoint (images/videos API only). An unofficial third-party proxy with a shared public key exists — not wired (someone else's key, could die) |
| Musopen | No public API found; downloads are manual (free account: 5/day) |
| SoundClick | No public API; search page returns empty (HTTP 202, 0 bytes) from this box |
| Audionautix | No search API — per-track pages with direct MP3 links only |
| YouTube Audio Library | No public API |
| ListenBrainz | A listen store, no track search API (identity via MusicBrainz, already wired) |

## Matching rules (folded in this round)

`nomorals/music/match.py` scores on **artist + title + duration
together**.  A repost by a random uploader scores like the song it
is: the uploader never adds or costs points (official channel is a
tiebreak only), artist names compare punctuation-insensitively
("T.I. Blaze" == "TI Blaze" — this used to score 0.54 and refuse a
correct repost), and only the *title* can earn a live/remix/cover
penalty.  `nomorals/music/download.py` downloads the best candidate
only at/above the confidence threshold (`ACCEPT_SCORE = 0.62`);
below it the outcome carries the ranked candidate list with the
match evidence (`title_similarity`, `artist_present`, durations,
reasons) so the user can pick, and `download_candidate()` downloads
the pick.  Exception: a request naming a **title with no artist**
is a discovery request — the best candidate fetches blindly when it
resembles the title at all (discovery floor 0.30), marked
`discovery_pick` on the receipt.  Tests:
`tests/test_music_match_repost.py` (TI Blaze "Lose My Mind" repost,
low-confidence list, discovery pick, direct-file download).

The same punctuation-variant bug also lived in the older /play
path's matcher, `nomorals/media/picklist.py::_name_token_stream`:
dotted initials merged to one token ("T.I" -> "ti") but spaced
initials stayed separate ("T. I" -> "t", "i"), so
`artists_contradict("T.I BLAZE", "T. I BLAZE")` was True and the
pinned test `test_music_tiblaze.py::test_confident_match_audiomack_and_youtube`
failed on the clean branch.  Spaced initials now merge the same way
as dotted ones; the guards stay (Famy is not Amy, Amy Root is not
Amy, Deezer Blaze is not T.I. Blaze, wrong-artist candidates still
rejected).  That test file is now fully green.
