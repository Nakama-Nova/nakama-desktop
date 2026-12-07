"""
ui/tasks_screen.py

The staff task board: To do, In progress, Blocked, Review and Done. Drag a card to another column
to move it. Teams are the reporting chart (who reports to whom), so the filter lists people and
"person and everyone under them" straight from it, and the Team tab shows each person's load
laid out the same way. Cards of kind "job" are production jobs: they are read-only here.
"""

from PyQt6.QtCore import QDate, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.session import Session
from services.tasks_service import COLUMNS, TasksService, flatten
from ui.errors import handle_permissions
from ui.expenses_screen import date_edit, iso
from ui.icons import IconButton
from ui.journal_screen import _button, _plain_label
from ui.theme import Colors, Fonts, Theme
from ui.workers import load_async

STATUS = {
    "todo": "To do",
    "in_progress": "In progress",
    "blocked": "Blocked",
    "review": "Review",
    "done": "Done",
    "cancelled": "Cancelled",
}
PRIORITY = {"low": "Low", "normal": "Normal", "high": "High", "urgent": "Urgent"}
EVENTS = {"created": "Created", "assigned": "Given to", "status": "Moved", "edited": "Edited", "comment": "Comment"}
DONE_DAYS = [(7, "Done: last 7 days"), (14, "Done: last 14 days"), (30, "Done: last 30 days"), (90, "Done: last 90 days")]
SLOW_REFRESH_MS = 90_000  # production jobs are not on the live feed, so the board is also reloaded now and then
ME = "__me__"  # "myself", when the chart does not say who I am


def _line(placeholder="") -> QLineEdit:
    box = QLineEdit()
    box.setPlaceholderText(placeholder)
    box.setStyleSheet(Theme.input_style())
    return box


def _combo(options) -> QComboBox:
    box = QComboBox()
    box.setStyleSheet(Theme.input_style())
    for label, value in options:
        box.addItem(label, value)
    return box


def _pick(box: QComboBox, value) -> None:
    i = box.findData(value)
    if i >= 0:
        box.setCurrentIndex(i)


def _is_owner() -> bool:
    return str(getattr(Session.get_role(), "value", Session.get_role())) == "owner"


def my_people(tree: list) -> list[dict]:
    """Who I may give work to: myself and everyone under me; the owner may choose anyone."""
    people = flatten(tree)
    me = Session.get_user_id()
    if _is_owner() or not me:
        return people
    node = next((n for n in tree_nodes(tree) if str(n["id"]) == me), None)
    return flatten([node]) if node else []


def tree_nodes(tree: list):
    for n in tree:
        yield n
        yield from tree_nodes(n.get("reports") or [])


def person_name(p: dict) -> str:
    return p.get("full_name") or p.get("username") or "?"


# ------------------------------------------------------------------ the board
class Column(QListWidget):
    """One column. Cards can be dragged out of it and dropped on another; a drop does not move
    anything by itself: it asks the screen, which asks the server, then reloads."""

    moved = pyqtSignal(dict, str)  # card, the status of the column it was dropped on

    def __init__(self, status: str):
        super().__init__()
        self.status = status
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.IgnoreAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setWordWrap(True)
        self.setSpacing(4)
        self.setMinimumWidth(170)
        Theme.style_table(self)

    def card_at(self, item: QListWidgetItem | None) -> dict | None:
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def accept_card(self, card: dict | None) -> None:
        if card is not None and card["status"] != self.status:
            self.moved.emit(card, self.status)

    def dragEnterEvent(self, event):
        if isinstance(event.source(), Column):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def dropEvent(self, event):
        source = event.source()
        if isinstance(source, Column) and source is not self:
            self.accept_card(source.card_at(source.currentItem()))
        event.ignore()  # the card stays where the server says it is


def card_text(card: dict, with_reason: bool) -> str:
    lines = [f"{card['number']}  {card['title']}"]
    bits = [PRIORITY.get(card["priority"], card["priority"])] if card["priority"] != "normal" else []
    if card["kind"] == "job":
        bits.append("Production job")
    if card["people"]:
        bits.append(", ".join(p["name"] for p in card["people"]))
    if card.get("due_date"):
        bits.append(("Overdue " if card["overdue"] else "Due ") + card["due_date"])
    if bits:
        lines.append(" · ".join(bits))
    if with_reason and card.get("blocked_reason"):
        lines.append("Why: " + card["blocked_reason"])
    return "\n".join(lines)


