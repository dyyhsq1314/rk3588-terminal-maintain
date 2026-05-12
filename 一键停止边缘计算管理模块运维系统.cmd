@echo off
setlocal
title Windows Maintenance System Stopper
echo.
echo Stopping Windows maintenance system...
call "%~dp0stop-edge-maintain-win.cmd"
if errorlevel 1 (
  echo.
  echo Stop failed. Please check the terminal output.
  pause
  exit /b 1
)
echo.
echo Service stopped.
endlocal
