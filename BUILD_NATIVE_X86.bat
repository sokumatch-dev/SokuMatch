@echo off
setlocal
cd /d "%~dp0"
where cl >nul 2>nul || (echo x86 Visual Studio tools required. & exit /b 1)
if /i not "%VSCMD_ARG_TGT_ARCH%"=="x86" (echo x86 compiler required. & exit /b 1)
if not exist .build-venv\Scripts\python.exe (echo Run SETUP_BUILD.bat first. & exit /b 1)
.build-venv\Scripts\python.exe scripts\gen_version_header.py || exit /b 1
if not exist build mkdir build
set "STAGE=build\native-stage-%RANDOM%-%RANDOM%"
mkdir "%STAGE%" || exit /b 1
cl /nologo /std:c++17 /utf-8 /EHsc /O2 /MT /Fo:"%STAGE%\\" /Fe:"%STAGE%\test_menu_ownership.exe" native\test_menu_ownership.cpp || exit /b 1
"%STAGE%\test_menu_ownership.exe" || exit /b 1
cl /nologo /std:c++17 /utf-8 /EHsc /O2 /MT /Fo:"%STAGE%\\" /Fe:"%STAGE%\test_status_snapshot.exe" native\test_status_snapshot.cpp || exit /b 1
cl /nologo /std:c++17 /utf-8 /EHsc /O2 /MT /Fo:"%STAGE%\\" /Fe:"%STAGE%\test_match_view.exe" native\test_match_view.cpp || exit /b 1
"%STAGE%\test_match_view.exe" || exit /b 1
cl /nologo /std:c++17 /utf-8 /EHsc /O2 /MT /Fo:"%STAGE%\\" /Fe:"%STAGE%\test_ranked111.exe" native\test_ranked111.cpp || exit /b 1
"%STAGE%\test_ranked111.exe" || exit /b 1
"%STAGE%\test_status_snapshot.exe" || exit /b 1
cl /nologo /std:c++17 /utf-8 /EHsc /O2 /MT /LD /Fo:"%STAGE%\\" /Fe:"%STAGE%\d3d9.dll" native\d3d9.cpp native\overlay.cpp native\connect_adapter.cpp /link /DEF:native\d3d9.def user32.lib gdi32.lib /MACHINE:X86 || exit /b 1
cl /nologo /std:c++17 /utf-8 /EHsc /O2 /MT /LD /Fo:"%STAGE%\\" /Fe:"%STAGE%\SokuRankModule.dll" native\swrstoys_module.cpp native\overlay.cpp native\connect_adapter.cpp /link /DEF:native\swrstoys_module.def user32.lib gdi32.lib /MACHINE:X86 || exit /b 1
.build-venv\Scripts\python.exe scripts\verify_native.py "%STAGE%" || exit /b 1
copy /y "%STAGE%\d3d9.dll" build\d3d9.dll || exit /b 1
copy /y "%STAGE%\SokuRankModule.dll" build\SokuRankModule.dll || exit /b 1
echo Native build verified. Real game execution remains untested.
