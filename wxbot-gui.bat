@echo off
REM Windows 管理界面：双击启动，自动开浏览器。
REM 用法： wxbot-gui.bat [start^|stop^|status]
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "PORT=%WXBOT_GUI_PORT%"
if "%PORT%"=="" set "PORT=36061"
set "URL=http://127.0.0.1:%PORT%/"

if /i "%~1"=="stop" goto stop
if /i "%~1"=="status" goto status

REM 已经有实例在跑就直接开浏览器，不重复起进程。
powershell -NoProfile -Command "try{(Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 '%URL%')|Out-Null;exit 0}catch{exit 1}" >nul 2>&1
if not errorlevel 1 (
  echo [=] 管理界面已在运行：%URL%
  start "" "%URL%"
  exit /b 0
)

REM 装了 .venv 就必须用它：install.bat 把依赖装在那边，用系统 python 会缺 PIL。
set "PY="
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY (
  where python >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  where py >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  echo [X] 找不到 python，请先安装 64 位 Python 3.10+ 并加入 PATH
  pause
  exit /b 1
)

echo [*] 启动管理界面…
REM 用 pythonw 可以不起黑框，但它没有 stdout；这里保留控制台窗口，
REM 方便第一次部署时看到报错。真正常驻后可以关掉这个窗口。
start "" /b %PY% "gui\server.py"

for /l %%i in (1,1,40) do (
  powershell -NoProfile -Command "try{(Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 '%URL%')|Out-Null;exit 0}catch{exit 1}" >nul 2>&1
  if not errorlevel 1 goto ready
  timeout /t 1 /nobreak >nul
)

echo [X] 启动失败，请手动运行： %PY% gui\server.py
pause
exit /b 1

:ready
echo [OK] %URL%
start "" "%URL%"
exit /b 0

:stop
REM 单引号字符串在 PowerShell 里没有转义，写 'gui\\server.py' 等于两个反斜杠，
REM 和真实命令行（一个反斜杠）永远对不上，stop 就成了空操作。
powershell -NoProfile -Command ^
  "Get-CimInstance Win32_Process | Where-Object { $_.Name -notmatch '^(powershell|pwsh)' -and $_.CommandLine -like '*gui\server.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
REM 命令行匹配不到时（例如被别的方式拉起、或路径带引号）按端口兜底，
REM 否则用户点了停止、端口还占着，再启动就报“已在运行”。
powershell -NoProfile -Command ^
  "$c=Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue; if($c){$c.OwningProcess | Sort-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }}" >nul 2>&1
echo [*] 管理界面已停
exit /b 0

:status
powershell -NoProfile -Command "try{(Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 '%URL%')|Out-Null;'GUI    : OK %URL%'}catch{'GUI    : 未运行'}"
powershell -NoProfile -Command "$p=Get-CimInstance Win32_Process | Where-Object { $_.Name -notmatch '^(powershell|pwsh)' -and $_.CommandLine -like '*wcferry_bridge.py*' } | Select-Object -First 1; if($p){'桥     : PID ' + $p.ProcessId}else{'桥     : 未运行'}"
powershell -NoProfile -Command "$p=Get-CimInstance Win32_Process | Where-Object { $_.Name -notmatch '^(powershell|pwsh)' -and $_.CommandLine -like '*bot.py*' } | Select-Object -First 1; if($p){'bot    : PID ' + $p.ProcessId}else{'bot    : 未运行'}"
exit /b 0
