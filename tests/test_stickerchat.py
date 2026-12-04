import unittest

from botlib import stickerchat


class OnlyStickersTests(unittest.TestCase):
    def test_pure_sticker(self):
        messages = [{
            "text": "[表情包]",
            "stickers": [{"key": "md5:" + "a" * 32, "name": "猫"}],
        }]
        self.assertEqual(len(stickerchat.only_stickers(messages)), 1)

    def test_sticker_plus_text_is_not_pure(self):
        messages = [{
            "text": "笑死 [表情包]",
            "stickers": [{"key": "md5:" + "a" * 32}],
        }]
        self.assertEqual(stickerchat.only_stickers(messages), [])

    def test_text_without_sticker(self):
        self.assertEqual(stickerchat.only_stickers([{"text": "在吗"}]), [])


class Md5Tests(unittest.TestCase):
    def test_parse_prefixed_md5(self):
        self.assertEqual(stickerchat.md5_of("md5:" + "b" * 32), "b" * 32)

    def test_reject_non_md5(self):
        self.assertEqual(stickerchat.md5_of("sha1:abcdef"), "")
        self.assertEqual(stickerchat.md5_of("md5:" + "z" * 32), "")


class PickTests(unittest.TestCase):
    def test_pick_known_sticker(self):
        state = stickerchat.ReplyState(cooldown_seconds=0)
        md5 = stickerchat.md5_of("md5:" + "c" * 32)
        out = stickerchat.pick(
            [{"key": "md5:" + "c" * 32}],
            lambda key: {"description": "猫"},
            state,
            "group:g",
        )
        self.assertEqual(out, md5)

    def test_skip_unknown_sticker(self):
        state = stickerchat.ReplyState(cooldown_seconds=0)
        out = stickerchat.pick(
            [{"key": "md5:" + "d" * 32}],
            lambda key: None,
            state,
            "group:g",
        )
        self.assertEqual(out, "")

    def test_avoid_repeating_same_sticker(self):
        state = stickerchat.ReplyState(cooldown_seconds=0)
        state.mark("group:g", "e" * 32)
        out = stickerchat.pick(
            [{"key": "md5:" + "e" * 32}],
            lambda key: {"description": "x"},
            state,
            "group:g",
        )
        self.assertEqual(out, "")


class CooldownTests(unittest.TestCase):
    def test_cooldown_blocks_then_expires(self):
        clock = {"now": 1000.0}
        state = stickerchat.ReplyState(cooldown_seconds=600, clock=lambda: clock["now"])
        self.assertTrue(state.allow("group:g"))
        state.mark("group:g", "f" * 32)
        self.assertFalse(state.allow("group:g"))
        clock["now"] += 601
        self.assertTrue(state.allow("group:g"))

    def test_cooldown_is_per_chat(self):
        clock = {"now": 1.0}
        state = stickerchat.ReplyState(cooldown_seconds=600, clock=lambda: clock["now"])
        state.mark("group:a", "0" * 32)
        clock["now"] = 2.0
        self.assertTrue(state.allow("group:b"))
        self.assertFalse(state.allow("group:a"))


if __name__ == "__main__":
    unittest.main()
