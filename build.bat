@echo off
setlocal EnableExtensions EnableDelayedExpansion
:: ============================================================
::  build.bat  —  Build DMA Firmware with Vivado
::
::  This script chains the Vivado build process after the GUI
::  has generated the configuration files.
::
::  Requirements:
::    - Xilinx Vivado 2024.1 installed (script will source settings64.bat if not on PATH)
::    - config.vh must exist in the output directory
::    - RTL sources must be present in the rtl/ directory
::
::  Usage:
::    build.bat [output_directory]
::
::  Example:
::    build.bat output
::    build.bat C:\Users\YourName\Projects\bruh3\output
:: ============================================================
title DMA Firmware Build (Vivado)

:: ── Parse arguments ──────────────────────────────────────────
set OUTPUT_DIR=%~1
if "%OUTPUT_DIR%"=="" set OUTPUT_DIR=output

:: Convert to absolute path
pushd "%~dp0"
if not exist "%OUTPUT_DIR%" (
    echo ERROR: Output directory does not exist: %OUTPUT_DIR%
    echo.
    echo Please run the GUI first to generate config.vh
    echo.
    pause
    exit /b 1
)

:: Get absolute path
for %%i in ("%OUTPUT_DIR%") do set OUTPUT_DIR=%%~fi

echo ============================================================
echo DMA Firmware Build
echo ============================================================
echo Output directory: %OUTPUT_DIR%
echo.

:: ── Check for required files ─────────────────────────────────
if not exist "%OUTPUT_DIR%\config.vh" (
    echo ERROR: config.vh not found in %OUTPUT_DIR%
    echo.
    echo Please run the GUI first to generate the configuration files.
    echo.
    pause
    exit /b 1
)

echo [OK] Found config.vh
echo.

:: ── Check for Vivado ─────────────────────────────────────────
set "VIVADO_DESIRED_VER=2024.1"
set "VIVADO_SETTINGS="

where vivado >nul 2>&1
if errorlevel 1 (
    echo Vivado not found on PATH. Attempting to locate settings64.bat...
    echo.

    :: Prefer XILINX_VIVADO if set
    if defined XILINX_VIVADO (
        if exist "%XILINX_VIVADO%\settings64.bat" (
            set "VIVADO_SETTINGS=%XILINX_VIVADO%\settings64.bat"
        )
    )

    :: Prefer the requested Vivado version if installed
    if not defined VIVADO_SETTINGS (
        if exist "C:\Xilinx\Vivado\%VIVADO_DESIRED_VER%\settings64.bat" (
            set "VIVADO_SETTINGS=C:\Xilinx\Vivado\%VIVADO_DESIRED_VER%\settings64.bat"
            set "VIVADO_VER=%VIVADO_DESIRED_VER%"
        )
    )

    :: Fallback to default install directory
    if not defined VIVADO_SETTINGS (
        if exist "C:\Xilinx\Vivado" (
            for /f "delims=" %%V in ('dir /b /ad "C:\Xilinx\Vivado" ^| sort /r') do (
                if not defined VIVADO_SETTINGS (
                    if exist "C:\Xilinx\Vivado\%%V\settings64.bat" (
                        set "VIVADO_VER=%%V"
                        set "VIVADO_SETTINGS=C:\Xilinx\Vivado\%%V\settings64.bat"
                    )
                )
            )
        )
    )

    if defined VIVADO_SETTINGS if exist "!VIVADO_SETTINGS!" (
        echo Sourcing: !VIVADO_SETTINGS!
        call "!VIVADO_SETTINGS!"
    )

    where vivado >nul 2>&1
    if errorlevel 1 (
        echo ERROR: Vivado is not on PATH.
        echo.
        echo Please source the Vivado environment first (2024.1 recommended):
        echo   C:\Xilinx\Vivado\2024.1\settings64.bat
        echo.
        echo Or add Vivado to your system PATH.
        echo.
        pause
        exit /b 1
    )
)

set "VIVADO_VERSION_LINE="
for /f "tokens=*" %%V in ('vivado -version 2^>^&1 ^| findstr /i "Vivado"') do (
    if not defined VIVADO_VERSION_LINE set "VIVADO_VERSION_LINE=%%V"
    echo [OK] Found: %%V
)
if defined VIVADO_VERSION_LINE (
    echo !VIVADO_VERSION_LINE! | findstr /i "2024.1" >nul
    if errorlevel 1 (
        echo WARNING: Vivado 2024.1 is recommended; detected !VIVADO_VERSION_LINE!
    )
)
echo.

:: ── Check for RTL sources ────────────────────────────────────
if not exist "rtl" (
    echo ============================================================
    echo ERROR: rtl/ directory not found.
    echo ============================================================
    echo.
    echo The Vivado build requires pcileech-fpga RTL sources.
    echo.
    echo Setup instructions:
    echo   1. git clone https://github.com/ufrisk/pcileech-fpga
    echo   2. Copy the Artix-7 RTL files into this project:
    echo      xcopy /E pcileech-fpga\PCIeSquirrel\src rtl\
    echo   3. Re-run this script
    echo.
    echo The GUI-generated config.vh and .bin files are ready — only
    echo the RTL sources are needed for Vivado synthesis.
    echo.
    pause
    exit /b 1
)

:: Check rtl/ actually has Verilog files
dir /b "rtl\*.sv" "rtl\*.v" >nul 2>&1
if errorlevel 1 (
    echo ERROR: rtl/ directory exists but contains no .sv or .v files.
    echo        Copy pcileech-fpga RTL sources into rtl/
    pause
    exit /b 1
)
echo [OK] Found RTL sources in rtl/

