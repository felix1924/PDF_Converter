@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY_EXE="

if defined FOLIO_PYTHON (
  if exist "%FOLIO_PYTHON%" set "PY_EXE=%FOLIO_PYTHON%"
)
if not defined PY_EXE if exist "%~dp0.venv\Scripts\python.exe" set "PY_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PY_EXE if exist "C:\PaddleOCR\.venv\Scripts\python.exe" set "PY_EXE=C:\PaddleOCR\.venv\Scripts\python.exe"
if not defined PY_EXE if exist "D:\PaddleOCR\.venv\Scripts\python.exe" set "PY_EXE=D:\PaddleOCR\.venv\Scripts\python.exe"

if not defined PY_EXE (
  for /f "delims=" %%I in ('where python 2^>nul') do (
    if not defined PY_EXE set "PY_EXE=%%I"
  )
)

if not defined PY_EXE (
  echo [ERROR] Python 3.11+ was not found on this PC.
  echo Install Python 3.11 or set FOLIO_PYTHON to your venv python.exe.
  pause
  exit /b 1
)

echo Using Python: %PY_EXE%
"%PY_EXE%" -c "import paddleocr, pymupdf" >nul 2>&1
if errorlevel 1 (
  echo.
  echo [INFO] PaddleOCR / PyMuPDF not installed in this Python environment.
  echo [INFO] Starting Folio in Portable Browser Mode ^(Tesseract.js, works on any GPU/CPU^)...
  echo [TIP]  To enable Local GPU VLM on another PC, see backend\requirements.txt.
  echo.
  start "" "http://127.0.0.1:8765/"
  "%PY_EXE%" -m http.server 8765 --bind 127.0.0.1 --directory dist
  pause
  exit /b 0
)

echo Starting Folio Local Companion Server ^(auto-detects NVIDIA GPU / VRAM / CPU^)...
start "" "http://127.0.0.1:8765/"
"%PY_EXE%" -m backend.server --host 127.0.0.1 --port 8765
pause
