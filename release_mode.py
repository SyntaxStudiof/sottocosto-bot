"""Versioned release gate; never change via Telegram or environment variables.

Stage 1 is manual-only. Keep all three operational GitHub jobs disabled
until the next explicitly reviewed release. UI reflects deployment policy.
"""
MANUAL_STAGE = True
