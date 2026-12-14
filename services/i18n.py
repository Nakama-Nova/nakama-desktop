"""
services/i18n.py

The program's fixed words in other languages. The English wording is the key (services/words.py),
so a screen is written in English as before and anything not listed is shown in English.

    set_language("te")
    tr("✏️  Edit")        # the icon, "*", ":" and counts around the words are kept

Words people typed and data from the server are not looked up: ui/language.py only touches
labels, buttons, hints and headings.
"""

import re

from services.words import WORDS

LANGUAGES = (("te", "తెలుగు"), ("ta", "தமிழ்"), ("kn", "ಕನ್ನಡ"), ("en", "English"), ("hi", "हिन्दी"))
_ORDER = ("te", "ta", "kn", "hi")  # the order of the columns in words.py

# what may stand around the words: icons and bullets before; "*", ":", "…", a count or a version after
_BEFORE = re.compile(r"""[^\w("'“₹&]*""")
_MARKS = ("...", "*", ":", "…", "›", "→", "▾")


def _words(text: str) -> str:
    """`text` without what trails the words. Plain string work: no pattern to backtrack in."""
    while True:
        text = text.rstrip()
        mark = next((m for m in _MARKS if text.endswith(m)), None)
        if mark:
            text = text[: -len(mark)]
            continue
        opened = text.rfind("(")
        if text.endswith(")") and opened >= 0 and text[opened + 1 : -1].isdigit():  # "(3)"
            text = text[:opened]
            continue
        head = text.rstrip("0123456789.")
        number = text[len(head) :]
        dot = head.removesuffix("v").rstrip()
        if number[:1].isdigit() and dot.endswith("·"):  # "· v3.18.0"
            text = dot[:-1]
        elif number.isdigit() and head[-1:].isspace():  # " 12"
            text = head
        else:
            return text


_language = "en"
_table: dict[str, str] = {}
_capitals: dict[str, str] = {}


def _load(code: str) -> dict[str, str]:
    column = _ORDER.index(code) + 1
    rows = (line.split("|") for line in WORDS.strip().splitlines())
    return {row[0].replace("\\n", "\n"): row[column].replace("\\n", "\n") for row in rows}


def set_language(code: str) -> None:
    global _language, _table, _capitals
    _language = code if code in _ORDER else "en"
    _table = _load(_language) if _language != "en" else {}
    _capitals = {key.upper(): value for key, value in _table.items()}


def language() -> str:
    return _language


def tr(text: str) -> str:
    """`text` in the chosen language, or `text` itself when it is not listed."""
    if not _table or not text:
        return text
    if text in _table:
        return _table[text]
    before = _BEFORE.match(text).group()
    core = _words(text[len(before) :])
    after = text[len(before) + len(core) :]
    plain = re.sub(r"&(?=\w)", "", core)  # "&Yes": the underlined-letter mark
    found = _table.get(core) or _table.get(plain)
    if found is None and core.isupper():  # the side panel's headings are shown in capitals
        found = _capitals.get(core)
    return text if found is None else before + found + after
