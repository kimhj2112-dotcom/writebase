"""기사 원문 추출: 제목·언론사·날짜·본문."""
import json

from bs4 import BeautifulSoup

from .common import clean, get, item

# 주요 국내 언론/포털 본문 셀렉터 (앞에서부터 우선 적용)
BODY_SELECTORS = [
    "#dic_area",                # 네이버 뉴스
    "#newsct_article",
    "#articleBodyContents",
    ".article_view",            # 다음 뉴스
    "[itemprop=articleBody]",
    "#article-view-content-div",
    ".article_body", ".article-body", "#articleBody", ".news_body", "#news_body_area",
    "article",
]


def _meta(soup, *names):
    for n in names:
        tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""


def _jsonld_body(soup):
    for s in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for d in data if isinstance(data, list) else [data]:
            if isinstance(d, dict) and d.get("articleBody"):
                return d["articleBody"]
    return ""


def fetch_article(url):
    r = get(url)
    r.raise_for_status()
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding
    soup = BeautifulSoup(r.text, "html.parser")
    for t in soup(["script", "style", "noscript", "iframe", "figure", "figcaption", "aside"]):
        if t.name != "script" or t.get("type") != "application/ld+json":
            t.decompose()

    title = _meta(soup, "og:title", "twitter:title") or (soup.title.string if soup.title else "")
    press = _meta(soup, "og:site_name", "article:publisher")
    date = _meta(soup, "article:published_time", "og:regDate", "pubdate")

    body = _jsonld_body(soup)
    if not body:
        for sel in BODY_SELECTORS:
            node = soup.select_one(sel)
            # 사이트 전용 셀렉터는 짧은 속보도 허용, 범용 'article'은 충분히 길 때만
            if node and len(node.get_text(strip=True)) > (200 if sel == "article" else 20):
                body = node.get_text(" ", strip=True)
                break
    if not body:  # 최후 수단: 긴 문단 모음
        paras = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
        body = " ".join(p for p in paras if len(p) > 40)

    return item(
        "article",
        title,
        url,
        clean(body, 8000),
        press=clean(press),
        date=date,
        description=clean(_meta(soup, "og:description", "description"), 400),
    )
