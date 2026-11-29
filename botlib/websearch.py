"""联网查词：让 bot 跟得上黑话、热梗和刚发生的事。

为什么需要：模型的知识有截止时间，而中文网络热词更新极快。
实测同一个模型，小卡拉米能答对（训练数据里有），但更新的梗会一本正经地编。
聊天场景里答错梗比不答更尴尬——对方一眼就知道是机器。

为什么不走 function calling：
  网关（magpie）确实支持 tools，GLM-5.4 也能正确返回 tool_calls。
  但那样每轮多一次往返，而且把要不要搜的决定权交给模型，
  它经常在没必要的时候搜、该搜的时候不搜。这里改成本地判定 + 直接注入：
  只有出现「这是什么梗/什么意思」这类信号才搜一次，把结果当参考资料塞进 prompt。

搜索源两路，都不需要密钥：
  1. 夸克（quark.sm.cn）——中文结果最长最准，带百科/知乎/新闻的整段摘要。
     实测「班味」能直接给出《咬文嚼字》2024 十大流行语这类具体出处。
  2. DuckDuckGo lite——备用。它对高频请求会返回一个反爬挑战页（HTTP 202，
     ~15KB，里面一个 result-link 都没有）。这时必须切到夸克，否则等于没搜。
"""

from __future__ import annotations

import html
import gzip
import re
import threading
import time
import urllib.parse
import urllib.request

# 夸克放在前面：中文梗的摘要比 DDG 详细得多，而且不会隔三差五弹挑战页。
QUARK_URL = "https://quark.sm.cn/s?q="
DDG_URL = "https://lite.duckduckgo.com/lite/?q="
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# 结果只留这么点：热梗解释靠前两三条摘要，多抓只是浪费 token。
MAX_RESULTS = 3
MAX_SNIPPET = 260

# 明确在问某个词的意思。命中就直接搜，不用再猜。
_ASK_PATTERNS = (
    "什么梗", "啥梗", "啥意思", "什么意思", "什么来头", "怎么回事",
    "啥玩意儿", "什么鬼", "哪来的梗", "出处",
)

# 带这些词说明在问刚发生的事，模型的知识大概率覆盖不到。
# 必须同时是疑问句才算：「今天好累」只是随口一说，搜它纯属浪费。
_FRESH_HINTS = ("最近", "今天", "刚刚", "新出", "热搜")
_FRESH_ASK = re.compile(r"(吗|呢|什么|啥|咋|怎么|谁|哪|为什么|是不是|情况|意思|梗)[？?]?$")

_CACHE = {}
_CACHE_LOCK = threading.Lock()
# 正在查的 query -> (完成事件, 结果容器)。消息一到就先查，
# 等真正拼 prompt 时多半已经回来了，用户感知不到那几秒。
_INFLIGHT = {}
_INFLIGHT_LOCK = threading.Lock()

# 剥完问句尾巴什么都没剩，说明对方压根没说出那个词（「这是什么梗」）。
# 拿这句话本身去搜，返回的是一堆"什么梗"的词典页，对回答毫无帮助。
_GENERIC = {
    "", "这", "这个", "那", "那个", "啥", "什么", "什么意思", "啥意思",
    "这是什么梗", "那是什么梗", "什么梗", "啥梗", "什么鬼", "怎么回事",
    "什么来头", "什么情况", "啥玩意儿",
}


def _cache_get(query):
    with _CACHE_LOCK:
        item = _CACHE.get(query)
    if not item:
        return None
    if time.time() - item["at"] > 3600:
        with _CACHE_LOCK:
            _CACHE.pop(query, None)
        return None
    return item["text"]


def _cache_put(query, text):
    with _CACHE_LOCK:
        # 简单上限，长期运行别把内存吃满。
        if len(_CACHE) > 500:
            _CACHE.clear()
        _CACHE[query] = {"at": time.time(), "text": text}


def wants_search(text, cfg=None):
    """这条消息值不值得联网查。宁可少搜：搜错比不搜更糟。

    只对「在问某个词的意思」或「带明确时效信号」的消息返回 True。
    普通闲聊、表情包、纯语气词都不搜——每条都搜会让回复慢 3~8 秒。
    """
    cfg = cfg or {}
    if not cfg.get("web_search", True):
        return False
    line = str(text or "").strip()
    if len(line) < 3:
        return False
    if any(pattern in line for pattern in _ASK_PATTERNS):
        return True
    # 「X是什么」也算，但排除「你是谁」这类问人不是问词。
    if re.search(r"(是什么|是啥|啥东西)[？?！!。.]*$", line) and "你" not in line:
        return True
    if any(hint in line for hint in _FRESH_HINTS) and len(line) <= 40:
        return bool(_FRESH_ASK.search(line))
    return False


