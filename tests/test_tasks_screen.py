"""Task board: columns, drag to move, blocked reason, editing by right, comments, filters, the team view,
production jobs, notifications and live changes."""

import pytest
from PyQt6.QtWidgets import QInputDialog

from conftest import settle
from services import notifications_service as ns
from services.enums import UserRole
from services.session import Session
from services.tasks_service import TasksService, flatten
from ui import live
from ui.main_window import MainWindow
from ui.tasks_screen import TaskDialog, TasksScreen, card_text, my_people

ME = "11111111-1111-1111-1111-111111111111"
ANU = "22222222-2222-2222-2222-222222222222"
RAVI = "33333333-3333-3333-3333-333333333333"


def card(id_, status="todo", kind="task", **over):
    base = {
        "id": id_, "kind": kind, "number": f"T-{id_}", "title": f"Card {id_}", "status": status, "priority": "normal",
        "people": [{"id": ANU, "name": "Anu"}], "due_date": None, "overdue": False, "blocked_reason": None,
    }  # fmt: skip
    return {**base, **over}


def board(*cards):
    return {"columns": [{"status": s, "cards": [c for c in cards if c["status"] == s]} for s in ("todo", "in_progress", "blocked", "review", "done")]}


def task(**over):
    base = {
        "id": "a", "number": "T-a", "title": "Card a", "description": "Plane it", "status": "todo", "priority": "normal",
        "assignee_id": ANU, "assignee_name": "Anu", "created_by": ME, "due_date": "2026-12-20", "overdue": False,
        "blocked_reason": None, "can_edit": True, "history": [
            {"id": "e1", "kind": "created", "actor_name": "Me", "created_at": "2026-12-01T10:00:00", "note": None},
            {"id": "e2", "kind": "status", "actor_name": "Anu", "from_status": "todo", "to_status": "in_progress", "created_at": "2026-12-02T10:00:00", "note": None},
            {"id": "e3", "kind": "comment", "actor_name": "Anu", "created_at": "2026-12-02T11:00:00", "note": "Started"},
        ],
    }  # fmt: skip
    return {**base, **over}


TREE = [{"id": ME, "full_name": "Me", "username": "me", "role": "manager", "reports_to_id": None, "reports": [
    {"id": ANU, "full_name": "Anu", "username": "anu", "role": "achari", "reports_to_id": ME, "reports": [
        {"id": RAVI, "full_name": "Ravi", "username": "ravi", "role": "worker", "reports_to_id": ANU, "reports": []}]}]}]  # fmt: skip

SUMMARY = [
    {"user_id": ANU, "name": "Anu", "role": "achari", "reports_to_id": ME, "todo": 2, "in_progress": 1, "blocked": 0, "review": 0, "overdue": 1, "done_last_7_days": 3},
    {"user_id": RAVI, "name": "Ravi", "role": "worker", "reports_to_id": ANU, "todo": 0, "in_progress": 4, "blocked": 1, "review": 2, "overdue": 0, "done_last_7_days": 0},
    {"user_id": ME, "name": "Me", "role": "manager", "reports_to_id": None, "todo": 1, "in_progress": 0, "blocked": 0, "review": 0, "overdue": 0, "done_last_7_days": 0},
]  # fmt: skip


@pytest.fixture
def fake(monkeypatch):
    calls = []
    state = {"board": board(card("a"), card("b", "in_progress"), card("j", "todo", kind="job", people=[{"id": RAVI, "name": "Ravi"}]), card("c", "blocked", blocked_reason="No glue"), card("d", "done")),
             "task": task(), "summary": SUMMARY}  # fmt: skip

    def get_board(self, person=None, team=None, done_days=None):
        calls.append(("board", person, team, done_days))
        return state["board"]

    monkeypatch.setattr(Session, "get_user_id", classmethod(lambda cls: ME))
    monkeypatch.setattr(TasksService, "board", get_board)
    monkeypatch.setattr(TasksService, "summary", lambda self: state["summary"])
    monkeypatch.setattr(TasksService, "tree", lambda self: TREE)
    monkeypatch.setattr(TasksService, "task", lambda self, i: state["task"])
    monkeypatch.setattr(TasksService, "change", lambda self, i, c: calls.append(("change", i, c)) or {**state["task"], **c})
    monkeypatch.setattr(TasksService, "create", lambda self, d: calls.append(("create", d)) or task())
    monkeypatch.setattr(TasksService, "comment", lambda self, i, n: calls.append(("comment", i, n)) or {})
    return calls, state


