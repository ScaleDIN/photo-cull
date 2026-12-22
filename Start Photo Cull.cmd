@echo off
setlocal
title Photo Cull
cd /d "%~dp0"
if not exist app\photo_cull.py goto unzip
rem Ignore any other Python on this computer, so the two can never affect each other.
set PYTHONNOUSERSITE=1
set PYTHONPATH=
set PYTHONHOME=
set PYTHONUTF8=1
set "NEED=import cv2,rawpy,pillow_heif,exifread,numpy"
set "SYS=%SystemRoot%\System32"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto check
set "PY=python\tools\python.exe"
rem An update can need newer parts, so compare the list with the one that was installed.
"%SYS%\fc.exe" /b app\requirements.txt python\requirements.txt >nul 2>nul || goto prepare
:check
"%PY%" -c "%NEED%" 2>nul && goto run

:prepare
rem First start: get a private copy of Python (from the Python Software Foundation) and the parts the app needs.
set "URL=https://api.nuget.org/v3-flatcontainer/python/3.14.6/python.3.14.6.nupkg"
set "SHA=d4a81f07ccd5f8437cab98a7ca7d4d6c3d60f65d2d89ce0299007e852582a7f8f7b91c88e1760af1118c086bd5b05c70a7dabb5819710fada4a1a79a5bcd0b18"
echo.
echo Getting Photo Cull ready. This happens the first time, and after some updates.
echo It needs the internet and can take a few minutes. Please keep this window open.
echo.
set "PY=python\tools\python.exe"
if exist "%PY%" goto parts
echo Step 1 of 2: downloading Python...
"%SYS%\curl.exe" -fL --retry 3 -# -o python.zip "%URL%" || goto fail
"%SYS%\certutil.exe" -hashfile python.zip SHA512 | "%SYS%\findstr.exe" /i "%SHA%" >nul || goto fail
if not exist python mkdir python
"%SYS%\tar.exe" -xf python.zip -C python || goto fail
del python.zip
:parts
echo Step 2 of 2: downloading the photo tools...
"%PY%" -m pip --isolated install -q --disable-pip-version-check --no-warn-script-location --only-binary=:all: -r app\requirements.txt || goto fail
"%PY%" -c "%NEED%" || goto fail
copy /y app\requirements.txt python\requirements.txt >nul
echo Ready.
echo.

:run
set PHOTO_CULL_STARTER=1
rem An update replaces this file while it is open. Windows reads everything in the brackets first, so that is safe.
rem Exit code 75 means that the app was updated: start the new version in this same window.
(
  "%PY%" app\photo_cull.py %*
  if errorlevel 75 if not errorlevel 76 (
    set PHOTO_CULL_UPDATED=1
    "%~f0" %*
  )
  if errorlevel 1 pause
  exit /b
)

:unzip
echo Photo Cull needs to be unzipped first.
echo.
echo Close this window, right-click the ZIP file you downloaded, and choose Extract All.
echo Then open the new folder and double-click Start Photo Cull.
echo.
pause
exit /b 1

:fail
echo.
echo Photo Cull could not finish getting ready.
echo Check that you are connected to the internet, then double-click Start Photo Cull to try again.
echo.
pause
exit /b 1
