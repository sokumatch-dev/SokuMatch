@echo off
setlocal
cd /d "%~dp0"
if not exist build\d3d9.dll (echo First run BUILD_NATIVE_X86.bat & exit /b 1)
if not exist build\SokuRankModule.dll (echo First run BUILD_NATIVE_X86.bat & exit /b 1)
if not exist .build-venv\Scripts\python.exe (echo Run SETUP_BUILD.bat first & exit /b 1)
if exist dist\SokuMatch (echo Existing dist\SokuMatch folder; move it before rebuilding. & exit /b 1)
if exist dist\SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip (echo Existing ZIP; move it before rebuilding. & exit /b 1)
.build-venv\Scripts\python.exe scripts\verify_native.py build || exit /b 1
.build-venv\Scripts\python.exe -c "from sokurank.release_trust import RELEASE_PUBLIC_KEY; import base64; assert len(base64.b64decode(RELEASE_PUBLIC_KEY,validate=True))==32" || exit /b 1
.build-venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed --name SokuMatch --add-data "vendor\giuroll;vendor\giuroll" launcher_entry.py || exit /b 1
mkdir dist\SokuMatch\build
copy /y build\d3d9.dll dist\SokuMatch\build\d3d9.dll || exit /b 1
copy /y build\SokuRankModule.dll dist\SokuMatch\build\SokuRankModule.dll || exit /b 1
mkdir dist\SokuMatch\licenses
copy /y docs\TENSOKUKAN_LICENSE.txt dist\SokuMatch\licenses\ || exit /b 1
copy /y docs\INGAMEHOSTLIST_LICENSE.txt dist\SokuMatch\licenses\ || exit /b 1
copy /y vendor\giuroll\LICENSE-giuroll.txt dist\SokuMatch\licenses\ || exit /b 1
copy /y docs\SOKULIB_LICENSE.txt dist\SokuMatch\licenses\ || exit /b 1
copy /y docs\SOKULOBBIES_LICENSE.txt dist\SokuMatch\licenses\ || exit /b 1
copy /y LICENSE dist\SokuMatch\licenses\SokuMatch-MIT.txt || exit /b 1
.build-venv\Scripts\python.exe scripts\organize_release.py dist\SokuMatch || exit /b 1
start "" /wait dist\SokuMatch\SokuMatch.exe --self-test "%CD%\dist\SokuMatch\build\build-self-test.json" || exit /b 1
.build-venv\Scripts\python.exe scripts\package_release.py dist\SokuMatch dist\SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip || exit /b 1
.build-venv\Scripts\python.exe scripts\check_extracted.py dist\SokuMatch-Windows-EXPERIMENTAL-v1.0.7.zip dist\extracted-smoke.json || exit /b 1
echo Experimental ZIP, checksum and fresh extracted self-test created locally.
