"""
ui/shop_settings_screen.py

The shop's own choices, filled in here instead of written into the programs: delivery,
website lines, policy promises, payment details, letter defaults, alerts and limits, and
the website's announcement, banner and ribbons. Each tab shows only to someone who may
save it, and Save sends only what was changed.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services.api_client import APIError
from services.session import Session
from services.shop_settings import ShopSettingsService
from services.upi import valid_vpa
from ui.icons import IconButton
from ui.theme import Colors, Fonts, Theme
from ui.till_screen import reason
from ui.workers import load_async, run_async

OLD_SERVER = "The server needs an update before this screen can show the settings."
SAVED = "Saved."

# What the website says until something else is saved (vriksha-storefront TrustPoints).
TRUST_EXAMPLES = [
    ("Made in our own workshop", "Solid wood, crafted by our own makers."),
    ("Nothing to pay online", "We call to confirm first."),
    ("Delivered by our own team", "We bring it to your door."),
    ("We put it right", "Tell us if anything is wrong, and we will fix it."),
]

# (group, tab, note, [(key, label, kind, hint)]). Kinds: text, number, check, lines,
# pincodes, states, trust.
TABS = [
    ("website", "Delivery and website", "What the website says and where you deliver.", [
        ("delivery_pincodes", "Delivery pincodes", "pincodes", "Whole pincodes, or their first digits for an area (517 covers 517000 to 517999). Empty: deliver anywhere."),
        ("announcement_default", "Usual top line", "text", "Shown when no announcement is running. Empty: the website's own line."),
        ("trust_points", "Four reasons to buy", "trust", "Leave all eight boxes empty to keep the website's own."),
    ]),
    ("policy", "Policy promises", "These are promises to buyers. The website's policy pages quote them.", [
        ("report_within_hours", "Report damage within (hours)", "number", ""),
        ("refund_within_days", "Refund paid within (working days)", "number", ""),
        ("privacy_reply_days", "Answer a privacy request within (days)", "number", "The law allows 90 at most."),
    ]),
    ("payments", "Payments", "Used on the website, in order emails and on every computer's counter.", [
        ("upi_id", "Shop UPI ID", "text", "shopname@bank"),
        ("upi_name", "Shown as", "text", "The name the buyer sees when paying."),
        ("pay_phone", "Number buyers call", "text", ""),
        ("min_online_payment", "Smallest online payment (Rs)", "number", "Or the whole balance, when that is smaller."),
    ]),
    ("shop", "Shop details", "Name, address, phone, email and GSTIN are in Letters, under Letterhead.", [
        ("whatsapp", "WhatsApp number", "text", "With the country code, or 10 digits for India."),
    ]),
    ("quotation", "Quotations", "Used when nothing else is typed on a quotation.", [
        ("valid_days", "Holds for (days)", "number", ""),
        ("terms", "Standard terms", "lines", "One per line."),
    ]),
    ("hr_letters", "HR letters", "Used on new offer letters.", [
        ("probation_months", "Probation (months)", "number", ""),
        ("offer_terms", "Offer letter terms", "lines", "One per line."),
    ]),
    ("alerts", "Alerts and limits", "Who is told, and the ceilings that protect the shop.", [
        ("alert_email", "Send alerts to", "text", ""),
        ("order_emails_enabled", "Email buyers about their orders", "check", ""),
        ("sms_daily_limit", "SMS codes a day, at most", "number", ""),
        ("code_email_daily_limit", "Sign-in code emails a day, at most", "number", ""),
        ("budget_warn_percent", "Warn when a budget is used up to (%)", "number", ""),
        ("eway_between_states", "E-way bill above (Rs), between states", "number", "Your accountant confirms these."),
        ("eway_state_limits", "States with their own limit inside", "states", "One per line: state code: rupees, such as 27: 100000"),
    ]),
]


def _muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {Colors.TEXT_MUTED}; font-size: {Fonts.BODY_SM}px;")
    return label


def _line(text="", example="") -> QLineEdit:
    box = QLineEdit(str(text or ""))
    box.setPlaceholderText(example)
    box.setStyleSheet(Theme.input_style())
    return box


def _area(text="", height=90) -> QPlainTextEdit:
    box = QPlainTextEdit(text)
    box.setTabChangesFocus(True)
    box.setFixedHeight(height)
    box.setStyleSheet(Theme.input_style())
    return box


def _button(text: str, slot, primary=False) -> IconButton:
    button = IconButton(text)
    button.setStyleSheet(Theme.btn_primary() if primary else Theme.btn_secondary())
    button.clicked.connect(lambda _=False: slot())
    return button


def _page() -> tuple[QScrollArea, QFormLayout]:
    inner = QWidget()
    form = QFormLayout(inner)
    form.setContentsMargins(16, 16, 16, 16)
    form.setSpacing(10)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(inner)
    return scroll, form


class GroupForm:
    """One tab's fields, what they held when loaded, and only what changed since."""

    def __init__(self, fields, values: dict):
        self.fields = fields
        self.boxes, self.rows = {}, []
        for key, label, kind, hint in fields:
            box, widget = self._build(kind, values.get(key))
            self.boxes[key] = (kind, box)
            self.rows.append((label, widget, hint))
        self.loaded = {key: self._text(*self.boxes[key]) for key in self.boxes}

    @staticmethod
    def _build(kind, value):
        if kind == "check":
            box = QCheckBox("On")
            box.setChecked(bool(value))
            return box, box
        if kind == "lines":
            box = _area("\n".join(value or []))
            return box, box
        if kind == "pincodes":
            box = _area(" ".join(value or []), 70)
            return box, box
        if kind == "states":
            box = _area("\n".join(f"{code}: {rupees}" for code, rupees in sorted((value or {}).items())), 70)
            return box, box
        if kind == "trust":
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            boxes = []
            for i, (title_example, text_example) in enumerate(TRUST_EXAMPLES):
                point = (value or [])[i] if value else {}
                row = QHBoxLayout()
                title = _line(point.get("title"), title_example)
                title.setFixedWidth(230)
                text = _line(point.get("text"), text_example)
                row.addWidget(title)
                row.addWidget(text, 1)
                column.addLayout(row)
                boxes.append((title, text))
            return boxes, holder
        box = _line("" if value is None else value)
        return box, box

    @staticmethod
    def _text(kind, box):
        """What the field holds now, comparable with what was loaded."""
        if kind == "check":
            return box.isChecked()
        if kind == "trust":
            return [(t.text().strip(), x.text().strip()) for t, x in box]
        if kind in ("lines", "pincodes", "states"):
            return box.toPlainText().strip()
        return box.text().strip()

    def changed(self) -> bool:
        return any(self._text(*self.boxes[k]) != self.loaded[k] for k in self.boxes)

    def changes(self) -> dict:
        """{key: new value} for edited fields only. Raises ValueError with words for the person."""
        out = {}
        for key, label, kind, _hint in self.fields:
            now = self._text(*self.boxes[key])
            if now != self.loaded[key]:
                out[key] = self._value(key, label, kind, now)
        return out

    @staticmethod
    def _value(key, label, kind, now):
        if kind == "check":
            return now
        if kind == "lines":
            return [line.strip() for line in now.splitlines() if line.strip()]
        if kind == "pincodes":
            return now.replace(",", " ").split()
        if kind == "states":
            out = {}
            for line in filter(None, (x.strip() for x in now.splitlines())):
                code, _, rupees = line.partition(":")
                if not (code.strip().isdigit() and rupees.strip().isdigit()):
                    raise ValueError(f"{label}: write each line as  state code: rupees")
                out[code.strip().zfill(2)] = int(rupees)
            return out
        if kind == "trust":
            if not any(t or x for t, x in now):
                return None
            if not all(t and x for t, x in now):
                raise ValueError(f"{label}: fill in all four, or leave all empty")
            return [{"title": t, "text": x} for t, x in now]
        if not now:
            return None  # back to the built-in value
        if kind == "number":
            if not now.isdigit():
                raise ValueError(f"{label}: enter a whole number")
            return int(now)
        if key == "upi_id" and not valid_vpa(now):
            raise ValueError("That is not a UPI ID (it looks like shopname@bank).")
        return now


