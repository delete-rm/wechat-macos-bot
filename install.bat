@echo off
REM Windows 一键安装：建 venv、装依赖、生成配置、体检。
REM 用法： install.bat  （双击或命令行）
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo.
echo 微信机器人安装（Windows）
echo ----------------------------------------

set "PY=python"
where python >nul 2>&1
if errorlevel 1 (
  echo   fail 找不到 python，先装 64 位 Python 3.10+ 并勾选 Add to PATH
  pause
  exit /b 1
)
for /f "delims=" %%v in ('python -c "import sys;print('%%d.%%d'%%sys.version_info[:2])"') do set "PYVER=%%v"
echo   ok   python %PYVER%

if not exist .venv (
  echo [*] 创建虚拟环境 .venv
  python -m venv .venv
  if errorlevel 1 (
    echo   fail venv 创建失败
    pause
    exit /b 1
  )
)
call .venv\Scripts\activate.bat

echo [*] 安装依赖
python -m pip install --quiet --upgrade pip
REM frida 在 requirements.txt 里已用环境标记限定为 macOS，这里直接装全部即可。
python -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo   fail 依赖安装失败（网络？）
  pause
  exit /b 1
)
echo   ok   requirements

REM wcferry 只能用微信 3.9.12.51（32 位）。装错版本不会报错，
REM 只会「能登录、收不到消息」，所以这里单独提示。
if not exist bot_config.json (
  copy bot_config.example.json bot_config.json >nul
  echo   ok   bot_config.json（请填 api_base / api_key / model）
)

echo [*] 检查微信版本
powershell -NoProfile -Command ^
  "$p=@($env:ProgramFiles+'\Tencent\WeChat\WeChat.exe',${env:ProgramFiles(x86)}+'\Tencent\WeChat\WeChat.exe') | Where-Object {Test-Path $_} | Select-Object -First 1; if($p){(Get-Item $p).VersionInfo.FileVersion}else{'NOTFOUND'}" > "%TEMP%\wxver.txt" 2>nul
set /p WXVER=<"%TEMP%\wxver.txt"
if "%WXVER%"=="NOTFOUND" (
  echo   warn 没找到微信；需要 3.9.12.51 32 位
) else (
  echo   ok   微信 %WXVER%
  echo %WXVER% | findstr /b "3.9.12.51" >nul
  if errorlevel 1 echo   warn wcferry 只支持 3.9.12.51，当前版本可能收不到消息
)

echo.
echo [*] 安装 wcferry（可跳过：只装依赖不跑 Windows 链路）
choice /c YN /m "现在安装 wcferry 吗"
if errorlevel 2 goto skip
python -m pip install wcferry
if errorlevel 1 (
  echo   fail wcferry 安装失败
) else (
  echo   ok   wcferry
)
:skip

echo.
echo [*] 体检
python botctl.py doctor
echo.
echo 装好了。下一步：
echo   python botctl.py start
echo   双击 wxbot-gui.bat 打开管理界面
pause
