@echo off
setlocal
cd /d "%~dp0"

py -3 -m venv .venv-build
if errorlevel 1 goto :error

call .venv-build\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto :error

python -m pip install -r requirements.txt pyinstaller>=6
if errorlevel 1 goto :error

python -m PyInstaller --noconfirm --clean yt_downloader.spec
if errorlevel 1 goto :error

echo.
echo Build finished: dist\YTDownloader.exe
pause
exit /b 0

:error
echo.
echo Build failed.
pause
exit /b 1
