@echo off
rem Double-click: installs ANI local chat the first time (asks once for administrator permission), then opens the chat.
if not exist "%LOCALAPPDATA%\ani-thalamus\ani-chat.cmd" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if not exist "%LOCALAPPDATA%\ani-thalamus\ani-chat.cmd" (echo Install did not finish. & pause & exit /b 1)
call "%LOCALAPPDATA%\ani-thalamus\ani-chat.cmd"
