"""
WordPress-style builder tabs for WebsiteScreen:
  - PagesTab: Create / edit / publish custom CMS pages (/p/[slug])
  - PromosTab: Manage discount promo codes
  - FormFieldsTab: Manage custom fields on the storefront Enquiry Form
  - PluginsTab: Toggle storefront modules and webhook notifications
"""

from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from services.api_client import APIError
from services.website_service import WebsiteService
from ui.errors import handle_permissions
from ui.journal_screen import _button, _plain_label
from ui.letters_screen import _combo, _line
from ui.theme import Theme


class PagesTab(QWidget):
    def __init__(self, svc: WebsiteService):
        super().__init__()
        self._svc = svc
        self._pages: list[dict] = []
        self._index = -1

        row = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._pick)
        left.addWidget(_plain_label("Custom pages (/p/slug)"))
        left.addWidget(self.list_w)
        btns = QHBoxLayout()
        btns.addWidget(_button("New page", self._new_page))
        btns.addWidget(_button("Delete", self._delete_page))
        left.addLayout(btns)
        row.addLayout(left, 1)

        right = QVBoxLayout()
        form = QFormLayout()
        self.slug = _line(placeholder="e.g. teak-care-guide")
        self.title = _line(placeholder="Page title")
        self.subtitle = _line(placeholder="Short subtitle (optional)")
        form.addRow("Slug", self.slug)
        form.addRow("Title", self.title)
        form.addRow("Subtitle", self.subtitle)
        right.addLayout(form)

        toggles = QHBoxLayout()
        self.published = QCheckBox("Published")
        self.show_in_nav = QCheckBox("Show link in footer")
        toggles.addWidget(self.published)
        toggles.addWidget(self.show_in_nav)
        toggles.addStretch()
        right.addLayout(toggles)

        right.addWidget(_plain_label("Page content (separate paragraphs with a blank line):"))
        self.body = QPlainTextEdit()
        self.body.setStyleSheet(Theme.input_style())
        right.addWidget(self.body, 1)
        right.addWidget(_button("Save all pages", self._save))
        row.addLayout(right, 2)

    def load(self, pages: list) -> None:
        self._pages = [dict(p) for p in pages]
        self._refresh_list(0 if self._pages else -1)

    def _refresh_list(self, select: int) -> None:
        self.list_w.blockSignals(True)
        self.list_w.clear()
        for p in self._pages:
            tag = "Live" if p.get("published", True) else "Draft"
            self.list_w.addItem(f"{p.get('title') or p.get('slug')} ({tag})")
        self.list_w.blockSignals(False)
        self._index = -1
        if 0 <= select < len(self._pages):
            self.list_w.setCurrentRow(select)
            self._pick(select)
        else:
            self._clear_form()

    def _clear_form(self) -> None:
        self.slug.setText("")
        self.title.setText("")
        self.subtitle.setText("")
        self.body.setPlainText("")
        self.published.setChecked(True)
        self.show_in_nav.setChecked(False)

    def _commit_current(self) -> None:
        if 0 <= self._index < len(self._pages):
            self._pages[self._index] = {
                "slug": self.slug.text().strip(),
                "title": self.title.text().strip(),
                "subtitle": self.subtitle.text().strip(),
                "body": self.body.toPlainText().strip(),
                "published": self.published.isChecked(),
                "show_in_nav": self.show_in_nav.isChecked(),
            }

    def _pick(self, row: int) -> None:
        self._commit_current()
        self._index = row
        if not 0 <= row < len(self._pages):
            self._clear_form()
            return
        p = self._pages[row]
        self.slug.setText(str(p.get("slug") or ""))
        self.title.setText(str(p.get("title") or ""))
        self.subtitle.setText(str(p.get("subtitle") or ""))
        self.body.setPlainText(str(p.get("body") or ""))
        self.published.setChecked(bool(p.get("published", True)))
        self.show_in_nav.setChecked(bool(p.get("show_in_nav", False)))

    def _new_page(self) -> None:
        self._commit_current()
        n = len(self._pages) + 1
        self._pages.append({
            "slug": f"new-page-{n}",
            "title": f"New Page {n}",
            "subtitle": "",
            "body": "",
            "published": True,
            "show_in_nav": False,
        })
        self._refresh_list(len(self._pages) - 1)

    def _delete_page(self) -> None:
        if 0 <= self._index < len(self._pages):
            self._pages.pop(self._index)
            self._refresh_list(max(0, self._index - 1))

    @handle_permissions
    def _save(self) -> None:
        self._commit_current()
        try:
            saved = self._svc.save_pages(self._pages)
            self.load(saved)
            QMessageBox.information(self, "Custom pages", "Custom pages saved and published.")
        except APIError as exc:
            QMessageBox.warning(self, "Custom pages", str(exc))


