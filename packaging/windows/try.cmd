@echo off
rem Installs both downloads as a user would, with only Windows itself on PATH, and uses the memory.
rem   packaging\windows\try.cmd FOLDER-WITH-THE-DOWNLOADS
setlocal
set "FROM=%~1"
set "PATH=%SystemRoot%\System32;%SystemRoot%"
set "PYTHONHOME="
set "PYTHONPATH="
set "WORK=%TEMP%\atmem try %RANDOM%"
set "ATMEM_HOME="
mkdir "%WORK%\my project" || exit /b 1
mkdir "%WORK%\zip project" || exit /b 1
cd /d "%WORK%\my project"

echo == In one folder
"%FROM%\atmem-setup-windows-x64.exe" /VERYSILENT /SUPPRESSMSGBOXES /CURRENTUSER /HERE /LOG="%WORK%\here.log" || goto failed
.\.atmem-app\atmem.exe --version || goto failed
.\.atmem-app\atmem.exe setup --local --agent copilot --project . || goto failed
findstr /c:"atmem.cli" .vscode\mcp.json >nul || goto failed
if not exist .atmem-app\data\memory goto failed
call :remember .atmem-app\python\python.exe || goto failed

echo == From PowerShell with scripts turned off
set "SHELL5=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
"%SHELL5%" -NoProfile -ExecutionPolicy Restricted -Command "if ((Get-ExecutionPolicy) -ne 'Restricted') { exit 9 }; .\.atmem-app\atmem.exe --version; exit $LASTEXITCODE" || goto failed
"%SHELL5%" -NoProfile -ExecutionPolicy Restricted -Command ".\.atmem-app\atmem.cmd --version; exit $LASTEXITCODE" || goto failed

echo == The plain folder, without any new .exe
cd /d "%WORK%\zip project"
mkdir .atmem-app
tar.exe -xf "%FROM%\atmem-windows-x64.zip" -C .atmem-app || goto failed
del .atmem-app\atmem.exe
call .\.atmem-app\atmem.cmd setup --local --agent cursor --project . || goto failed
if not exist .atmem-app\data\memory goto failed

echo == For this user, with an older atmem already on the user's Path
mkdir "%WORK%\older"
(echo @echo atmem 2.3.14) > "%WORK%\older\atmem.cmd"
reg add HKCU\Environment /v Path /t REG_EXPAND_SZ /d "%WORK%\older;%%USERPROFILE%%\kept" /f >nul || goto failed
"%FROM%\atmem-setup-windows-x64.exe" /VERYSILENT /SUPPRESSMSGBOXES /CURRENTUSER /DIR="%WORK%\user app" /LOG="%WORK%\user.log" || goto failed
"%WORK%\user app\atmem.exe" --version || goto failed
reg query HKCU\Environment /v Path | findstr /i /c:"REG_EXPAND_SZ    %WORK%\user app;%WORK%\older;%%USERPROFILE%%\kept" >nul || goto failed
findstr /c:"Another atmem comes first" "%WORK%\user.log" >nul && goto failed
rem Installing again keeps one entry, still first.
"%FROM%\atmem-setup-windows-x64.exe" /VERYSILENT /SUPPRESSMSGBOXES /CURRENTUSER /DIR="%WORK%\user app" /LOG="%WORK%\again.log" || goto failed
reg query HKCU\Environment /v Path | findstr /i /c:"REG_EXPAND_SZ    %WORK%\user app;%WORK%\older;%%USERPROFILE%%\kept" >nul || goto failed
"%WORK%\user app\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES
ping -n 6 127.0.0.1 >nul
reg query HKCU\Environment /v Path 2>nul | findstr /i /c:"%WORK%\user app" >nul && goto failed
reg query HKCU\Environment /v Path | findstr /i /c:"REG_EXPAND_SZ    %WORK%\older;%%USERPROFILE%%\kept" >nul || goto failed
if exist "%WORK%\user app\python\python.exe" goto failed

echo ALL PASSED
exit /b 0

:remember
rem The memory server, started the way an agent starts it.
"%~1" "%~dp0try_memory.py" .vscode\mcp.json
exit /b %errorlevel%

:failed
echo FAILED
type "%WORK%\*.log" 2>nul | findstr /i "error exception fail"
exit /b 1
