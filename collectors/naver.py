"""네이버 검색 + 네이버 뉴스 공감순 댓글.

- 검색: 네이버 Open API (NAVER_CLIENT_ID / NAVER_CLIENT_SECRET, developers.naver.com 무료 발급)
  키가 없으면 Gemini 검색 그라운딩으로 네이버 콘텐츠를 대신 찾는다.
- 댓글: n.news.naver.com 기사 링크의 공감순(FAVORITE) 댓글.
"""
import json
import os
import re

from .common import clean, get, item

API = "https://openapi.naver.com/v1/search/{kind}.json"
ARTICLE_RE = re.compile(r"(?:n\.news|news)\.naver\.com/(?:mnews/)?article/(?:\w+/)?(\d{3})/(\d{10})")
ARTICLE_RE2 = re.compile(r"[?&]oid=(\d{3}).*?[?&]aid=(\d{10})")


def has_keys():
    return bool(os.getenv("NAVER_CLIENT_ID") and os.getenv("NAVER_CLIENT_SECRET"))


def _api(kind, query, display):
    r = get(
        API.format(kind=kind),
        params={"query": query, "display": display, "sort": "sim"},
        headers={
            "X-Naver-Client-Id": os.environ["NAVER_CLIENT_ID"],
            "X-Naver-Client-Secret": os.environ["NAVER_CLIENT_SECRET"],
        },
    )
    r.raise_for_status()
    return r.json().get("items", [])


def search_naver(query, news=8, blog=5, cafe=3):
    """네이버 뉴스·블로그·카페 검색 결과."""
    if not has_keys():
        return []
    out = []
    for kind, n, label in (("news", news, "naver_news"), ("blog", blog, "naver_blog"), ("cafearticle", cafe, "naver_cafe")):
        if n <= 0:
            continue
        for it in _api(kind, query, n):
            link = it.get("link") or it.get("originallink", "")
            out.append(
                item(
                    label,
                    it.get("title", ""),
                    link,
                    clean(it.get("description", ""), 500),
                    original_url=it.get("originallink", ""),
                    date=it.get("pubDate") or it.get("postdate", ""),
                    press=it.get("bloggername") or it.get("cafename", ""),
                )
            )
    return out


def naver_article_id(url):
    m = ARTICLE_RE.search(url or "") or ARTICLE_RE2.search(url or "")
    return m.groups() if m else None


def fetch_top_comments(article_url, limit=15):
    """네이버 뉴스 기사의 공감순 댓글. 네이버 기사가 아니면 빈 리스트."""
    ids = naver_article_id(article_url)
    if not ids:
        return []
    oid, aid = ids
    referer = f"https://n.news.naver.com/mnews/article/{oid}/{aid}"
    r = get(
        "https://apis.naver.com/commentBox/cbox/web_neo_list_jsonp.json",
        params={
            "ticket": "news", "templateId": "default_society", "pool": "cbox5",
            "lang": "ko", "country": "KR", "objectId": f"news{oid},{aid}",
            "pageSize": limit, "indexSize": 10, "page": 1, "sort": "FAVORITE",
            "_callback": "cb",
        },
        headers={"Referer": referer},
    )
    r.raise_for_status()
    body = r.text
    data = json.loads(body[body.index("(") + 1 : body.rindex(")")])
    comments = (data.get("result") or {}).get("commentList") or []
    out = []
    for c in comments:
        text = clean(c.get("contents", ""), 400)
        if not text or c.get("deleted"):
            continue
        out.append(
            item(
                "comment",
                text[:60],
                referer,
                text,
                likes=c.get("sympathyCount", 0),
                dislikes=c.get("antipathyCount", 0),
                date=c.get("regTime", ""),
            )
        )
    out.sort(key=lambda x: x["likes"], reverse=True)
    return out
