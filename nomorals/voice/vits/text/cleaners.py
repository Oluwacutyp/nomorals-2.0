"""Text cleaners for the VITS front end.

Faithful port of upstream ``text/cleaners.py`` with the import-time
failures removed:

* Upstream instantiates ``ARPAPhonemizer()`` at import time (which
  downloads the dictionary from Google Drive when absent) and defines
  ``english_cleaners2`` / ``spanish_cleaners`` / ``f_english_cleaners2``
  against phonemizer backends that are never constructed
  (``HAS_ESPEAK`` / ``HAS_FESTIVAL`` are ``False``), so calling them
  raises ``NameError``. Here every phonemizer is built lazily on first
  use and a missing backend raises a named error saying what to install.
* ``convert_to_ascii`` uses ``unidecode`` when installed and falls back to
  a stdlib NFKD strip otherwise, so the ARPA and basic pipelines run
  with no optional dependency at all.
* ``expand_numbers`` upstream calls ``normalize_numbers`` from
  ``text/numbers.py``, which was never ported (it needs ``inflect``).
  It is implemented here in pure stdlib instead: the same pipeline
  shape as upstream (commas stripped, currency words, ``point`` for
  decimals, ordinals, then digit runs to words), with a self-contained
  number-to-words that handles arbitrarily large integers by grouping
  (no hard cap; groups past vigintillion fall back to digit words so
  the result stays pronounceable and never raises).
"""

import re

from .arpa import ARPAPhonemizer

# Regular expression matching whitespace:
_whitespace_re = re.compile(r'\s+')

# List of (regular expression, replacement) pairs for abbreviations:
_abbreviations = [(re.compile(f'\\b{x[0]}\\.', re.IGNORECASE), x[1]) for x in [
    ('mrs', 'misess'),
    ('mr', 'mister'),
    ('dr', 'doctor'),
    ('st', 'saint'),
    ('co', 'company'),
    ('jr', 'junior'),
    ('maj', 'major'),
    ('gen', 'general'),
    ('drs', 'doctors'),
    ('rev', 'reverend'),
    ('lt', 'lieutenant'),
    ('hon', 'honorable'),
    ('sgt', 'sergeant'),
    ('capt', 'captain'),
    ('esq', 'esquire'),
    ('ltd', 'limited'),
    ('col', 'colonel'),
    ('ft', 'fort'),
]]

_arpa_phonemizer = None


def _get_arpa_phonemizer():
    global _arpa_phonemizer
    if _arpa_phonemizer is None:
        _arpa_phonemizer = ARPAPhonemizer()
    return _arpa_phonemizer


def _espeak_backend(language):
    try:
        import phonemizer
    except ImportError as exc:
        raise ImportError(
            f"phonemizer backend {language!r} needs the phonemizer package and an "
            "espeak/espeak-ng binary; neither is installed"
        ) from exc
    return phonemizer.backend.EspeakBackend(
        language=language, preserve_punctuation=True, with_stress=True)


def _festival_backend():
    try:
        import phonemizer
    except ImportError as exc:
        raise ImportError(
            "the festival backend needs the phonemizer package and festival; "
            "neither is installed"
        ) from exc
    return phonemizer.backend.FestivalBackend(
        language='en-us', preserve_punctuation=True)


def expand_abbreviations(text):
    for regex, replacement in _abbreviations:
        text = re.sub(regex, replacement, text)
    return text


# ── number expansion (upstream text/numbers.py, stdlib port) ──────────────
# Upstream ``normalize_numbers`` is inflect-based; inflect is not vendored,
# so the words come from here. Same pipeline order as upstream: strip
# commas inside digit groups, turn £/$ prefixes into words, expand the
# decimal point, expand ordinals, then expand remaining digit runs.

_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven",
         "eight", "nine")
_TEENS = ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
          "sixteen", "seventeen", "eighteen", "nineteen")
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
         "eighty", "ninety")
# Short scale, thousand (10^3) through vigintillion (10^63).
_SCALES = ("", "thousand", "million", "billion", "trillion",
           "quadrillion", "quintillion", "sextillion", "septillion",
           "octillion", "nonillion", "decillion", "undecillion",
           "duodecillion", "tredecillion", "quattuordecillion",
           "quindecillion", "sexdecillion", "septendecillion",
           "octodecillion", "novemdecillion", "vigintillion")


def _under_thousand(n: int) -> str:
    """0..999 in words."""
    if n < 10:
        return _ONES[n]
    if n < 20:
        return _TEENS[n - 10]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + ("-" + _ONES[ones] if ones else "")
    hundreds, rest = divmod(n, 100)
    out = _ONES[hundreds] + " hundred"
    if rest:
        out += " " + _under_thousand(rest)
    return out


def _number_to_words(n: int) -> str:
    """Any non-negative integer in words.

    No magnitude cap: groups are named through vigintillion, and a
    group past that is spelled digit by digit so the output stays
    pronounceable instead of raising.
    """
    if n == 0:
        return "zero"
    groups: list[tuple[int, int]] = []  # (group value, group index)
    i = 0
    while n:
        groups.append((n % 1000, i))
        n //= 1000
        i += 1
    parts: list[str] = []
    for value, index in reversed(groups):
        if not value:
            continue
        if index < len(_SCALES):
            words = _under_thousand(value)
            if _SCALES[index]:
                words += " " + _SCALES[index]
            parts.append(words)
        else:
            # Past the named scales: digit words, still pronounceable.
            parts.append(" ".join(_ONES[int(d)] for d in str(value)))
    return " ".join(parts)


