@echo off
chcp 65001 >nul
cd /d "%~dp0"
title DLib K12 tool

rem Bộ chạy portable: ưu tiên Python đi kèm (thư mục python\), không cần cài gì.
rem Mở cho máy khác trong LAN: đổi HOST=0.0.0.0 VÀ đặt DLIB_ALLOW_REMOTE=1
set HOST=127.0.0.1
set PORT=8770
rem Bắt buộc: console Windows không tự in được 💎/tiếng Việt khi bị redirect ra file
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1

set "PY=%~dp0python\python.exe"
if exist "%PY%" (
  echo Dùng Python đi kèm: %PY%
) else (
  set "PY="
  where py >nul 2>nul && set "PY=py"
  if not defined PY where python >nul 2>nul && set "PY=python"
)

if not defined PY (
  echo.
  echo Không tìm thấy Python đi kèm lẫn Python hệ thống.
  echo - Bản portable: giải nén cả thư mục, đừng chỉ copy mỗi chay.bat.
  echo - Hoặc cài Python tại https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^)
  echo.
  pause
  exit /b 1
)

echo UI: http://127.0.0.1:%PORT%   ^(Ctrl+C để dừng^)
"%PY%" dlib_tool.py serve --host %HOST% --port %PORT%
pause