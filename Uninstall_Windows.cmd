@echo off
rem Double-click to remove ANI local chat (Podman itself stays).
powershell -NoProfile -ExecutionPolicy Bypass -NoExit -File "%~dp0uninstall.ps1"
