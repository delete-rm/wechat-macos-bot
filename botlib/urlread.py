"""按需网页 / 微信公众号文章正文提取（带 SSRF 防护与轻量缓存）。

设计边界：
  1. 只在用户明确要求“看看/总结/读一下链接”或模型主动调用 read_url 工具时触发，
     绝不静默扫描群里所有链接（保护隐私、减少外网请求）。
  2. 强 SSRF 防护：拦截非 http(s)、localhost、内网 RFC1918、链路本地、云元数据 IP，
     以及重定向到内网的地址。
  3. 纯标准库实现（urllib + html.parser），兼容 macOS / Linux / Windows。
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

URL_RE = re.compile(r"https?://[^\s<>\"'）)\]】，。；;]+", re.I)

# 用户明确想让机器人看链接内容的表达；普通聊天顺口丢个链接不自动抓。
READ_INTENT_RE = re.compile(
    r"(总结|概括|摘要|讲了?啥|说了?啥|什么内容|帮我?看|看一下|看看|读一下|解析|"
    r"提炼|要点|重点|翻译|怎么看|靠谱吗|真的吗|长文|太长不看|tldr|tl;dr)",
    re.I,
)

MAX_BYTES = 512 * 1024
DEFAULT_TIMEOUT = 8.0
CACHE_TTL = 1800.0
MAX_CACHE = 64

_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_CACHE = {}
_CACHE_LOCK = threading.Lock()

_SCRIPT_STYLE = re.compile(
    r"<(script|style|noscript|svg|iframe|nav|footer|header)\b[^>]*>.*?</\1>",
    re.S | re.I,
)
_TAG = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
_META_RE = re.compile(r"<meta\b([^>]*)/?>", re.S | re.I)
_ATTR_RE = re.compile(r'([A-Za-z_:][\w:.-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_WX_CONTENT = re.compile(
    r'<div[^>]*id=["\']js_content["\'][^>]*>(.*?)</div>\s*(?:<script|<div[^>]*id=["\']js_)',
    re.S | re.I,
)
_ARTICLE = re.compile(r"<(?:article|main)\b[^>]*>(.*?)</(?:article|main)>", re.S | re.I)
_BLOCK_END = re.compile(r"</(?:p|div|li|h[1-6]|tr|section|br)\s*>", re.I)


def extract_urls(text):
    """从文本中提取去重后的 http(s) URL 列表。"""
    seen = set()
    out = []
    for raw in URL_RE.findall(str(text or "")):
        url = raw.rstrip(".,;:!?)]}，。；：！？）】")
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def wants_read(text):
    """判断用户是否在要求阅读/总结链接。"""
    body = str(text or "")
    if not extract_urls(body):
        return False
    return bool(READ_INTENT_RE.search(body))


def _is_public_ip(ip_str):
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_url(url, *, resolve_dns=True):
    """校验 URL 安全性（防 SSRF）。返回 (ok, reason)。"""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except ValueError:
        return False, "URL 格式无效"
    if parsed.scheme not in ("http", "https"):
        return False, "仅支持 http/https 链接"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "缺少主机名"
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False, "禁止访问本机地址"
    try:
        if not _is_public_ip(host):
            return False, "禁止访问内网或保留 IP"
        return True, ""
    except ValueError:
        pass
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        except OSError as error:
            return False, f"域名解析失败：{error}"
        for info in infos:
            addr = info[4][0]
            if not _is_public_ip(addr):
                return False, "目标域名解析到内网地址，已拦截"
    return True, ""


def _extract_meta(raw_html):
    meta = {}
    for match in _META_RE.finditer(raw_html):
        attrs = {}
        for k, v1, v2 in _ATTR_RE.findall(match.group(1)):
            attrs[k.lower()] = html.unescape(v1 if v1 else v2).strip()
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        val = attrs.get("content") or ""
        if key and val and key not in meta:
            meta[key] = val
    return meta


def html_to_text(raw_html, *, url="", max_chars=2400):
    """从 HTML 提取 {title, description, text}。纯离线，便于单测。"""
    source = str(raw_html or "")
    meta = _extract_meta(source)
    title_match = _TITLE_RE.search(source)
    raw_title = html.unescape(_TAG.sub("", title_match.group(1))).strip() if title_match else ""
    title = (
        meta.get("og:title")
        or meta.get("twitter:title")
        or raw_title
    )
    title = re.sub(r"\s+", " ", title).strip()[:160]
    description = re.sub(
        r"\s+", " ", meta.get("og:description") or meta.get("description") or ""
    ).strip()[:300]

    body_chunk = source
    if "mp.weixin.qq.com" in str(url or "").lower():
        wx = _WX_CONTENT.search(source)
        if wx:
            body_chunk = wx.group(1)
    else:
        art = _ARTICLE.search(source)
        if art and len(art.group(1)) > 200:
            body_chunk = art.group(1)

    cleaned = _SCRIPT_STYLE.sub(" ", body_chunk)
    cleaned = _BLOCK_END.sub("\n", cleaned)
    cleaned = _TAG.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    lines = []
    for line in cleaned.splitlines():
        line = re.sub(r"[ \t\r\f\v]+", " ", line).strip()
        if len(line) >= 2:
            lines.append(line)
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "…"
    return {
        "url": str(url or ""),
        "title": title,
        "description": description,
        "text": text,
    }


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        ok, reason = validate_url(newurl, resolve_dns=True)
        if not ok:
            raise urllib.error.URLError(f"重定向被拦截：{reason}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_and_extract(url, *, timeout=DEFAULT_TIMEOUT, max_chars=2400, use_cache=True):
    """安全抓取单个网页并提取标题与正文。返回 {ok, url, title, description, text, error}。"""
    target = str(url or "").strip()
    now = time.time()
    if use_cache:
        with _CACHE_LOCK:
            cached = _CACHE.get(target)
            if cached and now - cached["at"] < CACHE_TTL:
                return dict(cached["data"])

    ok, reason = validate_url(target, resolve_dns=True)
    if not ok:
        return {"ok": False, "url": target, "title": "", "description": "", "text": "", "error": reason}

    opener = urllib.request.build_opener(_SafeRedirect())
    req = urllib.request.Request(
        target,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if ctype and not any(t in ctype for t in ("text/", "html", "xml", "json")):
                return {
                    "ok": False,
                    "url": target,
                    "title": "",
                    "description": "",
                    "text": "",
                    "error": f"非文本内容（{ctype.split(';')[0]}）",
                }
            raw_bytes = resp.read(MAX_BYTES)
            charset = resp.headers.get_content_charset() or "utf-8"
            final_url = resp.geturl() or target
    except urllib.error.HTTPError as error:
        return {"ok": False, "url": target, "title": "", "description": "", "text": "", "error": f"HTTP {error.code}"}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"ok": False, "url": target, "title": "", "description": "", "text": "", "error": f"抓取失败：{error}"}

    try:
        decoded = raw_bytes.decode(charset, errors="ignore")
    except LookupError:
        decoded = raw_bytes.decode("utf-8", errors="ignore")

    extracted = html_to_text(decoded, url=final_url, max_chars=max_chars)
    result = {
        "ok": bool(extracted["title"] or extracted["text"]),
        "url": final_url,
        "title": extracted["title"],
        "description": extracted["description"],
        "text": extracted["text"],
        "error": "" if (extracted["title"] or extracted["text"]) else "页面未提取到可读正文（可能需要登录或纯前端渲染）",
    }
    if use_cache and result["ok"]:
        with _CACHE_LOCK:
            if len(_CACHE) >= MAX_CACHE:
                oldest = min(_CACHE.items(), key=lambda kv: kv[1]["at"])[0]
                _CACHE.pop(oldest, None)
            _CACHE[target] = {"at": now, "data": dict(result)}
    return result


def render_for_prompt(result, *, max_chars=1800):
    """格式化成注入给模型的紧凑网页摘录。"""
    if not result or not result.get("ok"):
        return ""
    lines = []
    if result.get("title"):
        lines.append(f"标题：{result['title']}")
    if result.get("url"):
        lines.append(f"链接：{result['url']}")
    if result.get("description") and result["description"] not in (result.get("text") or ""):
        lines.append(f"简介：{result['description']}")
    if result.get("text"):
        lines.append("正文摘录：\n" + result["text"])
    text = "\n".join(lines).strip()
    return text[:max_chars] + ("…" if len(text) > max_chars else "")
