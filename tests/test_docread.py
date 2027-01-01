import importlib.util
import os
import tempfile
import unittest

from botlib import config
from botlib import docread
from botlib import media

_HAS_DOCX = importlib.util.find_spec("docx") is not None
_HAS_OPENPYXL = importlib.util.find_spec("openpyxl") is not None


class _FakeVision:
    def vision_supported(self, cfg):
        return False


def _make_docx(path, text="合同金额 12800 元"):
    from docx import Document
    document = Document()
    document.add_heading("采购合同", level=1)
    document.add_paragraph(text)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "金额"
    table.cell(1, 0).text = "服务器"
    table.cell(1, 1).text = "12800"
    document.save(path)


def _make_xlsx(path):
    import openpyxl
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "报价"
    sheet.append(["型号", "单价", "数量"])
    sheet.append(["A-100", 399, 12])
    sheet.append(["B-200", 1299, 3])
    book.save(path)
    book.close()


class DocReadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_file(self):
        path = os.path.join(self.dir, "notes.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# 周会\n\n下周三发版。")
        text, error = docread.read(path)
        self.assertEqual(error, "")
        self.assertIn("下周三发版", text)

    def test_missing_file_is_soft_error(self):
        text, error = docread.read("/no/such/file.pdf")
        self.assertEqual(text, "")
        self.assertIn("不存在", error)

    def test_unknown_extension_is_reported(self):
        path = os.path.join(self.dir, "a.bin")
        with open(path, "wb") as handle:
            handle.write(b"\x00\x01")
        text, error = docread.read(path)
        self.assertEqual(text, "")
        self.assertIn("不支持", error)

    @unittest.skipUnless(_HAS_DOCX, "需要可选依赖 python-docx")
    def test_docx_paragraph_and_table(self):
        path = os.path.join(self.dir, "合同.docx")
        _make_docx(path)
        text, error = docread.read(path)
        self.assertEqual(error, "")
        self.assertIn("采购合同", text)
        self.assertIn("12800", text)
        self.assertIn("项目 | 金额", text)

    @unittest.skipUnless(_HAS_OPENPYXL, "需要可选依赖 openpyxl")
    def test_xlsx_rows(self):
        path = os.path.join(self.dir, "报价.xlsx")
        _make_xlsx(path)
        text, error = docread.read(path)
        self.assertEqual(error, "")
        self.assertIn("[工作表 报价]", text)
        self.assertIn("A-100", text)

    def test_digest_is_stable_and_content_sensitive(self):
        one = os.path.join(self.dir, "a.txt")
        two = os.path.join(self.dir, "b.txt")
        with open(one, "w", encoding="utf-8") as handle:
            handle.write("hello")
        with open(two, "w", encoding="utf-8") as handle:
            handle.write("world")
        self.assertEqual(docread.digest(one), docread.digest(one))
        self.assertNotEqual(docread.digest(one), docread.digest(two))

    def test_cache_roundtrip(self):
        cache = docread.DocCache(os.path.join(self.dir, "cache"))
        cache.put("abc", name="a.pdf", text="正文")
        self.assertEqual(cache.get("abc")["text"], "正文")
        self.assertIsNone(cache.get("missing"))

    def test_summary_keeps_numbers(self):
        body = "x" * 2000 + "\n总计 8800 元\n" + "y" * 2000
        summary = docread.summarize_for_prompt("a.pdf", body, limit=600)
        self.assertIn("8800", summary)
        self.assertLessEqual(len(summary), 600)

    def test_scan_detection(self):
        self.assertTrue(docread.looks_like_scan("\n\n   \n"))
        self.assertFalse(docread.looks_like_scan("这是一份正常的中文合同，金额 12800 元。" * 5))

    @unittest.skipUnless(_HAS_DOCX, "需要可选依赖 python-docx")
    def test_collect_injects_document_body(self):
        path = os.path.join(self.dir, "合同.docx")
        _make_docx(path, "甲方应在 2026-01-01 前付款")
        cfg = config.normalize({"state_dir": self.dir})
        msg = {
            "text": "[文件]",
            "group_id": "g",
            "time": 1,
            "media": [{"kind": "file", "path": path, "name": "合同.docx", "size": 1024}],
        }
        parts, notes, _ = media.collect(
            [msg], cfg=cfg, vision=_FakeVision(), book=None, log=None,
        )
        self.assertEqual(parts, [])
        joined = "\n".join(notes)
        self.assertIn("文件正文", joined)
        self.assertIn("2026-01-01", joined)
        self.assertEqual(msg["media"][0].get("doc_text", "").find("2026-01-01") >= 0, True)

    @unittest.skipUnless(_HAS_DOCX, "需要可选依赖 python-docx")
    def test_collect_document_switch_off(self):
        path = os.path.join(self.dir, "合同.docx")
        _make_docx(path)
        cfg = config.normalize({"state_dir": self.dir, "doc_understanding": False})
        msg = {
            "text": "[文件]",
            "group_id": "g",
            "time": 1,
            "media": [{"kind": "file", "path": path, "name": "合同.docx", "size": 1}],
        }
        _, notes, _ = media.collect([msg], cfg=cfg, vision=_FakeVision(), book=None)
        self.assertFalse(any("文件正文" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
