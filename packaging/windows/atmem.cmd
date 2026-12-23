@echo off
rem The same as atmem.exe, for computers that do not allow new .exe files. python.exe is signed by the Python Software Foundation.
setlocal
if exist "%~dp0portable" if not defined ATMEM_HOME set "ATMEM_HOME=%~dp0data"
"%~dp0python\python.exe" -m atmem.cli %*
exit /b %errorlevel%
