"""공통 유틸: HTTP 세션, 텍스트 정리, 결과 포맷."""
import html
import re

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
HEADERS = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.8"}
TIMEOUT = 20


def get(url, **kw):
    headers = {**HEADERS, **kw.pop("headers", {})}
    return requests.get(url, headers=headers, timeout=kw.pop("timeout", TIMEOUT), **kw)


def clean(text, limit=None):
    """HTML 태그/엔티티 제거, 공백 정리."""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def item(source, title, url="", content="", **extra):
    """수집 결과 한 건. 모든 수집기는 이 형식의 dict 리스트를 반환한다."""
    return {"source": source, "title": clean(title, 300), "url": url or "", "content": content or "", **extra}
