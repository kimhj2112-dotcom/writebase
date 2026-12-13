"""TV로 전송: 같은 와이파이(집 공유기·휴대폰 핫스팟)에 있는 스마트 TV 브라우저에 결과를 띄운다.

흐름
- PC 화면에서 'TV로 전송' → 전송할 작업 id를 기억 (CAST)
- TV 브라우저는 http://<PC IP>:<PORT>/tv 를 한 번만 열어 두면 몇 초마다 CAST를 확인해 자동으로 바뀐다
- 새 네트워크(핫스팟 등)는 Windows가 '공용'으로 분류해 방화벽이 TV 접속을 막는다
  → 화면의 '이 네트워크 허용' 버튼이 관리자 승인(UAC)을 받아 tv-setup.ps1 을 실행
"""
import ipaddress
import json
import os
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RULE_NAME = "WRITEBASE 5077 (LAN)"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
VIRTUAL = ("tailscale", "vethernet", "vmware", "virtualbox", "loopback", "bluetooth", "zerotier", "hyper-v")

_lock = threading.Lock()
CAST = {"job_id": None, "ts": 0}
VIEWERS = {}          # TV(원격) IP -> 마지막 확인 시각
_net_cache = {"at": 0, "data": None}


def port():
    return int(os.getenv("PORT", 5077))


def cast(job_id):
    with _lock:
        CAST.update(job_id=job_id, ts=time.time())
        return dict(CAST)


def state(remote_addr):
    if remote_addr and not is_local(remote_addr):
        VIEWERS[remote_addr] = time.time()
    with _lock:
        return dict(CAST)


def is_local(addr):
    return addr in ("127.0.0.1", "::1", "localhost")


def _powershell(script, timeout=10):
    cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
    )
    return out.stdout.decode("utf-8", "replace").strip()


def networks():
    """TV가 접속할 수 있는 실제 네트워크(와이파이·유선)와 그 PC 주소. 10초 캐시."""
    if time.time() - _net_cache["at"] < 10 and _net_cache["data"] is not None:
        return _net_cache["data"]
    # Get-NetIPAddress는 이 PC에서 30초 가까이 걸려서, 주소는 .NET으로 바로 읽는다 (전체 약 3초)
    script = (
        "$ips = @{}; [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | ForEach-Object { "
        "$ips[$_.Name] = @($_.GetIPProperties().UnicastAddresses | Where-Object { $_.Address.AddressFamily -eq 'InterNetwork' } "
        "| ForEach-Object { $_.Address.ToString() }) }; "
        "Get-NetConnectionProfile | ForEach-Object { "
        "[pscustomobject]@{alias=$_.InterfaceAlias; name=$_.Name; category=[string]$_.NetworkCategory; ips=$ips[$_.InterfaceAlias]} "
        "} | ConvertTo-Json -Compress"
    )
    result = []
    try:
        raw = _powershell(script, timeout=20)
        items = json.loads(raw) if raw else []
        if isinstance(items, dict):
            items = [items]
    except Exception:
        items = []
    for it in items:
        alias = it.get("alias") or ""
        if any(v in alias.lower() for v in VIRTUAL):
            continue
        ips = it.get("ips") or []
        if isinstance(ips, str):
            ips = [ips]
        for ip in ips:
            try:
                a = ipaddress.ip_address(ip)
            except ValueError:
                continue
            if a.is_loopback or a.is_link_local or a in ipaddress.ip_network("100.64.0.0/10"):
                continue
            result.append({
                "alias": alias, "name": it.get("name") or "", "category": it.get("category") or "",
                "ip": ip, "url": f"http://{ip}:{port()}/tv",
            })
    _net_cache.update(at=time.time(), data=result)
    return result


def firewall_rule_exists():
    try:
        r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE_NAME}"],
                           capture_output=True, timeout=8, creationflags=NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return None


def info():
    nets = networks()
    now = time.time()
    viewers = [{"ip": ip, "ago": round(now - t)} for ip, t in VIEWERS.items() if now - t < 15]
    rule = firewall_rule_exists()
    return {
        "networks": nets,
        "rule": rule,
        # 개인 네트워크 + 허용 규칙이 있어야 TV가 들어올 수 있다
        "ready": bool(rule) and any(n["category"] == "Private" for n in nets),
        "viewers": viewers,
        "cast": dict(CAST),
    }


def run_setup():
    """관리자 승인 창(UAC)을 띄워 tv-setup.ps1 실행. 창은 PC 화면에 뜬다."""
    _net_cache["at"] = 0
    script = str(ROOT / "tv-setup.ps1")
    args = f"-NoProfile -ExecutionPolicy Bypass -File \"{script}\" -Port {port()}"
    ps = f"Start-Process powershell -Verb RunAs -ArgumentList '{args}'"
    subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], creationflags=NO_WINDOW)


def open_mirroring():
    """Windows '연결'(Win+K) 화면 미러링 패널을 연다."""
    try:
        os.startfile("ms-settings-connectabledevices:devicediscovery")
    except OSError:
        subprocess.Popen(["explorer.exe", "ms-settings-connectabledevices:devicediscovery"], creationflags=NO_WINDOW)
