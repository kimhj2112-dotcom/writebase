"""글감 리서치 서버.

실행: python app.py  →  http://127.0.0.1:5077
"""
import os
import re
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_from_directory

ROOT = Path(__file__).resolve().parent


def load_env(path=ROOT / ".env"):
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

from collectors import gemini, meta_ai, naver  # noqa: E402
from collectors.article import fetch_article  # noqa: E402
from collectors.google_news import search_google_news  # noqa: E402
from synthesize import synthesize  # noqa: E402
import history  # noqa: E402
import report  # noqa: E402
import tv  # noqa: E402
import tv_devices  # noqa: E402

app = Flask(__name__, static_folder="static", static_url_path="")
JOBS = {}
STEPS = [
    ("article", "기사 원문"),
    ("google_news", "구글 뉴스"),
    ("naver", "네이버 검색"),
    ("youtube", "유튜브 (Gemini)"),
    ("comments", "공감 댓글"),
    ("social", "쓰레드·인스타 (Meta AI)"),
    ("synthesis", "Claude 정리"),
]


def sources_status():
    return {
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
        "naver_api": naver.has_keys(),
        "drive": report.drive_available(),
        "ego": meta_ai.is_configured(),
        "claude": bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("ANTHROPIC_PROFILE")),
    }


def topic_from_title(title):
    title = re.sub(r"\s*[\|\-–·:]\s*[^\|\-–·:]{1,20}$", "", title or "")  # 끝의 언론사명 제거
    title = re.sub(r"[\[\(【][^\]\)】]{0,15}[\]\)】]", " ", title)          # [단독], (종합) 등
    return re.sub(r"\s+", " ", title).strip()[:60]


def run_job(job_id, url, topic, social_text):
    job = JOBS[job_id]

    def step(key, status, msg="", count=None):
        job["steps"][key] = {"status": status, "message": msg, "count": count}

    collected = {}

    # 1) 기사 원문 (주제 추출을 위해 먼저)
    if url:
        step("article", "running")
        try:
            art = fetch_article(url)
            collected["article"] = [art]
            step("article", "done", art["title"], 1)
            topic = topic or topic_from_title(art["title"])
        except Exception as e:
            step("article", "error", f"원문을 가져오지 못했습니다: {e}")
    else:
        step("article", "skipped", "링크 없음")
    if not topic:
        job.update(status="error", error="주제를 정할 수 없습니다. 주제를 직접 입력해 주세요.")
        return
    job["topic"] = topic

    # 2) 나머지 수집기 병렬 실행
    def c_google():
        return search_google_news(topic)

    def c_naver():
        if naver.has_keys():
            return naver.search_naver(topic)
        if os.getenv("GEMINI_API_KEY"):
            return gemini.search_naver_via_gemini(topic)
        raise RuntimeError("NAVER_CLIENT_ID/SECRET 또는 GEMINI_API_KEY가 필요합니다.")

    def c_youtube():
        return gemini.search_youtube(topic)

    def c_social():
        manual = meta_ai.parse_manual(social_text)
        if meta_ai.is_configured():
            return manual + meta_ai.search_social(topic)
        if manual:
            return manual
        raise RuntimeError("Meta AI 미연결 (리눅스: claude CLI·크롬, 윈도우: .env의 EGO_CDP_URL — 또는 SNS 글 직접 붙여넣기)")

    tasks = {"google_news": c_google, "naver": c_naver, "youtube": c_youtube, "social": c_social}

    def run(key, fn):
        step(key, "running")
        try:
            res = fn()
            collected[key] = res
            step(key, "done", "", len(res))
        except Exception as e:
            collected[key] = []
            step(key, "error", str(e)[:300])

    with ThreadPoolExecutor(max_workers=len(tasks)) as ex:
        for f in [ex.submit(run, k, fn) for k, fn in tasks.items()]:
            f.result()

    # 3) 공감 댓글: 입력 링크 + 네이버 뉴스 검색 결과 중 네이버 기사
    step("comments", "running")
    targets = [url] if url and naver.naver_article_id(url) else []
    targets += [s["url"] for s in collected.get("naver", []) if naver.naver_article_id(s["url"])][:3]
    comments, errors = [], []
    for t in dict.fromkeys(targets):
        try:
            comments += naver.fetch_top_comments(t)
        except Exception as e:
            errors.append(str(e))
    comments.sort(key=lambda c: c.get("likes") or 0, reverse=True)
    collected["comments"] = comments[:20]
    if comments:
        step("comments", "done", "", len(collected["comments"]))
    elif not targets:
        step("comments", "skipped", "댓글을 가져올 네이버 기사 링크가 없습니다")
    else:
        step("comments", "done" if not errors else "error", "공감 댓글 없음" if not errors else errors[0][:200], 0)

    # 4) Claude 정리
    sources = []
    for key in ("article", "google_news", "naver", "youtube", "comments", "social"):
        sources += collected.get(key, [])
    for i, s in enumerate(sources, 1):
        s["id"] = f"S{i}"
    job["sources"] = sources
    if not sources:
        job.update(status="error", error="수집된 자료가 없습니다.")
        return
    step("synthesis", "running")
    try:
        job["result"] = synthesize(topic, sources)
        step("synthesis", "done")
        job["status"] = "done"
    except Exception as e:
        traceback.print_exc()
        step("synthesis", "error", str(e)[:300])
        job.update(status="partial", error=f"Claude 정리 실패: {e}")


