"""Load, check and save settings.json.

The same validate() is used for the file on disk and for changes made in the
dashboard, so both are held to the same rules.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import tempfile

DEFAULTS = {
    # Camera
    "camera_source_default": "",        # "webcam", "phone" or "" (choose in dashboard)
    "webcam_index": 0,
    "phone_stream_url": "",
    "max_failed_reads": 50,
    # Counting
    "model": "yolo11n.pt",
    "confidence": 0.4,
    "tracker": "bytetrack.yaml",
    "line_position": 0.5,
    "counting_line": None,              # optional [x1, y1, x2, y2] override, fractions 0-1
    "in_direction": "left",             # walking LEFT = IN, walking RIGHT = OUT
    "track_point": "bottom",
    "line_margin": 0.06,                # dead zone each side of the line, share of picture width
    # Alert
    "alert_enabled": True,
    "alert_start_time": "22:00",
    "alert_end_time": "06:00",
    "alert_repeat": "on_increase",      # "on_increase" or "once"
    "retry_after_failure_seconds": 60,
    # SMS gateway
    "receiver_phone_number": "",        # set in the dashboard, e.g. "+91XXXXXXXXXX"
    "sms_gateway_url": "http://PHONE_IP:8080",
    "sms_gateway_endpoint": "/message",
    "sms_gateway_username": "sms",
    "sms_gateway_password": "CHANGE_ME",
    "sms_gateway_api_key": "",
    "sms_message_format": "text_message",
    "sms_timeout_seconds": 10,
    # Dashboard
    "dashboard_host": "127.0.0.1",
    "dashboard_port": 8000,
    "dashboard_password": "",
    "open_browser": True,
}

# Secrets are never sent to the browser.
SECRET_KEYS = ("sms_gateway_password", "sms_gateway_api_key", "dashboard_password")

PHONE_RE = re.compile(r"^\+\d{8,15}$")


class SettingsError(ValueError):
    """Raised with a list of readable problems."""

    def __init__(self, problems):
        self.problems = problems
        super().__init__("; ".join(problems))


def parse_hhmm(text):
    """'22:00' or '9:30' -> datetime.time. Raises ValueError."""
    return dt.datetime.strptime(str(text).strip(), "%H:%M").time()


def phone_numbers(text):
    """'+91..., +91...' -> ['+91...', '+91...']"""
    return [p.strip().replace(" ", "") for p in str(text).split(",") if p.strip()]


def validate(raw):
    """Return a clean settings dict, or raise SettingsError listing every problem."""
    s = dict(DEFAULTS)
    s.update({k: v for k, v in raw.items() if k in DEFAULTS})
    if s["alert_repeat"] == "on_change":  # name used by version 2.0
        s["alert_repeat"] = "on_increase"
    problems = []

    def number(key, kind, lo, hi):
        try:
            s[key] = kind(s[key])
            if not lo <= s[key] <= hi:
                raise ValueError
        except (TypeError, ValueError):
            problems.append(f"{key} must be a number between {lo} and {hi}")

    def choice(key, options):
        s[key] = str(s[key]).strip().lower()
        if s[key] not in options:
            problems.append(f"{key} must be one of: {', '.join(o or '(empty)' for o in options)}")

    def boolean(key):
        v = s[key]
        if isinstance(v, str):
            v = v.strip().lower() in ("true", "1", "yes", "on")
        s[key] = bool(v)

    choice("camera_source_default", ("", "webcam", "phone"))
    number("webcam_index", int, 0, 10)
    s["phone_stream_url"] = str(s["phone_stream_url"]).strip()
    number("max_failed_reads", int, 1, 10000)

    s["model"] = str(s["model"]).strip() or DEFAULTS["model"]
    number("confidence", float, 0.05, 0.95)
    s["tracker"] = str(s["tracker"]).strip() or DEFAULTS["tracker"]
    number("line_position", float, 0.05, 0.95)
    if s["counting_line"] not in (None, "", []):
        try:
            line = [float(v) for v in s["counting_line"]]
            if len(line) != 4 or not all(0 <= v <= 1 for v in line):
                raise ValueError
            s["counting_line"] = line
        except (TypeError, ValueError):
            problems.append("counting_line must be null or 4 numbers 0-1: [x1, y1, x2, y2]")
    else:
        s["counting_line"] = None
    choice("in_direction", ("left", "right"))
    choice("track_point", ("bottom", "center"))
    number("line_margin", float, 0.0, 0.3)

    boolean("alert_enabled")
    for key in ("alert_start_time", "alert_end_time"):
        text = str(s[key]).strip()
        if key == "alert_end_time" and not text:
            s[key] = ""
            continue
        try:
            s[key] = parse_hhmm(text).strftime("%H:%M")
        except ValueError:
            problems.append(f'{key} must be a 24-hour time like "22:00"')
    choice("alert_repeat", ("on_increase", "once"))
    number("retry_after_failure_seconds", float, 5, 86400)

    numbers = phone_numbers(s["receiver_phone_number"])
    if numbers and not all(PHONE_RE.match(n) for n in numbers):
        problems.append("receiver_phone_number must start with + and country code, "
                        "e.g. +91XXXXXXXXXX (separate several numbers with commas)")
    else:
        s["receiver_phone_number"] = ", ".join(numbers)
    s["sms_gateway_url"] = str(s["sms_gateway_url"]).strip().rstrip("/")
    if not re.match(r"^https?://", s["sms_gateway_url"]):
        problems.append("sms_gateway_url must start with http:// or https://")
    s["sms_gateway_endpoint"] = "/" + str(s["sms_gateway_endpoint"]).strip().lstrip("/")
    for key in ("sms_gateway_username", "sms_gateway_password", "sms_gateway_api_key", "dashboard_password"):
        s[key] = str(s[key] or "").strip()
    choice("sms_message_format", ("text_message", "legacy"))
    number("sms_timeout_seconds", float, 1, 120)

    s["dashboard_host"] = str(s["dashboard_host"]).strip() or "127.0.0.1"
    number("dashboard_port", int, 1, 65535)
    boolean("open_browser")

    if problems:
        raise SettingsError(problems)
    return s


def load(path):
    """Read settings.json (creating it with defaults if missing) and validate it."""
    if not os.path.exists(path):
        save(path, DEFAULTS)
    with open(path, encoding="utf-8") as f:
        try:
            raw = json.load(f)
        except json.JSONDecodeError as exc:
            raise SettingsError([f"settings.json is not valid JSON (line {exc.lineno}): {exc.msg}"])
    return validate(raw)


def save(path, settings):
    """Write settings atomically so a crash never leaves a half-written file."""
    data = {k: settings[k] for k in DEFAULTS}
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def public_view(settings):
    """Settings safe to show in the browser: secrets replaced by a 'set' flag."""
    view = {k: v for k, v in settings.items() if k not in SECRET_KEYS}
    for key in SECRET_KEYS:
        view[key + "_set"] = bool(settings.get(key))
    return view


def merge_update(current, changes):
    """Apply dashboard changes. An empty secret field means 'keep the current one'."""
    merged = dict(current)
    for key, value in changes.items():
        if key not in DEFAULTS:
            continue
        if key in SECRET_KEYS and (value is None or value == ""):
            continue
        merged[key] = value
    return validate(merged)
