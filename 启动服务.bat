@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 请在浏览器打开 http://127.0.0.1:8765
echo 运行期间保留此窗口，按 Ctrl+C 停止服务。
where py >nul 2>nul
if not errorlevel 1 (
    py -3 server.py --port 8765
) else (
    python server.py --port 8765
)
pause
