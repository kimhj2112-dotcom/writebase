"""결과 화면을 TV용 이미지(1920x1080)로 만들어 DLNA로 보낸다.

최근 펌웨어의 삼성 TV는 '이 주소로 인터넷 앱 열기' 명령을 무시한다. 그래도 미디어 수신(DLNA MediaRenderer)은
되므로, /tv 화면을 페이지별 JPEG로 찍어 TV에 띄우고 노트북에서 페이지를 넘긴다.
"""
import re
import threading
import time
from concurrent.futures import Future
from urllib.parse import urljoin
from xml.sax.saxutils import escape

import requests

AVT = "urn:schemas-upnp-org:service:AVTransport:1"
DLNA_FEATURES = "DLNA.ORG_PN=JPEG_LRG;DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=00D00000000000000000000000000000"

# 글줄이 잘리지 않게 문단 경계에서 페이지를 나눈다 (한 문단이 화면보다 길 때만 그냥 자른다)
_PAGINATE = """() => {
  const TOP = 40, USABLE = 960;
  document.querySelector('.bar').style.display = 'none';
  const main = document.getElementById('main');
  const end = Math.ceil(main.lastElementChild.getBoundingClientRect().bottom + scrollY);
  const cuts = [...main.querySelectorAll('h1,h2,h3,p,li,.version,.row,.conflict')]
    .filter(e => !/^H[23]$/.test(e.tagName))   // 제목만 페이지 끝에 남지 않게
    .map(e => Math.ceil(e.getBoundingClientRect().bottom + scrollY) + 2).concat(end).sort((a, b) => a - b);
  const pages = [];
  let y = 0;
  while (y < end) {
    const fit = cuts.filter(c => c > y + 200 && c <= y + USABLE);
    const next = end <= y + USABLE ? end : (fit.length ? fit[fit.length - 1] : y + USABLE);
    pages.push([y, next]);
    y = next;
  }
  main.style.paddingBottom = '1200px';
  const mk = css => { const d = document.createElement('div'); d.style.cssText = 'position:fixed;left:0;right:0;background:#fff;' + css; document.body.appendChild(d); return d; };
  const head = mk('top:0;height:' + TOP + 'px;');
  const foot = mk('bottom:0;text-align:right;');
  const label = document.createElement('div');
  label.style.cssText = 'position:absolute;right:64px;bottom:22px;font:600 22px monospace;color:#666';
  foot.appendChild(label);
  window.__show = i => {
    const [a, b] = pages[i];
    const pad = a === 0 ? 0 : TOP;
    window.scrollTo(0, a - pad);
    head.style.display = pad ? 'block' : 'none';
    foot.style.top = (pad + b - a) + 'px';
    label.textContent = 'WRITEBASE  ' + (i + 1) + ' / ' + pages.length;
  };
  return pages.length;
}"""


def render_pages(port):
    """지금 전송 대기 중인 결과(/tv)를 JPEG 목록으로.

    크롬이 닫히는 데 30초 넘게 걸리는 PC가 있어, 이미지가 나오면 바로 돌려주고 닫기는 뒤에서 한다.
    """
    done = Future()

    def work():
        try:
            _render(port, done)
        except Exception as e:
            if not done.done():
                done.set_exception(e)

    threading.Thread(target=work, daemon=True).start()
    return done.result(timeout=90)


def _render(port, done):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = None
        for channel in ("chrome", "msedge", None):
            try:
                browser = p.chromium.launch(channel=channel, headless=True)
                break
            except Exception as e:
                error = e
        if not browser:
            raise error
        try:
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{port}/tv", wait_until="domcontentloaded", timeout=20000)
            page.wait_for_selector("main h2", timeout=15000)
            page.evaluate("() => Promise.race([document.fonts.ready.then(() => 1), new Promise(r => setTimeout(r, 4000))])")
            shots = []
            for i in range(page.evaluate(_PAGINATE)):
                page.evaluate("i => window.__show(i)", i)
                shots.append(page.screenshot(type="jpeg", quality=90))
            done.set_result(shots)
        finally:
            browser.close()


def find_control(ip):
    """TV의 AVTransport 제어 주소. 없으면 None."""
    base = f"http://{ip}:9197/dmr"
    try:
        xml = requests.get(base, timeout=4).text
    except requests.RequestException:
        return None
    for svc in re.findall(r"<service>(.*?)</service>", xml, re.S):
        if AVT in svc:
            m = re.search(r"<controlURL>\s*(.*?)\s*</controlURL>", svc, re.S)
            return urljoin(base, m.group(1)) if m else None
    return None


def _soap(control, action, args):
    body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
        f'<s:Body><u:{action} xmlns:u="{AVT}"><InstanceID>0</InstanceID>{args}</u:{action}></s:Body></s:Envelope>')
    r = requests.post(control, data=body.encode("utf-8"), timeout=12, headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPAction": f'"{AVT}#{action}"'})
    if r.status_code != 200:
        m = re.search(r"<errorDescription>(.*?)</errorDescription>", r.text, re.S)
        raise RuntimeError(f"{action} {r.status_code} {m.group(1) if m else ''}".strip())
    return r.text


def show_image(control, url):
    didl = (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/"><item id="0" parentID="-1" restricted="1">'
        '<dc:title>WRITEBASE</dc:title><upnp:class>object.item.imageItem.photo</upnp:class>'
        f'<res protocolInfo="http-get:*:image/jpeg:{DLNA_FEATURES}">{escape(url)}</res></item></DIDL-Lite>')
    _soap(control, "SetAVTransportURI",
          f"<CurrentURI>{escape(url)}</CurrentURI><CurrentURIMetaData>{escape(didl)}</CurrentURIMetaData>")
    for attempt in range(3):  # 주소를 받은 직후에는 아직 재생할 수 없다고 답하는 때가 있다
        try:
            _soap(control, "Play", "<Speed>1</Speed>")
            return
        except RuntimeError:
            if attempt == 2:
                raise
            time.sleep(1)


def transport_state(control):
    m = re.search(r"<CurrentTransportState>(.*?)<", _soap(control, "GetTransportInfo", ""))
    return m.group(1) if m else ""
