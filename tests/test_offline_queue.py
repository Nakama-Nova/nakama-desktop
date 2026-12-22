"""Unit tests for services/offline_queue.py."""

from services.offline_queue import OfflineQueue


def test_enqueue_and_pending_filter(tmp_path):
    q = OfflineQueue(tmp_path / "queue.json")
    q.enqueue("attendance_scan", {"code": "CARD-1", "place_id": "p1"})
    q.enqueue("other_action", {"x": 1})

    assert q.count() == 2
    assert q.count("attendance_scan") == 1
    assert q.pending("attendance_scan")[0]["payload"]["code"] == "CARD-1"


def test_flush_skips_when_offline(tmp_path):
    q = OfflineQueue(tmp_path / "queue.json")
    q.enqueue("attendance_scan", {"code": "CARD-1", "place_id": "p1"})

    called = []
    res = q.flush(
        {"attendance_scan": lambda p: called.append(p)},
        is_online=lambda: False,
    )
    assert res == {"synced": 0, "failed": 0, "remaining": 1}
    assert called == []
    assert q.count() == 1


def test_flush_retries_failed_and_clears_succeeded(tmp_path):
    q = OfflineQueue(tmp_path / "queue.json")
    q.enqueue("attendance_scan", {"code": "OK-1", "place_id": "p1"})
    q.enqueue("attendance_scan", {"code": "FAIL-2", "place_id": "p1"})

    def handler(payload):
        if payload["code"] == "FAIL-2":
            raise ConnectionError("server sleeping")

    res = q.flush({"attendance_scan": handler}, is_online=lambda: True)
    assert res == {"synced": 1, "failed": 1, "remaining": 1}
    rem = q.pending()
    assert len(rem) == 1
    assert rem[0]["payload"]["code"] == "FAIL-2"
    assert rem[0]["attempts"] == 1
    assert "server sleeping" in rem[0]["last_error"]

    # Next flush succeeds
    res2 = q.flush({"attendance_scan": lambda _p: None}, is_online=lambda: True)
    assert res2 == {"synced": 1, "failed": 0, "remaining": 0}
    assert q.count() == 0
