@echo off
setlocal
cd /d "%~dp0"
if not exist .build-venv\Scripts\python.exe (
  echo Run SETUP_BUILD.bat first. It installs build dependencies locally.
  exit /b 1
)
if /i "%VSCMD_ARG_TGT_ARCH%"=="x86" goto build
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" (echo Visual Studio Build Tools with C++ x86 and Windows SDK required. & exit /b 1)
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%i"
if not defined VSROOT (echo Visual Studio C++ tools not found. & exit /b 1)
call "%VSROOT%\VC\Auxiliary\Build\vcvarsall.bat" x86 || exit /b 1
:build
call BUILD_NATIVE_X86.bat || exit /b 1
call BUILD_RELEASE.bat || exit /b 1
echo Local Windows ZIP built. No publishing or upload.
