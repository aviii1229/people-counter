"""Alert rule. Pure logic: decides WHEN to send an SMS and WHAT it says.

Rule
----
* Only inside the alert period (alert_start_time -> alert_end_time).
* If the count is POSITIVE (more people went in than came out), send an SMS.
  If the count is already positive when the period starts, the SMS goes out
  right at the start time.
* alert_repeat = "on_increase": send again only if the count rises above the
  value it had at the last SMS.  alert_repeat = "once": one SMS per period.
* Zero or negative count: no SMS.
* A failed SMS is retried after retry_after_failure_seconds.
* Saving settings never re-sends an SMS that was already sent this period.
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


def alert_message(now, count):
    return (f"People counter ALERT {now:%H:%M} {now:%d-%m-%Y}: count is {count:+d}. "
            f"{count} more person(s) went in than came out.")


@dataclass
class Alert:
    text: str
    count: int


class AlertManager:
    """Thread-safe: check() runs in a timer thread, SMS sending in another."""

    def __init__(self, settings):
        self._lock = threading.Lock()
        self._period = None
        self._last_alerted = None  # count at the last successful SMS this period
        self._pending = None
        self._retry_at = None
        self.configure(settings)

    def configure(self, settings):
        """Apply new settings. The 'already sent' memory is kept, so saving
        settings never causes a duplicate SMS."""
        with self._lock:
            self.enabled = settings["alert_enabled"]
            self.start = parse_hhmm(settings["alert_start_time"])
            self.end = parse_hhmm(settings["alert_end_time"]) if settings["alert_end_time"] else None
            self.repeat = settings["alert_repeat"]
            self.retry_seconds = settings["retry_after_failure_seconds"]

    def is_active(self, now=None):
        return self.enabled and period_key(now or dt.datetime.now(), self.start, self.end) is not None

    def check(self, count, now=None, mono=None):
        """Return an Alert to send now, or None."""
        now = now or dt.datetime.now()
        mono = time.monotonic() if mono is None else mono
        with self._lock:
            if not self.enabled:
                return None
            key = period_key(now, self.start, self.end)
            if key is None:
                return None
            if key != self._period:  # a new alert period (e.g. the next night)
                self._period = key
                self._last_alerted = None
                self._retry_at = None
            if self._pending is not None or count <= 0:
                return None
            if self._retry_at is not None and mono < self._retry_at:
                return None
            if self._last_alerted is not None:
                if self.repeat == "once" or count <= self._last_alerted:
                    return None
            self._pending = Alert(alert_message(now, count), count)
            return self._pending

    def report_result(self, alert, success, mono=None):
        """Call after a send attempt finishes."""
        mono = time.monotonic() if mono is None else mono
        with self._lock:
            self._pending = None
            if success:
                self._last_alerted = alert.count
                self._retry_at = None
            else:
                self._retry_at = mono + self.retry_seconds
