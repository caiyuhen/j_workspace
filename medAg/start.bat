@echo off
chcp 65001 >nul 2>&1
title 科研全流程 AI-Agent
cd /d "%~dp0"
echo.
echo  ╔══════════════════════════════════════════════╗
echo  ║     科研全流程 AI-Agent 桌面应用 v1.0       ║
echo  ║     临床科研智能助手                         ║
echo  ╚══════════════════════════════════════════════╝
echo.
echo  正在启动...
echo.
python run.py desktop
pause
