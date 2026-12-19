"""Alert rule. Pure logic: decides WHEN to send an SMS and WHAT it says.

Rule
----
* Alerts are only sent inside the alert period (alert_start_time -> alert_end_time).
* Inside the period, if IN is not equal to OUT, one "unequal" SMS is sent.
  So if people went in earlier and the counts are still unequal when the
  period starts, the SMS goes out right at the start time.
* alert_repeat = "on_change": send again whenever the difference changes to
  another unequal value (e.g. inside goes from 1 to 2, or back to 0 and then 1).
  alert_repeat = "once": at most one unequal SMS per period.
* send_all_clear = true: if IN equals OUT when the period starts, send one
  "all clear" SMS so you know the system is working and nobody is inside.
* A failed SMS is retried after retry_after_failure_seconds.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from dataclasses import dataclass

from .config import parse_hhmm


def period_key(now, start, end):
    """Date on which the current alert period started, or None if outside it.
    end=None means the period lasts until midnight."""
    t = now.time()
    if end is None or start == end:
        return now.date() if t >= start else None
    if start < end:
        return now.date() if start <= t < end else None
    if t >= start:  # period crosses midnight, e.g. 22:00 -> 06:00
        return now.date()
    if t < end:
        return now.date() - dt.timedelta(days=1)
    return None


def unequal_message(now, in_count, out_count):
    diff = in_count - out_count
    if diff > 0:
        detail = f"{diff} person(s) still inside"
    else:
        detail = f"{-diff} more OUT than IN"
    return (f"People counter ALERT {now:%H:%M} {now:%d-%m-%Y}: IN and OUT do not match. "
            f"IN={in_count}, OUT={out_count}, DIFFERENCE={diff:+d} ({detail}).")


def all_clear_message(now, in_count, out_count):
    return (f"People counter ALL CLEAR {now:%H:%M} {now:%d-%m-%Y}: "
            f"IN={in_count}, OUT={out_count}, DIFFERENCE=0. Nobody inside.")


@dataclass
class Alert:
    kind: str       # "unequal" or "all_clear"
    text: str
    diff: int


class AlertManager:
    """Thread-safe: check() runs in a timer thread, SMS sending in another."""

    def __init__(self, settings):
        self._lock = threading.Lock()
        self._period = None
        self._last_diff_alerted = None
        self._all_clear_due = False
        self._pending = None
        self._retry_at = None
        self.configure(settings)

    def configure(self, settings):
        with self._lock:
            self.enabled = settings["alert_enabled"]
            self.start = parse_hhmm(settings["alert_start_time"])
            self.end = parse_hhmm(settings["alert_end_time"]) if settings["alert_end_time"] else None
            self.repeat = settings["alert_repeat"]
            self.send_all_clear = settings["send_all_clear"]
            self.retry_seconds = settings["retry_after_failure_seconds"]
            self._period = None  # re-evaluate with the new times

    def is_active(self, now=None):
        return self.enabled and period_key(now or dt.datetime.now(), self.start, self.end) is not None

    def check(self, in_count, out_count, now=None, mono=None):
        """Return an Alert to send now, or None."""
        now = now or dt.datetime.now()
        mono = time.monotonic() if mono is None else mono
        with self._lock:
            if not self.enabled:
                return None
            key = period_key(now, self.start, self.end)
            if key is None:
                return None
            if key != self._period:  # a new alert period starts: fresh state
                self._period = key
                self._last_diff_alerted = None
                self._all_clear_due = self.send_all_clear
                self._retry_at = None
            if self._pending is not None:
                return None
            if self._retry_at is not None and mono < self._retry_at:
                return None

            diff = in_count - out_count
            if diff == 0:
                if self._all_clear_due:
                    return self._make("all_clear", all_clear_message(now, in_count, out_count), 0)
                if self.repeat == "on_change" and self._last_diff_alerted is not None:
                    self._last_diff_alerted = 0  # next unequal value counts as a change
                return None

            self._all_clear_due = False  # all-clear only makes sense at the start
            if self._last_diff_alerted is None or (
                    self.repeat == "on_change" and diff != self._last_diff_alerted):
                return self._make("unequal", unequal_message(now, in_count, out_count), diff)
            return None

    def _make(self, kind, text, diff):
        self._pending = Alert(kind, text, diff)
        return self._pending

    def report_result(self, alert, success, mono=None):
        """Call after a send attempt finishes."""
        mono = time.monotonic() if mono is None else mono
        with self._lock:
            self._pending = None
            if not success:
                self._retry_at = mono + self.retry_seconds
                return
            self._retry_at = None
            if alert.kind == "all_clear":
                self._all_clear_due = False
            else:
                self._last_diff_alerted = alert.diff
