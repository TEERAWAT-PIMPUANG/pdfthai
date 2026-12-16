@echo off
REM Build PDFThai portable. Log: build_log.txt
if not "%~1"=="run" (
  cmd /k ""%~f0" run"
  exit /b
)
cd /d "%~dp0"
echo ==== PDFThai build ====
echo Folder: %CD%

set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" (
  python -c "import sys" >nul 2>nul && set PY=python
)
if "%PY%"=="" (
  echo [ERROR] Python not found.
  echo Install from https://www.python.org/downloads/ and tick "Add python.exe to PATH"
  goto :end
)
%PY% --version

if not exist .venv (
  echo [1/4] Creating venv...
  %PY% -m venv .venv || goto :err
)
call .venv\Scripts\activate.bat || goto :err

echo [2/4] Installing libraries (first time 3-10 min)...
python -m pip install --upgrade pip >> build_log.txt 2>&1
python -m pip install -r requirements.txt >> build_log.txt 2>&1 || goto :err

echo [3/4] Building exe...
for /f "delims=" %%i in ('python -c "import pythainlp,os;print(os.path.dirname(pythainlp.__file__))"') do set THAICORPUS=%%i\corpus
pyinstaller --noconfirm --clean --windowed --name PDFThai ^
  --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtQuick ^
  --exclude-module PySide6.Qt3DCore --exclude-module PySide6.QtMultimedia ^
  --exclude-module pandas --exclude-module numpy --exclude-module pymupdf4llm ^
  --exclude-module onnxruntime --hidden-import pythainlp.tokenize.newmm ^
  --add-data "%THAICORPUS%\words_th.txt;pythainlp\corpus" ^
  --add-data "%THAICORPUS%\stopwords_th.txt;pythainlp\corpus" ^
  app.py >> build_log.txt 2>&1 || goto :err

echo [4/4] Copying OCR data...
set OUT=dist\PDFThai
xcopy /E /I /Y tessdata "%OUT%\tessdata" >nul
xcopy /E /I /Y fonts "%OUT%\fonts" >nul
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  xcopy /E /I /Y "C:\Program Files\Tesseract-OCR" "%OUT%\tesseract" >nul
  rmdir /S /Q "%OUT%\tesseract\tessdata" 2>nul
  echo [OK] Tesseract included
) else (
  echo [WARN] Tesseract not found - OCR will use built-in engine, less accurate
)
echo.
echo [OK] DONE. Open: %CD%\%OUT%\PDFThai.exe
start "" "%OUT%"
goto :end

:err
echo.
echo [ERROR] Build failed. Last lines of build_log.txt:
powershell -NoProfile -Command "Get-Content build_log.txt -Tail 25"
:end
echo.
echo (Window stays open - take a screenshot if there is an error)
