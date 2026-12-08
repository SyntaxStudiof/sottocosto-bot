"""Stage-1 activation. Run only on the deliberately released main commit."""
import os
import time

import requests

from release_readiness import RELEASE_MARKER, TARGET_URL, WEBHOOK_PATH, SECRET_HEADER, handshake_payload, canonical_channel, proof
from security import valid_webhook_secret
from webhook_guard import expected_secret


def telegram(method, token, payload=None):
    if method not in ("getWebhookInfo", "setWebhook"):
        raise ValueError("Unexpected Telegram method")
    response = requests.post(
        f"https://api.telegram.org/bot{token}/{method}",
        json=payload or {}, timeout=15, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("Telegram API rejected request")
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError("Telegram API rejected request")
    return data.get("result")


def readiness(secret, payload, attempts=45):
    for attempt in range(attempts):
        try:
            response = requests.post(TARGET_URL + "/release-ready",
                                     headers={SECRET_HEADER: secret},
                                     json=payload, timeout=20, allow_redirects=False)
            if response.status_code == 200:
                data = response.json()
                checks = data.get("checks", {})
                if (data.get("release") == RELEASE_MARKER and
                    checks.get("owner") is True and checks.get("sheet") is True and
                    type(checks.get("channel")) is bool):
                    print("PASS Render configuration owner and sheet", flush=True)
                    print(("PASS " if checks["channel"] else "WARN ") +
                          "Render channel identity comparison; publication remains disabled", flush=True)
                    return
            if response.status_code == 409:
                data = response.json()
                checks = data.get("checks", {})
                if data.get("release") == RELEASE_MARKER and isinstance(checks, dict) and all(type(checks.get(k)) is bool for k in ("owner", "sheet", "channel")):
                    for label in ("owner", "sheet", "channel"):
                        print(("PASS " if checks[label] else "FAIL ") + "Render configuration " + label, flush=True)
                    raise ValueError("Render configuration does not match")
                # Older stage-1 deployment had no diagnostic. Wait for replacement.
                pass
        except (requests.RequestException, requests.exceptions.JSONDecodeError):
            pass
        if attempt + 1 < attempts:
            time.sleep(10)
    raise RuntimeError("New Render release readiness was not confirmed")


def activate(env):
    if env.get("GITHUB_ACTIONS") != "true" or env.get("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Main-only release")
    if env.get("CONFIRM_WEBHOOK_REGISTRATION") != "stage1":
        raise ValueError("Explicit release gate required")
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    secret = expected_secret(env)
    if not token or not valid_webhook_secret(secret, secret):
        raise ValueError("Missing credentials")
    payload = handshake_payload(secret, env)
    canonical = canonical_channel(token, env.get("TELEGRAM_CHANNEL_ID", ""))
    payload["channel_canonical"] = proof(secret, "channel_canonical", canonical)
    webhook_url = TARGET_URL + WEBHOOK_PATH
    info = telegram("getWebhookInfo", token)
    if not isinstance(info, dict) or info.get("url") != webhook_url:
        raise ValueError("Unexpected current webhook URL")
    # Never mutate Telegram until the new Render version proves it has the
    # same token, private owner and spreadsheet configuration. Channel is advisory in manual stage 1.
    readiness(secret, payload)
    # Verify missing secret fails closed. Empty body cannot mutate any state.
    response = requests.post(webhook_url, json={}, timeout=15, allow_redirects=False)
    if response.status_code != 403:
        raise ValueError("Unauthenticated webhook is not rejected")
    print("PASS New Render version, matching configuration and webhook authentication", flush=True)
    # Preserve pending updates and existing update-type restrictions.
    settings = {"url": webhook_url, "secret_token": secret,
                "max_connections": 1, "drop_pending_updates": False}
    if isinstance(info.get("allowed_updates"), list):
        settings["allowed_updates"] = info["allowed_updates"]
    if telegram("setWebhook", token, settings) is not True:
        raise RuntimeError("Telegram registration not confirmed")
    after = telegram("getWebhookInfo", token)
    if not isinstance(after, dict) or after.get("url") != webhook_url or after.get("max_connections") != 1:
        raise RuntimeError("Webhook registration readback mismatch")
    print("PASS Telegram webhook registered; URL preserved, single connection, no dropped updates", flush=True)
    print("INFO Automated publication and monitoring remain disabled in stage 1", flush=True)


if __name__ == "__main__":
    try:
        activate(os.environ)
    except Exception as exc:
        # Never print request URLs, raw responses, headers or exception details.
        print("FAIL Stage-1 activation not confirmed: " + type(exc).__name__, flush=True)
        raise SystemExit(1) from None