class PromosTab(QWidget):
    def __init__(self, svc: WebsiteService):
        super().__init__()
        self._svc = svc
        self._promos: list[dict] = []
        self._index = -1

        row = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._pick)
        left.addWidget(_plain_label("Promo / coupon codes"))
        left.addWidget(self.list_w)
        btns = QHBoxLayout()
        btns.addWidget(_button("Add promo", self._new_promo))
        btns.addWidget(_button("Delete", self._delete_promo))
        left.addLayout(btns)
        row.addLayout(left, 1)

        right = QVBoxLayout()
        form = QFormLayout()
        self.code = _line(placeholder="e.g. HERITAGE10")
        self.dtype = _combo()
        self.dtype.addItem("Percent (%)", "percent")
        self.dtype.addItem("Flat amount (₹)", "flat")
        self.value = _line(placeholder="e.g. 10 or 500")
        self.min_order = _line(placeholder="0")
        self.expires_on = _line(placeholder="YYYY-MM-DD (optional)")
        self.desc = _line(placeholder="Shown when applied")
        form.addRow("Code", self.code)
        form.addRow("Type", self.dtype)
        form.addRow("Value", self.value)
        form.addRow("Min order (₹)", self.min_order)
        form.addRow("Expires on", self.expires_on)
        form.addRow("Description", self.desc)
        right.addLayout(form)
        self.enabled = QCheckBox("Active")
        right.addWidget(self.enabled)
        right.addWidget(_button("Save promo codes", self._save))
        right.addStretch()
        row.addLayout(right, 2)

    def load(self, promos: list) -> None:
        self._promos = [dict(p) for p in promos]
        self._refresh_list(0 if self._promos else -1)

    def _refresh_list(self, select: int) -> None:
        self.list_w.blockSignals(True)
        self.list_w.clear()
        for p in self._promos:
            suffix = "%" if p.get("discount_type") == "percent" else "₹"
            state = "On" if p.get("enabled", True) else "Off"
            self.list_w.addItem(f"{p.get('code')} · {p.get('value')}{suffix} ({state})")
        self.list_w.blockSignals(False)
        self._index = -1
        if 0 <= select < len(self._promos):
            self.list_w.setCurrentRow(select)
            self._pick(select)
        else:
            self.code.setText("")
            self.value.setText("")
            self.min_order.setText("0")
            self.expires_on.setText("")
            self.desc.setText("")
            self.enabled.setChecked(True)

    def _commit_current(self) -> None:
        if 0 <= self._index < len(self._promos):
            try:
                val = float(self.value.text().strip() or 0)
            except ValueError:
                val = 0.0
            try:
                mo = float(self.min_order.text().strip() or 0)
            except ValueError:
                mo = 0.0
            self._promos[self._index] = {
                "code": self.code.text().strip().upper(),
                "discount_type": self.dtype.currentData() or "percent",
                "value": val,
                "min_order": mo,
                "expires_on": self.expires_on.text().strip() or None,
                "enabled": self.enabled.isChecked(),
                "description": self.desc.text().strip(),
            }

    def _pick(self, row: int) -> None:
        self._commit_current()
        self._index = row
        if not 0 <= row < len(self._promos):
            return
        p = self._promos[row]
        self.code.setText(str(p.get("code") or ""))
        idx = self.dtype.findData(p.get("discount_type") or "percent")
        self.dtype.setCurrentIndex(max(0, idx))
        self.value.setText(str(p.get("value") or ""))
        self.min_order.setText(str(p.get("min_order") or 0))
        self.expires_on.setText(str(p.get("expires_on") or ""))
        self.desc.setText(str(p.get("description") or ""))
        self.enabled.setChecked(bool(p.get("enabled", True)))

    def _new_promo(self) -> None:
        self._commit_current()
        n = len(self._promos) + 1
        self._promos.append({
            "code": f"OFFER{n}",
            "discount_type": "percent",
            "value": 10,
            "min_order": 0,
            "expires_on": None,
            "enabled": True,
            "description": "",
        })
        self._refresh_list(len(self._promos) - 1)

    def _delete_promo(self) -> None:
        if 0 <= self._index < len(self._promos):
            self._promos.pop(self._index)
            self._refresh_list(max(0, self._index - 1))

    @handle_permissions
    def _save(self) -> None:
        self._commit_current()
        try:
            saved = self._svc.save_promos(self._promos)
            self.load(saved)
            QMessageBox.information(self, "Promo codes", "Promo codes saved.")
        except APIError as exc:
            QMessageBox.warning(self, "Promo codes", str(exc))


