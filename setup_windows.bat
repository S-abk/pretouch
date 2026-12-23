@echo off
rem Run once. Installs what Pretouch needs inside this folder.
setlocal
cd /d "%~dp0"
del venv\ready.txt >nul 2>&1

call :find_python
if not defined PY call :install_python
if not defined PY goto no_python

echo Setting up Pretouch. This takes a few minutes...
%PY% -m venv --clear venv
if not "%errorlevel%"=="0" goto failed
venv\Scripts\python.exe -m pip install -r requirements.txt
if not "%errorlevel%"=="0" goto failed
echo ready> venv\ready.txt
echo.
echo Setup is done. You can now drop photos onto "Drop photos here.bat".
if not "%~1"=="quiet" pause
exit /b 0

:find_python
set "PY="
call :try py -3.13
call :try py -3.12
call :try py -3.14
call :try "%LocalAppData%\Programs\Python\Python313\python.exe"
call :try "%LocalAppData%\Programs\Python\Python312\python.exe"
call :try "%LocalAppData%\Programs\Python\Python314\python.exe"
call :try python
exit /b 0

:try
if defined PY exit /b 0
%* -c "import sys; sys.exit(sys.version_info[:2] not in ((3, 12), (3, 13), (3, 14)))" >nul 2>&1
if "%errorlevel%"=="0" set PY=%*
exit /b 0

:install_python
echo Pretouch needs Python 3.12 or newer, which is free, and it is not on this computer yet.
where winget >nul 2>&1
if errorlevel 1 exit /b 0
set "ANSWER="
set /p "ANSWER=Install Python 3.13 now from the official source? [Y/N] "
if /i "%ANSWER:~0,1%"=="Y" goto run_winget
exit /b 0

:run_winget
winget install -e --id Python.Python.3.13 --source winget
call :find_python
exit /b 0

:no_python
echo.
echo Python 3.12 or newer is still needed. To install it yourself:
echo   1. Download Python 3.13 from https://www.python.org/downloads/
echo   2. Run the installer.
echo   3. Drop your photos onto the icon again.
pause
exit /b 1

:failed
echo.
echo Setup did not finish. The reason is shown above.
echo Check your internet connection, then drop your photos onto the icon again.
pause
exit /b 1
