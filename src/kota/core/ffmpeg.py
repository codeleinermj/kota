"""Localización y ejecución de FFmpeg: el único módulo que sabe invocar el binario.

Qué es esta capa (change ``core-ejecutor-ffmpeg``)
--------------------------------------------------------------------------------
Todo lo que en Kota necesita correr FFmpeg pasa por acá: encontrar el binario
una vez (:func:`encontrar_ffmpeg`) y ejecutarlo con las mismas garantías
siempre (:func:`ejecutar_ffmpeg`). Ningún otro módulo del núcleo construye un
``subprocess`` a mano ni sabe dónde vive el ejecutable.

No hay FFmpeg empaquetado como dependencia Python "de verdad": el binario que
trae `imageio-ffmpeg` (ver ``PLAN.md``, sección "Hechos verificados") es el
fallback, y el FFmpeg del sistema (si el usuario ya tiene uno, por ejemplo uno
compilado con más codecs) tiene prioridad. Verificado a mano en este equipo:
el binario de ``imageio-ffmpeg`` (7.1-essentials) trae ``libass``,
``loudnorm``, ``sidechaincompress`` y ``libx264`` — exactamente lo que este
change necesita, sin instalar nada aparte en el sistema operativo.

``subprocess.run(..., timeout=...)`` y no ``Popen`` manual
--------------------------------------------------------------------------------
El boceto (``videofacil``) llamaba a FFmpeg sin timeout: un proceso colgado
(un filtro que entra en loop, un archivo de imagen corrupto que FFmpeg
reintenta leer) se quedaba corriendo para siempre y no había forma de
notarlo salvo mirar el Administrador de tareas. La decisión acá es que
**todo** llamado a FFmpeg tenga un timeout obligatorio (no opcional, con
default sensato) — eso es lo único que hacía falta resolver, y
``subprocess.run(timeout=...)`` ya lo resuelve: internamente hace
``Popen`` + ``wait(timeout=...)`` y si vence, **mata el proceso** (todo el
árbol en Windows, vía ``CREATE_NO_WINDOW``/``TerminateProcess`` que usa
``Popen.kill()`` por debajo) antes de relanzar ``TimeoutExpired``. No hace
falta manejar `Popen` a mano para conseguir eso.

Lo que si vamos a necesitar más adelante es **cancelación pedida por el
usuario** (matar un render en curso desde la interfaz, un change futuro de
`core-ejecutor-ffmpeg`), y eso sí requiere quedarse con la referencia del
proceso mientras corre. La puerta queda abierta acá logueando el comando
completo en DEBUG *antes* de correrlo (para poder reproducir cualquier
fallo) — el día que haga falta cancelar, ``ejecutar_ffmpeg`` puede pasar a
usar ``Popen`` internamente sin cambiar su firma pública ni la de nadie que
la llama.
"""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from kota.core.errores import ErrorDeSistema
from kota.core.registro import obtener_logger

logger = obtener_logger(__name__)

TIMEOUT_POR_DEFECTO = 600.0
"""Segundos antes de matar un proceso de FFmpeg que no terminó. 10 minutos
alcanza para una toma o una mezcla de audio individual (los pasos en los que
se llama a :func:`ejecutar_ffmpeg`); un render completo se arma encadenando
varias llamadas, cada una con su propio timeout, no una sola llamada larga."""

_LARGO_MAXIMO_STDERR = 4000
"""Caracteres de stderr que se incluyen en el mensaje de error. FFmpeg puede
volcar miles de líneas (una por cuadro con ciertos filtros); nos quedamos con
la **cola** del texto porque el error real casi siempre está al final, no al
principio del log."""


