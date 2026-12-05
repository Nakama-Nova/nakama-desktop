"""
ui/journal_screen.py

The website's Journal: write a post, add photos, preview it, and publish it. A manager sends
a post for approval; the owner approves it, sends it back with a note, or takes it down.
"""

import re

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QImage, QTextCursor, QTextDocument
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from services.journal_service import JournalService
from services.session import Session
from ui.errors import handle_permissions
from ui.icons import IconButton
from ui.letters_screen import _line, _table
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async

STATUS = {
    "editing": "Draft",
    "submitted": "Waiting for approval",
    "returned": "Sent back",
    "live": "On the website",
    "live_with_changes": "On the website, changes not published",
}
PUBLISH = "site:journal:publish"
PICTURE_WIDTH = 560


def _button(text: str, slot, primary=False) -> IconButton:
    b = IconButton(text)
    b.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    b.setAutoDefault(False)  # Enter in a text box must never publish or delete
    b.clicked.connect(lambda _c=False: slot())
    return b


def _plain_label(text="") -> QLabel:
    """Words people typed: never read as rich text."""
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
    label.setText(text)
    return label


def _escape(text: str) -> str:
    """Show `text` as it is inside Markdown."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~&])", r"\\\1", text)


class Preview(QTextBrowser):
    """Shows a post. It loads only the pictures handed to it: Qt would otherwise read any file
    or network share the text names."""

    def __init__(self):
        super().__init__()
        self.pictures: dict[str, QImage] = {}
        self.setOpenLinks(False)
        # a post is read on the white website, whatever theme this PC uses
        self.setStyleSheet("QTextBrowser { background: #ffffff; color: #222222; padding: 12px; }")

    def loadResource(self, kind: int, url: QUrl):
        found = self.pictures.get(url.toString())
        if found is None:
            blank = QImage(1, 1, QImage.Format.Format_ARGB32)
            blank.fill(0)
            return blank
        return found.scaledToWidth(PICTURE_WIDTH) if found.width() > PICTURE_WIDTH else found

    def show_markdown(self, text: str) -> None:
        self.clear()
        features = QTextDocument.MarkdownFeature.MarkdownDialectCommonMark | QTextDocument.MarkdownFeature.MarkdownNoHTML
        self.document().setMarkdown(text, features)

    def links(self) -> list[str]:
        out = []
        block = self.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.charFormat().isAnchor() and fragment.charFormat().anchorHref():
                    out.append(f"{fragment.text()} → {fragment.charFormat().anchorHref()}")
                it += 1
            block = block.next()
        return out


class JournalEditor(QDialog):
    """One post. `post` is the server's record, or None for a new one (made on the first save)."""

    def __init__(self, parent, post: dict | None, may_publish: bool, svc: JournalService | None = None):
        super().__init__(parent)
        self._svc = svc or JournalService()
        self._may_publish = may_publish
        self.changed = False  # something was saved: the list is out of date
        self.setWindowTitle("Journal post")
        self.resize(900, 700)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)

        self.state = _plain_label()
        root.addWidget(self.state)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        write = QWidget()
        form = QVBoxLayout(write)
        self.title = _line(placeholder="Title (up to 120 characters)")
        self.title.setMaxLength(120)
        self.summary = _line(placeholder="One sentence shown in the list (needed to publish)")
        self.summary.setMaxLength(200)
        self.tags = _line(placeholder="Tags, separated by commas (up to 5)")
        for w in (self.title, self.summary, self.tags):
            form.addWidget(w)
        bar = QHBoxLayout()
        self.format_buttons = [
            _button("Heading", lambda: self._start_line("## ")),
            _button("Bold", lambda: self._wrap("**")),
            _button("Italic", lambda: self._wrap("*")),
            _button("List", lambda: self._start_line("- ")),
            _button("Link…", self._link),
        ]
        for b in self.format_buttons:
            bar.addWidget(b)
        bar.addStretch()
        form.addLayout(bar)
        self.body = QPlainTextEdit()
        self.body.setStyleSheet(Theme.input_style())
        self.body.setPlaceholderText("Write the post here")
        form.addWidget(self.body, 1)
        self.photos = QListWidget()
        self.photos.setMaximumHeight(100)
        form.addWidget(self.photos)
        row = QHBoxLayout()
        self.photo_btn = _button("🖼️  Add photo…", self.add_photo)
        self.insert_btn = _button("Insert in text", self.insert_photo)
        self.cover_btn = _button("Use as cover / remove cover", self.use_as_cover)
        for b in (self.photo_btn, self.insert_btn, self.cover_btn):
            row.addWidget(b)
        row.addStretch()
        form.addLayout(row)
        self.tabs.addTab(write, "Write")

        look = QWidget()
        view = QVBoxLayout(look)
        self.preview = Preview()
        view.addWidget(self.preview, 1)
        self.links = _plain_label()
        view.addWidget(self.links)
        self.tabs.addTab(look, "Preview")
        self.tabs.currentChanged.connect(lambda i: self.show_preview() if i == 1 else None)

        actions = QHBoxLayout()
        self.delete_btn = _button("🗑️  Delete", self.delete)
        self.down_btn = _button("Take off the website", self.take_down)
        actions.addWidget(self.delete_btn)
        actions.addWidget(self.down_btn)
        actions.addStretch()
        close = _button("Close", self.reject)
        self.save_btn = _button("💾  Save draft", self.save)
        self.return_btn = _button("Send back…", self.send_back)
        self.submit_btn = _button("Send for approval", self.submit, primary=True)
        self.publish_btn = _button("Publish", self.publish, primary=True)
        for b in (close, self.save_btn, self.return_btn, self.submit_btn, self.publish_btn):
            actions.addWidget(b)
        root.addLayout(actions)

        self._load(post)
        for signal in (self.title.textChanged, self.summary.textChanged, self.tags.textChanged, self.body.textChanged):
            signal.connect(lambda *_: self._buttons())

    # ------------------------------------------------------------- state
    def _load(self, post: dict | None) -> None:
        self.post = post
        content = (post or {}).get("draft") or (post or {}).get("live") or {}
        self._cover = content.get("cover_photo_id")
        self.title.setText(content.get("title", ""))
        self.summary.setText(content.get("summary", ""))
        self.tags.setText(", ".join(content.get("tags", [])))
        self.body.setPlainText(content.get("body", ""))
        self._saved = self.content()
        self._show_photos()
        self._buttons()

    def content(self) -> dict:
        return {
            "title": self.title.text().strip(),
            "summary": self.summary.text().strip(),
            "body": self.body.toPlainText().strip(),
            "tags": [t.strip() for t in self.tags.text().split(",") if t.strip()],
            "cover_photo_id": self._cover,
        }

    def dirty(self) -> bool:
        return self.content() != self._saved

    def _can_edit(self) -> bool:
        return self.post is None or bool(self.post.get("can_edit"))

    def _publisher(self) -> bool:
        return self._may_publish if self.post is None else bool(self.post.get("can_publish"))

    def _buttons(self) -> None:
        p = self.post or {}
        edit, boss = self._can_edit(), self._publisher()
        submitted = p.get("draft_state") == "submitted"
        waiting = self.post is None or p.get("draft") is not None or self.dirty()
        for w in (self.title, self.summary, self.tags, self.body):
            w.setReadOnly(not edit)
        for b in (self.save_btn, self.photo_btn, self.insert_btn, self.cover_btn, *self.format_buttons):
            b.setVisible(edit)
        self.submit_btn.setVisible(edit and not boss)
        self.submit_btn.setEnabled(waiting and (not submitted or self.dirty()))
        self.publish_btn.setVisible(boss)
        self.publish_btn.setText("Approve and publish" if submitted and not p.get("mine") else "Publish")
        self.publish_btn.setEnabled(waiting)
        self.return_btn.setVisible(boss and submitted)
        self.down_btn.setVisible(boss and p.get("live") is not None)
        self.delete_btn.setVisible(self.post is not None and edit and (boss or not p.get("published_on")))
        if self.post is None:
            words = "New post"
        else:
            words = STATUS["live" if p.get("draft") is None else p.get("draft_state") or "editing"]
            if p.get("live") is not None and p.get("draft") is not None:
                words += " (the website still shows the earlier version)"
            if p.get("review_note"):
                words += f"\nSent back: {p['review_note']}"
            if not edit:
                words += "\nSomeone else wrote this: you can read it."
        self.state.setText(words)

    # ------------------------------------------------------------- writing
    def _wrap(self, mark: str) -> None:
        cursor = self.body.textCursor()
        cursor.insertText(f"{mark}{cursor.selectedText() or 'text'}{mark}")

    def _start_line(self, mark: str) -> None:
        cursor = self.body.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        cursor.insertText(mark)

    def _link(self) -> None:
        address, ok = QInputDialog.getText(self, "Add a link", "Address (https://… or a page of the site such as /shop):")
        if ok and address.strip():
            cursor = self.body.textCursor()
            cursor.insertText(f"[{cursor.selectedText() or 'link'}]({address.strip()})")

    # ------------------------------------------------------------- photos
    def _show_photos(self) -> None:
        row = self.photos.currentRow()
        self.photos.clear()
        for p in (self.post or {}).get("photos", []):
            cover = "   (cover)" if p["id"] == self._cover else ""
            self.photos.addItem(f"{p.get('alt') or 'no description'}{cover}")
        self.photos.setCurrentRow(row)

    def _photo(self) -> dict | None:
        row = self.photos.currentRow()
        found = (self.post or {}).get("photos", [])
        if 0 <= row < len(found):
            return found[row]
        QMessageBox.information(self, "Photos", "Choose a photo in the list first.")
        return None

    @handle_permissions
    def add_photo(self):
        path, _ = QFileDialog.getOpenFileName(self, "Add a photo", "", "Pictures (*.jpg *.jpeg *.png *.webp)")
        if not path:
            return
        alt, ok = QInputDialog.getText(self, "Add a photo", "What does the photo show? (read aloud to people who cannot see it)")
        if not ok or (self.post is None and not self.save()):
            return
        photo = self._svc.upload_photo(self.post["id"], path, alt.strip()[:200])
        self.post = {**self.post, "photos": [*self.post.get("photos", []), photo]}
        self._show_photos()
        self.photos.setCurrentRow(self.photos.count() - 1)

    def insert_photo(self) -> None:
        photo = self._photo()
        if photo:
            words = re.sub(r"[\[\]`\\<]", "", photo.get("alt") or "").strip()  # the server refuses these there
            self.body.textCursor().insertText(f"\n\n![{words}]({photo['url']})\n\n")  # a paragraph of its own

    def use_as_cover(self) -> None:
        photo = self._photo()
        if photo:
            self._cover = None if self._cover == photo["id"] else photo["id"]
            self._show_photos()
            self._buttons()

    # ------------------------------------------------------------- preview
    def show_preview(self) -> None:
        content = self.content()
        photos = (self.post or {}).get("photos", [])
        cover = next((p for p in photos if p["id"] == self._cover), None)
        for p in photos:
            if (p is cover or p["url"] in content["body"]) and p["url"] not in self.preview.pictures:
                image = self._svc.picture(p["url"])  # ponytail: fetched while the window waits; at most 20 small photos
                if image is not None:
                    self.preview.pictures[p["url"]] = image
        parts = [f"# {_escape(content['title'] or 'No title yet')}", _escape(content["summary"] or "No summary yet")]
        if cover:
            # Qt draws no picture whose words are empty
            parts += [f"![cover]({cover['url']})", _escape(f"Cover: {cover.get('alt') or 'no description'}")]
        self.preview.show_markdown("\n\n".join([*parts, content["body"]]))
        described = [f"Photo in the text: {p.get('alt') or 'no description'}" for p in photos if p["url"] in content["body"]]
        links = self.preview.links()
        self.links.setText("\n".join([*described, *(["Links in this post:", *links] if links else ["No links in this post."])]))

    # ------------------------------------------------------------- actions
    @handle_permissions
    def save(self):
        content = self.content()
        if not content["title"]:
            QMessageBox.warning(self, "Check the post", "Give the post a title first.")
            return False
        if self.post is None:
            self.post = self._svc.create(content)
        else:
            self.post = self._svc.save(self.post["id"], content, self.post["version"])
        self.changed = True
        self._saved = content
        self._show_photos()
        self._buttons()
        return True

    def _send(self, step) -> None:
        """Save what is on screen if it differs, then publish or submit that exact version."""
        if (self.post is None or (self._can_edit() and self.dirty())) and not self.save():
            return
        self._load(step(self.post["id"], self.post["version"]))
        self.changed = True

    @handle_permissions
    def submit(self):
        self._send(self._svc.submit)

    @handle_permissions
    def publish(self):
        self._send(self._svc.publish)

    def _unsaved(self) -> bool:
        if self.dirty():
            QMessageBox.warning(self, "Unsaved changes", "You changed the text. Save or publish it first, or close without saving.")
            return True
        return False

    def _sure(self, title: str, text: str) -> bool:
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return QMessageBox.question(self, title, text, yes | no, no) == yes

    @handle_permissions
    def send_back(self):
        if self._unsaved():
            return
        note, ok = QInputDialog.getMultiLineText(self, "Send back", "What should be changed? (up to 500 characters)")
        if ok and note.strip():
            self._load(self._svc.send_back(self.post["id"], self.post["version"], note.strip()[:500]))
            self.changed = True

    @handle_permissions
    def take_down(self):
        if not self._unsaved() and self._sure("Take off the website", "Take this post off the website? It is kept here as a draft."):
            self._load(self._svc.unpublish(self.post["id"], self.post["version"]))
            self.changed = True

    @handle_permissions
    def delete(self):
        live = " It is on the website now." if self.post.get("live") is not None else ""
        if self._sure("Delete post", f"Delete this post and its photos for good?{live}"):
            if self._svc.delete(self.post["id"], self.post["version"]):
                self.changed = True
                super().reject()

    def reject(self):
        if self._can_edit() and self.dirty() and not self._sure("Close", "Close without saving your changes?"):
            return
        super().reject()


