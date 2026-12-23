@echo off
rem Drag photos or folders onto this file for freckled skin. Results go to a "retouched" folder beside them.
if "%~1"=="" goto usage
if not exist "%~dp0venv\ready.txt" call "%~dp0setup_windows.bat" quiet
if not exist "%~dp0venv\ready.txt" exit /b 1
echo Retouching, about half a minute per photo...
"%~dp0venv\Scripts\python.exe" "%~dp0pretouch.py" %* --compare --keep-freckles --overwrite
if not "%errorlevel%"=="0" goto problems
echo Finished. Look in the "retouched" folder beside your photos.
pause
exit /b 0

:problems
echo Some photos were not retouched. See the messages above.
pause
exit /b 1

:usage
echo Drag photos or folders onto this icon to retouch them.
pause
