@echo off
rem Start ANI (Agentic Node Interface). Double-click this file. The first time it installs everything
rem (it asks once for administrator permission), then the chat opens. After that it just opens the chat.
if not exist "%LOCALAPPDATA%\ANI\ani-chat.cmd" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0support\install.ps1" %*
if not exist "%LOCALAPPDATA%\ANI\ani-chat.cmd" (echo. & echo The install did not finish. & pause & exit /b 1)
call "%LOCALAPPDATA%\ANI\ani-chat.cmd"
