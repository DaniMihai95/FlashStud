@echo off
setlocal
cd /d "%~dp0"

rem Prefer the py launcher, then python, then python3. The Microsoft Store
rem stub for "python" returns a non-zero code, so it is skipped rather than
rem opening the Store.
set "PYTHON="

py -3 --version >nul 2>nul
if not errorlevel 1 set "PYTHON=py -3"
if defined PYTHON goto run

python --version >nul 2>nul
if not errorlevel 1 set "PYTHON=python"
if defined PYTHON goto run

python3 --version >nul 2>nul
if not errorlevel 1 set "PYTHON=python3"
if defined PYTHON goto run

goto nopython

:run
%PYTHON% flashstud_server.py %*
if errorlevel 1 goto failed
goto done

:nopython
echo.
echo FlashStud needs Python 3, which was not found on this computer.
echo.
echo Install it from https://www.python.org/downloads/windows/
echo and tick "Add python.exe to PATH" in the installer, then run this again.
echo.
pause
endlocal
exit /b 1

:failed
echo.
echo FlashStud stopped with an error. The message above says why.
echo.
pause
endlocal
exit /b 1

:done
endlocal
exit /b 0
