import re
import unittest

import _path  # noqa: F401
from decimal import Decimal
from pathlib import Path

from entry.settings import (
    fish_catalog,
    game_config,
    game_config_decimal,
    is_rare,
    market_policy_values,
    upgrade_paths,
)

# B 의 require_identifier: 비어 있지 않고 공백·출력 불가 문자 없음. 키 인코딩을 피하려고 더 좁게 본다.
_ID = re.compile(r"[a-z0-9_]+")


class GameConfigTest(unittest.TestCase):
    def test_fish_ids_and_weights(self):
        catalog = fish_catalog()
        self.assertGreater(len(catalog), 0)
        for fish_id, spec in catalog.items():
            self.assertRegex(fish_id, _ID)
            self.assertGreaterEqual(spec["weight"], 0)
            self.assertIsInstance(spec["base_price"], int)
            self.assertGreater(spec["base_price"], 0)
        self.assertTrue(any(spec["weight"] > 0 for spec in catalog.values()))

    def test_market_policy_matches_b_constraints(self):
        for fish_id in fish_catalog():
            policy = market_policy_values(fish_id)
            self.assertLessEqual(1, policy["min_price"])
            self.assertLessEqual(policy["min_price"], policy["base_price"])
            self.assertLessEqual(policy["base_price"], policy["max_price"])
            self.assertGreaterEqual(policy["sensitivity"], 0)
            self.assertTrue(0 <= policy["recovery_rate"] <= 1)

    def test_upgrade_steps_chain(self):
        for target, steps in game_config()["upgrades"].items():
            self.assertRegex(target, _ID)
            states = [s["state"] for s in steps]
            self.assertEqual(states, sorted(set(states)))
            for step in steps:
                self.assertNotEqual(step["state"], step["next_state"])
                self.assertGreater(step["cost"], 0)
            self.assertIn(target, game_config()["new_user"]["upgrades"])

    def test_rare(self):
        self.assertTrue(is_rare("golden_carp"))
        self.assertFalse(is_rare("branch"))
        self.assertFalse(is_rare("unknown"))

    def test_spawn_inside_map(self):
        rt = game_config()["realtime"]
        x, y = rt["spawn_px"]
        self.assertTrue(0 <= x <= rt["map_width_px"] and 0 <= y <= rt["map_height_px"])


class PublicPolicyTest(unittest.TestCase):
    def test_upgrade_paths_follow_seed_table(self):
        self.assertEqual(upgrade_paths(), (("rod", (0, 1, 2, 3, 4, 5)),))

    def test_decimal_ratios(self):
        self.assertEqual(game_config_decimal()["market_policy"]["sensitivity_ratio"], Decimal("0.005"))

    def test_cycle_matches_schedule(self):
        template = (Path(__file__).resolve().parents[1] / "template.yaml").read_text(encoding="utf-8")
        found = re.search(r"Schedule: rate\((\d+) (minute|minutes)\)", template)
        self.assertIsNotNone(found, "MarketFunction schedule not found")
        self.assertEqual(int(found[1]) * 60, game_config()["market_cycle_seconds"])


if __name__ == "__main__":
    unittest.main()