class FormFieldsTab(QWidget):
    def __init__(self, svc: WebsiteService):
        super().__init__()
        self._svc = svc
        self._fields: list[dict] = []
        self._index = -1

        row = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list_w = QListWidget()
        self.list_w.currentRowChanged.connect(self._pick)
        left.addWidget(_plain_label("Custom enquiry fields"))
        left.addWidget(self.list_w)
        btns = QHBoxLayout()
        btns.addWidget(_button("Add field", self._new_field))
        btns.addWidget(_button("Delete", self._delete_field))
        left.addLayout(btns)
        row.addLayout(left, 1)

        right = QVBoxLayout()
        form = QFormLayout()
        self.fid = _line(placeholder="e.g. delivery_pincode")
        self.label = _line(placeholder="Field label shown to customer")
        self.ftype = _combo()
        self.ftype.addItem("Short text", "text")
        self.ftype.addItem("Long text", "textarea")
        self.ftype.addItem("Dropdown options", "select")
        self.options = _line(placeholder="Comma-separated options (for Dropdown)")
        form.addRow("Field ID", self.fid)
        form.addRow("Label", self.label)
        form.addRow("Type", self.ftype)
        form.addRow("Options", self.options)
        right.addLayout(form)
        toggles = QHBoxLayout()
        self.enabled = QCheckBox("Show on form")
        self.required = QCheckBox("Required")
        toggles.addWidget(self.enabled)
        toggles.addWidget(self.required)
        toggles.addStretch()
        right.addLayout(toggles)
        right.addWidget(_button("Save form fields", self._save))
        right.addStretch()
        row.addLayout(right, 2)

    def load(self, fields: list) -> None:
        self._fields = [dict(f) for f in fields]
        self._refresh_list(0 if self._fields else -1)

    def _refresh_list(self, select: int) -> None:
        self.list_w.blockSignals(True)
        self.list_w.clear()
        for f in self._fields:
            state = "On" if f.get("enabled", True) else "Off"
            self.list_w.addItem(f"{f.get('label')} [{f.get('field_type')}] ({state})")
        self.list_w.blockSignals(False)
        self._index = -1
        if 0 <= select < len(self._fields):
            self.list_w.setCurrentRow(select)
            self._pick(select)

    def _commit_current(self) -> None:
        if 0 <= self._index < len(self._fields):
            opts = [o.strip() for o in self.options.text().split(",") if o.strip()]
            self._fields[self._index] = {
                "id": self.fid.text().strip(),
                "label": self.label.text().strip(),
                "field_type": self.ftype.currentData() or "text",
                "options": opts,
                "enabled": self.enabled.isChecked(),
                "required": self.required.isChecked(),
            }

    def _pick(self, row: int) -> None:
        self._commit_current()
        self._index = row
        if not 0 <= row < len(self._fields):
            return
        f = self._fields[row]
        self.fid.setText(str(f.get("id") or ""))
        self.label.setText(str(f.get("label") or ""))
        self.ftype.setCurrentIndex(max(0, self.ftype.findData(f.get("field_type") or "text")))
        self.options.setText(", ".join(f.get("options") or []))
        self.enabled.setChecked(bool(f.get("enabled", True)))
        self.required.setChecked(bool(f.get("required", False)))

    def _new_field(self) -> None:
        self._commit_current()
        n = len(self._fields) + 1
        self._fields.append({
            "id": f"field_{n}",
            "label": f"Custom Field {n}",
            "field_type": "text",
            "options": [],
            "enabled": True,
            "required": False,
        })
        self._refresh_list(len(self._fields) - 1)

    def _delete_field(self) -> None:
        if 0 <= self._index < len(self._fields):
            self._fields.pop(self._index)
            self._refresh_list(max(0, self._index - 1))

    @handle_permissions
    def _save(self) -> None:
        self._commit_current()
        try:
            saved = self._svc.save_form_fields(self._fields)
            self.load(saved)
            QMessageBox.information(self, "Enquiry form", "Enquiry form fields saved.")
        except APIError as exc:
            QMessageBox.warning(self, "Enquiry form", str(exc))


