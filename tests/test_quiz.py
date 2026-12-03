import os
import tempfile
import unittest

from botlib import quiz


ROWS = [
    ("报名", "找群主拿报名表"),
    ("发版", "每周五下午四点"),
    ("广告", "禁止发广告"),
    ("请假", "提前一天在群里说"),
]


class BuildTests(unittest.TestCase):
    def test_build_has_one_right_each(self):
        questions = quiz.build(ROWS, seed=7)
        self.assertEqual(len(questions), 4)
        for item in questions:
            self.assertEqual(sum(1 for c in item["choices"] if c["right"]), 1)

    def test_keys_are_abc(self):
        for item in quiz.build(ROWS, seed=3):
            self.assertEqual([c["key"] for c in item["choices"]], ["A", "B", "C"])

    def test_too_few_rows(self):
        self.assertEqual(quiz.build([("只有一条", "内容")]), [])

    def test_limit(self):
        self.assertEqual(len(quiz.build(ROWS, limit=2, seed=1)), 2)


class ParseTests(unittest.TestCase):
    def test_create(self):
        self.assertTrue(quiz.parse_create("群规考试"))
        self.assertTrue(quiz.parse_create("来个群规小测"))
        self.assertFalse(quiz.parse_create("考试好难"))

    def test_answer(self):
        self.assertEqual(quiz.parse_answer("1A"), (1, "A"))
        self.assertEqual(quiz.parse_answer("2.b"), (2, "B"))
        self.assertIsNone(quiz.parse_answer("今天考试"))


class GradeTests(unittest.TestCase):
    def setUp(self):
        self.questions = quiz.build(ROWS, seed=5)
        self.correct = {
            item["no"]: next(c["key"] for c in item["choices"] if c["right"])
            for item in self.questions
        }

    def test_all_right(self):
        right, total, wrong = quiz.grade(self.questions, self.correct)
        self.assertEqual((right, total, wrong), (len(self.questions), len(self.questions), []))
        self.assertIn("全对", quiz.render_result(right, total, wrong))

    def test_partial(self):
        answers = dict(self.correct)
        first = self.questions[0]["no"]
        answers[first] = "D"
        right, total, wrong = quiz.grade(self.questions, answers)
        self.assertEqual(right, total - 1)
        self.assertEqual(wrong[0]["no"], first)
        self.assertIn("错题", quiz.render_result(right, total, wrong))


class BookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "quiz.json")
        self.book = quiz.QuizBook(self.path)
        self.key = "group:q@chatroom"
        self.questions = quiz.build(ROWS, seed=11)

    def tearDown(self):
        self.tmp.cleanup()

    def test_answer_overwrite(self):
        self.book.start(self.key, self.questions)
        self.book.answer(self.key, "wxid_a", 1, "A")
        self.book.answer(self.key, "wxid_a", 1, "B")
        quiz_now = self.book.active(self.key)
        self.assertEqual(quiz_now["answers"]["wxid_a"]["1"], "B")

    def test_finish_clears(self):
        self.book.start(self.key, self.questions)
        self.book.finish(self.key)
        self.assertIsNone(self.book.active(self.key))

    def test_persist(self):
        self.book.start(self.key, self.questions)
        self.book.answer(self.key, "wxid_a", 1, "A")
        again = quiz.QuizBook(self.path)
        self.assertEqual(again.active(self.key)["answers"]["wxid_a"]["1"], "A")


if __name__ == "__main__":
    unittest.main()
