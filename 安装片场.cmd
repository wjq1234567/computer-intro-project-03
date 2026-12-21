@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "FSCLI="
for %%C in (codex.exe) do set "FSCLI=%%~$PATH:C"
if not defined FSCLI for /f "usebackq delims=" %%C in (`powershell.exe -NoProfile -NonInteractive -Command "$p=(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation; if ($p) { Join-Path $p 'app\resources\codex.exe' }"`) do set "FSCLI=%%C"
if defined FSCLI if exist "%FSCLI%" goto found
where.exe codex.cmd >nul 2>&1
if errorlevel 1 (
  echo Cannot find Codex. Install the desktop app or CLI, then try again.
  goto failure
)
set "FSCLI=codex.cmd"
:found
call "%FSCLI%" plugin marketplace add .
if errorlevel 1 goto failure
call "%FSCLI%" plugin add filmset@filmset-tools
if errorlevel 1 goto failure
echo Film Set installed. Keep this directory in place and start a new local chat.
popd
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failure
echo See README.md for manual installation.
popd
if /i not "%~1"=="--no-pause" pause
exit /b 1
