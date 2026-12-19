"""Tests for settings, counting, alert rule and SMS. No camera, phone or network needed.
Run:  python -m pytest -q
"""

import datetime as dt
import json

import pytest
import requests

from app import config
from app.alerts import AlertManager, period_key
from app.counter import LineCounter, line_points
from app.engine import normalize_stream_url
from app.sms import send_sms

T = dt.time
NIGHT = dt.datetime(2026, 1, 1, 22, 30)


def settings(**kw):
    s = dict(config.DEFAULTS)
    s.update(kw)
    return config.validate(s)


# ---------------- settings ----------------

def test_defaults_are_valid_and_have_placeholders():
    s = settings()
    assert s["alert_start_time"] == "22:00"
    assert s["receiver_phone_number"] == ""
    assert s["sms_gateway_url"] == "http://PHONE_IP:8080"
    assert s["in_direction"] == "left"


def test_example_file_matches_defaults():
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "settings.example.json")
    with open(path, encoding="utf-8") as f:
        assert json.load(f) == config.DEFAULTS


def test_missing_settings_file_is_created(tmp_path):
    path = tmp_path / "settings.json"
    s = config.load(str(path))
    assert path.exists() and s["alert_start_time"] == "22:00"


def test_invalid_values_are_all_reported():
    with pytest.raises(config.SettingsError) as e:
        settings(alert_start_time="10pm", receiver_phone_number="5550001111", in_direction="up")
    text = str(e.value)
    assert "alert_start_time" in text and "receiver_phone_number" in text and "in_direction" in text


