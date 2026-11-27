@echo off
rem Windows launcher. Works from any working directory, so Task Scheduler can
rem call it directly. Extra arguments are passed through, e.g.  run.bat --city almaty
cd /d "%~dp0"
".venv\Scripts\python.exe" -m kzreg run %*
