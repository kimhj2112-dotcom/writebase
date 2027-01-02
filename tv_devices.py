"""같은 네트워크의 TV 찾기(SSDP) + 선택한 TV에 결과 화면 띄우기.

- 삼성 스마트 TV(Tizen), 예전 펌웨어: 원격제어 API(wss 8002)로 TV 브라우저에 /tv 주소를 연다.
  처음 한 번 TV 화면에 '허용' 창이 뜨고, 받은 토큰은 .tv-tokens.json 에 저장해 다음부터는 바로 연결.
- 삼성 스마트 TV, 최근 펌웨어(org.tizen.browser 없음): 주소 열기 명령을 무시하므로
  결과 화면을 이미지로 만들어 DLNA로 보낸다 (tv_screen.py). 페이지는 노트북에서 넘긴다.
- 그 밖의 TV·셋톱박스(LG, 크롬캐스트 등): 자동으로 열 수 없어 방법을 안내한다.
- 연결은 TV가 실제로 /tv 페이지를 열어 서버에 접속했는지까지 확인한다. 실패하면 원인별 해결 방법을 돌려준다.
"""
import asyncio
import base64
import ipaddress
import json
import re
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

import tv
import tv_screen

ROOT = Path(__file__).resolve().parent
TOKENS = ROOT / ".tv-tokens.json"
APP_NAME = base64.b64encode(b"WRITEBASE").decode()
SSDP_ADDR = ("239.255.255.250", 1900)
SEARCH_TARGETS = ["urn:dial-multiscreen-org:service:dial:1", "urn:schemas-upnp-org:device:MediaRenderer:1",
                  "urn:samsung.com:device:RemoteControlReceiver:1", "urn:lge-com:service:webos-second-screen:1", "ssdp:all"]
CONNECTS = {}  # 연결 작업 id -> 상태
SCREENS = {}   # 연결 작업 id -> {"shots": JPEG 목록, "control": TV 제어 주소, "fetched": {페이지: TV가 가져간 시각}}
_page_lock = threading.Lock()


class TvError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


