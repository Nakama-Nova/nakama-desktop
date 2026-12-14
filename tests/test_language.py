"""The language choice: the lookup, and that only the screens' own words are changed."""

from services import i18n


def test_lookup_keeps_marks_and_falls_back_to_english():
    i18n.set_language("te")
    try:
        save = i18n.tr("Save changes")
        assert save != "Save changes"
        assert i18n.tr("+  Save changes *") == f"+  {save} *"
        assert i18n.tr("Ramesh Kumar") == "Ramesh Kumar"
    finally:
        i18n.set_language("en")
    assert i18n.tr("Save changes") == "Save changes"


def test_every_line_of_the_dictionary_has_all_languages():
    from services.words import WORDS

    assert [line for line in WORDS.strip().split("\n") if len(line.split("|")) != 5 or not all(line.split("|"))] == []
