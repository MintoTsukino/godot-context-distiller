@echo off
setlocal
cd /d "%~dp0" || (
  echo Could not open the tool folder.
  pause
  exit /b 1
)

set "SCRIPT=%~dp0godot_context_distiller.py"
if not exist "%SCRIPT%" (
  echo godot_context_distiller.py was not found.
  pause
  exit /b 1
)

set "CODEX_PY=C:\Users\tokio\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%CODEX_PY%" (
  "%CODEX_PY%" "%SCRIPT%" --gui
  goto :end
)

where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py -3 "%SCRIPT%" --gui
  goto :end
)

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  python "%SCRIPT%" --gui
  goto :end
)

echo Python was not found.
echo Install Python 3 or run it from Codex.
pause

:end
if %ERRORLEVEL% NEQ 0 (
  echo.
  echo Godot Context Distiller failed to start.
  pause
)
endlocal
