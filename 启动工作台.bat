@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYW=%LOCALAPPDATA%\Python\pythoncore-3.14-64\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0app\launcher.pyw"
) else (
    where pyw.exe >nul 2>nul && (
        start "" pyw.exe "%~dp0app\launcher.pyw"
    ) || (
        start "" pythonw.exe "%~dp0app\launcher.pyw"
    )
)
