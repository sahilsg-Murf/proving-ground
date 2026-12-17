"""Language, locale and script helpers for the locale and script checks."""

from __future__ import annotations

import re

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_LATIN = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"[A-Za-z]+")

# Common Hindi words written in Latin script. Three or more distinct hits in a
# text means romanized Hindi is present.
_ROMAN_HINDI = frozenset(
    """
    hai hain nahi nahin haan aap aapka aapki aapke kya kyun kaise kab kahan mein main
    hum humein tum ji bhi aur lekin agar toh karna karein karenge kar raha rahe rahi
    tha thi the hoga hogi hoge chahiye sakte sakta sakti abhi baad pehle wala wali
    paisa paise rupaye rupay kitna kitni baat bataiye batayein dhanyavaad shukriya
    namaste theek thik accha acha samajh gaya gayi diya liya kiya
    """.split()  # noqa: SIM905
)

_ROMAN_INSTRUCTIONS = re.compile(
    r"\b(roman(ized|ised)?\s+(script|hindi)|hinglish|latin\s+script|in\s+english\s+letters)\b",
    re.I,
)
_DEVANAGARI_INSTRUCTIONS = re.compile(r"\bdevanagari\b", re.I)


def has_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI.search(text))


def roman_hindi_hits(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)} & _ROMAN_HINDI


def text_profile(texts: list[str]) -> dict[str, set[str]]:
    """Return {language: {scripts}} found in agent text, e.g. {"hi": {"latin"}, "en": {"latin"}}.

    Instructions such as "reply in Hinglish" count as the agent writing romanized Hindi.
    """
    profile: dict[str, set[str]] = {}
    joined = "\n".join(texts)
    if has_devanagari(joined):
        profile.setdefault("hi", set()).add("devanagari")
    if len(roman_hindi_hits(joined)) >= 3 or _ROMAN_INSTRUCTIONS.search(joined):
        profile.setdefault("hi", set()).add("latin")
    if _DEVANAGARI_INSTRUCTIONS.search(joined) and not _ROMAN_INSTRUCTIONS.search(joined):
        profile.setdefault("hi", set()).add("devanagari")
    english_words = len(_WORD.findall(joined)) - len(roman_hindi_hits(joined))
    if english_words >= 20:
        profile.setdefault("en", set()).add("latin")
    return profile


_LOCALE_RE = re.compile(r"^([A-Za-z]{2,3})(?:[-_]([A-Za-z]{2}|\d{3}))?$")


def normalise_locale(value) -> str | None:
    """'Language.HI_IN' -> 'hi-IN'; 'hi_IN' -> 'hi-IN'; 'en' -> 'en'; 'multi' -> 'multi'."""
    if value is None:
        return None
    text = str(value).strip()
    if text.startswith("Language."):
        text = text.split(".", 1)[1]
    if text.lower() in {"multi", "unknown", "auto"}:
        return text.lower()
    m = _LOCALE_RE.match(text)
    if not m:
        return None
    lang, region = m.group(1).lower(), m.group(2)
    return f"{lang}-{region.upper()}" if region else lang


def primary(locale: str | None) -> str | None:
    if not locale:
        return None
    return locale.split("-", 1)[0]


def languages_of(value) -> set[str]:
    """Primary languages named by a field value (a string or a list)."""
    values = value if isinstance(value, list | tuple | set) else [value]
    out = set()
    for v in values:
        p = primary(normalise_locale(v))
        if p:
            out.add(p)
    return out