# ------------------------------------------------------------------ one task
class TaskDialog(QDialog):
    """A new task, or an existing one with its history. Only whoever may edit it sees the
    fields open; anyone who can see it can move it and comment."""

    def __init__(self, parent, task: dict | None, people: list[dict], svc: TasksService):
        super().__init__(parent)
        self._svc = svc
        self.task = task
        self.changed = False
        self.setWindowTitle("New task" if task is None else f"Task {task['number']}")
        self.resize(640, 700)
        self.setStyleSheet(f"background-color: {Colors.BG};")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(10)

        form = QFormLayout()
        self.title = _line("What needs doing (up to 200 characters)")
        self.title.setMaxLength(200)
        self.description = QPlainTextEdit()
        self.description.setStyleSheet(Theme.input_style())
        self.description.setPlaceholderText("Details (optional)")
        self.description.setMaximumHeight(110)
        me = Session.get_user_id()
        options = [("Nobody yet (backlog)", None)]
        seen = set()
        for p in people:
            seen.add(str(p["id"]))
            options.append((person_name(p) + (" (me)" if str(p["id"]) == me else ""), str(p["id"])))
        if me and me not in seen:
            options.insert(1, ("Me", me))
        if not me:
            options.insert(1, ("Me", ME))
        if task and task.get("assignee_id") and str(task["assignee_id"]) not in {str(v) for _, v in options}:
            options.append((task.get("assignee_name") or "Someone else", str(task["assignee_id"])))
        self.assignee = _combo(options)
        if task is None:
            _pick(self.assignee, me or ME)
        self.priority = _combo([(v, k) for k, v in PRIORITY.items()])
        _pick(self.priority, "normal")
        self.has_due = QCheckBox("Has a due date")
        self.due = date_edit()
        due_row = QHBoxLayout()
        due_row.addWidget(self.has_due)
        due_row.addWidget(self.due)
        due_row.addStretch()
        self.has_due.toggled.connect(self.due.setEnabled)
        self.due.setEnabled(False)
        self.status = _combo([(STATUS[s], s) for s in COLUMNS])
        self.reason = _line("Why is it blocked? (needed)")
        self.reason.setMaxLength(500)
        self.status.currentIndexChanged.connect(self._show_reason)
        form.addRow("Title", self.title)
        form.addRow("Details", self.description)
        form.addRow("Given to", self.assignee)
        form.addRow("Priority", self.priority)
        form.addRow("Due", due_row)
        if task is not None:
            form.addRow("Column", self.status)
            form.addRow("Blocked because", self.reason)
        root.addLayout(form)

        self.history = QListWidget()
        self.history.setWordWrap(True)
        Theme.style_table(self.history)
        self.note = _line("Write a comment")
        self.note.setMaxLength(2000)
        self.comment_btn = _button("💬  Add comment", self.add_comment)
        if task is not None:
            root.addWidget(QLabel("History"))
            root.addWidget(self.history, 1)
            row = QHBoxLayout()
            row.addWidget(self.note, 1)
            row.addWidget(self.comment_btn)
            root.addLayout(row)

        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(_button("Close", self.reject))
        self.save_btn = _button("💾  Create" if task is None else "💾  Save", self.save, primary=True)
        actions.addWidget(self.save_btn)
        root.addLayout(actions)
        self._load(task)

    # ------------------------------------------------------------- state
    def _load(self, task: dict | None) -> None:
        self.task = task
        if task is not None:
            self.title.setText(task["title"])
            self.description.setPlainText(task.get("description") or "")
            _pick(self.priority, task["priority"])
            _pick(self.assignee, str(task["assignee_id"]) if task.get("assignee_id") else None)
            self.has_due.setChecked(bool(task.get("due_date")))
            if task.get("due_date"):
                self.due.setDate(QDate.fromString(task["due_date"], Qt.DateFormat.ISODate))
            if self.status.findData(task["status"]) < 0:  # cancelled
                self.status.addItem(STATUS.get(task["status"], task["status"]), task["status"])
            elif task["can_edit"] and self.status.findData("cancelled") < 0:
                self.status.addItem(STATUS["cancelled"], "cancelled")
            _pick(self.status, task["status"])
            self.reason.setText(task.get("blocked_reason") or "")
            self._fill_history(task.get("history") or [])
        editable = task is None or task["can_edit"]
        for w in (self.title, self.description, self.assignee, self.priority, self.has_due, self.due):
            w.setEnabled(editable)
        self.due.setEnabled(editable and self.has_due.isChecked())
        self._saved = self.values()
        self._show_reason()

    def _fill_history(self, events: list[dict]) -> None:
        self.history.clear()
        for e in events:
            what = EVENTS.get(e["kind"], e["kind"])
            if e["kind"] == "status":
                what += f": {STATUS.get(e.get('from_status'), '')} → {STATUS.get(e.get('to_status'), '')}"
            text = f"{what}  ·  {e.get('actor_name') or 'Someone'}  ·  {e['created_at'][:16].replace('T', ' ')}"
            if e.get("note"):
                text += "\n" + e["note"]
            item = QListWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.history.addItem(item)

    def _show_reason(self, _i=0) -> None:
        self.reason.setEnabled(self.status.currentData() == "blocked")

    def values(self) -> dict:
        who = self.assignee.currentData()
        return {
            "title": self.title.text().strip(),
            "description": self.description.toPlainText().strip() or None,
            "assignee_id": who,
            "priority": self.priority.currentData(),
            "due_date": iso(self.due) if self.has_due.isChecked() else None,
            "status": self.status.currentData() if self.task is not None else None,
            "blocked_reason": self.reason.text().strip() or None,
        }

    def _changes(self) -> dict:
        """Only what is different from what was loaded."""
        now = self.values()
        if self.task is None:
            body = {"title": now["title"], "priority": now["priority"]}
            if now["description"]:
                body["description"] = now["description"]
            if now["due_date"]:
                body["due_date"] = now["due_date"]
            if now["assignee_id"] != ME:  # left out = myself
                body["assignee_id"] = now["assignee_id"]
            return body
        out = {k: v for k, v in now.items() if v != self._saved[k] and k not in ("status", "blocked_reason")}
        if "description" in out and out["description"] is None:
            out["description"] = ""  # cleared
        if now["status"] != self._saved["status"]:
            out["status"] = now["status"]
            if now["status"] == "blocked":
                out["blocked_reason"] = now["blocked_reason"]
        elif now["status"] == "blocked" and now["blocked_reason"] != self._saved["blocked_reason"]:
            out["blocked_reason"] = now["blocked_reason"]
        return out

    # ------------------------------------------------------------- actions
    @handle_permissions
    def save(self):
        if not self.title.text().strip():
            QMessageBox.warning(self, "Check the task", "Give the task a title first.")
            return
        changes = self._changes()
        if self.status.currentData() == "blocked" and "status" in changes and not changes.get("blocked_reason"):
            QMessageBox.warning(self, "Check the task", "Say why it is blocked.")
            return
        if self.task is None:
            self._svc.create(changes)
            self.changed = True
            self.accept()
            return
        if changes:
            self._svc.change(self.task["id"], changes)
            self._load(self._svc.task(self.task["id"]))
            self.changed = True

    @handle_permissions
    def add_comment(self):
        note = self.note.text().strip()
        if note:
            self._svc.comment(self.task["id"], note)
            self.note.clear()
            self._fill_history(self._svc.task(self.task["id"]).get("history") or [])
            self.changed = True


