import os
import tempfile
import time
import unittest

from botlib import pollbook


BASE = time.time()


class ParseCreateTests(unittest.TestCase):
    def test_slash_options(self):
        got = pollbook.parse_create("发起投票 周五爬山 / 周六唱歌 / 周日休息")
        self.assertEqual(got["question"], "选哪个？")
        self.assertEqual([o["label"] for o in got["options"]], ["1", "2", "3"])
        self.assertEqual(got["options"][1]["text"], "周六唱歌")

    def test_question_prefix(self):
        got = pollbook.parse_create("发起投票 这周六去不去？ / 去 / 不去")
        self.assertEqual(got["question"], "这周六去不去")
        self.assertEqual([o["text"] for o in got["options"]], ["去", "不去"])

    def test_haishi(self):
        got = pollbook.parse_create("发起投票 A 方案还是 B 方案 还是 都行")
        self.assertEqual([o["text"] for o in got["options"]], ["A 方案", "B 方案", "都行"])

    def test_not_a_poll(self):
        for text in ("随便聊聊", "发起投票 只有一个选项", "今天吃什么"):
            self.assertIsNone(pollbook.parse_create(text), text)

    def test_too_many_options_capped(self):
        got = pollbook.parse_create("发起投票 " + " / ".join(f"选项{i}" for i in range(20)))
        self.assertEqual(len(got["options"]), pollbook.MAX_OPTIONS)


class PollBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "poll.json")
        self.book = pollbook.PollBook(self.path)
        self.key = "group:1@chatroom"
        self.poll = self.book.start(
            self.key,
            "周六去哪",
            [{"label": "1", "text": "爬山"}, {"label": "2", "text": "唱歌"}],
            creator="小明",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_vote_by_label(self):
        poll, changed = self.book.vote(self.key, "小王", "1")
        self.assertTrue(changed)
        self.assertEqual(poll["votes"]["小王"], "1")

    def test_vote_by_text(self):
        self.book.vote(self.key, "小李", "唱歌")
        self.assertEqual(self.book.active(self.key)["votes"]["小李"], "2")

    def test_change_vote_overwrites(self):
        self.book.vote(self.key, "小王", "1")
        self.book.vote(self.key, "小王", "2")
        self.assertEqual(self.book.active(self.key)["votes"]["小王"], "2")

    def test_duplicate_vote_is_noop(self):
        self.book.vote(self.key, "小王", "1")
        _poll, changed = self.book.vote(self.key, "小王", "1")
        self.assertFalse(changed)

    def test_invalid_vote_ignored(self):
        _poll, changed = self.book.vote(self.key, "小王", "随便说点别的不会算票的话")
        self.assertFalse(changed)
        self.assertEqual(self.book.active(self.key)["votes"], {})

    def test_close_blocks_further_votes(self):
        self.book.close(self.key)
        self.assertIsNone(self.book.active(self.key))
        _poll, changed = self.book.vote(self.key, "小王", "1")
        self.assertFalse(changed)

    def test_persist_across_reload(self):
        self.book.vote(self.key, "小王", "1")
        again = pollbook.PollBook(self.path)
        self.assertEqual(again.active(self.key)["votes"]["小王"], "1")

    def test_expired_poll_pruned(self):
        poll = self.book.active(self.key)
        poll["created"] = time.time() - pollbook.MAX_AGE - 10
        self.book._save()
        self.assertIsNone(self.book.active(self.key))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = pollbook.PollBook(os.path.join(self.tmp.name, "p.json"))
        self.key = "group:1@chatroom"
        self.poll = self.book.start(
            self.key, "周六去哪",
            [{"label": "1", "text": "爬山"}, {"label": "2", "text": "唱歌"}],
            creator="小明",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_prompt_lists_options(self):
        text = pollbook.render_prompt(self.poll)
        self.assertIn("1. 爬山", text)
        self.assertIn("回复编号", text)

    def test_result_counts_and_winner(self):
        for who in ("甲", "乙", "丙"):
            self.book.vote(self.key, who, "2")
        text = pollbook.render_result(self.book.active(self.key))
        self.assertIn("共 3 人投票", text)
        self.assertIn("领先：唱歌", text)

    def test_tie(self):
        self.book.vote(self.key, "甲", "1")
        self.book.vote(self.key, "乙", "2")
        text = pollbook.render_result(self.book.active(self.key))
        self.assertIn("平票", text)

    def test_empty_result(self):
        self.assertEqual(pollbook.render_result(None), "这个群还没有进行中的投票。")


if __name__ == "__main__":
    unittest.main()
