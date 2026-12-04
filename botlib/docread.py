"""把群里发的文档读成文字：PDF、Word、Excel、PPT、纯文本与代码。

为什么需要它：

  群里最常见的「帮我看下」不是发图，而是甩一个 Excel、一份合同 PDF、
  一个需求 Word。原来的处理只把文件名塞给模型，它只能礼貌地说
  「我看到了一个文件」——这和不接文件没区别。

这里的取舍：

  - 只在本机抽文字，不把原文件上传；抽出来的几段才进 prompt；
  - 依赖全部可选，缺库时返回明确的「读不了」，绝不抛错拖垮整轮回复；
  - 有长度上限和页数上限，200 页的标书不会把上下文挤爆；
  - 抽取结果按文件哈希缓存，同一个文件被反复问只解析一次；
  - 表格按行导出，避免 openpyxl 的单元格对象把内存撑爆。

安全边界：只读调用方给的本地路径和 `state_dir/doc_cache`；文件名只用于
显示，不参与路径拼接。
"""

from __future__ import annotations

import hashlib
import json
import os
import re

MAX_CHARS = 12000
MAX_PAGES = 40
MAX_SHEETS = 6
MAX_ROWS = 200
MAX_COLS = 24

SUPPORTED = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xlsm", ".xls", ".pptx", ".ppt",
    ".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".go",
    ".java", ".c", ".cpp", ".h", ".sh", ".sql", ".yaml", ".yml", ".toml",
    ".ini", ".xml", ".html", ".css",
}

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _clean(text):
    body = str(text or "").replace("\x00", " ")
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


def _clip(text, limit=MAX_CHARS):
    body = _clean(text)
    if len(body) <= limit:
        return body, False
    return body[:limit].rstrip(), True


def _read_pdf(path):
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return "", "缺少 PyMuPDF（pip install pymupdf），PDF 读不了"
    try:
        doc = fitz.open(path)
    except Exception as error:
        return "", "PDF 打不开：" + str(error)[:80]
    try:
        pages = []
        for index, page in enumerate(doc):
            if index >= MAX_PAGES:
                pages.append(f"…（共 {doc.page_count} 页，只读了前 {MAX_PAGES} 页）")
                break
            text = _clean(page.get_text("text"))
            if text:
                pages.append(f"[第 {index + 1} 页]\n{text}")
        return "\n\n".join(pages), ""
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _read_docx(path):
    try:
        from docx import Document
    except ImportError:
        return "", "缺少 python-docx，Word 读不了"
    try:
        document = Document(path)
    except Exception as error:
        return "", "Word 打不开：" + str(error)[:80]
    lines = []
    for paragraph in document.paragraphs:
        text = _clean(paragraph.text)
        if text:
            style = str(getattr(paragraph.style, "name", "") or "")
            if style.lower().startswith("heading"):
                lines.append("# " + text)
            else:
                lines.append(text)
    for table in document.tables[:6]:
        rows = []
        for row in table.rows[:MAX_ROWS]:
            cells = [_clean(cell.text) for cell in row.cells[:MAX_COLS]]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            lines.append("[表格]\n" + "\n".join(rows))
    return "\n".join(lines), ""


def _read_xlsx(path):
    try:
        import openpyxl
    except ImportError:
        return "", "缺少 openpyxl，Excel 读不了"
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as error:
        return "", "Excel 打不开：" + str(error)[:80]
    try:
        blocks = []
        for sheet in book.worksheets[:MAX_SHEETS]:
            rows = []
            for row in sheet.iter_rows(max_row=MAX_ROWS, max_col=MAX_COLS, values_only=True):
                cells = ["" if value is None else str(value).strip() for value in row]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append(f"[工作表 {sheet.title}]\n" + "\n".join(rows))
        return "\n\n".join(blocks), ""
    finally:
        try:
            book.close()
        except Exception:
            pass


def _read_pptx(path):
    try:
        from pptx import Presentation
    except ImportError:
        return "", "缺少 python-pptx，PPT 读不了"
    try:
        deck = Presentation(path)
    except Exception as error:
        return "", "PPT 打不开：" + str(error)[:80]
    slides = []
    for index, slide in enumerate(list(deck.slides)[:MAX_PAGES]):
        texts = []
        for shape in slide.shapes:
            text = _clean(getattr(shape, "text", "") or "")
            if text:
                texts.append(text)
        if texts:
            slides.append(f"[第 {index + 1} 页]\n" + "\n".join(texts))
    return "\n\n".join(slides), ""


def _read_textfile(path):
    size = os.path.getsize(path)
    if size > 4 * 1024 * 1024:
        return "", "文本文件超过 4MB，先别读"
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            with open(path, encoding=encoding) as handle:
                return handle.read(MAX_CHARS * 4), ""
        except UnicodeDecodeError:
            continue
        except OSError as error:
            return "", "读文件失败：" + str(error)[:80]
    return "", "编码认不出来，读不了"


def _legacy_office(path):
    """老格式 .doc/.xls/.ppt 没有纯 Python 解析器。macOS 自带 textutil 能救 Word。"""
    ext = os.path.splitext(path)[1].lower()
    if ext != ".doc":
        return "", f"{ext} 是旧版二进制格式，请另存为 .docx/.xlsx/.pptx 再发"
    try:
        import subprocess
        result = subprocess.run(
            ["textutil", "-convert", "txt", "-stdout", path],
            capture_output=True, timeout=20,
        )
        if result.returncode == 0:
            return result.stdout.decode("utf-8", "replace"), ""
    except Exception:
        pass
    return "", "旧版 .doc 读不了，请另存为 .docx"