def _extract_query(text):
    """从一整句话里抽出要搜的关键词。

    整句丢给搜索引擎也能出结果，但会混进「你个」这类噪声。
    优先摘引号里的词，其次剥掉问句尾巴。
    """
    line = str(text or "").strip()
    quoted = re.findall(r"[「『“\"]([^」』”\"]{1,20})[」』”\"]", line)
    if quoted:
        return quoted[0]
    # 长的尾巴放前面，否则「是什么意思」会先被「是什么」啃掉一半，剩下「班味是」。
    trimmed = re.sub(
        r"(是什么意思|是什么梗|什么来头|什么情况|什么梗|啥梗|是什么|是啥"
        r"|什么意思|啥意思|什么鬼)[？?！!。.\s]*$",
        "", line,
    ).strip()
    # 剥完尾巴什么都不剩（「这是什么梗」「啥意思」），说明对方压根没说出那个词。
    # 这时搜出去只会拿到一堆"什么梗"的词典页，纯浪费一次请求，直接不查。
    if len(trimmed) < 2 or trimmed in _GENERIC:
        return ""
    return trimmed


def _get(url, timeout=8):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return raw.decode("utf-8", "ignore")


def _fetch(query, timeout=8):
    """兼容旧接口：拿 DDG 的页面。新代码请用 _search_all()。"""
    return _get(DDG_URL + urllib.parse.quote(query), timeout)


def _fetch_quark(query, timeout=8):
    return _get(QUARK_URL + urllib.parse.quote(query), timeout)


def _parse_quark(page):
    """从夸克搜索结果页抠标题和摘要。

    必须先按卡片（div.qk-card）切开再各自取标题/摘要。
    全页抓 `qk-title-text` 和 `qk-paragraph-text` 再按序号配对是错的：
    一张卡片里常有多个段落（标签行 + 正文），序号一错后面的标题全串位，
    表现就是"标题说班味，摘要讲别的词"。
    """
    cards = re.split(r'<div class="qk-card ', page)[1:]
    out = []
    for card in cards:
        title_match = re.search(r'<div class="qk-title-text[^"]*">(.*?)</div>', card, re.S)
        if not title_match:
            continue
        # 一张卡片里可能有多段，取最长的那段当解释正文。
        paragraphs = [_clean(p) for p in re.findall(
            r'<div class="qk-paragraph-text">(.*?)</div>', card, re.S)]
        body = max(paragraphs, key=len, default="")
        # 太短的是"网络流行词"这种标签（5 个字），不是解释；
        # 「其他人还搜了」这类推荐卡片没有正文，一并跳过。
        if len(body) < 12:
            continue
        title = _clean(title_match.group(1))[:80]
        if not title:
            # 没标题的卡片多半是布局残渣，拼进 prompt 只会出现一个孤零零的「- 」。
            continue
        out.append({"title": title, "snippet": body[:MAX_SNIPPET]})
        if len(out) >= MAX_RESULTS:
            break
    return out

