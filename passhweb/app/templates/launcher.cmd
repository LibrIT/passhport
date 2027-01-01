@echo off
rem PaSSHport: remote desktop, with your SSH key. Only commands of Windows.
rem Keep this file where you want, and double click on it.
title PaSSHport
set TICKET=
for /f "tokens=1-3" %%a in ('{{ ssh }} passh-rdp --ticket{{ " " ~ target if target }}') do (
    set PLACE=%%a
    set PORT=%%b
    set TICKET=%%c
)
if not defined TICKET (
    pause
    exit /b 1
)
rem In a window, the picture is reduced: only if you have no setting yet
powershell -NoProfile -Command "$f=Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Default.rdp'; if (-not (Test-Path $f)) { [IO.File]::WriteAllText($f, \"smart sizing:i:1`r`n\") }"
rem This ticket works once. It is forgotten a few seconds later
cmdkey /generic:TERMSRV/%PLACE% /user:PaSSHport /pass:%TICKET% >nul
start "" mstsc /v:%PLACE%:%PORT% /f
start "PaSSHport" /min cmd /c "ping -n 15 127.0.0.1 >nul & cmdkey /delete:TERMSRV/%PLACE% >nul"
