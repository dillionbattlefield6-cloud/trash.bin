@echo off
:: ============================================================
::  run_gui.bat  -  Launch the DNA-Locked Artix-7 Bitstream GUI
:: ============================================================
title DNA-Locked Artix-7 Bitstream Generator

where vivado >nul 2>&1
if errorlevel 1 (
    echo WARNING: Vivado is not on PATH.
    echo          Source C:\Xilinx\Vivado\2024.1\settings64.bat first.
    echo.
) else (
    for /f "tokens=*" %%V in ('vivado -version 2^^^>^^^&1 ^^^| findstr /i "Vivado"') do (
        echo Found: %%V
    )
)

where python >nul 2>&1
if errorlevel 1 (
    where python3 >nul 2>&1
    if errorlevel 1 (
        echo ERROR: Python is not installed or not on PATH.
        pause
        exit /b 1
    )
    set PYTHON=python3
) else (
    set PYTHON=python
)

for /f "tokens=2 delims= " %%v in ('"%PYTHON%" --version 2^^^>^^^&1') do set PYVER=%%v
echo Using %PYTHON% %PYVER%

"%PYTHON%" -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo ERROR: tkinter is not available. Re-run Python installer.
    pause
    exit /b 1
)

echo Installing dependencies...
"%PYTHON%" -m pip install --quiet --upgrade pip
"%PYTHON%" -m pip install --quiet -r "%~dp0requirements.txt"

echo Starting GUI...
cd /d "%~dp0"
"%PYTHON%" gui.py
set EXITCODE=%ERRORLEVEL%
if %EXITCODE% neq 0 (
    echo The GUI exited with an error.
) else (
    echo GUI closed.
)
pause
exit /b %EXITCODE%