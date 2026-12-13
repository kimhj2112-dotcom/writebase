"""수집된 자료를 Claude로 정리: 중복 제거, 출처별 고유 사실, 출처 간 사실 충돌."""
import json
import os

# anthropic 라이브러리는 불러오는 데 오래 걸려(메모리가 부족하면 1분 이상) 정리 단계에서만 불러온다

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")

CATEGORIES = ["기사원문", "구글뉴스", "네이버", "유튜브", "댓글", "쓰레드", "인스타그램", "웹검색"]
SOURCE_TO_CATEGORY = {
    "article": "기사원문", "google_news": "구글뉴스", "naver_news": "네이버", "naver_blog": "네이버",
    "naver_cafe": "네이버", "naver_web": "네이버", "youtube": "유튜브", "comment": "댓글",
    "threads": "쓰레드", "instagram": "인스타그램",
}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["headline", "overview", "common_facts", "rows", "conflicts", "angles"],
    "properties": {
        "headline": {"type": "string", "description": "이 주제를 한 줄로 요약한 제목"},
        "overview": {"type": "string", "description": "전체 자료를 종합한 3~4문장 요약"},
        "common_facts": {
            "type": "array", "items": {"type": "string"},
            "description": "여러 출처가 공통으로 확인하는 사실. 여기 적은 내용은 rows에서 반복하지 않는다.",
        },
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["source_id", "category", "summary", "unique_facts", "differs"],
                "properties": {
                    "source_id": {"type": "string", "description": "입력 자료의 id (예: S3)"},
                    "category": {"type": "string", "enum": CATEGORIES},
                    "summary": {"type": "string", "description": "이 출처의 짧은 요약 (1~2문장)"},
                    "unique_facts": {
                        "type": "array", "items": {"type": "string"},
                        "description": "다른 출처에 없는, 이 출처만의 사실·수치·주장",
                    },
                    "differs": {
                        "type": "string",
                        "description": "다른 출처와 사실이 다른 점. 없으면 빈 문자열",
                    },
                },
            },
        },
        "conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["topic", "versions", "note"],
                "properties": {
                    "topic": {"type": "string", "description": "엇갈리는 사실의 쟁점"},
                    "versions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["claim", "source_ids"],
                            "properties": {
                                "claim": {"type": "string"},
                                "source_ids": {"type": "array", "items": {"type": "string"}},
                            },
                        },
                    },
                    "note": {"type": "string", "description": "어느 쪽이 더 신뢰할 만한지, 확인이 필요한 점"},
                },
            },
        },
        "angles": {
            "type": "array", "items": {"type": "string"},
            "description": "자료에 근거한 글쓰기 각도/소재 3~5개",
        },
    },
}

SYSTEM = """당신은 글쓰기 재료를 정리하는 팩트 리서처입니다.
여러 출처(기사 원문, 구글 뉴스, 네이버, 유튜브 영상 요약, 공감순 댓글, 쓰레드·인스타그램 게시물)에서 모은 자료를 받아 표로 정리합니다.

원칙:
- 입력 자료에 적힌 내용만 사용합니다. 자료에 없는 사실, 수치, URL을 만들어내지 않습니다.
- 여러 출처가 같은 말을 하면 common_facts에 한 번만 적고, 각 행에서는 반복하지 않습니다.
- 각 행에는 그 출처만의 새로운 사실과, 다른 출처와 사실이 다른 점을 중심으로 적습니다.
- 새 정보가 전혀 없는 중복 출처는 rows에서 뺍니다. 단 기사원문은 항상 포함합니다.
- 수치·날짜·인물·인과관계가 출처마다 다르면 conflicts에 쟁점별로 정리합니다.
- 댓글·SNS는 사실이 아니라 여론/주장으로 다룹니다. 사실처럼 보이는 주장은 출처 자료와 대조해 differs에 표시합니다.
- 모든 출력은 한국어로 씁니다."""


def _payload(topic, sources):
    lines = [f"주제/검색어: {topic}", "", "수집 자료:"]
    for s in sources:
        meta = " | ".join(x for x in (s.get("press"), s.get("date"), f"공감 {s['likes']}" if s.get("likes") else "") if x)
        lines.append(
            f"\n[{s['id']}] 분류={SOURCE_TO_CATEGORY.get(s['source'], '웹검색')} | 제목={s['title']}"
            + (f" | {meta}" if meta else "")
            + f"\nURL={s['url']}\n내용={s['content']}"
        )
    return "\n".join(lines)


def synthesize(topic, sources):
    import anthropic

    try:
        return _synthesize(topic, sources)
    except TypeError as e:
        if "authentication" in str(e):
            raise RuntimeError("Claude 인증 정보가 없습니다. .env에 ANTHROPIC_API_KEY를 넣어 주세요.") from e
        raise
    except anthropic.AuthenticationError as e:
        raise RuntimeError("ANTHROPIC_API_KEY가 올바르지 않습니다.") from e
    except anthropic.RateLimitError as e:
        raise RuntimeError("Claude 사용량 한도에 걸렸습니다. 잠시 후 다시 시도하세요.") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError("Claude API에 연결하지 못했습니다. 네트워크를 확인하세요.") from e


def _synthesize(topic, sources):
    import anthropic

    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=32000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        thinking={"type": "adaptive"},
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        system=SYSTEM,
        messages=[{"role": "user", "content": _payload(topic, sources)}],
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude가 이 요청 정리를 거절했습니다.")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("정리 결과가 너무 길어 잘렸습니다. 수집 건수를 줄여 다시 시도하세요.")
    text = next(b.text for b in msg.content if b.type == "text")
    result = json.loads(text)

    # 제목·링크는 모델 출력이 아니라 실제 수집 데이터에서 채운다 (링크 조작 방지)
    by_id = {s["id"]: s for s in sources}
    rows = []
    for r in result["rows"]:
        s = by_id.get(r["source_id"])
        if not s:
            continue
        rows.append({**r, "title": s["title"], "url": s["url"], "press": s.get("press", ""), "date": s.get("date", ""), "likes": s.get("likes")})
    result["rows"] = rows
    for c in result["conflicts"]:
        for v in c["versions"]:
            v["sources"] = [
                {"id": i, "title": by_id[i]["title"], "url": by_id[i]["url"]} for i in v["source_ids"] if i in by_id
            ]
    return result