_ORDINAL_ONES = {"one": "first", "two": "second", "three": "third",
                 "five": "fifth", "eight": "eighth", "nine": "ninth",
                 "twelve": "twelfth"}


def _ordinal_to_words(n: int) -> str:
    """1 -> 'first', 21 -> 'twenty-first', 100 -> 'one hundredth'."""
    words = _number_to_words(n)
    head, sep, tail = words.rpartition(" ")
    last = tail if sep else words
    # Hyphenated compounds ("twenty-one") ordinalize the final part.
    pre, hsep, last_part = last.rpartition("-")
    if last_part in _ORDINAL_ONES:
        ordinal_part = _ORDINAL_ONES[last_part]
    elif last_part.endswith("y"):
        ordinal_part = last_part[:-1] + "ieth"
    else:
        ordinal_part = last_part + "th"
    ordinal = (pre + hsep + ordinal_part) if hsep else ordinal_part
    return (head + sep + ordinal) if sep else ordinal


_comma_number_re = re.compile(r"([0-9][0-9,]+[0-9])")
_decimal_number_re = re.compile(r"([0-9]+\.[0-9]+)")
_pounds_re = re.compile(r"£([0-9,]*[0-9]+)")
_dollars_re = re.compile(r"\$([0-9.,]*[0-9]+)")
_ordinal_re = re.compile(r"([0-9]+)(st|nd|rd|th)\b")
_number_re = re.compile(r"[0-9]+")


def _expand_decimal_point(m: "re.Match[str]") -> str:
    # Upstream form: the point is spelled out and each side is expanded
    # by the later digit-run pass, so 3.50 -> "three point fifty".
    return m.group(1).replace(".", " point ")


def _expand_ordinal(m: "re.Match[str]") -> str:
    return _ordinal_to_words(int(m.group(1)))


def _expand_number(m: "re.Match[str]") -> str:
    return _number_to_words(int(m.group(0)))


def expand_numbers(text):
    """Expand numbers to words, upstream ``normalize_numbers`` behaviour.

    ``"I have 2 apples, 3.5 kg, came 1st, paid $5"`` becomes
    ``"I have two apples, three point five kg, came first, paid five
    dollars"``. Pure stdlib; never raises on digit input.
    """
    text = re.sub(_comma_number_re, lambda m: m.group(1).replace(",", ""),
                  text)
    text = re.sub(_pounds_re, r"\1 pounds", text)
    text = re.sub(_dollars_re, r"\1 dollars", text)
    text = re.sub(_decimal_number_re, _expand_decimal_point, text)
    text = re.sub(_ordinal_re, _expand_ordinal, text)
    text = re.sub(_number_re, _expand_number, text)
    return text


def lowercase(text):
    return text.lower()


def collapse_whitespace(text):
    return re.sub(_whitespace_re, ' ', text)


def convert_to_ascii(text):
    try:
        from unidecode import unidecode
    except ImportError:
        import unicodedata
        return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    return unidecode(text)


def basic_cleaners(text):
    '''Basic pipeline that lowercases and collapses whitespace without transliteration.'''
    text = lowercase(text)
    text = collapse_whitespace(text)
    return text


def transliteration_cleaners(text):
    '''Pipeline for non-English text that transliterates to ASCII.'''
    text = convert_to_ascii(text)
    text = lowercase(text)
    text = collapse_whitespace(text)
    return text


def english_cleaners(text):
    '''Pipeline for English text, including abbreviation expansion.'''
    from phonemizer import phonemize
    text = convert_to_ascii(text)
    text = lowercase(text)
    text = expand_abbreviations(text)
    phonemes = phonemize(text, language='en-us', backend='espeak', strip=True)
    phonemes = collapse_whitespace(phonemes)
    return phonemes


def english_cleaners2(text):
    '''Pipeline for English text, including abbreviation expansion. + punctuation + stress'''
    text = convert_to_ascii(text)
    text = lowercase(text)
    text = expand_abbreviations(text)
    phonemes = _espeak_backend('en-us').phonemize([text], strip=True, njobs=1)
    phonemes = phonemes[0]
    phonemes = collapse_whitespace(phonemes)
    return phonemes


def f_english_cleaners2(text):
    '''Pipeline for English text with Festival phonemizer, including abbreviation expansion. + punctuation'''
    text = convert_to_ascii(text)
    text = lowercase(text)
    text = expand_abbreviations(text)
    phonemes = _festival_backend().phonemize([text], strip=True, njobs=1)
    phonemes = phonemes[0]
    phonemes = collapse_whitespace(phonemes)
    return phonemes


def arpa_precleaners(text):
    '''Pipeline for English text before ARPA'''
    text = convert_to_ascii(text)
    text = lowercase(text)
    text = expand_abbreviations(text)
    return text


def arpa_cleaners(text):
    '''Pipeline for ARPA English text, including abbreviation expansion. + punctuation + stress'''
    text = convert_to_ascii(text)
    text = lowercase(text)
    text = expand_abbreviations(text)
    phonemes = _get_arpa_phonemizer().doARPA(text)
    return phonemes


def spanish_cleaners(text):
    '''Pipeline for Spanish text, punctuation + stress'''
    text = lowercase(text)
    phonemes = _espeak_backend('es-419').phonemize([text], strip=True, njobs=1)
    phonemes = phonemes[0].replace("(es-419)", "").replace("(en)", "")
    phonemes = collapse_whitespace(phonemes)
    return phonemes
