"""Run all tests with dummy credentials and blocked outbound sockets."""
import os
import socket
import unittest
from unittest.mock import patch

for key in list(os.environ):
    if key.startswith(("TELEGRAM_", "GOOGLE_", "GROQ_", "GEMINI_")):
        os.environ.pop(key)
os.environ.update(TELEGRAM_API_ID="12345", TELEGRAM_API_HASH="dummy",
                  TELEGRAM_SESSION_STRING="dummy", TELEGRAM_BOT_TOKEN="12345:dummy",
                  TELEGRAM_OWNER_CHAT_ID="123", TELEGRAM_CHANNEL_ID="-100123",
                  TELEGRAM_WEBHOOK_SECRET="qa_dummy_not_a_real_secret")


def deny_network(*args, **kwargs):
    raise AssertionError("Unexpected network access in offline tests")


if __name__ == "__main__":
    with patch.object(socket.socket, "connect", deny_network), patch.object(socket.socket, "connect_ex", deny_network):
        suite = unittest.defaultTestLoader.discover("tests")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
