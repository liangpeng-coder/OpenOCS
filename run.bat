@echo off
cd /d "%~dp0"
start /b pythonw.exe launcher.py 2>nul || python launcher.py
