@echo off
setlocal
cd /d "%~dp0"
echo Phase 22: build and launch a local experimental Windows client.
echo The game is NOT included. You will select your own th123.exe.
echo No publishing, deployment, or automatic account login.
if not exist dist\SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip (
    if not exist build-logs mkdir build-logs
    if not exist .build-venv\Scripts\python.exe (
        echo Preparing local Python dependencies...
        call SETUP_BUILD.bat > build-logs\setup-build.log 2>&1 || goto failed
    )
    echo Compiling. See build-logs\windows-build.log for progress.
    call BUILD_WINDOWS.bat > build-logs\windows-build.log 2>&1 || goto failed
)
if not exist .build-venv\Scripts\python.exe goto failed
.build-venv\Scripts\python.exe scripts\start_local_trial.py dist\SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip dist\extracted-smoke.json local-trials || goto failed
echo See the launcher. Use Windows trial / diagnostics to save a private report.
pause
exit /b 0
:failed
echo Build or verified trial launch failed.
echo Check build-logs and dist\extracted-smoke.json. If a previous failed ZIP exists, move dist aside before rebuilding.
pause
exit /b 1
