import unittest
from unittest.mock import MagicMock, patch

import sheet_client as sc


class SheetsTests(unittest.TestCase):
    def setUp(self):
        sc._ROWS_CACHE = None
        sc._HEADER_CACHE = None
        sc._CONFIG_CACHE = None
        self.ws = MagicMock()
        self.ws.get_all_values.return_value = [["titolo", "stato", "pubblicato_il"], ["Test", "APPROVATO", ""]]
        self.cfg = MagicMock()
        self.cfg.get_all_values.return_value = [["chiave", "valore"], ["a", "1"], ["b", "2"]]
        self.addCleanup(patch.stopall)
        patch.object(sc, "_get_worksheet", return_value=self.ws).start()
        patch.object(sc, "_get_config_worksheet", return_value=self.cfg).start()

    def test_cache_returns_worksheet_and_copies(self):
        rows, _ = sc.get_all_rows()
        rows[0]["stato"] = "modified"
        again, ws = sc.get_all_rows()
        self.assertIs(ws, self.ws)
        self.assertEqual(again[0]["stato"], "APPROVATO")
        self.ws.get_all_values.assert_called_once()

    def test_batch_status_and_timestamp(self):
        sc.get_all_rows()
        sc.mark_row(self.ws, 2, "PUBBLICATO", {"pubblicato_il": "now"})
        self.ws.batch_update.assert_called_once_with(
            [{"range": "B2", "values": [["PUBBLICATO"]]}, {"range": "C2", "values": [["now"]]}],
            value_input_option="RAW")
        self.assertIsNone(sc._ROWS_CACHE)

    def test_config_snapshot_and_batch(self):
        self.assertEqual(sc.get_state("a"), "1")
        self.assertEqual(sc.get_state("b"), "2")
        sc.set_states({"a": 3, "b": None})
        self.assertEqual(sc.get_state("a"), "3")
        self.assertEqual(sc.get_state("b", "default"), "default")
        self.cfg.get_all_values.assert_called_once()
        self.cfg.batch_update.assert_called_once()

    def test_new_config_rows_single_append(self):
        self.cfg.append_rows.return_value = {"updates": {"updatedRange": "Config!A4:B5"}}
        sc.set_states({"c": "3", "d": "4"})
        self.cfg.append_rows.assert_called_once()
        self.assertEqual(sc.get_state("c"), "3")
        self.assertEqual(sc.get_state("d"), "4")
        self.cfg.get_all_values.assert_called_once()

    def test_delete_preserves_row_numbers(self):
        sc.delete_states(["a", "b", "missing"])
        self.cfg.batch_update.assert_called_once()
        self.cfg.delete_rows.assert_not_called()
        self.cfg.append_rows.assert_not_called()
        self.assertEqual(sc.get_state("a", "default"), "default")


if __name__ == "__main__":
    unittest.main()
