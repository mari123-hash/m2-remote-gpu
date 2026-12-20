@echo off
setlocal
pushd "%~dp0" || exit /b 1
where cl.exe >nul 2>&1 && goto msvc
where x86_64-w64-mingw32-g++.exe >nul 2>&1 && goto cross
where g++.exe >nul 2>&1 && goto mingw
echo Use an x64 Native Tools Command Prompt with Windows SDK or add MinGW-w64 x64 g++ to PATH.
popd
exit /b 1

:msvc
cl.exe /nologo /EHsc /std:c++17 main.cpp /Fe:triangle.exe /link /MACHINE:X64 d3d11.lib dxgi.lib d3dcompiler.lib user32.lib
goto done

:cross
set "CXX=x86_64-w64-mingw32-g++"
goto compile
:mingw
set "CXX=g++"
:compile
%CXX% -m64 -std=c++17 main.cpp -o triangle.exe -ld3d11 -ldxgi -ld3dcompiler -luser32
:done
set "result=%errorlevel%"
popd
exit /b %result%
