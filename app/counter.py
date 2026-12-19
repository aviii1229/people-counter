"""Line-crossing counter. Pure logic: no camera, no AI, nothing stored.

Only two numbers are kept: how many crossings went IN and how many went OUT.
Track numbers from the tracker live here for a few seconds at most so the same
person is not counted twice; they are never shown or saved.
"""

from __future__ import annotations

import threading


class LineCounter:
    """
    Each tracked person has a side of the line (+1 or -1). The side only
    changes once the person is more than `margin` pixels past the line, so a
    person standing on the line is not counted again and again. Every change
    of side is exactly one crossing: one IN or one OUT.
    """

    STALE_AFTER_FRAMES = 90  # forget a person not seen for this many frames

    def __init__(self, p1, p2, in_direction="left", margin=15.0):
        self.in_count = 0
        self.out_count = 0
        self._lock = threading.Lock()
        self.set_geometry(p1, p2, in_direction, margin)

    # ----- setup -----

    def set_geometry(self, p1, p2, in_direction="left", margin=15.0):
        """Move the line or change direction. Counts are kept."""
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
            self._sides = {}
            self._last_seen = {}
            self._frame = 0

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
        # Walking left means starting on the right of the line, and vice versa.
        start_x = mx + 1000 if direction == "left" else mx - 1000
        d = self._signed_distance((start_x, my))
        if abs(d) < 1e-6:
            raise ValueError("A horizontal line cannot count left/right movement. "
                             "Use a vertical or slanted counting line.")
        return 1 if d > 0 else -1

    # ----- counting -----

    @property
    def inside(self):
        """People currently inside = IN minus OUT."""
        return self.in_count - self.out_count

    def reset(self):
        with self._lock:
            self.in_count = 0
            self.out_count = 0

    def totals(self):
        with self._lock:
            return self.in_count, self.out_count

    def update(self, tracked_points):
        """
        Feed one frame: {track_id: (x, y)}.
        Returns the list of crossings in this frame, e.g. ["in"] or [].
        """
        events = []
        with self._lock:
            self._frame += 1
            for tid, pt in tracked_points.items():
                self._last_seen[tid] = self._frame
                d = self._signed_distance(pt)
                if abs(d) <= self.margin:
                    continue  # in the dead zone around the line
                side = 1 if d > 0 else -1
                previous = self._sides.get(tid)
                self._sides[tid] = side
                if previous is None or previous == side or not self._within_segment(pt):
                    continue
                if previous == self._in_from_side:
                    self.in_count += 1
                    events.append("in")
                else:
                    self.out_count += 1
                    events.append("out")

            stale = [t for t, f in self._last_seen.items() if self._frame - f > self.STALE_AFTER_FRAMES]
            for tid in stale:
                self._last_seen.pop(tid, None)
                self._sides.pop(tid, None)
        return events


def line_points(settings, width, height):
    """Pixel end points of the counting line for a picture of this size."""
    if settings.get("counting_line"):
        x1, y1, x2, y2 = settings["counting_line"]
    else:
        x = settings["line_position"]
        x1, y1, x2, y2 = x, 0.0, x, 1.0
    return (x1 * width, y1 * height), (x2 * width, y2 * height)
