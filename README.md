# People Counter with SMS Alert (Windows)

Keeps **one number, the count**, from a camera watching people walk across a line.
A person is counted **only when they leave the camera view**:

- came in on the **right** of the line, left the view on the **left** → count **+1**
- came in on the **left** of the line, left the view on the **right** → count **−1**
- left on the same side they came from → no change
- Example: +1, +1, −1 → count is **+1**

While someone is still in view nothing changes, so a person sitting or standing still in
front of the camera can never change the count.

After the alert start time you choose, if the count is **positive** (more people went in than
came out), it sends an SMS.

- **Nothing about people is stored.** Only that one number is kept, in memory.
  There are no photos, no recordings, no faces and no history of who went where.
  No database is needed. The count starts at 0 each time the program starts.
- You can swap the directions (walking right = +1) in the dashboard.
- Works with the laptop webcam or a phone camera (IP Webcam / DroidCam).
- SMS are sent through an Android phone running an SMS gateway app.
- Everything is controlled from a dashboard in your browser, including the alert time
  and the receiver phone number.

## How it is built

| Part | What it does |
|---|---|
| `run.py` | Starts everything. |
| `app/engine.py` | Backend: camera → YOLO person detection → ByteTrack tracking → line counting, plus the alert timer. |
| `app/server.py` | Backend: local web server for the dashboard (Flask + Waitress). |
| `app/static/home/` | Frontend: the main page (the camera story). Clicking the camera opens the dashboard. |
| `app/static/` | Frontend: the dashboard page (HTML/CSS/JavaScript). |
| `app/counter.py` | The count: +1 / −1 per crossing, with protection against false counts. |
| `app/alerts.py`, `app/sms.py`, `app/config.py` | Alert rule, SMS sending, settings. |
| `settings.json` | Your settings. Created automatically on the first run. |
| `settings.example.json` | Example with placeholder values (safe to publish). |
| `setup.bat`, `start.bat` | One-click setup and start on Windows. |
| `tests/` | Tests that need no camera or phone. |
| `TESTING_ON_WINDOWS.md` | A ready prompt for testing on Windows with Antigravity. |

**Login:** none needed by default. The dashboard only opens on this laptop
(`127.0.0.1`). To set a password, use Settings → Dashboard access.

## 1. Install on Windows (once)

1. Install **Python 3.10 – 3.13** from https://www.python.org/downloads/.
   During install, tick **"Add python.exe to PATH"**.
2. Get this folder onto the laptop (git clone, or download and unzip).
3. Double-click **`setup.bat`**. It creates a private Python environment in `.venv` and
   installs the packages (about 1 GB, a few minutes, only the first time).

Or from a terminal in the folder (PowerShell, or the terminal in Antigravity or VS Code):

```bat
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Run

Double-click **`start.bat`**. The main page opens in your browser at
**http://localhost:8000**; click the camera at the end to reach the dashboard. Keep the black window open. To stop, close it or press Ctrl+C.

From a terminal: `.venv\Scripts\python.exe run.py`

**In Antigravity or VS Code:** open the folder, choose the `.venv` Python interpreter when
asked, then use **Run → Start Debugging → "Run People Counter"**, or type `.\start.bat`
in the terminal. In PowerShell the `.\` is required: plain `start.bat` gives
"The term 'start.bat' is not recognized".

The first camera start downloads the AI model file `yolo11n.pt` (6 MB). After that it starts quickly.

## 3. Pages

| Address | Page |
|---|---|
| http://localhost:8000/ | **Main page.** Scroll to the end, then **click the camera**: a running-hamster loading screen shows for 2 seconds, then the counter opens. |
| http://localhost:8000/dashboard | **People Counter dashboard.** "← Home" goes back to the main page. |

The main page uses two photos in `app/static/home/`: **`lake.webp`** and **`lake-blur.webp`**
(the blurred copy). To use different photos, replace those two files and keep the names.
The page's animation library (GSAP) is included in the project, so it works without internet.
Only the handwriting fonts come from Google Fonts; without internet, standard fonts are used.

## 3b. Using the dashboard

On the first visit a small **privacy note** (with a cookie) says what is kept: only the count.
**Accept** closes it for good on that browser; **More Options** jumps to the dashboard password.

1. Choose **Laptop webcam** or **Phone camera**. For a phone camera, type the address shown
   in the phone app, for example `http://192.168.1.20:8080/video` (IP Webcam) or
   `http://192.168.1.20:4747/video` (DroidCam). Press **Start camera**.
2. Check the yellow line in the video. People must walk across it. Move it with
   **Counting line position**. The labels `<- +1` / `-1 ->` on the video show the direction.
   **Do not put the line where someone sits or stands still** (for example yourself in front
   of the laptop). Point the camera at the doorway or walkway.
3. In **Settings → Alert**, enter the **receiver phone number** (it starts empty), and check the
   **start time** and **end time**,
   then press **Save settings**. Changes apply immediately and are saved to `settings.json`.
4. Open **SMS gateway connection**, enter your gateway phone's details, and press
   **Send test SMS** to check that it works.

The camera choice is remembered. Next time it starts automatically.

