"""Send an SMS through an Android SMS gateway app's HTTP API
(default format: "SMS Gateway for Android", local server mode)."""

from __future__ import annotations

import requests

from .config import phone_numbers


def send_sms(settings, text, http_post=requests.post):
    """Send `text` to receiver_phone_number. Returns (ok, info). Never raises."""
    url = settings["sms_gateway_url"].rstrip("/") + settings["sms_gateway_endpoint"]
    if "PHONE_IP" in url:
        return False, ("The SMS gateway address still has the placeholder PHONE_IP. "
                       "Enter your phone's address in Settings > SMS gateway.")
    numbers = phone_numbers(settings["receiver_phone_number"])
    if not numbers:
        return False, "No receiver phone number is set. Enter it in Settings > Alert and save."

    if settings["sms_message_format"] == "legacy":
        payload = {"message": text, "phoneNumbers": numbers}
    else:
        payload = {"textMessage": {"text": text}, "phoneNumbers": numbers}

    headers = {"Content-Type": "application/json"}
    auth = None
    if settings["sms_gateway_api_key"]:
        headers["Authorization"] = f"Bearer {settings['sms_gateway_api_key']}"
    elif settings["sms_gateway_username"]:
        auth = (settings["sms_gateway_username"], settings["sms_gateway_password"])

    try:
        resp = http_post(url, json=payload, headers=headers, auth=auth,
                         timeout=settings["sms_timeout_seconds"])
    except requests.exceptions.ConnectionError:
        return False, (f"Could not connect to the SMS gateway at {url}. Is the phone on the "
                       "same Wi-Fi and the gateway app running?")
    except requests.exceptions.Timeout:
        return False, f"The SMS gateway did not answer within {settings['sms_timeout_seconds']:g} s."
    except requests.exceptions.RequestException as exc:
        return False, f"Request to the SMS gateway failed: {exc}"

    if resp.status_code in (401, 403):
        return False, (f"The SMS gateway refused the login (HTTP {resp.status_code}). "
                       "Check the gateway username/password or API key.")
    if not 200 <= resp.status_code < 300:
        return False, f"The SMS gateway answered HTTP {resp.status_code}: {resp.text[:150]}"
    return True, f"Sent to {', '.join(numbers)}"