class JournalScreen(QWidget):
    def __init__(self):
        super().__init__()
        self._svc = JournalService()
        self._rows: list[dict] = []
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(14)
        head = QHBoxLayout()
        title = QLabel("Journal")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        head.addWidget(_button("🔄  Refresh", self.refresh_data))
        head.addWidget(_button("➕  New post", self._new, primary=True))
        root.addLayout(head)
        hint = _plain_label("Posts for the website's Journal. A manager's post goes on the website when the owner approves it.")
        root.addWidget(hint)
        self.table = _table(["Title", "Status", "Written by", "Changed"], 0)
        self.table.itemSelectionChanged.connect(lambda: self.open_btn.setEnabled(self._current() is not None))
        self.table.doubleClicked.connect(lambda _i: self._open())
        root.addWidget(self.table)
        row = QHBoxLayout()
        self.open_btn = _button("📄  Open", self._open)
        self.open_btn.setEnabled(False)
        row.addWidget(self.open_btn)
        row.addStretch()
        root.addLayout(row)

    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._svc.posts())

    def refresh_async(self, _checked=False):
        load_async(self, self._svc.posts, self._show)

    def _show(self, rows):
        keep = (self._current() or {}).get("id")
        self._rows = rows
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(rows))
        for r, x in enumerate(rows):
            values = [x["title"], STATUS.get(x["status"], x["status"]), "You" if x["mine"] else "Someone else", x["updated_at"][:10]]
            for c, text in enumerate(values):
                self.table.setItem(r, c, QTableWidgetItem(text))
            self.table.setRowHeight(r, 40)
            if x["id"] == keep:
                self.table.selectRow(r)
        self.table.blockSignals(False)
        self.open_btn.setEnabled(self._current() is not None)

    def _current(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self._rows[rows[0].row()] if rows and rows[0].row() < len(self._rows) else None

    def _edit(self, post: dict | None) -> None:
        editor = JournalEditor(self, post, Session.can(PUBLISH), self._svc)
        editor.exec()
        if editor.changed:
            self.refresh_data()

    @handle_permissions
    def _new(self):
        self._edit(None)

    @handle_permissions
    def _open(self):
        x = self._current()
        if x:
            self._edit(self._svc.post(x["id"]))
