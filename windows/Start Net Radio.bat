@echo off
rem yaesu-netradio: the bridge on this PC, with the radio's Digirig plugged into it. Installed by install.ps1.
rem Settings: settings.txt one folder up. Log: %LOCALAPPDATA%\yaesu-netradio\state\bridge.log
rem Close this window to stop it: the radio is un-keyed first.
title Net Radio
cd /d "%~dp0..\pi"
set PY=%~dp0..\..\python\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" -X utf8 -u "%~dp0start.py"
if errorlevel 1 pause
