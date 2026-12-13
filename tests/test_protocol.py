import json
import unittest

import _path  # noqa: F401
from realtime.protocol import (
    ProtocolError,
    clean_name,
    parse,
    player_view,
    public_id,
    validate_join,
    validate_move,
    validate_state,
)

CFG = {
    "rooms": ["harbor-1"],
    "map_width_px": 1600,
    "map_height_px": 1024,
    "states": ["idle", "waiting", "bite"],
    "max_name_length": 16,
    "looks": 8,
}


class ProtocolTest(unittest.TestCase):
    def code(self, fn, *args):
        with self.assertRaises(ProtocolError) as caught:
            fn(*args)
        return caught.exception.code

    def test_parse(self):
        self.assertEqual(parse('{"type":"ping"}'), {"type": "ping"})
        for body in [None, "", "[]", '{"x":1}', '{"type":3}', "{", "x" * 3000]:
            self.assertEqual(self.code(parse, body), "invalid_message", body)

    def test_join(self):
        self.assertEqual(
            validate_join({"type": "join", "room": "harbor-1", "name": "  해순  ", "look": 3}, CFG, "fb"),
            ("harbor-1", "해순", 3),
        )
        self.assertEqual(self.code(validate_join, {"room": "other"}, CFG, "fb"), "invalid_room")

    def test_join_cleans_name_and_look(self):
        room, name, look = validate_join({"room": "harbor-1", "name": "a\nb" * 20, "look": 99}, CFG, "fb")
        self.assertEqual(len(name), 16)
        self.assertNotIn("\n", name)
        self.assertEqual(look, 0)
        self.assertEqual(validate_join({"room": "harbor-1", "name": "   "}, CFG, "fb")[1], "fb")
        self.assertEqual(validate_join({"room": "harbor-1", "look": True}, CFG, "fb")[2], 0)

    def test_move(self):
        self.assertEqual(
            validate_move({"x": 600, "y": 402.04, "dir": 3, "moving": True}, CFG), (600.0, 402.0, 3, True)
        )
        bad = [
            {"x": -1, "y": 0, "dir": 0, "moving": False},
            {"x": 0, "y": 2000, "dir": 0, "moving": False},
            {"x": float("nan"), "y": 0, "dir": 0, "moving": False},
            {"x": "1", "y": 0, "dir": 0, "moving": False},
            {"x": 0, "y": 0, "dir": 4, "moving": False},
            {"x": 0, "y": 0, "dir": True, "moving": False},
            {"x": 0, "y": 0, "dir": 0, "moving": 1},
            {"x": True, "y": 0, "dir": 0, "moving": False},
        ]
        for message in bad:
            self.assertEqual(self.code(validate_move, message, CFG), "invalid_move", message)

    def test_state(self):
        self.assertEqual(validate_state({"state": "bite"}, CFG), "bite")
        self.assertEqual(self.code(validate_state, {"state": "teleport"}, CFG), "invalid_state")

    def test_public_id_is_stable_and_opaque(self):
        self.assertEqual(public_id("abc="), public_id("abc="))
        self.assertNotEqual(public_id("abc="), public_id("abd="))
        self.assertEqual(len(public_id("abc=")), 12)
        self.assertNotIn("abc", public_id("abc="))

    def test_player_view_is_json(self):
        from decimal import Decimal

        item = {"publicId": "p", "name": "n", "look": Decimal(2), "x": Decimal("1.5"), "y": Decimal(3), "dir": Decimal(1), "state": "idle", "userId": "secret"}
        view = player_view(item)
        self.assertNotIn("userId", view)
        self.assertEqual(json.loads(json.dumps(view))["x"], 1.5)

    def test_clean_name(self):
        self.assertEqual(clean_name(None, "fb", 16), "fb")


if __name__ == "__main__":
    unittest.main()
