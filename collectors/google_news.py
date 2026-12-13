"""구글 뉴스 검색 (RSS, API 키 불필요)."""
import xml.etree.ElementTree as ET

from .common import clean, get, item


def search_google_news(query, limit=10):
    r = get(
        "https://news.google.com/rss/search",
        params={"q": query, "hl": "ko", "gl": "KR", "ceid": "KR:ko"},
    )
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        src = it.find("source")
        out.append(
            item(
                "google_news",
                it.findtext("title", ""),
                it.findtext("link", ""),
                clean(it.findtext("description", ""), 500),
                press=src.text if src is not None else "",
                date=it.findtext("pubDate", ""),
            )
        )
        if len(out) >= limit:
            break
    return out
