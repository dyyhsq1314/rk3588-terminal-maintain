@echo off
setlocal
title Windows Maintenance System Launcher
echo.
echo [1/2] Starting Windows maintenance system...
call "%~dp0start-edge-maintain-win.cmd"
if errorlevel 1 (
  echo.
  echo Startup failed. Please check the terminal output.
  pause
  exit /b 1
)
echo.
echo [2/2] Service is ready at:
echo http://127.0.0.1:8081/index.html
endlocal
