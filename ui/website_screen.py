"""
ui/website_screen.py

Change what the website says without anyone touching its code. Nothing reaches visitors
before it has been previewed and published; then it shows within about a minute.
"""

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services.api_client import APIError
from services.session import Session
from services.website_service import WebsiteService
from ui.errors import handle_permissions
from ui.journal_screen import _button, _plain_label
from ui.letters_screen import _combo, _line, _table
from ui.theme import Theme
from ui.website_builder_tabs import FormFieldsTab, PagesTab, PluginsTab, PromosTab
from ui.workers import load_async

REVIEW = "comments:comment:review"
MEDIA = [("No picture or video", "none"), ("A picture", "image"), ("A YouTube video", "youtube"), ("An Instagram reel", "instagram")]
RIBBONS = [("No label", None), ("New", "new"), ("Bestseller", "bestseller"), ("Few left", "few_left"), ("Offer", "offer")]
REVIEW_WORDS = {"pending": "Waiting for you", "approved": "On the website", "hidden": "Hidden"}


PICTURE = 0  # a field's `lines` when it holds a photo, not words


class _Fields(QWidget):
    """A small form that remembers what it was filled with, so a reload never wipes typing."""

    def __init__(self, rows: list[tuple[str, str, str]]):
        super().__init__()
        self.layout_ = QFormLayout(self)
        self.boxes = {}
        for key, label, hint in rows:
            self.boxes[key] = _line(placeholder=hint)
            self.layout_.addRow(label, self.boxes[key])
        self.show_it = QCheckBox("Show it on the website")
        self.layout_.addRow("", self.show_it)
        self._filled = self.values()

    def values(self) -> dict:
        out = {key: box.text().strip() or None for key, box in self.boxes.items()}
        out["enabled"] = self.show_it.isChecked()
        return out

    def dirty(self) -> bool:
        return self.values() != self._filled

    def fill(self, saved: dict | None) -> None:
        for key, box in self.boxes.items():
            box.setText(str((saved or {}).get(key) or ""))
        self.show_it.setChecked(bool((saved or {}).get("enabled")))
        self._filled = self.values()


def _page_of(text: dict) -> str:
    return text["group"].split(":")[0]


def _showing(saved: dict | None) -> str:
    if not saved:
        return "Nothing saved yet."
    return "On the website now." if saved.get("showing_now") else "Saved, but not showing now (switched off or outside its dates)."


