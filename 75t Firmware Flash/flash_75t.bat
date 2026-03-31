@echo off
setlocal EnableExtensions EnableDelayedExpansion
:: ==============================================================================
::  flash_75t.bat — Enigma X1 / CaptainDMA 75T Flash Helper
::
::  Workflow:
::    1. Generate your firmware .bin  (python dna_bin_gen.py generate ...)
::    2. Copy the .bin into the CH347FPGATool folder:
::         75t Firmware Flash\2. Firmware_Flash_Tool\CH347FPGATool\
::    3. Run this script  (or just double-click it)
::    4. CH347FPGATool opens — select xc7a75t, BIN, 10MHz, pick your file, flash
::
::  This script:
::    - Auto-detects any .bin file(s) placed in the CH347FPGATool folder
::    - Validates file size for XC7A75T (3,825,864 B raw or 16 MB flash image)
::    - Runs bruh3 preflash checks if Python is available
::    - Launches CH347FPGATool with one click
::
::  Target FPGA:  XC7A75T-FGG484-2 (Enigma X1 / CaptainDMA 75T)
::  SPI Flash:    16 MB (128 Mbit)
::  BSCAN Proxy:  bscan_spi_xc7a75t.bit
:: ==============================================================================
title Enigma X1 75T Flash Helper

echo ============================================================
echo   Enigma X1 / CaptainDMA 75T — Flash Helper
echo   Target: XC7A75T-FGG484-2, 16 MB SPI Flash
echo ============================================================
echo.

:: ── Locate directories ──────────────────────────────────────
set "SCRIPT_DIR=%~dp0"
set "FLASH_DIR=%SCRIPT_DIR%2. Firmware_Flash_Tool\CH347FPGATool"
set "FLASH_TOOL=%FLASH_DIR%\CH347FpgaDownloadTool.exe"
set "BSCAN_BIT=%FLASH_DIR%\FPGABit\bscan_spi_xc7a75t.bit"

:: Project root is one level up from this script
pushd "%SCRIPT_DIR%"
cd ..
set "PROJECT_ROOT=%CD%"
popd

:: ── Verify flash tool exists ────────────────────────────────
if not exist "%FLASH_TOOL%" (
    echo ERROR: CH347FpgaDownloadTool.exe not found at:
    echo        %FLASH_DIR%
    echo.
    echo Make sure the flash tool folder is intact.
    pause
    exit /b 1
)
if not exist "%BSCAN_BIT%" (
    echo ERROR: BSCAN proxy bscan_spi_xc7a75t.bit not found.
    echo        This file is required for SPI flash programming.
    pause
    exit /b 1
)
echo [OK] CH347FPGATool found
echo [OK] BSCAN proxy: bscan_spi_xc7a75t.bit
echo.

:: ── Auto-detect .bin files in the flash tool folder ─────────
set "BIN_FILE="
set "BIN_COUNT=0"

for %%F in ("%FLASH_DIR%\*.bin") do (
    set /a BIN_COUNT+=1
    set "BIN_FILE=%%F"
    echo [FOUND] %%~nxF  (%%~zF bytes^)
)

if %BIN_COUNT% EQU 0 (
    echo.
    echo ============================================================
    echo   No .bin firmware file found in the flash tool folder.
    echo ============================================================
    echo.
    echo To flash your firmware:
    echo.
    echo   1. Generate your .bin:
    echo      python dna_bin_gen.py generate --dna 0x^<YOUR_DNA^> ^
    echo        --chipset artix7-75t -o output/
    echo.
    echo   2. Copy the .bin file into:
    echo      %FLASH_DIR%\
    echo.
    echo   3. Run this script again.
    echo.
    echo   Or use --flash-ready to auto-copy:
    echo      python dna_bin_gen.py generate --dna 0x^<YOUR_DNA^> ^
    echo        --chipset artix7-75t -o output/ --flash-ready
    echo.
    pause
    exit /b 1
)

if %BIN_COUNT% GTR 1 (
    echo.
    echo [NOTE] Multiple .bin files found (%BIN_COUNT% files^).
    echo        CH347FPGATool will let you pick which one to flash.
    echo        Using the most recent file for validation:
    echo        %BIN_FILE%
)

echo.

:: ── Validate the .bin file ──────────────────────────────────
for %%F in ("%BIN_FILE%") do set FILE_SIZE=%%~zF

echo [--] Validating: %BIN_FILE%
echo [--] File size:  %FILE_SIZE% bytes

:: Check for obviously invalid sizes
if %FILE_SIZE% LSS 1000000 (
    echo.
    echo ERROR: File too small (%FILE_SIZE% bytes^).
    echo        XC7A75T firmware should be ~3,825,864 bytes.
    echo        This file appears truncated or corrupt.
    pause
    exit /b 1
)

if %FILE_SIZE% GTR 16777216 (
    echo.
    echo ERROR: File too large (%FILE_SIZE% bytes^).
    echo        Enigma X1 has 16 MB SPI flash max (16,777,216 bytes^).
    pause
    exit /b 1
)

:: Size classification
if %FILE_SIZE% GEQ 3800000 if %FILE_SIZE% LEQ 3900000 (
    echo [OK] Size matches XC7A75T raw bitstream (~3.65 MB^)
)
if %FILE_SIZE% EQU 16777216 (
    echo [OK] Size matches 16 MB full flash image
)

:: ── Run preflash validation if Python is available ──────────
where python >nul 2>&1
if not errorlevel 1 (
    if exist "%PROJECT_ROOT%\dna_bin_gen.py" (
        echo.
        echo [--] Running pre-flash validation...
        python "%PROJECT_ROOT%\dna_bin_gen.py" preflash "%BIN_FILE%" --chipset artix7-75t
        if errorlevel 1 (
            echo.
            echo ============================================================
            echo   PRE-FLASH VALIDATION FAILED
            echo ============================================================
            echo.
            echo Fix the errors above before flashing.
            pause
            exit /b 1
        )
    )
)

:: ── Launch CH347FPGATool ────────────────────────────────────
echo.
echo ============================================================
echo   All checks passed — launching CH347FPGATool
echo ============================================================
echo.
echo In CH347FPGATool:
echo   1. Select FPGA Model:    xc7a75t
echo   2. Select Download Type: BIN
echo   3. Select Clock:         10MHz
echo   4. Browse to your .bin file in this folder
echo   5. Click Download
echo.
echo After flashing — power cycle the target PC:
echo   Unplug power, hold power button 15s, replug, boot.
echo.
echo Press any key to launch...
pause >nul

start "" "%FLASH_TOOL%"

echo.
echo CH347FPGATool launched.
echo After flashing, run lone-dma-test.exe on the Reader PC.
echo.
pause
exit /b 0
