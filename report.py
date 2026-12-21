"""분석 결과 → 마크다운 보고서, 구글 드라이브(데스크톱 동기화 폴더) 저장."""
import os
import re
from datetime import datetime
from pathlib import Path

CATEGORY = {
    "article": "기사원문", "google_news": "구글뉴스", "naver_news": "네이버", "naver_blog": "네이버",
    "naver_cafe": "네이버", "naver_web": "네이버", "youtube": "유튜브", "comment": "댓글",
    "threads": "쓰레드", "instagram": "인스타그램",
}


def drive_dir():
    return Path(os.getenv("DRIVE_DIR", r"G:\내 드라이브\writebase" if os.name == "nt" else Path.home() / "GoogleDrive" / "writebase"))


def drive_available():
    return drive_dir().is_dir()


def _cell(s):
    return str(s or "").replace("|", "\\|").replace("\n", " ").strip()


def build_markdown(job):
    r = job.get("result") or {}
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"# {r.get('headline') or job.get('topic')}", ""]
    lines += [f"- 주제: {job.get('topic', '')}", f"- 작성: {now}"]
    if job.get("url"):
        lines.append(f"- 입력 기사: {job['url']}")
    lines.append("")
    if r.get("overview"):
        lines += ["## 요약", "", r["overview"], ""]

    rows = r.get("rows")
    if rows is None:  # Claude 정리 실패 시 원자료로 표 구성
        rows = [{"category": CATEGORY.get(s["source"], "웹검색"), "title": s["title"], "url": s["url"],
                 "summary": s["content"][:240], "unique_facts": [], "differs": ""} for s in job.get("sources", [])]
    lines += ["## 출처별 정리", "",
              "| 구분 | 제목 | 원문링크 | 짧은 요약 | 이 출처만의 사실 | 다른 점 |",
              "|---|---|---|---|---|---|"]
    for x in rows:
        lines.append(f"| {x['category']} | {_cell(x['title'])} | {x['url']} | {_cell(x['summary'])} | "
                     f"{_cell(' / '.join(x.get('unique_facts') or []))} | {_cell(x.get('differs'))} |")
    lines.append("")

    if r.get("conflicts"):
        lines += ["## 출처마다 엇갈리는 사실", ""]
        for c in r["conflicts"]:
            lines.append(f"### {c['topic']}")
            for v in c["versions"]:
                refs = ", ".join(f"[{s['id']}]({s['url']})" for s in v.get("sources", []))
                lines.append(f"- {v['claim']} — {refs}")
            if c.get("note"):
                lines.append(f"> {c['note']}")
            lines.append("")
    if r.get("common_facts"):
        lines += ["## 공통으로 확인된 사실", "", *[f"- {f}" for f in r["common_facts"]], ""]
    if r.get("angles"):
        lines += ["## 글쓰기 각도", "", *[f"{i}. {f}" for i, f in enumerate(r["angles"], 1)], ""]

    if job.get("sources"):
        lines += ["## 부록: 수집 원자료", ""]
        for s in job["sources"]:
            meta = " · ".join(str(x) for x in (s.get("press"), s.get("date"), f"공감 {s['likes']}" if s.get("likes") else "") if x)
            lines.append(f"**{s['id']} [{CATEGORY.get(s['source'], s['source'])}] {s['title']}**  ")
            if s.get("url"):
                lines.append(f"{s['url']}  ")
            if meta:
                lines.append(f"{meta}  ")
            lines += [s.get("content", ""), ""]
    return "\n".join(lines)


def save_to_drive(job):
    folder = drive_dir()
    if not folder.is_dir():
        raise RuntimeError(f"구글 드라이브 폴더를 찾을 수 없습니다: {folder} (Google Drive 데스크톱 앱 실행 여부 확인)")
    topic = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", job.get("topic") or "writebase")  # 파일명 금지 문자 제거
    topic = re.sub(r"\s+", " ", topic).strip()[:50].strip(" .")
    base = f"{datetime.now():%Y-%m-%d_%H%M}_{topic or 'writebase'}"
    path = folder / f"{base}.md"
    n = 2
    while path.exists():  # 같은 이름이 있으면 덮어쓰지 않고 번호를 붙인다
        path = folder / f"{base}_{n}.md"
        n += 1
    path.write_text(build_markdown(job), encoding="utf-8")
    return path


# ---------- 글작성 메모지 → 구글 드라이브 writebetter 폴더 ----------
def memo_dir():
    return Path(os.getenv("MEMO_DIR", r"G:\내 드라이브\writebetter" if os.name == "nt" else Path.home() / "GoogleDrive" / "writebetter"))


def save_memo(title, body, job=None):
    folder = memo_dir()
    if not folder.is_dir():
        raise RuntimeError(f"구글 드라이브 writebetter 폴더를 찾을 수 없습니다: {folder} (Google Drive 데스크톱 앱 실행 여부 확인)")
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title)  # 파일명 금지 문자 제거
    name = re.sub(r"\s+", " ", name).strip()[:80].strip(" .") or "메모"
    path = folder / f"{name}.md"
    n = 2
    while path.exists():  # 같은 제목이 있으면 덮어쓰지 않고 번호를 붙인다
        path = folder / f"{name}_{n}.md"
        n += 1
    lines = [f"# {title}", "", f"- 작성: {datetime.now():%Y-%m-%d %H:%M}"]
    if job:
        r = job.get("result") or {}
        lines.append(f"- 참고 분석: {r.get('headline') or job.get('topic', '')}")
        if job.get("url"):
            lines.append(f"- 입력 기사: {job['url']}")
    lines += ["", body.rstrip(), ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
