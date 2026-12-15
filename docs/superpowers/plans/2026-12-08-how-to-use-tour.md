# "How to use" Tour Implementation Plan

**Goal:** a guide to every screen, opened from the menu, with a small example on each.

**Architecture:** the words live in `services/guide.py`; the existing `TourDialog` shows them;
`MainWindow` adds the button and its group chooser.

**Spec:** `docs/superpowers/specs/2026-12-08-how-to-use-tour-design.md`

## Global Constraints
- Examples are text only; nothing is written to the books.
- Opens only on click; never changes `tour_seen`.
- Only screens in the person's menu are shown.

## Review Focus
- A role with few screens: empty groups are not offered.
- "What's new" already open when the guide is picked (and the reverse): one window, one highlight.
- A new screen added later without guide words: a test fails.
- Narrow icon-only menu: the button shows its icon and a tooltip.

## Task 1: words and steps
- [ ] `tests/test_guide.py`, then `services/guide.py`:
  `groups(menu: list[str], sections: dict) -> list[str]`,
  `steps(menu: list[str], sections: dict, group: str | None = None) -> list[dict]`

## Task 2: window and button
- [ ] `ui/tour_dialog.py`: `title` argument; a step may carry `group` in place of `version`.
- [ ] `ui/main_window.py`: `guide_btn`, `_guide_menu() -> QMenu`, `show_guide(group=None)`.
- [ ] `ui/icons.py`: icon for the book emoji. (No README change: it does not describe the tours.)
