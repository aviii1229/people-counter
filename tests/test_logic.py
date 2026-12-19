"""Tests for settings, counting, alert rule and SMS. No camera, phone or network needed.
Run:  python -m pytest -q
"""

import datetime as dt
import json

import pytest
import requests

from app import config
from app.alerts import AlertManager, period_key
from app.counter import PeopleCount, line_points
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

def vertical(direction="left", confirm=1, lost=5):
    # vertical line x=100 from y=0 to y=200, dead zone 10 px
    return PeopleCount((100, 0), (100, 200), direction, margin=10,
                       confirm_frames=confirm, lost_frames=lost)


def walk(c, tid, xs, y=100):
    for x in xs:
        c.update({tid: (x, y)})


def leave(c):
    """Nobody in view for long enough: everyone who was there has left."""
    for _ in range(c.lost_frames + 1):
        c.update({})


def test_nothing_changes_until_the_person_leaves():
    c = vertical()
    walk(c, 1, range(200, 0, -5))   # walked right -> left, still in view
    assert c.value() == 0 and c.in_view() == 1
    leave(c)
    assert c.value() == 1 and c.last_change == 1 and c.in_view() == 0


def test_right_to_left_is_plus_one_left_to_right_is_minus_one():
    c = vertical()
    walk(c, 1, range(200, 0, -5)); leave(c)
    assert c.value() == 1
    walk(c, 2, range(0, 200, 5)); leave(c)
    assert c.value() == 0 and c.last_change == -1


def test_direction_setting_right_swaps():
    c = vertical("right")
    walk(c, 1, range(0, 200, 5)); leave(c)
    assert c.value() == 1


def test_example_plus1_plus1_minus1_gives_1():
    c = vertical()
    walk(c, 1, range(200, 0, -10)); leave(c)   # +1
    walk(c, 2, range(200, 0, -10)); leave(c)   # +1
    walk(c, 3, range(0, 200, 10)); leave(c)    # -1
    assert c.value() == 1


def test_leaving_on_the_same_side_is_no_change():
    c = vertical()
    walk(c, 1, [180, 150, 50, 30, 50, 150, 180]); leave(c)  # crossed and came back
    assert c.value() == 0


def test_back_and_forth_counts_only_where_they_finally_leave():
    c = vertical()
    walk(c, 1, [150, 50, 150, 50, 150, 50, 30]); leave(c)
    assert c.value() == 1


def test_sitting_on_the_line_never_counts():
    """Report finding A: a seated person swaying around the line made 136 counts."""
    import random
    rnd = random.Random(1)
    c = PeopleCount((320, 0), (320, 480), "left", margin=0.06 * 640)
    for _ in range(3000):  # ~2.5 minutes at 20 fps, swaying +-80 px (well past the dead zone)
        c.update({7: (320 + rnd.uniform(-80, 80), 470)})
    assert c.value() == 0 and c.in_view() == 1


def test_short_tracker_gap_is_not_leaving():
    c = vertical(lost=5)
    walk(c, 1, [180, 150, 120])
    for _ in range(3):           # missing for 3 frames only (e.g. blocked for a moment)
        c.update({})
    walk(c, 1, [60, 30]); leave(c)
    assert c.value() == 1


def test_two_people_crossing_together():
    c = vertical()
    for x in range(0, 200, 10):
        c.update({1: (200 - x, 50), 2: (x, 150)})
    leave(c)
    assert c.value() == 0


def test_appearing_and_leaving_on_one_side_not_counted():
    c = vertical()
    walk(c, 1, [40, 30, 20]); leave(c)
    assert c.value() == 0


def test_passing_beyond_line_end_not_counted():
    c = vertical()
    walk(c, 1, range(200, 0, -10), y=500); leave(c)
    assert c.value() == 0


def test_short_flicker_needs_confirmation():
    c = vertical(confirm=3)
    walk(c, 1, [150, 150, 150, 50, 50]); leave(c)  # only 2 frames on the other side
    assert c.value() == 0


def test_reset_clears_count_and_people_in_view():
    c = vertical()
    walk(c, 1, range(200, 0, -10)); leave(c)
    c.set_geometry((300, 0), (300, 200), "left", 10)
    assert c.value() == 1
    walk(c, 2, [350, 250])
    c.reset()
    leave(c)
    assert c.value() == 0 and c.last_change is None


def test_horizontal_line_rejected_for_left_right():
    with pytest.raises(ValueError):
        PeopleCount((0, 100), (200, 100), "left")


def test_line_points_from_settings():
    assert line_points(settings(line_position=0.25), 800, 600) == ((200, 0), (200, 600))
    assert line_points(settings(counting_line=[0.4, 0, 0.6, 1]), 100, 100) == ((40, 0), (60, 100))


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


def sent(m, count, now=NIGHT, mono=0):
    """check + report success; returns the alert or None."""
    a = m.check(count, now, mono)
    if a:
        m.report_result(a, True, mono)
    return a


def test_nothing_before_start_time():
    assert mgr().check(3, dt.datetime(2026, 1, 1, 21, 0), 0) is None


def test_zero_or_negative_never_alerts():
    m = mgr()
    assert m.check(0, NIGHT, 0) is None
    assert m.check(-2, NIGHT, 0) is None


def test_positive_at_start_time_sends_immediately():
    m = mgr()
    assert m.check(1, dt.datetime(2026, 1, 1, 21, 59, 59), 0) is None
    a = m.check(1, dt.datetime(2026, 1, 1, 22, 0, 0), 1)
    assert a.text == ("People counter ALERT 22:00 01-01-2026: count is +1. "
                      "1 more person(s) went in than came out.")


def test_on_increase_repeats_only_when_count_rises():
    m = mgr(alert_repeat="on_increase")
    assert sent(m, 2)
    assert sent(m, 2) is None
    assert sent(m, 1) is None
    assert sent(m, 2) is None      # back to 2: not higher than the last SMS
    assert sent(m, 3)


def test_once_mode_sends_one_per_period():
    m = mgr(alert_repeat="once")
    assert sent(m, 2)
    assert sent(m, 5) is None
    assert sent(m, 5, now=dt.datetime(2026, 1, 2, 22, 1))  # next night


def test_saving_settings_does_not_resend():
    """Report finding B: saving settings during the period sent a duplicate SMS."""
    m = mgr()
    assert sent(m, 2)
    m.configure(settings(alert_start_time="22:00", receiver_phone_number="+911234567890"))
    assert m.check(2, NIGHT, 5) is None
    m.configure(settings(alert_start_time="21:00"))
    assert m.check(2, NIGHT, 6) is None


def test_alerts_disabled():
    assert mgr(alert_enabled=False).check(5, NIGHT, 0) is None


def test_failure_retries_after_wait_and_blocks_while_pending():
    m = mgr(retry_after_failure_seconds=60)
    a = m.check(2, NIGHT, 0)
    assert m.check(3, NIGHT, 0) is None     # first one still sending
    m.report_result(a, False, 0)
    assert m.check(2, NIGHT, 30) is None
    assert m.check(2, NIGHT, 61)


def test_changing_start_time_applies():
    m = mgr()
    assert m.check(2, dt.datetime(2026, 1, 1, 20, 0), 0) is None
    m.configure(settings(alert_start_time="19:00"))
    assert m.check(2, dt.datetime(2026, 1, 1, 20, 0), 0)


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


def test_old_settings_file_still_loads():
    s = config.validate({"alert_repeat": "on_change", "send_all_clear": True, "line_margin_px": 15})
    assert s["alert_repeat"] == "on_increase" and "send_all_clear" not in s
