@echo off
setlocal
cd /d "%~dp0"
if exist dist\SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip (
  echo Previous ZIP exists. Move the previous dist directory before rebuilding.
  pause
  exit /b 1
)
if not exist build-logs mkdir build-logs
if not exist .build-venv\Scripts\python.exe (
  echo Preparing local Python build environment. pip may download build dependencies.
  call SETUP_BUILD.bat > build-logs\setup-build.log 2>&1 || goto failed
)
call BUILD_WINDOWS.bat > build-logs\windows-build.log 2>&1
if errorlevel 1 goto failed
echo Build and extracted EXE self-test passed. No game executed; no external deployment.
echo Open dist\extracted-smoke.json, then extract the experimental ZIP to a new folder.
pause
exit /b 0
:failed
echo Local build failed. Check build-logs\setup-build.log or windows-build.log if present. Do not distribute this build.
pause
exit /b 1