## 4. When is an SMS sent?

During the alert period (default **22:00 → 06:00**), checked every second:

| Situation | SMS |
|---|---|
| Before the start time | Nothing. Only counting. |
| At the start time the count is already positive (someone went in earlier) | SMS at the start time |
| During the period the count becomes positive | SMS straight away |
| The count rises further (e.g. from +1 to +2) | Another SMS (choose "only one SMS per period" to turn this off) |
| The count goes down, is 0 or is negative | No SMS |
| You save settings during the alert period | No extra SMS |
| SMS fails (phone offline, wrong password) | Error shown in the dashboard and the black window, counting continues, retried after 60 s |

The alerts also work while the camera is stopped: they use the last count.

Example SMS:
`People counter ALERT 22:00 19-12-2026: count is +2. 2 more person(s) went in than came out.`

### Why someone sitting still is never counted

The count only changes when a person **leaves the view**. For each person currently in view the
program remembers just two things: the side of the line they were first seen on, and the side
they are on now. When they disappear from the picture for about 1.5 seconds, it compares the two
and changes the count (or not), then forgets them. The dashboard shows how many people are in
view and waiting to be counted.

Extra protection: a small dead zone around the line ("Ignore small movements near the line"),
and a person must be seen on a side for 3 frames in a row before it counts as theirs.

## 5. Set up the SMS gateway phone

1. On an Android phone with a SIM card, install **SMS Gateway for Android** (https://sms-gate.app).
2. In the app, turn on **Local Server** and tap **Online**. It shows an address such as
   `http://192.168.1.30:8080`, a username and a password.
3. Enter these in the dashboard: **Settings → SMS gateway connection**. Save, then press **Send test SMS**.
4. Keep the phone on the **same Wi-Fi** as the laptop, with the app running. Turn off battery
   optimisation for the app so Android does not stop it.

If the same phone is also the camera, IP Webcam and the gateway both use port 8080 by default.
Change the port in one of the apps.

## 6. Settings reference (`settings.json`)

Most settings can be changed in the dashboard. You can also edit `settings.json` in Notepad
(restart the program afterwards). If a value is wrong, the program tells you which one.

| Setting | Meaning |
|---|---|
| `camera_source_default` | `"webcam"`, `"phone"`, or `""` (choose in the dashboard). If set, the camera starts automatically. |
| `webcam_index` | Webcam number, usually `0`. Try `1` for a USB camera. |
| `phone_stream_url` | Phone camera address |
| `max_failed_reads` | Frames in a row with no picture before the camera counts as disconnected |
| `model`, `confidence`, `tracker` | AI model (`yolo11n.pt` is fast, `yolo11s.pt` is more accurate), detection threshold 0.05–0.95, tracker |
| `line_position` | Where the vertical counting line is, from 0.05 (left) to 0.95 (right) |
| `counting_line` | Advanced: a slanted line `[x1, y1, x2, y2]` (fractions 0–1). `null` = use `line_position`. |
| `in_direction` | `"left"`: walking left = +1, walking right = −1. `"right"`: the opposite. |
| `track_point` | `"bottom"` (feet, best for angled cameras) or `"center"` |
| `line_margin` | Dead zone on each side of the line, as a share of the picture width (0–0.3, default 0.06) |
| `alert_enabled` | `true` / `false` |
| `alert_start_time`, `alert_end_time` | 24-hour `"HH:MM"`. The end time may be after midnight. `""` = until midnight. |
| `alert_repeat` | `"on_increase"`: SMS again if the count rises. `"once"`: one SMS per period. |
| `retry_after_failure_seconds` | Wait before retrying a failed SMS |
| `receiver_phone_number` | With country code, e.g. `"+91XXXXXXXXXX"`. Separate several numbers with commas. |
| `sms_gateway_url`, `sms_gateway_endpoint` | Gateway address and path (`/message`) |
| `sms_gateway_username`, `sms_gateway_password` | Gateway login |
| `sms_gateway_api_key` | Use instead of username/password if your gateway uses a token |
| `sms_message_format` | `"text_message"` (current SMS Gateway for Android) or `"legacy"` (older versions) |
| `sms_timeout_seconds` | How long to wait for the gateway |
| `dashboard_host`, `dashboard_port` | `127.0.0.1` = this laptop only. Use `0.0.0.0` to open from other devices (then set a password). |
| `dashboard_password` | Optional dashboard password |
| `open_browser` | Open the dashboard automatically at start |

`settings.json` holds your SMS password, so it is listed in `.gitignore` and is never published.

## 7. Troubleshooting

- **Webcam does not open:** close Zoom, Teams or the Camera app. Check Windows Settings →
  Privacy & security → Camera → allow desktop apps.
- **Phone camera does not open:** open the same address in the browser. If the video does not
  show there, check the phone app and the Wi-Fi.
- **+1 and −1 are reversed:** change "Direction that adds +1".
- **The count changes when nobody walks across:** move the line away from where people sit or
  stand, or raise "Ignore small movements near the line".
- **"Port 8000 in use":** change `dashboard_port` in `settings.json`.
- **Windows Firewall prompt:** "Private networks" is enough.

## Tests

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```
