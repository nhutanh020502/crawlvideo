@echo off
title AI Video Auto-Crawler & Batch Downloader
cd /d "%~dp0"
echo ========================================================
echo   AI Video Auto-Crawler & Batch Downloader
echo   Starting Web UI server at http://127.0.0.1:8000 ...
echo ========================================================
python main.py
pause
