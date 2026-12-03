import os
import tempfile
import time
import unittest

from botlib import ocrcache


class FakeVision:
    def __init__(self, text="ERROR 42", error=None):
        self.text = text
        self.error = error
        self.calls = 0

    def ocr_text(self, path, min_confidence=0.3):
        self.calls += 1
        return self.text, self.error


class OcrCacheTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wxbot_ocr_")
        self.root = os.path.join(self.dir, "cache")
        self.image = os.path.join(self.dir, "a.png")
        with open(self.image, "wb") as handle:
            handle.write(b"fake-png-bytes")

    def test_second_call_hits_cache(self):
        cache = ocrcache.OcrCache(self.root)
        vision = FakeVision("金额 128 元")
        first, error = cache.text(self.image, vision)
        self.assertEqual((first, error), ("金额 128 元", None))
        second, _ = cache.text(self.image, vision)
        self.assertEqual(second, "金额 128 元")
        self.assertEqual(vision.calls, 1)
        self.assertEqual(cache.hits, 1)

    def test_empty_result_is_not_cached(self):
        cache = ocrcache.OcrCache(self.root)
        vision = FakeVision("", "no text")
        cache.text(self.image, vision)
        cache.text(self.image, vision)
        self.assertEqual(vision.calls, 2)

    def test_error_is_not_cached(self):
        cache = ocrcache.OcrCache(self.root)
        vision = FakeVision("有字", "boom")
        cache.text(self.image, vision)
        cache.text(self.image, vision)
        self.assertEqual(vision.calls, 2)

    def test_different_content_misses(self):
        cache = ocrcache.OcrCache(self.root)
        vision = FakeVision("A")
        cache.text(self.image, vision)
        with open(self.image, "wb") as handle:
            handle.write(b"other-bytes")
        cache.text(self.image, vision)
        self.assertEqual(vision.calls, 2)

    def test_ttl_expiry(self):
        cache = ocrcache.OcrCache(self.root, ttl_seconds=10)
        vision = FakeVision("文字")
        now = time.time()
        cache.text(self.image, vision)
        key = ocrcache.digest_file(self.image)
        cache.put(key, "文字", now=now - 100)
        cache.text(self.image, vision)
        self.assertEqual(vision.calls, 2)

    def test_prune_keeps_recent(self):
        cache = ocrcache.OcrCache(self.root, max_files=1, ttl_seconds=86400)
        key_a = ocrcache.digest_file(self.image)
        cache.put(key_a, "A")
        with open(self.image, "wb") as handle:
            handle.write(b"second")
        key_b = ocrcache.digest_file(self.image)
        cache.put(key_b, "B")
        time.sleep(0.01)
        cache.prune()
        files = []
        for folder, _dirs, names in os.walk(self.root):
            for name in names:
                if name.endswith(".json"):
                    files.append(name)
        self.assertEqual(len(files), 1)

    def test_broken_cache_file_misses(self):
        cache = ocrcache.OcrCache(self.root)
        key = ocrcache.digest_file(self.image)
        cache.put(key, "好文字")
        path = cache._path(key)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("坏")
        self.assertEqual(cache.get(key), "")


if __name__ == "__main__":
    unittest.main()
