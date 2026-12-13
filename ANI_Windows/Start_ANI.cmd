@echo off
rem Start ANI (Agentic Node Interface). Double-click this file. The first time it installs everything
rem (it asks once for administrator permission), then the chat opens. After that it just opens the chat.
rem ani-chat.ps1 is missing on an install from before ANI had a memory: then the install runs again.
if not exist "%LOCALAPPDATA%\ANI\ani-chat.ps1" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0support\install.ps1" %*
if not exist "%LOCALAPPDATA%\ANI\ani-chat.ps1" (echo. & echo The install did not finish. & pause & exit /b 1)
call "%LOCALAPPDATA%\ANI\ani-chat.cmd"
