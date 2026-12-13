@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYW=C:\Users\LEGION\AppData\Local\Python\pythoncore-3.14-64\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0app\launcher.pyw"
) else (
    start "" pythonw.exe "%~dp0app\launcher.pyw"
)
