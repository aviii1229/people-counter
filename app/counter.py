"""The people count: ONE number.

    walking across the line in the IN direction   -> count + 1
    walking across the line in the OUT direction  -> count - 1

Nothing else is stored: no pictures, no history of who went where. Track
numbers from the tracker are kept for a few seconds only so one walk is
counted once, then forgotten.

Protection against false counts (e.g. someone sitting or standing on the line):
  * dead zone  - a band on both sides of the line; inside it nothing changes
  * confirm    - a person must be seen on the new side for a few frames in a row
  * cooldown   - after a person is counted, a crossing back is only counted
                 after ~2 s (it is held, not lost)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass


@dataclass
class _Track:
    side: int | None = None      # confirmed side of the line: +1 / -1
    candidate: int | None = None  # side seen recently but not confirmed yet
    seen_on_candidate: int = 0
    last_counted: int = -10**9   # frame number of the last count
    last_seen: int = 0


class PeopleCount:
    STALE_AFTER_FRAMES = 90  # forget a person not seen for this many frames

    def __init__(self, p1=(0.5, 0.0), p2=(0.5, 1.0), in_direction="left",
                 margin=15.0, confirm_frames=3, cooldown_frames=45):
        self.count = 0
        self.last_change = None  # (+1 or -1) of the most recent change
        self._lock = threading.Lock()
        self._tracks = {}
        self._frame = 0
        self.confirm_frames = max(1, int(confirm_frames))
        self.cooldown_frames = max(0, int(cooldown_frames))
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
            self._in_from_side = self._start_side_for(in_direction)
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

    # ----- counting -----

    def value(self):
        with self._lock:
            return self.count

    def reset(self):
        with self._lock:
            self.count = 0
            self.last_change = None

    def update(self, tracked_points):
        """Feed one frame: {track_id: (x, y)}. Returns the changes, e.g. [+1] or []."""
        changes = []
        with self._lock:
            self._frame += 1
            for tid, pt in tracked_points.items():
                tr = self._tracks.setdefault(tid, _Track())
                tr.last_seen = self._frame
                d = self._signed_distance(pt)
                if abs(d) <= self.margin:
                    tr.seen_on_candidate = 0
                    continue  # in the dead zone
                side = 1 if d > 0 else -1
                if side == tr.side:
                    tr.seen_on_candidate = 0
                    continue
                if side == tr.candidate:
                    tr.seen_on_candidate += 1
                else:
                    tr.candidate, tr.seen_on_candidate = side, 1
                if tr.seen_on_candidate < self.confirm_frames:
                    continue

                if tr.side is not None and self._frame - tr.last_counted < self.cooldown_frames:
                    continue  # just counted: wait, a real crossing is counted after the cooldown
                previous, tr.side, tr.seen_on_candidate = tr.side, side, 0
                if previous is None or not self._within_segment(pt):
                    continue  # first sighting, or walked past the end of the line
                tr.last_counted = self._frame
                delta = 1 if previous == self._in_from_side else -1
                self.count += delta
                self.last_change = delta
                changes.append(delta)

            for tid in [t for t, tr in self._tracks.items()
                        if self._frame - tr.last_seen > self.STALE_AFTER_FRAMES]:
                del self._tracks[tid]
        return changes


def line_points(settings, width, height):
    """Pixel end points of the counting line for a picture of this size."""
    if settings.get("counting_line"):
        x1, y1, x2, y2 = settings["counting_line"]
    else:
        x = settings["line_position"]
        x1, y1, x2, y2 = x, 0.0, x, 1.0
    return (x1 * width, y1 * height), (x2 * width, y2 * height)
