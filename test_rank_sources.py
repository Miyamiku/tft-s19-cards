import unittest

from fetch_codex import match, parse_row
from fetch_multi_sources import Maps
from make_hot_comp_image import aug_index, merge


class RankSourceTests(unittest.TestCase):
    def test_site_key_and_game_key_are_different_namespaces(self):
        lookup = aug_index()
        self.assertEqual(lookup("Staffsmith")["name"], "杖之工匠")
        self.assertEqual(lookup("KnowledgeDownloadII")["name"], "知识下载 II")
        self.assertIsNone(lookup("StaffsmithUnknown"))
        self.assertEqual(Maps().item_name("TFT_Emblem_CHANGEME"), "装备名称待核实")

    def test_codex_board_excludes_substitute_and_preserves_missing_win_rate(self):
        board = ('<img src="/img/units/da-vayne19.webp" width="40" alt="Vayne">'
                 '<img src="/img/units/da-ashe19.webp" width="16" alt="or Ashe">'
                 '<p class="cry">Carry: Vayne · Items</p>')
        fields = {"Avg Place": "#4.1", "Games": "1,501", "Top 4 %": "54.2%"}
        row = parse_row("S", board, fields)
        self.assertEqual(row["units"], ["da-vayne19"])
        self.assertIsNone(row["win_pct"])
        self.assertIs(row, match(["DA_Vayne19"], [row], "DA_Vayne19"))
        self.assertIsNone(match(["DA_Vayne19"], [row], "DA_Ashe19"))
        self.assertIsNone(match(["DA_Vayne19"], [row, row], "DA_Vayne19"))

    def test_tactics_matching_requires_a_unique_compatible_core(self):
        cn = {"rosterIds": ["A", "B"], "carryId": "A"}
        fo = {"rosterIds": ["a", "b"], "carryIds": {"b"}}
        merge([cn], [fo])
        self.assertIsNone(cn["foreign"])
        fo["carryIds"] = {"a"}
        merge([cn], [fo, dict(fo)])
        self.assertIsNone(cn["foreign"])
        merge([cn], [fo])
        self.assertIs(cn["foreign"], fo)


if __name__ == "__main__":
    unittest.main()
