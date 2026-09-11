@echo off
rem ---------------------------------------------------------------------------
rem  Crear video.bat - arrastra la carpeta del video sobre este archivo.
rem
rem  La carpeta tiene que tener:
rem    guion.txt    el texto del video (UTF-8)
rem    imagenes\    una imagen por escena, con su numero en el nombre
rem  El video queda en:  salida\video.mp4
rem
rem  OJO: esto es para uso en DESARROLLO. Usa el Python del entorno virtual del
rem  repo (.venv), asi que solo funciona con el repo clonado y las dependencias
rem  instaladas. Cuando se empaquete con PyInstaller (Fase 5) este .bat pasa a
rem  llamar al kota.exe generado en vez de python -m kota.
rem ---------------------------------------------------------------------------
setlocal
set "PYTHON=%~dp0.venv\Scripts\python.exe"

if "%~1"=="" (
    echo Arrastra la carpeta del video sobre este archivo para generar el video.
    echo.
    pause
    exit /b 1
)

if not exist "%PYTHON%" (
    echo No encontre el entorno virtual en "%~dp0.venv".
    echo Crealo con:  python -m venv .venv  y despues instala kota con -e .[dev]
    echo.
    pause
    exit /b 1
)

"%PYTHON%" -m kota render "%~1"
set "CODIGO=%ERRORLEVEL%"

echo.
if not "%CODIGO%"=="0" echo Termino con errores (codigo %CODIGO%). El mensaje de arriba dice que hacer.
pause
exit /b %CODIGO%
