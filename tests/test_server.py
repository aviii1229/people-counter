"""Dashboard API tests (Flask test client). No camera or network needed."""

import base64
import json

import pytest

from app import config
from app.engine import Engine
from app.server import create_app


@pytest.fixture
def setup(tmp_path):
    path = str(tmp_path / "settings.json")
    s = config.load(path)
    engine = Engine(s)
    app = create_app(engine, path)
    yield app.test_client(), engine, path
    engine.shutdown()


def test_pages_and_static_files(setup):
    client, _, _ = setup
    home = client.get("/").data
    assert b"Bring it into focus." in home and b'location.href = "/dashboard"' in home
    assert b"/static/home/vendor/gsap.min.js" in home
    assert b'id="uvLoading"' in home and b"uv-wheel-and-hamster" in home   # loader before the dashboard
    dash = client.get("/dashboard").data
    assert b"People Counter" in dash and b'href="/"' in dash
    assert b'id="privacy-card"' in dash and dash.count(b"uv-input-border") >= 10   # privacy note, underline inputs
    for path in ("/static/app.js", "/static/style.css",
                 "/static/home/vendor/gsap.min.js", "/static/home/vendor/ScrollTrigger.min.js"):
        assert client.get(path).status_code == 200, path
    for photo in ("/lake.webp", "/lake-blur.webp"):
        r = client.get(photo)
        assert r.status_code == 200 and r.mimetype == "image/webp", photo


def test_status_shows_only_the_count(setup):
    client, engine, _ = setup
    engine.counter.count = 1
    data = client.get("/api/status").get_json()
    assert data["count"] == 1 and data["in_direction"] == "left"
    assert set(data) == {"count", "in_view", "last_change", "camera", "model", "alert", "in_direction", "sms_log", "time"}


def test_settings_hide_secrets(setup):
    client, _, _ = setup
    data = client.get("/api/settings").get_json()
    assert "sms_gateway_password" not in data and data["sms_gateway_password_set"] is True


def test_change_time_and_number_saves_file_and_applies(setup):
    client, engine, path = setup
    r = client.post("/api/settings", json={"alert_start_time": "21:30",
                                          "receiver_phone_number": "+911112223334",
                                          "sms_gateway_password": ""})
    assert r.status_code == 200
    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["alert_start_time"] == "21:30"
    assert saved["receiver_phone_number"] == "+911112223334"
    assert saved["sms_gateway_password"] == "CHANGE_ME"   # blank = unchanged
    assert engine.alerts.start.strftime("%H:%M") == "21:30"


def test_invalid_settings_rejected_and_file_unchanged(setup):
    client, _, path = setup
    before = open(path, encoding="utf-8").read()
    r = client.post("/api/settings", json={"receiver_phone_number": "12345"})
    assert r.status_code == 400 and "receiver_phone_number" in r.get_json()["error"]
    assert open(path, encoding="utf-8").read() == before


def test_reset_count(setup):
    client, engine, _ = setup
    engine.counter.count = 5
    client.post("/api/count/reset", json={})
    assert engine.counter.value() == 0


def test_camera_stop_is_a_post(setup):
    client, _, _ = setup
    assert client.post("/api/camera/stop", json={}).status_code == 200


def test_phone_camera_without_address_rejected(setup):
    client, _, _ = setup
    r = client.post("/api/camera/start", json={"source": "phone", "phone_stream_url": ""})
    assert r.status_code == 400


def test_test_sms_reports_placeholder(setup):
    client, _, _ = setup
    r = client.post("/api/sms/test", json={})
    assert r.status_code == 502 and "PHONE_IP" in r.get_json()["error"]


def test_dashboard_password(setup):
    client, engine, _ = setup
    engine.settings = dict(engine.settings, dashboard_password="pw")
    assert client.get("/api/status").status_code == 401
    good = base64.b64encode(b"any:pw").decode()
    bad = base64.b64encode(b"any:nope").decode()
    assert client.get("/api/status", headers={"Authorization": "Basic " + bad}).status_code == 401
    assert client.get("/api/status", headers={"Authorization": "Basic " + good}).status_code == 200