def titles(col):
    return [col.item(i).text().split("\n")[0] for i in range(col.count())]


def shown(widget):
    return not widget.isHidden()


def screen(fake):
    s = TasksScreen()
    s.refresh_data()
    return s


def changes(calls):
    return [c for c in calls if c[0] == "change"]


# ------------------------------------------------------------------ the board
def test_cards_stand_in_their_columns_with_counts(qapp, fake):
    s = screen(fake)
    assert titles(s.columns["todo"]) == ["T-a  Card a", "T-j  Card j"]
    assert titles(s.columns["blocked"]) == ["T-c  Card c"]
    assert s.headings["todo"].text() == "To do  (2)" and s.headings["review"].text() == "Review  (0)"
    assert "Why: No glue" in s.columns["blocked"].item(0).text()


def test_a_card_says_who_has_it_when_it_is_due_and_how_urgent(qapp, fake):
    c = card("x", priority="urgent", due_date="2026-12-01", overdue=True)
    assert card_text(c, False) == "T-x  Card x\nUrgent · Anu · Overdue 2026-12-01"


def test_a_job_card_cannot_be_dragged_and_a_task_can(qapp, fake):
    s = screen(fake)
    from PyQt6.QtCore import Qt

    task_item, job_item = s.columns["todo"].item(0), s.columns["todo"].item(1)
    assert task_item.flags() & Qt.ItemFlag.ItemIsDragEnabled
    assert not job_item.flags() & Qt.ItemFlag.ItemIsDragEnabled


def test_dropping_a_card_on_a_column_moves_it_then_reloads(qapp, fake):
    calls, _ = fake
    s = screen(fake)
    s.columns["review"].accept_card(s.columns["in_progress"].card_at(s.columns["in_progress"].item(0)))
    assert changes(calls) == [("change", "b", {"status": "review"})]
    assert len([c for c in calls if c[0] == "board"]) == 2  # loaded, then reloaded


def test_dropping_a_card_where_it_already_is_does_nothing(qapp, fake):
    calls, _ = fake
    s = screen(fake)
    s.columns["todo"].accept_card(s.columns["todo"].card_at(s.columns["todo"].item(0)))
    assert changes(calls) == []


def test_moving_to_blocked_asks_why_and_sends_the_reason(qapp, fake, monkeypatch):
    calls, _ = fake
    asked = []
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: asked.append(a[2]) or ("  Waiting for hinges ", True)))
    s = screen(fake)
    s.columns["blocked"].accept_card(s.columns["todo"].card_at(s.columns["todo"].item(0)))
    assert asked == ["Why is T-a blocked?"]
    assert changes(calls) == [("change", "a", {"status": "blocked", "blocked_reason": "Waiting for hinges"})]


def test_moving_to_blocked_without_a_reason_moves_nothing(qapp, fake, monkeypatch):
    calls, _ = fake
    s = screen(fake)
    for answer in (("", True), ("why", False)):
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, answer=answer, **k: answer))
        s.columns["blocked"].accept_card(s.columns["todo"].card_at(s.columns["todo"].item(0)))
    assert changes(calls) == []


def test_a_job_is_not_moved_here_it_is_explained(qapp, fake, dialogs):
    calls, _ = fake
    s = screen(fake)
    job = s.columns["todo"].card_at(s.columns["todo"].item(1))
    s.columns["done"].accept_card(job)
    assert changes(calls) == []
    assert dialogs[-1][0] == "information" and "Production" in dialogs[-1][2] and "Ravi" in dialogs[-1][2]


def test_opening_a_job_card_is_read_only(qapp, fake, dialogs):
    s = screen(fake)
    s._open_card(s.columns["todo"].card_at(s.columns["todo"].item(1)))
    assert dialogs[-1][1] == "Production job T-j"


# ------------------------------------------------------------------ filters
def filtered(calls):
    """Board loads for a person or team. A window left by an earlier test may also load, unfiltered."""
    return [c for c in calls if c[0] == "board" and (c[1] or c[2])]


def test_the_filter_lists_people_and_teams_from_the_reporting_chart(qapp, fake):
    s = screen(fake)
    labels = [s.filter.itemText(i).strip() for i in range(s.filter.count())]
    assert labels == ["Everyone I can see", "Only me", "Me", "Me and their team", "Anu", "Anu and their team", "Ravi"]