# ------------------------------------------------------------------ the screen
class TasksScreen(QWidget):
    def __init__(self):
        super().__init__()
        self._svc = TasksService()
        self._tree: list = []
        self._board: dict = {"columns": []}
        self._summary: list = []
        self._loading_filter = False
        self.setStyleSheet(Theme.content_bg())
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("Tasks")
        title.setStyleSheet(Theme.heading(Fonts.HEADING_LG))
        head.addWidget(title)
        head.addStretch()
        self.filter = _combo([("Everyone I can see", None)])
        self.filter.setMinimumWidth(240)
        self.filter.currentIndexChanged.connect(self._filter_changed)
        self.done_days = _combo([(label, days) for days, label in DONE_DAYS])
        _pick(self.done_days, 14)
        self.done_days.currentIndexChanged.connect(self._filter_changed)
        head.addWidget(self.filter)
        head.addWidget(self.done_days)
        head.addWidget(_button("🔄  Refresh", self.refresh_data))
        head.addWidget(_button("➕  New task", self._new, primary=True))
        root.addLayout(head)
        root.addWidget(_plain_label("Drag a card to another column to move it. Double-click a card to open it, edit it or comment."))

        self.tabs = QTabWidget()
        Theme.style_tabs(self.tabs)
        board = QWidget()
        columns = QHBoxLayout(board)
        columns.setContentsMargins(0, 0, 0, 0)
        self.columns: dict[str, Column] = {}
        self.headings: dict[str, QLabel] = {}
        for status in COLUMNS:
            box = QVBoxLayout()
            label = QLabel(STATUS[status])
            label.setStyleSheet(Theme.subheading())
            col = Column(status)
            col.moved.connect(self._move)
            col.itemDoubleClicked.connect(lambda item, c=col: self._open_card(c.card_at(item)))
            box.addWidget(label)
            box.addWidget(col, 1)
            columns.addLayout(box, 1)
            self.columns[status], self.headings[status] = col, label
        self.tabs.addTab(board, "Board")

        self.team = QTreeWidget()
        self.team.setHeaderLabels(["Person", "To do", "In progress", "Blocked", "Review", "Overdue", "Done, last 7 days"])
        self.team.setRootIsDecorated(True)
        Theme.style_table(self.team)
        self.team.itemDoubleClicked.connect(self._open_person)
        overview = QWidget()
        over = QVBoxLayout(overview)
        over.setContentsMargins(0, 0, 0, 0)
        over.addWidget(_plain_label("Each person's open work, laid out by who reports to whom. Double-click a person to see their team's board."))
        over.addWidget(self.team, 1)
        self.tabs.addTab(overview, "Team")
        self.tabs.setTabVisible(1, False)
        root.addWidget(self.tabs, 1)

        self._slow = QTimer(self)
        self._slow.setInterval(SLOW_REFRESH_MS)
        self._slow.timeout.connect(self._tick)
        self._slow.start()

    # ------------------------------------------------------------- loading
    def _scope(self) -> dict:
        kind, _, who = (self.filter.currentData() or "").partition(":")  # "person:<id>" or "team:<id>"
        return {kind: who} if who else {}

    def _fetcher(self):
        """The filters are read here, on the window's thread; what it returns touches no widget."""
        asked = {"done_days": self.done_days.currentData(), **self._scope()}

        def quietly(call):
            try:
                return call()
            except Exception:  # the chart and the load table only decorate the board
                return []

        def fetch():
            return self._svc.board(**asked), quietly(self._svc.summary), quietly(self._svc.tree)

        return fetch

    def _show(self, result) -> None:
        board, summary, tree = result
        if tree != self._tree:
            self._tree = tree
            self._fill_filter()
        self._summary = summary
        self._board = board
        self._fill_board()
        self._fill_team()

    @handle_permissions
    def refresh_data(self, _checked=False):
        self._show(self._fetcher()())

    def refresh_async(self, _checked=False):
        load_async(self, self._fetcher(), self._show)

    def _tick(self):
        if self.isVisible():
            self.refresh_async()

    def _filter_changed(self, _i=0):
        if not self._loading_filter:
            self.refresh_async()

    def _fill_filter(self) -> None:
        keep = self.filter.currentData()
        self._loading_filter = True
        self.filter.clear()
        self.filter.addItem("Everyone I can see", None)
        me = Session.get_user_id()
        if me:
            self.filter.addItem("Only me", f"person:{me}")
        for p in flatten(self._tree):
            pad = "    " * p["depth"]
            self.filter.addItem(f"{pad}{person_name(p)}", f"person:{p['id']}")
            if self._has_reports(str(p["id"])):
                self.filter.addItem(f"{pad}{person_name(p)} and their team", f"team:{p['id']}")
        _pick(self.filter, keep)
        self._loading_filter = False

    def _has_reports(self, person_id: str) -> bool:
        return any(str(n.get("reports_to_id")) == person_id for n in tree_nodes(self._tree))

    def show_team(self, person_id: str) -> None:
        """Show the board of a person and everyone under them."""
        self._loading_filter = True
        if self.filter.findData(f"team:{person_id}") < 0:
            self.filter.addItem("Team", f"team:{person_id}")
        _pick(self.filter, f"team:{person_id}")
        self._loading_filter = False
        self.tabs.setCurrentIndex(0)
        self.refresh_async()

    # ------------------------------------------------------------- showing
    def _fill_board(self) -> None:
        by_status = {c["status"]: c["cards"] for c in self._board.get("columns", [])}
        for status, col in self.columns.items():
            cards = by_status.get(status, [])
            col.clear()
            for card in cards:
                item = QListWidgetItem(card_text(card, status == "blocked"))
                item.setData(Qt.ItemDataRole.UserRole, card)
                flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                if card["kind"] == "task":
                    flags |= Qt.ItemFlag.ItemIsDragEnabled  # a job moves in Production
                item.setFlags(flags)
                if card["overdue"]:
                    item.setForeground(QBrush(QColor(Colors.RED)))
                item.setToolTip("Production job: read-only here" if card["kind"] == "job" else "Double-click to open")
                col.addItem(item)
            self.headings[status].setText(f"{STATUS[status]}  ({len(cards)})")

    def _fill_team(self) -> None:
        self.team.clear()
        rows = {str(r["user_id"]): r for r in self._summary}
        items: dict[str, QTreeWidgetItem] = {}
        for r in self._summary:
            counts = [r["todo"], r["in_progress"], r["blocked"], r["review"], r["overdue"], r["done_last_7_days"]]
            item = QTreeWidgetItem([r["name"], *[str(n) for n in counts]])
            item.setData(0, Qt.ItemDataRole.UserRole, str(r["user_id"]))
            for c in range(1, 7):
                item.setTextAlignment(c, Qt.AlignmentFlag.AlignCenter)
            if r["overdue"]:
                item.setForeground(5, QBrush(QColor(Colors.RED)))
            items[str(r["user_id"])] = item
        for uid, item in items.items():
            parent = str(rows[uid].get("reports_to_id")) if rows[uid].get("reports_to_id") else None
            if parent in items and parent != uid:
                items[parent].addChild(item)
            else:
                self.team.addTopLevelItem(item)
        self.team.expandAll()
        self.team.resizeColumnToContents(0)
        self.tabs.setTabVisible(1, bool(self._summary))

    # ------------------------------------------------------------- actions
    def _people(self) -> list[dict]:
        return my_people(self._tree)

    def _dialog(self, task: dict | None) -> None:
        dialog = TaskDialog(self, task, self._people(), self._svc)
        dialog.exec()
        if dialog.changed:
            self.refresh_data()

    @handle_permissions
    def _new(self):
        self._dialog(None)

    @handle_permissions
    def _open_card(self, card: dict | None):
        if card is None:
            return
        if card["kind"] == "job":
            who = ", ".join(p["name"] for p in card["people"]) or "nobody yet"
            QMessageBox.information(
                self,
                f"Production job {card['number']}",
                f"{card['title']}\n\nColumn: {STATUS.get(card['status'], card['status'])}\nPeople: {who}"
                + (f"\nDue: {card['due_date']}" if card.get("due_date") else "")
                + "\n\nThis card comes from the workshop's production job. Start, finish or cancel it in Production.",
            )
            return
        self._dialog(self._svc.task(card["id"]))

    @handle_permissions
    def open_task(self, task_id: str):
        """What a notification about a task opens."""
        self._dialog(self._svc.task(task_id))

    def _open_person(self, item: QTreeWidgetItem, _col=0):
        uid = item.data(0, Qt.ItemDataRole.UserRole)
        if uid:
            self.show_team(uid)

    @handle_permissions
    def _move(self, card: dict, status: str):
        if card["kind"] == "job":
            self._open_card(card)
            return
        changes = {"status": status}
        if status == "blocked":
            reason, ok = QInputDialog.getText(self, "Blocked", f"Why is {card['number']} blocked?")
            if not ok or not reason.strip():
                return
            changes["blocked_reason"] = reason.strip()[:500]
        self._svc.change(card["id"], changes)
        self.refresh_data()