def test_bad_json_gives_clear_error(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{ bad json", encoding="utf-8")
    with pytest.raises(config.SettingsError) as e:
        config.load(str(p))
    assert "not valid JSON" in str(e.value)


def test_several_phone_numbers_and_time_normalised():
    s = settings(receiver_phone_number="+91 55500 01111,+911234567890", alert_start_time="9:05")
    assert s["receiver_phone_number"] == "+915550001111, +911234567890"
    assert s["alert_start_time"] == "09:05"


def test_save_and_reload_roundtrip(tmp_path):
    p = str(tmp_path / "s.json")
    config.save(p, settings(alert_start_time="21:15"))
    assert config.load(p)["alert_start_time"] == "21:15"


def test_secrets_hidden_and_kept_when_blank():
    s = settings(sms_gateway_password="secret")
    view = config.public_view(s)
    assert "sms_gateway_password" not in view and view["sms_gateway_password_set"] is True
    merged = config.merge_update(s, {"sms_gateway_password": "", "alert_start_time": "20:00"})
    assert merged["sms_gateway_password"] == "secret" and merged["alert_start_time"] == "20:00"


# ---------------- camera address ----------------

def test_stream_url_normalisation():
    assert normalize_stream_url("192.168.1.5:8080") == "http://192.168.1.5:8080/video"
    assert normalize_stream_url("http://192.168.1.5:4747/video") == "http://192.168.1.5:4747/video"
    assert normalize_stream_url("rtsp://10.0.0.2:8554/live") == "rtsp://10.0.0.2:8554/live"


# ---------------- counting ----------------

def vertical(direction="left"):
    return LineCounter((100, 0), (100, 200), direction, margin=10)


def walk(c, tid, xs, y=100):
    for x in xs:
        c.update({tid: (x, y)})


def test_walking_left_is_in_by_default():
    c = vertical()
    walk(c, 1, range(200, 0, -5))
    assert (c.in_count, c.out_count) == (1, 0)


def test_walking_right_is_out_by_default():
    c = vertical()
    walk(c, 1, range(0, 200, 5))
    assert (c.in_count, c.out_count) == (0, 1)


def test_direction_setting_right_swaps():
    c = vertical("right")
    walk(c, 1, range(0, 200, 5))
    assert (c.in_count, c.out_count) == (1, 0)


def test_example_1in_2in_1out_gives_inside_1():
    c = vertical()
    walk(c, 1, range(200, 0, -10))   # IN
    walk(c, 2, range(200, 0, -10))   # IN
    walk(c, 3, range(0, 200, 10))    # OUT
    assert (c.in_count, c.out_count, c.inside) == (2, 1, 1)


def test_jitter_on_line_counts_once():
    c = vertical()
    walk(c, 1, [150, 130, 105, 95, 104, 96, 103, 50, 40])
    assert (c.in_count, c.out_count) == (1, 0)


def test_two_people_crossing_together():
    c = vertical()
    for x in range(0, 200, 10):
        c.update({1: (200 - x, 50), 2: (x, 150)})
    assert (c.in_count, c.out_count) == (1, 1)


def test_appearing_already_past_line_not_counted():
    c = vertical()
    walk(c, 1, [40, 30, 20])
    assert c.in_count == c.out_count == 0


def test_passing_beyond_line_end_not_counted():
    c = vertical()
    walk(c, 1, range(200, 0, -10), y=500)
    assert c.in_count == 0


def test_moving_line_keeps_counts():
    c = vertical()
    walk(c, 1, range(200, 0, -10))
    c.set_geometry((300, 0), (300, 200), "left", 10)
    assert c.in_count == 1


def test_horizontal_line_rejected_for_left_right():
    with pytest.raises(ValueError):
        LineCounter((0, 100), (200, 100), "left")


def test_line_points_from_settings():
    assert line_points(settings(line_position=0.25), 800, 600) == ((200, 0), (200, 600))
    assert line_points(settings(counting_line=[0.4, 0, 0.6, 1]), 100, 100) == ((40, 0), (60, 100))


def test_stale_tracks_forgotten():
    c = vertical()
    c.update({1: (150, 100)})
    for _ in range(LineCounter.STALE_AFTER_FRAMES + 2):
        c.update({})
    assert 1 not in c._sides


# ---------------- alert period ----------------

@pytest.mark.parametrize("now,start,end,active", [
    (dt.datetime(2026, 1, 1, 21, 59), T(22), T(6), False),
    (dt.datetime(2026, 1, 1, 22, 0), T(22), T(6), True),
    (dt.datetime(2026, 1, 2, 3, 0), T(22), T(6), True),
    (dt.datetime(2026, 1, 2, 6, 0), T(22), T(6), False),
    (dt.datetime(2026, 1, 1, 23, 0), T(22), None, True),
    (dt.datetime(2026, 1, 2, 12, 0), T(8), T(17), True),
    (dt.datetime(2026, 1, 2, 18, 0), T(8), T(17), False),
])
def test_period(now, start, end, active):
    assert (period_key(now, start, end) is not None) == active


def test_overnight_period_has_one_key():
    assert period_key(dt.datetime(2026, 1, 1, 23), T(22), T(6)) == \
        period_key(dt.datetime(2026, 1, 2, 2), T(22), T(6))


# ---------------- alert rule ----------------

def mgr(**kw):
    return AlertManager(settings(**kw))


def sent(m, i, o, now=NIGHT, mono=0):
    """check + report success; returns the alert or None."""
    a = m.check(i, o, now, mono)
    if a:
        m.report_result(a, True, mono)
    return a


def test_nothing_before_start_time():
    assert mgr().check(3, 1, dt.datetime(2026, 1, 1, 21, 0), 0) is None


def test_nothing_when_equal():
    assert mgr().check(4, 4, NIGHT, 0) is None


def test_unequal_at_start_time_sends_immediately():
    # 1 IN at 20:00, nobody came out -> SMS right at 22:00
    m = mgr()
    assert m.check(1, 0, dt.datetime(2026, 1, 1, 21, 59, 59), 0) is None
    a = m.check(1, 0, dt.datetime(2026, 1, 1, 22, 0, 0), 1)
    assert a.kind == "unequal"
    assert a.text.startswith("People counter ALERT 22:00 01-01-2026")
    assert "IN=1, OUT=0, DIFFERENCE=+1" in a.text


def test_more_out_than_in_is_also_unequal():
    a = mgr().check(1, 3, NIGHT, 0)
    assert a and "DIFFERENCE=-2" in a.text and "more OUT than IN" in a.text


def test_on_change_repeats_only_when_difference_changes():
    m = mgr(alert_repeat="on_change")
    assert sent(m, 2, 1)
    assert sent(m, 2, 1) is None          # unchanged
    assert sent(m, 3, 2) is None          # still inside = 1
    assert sent(m, 3, 1)                  # inside 2 -> new alert
    assert sent(m, 3, 3) is None          # balanced: no SMS
    assert sent(m, 4, 3)                  # unequal again -> alert


def test_once_mode_sends_one_per_period():
    m = mgr(alert_repeat="once")
    assert sent(m, 2, 1)
    assert sent(m, 5, 1) is None
    assert sent(m, 5, 1, now=dt.datetime(2026, 1, 2, 22, 1))  # next night


def test_all_clear_at_start_when_equal():
    m = mgr(send_all_clear=True)
    a = sent(m, 3, 3)
    assert a.kind == "all_clear" and "Nobody inside" in a.text
    assert sent(m, 3, 3) is None               # only once
    assert sent(m, 4, 3).kind == "unequal"     # still alerts on unequal


def test_no_all_clear_if_period_starts_unequal():
    m = mgr(send_all_clear=True)
    assert sent(m, 2, 1).kind == "unequal"
    assert sent(m, 2, 2) is None


def test_alerts_disabled():
    assert mgr(alert_enabled=False).check(5, 0, NIGHT, 0) is None


def test_failure_retries_after_wait_and_blocks_while_pending():
    m = mgr(retry_after_failure_seconds=60)
    a = m.check(2, 0, NIGHT, 0)
    assert m.check(3, 0, NIGHT, 0) is None     # first one still sending
    m.report_result(a, False, 0)
    assert m.check(2, 0, NIGHT, 30) is None
    assert m.check(2, 0, NIGHT, 61)


def test_changing_settings_applies_new_time():
    m = mgr()
    assert m.check(2, 0, dt.datetime(2026, 1, 1, 20, 0), 0) is None
    m.configure(settings(alert_start_time="19:00"))
    assert m.check(2, 0, dt.datetime(2026, 1, 1, 20, 0), 0)


# ---------------- SMS ----------------

class Resp:
    def __init__(self, code, text="{}"):
        self.status_code, self.text = code, text


def gw(**kw):
    kw.setdefault("receiver_phone_number", "+915550001111")
    return settings(sms_gateway_url="http://192.168.1.30:8080", **kw)


def test_sms_request_shape():
    seen = {}

    def post(url, **kw):
        seen.update(url=url, **kw)
        return Resp(202)

    ok, _ = send_sms(gw(receiver_phone_number="+915550001111,+911234567890"), "hi", post)
    assert ok
    assert seen["url"] == "http://192.168.1.30:8080/message"
    assert seen["json"] == {"textMessage": {"text": "hi"},
                            "phoneNumbers": ["+915550001111", "+911234567890"]}
    assert seen["auth"] == ("sms", "CHANGE_ME")


def test_sms_legacy_and_api_key():
    seen = {}

    def post(url, **kw):
        seen.update(kw)
        return Resp(200)

    assert send_sms(gw(sms_message_format="legacy", sms_gateway_api_key="K"), "hi", post)[0]
    assert seen["json"] == {"message": "hi", "phoneNumbers": ["+915550001111"]}
    assert seen["headers"]["Authorization"] == "Bearer K" and seen["auth"] is None


def test_sms_placeholder_not_sent():
    ok, info = send_sms(settings(), "x", lambda *a, **k: pytest.fail("should not send"))
    assert not ok and "PHONE_IP" in info


@pytest.mark.parametrize("exc,word", [(requests.exceptions.ConnectionError(), "connect"),
                                      (requests.exceptions.Timeout(), "answer")])
def test_sms_network_errors(exc, word):
    def post(*a, **k):
        raise exc
    ok, info = send_sms(gw(), "x", post)
    assert not ok and word in info


def test_sms_bad_login():
    ok, info = send_sms(gw(), "x", lambda *a, **k: Resp(401))
    assert not ok and "login" in info


def test_sms_without_receiver_number_not_sent():
    ok, info = send_sms(gw(receiver_phone_number=""), "x", lambda *a, **k: pytest.fail("should not send"))
    assert not ok and "receiver phone number" in info
