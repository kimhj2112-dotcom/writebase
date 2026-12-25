"""Gemini: 유튜브 검색·영상 요약, 네이버 검색 대체 경로.

1) Google 검색 그라운딩으로 주제 관련 유튜브 영상을 찾고
2) 상위 영상은 Gemini에 YouTube URL을 직접 넣어 실제 영상 내용을 요약한다.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

import requests

from .common import clean, item

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
YT_RE = re.compile(r"https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)([\w-]{11})")


def _model():
    from . import gemini_gate as gate
    m = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
    return "gemini-flash-latest" if gate.is_paid_model(m) else m  # 유료 모델은 고르지 않는다


def _call(parts, grounded=False, timeout=180):
    from . import gemini_gate as gate
    try:  # 무료 키로만 (gemini_gate.py). 무료 키를 아직 안 넣었으면 대시보드 승인을 받는다
        key = gate.text_key("writebase", "자료 조사")
    except (gate.NeedApproval, gate.NoKey) as e:
        raise RuntimeError(str(e)) from None
    body = {"contents": [{"parts": parts}]}
    if grounded:
        body["tools"] = [{"google_search": {}}]
    r = requests.post(ENDPOINT.format(model=_model()), params={"key": key}, json=body, timeout=timeout)
    r.raise_for_status()
    cand = (r.json().get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    sources = [
        {"title": c["web"].get("title", ""), "url": c["web"].get("uri", "")}
        for c in cand.get("groundingMetadata", {}).get("groundingChunks", [])
        if "web" in c
    ]
    return text, sources


def _parse_json_array(text):
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [d for d in data if isinstance(d, dict)]


def _summarize_video(url, topic):
    prompt = (
        f"이 유튜브 영상이 '{topic}'에 대해 말하는 내용을 한국어로 요약해줘. "
        "영상에서 실제로 언급된 수치·날짜·인물·주장만 적고, 추측은 하지 마. "
        "형식: 한 줄 요약 1개 + 핵심 사실 불릿 3~6개."
    )
    text, _ = _call([{"file_data": {"file_uri": url}}, {"text": prompt}], timeout=240)
    return text.strip()


def search_youtube(topic, limit=5, deep=3):
    prompt = (
        f"유튜브에서 '{topic}' 관련 영상을 최신·조회수 많은 순으로 {limit}개 찾아줘. "
        "반드시 실제 존재하는 youtube.com 영상 URL만 써. "
        'JSON 배열로만 답해: [{"title": 영상 제목, "url": URL, "channel": 채널명, '
        '"date": 업로드일(모르면 빈 문자열), "summary": 영상 핵심 주장·사실 요약 2~3문장}]'
    )
    text, _ = _call([{"text": prompt}], grounded=True)
    videos = [v for v in _parse_json_array(text) if YT_RE.search(v.get("url", ""))][:limit]

    def deep_summary(v):
        try:
            return _summarize_video(v["url"], topic)
        except Exception:  # 영상 직접 분석 실패 시 검색 요약 유지
            return ""

    with ThreadPoolExecutor(max_workers=deep or 1) as ex:
        deep_texts = list(ex.map(deep_summary, videos[:deep]))
    out = []
    for i, v in enumerate(videos):
        detail = deep_texts[i] if i < len(deep_texts) else ""
        out.append(
            item(
                "youtube",
                v.get("title", ""),
                v["url"],
                detail or clean(v.get("summary", "")),
                press=v.get("channel", ""),
                date=v.get("date", ""),
                analyzed=bool(detail),
            )
        )
    return out


def search_naver_via_gemini(topic, limit=6):
    """네이버 API 키가 없을 때: 검색 그라운딩으로 네이버 뉴스·블로그 내용을 찾는다."""
    prompt = (
        f"네이버(naver.com) 뉴스·블로그·카페에서 '{topic}' 관련 글을 {limit}개 찾아줘. "
        'JSON 배열로만 답해: [{"title": 제목, "url": 원문 URL, "press": 언론사/블로그명, '
        '"date": 날짜, "summary": 글에 적힌 사실 요약 2문장}]'
    )
    text, _ = _call([{"text": prompt}], grounded=True)
    return [
        item("naver_web", v.get("title", ""), v.get("url", ""), clean(v.get("summary", "")),
             press=v.get("press", ""), date=v.get("date", ""))
        for v in _parse_json_array(text)[:limit]
    ]
