@echo off
cd /d "%~dp0"
py -3 launcher_entry.py
if errorlevel 1 pause