def _parse(page):
    """从 DDG lite 的 HTML 里抠标题和摘要。

    结构是 a.result-link 加 td.result-snippet，属性**用单引号**：
    按双引号写正则会一条都匹配不到（实测踩过）。
    """
    titles = re.findall(r"class=['\"]result-link['\"][^>]*>(.*?)</a>", page, re.S)
    snippets = re.findall(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", page, re.S)
    out = []
    for index, snippet in enumerate(snippets[:MAX_RESULTS]):
        title = titles[index] if index < len(titles) else ""
        out.append(
            {
                "title": _clean(title)[:80],
                "snippet": _clean(snippet)[:MAX_SNIPPET],
            }
        )
    return out


def _clean(fragment):
    text = re.sub(r"<[^>]+>", "", str(fragment or ""))
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _bigrams(text):
    text = re.sub(r"[\s\W_]+", "", str(text or ""))
    return {text[i:i + 2] for i in range(len(text) - 1)}


def _looks_ambiguous(results):
    """几条结果是不是各说各的（同一个词的不同含义）。

    实测「班味」就是这样：两条讲上班后的疲惫，一条讲"班级里弥漫的压抑氛围"。
    试过按二元组重合率挑"离群"的那条，但同一含义的不同文章遣词差异本来就大
    （实测同义的两条 Jaccard 只有 0.011，异义的也是 0.011），分不开。
    与其猜哪个才是主流含义、猜错了把对的删掉，不如把这个信号交给模型：
    它看得懂上下文，比自己写规则判断语义可靠。
    """
    if len(results) < 3:
        return False
    grams = [_bigrams(item["title"] + item["snippet"]) for item in results]
    worst = 1.0
    for i in range(len(grams)):
        for j in range(i + 1, len(grams)):
            union = len(grams[i] | grams[j])
            worst = min(worst, len(grams[i] & grams[j]) / max(1, union))
    return worst < 0.02


def _rank(results, query):
    """给结果排个序：标题就命中、或来自百科/梗词典的优先。

    夸克第一条常常是百科，但有时会先给一条短视频文案。
    只按"标题里有没有这个词、像不像在解释词义"做轻量排序，
    不做语义判断——判断错了反而更糟（见 _looks_ambiguous 的注释）。
    """
    def score(item):
        title = item["title"]
        snippet = item["snippet"]
        value = 0
        if query and query in title:
            value += 3
        if query and query in snippet[:40]:
            value += 2
        if any(word in title for word in ("百科", "梗", "流行语", "什么意思", "是什么意思")):
            value += 2
        return value

    # sorted 是稳定排序：同分保持原有顺序，不会把好结果换下去。
    return sorted(results, key=score, reverse=True)


def _search_all(query, timeout=8, log=None):
    """先夸克，不行再 DDG。返回 (结果列表, 用到的源名)。

    两路都空是正常情况（热门梗也可能一条都搜不到），不报错。
    """
    try:
        results = _parse_quark(_fetch_quark(query, timeout))
        if results:
            return _rank(results, query), "quark"
        if log:
            log("[search] 夸克没解析出结果，改用 DDG")
    except Exception as error:
        if log:
            log("[search] 夸克失败:", str(error)[:60])
    try:
        return _rank(_parse(_fetch(query, timeout)), query), "ddg"
    except Exception as error:
        if log:
            log("[search] DDG 也失败:", str(error)[:60])
        return [], ""


def prefetch(text, cfg=None, log=None):
    """消息刚到时就在后台查一次，不等拼 prompt。

    夸克一次 4~9 秒，如果等到组装 prompt 才同步查，回复会明显变慢。
    这里提前开线程，lookup() 时命中缓存直接返回；还没回来就等它（有上限）。
    同一个词并发只查一次。
    """
    cfg = cfg or {}
    if not wants_search(text, cfg):
        return
    query = _extract_query(text)
    if not query or _cache_get(query) is not None:
        return
    with _INFLIGHT_LOCK:
        if query in _INFLIGHT:
            return
        slot = {"event": threading.Event(), "text": ""}
        _INFLIGHT[query] = slot

    def run():
        try:
            slot["text"] = _lookup_query(query, cfg, log)
        except Exception:
            slot["text"] = ""
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.pop(query, None)
            slot["event"].set()

    threading.Thread(target=run, daemon=True).start()


def _lookup_query(query, cfg=None, log=None):
    cfg = cfg or {}
    results, source = _search_all(
        query, timeout=float(cfg.get("web_search_timeout") or 8), log=log
    )
    if not results:
        return ""
    lines = [f"搜索「{query}」的结果（供参考，可能过时或不准确）："]
    for item in results:
        if item["snippet"]:
            head = f"- {item['title']}：" if item["title"] else "- "
            lines.append(head + item["snippet"])
    body = "\n".join(lines)
    if _looks_ambiguous(results):
        body += (
            "\n（注意：以上几条讲的可能不是同一个意思，是这个词的不同用法。"
            "挑和当前聊天语境对得上的那条，对不上就别硬套。）"
        )
    _cache_put(query, body)
    if log:
        log(f"[search] 已查「{query}」：{len(results)} 条（{source}）")
    return body


def lookup(text, cfg=None, log=None):
    """查一条消息的背景，返回可直接塞进 prompt 的文字；没查到返回空串。

    任何异常都吞掉：联网失败不该让聊天卡住或报错，最多是这次没查到。
    """
    cfg = cfg or {}
    if not wants_search(text, cfg):
        return ""
    query = _extract_query(text)
    if not query:
        return ""
    cached = _cache_get(query)
    if cached is not None:
        return cached
    # 消息刚到时就预取过的话，这里直接等它（通常已经好了）。
    with _INFLIGHT_LOCK:
        slot = _INFLIGHT.get(query)
    if slot is not None:
        slot["event"].wait(timeout=float(cfg.get("web_search_timeout") or 8) + 2)
        return slot["text"] or _cache_get(query) or ""
    return _lookup_query(query, cfg, log)
