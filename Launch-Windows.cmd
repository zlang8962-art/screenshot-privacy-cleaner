@echo off
setlocal
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m screenshot_cleaner gui
) else (
  python -m screenshot_cleaner gui
)
set "screenshot_cleaner_exit=%errorlevel%"
if not "%screenshot_cleaner_exit%"=="0" pause
popd
exit /b %screenshot_cleaner_exit%
