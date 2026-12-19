"""Start the People Counter.

    python run.py                 start the dashboard (opens in your browser)
    python run.py --no-browser    do not open the browser automatically
    python run.py --source FILE   count from a video file and print the count (testing)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app import config  # noqa: E402
from app.engine import Engine  # noqa: E402


def setup_logging():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("waitress").setLevel(logging.WARNING)


def run_file(engine, path):
    """Count a video file without the dashboard (for testing)."""
    if not os.path.exists(path):
        sys.exit(f"Video file not found: {path}")
    engine.start_camera(path)
    engine.wait_camera()
    v = engine.counter.value()
    print(f"Final count: {v:+d}" if v else "Final count: 0")
    # give a pending SMS a moment to finish
    threading.Event().wait(2)
    engine.shutdown()


def run_dashboard(engine, settings, settings_path, open_browser):
    from waitress import serve
    from app.server import create_app

    app = create_app(engine, settings_path)
    host, port = settings["dashboard_host"], settings["dashboard_port"]
    shown_host = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
    url = f"http://{shown_host}:{port}"

    engine.load_model_in_background()
    default = settings["camera_source_default"]
    if default == "webcam" or (default == "phone" and settings["phone_stream_url"]):
        engine.start_camera(engine.resolve_source(default))

    print("\n" + "=" * 60)
    print(f"  People Counter dashboard:  {url}")
    print("  Keep this window open. Press Ctrl+C here to stop.")
    print("=" * 60 + "\n")
    if open_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    try:
        serve(app, host=host, port=port, threads=12, channel_timeout=30)
    except OSError as exc:
        print(f"ERROR: Could not start the dashboard on port {port}: {exc}\n"
              f"Another program may be using it. Change dashboard_port in settings.json.")
    except KeyboardInterrupt:
        pass
    finally:
        print("Stopping...")
        engine.shutdown()


def main():
    p = argparse.ArgumentParser(description="People Counter with SMS alerts")
    p.add_argument("--settings", default=os.path.join(HERE, "settings.json"))
    p.add_argument("--no-browser", action="store_true", help="do not open the browser")
    p.add_argument("--source", help="count from a video file instead of the dashboard (testing)")
    args = p.parse_args()

    setup_logging()
    try:
        settings = config.load(args.settings)
    except config.SettingsError as exc:
        print("ERROR in settings.json:")
        for problem in exc.problems:
            print("  -", problem)
        sys.exit(1)

    engine = Engine(settings)
    if args.source:
        run_file(engine, args.source)
    else:
        run_dashboard(engine, settings, args.settings,
                      settings["open_browser"] and not args.no_browser)


if __name__ == "__main__":
    main()
