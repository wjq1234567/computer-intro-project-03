@echo off
setlocal DisableDelayedExpansion
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "RUNTIME=python"
where.exe py.exe >nul 2>&1
if not errorlevel 1 set "RUNTIME=py -3"
if "%~1"=="" goto demo
set "INPUT=%~f1"
pushd "%~dp1" || goto failure
%RUNTIME% "%~dp0plugins\filmset\launch.py" open "%INPUT%"
set "RC=%ERRORLEVEL%"
popd
goto done
:demo
pushd "%~dp0" || goto failure
%RUNTIME% "%~dp0plugins\filmset\launch.py" open --demo chain
set "RC=%ERRORLEVEL%"
popd
:done
if "%RC%"=="0" exit /b 0
:failure
echo See README.md for Python, FFmpeg, fonts and setup.
pause
exit /b 1
