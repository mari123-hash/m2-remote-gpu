@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem One-click hardware test, unverified on hardware.
for %%I in ("%~dp0..") do set "M2RG_ROOT=%%~fI"
if exist "%~dp0build-icd\m2rg_icd.json" for %%I in ("%~dp0.") do set "M2RG_ROOT=%%~fI"
echo ==== M2 Remote GPU - Windows hardware test ====
echo Never leave test DLLs in the game folder for normal Steam play or anti-cheat titles.
if exist "%M2RG_ROOT%\VERSION.txt" type "%M2RG_ROOT%\VERSION.txt"
for %%F in (build-icd\m2rg_icd.json build-icd\m2rg_icd.dll dxvk-fork\artifacts\d3d11.dll dxvk-fork\artifacts\dxgi.dll) do (
    if not exist "%M2RG_ROOT%\%%F" (
        echo ERROR: Missing %%F. Re-extract the latest zip.
        goto failed
    )
)

set "GAME="
set "STEAM="
set "AC=steamapps\common\assettocorsa\AssettoCorsa.exe"
if not "%~1"=="" if exist "%~f1" set "GAME=%~f1"
if defined GAME goto found
for /f "tokens=2,*" %%A in ('reg query "HKCU\Software\Valve\Steam" /v SteamPath 2^>nul') do if /i "%%A"=="REG_SZ" set "STEAM=%%B"
if defined STEAM call :libraries
if defined GAME goto found
for %%D in (C D E F G H) do (
    for %%S in (SteamLibrary Steam) do if not defined GAME if exist "%%D:\%%S\%AC%" set "GAME=%%D:\%%S\%AC%"
)
if not defined GAME if exist "C:\Program Files (x86)\Steam\%AC%" set "GAME=C:\Program Files (x86)\Steam\%AC%"
if not defined GAME (
    echo Cannot find Assetto Corsa. Drag AssettoCorsa.exe onto this .bat or pass its full path.
    goto failed
)

:found
for %%I in ("%GAME%") do set "GAME_DIR=%%~dpI"
if not "%~2"=="" set "M2RG_MAC_HOST=%~2"
if not defined M2RG_MAC_HOST if exist "%M2RG_ROOT%\m2rg-host.txt" set /p "M2RG_MAC_HOST="<"%M2RG_ROOT%\m2rg-host.txt"
if not defined M2RG_MAC_HOST set "M2RG_MAC_HOST=192.168.1.10"
echo Game: "%GAME%"
echo Mac: "%M2RG_MAC_HOST%:47610"
powershell -NoProfile -Command "$c=New-Object Net.Sockets.TcpClient; try { if (!$c.ConnectAsync($env:M2RG_MAC_HOST,47610).Wait(2000)) { exit 1 } } catch { exit 1 } finally { $c.Dispose() }"
if errorlevel 1 (
    echo WARNING! Cannot reach Mac. Run START-Mac.command on the Mac first!
    echo Press any key to continue anyway, or Ctrl+C to stop.
    pause >nul
) else (
    echo Mac connection OK.
)

cd /d "%GAME_DIR%" || goto failed
set "placed_d3d11="
set "placed_dxgi="
set "rc=1"
set "launched="
set "cleanup_error="
rem Start the launcher itself so its children inherit both loader variables.
rem Vulkan loader 1.3.204 ignores VK_DRIVER_FILES.
rem Place the ICD next to the game exe with an ABSOLUTE library_path.
rem 2026-12-20: probe enumerated the ICD, but acs.exe saw no ICD at all
rem (only VK_KHR_win32_surface). Relative library_path resolution and
rem Steam relaunch stripping the environment are both suspects; remove
rem both variables from the equation.
set "placed_icd_dll="
set "placed_icd_json="
set "placed_appid="
call :place_icd
if errorlevel 1 goto install_error
set "VK_ICD_FILENAMES=%GAME_DIR%m2rg_icd.json"
set "VK_DRIVER_FILES=%VK_ICD_FILENAMES%"
rem Preflight: enumerate through the loader in THIS environment before
rem launching, so the log separates "ICD/loader broken" from "game or
rem Steam stripped the environment".
where py >nul 2>nul && py "%M2RG_ROOT%\tools\vk_loader_probe.py" --icd-json "%GAME_DIR%m2rg_icd.json" --loader-debug >"m2rg_probe.log" 2>&1
if not exist "m2rg_probe.log" echo py not found, probe skipped>"m2rg_probe.log"
type "m2rg_probe.log"
rem steam_appid.txt stops Steamworks from relaunching through Steam,
rem which would drop every environment variable set here.
if not exist "steam_appid.txt" (
    >"steam_appid.txt" echo 244210
    set "placed_appid=1"
)
set "VK_LOADER_DEBUG=all"
set "DXVK_LOG_LEVEL=debug"
set "DXVK_LOG_PATH=%CD%"
call :place d3d11
if errorlevel 1 goto install_error
call :place dxgi
if errorlevel 1 goto install_error
echo Placed d3d11.dll and dxgi.dll. Starting "%GAME%"
echo Watch the Mac browser. Windows may stay black or look normal.
echo Leave this window open until the game and launcher close.
set "launched=1"
"%GAME%" >"m2rg_launch.log" 2>&1
set "rc=%errorlevel%"
echo Launcher exit code %rc%.
:wait_game
tasklist /fi "imagename eq acs.exe" /nh | findstr /i /l "acs.exe" >nul
if errorlevel 1 goto cleanup
echo Waiting for acs.exe to exit...
timeout /t 5 /nobreak >nul
goto wait_game

