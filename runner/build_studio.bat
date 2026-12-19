@echo off
setlocal
cd /d "%~dp0"
REM 本地开发编译 + 打包（不更新 releases 清单/CHANGELOG）；正式发版请用 scripts\release.ps1
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo [ERR] csc.exe not found - need .NET Framework 4.x
  exit /b 1
)
"%CSC%" /nologo /target:winexe /optimize+ /platform:x64 /codepage:65001 /out:ParallelIK-Studio.exe /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /win32icon:runner.ico /win32manifest:app.manifest StudioApp.cs
if errorlevel 1 ( echo [ERR] compile failed & exit /b 1 )
echo [OK] ParallelIK-Studio.exe built
where pwsh >nul 2>nul
if %errorlevel%==0 (
  pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0pack_studio.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0pack_studio.ps1"
)
exit /b %errorlevel%