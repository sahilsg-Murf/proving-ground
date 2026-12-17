import pytest

from proving_ground.setup import lang


def test_devanagari_and_romanized_hindi():
    assert lang.text_profile(["आपकी ईएमआई कब है"]) == {"hi": {"devanagari"}}
    p = lang.text_profile(["Namaste ji, aapki EMI ki date nikal gayi hai, kya aap payment"])
    assert p["hi"] == {"latin"}


def test_instruction_to_write_hinglish_counts_as_romanized():
    assert "latin" in lang.text_profile(["Always reply in Hinglish."])["hi"]


def test_english_only():
    text = ("You are a support agent. Help the caller track an order and book a repair "
            "visit. Confirm the order number and the phone number before you create a ticket.")
    assert lang.text_profile([text]) == {"en": {"latin"}}


@pytest.mark.parametrize("value,expected", [
    ("Language.HI_IN", "hi-IN"), ("hi_IN", "hi-IN"), ("en", "en"), ("en-us", "en-US"),
    ("multi", "multi"), (None, None), ("not a locale", None),
])
def test_normalise_locale(value, expected):
    assert lang.normalise_locale(value) == expected


def test_languages_of_list():
    assert lang.languages_of(["hi-IN", "en"]) == {"hi", "en"}
