import unittest
from unittest.mock import patch
from pathlib import Path

import telegram_commands as cmd
from release_mode import MANUAL_STAGE


class ManualStageTests(unittest.TestCase):
    def test_menu_matches_disabled_workflows(self):
        self.assertTrue(MANUAL_STAGE)
        for name in ("monitor.yml", "pubblica.yml", "scaduti.yml"):
            self.assertIn("if: ${{ false }}".replace("\\$", "$"), Path(".github/workflows", name).read_text())
        with patch.object(cmd, "_menu") as menu, patch.object(cmd, "get_settings") as settings:
            cmd.handle_start(123)
            text = menu.call_args.args[1]
            self.assertIn("MANUALE", text)
            self.assertIn("Pubblicazioni: DISABILITATE", text)
            self.assertIn("Monitor: DISABILITATO", text)
            self.assertNotIn("adm_pub_on", str(menu.call_args))
            self.assertNotIn("adm_mon_on", str(menu.call_args))
            settings.assert_not_called()

    def test_old_automation_buttons_cannot_change_settings(self):
        with patch.object(cmd, "set_states") as writes, patch.object(cmd, "send_message"), patch.object(cmd, "handle_start"), patch.object(cmd, "show_sources"):
            for action in ("adm_pub_on", "adm_pub_off", "adm_mon_on", "adm_mon_off",
                           "adm_source_on", "adm_source_off", "adm_channels_on", "adm_channels_off"):
                cmd.handle_admin_callback(123, action)
            writes.assert_not_called()

    def test_source_menu_has_no_activation_controls(self):
        with patch.object(cmd, "get_settings", return_value={}), patch.object(cmd, "_menu") as menu:
            cmd.show_sources(123)
            self.assertIn("DISABILITATA", menu.call_args.args[1])
            self.assertNotIn("adm_source_on", str(menu.call_args))
            self.assertNotIn("adm_channels_on", str(menu.call_args))
