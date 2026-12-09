from datetime import datetime, timedelta, timezone

from conftest import settle
from services.api_client import APIError
from ui.backup_screen import OLD_SERVER, WAITING, BackupScreen


def _status(**over):
    now = datetime.now(timezone.utc)
    return {
        "last_good": {"finished_at": now.isoformat(), "db_bytes": 300_000, "files_count": 40},
        "next_at": (now + timedelta(days=1)).isoformat(),
        "pending": False,
        "warning": None,
        **over,
    }


class Api:
    def __init__(self, status):
        self.status, self.asked = status, []

    def _get(self, path, token, quiet=False):
        if isinstance(self.status, Exception):
            raise self.status
        return self.status

    def _post(self, path, token, json=None, quiet=False):
        self.asked.append(path)
        return _status(pending=True)


def test_it_shows_the_last_backup_and_asks_for_one(qapp):
    api = Api(_status())
    screen = BackupScreen(api)
    screen.refresh_data()
    assert screen.last.text().startswith("Last backup: today, ")
    assert "40 files" in screen.last.text() and screen.warning.isHidden()
    screen._back_up()
    settle()
    assert api.asked == ["/backup/request"]
    assert screen.note.text() == WAITING and not screen.run_btn.isEnabled()


def test_it_warns_and_copes_with_no_backup(qapp):
    screen = BackupScreen(Api(_status(last_good=None, warning="The last backup failed.")))
    screen.refresh_data()
    assert screen.last.text() == "Last backup: none yet"
    assert not screen.warning.isHidden() and screen.warning.text() == "The last backup failed."


def test_an_older_server_is_explained(qapp):
    screen = BackupScreen(Api(APIError(404, "Not Found")))
    screen.refresh_data()
    assert screen.last.text() == OLD_SERVER and not screen.run_btn.isEnabled()
