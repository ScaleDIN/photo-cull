@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Setting up, first run only...
  py -3 -m venv .venv || goto fail
)
.venv\Scripts\python.exe -c "import cv2,rawpy,pillow_heif,exifread,numpy" 2>nul || .venv\Scripts\python.exe -m pip install -q --only-binary=:all: -r requirements.txt || goto fail
.venv\Scripts\python.exe photo_cull.py %*
exit /b
:fail
echo Setup failed. Python 3.12 or newer is needed.
pause
