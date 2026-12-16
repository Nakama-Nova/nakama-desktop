"""
ui/gc_thread.py

Python's cyclic garbage collector runs on whichever thread happens to allocate, usually a
background job reading a server reply. Garbage here holds Qt objects (every job leaves its
signals object in a reference cycle, along with whatever its callbacks refer to), and Qt
objects must only be deleted on the screen's thread: elsewhere the program can crash.
So automatic collection is switched off and a timer on the screen's thread does it instead.
"""

import gc

from PyQt6.QtCore import QObject, QTimer


def collect_if_due() -> None:
    """Collect what Python's own thresholds say is due, as automatic collection would."""
    counts, limits = gc.get_count(), gc.get_threshold()
    if counts[0] < limits[0]:
        return
    generation = 0
    if counts[1] >= limits[1]:
        generation = 2 if counts[2] >= limits[2] else 1
    gc.collect(generation)


def collect_on_gui_thread(parent: QObject, every_ms: int = 1000) -> QTimer:
    """Call once, from the GUI thread."""
    gc.disable()
    timer = QTimer(parent)
    timer.timeout.connect(collect_if_due)
    timer.start(every_ms)
    return timer
