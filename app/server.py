"""Local web dashboard: serves the page, the live video and a small JSON API.

By default it listens on 127.0.0.1 (this laptop only), so no login is needed.
If you set dashboard_password, the browser asks for it (any username).
"""

from __future__ import annotations

import hmac
import logging
import os

from flask import Flask, Response, jsonify, request, send_from_directory

from . import config

log = logging.getLogger("people_counter")
STATIC = os.path.join(os.path.dirname(__file__), "static")
HOME = os.path.join(STATIC, "home")


def create_app(engine, settings_path):
    app = Flask(__name__, static_folder=None)

    # ----- optional password -----
    @app.before_request
    def require_password():
        password = engine.settings["dashboard_password"]
        if not password:
            return None
        auth = request.authorization
        if auth and auth.password and hmac.compare_digest(auth.password, password):
            return None
        return Response("Password required", 401,
                        {"WWW-Authenticate": 'Basic realm="People Counter"'})

    @app.after_request
    def no_cache(resp):
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def error(message, code=400, **extra):
        return jsonify(ok=False, error=message, **extra), code

    # ----- pages -----
    @app.get("/")
    def home():
        """Main page (the camera story). Clicking the camera opens /dashboard."""
        return send_from_directory(HOME, "index.html")

    @app.get("/dashboard")
    def dashboard():
        return send_from_directory(STATIC, "index.html")

    @app.get("/<any('lake.webp', 'lake-blur.webp'):name>")
    def home_photo(name):
        """The main page's photos, kept in app/static/home/."""
        return send_from_directory(HOME, name)

    @app.get("/static/<path:name>")
    def static_file(name):
        return send_from_directory(STATIC, name)

    # ----- live data -----
    @app.get("/api/status")
    def status():
        return jsonify(engine.snapshot())

    @app.get("/video")
    def video():
        def stream():
            for jpeg in engine.frames():
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
        return Response(stream(), mimetype="multipart/x-mixed-replace; boundary=frame")

    # ----- settings -----
    @app.get("/api/settings")
    def get_settings():
        return jsonify(config.public_view(engine.settings))

    @app.post("/api/settings")
    def save_settings():
        changes = request.get_json(silent=True) or {}
        try:
            new = config.merge_update(engine.settings, changes)
        except config.SettingsError as exc:
            return error("Please fix: " + "; ".join(exc.problems), problems=exc.problems)
        config.save(settings_path, new)
        engine.apply_settings(new)
        log.info("Settings saved.")
        return jsonify(ok=True, settings=config.public_view(new))

    # ----- camera -----
    @app.post("/api/camera/start")
    def camera_start():
        body = request.get_json(silent=True) or {}
        kind = body.get("source", "webcam")
        try:
            source = engine.resolve_source(kind, body.get("phone_stream_url"), body.get("webcam_index"))
        except (TypeError, ValueError) as exc:
            return error(str(exc))
        # Remember the choice so next time it is pre-selected.
        changes = {"camera_source_default": kind}
        if kind == "phone":
            changes["phone_stream_url"] = source
        try:
            new = config.merge_update(engine.settings, changes)
            config.save(settings_path, new)
            engine.apply_settings(new)
        except config.SettingsError:
            pass
        engine.start_camera(source)
        return jsonify(ok=True)

    @app.post("/api/camera/stop")
    def camera_stop():
        engine.stop_camera()
        return jsonify(ok=True)

    # ----- actions -----
    @app.post("/api/count/reset")
    def count_reset():
        engine.reset_counts()
        return jsonify(ok=True)

    @app.post("/api/sms/test")
    def sms_test():
        ok, info = engine.send_test_sms()
        return (jsonify(ok=True, info=info) if ok else error(info, 502))

    return app
