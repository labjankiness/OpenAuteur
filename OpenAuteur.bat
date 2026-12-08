@echo off
rem Double-click to start OpenAuteur (extra arguments go to launch.py).
title OpenAuteur
set "PY=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0launch.py" %*
if errorlevel 1 pause