class ShopSettingsScreen(QWidget):
    def __init__(self, service: ShopSettingsService | None = None):
        super().__init__()
        self._svc = service or ShopSettingsService()
        self.forms: dict[str, GroupForm] = {}
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Shop settings")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        head.addWidget(_button("Refresh", lambda: self.refresh_async(discard=True)))
        root.addLayout(head)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {Colors.TEXT_SECONDARY};")
        root.addWidget(self.note)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

    # ------------------------------------------------------------------ loading
    def _fetch(self):
        try:
            groups = self._svc.load()
        except APIError as exc:
            if exc.status_code == 404:
                return None  # a server from before these settings
            raise
        notices = self._svc.notices() if Session.can("site:content:manage") else None
        return groups, notices

    def refresh_data(self):
        self._show(self._fetch())

    def refresh_async(self, _checked=False, discard=False):
        if not discard and any(form.changed() for form in self.forms.values()):
            return  # something is typed and not saved: leave it on screen
        load_async(self, self._fetch, self._show)

    def _show(self, data):
        current = self.tabs.tabText(self.tabs.currentIndex())
        self.tabs.clear()
        self.forms = {}
        if data is None:
            self.note.setText(OLD_SERVER)
            return
        groups, notices = data
        self.note.setText("")
        for group, tab, note, fields in TABS:
            view = groups.get(group)
            if view and view.get("can_edit"):
                self._add_group(group, tab, note, fields, view["values"])
        if notices is not None:
            self._add_announcement(notices.get("announcement") or {})
            self._add_banner(notices.get("banner") or {})
            self._add_ribbons(notices.get("ribbons") or [])
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == current:
                self.tabs.setCurrentIndex(i)

    def _add_group(self, group, tab, note, fields, values):
        page, layout = _page()
        layout.addRow(_muted(note))
        form = self.forms[group] = GroupForm(fields, values)
        for label, widget, hint in form.rows:
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(widget)
            if hint:
                column.addWidget(_muted(hint))
            layout.addRow(QLabel(label, styleSheet=Theme.label()), holder)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(_button("Use the original values", lambda: self.reset_group(group)))
        buttons.addWidget(_button("Save", lambda: self.save_group(group), primary=True))
        layout.addRow(buttons)
        self.tabs.addTab(page, tab)

    # ------------------------------------------------------------------ saving
    def save_group(self, group: str):
        try:
            changes = self.forms[group].changes()
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        if not changes:
            self.note.setText("Nothing was changed.")
            return
        self._send(lambda: self._svc.save(group, changes))

    def reset_group(self, group: str):
        keys = list(self.forms[group].boxes)
        self._send(lambda: self._svc.save(group, {key: None for key in keys}))

    def _send(self, job):
        self.note.setText("Saving...")

        def done(_result):
            self.note.setText(SAVED)
            self.forms = {}
            load_async(self, self._fetch, self._shown_after_save)

        run_async(job, done, lambda exc: self.note.setText(f"Not saved: {reason(exc)}"))

    def _shown_after_save(self, data):
        self._show(data)
        self.note.setText(SAVED)

    # ------------------------------------------------------------ website notices
    def _add_announcement(self, a: dict):
        page, form = _page()
        form.addRow(_muted("The line at the top of every page, for an offer or festival hours."))
        self.a_message = _line(a.get("message"), "At least 3 letters")
        self.a_link = _line(a.get("link_url"), "/shop or https://...")
        self.a_label = _line(a.get("link_label"), "Learn more")
        self.a_from = _line(a.get("starts_on"), "YYYY-MM-DD, or empty")
        self.a_to = _line(a.get("ends_on"), "YYYY-MM-DD, or empty")
        self.a_on = QCheckBox("Show it")
        self.a_on.setChecked(a.get("enabled", True))
        for label, widget in (("Message", self.a_message), ("Link", self.a_link), ("Link words", self.a_label), ("From", self.a_from), ("Until", self.a_to), ("", self.a_on)):
            form.addRow(QLabel(label, styleSheet=Theme.label()), widget)
        form.addRow(_button("Save announcement", self.save_announcement, primary=True))
        self.tabs.addTab(page, "Announcement")

    def save_announcement(self):
        data = {
            "message": self.a_message.text().strip(),
            "link_url": self.a_link.text().strip() or None,
            "link_label": self.a_label.text().strip() or None,
            "starts_on": self.a_from.text().strip() or None,
            "ends_on": self.a_to.text().strip() or None,
            "enabled": self.a_on.isChecked(),
        }
        self._send(lambda: self._svc.save_announcement(data))

    def _add_banner(self, b: dict):
        page, form = _page()
        form.addRow(_muted("The big notice on the home page. For a video, paste its YouTube or Instagram link."))
        self.b_headline = _line(b.get("headline"), "At least 3 letters")
        self.b_body = _line(b.get("body"))
        self.b_kind = QComboBox()
        for words, value in (("Words only", "none"), ("Picture", "image"), ("YouTube video", "youtube"), ("Instagram reel", "instagram")):
            self.b_kind.addItem(words, value)
        self.b_kind.setCurrentIndex(max(0, self.b_kind.findData(b.get("media_kind") or "none")))
        self.b_kind.setStyleSheet(Theme.input_style())
        self.b_link = _line(b.get("media_link"), "The video's link")
        self.b_url = _line(b.get("button_url"), "/shop or https://...")
        self.b_label = _line(b.get("button_label"), "Learn more")
        self.b_from = _line(b.get("starts_on"), "YYYY-MM-DD, or empty")
        self.b_to = _line(b.get("ends_on"), "YYYY-MM-DD, or empty")
        self.b_on = QCheckBox("Show it")
        self.b_on.setChecked(b.get("enabled", True))
        for label, widget in (("Headline", self.b_headline), ("More words", self.b_body), ("With", self.b_kind), ("Video link", self.b_link), ("Button link", self.b_url), ("Button words", self.b_label), ("From", self.b_from), ("Until", self.b_to), ("", self.b_on)):
            form.addRow(QLabel(label, styleSheet=Theme.label()), widget)
        form.addRow(_muted("A picture is saved." if b.get("image_url") else "No picture saved yet."))
        row = QHBoxLayout()
        row.addWidget(_button("Save banner", self.save_banner, primary=True))
        upload = _button("Choose picture...", self.pick_picture)
        upload.setEnabled(bool(b))  # the server keeps the picture with a saved banner
        row.addWidget(upload)
        row.addStretch()
        form.addRow(row)
        self.tabs.addTab(page, "Banner")

    def save_banner(self):
        data = {
            "headline": self.b_headline.text().strip(),
            "body": self.b_body.text().strip() or None,
            "media_kind": self.b_kind.currentData(),
            "media_link": self.b_link.text().strip() or None,
            "button_url": self.b_url.text().strip() or None,
            "button_label": self.b_label.text().strip() or None,
            "starts_on": self.b_from.text().strip() or None,
            "ends_on": self.b_to.text().strip() or None,
            "enabled": self.b_on.isChecked(),
        }
        self._send(lambda: self._svc.save_banner(data))

    def pick_picture(self):
        path, _ = QFileDialog.getOpenFileName(self, "Banner picture", "", "Pictures (*.jpg *.jpeg *.png *.webp)")
        if path:
            self._send(lambda: self._svc.upload_banner_picture(path))

    def _add_ribbons(self, rows: list):
        table = QTableWidget(len(rows), 2)
        table.setHorizontalHeaderLabels(["Product on the website", "Ribbon"])
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(40)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.setColumnWidth(1, 180)
        for r, row in enumerate(rows):
            name = QTableWidgetItem(row["name"])
            name.setFlags(Qt.ItemFlag.ItemIsEnabled)
            table.setItem(r, 0, name)
            pick = QComboBox()
            for words, value in (("None", None), ("New", "new"), ("Bestseller", "bestseller"), ("Few left", "few_left"), ("Offer", "offer")):
                pick.addItem(words, value)
            pick.setCurrentIndex(max(0, pick.findData(row.get("ribbon"))))
            pick.activated.connect(lambda _i, p=pick, item=row["item_id"]: self.set_ribbon(item, p.currentData()))
            table.setCellWidget(r, 1, pick)
        self.tabs.addTab(table, "Ribbons")

    def set_ribbon(self, item_id: str, ribbon: str | None):
        self.note.setText("Saving...")
        run_async(
            lambda: self._svc.set_ribbon(item_id, ribbon),
            lambda _row: self.note.setText(SAVED),
            lambda exc: self.note.setText(f"Not saved: {reason(exc)}"),
        )
