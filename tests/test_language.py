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


def test_odd_endings_are_read_at_once():
    i18n.set_language("te")
    try:
        save = i18n.tr("Save changes")
        assert i18n.tr("Save changes (3) · v3.18.0 …") == f"{save} (3) · v3.18.0 …"
        assert i18n.tr("Save changes  12 ...") == f"{save}  12 ..."
        for odd in ("x " + "·1.." * 200 + "x", "x" + "  1" * 200 + "x", "x · " + "." * 2000 + "x"):
            assert i18n.tr(odd) == odd
    finally:
        i18n.set_language("en")


def test_the_loans_screen_reads_in_the_chosen_language():
    """Its lines are put together with figures, so each whole line has to be listed."""
    import re
    from pathlib import Path

    from services import loan_service as ls

    root = Path(__file__).parents[1]
    source = "".join((root / name).read_text(encoding="utf-8") for name in ("ui/loans_screen.py", "services/loan_service.py"))
    wanted = re.findall(r'\btr\(\s*"([^"]+)"', source) + [label for label, _ in ls.AREAS + ls.SOURCES]
    i18n.set_language("te")
    try:
        assert [w for w in wanted if i18n.tr(w) == w] == []
        assert "₹2" in ls.rate_words({"interest_type": "compound", "rate": "2", "rate_basis": "per_100_month"})
    finally:
        i18n.set_language("en")