:: ── Determine FPGA part and board XDC from .bin filename ──────
set PART=xc7a75tfgg484-2
set TOP=pcileech_enigma_x1_top
set XDC=%~dp0constraints\enigma_x1.xdc

:: Use dir /b to properly match wildcard filenames
dir /b "%OUTPUT_DIR%\dma_artix7-35t_*.bin" >nul 2>&1
if not errorlevel 1 (
    set PART=xc7a35tcsg324-2
    set TOP=pcileech_squirrel_top
    set XDC=%~dp0constraints\squirrel_35t.xdc
    echo [Detected] Using Artix-7 35T part (Squirrel/ScreamerM2/LeetDMA)
)
dir /b "%OUTPUT_DIR%\dma_artix7-75t_*.bin" >nul 2>&1
if not errorlevel 1 (
    set PART=xc7a75tfgg484-2
    set TOP=pcileech_enigma_x1_top
    set XDC=%~dp0constraints\enigma_x1.xdc
    echo [Detected] Using Artix-7 75T part (Enigma X1 / CaptainDMA 75T)
)
dir /b "%OUTPUT_DIR%\dma_artix7-100t_*.bin" >nul 2>&1
if not errorlevel 1 (
    set PART=xc7a100tfgg484-2
    set TOP=pcileech_enigma_x1_top
    set XDC=%~dp0constraints\enigma_x1.xdc
    echo [Detected] Using Artix-7 100T part (ZDMA / CaptainDMA 100T)
)
echo Using FPGA part: %PART%
echo Using top module: %TOP%
echo Using constraints: %XDC%
echo.

:: ── Verify XDC exists ────────────────────────────────────────
if not exist "%XDC%" (
    echo WARNING: Board constraints file not found: %XDC%
    echo          Build may fail at implementation.
    echo.
    :: Fall back to rtl/constraints.xdc if user has one from pcileech-fpga
    if exist "%~dp0rtl\constraints.xdc" (
        set XDC=%~dp0rtl\constraints.xdc
        echo          Falling back to rtl\constraints.xdc
    )
)

:: ── Build directory setup ────────────────────────────────────
set BUILD_DIR=build_vivado
if exist "%BUILD_DIR%" (
    echo Cleaning previous build directory...
    rmdir /s /q "%BUILD_DIR%"
)

:: ── Run Vivado build ─────────────────────────────────────────
echo ============================================================
echo Starting Vivado build process...
echo ============================================================
echo.
echo This will take several minutes depending on your hardware.
echo Vivado will run synthesis, implementation, and bitstream generation.
echo.

:: Use vivado_randomized_build.tcl for the build
:: Arguments: project_name part top src_dir xdc_file out_dir directive
vivado -mode batch -source "%~dp0vivado_randomized_build.tcl" ^
    -tclargs bruh3_dma %PART% %TOP% "%~dp0rtl" "%XDC%" "%OUTPUT_DIR%" Explore

set EXITCODE=%ERRORLEVEL%

echo.
echo ============================================================
echo Build Complete
echo ============================================================
echo.

if %EXITCODE% neq 0 (
    echo ERROR: Vivado build failed with exit code %EXITCODE%
    echo.
    echo Check the Vivado logs in the %BUILD_DIR% directory for details.
    echo Common issues:
    echo   - Missing RTL sources in rtl/ directory
    echo   - Missing constraints file
    echo   - Syntax errors in RTL or config.vh
    echo   - Timing closure failures
    echo.
    pause
    exit /b %EXITCODE%
)

:: ── Verify output files ──────────────────────────────────────
echo Verifying output files...
echo.

set ALL_OK=1

if exist "%OUTPUT_DIR%\firmware.bin" (
    echo [OK] firmware.bin
) else (
    echo [MISSING] firmware.bin
    set ALL_OK=0
)

:: Check for .bit file in build directory
if exist "%BUILD_DIR%\bruh3_dma.runs\impl_1\%TOP%.bit" (
    echo [OK] %TOP%.bit
    :: Copy .bit to output directory
    copy /y "%BUILD_DIR%\bruh3_dma.runs\impl_1\%TOP%.bit" "%OUTPUT_DIR%\firmware.bit" >nul
    echo [OK] Copied firmware.bit to output directory
) else (
    echo [MISSING] %TOP%.bit
    set ALL_OK=0
)

if exist "%OUTPUT_DIR%\config.vh" (
    echo [OK] config.vh
) else (
    echo [MISSING] config.vh
    set ALL_OK=0
)

echo.

if %ALL_OK%==1 (
    echo ============================================================
    echo SUCCESS: All firmware files generated successfully!
    echo ============================================================
    echo.
    echo Output files in: %OUTPUT_DIR%
    echo   - firmware.bit  (Xilinx bitstream for JTAG programming)
    echo   - firmware.bin  (SPI flash binary image)
    echo   - config.vh     (Verilog configuration header)
    echo.
    echo You can now:
    echo   1. Program the FPGA via JTAG using firmware.bit
    echo   2. Flash to SPI ROM using firmware.bin
    echo   3. Use config.vh in your RTL project
    echo.
) else (
    echo ============================================================
    echo WARNING: Some files are missing
    echo ============================================================
    echo.
    echo The build completed but some expected output files were not generated.
    echo Check the Vivado logs for errors.
    echo.
)

echo Build directory: %BUILD_DIR%
echo Output directory: %OUTPUT_DIR%
echo.
echo Press any key to close this window.
pause
exit /b %EXITCODE%