class PluginsTab(QWidget):
    def __init__(self, svc: WebsiteService):
        super().__init__()
        self._svc = svc
        v = QVBoxLayout(self)
        v.addWidget(_plain_label("Enable or disable storefront modules and webhook alerts."))
        self.chk_custom = QCheckBox("Enable Custom Orders & Enquiry form")
        self.chk_reviews = QCheckBox("Enable Customer Reviews on storefront")
        self.chk_wa = QCheckBox("Show floating WhatsApp button")
        self.chk_promos = QCheckBox("Enable Promo Codes in Cart")
        self.chk_enq_hook = QCheckBox("Notify webhook on new enquiry")
        self.chk_ord_hook = QCheckBox("Notify webhook on new order")
        for chk in (self.chk_custom, self.chk_reviews, self.chk_wa, self.chk_promos, self.chk_enq_hook, self.chk_ord_hook):
            v.addWidget(chk)

        form = QFormLayout()
        self.webhook = _line(placeholder="https://... (optional webhook URL)")
        form.addRow("Webhook URL", self.webhook)
        v.addLayout(form)
        v.addWidget(_button("Save plugins & toggles", self._save))
        v.addStretch()

    def load(self, data: dict) -> None:
        self.chk_custom.setChecked(bool(data.get("enable_custom_orders", True)))
        self.chk_reviews.setChecked(bool(data.get("enable_reviews", True)))
        self.chk_wa.setChecked(bool(data.get("enable_whatsapp_button", True)))
        self.chk_promos.setChecked(bool(data.get("enable_promo_codes", True)))
        self.chk_enq_hook.setChecked(bool(data.get("notify_on_enquiry", True)))
        self.chk_ord_hook.setChecked(bool(data.get("notify_on_order", True)))
        self.webhook.setText(str(data.get("webhook_url") or ""))

    @handle_permissions
    def _save(self) -> None:
        body = {
            "enable_custom_orders": self.chk_custom.isChecked(),
            "enable_reviews": self.chk_reviews.isChecked(),
            "enable_whatsapp_button": self.chk_wa.isChecked(),
            "enable_promo_codes": self.chk_promos.isChecked(),
            "notify_on_enquiry": self.chk_enq_hook.isChecked(),
            "notify_on_order": self.chk_ord_hook.isChecked(),
            "webhook_url": self.webhook.text().strip(),
        }
        try:
            saved = self._svc.save_plugins(body)
            self.load(saved)
            QMessageBox.information(self, "Plugins & toggles", "Plugin settings saved.")
        except APIError as exc:
            QMessageBox.warning(self, "Plugins & toggles", str(exc))
