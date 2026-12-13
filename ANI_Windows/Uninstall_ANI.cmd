@echo off
rem Remove ANI (Agentic Node Interface), including its memory of your chats. Double-click this file. Podman itself stays.
powershell -NoProfile -ExecutionPolicy Bypass -NoExit -File "%~dp0support\uninstall.ps1"
