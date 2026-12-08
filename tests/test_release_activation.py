"""Verify activation sequencing without sending any real requests."""
import os
import unittest
from unittest.mock import MagicMock, patch, call

import release_activate as activate
import release_readiness as readiness
import webhook_app
from webhook_guard import expected_secret


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main",
            "CONFIRM_WEBHOOK_REGISTRATION": "stage1",
            "TELEGRAM_BOT_TOKEN": "123:fixture",
            "TELEGRAM_OWNER_CHAT_ID": "123",
            "TELEGRAM_CHANNEL_ID": "-100123",
            "GOOGLE_SHEET_ID": "fixture-sheet",
        }
        self.secret = expected_secret(self.env)
        self.payload = readiness.handshake_payload(self.secret, self.env)
        self.url = readiness.TARGET_URL + readiness.WEBHOOK_PATH

    def test_proof_matches_only_identical_configuration(self):
        self.assertTrue(readiness.configuration_matches(self.payload, self.secret, "123", self.env))
        self.assertFalse(readiness.configuration_matches(self.payload, self.secret, "124", self.env))
        self.assertFalse(readiness.configuration_matches(self.payload, self.secret, "123", {**self.env, "GOOGLE_SHEET_ID": "other"}))

    def test_handshake_route_is_authenticated_and_side_effect_free(self):
        with patch.dict(os.environ, self.env, clear=True), patch.object(webhook_app, "OWNER_CHAT_ID", "123"), patch.object(webhook_app, "get_state") as get, patch.object(webhook_app, "set_states") as put:
            client = webhook_app.app.test_client()
            self.assertEqual(client.post("/release-ready", json=self.payload).status_code, 403)
            headers = {readiness.SECRET_HEADER: self.secret}
            mismatch = client.post("/release-ready", json={**self.payload, "owner": "bad"}, headers=headers)
            self.assertEqual(mismatch.status_code, 409)
            self.assertEqual(mismatch.json, {"release": readiness.RELEASE_MARKER, "checks": {"owner": False, "sheet": True, "channel": True}})
            response = client.post("/release-ready", json=self.payload, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json, {"release": readiness.RELEASE_MARKER, "checks": {"owner": True, "sheet": True, "channel": True}})
            get.assert_not_called()
            put.assert_not_called()

    def test_equivalent_channel_identifiers(self):
        env = {**self.env, "TELEGRAM_CHANNEL_ID": "@fixture"}
        payload = {**self.payload, "channel_canonical": readiness.proof(self.secret, "channel_canonical", "-100123")}
        with patch.dict(os.environ, env, clear=True), patch.object(webhook_app, "OWNER_CHAT_ID", "123"), patch.object(webhook_app, "canonical_channel", return_value="-100123"):
            response = webhook_app.app.test_client().post("/release-ready", json=payload, headers={readiness.SECRET_HEADER: self.secret})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json["checks"]["channel"])

    def test_wrong_channel_does_not_block_manual_stage(self):
        env = {**self.env, "TELEGRAM_CHANNEL_ID": "@other"}
        payload = {**self.payload, "channel_canonical": readiness.proof(self.secret, "channel_canonical", "-100123")}
        with patch.dict(os.environ, env, clear=True), patch.object(webhook_app, "OWNER_CHAT_ID", "123"), patch.object(webhook_app, "canonical_channel", return_value="-100456"):
            response = webhook_app.app.test_client().post("/release-ready", json=payload, headers={readiness.SECRET_HEADER: self.secret})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json["checks"]["channel"])
            self.assertTrue(response.json["checks"]["owner"])
            self.assertTrue(response.json["checks"]["sheet"])

    def test_branch_gate_prevents_any_requests(self):
        with patch.object(activate, "telegram") as tg:
            with self.assertRaises(ValueError):
                activate.activate({**self.env, "GITHUB_REF": "refs/heads/dev"})
            tg.assert_not_called()

    def test_unready_render_never_registers_webhook(self):
        with patch.object(activate, "canonical_channel", return_value="-100123"), patch.object(activate, "telegram", return_value={"url": self.url}) as tg, patch.object(activate, "readiness", side_effect=RuntimeError("unready")):
            with self.assertRaises(RuntimeError):
                activate.activate(self.env)
            tg.assert_called_once_with("getWebhookInfo", self.env["TELEGRAM_BOT_TOKEN"])

    def test_unauthenticated_endpoint_must_reject(self):
        with patch.object(activate, "canonical_channel", return_value="-100123"), patch.object(activate, "telegram", return_value={"url": self.url}) as tg, patch.object(activate, "readiness"), patch.object(activate.requests, "post", return_value=MagicMock(status_code=200)):
            with self.assertRaises(ValueError):
                activate.activate(self.env)
            self.assertEqual(tg.call_count, 1)

    def test_register_only_after_readiness_and_preserve_pending(self):
        calls = []
        def telegram(method, token, payload=None):
            calls.append(method)
            if method == "setWebhook":
                self.assertEqual(payload["url"], self.url)
                self.assertEqual(payload["secret_token"], self.secret)
                self.assertEqual(payload["max_connections"], 1)
                self.assertIs(payload["drop_pending_updates"], False)
                self.assertEqual(payload["allowed_updates"], ["message"])
                return True
            return {"url": self.url, "max_connections": 1, "allowed_updates": ["message"]}
        def ready(*args):
            calls.append("readiness")
        with patch.object(activate, "canonical_channel", return_value="-100123"), patch.object(activate, "telegram", side_effect=telegram), patch.object(activate, "readiness", side_effect=ready), patch.object(activate.requests, "post", return_value=MagicMock(status_code=403)):
            activate.activate(self.env)
        self.assertEqual(calls, ["getWebhookInfo", "readiness", "setWebhook", "getWebhookInfo"])
