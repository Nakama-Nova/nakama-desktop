"""Garbage that holds Qt objects is deleted on the screen's thread only (ui/gc_thread.py)."""

import gc
import threading
import time
import weakref

import pytest
from PyQt6.QtCore import QCoreApplication, QObject

from ui import gc_thread


@pytest.fixture
def collector(qapp):
    was_on = gc.isenabled()
    gc.collect()
    timer = gc_thread.collect_on_gui_thread(qapp, every_ms=10)
    yield timer
    if timer is not None:
        timer.stop()
    if was_on:
        gc.enable()


def drop_a_qt_object_in_a_cycle(freed_on: list) -> None:
    thing = QObject()
    thing.me = thing  # only the cyclic collector can free it
    weakref.finalize(thing, lambda: freed_on.append(threading.current_thread()))


def allocate_a_lot() -> None:
    keep = [[] for _ in range(100_000)]  # far past the collector's threshold
    del keep


def test_a_background_thread_never_deletes_qt_garbage(collector):
    freed_on = []
    drop_a_qt_object_in_a_cycle(freed_on)
    worker = threading.Thread(target=allocate_a_lot)
    worker.start()
    worker.join()
    assert freed_on == []


def test_the_screens_thread_still_collects_it(collector):
    freed_on = []
    drop_a_qt_object_in_a_cycle(freed_on)
    keep = [[] for _ in range(5_000)]  # enough activity for a collection to be due
    end = time.monotonic() + 3
    while not freed_on and time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)
    assert freed_on == [threading.main_thread()]
    del keep


def test_older_generations_are_collected_when_they_are_due(monkeypatch):
    asked = []
    monkeypatch.setattr(gc, "collect", asked.append)
    monkeypatch.setattr(gc, "get_threshold", lambda: (700, 10, 10))
    for counts in [(10, 0, 0), (800, 0, 0), (800, 10, 0), (800, 10, 10)]:
        monkeypatch.setattr(gc, "get_count", lambda c=counts: c)
        gc_thread.collect_if_due()
    assert asked == [0, 1, 2]  # nothing while little has happened
