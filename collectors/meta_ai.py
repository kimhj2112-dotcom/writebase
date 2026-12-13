"""ego 브라우저 → Meta AI(meta.ai)로 쓰레드·인스타그램 글 검색.

ego 브라우저(크로미움 계열)를 원격 디버깅 포트로 띄워 두면 Playwright가 그 창에 붙어
로그인된 meta.ai 세션을 그대로 사용한다.

  예) "C:\\경로\\ego.exe" --remote-debugging-port=9222
  .env: EGO_CDP_URL=http://127.0.0.1:9222

EGO_CDP_URL이 없으면 EGO_BROWSER_PATH(실행 파일) + 전용 프로필로 직접 실행한다.
처음 한 번은 열린 창에서 meta.ai에 로그인해야 한다.
"""
import json
import os
import re
import time
from pathlib import Path

import requests

from .common import clean, item

META_URL = os.getenv("META_AI_URL", "https://www.meta.ai/")
PROFILE_DIR = Path(__file__).resolve().parent.parent / ".ego-profile"
INPUT_SELECTORS = [
    "input[placeholder*='Meta AI']",
    "textarea",
    "div[contenteditable='true'][role='textbox']",
    "div[contenteditable='true']",
]


def _cdp_alive(cdp):
    try:
        return requests.get(cdp.rstrip("/") + "/json/version", timeout=1.5).ok
    except requests.RequestException:
        return False


def is_configured():
    """CDP 주소가 실제로 응답하거나, 실행 파일 경로가 존재할 때만 True."""
    cdp = os.getenv("EGO_CDP_URL")
    if cdp and _cdp_alive(cdp):
        return True
    path = os.getenv("EGO_BROWSER_PATH")
    return bool(path and Path(path).exists())


def _prompt(topic):
    return (
        f"Threads(threads.net)와 Instagram에서 '{topic}'에 대해 사람들이 올린 게시물을 웹 검색으로 찾아줘. "
        "게시물마다 플랫폼, 작성자, 게시물 URL, 글에 적힌 사실·주장 요약을 적어줘. "
        "실제로 찾은 게시물만 쓰고 지어내지 마. 찾지 못했으면 빈 배열을 줘. "
        '다른 말 없이 JSON 배열로만 답해: [{"platform": "threads"|"instagram", "author": "", '
        '"url": "", "summary": ""}]'
    )


def _read_answer(page, prompt, timeout=150):
    """응답 속 JSON 배열이 나오고 더 이상 바뀌지 않을 때까지 기다린 뒤 게시물 목록을 반환."""
    deadline = time.time() + timeout
    last, stable = None, 0
    while time.time() < deadline:
        time.sleep(2)
        _check_gate(page)
        body = page.inner_text("body").replace(prompt, "")  # 입력한 프롬프트 에코 제거
        posts = _parse(body)
        # JSON 배열이 나왔고 3회 연속(약 6초) 변화가 없으면 응답 완료로 본다
        if posts is not None and body == last:
            stable += 1
            if stable >= 3:
                return posts
        else:
            stable = 0
        last = body
    raise RuntimeError("Meta AI 응답을 시간 안에 받지 못했습니다. ego 창에서 meta.ai 상태를 확인하세요.")


GATE_TEXTS = ("생년월일을 입력", "Enter your birthday", "로그인하여 계속", "Log in to continue")


def _check_gate(page):
    """첫 사용 동의(생년월일·약관) 또는 로그인 창이 떠 있으면 중단."""
    for t in GATE_TEXTS:
        if page.get_by_text(t).count():
            raise RuntimeError(
                "meta.ai 첫 사용 설정이 필요합니다. 작업용 ego 창에서 meta.ai를 열고 "
                "생년월일 입력·약관 동의(또는 로그인)를 한 번 해 주세요."
            )


def _parse(text):
    """응답 속 JSON 배열. 빈 배열([])도 유효한 답(찾은 게시물 없음). 없으면 None."""
    for m in re.finditer(r"\[\s*(?:\{.*?\}\s*)?\]", text, re.S):
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(data, list) and all(isinstance(d, dict) for d in data):
            return data
    return None


def search_social(topic):
    if not is_configured():
        raise RuntimeError("ego 브라우저 연결 정보(EGO_CDP_URL 또는 EGO_BROWSER_PATH)가 없습니다.")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        cdp = os.getenv("EGO_CDP_URL")
        if cdp and _cdp_alive(cdp):
            browser = p.chromium.connect_over_cdp(cdp)
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            close = lambda: page.close()  # 사용자의 브라우저는 닫지 않음
        else:
            ctx = p.chromium.launch_persistent_context(
                str(PROFILE_DIR), executable_path=os.environ["EGO_BROWSER_PATH"], headless=False
            )
            close = ctx.close
        page = ctx.new_page()
        try:
            page.goto(META_URL, wait_until="domcontentloaded", timeout=60000)
            box = None
            for sel in INPUT_SELECTORS:
                try:
                    page.wait_for_selector(sel, timeout=15000)
                    box = page.locator(sel).last
                    break
                except Exception:
                    continue
            if box is None:
                raise RuntimeError("meta.ai 입력창을 찾지 못했습니다. ego 브라우저에서 meta.ai 로그인 상태를 확인하세요.")
            prompt = _prompt(topic)
            box.click()
            page.keyboard.insert_text(prompt)
            page.keyboard.press("Enter")
            posts = _read_answer(page, prompt)
        finally:
            close()

    out = []
    for p_ in posts:
        platform = (p_.get("platform") or "").lower()
        src = "instagram" if "insta" in platform else "threads"
        summary = clean(p_.get("summary", ""), 600)
        if summary:
            out.append(item(src, f"{p_.get('author', '')} · {summary[:50]}", p_.get("url", ""), summary, press=p_.get("author", "")))
    return out


def parse_manual(text):
    """사용자가 직접 붙여넣은 쓰레드/인스타 글. 빈 줄로 게시물 구분."""
    out = []
    for block in re.split(r"\n\s*\n", text or ""):
        block = block.strip()
        if not block:
            continue
        url = (re.search(r"https?://\S+", block) or [""])[0]
        src = "instagram" if "instagram.com" in url else "threads"
        body = clean(block.replace(url, ""), 1000)
        out.append(item(src, body[:60], url, body, manual=True))
    return out
