@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv .build-venv || exit /b 1
.build-venv\Scripts\python.exe -m pip install -r requirements-build.txt || exit /b 1
echo Build environment prepared. No deployment performed.
