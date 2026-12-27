@echo off
setlocal
cd /d "%~dp0"
if not exist .build-venv\Scripts\python.exe (echo Run SETUP_BUILD.bat first & exit /b 1)
if exist dist\SokuMatchServer (echo Move existing server build first & exit /b 1)
.build-venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed --name SokuRankServer server_entry.py || exit /b 1
copy /y docs\PHASE27.md dist\SokuMatchServer\README.md || exit /b 1
.build-venv\Scripts\python.exe scripts\package_server.py dist\SokuMatchServer dist\SokuMatchServer-Windows-v0.27.0.zip || exit /b 1