def test_choosing_a_person_or_a_team_asks_the_server_for_that(qapp, fake):
    calls, _ = fake
    s = screen(fake)
    s.filter.setCurrentIndex(s.filter.findData(f"team:{ANU}"))
    settle()
    s.filter.setCurrentIndex(s.filter.findData(f"person:{RAVI}"))
    settle()
    assert filtered(calls) == [("board", None, ANU, 14), ("board", RAVI, None, 14)]


def test_how_long_done_cards_stay_is_asked_of_the_server(qapp, fake):
    calls, _ = fake
    s = screen(fake)
    s.done_days.setCurrentIndex(s.done_days.findData(30))
    settle()
    assert ("board", None, None, 30) in calls


# ------------------------------------------------------------------ the manager view
def test_the_team_tab_arranges_each_persons_counts_by_who_reports_to_whom(qapp, fake):
    s = screen(fake)
    assert s.tabs.isTabVisible(1)
    top = s.team.topLevelItem(0)
    assert top.text(0) == "Me" and s.team.topLevelItemCount() == 1
    anu = top.child(0)
    assert [anu.text(c) for c in range(7)] == ["Anu", "2", "1", "0", "0", "1", "3"]
    assert anu.child(0).text(0) == "Ravi" and anu.child(0).text(5) == "0"


def test_someone_with_nobody_under_them_has_no_team_tab(qapp, fake):
    _, state = fake
    state["summary"] = []
    s = screen(fake)
    assert not s.tabs.isTabVisible(1)


def test_double_clicking_a_person_shows_their_teams_board(qapp, fake):
    calls, _ = fake
    s = screen(fake)
    s._open_person(s.team.topLevelItem(0).child(0))
    settle()
    assert filtered(calls) == [("board", None, ANU, 14)]
    assert s.tabs.currentIndex() == 0 and s.filter.currentData() == f"team:{ANU}"


# ------------------------------------------------------------------ one task
def open_dialog(s, monkeypatch, task_=None):
    opened = []
    monkeypatch.setattr(TaskDialog, "exec", lambda self: opened.append(self) or 0)
    return opened


def test_a_new_task_goes_to_me_unless_another_person_is_picked(qapp, fake, monkeypatch):
    calls, _ = fake
    s = screen(fake)
    opened = open_dialog(s, monkeypatch)
    s._new()
    d = opened[0]
    assert d.assignee.currentData() == ME
    d.title.setText("  Polish the door ")
    d.save()
    assert calls[-1] == ("create", {"title": "Polish the door", "priority": "normal", "assignee_id": ME})
    d2 = TaskDialog(s, None, my_people(TREE), s._svc)
    d2.title.setText("Idea")
    d2.assignee.setCurrentIndex(d2.assignee.findData(None))
    d2.priority.setCurrentIndex(d2.priority.findData("high"))
    d2.has_due.setChecked(True)
    d2.save()
    sent = calls[-1][1]
    assert sent["assignee_id"] is None and sent["priority"] == "high" and sent["due_date"]


def test_a_task_needs_a_title(qapp, fake, dialogs):
    calls, _ = fake
    d = TaskDialog(None, None, my_people(TREE), TasksService())
    d.save()
    assert dialogs[-1][1] == "Check the task" and not [c for c in calls if c[0] == "create"]


def test_who_you_can_give_work_to_is_you_and_everyone_under_you(qapp, fake, monkeypatch):
    assert [p["id"] for p in my_people(TREE)] == [ME, ANU, RAVI]
    monkeypatch.setattr(Session, "get_user_id", classmethod(lambda cls: ANU))
    monkeypatch.setattr(Session, "_role", UserRole.ACHARI)
    assert [p["id"] for p in my_people(TREE)] == [ANU, RAVI]
    assert [p["depth"] for p in flatten(TREE)] == [0, 1, 2]


def test_opening_a_card_shows_its_history_and_saving_sends_only_what_changed(qapp, fake, monkeypatch):
    calls, state = fake
    s = screen(fake)
    opened = open_dialog(s, monkeypatch)
    s._open_card(s.columns["todo"].card_at(s.columns["todo"].item(0)))
    d = opened[0]
    texts = [d.history.item(i).text() for i in range(d.history.count())]
    assert texts[1].startswith("Moved: To do → In progress  ·  Anu") and texts[2].endswith("Started")
    d.save()
    assert changes(calls) == []  # nothing changed, nothing sent
    d.title.setText("Plane the door")
    d.priority.setCurrentIndex(d.priority.findData("urgent"))
    d.save()
    assert changes(calls) == [("change", "a", {"title": "Plane the door", "priority": "urgent"})] and d.changed


