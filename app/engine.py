"""The engine: camera -> YOLO person detection -> ByteTrack -> the count (+1 / -1),
plus a timer that checks the alert rule every second and sends SMS.

Runs in background threads; the web dashboard only reads snapshot() and
calls the start/stop/reset/apply methods.
"""

from __future__ import annotations

import collections
import datetime as dt
import logging
import sys
import threading
import time
from urllib.parse import urlparse

from .alerts import AlertManager
from .counter import PeopleCount, line_points
from .sms import send_sms

log = logging.getLogger("people_counter")
PERSON_CLASS_ID = 0  # "person" in the COCO classes YOLO is trained on


# ---------------------------------------------------------------------------
# Camera helpers
# ---------------------------------------------------------------------------

def normalize_stream_url(text):
    """'192.168.1.20:8080' -> 'http://192.168.1.20:8080/video'. Full URLs are kept."""
    text = str(text).strip()
    if not text:
        return text
    if "://" not in text:
        text = "http://" + text
    parsed = urlparse(text)
    if parsed.scheme in ("http", "https") and parsed.path in ("", "/"):
        text = text.rstrip("/") + "/video"  # IP Webcam and DroidCam both use /video
    return text


def describe_source(source):
    if isinstance(source, int):
        return f"laptop webcam {source}"
    return f"phone camera {source}" if "://" in source else f"video file {source}"


def open_capture(source, cv2=None):
    """Open a webcam index or stream URL and read one frame.
    Returns (capture, None) or (None, error message)."""
    if cv2 is None:
        import cv2
    if isinstance(source, int):
        # On Windows DirectShow opens webcams fastest; fall back to the default backend.
        backends = [cv2.CAP_DSHOW, cv2.CAP_ANY] if sys.platform.startswith("win") else [cv2.CAP_ANY]
    else:
        backends = [cv2.CAP_ANY]

    for backend in backends:
        cap = cv2.VideoCapture(source, backend)
        if cap.isOpened():
            ok, _ = cap.read()
            if ok:
                return cap, None
        cap.release()

    if isinstance(source, int):
        return None, ("Could not open the laptop webcam. Close other apps using it (Zoom, Teams, "
                      "Camera) and check Windows Settings > Privacy > Camera.")
    return None, ("Could not open the phone camera stream. Check the address, that the phone app "
                  "is streaming, and that the phone and laptop are on the same Wi-Fi.")


def tracked_points(results, track_point):
    """From Ultralytics results -> ({track_id: (x, y)}, [boxes for drawing])."""
    points, boxes = {}, []
    b = results[0].boxes
    if b is None or b.id is None:
        return points, boxes
    for tid, (x1, y1, x2, y2) in zip(b.id.int().tolist(), b.xyxy.tolist()):
        points[tid] = ((x1 + x2) / 2, y2 if track_point == "bottom" else (y1 + y2) / 2)
        boxes.append((int(x1), int(y1), int(x2), int(y2)))
    return points, boxes