@app.get("/")
def index():
    return send_from_directory(ROOT / "static", "index.html")


@app.get("/api/config")
def config():
    return jsonify(sources=sources_status(), steps=STEPS)


@app.post("/api/research")
def start():
    data = request.get_json(force=True) or {}
    url = (data.get("url") or "").strip()
    topic = (data.get("topic") or "").strip()
    if not url and not topic:
        return jsonify(error="기사 링크나 주제 중 하나는 입력해 주세요."), 400
    if url and not re.match(r"^https?://", url):
        return jsonify(error="링크는 http:// 또는 https:// 로 시작해야 합니다."), 400
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {
        "id": job_id, "status": "running", "topic": topic, "url": url, "created": time.time(),
        "steps": {k: {"status": "pending", "message": "", "count": None} for k, _ in STEPS},
        "sources": [], "result": None, "error": None,
    }
    threading.Thread(target=run_and_record, args=(job_id, url, topic, data.get("social_text", "")), daemon=True).start()
    return jsonify(id=job_id)


def run_and_record(job_id, url, topic, social_text):
    """작업 실행 후, 수집 자료가 하나라도 있으면 기록으로 보관."""
    job = JOBS[job_id]
    try:
        run_job(job_id, url, topic, social_text)
    except Exception as e:  # 예상 못 한 오류로 작업이 '진행 중'에 멈추지 않게
        traceback.print_exc()
        job.update(status="error", error=f"알 수 없는 오류: {e}")
    if job["status"] == "running":
        job["status"] = "error"
    if job.get("sources"):
        try:
            history.save(job)
        except OSError:
            traceback.print_exc()


def get_job(job_id):
    """메모리에 없으면 보관된 기록에서 불러온다 (서버 재시작 후에도 다시 보기)."""
    job = JOBS.get(job_id)
    if job is None:
        job = history.load(job_id)
        if job:
            JOBS[job_id] = job
    return job


@app.get("/api/research/<job_id>")
def status(job_id):
    job = get_job(job_id)
    if not job:
        return jsonify(error="작업을 찾을 수 없습니다."), 404
    return jsonify(job)


