# Testing on Windows with Antigravity

Open this folder in Antigravity and paste the prompt below into the agent.
Steps 4 to 6 need you: walking past the camera, the SMS gateway login, and checking your phone.

```
Test this People Counter project on this Windows laptop. Read README.md first.
1. Run setup.bat (or create .venv and pip install -r requirements-dev.txt). Report any errors.
2. Run: .venv\Scripts\python -m pytest   and report the results.
3. Start the app with: .venv\Scripts\python run.py --no-browser
   Open http://localhost:8000 and check that the dashboard loads.
4. In the dashboard choose "Laptop webcam" and press Start camera. Confirm the video shows
   and the AI chip says "ready". Press "Reset count to 0". Then tell me to walk across the
   camera view and OUT of the picture: twice from right to left (each should add +1 once I have
   left the view) and once from left to right (should subtract 1). Check the count is +1. Also ask me to sit still in front of the camera
   for 1 minute and check that the count does not change.
5. Ask me for the receiver phone number and the SMS gateway address, username and password.
   Enter them in Settings (Alert, and SMS gateway connection), save, and press "Send test SMS".
   Report what the dashboard says, and ask me whether the SMS arrived.
6. With the count positive, set "Alert starts at" to 2 minutes from now and confirm one alert
   SMS is sent at that time. Then set the start time back to 22:00 and confirm that saving
   does NOT send another SMS.
Do not change the program code. If something fails, show me the exact error and suggest a fix.
```
