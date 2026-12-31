@echo off
setlocal
title babari
cd /d "%~dp0"

if not exist "backend\main.py" goto not_extracted

rem --- Python ---
call :find_python
if defined PY goto python_ok
echo Memasang Python. Kalau Windows meminta izin, klik Yes.
winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
call :find_python
if not defined PY goto python_missing
:python_ok

rem --- Node.js ---
set "PATH=%PATH%;%ProgramFiles%\nodejs"
call node --version >nul 2>&1
if not errorlevel 1 goto node_ok
echo Memasang Node.js. Kalau Windows meminta izin, klik Yes.
winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements
call node --version >nul 2>&1
if errorlevel 1 goto node_missing
:node_ok

rem --- Backend ---
set "VPY=%~dp0backend\.venv\Scripts\python.exe"
if exist "backend\.venv\siap.txt" goto backend_ok
echo [1/3] Menyiapkan backend. Pertama kali bisa beberapa menit...
%PY% -m venv "backend\.venv"
if errorlevel 1 goto failed
"%VPY%" -m pip install --disable-pip-version-check -q -r "backend\requirements.txt"
if errorlevel 1 goto failed
echo ok> "backend\.venv\siap.txt"
:backend_ok
if not exist "backend\.env" copy "backend\.env.example" "backend\.env" >nul

rem --- Frontend ---
cd frontend
if exist "node_modules\siap.txt" goto frontend_ok
echo [2/3] Menyiapkan tampilan web...
call npm ci --no-fund --no-audit
if errorlevel 1 goto failed
echo ok> "node_modules\siap.txt"
:frontend_ok
cd ..

echo [3/3] Menyalakan babari...
echo.
echo Browser akan terbuka sendiri. Kalau tidak, buka http://localhost:5173
echo Biarkan jendela ini terbuka. Tutup jendela ini untuk mematikan babari.
echo.
cd backend
start "" /b "%VPY%" -m uvicorn main:app --host 127.0.0.1 --port 8000
cd ..\frontend
call npm run dev -- --host localhost --strictPort --open
goto failed

:find_python
set "PY="
set "CHECK=import sys; sys.exit(sys.version_info[:2] not in ((3,11),(3,12),(3,13)))"
py -3.12 -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=py -3.12"
if defined PY exit /b 0
python -c "%CHECK%" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY exit /b 0
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set PY="%LocalAppData%\Programs\Python\Python312\python.exe"
exit /b 0

:not_extracted
echo File ini harus dijalankan dari folder hasil ekstrak.
echo Klik kanan file ZIP-nya, pilih Extract All, lalu buka folder hasilnya.
goto end

:python_missing
echo Python belum terpasang. Pasang Python 3.12 dari https://www.python.org/downloads/
echo lalu klik dua kali file ini lagi.
goto end

:node_missing
echo Node.js belum terpasang. Pasang versi LTS dari https://nodejs.org
echo lalu klik dua kali file ini lagi.
goto end

:failed
echo.
echo babari berhenti atau gagal jalan. Foto jendela ini lalu kirim ke chat.

:end
pause
