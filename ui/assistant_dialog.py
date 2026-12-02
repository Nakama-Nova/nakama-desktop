"""
ui/assistant_dialog.py

The chat box: ask about the shop in plain words and read the answer. It is a window of its own
that stays open beside the screens (Ctrl+J, or "Ask" in the top bar). The server answers only
from what this person's role may see and can look things up but never change them, so this
window has no buttons that do anything except ask.

The conversation lives in this window only (nothing is saved on the PC) and ends when the
person signs out.
"""

import html
import re

from PyQt6 import sip
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QTextDocument
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from services.api_client import SessionExpiredError
from services.assistant_service import AssistantError, AssistantService
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Spacing, Theme
from ui.workers import run_async

WELCOME = "Ask about your shop: sales, stock, orders, attendance, pay. I can look things up, but I cannot change anything."
PRIVACY = "Your question and the shop data that answers it are sent to the assistant service. It only looks at what your role may see."
THINKING = "Looking that up…"


def markdown_html(text: str) -> str:
    """The reply as rich text (lists, bold, tables). Links and images are not followed."""
    doc = QTextDocument()
    doc.setMarkdown(text)
    body = re.search(r"<body[^>]*>(.*)</body>", doc.toHtml(), re.S)
    return body.group(1) if body else html.escape(text).replace("\n", "<br>")


def _row(inner: str, mine: bool, background: str) -> str:
    """One chat message: mine on the right, the assistant's on the left."""
    gap = '<td width="14%"></td>'
    cell = f'<td bgcolor="{background}" style="color:{Colors.TEXT_PRIMARY};">{inner}</td>'
    cells = gap + cell if mine else cell + gap
    return f'<table width="100%" cellspacing="0" cellpadding="8" style="margin-bottom:8px;"><tr>{cells}</tr></table>'


class AssistantDialog(QDialog):
    def __init__(self, parent=None, service: AssistantService | None = None, suggestions: list | None = None):
        super().__init__(parent)
        self._service = service or AssistantService()
        self._turns: list[dict] = []  # {"role": "user"|"assistant", "content": str, "error": bool}
        self._busy = False
        self._generation = 0  # a Clear while a question is out makes its late answer a no-op
        self.setWindowTitle("Ask about your shop")
        self.setModal(False)
        self.resize(520, 660)
        self.setMinimumSize(380, 420)
        self.setStyleSheet(f"background-color: {Colors.BG};")

        root = QVBoxLayout(self)
        root.setContentsMargins(Spacing.MD, Spacing.MD, Spacing.MD, Spacing.MD)
        root.setSpacing(Spacing.SM)

        title = QLabel("Ask about your shop")
        title.setStyleSheet(
            f"font-family: '{Fonts.HEADING_FAMILY}', Georgia, serif; font-size: {Fonts.HEADING_LG}px;"
            f" font-weight: bold; color: {Colors.BRAND_BROWN}; background: transparent;"
        )
        root.addWidget(title)

        self.transcript = QTextBrowser()
        self.transcript.setOpenLinks(False)
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setStyleSheet(
            f"QTextBrowser {{ background: {Colors.CARD_BG}; border: 1px solid {Colors.CARD_BORDER};"
            f" border-radius: 8px; padding: 6px; font-size: {Fonts.BODY}px; }}"
        )
        root.addWidget(self.transcript, 1)

        # Sample questions for this role; they vanish once the conversation starts
        self.chips = QWidget()
        chips_row = QVBoxLayout(self.chips)  # one under another: long questions must not widen the window
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(Spacing.XS)
        self.suggestion_buttons: list[IconButton] = []
        for text in (suggestions or [])[:4]:
            chip = IconButton(text)
            chip.setStyleSheet(Theme.btn_secondary() + " QPushButton { text-align: left; }")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, q=text: self.send(q))
            chips_row.addWidget(chip)
            self.suggestion_buttons.append(chip)
        root.addWidget(self.chips)
        self.chips.setVisible(bool(self.suggestion_buttons))

        row = QHBoxLayout()
        row.setSpacing(Spacing.SM)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type your question and press Enter")
        self.input.setMaxLength(2000)  # the server's limit
        self.input.setStyleSheet(Theme.input_style())
        self.input.returnPressed.connect(self._send_typed)
        self.send_btn = IconButton("Ask")
        self.send_btn.setStyleSheet(Theme.btn_primary())
        self.send_btn.clicked.connect(self._send_typed)
        self.clear_btn = IconButton("New chat")
        self.clear_btn.setStyleSheet(Theme.btn_secondary())
        self.clear_btn.clicked.connect(self.clear)
        row.addWidget(self.input, 1)
        row.addWidget(self.send_btn)
        row.addWidget(self.clear_btn)
        root.addLayout(row)

        note = QLabel(PRIVACY)
        note.setWordWrap(True)
        note.setStyleSheet(f"font-size: {Fonts.CAPTION}px; color: {Colors.TEXT_MUTED}; background: transparent;")
        root.addWidget(note)
        self._render()

    # ---------------------------------------------------------------- asking
    def _send_typed(self):
        self.send(self.input.text())

    def send(self, text: str) -> bool:
        """Ask `text`. False when it was empty or an answer is still on its way."""
        text = (text or "").strip()
        if not text or self._busy:
            return False
        history = [t for t in self._turns if not t.get("error")]
        self._turns.append({"role": "user", "content": text})
        self.input.clear()
        self._set_busy(True)
        generation = self._generation

        def done(out):
            if sip.isdeleted(self) or generation != self._generation:
                return
            self._turns.append({"role": "assistant", "content": out["reply"]})
            self._set_busy(False)

        def failed(exc):
            if sip.isdeleted(self) or generation != self._generation:
                return
            if isinstance(exc, SessionExpiredError):  # the main window has already signed the person out
                self._set_busy(False)
                return
            if not isinstance(exc, AssistantError):
                exc = AssistantError("Something went wrong asking that. Try again.")
            self._turns.append({"role": "assistant", "content": str(exc), "error": True})
            self._set_busy(False)

        run_async(lambda: self._service.ask(text, history), done, failed)
        return True

    def _set_busy(self, busy: bool):
        self._busy = busy
        for w in (self.input, self.send_btn, *self.suggestion_buttons):
            w.setEnabled(not busy)
        self.chips.setVisible(bool(self.suggestion_buttons) and not self._turns)
        self._render()
        if not busy:
            self.input.setFocus()

    def clear(self):
        """Start a new chat. An answer still on its way is dropped."""
        self._generation += 1
        self._turns = []
        self._set_busy(False)

    # ---------------------------------------------------------------- showing
    def _render(self):
        parts = []
        if not self._turns:
            parts.append(_row(f'<span style="color:{Colors.TEXT_SECONDARY};">{html.escape(WELCOME)}</span>', False, Colors.CARD_BG))
        for t in self._turns:
            if t["role"] == "user":
                parts.append(_row(html.escape(t["content"]).replace("\n", "<br>"), True, Colors.SIDEBAR_ACTIVE))
            elif t.get("error"):
                parts.append(_row(html.escape(t["content"]), False, Colors.ERROR_BG))
            else:
                parts.append(_row(markdown_html(t["content"]), False, Colors.CARD_BG))
        if self._busy:
            parts.append(_row(f'<i style="color:{Colors.TEXT_MUTED};">{THINKING}</i>', False, Colors.CARD_BG))
        self.transcript.setHtml("".join(parts))
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum())

    def transcript_text(self) -> str:
        return self.transcript.toPlainText()