# ---------------- 찾기 ----------------
def local_ipv4s():
    """TV와 같은 망일 수 있는 이 PC의 IPv4 (가상 어댑터·Tailscale 제외). PowerShell 없이 빠르게."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # 기본 경로의 주소 (패킷은 보내지 않음)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    out = []
    for ip in ips:
        a = ipaddress.ip_address(ip)
        if a.is_loopback or a.is_link_local or a in ipaddress.ip_network("100.64.0.0/10"):
            continue
        out.append(ip)
    return out


def _ssdp_search(local_ip, wait=3.0):
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.bind((local_ip, 0))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(local_ip))
        for _ in range(2):  # UDP라 한 번 더
            for st in SEARCH_TARGETS:
                msg = f'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: {st}\r\n\r\n'
                s.sendto(msg.encode(), SSDP_ADDR)
        s.settimeout(0.3)
        end = time.time() + wait
        while time.time() < end:
            try:
                data, addr = s.recvfrom(65535)
            except socket.timeout:
                continue
            text = data.decode("utf-8", "replace")
            loc = re.search(r"(?im)^location:\s*(\S+)", text)
            server = re.search(r"(?im)^server:\s*(.+)$", text)
            entry = found.setdefault(addr[0], {"locations": set(), "server": ""})
            if loc:
                entry["locations"].add(loc.group(1))
            if server:
                entry["server"] += " " + server.group(1).strip()
    except OSError:
        pass
    finally:
        s.close()
    return found


def _xml(tag, text):
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text or "", re.S)
    return m.group(1).strip() if m else ""


def _describe(ip, entry):
    names, makers, models = [], [], []
    for loc in entry["locations"]:
        try:
            x = requests.get(loc, timeout=2).text
        except requests.RequestException:
            continue
        names.append(_xml("friendlyName", x))
        makers.append(_xml("manufacturer", x))
        models.append(_xml("modelName", x))
    server = entry["server"]
    dev = {"ip": ip, "name": next((n for n in names if n), ""), "maker": next((m for m in makers if m), ""),
           "model": next((m for m in models if m), ""), "kind": "other"}
    # 삼성 TV: 원격제어 API가 응답하면 자동 연결 가능
    try:
        info = requests.get(f"http://{ip}:8001/api/v2/", timeout=2).json()
        d = info.get("device", {})
        dev.update(kind="samsung", name=d.get("name") or dev["name"], model=d.get("modelName") or dev["model"],
                   maker="Samsung", power=d.get("PowerState", "on"))
        return dev
    except (requests.RequestException, ValueError):
        pass
    low = f"{server} {dev['maker']} {dev['name']}".lower()
    if "chromecast" in low or any(":8008/" in l for l in entry["locations"]):
        dev["kind"] = "cast"
    elif "webos" in low or "lg electronics" in low or dev["maker"].lower().startswith("lg"):
        dev["kind"] = "lg"
    elif not (names or makers):
        return None  # 설명이 없는 기기(공유기 등)는 목록에서 뺀다
    if any(k in low for k in ("router", "gateway", "internetgatewaydevice", "nas", "printer")):
        return None
    return dev


def discover():
    ips = local_ipv4s()
    raw = {}
    with ThreadPoolExecutor(max_workers=max(1, len(ips))) as ex:
        for res in ex.map(_ssdp_search, ips):
            for ip, e in res.items():
                cur = raw.setdefault(ip, {"locations": set(), "server": ""})
                cur["locations"] |= e["locations"]
                cur["server"] += e["server"]
    for ip in ips:
        raw.pop(ip, None)  # 이 PC 자신
    with ThreadPoolExecutor(max_workers=8) as ex:
        devices = [d for d in ex.map(lambda kv: _describe(*kv), raw.items()) if d]
    order = {"samsung": 0, "lg": 1, "cast": 2, "other": 3}
    devices.sort(key=lambda d: (order[d["kind"]], d["name"]))
    now = time.time()
    for d in devices:
        seen = tv.VIEWERS.get(d["ip"])
        d["showing"] = bool(seen and now - seen < 10)  # 지금 이 TV가 결과 화면을 보고 있음
        d["auto"] = d["kind"] == "samsung"
    return {"devices": devices, "local_ips": ips}


# ---------------- 연결 ----------------
def _load_tokens():
    try:
        return json.loads(TOKENS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_token(key, token):
    tokens = _load_tokens()
    tokens[key] = token
    TOKENS.write_text(json.dumps(tokens, indent=1), encoding="utf-8")


async def _samsung_open(ip, url, token, set_stage):
    import aiohttp  # TV 연결 때만 필요 (서버 시작을 늦추지 않게)

    q = f"name={APP_NAME}" + (f"&token={token}" if token else "")
    ws_url = f"wss://{ip}:8002/api/v2/channels/samsung.remote.control?{q}"
    timeout = aiohttp.ClientTimeout(total=None, sock_connect=6)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            ws = await session.ws_connect(ws_url, ssl=False, heartbeat=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            raise TvError("unreachable", str(e))
        async with ws:
            set_stage("pairing")  # 토큰이 없거나 만료면 TV에 '허용' 창이 뜬다
            new_token = token
            deadline = time.time() + 45
            while True:
                left = deadline - time.time()
                if left <= 0:
                    raise TvError("pair_timeout")
                try:
                    msg = await ws.receive(timeout=left)
                except asyncio.TimeoutError:
                    raise TvError("pair_timeout")
                if msg.type != aiohttp.WSMsgType.TEXT:
                    raise TvError("denied" if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED) else "unreachable",
                                  f"연결이 닫힘 ({msg.type.name})")
                data = json.loads(msg.data)
                ev = data.get("event")
                if ev == "ms.channel.connect":
                    new_token = (data.get("data") or {}).get("token") or token
                    break
                if ev == "ms.channel.unauthorized":
                    raise TvError("denied")
                if ev == "ms.channel.timeOut":
                    raise TvError("pair_timeout")

            set_stage("launching")
            # 기본 브라우저(org.tizen.browser)를 주소와 함께 실행. 안 되는 모델은 삼성 인터넷 앱으로
            for app_id, action in (("org.tizen.browser", "NATIVE_LAUNCH"), ("3202010022079", "DEEP_LINK")):
                await ws.send_str(json.dumps({"method": "ms.channel.emit", "params": {
                    "event": "ed.apps.launch", "to": "host",
                    "data": {"appId": app_id, "action_type": action, "metaTag": url}}}))
                result = None
                end = time.time() + 6
                while time.time() < end:
                    try:
                        msg = await ws.receive(timeout=end - time.time())
                    except asyncio.TimeoutError:
                        break
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        break
                    d = json.loads(msg.data)
                    if d.get("event") == "ed.apps.launch":
                        result = d.get("data")
                        break
                if result in (None, 200, "200"):  # 응답이 없는 모델도 있어 일단 성공으로 보고 접속 여부로 확인
                    return new_token
            raise TvError("no_browser", f"앱 실행 응답: {result}")


def _wait_for_viewer(ip, since, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if tv.VIEWERS.get(ip, 0) > since:
            return True
        time.sleep(0.5)
    return False


def _pc_url_for(tv_ip):
    """TV와 같은 대역에 있는 이 PC 주소로 /tv 주소를 만든다."""
    ips = local_ipv4s()
    try:
        t = ipaddress.ip_address(tv_ip)
        for ip in ips:
            if t in ipaddress.ip_network(f"{ip}/24", strict=False):
                return f"http://{ip}:{tv.port()}/tv"
    except ValueError:
        pass
    return f"http://{ips[0]}:{tv.port()}/tv" if ips else None


def _has_url_browser(ip):
    """주소와 함께 열 수 있는 예전 브라우저 앱이 있는 TV인지."""
    try:
        return requests.get(f"http://{ip}:8001/api/v2/applications/org.tizen.browser", timeout=4).status_code == 200
    except requests.RequestException:
        return False


def _open_browser(ip, url, stage):
    since = time.time()
    key = f"samsung:{ip}"
    token = _load_tokens().get(key)
    new_token = asyncio.run(_samsung_open(ip, url, token, stage))
    if new_token and new_token != token:
        _save_token(key, new_token)
    stage("waiting_tv")
    if not _wait_for_viewer(ip, since):
        raise TvError("tv_cannot_reach")


def _send_page(cid, index):
    """index번째 페이지를 TV에 띄우고, TV가 실제로 이미지를 가져갔는지 확인한다."""
    job, screen = CONNECTS[cid], SCREENS[cid]
    since = time.time()
    url = job["url"].rsplit("/", 1)[0] + f"/tv/screen/{cid}/{index}.jpg"
    try:
        tv_screen.show_image(screen["control"], url)
    except (requests.RequestException, RuntimeError) as e:
        raise TvError("screen_failed", str(e))
    end = time.time() + 12
    while time.time() < end:
        if screen["fetched"].get(index, 0) >= since:
            job["page"] = index
            return
        time.sleep(0.2)
    raise TvError("tv_cannot_reach")


def _open_screen(cid, control, stage):
    stage("rendering")
    try:
        shots = tv_screen.render_pages(tv.port())
    except Exception as e:
        raise TvError("render_failed", str(e))
    for old in list(SCREENS)[:-2]:  # 이미지가 메모리에 쌓이지 않게 최근 것만
        SCREENS.pop(old, None)
    SCREENS[cid] = {"shots": shots, "control": control, "fetched": {}}
    CONNECTS[cid].update(mode="screen", page=0, pages=len(shots))
    stage("waiting_tv")
    with _page_lock:
        _send_page(cid, 0)


def screen_image(cid, index, remote_addr, fetched):
    screen = SCREENS.get(cid)
    if not screen or index >= len(screen["shots"]):
        return None
    if fetched and remote_addr == CONNECTS[cid]["device"].get("ip"):
        screen["fetched"][index] = time.time()
    return screen["shots"][index]


def turn_page(cid, delta):
    """노트북에서 TV 페이지 넘기기. 연결 작업 상태를 돌려준다."""
    job = CONNECTS.get(cid)
    if not job or cid not in SCREENS:
        return None
    with _page_lock:
        index = max(0, min(job["pages"] - 1, job["page"] + delta))
        try:
            if index != job["page"]:
                _send_page(cid, index)
        except TvError as e:
            return {**job, "status": "error", "error": explain(e.code, job, e.detail)}
    return job


def start_connect(device):
    cid = uuid.uuid4().hex[:10]
    CONNECTS[cid] = {"id": cid, "status": "running", "stage": "starting", "device": device, "error": None}
    threading.Thread(target=_run_connect, args=(cid,), daemon=True).start()
    return CONNECTS[cid]


def _run_connect(cid):
    job = CONNECTS[cid]
    dev = job["device"]
    ip = dev.get("ip", "")

    def stage(s):
        job["stage"] = s

    try:
        url = _pc_url_for(ip)
        if not url:
            raise TvError("no_network")
        job["url"] = url
        kind = dev.get("kind")
        if kind != "samsung":
            # 직접 입력한 IP라면 삼성 TV인지 한 번 더 확인
            try:
                requests.get(f"http://{ip}:8001/api/v2/", timeout=3).json()
                kind = "samsung"
            except requests.RequestException as e:
                if kind == "unknown":  # IP 직접 입력: 응답이 없으면 연결 불가로 안내
                    raise TvError("unreachable", str(e))
                raise TvError("manual_" + (kind if kind in ("lg", "cast") else "other"))
            except ValueError:
                raise TvError("manual_" + (kind if kind in ("lg", "cast") else "other"))
        if dev.get("power") and dev["power"] != "on":
            raise TvError("tv_off")
        if time.time() - tv.VIEWERS.get(ip, 0) < 10:
            pass  # TV가 이미 /tv 를 보고 있으면 화면이 알아서 바뀐다
        else:
            control = tv_screen.find_control(ip)
            if control and not _has_url_browser(ip):
                _open_screen(cid, control, stage)
            else:
                try:
                    _open_browser(ip, url, stage)
                except TvError as e:
                    if not control or e.code not in ("no_browser", "tv_cannot_reach"):
                        raise
                    _open_screen(cid, control, stage)
        job.update(status="done", stage="done")
    except TvError as e:
        job.update(status="error", error=explain(e.code, job, e.detail))
    except Exception as e:  # 예상 못 한 오류도 안내 형태로
        job.update(status="error", error=explain("unknown", job, str(e)))


def get_connect(cid):
    return CONNECTS.get(cid)


# ---------------- 오류 안내 ----------------
def explain(code, job, detail=""):
    dev = job.get("device", {})
    name = dev.get("name") or dev.get("ip", "TV")
    url = job.get("url") or "http://<노트북 IP>:5077/tv"
    blocked = False
    try:
        info = tv.info()
        blocked = not info["ready"]
    except Exception:
        pass
    allow = {"action": "allow", "label": "이 네트워크에서 TV 접속 허용"}
    mirror = {"action": "mirror", "label": "Windows 화면 미러링 열기 (Win+K)"}
    retry = {"action": "retry", "label": "다시 시도"}
    E = {
        "unreachable": ("TV에 연결할 수 없습니다", [
            "TV가 켜져 있는지 확인하세요 (대기 모드면 연결되지 않습니다).",
            "IP를 직접 입력했다면 TV 설정 › 일반 › 네트워크 › 네트워크 상태에서 IP 주소가 맞는지 확인하세요.",
            "노트북과 TV가 같은 와이파이·핫스팟에 연결돼 있는지 확인하세요.",
            "삼성 TV: 설정 › 일반 › 외부 기기 관리자 › 기기 연결 관리자 › '액세스 알림'이 켜져 있어야 합니다.",
        ], [retry, mirror]),
        "pair_timeout": ("TV에서 '허용'을 누르지 않았습니다", [
            f"{name} 화면에 'WRITEBASE 연결 허용' 창이 떴는지 확인하고, 리모컨으로 [허용]을 누르세요.",
            "창이 보이지 않으면 TV 화면을 켜 둔 채 [다시 시도]를 누르세요.",
        ], [retry]),
        "denied": ("TV가 연결을 거부했습니다", [
            "TV의 허용 창에서 [거부]를 눌렀거나, 이전에 거부한 기록이 남아 있습니다.",
            "삼성 TV: 설정 › 일반 › 외부 기기 관리자 › 기기 연결 관리자 › 기기 목록에서 'WRITEBASE'를 허용(또는 삭제)한 뒤 다시 시도하세요.",
        ], [retry]),
        "no_browser": ("TV에서 인터넷 앱을 열지 못했습니다", [
            "TV에서 '인터넷' 앱을 직접 열고 아래 주소를 입력하세요.",
            f"주소: {url}",
        ], [retry, mirror]),
        "tv_off": ("TV가 대기 모드입니다", ["리모컨으로 TV를 켠 뒤 [다시 시도]를 누르세요."], [retry]),
        "no_network": ("노트북이 네트워크에 연결돼 있지 않습니다", [
            "와이파이 또는 휴대폰 핫스팟에 연결한 뒤 다시 시도하세요."], [retry]),
        "tv_cannot_reach": ("TV가 노트북에서 결과 화면을 가져가지 못했습니다", (
            ["Windows가 지금 네트워크를 '공용'으로 분류해 방화벽이 TV 접속을 막고 있습니다. 아래 [이 네트워크에서 TV 접속 허용]을 누르고 관리자 승인 창에서 '예'를 누른 뒤 다시 시도하세요."]
            if blocked else [
                "휴대폰 핫스팟이라면, 핫스팟이 연결된 기기끼리의 통신을 막는 경우가 있습니다. 이때는 Win+K 화면 미러링을 쓰세요.",
                "TV 화면에 오류가 보이면 주소가 맞는지 확인하세요: " + url,
                "WRITEBASE 서버 창이 켜져 있는지 확인하세요.",
            ]), ([allow] if blocked else []) + [retry, mirror]),
        "render_failed": ("TV용 화면을 만들지 못했습니다", [
            "노트북에 크롬 또는 엣지가 설치돼 있는지 확인한 뒤 다시 시도하세요.",
            f"TV의 인터넷 앱에서 주소를 직접 열 수도 있습니다: {url}",
        ], [retry, mirror]),
        "screen_failed": ("TV가 화면을 받지 않았습니다", [
            "TV가 켜져 있는지 확인하고, 다른 앱을 쓰는 중이면 닫은 뒤 다시 시도하세요.",
            "TV에 접속 허용 창이 떠 있으면 리모컨으로 [허용]을 누르세요.",
        ], [retry, mirror]),
        "manual_lg": ("LG TV는 자동으로 열 수 없습니다", [
            "LG TV에서 '웹 브라우저' 앱을 열고 아래 주소를 입력하세요. 한 번 열어 두면 이후 전송은 자동으로 바뀝니다.",
            f"주소: {url}",
        ] + (["먼저 [이 네트워크에서 TV 접속 허용]이 필요합니다."] if blocked else []), ([allow] if blocked else []) + [mirror]),
        "manual_cast": ("크롬캐스트·셋톱박스는 브라우저의 '전송' 기능을 쓰세요", [
            "이 화면에서 브라우저 메뉴(⋯) › '기타 도구' › '미디어를 장치로 캐스트'(Edge) 또는 '전송'(Chrome)을 누르고 이 기기를 선택하세요.",
            "TV에 셋톱박스가 연결돼 있다면, TV 자체(삼성 TV)를 선택하는 편이 더 선명합니다.",
        ], [mirror]),
        "manual_other": ("이 기기는 웹 페이지를 열 수 없습니다", [
            "TV의 인터넷 앱에서 아래 주소를 직접 입력하거나, Win+K 화면 미러링을 쓰세요.",
            f"주소: {url}",
        ], [mirror]),
        "unknown": ("알 수 없는 오류가 났습니다", [
            "다시 시도해 보고, 계속되면 Win+K 화면 미러링을 쓰세요.",
        ], [retry, mirror]),
    }
    title, steps, actions = E.get(code, E["unknown"])
    return {"code": code, "title": title, "steps": steps, "actions": actions, "detail": detail[:300]}
