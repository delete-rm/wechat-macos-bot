"""群内待办分派：@ 优先、排除 bot 自己、无动作不分派。"""

import unittest

from botlib import assign


class AssignTests(unittest.TestCase):
    def test_leading_at(self):
        who, reason = assign.assignee("@小王 明天把报价发我", ["小王"])
        self.assertEqual(who, "小王")
        self.assertEqual(reason, "句首 @")

    def test_explicit_request(self):
        who, reason = assign.assignee("麻烦小李明天交一下材料", ["小李"])
        self.assertEqual(who, "小李")
        self.assertEqual(reason, "明确请求")

    def test_bot_is_excluded(self):
        self.assertEqual(assign.assignee("@小号 明天发我", ["小号"], bot_name="小号"), ("", ""))

    def test_no_action_means_no_assignment(self):
        self.assertEqual(assign.assignee("@小王 哈哈哈哈", ["小王"]), ("", ""))

    def test_no_mention_means_no_assignment(self):
        self.assertEqual(assign.assignee("我明天发你", []), ("", ""))

    def test_names_parsed_from_text_when_missing(self):
        who, _reason = assign.assignee("@阿明 明天把合同发我")
        self.assertEqual(who, "阿明")

    def test_describe_falls_back(self):
        self.assertEqual(assign.describe({"topic": "交材料"}), "交材料")
        self.assertEqual(assign.describe({"topic": "交材料"}, "小李"), "小李：交材料")


if __name__ == "__main__":
    unittest.main()
