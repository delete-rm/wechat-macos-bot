import os
import tempfile
import time
import unittest

from botlib import brain, ontrack


CHAT = "group:track@chatroom"
NOW = time.mktime((2026, 12, 4, 20, 0, 0, 0, 0, -1))


def at(month, day, hour=10):
    return time.mktime((2026, month, day, hour, 0, 0, 0, 0, -1))


class OnTrackTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_track_")
        self.store = brain.Brain(self.dir)

    def _say(self, text, ts, sender="老板", mid=None):
        self.store.index(CHAT, {
            "chat_name": "周末群", "role": "user", "sender": sender,
            "text": text, "ts": ts, "message_id": mid or f"{ts}-{text[:4]}",
        })

    def test_flags_missing_followup(self):
        self._say("那就定 11月28日 发版", at(11, 27))
        items = ontrack.check(self.store, chat_key=CHAT, now=NOW)
        self.assertTrue(items)
        self.assertEqual(items[0]["status"], "未见后续")
        self.assertIn("发版", items[0]["text"])

    def test_detects_followup(self):
        self._say("那就定 11月28日 发版", at(11, 27))
        self._say("发版发了，已经上线", at(11, 28, 15))
        items = ontrack.check(self.store, chat_key=CHAT, now=NOW)
        self.assertEqual(items[0]["status"], "有后续")
        self.assertTrue(items[0]["followup"])

    def test_future_not_yet_due(self):
        self._say("那就定 12月20日 发版", at(12, 4, 9))
        items = ontrack.check(self.store, chat_key=CHAT, now=NOW)
        self.assertEqual(items[0]["status"], "未到")

    def test_other_chat_ignored(self):
        self.store.index("group:other@chatroom", {
            "chat_name": "别的群", "role": "user", "sender": "老板",
            "text": "那就定 11月28日 发版", "ts": at(11, 27), "message_id": "o1",
        })
        self.assertEqual(ontrack.check(self.store, chat_key=CHAT, now=NOW), [])

    def test_decision_without_date_skipped(self):
        self._say("就按 A 方案吧", at(11, 27))
        self.assertEqual(ontrack.check(self.store, chat_key=CHAT, now=NOW), [])

    def test_render_lists_unfinished(self):
        self._say("那就定 11月28日 发版", at(11, 27))
        items = ontrack.check(self.store, chat_key=CHAT, now=NOW)
        text = ontrack.render(items)
        self.assertIn("约定兑现核查", text)
        self.assertIn("没下文", text)

    def test_render_all_followed(self):
        self.assertTrue(True)
        self.assertEqual(ontrack.render([]), "")


if __name__ == "__main__":
    unittest.main()
