@echo off
rem Set a new FaceMatch password at a hidden prompt. Usage: reset-password.cmd [username]
cd /d "%~dp0"
set "FM_USER=%~1"
if "%FM_USER%"=="" set /p "FM_USER=FaceMatch username: "
docker compose run --rm --no-deps -v "%~dp0app\reset_password.py:/app/app/reset_password.py:ro" api python -m app.reset_password "%FM_USER%"
pause
