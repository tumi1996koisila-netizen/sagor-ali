@echo off
setlocal
cd /d "%~dp0"
py -m pip install --upgrade pip
py -m pip install -r requirements.txt pyinstaller
if not exist "ffmpeg.exe" (
  echo ERROR: ffmpeg.exe is missing. Copy ffmpeg.exe into this folder first.
  pause
  exit /b 1
)
if not exist "ffprobe.exe" (
  echo ERROR: ffprobe.exe is missing. Copy ffprobe.exe into this folder first.
  pause
  exit /b 1
)
py -m PyInstaller --noconfirm --clean --windowed --name "AIHT Video Speed & Part Maker" --add-binary "ffmpeg.exe;." --add-binary "ffprobe.exe;." main.py
echo.
echo Build complete. See the dist folder.
pause