@lru_cache(maxsize=1)
def encontrar_ffmpeg() -> Path:
    """Ubica el ejecutable de FFmpeg: primero el del sistema, si no el de `imageio-ffmpeg`.

    Se cachea (a diferencia de :func:`kota.core.rutas.raiz_de_datos`, que se
    resuelve en cada llamada): la ubicación de FFmpeg no cambia durante la
    vida del proceso, y resolverla implica tocar el ``PATH`` y, en el
    fallback, importar ``imageio_ffmpeg`` (que puede descargar el binario la
    primera vez) — repetir eso en cada toma de un render de 200 escenas sería
    trabajo de sobra.

    Levanta:
        ErrorDeSistema: con ``codigo="ffmpeg_no_encontrado"`` si no hay
            FFmpeg en el ``PATH`` y `imageio-ffmpeg` no está instalado.
    """
    en_el_path = shutil.which("ffmpeg")
    if en_el_path:
        logger.debug("FFmpeg encontrado en el PATH del sistema: %s", en_el_path)
        return Path(en_el_path)

    try:
        import imageio_ffmpeg
    except ImportError as excepcion_original:
        raise ErrorDeSistema(
            "No se encontró FFmpeg. Instalá FFmpeg o el paquete 'imageio-ffmpeg'.",
            codigo="ffmpeg_no_encontrado",
        ) from excepcion_original

    ruta = Path(imageio_ffmpeg.get_ffmpeg_exe())
    logger.debug("FFmpeg del sistema no encontrado; se usa el de imageio-ffmpeg: %s", ruta)
    return ruta


def _recortar_stderr(datos: bytes) -> str:
    """Decodifica ``stderr`` y se queda con los últimos :data:`_LARGO_MAXIMO_STDERR` caracteres."""
    texto = datos.decode("utf-8", errors="replace").strip()
    if len(texto) <= _LARGO_MAXIMO_STDERR:
        return texto
    return "…(recortado)…\n" + texto[-_LARGO_MAXIMO_STDERR:]


def ejecutar_ffmpeg(
    argumentos: list[str],
    *,
    timeout: float = TIMEOUT_POR_DEFECTO,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Arma el comando completo de FFmpeg, lo loguea y lo ejecuta con timeout.

    El comando siempre empieza con ``-y`` (sobrescribir el destino sin
    preguntar: acá no hay una terminal interactiva del lado del usuario para
    responder "s/n") y ``-loglevel error`` (silencia el progreso normal de
    FFmpeg, que es ruido en nuestros logs; los propios errores de FFmpeg
    siguen saliendo por stderr y son los que terminan en el mensaje de
    :class:`~kota.core.errores.ErrorDeSistema` si algo falla).

    Args:
        argumentos: Los argumentos de FFmpeg *después* de ``-y -loglevel error``
            (entradas, filtros, salida). No incluyan la ruta del ejecutable.
        timeout: Segundos antes de matar el proceso. Ver
            :data:`TIMEOUT_POR_DEFECTO` y el docstring del módulo sobre por
            qué ``subprocess.run(timeout=...)`` alcanza sin ``Popen`` manual.
        cwd: Directorio de trabajo del proceso (por ejemplo la carpeta
            temporal del render, para que rutas relativas de un archivo de
            lista de ``concat`` resuelvan ahí). ``None`` usa el cwd actual.

    Returns:
        El ``CompletedProcess`` con ``returncode == 0``.

    Levanta:
        ErrorDeSistema: con ``codigo="ffmpeg_timeout"`` si el proceso no
            terminó dentro de ``timeout``; con ``codigo="ffmpeg_fallo"`` si
            terminó con un código de salida distinto de 0. En los dos casos
            el mensaje incluye la cola de ``stderr`` (recortada, ver
            :data:`_LARGO_MAXIMO_STDERR`) para poder diagnosticar sin volver
            a correr el comando.
    """
    comando = [str(encontrar_ffmpeg()), "-y", "-loglevel", "error", *argumentos]
    logger.debug("Comando ffmpeg: %s", subprocess.list2cmdline(comando))

    try:
        resultado = subprocess.run(
            comando,
            timeout=timeout,
            capture_output=True,
            cwd=cwd,
        )
    except subprocess.TimeoutExpired as excepcion_original:
        stderr_parcial = _recortar_stderr(excepcion_original.stderr or b"")
        raise ErrorDeSistema(
            f"FFmpeg no terminó en {timeout:.0f} s y se canceló.\n{stderr_parcial}",
            codigo="ffmpeg_timeout",
        ) from excepcion_original

    if resultado.returncode != 0:
        raise ErrorDeSistema(
            f"FFmpeg terminó con código {resultado.returncode}.\n"
            f"{_recortar_stderr(resultado.stderr)}",
            codigo="ffmpeg_fallo",
        )

    return resultado