def lan_ip():
    """같은 와이파이의 다른 기기가 이 PC에 접속할 주소 (없으면 None). 실제로 패킷을 보내지 않는다."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


@app.get("/r/<job_id>")
def share_open(job_id):
    """공유 링크: /r/<id> → 결과 화면(/#<id>)으로."""
    if not history.ID_RE.match(job_id):
        return jsonify(error="잘못된 링크입니다."), 404
    return redirect(f"/#{job_id}")


@app.get("/api/research/<job_id>/link")
def share_link(job_id):
    job, err = _finished_job(job_id)
    if err:
        return err
    port = int(os.getenv("PORT", 5077))
    ip = lan_ip() if os.getenv("HOST", "0.0.0.0") != "127.0.0.1" else None
    return jsonify(
        local=f"http://127.0.0.1:{port}/r/{job_id}",
        lan=f"http://{ip}:{port}/r/{job_id}" if ip else None,
    )


@app.get("/api/history")
def history_list():
    return jsonify(items=history.summaries())


@app.delete("/api/history/<job_id>")
def history_delete(job_id):
    JOBS.pop(job_id, None)
    if not history.delete(job_id):
        return jsonify(error="기록을 찾을 수 없습니다."), 404
    return jsonify(ok=True)


def _finished_job(job_id):
    job = get_job(job_id)
    if not job:
        return None, (jsonify(error="작업을 찾을 수 없습니다."), 404)
    if job["status"] == "running":
        return None, (jsonify(error="아직 분석 중입니다."), 409)
    return job, None


@app.get("/api/research/<job_id>/markdown")
def markdown(job_id):
    job, err = _finished_job(job_id)
    if err:
        return err
    return report.build_markdown(job), 200, {"Content-Type": "text/markdown; charset=utf-8"}


@app.post("/api/research/<job_id>/save")
def save(job_id):
    job, err = _finished_job(job_id)
    if err:
        return err
    try:
        path = report.save_to_drive(job)
    except Exception as e:
        return jsonify(error=str(e)), 500
    job["saved_path"] = str(path)
    history.save(job)  # 목록에 '드라이브 저장됨' 표시
    return jsonify(path=str(path), name=path.name)


# ---------- 글작성 메모지 ----------
@app.post("/api/memo")
def memo_save():
    data = request.get_json(force=True) or {}
    title = (data.get("title") or "").strip()
    body = data.get("body") or ""
    if not title:
        return jsonify(error="제목을 입력해 주세요."), 400
    if not body.strip():
        return jsonify(error="본문을 입력해 주세요."), 400
    if len(title) > 200 or len(body) > 200_000:
        return jsonify(error="제목 또는 본문이 너무 깁니다."), 400
    job = get_job(data["job_id"]) if history.ID_RE.match(data.get("job_id") or "") else None
    try:
        path = report.save_memo(title, body, job)
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(path=str(path), name=path.name)


# ---------- TV로 전송 ----------
@app.get("/tv")
def tv_page():
    return send_from_directory(ROOT / "static", "tv.html")


@app.post("/api/tv/cast")
def tv_cast():
    job_id = (request.get_json(force=True) or {}).get("id", "")
    job, err = _finished_job(job_id)
    if err:
        return err
    return jsonify(tv.cast(job["id"]))


@app.get("/api/tv/state")
def tv_state():
    return jsonify(tv.state(request.remote_addr))


@app.get("/api/tv/info")
def tv_info():
    if not tv.is_local(request.remote_addr):
        return jsonify(error="이 PC에서만 볼 수 있습니다."), 403
    return jsonify(tv.info())


@app.post("/api/tv/setup")
def tv_setup():
    # 관리자 승인 창은 PC에서만 띄울 수 있게 (TV·다른 기기에서 호출 금지)
    if not tv.is_local(request.remote_addr):
        return jsonify(error="이 PC에서만 실행할 수 있습니다."), 403
    tv.run_setup()
    return jsonify(ok=True)


def _local_only():
    if not tv.is_local(request.remote_addr):
        return jsonify(error="이 PC에서만 실행할 수 있습니다."), 403
    return None


@app.get("/api/tv/devices")
def tv_devices_list():
    return _local_only() or jsonify(tv_devices.discover())


@app.post("/api/tv/connect")
def tv_connect():
    err = _local_only()
    if err:
        return err
    dev = (request.get_json(force=True) or {}).get("device") or {}
    if not re.match(r"^\d{1,3}(\.\d{1,3}){3}$", dev.get("ip", "")):
        return jsonify(error="TV IP 주소가 올바르지 않습니다 (예: 192.168.0.23)."), 400
    return jsonify(tv_devices.start_connect(dev))


@app.get("/api/tv/connect/<cid>")
def tv_connect_status(cid):
    job = tv_devices.get_connect(cid)
    return jsonify(job) if job else (jsonify(error="연결 작업을 찾을 수 없습니다."), 404)


@app.post("/api/tv/page")
def tv_page_turn():
    err = _local_only()
    if err:
        return err
    data = request.get_json(force=True) or {}
    job = tv_devices.turn_page(str(data.get("id", "")), 1 if data.get("delta") == 1 else -1)
    return jsonify(job) if job else (jsonify(error="TV 화면이 만료됐습니다. 다시 전송하세요."), 404)


@app.get("/tv/screen/<cid>/<int:index>.jpg")
def tv_screen_image(cid, index):
    # TV는 HEAD로 먼저 확인한 뒤 GET으로 가져간다
    shot = tv_devices.screen_image(cid, index, request.remote_addr, request.method == "GET")
    if shot is None:
        return "", 404
    return shot, 200, {"Content-Type": "image/jpeg", "transferMode.dlna.org": "Interactive",
                       "contentFeatures.dlna.org": tv_devices.tv_screen.DLNA_FEATURES}


@app.post("/api/tv/mirror")
def tv_mirror():
    err = _local_only()
    if err:
        return err
    tv.open_mirroring()
    return jsonify(ok=True)


def port_in_use(port):
    import socket
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    _port = int(os.getenv("PORT", 5077))
    if port_in_use(_port):
        # 예전 서버가 남아 있으면 브라우저가 그쪽으로 붙어 새 기능이 동작하지 않는다
        print(f"\n[중단] {_port} 포트에서 이미 다른 WRITEBASE 서버가 실행 중입니다.")
        print("       기존 'WRITEBASE server' 창(또는 python app.py 창)을 모두 닫은 뒤 다시 실행하세요.\n")
        raise SystemExit(1)
    # 0.0.0.0 = 같은 와이파이의 TV·휴대폰에서도 접속 가능. 이 PC에서만 쓰려면 .env에 HOST=127.0.0.1
    app.run(host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", 5077)), debug=False, threaded=True)
