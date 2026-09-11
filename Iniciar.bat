@echo off
rem ---------------------------------------------------------------------------
rem  Iniciar.bat - PARA EL USUARIO FINAL: doble clic para levantar Kota.
rem
rem  A diferencia de "Crear video.bat" (para desarrollo/CLI, que requiere el
rem  .venv del repo ya armado a mano), este script no asume que tengas Python
rem  ni uv instalados: los instala solo si hace falta, sincroniza las
rem  dependencias y levanta el asistente web, abriendo el navegador solo.
rem  Pensado para "bajaste el repo y le diste doble clic", sin terminal.
rem
rem  Cerra esta ventana para apagar el servidor.
rem ---------------------------------------------------------------------------
setlocal
title Kota
cd /d "%~dp0"

where uv >nul 2>nul
if errorlevel 1 (
    echo No encontre "uv" instalado. Instalandolo ahora...
    echo.
    rem Comando oficial de instalacion de uv en Windows, tal cual lo publica
    rem astral-sh/uv en https://docs.astral.sh/uv/getting-started/installation/
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    if errorlevel 1 (
        echo.
        echo No se pudo instalar "uv" automaticamente.
        echo Instalalo a mano desde https://docs.astral.sh/uv/getting-started/installation/
        echo y volve a ejecutar este archivo.
        echo.
        pause
        exit /b 1
    )
    rem El instalador agrega uv al PATH para ventanas NUEVAS; esta ventana ya
    rem esta abierta, asi que lo agregamos tambien a esta sesion.
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    where uv >nul 2>nul
    if errorlevel 1 (
        echo.
        echo "uv" se instalo pero no lo encuentro en esta ventana.
        echo Cerra esta ventana y volve a ejecutar Iniciar.bat de nuevo.
        echo.
        pause
        exit /b 1
    )
)

rem "voz-edge" es la voz gratuita por defecto de Kota (edge-tts): sin este
rem extra, "uv sync" a secas la deja afuera y el primer video que alguien
rem intente crear falla siempre, sin excepcion (bug real, encontrado
rem probando el asistente desde cero). Va acá, no en las dependencias base,
rem para no forzarlo en instalaciones de desarrollo/CI que no lo necesitan.
echo Instalando/actualizando Kota (uv sync)...
uv sync --extra voz-edge
if errorlevel 1 (
    echo.
    echo "uv sync" termino con errores. El mensaje de arriba dice que paso.
    echo.
    pause
    exit /b 1
)

rem Abre el navegador un par de segundos despues, en paralelo, para darle
rem tiempo al servidor a levantar antes de que la pagina intente conectar.
start "" /min cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:5000/"

echo.
echo Levantando Kota en http://127.0.0.1:5000/ (Ctrl+C para apagarlo)...
echo.
uv run python -m kota.api
set "CODIGO=%ERRORLEVEL%"

echo.
if not "%CODIGO%"=="0" echo Kota se cerro con errores (codigo %CODIGO%). El mensaje de arriba dice que paso.
pause
exit /b %CODIGO%