class WebsiteScreen(QWidget):
    def __init__(self):
        super().__init__()
        self._svc = WebsiteService()
        self._texts: list = []
        self._key = None
        self._reviews: list = []
        self._customizer_loaded = False

        layout = QVBoxLayout(self)
        layout.addWidget(_plain_label("Change what your website says. Visitors see nothing new until you press Publish."))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.tabs.addTab(self._words_tab(), "Page words")
        self.tabs.addTab(self._top_tab(), "Top bar message")
        self.tabs.addTab(self._banner_tab(), "Home banner")
        self.reviews_page = self._reviews_tab()
        self.tabs.addTab(self.reviews_page, "Customer reviews")
        self.tabs.addTab(self._customizer_tab(), "Theme & layout")
        self.pages_tab = PagesTab(self._svc)
        self.promos_tab = PromosTab(self._svc)
        self.form_fields_tab = FormFieldsTab(self._svc)
        self.plugins_tab = PluginsTab(self._svc)
        self.tabs.addTab(self.pages_tab, "Custom pages")
        self.tabs.addTab(self.promos_tab, "Promo codes")
        self.tabs.addTab(self.form_fields_tab, "Enquiry form")
        self.tabs.addTab(self.plugins_tab, "Plugins & toggles")
        self.tabs.addTab(self._ribbons_tab(), "Product labels")

    # ------------------------------------------------------------- building
    def _words_tab(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        self.which = QListWidget()
        self.which.setWordWrap(True)
        self.which.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.which.currentRowChanged.connect(self._switch)
        left = QVBoxLayout()
        self.page_pick = _combo()  # which page of the website the list shows
        self.page_pick.currentIndexChanged.connect(self._show_page)
        left.addWidget(self.page_pick)
        left.addWidget(self.which)
        row.addLayout(left, 2)
        right = QVBoxLayout()
        self.what = _plain_label()
        self.words = QPlainTextEdit()
        self.words.setStyleSheet(Theme.input_style())
        self.words.textChanged.connect(self._count)
        self.count = _plain_label()
        right.addWidget(self.what)
        right.addWidget(self.words)
        right.addWidget(self.count)
        buttons = QHBoxLayout()
        self.save_button = _button("Save draft", self.save_words)
        self.picture_button = _button("Change picture…", self.change_photo)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.picture_button)
        buttons.addWidget(_button("Put the original back", self.restore_words))
        buttons.addStretch()
        right.addLayout(buttons)
        self.waiting = _plain_label()
        right.addWidget(self.waiting)
        last = QHBoxLayout()
        last.addWidget(_button("Preview on website", self.preview))
        last.addWidget(_button("Publish", self.publish, primary=True))
        last.addWidget(_button("Throw away changes", self.discard))
        last.addStretch()
        right.addLayout(last)
        row.addLayout(right, 3)
        return page

    def _top_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        self.top_state = _plain_label()
        v.addWidget(self.top_state)
        self.top = _Fields(
            [
                ("message", "Message", "Pongal offer: free delivery this week"),
                ("link_url", "Link (optional)", "/shop"),
                ("link_label", "Words on the link", "See the offer"),
                ("starts_on", "From date (optional)", "2026-12-25"),
                ("ends_on", "Until date (optional)", "2027-01-15"),
            ]
        )
        v.addWidget(self.top)
        v.addWidget(_button("Preview and publish", self.save_top, primary=True), alignment=Qt.AlignmentFlag.AlignLeft)
        v.addStretch()
        return page

    def _banner_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        self.banner_state = _plain_label()
        v.addWidget(self.banner_state)
        self.banner = _Fields(
            [
                ("headline", "Headline", "Wedding season beds"),
                ("body", "A few words", "Solid teak, made to your size."),
                ("media_link", "Video link (for a video)", "https://youtu.be/…"),
                ("button_url", "Button goes to (optional)", "/shop"),
                ("button_label", "Words on the button", "See the beds"),
                ("starts_on", "From date (optional)", "2026-12-25"),
                ("ends_on", "Until date (optional)", "2027-01-15"),
            ]
        )
        self.media = _combo()
        for label, kind in MEDIA:
            self.media.addItem(label, kind)
        self.banner.layout_.insertRow(2, "Picture or video", self.media)
        v.addWidget(self.banner)
        buttons = QHBoxLayout()
        buttons.addWidget(_button("Preview and publish", self.save_banner, primary=True))
        buttons.addWidget(_button("Choose a picture…", self.choose_picture))
        buttons.addStretch()
        v.addLayout(buttons)
        v.addStretch()
        return page

    def _reviews_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_plain_label("Customers write these. Only the ones you approve show on the home page."))
        self.reviews = _table(["From", "Words", "Now"], stretch=1)
        self.reviews.setWordWrap(True)
        v.addWidget(self.reviews)
        buttons = QHBoxLayout()
        buttons.addWidget(_button("Show on website", lambda: self.decide("approved"), primary=True))
        buttons.addWidget(_button("Hide", lambda: self.decide("hidden")))
        buttons.addStretch()
        v.addLayout(buttons)
        return page

    def _ribbons_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_plain_label("A small label on a product's photo. Only products shown on the website are listed."))
        self.ribbons = _table(["Product", "Label"], stretch=0)
        v.addWidget(self.ribbons)
        return page

    # ------------------------------------------------------------- loading
    def refresh_data(self, _checked=False):
        self._show(self._fetch())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetch, self._show)

    def _fetch(self) -> dict:
        def _opt(fn, fallback):
            try:
                return fn()
            except Exception:
                return fallback

        may_review = Session.can(REVIEW)
        return {
            "texts": self._svc.texts(),
            "top": self._svc.announcement(),
            "banner": self._svc.banner(),
            "reviews": self._svc.reviews() if may_review else None,
            "ribbons": self._svc.ribbons(),
            "customizer": _opt(self._svc.customizer, {}),
            "pages": _opt(self._svc.pages, []),
            "promos": _opt(self._svc.promos, []),
            "form_fields": _opt(self._svc.form_fields, []),
            "plugins": _opt(self._svc.plugins, {}),
        }

    def _show(self, data: dict) -> None:
        self._show_words(data["texts"])
        self.top_state.setText(_showing(data["top"]))
        if not self.top.dirty():
            self.top.fill(data["top"])
        self._show_banner(data["banner"], keep_typing=True)
        self.tabs.setTabVisible(self.tabs.indexOf(self.reviews_page), data["reviews"] is not None)
        self._show_reviews(data["reviews"] or [])
        self._show_ribbons(data["ribbons"])
        self._show_customizer(data.get("customizer") or {})
        self.pages_tab.load(data.get("pages") or [])
        self.promos_tab.load(data.get("promos") or [])
        self.form_fields_tab.load(data.get("form_fields") or [])
        self.plugins_tab.load(data.get("plugins") or {})

    # ------------------------------------------------------------- page words
    def _field(self) -> dict | None:
        return next((t for t in self._texts if t["key"] == self._key), None)

    def _shown(self, field: dict) -> str:
        """The draft if one is waiting, else what visitors see."""
        words = field.get("draft") if field.get("draft") is not None else field["value"]
        return words or field["original"]

    def _drafts(self) -> int:
        return sum(t.get("draft") is not None for t in self._texts)

    def words_dirty(self) -> bool:
        field = self._field()
        return field is not None and field["lines"] != PICTURE and self.words.toPlainText() != self._shown(field)

    def _show_words(self, texts: list) -> None:
        typing = self.words.toPlainText() if self.words_dirty() else None
        self._texts = texts
        keys = [t["key"] for t in texts]
        row = keys.index(self._key) if self._key in keys else 0
        self.which.blockSignals(True)
        self.which.clear()
        for t in texts:
            mark = "  (not published)" if t.get("draft") is not None else "  ✎" if t["value"] is not None else ""
            self.which.addItem(f"{t['group']} · {t['label']}{mark}")
        n = self._drafts()
        self.waiting.setText(f"{n} change{'s' if n > 1 else ''} waiting to be published." if n else "Your website is up to date.")
        self.which.setCurrentRow(row)
        self.which.blockSignals(False)
        self._pick(row)
        self._list_pages()
        if typing is not None:
            self.words.setPlainText(typing)

    def _list_pages(self) -> None:
        """"Home page: top" belongs to the page "Home page"."""
        pages = list(dict.fromkeys(_page_of(t) for t in self._texts))
        field = self._field()
        self.page_pick.blockSignals(True)
        self.page_pick.clear()
        for name in pages:
            self.page_pick.addItem(name, name)
        if field:
            self.page_pick.setCurrentIndex(pages.index(_page_of(field)))
        self.page_pick.blockSignals(False)
        self._hide_other_pages()

    def _hide_other_pages(self) -> None:
        for i, t in enumerate(self._texts):
            self.which.item(i).setHidden(_page_of(t) != self.page_pick.currentData())

    def _show_page(self, _index: int) -> None:
        name = self.page_pick.currentData()
        first = next((i for i, t in enumerate(self._texts) if _page_of(t) == name), None)
        self._hide_other_pages()
        if first is not None:
            self.which.setCurrentRow(first)  # keeps what was typed, as a draft
            self.page_pick.setCurrentIndex(self.page_pick.findData(name))

    def _switch(self, row: int) -> None:
        """Moving to another text keeps what was typed, as a draft."""
        if self.words_dirty():
            self._save_text(self.words.toPlainText().strip())
            self.which.blockSignals(True)
            self.which.setCurrentRow(row)
            self.which.blockSignals(False)
        self._pick(row)

    def _pick(self, row: int) -> None:
        if not 0 <= row < len(self._texts):
            return
        field = self._texts[row]
        self._key = field["key"]
        self.what.setText(f"{field['group']}\n{field['label']}")
        photo = field["lines"] == PICTURE
        self.words.setVisible(not photo)
        self.save_button.setVisible(not photo)
        self.picture_button.setVisible(photo)
        empty = "Empty: the website shows its own words here. What you type replaces them."
        self.words.setPlaceholderText(empty if not field["original"] else "")
        self.words.setPlainText(self._shown(field))
        self._count()

    def _count(self) -> None:
        field = self._field()
        if field and field["lines"] == PICTURE:
            own = field["draft"] if field.get("draft") is not None else field["value"]
            waiting = " (not published yet)" if field.get("draft") is not None else ""
            self.count.setText(("Your own photo" if own else "The photo that came with the website") + waiting + ".")
        elif field:
            self.count.setText(f"{len(self.words.toPlainText())} of {field['max_length']} letters")

    def _save_text(self, value: str | None) -> bool:
        field = self._field()
        if value and field and len(value) > field["max_length"]:
            QMessageBox.warning(self, "Too long", f"Keep it under {field['max_length']} letters.")
            return False
        try:
            texts = self._svc.save_text(self._key, value)
        except APIError:
            return False  # the reason has been shown
        self._texts = []  # nothing typed is left to keep
        self._show_words(texts)
        self.count.setText("Draft saved.")
        return True

    def _save_typed(self) -> bool:
        """Before previewing or publishing: what is in the box counts too."""
        return not self.words_dirty() or self._save_text(self.words.toPlainText().strip())

    @handle_permissions
    def save_words(self):
        if self._field():
            self._save_text(self.words.toPlainText().strip())

    @handle_permissions
    def change_photo(self):
        field = self._field()
        if not field:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Photo for the website", "", "Pictures (*.jpg *.jpeg *.png *.webp)")
        if not path:
            return
        try:
            texts = self._svc.text_picture(field["key"], path)
        except APIError:
            return  # the reason has been shown
        self._texts = []
        self._show_words(texts)
        self.count.setText("Photo added. Press Preview on website to see it.")

    @handle_permissions
    def restore_words(self):
        if self._field():
            self._save_text(None)

    @handle_permissions
    def preview(self):
        if not self._save_typed():
            return
        try:
            link = self._svc.preview_link()
        except APIError:
            return
        QDesktopServices.openUrl(QUrl(link))

    @handle_permissions
    def publish(self):
        if not self._save_typed():
            return
        n = self._drafts()
        if not n:
            QMessageBox.information(self, "Publish", "Nothing is waiting: your website is up to date.")
            return
        if not self._confirm(f"Put {n} change{'s' if n > 1 else ''} on your website now?\n\nTip: Preview on website shows them first.", "Publish"):
            return
        try:
            texts = self._svc.publish_texts()
        except APIError:
            return
        self._texts = []
        self._show_words(texts)
        self.waiting.setText("Published. Your website shows it in about a minute.")

    @handle_permissions
    def discard(self):
        if not (self._drafts() or self.words_dirty()):
            return
        if not self._confirm("Throw away every change that is not published?", "Throw away"):
            return
        try:
            texts = self._svc.discard_texts()
        except APIError:
            return
        self._texts = []
        self._show_words(texts)

    def _confirm(self, words: str, yes: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Preview")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(words)
        go = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Keep editing", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is go

    def _preview_of(self, body: dict, lines: list) -> bool:
        """The final look before a top bar message or a banner is saved."""
        seen = "\n".join(x for x in lines if x)
        dates = " ".join(f"{word} {body[key]}" for word, key in (("From", "starts_on"), ("Until", "ends_on")) if body.get(key))
        if body["enabled"]:
            return self._confirm(f"Visitors will see:\n\n{seen}\n\n{dates}".strip(), "Publish")
        return self._confirm(f"{seen}\n\nIt stays hidden, because Show it on the website is not ticked.", "Save hidden")

    # ------------------------------------------------------------- top bar and banner
    @handle_permissions
    def save_top(self):
        body = self.top.values()
        if not body["message"]:
            QMessageBox.information(self, "Top bar", "Write the message first.")
            return
        link = f"[ {body['link_label'] or 'Learn more'} → {body['link_url']} ]" if body["link_url"] else ""
        if not self._preview_of(body, [body["message"], link]):
            return
        try:
            saved = self._svc.save_announcement(body)
        except APIError:
            return
        self.top.fill(saved)
        self.top_state.setText(_showing(saved))

    def _show_banner(self, saved: dict | None, keep_typing=False) -> None:
        self.banner_state.setText(_showing(saved))
        if keep_typing and self.banner.dirty():
            return
        self.banner.fill(saved)
        self.media.setCurrentIndex(max(0, self.media.findData((saved or {}).get("media_kind", "none"))))

    def _put_banner(self) -> dict | None:
        body = self.banner.values()
        if not body["headline"]:
            QMessageBox.information(self, "Home banner", "Write a headline first.")
            return None
        body["media_kind"] = self.media.currentData()
        media = f"({self.media.currentText()})" if body["media_kind"] != "none" else ""
        button = f"[ {body['button_label'] or 'Learn more'} → {body['button_url']} ]" if body["button_url"] else ""
        if not self._preview_of(body, [body["headline"].upper(), body["body"], media, button]):
            return None
        try:
            return self._svc.save_banner(body)
        except APIError:
            return None

    @handle_permissions
    def save_banner(self):
        saved = self._put_banner()
        if saved:
            self._show_banner(saved)

    @handle_permissions
    def choose_picture(self):
        path, _ = QFileDialog.getOpenFileName(self, "Picture for the banner", "", "Pictures (*.jpg *.jpeg *.png *.webp)")
        if not path:
            return
        self.media.setCurrentIndex(self.media.findData("image"))
        if not self._put_banner():  # the picture belongs to a saved banner
            return
        try:
            saved = self._svc.banner_picture(path)
        except APIError:
            return
        self._show_banner(saved)
        QMessageBox.information(self, "Home banner", "Picture added.")

    # ------------------------------------------------------------- reviews and labels
    def _show_reviews(self, rows: list) -> None:
        self._reviews = rows
        self.reviews.setRowCount(len(rows))
        for r, c in enumerate(rows):
            who = ", ".join(x for x in (c.get("display_name"), c.get("place")) if x)
            for col, text in enumerate((who, c.get("body", ""), REVIEW_WORDS.get(c.get("status"), c.get("status", "")))):
                self.reviews.setItem(r, col, QTableWidgetItem(text))
        self.reviews.resizeRowsToContents()

    @handle_permissions
    def decide(self, status: str):
        row = self.reviews.currentRow()
        if not 0 <= row < len(self._reviews):
            QMessageBox.information(self, "Customer reviews", "Choose a review in the list first.")
            return
        try:
            self._svc.decide_review(self._reviews[row]["id"], status)
            self._show_reviews(self._svc.reviews())
        except APIError:
            return

    def _show_ribbons(self, rows: list) -> None:
        self.ribbons.setRowCount(len(rows))
        for r, p in enumerate(rows):
            self.ribbons.setItem(r, 0, QTableWidgetItem(p["name"]))
            box = _combo()
            for label, value in RIBBONS:
                box.addItem(label, value)
            box.setCurrentIndex(max(0, box.findData(p.get("ribbon"))))
            box.activated.connect(lambda _i, item=p["item_id"], b=box: self.set_ribbon(item, b.currentData()))
            self.ribbons.setCellWidget(r, 1, box)

    @handle_permissions
    def set_ribbon(self, item_id: str, ribbon: str | None):
        try:
            self._svc.set_ribbon(item_id, ribbon)
        except APIError:
            return

    # ------------------------------------------------------------- theme & layout
    def _customizer_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(_plain_label("Choose a look for the storefront, toggle live widgets, and reorder homepage sections."))

        form = QFormLayout()
        self.theme_preset = _combo()
        self.theme_accent = _line(placeholder="#BF830B (leave blank for preset colour)")
        form.addRow("Theme preset", self.theme_preset)
        form.addRow("Accent colour", self.theme_accent)
        v.addLayout(form)

        toggles = QHBoxLayout()
        self.chk_visitors = QCheckBox("Visitor counter in footer")
        self.chk_clock = QCheckBox("Live date & clock in footer")
        self.chk_map = QCheckBox("Store locations map on Contact page")
        toggles.addWidget(self.chk_visitors)
        toggles.addWidget(self.chk_clock)
        toggles.addWidget(self.chk_map)
        toggles.addStretch()
        v.addLayout(toggles)

        v.addWidget(_plain_label("Homepage sections (check to show, select and move Up / Down to reorder):"))
        sec_row = QHBoxLayout()
        self.sections_list = QListWidget()
        sec_row.addWidget(self.sections_list, 1)
        move_col = QVBoxLayout()
        move_col.addWidget(_button("Move Up", lambda: self._move_section(-1)))
        move_col.addWidget(_button("Move Down", lambda: self._move_section(1)))
        move_col.addStretch()
        sec_row.addLayout(move_col)
        v.addLayout(sec_row)

        actions = QHBoxLayout()
        actions.addWidget(_button("Save & publish", lambda: self.save_customizer(True)))
        actions.addWidget(_button("Save draft", lambda: self.save_customizer(False)))
        actions.addWidget(_button("Preview on website", self.preview))
        actions.addStretch()
        v.addLayout(actions)
        self.customizer_state = _plain_label()
        v.addWidget(self.customizer_state)
        return page

    def _show_customizer(self, data: dict) -> None:
        if not data:
            return
        if not self._customizer_loaded:
            self.theme_preset.clear()
            for p in data.get("presets") or []:
                self.theme_preset.addItem(f"{p['name']} — {p['description']}", p["id"])
            theme = data.get("theme") or {}
            idx = self.theme_preset.findData(theme.get("preset") or "heritage")
            if idx >= 0:
                self.theme_preset.setCurrentIndex(idx)
            self.theme_accent.setText(str(theme.get("accent_color") or ""))
            self.chk_visitors.setChecked(theme.get("show_visitor_counter", True))
            self.chk_clock.setChecked(theme.get("show_live_clock", True))
            self.chk_map.setChecked(theme.get("show_locations_map", True))

            self.sections_list.clear()
            for sec in data.get("sections") or []:
                item = QListWidgetItem(sec.get("label") or sec["id"])
                item.setData(Qt.ItemDataRole.UserRole, sec["id"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if sec.get("enabled", True) else Qt.CheckState.Unchecked)
                self.sections_list.addItem(item)
            self._customizer_loaded = True

        self.customizer_state.setText(
            "Draft changes waiting to be published." if data.get("has_draft") else "Live on the website."
        )

    def _move_section(self, delta: int) -> None:
        row = self.sections_list.currentRow()
        nxt = row + delta
        if row < 0 or not 0 <= nxt < self.sections_list.count():
            return
        item = self.sections_list.takeItem(row)
        self.sections_list.insertItem(nxt, item)
        self.sections_list.setCurrentRow(nxt)

    @handle_permissions
    def save_customizer(self, publish_now: bool):
        sections = []
        for i in range(self.sections_list.count()):
            item = self.sections_list.item(i)
            sections.append({
                "id": item.data(Qt.ItemDataRole.UserRole),
                "label": item.text(),
                "enabled": item.checkState() == Qt.CheckState.Checked,
            })
        body = {
            "theme": {
                "preset": self.theme_preset.currentData() or "heritage",
                "accent_color": self.theme_accent.text().strip(),
                "show_visitor_counter": self.chk_visitors.isChecked(),
                "show_live_clock": self.chk_clock.isChecked(),
                "show_locations_map": self.chk_map.isChecked(),
            },
            "sections": sections,
            "publish_now": publish_now,
        }
        try:
            saved = self._svc.save_customizer(body)
        except APIError as exc:
            QMessageBox.warning(self, "Theme & layout", str(exc))
            return
        self._customizer_loaded = False
        self._show_customizer(saved)
        QMessageBox.information(
            self,
            "Theme & layout",
            "Published to the website." if publish_now else "Saved as draft. Press Preview on website to inspect it.",
        )
