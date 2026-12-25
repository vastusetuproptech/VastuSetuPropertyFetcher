@echo off
rem Windows launcher: installs on first use, then runs. Double-click it or run VastuSetuPropFetcher.bat <command>
setlocal
set "HERE=%~dp0"
set "PY=%HERE%.venv\Scripts\python.exe"
if exist "%HERE%.venv\ready" goto run
echo First run: installing...
where py >nul 2>nul
if errorlevel 1 (python -m venv "%HERE%.venv") else (py -3 -m venv "%HERE%.venv")
if errorlevel 1 goto nopython
"%PY%" -m pip install -q --disable-pip-version-check -r "%HERE%requirements.txt"
if errorlevel 1 goto failed
echo ok> "%HERE%.venv\ready"
:run
set "PYTHONPATH=%HERE%."
"%PY%" -m vastusetu_prop_fetcher %*
set "CODE=%errorlevel%"
if "%~1"=="" pause
exit /b %CODE%
:nopython
echo Python 3.9 or newer is needed: https://www.python.org/downloads/ (tick "Add python.exe to PATH")
pause
exit /b 1
:failed
echo Setup failed. Check your internet connection and try again.
pause
exit /b 1
