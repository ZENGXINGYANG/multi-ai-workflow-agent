@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "RUNNER=py -3"
where py >nul 2>nul
if errorlevel 1 set "RUNNER=python"
%RUNNER% -I -B -X utf8 check_local.py
if errorlevel 1 goto failed
%RUNNER% -I -B -X utf8 local_run.py
if errorlevel 1 goto failed
pause
exit /b 0
:failed
echo Check Python 3.10+ and review the error above.
pause
exit /b 1