def test_only_whoever_may_edit_sees_the_fields_open_but_anyone_can_move_and_comment(qapp, fake):
    calls, _ = fake
    d = TaskDialog(None, task(can_edit=False), my_people(TREE), TasksService())
    assert not d.title.isEnabled() and not d.assignee.isEnabled() and d.status.isEnabled() and d.note.isEnabled()
    assert d.status.findData("cancelled") < 0  # cancelling is for those who may edit
    d.status.setCurrentIndex(d.status.findData("review"))
    d.save()
    assert changes(calls) == [("change", "a", {"status": "review"})]
    d.note.setText("  Looks fine ")
    d.add_comment()
    assert calls[-1] == ("comment", "a", "Looks fine") and d.note.text() == ""


def test_blocking_from_the_dialog_needs_a_reason(qapp, fake, dialogs):
    calls, _ = fake
    d = TaskDialog(None, task(), my_people(TREE), TasksService())
    d.status.setCurrentIndex(d.status.findData("blocked"))
    d.save()
    assert dialogs[-1][2] == "Say why it is blocked." and changes(calls) == []
    d.reason.setText("No hinges")
    d.save()
    assert changes(calls) == [("change", "a", {"status": "blocked", "blocked_reason": "No hinges"})]


def test_reassigning_to_the_backlog_and_clearing_the_details(qapp, fake):
    calls, _ = fake
    d = TaskDialog(None, task(), my_people(TREE), TasksService())
    d.assignee.setCurrentIndex(d.assignee.findData(None))
    d.description.setPlainText("")
    d.has_due.setChecked(False)
    d.save()
    assert changes(calls) == [("change", "a", {"assignee_id": None, "description": "", "due_date": None})]


# ------------------------------------------------------------------ notifications and live changes
def window(qapp, monkeypatch, tmp_path, role=UserRole.OWNER):
    monkeypatch.setattr(Session, "_role", role)
    monkeypatch.setattr(ns, "state_path", lambda: tmp_path / "n.json")
    w = MainWindow()
    w._sync_timer.stop()
    return w


def test_the_menu_has_tasks_for_everyone_but_the_accountant(qapp, fake, monkeypatch, tmp_path):
    for role, expected in ((UserRole.WORKER, True), (UserRole.SALES, True), (UserRole.ACCOUNTANT, False)):
        w = window(qapp, monkeypatch, tmp_path, role)
        assert ("Tasks" in [label for _, label, _ in w._get_allowed_nav_items()]) is expected, role


def test_a_task_notification_opens_the_tasks_screen_and_that_card(qapp, fake, monkeypatch, tmp_path):
    w = window(qapp, monkeypatch, tmp_path)
    monkeypatch.setattr(w, "_refresh_current", lambda: None)
    opened = []
    monkeypatch.setattr(w.tasks_view, "open_task", opened.append)
    w.notifier.open("tasks", "abc")
    assert w.content_stack.currentWidget() is w.tasks_view and opened == ["abc"]
    w.notifier.open("tasks", None)  # no card named: the screen only
    assert opened == ["abc"]


def test_a_task_notification_in_the_list_carries_its_card(qapp, fake, monkeypatch, tmp_path):
    from ui.notifier import NotificationsDialog

    w = window(qapp, monkeypatch, tmp_path)
    monkeypatch.setattr(w, "_refresh_current", lambda: None)
    opened = []
    monkeypatch.setattr(w.tasks_view, "open_task", opened.append)
    w.notifier.receive({"server_time": "2026-12-06T10:00:00+00:00", "items": [
        {"id": "n1", "kind": "task_assigned", "title": "New task", "body": "T-1", "created_at": "2026-12-06T10:00:00+00:00", "screen": "tasks", "target_id": "t1"}]})  # fmt: skip
    d = NotificationsDialog(w, w.notifier)
    d._open(d.list.item(0))
    assert opened == ["t1"]


def test_the_tasks_topic_reloads_the_open_tasks_screen_only(qapp):
    assert live.SCREEN_TOPICS["Tasks"] == {"tasks"}
    assert "Tasks" in {name for _, name, _ in MainWindow.NAV_ITEMS}


def test_a_failing_chart_still_leaves_the_board(qapp, fake, monkeypatch):
    def boom(self):
        raise RuntimeError("no chart")

    monkeypatch.setattr(TasksService, "tree", boom)
    s = screen(fake)
    assert titles(s.columns["todo"]) == ["T-a  Card a", "T-j  Card j"]
