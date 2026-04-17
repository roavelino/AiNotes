@echo off
:: ============================================================
:: AiNotes — Full Production Build
:: Creates a Windows installer (.msi + .exe) in:
::   src-tauri\target\release\bundle\
:: ============================================================

setlocal
set "ROOT=%~dp0"
cd /d "%ROOT%"

echo.
echo [1/3] Building Python CLI bundle with PyInstaller...
echo -------------------------------------------------------
cd python
pip install pyinstaller --quiet
pyinstaller ainotes.spec --distpath "../src-tauri/binaries_tmp" --workpath "../build_tmp/pyinstaller" --noconfirm
if errorlevel 1 (
    echo ERROR: PyInstaller failed.
    exit /b 1
)
cd ..

:: Rename to include target triple for Tauri sidecar resolution
set "TRIPLE=x86_64-pc-windows-msvc"
if not exist "src-tauri\binaries" mkdir "src-tauri\binaries"
copy /Y "src-tauri\binaries_tmp\ainotes_cli.exe" "src-tauri\binaries\ainotes_cli-%TRIPLE%.exe"
if errorlevel 1 (
    echo ERROR: Could not copy ainotes_cli.exe to binaries folder.
    exit /b 1
)
echo Python CLI bundled OK.

echo.
echo [2/3] Building Tauri app (Release)...
echo -------------------------------------------------------
set PATH=C:\msys64\mingw64\bin;%PATH%
call npm run tauri build
if errorlevel 1 (
    echo ERROR: Tauri build failed.
    exit /b 1
)

echo.
echo [3/3] Done!
echo -------------------------------------------------------
echo Installers are in: src-tauri\target\release\bundle\
dir "src-tauri\target\release\bundle\msi\*.msi" 2>nul
dir "src-tauri\target\release\bundle\nsis\*.exe" 2>nul
echo.
echo Install one of those, then launch AiNotes from the Start Menu — no terminal needed.

endlocal