def draw_frame(cv2, frame, counter, boxes):
    """Counting line, direction labels and plain boxes (no IDs, no names)."""
    p1 = tuple(int(v) for v in counter.p1)
    p2 = tuple(int(v) for v in counter.p2)
    cv2.line(frame, p1, p2, (0, 220, 255), 3)
    for (x1, y1, x2, y2) in boxes:
        cv2.rectangle(frame, (x1, y1), (x2, y2), (80, 200, 80), 2)

    mx = (p1[0] + p2[0]) // 2
    in_left = counter.in_direction == "left"
    left_label, right_label = ("<- +1", "-1 ->") if in_left else ("<- -1", "+1 ->")
    font = cv2.FONT_HERSHEY_SIMPLEX
    for text, x in ((left_label, mx - 130), (right_label, mx + 20)):
        cv2.putText(frame, text, (x, 40), font, 0.9, (0, 0, 0), 5, cv2.LINE_AA)
        cv2.putText(frame, text, (x, 40), font, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    return frame


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------

class Engine:
    def __init__(self, settings):
        self.settings = settings
        self.alerts = AlertManager(settings)
        self.counter = PeopleCount(in_direction=settings["in_direction"],
                                   margin=settings["line_margin"])
        self.last_change = None  # {"delta": +1/-1, "time": "HH:MM:SS"}
        self._frame_size = None

        self._model = None
        self._model_lock = threading.Lock()
        self.model_state = "not loaded"  # not loaded / loading / ready / error: ...

        self._cam_thread = None
        self._stop_cam = threading.Event()
        self.camera_state = "stopped"     # stopped / starting / running / error
        self.camera_message = "Camera is off. Choose a camera and press Start."
        self.camera_source = None
        self.fps = 0.0

        self._jpeg = None
        self._jpeg_cond = threading.Condition()

        self.sms_log = collections.deque(maxlen=8)  # last few SMS results (no identities)
        self._shutdown = threading.Event()
        self._ticker = threading.Thread(target=self._alert_loop, name="alert-timer", daemon=True)
        self._ticker.start()

    # ----- settings -----

    def apply_settings(self, settings):
        """Use new settings immediately. Counts are kept."""
        self.settings = settings
        self.alerts.configure(settings)
        self._update_line()

    def _update_line(self):
        w, h = self._frame_size or (1, 1)
        p1, p2 = line_points(self.settings, w, h)
        margin_px = self.settings["line_margin"] * w  # dead zone scales with picture width
        self.counter.set_geometry(p1, p2, self.settings["in_direction"], margin_px)

    # ----- model -----

    def load_model(self):
        """Load YOLO once (downloads the model file on first use)."""
        with self._model_lock:
            if self._model is not None:
                return self._model
            self.model_state = "loading"
            try:
                from ultralytics import YOLO
                log.info("Loading AI model %s (downloads on first run)...", self.settings["model"])
                self._model = YOLO(self.settings["model"])
                self.model_state = "ready"
                log.info("AI model ready.")
            except Exception as exc:
                self.model_state = f"error: {exc}"
                log.error("Could not load the AI model: %s", exc)
                raise
            return self._model

    def load_model_in_background(self):
        threading.Thread(target=self._safe_load, name="model-loader", daemon=True).start()

    def _safe_load(self):
        try:
            self.load_model()
        except Exception:
            pass

    # ----- camera -----

    def resolve_source(self, kind, phone_url=None, webcam_index=None):
        """'webcam' -> index, 'phone' -> URL. A video file path also works (for testing)."""
        if kind == "webcam":
            return int(self.settings["webcam_index"] if webcam_index is None else webcam_index)
        if kind == "phone":
            url = normalize_stream_url(phone_url or self.settings["phone_stream_url"])
            if not url:
                raise ValueError("Enter the phone camera stream address first.")
            return url
        raise ValueError("Camera must be 'webcam' or 'phone'.")

    def start_camera(self, source):
        if self.camera_state in ("starting", "running"):
            self.stop_camera()
        self._stop_cam.clear()
        self.camera_source = source
        self.camera_state = "starting"
        self.camera_message = f"Connecting to {describe_source(source)}..."
        self._cam_thread = threading.Thread(target=self._camera_loop, args=(source,),
                                            name="camera", daemon=True)
        self._cam_thread.start()

    def stop_camera(self, message="Camera stopped."):
        self._stop_cam.set()
        if self._cam_thread and self._cam_thread is not threading.current_thread():
            self._cam_thread.join(timeout=10)
        self._cam_thread = None
        if self.camera_state != "error":
            self.camera_state = "stopped"
            self.camera_message = message

    def wait_camera(self, timeout=None):
        """Wait until the camera thread ends (used by tests and --source runs)."""
        if self._cam_thread:
            self._cam_thread.join(timeout)

    def _camera_loop(self, source):
        import cv2
        cap = None
        try:
            model = self.load_model()
            cap, error = open_capture(source, cv2)
            if cap is None:
                self._camera_failed(error)
                return
            self.camera_state = "running"
            self.camera_message = f"Counting from {describe_source(source)}."
            log.info(self.camera_message)

            failed, first = 0, True
            t_last, frames = time.monotonic(), 0
            while not self._stop_cam.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    failed += 1
                    if failed >= self.settings["max_failed_reads"]:
                        self._camera_failed("Camera closed or disconnected (no picture received).")
                        return
                    time.sleep(0.05)
                    continue
                failed = 0

                h, w = frame.shape[:2]
                if self._frame_size != (w, h):
                    self._frame_size = (w, h)
                    self._update_line()

                # persist=False on the first frame resets the tracker for a new session
                results = model.track(frame, persist=not first, tracker=self.settings["tracker"],
                                      classes=[PERSON_CLASS_ID], conf=self.settings["confidence"],
                                      verbose=False)
                first = False
                points, boxes = tracked_points(results, self.settings["track_point"])
                for delta in self.counter.update(points):
                    self.last_change = {"delta": delta, "time": dt.datetime.now().strftime("%H:%M:%S")}
                    log.info("%+d  ->  count = %d", delta, self.counter.value())

                self._publish(cv2, draw_frame(cv2, frame, self.counter, boxes))
                frames += 1
                if time.monotonic() - t_last >= 2:
                    self.fps = frames / (time.monotonic() - t_last)
                    t_last, frames = time.monotonic(), 0
        except Exception as exc:
            self._camera_failed(f"Camera error: {exc}")
        finally:
            if cap is not None:
                cap.release()
            self.fps = 0.0
            with self._jpeg_cond:
                self._jpeg = None
                self._jpeg_cond.notify_all()

    def _camera_failed(self, message):
        self.camera_state = "error"
        self.camera_message = message
        log.warning(message)

    def _publish(self, cv2, frame):
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            with self._jpeg_cond:
                self._jpeg = buf.tobytes()
                self._jpeg_cond.notify_all()

    def frames(self):
        """Generator of JPEG frames for the dashboard video (MJPEG)."""
        last = None
        while not self._shutdown.is_set():
            with self._jpeg_cond:
                self._jpeg_cond.wait(timeout=1.0)
                jpeg = self._jpeg
            if jpeg is None:
                if self.camera_state not in ("starting", "running"):
                    return
                continue
            if jpeg is not last:
                last = jpeg
                yield jpeg

    # ----- counts -----

    def reset_counts(self):
        self.counter.reset()
        self.last_change = None
        log.info("Count reset to zero.")

    # ----- alerts -----

    def _alert_loop(self):
        """Every second: check the alert rule, even when the camera is off."""
        while not self._shutdown.wait(1.0):
            try:
                alert = self.alerts.check(self.counter.value())
                if alert:
                    log.info("ALERT: %s", alert.text)
                    threading.Thread(target=self._send_alert, args=(alert,), daemon=True).start()
            except Exception as exc:  # never let the timer die
                log.error("Alert check failed: %s", exc)

    def _send_alert(self, alert):
        ok, info = False, ""
        try:
            ok, info = send_sms(self.settings, alert.text)
        except Exception as exc:
            info = f"Unexpected error: {exc}"
        finally:
            self.alerts.report_result(alert, ok)
        self._log_sms("alert", ok, info)
        if not ok:
            log.error("SMS ERROR: %s Will retry in %g s.", info,
                      self.settings["retry_after_failure_seconds"])

    def send_test_sms(self):
        now = dt.datetime.now()
        text = (f"People counter TEST {now:%H:%M} {now:%d-%m-%Y}: SMS alerts are working. "
                f"Count now: {self.counter.value():+d}.")
        ok, info = send_sms(self.settings, text)
        self._log_sms("test", ok, info)
        return ok, info

    def _log_sms(self, kind, ok, info):
        self.sms_log.appendleft({"time": dt.datetime.now().strftime("%H:%M:%S"),
                                 "kind": kind, "ok": ok, "info": info})
        (log.info if ok else log.error)("SMS %s: %s", "sent" if ok else "FAILED", info)

    # ----- status -----

    def snapshot(self):
        s = self.settings
        return {
            "count": self.counter.value(),
            "in_view": self.counter.in_view() if self.camera_state == "running" else 0,
            "last_change": self.last_change,
            "camera": {"state": self.camera_state, "message": self.camera_message,
                       "source": None if self.camera_source is None else str(self.camera_source),
                       "fps": round(self.fps, 1)},
            "model": self.model_state,
            "alert": {"enabled": s["alert_enabled"], "active": self.alerts.is_active(),
                      "start": s["alert_start_time"], "end": s["alert_end_time"] or "24:00",
                      "receiver": s["receiver_phone_number"], "repeat": s["alert_repeat"]},
            "in_direction": s["in_direction"],
            "sms_log": list(self.sms_log),
            "time": dt.datetime.now().strftime("%H:%M:%S"),
        }

    def shutdown(self):
        self._shutdown.set()
        self.stop_camera()
