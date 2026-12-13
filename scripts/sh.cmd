@echo off
rem Runs a script from this folder with Git Bash, from PowerShell or cmd:
rem
rem     scripts\sh ask.sh "What should I check when 5xx spikes?"
rem
rem Why this exists: on Windows a bare `bash` usually resolves to WSL, which is a separate
rem Linux machine with its own (empty) gcloud configuration. The scripts need Git Bash,
rem which shares gcloud, python and uv with Windows.

setlocal
set "SCRIPT=%~1"
set "HERE=%~dp0"
if "%SCRIPT%"=="" (
  echo usage: scripts\sh ^<script.sh^> [args...]
  exit /b 2
)

rem Locate Git Bash next to git.exe: ...\Git\cmd\git.exe -> ...\Git\bin\bash.exe
set "GITBASH="
for /f "delims=" %%G in ('where git 2^>nul') do if not defined GITBASH set "GITBASH=%%~dpG..\bin\bash.exe"
if not exist "%GITBASH%" set "GITBASH=%ProgramFiles%\Git\bin\bash.exe"
if not exist "%GITBASH%" (
  echo Git Bash not found. Install Git for Windows.
  exit /b 1
)

rem Drop the first argument (the script name) and pass the rest through unchanged.
set "ARGS="
shift
:collect
if "%~1"=="" goto run
set ARGS=%ARGS% "%~1"
shift
goto collect

:run
"%GITBASH%" "%HERE%%SCRIPT%" %ARGS%
exit /b %ERRORLEVEL%
