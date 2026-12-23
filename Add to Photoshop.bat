@echo off
rem Run once. Adds Pretouch to Photoshop's File, Scripts menu.
rem Run it again if you move this folder or install a new Photoshop version.
setlocal
if "%~1"=="copy" goto copy

if not exist "%AppData%\Pretouch" mkdir "%AppData%\Pretouch"
chcp 65001 >nul
set "HOME_FOLDER=%~dp0"
>"%AppData%\Pretouch\folder.txt" echo %HOME_FOLDER:~0,-1%

echo Windows will ask for permission to add Pretouch to Photoshop.
set "PRETOUCH_SELF=%~f0"
powershell -NoProfile -Command "Start-Process -FilePath $env:PRETOUCH_SELF -ArgumentList 'copy' -Verb RunAs"
if not "%errorlevel%"=="0" goto refused
exit /b 0

:refused
echo Permission was not given, so nothing was added.
pause
exit /b 1

:copy
set "FOUND="
for /f "delims=" %%P in ('dir /b /ad "%ProgramFiles%\Adobe\Adobe Photoshop*" 2^>nul') do call :add "%ProgramFiles%\Adobe\%%P"
if not defined FOUND echo Pretouch was not added. No Photoshop scripts folder could be used in "%ProgramFiles%\Adobe".
if defined FOUND echo Restart Photoshop, then choose File, Scripts, Pretouch.
pause
exit /b 0

:add
if not exist "%~1\Presets\Scripts" exit /b 0
copy /y "%~dp0photoshop_menu\Pretouch.jsx" "%~1\Presets\Scripts\Pretouch.jsx" >nul
if not "%errorlevel%"=="0" echo Could not write to %~nx1
if not "%errorlevel%"=="0" exit /b 0
set "FOUND=1"
echo Added to %~nx1
exit /b 0
