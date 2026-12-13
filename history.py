"""분석 기록 보관: 끝난 작업을 history/<id>.json 으로 저장하고 목록·불러오기·삭제."""
import json
import re
from pathlib import Path

HISTORY_DIR = Path(__file__).resolve().parent / "history"
ID_RE = re.compile(r"^[0-9a-f]{12}$")
FIELDS = ("id", "created", "topic", "url", "status", "steps", "sources", "result", "error", "saved_path")


def _path(job_id):
    if not ID_RE.match(job_id or ""):  # 경로 조작 방지
        return None
    return HISTORY_DIR / f"{job_id}.json"


def save(job):
    HISTORY_DIR.mkdir(exist_ok=True)
    path = _path(job["id"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: job.get(k) for k in FIELDS}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # 쓰는 도중 꺼져도 기존 파일이 깨지지 않게


def load(job_id):
    path = _path(job_id)
    if not path or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def delete(job_id):
    path = _path(job_id)
    if path and path.exists():
        path.unlink()
        return True
    return False


def summaries():
    out = []
    for p in HISTORY_DIR.glob("*.json") if HISTORY_DIR.exists() else []:
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        r = j.get("result") or {}
        out.append({
            "id": j["id"],
            "created": j.get("created"),
            "topic": j.get("topic"),
            "headline": r.get("headline") or j.get("topic"),
            "url": j.get("url"),
            "status": j.get("status"),
            "sources": len(j.get("sources") or []),
            "rows": len(r.get("rows") or []),
            "conflicts": len(r.get("conflicts") or []),
            "saved_path": j.get("saved_path"),
        })
    out.sort(key=lambda x: x["created"] or 0, reverse=True)
    return out
