@echo off
setlocal
cd /d "%~dp0"
set "EGO=C:\Program Files\Citro Labs\ego lite\Application\ego.exe"

rem 1) 작업용 ego 창 (전용 프로필, 디버깅 포트 9222). 이미 켜져 있으면 건너뜀
curl -s -m 2 -o nul http://127.0.0.1:9222/json/version
if errorlevel 1 (
    echo [1/2] 작업용 ego 창을 엽니다...
    start "" "%EGO%" --user-data-dir="%~dp0.ego-profile" --remote-debugging-port=9222 --no-first-run https://www.meta.ai/
) else (
    echo [1/2] 작업용 ego 창이 이미 열려 있습니다.
)

rem 2) WRITEBASE 서버 (포트 5077). 이미 실행 중이면 건너뜀 - 중복 실행 방지
curl -s -m 3 -o nul http://127.0.0.1:5077/api/config
if errorlevel 1 (
    echo [2/2] 서버를 시작합니다. 서버 창을 닫으면 서버가 꺼집니다.
    start "WRITEBASE server" cmd /k "set PYTHONIOENCODING=utf-8&& python app.py"
) else (
    echo [2/2] 서버가 이미 실행 중입니다.
)

rem 서버가 응답할 때까지 최대 3분 대기 후 사이트 열기
rem (PC가 바쁘거나 메모리가 부족하면 서버 준비에 1분 이상 걸릴 수 있음)
echo 서버가 준비되기를 기다립니다. PC 상태에 따라 1~2분 걸릴 수 있습니다...
for /l %%i in (1,1,90) do (
    curl -s -m 3 -o nul http://127.0.0.1:5077/api/config && goto ready
    ping -n 2 127.0.0.1 >nul
    call :progress %%i
)
echo.
echo 서버가 3분 안에 응답하지 않았습니다.
echo  - "WRITEBASE server" 창에 오류 메시지가 있는지 확인하세요.
echo  - "[중단] 이미 다른 WRITEBASE 서버가 실행 중" 이면: 열려 있는 서버 창을 모두 닫고 다시 실행하세요.
echo  - 창에 오류가 없으면 아직 준비 중입니다. 잠시 뒤 브라우저에서 http://127.0.0.1:5077 을 여세요.
pause
exit /b 1

:progress
set /a "r=%1 %% 10"
if "%r%"=="0" echo   ...%1번째 확인 중
exit /b 0

:ready
echo 준비 완료: http://127.0.0.1:5077
if not "%WB_NO_OPEN%"=="1" start "" http://127.0.0.1:5077/
ping -n 3 127.0.0.1 >nul
