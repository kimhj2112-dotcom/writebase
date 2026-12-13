# WRITEBASE - 지금 연결된 와이파이(집 공유기, 휴대폰 핫스팟)에서 TV 접속 허용. 관리자 권한으로 실행됨.
# Windows는 처음 연결한 네트워크를 '공용'으로 두고 외부 접속을 막는다.
# 이 스크립트는 (1) 지금 연결된 와이파이/유선 네트워크를 '개인'으로 바꾸고
#               (2) 개인 네트워크에서만 이 포트를 여는 방화벽 규칙을 (없으면) 만든다.
# Windows는 네트워크마다 설정을 기억하므로 같은 핫스팟은 한 번만 하면 된다.
# 카페·공용 와이파이에 연결된 상태에서는 실행하지 마세요.
param([int]$Port = 5077)

$virtual = 'Tailscale|vEthernet|VMware|VirtualBox|Loopback|Bluetooth|ZeroTier|Hyper-V'
$rule = "WRITEBASE $Port (LAN)"
try {
    Get-NetConnectionProfile |
        Where-Object { $_.InterfaceAlias -notmatch $virtual -and $_.NetworkCategory -eq 'Public' } |
        ForEach-Object {
            Set-NetConnectionProfile -InterfaceIndex $_.InterfaceIndex -NetworkCategory Private
            Write-Host "개인 네트워크로 변경: $($_.Name) ($($_.InterfaceAlias))"
        }
    if (-not (Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $Port -Profile Private -Action Allow | Out-Null
        Write-Host "방화벽 규칙 추가: $rule (개인 네트워크만)"
    }
    Write-Host "완료. 이 창은 3초 뒤 닫힙니다."
    Start-Sleep 3
} catch {
    Write-Host "실패: $($_.Exception.Message)"
    Read-Host "Enter를 누르면 닫힙니다"
}