:install_error
echo ERROR: Cannot install test DLLs. Close the game and check folder permissions.
:cleanup
if defined placed_dxgi call :restore dxgi
if defined placed_d3d11 call :restore d3d11
if defined placed_appid del /q "steam_appid.txt" 2>nul
if defined placed_icd_json del /q "m2rg_icd.json" 2>nul
if defined placed_icd_dll del /q "m2rg_icd.dll" 2>nul
echo Never leave test DLLs in the game folder for normal Steam play or anti-cheat titles.
set "LOG=%USERPROFILE%\Desktop\m2rg-log.txt"
(call :header) 2>nul >"%LOG%" || goto local_log
goto logs
:local_log
set "LOG=%GAME_DIR%m2rg-log.txt"
(call :header) >"%LOG%" || goto failed
:logs
for %%F in ("m2rg_launch.log" "m2rg_probe.log" "*_d3d11.log" "*_dxgi.log" "%USERPROFILE%\Documents\Assetto Corsa\logs\log.txt" "%USERPROFILE%\Documents\Assetto Corsa\logs\py_log.txt") do (
    if exist "%%~fF" (
        set "SOURCE_LOG=%%~fF"
        call :tail >>"%LOG%"
    )
)
echo Log: "%LOG%" - send this one file to Muse
pause
if defined cleanup_error exit /b 1
exit /b %rc%

:failed
pause
exit /b 1

:libraries
set "STEAM=%STEAM:/=\%"
if exist "%STEAM%\%AC%" set "GAME=%STEAM%\%AC%"
if not exist "%STEAM%\steamapps\libraryfolders.vdf" exit /b
for /f "usebackq tokens=1,*" %%A in ("%STEAM%\steamapps\libraryfolders.vdf") do (
    if /i "%%~A"=="path" if not defined GAME (
        set "LIB=%%~B"
        call :library
    )
)
exit /b

:library
set "LIB=%LIB:\\=\%"
if exist "%LIB%\%AC%" set "GAME=%LIB%\%AC%"
exit /b

:place_icd
copy /b /y "%M2RG_ROOT%\build-icd\m2rg_icd.dll" "m2rg_icd.dll" >nul || exit /b 1
set "placed_icd_dll=1"
powershell -NoProfile -Command "$p=Join-Path $PWD 'm2rg_icd.dll'; $j=@{file_format_version='1.0.0';ICD=@{library_path=$p;api_version='1.4.357'}}; $j|ConvertTo-Json|Set-Content -Encoding ascii 'm2rg_icd.json'" || exit /b 1
set "placed_icd_json=1"
exit /b 0

:place
if exist "%~1.dll" if not exist "%~1.dll.m2rg-orig" (
    call :backup %~1 || exit /b 1
)
rem Include a partial copy in rollback.
set "placed_%~1=1"
copy /b /y "%M2RG_ROOT%\dxvk-fork\artifacts\%~1.dll" "%~1.dll" >nul || exit /b 1
exit /b 0

rem Publish only complete backups. REN refuses to replace an existing file.
:backup
set "TEMP_COPY=%~1.dll.m2rg-%RANDOM%-%RANDOM%.tmp"
if exist "%TEMP_COPY%" exit /b 1
copy /b /-y "%~1.dll" "%TEMP_COPY%" <nul >nul || exit /b 1
ren "%TEMP_COPY%" "%~1.dll.m2rg-orig" || exit /b 1
exit /b 0

:restore
rem DLL may stay locked briefly after acs.exe exits; retry a few times.
set "tries=0"
:restore_retry
if exist "%~1.dll" del /q "%~1.dll" 2>nul
if not exist "%~1.dll" goto restore_backup
set /a tries+=1
if %tries% GEQ 5 goto manual
timeout /t 2 /nobreak >nul
goto restore_retry
:restore_backup
if exist "%~1.dll.m2rg-orig" (
    move /y "%~1.dll.m2rg-orig" "%~1.dll" >nul || goto manual
)
echo Cleaned up %~1.dll
exit /b

:manual
set "cleanup_error=1"
echo ERROR: Close the game and manually delete the test DLL "%GAME_DIR%%~1.dll" if present.
echo If present, rename "%GAME_DIR%%~1.dll.m2rg-orig" to "%GAME_DIR%%~1.dll".
exit /b

:header
echo ==== %date% %time% ====
echo ==== VERSION.txt ====
if exist "%M2RG_ROOT%\VERSION.txt" type "%M2RG_ROOT%\VERSION.txt"
echo ==== Launch ====
echo Game: "%GAME%"
for %%V in (M2RG_MAC_HOST VK_ICD_FILENAMES VK_DRIVER_FILES VK_LOADER_DEBUG DXVK_LOG_LEVEL DXVK_LOG_PATH) do set %%V
if not defined launched echo DLL installation failed before launch
echo Exit code: %rc%
if defined cleanup_error echo DLL restore failed
exit /b 0

:tail
echo(
echo ==== "%SOURCE_LOG%" ====
powershell -NoProfile -Command "Get-Content -LiteralPath $env:SOURCE_LOG -Tail 400 -ErrorAction Stop" || type "%SOURCE_LOG%"
exit /b
