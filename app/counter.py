"""The people count: ONE number, changed only when a person LEAVES the view.

    entered on the right of the line, left the view on the left   -> count + 1
    entered on the left of the line,  left the view on the right  -> count - 1
    left the view on the same side they came from                 -> no change

(With in_direction = "right" the +1 / -1 are swapped.)

While a person is still in view nothing changes, however much they move,
sit, stand or cross back and forth. So someone sitting still in front of the
camera can never change the count.

Nothing is stored about people: for each person currently in view we keep
only the side they started on and the side they are on now. That is
forgotten as soon as they leave.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass
class _Track:
    first_side: int | None = None    # side of the line where the person was first seen
    side: int | None = None          # side they are on now (+1 / -1)
    candidate: int | None = None     # side seen recently but not confirmed yet
    seen_on_candidate: int = 0
    crossed_on_line: bool = False    # crossed through the drawn line (not past its end)
    last_seen: int = 0


class PeopleCount:
    def __init__(self, p1=(0.5, 0.0), p2=(0.5, 1.0), in_direction="left",
                 margin=15.0, confirm_frames=3, lost_frames=30):
        """
        margin       dead zone in pixels on each side of the line
        confirm      frames in a row a person must be seen on a side before it counts as theirs
        lost_frames  frames a person must be missing before they count as having left the view
        """
        self.count = 0
        self.last_change = None  # +1 or -1: the most recent change
        self._lock = threading.Lock()
        self._tracks = {}
        self._frame = 0
        self.confirm_frames = max(1, int(confirm_frames))
        self.lost_frames = max(1, int(lost_frames))
        self.set_geometry(p1, p2, in_direction, margin)

    # ----- setup -----

    def set_geometry(self, p1, p2, in_direction="left", margin=15.0):
        """Move the line, change direction or dead zone. The count is kept."""
        p1 = (float(p1[0]), float(p1[1]))
        p2 = (float(p2[0]), float(p2[1]))
        length = ((p2[0] - p1[0]) ** 2 + (p2[1] - p1[1]) ** 2) ** 0.5
        if length < 1e-6:
            raise ValueError("The counting line has zero length.")
        with self._lock:
            self.p1, self.p2, self.length = p1, p2, length
            self.margin = float(margin)
            self.in_direction = in_direction
            self._plus_from_side = self._start_side_for(in_direction)
            self._tracks = {}

    def _signed_distance(self, pt):
        (x1, y1), (x2, y2) = self.p1, self.p2
        return ((x2 - x1) * (pt[1] - y1) - (y2 - y1) * (pt[0] - x1)) / self.length

    def _within_segment(self, pt):
        (x1, y1), (x2, y2) = self.p1, self.p2
        t = ((pt[0] - x1) * (x2 - x1) + (pt[1] - y1) * (y2 - y1)) / self.length ** 2
        return -0.05 <= t <= 1.05

    def _start_side_for(self, direction):
        """Side a person starts on when walking in `direction` ('left' or 'right')."""
        mx = (self.p1[0] + self.p2[0]) / 2
        my = (self.p1[1] + self.p2[1]) / 2
        start_x = mx + 1000 if direction == "left" else mx - 1000
        d = self._signed_distance((start_x, my))
        if abs(d) < 1e-6:
            raise ValueError("A horizontal line cannot count left/right movement. "
                             "Use a vertical or slanted counting line.")
        return 1 if d > 0 else -1

    # ----- reading -----

    def value(self):
        with self._lock:
            return self.count

    def in_view(self):
        """How many people are in view right now (waiting to be counted when they leave)."""
        with self._lock:
            return sum(1 for t in self._tracks.values() if self._frame - t.last_seen <= 2)

    def reset(self):
        """Count back to 0 and forget everyone in view (they start fresh)."""
        with self._lock:
            self.count = 0
            self.last_change = None
            self._tracks = {}

    # ----- counting -----

    def update(self, tracked_points):
        """Feed one frame: {track_id: (x, y)} for every person in view.
        Returns the changes made in this frame, e.g. [+1] or []."""
        with self._lock:
            self._frame += 1
            for tid, pt in tracked_points.items():
                self._observe(self._tracks.setdefault(tid, _Track()), pt)
            return self._finish_people_who_left()

    def _observe(self, tr, pt):
        tr.last_seen = self._frame
        d = self._signed_distance(pt)
        if abs(d) <= self.margin:
            tr.seen_on_candidate = 0
            return  # in the dead zone: no decision
        side = 1 if d > 0 else -1
        if side == tr.side:
            tr.seen_on_candidate = 0
            return
        if side == tr.candidate:
            tr.seen_on_candidate += 1
        else:
            tr.candidate, tr.seen_on_candidate = side, 1
        if tr.seen_on_candidate < self.confirm_frames:
            return
        if tr.side is None:
            tr.first_side = side
        elif self._within_segment(pt):
            tr.crossed_on_line = True
        tr.side, tr.seen_on_candidate = side, 0

    def _finish_people_who_left(self):
        """Count everyone who has been missing for lost_frames, then forget them."""
        changes = []
        gone = [tid for tid, t in self._tracks.items() if self._frame - t.last_seen > self.lost_frames]
        for tid in gone:
            tr = self._tracks.pop(tid)
            if tr.first_side is None or tr.side == tr.first_side or not tr.crossed_on_line:
                continue  # left on the same side they came from: no change
            delta = 1 if tr.first_side == self._plus_from_side else -1
            self.count += delta
            self.last_change = delta
            changes.append(delta)
        return changes


def line_points(settings, width, height):
    """Pixel end points of the counting line for a picture of this size."""
    if settings.get("counting_line"):
        x1, y1, x2, y2 = settings["counting_line"]
    else:
        x = settings["line_position"]
        x1, y1, x2, y2 = x, 0.0, x, 1.0
    return (x1 * width, y1 * height), (x2 * width, y2 * height)
