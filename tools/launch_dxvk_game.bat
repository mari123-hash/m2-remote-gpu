@echo off
rem Launch a DX11 game through DXVK (fork) + the M2RG virtual ICD.
rem
rem Why a .bat: environment variables set in one cmd window do NOT
rem reach a game started from Steam or from a launcher GUI. The
rem 2026-12-20 Assetto Corsa log showed only VK_KHR_win32_surface
rem enabled and vkCreateInstance failing, i.e. the loader fell back
rem to the Quadro 600 driver. Starting the launcher from this
rem script makes every child process (launcher -> game exe)
rem inherit the variables.
rem
rem Second trap found 2026-12-20: the real machine's loader is
rem 1.3.204, which predates VK_DRIVER_FILES (loader 1.3.207+) and
rem silently ignores it. vk_loader_probe.py worked only because
rem it also sets the legacy VK_ICD_FILENAMES. Set BOTH here.
rem
rem Usage (from anywhere):
rem   launch_dxvk_game.bat "D:\SteamLibrary\steamapps\common\assettocorsa\AssettoCorsa.exe"
rem Optional second argument overrides the Mac host:
rem   launch_dxvk_game.bat "<game exe>" 192.168.1.10
rem
rem Before running: copy dxvk-fork\artifacts\d3d11.dll and dxgi.dll
rem next to the game exe, and start the Mac receiver first.
rem Delete those two DLLs again when done testing.

setlocal
if "%~1"=="" (
  echo Usage: %~nx0 "<full path to game or launcher exe>" [mac-host]
  exit /b 1
)

rem Repo root = parent of this script's tools\ folder.
set "M2RG_ROOT=%~dp0.."
for %%I in ("%M2RG_ROOT%") do set "M2RG_ROOT=%%~fI"

set "VK_DRIVER_FILES=%M2RG_ROOT%\build-icd\m2rg_icd.json"
set "VK_ICD_FILENAMES=%M2RG_ROOT%\build-icd\m2rg_icd.json"
set "VK_LOADER_DEBUG=all"
set "M2RG_MAC_HOST=192.168.1.10"
if not "%~2"=="" set "M2RG_MAC_HOST=%~2"
set "DXVK_LOG_LEVEL=debug"

echo VK_DRIVER_FILES=%VK_DRIVER_FILES%
echo VK_ICD_FILENAMES=%VK_ICD_FILENAMES%
echo M2RG_MAC_HOST=%M2RG_MAC_HOST%
if not exist "%VK_DRIVER_FILES%" (
  echo ERROR: ICD manifest not found. Extract the latest zip first.
  exit /b 1
)

rem Run from the game folder so DXVK logs land next to the exe.
for %%I in ("%~1") do set "GAME_DIR=%%~dpI"
cd /d "%GAME_DIR%"
echo Starting %~1 ...
rem Loader debug output goes to a file: GUI launchers have no
rem console, and acs.exe inherits this handle. If DXVK still
rem shows only VK_KHR_win32_surface, share m2rg_launch.log.
"%~1" > "%GAME_DIR%m2rg_launch.log" 2>&1
echo Exit code %ERRORLEVEL%. Check *_dxgi.log / *_d3d11.log and m2rg_launch.log in %GAME_DIR%
endlocal
