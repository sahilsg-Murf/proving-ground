import random

import pytest

from proving_ground.refs.model import MASK
from proving_ground.stt.normalise import normalise, normalise_text
from proving_ground.stt.wer import align, corpus_wer

AMOUNT = [
    "₹1,25,000", "1.25 lakh", "125 hazaar", "ek lakh pachchis hazaar", "ek lakh pacchis hajar",
    "एक लाख पच्चीस हज़ार", "one lakh twenty five thousand", "sawa lakh", "Rs. 125000",
    "125000 rupaye", "१,२५,०००",
]


@pytest.mark.parametrize("text", AMOUNT)
def test_amounts_fold_to_one_form(text):
    assert normalise_text(text) == "125000"


@pytest.mark.parametrize(("text", "expected"), [
    ("dedh lakh", "150000"), ("dhai hazaar", "2500"), ("saadhe teen lakh", "350000"),
    ("paune do lakh", "175000"), ("two hundred and fifty", "250"),
    ("teen sau pachas", "350"), ("do crore", "20000000"),
    ("nine eight seven six five four three two one zero", "9876543210"),
    ("98765 43210", "9876543210"),
    ("Haan, kal tak kar dunga.", "haan kal tak kar dunga"),
    ("मेरा EMI १२५०० है।", "मेरा emi 12500 है"),
    ("payment de do", "payment de do"),  # "do" is "give" here, not two
    ("I do not know", "i do not know"),
    ("account <unk> number", f"account {MASK} number"),
])
def test_normalise(text, expected):
    assert normalise_text(text) == expected


def test_devanagari_marks_survive():
    assert normalise("नहीं, ठीक है।") == ["नहीं", "ठीक", "है"]


def test_mask_matches_one_word_or_none():
    ref = normalise("mera account <unk> hai")
    assert align(ref, normalise("mera account 1234 hai")).errors == 0
    assert align(ref, normalise("mera account hai")).errors == 0
    assert align(ref, normalise("mera account 12 34 hai")).errors == 1  # one insertion
    assert normalise_text("EMI 5000 2 months") == "emi 5000 2 months"
    assert align(ref, normalise("mera account 1234 hai")).ref_words == 3


def test_alignment_counts():
    al = align(["a", "b", "c", "d"], ["a", "x", "c", "d", "e"])
    assert (al.subs, al.dels, al.ins, al.errors, al.ref_words) == (1, 0, 1, 2, 4)
    assert al.wer == pytest.approx(0.5)


def test_wer_matches_jiwer_within_a_tenth_of_a_point():
    jiwer = pytest.importorskip("jiwer")
    rng = random.Random(7)  # noqa: S311 - a fixed corpus, not security
    vocab = "haan ji nahi emi kal tak payment account number hai main kar dunga".split()  # noqa: SIM905
    refs, hyps = [], []
    for _ in range(300):
        ref = [rng.choice(vocab) for _ in range(rng.randint(1, 12))]
        hyp = list(ref)
        for _ in range(rng.randint(0, 4)):
            op = rng.random()
            if op < 0.4 and hyp:
                hyp[rng.randrange(len(hyp))] = rng.choice(vocab)
            elif op < 0.7 and hyp:
                hyp.pop(rng.randrange(len(hyp)))
            else:
                hyp.insert(rng.randrange(len(hyp) + 1), rng.choice(vocab))
        refs.append(" ".join(ref))
        hyps.append(" ".join(hyp) or "haan")
    ours = corpus_wer([align(r.split(), h.split()) for r, h in zip(refs, hyps, strict=True)])
    theirs = jiwer.wer(refs, hyps)
    assert abs(ours - theirs) * 100 < 0.1
    for r, h in zip(refs[:50], hyps[:50], strict=True):
        assert align(r.split(), h.split()).wer == pytest.approx(jiwer.wer(r, h))
