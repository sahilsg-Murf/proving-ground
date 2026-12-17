"""Text normalisation for scoring.

The same function runs on references and hypotheses. It folds the differences that
are not errors to a listener: case, punctuation, Unicode form, Devanagari digits and
how an amount is written. "₹1,25,000", "1.25 lakh", "ek lakh pachchis hazaar" and
"एक लाख पच्चीस हज़ार" all become "125000". Currency markers are dropped.

It does not transliterate: Hindi that comes back romanized when the reference is
in Devanagari is counted as wrong words, and also shows in the script-match metric.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from ..refs.model import MASK

_EN_UNITS = """zero one two three four five six seven eight nine ten eleven twelve thirteen
fourteen fifteen sixteen seventeen eighteen nineteen""".split()  # noqa: SIM905
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
            "eighty": 80, "ninety": 90}

# 1..99 in romanized Hindi (one common spelling each; variants fold by _skeleton).
_HI_ROMAN = """ek do teen char paanch chhah saat aath nau das gyarah barah terah chaudah
pandrah solah satrah atharah unnis bees ikkis bais teis chaubis pachchis chhabbis sattais
atthais untis tees iktis battis taintis chauntis paintis chhattis saintis adtis untalis
chalis iktalis bayalis taintalis chavalis paintalis chhiyalis saintalis adtalis unchas
pachas ikyavan bavan tirpan chauvan pachpan chhappan sattavan atthavan unsath saath iksath
basath tirsath chausath painsath chhiyasath sadsath adsath unhattar sattar ikhattar bahattar
tihattar chauhattar pachhattar chhihattar satattar athhattar unyasi assi ikyasi bayasi
tirasi chaurasi pachasi chhiyasi sattasi atthasi navasi nabbe ikyanve baanve tiranve
chauranve pachanve chhiyanve sattanve atthanve ninyanve""".split()  # noqa: SIM905

_HI_DEVA = """एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह
अठारह उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस
बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस
चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन
सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर
इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी
तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानबे बानवे तिरानवे चौरानवे
पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे""".split()  # noqa: SIM905

assert len(_HI_ROMAN) == 99 and len(_HI_DEVA) == 99  # noqa: S101

# Extra spellings that the skeleton does not fold.
_ROMAN_EXTRA = {"shunya": 0, "chhe": 6, "che": 6, "chh": 6, "chaar": 4, "paanch": 5,
                "panch": 5, "nao": 9, "gyara": 11, "bara": 12, "pandra": 15, "sola": 16,
                "satra": 17, "athara": 18, "unees": 19, "bis": 20, "tis": 30, "pachis": 25,
                "pacchis": 25, "pachaas": 50, "saath": 60, "sath": 60, "assi": 80}
_DEVA_EXTRA = {"शून्य": 0, "पांच": 5, "छः": 6, "छे": 6, "पन्द्रह": 15, "बाइस": 22, "तेइस": 23,
               "सत्ताइस": 27, "अट्ठाइस": 28, "पैंतीस": 35, "चवालिस": 44, "इक्यानवे": 91}

# value of a multiplier word
_MULT = {"hundred": 100, "sau": 100, "सौ": 100, "thousand": 1000, "hazaar": 1000,
         "hazar": 1000, "hajar": 1000, "hajaar": 1000, "हज़ार": 1000, "हजार": 1000,
         "lakh": 100000, "lac": 100000, "lakhs": 100000, "laakh": 100000, "लाख": 100000,
         "crore": 10**7, "crores": 10**7, "karod": 10**7, "karor": 10**7, "करोड़": 10**7,
         "करोड": 10**7, "million": 10**6, "billion": 10**9}
# fractions said before a number or a multiplier
_FRACTION_WORDS = {"dedh": Decimal("1.5"), "derh": Decimal("1.5"), "डेढ़": Decimal("1.5"),
                   "डेढ": Decimal("1.5"), "dhai": Decimal("2.5"), "dhaai": Decimal("2.5"),
                   "ढाई": Decimal("2.5"), "half": Decimal("0.5")}
_PREFIX = {"sawa": ("mul", Decimal("1.25")), "sava": ("mul", Decimal("1.25")),
           "सवा": ("mul", Decimal("1.25")), "saadhe": ("add", Decimal("0.5")),
           "sadhe": ("add", Decimal("0.5")), "साढ़े": ("add", Decimal("0.5")),
           "साढे": ("add", Decimal("0.5")), "paune": ("add", Decimal("-0.25")),
           "पौने": ("add", Decimal("-0.25"))}
_CURRENCY = {"₹", "rs", "inr", "rupees", "rupee", "rupaye", "rupay", "rupiya", "rupaiya",
             "रुपये", "रुपए", "रुपया", "रूपये"}
_AND = {"and", "aur", "और"}
# Words that are numbers only next to another number ("do" is also "give" and English "do").
_AMBIGUOUS = {"do", "दो", "one", "char", "das", "tees", "bis", "sath", "che", "chh", "nao"}


def _skeleton(word: str) -> str:
    w = word.lower()
    for a, b in (("chch", "ch"), ("cch", "ch"), ("chh", "ch"), ("aa", "a"), ("ee", "i"),
                 ("oo", "u"), ("w", "v"), ("ph", "f")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def _small_numbers() -> tuple[dict[str, int], dict[str, int]]:
    exact: dict[str, int] = {w: i for i, w in enumerate(_EN_UNITS)}
    exact.update(_EN_TENS)
    for i, w in enumerate(_HI_ROMAN, start=1):
        exact[w] = i
    for i, w in enumerate(_HI_DEVA, start=1):
        exact[w] = i
    exact.update(_ROMAN_EXTRA)
    exact.update(_DEVA_EXTRA)
    skel: dict[str, int | None] = {}
    for w, v in list(exact.items()):
        if w.isascii() and w not in _EN_UNITS and w not in _EN_TENS:
            k = _skeleton(w)
            skel[k] = v if skel.get(k, v) == v else None  # ambiguous skeletons drop out
    return exact, {k: v for k, v in skel.items() if v is not None}


_EXACT, _SKEL = _small_numbers()
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMERIC = re.compile(r"^\d+(?:\.\d+)?$")
# Punctuation to spaces; keeps letters (incl. combining marks), digits, ₹ and the mask.
_PUNCT = re.compile(r"[^\w\u0900-\u097F₹<>]+")
_GROUPED = re.compile(r"(?<!\d)\d{1,3}(?:,\d{2})*,\d{3}(?!\d)|(?<!\d)\d{1,3}(?:,\d{3})+(?!\d)")


def _word_value(tok: str) -> int | None:
    if tok in _EXACT:
        return _EXACT[tok]
    if tok.isascii() and tok.isalpha():
        return _SKEL.get(_skeleton(tok))
    return None


def _fmt(value: Decimal) -> str:
    value = value.normalize()
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _parse_numbers(tokens: list[str]) -> list[str]:
    """Collapse each run of number words and digits into one canonical number."""
    out: list[str] = []
    i, n = 0, len(tokens)
    while i < n:
        j, total, current, pending, used, last_small = i, Decimal(0), None, None, False, None
        after_hundred = False
        digits_spoken: list[str] = []
        while j < n:
            tok = tokens[j]
            small = None
            if tok in _AMBIGUOUS and current is None and pending is None and not (
                    j + 1 < n and (tokens[j + 1] in _MULT or _NUMERIC.match(tokens[j + 1])
                                   or (_word_value(tokens[j + 1]) is not None
                                       and tokens[j + 1] not in _AMBIGUOUS))):
                break
            if _NUMERIC.match(tok):
                small = Decimal(tok)
            elif tok in _FRACTION_WORDS:
                small = _FRACTION_WORDS[tok]
            elif (v := _word_value(tok)) is not None:
                small = Decimal(v)
            if small is not None:
                if pending is not None:
                    small = small * pending[1] if pending[0] == "mul" else small + pending[1]
                    pending = None
                if current is None:
                    current = small
                elif after_hundred and small < 100:
                    current += small  # "two hundred fifty"
                    after_hundred = small >= 20 and small % 10 == 0  # "...twenty" + "five"
                elif last_small is not None and last_small % 10 == 0 and 20 <= last_small < 100 \
                        and 0 < small < 10 and current == last_small:
                    current += small  # "twenty five"
                else:
                    # Two numbers side by side with no multiplier. Single digits are an ID
                    # read one by one ("nine eight seven"); anything else starts a new number.
                    single = small < 10 and small == small.to_integral_value() and \
                        current < 10 and current == current.to_integral_value()
                    if not single or (digits_spoken and total):
                        break
                    if not digits_spoken and current is not None:
                        digits_spoken.append(_fmt(current))
                    digits_spoken.append(_fmt(small))
                    current = small
                last_small = small
                used = True
                j += 1
                continue
            if tok in _MULT and (used or tok not in ("million", "billion")):
                mult = _MULT[tok]
                base = current if current is not None else (
                    pending[1] if pending and pending[0] == "mul" else Decimal(1))
                if pending is not None and pending[0] == "add" and current is None:
                    break
                pending = None
                if digits_spoken:
                    break
                if mult == 100:
                    current = base * 100
                    after_hundred = True
                else:
                    total += base * mult
                    current = None
                    after_hundred = False
                last_small = None
                used = True
                j += 1
                continue
            if tok in _PREFIX and pending is None and (current is None):
                pending = _PREFIX[tok]
                j += 1
                continue
            if tok in _AND and used and j + 1 < n and (
                    _word_value(tokens[j + 1]) is not None or _NUMERIC.match(tokens[j + 1])):
                j += 1
                continue
            break
        if not used:
            out.append(tokens[i])
            i += 1
            continue
        if digits_spoken and total == 0:
            out.append("".join(digits_spoken))
        else:
            out.append(_fmt(total + (current or 0)))
        i = j
    return out


def _join_digit_runs(tokens: list[str]) -> list[str]:
    """'98765 43210' -> '9876543210' (phone and account numbers grouped differently)."""
    out: list[str] = []
    run: list[str] = []
    for tok in [*tokens, None]:
        if tok is not None and tok.isdigit():
            run.append(tok)
            continue
        if len(run) > 1 and len("".join(run)) >= 6:
            out.append("".join(run))
        else:
            out.extend(run)
        run = []
        if tok is not None:
            out.append(tok)
    return out


def normalise(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text or "")
    text = text.translate(_DEVA_DIGITS)
    text = text.replace("।", " ").replace("॥", " ")
    text = _GROUPED.sub(lambda m: m.group(0).replace(",", ""), text)
    text = text.replace("₹", " ₹ ")
    text = re.sub(r"(\d)\.(?!\d)", r"\1 ", text)  # sentence-final period after a number
    text = re.sub(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)", " ", text)  # 5k -> 5 k, EMI5 -> EMI 5
    tokens = []
    for raw in text.split():
        if raw == MASK:
            tokens.append(MASK)
            continue
        if _NUMERIC.match(raw):
            tokens.append(raw)
            continue
        for part in _PUNCT.sub(" ", raw.replace("_", " ")).split():
            tokens.append(part.lower())
    tokens = [t for t in tokens if t not in _CURRENCY and t != "₹" and t not in ("<", ">")]
    return _join_digit_runs(_parse_numbers(tokens))


def normalise_text(text: str) -> str:
    return " ".join(normalise(text))


def safe_decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None