def read(path):
    """返回 (text, error)。任何失败都只返回错误字符串，不抛异常。"""
    path = str(path or "")
    if not path or not os.path.isfile(path):
        return "", "文件不存在"
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED:
        return "", (ext or "无扩展名") + " 暂不支持读正文"
    try:
        if ext == ".pdf":
            text, error = _read_pdf(path)
        elif ext == ".docx":
            text, error = _read_docx(path)
        elif ext in (".xlsx", ".xlsm"):
            text, error = _read_xlsx(path)
        elif ext == ".pptx":
            text, error = _read_pptx(path)
        elif ext in (".doc", ".xls", ".ppt"):
            text, error = _legacy_office(path)
        else:
            text, error = _read_textfile(path)
    except Exception as error:  # 解析器各自抛的异常类型很多，统一兜底
        return "", "解析失败：" + str(error)[:100]
    if error:
        return "", error
    text, clipped = _clip(text)
    if not text:
        return "", "文件里没有可读文字（可能是扫描件）"
    if clipped:
        text += "\n…（内容较长，以上是前 12000 字）"
    return text, ""


def digest(path):
    """按内容算哈希，供缓存和档案去重。大文件只读头尾，避免整份读进内存。"""
    try:
        size = os.path.getsize(path)
        hasher = hashlib.sha256()
        hasher.update(str(size).encode("ascii"))
        with open(path, "rb") as handle:
            hasher.update(handle.read(1024 * 1024))
            if size > 2 * 1024 * 1024:
                handle.seek(max(0, size - 1024 * 1024))
                hasher.update(handle.read(1024 * 1024))
        return hasher.hexdigest()[:32]
    except OSError:
        return ""


class DocCache:
    """把抽出来的正文按 hash 落盘，同一份文件只解析一次。"""

    def __init__(self, directory):
        self.directory = str(directory)

    def _path(self, key):
        return os.path.join(self.directory, key + ".json")

    def get(self, key):
        if not key:
            return None
        try:
            with open(self._path(key), encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def put(self, key, *, name="", text="", kind=""):
        if not key:
            return
        os.makedirs(self.directory, mode=0o700, exist_ok=True)
        temp = self._path(key) + ".tmp"
        payload = {
            "key": key,
            "name": str(name or "")[:120],
            "kind": kind or "",
            "text": text or "",
            "ts": __import__("time").time(),
        }
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            os.replace(temp, self._path(key))
        except OSError:
            return

    def list(self, limit=60):
        """按时间倒序列出缓存过的文档。只读目录，不解析正文。"""
        items = []
        try:
            names = os.listdir(self.directory)
        except OSError:
            return items
        for name in names:
            if not name.endswith(".json"):
                continue
            path = os.path.join(self.directory, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict):
                    continue
                items.append({
                    "key": data.get("key") or name[:-5],
                    "name": data.get("name") or "",
                    "kind": data.get("kind") or "",
                    "chars": len(str(data.get("text") or "")),
                    "ts": float(data.get("ts") or 0),
                    "bytes": os.path.getsize(path),
                })
            except (OSError, ValueError):
                continue
        items.sort(key=lambda item: item["ts"], reverse=True)
        return items[: max(1, int(limit or 60))]

    def read(self, key):
        data = self.get(key)
        if not data:
            return None
        return {
            "key": data.get("key") or key,
            "name": data.get("name") or "",
            "text": str(data.get("text") or "")[:MAX_CHARS],
            "ts": float(data.get("ts") or 0),
        }

    def clear(self):
        removed = 0
        try:
            names = os.listdir(self.directory)
        except OSError:
            return 0
        for name in names:
            if not name.endswith(".json"):
                continue
            try:
                os.unlink(os.path.join(self.directory, name))
                removed += 1
            except OSError:
                continue
        return removed


def summarize_for_prompt(name, text, limit=1400):
    """把正文压成一段给模型的摘要位：保留开头、结尾和数字行。"""
    body = _clean(text)
    if len(body) <= limit:
        return body
    head = body[: int(limit * 0.6)]
    tail = body[-int(limit * 0.25):]
    numbers = [
        line for line in body.splitlines()
        if re.search(r"\d{2,}", line) and len(line) < 160
    ][:8]
    parts = [head, "…", tail]
    if numbers:
        parts.insert(2, "[含数字的行]\n" + "\n".join(numbers))
    return "\n".join(parts)[:limit]


def looks_like_scan(text):
    """文字很少、又几乎没有中文/字母，说明是扫描件或纯图 PDF。"""
    body = _clean(text)
    if len(body) < 40:
        return True
    letters = len(_CJK.findall(body)) + len(re.findall(r"[A-Za-z]", body))
    return letters < max(20, len(body) // 20)


def first_page_jpeg(path, max_width=1000):
    """扫描件/纯图 PDF 的第一页转成 JPEG，交给视觉模型看。

    文字层为空时，读 40 页文字没有任何意义；把封面或第一页渲染出来，
    模型至少能答「这是什么文件、抬头是谁、金额多少」。
    """
    if os.path.splitext(str(path))[1].lower() != ".pdf":
        return None, "只有 PDF 支持首页渲染"
    try:
        import fitz
    except ImportError:
        return None, "缺少 PyMuPDF，无法渲染 PDF"
    try:
        doc = fitz.open(path)
    except Exception as error:
        return None, "PDF 打不开：" + str(error)[:80]
    try:
        if doc.page_count < 1:
            return None, "PDF 没有页面"
        page = doc[0]
        zoom = max(1.0, min(3.0, float(max_width) / max(1.0, page.rect.width)))
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("jpeg"), ""
    except Exception as error:
        return None, "渲染失败：" + str(error)[:80]
    finally:
        try:
            doc.close()
        except Exception:
            pass
